"""Öğrenme modunun arka plan süreci. Uygulamadan ayrı, düşük öncelikli çalışır; arayüz hiç takılmaz.

Uygulama ile yalnızca dosya üzerinden konuşur (reports/ogrenme_1.4.6):
  kontrol.json  uygulama yazar: açık mı, bilgisayar kullanımı
  dur           uygulama yazar: süreç kendini düzgünce kapatır
  ekran.json    bu süreç yazar: arayüzde görünen her şey
Ayarlar sekmesindeki settings.json hiç okunmaz ve yazılmaz.

Günde bir kez yeni fiyat ve haberler devreye girer, botlar yeni günü yaşayıp ders çıkarır, sistem yenilenir ve sınanır; kalan sürede hiç durmadan yeni
uzman adayları denenir. Her şey diske yazıldığı için süreç nerede durursa oradan sürer.
İndirme işleri ayrı iş parçacığındadır (toplayici.py). Canlı lig (lig.py) 1.7'ye kadar kapalıdır, buradan çağrılmaz.
"""

from __future__ import annotations

import logging
import os
import sys
import time
import traceback

from . import nesil, rapor, zihin
from .beyin import Beyin
from .bot import Market
from .haber import NewsData
from .kaynak import Kaynaklar
from .toplayici import NAMES, Toplayici
from .veri import Dataset, read_json, screen_path, write_json

log = logging.getLogger("moneyprint.lab")

# çalışma oranı: bir çekirdeğin ne kadarı kullanılsın. "otomatik" bilgisayar kullanılırken "hafif"e iner.
POWER = {"otomatik": 1.0, "hafif": 0.25, "normal": 0.6, "tam": 1.0}
IDLE_AFTER = 180  # bu kadar saniye klavye/fareye dokunulmadıysa bilgisayar boşta sayılır
INFO_EVERY = 3600
DATA_EVERY = 24 * 3600
REPORT_EVERY = 3600
AFTER_CLOSE = 900  # günlük mum kapandıktan bu kadar saniye sonra yeni gün indirilir


def reports_dir(folder: str) -> str:
    return os.path.join(folder, "reports", "ogrenme_1.4.6")


def local_path(folder: str, name: str) -> str:
    """OneDrive'a yüklenmesi gerekmeyen, yeniden üretilebilen dosyalar."""
    return os.path.join(os.path.dirname(screen_path(folder)), name)


def build_market(folder: str) -> dict[str, Market]:
    """{"tr": ..., "kuresel": ...}; küresel bölüm tamamen inmediyse yalnızca "tr"."""
    info, out = read_json(local_path(folder, "bilgi.json"), {}), {}
    for name in ("tr", "kuresel"):
        ds = Dataset(folder, market=name)
        if ds.ready():
            candles = ds.load()
            out[name] = Market(candles, ds.full_universe(candles))
    attach(out, info, folder)
    return out


def attach(mk: dict[str, Market], info: dict, folder: str) -> None:
    pool = nesil.pools(mk["tr"].first_month)[0] if "tr" in mk else frozenset()
    for m in mk.values():
        m.refresh_moods(info.get("filtre"))
        m.attach(info.get("seri"), pool, local_path(folder, "tahmin"))


def quiet_engine() -> None:
    """Motorun "alış atlandı" kayıtları binlerce denemede günlüğü doldurmasın; öğrenme kayıtları sürer."""
    logging.getLogger("moneyprint").setLevel(logging.WARNING)
    log.setLevel(logging.INFO)


def lower_priority() -> None:
    try:
        if os.name == "nt":
            import ctypes
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000)  # normalin altı
        else:
            os.nice(5)
    except Exception:  # noqa: BLE001 - öncelik düşmese de çalışır
        pass


