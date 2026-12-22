"""Haber verisi: geçmiş haber tonu, korku endeksi ve bugünden itibaren biriken haber arşivi.

Geçmiş (günlük):
  haber/ton_gecmisi.csv    GDELT'in dünya basınından ölçtüğü ton (olumlu/olumsuz) ve haber yoğunluğu, 2017'den bugüne.
                           2026 sonuna kadarı uygulamayla gelir (haber_gecmisi.csv), yalnızca yeni günler iner.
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
SERIES = [("genel_ton", "genel", "timelinetone"), ("genel_yogunluk", "genel", "timelinevol"),
          ("olumsuz_yogunluk", "olumsuz", "timelinevol")]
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

        GDELT bütün dönemi tek yanıtta günlük olarak veriyor, bu yüzden toplam üç istek yeter. Kaynak sınır koyarsa
        (429) ara her seferinde ikiye katlanır (1 dakikadan en çok 1 saate) ve kalınan yerden sürer.
        """
        now = now or time.time()
        if now < self.state.get("sonraki", 0) or now - self.state["son"] < DAY / 1000:
            return False
        if now - self.state.get("korku_ts", 0) > DAY / 1000:
            try:
                self._sync_fear()
                self.state["korku_ts"] = now
            except Exception as exc:  # noqa: BLE001 - tonu engellemesin, sonraki turda yeniden denenir
                log.warning("Korku endeksi geçmişi alınamadı: %s", exc)
        done = self.state.setdefault("alinan", {})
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
        """Olay incelemesi: çok olumsuz / çok olumlu haber günlerinden sonraki 7 günde BTC (dolar bazında verilir)."""
        closes = {c[0] // DAY: c[1] for c in btc}
        out = []
        tone = [(d, v["genel_ton"]) for d, v in sorted(self.history.items()) if "genel_ton" in v]
        groups: dict[str, list[float]] = {"çok olumsuz haber": [], "normal": [], "çok olumlu haber": []}
        for i in range(60, len(tone)):
            past = [x for _, x in tone[i - 60: i]]
            sd = statistics.pstdev(past)
            if not sd:
                continue
            z = (tone[i][1] - statistics.fmean(past)) / sd
            self._after(groups["çok olumsuz haber" if z < -1.5 else "çok olumlu haber" if z > 1.5 else "normal"],
                        closes, tone[i][0])
        fears: dict[str, list[float]] = {"aşırı korku (<20)": [], "aşırı coşku (>80)": []}
        for d, v in self.fear.items():
            if v < 20 or v > 80:
                self._after(fears["aşırı korku (<20)" if v < 20 else "aşırı coşku (>80)"], closes, d)
        for name, xs in {**groups, **fears}.items():
            if len(xs) >= 10:
                out.append({"durum": name, "gun": len(xs), "ort_7gun": round(statistics.fmean(xs), 2),
                            "artan": round(sum(x > 0 for x in xs) / len(xs) * 100, 1)})
        return out

    @staticmethod
    def _after(bag: list[float], closes: dict[int, float], day: str) -> None:
        k = _usable(day) // DAY
        if k in closes and k + 7 in closes:
            bag.append((closes[k + 7] / closes[k] - 1) * 100)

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
                "korku_gun": len(self.fear), "fonlama_gun": len(self.funding), "arsiv": n, "hata": self.state.get("hata", ""),
                "tekrar": int(self.state.get("sonraki", 0))}


def _rows(path: str):
    with open(path, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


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
