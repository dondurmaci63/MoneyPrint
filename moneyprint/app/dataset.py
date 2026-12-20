"""Geçmiş veri seti: Binance'in resmi arşivinden (data.binance.vision) 5 yıllık saatlik mumlar.

Dosyalar veri klasörüne yazılır:
  <klasör>/veri_seti/<PARITE>/<PARITE>-1h-YYYY-MM.csv   (aylık, Binance biçiminde)
ve SQLite'a hem saatlik (1h) hem günlük (1d) olarak aktarılır. Uygulama strateji testini ve
optimizasyonu bu veriyle yapar; güncel mumlar ayrıca her saat Binance TR'den eklenir.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import time
import zipfile
from typing import Callable, Iterable

import requests

from ..models import Candle

log = logging.getLogger("moneyprint")

BASE = "https://data.binance.vision/data/spot"
H = 3_600_000


def pair_name(symbol: str) -> str:
    return symbol.replace("_", "").upper()


def months_back(n: int, now: float | None = None) -> list[str]:
    """Bu aydan önceki n tam ay (eskiden yeniye)."""
    t = time.gmtime(now or time.time())
    y, m = t.tm_year, t.tm_mon
    out = []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y}-{m:02d}")
    return list(reversed(out))


def parse_rows(text: str) -> list[Candle]:
    out = []
    for r in csv.reader(io.StringIO(text)):
        if not r or not r[0][:1].isdigit():
            continue
        ot, ct = int(r[0]), int(r[6])
        if ot > 10**14:  # 2025'ten itibaren arşiv mikro saniye kullanıyor
            ot //= 1000
            ct //= 1000
        out.append(Candle(ot, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), ct))
    return out


def aggregate_daily(candles: Iterable[Candle]) -> list[Candle]:
    day = 24 * H
    out, bucket = [], []
    for c in candles:
        if bucket and bucket[0].open_time // day != c.open_time // day:
            out.append(_merge(bucket, day))
            bucket = []
        bucket.append(c)
    if bucket and len(bucket) == 24:
        out.append(_merge(bucket, day))
    return out


def _merge(b: list[Candle], span: int) -> Candle:
    start = b[0].open_time // span * span
    return Candle(start, b[0].open, max(x.high for x in b), min(x.low for x in b), b[-1].close,
                  sum(x.volume for x in b), start + span - 1)


def download(folder: str, symbols: list[str], months: int = 60, session=None,
             progress: Callable[[int, int, str], None] | None = None) -> dict[str, list[Candle]]:
    """Eksik ayları indirir (var olanları atlar) ve tüm saatlik mumları döndürür."""
    sess = session or requests
    result: dict[str, list[Candle]] = {}
    mons = months_back(months)
    total, done = len(symbols) * len(mons), 0
    for sym in symbols:
        pair = pair_name(sym)
        d = os.path.join(folder, "veri_seti", pair)
        os.makedirs(d, exist_ok=True)
        candles: list[Candle] = []
        for mon in mons:
            path = os.path.join(d, f"{pair}-1h-{mon}.csv")
            if not os.path.exists(path):
                url = f"{BASE}/monthly/klines/{pair}/1h/{pair}-1h-{mon}.zip"
                try:
                    r = sess.get(url, timeout=60)
                    if r.status_code == 200:
                        z = zipfile.ZipFile(io.BytesIO(r.content))
                        text = z.read(z.namelist()[0]).decode("utf-8")
                        with open(path + ".tmp", "w", encoding="utf-8", newline="") as f:
                            f.write(text)
                        os.replace(path + ".tmp", path)
                    elif r.status_code != 404:
                        log.warning("Veri seti indirilemedi %s %s: HTTP %s", pair, mon, r.status_code)
                except Exception as exc:  # noqa: BLE001 - bir ay eksik kalsa da devam
                    log.warning("Veri seti indirilemedi %s %s: %s", pair, mon, exc)
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    candles += parse_rows(f.read())
            done += 1
            if progress:
                progress(done, total, f"{pair} {mon}")
        dedup = {c.open_time: c for c in candles}
        result[sym] = [dedup[k] for k in sorted(dedup)]
    return result
