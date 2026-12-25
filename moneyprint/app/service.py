"""Uygulamanın arka planı: bot ve haber iş parçacıkları, ayarlar, bildirimler ve arayüz için durum."""

from __future__ import annotations

import collections
import logging
import os
import shutil
import threading
import time
import traceback

from ..notifier import TelegramNotifier
from . import autostart, secure
from .settings import SECRET_DEFAULTS, ayar, deep_merge, validate
from .storage import DataStore

log = logging.getLogger("moneyprint")

MOTOR_ARALIK = 20  # sn
HABER_ARALIK = 10  # sn; her kaynağın kendi sıklığı Haber içinde
HABER_BEKLE = 60  # sn; bot ilk adımından önce haberlerin bir kez okunmasını en çok bu kadar bekler
OGRENME = ("ogrenme_1.4.6", "ogrenme_1.4.4", "ogrenme_1.4", "ogrenme", "ogrenme_1.3_arsiv")


class Service:
    def __init__(self, folder: str, motor_kur=None, haber_kur=None):
        """motor_kur / haber_kur: testlerde sahte nesne vermek için; verilmezse gerçek Motor ve Haber."""
        self.store = DataStore(folder)
        self.logs: collections.deque = collections.deque(maxlen=300)
        self.secrets: dict = {}
        self._handlers: list[logging.Handler] = []
        self._attach_log_handler()
        self.app = validate(self._read_settings())
        self._load_secrets()
        self._telegram = TelegramNotifier()
        self.running = False
        self.hata = ""
        self._kapat = threading.Event()
        self._uyan = threading.Event()
        self._haber_hazir = threading.Event()
        self._motor_kilit = threading.Lock()
        self._lock = threading.RLock()
        self._threads: list[threading.Thread] = []
        ogrenme_ozeti(self.store)

        fiyat = None
        if motor_kur is None:
            from ..canli.fiyat import Fiyat
            from ..canli.motor import Motor as motor_kur  # noqa: N813
            fiyat = Fiyat()
        if haber_kur is None:
            from ..canli.haber import Haber as haber_kur  # noqa: N813
        self.haber = haber_kur(self.store.folder, bildir=self.notify)
        self._motor_kur = lambda app: motor_kur(self.store.folder, fiyat, self.haber, self.notify, ayar(app))
        self.motor = self._motor_kur(self.app)
        self._durum: dict = {}
        self._ilgi: tuple[set, set] = (set(), set())
        self._akis: list = []
        self._kaynaklar: list = []
        self._motor_oku()
        self._haber_oku()

    # --- dosyalar -------------------------------------------------------------
    def _read_settings(self) -> dict:
        raw = self.store.read_json("settings.json", None)
        path = self.store.path("settings.json")
        if raw is None and os.path.exists(path):  # okunamıyor: üstüne yazılmadan önce kopyası alınır
            shutil.copyfile(path, f"{path}.bozuk-{int(time.time())}")
            log.warning("Ayar dosyası okunamadı, kopyası alındı; varsayılan ayarlar kullanılıyor")
        return raw or {}

    def _save_settings(self) -> None:
        self.store.write_json("settings.json", self.app)

    def _load_secrets(self) -> None:
        stored = self.store.read_json("secrets.json", {})
        if secure.available() and any(v and isinstance(v, str) and not v.startswith(secure.PREFIX)
                                      for v in stored.values()):
            self.store.write_json("secrets.json", secure.protect_all(stored))  # eski düz metni şifrele
        self.secrets = {k: secure.unprotect(stored.get(k) or "") for k in SECRET_DEFAULTS}

    # --- kayıt ve bildirim ------------------------------------------------------
    def _attach_log_handler(self) -> None:
        svc = self

        class Gizle(logging.Filter):
            def filter(self, record):  # ağ hatası metni Telegram adresini, yani token'ı içerebilir
                token = svc.secrets.get("telegram_token")
                if token and token in record.getMessage():
                    record.msg, record.args = record.getMessage().replace(token, "••••"), ()
                return True

        class Ekran(logging.Handler):
            def emit(self, record):
                svc.logs.append({"ts": int(record.created), "level": record.levelname, "msg": record.getMessage()})

        fh = logging.FileHandler(self.store.path("logs", "moneyprint.log"), encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg = logging.getLogger("moneyprint")
        lg.setLevel(logging.INFO)
        for h in (Ekran(level=logging.INFO), fh):
            h.addFilter(Gizle())
            lg.addHandler(h)
            self._handlers.append(h)

    def notify(self, msg: str) -> None:
        if not self.app["notify"].get("telegram"):
            log.info(msg)
            return
        self._telegram.token = self.secrets.get("telegram_token", "")
        self._telegram.chat_id = self.secrets.get("telegram_chat_id", "")
        self._telegram(msg)

    def test_telegram(self) -> None:
        self._telegram.token = self.secrets.get("telegram_token", "")
        self._telegram.chat_id = self.secrets.get("telegram_chat_id", "")
        if not self._telegram.enabled:
            raise ValueError("Önce Telegram token ve chat id yazıp kaydet.")
        self._telegram("✅ MoneyPrint deneme mesajı")

    # --- ayarlar ---------------------------------------------------------------
    def get_settings(self) -> dict:
        masked = {k: ("••••" + v[-4:] if v and len(v) > 4 else ("" if not v else "••••"))
                  for k, v in self.secrets.items()}
        return {"settings": self.app, "secrets": masked, "folder": self.store.folder}

    def save_settings(self, new: dict, secrets: dict | None = None) -> dict:
        with self._lock:
            new = new or {}
            merged = deep_merge(self.app, new)
            checked = validate(merged)
            for k in ("saat_bas", "saat_son"):
                if k in new and str(new[k]) != str(checked[k]):
                    raise ValueError("Alış saatleri 0 ile 24 arasında olmalı; başlangıç bitişten önce olmalı.")
            old_autostart = self.app["autostart"]
            if ayar(checked) != ayar(self.app):  # kural değişti: motor yeniden kurulur, sayaç sıfırlanır
                if not self._motor_kilit.acquire(timeout=30):
                    raise ValueError("Bot şu an fiyat çekiyor. Biraz sonra yeniden kaydet.")
                try:
                    self.motor = self._motor_kur(checked)
                    self.app = checked
                    self._motor_oku()
                    self._uyan.set()
                finally:
                    self._motor_kilit.release()
            self.app = checked
            self._save_settings()
            if checked["autostart"] != old_autostart:
                autostart.apply(checked["autostart"])
            changed = {k: str(v).strip() for k, v in (secrets or {}).items()
                       if k in SECRET_DEFAULTS and v is not None and not str(v).startswith("••••")}
            if changed:
                stored = self.store.read_json("secrets.json", {})  # eski anahtarlar dosyada kalır
                stored.update(secure.protect_all(changed))
                self.store.write_json("secrets.json", stored)
                self.secrets.update(changed)
        log.info("Ayarlar kaydedildi")
        return self.get_settings()

    # --- çalıştırma -------------------------------------------------------------
    def resume(self) -> None:
        """Uygulama açılınca: haberler hep okunur, bot en son açık bırakıldıysa çalışır."""
        with self._lock:
            self.running = self.app["bot_acik"]
            self._ensure_threads()

    def start(self) -> None:
        self._set_running(True)

    def stop(self) -> None:
        self._set_running(False)

    def _set_running(self, on: bool) -> None:
        with self._lock:
            self.app["bot_acik"] = on
            self._save_settings()
            if on:
                self._ensure_threads()
            if on != self.running:
                log.info("Bot başladı" if on else "Bot durduruldu")
            self.running = on
            self._uyan.set()

    def _ensure_threads(self) -> None:
        if any(t.is_alive() for t in self._threads) and not self._kapat.is_set():
            return
        self._kapat = threading.Event()
        self._haber_hazir = threading.Event()
        self._threads = [threading.Thread(target=fn, args=(self._kapat,), name=f"moneyprint-{name}", daemon=True)
                         for name, fn in (("haber", self._haber_dongu), ("bot", self._motor_dongu))]
        for t in self._threads:
            t.start()

    def shutdown(self, timeout: float = 10) -> None:
        """İş parçacıklarını durdurur; bot_acik değişmez, bir sonraki açılışta kaldığı gibi sürer."""
        self.running = False
        self._kapat.set()
        self._uyan.set()
        self._haber_hazir.set()
        end = time.time() + timeout
        for t in self._threads:
            if t is not threading.current_thread():
                t.join(max(0.0, end - time.time()))

    def close(self) -> None:
        self.shutdown()
        lg = logging.getLogger("moneyprint")
        for h in self._handlers:
            lg.removeHandler(h)
            h.close()
        self._handlers = []
        self.store.close()

    def _haber_dongu(self, kapat: threading.Event) -> None:
        while not kapat.is_set():
            try:
                elde, aday = self._ilgi
                self.haber.adim(time.time(), elde, aday)
                self._haber_oku()
            except Exception:  # noqa: BLE001
                log.error("Haber hatası: %s", traceback.format_exc(limit=3))
            self._haber_hazir.set()
            kapat.wait(HABER_ARALIK)

    def _motor_dongu(self, kapat: threading.Event) -> None:
        self._haber_hazir.wait(HABER_BEKLE)
        while not kapat.is_set():
            self._uyan.clear()
            if self.running:
                with self._motor_kilit:
                    try:
                        self.motor.adim(time.time())
                        self.hata = ""
                    except Exception as exc:  # noqa: BLE001
                        self.hata = str(exc)
                        log.error("Bot hatası: %s", traceback.format_exc(limit=3))
                    self._motor_oku()
            self._uyan.wait(MOTOR_ARALIK)

    # --- arayüz için durum ----------------------------------------------------------
    # Ekran, iş parçacıklarının son okuduğunu gösterir: ağ beklenirken arayüz takılmaz.
    def _motor_oku(self) -> None:
        try:
            self._durum = self.motor.durum()
            elde, aday = self.motor.ilgi()
            self._ilgi = (set(elde), set(aday))
        except Exception as exc:  # noqa: BLE001
            self.hata = str(exc)
            log.error("Bot durumu okunamadı: %s", traceback.format_exc(limit=3))

    def _haber_oku(self) -> None:
        try:
            self._akis, self._kaynaklar = self.haber.akis(100), self.haber.kaynaklar()
        except Exception:  # noqa: BLE001
            log.error("Haberler okunamadı: %s", traceback.format_exc(limit=3))

    def state(self) -> dict:
        return {
            "running": self.running,
            "hata": self.hata,
            "durum": self._durum,
            "haberler": self._akis,
            "kaynaklar": self._kaynaklar,
            "logs": list(self.logs)[-80:],
            "secure_keys": secure.available(),
            "folder": self.store.folder,
        }

    def mini(self) -> dict:
        c = (self._durum or {}).get("cuzdan") or {}
        return {"running": self.running, "hata": self.hata or (self._durum or {}).get("hata") or "",
                "toplam": c.get("toplam"), "getiri": c.get("getiri"), "acik": len(c.get("acik") or [])}


# --- eski öğrenme sonuçları ------------------------------------------------------
def ogrenme_ozeti(store: DataStore) -> None:
    """2.0'ın ilk açılışında eski öğrenme sonuçlarının kısa özetini bir kez yazar. Eski dosyalar yerinde kalır."""
    out = store.path("reports", "ogrenme_son_durum.md")
    if os.path.exists(out):
        return
    for name in OGRENME:
        e = store.read_json(f"reports/{name}/son_durum.json", None)
        if isinstance(e, dict):
            break
    else:
        return
    try:
        with open(out, "w", encoding="utf-8") as f:
            f.write(_ozet_metni(e, name, os.path.getmtime(store.path("reports", name, "son_durum.json"))))
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError) as exc:
        log.warning("Eski öğrenme özeti yazılamadı: %s", exc)


