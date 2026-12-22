"""Öğrenme modunun veri seti: 117 TRY paritesi (listeden kalkanlar dahil), haber geçmişi ve kalite raporu.

  <klasör>/veri_seti_1.4/
    saatlik/<COIN>-1h.csv.gz      ham saatlik mumlar, coin başına tek sıkıştırılmış dosya
    turetilmis/<COIN>-4h.csv.gz, -1d.csv.gz   saatlikten üretilen mumlar
    canli/<COIN>-4h.csv, -1d.csv  canlı ligin o an gördüğü kapanmış mumlar (sonradan değişmez)
    haber/                        geçmiş haber tonu (GDELT), korku endeksi, günlük haber arşivi
    durum.json                    hangi ayların indiği
    kalite.csv                    eksik saat, tekrar, ani sıçrama ve bozuk mum sayıları

Hız: aylık arşivler 16 koldan paralel iner, son haftalar arşiv yerine tek API isteğiyle tamamlanır; sonraki
açılışlarda yalnızca eksik aylar iner. Kaynak: data.binance.vision (kişisel kullanım şartlarıyla).
"""

from __future__ import annotations

import concurrent.futures as cf
import csv
import gzip
import hashlib
import io
import json
import logging
import os
import tempfile
import threading
import time
import zipfile
from typing import Callable, Iterable

import requests

from ..app.dataset import BASE, months_back, pair_name, parse_rows
from ..engine import CASH_SYMBOL
from ..models import Candle

log = logging.getLogger("moneyprint.lab")

H = 3_600_000
DAY = 24 * H
FIRST_MONTH = "2020-10"
THREADS = 16
SPLIT_GAP = 3 * DAY  # bundan uzun boşluk: aynı kodla yeni coin sayılır (ör. LUNA)
SPANS = {"4h": 4 * H, "1d": DAY}


def load_universe() -> dict:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "evren.json"), encoding="utf-8") as f:
        return json.load(f)


def screen_path(folder: str) -> str:
    """Arayüzün okuduğu canlı durum. Birkaç saniyede bir değiştiği için OneDrive klasöründe değil, yerelde durur."""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    tag = hashlib.sha1(os.path.normcase(os.path.abspath(folder)).encode()).hexdigest()[:10]
    return os.path.join(base, "MoneyPrint", f"ogrenme-{tag}", "ekran.json")


def write_atomic(path: str, data: str | bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    try:
        if os.path.getsize(path) == len(raw):
            with open(path, "rb") as f:
                if f.read() == raw:
                    return  # değişmeyen dosya yeniden yazılmaz (OneDrive boşuna yüklemesin)
    except OSError:
        pass
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # OneDrive ya da arayüz dosyayı o an okuyor olabilir
            if attempt == 4:
                os.remove(tmp)
                raise
            time.sleep(0.1 * (attempt + 1))


def write_json(path: str, data) -> None:
    write_atomic(path, json.dumps(data, ensure_ascii=False))


def read_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def dump_csv(candles: Iterable[Candle]) -> str:
    return "".join(f"{c.open_time},{c.open!r},{c.high!r},{c.low!r},{c.close!r},{c.volume!r},{c.close_time}\n"
                   for c in candles)


def load_csv(path: str) -> list[Candle]:
    if not os.path.exists(path):
        return []
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", newline="") as f:
        return [Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), int(r[6]))
                for r in csv.reader(f) if len(r) >= 7]


def aggregate(candles: list[Candle], span: int) -> list[Candle]:
    """Saatlikten daha uzun mum. Henüz dolmamış son mum yazılmaz."""
    out, bucket, cur = [], [], None

    def flush():
        out.append(Candle(cur * span, bucket[0].open, max(x.high for x in bucket), min(x.low for x in bucket),
                          bucket[-1].close, sum(x.volume for x in bucket), (cur + 1) * span - 1))
    for c in candles:
        k = c.open_time // span
        if k != cur:
            if bucket:
                flush()
            bucket, cur = [], k
        bucket.append(c)
    if bucket and bucket[-1].open_time + H >= (cur + 1) * span:
        flush()
    return out


def quality(candles: list[Candle], raw_count: int) -> dict:
    missing = spikes = broken = 0
    longest = 0
    for a, b in zip(candles, candles[1:]):
        gap = (b.open_time - a.open_time) // H - 1
        if gap > 0:
            missing += gap
            longest = max(longest, gap)
        if a.close > 0 and not 0.6 < b.close / a.close < 1.67:
            spikes += 1
    for c in candles:
        if not (0 < c.low <= min(c.open, c.close) and max(c.open, c.close) <= c.high):
            broken += 1
    n = len(candles)
    total = n + missing
    return {"mum": n, "eksik_saat": missing, "en_uzun_bosluk_saat": longest, "tekrar": raw_count - n,
            "ani_sicrama": spikes, "bozuk": broken, "tamlik": round(n / total * 100, 2) if total else 0.0,
            "ilk": _day(candles[0].open_time) if n else "", "son": _day(candles[-1].open_time) if n else ""}


