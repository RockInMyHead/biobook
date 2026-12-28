"""Суточный отчёт в Telegram. Анонимная активность браузеров и события сервиса."""
from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter
from datetime import date, datetime, time as dt_time, timedelta, timezone
from html import escape
from statistics import median
from typing import Callable
from urllib.parse import urlsplit

_REPORT_TZ = timezone(timedelta(hours=int(os.environ.get("ADMIN_TZ_OFFSET_HOURS", "3") or 3)))
_STATE_NAME = "daily_site_report_state.json"


def report_timezone() -> timezone:
    return _REPORT_TZ


def visit_datetime_local(raw: str, tz: timezone | None = None) -> datetime | None:
    if not raw:
        return None
    tz = tz or _REPORT_TZ
    try:
        stamp = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=tz)
        return stamp.astimezone(tz)
    except ValueError:
        return None


def _rapid(hits):
    if len(hits) < 12:
        return False
    stamps = sorted(t for h in hits if (t := visit_datetime_local(h["created_at"])))
    return any((b - a).total_seconds() <= 10 for a, b in zip(stamps, stamps[11:]))


def _self_ref(hit):
    if hit["source"] != "Внутренний переход":
        return False
    try:
        url = urlsplit(hit["referrer"])
        return (url.path or "/") == hit["path"] and bool(url.hostname)
    except ValueError:
        return False


def metrics_from_day_visits(by_visitor: dict, *, report_day: date, signals: dict) -> dict:
    """Inputs are scoped to a single reporting day. Counts are disjoint by cookie.

    A solitary page without JS is not evidence of a bot. Repeated UA clusters
    require the same source pattern and no JS confirmations. Active time can
    continue into today on a page first opened yesterday.
    """
    clusters = Counter()
    for visitor, hits in by_visitor.items():
        if len(hits) == 1 and visitor not in signals:
            h = hits[0]
            if h["user_agent"] and h["source"] in ("Внутренний переход", "Прямой заход"):
                clusters[h["user_agent"], h["source"]] += 1

    groups = Counter()
    durations = []
    for visitor in by_visitor.keys() | signals.keys():
        hits = by_visitor.get(visitor, [])
        data = signals.get(visitor, {})
        ms = data.get("active_ms", 0)
        action = data.get("interacted") or data.get("photo")
        if data.get("photo"):
            groups["preview_visitors"] += 1
        if action or ms >= 10000:
            groups["active_visitors"] += 1
            groups["with_action" if action else "read_only"] += 1
            if any(h["path"] == "/login" for h in hits):
                groups["auth_visitors"] += 1
            if ms > 0:
                durations.append(ms / 1000)
        elif not data and hits and (
            _rapid(hits) or (len(hits) == 1 and (
                _self_ref(hits[0]) or clusters[hits[0]["user_agent"], hits[0]["source"]] >= 10
            ))
        ):
            groups["suspicious_visitors"] += 1
        else:
            groups["unknown_visitors"] += 1
    return {
        "day": report_day.isoformat(),
        "raw_visitors": len(by_visitor.keys() | signals.keys()),
        "pageviews": sum(map(len, by_visitor.values())),
        "js_visitors": len(signals),
        "measured_visitors": len(durations),
        "avg_active_seconds": sum(durations) / len(durations) if durations else None,
        "median_active_seconds": median(durations) if durations else None,
        **{key: groups[key] for key in (
            "active_visitors", "with_action", "read_only", "suspicious_visitors",
            "unknown_visitors", "auth_visitors", "preview_visitors",
        )},
    }


def format_duration_ru(seconds: float | None) -> str:
    if seconds is None:
        return "нет данных"
    if 0 < seconds < 1:
        return "меньше 1 с"
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{sec} сек"
    mins, s = divmod(sec, 60)
    if mins < 60:
        return f"{mins} мин {s} сек" if s else f"{mins} мин"
    hrs, m = divmod(mins, 60)
    return f"{hrs} ч {m} мин" if m else f"{hrs} ч"


