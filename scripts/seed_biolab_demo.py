"""Load a synthetic, offline demonstration into a dedicated local BioLab account."""

import base64
import contextlib
from datetime import date, timedelta
from html import escape
import inspect
import io
import json
import math
import os
from pathlib import Path
import secrets
from statistics import mean, stdev
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
OWNER = "biolab-demo"
EXPERIMENT = "demo-colorimetry"
PROJECT = "demo-analysis"
DEMO_EMAIL = "biolab-demo@example.test"
PROVISION_MARKER = "biolab_demo_account_v1"
TEAM = {
    OWNER: "Вера Орлова",
    "demo-analyst": "Михаил Сергеев",
    "demo-reviewer": "Анна Белова",
    "demo-technician": "Даниил Волков",
}
STANDARDS = {
    0: (0.018, 0.021, 0.019),
    2: (0.127, 0.130, 0.132),
    4: (0.242, 0.246, 0.240),
    6: (0.349, 0.354, 0.352),
    8: (0.464, 0.461, 0.468),
    10: (0.572, 0.578, 0.576),
    12: (0.689, 0.684, 0.687),
}
SAMPLES = {
    "A-01": (1, (0.306, 0.311, 0.308)),
    "A-02": (2, (0.421, 0.417, 0.423)),
    "B-01": (2, (0.512, 0.516, 0.509)),
    "B-02": (3, (0.384, 0.389, 0.385)),
    "C-01": (1, (0.280, 0.284, 0.282)),
    "C-02": (2, (0.365, 0.371, 0.368)),
}


def calibration():
    points = [(x, y) for x, readings in STANDARDS.items() for y in readings]
    xbar = mean(x for x, _ in points)
    ybar = mean(y for _, y in points)
    slope = sum((x - xbar) * (y - ybar) for x, y in points) / sum((x - xbar) ** 2 for x, _ in points)
    intercept = ybar - slope * xbar
    residuals = [y - (slope * x + intercept) for x, y in points]
    rss = sum(r ** 2 for r in residuals)
    r2 = 1 - rss / sum((y - ybar) ** 2 for _, y in points)
    return points, slope, intercept, residuals, math.sqrt(rss / (len(points) - 2)), r2


def display(value):
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def table(headers, rows):
    cells = lambda row, tag: "".join(f"<{tag}>{escape(display(value))}</{tag}>" for value in row)
    return "<table><thead><tr>" + cells(headers, "th") + "</tr></thead><tbody>" + "".join(
        "<tr>" + cells(row, "td") + "</tr>" for row in rows
    ) + "</tbody></table>"


def chart(points, slope, intercept):
    from matplotlib.figure import Figure

    figure = Figure(figsize=(7, 3.4), layout="constrained")
    axes = figure.subplots()
    axes.scatter(*zip(*points), color="#087e8b", s=24, label="Синтетические замеры")
    axes.plot([0, 12], [intercept, intercept + 12 * slope], label="Линейная модель", color="#264653")
    axes.set(xlabel="Концентрация, мг/л", ylabel="Оптическая плотность", xlim=(-0.4, 12.4))
    axes.grid(alpha=0.15)
    axes.legend(loc="upper left")
    image = io.BytesIO()
    figure.savefig(image, format="png", dpi=115)
    encoded = base64.b64encode(image.getvalue()).decode("ascii")
    return f'<p><img src="data:image/png;base64,{encoded}" alt="График градуировки пищевого красителя"></p>'


def demonstration_photo(web_dir):
    from PIL import Image

    image = io.BytesIO()
    with Image.open(web_dir / "static" / "pricing-lab-atmosphere.jpg") as original:
        original.thumbnail((850, 500))
        original.convert("RGB").save(image, format="JPEG", quality=80)
    encoded = base64.b64encode(image.getvalue()).decode("ascii")
    return f'<p><img src="data:image/jpeg;base64,{encoded}" alt="Иллюстративное фото лаборатории BioLab"></p>'


