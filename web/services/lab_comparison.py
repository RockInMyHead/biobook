"""Private multi-experiment analysis. All reports recompute the selected journal data."""
import csv
import datetime
import io
import re
import uuid
import zipfile
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path
from urllib.parse import urlencode
from xml.etree import ElementTree

from bs4 import BeautifulSoup
from fastapi import Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response

_MAX_ROWS = 10000
_MAX_BYTES = 2 * 1024**2
_FIELDS = {"title": "Тема", "results": "Результаты", "materials": "Материалы",
           "student": "Автор", "body": "Текст записи", "year": "Год", "goal": "Цель",
           "procedure": "Ход работы", "conclusion": "Выводы"}


def _table(headers, rows):
    def row(tag, values):
        return "<tr>" + "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in values) + "</tr>"
    return "<table><thead>" + row("th", headers) + "</thead><tbody>" + "".join(
        row("td", values) for values in rows) + "</tbody></table>"


def seed(db, owner, projects, today):
    """Provide private editable stage tables. A reference does not consume stock."""
    db.flush()
    reagent = db.query(_lj.ReagentDB).filter_by(
        user_id=owner, name="Стандартный раствор № 1", supplier="ЛабСнаб · демо",
        project=projects[0].name, location="Шкаф 1"
    ).first()
    experiments = []
    for name, values, density in (
        ("Контроль · серия A", ("9,80", "10,00", "10,20"), ("1,010", "1,012", "1,014")),
        ("Образец · серия B", ("10,10", "10,40", "10,70"), ("1,016", "1,019", "1,022")),
        ("Образец · серия C", ("9,40", "9,60", "9,80"), ("1,003", "1,005", "1,007")),
    ):
        exp = _lj.ExperimentDB(id=uuid.uuid4().hex[:16], name=name, user_id=owner,
                               description="Сопоставление серий по концентрации и плотности. Учебные данные.",
                               levels=_lj.lab_report_template_levels(), is_public="false")
        db.add(exp)
        db.flush()
        note = _lj.NodeNotesDB(exp_id=exp.id, node_id="results", notes_html="<h2>Параллельные измерения</h2>" +
                               _table(("Повтор", "Концентрация, мг/л", "Плотность, г/мл"),
                                      zip((1, 2, 3), values, density)))
        if reagent:
            note.notes_html = _lj._resolve_note_reagents(db, owner, "", note.notes_html +
                f'<p><span data-reagent-id="{escape(reagent.id)}"></span></p>',
                note=note, author=owner, restored=False)
        db.add(note)
        experiments.append(exp)
    return experiments


def _catalog(db, user):
    experiments = db.query(_lj.ExperimentDB).filter_by(user_id=user).order_by(
        _lj.ExperimentDB.name, _lj.ExperimentDB.id).all()
    lookup = {e.id: e for e in experiments}
    options, materials = {}, {}
    if not lookup:
        return options
    for note in db.query(_lj.NodeNotesDB).filter(_lj.NodeNotesDB.exp_id.in_(lookup)).order_by(
            _lj.NodeNotesDB.node_id, _lj.NodeNotesDB.id):
        exp = lookup[note.exp_id]
        if not exp.levels or not _lj._find_node(exp, note.node_id):
            continue
        html = note.notes_html or ""
        if "data-reagent-id" not in html and "<table" not in html:
            continue
        soup = BeautifulSoup(html, "html.parser")
        for field in soup.select("span[data-reagent-id]"):
            label = field.get("data-reagent-name") or "Без названия"
            supplier = field.get("data-reagent-supplier") or "поставщик не указан"
            materials.setdefault(exp.id, set()).add(f"{label} · {supplier}")
        title = _lj._find_node(exp, note.node_id).get("title", "Запись")
        for i, table in enumerate(soup.find_all("table", limit=20)):
            key = f"note-{note.id}-{i}"
            options[key] = dict(key=key, exp=exp, table=table, node=note.node_id,
                                label=f"{title} · таблица {i + 1}")
    for file in db.query(_lj.ExperimentFileDB).filter(
            _lj.ExperimentFileDB.exp_id.in_(lookup), _lj.ExperimentFileDB.original_name.ilike("%.csv")
    ).order_by(_lj.ExperimentFileDB.original_name, _lj.ExperimentFileDB.id):
        key = f"csv-{file.id}"
        options[key] = dict(key=key, exp=lookup[file.exp_id], file=file, label=file.original_name)
    for item in options.values():
        item["materials"] = sorted(materials.get(item["exp"].id, ()))
    return dict(sorted(options.items(), key=lambda p: (p[1]["exp"].name, p[1]["exp"].id,
                                                      p[1].get("node") != "results")))


