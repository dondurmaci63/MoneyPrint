"""Öğrenme modunun arka plan süreci. Uygulamadan ayrı, düşük öncelikli çalışır; arayüz hiç takılmaz.

Uygulama ile yalnızca dosya üzerinden konuşur (reports/ogrenme_1.4):
  kontrol.json  uygulama yazar: açık mı, bilgisayar kullanımı
  dur           uygulama yazar: süreç kendini düzgünce kapatır
  "otomatik" güç, bilgisayar boştayken hızlanır, kullanılırken yavaşlar
  ekran.json    bu süreç yazar: arayüzde görünen her şey
Ayarlar sekmesindeki settings.json hiç okunmaz ve yazılmaz.

Her şey diske yazıldığı için süreç nerede durursa oradan sürer: inen aylar, denenen ayarlar, yarım kalan sınav.
İndirme işleri ayrı iş parçacığındadır (toplayici.py); yeni bilgiler tur başında devreye girer, böylece aynı turdaki
bütün ayarlar aynı verilerle yarışır. Canlı lig (lig.py) 1.7'ye kadar kapalıdır, buradan çağrılmaz.
"""

from __future__ import annotations

import concurrent.futures as cf
import logging
import os
import sys
import threading
import time
import traceback

from typing import Callable, Iterator

from . import bot, model, rapor, turnuva
from .bot import Market
from .haber import NewsData
from .kaynak import Kaynaklar
from .toplayici import Toplayici
from .veri import Dataset, read_json, screen_path, write_json

log = logging.getLogger("moneyprint.lab")

# (kaç yardımcı süreç, çalışma oranı); 0 = çekirdeğe ve boş belleğe göre
POWER = {"otomatik": (0, 1.0), "hafif": (1, 0.3), "normal": (1, 1.0), "tam": (0, 1.0)}
MAX_WORKERS = 8
WORKER_GB = 1.3
IDLE_AFTER = 180  # bu kadar saniye klavye/fareye dokunulmadıysa bilgisayar boşta sayılır
SLICE = 20.0  # denemeler bu kadar saniyelik dilimlerle yürür, aralarda ekran ve veri işleri yapılır
INFO_EVERY = 1800
DATA_EVERY = 24 * 3600

_M: dict[str, Market] = {}
_POOLS: tuple = ()


def reports_dir(folder: str) -> str:
    return os.path.join(folder, "reports", "ogrenme_1.4")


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
    pool = turnuva.pools(mk["tr"].first_month)[0] if "tr" in mk else frozenset()
    for m in mk.values():
        m.refresh_moods(info.get("filtre"))
        m.attach(info.get("seri"), pool, local_path(folder, "tahmin"))


def _init_child(folder: str) -> None:
    global _M, _POOLS
    quiet_engine()
    lower_priority()
    watch = ParentWatch(os.getppid())

    def guard():  # öğrenme süreci zorla kapatılırsa yardımcılar da kapansın
        while watch.alive():
            time.sleep(2)
        os._exit(0)
    threading.Thread(target=guard, daemon=True).start()
    _M = build_market(folder)
    _POOLS = turnuva.pools(_M["tr"].first_month)


def _child_trial(p: dict, floor: float) -> dict:
    return bot.evaluate(p, _M["tr"], *turnuva.ELEME, pool=_POOLS[0], floor=floor)


def _child_job(p: dict, kind: str, plan: dict) -> dict:
    return turnuva.run_job(_M, p, kind, plan, *_POOLS)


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


def free_gb() -> float:
    try:
        if os.name == "nt":
            import ctypes

            class Mem(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong), *(
                    (k, ctypes.c_ulonglong) for k in ("total", "free", "tp", "fp", "tv", "fv", "ext"))]
            x = Mem()
            x.size = ctypes.sizeof(Mem)
            return x.free / 2**30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(x)) else 8.0
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(line.split()[1]) for line in f if line.startswith("MemAvailable")) / 2**20
    except Exception:  # noqa: BLE001
        return 8.0


