"""Kendi büyüyen veri seti: günlük dış kaynaklar.

Her kaynak bir satırlık tanımdır (KAYNAKLAR). Uygulama sıradaki kaynağı kendisi indirir, sonra her gün yalnızca eksik
günleri ekler; kaynak kapalıysa aralığı uzatarak yeniden dener ve öğrenme onsuz sürer. Yeni bir satır eklemek yeterlidir:
seri kendiliğinden iki bilgiye (düzey ve haftalık değişim) dönüşür, kural kuran ve öğrenen yöntemler onu dener.

Aynı günlük dosyadan okunan seriler (tur "ek") ayrıca indirilmez: dosyayı indiren kaynak (es) onları da doldurur.
Sonradan eklenen bir sütun için eski günler bir kez yeniden taranır; eldeki günler silinmez.

  veri_seti_1.4/kaynak/<ad>.csv   gun,deger
  veri_seti_1.4/kaynak/durum.json son başarılı güncelleme, hata ve yeniden deneme zamanı
"""

from __future__ import annotations

import calendar
import concurrent.futures as cf
import csv
import io
import logging
import os
import time
import zipfile
from dataclasses import dataclass

import requests

from ..app.dataset import months_back
from .veri import read_json, write_atomic, write_json

log = logging.getLogger("moneyprint.lab")
DAY_S = 86400
VISION = "https://data.binance.vision/data"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
CHUNK = 240  # günlük dosyalı kaynakta bir seferde en çok bu kadar dosya: durdurma isteği beklemesin
STALE_DAYS = {"aylik": 45}  # son günü bundan eskiyse kaynak bitmiş sayılır; aylık arşiv doğal olarak bir ay geriden gelir


