"""Owner-scoped consumables stock, one durable movement per submitted form."""
import hashlib
import hmac
import re
import secrets
from datetime import datetime
from decimal import Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import Column, Index, Integer, String
from sqlalchemy.orm import declarative_base

Base = declarative_base()
_OPERATIONS = {"receipt": "Приход", "writeoff": "Списание"}
_NO_CACHE = {"Cache-Control": "private, no-store"}
_PAGE_SIZE = 25
_MSK = ZoneInfo("Europe/Moscow")


class Movement(Base):
    __tablename__ = "consumable_movements"
    __table_args__ = (Index("ix_consumable_movements_history", "user_id", "item_id", "id"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False)
    item_id = Column(String, nullable=False)
    item_name = Column(String, nullable=False)
    actor = Column(String, nullable=False)
    actor_name = Column(String, nullable=False)
    created = Column(String, nullable=False)
    operation = Column(String, nullable=False)
    quantity = Column(String, nullable=False)
    unit = Column(String, nullable=False)
    before = Column(String, nullable=False)
    after = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    exp_id = Column(String, nullable=False)
    experiment = Column(String, nullable=False)
    request_id = Column(String, unique=True, nullable=False)


def _number(value):
    raw = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,8})?", raw):
        raise HTTPException(422, "Введите неотрицательное число до 16 цифр и до 8 знаков после запятой.")
    return Decimal(raw)


def _value(value):
    return format(value.normalize(), "f")


def initial_amount(value):
    return _value(_number(0 if value is None or value == "" else value))


def validate_edit(db, item, body):
    """The ordinary material editor must never override a committed movement."""
    if "amount" in body:
        replacement = initial_amount(body["amount"])
        try:
            current = initial_amount(item.amount)
        except HTTPException:
            current = None  # Allow repair of invalid legacy stock before the first movement.
        if current is None and not db.query(Movement).filter_by(item_id=item.id, user_id=item.user_id).first():
            body["amount"] = replacement
        elif current != replacement:
            raise HTTPException(409, f"Остаток сейчас {item.amount} {item.unit}. Используйте «Приход и списание».")
        else:
            body.pop("amount", None)
    if "unit" in body and body["unit"] != item.unit:
        if not isinstance(body["unit"], str) or not body["unit"].strip():
            raise HTTPException(422, "Укажите единицу измерения.")
        if db.query(Movement).filter_by(item_id=item.id, user_id=item.user_id).first():
            raise HTTPException(409, "После первого движения нельзя менять единицу измерения. Создайте новую позицию.")