def _rows(item):
    if "file" in item:
        path = _lj._experiment_file_disk_path(item["exp"].id, item["file"])
        if not path:
            raise ValueError("CSV отсутствует на диске.")
        try:
            with Path(path).open("rb") as stream:
                raw = stream.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES:
                raise ValueError("Размер CSV превышает 2 МБ.")
            text = raw.decode("utf-8-sig")
            dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;\t")
            yield from csv.reader(io.StringIO(text, newline=""), dialect, strict=True)
        except (csv.Error, UnicodeError, IndexError, OSError) as exc:
            raise ValueError("Проверьте кодировку UTF-8 и разделители в CSV.") from exc
    else:
        for row in item["table"].find_all("tr"):
            yield [c.get_text(" ", strip=True) for c in row.find_all(("th", "td"), recursive=False)]


def _read(item):
    rows = _rows(item)
    headers = [" ".join(x.split()) for x in next(rows, [])]
    if not headers or len(headers) > 80 or not all(headers) or len(set(headers)) != len(headers):
        raise ValueError("В первой строке нужны разные названия столбцов, до 80 полей.")
    columns = {h: [] for h in headers}
    for line, row in enumerate(rows, 2):
        if line > _MAX_ROWS + 1:
            raise ValueError("Допустимо до 10 000 строк на источник.")
        if len(row) != len(headers):
            raise ValueError(f"Строка {line} — число полей отличается от заголовка.")
        for h, val in zip(headers, row):
            try:
                raw = val.strip().replace(",", ".")
                if len(raw) > 40 or not re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d{1,2})?", raw):
                    raise InvalidOperation
                number = Decimal(raw)
                if number.adjusted() > 15 or number.adjusted() < -12:
                    raise InvalidOperation
            except InvalidOperation:
                number = None
            columns[h].append(number)
    return columns


def _fmt(number):
    if number is None:
        return "—"
    if number and abs(number) < Decimal("0.000001"):
        return f"{number:.4E}".replace(".", ",")
    s = f"{number:.6f}".rstrip("0").rstrip(".")
    return (s if "." in s and len(s.split(".")[1]) > 2 else f"{number:.2f}").replace(".", ",")


def _stats(data, metric):
    series = []
    for item, columns in data:
        values = columns[metric]
        if not values:
            raise ValueError(f'{item["exp"].name} · {item["label"]} — нет измерений.')
        if None in values:
            raise ValueError(f'{item["exp"].name} · {item["label"]} · строка {values.index(None) + 2} — '
                             f'нужно число в столбце «{metric}».')
        n = len(values)
        mean = sum(values) / n
        sd = (sum((v - mean) ** 2 for v in values) / (n - 1)).sqrt() if n > 1 else None
        series.append(dict(**item, n=n, avg=mean, mean=_fmt(mean), sd=_fmt(sd),
                           low=min(values), high=max(values), minimum=_fmt(min(values)), maximum=_fmt(max(values))))
    lo, hi = min(r["low"] for r in series), max(r["high"] for r in series)
    def pct(x):
        return round(float(100 * (x - lo) / (hi - lo)), 4) if hi > lo else 50
    for row in series:
        row.update(left=pct(row["low"]), width=pct(row["high"]) - pct(row["low"]),
                   center=pct(row["avg"]), delta=_fmt(row["avg"] - series[0]["avg"]))
    return series, _fmt(lo), _fmt(hi)