def day_str(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


def _day_ts(day: str) -> int:
    return calendar.timegm(time.strptime(day, "%Y-%m-%d"))


@dataclass(frozen=True)
class Kaynak:
    ad: str
    baslik: str
    tur: str  # yahoo | aylik | gunluk | ek
    adres: str
    alan: str = ""
    ilk: str = "2017-08"
    es: str = ""  # tur "ek": dosyasını paylaştığı kaynağın adı


KAYNAKLAR = [
    Kaynak("sp500", "ABD borsası (S&P 500)", "yahoo", "^GSPC"),
    Kaynak("nasdaq", "ABD teknoloji borsası (Nasdaq)", "yahoo", "^IXIC"),
    Kaynak("dolar", "Dolar endeksi (DXY)", "yahoo", "DX-Y.NYB"),
    Kaynak("vix", "Korku göstergesi (VIX)", "yahoo", "^VIX"),
    Kaynak("faiz", "ABD 10 yıllık faizi", "yahoo", "^TNX"),
    Kaynak("altin", "Altın", "yahoo", "GC=F"),
    Kaynak("alici", "BTC'de alıcı payı", "aylik", "spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-{}.zip", "alici"),
    Kaynak("islem", "BTC işlem sayısı", "aylik", "spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-{}.zip", "islem"),
    Kaynak("eth_fon", "ETH fonlama oranı", "aylik", "futures/um/monthly/fundingRate/ETHUSDT/ETHUSDT-fundingRate-{}.zip",
           "fon", "2020-01"),
    Kaynak("acik_poz", "BTC vadeli açık pozisyon", "gunluk", "futures/um/daily/metrics/BTCUSDT/BTCUSDT-metrics-{}.zip",
           "sum_open_interest", "2021-12"),
    Kaynak("uzun_kisa", "BTC vadeli uzun/kısa hesap oranı", "ek", "", "count_long_short_ratio", es="acik_poz"),
    Kaynak("alici_satici", "BTC vadeli alıcı/satıcı hacim oranı", "ek", "", "sum_taker_long_short_vol_ratio", es="acik_poz"),
]
TITLES = {k.ad: k.baslik for k in KAYNAKLAR}


def _zip_rows(raw: bytes) -> list[list[str]]:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return list(csv.reader(io.StringIO(z.read(z.namelist()[0]).decode())))


def parse_rows(k: Kaynak, rows: list[list[str]]) -> dict[str, float]:
    out: dict[str, list[float]] = {}
    if k.alan in ("alici", "islem"):
        for r in rows:
            if r and r[0][:1].isdigit():
                ts = int(r[0]) / (1e6 if len(r[0]) > 14 else 1e3)
                vol = float(r[5])
                if k.alan == "islem" or vol > 0:
                    out[day_str(ts)] = [float(r[8]) if k.alan == "islem" else float(r[9]) / vol]
    elif k.alan == "fon":
        for r in rows[1:]:
            out.setdefault(day_str(int(r[0]) / 1000), []).append(float(r[2]) * 100)
    elif k.tur == "ek":  # oran sütunları: günün ortalaması; boş ya da sıfır ölçüm sayılmaz
        if k.alan in rows[0]:
            i = rows[0].index(k.alan)
            for r in rows[1:]:
                v = float(r[i] or 0)
                if 0 < v < float("inf"):
                    out.setdefault(r[0][:10], []).append(v)
    else:
        i = rows[0].index(k.alan)
        for r in rows[1:]:
            if r[i]:
                out[r[0][:10]] = [float(r[i])]  # günün son değeri
    return {d: sum(v) / len(v) for d, v in out.items()}


class Kaynaklar:
    def __init__(self, folder: str, session=None, sources: list[Kaynak] | None = None):
        self.dir = os.path.join(folder, "veri_seti_1.4", "kaynak")
        self.session = session or requests
        self.sources = KAYNAKLAR if sources is None else sources
        self.state = read_json(os.path.join(self.dir, "durum.json"), {})
        self.data = {k.ad: self._read(k.ad) for k in self.sources}

    def _path(self, ad: str) -> str:
        return os.path.join(self.dir, f"{ad}.csv")

    def _read(self, ad: str) -> dict[str, float]:
        try:
            with open(self._path(ad), encoding="utf-8-sig", newline="") as f:
                return {r["gun"]: float(r["deger"]) for r in csv.DictReader(f)}
        except (OSError, ValueError, KeyError):
            return {}

    def sync_next(self, now: float | None = None) -> str:
        """Sırası gelen TEK kaynağı günceller. Dönen: yeni gün gelen kaynağın adı, yoksa boş."""
        now = now or time.time()
        for k in self.sources:
            if k.tur == "ek":
                continue  # dosyasını indiren kaynakla birlikte dolar
            s = self.state.setdefault(k.ad, {"son": 0, "hata": "", "deneme": 0, "sonraki": 0})
            group = self._group(k)
            columns = [c.ad for c in group[1:]]
            if columns and s.get("ekler") != columns:  # yeni sütun: eski günler bir kez yeniden taranır
                s.pop("bakilan", None)
                s.update(ekler=columns, son=0)
            if now < s["sonraki"] or now - s["son"] < DAY_S:
                continue
            fresh: dict[str, dict[str, float]] = {}
            try:
                got, finished = getattr(self, f"_{k.tur}")(k, now)
                fresh = got if k.tur == "gunluk" else {k.ad: got}
                s.update(hata="", deneme=0, sonraki=0, son=int(now) if finished else s["son"])
            except Exception as exc:  # noqa: BLE001 - kaynak kapalıysa öğrenme onsuz sürer
                log.warning("Kaynak alınamadı (%s): %s", k.ad, exc)
                s.update(hata="ulaşılamadı", deneme=s["deneme"] + 1, sonraki=int(now + min(6 * 3600, 120 * 2 ** min(s["deneme"], 8))))
            changed = False
            for ad, rows in fresh.items():
                if any(self.data[ad].get(d) != v for d, v in rows.items()):
                    changed = True
                    self.data[ad].update(rows)
                    write_atomic(self._path(ad), "\ufeffgun,deger\n" + "".join(
                        f"{d},{self.data[ad][d]:.8g}\n" for d in sorted(self.data[ad])))
            write_json(os.path.join(self.dir, "durum.json"), self.state)
            return k.ad if changed else ""
        return ""

    def _group(self, k: Kaynak) -> list[Kaynak]:
        return [k, *(c for c in self.sources if c.es == k.ad)]

    # --- kaynak türleri: ({gün: değer}, bitti mi) -------------------------------------------
    def _yahoo(self, k: Kaynak, now: float) -> tuple[dict[str, float], bool]:
        have = self.data[k.ad]
        start = _day_ts(max(have)) - 5 * DAY_S if have else _day_ts("2017-01-01")
        r = self.session.get(YAHOO.format(requests.utils.quote(k.adres)), timeout=30, headers={"User-Agent": "Mozilla/5.0"},
                             params={"period1": int(start), "period2": int(now), "interval": "1d"})
        r.raise_for_status()
        d = r.json()["chart"]["result"][0]
        today = day_str(now)
        rows = {day_str(t): float(c) for t, c in zip(d["timestamp"], d["indicators"]["quote"][0]["close"]) if c}
        return {x: v for x, v in rows.items() if x < today}, True  # bugünün kapanışı henüz kesin değil

    def _files(self, k: Kaynak, keys: list[str]) -> dict[str, dict[str, float]]:
        """Her dosya bir kez iner; k ve dosyayı paylaşan seriler aynı satırlardan okunur."""
        group = self._group(k)

        def get(key: str) -> dict[str, dict[str, float]]:
            for attempt in range(3):
                try:
                    r = self.session.get(f"{VISION}/{k.adres.format(key)}", timeout=30)
                    if r.status_code == 404:
                        return {}
                    r.raise_for_status()
                    rows = _zip_rows(r.content)
                    return {c.ad: parse_rows(c, rows) for c in group}
                except (OSError, zipfile.BadZipFile):
                    if attempt == 2:
                        raise
                    time.sleep(1 + attempt)
            return {}
        out: dict[str, dict[str, float]] = {c.ad: {} for c in group}
        with cf.ThreadPoolExecutor(12) as ex:
            for got in ex.map(get, keys):
                for ad, rows in got.items():
                    out[ad].update(rows)
        return out

    def _aylik(self, k: Kaynak, now: float) -> tuple[dict[str, float], bool]:
        have = {d[:7] for d in self.data[k.ad]}
        return self._files(k, [m for m in months_back(200, now) if m >= k.ilk and m not in have])[k.ad], True

    def _gunluk(self, k: Kaynak, now: float) -> tuple[dict[str, dict[str, float]], bool]:
        s = self.state[k.ad]
        t = _day_ts(s["bakilan"]) + DAY_S if s.get("bakilan") else _day_ts(k.ilk + "-01")
        days = []
        while t < now - DAY_S and len(days) < CHUNK:
            days.append(day_str(t))
            t += DAY_S
        if not days:
            return {}, True
        got = self._files(k, days)
        rows = got[k.ad]
        # arşiv birkaç gün geç yayınlanabilir: son haftanın boş günleri sonra yeniden sorulur
        sure = [d for d in days if d in rows or _day_ts(d) < now - 7 * DAY_S]
        if sure:
            s["bakilan"] = max(sure)
        return got, t >= now - DAY_S

    def summary(self, now: float | None = None) -> list[dict]:
        now = now or time.time()
        out = []
        for k in self.sources:
            d, s = self.data[k.ad], self.state.get(k.es or k.ad, {})
            last = max(d, default="")
            # bitti: yakın zamanda sorunsuz sorulduğu halde yeni gün gelmiyor
            done = bool(last) and now - s.get("son", 0) < 2 * DAY_S and not s.get("hata") \
                and now - _day_ts(last) > STALE_DAYS.get(k.tur, 10) * DAY_S
            out.append({"ad": k.ad, "baslik": k.baslik + (" (bitti)" if done else ""), "gun": len(d), "ilk": min(d, default=""),
                        "son": last, "bitti": done, "hata": s.get("hata", ""), "tekrar": s.get("sonraki", 0)})
        return out
