"""Öngörü sisteminin beyni: uzmanlar, hafıza ve hata freni. Hepsi günlük, dolar bazında, yalnızca numpy.

Uzman     : basit bir kural ya da öğrenen bir model. Her gün kapanışta "ne kadar, hangi coinde olmalı" der. Tarifi küçük
            bir sözlüktür (recipe), böylece yeni uzman türetmek ve kaydetmek kolaydır.
Hafıza    : bugüne benzeyen geçmiş günlere bakar (BTC'nin eğilimi, hızı, oynaklığı, yükselen coin payı). O günlerde masraf
            düşüldükten sonra kazandıran uzmana pay verir, kanıtı olmayana vermez. Hiçbiri kanıtlı değilse dolarda bekler.
            Tek bir ayara güvenmemek için on iki farklı hafızanın ortalaması alınır.
Hata freni: sistemin KENDİ kararları benzer günlerde para kaybettirdiyse payı küçültür. Aynı hata iki kez yapılmasın diye.

Zaman kuralı: t günü kapanışında alınan karar yalnızca t ve öncesini bilir, kazancı t+1 kapanışında belli olur.
"""

from __future__ import annotations

import hashlib
import json
import os

import numpy as np

from .bot import DAY, FEE, SLIPPAGE, Market, base_symbol
from .model import fit_ridge, fit_trees
from .ozellik import MARKET

COST = FEE + SLIPPAGE  # alınıp satılan her 1 dolar için
CAP = 0.25  # tek coine en çok
CALM = 0.03  # günlük oynaklığı bundan yüksek coine orantılı daha az
CONTEXT = ("btc200", "btc30", "btc_oynak", "genis")
HALVES, WIDTHS, PRIORS = (300, 700, 1500), (0.8, 1.3), (0.3, 0.8)
WARMUP = 120
MODEL_STEP = 30
MODEL_ROWS = 8000


class Panel:
    """Bir piyasanın günlük tablosu: satır gün, sütun coin. pools: {ad: izin verilen coinler (None: hepsi)}."""

    def __init__(self, m: Market, pools: dict[str, frozenset | None]):
        b, days = m.bilgi, m.candles["1d"]
        self.coins = sorted(days)
        self.names = list(b.names)
        self.ts = np.array([c.close_time for c in days["BTC_TRY"]], dtype=np.int64)
        self.day = self.ts // DAY
        at = {t: i for i, t in enumerate(self.ts.tolist())}
        shape = (len(self.ts), len(self.coins))
        self.px = np.full(shape, np.nan)
        self.x = np.full((*shape, len(self.names)), np.nan, np.float32)
        for j, s in enumerate(self.coins):
            f = b.coin(s)
            rows = [(at[c.close_time], q, c.close / m.usd(c.close_time)) for q, c in enumerate(days[s]) if c.close_time in at]
            if rows:
                i, q, p = (np.array(v) for v in zip(*rows))
                self.px[i, j], self.x[i, j] = p, f[:, q].T
        self.btc = self.coins.index("BTC_TRY")
        live = ~np.isnan(self.px)
        base = [base_symbol(s) for s in self.coins]
        self.use = {}
        for name, pool in pools.items():
            u = np.zeros(shape, dtype=bool)
            for i, t in enumerate(self.ts.tolist()):
                ok = m.coins_at(t + 1, 20, pool, "koklu")
                u[i] = [s in ok for s in base]
            self.use[name] = u & live
        self.vol = _vol(self.px)
        stamp = hashlib.sha1(repr((self.coins, self.names, int(self.ts[0]), int(self.ts[-1]))).encode())
        for v in (self.px, self.x, *(self.use[k] for k in sorted(self.use))):  # geçmiş bir değer düzelse bile eski tahmin kullanılmaz
            stamp.update(v.tobytes())
        self.stamp = stamp.hexdigest()[:12]

    def cut(self, n: int) -> "Panel":
        d = Panel.__new__(Panel)
        d.__dict__.update(self.__dict__)
        d.ts, d.day, d.px, d.x, d.vol = (v[:n] for v in (self.ts, self.day, self.px, self.x, self.vol))
        d.use = {k: v[:n] for k, v in self.use.items()}
        return d

    def feature(self, name: str) -> np.ndarray:
        return self.x[:, :, self.names.index(name)]

    def market(self, name: str) -> np.ndarray:
        return self.feature(name)[:, self.btc]

    def context(self) -> np.ndarray:
        x = np.stack([np.nan_to_num(self.market(k)).astype(float) for k in CONTEXT], 1)
        x[:, 2:] = (x[:, 2:] - 0.5) * 3
        return np.clip(x, -2.5, 2.5)

    def returns(self) -> np.ndarray:
        """r[t]: t kapanışından t+1 kapanışına. Son satır ve listeden çıkan coin 0'dır."""
        r = np.zeros_like(self.px)
        r[:-1] = np.nan_to_num(self.px[1:] / self.px[:-1] - 1)
        return r


