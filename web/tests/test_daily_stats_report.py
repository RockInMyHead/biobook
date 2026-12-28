import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import daily_stats_report as dsr
from services import visit_activity as va, metrika_report


DAY = date(2026, 12, 3)
TZ = timezone(timedelta(hours=3))


def hit(**edits):
    return dict({"path": "/guides/", "source": "Прямой заход", "referrer": "",
                 "user_agent": "UA", "created_at": "2026-12-03T12:00:00"}, **edits)


def stats(hits, signals):
    return dsr.metrics_from_day_visits(hits, report_day=DAY, signals=signals)


def empty():
    return dict(stats({}, {}), registrations=0, activated_signups=0,
                experiments=0, uploads=0, robot_requests=0)


class DailyStatsReportTests(unittest.TestCase):
    def test_unmeasured_views_do_not_dilute_average(self):
        views = {i: [hit(user_agent=str(i))] for i in range(100)}
        signals = {1: {"active_ms": 40000}, 2: {"active_ms": 2000, "interacted": 1},
                   3: {"active_ms": 0, "interacted": 1}, 4: {"active_ms": 9000}}
        m = stats(views, signals)
        self.assertEqual(m["raw_visitors"], 100)
        self.assertEqual(m["active_visitors"], 3)
        self.assertEqual(m["with_action"], 2)
        self.assertEqual(m["read_only"], 1)
        self.assertEqual(m["unknown_visitors"], 97)
        self.assertEqual(m["measured_visitors"], 2)
        self.assertEqual(m["avg_active_seconds"], 21)
        self.assertEqual(m["median_active_seconds"], 21)

    def test_disjoint_groups_and_bursts(self):
        visits = {n: [hit()] for n in range(11)}
        visits["fast"] = [hit()] * 12
        visits["self"] = [hit(source="Внутренний переход", referrer="https://labjournal.tech/guides/")]
        visits["other"] = [hit(source="Google")]
        result = stats(visits, {1: {"active_ms": 17000}})
        self.assertEqual(result["suspicious_visitors"], 12)
        self.assertEqual(result["active_visitors"], 1)
        self.assertEqual(result["unknown_visitors"], 1)
        self.assertEqual(result["raw_visitors"], 14)
        self.assertEqual(result["pageviews"], 25)
        self.assertEqual(stats({1: [hit(), hit()]}, {})["active_visitors"], 0)

    def test_no_cookie_duplicates_for_multiple_views_or_missing_time(self):
        m = stats({1: [hit(), hit(path="/login")]}, {1: {"interacted": 1}})
        self.assertEqual(m["auth_visitors"], 1)
        self.assertEqual(m["active_visitors"], 1)
        self.assertIsNone(m["avg_active_seconds"])
        self.assertIsNone(m["median_active_seconds"])
        self.assertEqual(dsr.format_duration_ru(0.4), "меньше 1 с")

    def test_format_message_with_unavailable_comparison(self):
        with patch.dict("os.environ", {"YANDEX_METRIKA_TOKEN": ""}):
            compare = metrika_report.daily_comparison(DAY)
        previous = dict(empty(), tracking_started="2026-12-04T17:00:00+03:00")
        text = dsr.format_daily_report_message(
            dict(empty(), day="2026-12-04", tracking_started=previous["tracking_started"]),
            previous=previous, external=compare, until=datetime(2026, 12, 4, 21, tzinfo=TZ),
        )
        for s in ("04.12.2026", "21:00 МСК", "с 17:00", "нет данных", "токен Метрики", "&amp;period=",
                  "Вебвизор", "03.12", "активность ещё не измерялась"):
            self.assertIn(s, text)
        self.assertNotIn("0 сек", text)

    def test_format_comparison(self):
        with patch.dict("os.environ", {"YANDEX_METRIKA_TOKEN": ""}):
            compare = metrika_report.daily_comparison(DAY)
        compare.update(status="ok", visits=31, users=20, avg_visit_seconds=125.2,
                       robot_visits=2, webvisor_enabled=True)
        text = dsr.format_daily_report_message(empty(), previous=empty(), external=compare)
        for s in ("визитов 31", "2 мин 5 сек", "Вебвизор включён", "посетителей 20", "роботов по Метрике · 2"):
            self.assertIn(s, text)
        self.assertLess(len(text), 3900)

    def test_visit_datetime_local(self):
        self.assertEqual(date(2026, 12, 3), dsr.visit_datetime_local("2026-12-03T12:00:00").date())
        self.assertEqual(date(2026, 12, 4), dsr.visit_datetime_local("2026-12-03T22:00:00.543210Z", TZ).date())


class DayActivityTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        va.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.midnight = int(datetime(2026, 12, 4, tzinfo=TZ).timestamp() * 1000)
        for page in ["a", "b"]:
            self.db.execute(va.pages.insert().values(token=page * 32, visitor_id="v", homepage=1,
                issued_ms=self.midnight - 4000, last_ms=self.midnight - 4000))

    def record(self, token, ms, elapsed, **fields):
        body = dict({"token": token * 32, "active_ms": ms, "interacted": False, "photo": False}, **fields)
        return va.record(self.db, "v", body, TZ, now_ms=self.midnight + elapsed)

    def day(self, offset=0):
        return va.read_day(self.db, DAY + timedelta(days=offset))[0]["v"]

    def test_midnight_split_retry_and_parallel_tabs(self):
        self.record("a", 0, -4000)
        self.record("b", 0, -4000)
        self.record("a", 10000, 6000, interacted=True)
        self.record("a", 10000, 6000, interacted=True)
        self.record("b", 10000, 6000)
        self.assertEqual(4000, self.day()["active_ms"])
        self.assertEqual(6000, self.day(1)["active_ms"])
        self.assertFalse(self.day()["interacted"])
        self.assertTrue(self.day(1)["interacted"])
        self.assertTrue(self.record("b", 20000, 16000))
        self.assertEqual(16000, self.day(1)["active_ms"])

    def test_reject_impossible_clocks_and_expired_tokens(self):
        self.assertFalse(self.record("a", 70000, 0))
        self.assertFalse(self.record("b", 4000, va.PAGE_TTL_MS))
        self.assertFalse(va.read_day(self.db, DAY)[0])
        self.assertFalse(va.read_day(self.db, DAY + timedelta(days=1))[0])

    def test_upload_counter_is_transactional(self):
        va.increment(self.db, DAY, "uploads")
        self.db.rollback()
        self.assertEqual(0, va.read_day(self.db, DAY)[1]["uploads"])
        for _ in range(3):
            va.increment(self.db, DAY, "uploads")
        va.increment(self.db, DAY, "robot_requests")
        self.assertEqual({"uploads": 3, "robot_requests": 1}, va.read_day(self.db, DAY)[1])
