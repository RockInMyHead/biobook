"""Private, fictional fixture for an individual guest. No real user memberships or outbound sync."""
from datetime import datetime, time, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo
from services import lab_schedule, lab_comparison, equipment_urs

ZONE = ZoneInfo("Europe/Moscow")


def populate(lj, db, owner):
    user = db.get(lj.UserDB, owner)
    if not lj.DEMO_MODE or not user or user.auth_provider != "demo" or user.demo_examples:
        return
    user.demo_examples = 1
    today = datetime.now(ZONE).date()
    def day(delta):
        return (today + timedelta(days=delta)).isoformat()

    def stamp(delta, hour=9):
        return datetime.combine(today+timedelta(days=delta), time(hour), ZONE)

    projects = [lj.ProjectDB(id=uuid4().hex, user_id=owner, name=name,
                            description="Демонстрационные данные · " + desc, end_date=day(23))
                for name, desc in (("Анализ образцов", "Сравнение трёх серий и проверка результатов"),
                                   ("Контроль качества", "Контрольные измерения и работа с оборудованием"))]
    db.add_all(projects)
    items = [lj.EquipmentDB(id=uuid4().hex, owner_id=owner, name=name,
                            status="maintenance" if i == 2 else "available", created_at=stamp(-60).isoformat())
             for i, name in enumerate(("Спектрофотометр СФ-01", "Хроматограф ВЭЖХ-02", "Центрифуга Ц-03"))]
    db.add_all(items)
    db.add(lj.ReagentDB(id=uuid4().hex, user_id=owner, name="Стандартный раствор № 1",
                        supplier="ЛабСнаб · демо", amount="100", min_amount="10", unit="мл",
                        location="Шкаф 1", project=projects[0].name))
    db.add(lj.ConsumableDB(id=uuid4().hex, user_id=owner, name="Кюветы одноразовые", amount="50", unit="шт"))
    db.flush()
    for i, item in enumerate(items):
        for k in range(3):
            start = stamp(-2-k*3-i, 9+i)
            length = 3600 + i*900 + k*1800
            db.add(lj.EquipmentRunDB(equipment_id=item.id, operator=owner, analysis="Серия " + "ABC"[k],
                    started_at=start.isoformat(), finished_at=(start+timedelta(seconds=length)).isoformat(),
                    duration_seconds=length, result="Завершено"))
        if i < 2:
            db.add(lj.EquipmentBookingDB(equipment_id=item.id, user_id=owner, start_date=day(1),
                                         end_date=day(2), status="approved"))
    db.add(lj.EquipmentRepairDB(equipment_id=items[2].id, reported_by=owner, assignee=owner,
                                created_at=stamp(-1).isoformat(), description="Проверить датчик крышки"))
    db.flush()
    experiments = lab_comparison.seed(db, owner, projects, today)
    db.flush()
    people = [owner, "Анна Орлова", "Илья Миронов", "Лев Волков"]
    # Times below are relative to the day of opening the demo. No future transitions.
    tasks = [
        ("Проверить результаты серии А", -9, [(2,1),(4,2),(6,1),(7,3)]),
        ("Сравнить три серии", -5, [(1,1)]),
        ("Сверить журнал прибора", -11, [(1,1),(4,3),(5,4),(8,1)]),
        ("Согласовать форму протокола", -8, [(2,1),(6,2)]),
        ("Проверить запас расходников", -3, []),
        ("Обновить шаблон отчёта", -2, []),
        ("Согласовать график работ", -34, [(1,1),(3,3),(6,4)]),
        ("Зарегистрировать образцы", -24, [(1,1),(3,4)]),
        ("Проверить записи серии B", -19, [(3,1),(5,3),(7,4)]),
        ("Сверить расход по журналу", -17, [(1,1),(2,2),(3,1),(7,4)]),
        ("Оформить результаты серии C", -12, [(2,1),(3,3),(6,4)]),
        ("Проверить единицы измерения", -6, [(1,1),(2,3),(4,4)]),
        ("Обновить реестр оборудования", -33, [(9,1),(20,2)]),
        ("Назначить повторную проверку", -4, [(1,1),(3,3)]),
        ("Проверить комплектность отчёта", -7, [(1,1),(2,4),(3,1),(5,4)]),
    ]
    for idx, project in enumerate(projects):
        for n, (title, offset, steps) in enumerate(tasks[:15 if idx == 0 else 10]):
            offset -= idx*2
            who = people[(n+idx) % 4] if n != 5 else ""
            flow = [(0,0)] + steps
            state = flow[-1][1]
            task = lj.ProjectTaskDB(id=uuid4().hex, project_id=project.id, title=title,
                assignee=who, created_by=owner, created_at=stamp(offset).isoformat(),
                start_date=day(offset), end_date=day(offset+flow[-1][0]+1 if state==4 else (n+1 if n!=3 else -1)),
                priority=("Высокий","Средний","Средний","Низкий")[n%4],
                status=list(lj._TASK_STATUSES)[state], release_name=("Серия 01","Серия 02")[n%2],
                category=("Измерения","Документы","Оборудование")[n%3],
                estimate_minutes=(None if n==5 else 60*(4+n%6)),
                experiment_ref=experiments[n%3].id if idx==0 else "",
                instrument_ref=items[n%2].id)
            db.add(task)
            db.flush()
            db.add(lj.JiraTaskLinkDB(task_id=task.id, project_id=project.id,
                                     issue_key=("LAB" if idx==0 else "QC")+"-"+str(101+n)))
            previous = None
            for delta, column in flow:
                label = list(lj._TASK_STATUSES.values())[column]
                at = stamp(offset+delta, 9+column).astimezone(timezone.utc)
                db.add(lj.ProjectTaskTransitionDB(project_id=project.id, task_id=task.id,
                    actor=who or owner, changed_at=at.isoformat(), from_column=previous,
                    to_column=label, source="demo"))
                previous = label
                if column == 1:
                    db.add(lj.ProjectWorklogDB(project_id=project.id, task_id=task.id, author=who,
                        worked_on=day(offset+delta), seconds=(60+30*(n%5))*60, description=title))
    db.flush()
    lab_schedule.seed(db, owner, projects, today)
    equipment_urs.seed(db, owner, projects, today, [item.id for item in items])
