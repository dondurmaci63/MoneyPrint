"""Öngörü ve karne: fiyat 7 günde hangi aralıkta kalır, BTC sert düşer mi ve canlıda ne kadarı tuttu?

Yön tahmin edilmez (becerisi ölçülemedi). Aralık, oynaklık tahmininden gelir: son 1, 7, 30 ve 90 günün oynaklığıyla
doğrusal model (HAR), sonra geçmiş sonuçların %10 ve %90 sınırı. 30 günde bir yeniden eğitilir.
Zaman kuralı zihin.predict ile aynı: t günü yalnızca t ve öncesini bilir, kasaya sarkan sonuç eğitime girmez.
Çöküş olasılığı yalnızca geçmiş tahminleri sabit sıklığı açıkça yenmişse yayımlanır, yoksa boştur (NaN).
"""

from __future__ import annotations

import os

import numpy as np

from .bot import DAY, base_symbol
from .veri import read_json, write_json
from .zihin import COST, MODEL_STEP, Panel

H = 7  # ufuk, gün
START = 200  # bundan önce tahmin yok
TAILS = (0.1, 0.9)  # %80 aralık
FIXED = 1.2816  # taban: normal dağılımın %80 çarpanı
WINDOWS = (1, 7, 30, 90)
DROP = -0.10
CRASH_WINDOWS = (7, 30, 90)
RIDGE, CRASH_RIDGE = 1e-3, 300.0
BLOCK = 60  # çöküş kanıtı bu uzunlukta bağımsız parçalarla sınanır
NEED = 60  # karnede hüküm için gereken gün


def _trailing(v: np.ndarray, k: int) -> np.ndarray:
    """Son k günün ortalaması, NaN'lar sayılmaz."""
    ok = ~np.isnan(v)
    pad = np.zeros((1, v.shape[1]))

    def total(a):
        c = np.concatenate([pad, np.cumsum(a, 0)])
        i = np.arange(1, len(c))
        return c[i] - c[np.maximum(i - k, 0)]
    n = total(ok)
    return np.where(n > 0, total(np.where(ok, v, 0)) / np.maximum(n, 1), np.nan)


def _ahead(a: np.ndarray) -> np.ndarray:
    """out[t]: t..t+H günlerinden herhangi biri işaretli mi."""
    c = np.concatenate([[0], np.cumsum(a)])
    i = np.arange(len(a))
    return c[np.minimum(i + H + 1, len(a))] - c[i] > 0


def _outcome(d: Panel) -> np.ndarray:
    """t kapanışından t+H kapanışına log değişim; henüz belli değilse NaN."""
    y = np.full_like(d.px, np.nan)
    y[:-H] = np.log(d.px[H:]) - np.log(d.px[:-H])
    return y


def _intervals(d: Panel, train: np.ndarray, banned: np.ndarray, rv: dict) -> tuple[np.ndarray, np.ndarray]:
    t_n = len(d.px)
    x = np.stack([np.log(np.clip(rv[k], 0.003, 1)) for k in WINDOWS], 2)
    x = np.concatenate([x, np.ones((*d.px.shape, 1))], 2)
    y = _outcome(d)
    ahead = np.full_like(d.px, np.nan)  # sonraki H günün gerçekleşen oynaklığı
    ahead[:-H] = np.sqrt(_trailing(np.diff(np.log(d.px), axis=0, prepend=np.nan) ** 2, H))[H:]
    seen = ~np.isnan(d.vol) & np.isfinite(x).all(2)
    usable = train & seen & ~np.isnan(y) & (ahead > 0) & ~_ahead(banned)[:, None]
    lo = np.full(d.px.shape, np.nan)
    hi = lo.copy()
    for s in range(START, t_n, MODEL_STEP):
        past = slice(0, max(0, s - H + 1))  # sonucu s gününde belli olanlar
        known = usable[past]
        if known.sum() < 400:
            continue
        a, b = x[past][known], np.log(np.clip(ahead[past][known], 0.003, 1))
        ridge = np.diag([RIDGE * len(a)] * len(WINDOWS) + [0.0])
        w = np.linalg.solve(a.T @ a + ridge, a.T @ b)
        scale = H ** 0.5
        z = y[past][known] / (np.exp(a @ w) * scale)
        q_lo, q_hi = np.quantile(z, TAILS)
        now = slice(s, min(t_n, s + MODEL_STEP))
        sigma = np.where(seen[now], np.exp(x[now] @ w) * scale, np.nan)
        lo[now], hi[now] = q_lo * sigma, q_hi * sigma
    return np.expm1(lo) * 100, np.expm1(hi) * 100


