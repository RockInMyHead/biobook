"""Суточный отчёт в Telegram: уникальные, среднее время, регистрации."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Callable

_REPORT_TZ = timezone(timedelta(hours=int(os.environ.get("ADMIN_TZ_OFFSET_HOURS", "3") or 3)))
_STATE_NAME = "daily_site_report_state.json"


def report_timezone() -> timezone:
    return _REPORT_TZ


def visit_datetime_local(raw: str, tz: timezone | None = None) -> datetime | None:
    if not raw:
        return None
    tz = tz or _REPORT_TZ
    s = raw.strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        if len(s) >= 19 and s[10] == "T":
            dt = datetime.fromisoformat(s[:26] if len(s) > 26 else s)
        else:
            dt = datetime.fromisoformat(s[:10])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.astimezone(tz)
    except ValueError:
        return None


def metrics_from_day_visits(
    by_visitor: dict[str, list[dict]],
    *,
    report_day: date,
    tz: timezone | None = None,
    classify: Callable[[list[dict]], str],
    quality_passes: Callable[[str, str], bool],
    quality_mode: str = "human",
) -> dict:
    tz = tz or _REPORT_TZ
    durations: list[float] = []
    uniques = 0
    pageviews = 0

    for hits in by_visitor.values():
        day_hits = [
            h
            for h in hits
            if (visit_datetime_local(h.get("created_at") or "", tz) or datetime.min.replace(tzinfo=tz)).date()
            == report_day
        ]
        if not day_hits:
            continue
        q = classify(day_hits)
        if not quality_passes(q, quality_mode):
            continue
        uniques += 1
        pageviews += len(day_hits)
        times = [
            t
            for t in (visit_datetime_local(h.get("created_at") or "", tz) for h in day_hits)
            if t is not None
        ]
        if len(times) >= 2:
            times.sort()
            durations.append(max(0.0, (times[-1] - times[0]).total_seconds()))
        else:
            durations.append(0.0)

    avg_sec = sum(durations) / len(durations) if durations else 0.0
    return {
        "day": report_day.isoformat(),
        "unique_visitors": uniques,
        "pageviews": pageviews,
        "avg_session_seconds": round(avg_sec, 1),
        "sessions_with_span": sum(1 for d in durations if d > 0),
    }


def format_duration_ru(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{sec} сек"
    mins, s = divmod(sec, 60)
    if mins < 60:
        return f"{mins} мин {s} сек" if s else f"{mins} мин"
    hrs, m = divmod(mins, 60)
    return f"{hrs} ч {m} мин" if m else f"{hrs} ч"


def format_daily_report_message(
    *,
    day: date,
    unique_visitors: int,
    avg_session_seconds: float,
    registrations: int,
    pageviews: int = 0,
    site_name: str = "Lab-Journal",
) -> str:
    day_text = day.strftime("%d.%m.%Y")
    avg_text = format_duration_ru(avg_session_seconds)
    extra = f"\n📄 Просмотры: {pageviews}" if pageviews else ""
    return (
        f"📊 <b>Отчёт за {day_text}</b> ({site_name})\n\n"
        f"👤 Уникальные посетители: <b>{unique_visitors}</b>\n"
        f"⏱ Среднее время на сайте: <b>{avg_text}</b>\n"
        f"   <i>от первого до последнего просмотра за день</i>\n"
        f"📝 Регистрации: <b>{registrations}</b>"
        f"{extra}"
    )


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