def register(lj):
    Base.metadata.create_all(bind=lj.engine)
    route = "/inventory/consumable/{item_id}/movements"

    def signature(request, item_id, request_id, unit):
        session = request.cookies.get(lj.SESSION_COOKIE, "")
        data = f"stock-move\0{session}\0{item_id}\0{request_id}\0{unit}".encode()
        return hmac.new(lj.SESSION_SECRET.encode(), data, hashlib.sha256).hexdigest()

    def history(db, item):
        return db.query(Movement).filter_by(item_id=item.id, user_id=item.user_id).order_by(Movement.id.desc())

    def render(db, request, item, page, *, error="", status=200, fields=None):
        fields = fields or {}
        events = history(db, item)
        count = events.count()
        pages = max(1, (count + _PAGE_SIZE - 1) // _PAGE_SIZE)
        page = min(max(1, page), pages)
        rows = events.offset((page - 1) * _PAGE_SIZE).limit(_PAGE_SIZE).all()
        experiments = db.query(lj.ExperimentDB.id, lj.ExperimentDB.name).filter_by(
            user_id=item.user_id).order_by(lj.ExperimentDB.name).all()
        request_id = secrets.token_hex(16)
        token = signature(request, item.id, request_id, item.unit)
        return lj.templates.TemplateResponse(request, "consumable_ledger.html", dict(
            user=item.user_id, active_page="consumables", item=item, experiments=experiments, count=count,
            experiment_ids={e.id for e in experiments}, token=token, request_id=request_id, rows=rows,
            page=page, pages=pages, operations=_OPERATIONS, error=error, fields=fields,
            saved=request.query_params.get("saved") == "1" and not error,
        ), headers=_NO_CACHE, status_code=status)

    @lj.app.get(route)
    @lj.app.get(route + ".csv")
    def ledger(item_id: str, request: Request, page: int = 1, db=Depends(lj.get_db)):
        item = lj._inventory_object(db, request, "consumable", item_id)
        if request.url.path.endswith(".csv"):
            return lj._record_csv("consumable-movements.csv",
                ("Дата и время МСК", "Материал", "Пользователь", "Сотрудник", "Операция", "Количество",
                 "Единица", "До", "После", "Основание", "Эксперимент", "ID эксперимента"),
                ((m.created, m.item_name, m.actor, m.actor_name, _OPERATIONS[m.operation], m.quantity,
                  m.unit, m.before, m.after, m.reason, m.experiment, m.exp_id) for m in history(db, item)),
                excel=True)
        return render(db, request, item, page)

    @lj.app.post(route)
    def move(item_id: str, request: Request, operation: str = Form(""), quantity: str = Form(""),
             reason: str = Form(""), exp_id: str = Form(""), token: str = Form(""),
             request_id: str = Form(""), db=Depends(lj.get_db)):
        user = lj._active_username(request)
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        item = lj._inventory_object(db, request, "consumable", item_id)
        if (not re.fullmatch("[a-f0-9]{32}", request_id) or not re.fullmatch("[a-f0-9]{64}", token)
                or not hmac.compare_digest(token, signature(request, item_id, request_id, item.unit))):
            raise HTTPException(403, "Обновите страницу материала и повторите операцию.")
        reason = reason.strip()
        response = RedirectResponse(f"{lj.BASE_PATH}/inventory/consumable/{quote(item_id, safe='')}/movements?saved=1",
                                    status_code=303, headers=_NO_CACHE)
        try:
            if operation not in _OPERATIONS:
                raise HTTPException(422, "Выберите операцию.")
            if not 1 <= len(reason) <= 500:
                raise HTTPException(422, "Укажите основание операции до 500 символов.")
            amount = _number(quantity)
            if amount <= 0:
                raise HTTPException(422, "Количество должно быть больше нуля.")
            prior = history(db, item).filter_by(request_id=request_id).first()
            if prior:
                if (prior.operation, prior.quantity, prior.reason, prior.exp_id) != (
                        operation, _value(amount), reason, exp_id):
                    raise HTTPException(409, "Эта форма уже сохранена. Проверьте историю перед повтором.")
                db.rollback()
                return response
            experiment = lj._owned_experiment(db, request, exp_id) if exp_id else None
            before = _number(initial_amount(item.amount))
            after = before + amount if operation == "receipt" else before - amount
            if after < 0:
                raise HTTPException(409, f"Недостаточно материала. Доступно {_value(before)} {item.unit}.")
            if after >= Decimal("1e16"):
                raise HTTPException(422, "Слишком большой итоговый остаток.")
            account = db.get(lj.UserDB, user)
            item.amount = _value(after)
            db.add(Movement(user_id=user, item_id=item.id, item_name=item.name or "Без названия",
                            actor=user, actor_name=account.display_name or user,
                            created=datetime.now(_MSK).isoformat(timespec="seconds"), operation=operation,
                            quantity=_value(amount), unit=item.unit or "шт", before=_value(before), after=item.amount,
                            reason=reason, exp_id=exp_id, experiment=(experiment.name or "Без названия") if experiment else "",
                            request_id=request_id))
            db.commit()
        except HTTPException as exc:
            db.rollback()
            if exc.status_code not in (409, 422):
                raise
            return render(db, request, item, 1, error=exc.detail, status=exc.status_code,
                          fields=dict(operation=operation, quantity=quantity[:32], reason=reason[:500], exp_id=exp_id))
        return response
