"""Arayüzün (JavaScript) çağırdığı fonksiyonlar."""

from __future__ import annotations

import json
import logging
import os
import threading
import time

from .. import __version__
from . import updater
from .service import Service

log = logging.getLogger("moneyprint")


def _config_path() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    folder = os.path.join(base, "MoneyPrint")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "config.json")


def default_data_folder() -> str:
    try:
        with open(_config_path(), encoding="utf-8") as f:
            folder = json.load(f).get("data_folder")
            if folder:
                return folder
    except (OSError, ValueError):
        pass
    home = os.path.expanduser("~")
    for cand in (os.path.join(home, "OneDrive", "Desktop", "binance"), os.path.join(home, "Desktop", "binance")):
        if os.path.isdir(cand):
            return cand
    return os.path.join(home, "Documents", "MoneyPrint")


def remember_data_folder(folder: str) -> None:
    with open(_config_path(), "w", encoding="utf-8") as f:
        json.dump({"data_folder": folder}, f)


def _safe(fn):
    def wrapper(self, *args, **kwargs):
        try:
            return {"ok": True, "data": fn(self, *args, **kwargs)}
        except Exception as exc:  # noqa: BLE001 - hatayı arayüze göster
            log.warning("API hatası (%s): %s", fn.__name__, exc)
            return {"ok": False, "error": str(exc)}
    wrapper.__name__ = fn.__name__
    return wrapper


class Api:
    def __init__(self, folder: str | None = None):
        self.folder = folder or default_data_folder()
        self.service = Service(self.folder)
        self.window = None  # pywebview penceresi (main.py atar)
        self.update_progress = {"active": False, "done": 0, "total": 0, "error": ""}

    @_safe
    def version(self):
        return {"version": __version__, "frozen": updater.is_frozen()}

    @_safe
    def state(self):
        return self.service.state()

    @_safe
    def get_settings(self):
        return self.service.get_settings()

    @_safe
    def save_settings(self, settings, secrets=None):
        return self.service.save_settings(settings, secrets)

    @_safe
    def start(self):
        self.service.start()
        return True

    @_safe
    def stop(self):
        self.service.stop()
        return True

    @_safe
    def refresh_news(self):
        return self.service.refresh_news()

    @_safe
    def optimize(self):
        return self.service.run_optimize_async()

    @_safe
    def test_telegram(self):
        self.service._telegram.token = self.service.secrets.get("telegram_token", "")
        self.service._telegram.chat_id = self.service.secrets.get("telegram_chat_id", "")
        if not self.service._telegram.enabled:
            raise ValueError("Önce Telegram token ve chat id gir.")
        self.service._telegram("✅ MoneyPrint test mesajı")
        return True

    @_safe
    def choose_folder(self):
        import webview

        res = self.window.create_file_dialog(webview.FOLDER_DIALOG, directory=self.folder)
        if not res:
            return {"folder": self.folder, "changed": False}
        new = res[0] if isinstance(res, (list, tuple)) else res
        was_running = self.service.running
        self.service.stop()
        self.service.store.close()
        self.folder = new
        remember_data_folder(new)
        self.service = Service(new)
        if was_running:
            self.service.start()
        return {"folder": new, "changed": True}

    @_safe
    def open_folder(self):
        if hasattr(os, "startfile"):
            os.startfile(self.folder)  # noqa: S606 - Windows gezgini
        return self.folder

    @_safe
    def refresh_data(self):
        return self.service.refresh_data()

    @_safe
    def panic(self):
        return self.service.panic()

    @_safe
    def unlock(self):
        return self.service.unlock()

    @_safe
    def sync_dataset(self):
        return self.service.sync_dataset_async()

    @_safe
    def run_history_test(self):
        return self.service.run_history_test_async()

    @_safe
    def check_update(self):
        return updater.check()

    @_safe
    def install_update(self, url, sha_url=""):
        def prog(done, total):
            self.update_progress.update(done=done, total=total)

        def worker():
            self.update_progress = {"active": True, "done": 0, "total": 0, "error": ""}
            try:
                self.service.stop()
                updater.download_and_restart(url, sha_url, progress=prog)
                time.sleep(0.5)
                os._exit(0)  # betik eski exe kapanınca yenisini açar
            except Exception as exc:  # noqa: BLE001
                self.update_progress.update(active=False, error=str(exc))

        threading.Thread(target=worker, daemon=True).start()
        return True

    @_safe
    def update_status(self):
        return self.update_progress