def _vol(px: np.ndarray) -> np.ndarray:
    """Son 30 günün günlük oynaklığı; en az 20 gün veri ister."""
    r = np.diff(np.log(px), axis=0, prepend=np.nan)
    ok = ~np.isnan(r)
    pad = np.zeros((1, px.shape[1]))

    def last30(v):
        c = np.concatenate([pad, np.cumsum(v, 0)])
        i = np.arange(1, len(c))
        return c[i] - c[np.maximum(i - 30, 0)]
    n, s, q = last30(ok), last30(np.where(ok, r, 0)), last30(np.where(ok, r * r, 0))
    m = np.maximum(n, 1)
    return np.where((n >= 20) & ok, np.maximum(np.sqrt(np.maximum(q / m - (s / m) ** 2, 0)), 0.01), np.nan)


# --- uzmanlar ------------------------------------------------------------------------------
def key(p: dict) -> str:
    return hashlib.sha1(json.dumps(p, sort_keys=True).encode()).hexdigest()[:10]


def _test(f: np.ndarray, op: str, x: float) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return f > x if op == ">" else f < x  # veri yoksa (NaN) koşul sağlanmaz


def weights(p: dict, d: Panel, pool: str, preds=None) -> np.ndarray:
    """Uzmanın gün x coin hedef payları; toplamı en çok 1, kalanı dolarda."""
    u = d.use[pool]
    if p["tip"] == "btc":
        w = np.zeros_like(d.px)
        w[:, d.btc] = 1.0
    else:
        n = np.maximum(u.sum(1, keepdims=True), 4)
        if p["tip"] == "sepet":
            s = np.ones_like(d.px)
        elif p["tip"] == "guc":
            s = np.clip(d.feature(p["bilgi"]), 0, 1.5) / 1.5
        elif p["tip"] == "esik":
            s = _test(d.feature(p["bilgi"]), p["op"], p["x"]).astype(float)
        elif p["tip"] == "ilk":  # en güçlü k coin
            f = np.where(u, np.nan_to_num(d.feature(p["bilgi"]), nan=-9), -9)
            s = ((np.argsort(np.argsort(-f, 1), 1) < p["k"]) & (f > 0)).astype(float)
            n = p["k"]
        else:  # model
            s = np.clip(np.nan_to_num(preds(p)) / 0.3, 0, 1)
        with np.errstate(invalid="ignore"):
            w = np.where(u, np.minimum(np.nan_to_num(s) * np.minimum(CALM / d.vol, 1) * 1.5 / n, CAP), 0)
        w = np.nan_to_num(w)
        w /= np.maximum(w.sum(1, keepdims=True), 1)
    for name, op, x in p.get("kapi", []):  # yalnızca piyasa bu durumdayken
        w = w * (_test(d.market(name), op, x) if name in d.names else np.zeros(len(w), bool))[:, None]
    return w


