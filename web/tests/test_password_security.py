import contextlib
import hashlib
import importlib.util
import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from argon2 import extract_parameters
from argon2.low_level import Type
from fastapi.testclient import TestClient
from sqlalchemy import create_engine


class PasswordSecurity(unittest.TestCase):
    PREFIX = "/bio-notebook"
    PASSWORD = " пароль с пробелами и 🧪 "
    NEW_PASSWORD = "Новый длинный 🔬 пароль" * 4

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
            "BASE_PATH": cls.PREFIX, "NOTEBOOKS_PATH": str(root / "notebooks"),
            "EXPERIMENT_FILES_DIR": str(root / "attachments"), "COOKIE_SECURE": "true",
            "TG_BOT_TOKEN": "", "PASSWORD_SMTP_HOST": "smtp.example.test",
            "PASSWORD_SMTP_FROM": "access@example.test",
        })
        settings.start()
        cls.addClassCleanup(settings.stop)
        spec = importlib.util.spec_from_file_location("biobook_password_test_app", source / "app.py")
        cls.m = importlib.util.module_from_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            spec.loader.exec_module(cls.m)
        cls.addClassCleanup(cls.m.engine.dispose)

    def setUp(self):
        mail = patch.object(self.m, "send_password_mail")
        self.mail = mail.start()
        self.addCleanup(mail.stop)

    def client(self):
        client = TestClient(self.m.app, base_url="https://testserver", follow_redirects=False)
        self.addCleanup(client.close)
        return client

    def post(self, client, path, **data):
        return client.post(self.PREFIX + path, data=data)

    def login(self, client, username, password):
        return self.post(client, "/login", username=username, password=password)

    def add_user(self, username, password=None, **fields):
        defaults = {"email": f"{username}@example.test", "password": self.m.hash_password(self.PASSWORD)}
        if password is not None:
            defaults["password"] = password
        with self.m.SessionLocal.begin() as db:
            db.add(self.m.UserDB(username=username, **(defaults | fields)))

    def read_password(self, username):
        with self.m.SessionLocal() as db:
            return db.get(self.m.UserDB, username).password

    def mail_code(self):
        body = self.mail.call_args.args[2]
        return re.search(r"Код подтверждения: ([A-Za-z0-9_-]{43})", body).group(1)

    def test_registration_applies_policy_and_creates_argon2id_with_independent_salts(self):
        client = self.client()
        for password, error in (
            ("short", "WeakPassword"), ("A" * 257, "WeakPassword"),
            ("password1", "CommonPassword"), ("Bio-Lab-2026", "CommonPassword"),
        ):
            response = self.post(client, "/register", email="argon@example.test", password=password, agree_terms="1")
            self.assertIn(f"error={error}", response.headers["location"])
        for name in ("argon-one", "argon-two"):
            response = self.post(client, "/register", username=name, email=f"{name}@example.test",
                                 password=self.PASSWORD, agree_terms="1")
            self.assertIn("/dashboard", response.headers["location"])
            self.assertIn(self.m.SESSION_COOKIE, client.cookies)
        first, second = (self.read_password(name) for name in ("argon-one", "argon-two"))
        self.assertNotEqual(first.split("$")[4], second.split("$")[4])
        params = extract_parameters(first)
        self.assertEqual((Type.ID, 19456, 2, 1, 16, 32),
                         (params.type, params.memory_cost, params.time_cost, params.parallelism,
                          params.salt_len, params.hash_len))
        self.assertTrue(self.m.verify_password(first, self.PASSWORD))
        self.assertFalse(self.m.verify_password(first, self.PASSWORD.strip()))

    def test_startup_migrates_plaintext_and_protects_legacy_hashes(self):
        legacy = self.legacy_pbkdf2(self.PASSWORD)
        short, long = "legacy short", "старый пароль с пробелами " * 4
        self.add_user("migrate-short", short)
        self.add_user("migrate-long", long)
        self.add_user("migrate-pbkdf2", legacy)
        self.add_user("migrate-yandex", "", auth_provider="yandex")
        self.assertFalse(self.m.verify_password(short, short))
        self.assertFalse(self.m.verify_password(legacy, self.PASSWORD))
        with self.assertLogs("uvicorn.error", level="INFO") as log:
            with TestClient(self.m.app, base_url="https://testserver", follow_redirects=False) as client:
                for username, value in (("migrate-short", short), ("migrate-long", long)):
                    self.assertIn("/dashboard", self.login(client, username, value).headers["location"])
                    self.assertTrue(self.m.verify_password(self.read_password(username), value))
        self.assertFalse(any(secret in str(log.output) for secret in (short, long, legacy)))
        with self.m.SessionLocal() as db:
            for name in ("migrate-short", "migrate-long"):
                self.assertEqual(1, db.get(self.m.UserDB, name).password_was_plaintext)
        wrapped = self.read_password("migrate-pbkdf2")
        self.assertNotIn(legacy[64:], wrapped)
        scheme, salt, argon_hash = wrapped.split(":")
        self.assertEqual(("pbkdf2-sha512", legacy[:64]), (scheme, salt))
        params = extract_parameters(argon_hash)
        self.assertEqual((Type.ID, 19456, 2, 1, 16),
                         (params.type, params.memory_cost, params.time_cost, params.parallelism, params.salt_len))
        self.assertTrue(self.m.verify_password(wrapped, self.PASSWORD))
        self.assertFalse(self.m.verify_password(wrapped, legacy[64:]))
        self.assertEqual("", self.read_password("migrate-yandex"))
        before = self.read_password("migrate-short")
        self.assertEqual((0, 0), self.m.migrate_legacy_passwords(self.m.engine))
        self.assertEqual(before, self.read_password("migrate-short"))
        self.assertEqual(wrapped, self.read_password("migrate-pbkdf2"))

    @staticmethod
    def legacy_pbkdf2(password):
        salt = b"a" * 64
        return salt.decode() + hashlib.pbkdf2_hmac("sha512", password.encode(), salt, 100_000).hex()

    def test_migration_rolls_back_if_hashing_fails(self):
        engine = create_engine("sqlite://", hide_parameters=True)
        self.addCleanup(engine.dispose)
        with engine.begin() as db:
            db.exec_driver_sql("CREATE TABLE users (username PRIMARY KEY, password, password_was_plaintext DEFAULT 0)")
            db.exec_driver_sql("INSERT INTO users (username, password) VALUES ('first', 'test one'), ('second', 'test two')")
        with patch("services.password_hasher.hash_password", side_effect=["test hash", RuntimeError("test failure")]):
            with self.assertRaises(RuntimeError):
                self.m.migrate_legacy_passwords(engine)
        with engine.connect() as db:
            rows = db.exec_driver_sql("SELECT password, password_was_plaintext FROM users ORDER BY username").all()
        self.assertEqual([("test one", 0), ("test two", 0)], rows)

    def test_login_upgrades_pbkdf2_and_uses_generic_failure(self):
        legacy = self.legacy_pbkdf2(self.PASSWORD)
        self.add_user("login-pbkdf2", legacy)
        self.add_user("login-banned", is_banned="true")
        self.add_user("login-yandex-only", "", auth_provider="yandex")
        self.assertEqual((0, 1), self.m.migrate_legacy_passwords(self.m.engine))
        wrapped = self.read_password("login-pbkdf2")
        client = self.client()
        for name in ("missing", "login-pbkdf2", "login-banned", "login-yandex-only"):
            failure = self.login(client, name, "wrong")
            self.assertEqual(self.PREFIX + "/login?error=InvalidCredentials", failure.headers["location"])
        self.assertEqual(wrapped, self.read_password("login-pbkdf2"))
        response = self.login(client, "login-pbkdf2@example.test", self.PASSWORD)
        self.assertIn("/dashboard", response.headers["location"])
        self.assertTrue(self.read_password("login-pbkdf2").startswith("$argon2id$"))

    def test_login_rate_limit_is_source_scoped(self):
        client = self.client()
        for _ in range(12):
            self.assertIn("InvalidCredentials", self.login(client, "rate-target", "dummy").headers["location"])
        response = self.login(client, "rate-target", "dummy")
        self.assertIn("TooManyAttempts", response.headers["location"])
        self.assertIn("InvalidCredentials", self.login(client, "other-target", "dummy").headers["location"])

    def test_change_requires_current_password_and_replaces_previous_sessions(self):
        self.add_user("change-user", password_was_plaintext=1)
        first, other = self.client(), self.client()
        self.login(first, "change-user", self.PASSWORD)
        self.login(other, "change-user", self.PASSWORD)
        prior_session = first.cookies[self.m.SESSION_COOKIE]
        data = {"new_password": self.NEW_PASSWORD, "new_password2": self.NEW_PASSWORD}
        response = self.post(first, "/account/password", current_password="wrong", **data)
        self.assertIn("WrongPassword", response.headers["location"])
        response = self.post(first, "/account/password", current_password=self.PASSWORD, **data)
        self.assertIn("PasswordChanged", response.headers["location"])
        self.assertNotEqual(prior_session, first.cookies[self.m.SESSION_COOKIE])
        denied = other.get(self.PREFIX + "/account?user=change-user")
        self.assertIn("LoginRequired", denied.headers["location"])
        self.assertIn("InvalidCredentials", self.login(other, "change-user", self.PASSWORD).headers["location"])
        self.assertIn("/dashboard", self.login(other, "change-user", self.NEW_PASSWORD).headers["location"])
        with self.m.SessionLocal() as db:
            self.assertEqual(0, db.get(self.m.UserDB, "change-user").password_was_plaintext)

    def test_reset_requires_verified_email_and_single_use_code_and_revokes_sessions(self):
        self.add_user("reset-user")
        signed_in, anonymous = self.client(), self.client()
        self.login(signed_in, "reset-user", self.PASSWORD)
        unknown = self.post(anonymous, "/auth/password/recovery", email="missing@example.test")
        unverified = self.post(anonymous, "/auth/password/recovery", email="reset-user@example.test")
        self.assertEqual(unknown.headers["location"], unverified.headers["location"])
        self.mail.assert_not_called()
        failed = self.post(signed_in, "/account/recovery-email", action="send", current_password="wrong")
        self.assertIn("WrongPassword", failed.headers["location"])
        self.mail.assert_not_called()
        self.post(signed_in, "/account/recovery-email", action="send", current_password=self.PASSWORD)
        verify_code = self.mail_code()
        data = {"new_password": self.NEW_PASSWORD, "new_password2": self.NEW_PASSWORD}
        self.assertIn("InvalidCode", self.post(anonymous, "/auth/password/reset", code=verify_code,
                                               **data).headers["location"])
        result = self.post(signed_in, "/account/recovery-email", action="verify", code=verify_code)
        self.assertIn("RecoveryEmailVerified", result.headers["location"])
        valid = self.post(anonymous, "/auth/password/recovery", email="RESET-USER@example.test")
        self.assertEqual(unknown.headers["location"], valid.headers["location"])
        code = self.mail_code()
        self.assertNotIn(code, valid.headers["location"])
        with self.m.SessionLocal() as db:
            self.assertIsNone(db.get(self.m.PasswordCodeDB, code))
            self.assertIsNotNone(db.get(self.m.PasswordCodeDB, hashlib.sha256(code.encode()).hexdigest()))
        result = self.post(anonymous, "/auth/password/reset", code=code, **data)
        self.assertIn("PasswordReset", result.headers["location"])
        self.assertNotIn(self.m.SESSION_COOKIE, anonymous.cookies)
        self.assertNotIn(code, result.text + str(result.headers))
        self.assertNotIn(self.NEW_PASSWORD, result.text + str(result.headers))
        self.assertIn("LoginRequired", signed_in.get(self.PREFIX + "/account?user=reset-user").headers["location"])
        self.assertIn("InvalidCode", self.post(anonymous, "/auth/password/reset", code=code, **data).headers["location"])
        self.assertIn("/dashboard", self.login(anonymous, "reset-user", self.NEW_PASSWORD).headers["location"])

    def test_expired_code_and_form_errors_do_not_expose_credentials(self):
        email = "reset-expired@example.test"
        self.add_user("reset-expired", email=email, recovery_email=email)
        client = self.client()
        self.post(client, "/auth/password/recovery", email=email)
        code = self.mail_code()
        with self.m.SessionLocal.begin() as db:
            db.query(self.m.PasswordCodeDB).filter_by(user_id="reset-expired").update({"expires_at": 1})
        result = self.post(client, "/auth/password/reset", code=code,
                           new_password=self.NEW_PASSWORD, new_password2=self.NEW_PASSWORD)
        self.assertIn("InvalidCode", result.headers["location"])
        self.assertTrue(self.m.verify_password(self.read_password("reset-expired"), self.PASSWORD))
        secret = "sentinel that must never appear"
        invalid = self.post(client, "/login", password=secret)
        self.assertEqual(422, invalid.status_code)
        self.assertNotIn(secret, invalid.text)
        with patch.object(self.m, "verify_password", side_effect=ValueError(secret)):
            with self.assertLogs("uvicorn.error", level="ERROR") as logs:
                result = self.login(client, "reset-expired", secret)
        self.assertEqual(500, result.status_code)
        self.assertNotIn(secret, result.text + str(logs.output))
