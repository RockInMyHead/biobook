"""Calendar time in board columns. Durations are summed before formatting."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

PROJECT_ZONE = ZoneInfo("Europe/Moscow")
ZERO = timedelta(0)


def window(start: str, end: str, as_of: str, now: datetime):
    """Inclusive Moscow dates -> half-open UTC window capped at the report snapshot."""
    snapshot = datetime.fromisoformat(as_of) if as_of else now
    if snapshot.tzinfo is None:
        raise ValueError("Missing timezone")
    snapshot = min(snapshot.astimezone(timezone.utc), now)
    first = date.fromisoformat(start)
    last = date.fromisoformat(end)
    if first > last:
        raise ValueError("Reversed dates")
    left = datetime.combine(first, time.min, PROJECT_ZONE).astimezone(timezone.utc)
    right = snapshot
    if last < snapshot.astimezone(PROJECT_ZONE).date():
        right = datetime.combine(last + timedelta(days=1), time.min, PROJECT_ZONE).astimezone(timezone.utc)
    return left, right, snapshot


def durations(events, columns, start, stop):
    """Walk transitions in (time, id) order, including the state at the left edge."""
    totals = dict.fromkeys(columns, ZERO)
    current = None
    cursor = start
    for timestamp, destination in events:
        instant = datetime.fromisoformat(timestamp)
        if instant >= stop:
            break
        if instant > cursor:
            if current in totals:
                totals[current] += instant - cursor
            cursor = instant
        current = destination
    if current in totals and cursor < stop:
        totals[current] += stop - cursor
    return totals


def seconds(duration: timedelta) -> str:
    whole = duration.days * 86400 + duration.seconds
    return f"{whole}.{duration.microseconds:06d}".rstrip("0").rstrip(".")


def clock(duration: timedelta) -> str:
    if ZERO < duration < timedelta(seconds=1):
        return "< 1 с"
    whole = duration.days * 86400 + duration.seconds + int(duration.microseconds >= 500_000)
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{secs:02}"
