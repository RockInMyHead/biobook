"""Read offline Jira exports without contacting Jira or changing the database."""
import csv
import io
import json
from collections import defaultdict
from dataclasses import dataclass, field

from services.jira import JiraError, valid_issue_key

MAX_BYTES = 5 * 1024 * 1024
MAX_ISSUES = 2000

_HEADERS = {
    "key": ("Ключ задачи", "issue key", "key", "jira key", "ключ", "ключ jira", "код задачи"),
    "title": ("Название", "summary", "title", "тема", "заголовок", "название задачи"),
    "assignee": ("Исполнитель", "assignee", "ответственный"),
    "status": ("Статус", "status", "состояние"),
}
_EXTRAS = {
    "created": ("created", "создано", "дата создания"),
    "fixVersions": ("fix version/s", "fix version", "версия", "версия исправления"),
    "components": ("component/s", "component", "категория", "компонент"),
    "timeoriginalestimate": ("original estimate", "оценка, с", "timeoriginalestimate"),
    "timeestimate": ("remaining estimate", "остаток, с", "timeestimate"),
    "priority": ("priority", "приоритет"),
}
_STATUS_MAP = {
    alias: status
    for status, aliases in {
        "Открыто": ("to do", "todo", "to-do", "open", "new", "backlog", "список задач", "открыта", "сделать", "к выполнению", "новая"),
        "В работе": ("in progress", "in development", "в процессе", "выполняется"),
        "На паузе": ("on hold", "paused", "blocked", "приостановлено", "приостановлена", "заблокировано", "заблокирована"),
        "На проверке": ("in review", "review", "code review", "in testing", "testing", "проверка", "тестирование"),
        "Завершено": ("done", "closed", "resolved", "completed", "выполнено", "готово", "закрыта", "закрыто", "решена", "завершена", "сделано", "выполнена"),
    }.items()
    for alias in (status.casefold(), *aliases)
}


def _norm(text):
    return " ".join(text.casefold().replace("_", " ").split())


@dataclass
class Issue:
    row: int
    key: str
    title: str
    assignee: str
    status: str
    error: str = ""
    planning: dict = field(default_factory=dict)

    def failure(self, reason):
        return {"row": self.row, "key": self.key[:80], "title": self.title[:160], "reason": reason}


def _csv_rows(text):
    # Jira exports can contain repeated *other* columns, e.g. Labels and Comment.
    header_line = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=header_line.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        headers = [_norm(cell) for cell in next(reader, [])]
        indices = {}
        for field, names in _HEADERS.items():
            aliases = {_norm(name) for name in names}
            matches = [i for i, header in enumerate(headers) if header in aliases]
            if len(matches) != 1:
                raise JiraError(f'В CSV нужен один столбец «{names[0]}».')
            indices[field] = matches[0]
        optional = {name:[i for i, header in enumerate(headers) if header in aliases]
                    for name, aliases in _EXTRAS.items()}
        while True:
            number = reader.line_num + 1
            cells = next(reader, None)
            if cells is None:
                break
            if not any(cell.strip() for cell in cells):
                continue
            values = {name: cells[i] if i < len(cells) else "" for name, i in indices.items()}
            reason = "" if len(cells) == len(headers) else "Число полей не совпадает с заголовком CSV."
            planning = {}
            for name, positions in optional.items():
                supplied = [cells[i].strip() for i in positions if i < len(cells) and cells[i].strip()]
                if not supplied:
                    continue
                value = supplied[0]
                if name in ("timeoriginalestimate", "timeestimate"):
                    if len(value) > 9 or not value.isdecimal() or int(value) > 360000000:
                        reason = reason or "Укажите оценку времени в секундах от 0 до 360000000."
                    else:
                        planning[name] = int(value)
                elif name in ("fixVersions", "components"):
                    planning[name] = [{"name":v} for v in supplied]
                elif name == "priority":
                    planning[name] = {"name":value}
                else:
                    planning[name] = value
            yield Issue(number, **values, error=reason, planning=planning)
    except csv.Error as exc:
        raise JiraError(f"Ошибка CSV около строки {reader.line_num}. Проверьте кавычки и длину полей.") from exc


