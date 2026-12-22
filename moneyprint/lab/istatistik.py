"""Şansla kazananı ayıklayan ölçüler.

- luck: White'ın Gerçeklik Testi (2000), blok bootstrap ile. Hiçbir aday gerçekten iyi olmasaydı, birbirine benzeyen bu
  kadar adayın en iyisi ne kadar parlardı? Her adayın Sharpe'ı kendi bootstrap dağılımının %99'luk değerine bölünür; yoksa az
  işlem yapan birkaç botun uçuk dağılımı herkesin sınırını yükseltir. Yapay veride beceri yokken yaklaşık 40'ta 1 geçirir.
- alpha: getiriden piyasanın (BTC) hediye ettiği kısım çıkarılır; yükselen piyasada elde tutmak beceri sayılmaz.
- pbo: Probability of Backtest Overfitting, CSCV yöntemi (Bailey ve ark., 2017). Bir yarıda en iyi görünen ayar
  diğer yarıda ne sıklıkla ortalamanın altına düşüyor? 0,5 civarı "seçim şanstan ibaret" demektir.
"""

from __future__ import annotations

import itertools
import statistics
from typing import Sequence

import numpy as np


def sharpe(r: Sequence[float]) -> float:
    """Dönem başına Sharpe. Hiç hareket etmeyen seri 0 sayılır."""
    if len(r) < 2:
        return 0.0
    sd = statistics.stdev(r)
    return statistics.fmean(r) / sd if sd > 1e-12 else 0.0


def alpha(r: Sequence[float], market: Sequence[float]) -> list[float]:
    """Piyasayla birlikte hareketi çıkarılmış getiri (ortalaması korunur)."""
    x, b = np.asarray(r, float), np.asarray(market, float)
    n = min(len(x), len(b))
    x, b = x[:n], b[:n]
    d = b - b.mean()
    var = float(d @ d)
    beta = float((x - x.mean()) @ d) / var if var > 1e-12 else 0.0
    return (x - max(beta, 0.0) * b).tolist()


def luck(series: Sequence[Sequence[float]], boots: int = 2000, block: int = 4, seed: int = 1) -> list[float]:
    """Her aday için: bu aday, bütün ailenin en iyisi olarak yalnızca şansla bu kadar parlamış olabilir mi? (0-1)

    series: aynı haftalardaki getiriler; bugüne kadar sınava giren BÜTÜN adaylar burada olmalıdır.
    """
    if not len(series):
        return []
    x = np.asarray(series, float)
    t = x.shape[1]
    sd = x.std(1)
    live = sd > 1e-9
    out = np.ones(len(x))
    if t < block * 5 or not live.any():
        return out.tolist()
    z = (x[live] - x[live].mean(1, keepdims=True)) / sd[live, None]
    rng = np.random.default_rng(seed)
    start = rng.integers(0, t, (boots, -(-t // block)))
    idx = ((start[:, :, None] + np.arange(block)) % t).reshape(boots, -1)[:, :t]
    w = np.stack([np.bincount(row, minlength=t) for row in idx]).astype(float)
    peak = np.full(boots, -np.inf)
    scale = np.zeros(len(z))
    for a in range(0, len(z), 500):  # bellek
        m = z[a: a + 500] @ w.T / t
        scale[a: a + 500] = np.maximum(np.quantile(m, 0.99, axis=1), 1e-9)
        peak = np.maximum(peak, (m / scale[a: a + 500, None]).max(0))
    stat = x[live].mean(1) / sd[live] / scale
    peak.sort()
    out[live] = (1 + boots - np.searchsorted(peak, stat, side="left")) / (boots + 1)
    return out.tolist()


def pbo(trials: Sequence[Sequence[float]], blocks: int = 10) -> float | None:
    """Bütün denemelerin AYNI tarihlerdeki getirileri gerekir."""
    if len(trials) < 10 or len(trials[0]) < blocks * 4:
        return None
    x = np.asarray(trials, float)
    size = x.shape[1] // blocks
    x = x[:, x.shape[1] - size * blocks:].reshape(len(x), blocks, size)
    s1, s2, n = x.sum(2), (x * x).sum(2), size * blocks // 2

    def sr(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        var = (b - a * a / n) / (n - 1)
        return np.where(var > 1e-18, a / n / np.sqrt(np.maximum(var, 1e-18)), 0.0)
    bad = count = 0
    for combo in itertools.combinations(range(blocks), blocks // 2):
        a, b = s1[:, combo].sum(1), s2[:, combo].sum(1)
        outs = sr(s1.sum(1) - a, s2.sum(1) - b)
        v = outs[int(sr(a, b).argmax())]
        rank = ((outs < v).sum() + (outs <= v).sum() + 1) / 2
        bad += bool(rank / (len(outs) + 1) <= 0.5)
        count += 1
    return bad / count


def corr(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or len(a) < 3:
        return 0.0
    try:
        return statistics.correlation(a, b)
    except statistics.StatisticsError:  # hareketsiz seri
        return 0.0