def user_active() -> bool:
    """Son üç dakikada klavye ya da fare kullanıldı mı? (yalnızca Windows'ta bilinir)"""
    if os.name != "nt":
        return False
    try:
        import ctypes

        class Info(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
        x = Info(ctypes.sizeof(Info), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(x)):
            return False
        now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        return ((now - x.tick) & 0xFFFFFFFF) / 1000 < IDLE_AFTER
    except Exception:  # noqa: BLE001 - bilinmiyorsa boşta sayılır, öncelik zaten düşük
        return False


class ParentWatch:
    """Uygulama kapanır ya da çökerse öğrenme süreci de kapanır (arkada yetim süreç kalmaz)."""

    def __init__(self, pid: int):
        self.pid, self.handle = pid, None
        if pid and os.name == "nt":
            import ctypes
            k = ctypes.windll.kernel32
            k.OpenProcess.restype = ctypes.c_void_p
            self.handle = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE

    def alive(self) -> bool:
        if not self.pid:
            return True
        if os.name == "nt":
            import ctypes
            if not self.handle:
                return False
            return ctypes.windll.kernel32.WaitForSingleObject(ctypes.c_void_p(self.handle), 0) == 0x102
        return os.getppid() == self.pid


class Dur(Exception):
    """Uygulama kapanıyor: uzun iş yarıda kesildi, sonraki açılışta oradan sürer."""


class Lab:
    def __init__(self, folder: str, parent: int = 0, client=None, news: NewsData | None = None,
                 sources: Kaynaklar | None = None):
        self.folder = folder
        self.dir = reports_dir(folder)
        os.makedirs(self.dir, exist_ok=True)
        self.watch = ParentWatch(parent)
        self.client = client
        self.data = Dataset(folder)
        self.world = Dataset(folder, market="kuresel")
        self.collector = Toplayici(folder, news, sources)
        self.brain = Beyin(self.dir, local_path(folder, "tahmin"), NAMES)
        self.mk: dict[str, Market] = {}
        self.dirty = False  # veri değişti, sistem yenilenmeli
        self.busy = {"is": "başlıyor", "yuzde": None}
        self.last = {"bilgi": 0.0, "ekran": 0.0, "veri_dene": 0.0, "kuresel_dene": 0.0, "rapor": 0.0}
        self._info: tuple[int, frozenset] = (-1, frozenset())  # (toplayıcı sürümü, bilgi adları)
        self._data_summary = self._data_state()

    @property
    def m(self) -> Market | None:
        return self.mk.get("tr")

    def _p(self, *p: str) -> str:
        return os.path.join(self.dir, *p)

    # --- denetim ------------------------------------------------------------------------
    def stopping(self) -> bool:
        return os.path.exists(self._p("dur")) or not self.watch.alive()

    def power(self) -> str:
        p = read_json(self._p("kontrol.json"), {}).get("guc", "otomatik")
        return p if p in POWER else "otomatik"

    def duty(self) -> float:
        p = self.power()
        return POWER["hafif"] if p == "otomatik" and user_active() else POWER[p]

    def pause(self, seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end and not self.stopping():
            time.sleep(min(0.5, max(0.0, end - time.time())))

    def status(self, what: str, pct: float | None = None, force: bool = False) -> None:
        self.busy = {"is": what, "yuzde": None if pct is None else round(pct, 1)}
        if force or time.time() - self.last["ekran"] >= 4:
            self.write_screen()

    # --- veri ---------------------------------------------------------------------------
    def _data_state(self) -> dict:
        return {**self.data.summary(), "kuresel": self.world.summary() | {"hazir": self.world.ready()},
                "boyut": self.data.size()}

    def _download(self, ds: Dataset, what: str) -> bool:
        """True: indirme sonuna kadar gitti."""
        self.status(f"{what} denetleniyor", None, True)
        res = ds.sync(lambda i, n, s: self.status(f"{what}: {s} ({i:,} / {n:,} ay hazır)".replace(",", "."), i / max(n, 1) * 100),
                      self.client, self.stopping)
        self._data_summary = self._data_state()
        log.info("%s: %d ay indi, %d hata, %.0f sn%s", what, res["indirilen"], res["hata"], res["sure"],
                 ", yarıda durduruldu" if res.get("durdu") else "")
        return not res.get("durdu")

    def sync(self) -> None:
        """Yalnızca eksik ayları ve son kayıttan sonraki saatleri indirir, piyasayı belleğe yeniler."""
        now, fresh, son = time.time(), False, self.data.state["son"]
        new_day = son < now // DATA_EVERY * DATA_EVERY + AFTER_CLOSE <= now
        if (new_day or now - son > DATA_EVERY) and now - self.last["veri_dene"] > 1800:
            self.last["veri_dene"] = now
            if not self._download(self.data, "Yeni veri"):
                return
            fresh = True
        if not self.world.ready() and now - self.last["kuresel_dene"] > 1800:
            self.last["kuresel_dene"] = now
            if not self._download(self.world, "Küresel veri (2017-2021)"):
                return
            fresh = True
        if (fresh or self.m is None) and self.data.ready():
            self.reload()

    def _snapshot(self) -> None:
        """Toplayıcının elindeki bilgileri diske yazar."""
        snap = self.collector.snapshot()
        self._info = (self.collector.version, frozenset(snap["seri"]) | frozenset(snap["filtre"]))
        write_json(local_path(self.folder, "bilgi.json"), snap)
        self.last["bilgi"] = time.time()

    def sync_info(self) -> None:
        """Yeni bilgiler her gün yeni mumla devreye girer. Yepyeni bir seri indiyse gün beklenmez."""
        c = self.collector
        if c.version == self._info[0] or time.time() - self.last["bilgi"] < INFO_EVERY:
            return
        old = self._info[1]
        self._snapshot()
        if not self._info[1] <= old:
            attach(self.mk, read_json(local_path(self.folder, "bilgi.json"), {}), self.folder)
            self.dirty = True

    def reload(self) -> None:
        self.status("Veri belleğe yükleniyor", None, True)
        self._snapshot()
        self.mk = build_market(self.folder)
        self.dirty = True
        self.collector.symbols = self.data.symbols
        self.collector.btc = [(c.close_time, c.close / self.m.usd(c.close_time)) for c in self.m.candles["1d"].get("BTC_TRY", [])]

    # --- öğrenme ----------------------------------------------------------------------------
    def learn(self) -> None:
        """Bir nesil aday dener; güç ayarına göre arada dinlenir. Günün deneme hakkı bitince yeni günü bekler."""
        if self.brain.rested:
            self.status("Bugünün denemeleri bitti, botlar yeni günün fiyatlarını bekliyor")
            self.pause(30)
            return
        t0, s = time.time(), self.brain.s
        self.brain.nesil()
        rate = self.duty()
        self.status(f"Yeni uzmanlar deneniyor; bugün {s['bugun']:,} aday".replace(",", "."))
        if rate < 1:
            self.pause((time.time() - t0) * (1 / rate - 1))

    def refresh(self) -> None:
        """Yeni verilerle sistemi yeniler. Botlar geçmişi yaşarken de güç ayarına ve kapatma isteğine uyulur."""
        last = [time.time()]

        def tick(pct: float) -> None:
            if self.stopping():
                raise Dur
            self.status("Öğrenen botlar günleri yaşıyor ve ders çıkarıyor", pct)
            rate = self.duty()
            if rate < 1:
                self.pause((time.time() - last[0]) * (1 / rate - 1))
            last[0] = time.time()
        self.status("Sistem yeni verilerle yenileniyor ve sınanıyor", None, True)
        self.brain.yenile(self.mk, tick=tick)
        self.dirty = False
        self.reports()

    # --- ekran ve rapor ----------------------------------------------------------------------
    def screen(self) -> dict:
        return {**self.brain.screen(), "ts": int(time.time()), "is": self.busy, "guc": self.power(), "veri": self._data_summary,
                "haber": {**self.collector.summary, "liste": self.collector.items[:30]}, "kaynaklar": self.collector.source_rows,
                "raporlar": self._report_list()}

    def _report_list(self) -> list[str]:
        out = [n for n in ("COKUS_RAPORU.md",) if os.path.exists(self._p(n))]
        for d in ("haftalik", "gunluk"):
            try:
                out += [f"{d}/{n}" for n in sorted(os.listdir(self._p(d)), reverse=True)[:7] if n.endswith(".md")]
            except OSError:
                pass
        return out

    def write_screen(self) -> None:
        self.last["ekran"] = time.time()
        try:
            write_json(screen_path(self.folder), self.screen())
        except OSError as exc:  # dosya anlık kilitli: bir sonraki turda yazılır
            log.info("Ekran dosyası yazılamadı: %s", exc)

    def reports(self) -> None:
        self.last["rapor"] = time.time()
        rapor.write_all(self.dir, self.screen(), self.collector.study, self.collector.words)

    # --- ana döngü -----------------------------------------------------------------------
    def step(self) -> None:
        self.sync()
        if self.m is None:
            self.status("Veri indirilemedi, birazdan yeniden denenecek", None, True)
            self.pause(30)
            return
        self.sync_info()
        if self.stopping():
            return
        if self.dirty or not self.brain.ready:
            try:
                self.refresh()
            except Dur:
                log.info("Kapanıyor: botlar bir sonraki açılışta kaldığı yerden sürecek")
        else:
            self.learn()
            if time.time() - self.last["rapor"] > REPORT_EVERY:
                self.reports()

    def run(self) -> None:
        errors = 0
        self.collector.start()
        try:
            while not self.stopping():
                try:
                    self.step()
                    errors = 0
                except Exception as exc:  # noqa: BLE001 - tek hata öğrenmeyi bitirmesin
                    errors += 1
                    log.error("Öğrenme hatası: %s", traceback.format_exc(limit=6))
                    self.status(f"Hata, yeniden denenecek: {exc}", None, True)
                    self.pause(min(300, 10 * errors))
        finally:
            self.collector.stop()
            self.status("Kapalı", None, True)


def selftest(out: str) -> None:
    """CI: paketlenmiş exe'de veri listelerinin ve sayısal motorun gerçekten çalıştığını doğrular."""
    import numpy as np

    folder, rng = os.path.dirname(out), np.random.default_rng(1)
    h = zihin.Hafiza(rng.normal(size=(500, 5)), np.ones(500, bool))
    share, _, brake = zihin.decide(h, rng.normal(0.002, 0.01, (500, 3)))
    write_json(out, {"ok": bool(share.sum(1).max() <= 1.001 and brake.max() > 0) and all(
        len(Dataset(folder, market=k).symbols) > n for k, n in (("tr", 100), ("kuresel", 40)))
        and len(NewsData(folder).history) > 3000})


def main(argv: list[str]) -> None:
    """argv: <klasör> <uygulama pid>"""
    from ..exchange import BinanceTRClient

    folder, parent = argv[0], int(argv[1]) if len(argv) > 1 else 0
    os.makedirs(os.path.join(folder, "logs"), exist_ok=True)
    fh = logging.FileHandler(os.path.join(folder, "logs", "ogrenme.log"), encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(fh)
    quiet_engine()
    lower_priority()
    Lab(folder, parent, BinanceTRClient(timeout=10)).run()


if __name__ == "__main__":
    main(sys.argv[1:])
