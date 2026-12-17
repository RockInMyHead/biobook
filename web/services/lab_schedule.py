"""Cross-project planning and employee time. Schedule entries never create worklogs."""
import calendar
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from urllib.parse import quote, urlencode
from uuid import uuid4

from fastapi import Depends, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import Column, ForeignKey, String, func, or_
from sqlalchemy.orm import Session

from services.column_time import PROJECT_ZONE


MONTHS = ('Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
          'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь')
DAY = timedelta(days=1)


def seed(db, owner, projects, today):
    if not projects:
        return
    staff = ('Анна Орлова', 'Илья Миронов', 'Лев Волков')
    for n in range(-9, 13):
        day = today + n * DAY
        if day.weekday() < 5 or not n:
            db.add(LabShiftDB(project_id=projects[n % len(projects)].id,
                              person=staff[n % 3], day=day.isoformat(),
                              start='09:00' if n % 2 else '12:00',
                              end='17:00' if n % 2 else '20:00'))


def _month(value):
    try:
        first = date.fromisoformat(value + "-01")
        if first.year < 2 or first.year > 9998:
            raise ValueError
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    except ValueError:
        raise HTTPException(422, 'Укажите месяц в формате ГГГГ-ММ.') from None
    return first, last


def _moment(value):
    moment = datetime.fromisoformat(value)
    return moment.astimezone(PROJECT_ZONE) if moment.tzinfo else moment.replace(tzinfo=PROJECT_ZONE)


def _events(lj, db, user, projects, first, last, now):
    left, right = first.isoformat(), last.isoformat()
    # Equipment is shared through accepted friendships, independently of project membership.
    F, E = lj.FriendDB, lj.EquipmentDB
    friends = db.query(F).filter(F.status == 'accepted', or_(F.user_id == user, F.friend_id == user))
    owners = {user} | {f.user_id if f.friend_id == user else f.friend_id for f in friends}
    equipment = {e.id: e for e in db.query(E).filter(E.owner_id.in_(owners))}
    events = []
    task, link = lj.ProjectTaskDB, lj.JiraTaskLinkDB
    rows = db.query(task, link.issue_key).outerjoin(
        link, (link.task_id == task.id) & (link.project_id == task.project_id)
    ).filter(task.project_id.in_(projects),
             or_(task.start_date <= right, task.start_date.is_(None)),
             or_(task.end_date >= left, task.start_date >= left))
    for item, key in rows:
        start, end = item.start_date or item.end_date, item.end_date or item.start_date
        if not start or start > right or end < left:
            continue
        instrument = equipment.get(item.instrument_ref)
        events.append(dict(kind='task', title=item.title, key=key, start=start, end=end,
                           device=instrument.id if instrument else None, instrument=instrument.name if instrument else '',
                           person=item.assignee, project=projects[item.project_id],
                           status=lj._TASK_STATUSES[lj._board_status(item.status)],
                           url=lj.BASE_PATH + '/projects?' + urlencode(dict(project=item.project_id, task=item.id))))
    for shift in db.query(LabShiftDB).filter(LabShiftDB.project_id.in_(projects),
                                             LabShiftDB.day.between(left, right)):
        events.append(dict(kind='shift', title='Смена', person=shift.person, shift=shift.id,
                           start=shift.day, end=shift.day, project=projects[shift.project_id],
                           pid=shift.project_id, hours=shift.start + '–' + shift.end))

    owned = {key for key, e in equipment.items() if e.owner_id == user}
    booking, run, repair = lj.EquipmentBookingDB, lj.EquipmentRunDB, lj.EquipmentRepairDB
    plan = {'approved': 'Подтверждена', 'pending': 'На согласовании', 'completed': 'Завершена'}

    def add(kind, eid, **data):
        events.append(dict(kind=kind, title=equipment[eid].name, device=eid,
                           url=lj.BASE_PATH + '/inventory/equipment/' + quote(eid, safe=''), **data))

    for row in db.query(booking).filter(booking.equipment_id.in_(equipment), booking.status.in_(plan),
                                        booking.start_date <= right, booking.end_date >= left):
        visible = row.equipment_id in owned or row.user_id == user
        add('booking', row.equipment_id, person=row.user_id if visible else '',
            start=row.start_date, end=row.end_date, status=plan[row.status])
    start_of_month = datetime.combine(first, time.min, PROJECT_ZONE)
    next_month = datetime.combine(last + DAY, time.min, PROJECT_ZONE)
    for model, begin, finish, person, kind in (
        (run, run.started_at, run.finished_at, run.operator, 'run'),
        (repair, repair.created_at, repair.resolved_at, repair.assignee, 'repair')
    ):
        query = db.query(model).filter(
            model.equipment_id.in_(equipment), begin < (last + DAY).isoformat(),
            or_(finish.is_(None), finish >= left),
            or_(model.equipment_id.in_(owned), finish.is_(None), person == user))
        for row in query:
            t0 = _moment(getattr(row, begin.key))
            finished = getattr(row, finish.key)
            t1 = _moment(finished) if finished else now
            if t0 >= next_month or t1 <= start_of_month:
                continue
            seconds = max(0, int((min(t1, next_month) - max(t0, start_of_month)).total_seconds()))
            end_date = (max(t0, t1 - timedelta(microseconds=1)) if finished else t1).date()
            clock = '%H:%M' if t0.date() == t1.date() else '%d.%m %H:%M'
            text = t0.strftime(clock) + '–' + (t1.strftime(clock) if finished else 'сейчас')
            # Redact at the source: both the JSON payload and the employee filter use these fields.
            actor = getattr(row, person.key)
            visible = row.equipment_id in owned or actor == user
            status = row.analysis if kind == 'run' else row.description
            if not visible:
                status = 'Занято' if kind == 'run' else 'На ремонте'
            add(kind, row.equipment_id, person=actor if visible else '', start=t0.date().isoformat(),
                end=end_date.isoformat(), hours=text, seconds=seconds, status=status)
    priority = {'repair': 0, 'shift': 1, 'booking': 2, 'run': 3, 'task': 4}
    events.sort(key=lambda e: (priority[e['kind']], e.get('hours', ''), e['title']))
    return events, {key: e.name for key, e in equipment.items()}


