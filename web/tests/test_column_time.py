import unittest
from datetime import datetime, timedelta, timezone

from services.column_time import clock, durations, seconds, window


class ColumnTimeTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 3, 5, 12, 0, tzinfo=timezone.utc)

    def test_equal_timestamps_and_reentry_preserve_fractional_seconds(self):
        t = self.now
        visits = [((t + timedelta(milliseconds=ms)).isoformat(), column)
                  for ms, column in [(0, "A"), (780, "B"), (780, "C"), (850, "A")]]
        result = durations(visits, "ABC", t, t + timedelta(milliseconds=1590))
        self.assertEqual({"A": "1.52", "B": "0", "C": "0.07"},
                         {col: seconds(duration) for col, duration in result.items()})
        self.assertEqual("00:00:02", clock(result["A"]))
        self.assertEqual("< 1 с", clock(result["C"]))

    def test_midnight_and_multi_day_totals_do_not_wrap(self):
        start, stop, _ = window("2026-03-01", "2026-03-03", "", self.now)
        self.assertEqual("2026-02-28T21:00:00+00:00", start.isoformat())
        self.assertEqual("2026-03-03T21:00:00+00:00", stop.isoformat())
        result = durations([(start.isoformat(), "A"), (stop.isoformat(), "B")], "AB", start, stop)
        self.assertEqual("72:00:00", clock(result["A"]))
        self.assertEqual("0", seconds(result["B"]))

    def test_future_cutoff_and_empty_period(self):
        start, stop, snapshot = window("2026-03-06", "2026-03-07", "2026-03-08T12:00:00+00:00", self.now)
        self.assertEqual((self.now, self.now), (stop, snapshot))
        self.assertEqual(timedelta(0), durations([(self.now.isoformat(), "A")], "A", start, stop)["A"])
        with self.assertRaises(ValueError):
            window("2026-03-01", "2026-03-04", "2026-03-03T15:00:00", self.now)
