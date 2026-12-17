"""Equipment activity, incident journal and utilization. No external messaging in demo."""
from datetime import datetime, time, timedelta
from types import SimpleNamespace
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
import uuid

from fastapi import Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Column, Integer, String, Text, or_
from sqlalchemy.orm import declarative_base

Base = declarative_base()
MSK = ZoneInfo("Europe/Moscow")
NO_CACHE = {"Cache-Control": "private, no-store"}
FIELDS = ("molecule", "protocol", "column_name", "method")
TITLES = ("Молекула", "Методика", "Колонка", "Метод")


class RunDetails(Base):
    __tablename__ = "equipment_run_details"
    run_id = Column(String, primary_key=True)
    equipment_id = Column(String, nullable=False, index=True)
    molecule = Column(String, default="")
    protocol = Column(String, default="")
    column_name = Column(String, default="")
    method = Column(String, default="")
    tags = Column(String, default="")


class Activity(Base):
    __tablename__ = "equipment_activity"
    id = Column(Integer, primary_key=True)
    equipment_id = Column(String, nullable=False, index=True)
    actor = Column(String, nullable=False)
    created = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    message = Column(Text, nullable=False, default="")
    operator = Column(String, nullable=False, default="", index=True)
    repair_id = Column(String, index=True)
    project_id = Column(String, index=True)
    task_id = Column(String)
    read_at = Column(String)


def _parts(value):
    return [s.strip() for s in value.replace(";", ",").split(",") if s.strip()]


def labels(values):
    out = {}
    for value in _parts(values):
        out.setdefault(value.casefold(), value)
    if len(out) > 20 or any(len(s) > 60 for s in out.values()):
        raise HTTPException(422, "Можно указать до 20 меток длиной до 60 символов.")
    return ", ".join(out.values())


def record(db, device, actor, kind, message="", when=None, **details):
    db.add(Activity(equipment_id=device.id, actor=actor, created=when or _app._operation_timestamp().isoformat(),
                    kind=kind, message=message, **details))


def start(db, device, run, molecule, protocol, column_name, method, tags):
    data = dict(zip(FIELDS, (v.strip() for v in (molecule, protocol, column_name, method))))
    db.add(RunDetails(run_id=run.id, equipment_id=device.id, **data, tags=labels(tags)))
    record(db, device, run.operator, "Сеанс начат", run.analysis, run.started_at, operator=run.operator)


def incident(db, device, repair, *, log="", code="", board=True):
    """The device remains locked until the owner confirms the repair on its card."""
    run = _app._active_equipment_run(db, device.id)
    details = {}
    if board:
        # Keep incident details in inventory. The project may be shared later.
        previous = db.query(Activity.project_id).join(
            _app.ProjectDB, _app.ProjectDB.id == Activity.project_id
        ).filter(_app.ProjectDB.user_id == device.owner_id, Activity.kind == "Ошибка прибора").first()
        if previous:
            project_id = previous[0]
        else:
            project_id = uuid.uuid4().hex
            db.add(_app.ProjectDB(id=project_id, user_id=device.owner_id, name="Ремонт оборудования",
                                  description="Перенос в «Выполнено» разблокирует прибор. Для повторной поломки откройте новый ремонт в карточке прибора."))
            db.flush()
            db.add(_app.ProjectMemberDB(project_id=project_id, username=device.owner_id))
        task = _app.ProjectTaskDB(project_id=project_id, id=uuid.uuid4().hex, created_by=device.owner_id,
                                  title="Ремонт · " + device.name, assignee=device.owner_id,
                                  instrument_ref=device.id, category="Ремонт",
                                  priority="Высокий", created_at=repair.created_at,
                                  description="После ремонта перенесите в «Выполнено». Это снимет блокировку прибора " + device.name,
                                  start_date=repair.created_at[:10])
        db.add(task)
        _app._set_task_status(db, task, "Открыто", device.owner_id, source="created", initial_state=True)
        details.update(project_id=project_id, task_id=task.id)
    message = " · ".join(filter(None, (code.strip(), repair.description, log.strip())))
    record(db, device, repair.reported_by or device.owner_id, "Ошибка прибора", message, repair.created_at,
           operator=run.operator if run else "", repair_id=repair.id, **details)


def resolved(db, device, repair, *, from_board=False):
    entry = db.query(Activity).filter_by(repair_id=repair.id, kind="Ошибка прибора").first()
    if not from_board and entry and entry.task_id:
        task = db.query(_app.ProjectTaskDB).filter_by(id=entry.task_id, project_id=entry.project_id).first()
        if task:
            _app._set_task_status(db, task, "Завершено", device.owner_id, source="repair")
    record(db, device, device.owner_id, "Ремонт завершён", repair.description, repair.resolved_at,
           repair_id=repair.id, operator=entry.operator if entry else "")