def _day(ms: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))


def split_segments(sym: str, candles: list[Candle]) -> dict[str, list[Candle]]:
    out, seg, n = {}, [], 1
    for c in candles:
        if seg and c.open_time - seg[-1].close_time > SPLIT_GAP:
            out[sym if n == 1 else f"{sym}~{n}"] = seg
            seg, n = [], n + 1
        seg.append(c)
    if seg:
        out[sym if n == 1 else f"{sym}~{n}"] = seg
    return out


class Dataset:
    def __init__(self, folder: str, session=None):
        self.dir = os.path.join(folder, "veri_seti_1.4")
        self.universe = load_universe()
        self.symbols = [CASH_SYMBOL] + sorted(self.universe["aylar"])
        self._session = session
        self._local = threading.local()
        self.state = read_json(self.path("durum.json"), {"aylar": {}, "yok": {}, "son": 0})

    def path(self, *p: str) -> str:
        return os.path.join(self.dir, *p)

    def _sess(self):
        if self._session:
            return self._session
        if not hasattr(self._local, "s"):
            self._local.s = requests.Session()
        return self._local.s

    # --- arşiv -----------------------------------------------------------------------
    def wanted_months(self, sym: str, now: float | None = None) -> list[str]:
        first, last = self.universe["aylar"].get(sym, [FIRST_MONTH, ""])
        done = set(self.state["aylar"].get(sym, [])) | set(self.state["yok"].get(sym, []))
        return [m for m in months_back(120, now) if max(first, FIRST_MONTH) <= m and (not last or m <= last)
                and m not in done]

    def _month(self, sym: str, mon: str) -> list[Candle] | None:
        """Bir ayın mumları; arşivde yoksa None. Geçici hatada üç kez dener, sonra hata verir."""
        pair = pair_name(sym)
        url = f"{BASE}/monthly/klines/{pair}/1h/{pair}-1h-{mon}.zip"
        for attempt in range(3):
            try:
                r = self._sess().get(url, timeout=30)
                if r.status_code == 404:
                    return None
                if r.status_code == 200:
                    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                        return parse_rows(z.read(z.namelist()[0]).decode("utf-8"))
                raise OSError(f"HTTP {r.status_code}")
            except (OSError, zipfile.BadZipFile, requests.RequestException):
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
        return None

    def sync(self, progress: Callable[[int, int, str], None] | None = None, client=None,
             stop: Callable[[], bool] = lambda: False, symbols: list[str] | None = None) -> dict:
        """Eksik ayları paralel indirir, coin dosyalarını yeniler. Dönen: indirilen ay, hata, süre."""
        t0 = time.time()
        syms = symbols or self.symbols
        jobs = {s: self.wanted_months(s) for s in syms}
        total = sum(map(len, jobs.values()))
        latest = months_back(1)[0]
        done = errors = 0
        with cf.ThreadPoolExecutor(THREADS) as ex:
            futures = {s: {m: ex.submit(self._month, s, m) for m in ms} for s, ms in jobs.items()}
            for s in syms:
                fresh, got, absent = [], [], []
                for m, f in futures[s].items():
                    if stop():
                        for d in futures.values():
                            for g in d.values():
                                g.cancel()
                        return {"indirilen": done, "hata": errors, "sure": time.time() - t0, "durdu": True}
                    try:
                        rows = f.result()
                        if rows is None:
                            if m != latest:  # son ayın arşivi henüz yayınlanmamış olabilir
                                absent.append(m)
                        else:
                            fresh += rows
                            got.append(m)
                    except Exception as exc:  # noqa: BLE001 - bir ay eksik kalsa da devam, sonraki açılışta yeniden dener
                        errors += 1
                        log.warning("Veri indirilemedi %s %s: %s", s, m, exc)
                    done += 1
                    if progress:
                        progress(done, total, s.replace("_TRY", ""))
                futures[s] = {}  # bellek
                live = [] if self.universe["aylar"].get(s, ["", ""])[1] else self._recent(client, s)
                if fresh or live or absent:
                    self._store(s, live + fresh, got, absent)
        if not errors:  # hata varsa yarım saat sonra eksikler yeniden denenir
            self.state["son"] = int(time.time())
        write_json(self.path("durum.json"), self.state)
        self._write_quality()
        return {"indirilen": done, "hata": errors, "sure": time.time() - t0}

    def _recent(self, client, sym: str) -> list[Candle]:
        """Arşivde henüz olmayan son haftalar: günlük dosyalar yerine tek istekte 1000 saat."""
        if client is None:
            return []
        try:
            now = int(time.time() * 1000)
            return [c for c in client.klines(sym, "1h", limit=1000) if c.close_time < now]
        except Exception as exc:  # noqa: BLE001
            log.info("%s güncel saatlik veri alınamadı: %s", sym, exc)
            return []

    def _store(self, sym: str, fresh: list[Candle], got: list[str], absent: list[str]) -> None:
        path = self.path("saatlik", f"{sym}-1h.csv.gz")
        old = load_csv(path) if fresh else []
        if fresh:
            merged = {c.open_time: c for c in old}
            merged.update((c.open_time, c) for c in fresh)
            candles = [merged[k] for k in sorted(merged)]
            write_atomic(path, gzip.compress(dump_csv(candles).encode(), 5, mtime=0))
            for iv, span in SPANS.items():
                write_atomic(self.path("turetilmis", f"{sym}-{iv}.csv.gz"), gzip.compress(dump_csv(aggregate(candles, span)).encode(), 5, mtime=0))
            # yeniden indirilen saatler (canlı + arşiv) tekrar sayılmaz: yalnızca yeni gelenin kendi içindeki tekrarı
            dup = len(fresh) - len({c.open_time for c in fresh}) if not old else 0
            self.state.setdefault("kalite", {})[sym] = quality(candles, len(candles) + dup)
        self.state["aylar"][sym] = sorted(set(self.state["aylar"].get(sym, [])) | set(got))
        if absent:
            self.state["yok"][sym] = sorted(set(self.state["yok"].get(sym, [])) | set(absent))
        write_json(self.path("durum.json"), self.state)

    def _write_quality(self) -> None:
        q = self.state.get("kalite", {})
        if not q:
            return
        buf = io.StringIO()
        w = csv.DictWriter(buf, ["coin", *next(iter(q.values()))])
        w.writeheader()
        for s in sorted(q):
            w.writerow({"coin": s, **q[s]})
        write_atomic(self.path("kalite.csv"), "\ufeff" + buf.getvalue())

    def summary(self) -> dict:
        q = self.state.get("kalite", {})
        n = sum(v["mum"] for v in q.values())
        miss = sum(v["eksik_saat"] for v in q.values())
        return {"coin": len(q), "mum": n, "eksik_saat": miss, "tamlik": round(n / (n + miss) * 100, 2) if n else 0.0,
                "ani_sicrama": sum(v["ani_sicrama"] for v in q.values()), "bozuk": sum(v["bozuk"] for v in q.values()),
                "ilk": min((v["ilk"] for v in q.values() if v["ilk"]), default=""),
                "son": max((v["son"] for v in q.values()), default=""), "guncelleme": self.state.get("son", 0),
                "listeden_kalkan": sum(1 for v in self.universe["aylar"].values() if v[1])}

    # --- canlı mumlar ------------------------------------------------------------------
    def record_live(self, sym: str, interval: str, candles: list[Candle]) -> int:
        """Botun canlı gördüğü kapanmış mumları kaydeder; ilk görülen değer bir daha değişmez."""
        path = self.path("canli", f"{sym}-{interval}.csv")
        old = load_csv(path)
        seen = {c.open_time for c in old}
        new = [c for c in candles if c.open_time not in seen]
        if new:
            write_atomic(path, dump_csv(sorted(old + new, key=lambda c: c.open_time)))
        return len(new)

    # --- yükleme -------------------------------------------------------------------------
    def load(self) -> dict[str, dict[str, list[Candle]]]:
        out: dict[str, dict[str, list[Candle]]] = {}
        for iv in SPANS:
            out[iv] = {}
            for s in self.symbols:
                rows = {c.open_time: c for c in load_csv(self.path("turetilmis", f"{s}-{iv}.csv.gz"))}
                rows.update((c.open_time, c) for c in load_csv(self.path("canli", f"{s}-{iv}.csv")))
                out[iv].update(split_segments(s, [rows[k] for k in sorted(rows)]))
        return out

    def ready(self) -> bool:
        return all(os.path.exists(self.path("turetilmis", f"{s}-1d.csv.gz")) for s in (CASH_SYMBOL, "BTC_TRY", "ETH_TRY"))

    def full_universe(self, candles: dict) -> dict[str, list[str]]:
        """Pakette gelen üç aylık listeler; yeni çeyrek başlayınca uygulama aynı kuralla kendisi ekler."""
        from .bot import base_symbol, quarter
        uni = {k: v for k, v in self.universe["ceyrekler"].items() if v}
        now = int(time.time() * 1000)
        q = quarter(now)
        if q not in uni:
            y, n = int(q[:4]), int(q[-1])
            start = _utc(y, 3 * n - 2)
            vol = {}
            for s, cs in candles["1d"].items():
                if s == CASH_SYMBOL:
                    continue
                w = [c.volume * c.close for c in cs[-160:] if start - 60 * DAY <= c.close_time < start]
                if len(w) >= 45:
                    vol[base_symbol(s)] = sorted(w)[len(w) // 2]
            if len(vol) >= 10:
                uni[q] = sorted(vol, key=vol.get, reverse=True)[:16]
        return uni


def _utc(y: int, m: int) -> int:
    import calendar
    return calendar.timegm((y, m, 1, 0, 0, 0)) * 1000