def _docx_text(raw):
    """Extract only the document body. Leave media, links, macros and styles behind."""
    if len(raw) > _MAX_BYTES:
        raise ValueError("Размер DOCX превышает 2 МБ.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as doc:
            if "word/document.xml" not in doc.namelist():
                raise ValueError("В документе отсутствует основное содержимое.")
            with doc.open("word/document.xml") as source:
                xml = source.read(_MAX_BYTES + 1)
        if len(xml) > _MAX_BYTES or b"<!DOCTYPE" in xml or b"\x00" in xml:
            raise ValueError("Документ слишком сложный. Выберите простой бланк DOCX.")
        root = ElementTree.fromstring(xml.decode("utf-8-sig"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, UnicodeError, RuntimeError, OSError) as exc:
        raise ValueError("Не удалось открыть DOCX. Проверьте файл и защиту паролем.") from exc
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = root.find(ns + "body")
    if body is None:
        raise ValueError("Нет содержимого DOCX.")
    def text(node):
        return "".join(t.text or "" for t in node.iter(ns + "t")).strip()
    blocks = []
    for node in body:
        if node.tag == ns + "p" and text(node):
            blocks.append(f"<p>{escape(text(node))}</p>")
        if node.tag == ns + "tbl":
            rows = [[text(c) for c in r.findall(ns + "tc")] for r in node.findall(ns + "tr")]
            if rows and rows[0]:
                if len(rows) > 100 or max(map(len, rows)) > 12:
                    raise ValueError("Таблица бланка больше 100 строк или 12 столбцов.")
                blocks.append(_table(rows[0], rows[1:]))
    html = "".join(blocks)
    if not html or len(html) > 80000:
        raise ValueError("Нужен непустой бланк до 80 000 символов.")
    for key, label in _FIELDS.items():
        html = html.replace("{{" + key + "}}", _lj._tpl_field(key, label))
    return html


def _report(db, user, series, metric, template_id, extra):
    selected = None
    if template_id:
        selected = db.query(_lj.ExportTemplateDB).filter_by(
            id=template_id, user_id=user, kind="docx").first()
        if not selected:
            raise HTTPException(404, "Шаблон не найден.")
    title = f"Сравнение серий · {metric}"
    account = db.get(_lj.UserDB, user)
    author = account.display_name or user
    today = datetime.date.today()
    summary = _table(("Серия", "n", "Среднее", "s", "Мин.", "Макс.", "Δ"),
                     [(s["exp"].name, s["n"], s["mean"], s["sd"], s["minimum"],
                       s["maximum"], s["delta"]) for s in series])
    details = _table(("Эксперимент", "Источник", "Реактив и поставщик"), [
        (s["exp"].name, s["label"], "; ".join(s["materials"]) or "—") for s in series])
    if extra:
        details += "<p>Дополнительно из справочника — " + escape(extra) + "</p>"
    summary += "<p>s — выборочное стандартное отклонение. Δ — разница средних относительно первой серии.</p>"
    html = ""
    if selected:
        # Keep template text, headings and tables. Never hand arbitrary media URLs to the renderer.
        soup = BeautifulSoup((selected.html or "")[:100000], "html.parser")
        fill = {"title": title, "student": author, "year": str(today.year),
                "goal": f"Сравнить показатель «{metric}» по экспериментам.",
                "procedure": "Среднее арифметическое и выборочное стандартное отклонение по повторам.",
                "conclusion": "Минимальное среднее — " + min(series, key=lambda x: x["avg"])["mean"] +
                              ", максимальное — " + max(series, key=lambda x: x["avg"])["mean"] + "."}
        for node in soup.select("span[data-field]"):
            field = node.get("data-field")
            if field in ("body", "results", "materials"):
                node.replace_with("[[materials]]" if field == "materials" else "[[results]]")
            else:
                node.replace_with(fill.get(field, "__________"))
        for node in soup.find_all(True):
            if node.name not in {"h1", "h2", "h3", "h4", "p", "table", "thead", "tbody", "tr", "td",
                                 "th", "br", "b", "strong", "em", "i", "ul", "ol", "li", "div"}:
                node.unwrap()
            else:
                node.attrs.clear()
        if len(soup.select("td, th")) > 1000 or len(soup.find_all(True)) > 2500:
            raise HTTPException(422, "Выберите более короткий бланк.")
        html = str(soup)
    for token, heading, content in (("[[results]]", "Сводка измерений", summary),
                                     ("[[materials]]", "Источники и материалы", details)):
        if token in html and not re.search(r"<t[dh][^>]*>[^<]*" + re.escape(token), html):
            html = html.replace(token, content, 1).replace(token, "")
        else:
            html = html.replace(token, "См. " + heading.lower()) + f"<h2>{heading}</h2>" + content
    binary = _lj._build_docx_bytes(dict(title=title, author=author, date=today.strftime("%d.%m.%Y"),
                                         html=html, media=set()))
    return Response(binary, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": 'attachment; filename="lab-comparison.docx"',
                             "Cache-Control": "private, no-store"})


def register(lj):
    global _lj
    _lj = lj

    @lj.app.post("/lab-comparison/template")
    def upload_template(request: Request, file: UploadFile = File(...), db=Depends(lj.get_db)):
        username = lj._active_username(request)
        params = {"user": username}
        try:
            if not (file.filename or "").lower().endswith(".docx"):
                raise ValueError("Поддерживаются только файлы DOCX.")
            html = _docx_text(file.file.read(_MAX_BYTES + 1))
            template = lj.ExportTemplateDB(user_id=username, kind="docx", html=html,
                                           name=Path(file.filename).stem[:120] or "Бланк")
            db.add(template)
            db.flush()
            params.update(template=template.id, imported="1")
            db.commit()
        except ValueError as exc:
            params["error"] = str(exc)
        return RedirectResponse(lj.BASE_PATH + "/lab-comparison?" + urlencode(params), status_code=303)

    @lj.app.get("/lab-comparison")
    def compare(request: Request, metric: str = "", template: str = "", format: str = "", reagent: str = "",
                db=Depends(lj.get_db)):
        user = lj._active_username(request)
        inventory = {item.id: f"{item.name} · {item.supplier or 'поставщик не указан'}"
                     for item in db.query(lj.ReagentDB).filter_by(user_id=user).order_by(lj.ReagentDB.name)}
        if reagent and reagent not in inventory:
            raise HTTPException(404, "Реактив не найден.")
        extra = inventory.get(reagent, "")
        options = _catalog(db, user)
        ids = request.query_params.getlist("source")
        if not ids and "choose" not in request.query_params:
            seen = set()
            for key, option in options.items():
                if option["exp"].id not in seen and len(seen) < 3:
                    seen.add(option["exp"].id)
                    ids.append(key)
        if any(key not in options for key in ids):
            raise HTTPException(404, "Источник не найден.")
        templates = db.query(lj.ExportTemplateDB).filter_by(user_id=user, kind="docx").order_by(
            lj.ExportTemplateDB.updated_at.desc()).all()
        error = request.query_params.get("error", "")[:180]
        metrics, series, lo, hi = [], [], "", ""
        if options:
            try:
                if not 2 <= len(ids) <= 8:
                    raise ValueError("Выберите от двух до восьми источников.")
                if len({options[k]["exp"].id for k in ids}) < len(ids):
                    raise ValueError("Выберите по одному источнику из каждого эксперимента.")
                data = []
                for key in ids:
                    item = options[key]
                    try:
                        data.append((item, _read(item)))
                    except ValueError as exc:
                        raise ValueError(f'{item["exp"].name} · {item["label"]} — {exc}') from exc
                metrics = [h for h in data[0][1] if h.lower() not in
                           {"повтор", "номер", "№", "id", "n", "replicate"} and all(h in cols for _, cols in data)
                           and any(any(v is not None for v in cols[h]) for _, cols in data)]
                if not metrics:
                    raise ValueError("Нет общих числовых столбцов. Сверьте названия и единицы в первой строке.")
                if not metric:
                    metric = metrics[0]
                if metric not in metrics:
                    raise ValueError("Выберите общий столбец для новых источников.")
                series, lo, hi = _stats(data, metric)
            except ValueError as exc:
                error = error or str(exc)
        if format:
            if not series:
                raise HTTPException(422, error or "Нет измерений.")
            if format == "csv":
                rows = [(s["exp"].name, s["label"], metric, s["n"], s["mean"], s["sd"], s["minimum"],
                         s["maximum"], s["delta"], "; ".join(s["materials"]), extra)
                        for s in series]
                return lj._record_csv("lab-comparison.csv", ("Эксперимент", "Источник", "Показатель", "Повторы",
                    "Среднее", "Выборочное стандартное отклонение", "Минимум", "Максимум", "Δ", "Реактив и поставщик", "Дополнительно из справочника"),
                    rows, excel=True)
            if format == "docx":
                return _report(db, user, series, metric, template, extra)
            raise HTTPException(422, "Выберите CSV или DOCX.")
        context = dict(user=user, active_page="dashboard", options=options, ids=ids, metric=metric,
                       metrics=metrics, series=series, lo=lo, hi=hi, template=template, templates_list=templates,
                       error=error, imported=request.query_params.get("imported") == "1",
                       inventory=inventory, reagent=reagent, total=sum(r["n"] for r in series))
        return lj.templates.TemplateResponse(request, "lab_comparison.html", context,
                                             headers={"Cache-Control": "private, no-store"})