def _linked(db, project_id):
    repair = _app.EquipmentRepairDB
    return db.query(repair).join(Activity, Activity.repair_id == repair.id).filter(
        Activity.project_id == project_id, Activity.kind == "Ошибка прибора")


def check_delete(db, project_id, task_id=None):
    pending = _linked(db, project_id).filter(_app.EquipmentRepairDB.resolved_at.is_(None))
    if task_id:
        pending = pending.filter(Activity.task_id == task_id)
    if pending.first():
        raise HTTPException(409, "Сначала завершите ремонт прибора.")


def sync_task(db, task, status, actor):
    repair = _linked(db, task.project_id).filter(Activity.task_id == task.id).first()
    if not repair:
        return
    if repair.assignee != actor:
        raise HTTPException(403, "Только владелец прибора может изменить статус ремонта.")
    if repair.resolved_at:
        raise HTTPException(409, "Ремонт завершён. Откройте новую задачу в карточке прибора.")
    if status == "Завершено":
        device = db.get(_app.EquipmentDB, repair.equipment_id)
        repair.resolved_at = _app._operation_timestamp().isoformat()
        device.status = "in_use" if _app._active_equipment_run(db, device.id) else "available"
        resolved(db, device, repair, from_board=True)


def forget_equipment(db, equipment_id):
    for model in (RunDetails, Activity):
        db.query(model).filter_by(equipment_id=equipment_id).delete()


def forget_user(db, username):
    run_ids = db.query(_app.EquipmentRunDB.id).filter_by(operator=username)
    db.query(RunDetails).filter(RunDetails.run_id.in_(run_ids)).delete(synchronize_session=False)
    db.query(Activity).filter_by(actor=username).update({Activity.actor: "Удалённый пользователь"})
    db.query(Activity).filter_by(operator=username).update({Activity.operator: ""})


def _card_info(operations, user):
    ids = [r.id for r in operations["completed"]]
    if operations["run"] and operations["run"].operator == user:
        ids.append(operations["run"].id)
    with _app.SessionLocal() as db:
        entries = {d.run_id: d for d in db.query(RunDetails).filter(RunDetails.run_id.in_(ids))} if ids else {}
        repair = operations["repair"]
        issue = None
        if repair:
            hit = db.query(Activity).filter_by(repair_id=repair.id, kind="Ошибка прибора").first()
            if hit and user in (hit.operator, hit.actor, repair.assignee):
                issue = hit
        return entries, issue


def _unread(db, user):
    return db.query(Activity).filter_by(operator=user, kind="Ошибка прибора", read_at=None)


def _notifications(user):
    if not isinstance(user, str) or not user:
        return False
    with _app.SessionLocal() as db:
        return bool(db.query(_app.EquipmentRunDB.id).filter_by(
            operator=user, finished_at=None).first() or _unread(db, user).first())


def _local(value):
    stamp = datetime.fromisoformat(value)
    return stamp.astimezone(MSK) if stamp.tzinfo else stamp.replace(tzinfo=MSK)


def _clip(started, finished, left, right, now):
    a = max(_local(started), left)
    b = min(_local(finished) if finished else now, right, now)
    return a, b, max(0, int((b - a).total_seconds()))


