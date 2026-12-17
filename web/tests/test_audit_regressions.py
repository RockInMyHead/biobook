import contextlib
import base64
import concurrent.futures
import csv
import datetime
import subprocess
from unittest import mock
import importlib
import io
from itertools import count
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from docx import Document
from fastapi.testclient import TestClient
import httpx
from PIL import Image
from pptx import Presentation


class AuditRegressions(unittest.TestCase):
    _request_sources = count(1)

    @classmethod
    def setUpClass(cls):
        cls.previous_dir = Path.cwd()
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        source = Path(__file__).resolve().parents[1]
        for name in ("static", "templates", "content"):
            shutil.copytree(source / name, root / name)
        cls.addClassCleanup(cls.temp.cleanup)
        os.chdir(root)
        cls.addClassCleanup(os.chdir, cls.previous_dir)
        sys.path.insert(0, str(source))
        settings = {"BASE_PATH": "/bio-notebook", "NOTEBOOKS_PATH": str(root / "notebooks"),
                    "EXPERIMENT_FILES_DIR": str(root / "attachments"),
                    "ADMIN_KEY": "local-test-admin-config-only", "TG_BOT_TOKEN": "", "COOKIE_SECURE": "true"}
        cls.previous_env = {key: os.environ.get(key) for key in settings}
        os.environ.update(settings)
        cls.addClassCleanup(cls._restore_env)
        with contextlib.redirect_stdout(io.StringIO()):
            cls.m = importlib.import_module("app")
        cls.addClassCleanup(cls.m.engine.dispose)
        cls.prefix = "/bio-notebook"
        cls.password = "Local-test-password-2027"
        with cls.m.SessionLocal() as db:
            for user in ("owner", "member", "observer"):
                db.add(cls.m.UserDB(username=user, password=cls.m.hash_password(cls.password),
                                    email=user + "@example.com", plan="pro"))
            db.commit()

    @classmethod
    def _restore_env(cls):
        for key, val in cls.previous_env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val

    def request(self, user=None):
        source = next(self._request_sources)
        client = TestClient(self.m.app, base_url="https://testserver", client=(f"127.0.0.{source}", 50000))
        self.addCleanup(client.close)
        if user:
            response = client.post(self.prefix + "/login", data={"username": user, "password": self.password},
                                   follow_redirects=False)
            self.assertEqual(302, response.status_code)
            self.assertIn(self.m.SESSION_COOKIE, client.cookies)
        return client

    def admin(self):
        client = self.request()
        response = client.post(self.prefix + self.m.LAB_ADMIN_PATH, data={"admin_key": self.m.ADMIN_KEY},
                               follow_redirects=False)
        self.assertEqual(302, response.status_code)
        self.assertNotIn("?", response.headers["location"])
        self.assertIn(self.m.ADMIN_COOKIE, client.cookies)
        return client

    def test_telegram_journal_records_delivery_failure_without_payload_or_secrets(self):
        token = "123456789:dummy-token-for-test"
        proxy = "http://tester:dummy-proxy-secret@proxy.example"
        payload = "private contents of a notification"
        response = self.m.httpx.Response(403, json={
            "ok": False, "error_code": 403,
            "description": f"Forbidden: bot was blocked by the user {payload} {token} {proxy}",
        })
        with mock.patch.object(self.m, "TG_BOT_TOKEN", token), mock.patch.object(self.m, "TG_HTTP_PROXY", proxy):
            with mock.patch.object(self.m.httpx, "Client") as client, self.assertLogs("uvicorn.error.telegram") as logs:
                client.return_value.__enter__.return_value.post.return_value = response
                self.assertFalse(self.m._tg_send_to("17", payload, purpose="заявка LabOS"))
        with self.m.SessionLocal() as db:
            row = db.query(self.m.TelegramJournalDB).order_by(self.m.TelegramJournalDB.id.desc()).first()
        self.assertEqual("send_failed", row.event)
        self.assertEqual("sendMessage", row.details["method"])
        self.assertEqual(403, row.details["http_status"])
        self.assertEqual(403, row.details["telegram_code"])
        self.assertEqual("Получатель заблокировал бота", row.details["reason"])
        self.assertEqual("прокси", row.details["connection"])
        for private in (token, proxy, "dummy-proxy-secret", payload):
            self.assertNotIn(private, str(row.details) + str(logs.output))

    def test_telegram_polling_journals_failure_backoff_and_recovery(self):
        class EndPoll(Exception):
            pass

        first_failure = {"method": "getUpdates", "http_status": 429, "retry_after_s": 12, "elapsed_ms": 31}
        with mock.patch.object(self.m, "_tg_api", side_effect=[
            ({"ok": True}, {"method": "deleteWebhook"}),
            ({"ok": False}, first_failure),
            ({"ok": False}, {**first_failure, "elapsed_ms": 30}),
            ({"ok": True, "result": [{"update_id": 21}]}, {"method": "getUpdates"}),
            EndPoll(),
        ]) as api, mock.patch.object(self.m.time, "sleep") as sleep, mock.patch.object(self.m, "_tg_process_update") as process:
            with self.assertLogs("uvicorn.error.telegram"), self.assertRaises(EndPoll):
                self.m._tg_poller_loop()
        self.assertEqual([mock.call(12), mock.call(12)], sleep.call_args_list)
        self.assertEqual(22, api.call_args.args[1]["offset"])
        process.assert_called_once_with({"update_id": 21}, source="poller")
        with self.m.SessionLocal() as db:
            last = db.query(self.m.TelegramJournalDB).order_by(self.m.TelegramJournalDB.id.desc()).limit(3).all()
        self.assertEqual(["poll_recovered", "poll_failed", "webhook_removed"], [row.event for row in last])
        self.assertEqual(2, last[0].details["failures"])
        self.assertEqual(12, last[1].details["retry_in_s"])

    def test_telegram_journal_scope_retention_and_error_filter(self):
        with mock.patch.object(self.m, "_TG_JOURNAL_SIZE", 3), self.assertLogs("uvicorn.error.telegram"):
            self.m._tg_journal("ERROR", "send_failed", reason="retention-marker")
            self.m._tg_journal("INFO", "send_ok", purpose="success-marker")
            self.m._tg_journal("WARNING", "no_recipients", purpose="warning-marker")
            self.m._tg_journal("ERROR", "poll_failed", reason="<error-marker>")
        with self.m.SessionLocal() as db:
            self.assertEqual(3, db.query(self.m.TelegramJournalDB).count())
        update = {"message": {"chat": {"id": 42}, "text": "/logs@LabJournalBot errors 20"}}
        with mock.patch.object(self.m, "TG_CHAT_ID", "42"), mock.patch.object(self.m, "_tg_send_to", return_value=True) as send:
            with mock.patch.object(self.m, "_tg_remember_chat") as remember:
                self.m._tg_handle_update(update, source="webhook")
                send.assert_not_called()
                self.m._tg_handle_update({"message": {"chat": {"id": 17}, "text": "/logs"}}, source="poller")
                self.assertIn("доступен только чатам", send.call_args.args[1])
                self.m._tg_handle_update(update, source="poller")
                remember.assert_not_called()
            self.assertEqual("42", send.call_args.args[0])
            page = send.call_args.args[1]
            self.assertIn("&lt;error-marker&gt;", page)
            self.assertIn("warning-marker", page)
            self.assertNotIn("success-marker", page)
            self.assertNotIn("retention-marker", page)

    def experiment(self, owner):
        result = owner.post(self.prefix + "/create_experiment", data={"user": "owner", "name": "QA sample",
                            "description": "Local fixture", "template": "blank"}, follow_redirects=False)
        self.assertEqual(302, result.status_code)
        route = urlsplit(result.headers["location"]).path
        exp, node = route.split("/")[-3], route.split("/")[-1]
        self.assertEqual(200, owner.get(route).status_code)
        return exp, node, route

    def test_prefix_serves_styles(self):
        client = self.request()
        for filename in ("styles.css", "tailwind.css"):
            response = client.get(self.prefix + "/static/" + filename)
            self.assertEqual(200, response.status_code)
            self.assertIn("text/css", response.headers["content-type"])

    def test_note_versions_and_read_only_export(self):
        owner = self.request("owner")
        exp, node, route = self.experiment(owner)
        params = {"exp_id": exp, "node_id": node}
        note_save = self.prefix + "/api/node/save"
        first = owner.post(note_save, json={**params, "html": "<p>Archived draft</p>", "revision": 0})
        self.assertEqual(200, first.status_code)
        version = first.json()["version_id"]
        self.assertTrue(version)
        latest = "<h2>Данные</h2><p>Первый абзац</p><p>Второй абзац</p><p>Третий абзац</p><table><tr><th>Показатель</th><th>Значение</th></tr><tr><td>Вес</td><td>12</td></tr></table>"
        saved = owner.post(note_save, json={**params, "html": latest, "revision": 1})
        self.assertEqual(200, saved.status_code)
        self.assertEqual(2, saved.json()["revision"])
        stale = owner.post(note_save, json={**params, "html": "<p>Older draft</p>", "revision": 1})
        self.assertEqual(409, stale.status_code)
        url = self.prefix + "/api/node/export_docx"
        exported = owner.get(url, params=params)
        self.assertEqual(200, exported.status_code)
        doc = Document(io.BytesIO(exported.content))
        self.assertTrue({"Первый абзац", "Второй абзац", "Третий абзац"} <= {p.text for p in doc.paragraphs})
        self.assertEqual([["Показатель", "Значение"], ["Вес", "12"]],
                         [[cell.text for cell in row.cells] for row in doc.tables[0].rows])
        historical = Document(io.BytesIO(owner.get(url, params={**params, "version_id": version}).content))
        self.assertIn("Archived draft", [x.text for x in historical.paragraphs])
        self.assertIn("Второй абзац", owner.get(route).text)
        self.assertEqual(2, len(owner.get(self.prefix + "/api/node/version/list", params=params).json()["versions"]))
        pdf = owner.get(self.prefix + "/api/node/export_pdf", params=params)
        self.assertEqual(200, pdf.status_code)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        self.assertNotIn(b"/BaseFont /Symbol", pdf.content)
        self.assertIn(b"/FontFile2", pdf.content)
        pptx = owner.get(self.prefix + "/api/node/export_pptx", params=params)
        self.assertEqual(200, pptx.status_code)
        tables = [shape.table for slide in Presentation(io.BytesIO(pptx.content)).slides
                  for shape in slide.shapes if shape.has_table]
        self.assertEqual("12", tables[0].cell(1, 1).text)

    def test_protected_experiment_and_public_stage(self):
        owner = self.request("owner")
        member = self.request("member")
        guest = self.request()
        exp, node, route = self.experiment(owner)
        self.assertEqual(404, member.get(route).status_code)
        self.assertEqual(404, member.get(self.prefix + "/api/node/version/list",
                                       params={"exp_id": exp, "node_id": node}).status_code)
        bad = owner.post(
            self.prefix + f"/experiment/owner/{exp}/toggle_public",
            data={"password": "wrong-password"},
            follow_redirects=False,
        )
        self.assertEqual(302, bad.status_code)
        self.assertIn("public_error=wrong_password", bad.headers.get("location", ""))
        ok = owner.post(
            self.prefix + f"/experiment/owner/{exp}/toggle_public",
            data={"password": self.password},
            follow_redirects=False,
        )
        self.assertEqual(302, ok.status_code)
        listing = guest.get(self.prefix + f"/share/{exp}")
        self.assertEqual(200, listing.status_code)
        href = f"{self.prefix}/share/{exp}/node/{node}"
        self.assertIn(f'href="{href}"', listing.text)
        self.assertEqual(200, guest.get(href).status_code)

    def test_experiment_report_exports_every_stage_and_protects_photos(self):
        owner = self.request("owner")
        experiment, first, _ = self.experiment(owner)
        with self.m.SessionLocal.begin() as db:
            row = db.get(self.m.ExperimentDB, experiment)
            row.levels = [
                [{"id": first, "title": "Подготовка образцов"}, {"id": "control", "title": "Контроль"}],
                [{"id": "summary", "title": "Итоги", "content": "Запланированная запись"}],
            ]
        image = Path("static/pricing-lab-atmosphere.jpg").read_bytes()
        upload = owner.post(self.prefix + "/api/upload", data={"exp_id": experiment},
                            files={"file": ("lab.jpg", image, "image/jpeg")})
        self.assertEqual(200, upload.status_code)
        image_url = upload.json()["url"]
        body = (
            f'<p>Исходные измерения</p><img src="{image_url}" alt="Рабочее место">'
            "<table><tr><th>Проба</th><th>Сигнал</th></tr><tr><td>A-01</td><td>0,31</td></tr></table>"
        )
        for node, html in ((first, body), ("control", "<p>Повтор совпал с исходным измерением.</p>")):
            self.assertEqual(200, owner.get(self.prefix + f"/experiment/owner/{experiment}/node/{node}").status_code)
            saved = owner.post(self.prefix + "/api/node/save", json={
                "exp_id": experiment, "node_id": node, "html": html, "revision": 0,
            })
            self.assertEqual(200, saved.status_code)
        link = self.prefix + f"/api/experiment/{experiment}/report"
        lab = owner.get(link, params={"format": "docx", "template": "lab"})
        self.assertEqual(200, lab.status_code)
        document = Document(io.BytesIO(lab.content))
        texts = [p.text for p in document.paragraphs]
        self.assertIn("Оглавление", texts)
        self.assertLess(texts.index("1.1. Подготовка образцов"), texts.index("1.2. Контроль"))
        self.assertLess(texts.index("1.2. Контроль"), texts.index("2. Итоги"))
        self.assertIn("Запланированная запись", texts)
        self.assertEqual("0,31", document.tables[0].cell(1, 1).text)
        self.assertEqual(1, len(document.inline_shapes))
        journal = owner.get(link, params={"format": "docx", "template": "journal"})
        journal_text = [p.text for p in Document(io.BytesIO(journal.content)).paragraphs]
        self.assertIn("Журнал этапов эксперимента", journal_text)
        self.assertNotIn("Оглавление", journal_text)
        pdf = owner.get(link, params={"format": "pdf", "template": "lab"})
        self.assertEqual(200, pdf.status_code)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        self.assertIn(b"/Subtype /Image", pdf.content)
        self.assertEqual(404, self.request("member").get(link).status_code)
        self.assertEqual(401, self.request().get(link).status_code)

    def test_note_reagent_usage_is_atomic_and_reversible(self):
        owner = self.request("owner")
        exp, node, stage = self.experiment(owner)
        params = dict(exp_id=exp, node_id=node)
        registry = self.prefix + "/api/reagents"
        rid, second = [owner.post(registry, json=dict(name=name, amount="100", unit="мл",
                        supplier="Фабрика")).json()["id"] for name in ("Раствор QA", "Второй QA")]

        def tag(amount="", key=rid, unit="мл"):
            return (f'<span data-reagent-id="{key}" data-reagent-amount="{amount}" '
                    f'data-reagent-unit="{unit}"></span>')

        def save(revision, html, status=200):
            result = owner.post(self.prefix + "/api/node/save", json=dict(params, revision=revision, html=html))
            self.assertEqual(status, result.status_code, result.text)
            return result.json()

        def check(revision, stock):
            with self.m.SessionLocal() as db:
                note = db.query(self.m.NodeNotesDB).filter_by(**params).one()
                self.assertEqual(revision, note.revision)
                self.assertEqual(stock, db.get(self.m.ReagentDB, rid).amount)
                self.assertEqual("100", db.get(self.m.ReagentDB, second).amount)
                count = db.query(self.m.NodeVersionDB).filter_by(**params).count()
                return note.notes_html, count

        save(0, tag())
        check(1, "100")
        version = save(1, tag("20"))["version_id"]
        saved, _ = check(2, "80")
        save(2, saved)
        check(3, "80")
        save(3, tag("25"))
        previous = check(4, "75")
        self.assertIn("расход: 25 мл", owner.get(stage).text)
        error = save(4, tag("110") + tag("3", second), 422)
        self.assertIn("75 мл", error["detail"])
        self.assertIn("85 мл", error["detail"])
        for bad in ("-10", "NaN", "1e2", "1.5.0"):
            save(4, tag(bad), 422)
        save(4, tag("26", unit="л"), 422)
        save(3, tag("5"), 409)
        self.assertEqual(previous, check(4, "75"))
        report = owner.get(self.prefix + f"/api/experiment/{exp}/report?format=docx&template=lab")
        doc = Document(io.BytesIO(report.content))
        self.assertIn("расход: 25 мл", "\n".join(p.text for p in doc.paragraphs))
        restore = owner.post(self.prefix + "/api/node/version/rollback",
                             json={"version_id": version, "revision": 4})
        self.assertEqual(200, restore.status_code)
        check(5, "80")
        save(5, tag("0,1") + tag("0.2"))
        check(6, "99.7")
        save(6, tag())
        check(7, "100")
        save(7, tag("100"))
        check(8, "0")
        save(8, "<p>Исправлено</p>")
        check(9, "100")

        with self.m.SessionLocal() as db:
            usage = self.m.ReagentUsageDB
            self.assertEqual(0, db.query(usage).filter_by(reagent_id=second).count())
            events = db.query(usage).filter_by(reagent_id=rid).order_by(usage.id).all()
            self.assertEqual([(2, "0", "20", "-20", "80"), (4, "20", "25", "-5", "75"),
                              (5, "25", "20", "5", "80"), (6, "20", "0.3", "19.7", "99.7"),
                              (7, "0.3", "0", "0.3", "100"), (8, "0", "100", "-100", "0"),
                              (9, "100", "0", "100", "100")],
                             [(e.revision, e.used_before, e.used_after, e.stock_change, e.stock_after)
                              for e in events])
            self.assertEqual([5], [e.revision for e in events if e.restored])
        page = owner.get(self.prefix + "/inventory/reagent/" + rid).text
        self.assertIn("Возвращено 19,7 мл", page)
        self.assertIn("Восстановление версии", page)

    def test_usage_history_has_snapshots_and_is_private(self):
        from bs4 import BeautifulSoup
        owner = self.request("owner")
        result = owner.post(self.prefix + "/create_experiment", data={"user": "owner", "name": "Проверка раствора",
                            "description": "Control", "template": "lab"}, follow_redirects=False)
        exp = urlsplit(result.headers["location"]).path.split("/")[-3]
        stage = f"{self.prefix}/experiment/owner/{exp}/node/results"
        self.assertEqual(200, owner.get(stage).status_code)
        api = self.prefix + "/api/reagents"
        rid = owner.post(api, json=dict(name="Раствор", amount="100", unit="мл")).json()["id"]
        card = self.prefix + "/inventory/reagent/" + rid
        self.assertIn("Здесь появятся списания", owner.get(card).text)
        when = datetime.datetime.fromisoformat("2026-12-16T12:34:56+03:00")
        def save(revision, amount):
            tag = f'<span data-reagent-id="{rid}" data-reagent-amount="{amount}" data-reagent-unit="мл"></span>'
            with mock.patch.object(self.m, "_operation_timestamp", return_value=when):
                response = owner.post(self.prefix + "/api/node/save", json=dict(exp_id=exp, node_id="results",
                                      html=tag, revision=revision, actor="fake", changed_at="fake"))
                self.assertEqual(200, response.status_code, response.text)
        save(0, "20")
        save(1, "25")
        save(2, "25")
        with self.m.SessionLocal.begin() as db:
            project = db.get(self.m.ExperimentDB, exp)
            project.name = "Другое название"
            project.levels = [[dict(id="results", title="Переименованный этап")]]
        page = BeautifulSoup(owner.get(card).text, "html.parser")
        change, first = page.select("#usage-history li")
        self.assertEqual(stage, change.find("a")["href"])
        self.assertEqual(when.isoformat(), first.find("time")["datetime"])
        self.assertIn("Списано 20 мл", first.text)
        self.assertIn("80 мл", first.text)
        for word in ("Проверка раствора", "4. Результаты", "owner", "16.12.2026 12:34:56",
                     "Списано 5 мл", "изменён с 20 до 25 мл", "75 мл"):
            self.assertIn(word, change.text)
        self.assertNotIn("fake", change.text)
        for reader in [self.request(), self.request("observer")]:
            text = reader.get(card, params={"user": "owner"}).text
            self.assertNotIn("Проверка раствора", text)
            self.assertNotIn("История расхода", text)
        for revision in range(3, 12):
            save(revision, str(25 + revision))
        page = BeautifulSoup(owner.get(card).text, "html.parser")
        self.assertEqual(10, len(page.select("#usage-history li")))
        self.assertIn("history_page=2", page.select_one(".usage-pages a")["href"])
        with self.m.SessionLocal.begin() as db:
            self.m._delete_experiment_rows(db, db.get(self.m.ExperimentDB, exp))
        old = BeautifulSoup(owner.get(card + "?history_page=2").text, "html.parser")
        entry, = old.select("#usage-history li")
        self.assertIn("Проверка раствора", entry.text)
        self.assertIn("80 мл", entry.text)
        self.assertIsNone(entry.find("a"))
        self.assertEqual(200, owner.delete(api + "/" + rid).status_code)
        with self.m.SessionLocal() as db:
            self.assertEqual(0, db.query(self.m.ReagentUsageDB).filter_by(reagent_id=rid).count())

    def test_reagent_registry_edit_after_note_use(self):
        owner = self.request("owner")
        exp, node, _ = self.experiment(owner)
        url = self.prefix + "/api/reagents"
        rid = owner.post(url, json=dict(name="Тест склада", unit="мл", amount="100")).json()["id"]
        item = url + "/" + rid
        html = f'<span data-reagent-id="{rid}" data-reagent-amount="20" data-reagent-unit="мл"></span>'
        note = dict(exp_id=exp, node_id=node, revision=0, html=html)
        self.assertEqual(200, owner.post(self.prefix + "/api/node/save", json=note).status_code)
        self.assertEqual(200, owner.put(item, json={"supplier": "Новая запись"}).status_code)
        edit = dict(expected_amount="100", expected_unit="мл", amount="120")
        conflict = owner.put(item, json=edit)
        self.assertEqual(409, conflict.status_code)
        self.assertIn("80 мл", conflict.json()["detail"])
        with self.m.SessionLocal() as db:
            row = db.get(self.m.ReagentDB, rid)
            self.assertEqual(("80", "Новая запись"), (row.amount, row.supplier))
        edit["expected_amount"] = "80"
        self.assertEqual(200, owner.put(item, json=edit).status_code)

    def test_reagent_usage_across_competing_stages(self):
        owner = self.request("owner")
        registry = self.prefix + "/api/reagents"
        rid = owner.post(registry, json=dict(name="Общий QA", amount="100", unit="мл")).json()["id"]
        result = owner.post(self.prefix + "/create_experiment", data={"user": "owner", "name": "QA parallel",
                            "description": "Control", "template": "lab"}, follow_redirects=False)
        exp = urlsplit(result.headers["location"]).path.split("/")[-3]
        nodes = [stage["id"] for level in self.m.lab_report_template_levels() for stage in level][:2]
        for node in nodes:
            self.assertEqual(200, owner.get(f"{self.prefix}/experiment/owner/{exp}/node/{node}").status_code)
        html = f'<span data-reagent-id="{rid}" data-reagent-amount="60" data-reagent-unit="мл"></span>'
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(owner.post, self.prefix + "/api/node/save",
                                json=dict(exp_id=exp, node_id=node, revision=0, html=html)) for node in nodes]
            responses = [job.result() for job in jobs]
        self.assertEqual([200, 422], sorted(r.status_code for r in responses))
        with self.m.SessionLocal() as db:
            self.assertEqual("40", db.get(self.m.ReagentDB, rid).amount)
            event = db.query(self.m.ReagentUsageDB).filter_by(reagent_id=rid).one()
            self.assertEqual(("-60", "40"), (event.stock_change, event.stock_after))
            notes = db.query(self.m.NodeNotesDB).filter_by(exp_id=exp).all()
            self.assertEqual([0, 1], sorted(n.revision for n in notes))
            self.assertEqual(1, sum(rid in n.notes_html for n in notes))

    def test_control_report_keeps_reagent_snapshot_and_excludes_cell_errors(self):
        owner = self.request("owner")
        member = self.request("member")
        created = owner.post(self.prefix + "/create_experiment", data={"user": "owner", "name": "QA sample",
                             "description": "Control", "template": "lab"}, follow_redirects=False)
        exp, node = urlsplit(created.headers["location"]).path.split("/")[-3], "results"
        stage_url = f"{self.prefix}/experiment/owner/{exp}/node/{node}"
        self.assertEqual(200, owner.get(stage_url).status_code)
        registry = self.prefix + "/api/reagents"
        data = {"name": "Контрольный раствор DEMO-R01", "supplier": "Демо-реестр",
                "amount": "100", "unit": "мл"}
        reagent_id = owner.post(registry, json=data).json()["id"]
        private_id = member.post(registry, json={"name": "Чужая карточка"}).json()["id"]
        save_url = self.prefix + "/api/node/save"
        note = {"exp_id": exp, "node_id": node, "revision": 0}
        denied = owner.post(save_url, json={**note, "html": f"<span DATA-REAGENT-ID={private_id}></span>"})
        self.assertEqual(403, denied.status_code)
        html = (
            '<div class="code-cell"><div class="code-output">Ошибка в строке 3</div></div>'
            "<p>Источник: control.csv<br>Образец: DEMO-01<br>Повторы: 9,80; 10,00; 10,20"
            "<br>Число повторов: 3<br>Среднее: 10,00 мг/л<br>Стандартное отклонение: 0,20 мг/л</p>"
            f'<p><span data-reagent-id="{reagent_id}">Неверный снимок</span></p>'
        )
        self.assertEqual(200, owner.post(save_url, json={**note, "html": html}).status_code)
        with self.m.SessionLocal() as db:
            original_note = db.query(self.m.NodeNotesDB).filter_by(exp_id=exp, node_id=node).one().notes_html
        changes = {"name": "Новое название", "supplier": "Новый поставщик"}
        self.assertEqual(200, owner.put(f"{registry}/{reagent_id}", json=changes).status_code)
        self.assertEqual(200, owner.post(save_url, json={**note, "html": original_note, "revision": 1}).status_code)
        stage = owner.get(stage_url).text
        self.assertIn(data["name"], stage)
        self.assertIn(data["supplier"], stage)
        item = next(item for item in owner.get(registry, params={"user": "owner"}).json()["items"]
                    if item["id"] == reagent_id)
        self.assertEqual(("100", "мл"), (item["amount"], item["unit"]))
        response = owner.get(self.prefix + f"/api/experiment/{exp}/report?format=docx&template=lab")
        self.assertEqual(200, response.status_code)
        document = Document(io.BytesIO(response.content))
        content = "\n".join("".join(p._p.xpath(".//w:t/text()")) for p in document.paragraphs)
        for expected in ("control.csv", "DEMO-01", "9,80; 10,00; 10,20", "Число повторов: 3",
                         "10,00 мг/л", "0,20 мг/л", data["name"], data["supplier"]):
            self.assertIn(expected, content)
        for unexpected in ("Неверный снимок", *changes.values(), "Ошибка в строке 3"):
            self.assertNotIn(unexpected, content)
        self.assertIn(self.m._inventory_target("reagent", reagent_id),
                      {rel.target_ref for rel in document.part.rels.values() if rel.is_external})
        stage_doc = owner.get(self.prefix + "/api/node/export_docx", params={"exp_id": exp, "node_id": node})
        doc = Document(io.BytesIO(stage_doc.content))
        text = "\n".join("".join(p._p.xpath(".//w:t/text()")) for p in doc.paragraphs)
        for expected in [data["name"], data["supplier"]]:
            self.assertIn(expected, text)
        for unexpected in changes.values():
            self.assertNotIn(unexpected, text)

    @unittest.skipUnless(sys.platform == "darwin", "macOS demo runtime")
    def test_wasi_csv_execution_isolated_between_selections(self):
        owner = self.request("owner")
        exp, _, _ = self.experiment(owner)
        url = self.prefix + "/api/kernel/execute"
        marker = Path(self.temp.name) / "host-marker"
        marker.write_text("test data")
        with mock.patch.object(self.m, "_DEMO_WASI", True):
            for name, csv_data, total in [("first.csv", b"x\n1\n2\n", 3), ("second.csv", b"x\n10\n20\n", 30)]:
                file_id = owner.post(self.prefix + f"/api/experiment/{exp}/files/upload",
                                     files={"file": (name, csv_data, "text/csv")}).json()["file_id"]
                code = ("import csv, os\n"
                        f"assert not os.path.exists({str(marker)!r})\n"
                        "assert os.environ['CSV_PATH'] == CSV_PATH\n"
                        "print(CSV_FILENAME, sum(int(r['x']) for r in csv.DictReader(open(CSV_PATH))))")
                result = owner.post(url, json={"exp_id": exp, "code": code, "file_id": file_id}).json()
                self.assertFalse(result["error"], result["output"])
                self.assertEqual(f"{name} {total}", result["output"].strip())
            output = owner.post(url, json={"exp_id": exp, "code": "import os; print(CSV_PATH, os.path.exists('/input.csv'))"}).json()
            self.assertEqual("None False", output["output"].strip())
            result = owner.post(url, json={"exp_id": exp, "file_id": file_id,
                                           "code": "open(CSV_PATH, 'w').write('not allowed')"}).json()
            self.assertTrue(result["error"])
            self.assertIn("Error", result["output"])

    def test_kernel_accepts_csv_from_current_experiment_only(self):
        owner = self.request("owner")
        exp, _, _ = self.experiment(owner)
        other_exp, _, _ = self.experiment(owner)

        def upload(exp_id, name):
            response = owner.post(self.prefix + f"/api/experiment/{exp_id}/files/upload",
                                  files={"file": (name, b"number\n42\n", "text/plain")})
            self.assertEqual(200, response.status_code)
            return response.json()["file_id"]

        csv_id = upload(exp, "control.csv")
        foreign_id = upload(other_exp, "foreign.csv")
        text_id = upload(exp, "control.txt")
        endpoint = self.prefix + "/api/kernel/execute"
        body = {"exp_id": exp, "code": "print(42)"}
        with mock.patch.object(self.m, "_run_kernel_subprocess", return_value=("42\n", False)) as runner:
            for file_id, status in ((foreign_id, 404), (text_id, 400)):
                self.assertEqual(status, owner.post(endpoint, json={**body, "file_id": file_id}).status_code)
            self.assertFalse(runner.called)
            self.assertEqual(200, owner.post(endpoint, json={**body, "file_id": csv_id}).status_code)
            _, _, meta, uploaded_path = runner.call_args.args
            self.assertEqual(("/input.csv", "control.csv"), (meta["CSV_PATH"], meta["CSV_FILENAME"]))
            self.assertEqual(b"number\n42\n", Path(uploaded_path).read_bytes())
            self.assertEqual(200, owner.post(endpoint, json=body).status_code)
            self.assertIsNone(runner.call_args.args[2]["CSV_PATH"])
            self.assertIsNone(runner.call_args.args[3])

    def test_column_time_sums_repeated_visits_and_matches_filtered_csv(self):
        from bs4 import BeautifulSoup

        owner, member = self.request("owner"), self.request("member")
        project = "report-intervals"
        api = f"{self.prefix}/api/projects/{project}"
        self.addCleanup(owner.delete, api)
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.ProjectDB(id=project, user_id="owner", name="Периоды"))
            db.add(self.m.ProjectMemberDB(project_id=project, username="member"))
            db.add_all([
                self.m.ProjectTaskDB(id="time-one", project_id=project, assignee="member",
                                     title="Пробы, серия 1", status="Завершено", created_at="2025-12-09T16:00:00"),
                self.m.ProjectTaskDB(id="time-two", project_id=project, assignee="",
                                     title="Сверка", status="На паузе", created_at="2025-12-10T09:00:00"),
            ])
            db.flush()
            db.add(self.m.JiraTaskLinkDB(project_id=project, task_id="time-one", issue_key="LAB-41"))
            # On 10 December in Moscow, review lasts from 03:00 to 05:00.
            # The final move to Done is at exactly midnight the following day.
            for task_id, utc, previous, current in [
                ("time-one", "2025-12-09T16:00:00", None, "В работе"),
                ("time-one", "2025-12-10T00:00:00", "В работе", "Проверка"),
                ("time-one", "2025-12-10T02:00:00", "Проверка", "В работе"),
                ("time-one", "2025-12-10T21:00:00", "В работе", "Выполнено"),
                ("time-two", "2025-12-10T09:00:00", None, "На паузе"),
            ]:
                db.add(self.m.ProjectTaskTransitionDB(
                    project_id=project, task_id=task_id, from_column=previous, to_column=current,
                    actor="owner", source="board" if previous else "jira_file", changed_at=utc + ".000000+00:00",
                ))

        report = api + "/column-time"
        period = {"start": "2025-12-10", "end": "2025-12-10"}

        def seconds(params):
            page = member.get(report, params=params)
            self.assertEqual(200, page.status_code, page.text)
            rows = BeautifulSoup(page.text, "html.parser").select("#columnReportRows tr[data-task-id]")
            return {row["data-task-id"]: {td["data-column"]: float(td["data-seconds"])
                                         for td in row.select("td[data-column]")} for row in rows}

        assigned = {**period, "assignee": "member"}
        expected = {"Список задач": 0, "В работе": 79200, "На паузе": 0, "Проверка": 7200, "Выполнено": 0}
        self.assertEqual({"time-one": expected}, seconds(assigned))
        self.assertEqual({}, seconds({**period, "assignee": "owner"}))
        self.assertEqual(43200, seconds(period)["time-two"]["На паузе"])
        cutoff = {**period, "unassigned": "true", "as_of": "2025-12-10T10:30:00+00:00"}
        self.assertEqual({"time-two": {key: 5400 if key == "На паузе" else 0 for key in expected}}, seconds(cutoff))

        for params, title, total in ((assigned, "Пробы, серия 1", 86400), (cutoff, "Сверка", 5400)):
            response = member.get(report + ".csv", params=params)
            self.assertEqual(200, response.status_code)
            self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
            row, = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
            self.assertEqual(title, row["Задача"])
            self.assertEqual(total, float(row["Итого (с)"]))
            if params == assigned:
                self.assertEqual(("LAB-41", "member"), (row["Ключ Jira"], row["Исполнитель"]))
                self.assertEqual(expected, {key: float(row[key + " (с)"]) for key in expected})
            else:
                self.assertEqual(5400, float(row["На паузе (с)"]))

        # A card with no recorded transitions must not look like a measured zero.
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.ProjectTaskDB(id="time-old", project_id=project, title="Архив",
                                       status="Открыто", created_at="2025-11-01T10:00:00"))
        period = {"start": "2025-12-11", "end": "2025-12-11"}
        html = BeautifulSoup(member.get(report, params=period).text, "html.parser")
        self.assertIn("Нет данных", html.select_one('[data-task-id="time-old"]').get_text())
        response = member.get(report + ".csv", params=period)
        exported = {r["Задача"]: r for r in csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))}
        for key in [*expected, "Итого"]:
            self.assertEqual("", exported["Архив"][key + " (с)"])
        self.assertEqual("86400", exported["Сверка"]["На паузе (с)"])
        self.assertEqual("0", exported["Сверка"]["Проверка (с)"])
        self.assertEqual("86400", exported["Пробы, серия 1"]["Выполнено (с)"])

    def test_column_time_requires_project_access_and_valid_dates(self):
        owner, outsider, anonymous = self.request("owner"), self.request("observer"), self.request()
        project = owner.post(self.prefix + "/api/projects", json={"name": "Private report"}).json()["id"]
        api = f"{self.prefix}/api/projects/{project}"
        self.addCleanup(owner.delete, api)
        for suffix in ("/column-time", "/column-time.csv"):
            url = api + suffix
            valid = {"start": "2025-12-10", "end": "2025-12-11"}
            self.assertEqual(401, anonymous.get(url, params=valid).status_code)
            self.assertEqual(404, outsider.get(url, params=valid).status_code)
            for start in ("2025-12-12", "2025-02-29"):
                self.assertEqual(422, owner.get(url, params={**valid, "start": start}).status_code)

    def test_team_workload_reports_authorized_tasks_and_updates_on_edit(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        from bs4 import BeautifulSoup

        owner = self.request("owner")
        member = self.request("member")
        outsider = self.request("observer")
        today = datetime.now(ZoneInfo("Europe/Moscow")).date()
        with self.m.SessionLocal.begin() as db:
            db.add_all([
                self.m.ProjectDB(id="test-workload-team", user_id="owner", name="Анализ"),
                self.m.ProjectDB(id="test-workload-private", user_id="observer", name="Скрытый проект"),
                self.m.ProjectMemberDB(id="test-workload-member", project_id="test-workload-team", username="member"),
            ])
            for index, (status, offset) in enumerate((("В работе", -1), ("Открыто", 1), ("Завершено", -2))):
                db.add(self.m.ProjectTaskDB(id=f"test-workload-task-{index}", project_id="test-workload-team",
                                           title=f"Проверка {index}", assignee="member", status=status,
                                           end_date=(today + timedelta(days=offset)).isoformat()))
            db.add(self.m.ProjectTaskDB(id="test-workload-hidden", project_id="test-workload-private",
                                       title="Закрытая задача", assignee="member", end_date=(today + timedelta(days=1)).isoformat()))

        url = self.prefix + "/api/projects/team/workload"

        def get_metrics(client):
            response = client.get(url)
            self.assertEqual(200, response.status_code)
            self.assertNotIn("Закрытая задача", response.text)
            row = BeautifulSoup(response.text, "html.parser").select_one("[data-employee='member']")
            return {cell["data-metric"]: int(cell.get_text()) for cell in row.select("[data-metric]")}, row

        counts, row = get_metrics(owner)
        self.assertEqual({"assigned": 3, "in_progress": 1, "done": 1, "overdue": 1}, counts)
        self.assertIn("Проверка 1", row.get_text())
        self.assertNotIn("Проверка 0", row.get_text())
        self.assertEqual(counts, get_metrics(member)[0])
        self.assertNotIn("Проверка 1", outsider.get(url).text)
        self.assertEqual(401, self.request().get(url).status_code)
        edit = owner.put(self.prefix + "/api/projects/test-workload-team/tasks/test-workload-task-0",
                         json={"status": "Завершено"})
        self.assertEqual(200, edit.status_code)
        self.assertEqual({"assigned": 3, "in_progress": 0, "done": 2, "overdue": 0}, get_metrics(member)[0])

    def test_inventory_label_protocols_share_the_protected_qr_bitmap(self):
        import re
        import struct

        owner = self.request("owner")
        outsider = self.request("observer")
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.ConsumableDB(id="test-print-label", user_id="owner", name="Кюветы для фотометра"))
        url = self.prefix + "/api/inventory/consumable/test-print-label/label"
        self.assertEqual(401, self.request().get(url).status_code)
        self.assertEqual(404, outsider.get(url, params={"format": "zpl"}).status_code)
        self.assertEqual(422, owner.get(url, params={"format": "unknown"}).status_code)
        self.assertEqual(422, owner.get(url, params={"dpi": "1"}).status_code)
        png = owner.get(url, params={"download": "true"})
        self.assertEqual(200, png.status_code)
        self.assertIn("attachment", png.headers["content-disposition"])
        image = Image.open(io.BytesIO(png.content))
        raster = image.tobytes()
        width_bytes = image.width // 8
        self.assertEqual(0xFF, raster[0])

        tspl = owner.get(url, params={"format": "tspl"}).content
        self.assertIn(f"BITMAP 0,0,{width_bytes},{image.height},0,".encode() + raster + b"\r\nPRINT 1,1", tspl)
        zpl = owner.get(url, params={"format": "zpl"}).content
        encoded = re.search(rb"\^GFA,(\d+),(\d+),(\d+),([0-9A-F]+)\^FS", zpl)
        self.assertEqual([len(raster), len(raster), width_bytes], list(map(int, encoded.groups()[:3])))
        self.assertEqual(bytes(byte ^ 0xFF for byte in raster), bytes.fromhex(encoded[4].decode()))
        escpos = owner.get(url, params={"format": "escpos"}).content
        self.assertTrue(escpos.startswith(b"\x1b@\x1dv0\x00"))
        esc_width, esc_height = struct.unpack_from("<HH", escpos, 6)
        self.assertLess(esc_width, width_bytes)
        self.assertEqual(image.height, esc_height)
        self.assertEqual(esc_width * esc_height, len(escpos[10:-1]))
        self.assertEqual(0, escpos[10])
        custom = {"width": 60, "height": 30}
        pdf = owner.get(url, params={**custom, "format": "pdf", "download": "true"})
        self.assertEqual(200, pdf.status_code)
        self.assertEqual("application/pdf", pdf.headers["content-type"])
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        box = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", pdf.content)
        self.assertEqual([60, 30], [round(float(value) * 25.4 / 72) for value in box.groups()])
        custom_tspl = owner.get(url, params={**custom, "format": "tspl"})
        self.assertTrue(custom_tspl.content.startswith(b"SIZE 60 mm,30 mm\r\n"))

    def test_inventory_qr_routes_follow_existing_object_permissions(self):
        owner = self.request("owner")
        outsider = self.request("observer")
        guest = self.request()
        with self.m.SessionLocal.begin() as db:
            db.add_all([
                self.m.EquipmentDB(id="test-qr-meter", owner_id="owner", name="Фотометр"),
                self.m.ReagentDB(id="test-qr-dye", user_id="owner", name="Краситель"),
                self.m.ConsumableDB(id="test-qr-cuvette", user_id="owner", name="Кюветы"),
            ])
        for kind, item in (("equipment", "test-qr-meter"), ("reagent", "test-qr-dye"), ("consumable", "test-qr-cuvette")):
            card = self.prefix + f"/inventory/{kind}/{item}"
            code = self.prefix + f"/api/inventory/{kind}/{item}/qr"
            sign_in = guest.get(card, follow_redirects=False)
            self.assertEqual(200, sign_in.status_code)
            self.assertIn("Войти в Lab-Journal", sign_in.text)
            self.assertEqual(401, guest.get(code).status_code)
            preview = outsider.get(card, params={"user": "owner"})
            self.assertEqual(200, preview.status_code)
            self.assertIn("text/html", preview.headers["content-type"])
            self.assertNotIn("Термопринтер по USB", preview.text)
            self.assertEqual(404, outsider.get(code).status_code)
            self.assertEqual(404, outsider.get(card + "/print").status_code)
            for path in (card, card + "/print"):
                panel = owner.get(path).text.split('id="label-page"', 1)[1].split("</section>", 1)[0]
                self.assertEqual(1, panel.count("<button "))
                self.assertNotIn("<a ", panel)
                self.assertIn("Термопринтер по USB", panel)
            label = owner.get(code, params={"download": "true"})
            self.assertTrue(label.content.startswith(b"\x89PNG"))
            self.assertIn("attachment", label.headers["content-disposition"])
            print_page = owner.get(card + "/print").text
            self.assertIn("60 × 30 мм", print_page)
        good = guest.post(self.prefix + "/login", follow_redirects=False, data={
            "username": "owner", "password": self.password, "next": card,
        })
        self.assertEqual(card, good.headers["location"])
        bad = guest.post(self.prefix + "/login", follow_redirects=False, data={
            "username": "owner", "password": self.password, "next": "//example.test/",
        })
        self.assertTrue(bad.headers["location"].startswith(self.prefix + "/dashboard"))

    def test_scanned_reagent_displays_its_full_name_across_accounts(self):
        from PIL import ImageDraw
        from services.inventory_labels import inventory_label

        name = "Эталон пищевого красителя"
        card = self.prefix + "/inventory/reagent/demo-dye?user=gavrilovmaster"
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.ReagentDB(id="demo-dye", user_id="biolab-demo", name=name,
                                    location="Закрытая ячейка", concentration="Внутренняя запись"))
        for reader in (self.request(), self.request("observer")):
            page = reader.get(card)
            self.assertEqual(200, page.status_code)
            self.assertIn(f"<h1>{name}</h1>", page.text)
            self.assertNotIn("Закрытая ячейка", page.text)
            self.assertNotIn("Внутренняя запись", page.text)
            self.assertNotIn("Термопринтер по USB", page.text)

        lines = []
        draw_text = ImageDraw.ImageDraw.text

        def capture(draw, position, value, **kwargs):
            lines.append(value)
            return draw_text(draw, position, value, **kwargs)

        for dpi in (203, 300):
            for output in ("png", "tspl"):
                lines.clear()
                with mock.patch.object(ImageDraw.ImageDraw, "text", capture):
                    inventory_label("https://labjournal.tech/inventory/reagent/demo-dye",
                                    name, "Реактив · demo-dye", output, dpi, 60, 30)
                self.assertEqual(name, " ".join(lines[:-1]))
                self.assertEqual("Реактив · demo-dye", lines[-1])

    def test_equipment_qr_discloses_description_only_after_owner_enables_it(self):
        import re

        owner = self.request("owner")
        guest = self.request()
        outsider = self.request("observer")
        item_id = "test-shared-equipment"
        card = self.prefix + "/inventory/equipment/" + item_id
        endpoint = card + "/qr-visibility"
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.EquipmentDB(id=item_id, owner_id="owner", name="Оптический прибор",
                                      description="Первая строка\nВторая <строка>"))
        private = guest.get(card, params={"user": "owner"})
        self.assertIn("Войти в Lab-Journal", private.text)
        self.assertNotIn("Оптический прибор", private.text)
        self.assertIn("text/html", private.headers["content-type"])
        owner_page = owner.get(card)
        token = re.search(r'name="token" value="([a-f0-9]{64})"', owner_page.text).group(1)
        self.assertEqual(403, outsider.post(endpoint, data={"token": token, "visibility": "public"}).status_code)
        self.assertEqual(303, owner.post(endpoint, data={"token": token, "visibility": "public"},
                                         follow_redirects=False).status_code)
        for reader in (guest, outsider):
            scan = reader.get(card)
            self.assertEqual(200, scan.status_code)
            self.assertIn("Оптический прибор", scan.text)
            self.assertIn("Первая строка\nВторая &lt;строка&gt;", scan.text)
            self.assertNotIn("Термопринтер по USB", scan.text)
            self.assertNotIn("Владелец", scan.text)
            self.assertIn("noindex", scan.headers["X-Robots-Tag"])
        self.assertEqual(401, guest.get(self.prefix + f"/api/inventory/equipment/{item_id}/qr").status_code)
        self.assertEqual(303, owner.post(endpoint, data={"token": token, "visibility": "private"},
                                         follow_redirects=False).status_code)
        self.assertNotIn("Первая строка", guest.get(card).text)
        listing = owner.get(self.prefix + "/equipment")
        self.assertRegex(listing.text, r'data-lucide="qr-code"[^>]+></i>\s*QR-код')

    def test_print_bridge_keeps_jobs_in_the_pairing_session(self):
        import base64

        owner = self.request("owner")
        other_login = self.request("owner")
        outsider = self.request("observer")
        agent = self.request()
        bridge = self.prefix + "/api/print-bridge"
        browser_headers = {"X-Lab-Journal-Print": "1"}
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.ConsumableDB(id="relay-label", user_id="owner", name="Кюветы"))
        self.assertEqual(403, owner.post(bridge + "/pair").status_code)
        code = owner.post(bridge + "/pair", headers=browser_headers).json()["code"]
        self.assertEqual("unpaired", other_login.get(bridge + "/status", headers=browser_headers).json()["state"])
        paired = agent.post(bridge + "/agent/pair", json={"code": code})
        self.assertEqual(200, paired.status_code)
        self.assertEqual("no-store", paired.headers["Cache-Control"])
        self.assertEqual(401, agent.post(bridge + "/agent/pair", json={"code": code}).status_code)
        token = {"Authorization": "Bearer " + paired.json()["token"]}
        job = {"mode": "serial", "kind": "consumable", "item_id": "relay-label",
               "serial_port": "/dev/cu.usbserial-A01", "width": 60, "height": 30}
        self.assertEqual(409, other_login.post(bridge + "/job", json=job, headers=browser_headers).status_code)
        outsider_code = outsider.post(bridge + "/pair", headers=browser_headers).json()["code"]
        self.assertEqual(200, agent.post(bridge + "/agent/pair", json={"code": outsider_code}).status_code)
        self.assertEqual(404, outsider.post(bridge + "/job", json=job, headers=browser_headers).status_code)
        queued = owner.post(bridge + "/job", json=job, headers=browser_headers)
        self.assertEqual(202, queued.status_code)
        self.assertEqual(401, agent.post(bridge + "/agent/job").status_code)
        job_id = queued.json()["id"]
        received = agent.post(bridge + "/agent/job", headers=token).json()["job"]
        self.assertEqual(job_id, received["id"])
        label = owner.get(self.prefix + "/api/inventory/consumable/relay-label/label",
                          params={"format": "tspl", "width": 60, "height": 30})
        self.assertEqual(label.content, base64.b64decode(received["label"]))
        self.assertEqual(200, agent.post(bridge + "/agent/result", headers=token,
                                       json={"id": job_id, "ok": True}).status_code)
        self.assertEqual(404, other_login.get(bridge + "/job/" + job_id, headers=browser_headers).status_code)
        self.assertTrue(owner.get(bridge + "/job/" + job_id, headers=browser_headers).json()["result"]["ok"])
        self.assertEqual(200, owner.delete(bridge + "/pair", headers=browser_headers).status_code)
        self.assertEqual(401, agent.post(bridge + "/agent/job", headers=token).status_code)

    def test_image_access_and_attachment_quota(self):
        owner = self.request("owner")
        member = self.request("member")
        exp, node, route = self.experiment(owner)
        with self.m.SessionLocal() as db:
            before = self.m._user_storage_bytes("owner", db)
        out = owner.post(self.prefix + f"/api/experiment/{exp}/files/upload", files={
            "file": ("test.txt", b"example file", "text/plain")})
        self.assertEqual(200, out.status_code)
        file_id = out.json()["file_id"]
        with self.m.SessionLocal() as db:
            self.assertEqual(before + 12, self.m._user_storage_bytes("owner", db))
        self.assertEqual(404, member.get(self.prefix + f"/api/experiment/{exp}/files/{file_id}/download").status_code)
        fixture = io.BytesIO()
        Image.new("RGB", (2, 2)).save(fixture, format="PNG")
        image = owner.post(self.prefix + "/api/upload", data={"exp_id": exp}, files={
            "file": ("photo.png", fixture.getvalue(), "image/png")})
        self.assertEqual(200, image.status_code)
        url = image.json()["url"]
        self.assertEqual(200, owner.get(url).status_code)
        self.assertEqual(404, member.get(url).status_code)
        self.assertEqual(404, self.request().get(url).status_code)
        with self.m.SessionLocal() as db:
            self.assertEqual(before + 12 + len(fixture.getvalue()), self.m._user_storage_bytes("owner", db))
        guest = self.request()
        publish = self.prefix + f"/experiment/owner/{exp}/toggle_public"
        self.assertEqual(
            302,
            owner.post(publish, data={"password": self.password}, follow_redirects=False).status_code,
        )
        self.assertEqual(404, guest.get(url).status_code)
        self.assertEqual(200, owner.post(self.prefix + "/api/node/save", json={
            "exp_id": exp, "node_id": node, "html": f'<img src="{url}" alt="Fixture">', "revision": 0,
        }).status_code)
        self.assertEqual(fixture.getvalue(), guest.get(url).content)
        self.assertEqual(302, owner.post(publish, follow_redirects=False).status_code)
        self.assertEqual(404, guest.get(url).status_code)
        admin = self.admin()
        remove = admin.post(self.prefix + self.m.LAB_ADMIN_PATH + "/delete_experiment", json={"exp_id": exp})
        self.assertEqual(200, remove.status_code)
        self.assertFalse(self.m._media_path(url.rsplit("/", 1)[-1]))
        with self.m.SessionLocal() as db:
            self.assertFalse(db.query(self.m.ExperimentFileDB).filter_by(exp_id=exp).first())
            self.assertFalse(db.query(self.m.NodeNotesDB).filter_by(exp_id=exp).first())

    def test_membership_and_task_dates(self):
        owner, member, observer = (self.request(name) for name in ("owner", "member", "observer"))
        project = owner.post(self.prefix + "/api/projects", json={"name": "Audit project"}).json()["id"]
        url = self.prefix + "/api/projects/" + project
        self.assertEqual(404, observer.get(url).status_code)
        invitation = owner.post(url + "/invite", json={}).json()["code"]
        self.assertEqual(200, member.post(self.prefix + f"/api/invite/{invitation}/accept", json={}).status_code)
        self.assertEqual("owner", owner.get(url).json()["invites"][0]["created_by"])
        self.assertEqual([], member.get(url).json()["invites"])
        index = member.get(self.prefix + "/api/projects", params={"user": "member"}).json()["items"]
        self.assertIn(project, {row["id"] for row in index})
        invalid = member.post(url + "/tasks", json={"title": "Task", "start_date": "2027-03-10", "end_date": "2027-03-07"})
        self.assertEqual(422, invalid.status_code)
        valid = member.post(url + "/tasks", json={"title": "Task", "start_date": "2027-03-07", "end_date": "2027-03-10"})
        self.assertEqual(200, valid.status_code)
        self.assertEqual(404, member.delete(url).status_code)

    def test_project_board_persists_member_moves_and_preserves_jira_card(self):
        from bs4 import BeautifulSoup

        owner, member, outsider = (self.request(name) for name in ("owner", "member", "observer"))
        project = owner.post(self.prefix + "/api/projects", json={"name": "Board fixture"}).json()["id"]
        api = self.prefix + "/api/projects/" + project
        self.addCleanup(owner.delete, api)
        self.assertEqual(200, owner.post(api + "/members", json={"username": "member"}).status_code)
        fields = {"title": "Сравнить образцы", "assignee": "member", "priority": "Высокий",
                  "description": "Серия 3", "start_date": "2027-03-09", "end_date": "2027-03-10"}
        task = owner.post(api + "/tasks", json=fields).json()["id"]
        task_url = api + "/tasks/" + task
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.JiraTaskLinkDB(task_id=task, project_id=project, issue_key="LAB-123"))

        columns = {"Открыто": "Список задач", "В работе": "В работе", "На паузе": "На паузе",
                   "На проверке": "Проверка", "Завершено": "Выполнено"}
        for status in ("В работе", "На паузе", "На проверке", "Завершено", "Открыто"):
            with self.subTest(status=status):
                self.assertEqual(200, member.put(task_url, json={"status": status}).status_code)
                page = owner.get(self.prefix + "/projects", params={"user": "owner", "project": project})
                self.assertEqual(200, page.status_code)
                board = BeautifulSoup(page.text, "html.parser")
                headings = [h.get_text(strip=True) for h in board.select(".kanban-col h3")]
                self.assertEqual(list(columns.values()), headings)
                self.assertIn("Только мои задачи", board.get_text())
                cards = board.select(f'.task-card[data-task-id="{task}"]')
                self.assertEqual(1, len(cards))
                card = cards[0]
                column = card.find_parent(class_="kanban-col")
                self.assertEqual(columns[status], column.h3.get_text(strip=True))
                self.assertEqual("member", card["data-assignee"])
                for text in ("LAB-123", fields["title"], "member"):
                    self.assertIn(text, card.get_text())

        self.assertEqual(422, member.put(task_url, json={"status": "Несуществующий"}).status_code)
        self.assertEqual(404, outsider.put(task_url, json={"status": "На паузе"}).status_code)
        saved = owner.get(api).json()["tasks"][0]
        self.assertEqual("Открыто", saved["status"])
        self.assertEqual(fields, {key: saved[key] for key in fields})

    def test_booking_overlap_and_identity(self):
        owner = self.request("owner")
        base = self.prefix + "/api/equipment"
        item = owner.post(base + "/add", json={"name": "Fixture device"}).json()["id"]
        ids = []
        for begin, end in (("2027-04-01", "2027-04-04"), ("2027-04-03", "2027-04-05")):
            booking = owner.post(base + "/book", json={"equipment_id": item, "start_date": begin, "end_date": end})
            self.assertEqual(200, booking.status_code)
            ids.append(booking.json()["id"])
        self.assertEqual(200, owner.post(base + "/booking/approve", json={"id": ids[0]}).status_code)
        self.assertEqual(409, owner.post(base + "/booking/approve", json={"id": ids[1]}).status_code)

    def test_equipment_sessions_exclude_other_operators_and_open_repair_task(self):
        owner, member, observer = (self.request(name) for name in ("owner", "member", "observer"))
        with self.m.SessionLocal() as db:
            friendship = db.query(self.m.FriendDB).filter_by(user_id="owner", friend_id="member").first()
            if friendship is None:
                friendship = self.m.FriendDB(user_id="owner", friend_id="member")
                db.add(friendship)
            previous_status = friendship.status
            friendship.status = "accepted"
            db.commit()
            friendship_id = friendship.id

        def reset_friendship():
            with self.m.SessionLocal() as db:
                friendship = db.get(self.m.FriendDB, friendship_id)
                if previous_status is None:
                    db.delete(friendship)
                else:
                    friendship.status = previous_status
                db.commit()

        self.addCleanup(reset_friendship)
        item = owner.post(self.prefix + "/api/equipment/add", json={"name": "Run fixture"}).json()["id"]
        equipment = self.prefix + "/api/equipment"
        booking = member.post(equipment + "/book", json={"equipment_id": item, "start_date": "2027-03-30",
                                                          "end_date": "2027-03-31"}).json()
        ref = {"id": booking["id"]}
        self.assertEqual(200, owner.post(equipment + "/booking/approve", json=ref).status_code)
        self.assertEqual(404, member.post(equipment + "/booking/complete", json=ref).status_code)
        self.assertEqual(200, owner.post(equipment + "/booking/complete", json=ref).status_code)
        self.assertEqual(409, owner.post(equipment + "/booking/complete", json=ref).status_code)
        card = self.prefix + f"/inventory/equipment/{item}"
        self.assertIn("Начать работу", member.get(card).text)
        self.assertNotIn("Начать работу", observer.get(card).text)
        now = datetime.datetime.fromisoformat("2027-04-01T14:00:00+03:00")
        with mock.patch.object(self.m, "_operation_timestamp", return_value=now):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as workers:
                requests = [workers.submit(client.post, card + "/runs/start", data={"analysis": "Analysis A"},
                                           follow_redirects=False) for client in (owner, member)]
                self.assertEqual([303, 409], sorted(result.result().status_code for result in requests))
        with self.m.SessionLocal() as db:
            run = db.query(self.m.EquipmentRunDB).filter_by(equipment_id=item).one()
            run_id, operator = run.id, run.operator
        winner, other = (owner, member) if operator == "owner" else (member, owner)
        finish = card + f"/runs/{run_id}/finish"
        self.assertEqual(404, other.post(finish).status_code)
        with mock.patch.object(self.m, "_operation_timestamp", return_value=now + datetime.timedelta(minutes=30)):
            self.assertEqual(303, winner.post(finish, data={"analysis": "Analysis A", "result": "=2+2"},
                                               follow_redirects=False).status_code)
        export = self.prefix + f"/api/equipment/{item}/runs.csv?start=2027-04-01&end=2027-04-01"
        self.assertIn("1800,0.5000,Analysis A,'=2+2", owner.get(export).text)
        self.assertIn('name="format" value="excel"', owner.get(card).text)
        file = owner.get(export + "&format=excel").content
        self.assertTrue(file.startswith(b"\xef\xbb\xbf"))
        row, = csv.DictReader(io.StringIO(file.decode("utf-8-sig")), delimiter=";")
        self.assertEqual(8, len(row))
        self.assertEqual(("1800", "0,5000", "Analysis A", "'=2+2"),
                         (row["Секунды"], row["Часы"], row["Анализ"], row["Результат"]))
        self.assertNotIn("Analysis A", owner.get(export + "&operator=observer").text)
        self.assertEqual(404, observer.get(export).status_code)
        self.assertEqual(303, member.post(card + "/repairs", data={"description": "Неисправен датчик"},
                                          follow_redirects=False).status_code)
        self.assertEqual(409, owner.post(card + "/runs/start").status_code)
        self.assertIn("Неисправен датчик", owner.get(self.prefix + "/equipment?user=owner").text)
        self.assertIn("Задач на ремонт: 1", owner.get(card).text)
        self.assertNotIn("Задач на ремонт: 1", member.get(card).text)
        with self.m.SessionLocal() as db:
            repair_id = db.query(self.m.EquipmentRepairDB).filter_by(equipment_id=item, assignee="owner").one().id
        resolve = card + f"/repairs/{repair_id}/resolve"
        self.assertEqual(404, member.post(resolve).status_code)
        self.assertEqual(303, owner.post(resolve, follow_redirects=False).status_code)
        self.assertIn("Начать работу", member.get(card).text)

    def test_project_operations_and_jira_import_keep_local_hours(self):
        owner, member, observer = (self.request(name) for name in ("owner", "member", "observer"))
        project = owner.post(self.prefix + "/api/projects", json={"name": "Operations fixture"}).json()["id"]
        api = self.prefix + f"/api/projects/{project}"
        view = self.prefix + f"/projects/{project}"
        self.addCleanup(owner.delete, api)
        self.assertEqual(200, owner.post(api + "/members", json={"username": "member"}).status_code)
        task = owner.post(api + "/tasks", json={"title": "Calibration fixture", "start_date": "2027-03-09",
                                                "end_date": "2027-03-10"}).json()["id"]
        query = "?month=2027-03&start=2027-03-01&end=2027-03-31"
        self.assertIn("Calibration fixture", member.get(view + "/operations" + query).text)
        self.assertEqual(404, observer.get(view + "/operations" + query).status_code)
        work = {"task_id": task, "date": "2027-03-10", "minutes": 60}
        self.assertEqual(404, observer.post(api + "/worklogs", json=work).status_code)
        self.assertEqual(201, member.post(api + "/worklogs", json=work).status_code)
        self.assertEqual(303, owner.post(view + "/worklogs", data={**work, "minutes": 30},
                                         follow_redirects=False).status_code)

        def jira_request(request):
            self.assertEqual("Bearer fixture-pat", request.headers["authorization"])
            self.assertEqual("GET", request.method)
            if request.url.path == "/jira/rest/api/2/search":
                self.assertIn('project = "FIX"', request.url.params["jql"])
                return httpx.Response(200, json={"total": 1, "issues": [{"key": "FIX-1", "fields": {
                    "summary": "Imported fixture", "status": {"statusCategory": {"key": "done"}},
                    "assignee": {"name": "member"}, "duedate": "2027-03-12",
                }}]})
            self.assertEqual("/jira/rest/api/2/issue/FIX-1/worklog", request.url.path)
            return httpx.Response(200, json={"total": 1, "worklogs": [{
                "id": "1", "started": "2027-03-12T10:00:00+0300", "timeSpentSeconds": 900,
                "author": {"displayName": "Jira Fixture"}, "comment": "Tempo fixture",
            }]})

        with mock.patch.dict(os.environ, {"LABJOURNAL_JIRA_URL": "https://jira.example.com/jira",
                                         "LABJOURNAL_JIRA_TOKEN": "fixture-pat",
                                         "LABJOURNAL_JIRA_PROJECTS": f'{{"{project}":"FIX"}}'}):
            dates = {"start": "2027-03-01", "end": "2027-03-31"}
            jira_import = view + "/jira/import"
            self.assertEqual(404, member.post(jira_import, data=dates).status_code)
            for _ in range(2):
                jira_client = httpx.Client(transport=httpx.MockTransport(jira_request))
                with mock.patch.object(self.m.httpx, "Client", return_value=jira_client):
                    response = owner.post(jira_import, data=dates, follow_redirects=False)
                self.assertEqual(303, response.status_code, response.text)
            rendered = owner.get(view + "/operations" + query)
            self.assertIn("Tempo fixture", rendered.text)
            self.assertIn("https://jira.example.com/jira/browse/FIX-1", rendered.text)
        exchange = api + "/exchange" + query
        self.assertEqual(404, member.get(exchange).status_code)
        content = owner.get(exchange).json()
        self.assertCountEqual([None, "FIX-1"], [row["jira_key"] for row in content["tasks"]])
        imported = next(row["id"] for row in content["tasks"] if row["jira_key"] == "FIX-1")
        event, = member.get(f"{api}/tasks/{imported}/history").json()["history"]
        self.assertEqual((None, "Выполнено", "owner", "jira_api"),
                         (event["from_column"], event["to_column"], event["actor"], event["source"]))
        self.assertEqual([900, 1800, 3600], sorted(row["seconds"] for row in content["worklogs"]))
        filtered = member.get(api + "/worklogs.csv" + query + "&author=member").text
        self.assertIn("3600,1.0000", filtered)
        self.assertNotIn("Tempo fixture", filtered)
        self.assertIn('name="format" value="excel"', member.get(view + "/operations" + query).text)
        file = member.get(api + "/worklogs.csv" + query + "&author=member&format=excel").content
        row, = csv.DictReader(io.StringIO(file.decode("utf-8-sig")), delimiter=";")
        self.assertEqual(7, len(row))
        self.assertEqual(("member", "3600", "1,0000"), (row["Сотрудник"], row["Секунды"], row["Часы"]))

    def test_task_history_existing_link_in_backlog_and_cleanup(self):
        owner = self.request("owner")
        project = owner.post(self.prefix + "/api/projects", json={"name": "Legacy tasks"}).json()["id"]
        api = f"{self.prefix}/api/projects/{project}"
        self.addCleanup(owner.delete, api)
        # Simulate a linked card from before initial states were recorded.
        task = "legacy-linked-card"
        endpoint = api + "/tasks/" + task
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.ProjectTaskDB(id=task, title="Original", project_id=project))
            db.flush()
            db.query(self.m.ProjectTaskDB).filter_by(id=task).update({"status": None})
            db.add(self.m.JiraTaskLinkDB(task_id=task, project_id=project, issue_key="LEG-42"))
        self.assertEqual([], owner.get(endpoint + "/history").json()["history"])
        data = "Key,Summary,Assignee,Status\nLEG-42,Original,owner,Done\n"
        for _ in range(2):
            result = owner.post(api + "/jira/import", files={"file": ("sample.csv", data, "text/csv")})
            self.assertEqual(200, result.status_code)
        self.assertEqual(200, owner.put(endpoint, json={"status": "Выполнено", "title": "New title"}).status_code)
        history = owner.get(endpoint + "/history").json()["history"]
        self.assertEqual([("Список задач", "Выполнено"), (None, "Список задач")],
                         [(row["from_column"], row["to_column"]) for row in history])
        self.assertEqual(200, owner.delete(endpoint).status_code)
        self.assertEqual(404, owner.get(endpoint + "/history").status_code)
        with self.m.SessionLocal() as db:
            self.assertFalse(db.query(self.m.ProjectTaskTransitionDB).filter_by(task_id=task).first())

    def test_task_history_concurrent_moves_form_a_chain(self):
        import threading
        owner, member = self.request("owner"), self.request("member")
        project = owner.post(self.prefix + "/api/projects", json={"name": "Moving tasks"}).json()["id"]
        api = f"{self.prefix}/api/projects/{project}"
        self.addCleanup(owner.delete, api)
        self.assertEqual(200, owner.post(api + "/members", json={"username": "member"}).status_code)
        task = owner.post(api + "/tasks", json={"title": "Measure"}).json()["id"]
        endpoint = api + "/tasks/" + task
        barrier = threading.Barrier(2)

        def move(client, status):
            barrier.wait(timeout=10)
            return client.put(endpoint, json={"status": status}).status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            writes = [pool.submit(move, owner, "На паузе"), pool.submit(move, member, "В работе")]
            self.assertEqual([200, 200], [f.result() for f in writes])
        last, first, created = owner.get(endpoint + "/history").json()["history"]
        self.assertEqual((None, "Список задач", "created"),
                         (created["from_column"], created["to_column"], created["source"]))
        self.assertEqual("Список задач", first["from_column"])
        self.assertEqual(first["to_column"], last["from_column"])
        self.assertEqual({"owner": "На паузе", "member": "В работе"},
                         {event["actor"]: event["to_column"] for event in (first, last)})
        self.assertEqual(owner.get(api).json()["tasks"][0]["status"], last["to_column"])

    def test_task_history_tracks_file_imports_and_member_moves_only_when_status_changes(self):
        owner, member, outsider = (self.request(name) for name in ("owner", "member", "observer"))

        def create_project(name):
            project = owner.post(self.prefix + "/api/projects", json={"name": name}).json()["id"]
            api = self.prefix + "/api/projects/" + project
            self.addCleanup(owner.delete, api)
            return api

        api, other = create_project("History fixture"), create_project("Other project")
        self.assertEqual(200, owner.post(api + "/members", json={"username": "member"}).status_code)

        def upload(status):
            csv_data = f"Issue key,Summary,Assignee,Status\nLAB-7,Calibration,member,{status}\n"
            response = owner.post(api + "/jira/import", files={"file": ("tasks.csv", csv_data, "text/csv")})
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual([], response.json()["errors"])

        upload("To Do")
        task, = owner.get(api).json()["tasks"]
        path = f"/tasks/{task['id']}"
        history = api + path + "/history"
        initial = owner.get(history).json()["history"]
        self.assertEqual(1, len(initial))
        upload("To Do")
        self.assertEqual(initial, member.get(history).json()["history"])
        self.assertEqual(404, outsider.get(history).status_code)
        self.assertEqual(404, owner.get(other + path + "/history").status_code)

        for status in ("В работе", "Открыто", "Открыто"):
            move = member.put(api + path, json={"status": status, "actor": "owner"})
            self.assertEqual(200, move.status_code)
        self.assertEqual(422, member.put(api + path, json={"status": "Invalid"}).status_code)
        upload("Done")
        upload("Done")

        events = member.get(history).json()["history"]
        self.assertEqual(events, owner.get(history).json()["history"])
        self.assertEqual([
            ("Список задач", "Выполнено", "owner", "jira_file"),
            ("В работе", "Список задач", "member", "board"),
            ("Список задач", "В работе", "member", "board"),
            (None, "Список задач", "owner", "jira_file"),
        ], [(e["from_column"], e["to_column"], e["actor"], e["source"]) for e in events])
        self.assertEqual(4, len({e["id"] for e in events}))
        times = [datetime.datetime.fromisoformat(e["changed_at"].replace("Z", "+00:00")) for e in events]
        self.assertTrue(all(t.utcoffset() == datetime.timedelta(0) for t in times))
        self.assertEqual(sorted(times, reverse=True), times)

    def test_jira_file_import_updates_by_project_and_key_without_losing_local_data(self):
        owner, member, outsider = (self.request(name) for name in ("owner", "member", "observer"))

        def create_project(name):
            project = owner.post(self.prefix + "/api/projects", json={"name": name}).json()["id"]
            api = self.prefix + "/api/projects/" + project
            self.addCleanup(owner.delete, api)
            self.assertEqual(200, owner.post(api + "/members", json={"username": "member"}).status_code)
            return api

        def upload(api, file, counts):
            response = owner.post(api + "/jira/import", files={"file": file})
            self.assertEqual(200, response.status_code, response.text)
            report = response.json()
            self.assertEqual(counts, (report["created"], report["updated"], report["unchanged"]))
            return report["errors"]

        api, other = create_project("Import fixture"), create_project("Independent fixture")
        header = "Issue key,Summary,Assignee,Status\n"
        initial = ("tasks.csv", header + "LAB-1,First,owner,Done\nLAB-2,Keep,member,Done\n", "text/csv")
        for client in (member, outsider):
            self.assertEqual(404, client.post(api + "/jira/import", files={"file": initial}).status_code)
        bad = ("invalid.csv", "Unknown,Summary\nLAB-1,Missing key header\n", "text/csv")
        self.assertEqual(422, owner.post(api + "/jira/import", files={"file": bad}).status_code)
        self.assertEqual([], upload(api, initial, (2, 0, 0)))
        self.assertEqual([], upload(api, initial, (0, 0, 2)))
        before = {task["jira_key"]: task for task in owner.get(api).json()["tasks"]}
        task_id = before["LAB-1"]["id"]
        local = {"description": "Серия 3", "priority": "Высокий", "start_date": "2027-03-09", "end_date": "2027-03-10"}
        self.assertEqual(200, owner.put(api + "/tasks/" + task_id, json=local).status_code)
        work = {"task_id": task_id, "date": "2027-03-09", "minutes": 45, "description": "Calibration"}
        self.assertEqual(201, member.post(api + "/worklogs", json=work).status_code)

        issue = ('issues.json', b'{"issues":[{"key":"LAB-1","fields":{"summary":"Separate",'
                 b'"assignee":{"name":"member"},"status":{"name":"Done"}}}]}', "application/json")
        self.assertEqual([], upload(other, issue, (1, 0, 0)))
        mixed = ("tasks.csv", header + "lab-1,Updated,member,In Progress\nLAB-2,Invalid,owner,Unknown status\n"
                 "LAB-3,Conflict A,owner,Done\nLAB-3,Conflict B,member,Done\nLAB-4,New,member,Done\n", "text/csv")
        errors = upload(api, mixed, (1, 1, 0))
        self.assertCountEqual([(3, "LAB-2", "Invalid"), (4, "LAB-3", "Conflict A"), (5, "LAB-3", "Conflict B")],
                              [(row["row"], row["key"], row["title"]) for row in errors])
        self.assertTrue(all(row["reason"] for row in errors))
        tasks = owner.get(api).json()["tasks"]
        self.assertCountEqual(["LAB-1", "LAB-2", "LAB-4"], [task["jira_key"] for task in tasks])
        saved = {task["jira_key"]: task for task in tasks}
        self.assertEqual(before["LAB-2"], saved["LAB-2"])
        self.assertEqual({**before["LAB-1"], **local, "title": "Updated", "assignee": "member", "status": "В работе"},
                         saved["LAB-1"])
        log, = owner.get(api + "/exchange?start=2027-03-01&end=2027-03-31").json()["worklogs"]
        self.assertEqual((task_id, 2700, "Calibration"), (log["task_id"], log["seconds"], log["description"]))
        separate, = owner.get(other).json()["tasks"]
        self.assertNotEqual(task_id, separate["id"])
        self.assertEqual(("LAB-1", "Separate", "member", "Завершено"),
                         (separate["jira_key"], separate["title"], separate["assignee"], separate["status"]))

    def test_jira_export_maps_members_and_never_grants_project_access(self):
        owner, observer = self.request("owner"), self.request("observer")
        project = owner.post(self.prefix + "/api/projects", json={"name": "Jira labels"}).json()["id"]
        url = self.prefix + "/api/projects/" + project
        self.addCleanup(owner.delete, url)
        with self.m.SessionLocal.begin() as db:
            for username in ("jira_anna", "jira_max_1", "jira_max_2"):
                db.add(self.m.UserDB(username=username, display_name="Анна" if username == "jira_anna" else "Макс"))
                db.add(self.m.ProjectMemberDB(project_id=project, username=username))
        export = ("Ключ;Название;Исполнитель;Статус\n"
                  "KEY-1;A;Анна;В работе\nKEY-2;B;Макс;Проверка\n"
                  "KEY-3;C;observer;На паузе\nKEY-4;D;Иван Петров;Выполнено\n")
        response = owner.post(url + "/jira/import", files={"file": ("sample.csv", export, "text/csv")})
        self.assertEqual(200, response.status_code)
        report = response.json()
        self.assertEqual(2, report["external"])
        self.assertEqual(["KEY-2"], [e["key"] for e in report["errors"]])
        saved = owner.get(url).json()
        self.assertEqual({"KEY-1": "jira_anna", "KEY-3": "observer", "KEY-4": "Иван Петров"},
                         {t["jira_key"]: t["assignee"] for t in saved["tasks"]})
        self.assertNotIn("observer", saved["members"])
        self.assertEqual(404, observer.get(url).status_code)

    def test_jira_cloud_import_paginates_and_flattens_rich_text(self):
        owner = self.request("owner")
        project = owner.post(self.prefix + "/api/projects", json={"name": "Jira Cloud fixture"}).json()["id"]
        api = self.prefix + f"/api/projects/{project}"
        self.addCleanup(owner.delete, api)
        settings = {"LABJOURNAL_JIRA_URL": "https://fixture.atlassian.net",
                    "LABJOURNAL_JIRA_TOKEN": "fixture-token", "LABJOURNAL_JIRA_EMAIL": "test@example.com",
                    "LABJOURNAL_JIRA_CLOUD_ID": "7495b5fe-6101-423b-84e8-0a0caed24612",
                    "LABJOURNAL_JIRA_PROJECTS": f'{{"{project}":"LAB"}}'}
        prefix = f'/ex/jira/{settings["LABJOURNAL_JIRA_CLOUD_ID"]}/rest/api/3'
        description = {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "Первая строка"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "Вторая строка"}]},
        ]}
        calls = []

        def jira_request(request):
            self.assertEqual("GET", request.method)
            self.assertEqual("api.atlassian.com", request.url.host)
            self.assertEqual("Basic " + base64.b64encode(b"test@example.com:fixture-token").decode(),
                             request.headers["authorization"])
            path = request.url.path.removeprefix(prefix)
            if path == "/search/jql":
                self.assertIn('project = "LAB"', request.url.params["jql"])
                token = request.url.params.get("nextPageToken")
                calls.append(token)
                self.assertIn(token, (None, "page-2"))
                fields = {"summary": "Cloud fixture", "description": description,
                          "status": {"statusCategory": {"key": "done"}}, "duedate": "2027-03-10"}
                if token is None:
                    return httpx.Response(200, json={"isLast": False, "nextPageToken": "page-2",
                                                      "issues": [{"key": "LAB-1", "fields": fields}]})
                return httpx.Response(200, json={"isLast": True, "issues": [{"key": "LAB-2", "fields": fields}]})
            self.assertIn(path, ("/issue/LAB-1/worklog", "/issue/LAB-2/worklog"))
            return httpx.Response(200, json={"total": 1, "worklogs": [{
                "id": path.split("/")[-2], "started": "2027-03-12T10:00:00.000+0300", "timeSpentSeconds": 2700,
                "author": {"displayName": "Cloud Fixture"}, "comment": description,
            }]})

        dates = {"start": "2027-03-01", "end": "2027-03-31"}
        with mock.patch.dict(os.environ, settings):
            for _ in range(2):
                jira_client = httpx.Client(transport=httpx.MockTransport(jira_request))
                with mock.patch.object(self.m.httpx, "Client", return_value=jira_client):
                    response = owner.post(self.prefix + f"/projects/{project}/jira/import", data=dates,
                                          follow_redirects=False)
                self.assertEqual(303, response.status_code, response.text)
        self.assertEqual([None, "page-2"] * 2, calls)
        content = owner.get(api + "/exchange", params=dates).json()
        self.assertCountEqual(["LAB-1", "LAB-2"], [row["jira_key"] for row in content["tasks"]])
        self.assertEqual({"Первая строка\nВторая строка"}, {row["description"] for row in content["tasks"]})
        self.assertEqual(2, len(content["worklogs"]))
        self.assertEqual({2700}, {row["seconds"] for row in content["worklogs"]})
        self.assertEqual({"Первая строка\nВторая строка"}, {row["description"] for row in content["worklogs"]})

    def test_logout_and_ban_revoke_sessions(self):
        owner = self.request("owner")
        old = owner.cookies[self.m.SESSION_COOKIE]
        owner.get(self.prefix + "/logout", follow_redirects=False)
        with self.m.SessionLocal() as db:
            self.assertIsNone(db.get(self.m.LoginSessionDB, self.m._session_digest(old)))
        member = self.request("member")
        admin = self.admin()
        base = self.prefix + self.m.LAB_ADMIN_PATH
        r = admin.post(base + "/api/user/edit", json={"username": "member", "is_banned": "true"})
        self.assertEqual(200, r.status_code)
        self.assertEqual(401, member.get(self.prefix + "/api/projects", params={"user": "member"}).status_code)
        self.assertEqual(200, admin.post(base + "/api/user/edit", json={"username": "member", "is_banned": "false"}).status_code)
        self.assertEqual(401, member.get(self.prefix + "/api/projects", params={"user": "member"}).status_code)
        anonymous = self.request()
        self.assertEqual(403, anonymous.get(base + "/api/user_dashboard").status_code)

    def test_chat_follows_friendship(self):
        owner, member = (self.request(name) for name in ("owner", "member"))
        api = self.prefix + "/api/friends"
        pair = {"user_id": "owner", "friend_id": "member"}
        self.assertEqual(200, owner.post(api + "/request", json=pair).status_code)
        self.assertEqual(200, member.post(api + "/accept", json={"friend_id": "owner"}).status_code)
        chat = owner.post(api + "/chats/create", json={"other": "member"})
        self.assertEqual(200, chat.status_code)
        room = api + "/chats/" + chat.json()["chat_id"]
        self.assertEqual(200, owner.post(room + "/send", json={"content": "Hello"}).status_code)
        self.assertEqual(200, owner.post(api + "/remove", json=pair).status_code)
        self.assertEqual(403, owner.post(room + "/send", json={"content": "Follow-up"}).status_code)
        self.assertEqual("Hello", member.get(room + "/messages").json()["messages"][0]["content"])

    def test_kernel_fails_closed_when_sandbox_cannot_start(self):
        with mock.patch.object(self.m, "_kernel_sandbox_command", return_value=None):
            output, failed = self.m._run_kernel_subprocess("print(42)", self.temp.name, {})
        self.assertTrue(failed)
        self.assertIn("недоступна", output)
        refusal = subprocess.CompletedProcess(["bwrap"], 1, stdout=b"", stderr=b"Operation not permitted")
        with mock.patch.object(self.m, "_kernel_sandbox_command", return_value=["bwrap"]),                 mock.patch.object(self.m.subprocess, "run", return_value=refusal),                 self.assertLogs("app", level="WARNING"):
            output, failed = self.m._run_kernel_subprocess("print(42)", self.temp.name, {})
        self.assertTrue(failed)
        self.assertIn("остановлено", output)

    def test_user_search_respects_email_privacy(self):
        observer = self.request("observer")
        result = observer.get(self.prefix + "/api/users/search", params={"q": "owner"})
        self.assertEqual(200, result.status_code)
        self.assertEqual([{"username": "owner"}], result.json()["users"])

    def test_experiment_file_inline_preview(self):
        owner = self.request("owner")
        exp, _node, _route = self.experiment(owner)
        fixture = io.BytesIO()
        Image.new("RGB", (4, 4), color=(10, 20, 30)).save(fixture, format="JPEG")
        upload = owner.post(
            self.prefix + f"/api/experiment/{exp}/files/upload",
            files={"file": ("preview.jpg", fixture.getvalue(), "image/jpeg")},
        )
        self.assertEqual(200, upload.status_code)
        file_id = upload.json()["file_id"]
        meta = owner.get(self.prefix + f"/api/experiment/{exp}/files/{file_id}/preview")
        self.assertEqual(200, meta.status_code)
        self.assertEqual("image", meta.json()["kind"])
        view = owner.get(self.prefix + f"/api/experiment/{exp}/files/{file_id}/view")
        self.assertEqual(200, view.status_code)
        self.assertIn("image/", view.headers.get("content-type", ""))

        docx_buf = io.BytesIO()
        doc = Document()
        doc.add_paragraph("Замечания сайт")
        doc.save(docx_buf)
        docx_buf.seek(0)
        doc_upload = owner.post(
            self.prefix + f"/api/experiment/{exp}/files/upload",
            files={
                "file": (
                    "remark.docx",
                    docx_buf.getvalue(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        self.assertEqual(200, doc_upload.status_code)
        doc_id = doc_upload.json()["file_id"]
        doc_preview = owner.get(self.prefix + f"/api/experiment/{exp}/files/{doc_id}/preview")
        self.assertEqual(200, doc_preview.status_code)
        self.assertEqual("docx", doc_preview.json()["kind"])
        self.assertIn("Замечания", doc_preview.json()["html"])

    def test_wiki_page_routes_crud_and_agent_sync(self):
        owner = self.request("owner")
        exp, node, _route = self.experiment(owner)
        wiki_hub = f"{self.prefix}/experiment/owner/{exp}/wiki"
        self.assertEqual(200, owner.get(wiki_hub).status_code)
        self.assertIn("Внутренняя Wiki", owner.get(wiki_hub).text)
        self.assertIn("Wiki-агент", owner.get(wiki_hub).text)

        manual = owner.post(
            self.prefix + "/api/wiki/save",
            json={"exp_id": exp, "title": "Протокол", "content": "# Шаги\n\n1. Взвесить образец."},
        )
        self.assertEqual(200, manual.status_code)
        page_id = manual.json()["page_id"]
        wiki_view = f"{self.prefix}/experiment/owner/{exp}/wiki/{page_id}"
        self.assertEqual(200, owner.get(wiki_view).status_code)
        self.assertIn("Протокол", owner.get(wiki_view).text)

        listing = owner.get(self.prefix + f"/api/experiment/{exp}/wiki/pages")
        self.assertEqual(200, listing.status_code)
        titles = {p["title"] for p in listing.json()["pages"]}
        self.assertIn("Протокол", titles)

        with self.m.SessionLocal() as db:
            notes = db.query(self.m.NodeNotesDB).filter_by(exp_id=exp, node_id=node).first()
            if not notes:
                notes = self.m.NodeNotesDB(
                    id="notes01", exp_id=exp, node_id=node, notes_html="<p>m = 2,5 г</p>", chat_history=[]
                )
                db.add(notes)
            notes.chat_history = [
                {"role": "user", "content": "Зафиксируй массу навески"},
                {"role": "assistant", "content": "Масса 2,5 г записана в журнал."},
            ]
            db.commit()

        stub = "## Цель\n\nОпределить массу.\n\n## Ключевые данные\n\nm = 2,5 г"
        with mock.patch.object(self.m, "wiki_agent_llm_markdown", return_value=self.m.WIKI_AGENT_MARKER + "\n" + stub):
            sync = owner.post(self.prefix + "/api/wiki/agent/sync", json={"exp_id": exp})
        self.assertEqual(200, sync.status_code)
        body = sync.json()
        self.assertTrue(body.get("ok"))
        self.assertFalse(body.get("skipped"))
        agent_page_id = body["page_id"]

        agent_url = f"{self.prefix}/experiment/owner/{exp}/wiki/{agent_page_id}"
        self.assertEqual(200, owner.get(agent_url).status_code)
        self.assertIn(self.m.WIKI_AGENT_TITLE, owner.get(agent_url).text)

        with self.m.SessionLocal() as db:
            db.query(self.m.WikiPageDB).filter_by(id=agent_page_id).one().updated_at = "2026-01-01T10:00:00"
            db.query(self.m.WikiPageDB).filter_by(id=page_id).one().updated_at = "2026-02-01T10:00:00"
            legacy_page = self.m.WikiPageDB(
                exp_id=exp, title="Страница без даты обновления", created_at="2026-03-01T10:00:00", updated_at="",
            )
            db.add(legacy_page)
            db.flush()
            legacy_page_id = legacy_page.id
            db.commit()

        hub = owner.get(wiki_hub)
        self.assertEqual(200, hub.status_code)
        self.assertEqual([agent_page_id, legacy_page_id, page_id], [page.id for page in hub.context["pages"]])

        empty_sync = owner.post(self.prefix + "/api/wiki/agent/sync", json={"exp_id": "missing"})
        self.assertEqual(404, empty_sync.status_code)

        member = self.request("member")
        self.assertEqual(404, member.get(wiki_hub).status_code)

    def test_robots_allows_ai_crawlers(self):
        client = TestClient(self.m.app, base_url="https://testserver")
        self.addCleanup(client.close)
        body = client.get(self.prefix + "/robots.txt").text
        self.assertIn("GPTBot", body)
        self.assertIn("OAI-SearchBot", body)
        self.assertIn("Perplexity-User", body)
        self.assertIn("llms-full.txt", body)
        self.assertIn("ai.txt", body)

    def test_sitemap_includes_compare_hub(self):
        client = TestClient(self.m.app, base_url="https://testserver")
        self.addCleanup(client.close)
        xml = client.get(self.prefix + "/sitemap.xml").text
        self.assertIn("/sravneniya/", xml)
        self.assertIn("/sravnenie-s-google-docs/", xml)
        self.assertIn("/sravnenie-s-elabftw/", xml)
        self.assertIn("/sravnenie-s-scinote/", xml)
        self.assertIn("/sravnenie-s-labnote/", xml)
        self.assertIn("/labjournal-tech/", xml)
        self.assertIn("/dlya-kafedry/", xml)

    def test_compare_elabftw_returns_200(self):
        client = TestClient(self.m.app, base_url="https://testserver")
        self.addCleanup(client.close)
        response = client.get(self.prefix + "/sravnenie-s-elabftw/")
        self.assertEqual(200, response.status_code)
        self.assertIn("eLabFTW", response.text)
        self.assertIn('"@type":"FAQPage"', response.text.replace(" ", ""))
        self.assertIn("Заменяет ли Lab-Journal eLabFTW?", response.text)

    def test_compare_hub_returns_200(self):
        client = TestClient(self.m.app, base_url="https://testserver")
        self.addCleanup(client.close)
        response = client.get(self.prefix + "/sravneniya/")
        self.assertEqual(200, response.status_code)
        self.assertIn("compare-list", response.text)


if __name__ == "__main__":
    unittest.main()
