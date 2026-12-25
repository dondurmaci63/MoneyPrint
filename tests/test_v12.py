"""1.2: yalnızca Binance TR kripto, rejim stratejisi, 5 yıllık veri seti, geçmiş test, kurulum ile güncelleme."""

import random

import pytest

from moneyprint.app import updater
from moneyprint.config import Settings
from moneyprint.models import Candle
from moneyprint.risk import RiskManager
from moneyprint.strategy import make_strategy

H = 3_600_000
DAY = 24 * H


def daily(closes, start=1_600_000_000_000 // DAY * DAY):
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        out.append(Candle(start + i * DAY, prev, max(prev, c) * 1.01, min(prev, c) * 0.99, c, 1.0,
                          start + (i + 1) * DAY - 1))
        prev = c
    return out


def cycle(n=900, seed=1):
    """Yükseliş, sert düşüş, yükseliş: rejim stratejisinin düşüşte nakde geçmesi beklenir."""
    rng = random.Random(seed)
    p, out = 100.0, []
    for i in range(n):
        drift = 0.004 if i < 350 else (-0.006 if i < 550 else 0.004)
        p *= 1 + drift + rng.gauss(0, 0.01)
        out.append(p)
    return daily(out)


def test_regime_ensemble_votes():
    st = make_strategy(Settings(strategy_name="regime", regime_ensemble=True))
    up = daily([100 * 1.01 ** i for i in range(260)])
    d = st.prepare(up)
    assert st.at(d, 259, False).action == "buy"
    assert st.at(d, 259, True).action == "hold"
    down = daily([100 * 0.99 ** i for i in range(260)])
    d = st.prepare(down)
    assert st.at(d, 259, False).action == "hold"
    assert st.at(d, 259, True).action == "sell"
    assert st.warmup == 202


def test_stop_never_below_zero():
    st = make_strategy(Settings(strategy_name="regime", stop_atr=1000.0))
    d = st.prepare(daily([100 * 1.01 ** i for i in range(260)]))
    sig = st.at(d, 259, False)
    assert sig.action == "buy" and sig.stop_price > 0


def test_allocation_sizing():
    s = Settings(strategy_name="regime", max_position_pct=0.5, initial_capital=1000, fee_rate=0.001)
    rm = RiskManager(s)
    qty = rm.position_size(equity=1000, cash=1000, price=10, stop_price=1)
    assert qty * 10 == pytest.approx(500, rel=0.01)
    s2 = Settings(strategy_name="regime", max_position_pct=0.5, max_order_value=100)
    assert RiskManager(s2).position_size(equity=1000, cash=1000, price=10, stop_price=1) * 10 <= 100.01


def test_updater_uses_setup_installer():
    assert updater.ASSET_NAME == "MoneyPrint-Setup.exe"
    assert updater.HASH_NAME == "MoneyPrint-Setup.exe.sha256"
    with pytest.raises(RuntimeError):
        updater.verify_url("https://github.com/someone/else/releases/download/v1/MoneyPrint-Setup.exe")
