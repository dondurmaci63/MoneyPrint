"""Haber verisi: geçmiş haber tonu, korku endeksi ve bugünden itibaren biriken haber arşivi.

Geçmiş (günlük):
  haber/ton_gecmisi.csv    GDELT'in dünya basınından ölçtüğü ton (olumlu/olumsuz) ve haber yoğunluğu, 2017'den bugüne.
                           2026 sonuna kadarı uygulamayla gelir (haber_gecmisi.csv), yalnızca yeni günler iner.
                           Konu serileri de buradadır: saldırı, yasak, kurumsal ilgi, faiz haberlerinin yoğunluğu.
  haber/basliklar/YYYY.csv geçmiş haber başlıkları (GDELT, haftada en çok 250); en yeniden 2017'ye doğru kendi kendine iner
  haber/korku_endeksi.csv  Alternative.me Korku & Açgözlülük Endeksi, 2018'den bugüne
  haber/fonlama.csv        Binance BTC vadeli fonlama oranı (günlük ortalama, %), 2020'den bugüne
Güncel:
  haber/arsiv-YYYY-MM.csv  toplanan her haber: yayın zamanı, uygulamanın gördüğü zaman, puan, ilgili coinler

Geleceği görmemek için D gününün değeri ancak D+1 günü bittikten sonra kullanılır: GDELT zamanı yayın saatine
tam denk gelmeyebilir ve gün içindeki değer gün bitmeden bilinemez.
Kaynaklar: The GDELT Project (https://www.gdeltproject.org), Alternative.me, data.binance.vision.
"""

from __future__ import annotations

import bisect
import concurrent.futures as cf
import csv
import io
import logging
import os
import re
import statistics
import time
import zipfile

import requests

from ..app import news as newsmod
from ..app.dataset import months_back
from .veri import read_json, write_atomic, write_json

log = logging.getLogger("moneyprint.lab")

DAY = 86_400_000
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
FNG = "https://api.alternative.me/fng/"
FUNDING = "https://data.binance.vision/data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{}.zip"
PACKED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "haber_gecmisi.csv")
FIRST_YEAR = 2017
PAUSE = 20.0  # GDELT en fazla 5 saniyede bir istek istiyor
QUERIES = {
    "genel": "(bitcoin OR cryptocurrency OR ethereum) sourcelang:english",
    "olumsuz": "(bitcoin OR cryptocurrency) (hack OR ban OR lawsuit OR fraud OR bankruptcy) sourcelang:english",
}
TOPICS = {  # ad: (başlık, GDELT sorgusu)
    "saldiri": ("Hack ve dolandırıcılık", "(hack OR hacked OR stolen OR scam OR fraud)"),
    "yasak": ("Yasak ve düzenleme", "(ban OR crackdown OR lawsuit OR regulation OR SEC)"),
    "kurumsal": ("Kurumsal ilgi ve ETF", "(ETF OR institutional OR BlackRock OR adoption)"),
    "faiz": ("Faiz ve enflasyon", '("interest rates" OR inflation OR "Federal Reserve")'),
    "cokus": ("Çöküş ve iflas", "(crash OR plunge OR bankruptcy OR collapse)"),
    "rekor": ("Rekor ve yükseliş", '("record high" OR rally OR surge OR soars)'),
}
for _k, (_t, _q) in TOPICS.items():
    QUERIES[_k] = f"(bitcoin OR cryptocurrency) {_q} sourcelang:english"
STOP = frozenset("the a an and or of to in on for with at by from as is are was be it its this that has have will after over "
                 "new says how what why your you s us up out now more than into amid could may can not but about crypto bitcoin "
                 "btc cryptocurrency cryptocurrencies ve bir bu için ile de da".split())
SERIES = [("genel_ton", "genel", "timelinetone"), ("genel_yogunluk", "genel", "timelinevol"),
          ("olumsuz_yogunluk", "olumsuz", "timelinevol"), *((f"konu_{k}", k, "timelinevol") for k in TOPICS)]
SERIES_TITLES = {"genel_ton": "Haber tonu", "genel_yogunluk": "Kripto haberi yoğunluğu", "olumsuz_yogunluk": "Kötü haber yoğunluğu",
                 "korku": "Korku endeksi", "fonlama": "BTC fonlama oranı", "baslik_puani": "Başlık puanı",
                 **{f"konu_{k}": f"{v[0]} haberleri" for k, v in TOPICS.items()}}
