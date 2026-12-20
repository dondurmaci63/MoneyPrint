"""Telegram bildirimleri. Token yoksa sadece log'a yazar."""

from __future__ import annotations

import logging

import requests

log = logging.getLogger("moneyprint")


class TelegramNotifier:
    def __init__(self, token: str = "", chat_id: str = "", session: requests.Session | None = None):
        self.token = token
        self.chat_id = chat_id
        self.session = session or requests.Session()

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def __call__(self, text: str) -> None:
        log.info(text)
        if not self.enabled:
            return
        try:
            self.session.post(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                data={"chat_id": self.chat_id, "text": text},
                timeout=10,
            )
        except requests.RequestException as exc:  # bildirim hatası botu durdurmasın
            log.warning("Telegram mesajı gönderilemedi: %s", exc)
