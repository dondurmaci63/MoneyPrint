"""Kendini geliştirme: biriken veriyle strateji ve ayarlarını otomatik iyileştirir.

Yöntem (çok katmanlı ileriye dönük test / walk-forward):
1. Veri zamana göre bölünür: ilk %55 eğitim, kalan %45 üç ayrı test dönemi.
2. Dört stratejiden (rejim takibi, trend, dipten dönüş, kırılım) rastgele ayar adayları eğitim verisinde denenir.
3. En iyi adaylar hiç görmedikleri üç test döneminin her birinde ayrı ayrı denenir.
   Skor = dönemlerin ortalaması - dalgalanma cezası. Tek bir dönemde şans eseri iyi olan elenir.
4. Yeni ayar ancak mevcut ayardan belirgin iyiyse, test dönemlerinin çoğunda mevcut ayarı yeniyorsa, test getirisi pozitifse ve hiçbir test döneminde
   ağır zarar etmiyorsa benimsenir. Bu "geçmişe aşırı uyum" riskini azaltır ama sıfırlamaz.
"""

from __future__ import annotations

import dataclasses
import random
import statistics
from dataclasses import dataclass
from typing import Callable, Sequence

from ..backtest import run_backtest
from ..config import Settings
from ..models import Candle

COMMON = {
    "ema_trend": [50, 100, 150, 200],
    "stop_atr": [1.0, 1.5, 2.0, 2.5, 3.0],
    "take_profit_atr": [1.5, 2.0, 3.0, 4.0, 6.0],
    "trailing_atr": [0.0, 0.0, 1.5, 2.0, 3.0],
}
SPACE = {
    "regime": {"regime_ensemble": [True, True, False], "regime_band": [0.0, 0.01, 0.02, 0.03, 0.05],
               "ema_trend": [100, 150, 200],
               "regime_lengths": ["20,30,50,100", "10,20,50,100", "15,30,60,120", "50,100,150,200"],
               "stop_atr": [4.0, 6.0, 8.0], "take_profit_atr": [1000.0],
               "trailing_atr": [0.0]},
    "trend": {"ema_fast": [5, 8, 10, 12, 15, 20], "ema_slow": [20, 26, 30, 40, 50, 60],
              "rsi_max_entry": [60.0, 65.0, 70.0, 75.0, 80.0]},
    "meanrev": {"bb_period": [14, 20, 30], "bb_k": [1.5, 2.0, 2.5], "rsi_low": [25.0, 30.0, 35.0, 40.0]},
    "breakout": {"donchian": [10, 20, 30, 55], "rsi_max_entry": [65.0, 70.0, 75.0, 85.0]},
}
MIN_TRADES = 3
FOLDS = (0.55, 0.70, 0.85, 1.0)


@dataclass
class Result:
    params: dict
    train_score: float
    test_score: float
    test_return: float
    adopted: bool
    note: str


def score(engine) -> tuple[float, float]:
    """Skor = getiri% - 0.5 * en büyük düşüş%. Çok az işlem cezalandırılır."""
    s = engine.summary()
    ret, dd = s["getiri_yuzde"], s["max_dusus_yuzde"]
    sc = ret - 0.5 * dd
    if s["islem_sayisi"] < MIN_TRADES:
        sc -= 2.0
    return sc, ret


def apply_params(base: Settings, params: dict) -> Settings:
    fields = {f.name for f in dataclasses.fields(Settings)}
    return dataclasses.replace(base, **{k: v for k, v in params.items() if k in fields})


def sample(rng: random.Random, strategy: str | None = None) -> dict:
    name = strategy or rng.choice(list(SPACE))
    while True:
        p = {"strategy_name": name}
        if name != "regime":
            p.update({k: rng.choice(v) for k, v in COMMON.items()})
        p.update({k: rng.choice(v) for k, v in SPACE[name].items()})
        if name == "trend" and not (p["ema_fast"] < p["ema_slow"] <= p["ema_trend"]):
            continue
        return p


def optimize(base: Settings, data: dict[str, Sequence[Candle]], current: dict,
             trials: int = 60, seed: int | None = None,
             progress: Callable[[int, int], None] | None = None, min_candles: int = 300,
             extra: Sequence[dict] = ()) -> Result:
    data = {k: v for k, v in data.items() if len(v) >= min_candles}
    if not data:
        return Result(current, 0, 0, 0, False, f"yeterli veri yok (sembol başına en az {min_candles} mum gerekli)")

    all_ts = sorted({c.close_time for v in data.values() for c in v})
    cuts = [all_ts[min(int(len(all_ts) * f), len(all_ts) - 1)] for f in FOLDS]
    train = {k: [c for c in v if c.close_time < cuts[0]] for k, v in data.items()}

    def train_score(p: dict) -> float:
        return score(run_backtest(apply_params(base, p), train))[0]

    def folds(p: dict) -> tuple[float, float, list[float]]:
        scores, rets = [], []
        for start, end in zip(cuts[:-1], cuts[1:]):
            window = {k: [c for c in v if c.close_time <= end] for k, v in data.items()}
            sc, ret = score(run_backtest(apply_params(base, p), window, start_ts=start))
            scores.append(sc)
            rets.append(ret)
        robust = statistics.mean(scores) - 0.5 * (statistics.pstdev(scores) if len(scores) > 1 else 0)
        return robust, statistics.mean(rets), rets, scores

    rng = random.Random(seed)
    # Her stratejiden en az birkaç aday olsun
    candidates = [current] + list(extra) + [sample(rng, name) for name in SPACE for _ in range(3)]
    candidates += [sample(rng) for _ in range(max(0, trials - len(candidates) + 1))]
    total = len(candidates) + 7
    scored = []
    for i, p in enumerate(candidates):
        scored.append((train_score(p), p))
        if progress:
            progress(i + 1, total)
    scored.sort(key=lambda x: x[0], reverse=True)

    cur_test, _, _, cur_scores = folds(current)
    best = None
    finalists = [(tr, p) for tr, p in scored[:6] if p != current]
    for j, (tr, p) in enumerate(finalists):
        rob, ret, rets, scs = folds(p)
        if best is None or rob > best[1]:
            best = (tr, rob, ret, rets, scs, p)
        if progress:
            progress(len(candidates) + j + 1, total)
    if progress:
        progress(total, total)
    if best is None:
        return Result(current, 0, cur_test, 0, False, "mevcut ayarlar hâlâ en iyisi")

    tr, rob, ret, rets, scs, params = best
    wins = sum(a > b for a, b in zip(scs, cur_scores))
    if rob > cur_test + 1.0 and wins >= 2 and ret > 0 and min(rets) > -5.0:
        return Result(params, tr, rob, ret, True,
                      f"{params['strategy_name']} stratejisi, test skoru {cur_test:.2f} → {rob:.2f}; yeni ayarlar benimsendi")
    return Result(current, tr, rob, ret, False,
                  f"en iyi aday ({params['strategy_name']}) testlerde yeterince iyi değil "
                  f"({rob:.2f}, ort. getiri %{ret:.2f}); mevcut ayarlar korundu")