def _ozet_metni(e: dict, klasor: str, mtime: float) -> str:
    tarih = time.strftime("%d.%m.%Y", time.localtime(e.get("ts") or mtime))
    bugun, sinav, karne = e.get("bugun") or {}, e.get("sinav") or {}, e.get("karne") or {}
    yillar = (e.get("ogrenen") or {}).get("yillar") or e.get("yillar") or []

    def var(etiket, deger, ek=""):
        return [] if deger is None else [f"- {etiket}: {deger}{ek}"]

    lines = ["# Eski öğrenme bölümünün son durumu", "",
             f"Son kayıt: {tarih}. Bu bölüm 2.0 ile kalktı; dosyaları `reports/{klasor}` klasöründe duruyor.", "",
             "## Son durum", ""]
    lines += var("Dolarda bekleyen para (%)", bugun.get("dolar"))
    lines += [f"- {p.get('coin')}: %{p.get('pay')}" for p in (bugun.get("paylar") or [])[:5] if p.get("pay")]
    lines += var("Tahmin sayılan gün", karne.get("n"))
    lines += var("Sistemin getirisi (%)", karne.get("getiri"))
    lines += var("Aynı günlerde BTC (%)", karne.get("btc"))
    lines += ["", "## En iyi sonuçlar", ""]
    lines += var("Geçilen sınav basamağı", sinav.get("en_iyi", sinav.get("seviye")), " / 5")
    lines += [f"- {y.get('yil')}: sistem %{y.get('sistem')}, BTC %{y.get('btc')}"
              for y in sorted(yillar, key=lambda y: y.get("sistem") or 0, reverse=True)[:3]]
    lines += ["", "Geçmiş veride ölçülen sonuçlardır; kazanç sözü değildir.", ""]
    return "\n".join(lines)