def experiment_stages(web_dir):
    points, slope, intercept, residuals, sigma, r2 = calibration()
    standards = [(x, *readings, mean(readings), stdev(readings)) for x, readings in STANDARDS.items()]
    samples = [(name, factor, *readings, mean(readings)) for name, (factor, readings) in SAMPLES.items()]
    estimates = {
        name: (factor, (mean(readings) - intercept) / slope, stdev(readings), mean(readings))
        for name, (factor, readings) in SAMPLES.items()
    }
    results = [(name, factor, diluted, diluted * factor, 100 * std / average)
               for name, (factor, diluted, std, average) in estimates.items()]
    blank = [y for _, y in points[:3]]
    limits = (3.3 * stdev(blank) / slope, 10 * stdev(blank) / slope)
    spikes = [(name, delta, observed, 100 * observed / delta)
              for name, delta, observed in (("A-01", 2.0, 1.96), ("B-02", 3.0, 3.08), ("C-02", 2.5, 2.47))]
    return [
        ("scope", "Цель и критерии", "<p>Синтетический набор для демонстрации обработки данных. "
         "Цель — оценить концентрацию пищевого красителя в шести образцах и показать контроль качества.</p>"
         "<ul><li>Линейность R² ≥ 0,995.</li><li>Повторяемость RSD ≤ 2%.</li>"
         "<li>Восстановление добавки от 95 до 105%.</li></ul>"),
        ("design", "План измерений", "<p>Семь уровней градуировки и шесть образцов, по три значения для каждого. "
         "Всего 39 синтетических показаний. Нулевой уровень используется для оценки фона.</p>"
         + table(("Серия", "Уровней или проб", "Показаний"), [("Градуировка", 7, 21), ("Образцы", 6, 18)])
         + demonstration_photo(web_dir)),
        ("standards", "Исходные данные градуировки", table(
            ("мг/л", "1", "2", "3", "Среднее", "SD"), standards)),
        ("samples", "Исходные данные образцов", table(
            ("Образец", "Разведение", "1", "2", "3", "Среднее"), samples)),
        ("blank", "Фон нулевой пробы",
         f"<p>Средний сигнал {mean(blank):.5f}, выборочное SD {stdev(blank):.5f}. "
         "Свободный член модели учитывает фон. Повторное вычитание фона не применяется.</p>"),
        ("calibration", "Линейная градуировка",
         f"<p>МНК по {len(points)} показаниям. A = {slope:.6f} × C + {intercept:.6f}. "
         f"R² = {r2:.6f}, стандартное отклонение остатков {sigma:.6f}.</p>" + chart(points, slope, intercept)),
        ("residuals", "Проверка остатков", "<p>Остаток = измеренный сигнал − расчётный сигнал.</p>"
         + table(("мг/л", "Остаток 1", "Остаток 2", "Остаток 3"),
                 [(x, *residuals[3 * i:3 * i + 3]) for i, x in enumerate(STANDARDS)])),
        ("concentrations", "Концентрации и поправка на разведение",
         "<p>C исходная = (средний сигнал − свободный член) / наклон × коэффициент разведения.</p>"
         + table(("Образец", "Коэффициент", "До поправки, мг/л", "Итог, мг/л", "RSD, %"), results)),
        ("repeatability", "Повторяемость и диапазон среднего",
         "<p>Интервал описывает только разброс трёх повторов. "
         "Полная неопределённость градуировки в него не входит.</p>"
         + table(("Образец", "SD сигнала", "Среднее ± 95% в мг/л"), [
             (name, std, f"{factor * diluted:.3f} ± {4.303 * factor * std / (math.sqrt(3) * slope):.3f}")
             for name, (factor, diluted, std, _) in estimates.items()])),
        ("limits", "Предел обнаружения и количественного определения",
         f"<p>По разбросу нулевой пробы LOD = 3,3 × SD / наклон = {limits[0]:.4f} мг/л, "
         f"LOQ = 10 × SD / наклон = {limits[1]:.4f} мг/л. Это учебная оценка по трём наблюдениям.</p>"),
        ("spikes", "Контроль восстановления добавки", table(
            ("Образец", "Добавлено, мг/л", "Найдено, мг/л", "Восстановление, %"), spikes)),
        ("summary", "Сводка и решение",
         f"<p>R² = {r2:.6f}. Максимальный RSD: {max(row[-1] for row in results):.2f}%. "
         f"Восстановление добавки: {min(row[-1] for row in spikes):.1f}–{max(row[-1] for row in spikes):.1f}%. "
         "Все критерии демонстрационной серии выполнены.</p>"
         + table(("Образец", "Коэффициент", "До поправки, мг/л", "Итог, мг/л", "RSD, %"), results)),
    ]


def write_notebook(folder):
    path = folder / "experiment.ipynb"
    if path.exists():
        return
    folder.mkdir(parents=True, exist_ok=True)
    cells = [
        {"id": "description", "cell_type": "markdown", "metadata": {},
         "source": "# Количественный анализ пищевого красителя\nСинтетические данные для демонстрации BioLab."},
        {"id": "raw-data", "cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None,
         "source": f"standards = {STANDARDS!r}\nsamples = {SAMPLES!r}"},
        {"id": "fit", "cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None,
         "source": "import math\nfrom statistics import mean, stdev\n"
                   + inspect.getsource(calibration).replace("STANDARDS", "standards")
                   + "points, slope, intercept, residuals, sigma, r2 = calibration()\nprint(slope, intercept, r2)\n"},
        {"id": "results", "cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None,
         "source": "for name, (factor, readings) in samples.items():\n"
                   "    concentration = factor * (mean(readings) - intercept) / slope\n"
                   "    rsd = 100 * stdev(readings) / mean(readings)\n"
                   "    print(f'{name} | {concentration:.3f} мг/л | RSD {rsd:.2f}%')\n"},
    ]
    notebook = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
                "nbformat": 4, "nbformat_minor": 5}
    path.write_text(json.dumps(notebook, ensure_ascii=False, indent=2), encoding="utf-8")


