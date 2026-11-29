from __future__ import annotations

import logging
from typing import Callable

from sqlalchemy.orm import Session

_logger = logging.getLogger("uvicorn.error.billing")


class YooKassaWebhookService:
    def __init__(
        self,
        *,
        is_configured: Callable[[], bool],
        fetch_payment: Callable[[str], dict],
        apply_succeeded: Callable[[Session, dict], bool],
    ):
        self._is_configured = is_configured
        self._fetch_payment = fetch_payment
        self._apply_succeeded = apply_succeeded

    def handle(self, db: Session, body: dict) -> None:
        if not isinstance(body, dict):
            return
        event = str(body.get("event") or "")
        obj = body.get("object") or {}
        succeeded_hint = event == "payment.succeeded" or (
            isinstance(obj, dict) and obj.get("status") == "succeeded"
        )
        if not succeeded_hint:
            return
        pid = str(obj.get("id") or "").strip() if isinstance(obj, dict) else ""
        if not pid or not self._is_configured():
            return
        try:
            payment = self._fetch_payment(pid)
        except Exception as exc:
            _logger.warning(
                "yookassa event=webhook_verify_failed payment_id=%s exception=%s",
                pid,
                type(exc).__name__,
            )
            return
        if not isinstance(payment, dict) or str(payment.get("status") or "") != "succeeded":
            return
        try:
            self._apply_succeeded(db, payment)
        except Exception as exc:
            _logger.warning(
                "yookassa event=webhook_apply_failed payment_id=%s exception=%s",
                pid,
                type(exc).__name__,
            )