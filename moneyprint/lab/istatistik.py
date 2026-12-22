"""Şansla kazananı ayıklayan ölçüler (yalnızca standart kütüphane).

- dsr: Deflated Sharpe Ratio (Bailey ve López de Prado, 2014). Çok sayıda denemenin en iyisi, becerisiz
  denemelerin beklenen en iyisinden gerçekten iyi mi? Deneme sayısı arttıkça çıta yükselir.
- pbo: Probability of Backtest Overfitting, CSCV yöntemi (Bailey ve ark., 2017). Bir yarıda en iyi görünen ayar
  diğer yarıda ne sıklıkla ortalamanın altına düşüyor? 0,5 civarı "seçim şanstan ibaret" demektir.
"""

from __future__ import annotations

import itertools
import math
import statistics
from statistics import NormalDist
from typing import Sequence

N01 = NormalDist()
EULER = 0.5772156649015329


def sharpe(r: Sequence[float]) -> float:
    """Dönem başına Sharpe. Hiç hareket etmeyen seri 0 sayılır."""
    if len(r) < 2:
        return 0.0
    sd = statistics.stdev(r)
    return statistics.fmean(r) / sd if sd > 1e-12 else 0.0


def moments(r: Sequence[float]) -> tuple[float, float]:
    """(çarpıklık, HAM basıklık; normal dağılımda 3)."""
    m = statistics.fmean(r)
    d = [x - m for x in r]
    v = statistics.fmean([x * x for x in d])
    if v < 1e-18:
        return 0.0, 3.0
    return statistics.fmean([x ** 3 for x in d]) / v ** 1.5, statistics.fmean([x ** 4 for x in d]) / v ** 2


def expected_max_sharpe(n: int, var: float) -> float:
    if n < 2:
        return 0.0
    return math.sqrt(max(var, 0.0)) * ((1 - EULER) * N01.inv_cdf(1 - 1 / n)
                                       + EULER * N01.inv_cdf(1 - 1 / (n * math.e)))


def dsr(r: Sequence[float], n_trials: int, sharpe_var: float) -> float:
    """Seçilen ayarın gerçek Sharpe'ının, n becerisiz denemenin beklenen en iyisini geçme olasılığı (0-1)."""
    if len(r) < 10:
        return 0.0
    sr = sharpe(r)
    skew, kurt = moments(r)
    v = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if v <= 0:
        return 0.0
    return N01.cdf((sr - expected_max_sharpe(n_trials, sharpe_var)) * math.sqrt(len(r) - 1) / math.sqrt(v))


def pbo(trials: Sequence[Sequence[float]], blocks: int = 10) -> float | None:
    """Bütün denemelerin AYNI tarihlerdeki getirileri gerekir (elenenler dahil)."""
    if len(trials) < 10 or len(trials[0]) < blocks * 4:
        return None
    size = len(trials[0]) // blocks
    skip = len(trials[0]) - size * blocks
    stats = []
    for r in trials:
        parts = [r[skip + b * size: skip + (b + 1) * size] for b in range(blocks)]
        stats.append(([sum(p) for p in parts], [sum(x * x for x in p) for p in parts]))
    n = size * blocks // 2

    def sr(s1: float, s2: float) -> float:
        var = (s2 - s1 * s1 / n) / (n - 1)
        return s1 / n / math.sqrt(var) if var > 1e-18 else 0.0

    totals = [(sum(a), sum(b)) for a, b in stats]
    bad = count = 0
    for combo in itertools.combinations(range(blocks), blocks // 2):
        ins, outs = [], []
        for (a, b), (ta, tb) in zip(stats, totals):
            s1 = s2 = 0.0
            for k in combo:
                s1 += a[k]
                s2 += b[k]
            ins.append(sr(s1, s2))
            outs.append(sr(ta - s1, tb - s2))
        v = outs[max(range(len(ins)), key=ins.__getitem__)]
        rank = (sum(x < v for x in outs) + sum(x <= v for x in outs) + 1) / 2
        bad += rank / (len(outs) + 1) <= 0.5
        count += 1
    return bad / count


def corr(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or len(a) < 3:
        return 0.0
    try:
        return statistics.correlation(a, b)
    except statistics.StatisticsError:  # hareketsiz seri
        return 0.0