def _tempo(lj, db, projects, start, end, author, norm, group):
    start, end = lj._date_range(start, end, required=True)
    first, last = map(date.fromisoformat, (start, end))
    days = (last - first).days + 1
    workdays = days // 7 * 5 + sum((first.weekday() + n) % 7 < 5 for n in range(days % 7))
    daily_seconds = round(norm * 3600)
    L, T = lj.ProjectWorklogDB, lj.ProjectTaskDB
    records = db.query(L.project_id, L.author, func.sum(L.seconds)).join(
        T, (L.task_id == T.id) & (L.project_id == T.project_id)
    ).filter(L.project_id.in_(projects), L.worked_on.between(start, end)).group_by(L.project_id, L.author).all()
    authors = sorted({a for _, a, _ in records} | ({author} if author else set()), key=str.casefold)
    totals = defaultdict(int)
    sections = defaultdict(list)

    def metrics(seconds, count=1):
        cap = workdays * daily_seconds * count
        return dict(hours=round(seconds / 3600, 2), norm=round(cap / 3600, 2),
                    percent=round(seconds * 100 / cap, 1) if cap else None)

    for pid, who, seconds in records:
        if author and who != author:
            continue
        totals[who] += seconds
        key = pid if group == 'project' else who
        sections[key].append(dict(project=projects[pid], pid=pid, author=who, seconds=seconds,
                                  label=who if group == 'project' else projects[pid], **metrics(seconds)))
    groups = []
    for key, entries in sections.items():
        seconds = sum(e['seconds'] for e in entries)
        groups.append(dict(name=projects[key] if group == 'project' else key,
                           rows=sorted(entries, key=lambda e: -e['seconds']),
                           **metrics(seconds, len(entries) if group == 'project' else 1)))
    # An employee working on two projects contributes one capacity to the grand total.
    return dict(groups=sorted(groups, key=lambda g: -g['hours']), authors=authors,
                workdays=workdays, count=len(totals), total=metrics(sum(totals.values()), len(totals)),
                overloaded=sum(s > workdays * daily_seconds for s in totals.values()) if workdays else None)


