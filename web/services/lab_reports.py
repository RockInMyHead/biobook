"""Project analytics. Observation starts on the first recorded transition, never before import."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from statistics import mean
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Request

from services.column_time import PROJECT_ZONE as MSK

DAY = timedelta(days=1)
DONE = "Выполнено"
ACTIVE = ("В работе", "Проверка")
REPORTS = {
    "flow": ("Agile", "Суммарный поток", "Число задач по колонкам на конец каждого дня. Сегодня показано состояние на момент запроса.", "area"),
    "control": ("Agile", "Диаграмма управления", "Каждая точка — завершённый цикл. Учитываем время в работе и на проверке, без пауз. После повторного открытия начинается новый цикл.", "scatter"),
    "groups": ("Анализ запросов", "Одноуровневая группировка", "Состав задач по выбранному полю на конец периода. Выберите строку, чтобы увидеть задачи группы.", "bar"),
    "pie": ("Анализ запросов", "Круговая диаграмма", "Как распределяются задачи по выбранному полю на конец периода. Доли рассчитаны от всех задач выборки.", "pie"),
    "resolution": ("Анализ запросов", "Время решения", "Среднее календарное время от регистрации до последнего закрытия для задач, завершённых за период и остающихся закрытыми.", "bar"),
    "since": ("Анализ запросов", "Запросы по времени «с момента»", "Число задач по выбранному полю даты. Каждая задача учитывается один раз.", "bar"),
    "recent": ("Анализ запросов", "Недавно созданные запросы", "Сколько задач каждого дня регистрации осталось открытыми и сколько закрыто к концу периода.", "stack"),
    "age": ("Анализ запросов", "Средний возраст открытых задач", "Среднее время с регистрации для задач, открытых на конец каждого дня. Пропуски означают, что открытых задач не было.", "line"),
    "balance": ("Анализ запросов", "Созданные и решённые задачи", "Сравнение новых задач и переходов в «Выполнено». Повторное закрытие учитывается отдельным событием.", "line"),
    "tracking": ("Прогноз и управление", "Отслеживание времени", "Исходная оценка, записанные часы и остаток. Автоматический остаток вычитает все учтённые часы из плана. Ручная оценка имеет приоритет.", "bar"),
    "load": ("Прогноз и управление", "Загруженность пользователей", "Оставшиеся часы по открытым задачам каждого исполнителя. В таблице — разбивка по проектам. Фактически отработанные часы смотрите в разделе «Загрузка».", "bar"),
    "release": ("Прогноз и управление", "Сводка работ над версией", "Открытые задачи, исполнители и остаток по каждой версии. Выберите версию в фильтре для разбора её задач.", "bar"),
}
GROUPS = {"status":"Колонка", "assignee":"Исполнитель", "project":"Проект", "priority":"Приоритет", "category":"Категория", "version":"Версия"}
DATES = {"created":"Регистрация", "changed":"Последний переход", "closed":"Закрытие", "start":"Начало по плану", "due":"Срок по плану"}
PLANNING = {"tracking", "load", "release"}


def import_planning(task, fields):
    # The creation date belongs to Jira. It never backdates a transition.
    value = fields.get("created")
    if isinstance(value, str) and value:
        try:
            created = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            if not created.tzinfo:
                created = created.replace(tzinfo=MSK)
            if 1970 <= created.year and created <= datetime.now(MSK):
                task.jira_created_at = created.astimezone(timezone.utc).isoformat()
        except (ValueError, OverflowError):
            pass  # Older exports may contain localized dates without a timezone.
    for field, attr in (("timeoriginalestimate", "estimate_minutes"), ("timeestimate", "remaining_minutes")):
        seconds = fields.get(field)
        if type(seconds) is int and 0 <= seconds <= 360000000:
            setattr(task, attr, round(seconds / 60))
    for field, attr in (("fixVersions", "release_name"), ("components", "category")):
        items = fields.get(field)
        if isinstance(items, list):
            names = [str(x['name']) for x in items if isinstance(x, dict) and x.get("name")]
            if names:
                setattr(task, attr, ", ".join(names)[:200])
    value = fields.get("priority")
    if isinstance(value, dict) and value.get("name"):
        priority = str(value["name"]).casefold()
        for label, aliases in (("Высокий", ("highest","high","высокий","критический")),
                               ("Средний", ("medium","средний")), ("Низкий", ("low","lowest","низкий"))):
            if priority in aliases:
                task.priority = label


def local(value):
    dt = datetime.fromisoformat(value)
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(MSK)


def hours(seconds):
    return round(seconds / 3600, 3) if seconds is not None else None


def build(tasks, history, work, labels, first, now, report, group, field):
    """History and worklogs are sorted and bounded by the snapshot on entry."""
    days = [first + DAY*i for i in range((now.date()-first).days+1)]
    by_day = defaultdict(Counter)
    ages, resolved, cycles = defaultdict(list), defaultdict(list), []
    cards, rows, links = [], [], []
    def add(values, card=None):
        rows.append(values)
        links.append(card and card["link"])

    for task in tasks:
        events = history.get(task.id, [])
        # A legacy task with no history contributes to today's snapshot only.
        if not events:
            continue
        observed = task.id not in labels.get("synthetic", ())
        first_seen, _ = events[0]
        if first_seen > now:
            continue
        created = min(first_seen, local(task.jira_created_at)) if task.jira_created_at else first_seen
        active_secs = 0
        done_at = None
        for i, (ts, state) in enumerate(events):
            until = events[i+1][0] if i+1 < len(events) else now
            if state in ACTIVE:
                active_secs += max(0, (until-ts).total_seconds())
            if state == DONE and i:
                done_at = ts
                if ts.date() >= first:
                    by_day[ts.date()]["closed"] += 1
                    if active_secs:
                        cycles.append((ts, task.id, hours(active_secs)))
                active_secs = 0
            elif state != DONE:
                done_at = None
            if report in ("flow","age"):
                through = until.date() if i+1 == len(events) else until.date()-DAY
                d = max(ts.date(), first)
                while d <= through:
                    by_day[d][state] += 1
                    if observed and state != DONE and report == "age":
                        end = now if d == now.date() else datetime.combine(d+DAY,time.min,MSK)
                        ages[d].append((end-created).total_seconds()/86400)
                    d += DAY
        last, status = events[-1]
        closed = status == DONE
        if observed and created.date() >= first:
            by_day[created.date()]["created"] += 1
            by_day[created.date()]["resolved" if closed else "open"] += 1
        if done_at and done_at.date() >= first:
            resolved[done_at.date()].append((done_at-created).total_seconds()/86400)
        if report == "since" and (observed or field in ("start", "due")):
            val = {"created":created.date(), "changed":last.date(), "closed":done_at and done_at.date(),
                   "start":task.start_date, "due":task.end_date}[field]
            if val:
                try:
                    by_day[date.fromisoformat(str(val)[:10])]["since"] += 1
                except ValueError:
                    pass
        period, total = work.get(task.id, (0,0))
        initial = task.estimate_minutes
        manual = task.remaining_minutes
        remaining = (0 if closed else manual*60 if manual is not None else
                     max(0, initial*60-total) if initial is not None else None)
        card = {"key": labels["keys"].get(task.id) or task.id[:8], "title":task.title,
                "id":task.id, "link":urlencode({"project":task.project_id, "task":task.id}),
                "project":labels["projects"][task.project_id], "priority":task.priority or "Без приоритета",
                "status":status, "category":task.category or "Без категории", "version":task.release_name or "Без версии",
                "assignee":labels["names"].get(task.assignee,task.assignee) or "Не назначен",
                "start":created.date().isoformat() if observed else "", "closed":done_at.date().isoformat() if done_at else "",
                "period":hours(period), "total":hours(total), "plan":hours(initial*60 if initial is not None else None),
                "left":hours(remaining), "manual":manual is not None and not closed}
        cards.append(card)

    open_cards = [c for c in cards if c["status"] != DONE]
    index = {c["id"]:c for c in cards}
    metrics = [("Задач в выборке", len(cards)), ("Открыто", len(open_cards)),
               ("Закрытий за период", sum(t["closed"] for t in by_day.values())),
               ("Часов за период", round(sum(c["period"] for c in cards),2))]
    chart = {"kind": REPORTS[report][3], "labels":[], "series":[], "unit":"задач"}
    if report == "control":
        headers = ["Дата закрытия", "Ключ", "Задача", "Цикл, ч"]
        for at, tid, length in sorted(cycles):
            card = index[tid]
            add([at.strftime("%Y-%m-%d %H:%M"),card["key"],card["title"],length],card)
        chart.update(labels=[r[1] for r in rows], series=[["Время цикла",[r[3] for r in rows]]], unit="ч")
    elif report in ("groups","pie"):
        counts = Counter(c[group] for c in cards)
        headers = [GROUPS[group],"Задач","Доля, %"]
        for name, count in counts.most_common():
            add([name,count,round(count*100/len(cards),2)])
        chart.update(labels=[r[0] for r in rows],series=[["Задачи",[r[1] for r in rows]]])
    elif report == "tracking":
        headers = ["Ключ","Задача","План, ч","За период, ч","Всего, ч","Остаток, ч","Прогноз, ч","Оценка остатка"]
        for c in cards:
            left = c["left"]
            add([c["key"],c["title"],c["plan"],c["period"],c["total"],left,
                 round(c["total"]+left,3) if left is not None else None,
                 "Вручную" if c["manual"] else "Авто" if left is not None else "Нет оценки"],c)
        names = sorted({c["project"] for c in cards})
        chart.update(labels=names,unit="ч",series=[[label,[
            round(sum(values),2) if (values:=[c[key] for c in cards if c["project"]==name and c[key] is not None]) else None
            for name in names]] for label,key in [("План","plan"),("Факт","total"),("Остаток","left")]])
    elif report in ("load","release"):
        dimension = "assignee" if report=="load" else "version"
        buckets = defaultdict(list)
        headers = (["Исполнитель","Проект","Открыто","Без оценки","Остаток, ч"] if report=="load"
                   else ["Версия","Исполнитель","Ключ","Задача","Проект","Остаток, ч"])
        for c in sorted(open_cards,key=lambda x:(x[dimension],x["assignee"],x["project"])):
            buckets[c[dimension]].append(c)
            if report=="release":
                add([c["version"],c["assignee"],c["key"],c["title"],c["project"],c["left"]],c)
        def subtotal(items):
            values = [c["left"] for c in items if c["left"] is not None]
            return round(sum(values),3) if values else None
        if report=="load":
            for name, items in buckets.items():
                for project in sorted({c["project"] for c in items}):
                    subset = [c for c in items if c["project"]==project]
                    add([name,project,len(subset),sum(c["left"] is None for c in subset),subtotal(subset)])
        chart.update(labels=list(buckets),series=[["Остаток",[subtotal(items) for items in buckets.values()]]],unit="ч")
        cards = open_cards
    else:
        columns = {"flow":list(labels["statuses"]), "recent":["open","resolved"], "age":["age"],
                   "since":["since"], "resolution":["resolution"], "balance":["created","closed"]}[report]
        names = {"open":"Открыты", "resolved":"Закрыты","created":"Создано","closed":"Закрытий",
                 "since":DATES[field],"age":"Средний возраст, дн.","resolution":"Среднее время решения, дн."}
        headers = ["Дата"]+[names.get(k,k) for k in columns]
        for d in days:
            data = by_day[d]
            if report in ("age","resolution"):
                values = (ages if report=="age" else resolved)[d]
                add([d.isoformat(),round(mean(values),3) if values else None,len(values)])
            else:
                add([d.isoformat(),*[data[k] for k in columns]])
        chart.update(labels=[d.strftime("%d.%m") for d in days],
                     series=[[headers[i+1],[r[i+1] for r in rows]] for i in range(len(columns))])
        if report in ("age","resolution"):
            chart["unit"]="дн."
            headers.append("Задач")
    return dict(chart=chart, rows=rows, headings=headers, links=links, cards=cards, metrics=metrics)


def register(lj):
    @lj.app.get("/analytics")
    def analytics(request: Request, project: str="", report: str="flow", start: str="", end: str="",
                  assignee: str="", version: str="", group: str="status", field: str="created",
                  export: str="", db=Depends(lj.get_db)):
        user = lj._active_username(request)
        today = datetime.now(MSK)
        if report not in REPORTS or field not in DATES or group not in GROUPS or export not in ("","csv"):
            raise HTTPException(422, "Неизвестный вид отчёта или фильтр.")
        start, end = lj._date_range(start or (today.date()-29*DAY).isoformat(),
                                     end or today.date().isoformat(), required=True)
        first, last = map(date.fromisoformat, (start,end))
        if last > today.date() or (last-first).days > 365 or first.year < 2:
            raise HTTPException(422,"Выберите до 366 дней включительно, не позднее сегодняшней даты.")
        now = min(today, datetime.combine(last+DAY,time.min,MSK)-timedelta(microseconds=1))
        projects = {p.id:p.name for p in lj._projects_for_user(db,user).order_by(lj.ProjectDB.name)}
        duplicates = Counter(projects.values())
        projects = {pid:(title + " · " + pid[:8] if duplicates[title] > 1 else title) for pid,title in projects.items()}
        if project and project not in projects:
            raise HTTPException(404,"Проект не найден.")
        scope = [project] if project else list(projects)
        task = lj.ProjectTaskDB
        data = db.query(task).filter(task.project_id.in_(scope)).order_by(task.title,task.id).all()
        names = {user:"Я"}
        members = db.query(lj.ProjectMemberDB.username).filter(lj.ProjectMemberDB.project_id.in_(scope))
        for name, display in db.query(lj.UserDB.username,lj.UserDB.display_name).filter(lj.UserDB.username.in_(members)):
            if name!=user and display:
                names[name]=display
        versions = sorted({t.release_name or "Без версии" for t in data})
        authors = {a:names.get(a,a) or "Не назначен" for a in sorted({t.assignee or "" for t in data})}
        selected = [t for t in data if (not assignee or (t.assignee or "__none__")==assignee)
                    and (not version or (t.release_name or "Без версии")==version)]
        ids = {t.id for t in selected}
        events, observed = defaultdict(list), set()
        tr = lj.ProjectTaskTransitionDB
        for item in db.query(tr).filter(tr.project_id.in_(scope)).order_by(tr.id):
            if item.task_id not in ids:
                continue
            observed.add(item.task_id)
            stamp = local(item.changed_at)
            if stamp <= now:
                events[item.task_id].append((stamp,item.to_column))
        for t in selected:
            if t.id not in observed and last == today.date():
                events[t.id].append((now, lj._TASK_STATUSES[lj._board_status(t.status)]))
        for changes in events.values():
            changes.sort(key=lambda e:e[0])
        work = defaultdict(lambda:[0,0])
        w = lj.ProjectWorklogDB
        for tid,day,seconds in db.query(w.task_id,w.worked_on,w.seconds).filter(w.project_id.in_(scope),w.worked_on<=end):
            if tid in ids:
                work[tid][1] += seconds
                if day >= start:
                    work[tid][0] += seconds
        key = lj.JiraTaskLinkDB
        labels = dict(synthetic=ids-observed,projects=projects,names=names,statuses=lj._TASK_STATUSES.values(),
                      keys=dict(db.query(key.task_id,key.issue_key).filter(key.project_id.in_(scope)).all()))
        result = build(selected,events,work,labels,first,now,report,group,field)
        if export:
            return lj._record_csv("lab-"+report+"-"+start+"-"+end+".csv",result["headings"],result["rows"],excel=True)
        query = dict(start=start,end=end,project=project,assignee=assignee,version=version,group=group,field=field)
        options = [(code,info[0],info[1],urlencode(dict(query,report=code))) for code,info in REPORTS.items()]
        response = lj.templates.TemplateResponse(request, "lab_reports.html",dict(
            user=user,active_page="analytics",report=report,params=query,options=options,
            export_query=urlencode(dict(query,report=report,export="csv")),projects=projects,
            versions=versions,authors=authors,groups=GROUPS,dates=DATES,planning=report in PLANNING,
            title=REPORTS[report][1],hint=REPORTS[report][2],today=today.date().isoformat(),**result))
        response.headers["Cache-Control"]="private, no-store"
        return response
