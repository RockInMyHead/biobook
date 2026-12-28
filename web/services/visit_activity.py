"""First-party activity counters. No photos, keystrokes, IPs or account IDs here."""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

from sqlalchemy import BigInteger, Column, Integer, MetaData, String, Table, select
from sqlalchemy.dialects.sqlite import insert

metadata = MetaData()
# Short-lived checkpoint for replay protection. One row per page, never per tick.
pages = Table(
    "visit_page_checkpoints", metadata,
    Column("token", String(32), primary_key=True),
    Column("visitor_id", String(64), nullable=False),
    Column("issued_ms", BigInteger, index=True, nullable=False),
    Column("homepage", Integer, nullable=False),
    Column("client_ms", Integer, nullable=False, default=0),
    Column("last_ms", BigInteger, nullable=False),
    Column("interacted", Integer, nullable=False, default=0),
    Column("photo", Integer, nullable=False, default=0),
)
activity = Table(
    "visit_activity_days", metadata,
    Column("day", String(10), primary_key=True),
    Column("visitor_id", String(64), primary_key=True),
    Column("active_ms", BigInteger, nullable=False, default=0),
    Column("last_ms", BigInteger, nullable=False),
    Column("interacted", Integer, nullable=False, default=0),
    Column("photo", Integer, nullable=False, default=0),
)
counters = Table(
    "visit_daily_counters", metadata,
    Column("day", String(10), primary_key=True),
    Column("started_at", String(40)),
    Column("robot_requests", Integer, default=0, nullable=False),
    Column("uploads", Integer, default=0, nullable=False),
)

PAGE_TTL_MS = 48 * 3600 * 1000


def started_at(db):
    stamp = db.execute(select(counters.c.started_at).where(counters.c.started_at.is_not(None)).limit(1)).scalar()
    return datetime.fromisoformat(stamp) if stamp else None


def initialize(engine, tz):
    metadata.create_all(engine)
    with engine.begin() as conn:
        if not started_at(conn):
            now = datetime.now(tz)
            conn.execute(insert(counters).values(
                day=now.date().isoformat(), started_at=now.isoformat()
            ).on_conflict_do_nothing())
        prune(conn, datetime.now(tz).date())


def issue_page(db, token, visitor_id, path):
    now = int(time.time() * 1000)
    db.execute(pages.insert().values(
        token=token, visitor_id=visitor_id, issued_ms=now, last_ms=now, homepage=int(path == "/")
    ))


def increment(db, day, field):
    if field not in ("uploads", "robot_requests"):
        raise ValueError("Unsupported traffic counter")
    stmt = insert(counters).values(day=day.isoformat(), **{field: 1})
    db.execute(stmt.on_conflict_do_update(
        index_elements=["day"], set_={field: counters.c[field] + 1}
    ))


def valid_signal(body):
    return (
        type(body) is dict and set(body) == {"token", "active_ms", "interacted", "photo"}
        and type(body["token"]) is str and re.fullmatch("[0-9a-f]{32}", body["token"]) is not None
        and type(body["active_ms"]) is int and 0 <= body["active_ms"] <= PAGE_TTL_MS
        and type(body["interacted"]) is bool and type(body["photo"]) is bool
    )


def record(db, visitor_id, body, tz, *, now_ms=None):
    """Apply the new portion only. Caller holds a SQLite write transaction."""
    now = int(time.time() * 1000) if now_ms is None else now_ms
    page = db.execute(select(pages).where(
        pages.c.token == body["token"], pages.c.visitor_id == visitor_id
    )).first()
    if not page or not 0 <= now - page.issued_ms <= PAGE_TTL_MS:
        return False
    client_ms = body["active_ms"]
    if (body["photo"] and not page.homepage) or client_ms > now - page.issued_ms + 2000:
        return False
    interacted = body["interacted"] and not page.interacted
    photo = body["photo"] and not page.photo
    delta = max(0, client_ms - page.client_ms)
    local = datetime.fromtimestamp(now / 1000, tz)
    day = local.date().isoformat()
    # On a tab left open across midnight attribute only the actual overlap to today.
    midnight = int(local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    previous = db.execute(select(activity).where(
        activity.c.day == day, activity.c.visitor_id == visitor_id
    )).first()
    if not (delta or interacted or photo) and (previous or page.last_ms < midnight):
        return True
    # Never credit overlapping tab time twice, or a long sleep/network gap.
    elapsed = max(0, now - max(page.last_ms, previous.last_ms if previous else 0))
    credit = min(delta, elapsed, 30000)
    today = min(credit, now - midnight)
    if credit > today:
        yesterday = (local.date() - timedelta(days=1)).isoformat()
        old = db.execute(select(activity).where(
            activity.c.day == yesterday, activity.c.visitor_id == visitor_id
        )).first()
        if old:
            extra = min(credit - today, max(0, midnight - old.last_ms))
            db.execute(activity.update().where(
                activity.c.day == yesterday, activity.c.visitor_id == visitor_id
            ).values(active_ms=old.active_ms + extra, last_ms=midnight))
    if previous is None:
        db.execute(activity.insert().values(
            day=day, visitor_id=visitor_id, active_ms=today, last_ms=now,
            interacted=int(interacted), photo=int(photo),
        ))
    else:
        db.execute(activity.update().where(
            activity.c.day == day, activity.c.visitor_id == visitor_id
        ).values(
            active_ms=previous.active_ms + today, last_ms=now,
            interacted=int(interacted or previous.interacted), photo=int(photo or previous.photo),
        ))
    db.execute(pages.update().where(pages.c.token == page.token).values(
        last_ms=now, client_ms=max(client_ms, page.client_ms),
        interacted=int(interacted or page.interacted), photo=int(photo or page.photo),
    ))
    return True


def prune(db, today):
    db.execute(pages.delete().where(pages.c.issued_ms < int(time.time() * 1000) - PAGE_TTL_MS))
    db.execute(activity.delete().where(activity.c.day < (today - timedelta(days=90)).isoformat()))


def read_day(db, day):
    key = day.isoformat()
    info = db.execute(select(counters).where(counters.c.day == key)).first()
    signals = {row.visitor_id: dict(row) for row in db.execute(
        select(activity).where(activity.c.day == key)
    ).mappings()}
    return signals, {
        "robot_requests": info.robot_requests if info else 0,
        "uploads": info.uploads if info else 0,
    }
