"""Veriden öğrenen yöntemler: bilgi panelinden sonraki günlerin getirisini tahmin eden modeller.

Hepsi ileriye yürüyerek eğitilir: altı ayda bir, yalnızca o güne kadar sonucu belli olmuş örneklerle. Böylece bir günün
tahmini her zaman o günden önceki veriden gelir. Eğitimde yalnızca eğitim coinleri kullanılır; sınav coinlerini model hiç
görmez. Tahminler bir kez hesaplanıp yerel önbelleğe yazılır, bütün süreçler paylaşır.

  dogrusal : düzenlileştirilmiş doğrusal model (ridge)
  agac     : küçük karar ağaçlarının toplamı (gradient boosting), yalnızca numpy
"""

from __future__ import annotations

import hashlib
import os
import time

import numpy as np

from .ozellik import COIN, DAY, NEWS, Bilgi

HALF = 182 * DAY
MIN_ROWS = 250
MAX_ROWS = 9000
BINS = 12
VERSION = 1


def columns(b: Bilgi, group: str) -> list[int]:
    n = len(b.names) if group == "hepsi" else len(COIN) + (len(b.inside) if group == "piyasa" else 0)
    news = [b.row[x] for x in b.names if x.startswith(NEWS)] if group == "haber" else []
    return [*range(n), *news]


# --- modeller ----------------------------------------------------------------------------
def fit_ridge(x: np.ndarray, y: np.ndarray, strength: float = 0.05):
    mu, sd = x.mean(0), x.std(0)
    sd[sd < 1e-6] = 1.0
    z = (x - mu) / sd
    w = np.linalg.solve(z.T @ z + strength * len(z) * np.eye(z.shape[1]), z.T @ (y - y.mean()))
    return lambda q: ((q - mu) / sd) @ w + y.mean()


