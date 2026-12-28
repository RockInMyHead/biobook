"""Daily aggregate comparison with Yandex Metrika, with read-only OAuth access."""
from __future__ import annotations

import math
import os
from datetime import date
from urllib.parse import urlencode

import httpx

# Same counter as templates/yandex_metrika.html. Never send the OAuth header to
# a host from configuration or follow a redirect with it.
_COUNTER = 114213599
_API = "https://api-metrika.yandex.net"
_STATS = _API + "/stat/v1/data"
_COUNTER_INFO = f"{_API}/management/v1/counter/{_COUNTER}"


def _count(value: object) -> int:
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0 or value != int(value):
        raise ValueError("Invalid count")
    return int(value)


def _totals(client: httpx.Client, params: dict) -> list:
    response = client.get(_STATS, params=params)
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict) or not isinstance(result.get("totals"), list) or result.get("sampled"):
        raise ValueError("Missing or sampled totals")
    return result["totals"]


def daily_comparison(report_day: date) -> dict:
    """Return full-day MSK totals. Unknown values stay None, including on API failure.

    The Metrika duration is per visit. It is different from the local active
    time per browser. The Webvisor flag is a setting, not proof of a recording.
    No session replays, visitor IDs or application data are queried or uploaded.
    """
    day = report_day.isoformat()
    query = urlencode({"id": _COUNTER, "period": f"{day}:{day}"})
    result = {
        "status": "not_configured",
        "users": None,
        "visits": None,
        "avg_visit_seconds": None,
        "robot_visits": None,
        "webvisor_enabled": None,
        "metrika_url": f"https://metrika.yandex.ru/stat/traffic?{query}",
        "webvisor_url": f"https://metrika.yandex.ru/stat/visor?{query}",
    }
    token = os.environ.get("YANDEX_METRIKA_TOKEN", "").strip()
    if not token:
        return result

    params = {"ids": _COUNTER, "date1": day, "date2": day, "timezone": "+03:00", "accuracy": "full"}
    result["status"] = "unavailable"
    try:
        with httpx.Client(
            headers={"Authorization": f"OAuth {token}"},
            timeout=httpx.Timeout(4.0, connect=2.0),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            users, visits, seconds = _totals(client, {
                **params,
                "metrics": "ym:s:users,ym:s:visits,ym:s:avgVisitDurationSeconds",
                "filters": "ym:s:isRobot=='No'",
            })
            users, visits = _count(users), _count(visits)
            if not visits or type(seconds) not in (float, int) or not math.isfinite(seconds) or seconds < 0:
                seconds = None
            result.update(status="ok", users=users, visits=visits, avg_visit_seconds=seconds)

            # The robot count needs an unfiltered request. It may be withheld
            # for small audiences. Either optional check can fail independently.
            try:
                robots, = _totals(client, {**params, "metrics": "ym:s:robotVisits"})
                result["robot_visits"] = _count(robots)
            except (httpx.HTTPError, ValueError, OverflowError):
                pass
            response = client.get(_COUNTER_INFO, params={"field": "code_options"})
            response.raise_for_status()
            flag = response.json()["counter"]["code_options"]["visor"]
            if type(flag) is int and flag in (0, 1):
                result["webvisor_enabled"] = bool(flag)
    except httpx.HTTPStatusError as exc:
        if result["status"] != "ok" and exc.response.status_code in (401, 403):
            result["status"] = "forbidden"
    except (httpx.HTTPError, OSError, ValueError, OverflowError, KeyError, TypeError):
        # Never log a token or external response. The local report still runs.
        pass
    return result