def register(lj):
    global LabShiftDB

    class LabShiftDB(lj.Base):
        __tablename__ = "lab_shifts"
        id = Column(String, primary_key=True, default=lambda: uuid4().hex)
        project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
        person = Column(String, nullable=False)
        day = Column(String, nullable=False)
        start = Column(String, nullable=False)
        end = Column(String, nullable=False)

    lj.LabShiftDB = LabShiftDB
    LabShiftDB.__table__.create(lj.engine, checkfirst=True)

    @lj.app.get('/lab-schedule')
    def lab_schedule(request: Request, tab: str = 'calendar', month: str = '', project: str = '',
                     start: str = '', end: str = '', author: str = '', group: str = 'project',
                     norm: float = Query(8, ge=0.25, le=24), export: str = '', db: Session = Depends(lj.get_db)):
        user = lj._active_username(request)
        now = lj._operation_timestamp()
        today = now.date()
        projects = lj._projects_for_user(db, user).order_by(lj.ProjectDB.name).all()
        names = {p.id: p.name for p in projects}
        if project and project not in names:
            raise HTTPException(404, "Проект не найден.")
        selected = {project: names[project]} if project else names
        ctx = dict(user=user, active_page='projects', projects=names, project=project, tab=tab,
                   today=today.isoformat(), owned={p.id: p.name for p in projects if p.user_id == user})
        if tab == 'tempo':
            start = start or (today - 29 * DAY).isoformat()
            end = end or today.isoformat()
            group = 'project' if group == 'project' else 'author'
            result = _tempo(lj, db, selected, start, end, author, norm, group)
            if export == 'csv':
                def csv_rows():
                    for section in result['groups']:
                        for row in section['rows']:
                            yield (start, end, row['project'], row['author'], row['seconds'], row['hours'],
                                   row['norm'], row['percent'])
                    total = result['total']
                    yield (start, end, 'Всего', '', sum(e['seconds'] for g in result['groups'] for e in g['rows']),
                           total['hours'], total['norm'], total['percent'])
                return lj._record_csv('tempo-' + start + '-' + end + '.csv',
                                      ('С', 'По', 'Проект', 'Сотрудник', 'Секунды', 'Часы', 'Норма, ч', 'Загрузка, %'),
                                      csv_rows(), excel=True)
            ctx.update(result, start=start, end=end, norm=norm, author=author, group=group)
        else:
            first, last = _month(month or today.strftime('%Y-%m'))
            events, devices = _events(lj, db, user, selected, first, last, now)
            ctx.update(tab='calendar', events=events, devices=devices, month=first.strftime('%Y-%m'),
                       title=MONTHS[first.month - 1] + ' ' + str(first.year),
                       prev=(first - DAY).strftime('%Y-%m'), next=(last + DAY).strftime('%Y-%m'),
                       weeks=calendar.Calendar().monthdayscalendar(first.year, first.month),
                       people=sorted({e['person'] for e in events if e['person']}, key=str.casefold))
        return lj.templates.TemplateResponse(request, 'lab_schedule.html', ctx,
                                             headers={'Cache-Control': 'private, no-store'})

    @lj.app.post('/lab-schedule/shifts')
    def edit_shift(request: Request, project: str = Form(...), day: str = Form(...),
                   person: str = Form(..., max_length=128), start: str = Form(...), end: str = Form(...),
                   shift: str = Form(''), delete: bool = Form(False), db: Session = Depends(lj.get_db)):
        lj._require_project(db, request, project, owner_only=True)
        item = db.query(LabShiftDB).filter_by(id=shift, project_id=project).first() if shift else None
        if shift and not item:
            raise HTTPException(404, "Смена не найдена.")
        if delete and not item:
            raise HTTPException(404, "Смена не найдена.")
        if delete:
            day = item.day
            db.delete(item)
        else:
            lj._date_range(day, day, required=True)
            _month(day[:7])
            try:
                if not person.strip() or start >= end or not all(len(t) == 5 and t[2] == ':' for t in (start, end)):
                    raise ValueError
                time.fromisoformat(start)
                time.fromisoformat(end)
            except ValueError:
                raise HTTPException(422, 'Укажите сотрудника и время начала и окончания одной смены в пределах дня.') from None
            if not item:
                item = LabShiftDB(project_id=project)
                db.add(item)
            item.day, item.person, item.start, item.end = day, person.strip(), start, end
        db.commit()
        return RedirectResponse(lj.BASE_PATH + '/lab-schedule?month=' + day[:7] + '#' + day, status_code=303)
