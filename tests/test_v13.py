"""1.3: ayar göçü, en iyi ayarlar sihirbazı, USDT nakit, öğrenme modu, rapor dosyaları, canlı emir kuralları."""


import pytest

from moneyprint.broker import LiveBroker, PaperBroker
from moneyprint.config import Settings
from moneyprint.engine import Engine
from moneyprint.exchange import BinanceTRClient
from tests.test_v12 import daily


# --- nakit ---------------------------------------------------------------------
def test_full_allocation_is_not_rejected():
    s = Settings(strategy_name="regime", max_position_pct=0.5, max_open_positions=2, initial_capital=1000)
    e = Engine(s, PaperBroker(1000, s.fee_rate))
    for sym in ("A_TRY", "B_TRY"):
        cs = daily([100 * 1.01 ** i for i in range(260)])
        e.on_candles(sym, cs)
    assert set(e.positions) == {"A_TRY", "B_TRY"}


def test_idle_cash_moves_to_usdt_and_back():
    e = Engine(Settings(initial_capital=1000, cash_usdt=True), PaperBroker(1000, 0.001))
    e.on_cash_price(1, 40.0)
    assert e.usdt_qty > 0 and e.broker.cash < 30
    assert e.equity() == pytest.approx(1000, rel=0.005)
    before = e.usdt_qty
    e.on_cash_price(2, 40.0)
    assert e.usdt_qty == before  # her turda tekrar tekrar komisyon ödemez
    e.on_cash_price(3, 80.0)
    assert e.equity() > 1900
    e.unpark_cash(500)
    assert e.broker.cash >= 500
    e.unpark_cash(float("inf"))
    assert e.usdt_qty == 0


# --- canlı emir kuralları -----------------------------------------------------------
def test_live_buy_below_min_notional_is_skipped():
    c = BinanceTRClient("k", "s")
    c._symbols = {"BTC_TRY": {"symbol": "BTC_TRY", "filters": [{"filterType": "MIN_NOTIONAL", "minNotional": "100"}]}}
    assert c.min_notional("BTC_TRY") == 100 and c.min_notional("YOK_TRY") == 0
    c.balances = lambda: {"TRY": (1000.0, 0.0)}
    c.market_buy = lambda *a: pytest.fail("emir gönderilmemeliydi")
    assert LiveBroker(c, 1000).buy("BTC_TRY", 1, 50) is None
