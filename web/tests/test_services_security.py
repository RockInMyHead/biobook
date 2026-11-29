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


if __name__ == "__main__":
    unittest.main()