def _comparison_lines(previous: dict, external: dict):
    when = date.fromisoformat(previous["day"]).strftime("%d.%m")
    started = previous.get("tracking_started")
    started = datetime.fromisoformat(started) if started else None
    label = f'активных {previous["active_visitors"]}'
    if started and started.date().isoformat() >= previous["day"]:
        label = ("активность ещё не измерялась" if started.date().isoformat() > previous["day"]
                 else f'{label} с {started:%H:%M}')
    if previous["avg_active_seconds"] is not None:
        label += f', среднее {format_duration_ru(previous["avg_active_seconds"])}'
    lines = [f"🔎 <b>Сверка за {when}</b>",
             f'Сайт · {label}, регистраций {previous["registrations"]}']
    status = external["status"]
    if status == "ok":
        lines += [
            f'Метрика без роботов · посетителей {external["users"]}, визитов {external["visits"]}',
            f'Длительность визита · {format_duration_ru(external["avg_visit_seconds"])}',
        ]
        if external["robot_visits"] is not None:
            lines.append(f'Визитов роботов по Метрике · {external["robot_visits"]}')
        if external["webvisor_enabled"] is not None:
            lines.append("Вебвизор " + ("включён" if external["webvisor_enabled"] else "выключен"))
    else:
        lines.append({
            "not_configured": "Для автосверки нужен токен Метрики",
            "forbidden": "Нет доступа к счётчику Метрики",
        }.get(status, "Метрика временно недоступна"))
    lines.append(f'<a href="{escape(external["metrika_url"])}">Метрика</a> · '
                 f'<a href="{escape(external["webvisor_url"])}">Вебвизор</a>')
    return lines


def format_daily_report_message(metrics: dict, *, previous=None, external=None, until=None) -> str:
    m = metrics
    day = date.fromisoformat(m["day"]).strftime("%d.%m.%Y")
    window = ""
    if until is not None:
        zone = "МСК" if until.utcoffset() == timedelta(hours=3) else f"UTC{until:%z}"
        window = f" до {until:%H:%M} {zone}"
    lines = [
        f"📊 <b>Lab-Journal · {day}</b>{window}",
        "",
        f'👤 <b>Активных посетителей ≈ {m["active_visitors"]}</b>',
        f'С действиями {m["with_action"]} · без действий, в фокусе ≥10 с {m["read_only"]}',
        f'⏱ <b>Активное время на посетителя</b> · измерено у {m["measured_visitors"]}',
        f'Среднее {format_duration_ru(m["avg_active_seconds"])} · медиана {format_duration_ru(m["median_active_seconds"])}',
        "",
        f'Браузеров {m["raw_visitors"]} · просмотров {m["pageviews"]}',
        f'Подозрительных {m["suspicious_visitors"]} · без подтверждения {m["unknown_visitors"]}',
        f'Запросов известных роботов отдельно · {m["robot_requests"]}',
        "",
        "<b>Действия на сайте</b>",
        f'Открыли вход или регистрацию · {m["auth_visitors"]} активных',
        f'Посмотрели своё фото на главной · {m["preview_visitors"]}',
        f'Новых аккаунтов · <b>{m["registrations"]}</b>',
        f'Из них создали эксперимент · {m["activated_signups"]}',
        f'Всего новых экспериментов · {m["experiments"]}',
        f'Фото загружено в эксперименты · {m["uploads"]}',
        "",
        "<i>Учитываем действия или от 10 с в открытой вкладке после согласия. "
        "Пауза в фоне и после 30 с бездействия. Пропуски не считаем нулями.</i>",
    ]
    if previous is not None and external is not None:
        lines += ["", *_comparison_lines(previous, external)]
    started = m.get("tracking_started")
    if started and started[:10] == m["day"]:
        lines.insert(1, f'<i>Новые счётчики работают с {started[11:16]}. Регистрации и эксперименты за день.</i>')
    return "\n".join(lines)


def _state_path() -> str:
    base = os.environ.get("DATABASE_DIR", "./data")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, _STATE_NAME)


def report_already_sent(report_day: date) -> bool:
    path = _state_path()
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return False
    return (data.get("last_sent_day") or "")[:10] == report_day.isoformat()


def mark_report_sent(report_day: date) -> None:
    path = _state_path()
    payload = {
        "last_sent_day": report_day.isoformat(),
        "sent_at": datetime.now(_REPORT_TZ).isoformat(timespec="seconds"),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def seconds_until_local(hour: int, minute: int, *, tz: timezone | None = None) -> float:
    tz = tz or _REPORT_TZ
    now = datetime.now(tz)
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now >= target:
        target += timedelta(days=1)
    return max(1.0, (target - now).total_seconds())


def start_daily_report_scheduler(
    deliver_report: Callable[[date], None],
    *,
    hour: int = 21,
    minute: int = 0,
    enabled: bool = True,
    tz: timezone | None = None,
) -> None:
    if not enabled:
        return
    tz = tz or _REPORT_TZ

    def _catchup_if_missed() -> None:
        now = datetime.now(tz)
        if now.hour < hour or (now.hour == hour and now.minute < minute):
            return
        today = now.date()
        if report_already_sent(today):
            return
        try:
            deliver_report(today)
        except Exception:
            pass

    def _loop() -> None:
        _catchup_if_missed()
        while True:
            time.sleep(seconds_until_local(hour, minute, tz=tz))
            today = datetime.now(tz).date()
            if report_already_sent(today):
                continue
            try:
                deliver_report(today)
            except Exception:
                pass

    threading.Thread(target=_loop, daemon=True, name="daily-site-report").start()