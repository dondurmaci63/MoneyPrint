"""Öğrenme modunun arka plan süreci. Uygulamadan ayrı, düşük öncelikli çalışır; arayüz hiç takılmaz.

Uygulama ile yalnızca dosya üzerinden konuşur (reports/ogrenme_1.4):
  kontrol.json  uygulama yazar: açık mı, bilgisayar kullanımı
  dur           uygulama yazar: süreç kendini düzgünce kapatır
  ekran.json    bu süreç yazar: arayüzde görünen her şey
Ayarlar sekmesindeki settings.json hiç okunmaz ve yazılmaz.

Her şey diske yazıldığı için süreç nerede durursa oradan sürer: inen aylar, denenen ayarlar, yarım kalan sınav.
Canlı lig (lig.py) 1.7'ye kadar kapalıdır, buradan çağrılmaz.
"""

from __future__ import annotations

import concurrent.futures as cf
import logging
import os
import sys
import threading
import time
import traceback

from . import bot, rapor, turnuva
from .bot import DAY, Market
from .haber import NewsData
from .veri import Dataset, read_json, screen_path, write_json

log = logging.getLogger("moneyprint.lab")

POWER = {"hafif": (1, 0.3), "normal": (1, 1.0), "tam": (0, 1.0)}  # (kaç işlem, çalışma oranı); 0 = çekirdeğe göre
NEWS_EVERY = 1800
DATA_EVERY = 24 * 3600

_M: dict[str, Market] = {}
_POOLS: tuple = ()


def reports_dir(folder: str) -> str:
    return os.path.join(folder, "reports", "ogrenme_1.4")


def build_market(folder: str) -> dict[str, Market]:
    """{"tr": ..., "kuresel": ...}; küresel bölüm tamamen inmediyse yalnızca "tr"."""
    moods, out = NewsData(folder).moods(), {}
    for name in ("tr", "kuresel"):
        ds = Dataset(folder, market=name)
        if ds.ready():
            candles = ds.load()
            out[name] = Market(candles, ds.full_universe(candles), moods)
    return out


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


