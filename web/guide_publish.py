"""Плавная публикация Wordstat-гайдов: 2–7 статей в сутки по календарю в content/guides."""
from __future__ import annotations

import json
import os
from datetime import date, datetime
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

DEFAULT_PUBLISH_TZ = "Europe/Moscow"
SCHEDULE_FILENAME = "wordstat_publish_schedule.json"


def _guides_content_dir() -> str:
    web_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(web_dir, "content", "guides")


def _schedule_path() -> str:
    return os.path.join(_guides_content_dir(), SCHEDULE_FILENAME)


@lru_cache(maxsize=1)
def _load_schedule() -> dict[str, Any] | None:
    path = _schedule_path()
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def guide_publish_today() -> date:
    tz_name = os.environ.get("GUIDE_PUBLISH_TZ", DEFAULT_PUBLISH_TZ)
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo(DEFAULT_PUBLISH_TZ)
    return datetime.now(tz).date()


def wordstat_publish_dates() -> dict[str, str]:
    data = _load_schedule()
    if not data:
        return {}
    raw = data.get("slugs") or {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for slug, pub in raw.items():
        if isinstance(slug, str) and isinstance(pub, str) and pub.strip():
            out[slug] = pub.strip()[:10]
    return out


def drip_publish_enabled() -> bool:
    return bool(wordstat_publish_dates())


def guide_effective_publish(article: dict) -> str:
    slug = (article.get("slug") or "").strip()
    scheduled = wordstat_publish_dates().get(slug)
    if scheduled:
        return scheduled
    return (article.get("published") or "").strip()[:10]


def guide_is_public(article: dict, *, on: date | None = None) -> bool:
    pub = guide_effective_publish(article)
    if not pub:
        return False
    try:
        pub_d = date.fromisoformat(pub)
    except ValueError:
        return False
    today = on if on is not None else guide_publish_today()
    return pub_d <= today


def apply_scheduled_publish_metadata(articles: dict[str, dict]) -> None:
    """Синхронизирует published/updated у Wordstat-гайдов с файлом расписания."""
    dates = wordstat_publish_dates()
    if not dates:
        return
    today = guide_publish_today()
    for slug, pub in dates.items():
        art = articles.get(slug)
        if not art:
            continue
        art["published"] = pub
        if date.fromisoformat(pub) <= today:
            art["updated"] = pub


def public_guide_articles(articles: dict[str, dict]) -> list[dict]:
    out = [dict(a) for a in articles.values() if guide_is_public(a)]
    return out