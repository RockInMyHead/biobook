"""End-to-end visit counters using only a temporary local application database."""
import contextlib
from datetime import datetime
import importlib.util
import io
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient


class VisitActivityHTTP(unittest.TestCase):
    ORIGIN = "https://testserver"
    AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/127.0.0.0 Safari/537.36"
    ENDPOINT = "/api/visits/activity"

    @classmethod
    def setUpClass(cls):
        source = Path(__file__).resolve().parents[1]
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        for name in ("static", "templates", "content"):
            shutil.copytree(source / name, root / name)
        previous = Path.cwd()
        os.chdir(root)
        cls.addClassCleanup(os.chdir, previous)
        sys.path.insert(0, str(source))
        cls.addClassCleanup(sys.path.remove, str(source))
        settings = patch.dict(os.environ, {
            "BASE_PATH": "", "SITE_ORIGIN": cls.ORIGIN, "COOKIE_SECURE": "true",
            "NOTEBOOKS_PATH": str(root / "notebooks"), "EXPERIMENT_FILES_DIR": str(root / "attachments"),
            "TG_BOT_TOKEN": "", "DAILY_REPORT_ENABLED": "0", "YANDEX_METRIKA_TOKEN": "",
        })
        settings.start()
        cls.addClassCleanup(settings.stop)
        spec = importlib.util.spec_from_file_location("biobook_activity_test_app", source / "app.py")
        cls.m = importlib.util.module_from_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            spec.loader.exec_module(cls.m)
        cls.addClassCleanup(cls.m.engine.dispose)
        if not Path(cls.m.engine.url.database).resolve().is_relative_to(root.resolve()):
            raise RuntimeError("Visit tests require a disposable database")
        from services import visit_activity
        cls.visits = visit_activity

    def setUp(self):
        telegram = patch.object(self.m, "tg_notify")
        telegram.start()
        self.addCleanup(telegram.stop)
        with self.m.SessionLocal.begin() as db:
            db.query(self.m.ServiceVisitDB).delete()
            db.query(self.m.AuditLogDB).delete()
            for table in (self.visits.pages, self.visits.activity, self.visits.counters):
                db.execute(table.delete())
        self.client = self.browser()

    def browser(self, ua=AGENT):
        client = TestClient(self.m.app, base_url=self.ORIGIN, follow_redirects=False, headers={"User-Agent": ua})
        self.addCleanup(client.close)
        return client

    def page(self, path="/"):
        response = self.client.get(path)
        self.assertEqual(200, response.status_code)
        self.assertIn(self.m.VISITOR_COOKIE, self.client.cookies)
        self.assertIn('data-endpoint="' + self.ENDPOINT + '"', response.text)
        if path == "/login":
            self.assertNotIn("mc.yandex.ru", response.text)
        tokens = re.findall(r'data-token="([0-9a-f]{32})"', response.text)
        self.assertEqual(1, len(tokens))
        return tokens[0]

    def age_page(self, token):
        # Simulate enough real elapsed time for the cumulative active counter.
        with self.m.SessionLocal.begin() as db:
            pages = self.visits.pages
            db.execute(pages.update().where(pages.c.token == token).values(
                issued_ms=pages.c.issued_ms - 30000, last_ms=pages.c.last_ms - 30000,
            ))

    def post(self, token, *, browser=None, origin=ORIGIN, **values):
        payload = {"token": token, "active_ms": 0, "interacted": False, "photo": False}
        return (browser or self.client).post(self.ENDPOINT, headers={"Origin": origin}, json=payload | values)

    def report(self):
        today = datetime.now(self.m.daily_stats_report.report_timezone()).date()
        return self.m._build_daily_site_report(today)

    def visit_count(self):
        with self.m.SessionLocal() as db:
            return db.query(self.m.ServiceVisitDB).count()

    def test_one_browser_two_pages_and_no_signal_is_unknown_duration(self):
        home = self.page()
        login = self.page("/login")
        self.assertNotEqual(home, login)
        self.assertEqual(2, self.visit_count())
        report = self.report()
        self.assertEqual(1, report["raw_visitors"])
        self.assertEqual(2, report["pageviews"])
        self.assertEqual(0, report["measured_visitors"])
        self.assertEqual(1, report["unknown_visitors"])
        self.assertEqual(0, report["suspicious_visitors"])
        self.assertIsNone(report["avg_active_seconds"])
        self.assertEqual(204, self.post(login, interacted=True).status_code)
        after = self.report()
        self.assertEqual(1, after["active_visitors"])
        self.assertEqual(1, after["auth_visitors"])
        self.assertIsNone(after["avg_active_seconds"])
        self.assertEqual(2, self.visit_count())

    def test_head_and_recognized_robots_do_not_get_browser_measurement(self):
        head = self.client.head("/")
        self.assertEqual(200, head.status_code)
        self.assertEqual(b"", head.content)
        self.assertEqual(0, self.visit_count())
        prior = self.report()["robot_requests"]
        crawl = self.browser("Mozilla/5.0 (compatible; Googlebot/2.1)").get("/")
        self.assertEqual(200, crawl.status_code)
        self.assertNotIn("visit-activity.js", crawl.text)
        self.assertNotIn("data-token=", crawl.text)
        report = self.report()
        self.assertEqual(prior + 1, report["robot_requests"])
        self.assertEqual(0, report["active_visitors"])
        self.assertEqual(0, report["raw_visitors"])

    def test_self_referer_is_suspicious_until_client_confirmation(self):
        self.client.headers["Referer"] = self.ORIGIN + "/"
        token = self.page()
        before = self.report()
        self.assertEqual(1, before["suspicious_visitors"])
        self.assertEqual(0, before["active_visitors"])
        self.assertEqual(204, self.post(token, interacted=True).status_code)
        after = self.report()
        self.assertEqual(0, after["suspicious_visitors"])
        self.assertEqual(1, after["active_visitors"])

    def test_login_cannot_report_a_homepage_photo_preview(self):
        token = self.page("/login")
        self.post(token, interacted=True, photo=True)
        self.assertEqual(0, self.report()["preview_visitors"])

    def test_short_read_does_not_confirm_activity_without_interaction(self):
        token = self.page()
        self.age_page(token)
        self.assertEqual(204, self.post(token, active_ms=9000).status_code)
        self.assertEqual(0, self.report()["active_visitors"])
        self.assertEqual(204, self.post(token, active_ms=9000, interacted=True).status_code)
        self.assertEqual(1, self.report()["active_visitors"])

    def test_focus_threshold_and_cumulative_photo_signal_survive_replay_and_reordering(self):
        token = self.page()
        self.age_page(token)
        self.assertEqual(204, self.post(token, active_ms=10000).status_code)
        self.assertEqual(1, self.report()["read_only"])
        for _ in range(2):
            self.assertEqual(204, self.post(token, active_ms=10000, photo=True, interacted=True).status_code)
        self.assertEqual(204, self.post(token, active_ms=4000).status_code)
        report = self.report()
        self.assertEqual(1, self.visit_count())
        self.assertEqual(1, report["raw_visitors"])
        self.assertEqual(1, report["pageviews"])
        self.assertEqual(1, report["measured_visitors"])
        self.assertEqual(10.0, report["avg_active_seconds"])
        self.assertEqual(1, report["preview_visitors"])
        for key in ("uploads", "registrations", "experiments"):
            self.assertEqual(0, report[key])

    def test_other_cookie_unknown_page_and_foreign_origin_cannot_update_page(self):
        token = self.page()
        other = self.browser()
        other.cookies.set(self.m.VISITOR_COOKIE, "c" * 32)
        for name, target, options in [
            ("wrong cookie", token, {"browser": other}),
            ("unknown token", "0" * 32, {}),
            ("foreign origin", token, {"origin": "https://elsewhere.example"}),
        ]:
            with self.subTest(name=name):
                result = self.post(target, interacted=True, photo=True, **options)
                self.assertLess(result.status_code, 500)
                self.assertEqual(1, self.visit_count())
                report = self.report()
                self.assertEqual(0, report["active_visitors"])
                self.assertEqual(0, report["preview_visitors"])
                self.assertEqual(0, report["measured_visitors"])
                self.assertEqual(0, report["js_visitors"])

    def test_invalid_payloads_are_rejected_without_side_effects(self):
        token = self.page()
        invalid = self.client.post(self.ENDPOINT, content=b"{", headers={
            "Origin": self.ORIGIN, "Content-Type": "application/json",
        })
        self.assertIn(invalid.status_code, range(400, 500))
        for invalid in ({"active_ms": -1}, {"active_ms": 10**12}, {"active_ms": True},
                        {"active_ms": 1.5}, {"interacted": "false"}, {"photo": 1}):
            with self.subTest(payload=invalid):
                result = self.post(token, **invalid)
                self.assertIn(result.status_code, range(400, 500))
        self.assertEqual(1, self.visit_count())
        self.assertEqual(0, self.report()["active_visitors"])

    def test_real_report_uses_server_side_events_and_no_duplicate_messages(self):
        from datetime import timedelta
        m = self.m
        tz = m.daily_stats_report.report_timezone()
        now = datetime.now(tz)
        signup = now.astimezone().replace(tzinfo=None)
        with m.SessionLocal.begin() as db:
            for uid, action, entity, stamp in [
                ("first", "register", "user", signup),
                ("first", "create", "experiment", signup),
                ("first", "create", "experiment", signup),
                ("second", "register", "user", signup),
                ("old", "register", "user", signup - timedelta(days=1)),
                ("old", "create", "experiment", signup),
                ("third", "create", "project", signup),
            ]:
                db.add(m.AuditLogDB(user_id=uid, action=action, entity_type=entity, created_at=stamp.isoformat()))
        result = self.report()
        self.assertEqual((2, 1, 3), (result["registrations"], result["activated_signups"], result["experiments"]))
        with patch.object(m, "_tg_load_chat_ids", return_value=["test-chat"]), \
                patch.object(m, "_tg_send_to", side_effect=[False, True]) as send, \
                patch.dict(os.environ, {"DATABASE_DIR": str(Path.cwd() / "test-report-state")}):
            m._deliver_daily_site_report(now.date())
            self.assertFalse(m.daily_stats_report.report_already_sent(now.date()))
            m._deliver_daily_site_report(now.date())
            m._deliver_daily_site_report(now.date())
            self.assertTrue(m.daily_stats_report.report_already_sent(now.date()))
            self.assertEqual(send.call_count, 2)
            text = send.call_args.args[1]
            self.assertIn("Новых аккаунтов · <b>2</b>", text)
            self.assertIn("Из них создали эксперимент · 1", text)
            self.assertIn("Всего новых экспериментов · 3", text)
            self.assertIn("нет данных", text)
            self.assertNotIn("first", text)
            self.assertIn("Вебвизор", text)
