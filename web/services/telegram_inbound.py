from __future__ import annotations

import hmac
from typing import Mapping


class TelegramInboundPolicy:
    def __init__(self, webhook_secret: str):
        self._secret = (webhook_secret or "").strip()

    def allows_webhook(self, headers: Mapping[str, str]) -> bool:
        if not self._secret:
            return False
        provided = (headers.get("x-telegram-bot-api-secret-token") or "").strip()
        if not provided:
            return False
        return hmac.compare_digest(provided, self._secret)

    def accepts_chat_for_source(self, source: str, chat_id: str, configured_chat_ids: set[str]) -> bool:
        if source == "poller":
            return True
        if source == "webhook":
            return chat_id in configured_chat_ids
        return False