def _report(db, request, start="", end="", equipment="", operator="", tag="", search="", as_of=""):
    user = _app._active_username(request)
    now = _app._operation_timestamp()
    try:
        if as_of:
            now = min(_local(as_of), now)
        start, end = _app._date_range(start or (now.date() - timedelta(days=29)).isoformat(),
                                      end or now.date().isoformat(), required=True)
        left = datetime.combine(datetime.fromisoformat(start).date(), time.min, MSK)
        right = datetime.combine(datetime.fromisoformat(end).date(), time.min, MSK) + timedelta(days=1)
    except (ValueError, OverflowError):
        raise HTTPException(422, "Не удалось определить границы отчёта.") from None
    d, f, r, repair = _app.EquipmentDB, _app.FriendDB, _app.EquipmentRunDB, _app.EquipmentRepairDB
    owners = {user}
    for rel in db.query(f).filter(or_(f.user_id == user, f.friend_id == user), f.status == "accepted"):
        owners.update((rel.user_id, rel.friend_id))
    devices = {dev.id: dev for dev in db.query(d).filter(d.owner_id.in_(owners)).order_by(d.name)}
    if equipment and equipment not in devices:
        raise HTTPException(404, "Оборудование не найдено.")
    selected = [equipment] if equipment else list(devices)
    owned = [key for key in selected if devices[key].owner_id == user]
    # The server stores local timestamps in ISO format. Day-level prefilter,
    # then exact intersections for overnight runs and unfinished sessions.
    pairs = db.query(r, RunDetails).outerjoin(RunDetails, RunDetails.run_id == r.id).filter(
        r.equipment_id.in_(selected), or_(r.operator == user, r.equipment_id.in_(owned)),
        r.started_at < right.isoformat(), or_(r.finished_at.is_(None), r.finished_at >= start)
    ).order_by(r.started_at.desc())
    summary = {k: {"device": devices[k], "seconds": 0, "count": 0, "downtime": 0} for k in selected}
    rows, tags, people = [], {}, set()
    for run, data in pairs:
        if _local(run.started_at) > now:
            continue
        begin, finish, seconds = _clip(run.started_at, run.finished_at, left, right, now)
        if not seconds and not (left <= begin < right and begin == _local(run.started_at) and finish == begin):
            continue
        # Completion may have edited the analysis since the on-screen snapshot.
        # Use the original journal entry without mutating the persisted record.
        if run.finished_at and _local(run.finished_at) > now:
            initial = db.query(Activity.message).filter_by(
                equipment_id=run.equipment_id, operator=run.operator,
                kind="Сеанс начат", created=run.started_at).order_by(Activity.id.desc()).first()
            run = SimpleNamespace(operator=run.operator, equipment_id=run.equipment_id,
                                  analysis=initial[0] if initial else run.analysis, result="", finished_at=None)
        fields = [getattr(data, name) if data else "" for name in FIELDS]
        tokens = _parts(data.tags) if data else []
        for token in tokens:
            tags.setdefault(token.casefold(), token)
        people.add(run.operator)
        if operator and run.operator != operator:
            continue
        if tag and tag.strip().casefold() not in {s.casefold() for s in tokens}:
            continue
        if search.strip().casefold() not in " ".join([run.analysis or "", *fields, run.result or ""]).casefold():
            continue
        dev = devices[run.equipment_id]
        rows.append(dict(device=dev, run=run, begin=begin, finish=finish, seconds=seconds,
                         fields=fields, tags=tokens))
        group = summary[dev.id]
        group["seconds"] += seconds
        group["count"] += 1
    # Repair time is a property of the device, independent of the run tags.
    for event in db.query(repair).filter(repair.equipment_id.in_(owned), repair.created_at < right.isoformat(),
                                         or_(repair.resolved_at.is_(None), repair.resolved_at >= start)):
        _, _, duration = _clip(event.created_at, event.resolved_at, left, right, now)
        if duration:
            summary[event.equipment_id]["downtime"] += duration
    journal = db.query(Activity).filter(
        Activity.equipment_id.in_(selected), Activity.created >= start, Activity.created < right.isoformat(),
        or_(Activity.equipment_id.in_(owned), Activity.actor == user, Activity.operator == user)
    ).order_by(Activity.created.desc(), Activity.id.desc())
    events = [SimpleNamespace(equipment_id=e.equipment_id, actor=e.actor, created=e.created, kind=e.kind,
                              message=e.message, operator=e.operator,
                              read_at=e.read_at if e.read_at and _local(e.read_at) <= now else None)
              for e in journal if _local(e.created) <= now]
    if tag:
        tag = tags.setdefault(tag.strip().casefold(), tag.strip())
    query = dict(start=start, end=end, equipment=equipment, operator=operator, tag=tag, search=search)
    return dict(user=user, active_page="equipment", query=query, as_of=now, devices=devices, titles=TITLES,
                query_string=urlencode(dict(query, as_of=now.isoformat())), events=events,
                summaries=list(summary.values()), rows=rows, operators=sorted(people | ({operator} if operator else set())),
                tags=sorted(tags.values(), key=str.casefold), total=sum(row["seconds"] for row in rows),
                downtime=sum(item["downtime"] for item in summary.values()),
                most=max([item["seconds"] for item in summary.values()] + [1]))