def _crash_events(d: Panel) -> np.ndarray:
    """1: sonraki H günde bir kapanış bugünkünden %10+ aşağıda; 0: değil; NaN: henüz belli değil."""
    c = d.px[:, d.btc]
    out = np.full(len(c), np.nan)
    if len(c) > H:
        low = np.lib.stride_tricks.sliding_window_view(c[1:], H).min(1)
        out[:len(low)] = low / c[:len(low)] - 1 <= DROP
    return out


def _crash(d: Panel, banned: np.ndarray, rv: dict) -> tuple[np.ndarray, np.ndarray]:
    """(model olasılığı, taban: o güne kadar sonucu belli günlerdeki sıklık). Model: lojistik, BTC oynaklığı."""
    x = np.stack([np.log(np.clip(rv[k][:, d.btc], 0.003, 1)) for k in CRASH_WINDOWS], 1)
    y = _crash_events(d)
    n = len(y)
    usable = ~np.isnan(y) & np.isfinite(x).all(1) & ~_ahead(banned)
    count = np.cumsum(usable)
    freq = np.cumsum(np.where(usable, y, 0)) / np.maximum(count, 1)
    base = np.full(n, np.nan)
    base[H:] = np.where(count[:-H] > 0, freq[:-H], np.nan)
    p = np.full(n, np.nan)
    for s in range(START, n, MODEL_STEP):
        past = slice(0, max(0, s - H + 1))
        known = usable[past]
        t = y[past][known]
        if len(t) < 150 or t.sum() < 5 or t.sum() == len(t):
            continue
        a = x[past][known]
        mu, sd = a.mean(0), a.std(0) + 1e-9
        a = np.c_[(a - mu) / sd, np.ones(len(a))]
        ridge = np.diag([CRASH_RIDGE] * len(CRASH_WINDOWS) + [1e-6])
        w = np.zeros(a.shape[1])
        w[-1] = np.log(t.mean() / (1 - t.mean()))
        for _ in range(8):  # Newton
            q = 1 / (1 + np.exp(-a @ w))
            w -= np.linalg.solve((a * (q * (1 - q))[:, None]).T @ a + ridge, a.T @ (q - t) + ridge @ w)
        now = slice(s, min(n, s + MODEL_STEP))
        p[now] = 1 / (1 + np.exp(-(np.c_[(x[now] - mu) / sd, np.ones(len(x[now]))] @ w)))
    return p, base