def net(w: np.ndarray, r: np.ndarray, cost: float = COST) -> tuple[np.ndarray, np.ndarray]:
    """(günlük net getiri, günlük alım satım hacmi). out[t+1], t kapanışında kurulan w[t]'nin sonucudur."""
    gain = (w * r).sum(1)
    held = np.zeros_like(w)
    held[1:] = w[:-1] * (1 + r[:-1]) / (1 + gain[:-1, None])
    trade = np.abs(w - held).sum(1)
    out = np.zeros(len(w))
    out[1:] = gain[:-1] - trade[:-1] * cost
    return out, trade


def predict(p: dict, d: Panel, train: np.ndarray, banned: np.ndarray, folder: str = "") -> np.ndarray:
    """İleriye yürüyen model tahmini (oynaklığa bölünmüş getiri). train: eğitim coinleri; banned: kasadaki günler."""
    path = os.path.join(folder, f"{d.stamp}-{key(p)}.npz") if folder else ""
    if path and os.path.exists(path):
        try:
            with np.load(path) as z:
                return z["p"]
        except (OSError, ValueError, EOFError, KeyError):
            pass
    t_n, h = len(d.px), p["ufuk"]
    cols = [i for i, n in enumerate(d.names) if p["bilgi"] == "hepsi" or n in MARKET or not n.endswith(("_fark", "_sira"))]
    x = np.nan_to_num(d.x[:, :, cols]).astype(float)
    y = np.full_like(d.px, np.nan)
    y[:-h] = np.clip((np.log(d.px[h:]) - np.log(d.px[:-h])) / (d.vol[:-h] * h ** 0.5), -3, 3)
    # sonucu kasaya sarkan günler de kullanılmaz
    bad = np.array([banned[i:i + h + 1].any() for i in range(t_n)])
    ok = train & ~np.isnan(y) & ~bad[:, None]
    rows = np.arange(t_n)[:, None] * np.ones((1, d.px.shape[1]), int)
    out = np.full(d.px.shape, np.nan, np.float32)
    seen = ~np.isnan(d.vol)
    for s in range(200, t_n, MODEL_STEP):
        known = ok & (rows <= s - h) & (rows % 2 == 0)
        if known.sum() < 400:
            continue
        a, b = x[known], y[known]
        rng = np.random.default_rng([p.get("tohum", 1), int(d.day[s])])
        if len(a) > MODEL_ROWS:
            q = np.sort(rng.choice(len(a), MODEL_ROWS, replace=False))
            a, b = a[q], b[q]
        fit = fit_ridge(a, b, 0.3) if p["cins"] == "dogrusal" else fit_trees(a, b, rng)
        for t in range(s, min(t_n, s + MODEL_STEP)):
            if seen[t].any():
                out[t, seen[t]] = fit(x[t, seen[t]])
    if path:
        os.makedirs(folder, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.npz"
        np.savez(tmp, p=out)
        os.replace(tmp, path)
    return out


# --- hafıza ----------------------------------------------------------------------------------
class Hafiza:
    """Hangi geçmiş gün bugüne ne kadar benziyor? Uzmanlardan bağımsızdır, bir kez hesaplanıp hep kullanılır.

    x[t]: t kapanışındaki piyasa durumu. usable[t]: t'de verilen kararın sonucu öğrenmede kullanılabilir mi (kasa hariç).
    ask verilirse (kasa gibi ayrı bir dönem) o günler için bütün geçmişe zaman sırası gözetmeden bakılır.
    """

    def __init__(self, x: np.ndarray, usable: np.ndarray, ask: np.ndarray | None = None):
        n = len(x)
        q = x if ask is None else ask
        dist = np.zeros((len(q), n), np.float32)  # binlerce günde bellek şişmesin: tek duyarlık, sütun sütun
        for j in range(x.shape[1]):
            dist += np.subtract.outer(q[:, j], x[:, j]).astype(np.float32) ** 2
        age = (np.arange(len(q))[:, None] - np.arange(n)[None, :]).astype(np.float32)
        # t'de bilinen son sonuç t-1'in kararıdır
        past = np.broadcast_to(usable, (len(q), n)) & ((age > 0) if ask is None else True)
        self.parts = []
        for half in HALVES if ask is None else (0,):
            decay = np.float32(0.5) ** (np.maximum(age, 0) / np.float32(half)) if half else np.float32(1)
            for width in WIDTHS:
                self.parts.append(self._kernel(decay * np.exp(dist / np.float32(-2 * width * width)) * past))
        k = np.exp(dist / np.float32(-2))
        if ask is None:
            k *= np.float32(0.5) ** (np.maximum(age, 0) / np.float32(700))
        self.own = self._kernel(k * past)
        self.ready = np.arange(len(q)) >= WARMUP if ask is None else np.ones(len(q), bool)

    @staticmethod
    def _kernel(w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        total = w.sum(1) + np.float32(1e-9)
        ne = np.sqrt(total ** 2 / (np.einsum("ij,ij->i", w, w) + 1e-9)).astype(np.float32)
        w /= total[:, None]
        return w, ne

    @staticmethod
    def _score(part: tuple, r: np.ndarray) -> np.ndarray:
        """Benzer günlerdeki ortalama kazancın kanıt gücü (gün x uzman)."""
        k, ne = part
        nxt = np.zeros_like(r, dtype=np.float32)
        nxt[:-1] = r[1:]
        mu = k @ nxt
        var = np.maximum(k @ (nxt * nxt) - mu * mu, 0)
        return mu / np.sqrt(var + 1e-7) * (ne[:, None] if r.ndim > 1 else ne)

    def scores(self, r: np.ndarray) -> np.ndarray:
        """r: gün x uzman net getiri -> (hafıza, gün, uzman). Uzman eklenip çıkarılırken yeniden hesap gerekmez."""
        return np.stack([self._score(p, r.astype(np.float32)) for p in self.parts])

    def shares(self, scores: np.ndarray, live: np.ndarray | None = None) -> np.ndarray:
        """Uzmanların günlük payı (frensiz). live[t, i] False ise uzman o gün henüz ekipte değildi."""
        out = np.zeros(scores.shape[1:])
        for s in scores:
            for prior in PRIORS:
                a = np.maximum(s - prior, 0) * 0.5
                if live is not None:
                    a = a * live
                out += a / np.maximum(a.sum(1, keepdims=True), 1)
        return out / (len(scores) * len(PRIORS)) * self.ready[:, None]

    def brake(self, own: np.ndarray) -> np.ndarray:
        """own[t]: sistemin t günündeki frensiz getirisi. 1: tam yetki, 0: dur. Kanıt yokken yaklaşık 0,73."""
        b = 1 / (1 + np.exp(-(self._score(self.own, own.astype(np.float32)) + 1.0)))
        b[: 2 * WARMUP] = np.minimum(b[: 2 * WARMUP], 0.73)
        b[~self.ready] = 0
        return b


def decide(h: Hafiza, r: np.ndarray, live: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(frenli uzman payları, frensiz kendi getirisi, fren)"""
    p = h.shares(h.scores(r), live)
    own = np.zeros(len(r))
    own[1:] = (p[:-1] * r[1:]).sum(1)
    b = h.brake(own)
    return p * b[:, None], own, b


def stats(r: np.ndarray) -> dict:
    """Günlük net getiriden özet. Oranlar yüzde."""
    if len(r) == 0:
        return {"getiri": 0.0, "yillik": 0.0, "dusus": 0.0, "oran": 0.0}
    e = np.cumprod(1 + r)
    top = np.maximum.accumulate(np.maximum(e, 1))
    return {"getiri": round(float(e[-1] - 1) * 100, 1), "yillik": round(float(e[-1] ** (365 / len(r)) - 1) * 100, 1),
            "dusus": round(float((1 - e / top).max()) * 100, 1), "oran": round(float(r.mean() / max(r.std(), 1e-9)) * 365 ** 0.5, 2)}