def _child_trial(p: dict) -> dict:
    return bot.evaluate(p, _M["tr"], *turnuva.ELEME, pool=_POOLS[0])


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
    def __init__(self, folder: str, parent: int = 0, client=None, news: NewsData | None = None):
        self.folder = folder
        self.dir = reports_dir(folder)
        os.makedirs(self.dir, exist_ok=True)
        self.watch = ParentWatch(parent)
        self.client = client
        self.data = Dataset(folder)
        self.world = Dataset(folder, market="kuresel")
        self.news = news or NewsData(folder)
        self.t = turnuva.Tournament(folder)
        self.mk: dict[str, Market] = {}
        self.pool: cf.ProcessPoolExecutor | None = None
        self.pool_size = 0
        self.busy = {"is": "başlıyor", "yuzde": None}
        self.last = {"haber": 0.0, "ekran": 0.0, "veri_dene": 0.0, "kuresel_dene": 0.0}
        self.extra = read_json(self._p("ekstra.json"), {"gun": "", "hafta": ""})
        self.speed: list[float] = []
        self._lessons: tuple[int, dict] | None = None
        self._news_items: list[dict] = []
        self._exam = self.t.last_exam()
        self._data_summary = self._data_state()
        self._news_summary = self.news.summary()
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
        p = read_json(self._p("kontrol.json"), {}).get("guc", "normal")
        return p if p in POWER else "normal"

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

    def sync_news_history(self) -> None:
        """Haber geçmişini adım adım indirir; her çağrıda en çok bir istek, öğrenme beklemez."""
        ready = self.news.sync_history()
        self._news_summary = self.news.summary()
        if ready:
            self.set_moods()

    def set_moods(self) -> None:
        for m in self.mk.values():
            m.refresh_moods(self.news.moods())
        self._lessons = None
        self.close_pool()  # yardımcı süreçler yeni filtreleri diskten yeniden okur

    def reload(self) -> None:
        self.status("Veri belleğe yükleniyor", None, True)
        self.news.sync_funding()
        self.mk = build_market(self.folder)
        self.pools = turnuva.pools(self.m.first_month)
        self._lessons = None
        self.close_pool()

    def moods(self):
        return [k for k in self.m.mood]

    def news_tick(self) -> None:
        if time.time() - self.last["haber"] < NEWS_EVERY:
            return
        self.last["haber"] = time.time()
        try:
            self._news_items = self.news.collect(self.data.symbols)
        except Exception as exc:  # noqa: BLE001
            log.warning("Haberler toplanamadı: %s", exc)
        self._news_summary = self.news.summary()

    # --- eleme ve sınav --------------------------------------------------------------------
    def _executor(self) -> cf.ProcessPoolExecutor | None:
        """"Tam güç"te çekirdeklerin yarısı (en fazla 4) ayrı süreçte çalışır."""
        want = min(4, max(1, (os.cpu_count() or 2) // 2)) if POWER[self.power()][0] == 0 else 1
        if want != self.pool_size:
            self.close_pool()
            if want > 1:
                self.pool = cf.ProcessPoolExecutor(want, initializer=_init_child, initargs=(self.folder,))
            self.pool_size = want
        return self.pool

    def close_pool(self) -> None:
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)
        self.pool, self.pool_size = None, 0

    def trial_batch(self) -> None:
        ex = self._executor()
        n = self.pool_size * 4 if ex else 1
        ps = self.t.next_candidates(min(n, self.t.pending), self.moods())
        if not ps:
            self.pause(5)
            return
        t0 = time.time()
        if ex:
            futures = [(p, ex.submit(_child_trial, p)) for p in ps]
            for p, f in futures:
                self.t.add(p, f.result())
        else:
            for p in ps:
                self.t.add(p, bot.evaluate(p, self.m, *turnuva.ELEME, pool=self.pools[0]))
        took = time.time() - t0
        duty = POWER[self.power()][1]
        if duty < 1:
            self.pause(took * (1 / duty - 1))
        self.speed = (self.speed + [(time.time() - t0) / len(ps)])[-50:]
        goal = self.t.state["hedef"]
        self.status(f"Tur {self.t.state['no']}: ayarlar yarışıyor", len(self.t.trials) / goal * 100)

    def exam(self) -> bool:
        plan, results = self.t.plan(self.m.archive_end, "kuresel" in self.mk, self.moods())
        if results:
            log.info("Yarım kalan sınav %d sürüyor: %d sonuç hazır", plan["no"], len(results))
        ex = self._executor()
        jobs = self.t.exam_jobs(plan)
        todo = [j for j in jobs if j[0] not in results]
        done, saved, n = len(jobs) - len(todo), time.time(), len(plan["adaylar"])
        self.t.save_partial(plan, results)  # dönemler çekildi: kapat-aç ile yeniden kura çekilemez
        futures = [(j, ex.submit(_child_job, j[1], j[2], plan)) for j in todo] if ex else [(j, None) for j in todo]
        for i, (j, f) in enumerate(futures):
            if self.stopping():
                for _, g in futures[i:]:
                    if g:
                        g.cancel()
                self.t.save_partial(plan, results)
                return False
            results[j[0]] = f.result() if f else turnuva.run_job(self.mk, j[1], j[2], plan, *self.pools)
            if time.time() - saved > 45:
                self.t.save_partial(plan, results)
                saved = time.time()
            self.status(f"Sınav {plan['no']}: {n} aday, zamanı belirsiz dönemlerde ({done + i + 1}/{len(jobs)})",
                        (done + i + 1) / len(jobs) * 100)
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
        groups, study = {}, []
        if self.m:
            groups = self._exam["gruplar"] if self._exam else {}
            study = self.news.study([(c.close_time, c.close / self.m.usd(c.close_time))
                                     for c in self.m.candles["1d"].get("BTC_TRY", [])])
        les, total = self.t.lessons(), self.t.total
        out = {"ayarlar": [{**x, "etiket": rapor.label(x["ayar"]),
                            "degerler": [{**r, "etiket": rapor.value(x["ayar"], r["deger"])} for r in x["degerler"]]}
                           for x in les],
               "gruplar": groups, "haber": study, "notlar": rapor.notes(les, groups, self._exam, study, total)}
        self._lessons = (n, out)
        return out

    def screen(self) -> dict:
        s, ex = self.t.state, self._exam
        speed = sum(self.speed) / len(self.speed) if self.speed else None
        top = sorted(self.t.trials.values(), key=lambda t: -t["skor"])[:10]
        return {
            "surum": 2, "ts": int(time.time()), "is": self.busy, "guc": self.power(),
            "veri": self._data_summary, "haber": {**self._news_summary, "liste": self._news_items[:30]},
            "sezon": {"no": s["no"], "deneme": self.t.total, "sezonda": len(self.t.trials), "hedef": s["hedef"],
                      "sn_deneme": round(speed, 2) if speed else None,
                      "kalan_sn": round(self.t.pending * speed) if speed else None,
                      "en_iyi": [{k: t[k] for k in ("id", "p", *turnuva.RESULT_COLS)} for t in top]},
            "sinav": {k: v for k, v in ex.items() if k not in ("islemler", "gruplar")} if ex else None,
            "turlar": s["sinavlar"][-12:], "sinav_sayisi": len(s["sinavlar"]), "sinanan": len(s["sinanan"]),
            "testler": turnuva.TESTS, "sampiyonlar": self.t.champions, "kiyaslar": self._refs,
            "kasa": {"acilis": len(self.t.vault["acilis"]), "gecen": sum(x["gecti"] for x in self.t.vault["acilis"])},
            "dersler": self.lessons(), "etiketler": {"ad": rapor.LABELS, "deger": rapor.VALUES},
            "raporlar": self._report_list(),
        }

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
        self.news_tick()
        self.sync_news_history()
        if self.stopping():
            return
        self.reports()
        if self.t.pending:
            self.trial_batch()
        else:
            self.exam()

    def run(self) -> None:
        errors = 0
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
