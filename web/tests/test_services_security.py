import os
import sys
import unittest
from unittest import mock

from services.experiment_graph import ExperimentGraphScopePolicy
from services.password_hasher import PasswordHasher
from services.telegram_inbound import TelegramInboundPolicy
from services.yookassa_webhook import YooKassaWebhookService


class ServiceSecurityTests(unittest.TestCase):
    def test_yookassa_webhook_skips_when_api_fetch_fails(self):
        db = mock.Mock()
        apply = mock.Mock()
        svc = YooKassaWebhookService(
            is_configured=lambda: True,
            fetch_payment=lambda _pid: (_ for _ in ()).throw(RuntimeError("network")),
            apply_succeeded=apply,
        )
        svc.handle(
            db,
            {"event": "payment.succeeded", "object": {"id": "pay_fake", "status": "succeeded"}},
        )
        apply.assert_not_called()

    def test_graph_scope_all_requires_admin(self):
        pol = ExperimentGraphScopePolicy()
        self.assertEqual("mine", pol.resolve("all", is_admin=False))


    def test_kernel_scrubbed_env_exposes_site_packages(self):
        import sysconfig
        from pathlib import Path

        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import app as m

        env = m._kernel_scrubbed_env("/work")
        purelib = sysconfig.get_path("purelib")
        self.assertTrue(env.get("PYTHONPATH"))
        if purelib:
            self.assertIn(purelib, env["PYTHONPATH"].split(os.pathsep))


if __name__ == "__main__":
    unittest.main()
