"""Öğrenme modunun arka plan süreci. Uygulamadan ayrı, düşük öncelikli çalışır; arayüz hiç takılmaz.

Uygulama ile yalnızca dosya üzerinden konuşur (reports/ogrenme_1.4):
  kontrol.json  uygulama yazar: açık mı, bilgisayar kullanımı
  dur           uygulama yazar: süreç kendini düzgünce kapatır
  ekran.json    bu süreç yazar: arayüzde görünen her şey
Ayarlar sekmesindeki settings.json hiç okunmaz ve yazılmaz.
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
from .haber import NewsData, news_gate
from .lig import League
from .veri import Dataset, read_json, screen_path, write_json

log = logging.getLogger("moneyprint.lab")

POWER = {"hafif": (1, 0.3), "normal": (1, 1.0), "tam": (0, 1.0)}  # (kaç işlem, çalışma oranı); 0 = çekirdeğe göre
LIVE_EVERY = 300
NEWS_EVERY = 1800
NEWS_TRIALS = 500
DATA_EVERY = 24 * 3600

_M: Market | None = None
_POOLS: tuple = ()


def reports_dir(folder: str) -> str:
    return os.path.join(folder, "reports", "ogrenme_1.4")


def build_market(folder: str) -> Market:
    ds = Dataset(folder)
    candles = ds.load()
    return Market(candles, ds.full_universe(candles), NewsData(folder).moods())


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
    _POOLS = turnuva.pools(_M.first_month)


def _child_trial(p: dict) -> dict:
    return bot.evaluate(p, _M, *turnuva.ELEME, pool=_POOLS[0])


def _child_job(p: dict, kind: str, end: int) -> dict:
    return turnuva.run_job(_M, p, kind, end, *_POOLS)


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
        self.news = news or NewsData(folder)
        self.t = turnuva.Tournament(folder)
        self.league = League(folder)
        self.m: Market | None = None
        self.pool: cf.ProcessPoolExecutor | None = None
        self.pool_size = 0
        self.busy = {"is": "başlıyor", "yuzde": None}
        self.last = {"canli": 0.0, "haber": 0.0, "ekran": 0.0, "veri_dene": 0.0, "disa": 0.0}
        self._exported = -1
        self.extra = read_json(self._p("ekstra.json"), {"gun": "", "hafta": ""})
        self.live_error = ""
        self.live_ok = 0
        self.prices: dict[str, float] = {}
        self.speed: list[float] = []
        self._lessons: tuple[int, dict] | None = None
        self._news_items: list[dict] = []
        self._exam = self.t.last_exam()
        self._data_summary = self.data.summary()
        self._news_summary = self.news.summary()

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
    def sync(self) -> None:
        """Veri bir günden eskiyse eksikleri indirir, piyasayı belleğe yeniler."""
        now = time.time()
        if now - self.data.state["son"] > DATA_EVERY and now - self.last["veri_dene"] > 1800:
            self.last["veri_dene"] = now
            self.status("Veri seti denetleniyor", 0, True)
            res = self.data.sync(lambda i, n, s: self.status(f"Veri iniyor: {s} ({i}/{n})", i / max(n, 1) * 100),
                                 self.client, self.stopping)
            if res.get("durdu"):
                return
            log.info("Öğrenme verisi: %d ay indi, %d hata, %.0f sn", res["indirilen"], res["hata"], res["sure"])
            self._data_summary = self.data.summary()
            self.reload()
        if self.m is None and self.data.ready():
            self.reload()

    def sync_news_history(self) -> None:
        """Haber geçmişini adım adım indirir; her çağrıda en çok bir istek, öğrenme beklemez."""
        ready = self.news.sync_history()
        self._news_summary = self.news.summary()
        if ready:
            if "haber" not in self.m.mood and "haber" in self.news.moods() and self.t.trials:
                self.t.state["hedef"] += NEWS_TRIALS  # geçmiş sonradan geldi: haber filtresi de bu sezon denensin
                self.t.save()
            self.m.refresh_moods(self.news.moods())
            self._lessons = None
            self.close_pool()  # yardımcı süreçler yeni haber filtresini diskten yeniden okur

    def reload(self) -> None:
        self.status("Veri belleğe yükleniyor", None, True)
        candles = self.data.load()
        self.m = Market(candles, self.data.full_universe(candles), self.news.moods())
        self.pools = turnuva.pools(self.m.first_month)
        self._lessons = None
        self.close_pool()

    def moods(self):
        return [k for k in self.m.mood]

    # --- canlı lig ------------------------------------------------------------------------
    def live_tick(self, force: bool = False) -> None:
        if self.m is None or (not force and time.time() - self.last["canli"] < LIVE_EVERY):
            return
        self.last["canli"] = time.time()
        now = int(time.time() * 1000)
        self.league.open(now)
        self._fetch_live(now)
        gate = None
        if any(b["haber"] for b in self.league.active):
            first = min(b["katildi"] for b in self.league.active if b["haber"])
            gate = news_gate(self.news.archive_since(first), self.news)
        self.league.update(self.m, now, self.prices, gate)
        dropped = self.league.relegate(now)
        if dropped:
            log.info("Küme düşen: %s", ", ".join(b["ad"] for b in dropped))
            self.league.update(self.m, now, self.prices, gate)
        if len(self.league.journal(10**9)) != self._exported or time.time() - self.last["disa"] > 3600:
            self.league.export()
            self._exported, self.last["disa"] = len(self.league.journal(10**9)), time.time()

    def _symbols_needed(self, now: int) -> list[str]:
        need = {bot.CASH_SYMBOL, "BTC_TRY"} | set(self.m.coins_at(now, 16)) | {
            p["coin"].split("~")[0] for r in self.league.tables for p in r["acik"]}
        for b in self.league.active:
            need |= self.m.coins_at(now, b["p"]["coin_k"], None, b["p"]["coin_secim"])
        return sorted(need)

    def _fetch_live(self, now: int) -> None:
        """Son mumları çeker; kapanmış olanları kalıcı kaydeder. Yeni mum kapanınca piyasa güncellenir."""
        if self.client is None:
            return
        fails = 0
        syms = self._symbols_needed(now)
        for s in syms:
            if self.stopping():
                return
            try:
                for iv in ("4h", "1d"):
                    key = s if s == bot.CASH_SYMBOL else _segment(self.m, iv, s)
                    series = self.m.cash[iv] if s == bot.CASH_SYMBOL else self.m.candles[iv].get(key, [])
                    span = 4 * 3_600_000 if iv == "4h" else DAY
                    last = series[-1].close_time if series else now - 400 * span
                    if iv == "1d" and now - last <= span:
                        continue  # yeni günlük mum kapanmadı
                    missing = min(1000, int((now - last) // span) + 2)
                    got = self.client.klines(s, iv, limit=max(missing, 2))
                    closed = [c for c in got if c.close_time < now and c.close_time > last]
                    if got and iv == "4h":
                        self.prices[s] = got[-1].close
                    if closed:
                        self.data.record_live(s, iv, closed)
                        self.m.append(s, iv, closed)
                self.live_ok = int(time.time())
            except Exception as exc:  # noqa: BLE001
                fails += 1
                self.live_error = f"{s}: {exc}"
                if fails >= 3:  # bağlantı yok: kalanları boşuna deneme
                    log.warning("Canlı fiyat alınamadı: %s", self.live_error)
                    break
        else:
            if not fails:
                self.live_error = ""
        self.m.refresh_moods(self.news.moods())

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
        done = len(self.t.trials) - (self.t.state["hedef"] - turnuva.SEASON_TRIALS)
        self.status(f"Sezon {self.t.state['no']}: ayarlar yarışıyor", done / turnuva.SEASON_TRIALS * 100)

    def exam(self) -> bool:
        end = self.m.archive_end
        fin = self.t.finalists()
        if not fin:
            return False
        ex = self._executor()
        jobs = self.t.exam_jobs(fin, end, self.moods())
        results = {}
        futures = [(j, ex.submit(_child_job, j[2], j[3], end)) for j in jobs] if ex else [(j, None) for j in jobs]
        for i, (j, f) in enumerate(futures):
            if self.stopping():
                return False  # yarım sınav sayılmaz, sonraki açılışta aynı adaylarla baştan yapılır
            results[(j[0], j[1])] = f.result() if f else turnuva.run_job(self.m, j[2], j[3], end, *self.pools)
            self.status(f"Sınav {self.t.state['no']}: {len(fin)} aday ({i + 1}/{len(jobs)})", (i + 1) / len(jobs) * 100)
            if not ex:
                self.live_tick()
        self.status("Sınav değerlendiriliyor", None, True)
        exam = self.t.grade(fin, results, self.m, end)
        rapor.export_exam(self.dir, exam)
        self._exam, self._lessons = exam, None
        added = self.league.promote(exam, int(time.time() * 1000))
        log.info("Sınav %d bitti: %d/%d geçti, lige %d bot girdi", exam["no"], exam["gecen"], len(fin), len(added))
        self.live_tick(force=True)
        self.reports(force=True)
        return True

    # --- ekran ve rapor ----------------------------------------------------------------------
    def lessons(self) -> dict:
        n = len(self.t.trials)
        if self._lessons and (n - self._lessons[0] < 50):
            return self._lessons[1]
        groups, study = {}, []
        if self.m:
            groups = turnuva.trade_groups(self._exam["islemler"], self.m) if self._exam else {}
            study = self.news.study([(c.close_time, c.close / self.m.usd(c.close_time))
                                     for c in self.m.candles["1d"].get("BTC_TRY", [])])
        les = self.t.lessons()
        out = {"ayarlar": [{**x, "etiket": rapor.label(x["ayar"]),
                            "degerler": [{**r, "etiket": rapor.value(x["ayar"], r["deger"])} for r in x["degerler"]]}
                           for x in les],
               "gruplar": groups, "haber": study, "notlar": rapor.notes(les, groups, self._exam, study, n)}
        self._lessons = (n, out)
        return out

    def screen(self) -> dict:
        s, ex = self.t.state, self._exam
        start = s["hedef"] - turnuva.SEASON_TRIALS
        speed = sum(self.speed) / len(self.speed) if self.speed else None
        top = sorted(self.t.trials.values(), key=lambda t: -t["skor"])[:10]
        next_exam = max(0.0, s["son_sinav"] + turnuva.SEASON_DAYS * 86400 - time.time()) if s["son_sinav"] else 0.0
        return {
            "surum": 1, "ts": int(time.time()), "is": self.busy, "guc": self.power(),
            "canli": {"son": self.live_ok, "hata": self.live_error},
            "veri": self._data_summary, "haber": {**self._news_summary, "liste": self._news_items[:30]},
            "sezon": {"no": s["no"], "deneme": len(self.t.trials), "sezonda": len(self.t.trials) - start,
                      "hedef": turnuva.SEASON_TRIALS, "sn_deneme": round(speed, 2) if speed else None,
                      "kalan_sn": round(self.t.pending * speed) if speed else None,
                      "sinava_gun": round(next_exam / 86400, 1), "en_iyi": [
                          {**{k: t[k] for k in ("id", "p", *turnuva.RESULT_COLS)}} for t in top]},
            "sinav": {k: v for k, v in ex.items() if k != "islemler"} | {
                "adaylar": [{k: v for k, v in r.items() if k != "haftalik"} for r in ex["adaylar"]]} if ex else None,
            "testler": turnuva.TESTS,
            "lig": {"tablo": self.league.tables, "gunluk": self.league.journal(), "dusenler": self.league.retired(),
                    "sart_gun": 90, "sart_islem": 30},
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
        if self.m is None or not self.league.tables or (not force and self.extra["gun"] == day):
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
        self.live_tick()
        self.sync_news_history()
        self.reports()
        if self.stopping():
            return
        if self.t.pending:
            self.trial_batch()
        elif self.t.exam_due():
            if not self.exam():
                self.pause(5)
        else:
            self.close_pool()
            self.status("Canlı lig izleniyor, yeni sınav günü bekleniyor", None, True)
            self.pause(20)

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


def _segment(m: Market, iv: str, sym: str) -> str:
    """Boşlukla bölünmüş coinde en son parça."""
    return max((k for k in m.candles[iv] if bot.base_symbol(k) == sym),
               key=lambda k: m.candles[iv][k][-1].close_time, default=sym)


def selftest(out: str) -> None:
    """CI: paketlenmiş exe'de ayrı süreçlerin gerçekten çalıştığını doğrular."""
    with cf.ProcessPoolExecutor(2) as ex:
        ok = list(ex.map(bot.key, [{"a": 1}, {"a": 2}])) == [bot.key({"a": 1}), bot.key({"a": 2})]
    write_json(out, {"ok": ok and len(Dataset(os.path.dirname(out)).symbols) > 100})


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
