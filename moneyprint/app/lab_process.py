"""Öğrenme sürecini başlatır, durdurur ve ekran verisini okur. Hesap ayrı süreçte yapılır, arayüz takılmaz."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time

from ..lab.veri import read_json, screen_path, write_json

log = logging.getLogger("moneyprint")
POWERS = ("otomatik", "hafif", "normal", "tam")
STALE = 180  # sn; bu kadar süredir ekran yazılmadıysa süreç yanıt vermiyor sayılır


class LabProcess:
    def __init__(self, folder: str, default_on: bool = True, command: list[str] | None = None):
        self.folder = folder
        self.dir = os.path.join(folder, "reports", "ogrenme_1.4.6")
        os.makedirs(self.dir, exist_ok=True)
        self._command = command
        self._screen = screen_path(folder)
        self._proc: subprocess.Popen | None = None
        self._lock = threading.RLock()
        self._last_start = 0.0
        self._cache: tuple[tuple | None, dict] = (None, {})
        self.control = {"acik": default_on, "guc": "otomatik", **self._kept()}
        self._closing = False

    def _p(self, name: str) -> str:
        return os.path.join(self.dir, name)

    def _kept(self) -> dict:
        """Kayıtlı seçimler. Sürüm klasörü yeniyse yalnızca aç/kapa ve güç, önceki sürümün klasöründen devralınır."""
        past = (read_json(os.path.join(self.folder, "reports", d, "kontrol.json"), None) for d in ("ogrenme_1.4.4", "ogrenme_1.4"))
        old = next(filter(None, past), {})
        return read_json(self._p("kontrol.json"), None) or {k: old[k] for k in ("acik", "guc") if k in old}

    @property
    def on(self) -> bool:
        return bool(self.control["acik"])

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _save(self) -> None:
        write_json(self._p("kontrol.json"), self.control)

    def set_on(self, on: bool) -> bool:
        self.control["acik"] = bool(on)
        self._save()
        self.start() if on else self.stop()
        return bool(on)

    def set_power(self, power: str) -> str:
        if power not in POWERS:
            raise ValueError("Bilinmeyen güç ayarı")
        self.control["guc"] = power
        self._save()
        return power

    def command(self) -> list[str]:
        if self._command:
            return self._command
        args = [self.folder, str(os.getpid())]
        if getattr(sys, "frozen", False):
            return [sys.executable, "--ogrenme", *args]
        return [sys.executable, "-m", "moneyprint.lab.worker", *args]

    def start(self) -> None:
        with self._lock:
            if self.running() or self._closing:
                return
            self._last_start = time.time()
            self._save()
            try:
                os.remove(self._p("dur"))
            except FileNotFoundError:
                pass
            root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            flags = 0x4000 | 0x08000000 if os.name == "nt" else 0  # düşük öncelik, konsol penceresi yok
            self._proc = subprocess.Popen(self.command(), cwd=None if getattr(sys, "frozen", False) else root,
                                          creationflags=flags, stdin=subprocess.DEVNULL,
                                          # matris hesabı tek çekirdekte: aynı işi çok daha az işlemciyle yapar
                                          env={**os.environ, "OPENBLAS_NUM_THREADS": "1"}, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL)
            log.info("Öğrenme süreci başladı")

    def stop(self, timeout: float = 12) -> None:
        """Önce düzgün kapanmasını ister; süre dolarsa sonlandırır (kayıtlar her adımda yazıldığından kaybolmaz)."""
        with self._lock:
            if not self.running():
                self._proc = None
                return
            with open(self._p("dur"), "w", encoding="utf-8"):
                pass
            try:
                self._proc.wait(timeout)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(5)
            self._proc = None

    def close(self) -> None:
        self._closing = True
        self.stop()

    def ensure(self) -> None:
        """Süreç beklenmedik kapandıysa 30 saniye arayla yeniden başlatır."""
        if self.on and not self._closing and not self.running() and self._last_start and \
                time.time() - self._last_start > 30:
            log.warning("Öğrenme süreci kapanmış, yeniden başlatılıyor")
            self.start()

    def screen(self) -> dict:
        self.ensure()
        try:
            st = os.stat(self._screen)
            stamp = (st.st_mtime_ns, st.st_size, st.st_ino)  # saat tek başına yetmez: Windows'ta iki yazma aynı anı alabilir
            if stamp != self._cache[0]:
                data = read_json(self._screen, None)
                if data:
                    self._cache = (stamp, data)
        except OSError:
            pass
        data = self._cache[1]
        return {"acik": self.on, "calisiyor": self.running(), "guc": self.control["guc"],
                "yanit_yok": bool(self.running() and data and time.time() - max(data.get("ts", 0), self._last_start) > STALE),
                "ekran": data or None}

    def mini(self) -> dict:
        s = self.screen()
        e = s["ekran"] or {}
        if e.get("surum") != 6:  # güncellemeden hemen sonra eski sürümün dosyası
            e = {}
        return {"acik": s["acik"], "calisiyor": s["calisiyor"], "is": e.get("is"), "nesil": (e.get("nesil") or {}).get("no", 0),
                "seviye": (e.get("sinav") or {}).get("seviye", 0), "dolar": (e.get("bugun") or {}).get("dolar")}
