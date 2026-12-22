"""Kural kuran ve öğrenen yöntemlerin gördüğü bilgiler (günlük mumlarda).

Her bilgi yalnızca o mumun kapanışına kadar bilinenlerle hesaplanır. Dış kaynakların D günü değeri en erken D+1 gününün
sonunda kullanılır. Değerler coinler arasında kıyaslanabilsin diye oynaklığa göre ölçeklenir ya da yüzdelik sıradır.
"""

from __future__ import annotations

import calendar
import time
import warnings

import numpy as np

DAY = 86_400_000
Z = [-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5]
P = [0.1, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9]
COIN = {  # ad: (etiket, denenebilecek sınırlar)
    "hiz3": ("3 günlük hız", Z), "hiz7": ("7 günlük hız", Z), "hiz14": ("14 günlük hız", Z), "hiz30": ("30 günlük hız", Z),
    "hiz90": ("90 günlük hız", Z),
    "ort20": ("20 gün ortalamasına uzaklık", Z), "ort50": ("50 gün ortalamasına uzaklık", Z),
    "ort200": ("200 gün ortalamasına uzaklık", Z),
    "rsi": ("RSI", [0.25, 0.35, 0.45, 0.55, 0.65, 0.75]), "oynaklik": ("Oynaklık sırası", P),
    "hacim": ("Hacim artışı", Z), "zirve": ("90 günlük zirveye yakınlık", [0.5, 0.65, 0.8, 0.9, 0.97]),
    "goreli": ("BTC'ye göre güç", Z),
}
NEWS = ("genel_", "olumsuz_", "konu_", "korku_", "baslik_")  # haberden gelen serilerin adları böyle başlar
MARKET = {
    "btc30": ("BTC 30 günlük hızı", Z), "btc200": ("BTC 200 gün ortalamasına uzaklık", Z),
    "btc_oynak": ("BTC oynaklık sırası", P), "genis": ("Yükselişteki coin payı", P),
}


def label(name: str, titles: dict[str, str]) -> str:
    if name in COIN or name in MARKET:
        return (COIN.get(name) or MARKET[name])[0]
    base, _, kind = name.rpartition("_")
    return f"{titles.get(base, base)} {'haftalık değişimi' if kind == 'fark' else 'yıllık sırası'}"


def grid(name: str) -> list[float]:
    if name in COIN or name in MARKET:
        return (COIN.get(name) or MARKET[name])[1]
    return Z if name.endswith("_fark") else P