def worker_count(cores: int, memory: float) -> int:
    """Bir çekirdek ve 2 GB bellek her zaman bilgisayara kalır."""
    return max(1, min(MAX_WORKERS, cores - 1, int((memory - 2) / WORKER_GB)))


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
        self.t = turnuva.Tournament(folder)
        self.mk: dict[str, Market] = {}
        self.pool: cf.ProcessPoolExecutor | None = None
        self.pool_size = 0
        self.busy = {"is": "başlıyor", "yuzde": None}
        self.last = {"bilgi": 0.0, "ekran": 0.0, "veri_dene": 0.0, "kuresel_dene": 0.0}
        self.extra = read_json(self._p("ekstra.json"), {"gun": "", "hafta": ""})
        self.speed: list[float] = []
        self._lessons: tuple[int, dict] | None = None
        self._info: tuple[int, int, frozenset] = (-1, -1, frozenset())  # (toplayıcı sürümü, tur, seri adları)
        self._queue: list[dict] = []
        self._exam = self.t.last_exam()
        self._data_summary = self._data_state()
        self._refs: dict[str, list] = read_json(self._p("kiyas_egrileri.json"), {})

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
        now, fresh = time.time(), False
        if now - self.data.state["son"] > DATA_EVERY and now - self.last["veri_dene"] > 1800:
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

    def sync_info(self) -> None:
        """Toplayıcının getirdiği yeni bilgileri tur başında devreye alır. Yepyeni bir seri geldiyse tur beklenmez."""
        c = self.collector
        no, now = self.t.state["no"], time.time()
        if c.version == self._info[0] or no == self._info[1] and now - self.last["bilgi"] < INFO_EVERY:
            return
        snap, version = c.snapshot(), c.version
        names = frozenset(snap["seri"]) | frozenset(snap["filtre"])
        if no == self._info[1] and names <= self._info[2]:
            return
        self.last["bilgi"], self._info = now, (version, no, names)
        write_json(local_path(self.folder, "bilgi.json"), snap)
        attach(self.mk, snap, self.folder)
        self._lessons = None
        self.close_pool()  # yardımcı süreçler yeni bilgileri diskten okur

    def reload(self) -> None:
        self.status("Veri belleğe yükleniyor", None, True)
        self.close_pool()
        self.mk = build_market(self.folder)
        self.pools = turnuva.pools(self.m.first_month)
        model.clean_cache(local_path(self.folder, "tahmin"), {m.tahmin.stamp for m in self.mk.values()})
        self._lessons = None
        self.collector.symbols = self.data.symbols
        self.collector.btc = [(c.close_time, c.close / self.m.usd(c.close_time)) for c in self.m.candles["1d"].get("BTC_TRY", [])]

    def moods(self):
        return [k for k in self.m.mood]

    # --- eleme ve sınav --------------------------------------------------------------------
    def _executor(self) -> cf.ProcessPoolExecutor | None:
        want = 1
        if POWER[self.power()][0] == 0:  # boş bellek yalnızca havuz kurulurken sorulur, çalışırken havuzun kendisi de yer
            want = self.pool_size if self.pool_size > 1 else worker_count(os.cpu_count() or 2, free_gb())
        if want != self.pool_size:
            self.close_pool()
            if want > 1:
                self.pool = cf.ProcessPoolExecutor(want, initializer=_init_child, initargs=(self.folder,))
            self.pool_size = want
        return self.pool

    def width(self) -> int:
        """Aynı anda kaç iş verilsin: "otomatik"te bilgisayar kullanılırken çekirdeklerin dörtte biri."""
        if self.power() == "otomatik" and user_active():
            return max(1, self.pool_size // 4)
        return self.pool_size + 2  # iki iş yedekte bekler, süreçler boş kalmaz

    def pump(self, source: Callable[[], tuple | None], local: Callable) -> Iterator[tuple]:
        """source'tan gelen (iş, fonksiyon, argümanlar) üçlülerini paralel yapar, bittikçe (iş, sonuç) verir.
        source None dönünce eldekiler bitirilir. local(iş): yardımcı süreç yokken aynı işi burada yapar."""
        ex = self._executor()
        if ex is None:
            while not self.stopping() and (x := source()):
                t0 = time.time()
                yield x[0], local(x[0])
                duty = POWER[self.power()][1]
                if duty < 1:
                    self.pause((time.time() - t0) * (1 / duty - 1))
            return
        flight: dict[cf.Future, object] = {}
        while True:
            width = self.width()
            while len(flight) < width and (x := source()):
                flight[ex.submit(x[1], *x[2])] = x[0]
            if not flight:
                return
            for f in cf.wait(flight, timeout=1, return_when=cf.FIRST_COMPLETED).done:
                yield flight.pop(f), f.result()
            if self.stopping():
                for f in flight:
                    f.cancel()
                return

    def close_pool(self) -> None:
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)
        self.pool, self.pool_size = None, 0

    def trial_batch(self) -> None:
        t0, n = time.time(), 0
        out = 0  # verilmiş ama bitmemiş

        def source() -> tuple | None:
            nonlocal out
            if time.time() - t0 > SLICE or self.t.pending <= out:
                return None
            if not self._queue:
                self._queue = self.t.next_candidates(min(8, self.t.pending - out), self.moods(), self.m.infos())
                if not self._queue:
                    return None
            p = self._queue.pop()
            floor = self.t.floor(p)
            out += 1
            return (p, floor), _child_trial, (p, floor)

        goal = self.t.state["hedef"]
        for (p, _), r in self.pump(source, lambda x: bot.evaluate(
                x[0], self.m, *turnuva.ELEME, pool=self.pools[0], floor=x[1])):
            self.t.add(p, r)
            out -= 1
            n += 1
            self.status(f"Tur {self.t.state['no']}: ayarlar yarışıyor", len(self.t.trials) / goal * 100)
        if n:
            self.speed = (self.speed + [(time.time() - t0) / n])[-15:]
        elif not self.stopping():
            self.pause(5)

    def exam(self) -> bool:
        plan, results = self.t.plan(self.m.archive_end, "kuresel" in self.mk, self.moods(), self.m.infos())
        if not plan["adaylar"]:
            log.info("Tur %d: sınava girecek yeni davranışlı ayar yok, yeni tur başlıyor", plan["no"])
            self.t.close_round(None)
            self._lessons = None
            return True
        if results:
            log.info("Yarım kalan sınav %d sürüyor: %d sonuç hazır", plan["no"], len(results))
        jobs = self.t.exam_jobs(plan)
        todo = [j for j in jobs if j[0] not in results]
        saved, n = time.time(), len(plan["adaylar"])
        self.t.save_partial(plan, results)  # dönemler çekildi: kapat-aç ile yeniden kura çekilemez
        rest = iter(todo)

        def source() -> tuple | None:
            j = next(rest, None)
            return j and (j, _child_job, (j[1], j[2], plan))
        for j, r in self.pump(source, lambda j: turnuva.run_job(self.mk, j[1], j[2], plan, *self.pools)):
            results[j[0]] = r
            if time.time() - saved > 45:
                self.t.save_partial(plan, results)
                saved = time.time()
            self.status(f"Sınav {plan['no']}: {n} aday, zamanı belirsiz dönemlerde ({len(results)}/{len(jobs)})",
                        len(results) / len(jobs) * 100)
        if len(results) < len(jobs):
            self.t.save_partial(plan, results)
            return False
        self.t.save_partial(plan, results)
        self.status("Sınav değerlendiriliyor", None, True)
        exam = self.t.grade(plan, results, self.mk)
        rapor.export_exam(self.dir, exam)
        self._exam, self._lessons = exam, None
        log.info("Sınav %d bitti: %d/%d geçti, kasadan %d", exam["no"], exam["gecen"], n, exam["kasadan"])
        self.curves()
        self.reports(force=True)
        return True

    def curves(self) -> None:
        """Şampiyonların ve kıyasların karşılaştırma eğrileri (yalnızca gösterim için)."""
        m, end = self.m, self.m.archive_end
        start = turnuva.SINAV_START
        for c in self.t.champions:
            if not c.get("egri") or c.get("egri_son", 0) < end:
                e = bot.play(c["p"], m, start, end)
                c.update(egri=turnuva.curve(m, e.equity_curve, end), egri_son=end)
        self.t.save_champions()
        self._refs = {k: turnuva.curve(m, v, end) for k, v in bot.benchmarks(m, start, end).items()}
        self._refs["Zar atan bot"] = turnuva.curve(m, bot.play(bot.random_bot(1), m, start, end).equity_curve, end)
        write_json(self._p("kiyas_egrileri.json"), self._refs)

    # --- ekran ve rapor ----------------------------------------------------------------------
    def lessons(self) -> dict:
        n = len(self.t.trials)
        if self._lessons and (n - self._lessons[0] < 50):
            return self._lessons[1]
        groups = self._exam["gruplar"] if self.m and self._exam else {}
        study = self.collector.study
        les, total = self.t.lessons(), self.t.total
        out = {"ayarlar": [{**x, "etiket": rapor.label(x["ayar"]),
                            "degerler": [{**r, "etiket": rapor.value(x["ayar"], r["deger"])} for r in x["degerler"]]}
                           for x in les],
               "gruplar": groups, "haber": study, "kelimeler": self.collector.words, "notlar": rapor.notes(les, groups, self._exam, study, total)}
        self._lessons = (n, out)
        return out

    def screen(self) -> dict:
        s, ex = self.t.state, self._exam
        speed = sum(self.speed) / len(self.speed) if self.speed else None
        top = sorted((t for t in self.t.trials.values() if not t.get("elendi")), key=lambda t: -t["skor"])[:10]
        return {
            "surum": 3, "ts": int(time.time()), "is": self.busy, "guc": self.power(),
            "veri": self._data_summary, "haber": {**self.collector.summary, "liste": self.collector.items[:30]},
            "kaynaklar": self.collector.source_rows,
            "sezon": {"no": s["no"], "deneme": self.t.total, "sezonda": len(self.t.trials), "hedef": s["hedef"],
                      "sn_deneme": round(speed, 2) if speed else None,
                      "kalan_sn": round(self.t.pending * speed) if speed else None,
                      "erken": sum(bool(t.get("elendi")) for t in self.t.trials.values()),
                      "paralel": min(self.pool_size, self.width()) if self.pool else 1,
                      "en_iyi": [{k: t[k] for k in ("id", "p", *turnuva.RESULT_COLS)} for t in top]},
            "yontemler": self.methods(), "gunce": rapor.diary(s["gunce"][-20:]), "sezgi": s.get("sezgi"),
            "sinav": {k: v for k, v in ex.items() if k not in ("islemler", "gruplar", "aile")} if ex else None,
            "turlar": s["sinavlar"][-12:], "sinav_sayisi": len(s["sinavlar"]), "sinanan": len(s["sinanan"]), "aile": len(self.t.family),
            "testler": turnuva.TESTS, "sampiyonlar": self.t.champions, "kiyaslar": self._refs,
            "kasa": {"acilis": len(self.t.vault["acilis"]), "gecen": sum(x["gecti"] for x in self.t.vault["acilis"])},
            "dersler": self.lessons(), "etiketler": {"ad": rapor.LABELS, "deger": rapor.VALUES,
                                                          "bilgi": {n: rapor.value("kural.al", n) for n in self.m.infos()} if self.m else {}},
            "raporlar": self._report_list(),
        }

    def methods(self) -> list[dict]:
        """Yöntemlerin karnesi: denemelerden aldıkları pay ve şimdiye kadarki sonuçları."""
        now: dict[str, int] = {}
        for t in self.t.trials.values():
            now[t["p"]["strategy_name"]] = now.get(t["p"]["strategy_name"], 0) + 1
        out = []
        for m, share in self.t.shares().items():
            x = self.t.state["yontem"].get(m, {})
            out.append({"ad": m, "etiket": rapor.VALUES["strategy_name"][m], "aciklama": rapor.METHODS[m], "pay": round(share * 100, 1),
                        "deneme": x.get("toplam", 0) + now.get(m, 0), "en_iyi": x.get("en_iyi"),
                        "basari": round(x["iyi"] / x["n"] * 100, 1) if x.get("n", 0) >= 20 else None,
                        "sinav": x.get("sinav", 0), "en_not": x.get("en_not")})
        return sorted(out, key=lambda x: -x["pay"])

    def _report_list(self) -> list[str]:
        out = []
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

    def reports(self, force: bool = False) -> None:
        day, week = time.strftime("%Y-%m-%d"), time.strftime("%G-H%V")
        if self.m is None or self.t.total < 200 or (not force and self.extra["gun"] == day):
            return
        screen = self.screen()
        rapor.daily(self.dir, screen)
        if force or self.extra["hafta"] != week:
            rapor.weekly(self.dir, screen, self._exam)
        rapor.export_all(self.dir, self.t)
        write_json(self._p("son_durum.json"), screen)
        self.extra.update(gun=day, hafta=week)
        write_json(self._p("ekstra.json"), self.extra)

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
        self.reports()
        if self.t.pending:
            self.trial_batch()
        else:
            self.exam()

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
                    self.close_pool()
                    self.status(f"Hata, yeniden denenecek: {exc}", None, True)
                    self.pause(min(300, 10 * errors))
        finally:
            self.collector.stop()
            self.close_pool()
            self.t.flush()
            self.status("Kapalı", None, True)


def selftest(out: str) -> None:
    """CI: paketlenmiş exe'de ayrı süreçlerin gerçekten çalıştığını doğrular."""
    with cf.ProcessPoolExecutor(2) as ex:
        ok = list(ex.map(bot.key, [{"a": 1}, {"a": 2}])) == [bot.key({"a": 1}), bot.key({"a": 2})]
    write_json(out, {"ok": ok and all(
        len(Dataset(os.path.dirname(out), market=k).symbols) > n for k, n in (("tr", 100), ("kuresel", 40)))
        and len(NewsData(os.path.dirname(out)).history) > 3000})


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
