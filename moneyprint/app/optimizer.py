"""Kendini geliştirme: biriken veriyle strateji ayarlarını otomatik iyileştirir.

Yöntem (ileriye dönük test / walk-forward):
1. Veri ikiye bölünür: ilk %70 eğitim, son %30 test.
2. Rastgele ayar adayları eğitim verisinde denenir, en iyileri seçilir.
3. En iyi adaylar hiç görmedikleri test verisinde tekrar denenir.
4. Yeni ayar ancak test verisinde de mevcut ayardan daha iyiyse ve zarar etmiyorsa benimsenir.
Böylece "geçmişe aşırı uyum" (overfitting) riski azaltılır ama sıfırlanmaz.
"""

from __future__ import annotations

import dataclasses
import random
from dataclasses import dataclass
from typing import Callable, Sequence

from ..backtest import run_backtest
from ..config import Settings
from ..models import Candle

SPACE = {
    "ema_fast": [5, 8, 10, 12, 15, 20],
    "ema_slow": [20, 26, 30, 40, 50, 60],
    "ema_trend": [50, 100, 150, 200],
    "rsi_max_entry": [60.0, 65.0, 70.0, 75.0, 80.0],
    "stop_atr": [1.0, 1.5, 2.0, 2.5, 3.0],
    "take_profit_atr": [1.5, 2.0, 3.0, 4.0, 5.0],
}
MIN_TRADES = 3


@dataclass
class Result:
    params: dict
    train_score: float
    test_score: float
    test_return: float
    adopted: bool
    note: str


def score(engine) -> tuple[float, float]:
    """Skor = getiri% - 0.5 * en büyük düşüş%. Az işlem cezalandırılır."""
    s = engine.summary()
    ret, dd = s["getiri_yuzde"], s["max_dusus_yuzde"]
    sc = ret - 0.5 * dd
    if s["islem_sayisi"] < MIN_TRADES:
        sc -= 5.0
    return sc, ret


def _apply(base: Settings, params: dict) -> Settings:
    return dataclasses.replace(base, **params)


def _sample(rng: random.Random) -> dict:
    while True:
        p = {k: rng.choice(v) for k, v in SPACE.items()}
        if p["ema_fast"] < p["ema_slow"] < p["ema_trend"] + 1:
            return p


def optimize(base: Settings, data: dict[str, Sequence[Candle]], current: dict,
             trials: int = 40, seed: int | None = None, train_ratio: float = 0.7,
             progress: Callable[[int, int], None] | None = None) -> Result:
    data = {k: v for k, v in data.items() if len(v) >= 400}
    if not data:
        return Result(current, 0, 0, 0, False, "yeterli veri yok (sembol başına en az 400 mum gerekli)")

    all_ts = sorted({c.close_time for v in data.values() for c in v})
    split_ts = all_ts[int(len(all_ts) * train_ratio)]
    train = {k: [c for c in v if c.close_time < split_ts] for k, v in data.items()}

    def run(params: dict, test: bool) -> tuple[float, float]:
        s = _apply(base, params)
        if test:
            return score(run_backtest(s, data, start_ts=split_ts))
        return score(run_backtest(s, train))

    rng = random.Random(seed)
    candidates = [current] + [_sample(rng) for _ in range(trials)]
    scored = []
    for i, p in enumerate(candidates):
        scored.append((run(p, test=False)[0], p))
        if progress:
            progress(i + 1, len(candidates) + 5)
    scored.sort(key=lambda x: x[0], reverse=True)

    cur_test, _ = run(current, test=True)
    best = None
    for train_sc, p in scored[:5]:
        test_sc, test_ret = run(p, test=True)
        if best is None or test_sc > best[1]:
            best = (train_sc, test_sc, test_ret, p)
    if progress:
        progress(len(candidates) + 5, len(candidates) + 5)

    train_sc, test_sc, test_ret, params = best
    if params == current:
        return Result(current, train_sc, test_sc, test_ret, False, "mevcut ayarlar hâlâ en iyisi")
    if test_sc > cur_test + 0.25 and test_ret > 0:
        return Result(params, train_sc, test_sc, test_ret, True,
                      f"test skoru {cur_test:.2f} → {test_sc:.2f}, yeni ayarlar benimsendi")
    return Result(current, train_sc, test_sc, test_ret, False,
                  f"aday test verisinde yeterince iyi değil ({test_sc:.2f}, getiri %{test_ret:.2f}); "
                  "mevcut ayarlar korundu")