def register(lj):
    global _app
    _app = lj
    Base.metadata.create_all(bind=lj.engine)
    lj.templates.env.globals.update(equipment_notifications=_notifications, equipment_card_info=_card_info)

    @lj.app.get("/equipment-reports")
    @lj.app.get("/equipment-reports.csv")
    @lj.app.get("/equipment-events.csv")
    def report(request: Request, start: str = "", end: str = "", equipment: str = "",
               operator: str = "", tag: str = "", search: str = "", as_of: str = "", db=Depends(lj.get_db)):
        doc = _report(db, request, start, end, equipment, operator, tag, search, as_of)
        if request.url.path.endswith("/equipment-events.csv"):
            return lj._record_csv("equipment-events.csv", ("Время МСК", "Прибор", "Сотрудник", "Действие", "Описание"),
                                  ((e.created, doc["devices"][e.equipment_id].name, e.actor, e.kind, e.message)
                                   for e in doc["events"]), excel=True)
        if request.url.path.endswith(".csv"):
            def entries():
                for row in doc["rows"]:
                    run = row["run"]
                    yield (row["device"].name, run.operator, row["begin"].isoformat(), row["finish"].isoformat(),
                           row["seconds"], row["seconds"]/3600, run.analysis, *row["fields"], ", ".join(row["tags"]),
                           run.result, "Завершён" if run.finished_at else "Идёт")
            return lj._record_csv("equipment-hours.csv", ("Прибор", "Сотрудник", "Начало в периоде", "Окончание в периоде",
                                  "Секунды", "Часы", "Анализ", *TITLES, "Метки", "Результат", "Статус"), entries(), excel=True)
        return lj.templates.TemplateResponse(request, "equipment_urs.html", doc, headers=NO_CACHE)

    @lj.app.get("/api/equipment/alerts")
    def alerts(request: Request, db=Depends(lj.get_db)):
        user = lj._active_username(request)
        rows = _unread(db, user).join(lj.EquipmentDB, lj.EquipmentDB.id == Activity.equipment_id).order_by(
            Activity.id.desc()).limit(5).all()
        alerts = []
        for evt in rows:
            dev = db.get(lj.EquipmentDB, evt.equipment_id)
            if dev.owner_id == user or lj._can_chat(db, user, dev.owner_id):
                alerts.append(dict(id=evt.id, device=dev.name, equipment_id=dev.id, created=evt.created,
                                   message=evt.message))
        live = bool(db.query(lj.EquipmentRunDB.id).filter_by(operator=user, finished_at=None).first())
        return JSONResponse({"alerts": alerts, "live": live}, headers=NO_CACHE)

    @lj.app.post("/api/equipment/alerts/{event_id}/ack")
    def acknowledge(event_id: int, request: Request, db=Depends(lj.get_db)):
        user = lj._active_username(request)
        row = _unread(db, user).filter_by(id=event_id).first()
        if not row:
            raise HTTPException(404, "Уведомление не найдено.")
        row.read_at = lj._operation_timestamp().isoformat()
        db.commit()
        return {"ok": True}

    @lj.app.post("/inventory/equipment/{equipment_id}/edit")
    def edit(equipment_id: str, request: Request, name: str = Form(..., max_length=150),
             description: str = Form("", max_length=2000), db=Depends(lj.get_db)):
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        user = lj._active_username(request)
        device = db.query(lj.EquipmentDB).filter_by(id=equipment_id, owner_id=user).first()
        if not device:
            raise HTTPException(404, "Оборудование не найдено.")
        if not name.strip():
            raise HTTPException(422, "Введите название прибора.")
        if (device.name, device.description) != (name.strip(), description.strip()):
            record(db, device, user, "Карточка изменена", f"{device.name} → {name.strip()}")
            device.name, device.description = name.strip(), description.strip()
            db.commit()
        return lj._equipment_card_redirect(equipment_id)


def seed(db, owner, projects, today, only_ids):
    devices = {d.id: d for d in db.query(_app.EquipmentDB).filter_by(owner_id=owner).filter(_app.EquipmentDB.id.in_(only_ids))}
    for index, run in enumerate(db.query(_app.EquipmentRunDB).filter(
            _app.EquipmentRunDB.equipment_id.in_(devices)).order_by(_app.EquipmentRunDB.started_at)):
        device = devices[run.equipment_id]
        method = "ВЭЖХ" if "хроматограф" in device.name.lower() else "Фотометрия" if "спектро" in device.name.lower() else "Подготовка"
        series = (run.analysis or "").strip()[-1:] or "ABC"[index % 3]
        start(db, device, run, "Образец " + series, "М-0" + str(index % 3+1),
              "C18" if method == "ВЭЖХ" else "", method,
              "Серия " + series + ", " + ("Контроль" if series == "A" else "Сравнение"))
        if run.finished_at:
            record(db, device, run.operator, "Сеанс завершён", run.result, run.finished_at, operator=run.operator)
    for repair in db.query(_app.EquipmentRepairDB).filter(_app.EquipmentRepairDB.equipment_id.in_(devices)):
        incident(db, devices[repair.equipment_id], repair, code="E-12", log="Ошибка запуска. Требуется осмотр.")