def rolling_mean(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    m = rolling_mean(x, n)
    return np.sqrt(np.maximum(rolling_mean(x * x, n) - m * m, 0))


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out, k, prev = np.full(len(x), np.nan), 2 / (n + 1), None
    for i, v in enumerate(x.tolist()):
        prev = v if prev is None else v * k + prev * (1 - k)
        if i >= n - 1:
            out[i] = prev
    return out


def rolling_rank(x: np.ndarray, n: int, least: int) -> np.ndarray:
    """Son n değer içindeki yüzdelik sıra (kendisi dahil)."""
    out = np.full(len(x), np.nan)
    if len(x) < least:
        return out
    pad = np.concatenate([np.full(n - 1, np.nan), x])
    w = np.lib.stride_tricks.sliding_window_view(pad, n)
    seen = (~np.isnan(w)).sum(1)
    with np.errstate(invalid="ignore"):
        r = (w <= x[:, None]).sum(1) / np.maximum(seen, 1)
    ok = (seen >= least) & ~np.isnan(x)
    out[ok] = r[ok]
    return out


def lagged(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) > n:
        out[n:] = x[:-n]
    return out


def _ratio(a, b):
    with np.errstate(divide="ignore", invalid="ignore"):
        r = a / b
    return np.where(np.isfinite(r), r, np.nan)


def coin_features(close: np.ndarray, high: np.ndarray, volume: np.ndarray, btc_ret30: np.ndarray) -> np.ndarray:
    """(bilgi, gün) dizisi; sıra COIN ile aynı. Fiyatlar dolar bazındadır."""
    lc = np.log(np.maximum(close, 1e-12))
    ret = np.diff(lc, prepend=lc[:1])
    vol = rolling_std(ret, 30)
    rows = [_ratio(lc - lagged(lc, n), vol * n ** 0.5) for n in (3, 7, 14, 30, 90)]
    rows += [_ratio(lc - np.log(ema(close, n)), vol * (n / 3) ** 0.5) for n in (20, 50, 200)]
    up, down = ema(np.maximum(ret, 0), 27), ema(np.maximum(-ret, 0), 27)  # Wilder 14
    rows.append(_ratio(up, up + down))
    rows.append(rolling_rank(vol, 365, 60))
    lv = np.log(np.maximum(volume * close, 1.0))
    rows.append(_ratio(rolling_mean(lv, 5) - rolling_mean(lv, 30), rolling_std(lv, 30)))
    top = np.full(len(high), np.nan)
    if len(high) >= 30:
        pad = np.concatenate([np.full(89, -np.inf), high])
        top[29:] = np.lib.stride_tricks.sliding_window_view(pad, 90).max(1)[29:]
    rows.append(_ratio(close, top))
    rows.append(_ratio(lc - lagged(lc, 30) - btc_ret30, vol * 30 ** 0.5))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return np.clip(np.array(rows, dtype=np.float32), -6, 6)


def series_features(days: dict[str, float]) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Dış kaynak -> (kullanılabildiği anlar, {"fark": haftalık değişim, "sira": yıllık sıra})."""
    ks = sorted(days)
    x = np.array([days[k] for k in ks], dtype=float)
    ts = np.array([calendar.timegm(time.strptime(k, "%Y-%m-%d")) * 1000 + 2 * DAY - 1 for k in ks], dtype=np.int64)
    diff = x - lagged(x, 7)
    prev = np.where(np.isnan(diff), 0, diff)
    sd = rolling_std(prev, 90)
    sd[:97] = np.nan
    return ts, {"fark": np.clip(_ratio(diff, sd), -6, 6), "sira": rolling_rank(x, 365, 120)}


class Bilgi:
    """Bir piyasanın bütün bilgileri. Coin bilgileri ilk istendiğinde hesaplanıp saklanır."""

    def __init__(self, market, sources: dict[str, dict[str, float]] | None = None):
        self.m = market
        self._usd = market.usd
        self.outside: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for name, days in (sources or {}).items():
            if len(days) >= 200:
                ts, f = series_features(days)
                for kind, v in f.items():
                    self.outside[f"{name}_{kind}"] = (ts, v)
        self._coin: dict[str, np.ndarray] = {}
        btc = market.candles["1d"].get("BTC_TRY", [])
        self._bt = np.array([c.close_time for c in btc], dtype=np.int64)
        close = np.array([c.close / market.usd(c.close_time) for c in btc])
        self._b30 = np.zeros(0)
        self.inside: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        if len(btc) > 40:
            lc = np.log(close)
            self._b30 = lc - lagged(lc, 30)
            f = coin_features(close, close, np.ones(len(close)), self._b30)
            names = list(COIN)
            self.inside = {"btc30": (self._bt, f[names.index("hiz30")]), "btc200": (self._bt, f[names.index("ort200")]),
                           "btc_oynak": (self._bt, f[names.index("oynaklik")])}
            up: dict[int, list[int]] = {}
            for cs in market.candles["1d"].values():
                x = np.array([c.close for c in cs])
                e = ema(x, 50)
                for c, a, b in zip(cs, x, e):
                    if b == b:
                        n = up.setdefault(c.close_time, [0, 0])
                        n[0] += a > b
                        n[1] += 1
            ts = np.array(sorted(up), dtype=np.int64)
            self.inside["genis"] = (ts, np.array([up[t][0] / up[t][1] for t in ts.tolist()]))
        self.names = [*COIN, *self.inside, *self.outside]
        self.row = {n: i for i, n in enumerate(self.names)}

    def _align(self, name: str, ts: np.ndarray) -> np.ndarray:
        t, v = self.inside.get(name) or self.outside[name]
        i = np.searchsorted(t, ts, side="right") - 1
        out = np.where(i >= 0, v[np.maximum(i, 0)], np.nan)
        out[(i < 0) | (ts - t[np.maximum(i, 0)] > 10 * DAY)] = np.nan  # kaynak durduysa eski değer kullanılmaz
        return out

    def coin(self, sym: str) -> np.ndarray:
        """(bilgi, gün) float32 dizisi, sıra self.names."""
        f = self._coin.get(sym)
        if f is None:
            cs = self.m.candles["1d"][sym]
            ts = np.array([c.close_time for c in cs], dtype=np.int64)
            usd = np.array([self._usd(t) for t in ts.tolist()])
            i = np.searchsorted(self._bt, ts, side="right") - 1
            b30 = np.where(i >= 0, self._b30[np.maximum(i, 0)], np.nan) if len(self._b30) else np.zeros(len(ts))
            own = coin_features(np.array([c.close for c in cs]) / usd, np.array([c.high for c in cs]) / usd,
                                np.array([c.volume for c in cs]) * usd, b30)
            f = np.vstack([own, *(self._align(n, ts).astype(np.float32)[None] for n in self.names[len(COIN):])])
            self._coin[sym] = f
        return f

    def forward(self, sym: str, days: int) -> np.ndarray:
        """Sonraki `days` günün dolar bazlı log getirisi; bilinmiyorsa NaN (yalnızca eğitim etiketi)."""
        cs = self.m.candles["1d"][sym]
        x = np.log(np.array([c.close / self._usd(c.close_time) for c in cs]))
        out = np.full(len(x), np.nan)
        if len(x) > days:
            out[:-days] = x[days:] - x[:-days]
        return out

