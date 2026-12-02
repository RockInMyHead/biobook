#!/usr/bin/env python3
"""Расписание публикации Wordstat-гайдов: 2–7 URL в сутки (Europe/Moscow)."""
from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE_DIR = ROOT / "web" / "content" / "guides"
MANIFEST = GUIDE_DIR / "wordstat_guides_manifest.json"
OUT = GUIDE_DIR / "wordstat_publish_schedule.json"


def build_schedule(
    slugs: list[str],
    *,
    start: date,
    daily_min: int = 2,
    daily_max: int = 7,
    seed: int = 20261203,
) -> dict:
    if daily_min < 1 or daily_max < daily_min:
        raise ValueError("daily_min/daily_max invalid")
    rng = random.Random(seed)
    slugs = list(slugs)
    assignment: dict[str, str] = {}
    day = start
    idx = 0
    while idx < len(slugs):
        batch = rng.randint(daily_min, daily_max)
        for _ in range(batch):
            if idx >= len(slugs):
                break
            assignment[slugs[idx]] = day.isoformat()
            idx += 1
        day += timedelta(days=1)
    return {
        "version": 1,
        "timezone": "Europe/Moscow",
        "start_date": start.isoformat(),
        "daily_min": daily_min,
        "daily_max": daily_max,
        "seed": seed,
        "total_slugs": len(slugs),
        "last_publish_date": max(assignment.values()) if assignment else start.isoformat(),
        "slugs": assignment,
    }


def _per_day_counts(slugs_map: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for d in slugs_map.values():
        counts[d] = counts.get(d, 0) + 1
    return counts


def main() -> None:
    p = argparse.ArgumentParser(description="Wordstat guides drip publish schedule")
    p.add_argument("--start", default=date.today().isoformat(), help="First publish day (ISO)")
    p.add_argument("--min", type=int, default=2, dest="daily_min")
    p.add_argument("--max", type=int, default=7, dest="daily_max")
    p.add_argument("--seed", type=int, default=20261203)
    args = p.parse_args()
    start = date.fromisoformat(args.start[:10])

    if not MANIFEST.is_file():
        raise SystemExit(f"manifest missing: {MANIFEST}")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    slugs = sorted(manifest.keys())

    payload = build_schedule(
        slugs,
        start=start,
        daily_min=args.daily_min,
        daily_max=args.daily_max,
        seed=args.seed,
    )
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    counts = _per_day_counts(payload["slugs"])
    days = len(counts)
    mn = min(counts.values())
    mx = max(counts.values())
    print(
        f"wrote {OUT} slugs={len(slugs)} days={days} per_day={mn}..{mx} "
        f"through {payload['last_publish_date']}"
    )


if __name__ == "__main__":
    main()