WEEK = 7 * 86400
FIRST_WEEK = 1483315200  # 2 Ocak 2017, Pazartesi
RSS = ["https://cointelegraph.com/rss", "https://decrypt.co/feed", "https://www.aa.com.tr/tr/rss/default?cat=ekonomi",
       "https://www.bloomberght.com/rss"]


def parse_timeline(payload: dict) -> dict[str, float]:
    """GDELT zaman çizelgesi JSON'u -> {YYYY-MM-DD: değer}. Aynı güne birden çok nokta gelirse ortalaması."""
    days: dict[str, list[float]] = {}
    for series in payload.get("timeline") or []:
        for d in series.get("data") or []:
            s = str(d.get("date", ""))
            if len(s) >= 8 and s[:8].isdigit() and d.get("value") is not None:
                days.setdefault(f"{s[:4]}-{s[4:6]}-{s[6:8]}", []).append(float(d["value"]))
        break  # yalnızca ilk seri istenen ölçü
    return {k: statistics.fmean(v) for k, v in days.items()}


class NewsData:
    def __init__(self, folder: str, session=None, pause: float = PAUSE):
        self.dir = os.path.join(folder, "veri_seti_1.4", "haber")
        self.session = session or requests
        self.pause = pause
        self.state = read_json(os.path.join(self.dir, "durum.json"), {"son": 0, "hata": ""})
        self._titles: list | None = None
        self.history = self._read(PACKED)  # os.path.join tam yolu olduğu gibi bırakır
        for d, v in self._read("ton_gecmisi.csv").items():
            self.history.setdefault(d, {}).update(v)
        self.fear = {k: v["endeks"] for k, v in self._read("korku_endeksi.csv").items() if "endeks" in v}
        self.funding = {k: v["oran"] for k, v in self._read("fonlama.csv").items() if "oran" in v}

    def path(self, *p: str) -> str:
        return os.path.join(self.dir, *p)

    def _read(self, name: str) -> dict[str, dict]:
        try:
            with open(self.path(name), encoding="utf-8-sig", newline="") as f:
                return {r["gun"]: {k: float(v) for k, v in r.items() if k != "gun" and v} for r in csv.DictReader(f)}
        except OSError:
            return {}

    # --- geçmiş ----------------------------------------------------------------------
    def sync_history(self, now: float | None = None) -> bool:
        """Sıradaki TEK isteği yapar ve hemen döner; öğrenme beklemez. True: bütün seriler güncel, yeni veri var.

        GDELT bütün dönemi tek yanıtta günlük olarak veriyor, bu yüzden seri başına tek istek yeter. Kaynak sınır koyarsa
        (429) ara her seferinde ikiye katlanır (1 dakikadan en çok 1 saate) ve kalınan yerden sürer.
        """
        now = now or time.time()
        done = self.state.setdefault("alinan", {})
        if now < self.state.get("sonraki", 0) or now - self.state["son"] < DAY / 1000 and all(x[0] in done for x in SERIES):
            return False
        if now - self.state.get("korku_ts", 0) > DAY / 1000:
            try:
                self._sync_fear()
                self.state["korku_ts"] = now
            except Exception as exc:  # noqa: BLE001 - tonu engellemesin, sonraki turda yeniden denenir
                log.warning("Korku endeksi geçmişi alınamadı: %s", exc)
        todo = [x for x in SERIES if now - done.get(x[0], 0) > DAY / 1000]
        if todo:
            name, q, mode = todo[0]
            try:
                rows = self._timeline(QUERIES[q], mode, self._start(name, now), now)
                if not rows:
                    raise ValueError("boş yanıt")
                for d, v in rows.items():
                    self.history.setdefault(d, {})[name] = round(v, 4)
                done[name] = now
                self.state.update(hata="", deneme=0, sonraki=now + self.pause)
            except Exception as exc:  # noqa: BLE001 - kaynak kapalıysa öğrenme habersiz sürer
                log.warning("Haber geçmişi alınamadı (%s): %s", name, exc)
                n = self.state.get("deneme", 0)
                busy = getattr(getattr(exc, "response", None), "status_code", 0) == 429
                self.state.update(hata="yoğun" if busy else "ulaşılamadı", deneme=n + 1,
                                  sonraki=now + min(3600, 60 * 2 ** min(n, 6)))
        finished = len(todo) <= 1 and not self.state["hata"] and self.state.get("korku_ts", 0) > 0
        if finished:
            self.state["son"] = int(now)
        self._save_history()
        return finished

    def _start(self, name: str, now: float) -> str:
        """Elde geçmiş varsa son bilinen günün bir hafta öncesinden, yoksa baştan."""
        days = [d for d, v in self.history.items() if name in v]
        if len(days) < 1000:
            return f"{FIRST_YEAR}0101000000"
        import calendar
        last = calendar.timegm(time.strptime(max(days), "%Y-%m-%d"))
        return time.strftime("%Y%m%d000000", time.gmtime(min(last, now) - 7 * 86400))

    def _timeline(self, query: str, mode: str, start: str, now: float) -> dict[str, float]:
        r = self.session.get(GDELT, timeout=60, params={
            "query": query, "mode": mode, "format": "json", "STARTDATETIME": start,
            "ENDDATETIME": time.strftime("%Y%m%d%H%M%S", time.gmtime(now))})
        r.raise_for_status()
        return parse_timeline(r.json())

    def _sync_fear(self) -> None:
        r = self.session.get(FNG, params={"limit": 0 if len(self.fear) < 1000 else 60}, timeout=30)
        r.raise_for_status()
        for d in r.json().get("data") or []:
            self.fear[time.strftime("%Y-%m-%d", time.gmtime(int(d["timestamp"])))] = int(d["value"])
        if self.fear:
            write_atomic(self.path("korku_endeksi.csv"),
                         "\ufeffgun,endeks\n" + "".join(f"{k},{self.fear[k]}\n" for k in sorted(self.fear)))

    def sync_funding(self, now: float | None = None) -> int:
        """Eksik ayların fonlama oranları (aylık küçük arşivler). Dönen: yeni gün sayısı."""
        have = {d[:7] for d in self.funding}
        want = [m for m in months_back(150, now) if m >= "2020-01" and m not in have]
        if not want or time.time() - self.state.get("fon_ts", 0) < DAY / 1000:
            return 0
        self.state["fon_ts"] = int(time.time())

        def get(mon: str) -> dict[str, float]:
            r = self.session.get(FUNDING.format(mon), timeout=30)
            if r.status_code == 404:  # son ay henüz yayınlanmamış
                return {}
            r.raise_for_status()
            days: dict[str, list[float]] = {}
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                for x in csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode())):
                    d = time.strftime("%Y-%m-%d", time.gmtime(int(x["calc_time"]) / 1000))
                    days.setdefault(d, []).append(float(x["last_funding_rate"]) * 100)
            return {d: round(statistics.fmean(v), 5) for d, v in days.items()}
        n = 0
        with cf.ThreadPoolExecutor(8) as ex:
            for mon, f in {m: ex.submit(get, m) for m in want}.items():
                try:
                    rows = f.result()
                    self.funding.update(rows)
                    n += len(rows)
                except Exception as exc:  # noqa: BLE001 - eksik ay yarın yeniden denenir
                    log.warning("Fonlama verisi alınamadı %s: %s", mon, exc)
        if n:
            write_atomic(self.path("fonlama.csv"),
                         "\ufeffgun,oran\n" + "".join(f"{k},{self.funding[k]}\n" for k in sorted(self.funding)))
        write_json(self.path("durum.json"), self.state)
        return n

    def _save_history(self) -> None:
        cols = [n for n, _, _ in SERIES]
        write_atomic(self.path("ton_gecmisi.csv"), "\ufeff" + ",".join(["gun", *cols]) + "\n" + "".join(
            ",".join([d, *(str(self.history[d].get(c, "")) for c in cols)]) + "\n" for d in sorted(self.history)))
        write_json(self.path("durum.json"), self.state)

    # --- geçmiş başlıklar ---------------------------------------------------------------
    def sync_headlines(self, now: float | None = None) -> bool:
        """Eksik haftalardan en yenisini indirir; her çağrıda en çok bir istek. True: yeni başlık geldi."""
        now = now or time.time()
        if now < self.state.get("sonraki", 0) or now < self.state.get("baslik_sonraki", 0):
            return False
        got = set(self.state.setdefault("haftalar", []))
        week = FIRST_WEEK + int((now - 2 * 86400 - FIRST_WEEK) // WEEK - 1) * WEEK
        while week in got:
            week -= WEEK
        if week < FIRST_WEEK:
            self.state["baslik_sonraki"] = int(now + 86400)
            return False
        f = "%Y%m%d%H%M%S"
        try:
            r = self.session.get(GDELT, timeout=60, params={
                "query": QUERIES["genel"], "mode": "artlist", "format": "json", "maxrecords": 250, "sort": "hybridrel",
                "STARTDATETIME": time.strftime(f, time.gmtime(week)), "ENDDATETIME": time.strftime(f, time.gmtime(week + WEEK - 1))})
            r.raise_for_status()
            rows, seen = [], set()
            for a in r.json().get("articles") or []:
                title = re.sub(r"\s+([,.:;!?%])", r"\1", " ".join(str(a.get("title", "")).split()))
                day = str(a.get("seendate", ""))[:8]
                if len(day) == 8 and day.isdigit() and title and title.lower() not in seen:
                    seen.add(title.lower())
                    rows.append([f"{day[:4]}-{day[4:6]}-{day[6:]}", title, str(a.get("domain", "")), round(newsmod.score_text(title), 3)])
        except Exception as exc:  # noqa: BLE001
            log.info("Geçmiş başlıklar alınamadı (%s): %s", time.strftime("%Y-%m-%d", time.gmtime(week)), str(exc)[:80])
            n = self.state.get("baslik_deneme", 0)
            self.state.update(baslik_deneme=n + 1, baslik_sonraki=int(now + min(1800, 60 * 2 ** min(n, 5))))
            write_json(self.path("durum.json"), self.state)
            return False
        path = self.path("basliklar", f"{time.strftime('%Y', time.gmtime(week))}.csv")
        new_file = not os.path.exists(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as out:
            w = csv.writer(out)
            if new_file:
                w.writerow(["gun", "baslik", "kaynak", "puan"])
            w.writerows(sorted(rows))
        self.state["haftalar"].append(week)
        self.state.update(baslik_deneme=0, baslik_sonraki=int(now + self.pause))
        write_json(self.path("durum.json"), self.state)
        self._titles = None
        return bool(rows)

    def titles(self) -> list[tuple[str, str, float]]:
        """Bütün başlıklar: geçmiş arşiv ve uygulamanın kendi topladıkları. (gün, başlık, puan)"""
        if self._titles is None:
            out = {}
            folder = self.path("basliklar")
            for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
                for r in _rows(os.path.join(folder, n)):
                    out[(r["gun"], r["baslik"])] = float(r["puan"])
            for p in self._archives():
                for r in _rows(p):
                    out.setdefault((time.strftime("%Y-%m-%d", time.gmtime(int(r["yayin"]))), r["baslik"]), float(r["puan"]))
            self._titles = [(d, t, x) for (d, t), x in sorted(out.items())]
        return self._titles

    def series(self) -> dict[str, dict[str, float]]:
        """Yöntemlerin kullanacağı günlük haber bilgileri."""
        out = {k: {d: v[k] for d, v in self.history.items() if k in v} for k, _, _ in SERIES}
        out["korku"], out["fonlama"] = dict(self.fear), dict(self.funding)
        days: dict[str, list[float]] = {}
        for d, _, x in self.titles():
            days.setdefault(d, []).append(x)
        out["baslik_puani"] = {d: statistics.fmean(v) for d, v in days.items() if len(v) >= 3}
        return {k: v for k, v in out.items() if len(v) >= 200}

    # --- filtreler -------------------------------------------------------------------
    def moods(self) -> dict[str, tuple[list[int], list[bool]]]:
        """haber: ton son 60 günün belirgin altındaysa alış yok. korku: aşırı korku (<20) ya da coşkuda (>80) alış yok.
        fonlama: üç günlük fonlama ortalaması %0,04'ü aşınca (vadelide aşırı kaldıraçlı alım) alış yok."""
        out = {}
        tone = [(d, v["genel_ton"]) for d, v in sorted(self.history.items()) if "genel_ton" in v]
        if len(tone) > 365:
            ts, ok = [], []
            for i in range(60, len(tone)):
                past = [x for _, x in tone[i - 60: i]]
                ts.append(_usable(tone[i][0]))
                ok.append(tone[i][1] >= statistics.fmean(past) - 0.75 * statistics.pstdev(past))
            out["haber"] = (ts, ok)
        if len(self.fear) > 365:
            days = sorted(self.fear)
            out["korku"] = ([_usable(d) for d in days], [20 <= self.fear[d] <= 80 for d in days])
        if len(self.funding) > 365:
            days = sorted(self.funding)
            out["fonlama"] = ([_usable(d) for d in days], [
                statistics.fmean(self.funding[x] for x in days[max(0, i - 2): i + 1]) <= 0.04 for i in range(len(days))])
        return out

    def study(self, btc: list) -> list[dict]:
        """Olay incelemesi: belirli haber günlerinden sonraki 7 günde BTC (dolar bazında verilir), en belirgini başta.

        Üst üste binen günler tek olay sayılır. t: normal günlerden farkın gürültüye oranı; 2'nin altı kanıt değildir.
        """
        closes = {c[0] // DAY: c[1] for c in btc}
        events: dict[str, list[str]] = {}
        for name, _, _ in SERIES:
            title = {"genel_ton": "Haber tonu", "genel_yogunluk": "Kripto haberi sayısı"}.get(name) or (
                TOPICS[name[5:]][0] if name.startswith("konu_") else "")
            pts = [(d, v[name]) for d, v in sorted(self.history.items()) if name in v]
            if not title or len(pts) < 200:
                continue
            for i in range(60, len(pts)):
                past = [x for _, x in pts[i - 60: i]]
                sd = statistics.pstdev(past)
                z = (pts[i][1] - statistics.fmean(past)) / sd if sd else 0.0
                if z > 1.5:
                    events.setdefault(f"{title}: {'çok olumlu' if name == 'genel_ton' else 'patlama'}", []).append(pts[i][0])
                elif z < -1.5 and name == "genel_ton":
                    events.setdefault(f"{title}: çok olumsuz", []).append(pts[i][0])
        for d, v in self.fear.items():
            if v < 20 or v > 80:
                events.setdefault("Aşırı korku (<20)" if v < 20 else "Aşırı coşku (>80)", []).append(d)
        out = [r for name, days in events.items() if (r := _effect(name, days, closes, 7))]
        base = [(closes[k + 7] / closes[k] - 1) * 100 for k in list(closes)[::7] if k + 7 in closes and closes[k] > 0]
        out.sort(key=lambda r: -abs(r["t"]))
        if base and out:
            out.append({"durum": "Bütün haftalar", "gun": len(base), "ort_7gun": round(statistics.fmean(base), 2),
                        "artan": round(sum(x > 0 for x in base) / len(base) * 100, 1), "t": 0.0})
        return out

    def words(self, btc: list, least: int = 25) -> dict:
        """Başlıklardaki kelimelerden sonra BTC ne yaptı? Yalnızca yeterince sık geçen kelimeler."""
        closes = {c[0] // DAY: c[1] for c in btc}
        days: dict[str, dict[str, int]] = {}
        total: dict[str, int] = {}
        for d, title, _ in self.titles():
            total[d] = total.get(d, 0) + 1
            for w in set(re.findall(r"[a-zçğıöşü]{3,}", title.lower())) - STOP:
                bag = days.setdefault(w, {})
                bag[d] = bag.get(d, 0) + 1
        out = []
        for w, bag in days.items():
            if len(bag) >= least:
                r = _effect(w, [d for d in bag if bag[d] >= 2 or total[d] < 20], closes, 7, least)
                if r:
                    out.append(r)
        out.sort(key=lambda r: r["ort_7gun"])
        # çok kelime arasında birkaçı şansla öne çıkar: sınır kelime sayısıyla yükselir
        bar = statistics.NormalDist().inv_cdf(1 - 0.05 / 2 / max(len(out), 1))
        sure = [r for r in out if abs(r["t"]) >= bar]
        strong = sorted(out, key=lambda r: -abs(r["t"]))[:12]
        return {"baslik": sum(total.values()), "gun": len(total), "kelime": len(out), "kesin": len(sure), "sinir": round(bar, 1),
                "liste": sorted(strong, key=lambda r: -r["ort_7gun"])}

    # --- güncel haberler ---------------------------------------------------------------
    def collect(self, symbols: list[str]) -> list[dict]:
        """Haberleri toplar, yenilerini aylık arşive ekler. Dönen: son 3 günün haberleri."""
        items, errors = newsmod.collect_all({"rss": RSS}, symbols, None if self.session is requests else self.session)
        now = int(time.time())
        path = self.path(f"arsiv-{time.strftime('%Y-%m', time.gmtime(now))}.csv")
        seen = {r["id"] for p in self._archives()[-2:] for r in _rows(p)}
        fresh = [i for i in {i["id"]: i for i in items}.values() if i["id"] not in seen]
        if fresh:
            buf = io.StringIO()
            w = csv.writer(buf)
            new_file = not os.path.exists(path)
            if new_file:
                w.writerow(["id", "yayin", "gorulme", "kaynak", "puan", "coinler", "baslik", "url"])
            for i in fresh:
                w.writerow([i["id"], i["published"], now, i["source"], round(i["score"], 3), " ".join(i["assets"]),
                            i["title"], i["url"]])
            os.makedirs(self.dir, exist_ok=True)
            with open(path, "a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as f:
                f.write(buf.getvalue())
            self._titles = None
        self.errors = errors
        return self.recent(now)

    def _archives(self) -> list[str]:
        try:
            return [self.path(n) for n in sorted(os.listdir(self.dir)) if n.startswith("arsiv-")]
        except OSError:
            return []

    def recent(self, now: int, days: int = 3) -> list[dict]:
        out = []
        for p in self._archives()[-2:]:
            for r in _rows(p):
                if now - int(r["yayin"]) <= days * 86400:
                    out.append({"source": r["kaynak"], "title": r["baslik"], "url": r["url"],
                                "published": int(r["yayin"]), "seen": int(r["gorulme"]), "score": float(r["puan"]),
                                "assets": r["coinler"].split(" ")})
        return sorted(out, key=lambda x: -x["published"])

    def score_at(self, symbol: str, ts: int, items: list[dict]) -> float:
        """ts anında bilinen haberlerle coin puanı (sonradan görülen haber kullanılmaz)."""
        t = ts / 1000
        known = [i for i in items if i["seen"] <= t + 60 and i["published"] <= t + 60 and t - i["published"] < 3 * 86400]
        return newsmod.asset_sentiment(known, symbol, "crypto", now=t)

    def archive_since(self, ts: int) -> list[dict]:
        out = []
        for p in self._archives():
            out += [{"published": int(r["yayin"]), "seen": int(r["gorulme"]), "score": float(r["puan"]),
                     "assets": r["coinler"].split(" ")} for r in _rows(p) if int(r["yayin"]) >= ts / 1000 - 3 * 86400]
        return sorted(out, key=lambda x: x["published"])

    def summary(self) -> dict:
        n = sum(sum(1 for _ in _rows(p)) for p in self._archives())
        days = sorted(self.history)
        return {"gecmis_gun": len(days), "ilk": days[0] if days else "", "son": days[-1] if days else "",
                "korku_gun": len(self.fear), "fonlama_gun": len(self.funding), "arsiv": n, "gecmis_baslik": len(self.titles()),
                "gecmis_hafta": len(self.state.get("haftalar", [])),
                "gecmis_hedef": max(1, int((time.time() - 2 * 86400 - FIRST_WEEK) // WEEK)),
                "hata": self.state.get("hata", ""),
                "tekrar": int(self.state.get("sonraki", 0))}


def _rows(path: str):
    with open(path, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def _effect(name: str, days: list[str], closes: dict[int, float], ahead: int, least: int = 10) -> dict | None:
    """Olay günlerinden `ahead` gün sonrası ile bütün günlerin ortalaması arasındaki fark."""
    after, last = [], -10**9
    for d in sorted(days):
        k = _usable(d) // DAY
        if k - last >= ahead and k in closes and k + ahead in closes:
            after.append((closes[k + ahead] / closes[k] - 1) * 100)
            last = k
    if len(after) < least:
        return None
    every = [(closes[k + ahead] / closes[k] - 1) * 100 for k in list(closes)[::ahead] if k + ahead in closes]
    sd = statistics.pstdev(after) / len(after) ** 0.5
    return {"durum": name, "gun": len(after), "ort_7gun": round(statistics.fmean(after), 2),
            "artan": round(sum(x > 0 for x in after) / len(after) * 100, 1),
            "t": round((statistics.fmean(after) - statistics.fmean(every)) / sd, 1) if sd else 0.0}


def _usable(day: str) -> int:
    """D gününün değeri D+1 gününün sonunda kullanılabilir."""
    import calendar
    return calendar.timegm(time.strptime(day, "%Y-%m-%d")) * 1000 + 2 * DAY - 1


def news_gate(items: list[dict], news: NewsData, min_score: float = -0.3):
    """Haberli ikiz bot: coin puanı çok olumsuzsa alış yapmaz."""
    pub = [i["published"] for i in items]

    def ok(sym: str, ts: int) -> bool:
        a, b = bisect.bisect_left(pub, ts / 1000 - 3 * 86400), bisect.bisect_right(pub, ts / 1000 + 60)
        return news.score_at(sym, ts, items[a:b]) >= min_score
    return ok