def _proven(p: np.ndarray, base: np.ndarray, y: np.ndarray, banned: np.ndarray) -> np.ndarray:
    """t gününe kadar sonucu belli tahminlerde model tabanı 2 standart hatadan fazla yendi mi (60 günlük parçalar)."""
    out = np.zeros(len(p), bool)
    gain = (base - y) ** 2 - (p - y) ** 2
    past = gain[np.isfinite(gain) & ~_ahead(banned)]
    means = past[:len(past) // BLOCK * BLOCK].reshape(-1, BLOCK).mean(1)
    if len(means) < 5:
        return out
    done = np.cumsum(np.isfinite(gain) & ~_ahead(banned))  # her güne kadar kaç sonuç birikti
    n = np.arange(1, len(means) + 1)
    mean = np.cumsum(means) / n
    var = np.maximum(np.cumsum(means ** 2) / n - mean ** 2, 0) / np.maximum(n - 1, 1)
    good = (n >= 5) & (mean > 2 * np.sqrt(var))
    k = np.zeros(len(p), int)
    k[H:] = done[:-H] // BLOCK
    out[k > 0] = good[k[k > 0] - 1]
    return out


def _realized(d: Panel) -> dict:
    lr = np.diff(np.log(d.px), axis=0, prepend=np.nan)
    return {k: np.sqrt(_trailing(lr ** 2, k)) for k in {*WINDOWS, *CRASH_WINDOWS}}


def tahmin(d: Panel, train_mask: np.ndarray, banned: np.ndarray) -> dict:
    """İleriye yürüyen öngörü. train_mask: gün x coin eğitim örnekleri; banned: kasadaki günler (gün).

    "alt", "ust": gün x coin, 7 günlük yüzde değişimin %80 aralığı. "cokus": gün, BTC'nin 7 günde %10+ düşme olasılığı
    (0..1), becerisi o güne kadar kanıtlanmadıysa NaN. "cokus_ham": kanıt süzgeci olmadan, yalnız ölçüm için.
    """
    rv = _realized(d)
    lo, hi = _intervals(d, train_mask, banned, rv)
    p, base = _crash(d, banned, rv)
    shown = np.where(_proven(p, base, _crash_events(d), banned), p, np.nan)
    return {"alt": lo, "ust": hi, "cokus": shown, "cokus_ham": p, "cokus_taban": base}


def _base_interval(vol: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    s = FIXED * vol * H ** 0.5
    return np.expm1(-s) * 100, np.expm1(s) * 100


def _pinball(actual, lo, hi) -> np.ndarray:
    def loss(q, t):
        return np.maximum(t * (actual - q), (t - 1) * (actual - q))
    return (loss(lo, TAILS[0]) + loss(hi, TAILS[1])) / 2


def beceri(d: Panel, t: dict, days: np.ndarray, banned: np.ndarray, coins: np.ndarray | None = None) -> dict:
    """Seçilen günlerde (sonucu da o dönemde kalanlar) aralık ve çöküş becerisi. coins: gün x coin, varsayılan "tam".

    "beceri": tabana göre yüzde iyileşme (artı: model iyi). "kapsama": gerçekleşenin aralıkta kalma yüzdesi.
    """
    inside = days & ~banned
    inside = inside & ~_ahead(~inside) & (np.arange(len(days)) + H < len(days))
    actual = np.expm1(_outcome(d)) * 100
    b_lo, b_hi = _base_interval(d.vol)
    m = (d.use["tam"] if coins is None else coins) & inside[:, None] & np.isfinite(actual + t["alt"] + b_lo)
    out = {"n": int(m.sum())}
    if out["n"]:
        for name, lo, hi in (("model", t["alt"], t["ust"]), ("taban", b_lo, b_hi)):
            a = actual[m]
            out[name] = {"kapsama": round(float(((a >= lo[m]) & (a <= hi[m])).mean()) * 100, 1),
                         "pinball": round(float(_pinball(a, lo[m], hi[m]).mean()), 4)}
        out["beceri"] = round((1 - out["model"]["pinball"] / out["taban"]["pinball"]) * 100, 1)
    y, p, base = _crash_events(d), t["cokus_ham"], t["cokus_taban"]
    k = inside & np.isfinite(y + p + base)
    if k.any():
        brier, ref = float(((p[k] - y[k]) ** 2).mean()), float(((base[k] - y[k]) ** 2).mean())
        out["cokus"] = {"n": int(k.sum()), "olay": int(y[k].sum()), "brier": round(brier, 5), "taban": round(ref, 5),
                        "beceri": round((1 - brier / max(ref, 1e-12)) * 100, 1),
                        "yayinlanan": int(np.isfinite(t["cokus"][k]).sum())}
    return out


class Karne:
    """Canlı tahmin günlüğü. Eski kayıt değişmez; sonuçlar kayda ayrı alanlarda eklenir.

    Zamanlar ms: gun tahminin dayandığı günün kapanışı, yazildi_ts yazma anı.
    """

    def __init__(self, path: str):
        self.path = path

    def _load(self) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        data = read_json(self.path, None)
        if not isinstance(data, dict) or not isinstance(data.get("kayit"), list):
            raise ValueError(f"karne okunamadı, üzerine yazılmadı: {self.path}")
        return data["kayit"]

    def add(self, gun: int, yazildi_ts: int, tahminler: dict, paylar: dict) -> bool:
        """tahminler: {coin: (alt %, ust %)}; paylar: {coin: pay %}; coin adları Panel.coins gibi. Geç/ikinci yazım False."""
        ranges = {str(c): [float(a), float(b)] for c, (a, b) in tahminler.items()}
        shares = {str(c): float(v) for c, v in paylar.items()}
        if not all(np.isfinite([a, b]).all() and a <= b for a, b in ranges.values()):
            raise ValueError("aralık sayı olmalı ve alt <= ust")
        if not all(0 <= v <= 100 for v in shares.values()) or sum(shares.values()) > 100.01:
            raise ValueError("paylar 0..100 arasında ve toplamı en çok 100 olmalı")
        if not gun < yazildi_ts < gun + DAY:
            return False
        rows = self._load()
        if any(r["gun"] // DAY == gun // DAY for r in rows):
            return False
        rows.append({"gun": int(gun), "yazildi": int(yazildi_ts), "tahmin": ranges, "paylar": shares})
        write_json(self.path, {"kayit": sorted(rows, key=lambda r: r["gun"])})
        return True

    def resolve(self, d: Panel) -> int:
        """Sonucu belli olanları doldurur (portföy D+1->D+2, aralık D+1->D+8). Dolan alan sayısını döndürür."""
        rows = self._load()
        at = {day: i for i, day in enumerate(d.day.tolist())}
        col = {base_symbol(c): j for j, c in enumerate(d.coins)} | {c: j for j, c in enumerate(d.coins)}
        done, before = 0, {}
        for r in rows:
            day = r["gun"] // DAY
            first = at.get(day + 1)
            second, last = at.get(day + 2), at.get(day + 1 + H)
            if "portfoy" not in r and first is not None and second is not None:
                move = np.nan_to_num(d.px[second] / d.px[first] - 1)
                gain = sum(v / 100 * float(move[col[c]]) for c, v in r["paylar"].items() if c in col)
                traded = sum(abs(r["paylar"].get(c, 0) - before.get(c, 0)) for c in {*before, *r["paylar"]}) / 100
                r["portfoy"] = {"getiri": float((gain - traded * COST) * 100), "btc": float(move[d.btc] * 100)}
                done += 1
            if "aralik" not in r and first is not None and last is not None:
                vol = d.vol[at[day]] if day in at else np.full(len(d.coins), np.nan)
                r["aralik"] = {}
                for c, (lo, hi) in r["tahmin"].items():
                    j = col.get(c)
                    if j is None or not np.isfinite(d.px[last, j] / d.px[first, j]):
                        continue
                    real = float(d.px[last, j] / d.px[first, j] - 1) * 100
                    base = [float(v) for v in _base_interval(vol[j])] if np.isfinite(vol[j]) else None
                    r["aralik"][c] = {"oldu": real, "tuttu": bool(lo <= real <= hi), "taban": base}
                done += 1
            before = r["paylar"]
        if done:
            write_json(self.path, {"kayit": rows})
        return done

    def ozet(self) -> dict:
        """Ekran özeti. n: aralığı sonuçlanan gün sayısı; beceri: pinball kaybında sabit çarpanlı tabana göre %."""
        rows = self._load()
        hits, ours, base, last = [], [], [], []
        for r in rows:
            for c, s in r.get("aralik", {}).items():
                lo, hi = r["tahmin"][c]
                hits.append(s["tuttu"])
                last.append({"gun": r["gun"], "coin": c, "alt": lo, "ust": hi, "oldu": round(s["oldu"], 1), "tuttu": s["tuttu"]})
                if s["taban"]:
                    ours.append(_pinball(s["oldu"], lo, hi))
                    base.append(_pinball(s["oldu"], *s["taban"]))
        traded = [r["portfoy"] for r in rows if "portfoy" in r]

        def total(k):
            return round(float(np.prod([1 + p[k] / 100 for p in traded]) - 1) * 100, 1) if traded else None
        return {"n": sum(1 for r in rows if r.get("aralik")), "gerek": NEED,
                "isabet": round(100 * float(np.mean(hits)), 1) if hits else None, "hedef": 80,
                "beceri": round(float(1 - np.mean(ours) / np.mean(base)) * 100, 1) if ours and np.mean(base) > 0 else None,
                "getiri": total("getiri"), "btc": total("btc"), "son": last[::-1][:20]}