def encrypt_demo_password(password, public_key):
    with tempfile.TemporaryDirectory(prefix="biolab-demo-key-") as workspace:
        key_file = Path(workspace) / "public.pem"
        key_file.write_bytes(base64.b64decode(public_key, validate=True))
        encrypted = subprocess.run(
            ["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", str(key_file),
             "-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256"],
            input=password.encode(), capture_output=True, check=True,
        ).stdout
    return base64.b64encode(encrypted).decode("ascii")


def seed(app, meeting, public_key=""):
    stages = experiment_stages(Path(app.__file__).resolve().parent)
    summary = dict((key, body) for key, _, body in stages)["summary"]
    org = "demo-lab-team"
    tasks = [
        ("Сверить журнал исходных измерений", "demo-technician", "Завершено", -7, -4),
        ("Проверить устойчивость градуировки", "demo-analyst", "Завершено", -6, -3),
        ("Согласовать сводку контрольных проб", "demo-reviewer", "В работе", -4, -1),
        ("Передать таблицу концентраций команде", "demo-analyst", "В работе", -2, 0),
        ("Проверить наличие расходников", "demo-technician", "Открыто", -1, 1),
        ("Подготовить демонстрацию отчёта", OWNER, "В работе", -2, 0),
        ("Утвердить итоговый отчёт", "demo-reviewer", "Открыто", 0, 2),
        ("Закрыть эксперимент в журнале", OWNER, "Открыто", 1, 4),
        ("Подписать первичные данные", "demo-technician", "Открыто", -6, -3),
        ("Сравнить результаты параллельной серии", "demo-analyst", "Открыто", 1, 3),
    ]
    encrypted = None
    with app.SessionLocal.begin() as db:
        def add(model, key, **fields):
            if db.get(model, key) is None:
                db.add(model(**{model.__table__.primary_key.columns.keys()[0]: key}, **fields))
        account = db.get(app.UserDB, OWNER)
        if account is None:
            if not public_key:
                raise SystemExit(f"Сначала создайте локальный аккаунт {OWNER} через регистрацию BioLab.")
            password = secrets.token_urlsafe(24)
            encrypted = encrypt_demo_password(password, public_key)
            db.add(app.UserDB(username=OWNER, email=DEMO_EMAIL, display_name=f"{TEAM[OWNER]} · демонстрация",
                              password=app.hash_password(password), plan="pro",
                              plan_expires_at=(meeting + timedelta(days=13)).isoformat() + "T23:59:59"))
            db.add(app.DataMigrationDB(name=PROVISION_MARKER))
        elif public_key and (account.email != DEMO_EMAIL or not db.get(app.DataMigrationDB, PROVISION_MARKER)):
            raise SystemExit("На сервере уже есть другая учётная запись с именем biolab-demo.")
        for model, key in ((app.OrganizationDB, org), (app.ProjectDB, PROJECT),
                           (app.ExperimentDB, EXPERIMENT), (app.ExperimentDB, "demo-repeatability")):
            current = db.get(model, key)
            if current and getattr(current, "owner_id" if model == app.OrganizationDB else "user_id") != OWNER:
                raise SystemExit("Обнаружено совпадение с объектом другой учётной записи.")
        for username in TEAM:
            if username != OWNER:
                member = db.get(app.UserDB, username)
                if member and (member.email != f"{username}@example.test" or member.auth_provider != "demo"):
                    raise SystemExit("Обнаружено совпадение с учётной записью участника.")
        add(app.OrganizationDB, org, owner_id=OWNER, name="Учебная аналитическая лаборатория")
        add(app.ProjectDB, PROJECT, user_id=OWNER, name="Проверка серии образцов красителя",
            description="Демонстрационный проект на синтетических данных.", end_date=(meeting + timedelta(days=4)).isoformat())
        for i, (username, name) in enumerate(TEAM.items(), 1):
            if username != OWNER:
                add(app.UserDB, username, display_name=name, email=f"{username}@example.test", password="", auth_provider="demo")
            add(app.OrganizationMemberDB, f"demo-team-{i}", org_id=org, user_id=username,
                role="admin" if username == OWNER else "member")
            add(app.ProjectMemberDB, f"demo-member-{i}", project_id=PROJECT, username=username)
        for i, (title, assignee, status, start, due) in enumerate(tasks, 1):
            task_id = f"demo-task-{i:02d}"
            add(app.ProjectTaskDB, task_id, project_id=PROJECT, title=title, assignee=assignee,
                status=status, priority="Высокий" if due <= 0 else "Средний", created_by=OWNER,
                start_date=(meeting + timedelta(days=start)).isoformat(), end_date=(meeting + timedelta(days=due)).isoformat())
            existing_task = db.get(app.ProjectTaskDB, task_id)
            if existing_task and existing_task.status == "Выполнено" and status == "Завершено":
                existing_task.status = status
        add(app.EquipmentDB, "demo-photometer", owner_id=OWNER, name="Фотометр · демонстрационный", description="Измерение оптической плотности.")
        add(app.ReagentDB, "demo-dye", user_id=OWNER, name="Эталон пищевого красителя", amount="75", unit="мл",
            category="Жидкий", min_amount="15", project="Проверка серии образцов красителя", location="Шкаф А")
        add(app.ConsumableDB, "demo-cuvettes", user_id=OWNER, name="Кюветы для фотометра", amount="48", unit="шт",
            min_amount="10", category="Пластик", location="Стеллаж Б")
        for exp_id, name, entries in [
            (EXPERIMENT, "Пищевой краситель · количественный анализ", stages),
            ("demo-repeatability", "Повторяемость фотометра · контрольная серия", [
                ("setup", "Задача контрольной серии", "<p>Сравнить разброс синтетических показаний разных проб.</p>"),
                ("comparison", "Сравнение повторов", stages[8][2]),
                ("summary", "Краткий отчёт контрольной серии", summary),
            ]),
        ]:
            add(app.ExperimentDB, exp_id, user_id=OWNER, name=name,
                description="Демонстрация BioLab на синтетических измерениях.",
                levels=[[{"id": key, "title": title, "content": ""}] for key, title, _ in entries])
            for key, _, body in entries:
                note_id = f"{exp_id}-{key}"
                existing_note = db.get(app.NodeNotesDB, note_id)
                if existing_note is None:
                    add(app.NodeNotesDB, note_id, exp_id=exp_id, node_id=key, notes_html=body)
                elif key == "design" and existing_note.revision == 0 and body.startswith(existing_note.notes_html):
                    existing_note.notes_html = body
            if exp_id == EXPERIMENT:
                write_notebook(Path(app.NOTEBOOKS_BASE) / OWNER / exp_id)

        report_html = stages[5][2] + summary
        report = {
            "title": "Градуировка и результаты количественного анализа",
            "experiment": "Пищевой краситель · количественный анализ",
            "author": TEAM[OWNER], "date": meeting.strftime("%d.%m.%Y"),
            "html": report_html, "media": set(),
        }
        directory = Path(app.EXPERIMENT_FILES_DIR) / EXPERIMENT
        for kind, render, mime in (
            ("pdf", app._build_pdf_bytes, "application/pdf"),
            ("docx", app._build_docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ):
            key = f"demo-analysis-{kind}"
            if db.get(app.ExperimentFileDB, key) is not None:
                continue
            data = render(report)
            directory.mkdir(parents=True, exist_ok=True)
            filename = f"{key}.{kind}"
            (directory / filename).write_bytes(data)
            add(app.ExperimentFileDB, key, exp_id=EXPERIMENT, filename=filename, uploaded_by=OWNER,
                original_name=f"Градуировка и результаты.{kind}", file_size=str(len(data)), mime_type=mime)
    return encrypted


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meeting", type=date.fromisoformat, default=date(2026, 12, 2))
    parser.add_argument("--web-dir", type=Path)
    parser.add_argument("--provision-public-key", default="")
    args = parser.parse_args()
    web_dir = (args.web_dir or ROOT / "web").resolve()
    os.chdir(web_dir)
    if not args.web_dir:
        os.environ.setdefault("NOTEBOOKS_PATH", str(ROOT / "notebooks"))
        os.environ.setdefault("EXPERIMENT_FILES_DIR", str(web_dir / "data" / "experiment-files"))
    sys.path.insert(0, str(web_dir))
    with contextlib.redirect_stdout(io.StringIO()):
        import app
    encrypted = seed(app, args.meeting, args.provision_public_key)
    if encrypted:
        print(f"BIOLAB_DEMO_ENCRYPTED_PASSWORD={encrypted}")
    print("Демо BioLab: 2 эксперимента, 12 этапов в основном, 4 сотрудника и 10 задач.")


if __name__ == "__main__":
    main()
