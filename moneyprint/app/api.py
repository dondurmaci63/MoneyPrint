"""Arayüzün (JavaScript) çağırdığı fonksiyonlar."""

from __future__ import annotations

import json
import logging
import os
import re
import zipfile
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


def make_package(folder: str, reports: str) -> str:
    """Raporlar, veri kalitesi, haber geçmişi ve öğrenme günlüğü. Ayarlar ve anahtarlar pakete girmez."""
    files = [(os.path.join(d, n), os.path.relpath(os.path.join(d, n), reports)) for d, _, ns in os.walk(reports)
             for n in ns if n.endswith((".md", ".csv", ".json")) and n != "kontrol.json"]
    old = sorted(n for _, n in files if n.startswith("sinavlar"))[:-20]  # iki dosya bir sınav: son 10 sınav yeter
    files = [x for x in files if x[1] not in old]
    archive = os.path.join(reports, "arsiv")
    if os.path.isdir(archive):
        files += [(os.path.join(archive, n), f"arsiv/{n}") for n in sorted(os.listdir(archive))[-3:]]
    data = os.path.join(folder, "veri_seti_1.4")
    files += [(os.path.join(data, "kalite.csv"), "veri/kalite.csv"),
              (os.path.join(folder, "logs", "ogrenme.log"), "ogrenme.log")]
    news = os.path.join(data, "haber")
    files += [(os.path.join(news, n), f"haber/{n}") for n in (os.listdir(news) if os.path.isdir(news) else [])
              if n.endswith(".csv")]
    out = os.path.join(folder, "reports", "claude_paketi", f"moneyprint-analiz-{time.strftime('%Y-%m-%d-%H%M')}.zip")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for src, name in files:
            if os.path.exists(src):
                z.write(src, name)
    return out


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
    # Önemli: pywebview js_api nesnesinin "_" ile başlamayan tüm alanlarını özyinelemeli tarar.
    # Pencere (Windows'ta .NET nesneleri) ve servis burada açık alan olursa tarama arayüz
    # iş parçacığını kilitler: "yanıt vermiyor" ve hiçbir tuş çalışmaz. Bu yüzden hepsi "_" ile başlar.
    def __init__(self, folder: str | None = None):
        self._folder = folder or default_data_folder()
        self._service = Service(self._folder)
        self._quitting = False
        self._window = None  # ana pencere (main.py atar)
        self._mini = None  # kapatınca kalan küçük pencere
        self._update_progress = {"active": False, "done": 0, "total": 0, "error": ""}

    @_safe
    def version(self):
        return {"version": __version__, "frozen": updater.is_frozen()}

    @_safe
    def state(self):
        return self._service.state()

    @_safe
    def get_settings(self):
        return self._service.get_settings()

    @_safe
    def save_settings(self, settings, secrets=None):
        return self._service.save_settings(settings, secrets)

    @_safe
    def start(self):
        self._service.start()
        return True

    @_safe
    def stop(self):
        self._service.stop()
        return True

    @_safe
    def refresh_news(self):
        return self._service.refresh_news()

    @_safe
    def optimize(self):
        return self._service.run_optimize_async()

    @_safe
    def test_telegram(self):
        self._service._telegram.token = self._service.secrets.get("telegram_token", "")
        self._service._telegram.chat_id = self._service.secrets.get("telegram_chat_id", "")
        if not self._service._telegram.enabled:
            raise ValueError("Önce Telegram token ve chat id gir.")
        self._service._telegram("✅ MoneyPrint test mesajı")
        return True

    @_safe
    def choose_folder(self):
        import webview

        res = self._window.create_file_dialog(webview.FOLDER_DIALOG, directory=self._folder)
        if not res:
            return {"folder": self._folder, "changed": False}
        new = res[0] if isinstance(res, (list, tuple)) else res
        was_running = self._service.running
        self._service.shutdown()
        self._service.store.close()
        self._folder = new
        remember_data_folder(new)
        self._service = Service(new)
        self._service.resume()
        if was_running:
            self._service.start()
        return {"folder": new, "changed": True}

    @_safe
    def open_folder(self, sub=""):
        # yalnızca bilinen alt klasör: arayüzden gelen yol doğrudan açılmaz
        path = {"reports": self._service.lab.dir, "data": os.path.join(self._folder, "veri_seti_1.4")}.get(
            sub, self._folder)
        path = path if os.path.isdir(path) else self._folder
        if hasattr(os, "startfile"):
            os.startfile(path)  # noqa: S606 - Windows gezgini
        return self._folder

    @_safe
    def lab_report(self, name):
        """Rapor metni. Yalnızca gunluk/ ve haftalik/ içindeki .md dosyaları okunur."""
        m = re.fullmatch(r"(gunluk|haftalik)/([\w-]+\.md)", str(name))
        if not m:
            raise ValueError("Rapor bulunamadı")
        with open(os.path.join(self._service.lab.dir, *m.groups()), encoding="utf-8") as f:
            return f.read()

    @_safe
    def lab_package(self):
        """Analiz için bütün raporları tek zip dosyasında toplar ve klasörü açar. Hiçbir yere göndermez."""
        path = make_package(self._folder, self._service.lab.dir)
        if hasattr(os, "startfile"):
            os.startfile(os.path.dirname(path))  # noqa: S606 - Windows gezgini
        return path

    @_safe
    def refresh_data(self):
        return self._service.refresh_data()

    @_safe
    def panic(self):
        return self._service.panic()

    @_safe
    def unlock(self):
        return self._service.unlock()

    @_safe
    def sync_dataset(self):
        return self._service.sync_dataset_async()

    @_safe
    def run_history_test(self, start_year=None):
        return self._service.run_history_test_async(int(start_year) if start_year else None)

    # --- öğrenme modu ---
    @_safe
    def lab(self):
        return self._service.lab.screen()

    @_safe
    def lab_mini(self):
        return self._service.lab.mini()

    @_safe
    def lab_on(self, on):
        return self._service.lab.set_on(bool(on))

    @_safe
    def lab_power(self, power):
        return self._service.lab.set_power(str(power))

    @_safe
    def set_autostart(self, on):
        return self._service.save_settings({"autostart": bool(on)})["settings"]["autostart"]

    # --- pencere ---
    def _background(self) -> bool:
        """Ana pencere kapatılınca küçük pencerede sürecek bir iş var mı?"""
        return self._service.lab.on or self._service.running

    @_safe
    def to_mini(self):
        self._show(mini=True)
        return True

    @_safe
    def to_main(self):
        self._show(mini=False)
        return True

    def _show(self, mini: bool) -> None:
        # ayrı iş parçacığında: arayüz iş parçacığında çağrılırsa pencere kilitlenir
        def run():
            first, second = (self._mini, self._window) if mini else (self._window, self._mini)
            if first:
                first.show()
            if second:
                second.hide()
            if not mini and self._window:
                self._window.restore()
        threading.Thread(target=run, name="moneyprint-window", daemon=True).start()

    @_safe
    def quit(self):
        """Uygulamadan tamamen çıkar (ana pencereyi kapatmak yalnızca küçük pencereye geçirir)."""
        self._quitting = True

        def run():
            for w in (self._mini, self._window):
                if w:
                    w.destroy()
        threading.Thread(target=run, daemon=True).start()
        return True

    @_safe
    def best_settings(self, answers, apply=False):
        return self._service.best_settings(answers or {}, bool(apply))

    @_safe
    def check_update(self):
        return updater.check()

    @_safe
    def install_update(self, url, sha_url=""):
        def prog(done, total):
            self._update_progress.update(done=done, total=total)

        def worker():
            self._update_progress = {"active": True, "done": 0, "total": 0, "error": ""}
            try:
                self._service.shutdown()
                updater.download_and_restart(url, sha_url, progress=prog)
                time.sleep(0.5)
                os._exit(0)  # betik eski exe kapanınca yenisini açar
            except Exception as exc:  # noqa: BLE001
                self._update_progress.update(active=False, error=str(exc))

        threading.Thread(target=worker, daemon=True).start()
        return True

    @_safe
    def update_status(self):
        return self._update_progress
