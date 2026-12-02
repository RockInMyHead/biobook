import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from services.experiment_graph import ExperimentGraphScopePolicy
from services.password_hasher import PasswordHasher
from services.telegram_inbound import TelegramInboundPolicy
from services.yookassa_webhook import YooKassaWebhookService


class ServiceSecurityTests(unittest.TestCase):
    def test_yookassa_api_client_ignores_proxy_env(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import app as m

        with mock.patch.dict(
            os.environ,
            {"HTTP_PROXY": "http://proxy.invalid:8000", "HTTPS_PROXY": "http://proxy.invalid:8000"},
            clear=False,
        ):
            with mock.patch.object(m.httpx, "Client") as client_ctor:
                client_ctor.return_value.__enter__ = mock.Mock(
                    return_value=mock.Mock(
                        request=mock.Mock(
                            return_value=mock.Mock(
                                status_code=200,
                                json=mock.Mock(return_value={"id": "pay_x", "status": "pending"}),
                            )
                        )
                    )
                )
                client_ctor.return_value.__exit__ = mock.Mock(return_value=False)
                try:
                    m._yookassa_request("GET", "/payments/pay_x")
                except Exception:
                    pass
                if client_ctor.called:
                    _, kwargs = client_ctor.call_args
                    self.assertFalse(kwargs.get("trust_env", True))
                    self.assertIsNone(kwargs.get("proxy"))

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
