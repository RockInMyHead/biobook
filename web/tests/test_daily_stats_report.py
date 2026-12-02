import unittest
from datetime import date, datetime, timezone

import daily_stats_report as dsr


class DailyStatsReportTests(unittest.TestCase):
    def test_metrics_from_day_visits(self):
        tz = timezone.utc
        day = date(2026, 12, 3)

        def classify(hits):
            return "human" if hits else "noise"

        def qp(q, mode):
            return q == mode

        by = {
            "a": [
                {"created_at": "2026-12-03T10:00:00", "path": "/"},
                {"created_at": "2026-12-03T10:05:00", "path": "/guides/"},
            ],
            "b": [{"created_at": "2026-12-03T11:00:00", "path": "/login"}],
            "c": [{"created_at": "2026-12-04T09:00:00", "path": "/"}],
        }
        m = dsr.metrics_from_day_visits(by, report_day=day, tz=tz, classify=classify, quality_passes=qp)
        self.assertEqual(2, m["unique_visitors"])
        self.assertEqual(3, m["pageviews"])
        self.assertEqual(150.0, m["avg_session_seconds"])

    def test_format_message(self):
        text = dsr.format_daily_report_message(
            day=date(2026, 12, 3),
            unique_visitors=10,
            avg_session_seconds=125,
            registrations=2,
        )
        self.assertIn("10", text)
        self.assertIn("2 мин 5 сек", text)

    def test_visit_datetime_local(self):
        dt = dsr.visit_datetime_local("2026-12-03T12:00:00")
        self.assertIsNotNone(dt)
        self.assertEqual(date(2026, 12, 3), dt.date())


if __name__ == "__main__":
    unittest.main()