import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import guide_publish as gp


class GuidePublishTests(unittest.TestCase):
    def test_build_schedule_script_shape(self):
        import sys

        scripts = Path(__file__).resolve().parents[2] / "scripts"
        sys.path.insert(0, str(scripts))
        from build_wordstat_publish_schedule import build_schedule  # noqa: PLC0415

        slugs = [f"s{i}" for i in range(20)]
        payload = build_schedule(slugs, start=date(2026, 1, 1), daily_min=2, daily_max=7, seed=1)
        counts: dict[str, int] = {}
        for d in payload["slugs"].values():
            counts[d] = counts.get(d, 0) + 1
        self.assertEqual(20, len(payload["slugs"]))
        for n in counts.values():
            self.assertGreaterEqual(n, 2)
            self.assertLessEqual(n, 7)

    def test_guide_is_public_respects_schedule(self):
        with tempfile.TemporaryDirectory() as tmp:
            guides = Path(tmp)
            sched = {
                "version": 1,
                "slugs": {"future-guide": "2099-01-01", "today-guide": "2026-12-01"},
            }
            (guides / gp.SCHEDULE_FILENAME).write_text(json.dumps(sched), encoding="utf-8")
            with (
                mock.patch.object(gp, "_guides_content_dir", return_value=str(guides)),
                mock.patch.object(gp, "guide_publish_today", return_value=date(2026, 12, 3)),
            ):
                gp._load_schedule.cache_clear()
                self.assertFalse(gp.guide_is_public({"slug": "future-guide"}))
                self.assertTrue(gp.guide_is_public({"slug": "today-guide"}))
                self.assertTrue(gp.guide_is_public({"slug": "core", "published": "2025-01-01"}))
                gp._load_schedule.cache_clear()


if __name__ == "__main__":
    unittest.main()