def _json_rows(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise JiraError("Не удалось прочитать JSON. Проверьте синтаксис файла.") from exc
    rows = data.get("issues") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise JiraError("Нужен массив задач JSON или объект с массивом issues.")
    for index, item in enumerate(rows, 1):
        if not isinstance(item, dict):
            yield Issue(index, "", "", "", "", "Задача должна быть объектом JSON.")
            continue
        key = item.get("key", item.get("jira_key"))
        fields = item.get("fields", item)
        if not isinstance(fields, dict):
            yield Issue(index, key, "", "", "", "Проверьте объект fields.")
            continue
        assignee = fields.get("assignee")
        if isinstance(assignee, dict):
            assignee = assignee.get("name") or assignee.get("displayName") or assignee.get("accountId") or assignee
        status = fields.get("status")
        if isinstance(status, dict):
            # Prefer a specific board lane (e.g. review) over Jira's broader category.
            category = status.get("statusCategory")
            status = status.get("name")
            if _norm(_clean(status)) not in _STATUS_MAP and isinstance(category, dict):
                key_name = _clean(category.get("key"))
                status = {"new": "Открыто", "indeterminate": "В работе", "done": "Завершено"}.get(key_name, status)
        yield Issue(index, key, fields.get("summary", fields.get("title")), assignee, status,
                    "" if "assignee" in fields else "Нет поля assignee. Для задачи без исполнителя укажите null.",
                    planning={k: fields[k] for k in _EXTRAS if k in fields})


def _clean(value):
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return text if text.isprintable() else ""


def _validate(issue):
    if issue.error:
        return issue.error
    if not valid_issue_key(issue.key):
        return "Неверный ключ Jira. Пример корректного ключа — LAB-123."
    if not issue.title:
        return "Укажите название задачи."
    if len(issue.title) > 400:
        return "Сократите название до 400 символов."
    if issue.assignee is not None:
        if not isinstance(issue.assignee, str) or len(issue.assignee) > 200:
            return "Укажите исполнителя текстом до 200 символов."
        if issue.assignee.strip() and not _clean(issue.assignee):
            return "В имени исполнителя недопустимые символы."
    status = _clean(issue.status)
    if not status:
        return "Укажите статус."
    if _norm(status) not in _STATUS_MAP:
        return f"Неизвестный статус «{status[:80]}». Укажите название колонки доски."
    return ""


def read_issues(filename: str, content: bytes) -> list[Issue]:
    if len(content) > MAX_BYTES:
        raise JiraError("Размер файла превышает 5 МБ. Разделите выгрузку на части.")
    suffix = filename.lower().rsplit(".", 1)[-1]
    if suffix not in {"csv", "json"}:
        raise JiraError("Выберите выгрузку Jira в формате CSV или JSON.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise JiraError("Сохраните файл в кодировке UTF-8.") from None
    if not text.strip() or "\x00" in text:
        raise JiraError("Файл пуст или не содержит текстовой выгрузки.")
    rows = []
    occurrences = defaultdict(list)
    for issue in (_csv_rows(text) if suffix == "csv" else _json_rows(text)):
        if len(rows) >= MAX_ISSUES:
            raise JiraError(f"В одном файле может быть до {MAX_ISSUES} задач.")
        issue.key = _clean(issue.key).upper()
        issue.title = _clean(issue.title)
        issue.error = _validate(issue)
        issue.assignee = _clean(issue.assignee)
        if issue.assignee.casefold() in {"unassigned", "не назначен", "не назначено"}:
            issue.assignee = ""
        issue.status = _STATUS_MAP.get(_norm(_clean(issue.status)), "")
        if valid_issue_key(issue.key):
            occurrences[issue.key].append(issue.row)
        rows.append(issue)
    if not rows:
        raise JiraError("В выгрузке нет задач.")
    for issue in rows:
        numbers = occurrences.get(issue.key, [])
        if len(numbers) > 1:
            another = numbers[1] if numbers[0] == issue.row else numbers[0]
            issue.error = f"Ключ повторяется в записи № {another}. Оставьте одну задачу с этим ключом."
    return rows


def canonical_status(value):
    return _STATUS_MAP.get(_norm(_clean(value)))