def fit_trees(x: np.ndarray, y: np.ndarray, rng: np.random.Generator, trees: int = 40, depth: int = 3, rate: float = 0.08):
    """Histogramlı gradient boosting. Her ağaç örneklerin ve bilgilerin yarısını görür."""
    n, k = x.shape
    cuts = np.quantile(x, np.linspace(0, 1, BINS + 1)[1:-1], axis=0)  # (BINS-1, k)

    def code(q):
        return np.stack([np.searchsorted(cuts[:, j], q[:, j], side="right") for j in range(k)], 1).astype(np.int64)
    c, base = code(x), float(y.mean())
    pred, model, least = np.full(n, base), [], max(20, n // 100)
    for _ in range(trees):
        rows = rng.random(n) < 0.5
        cols = rng.permutation(k)[: max(3, k // 2)]
        res = y - pred
        leaf = np.zeros(n, dtype=np.int64)
        splits = []
        for level in range(depth):
            size = 2 ** level
            best = [(-1.0, -1, 0)] * size
            cr, lr, rr = c[rows], leaf[rows], res[rows]
            for j in cols.tolist():
                idx = lr * BINS + cr[:, j]
                cnt = np.bincount(idx, minlength=size * BINS).reshape(size, BINS).cumsum(1)
                tot = np.bincount(idx, rr, minlength=size * BINS).reshape(size, BINS).cumsum(1)
                nl, sl = cnt[:, :-1], tot[:, :-1]
                nr, sr = cnt[:, -1:] - nl, tot[:, -1:] - sl
                gain = np.where((nl >= least / size) & (nr >= least / size),
                                sl ** 2 / np.maximum(nl, 1) + sr ** 2 / np.maximum(nr, 1)
                                - tot[:, -1:] ** 2 / np.maximum(cnt[:, -1:], 1), -1.0)
                for q, b in enumerate(gain.argmax(1).tolist()):
                    if gain[q, b] > best[q][0]:
                        best[q] = (float(gain[q, b]), j, b)
            feat = np.array([b[1] for b in best])
            cut = np.array([b[2] for b in best])
            splits.append((feat, cut))
            leaf = leaf * 2 + _go(c, leaf, feat, cut)
        cnt = np.bincount(leaf[rows], minlength=2 ** depth)
        val = rate * np.bincount(leaf[rows], res[rows], minlength=2 ** depth) / (cnt + least)
        pred += val[leaf]
        model.append((splits, val))

    def predict(q):
        cq, out = code(q), np.full(len(q), base)
        for splits, val in model:
            leaf = np.zeros(len(q), dtype=np.int64)
            for feat, cut in splits:
                leaf = leaf * 2 + _go(cq, leaf, feat, cut)
            out += val[leaf]
        return out
    return predict


def _go(c: np.ndarray, leaf: np.ndarray, feat: np.ndarray, cut: np.ndarray) -> np.ndarray:
    f = feat[leaf]
    right = c[np.arange(len(c)), np.maximum(f, 0)] > cut[leaf]
    return (right & (f >= 0)).astype(np.int64)


# --- ileriye yürüyen tahmin ------------------------------------------------------------------
def walk_forward(b: Bilgi, pool: frozenset, kind: str, group: str, horizon: int, years: int) -> dict[str, np.ndarray]:
    """{coin: her gün için tahminin yüzdelik sırası}. Sıra, o modelin KENDİ eğitim tahminlerine göredir."""
    cols = columns(b, group)
    xs, ys, ts, ends, where = [], [], [], [], {}
    for sym, cs in b.m.candles["1d"].items():
        if len(cs) < 40:
            continue
        f = np.nan_to_num(b.coin(sym)[cols].T, nan=0.0).astype(np.float64)
        t = np.array([c.close_time for c in cs], dtype=np.int64)
        where[sym] = (f, t)
        if sym.split("~")[0] in pool:
            y = b.forward(sym, horizon)
            keep = np.zeros(len(t), dtype=bool)
            keep[35::3] = True  # komşu günler neredeyse aynı: üç günde bir örnek
            keep &= ~np.isnan(y)
            xs.append(f[keep])
            ys.append(np.clip(y[keep], -0.4, 0.4))
            ts.append(t[keep])
            ends.append(t[keep] + horizon * DAY)
    out = {s: np.full(len(t), np.nan, dtype=np.float32) for s, (_, t) in where.items()}
    if not xs:
        return out
    x, y, tt, te = np.concatenate(xs), np.concatenate(ys), np.concatenate(ts), np.concatenate(ends)
    first, last = int(tt.min()), max(int(t[-1]) for _, t in where.values())
    seed = int(hashlib.sha1(f"{kind}{group}{horizon}{years}".encode()).hexdigest()[:8], 16)
    start = first + HALF
    while start <= last:
        known = te < start  # sonucu bu tarihten önce belli olmuş örnekler
        if years:
            known &= tt >= start - years * 365 * DAY
        rows = np.flatnonzero(known)
        rng = np.random.default_rng([seed, start // DAY])
        if len(rows) > MAX_ROWS:
            rows = np.sort(rng.choice(rows, MAX_ROWS, replace=False))
        if len(rows) >= MIN_ROWS:
            fit = fit_ridge(x[rows], y[rows]) if kind == "dogrusal" else fit_trees(x[rows], y[rows], rng)
            ref = np.sort(fit(x[rows]))
            for sym, (f, t) in where.items():
                sel = (t >= start) & (t < start + HALF)
                if sel.any():
                    p = fit(f[sel])
                    out[sym][sel] = np.where(p > 0, np.searchsorted(ref, p, side="right") / len(ref), 0.0)
        start += HALF
    return out


class Tahmin:
    """Bir piyasadaki model tahminleri: bellekte, yoksa diskte, yoksa hesaplanır."""

    def __init__(self, b: Bilgi, pool: frozenset, folder: str = ""):
        self.b, self.pool, self.folder = b, pool, folder
        self._mem: dict[str, dict[str, np.ndarray]] = {}
        cs = b.m.candles["1d"]
        self.stamp = hashlib.sha1(repr((VERSION, sorted(pool), b.names, [(s, len(c), c[-1].close_time) for s, c in cs.items()])
                                       ).encode()).hexdigest()[:12]

    def get(self, p: dict) -> dict[str, np.ndarray]:
        k = f"{p['tur']}-{p['bilgi']}-{p['ufuk']}-{p['egitim']}"
        if k in self._mem:
            return self._mem[k]
        path = os.path.join(self.folder, f"{self.stamp}-{k}.npz") if self.folder else ""
        got = None
        if path and os.path.exists(path):
            try:
                with np.load(path) as z:
                    got = {s: z[s] for s in z.files}
            except (OSError, ValueError, EOFError, KeyError):
                got = None
        if got is None:
            got = walk_forward(self.b, self.pool, p["tur"], p["bilgi"], p["ufuk"], p["egitim"])
            if path:
                os.makedirs(self.folder, exist_ok=True)
                tmp = f"{path}.{os.getpid()}.npz"
                np.savez(tmp, **got)
                try:
                    os.replace(tmp, path)
                except OSError:  # başka süreç aynı anda yazdı
                    os.remove(tmp)
        self._mem[k] = got
        return got


def clean_cache(folder: str, stamps: set[str]) -> None:
    """Eski veriye ait tahminleri siler (bir haftadan eskiyse)."""
    try:
        for n in os.listdir(folder):
            path = os.path.join(folder, n)
            if n.endswith(".npz") and n.split("-")[0] not in stamps and time.time() - os.path.getmtime(path) > 7 * 86400:
                os.remove(path)
    except OSError:
        pass
