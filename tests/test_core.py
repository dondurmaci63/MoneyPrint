import hashlib
import hmac
import math
import random

import pytest

from moneyprint.backtest import run_backtest
from moneyprint.broker import LiveBroker, PaperBroker
from moneyprint.config import Settings
from moneyprint.engine import Engine
from moneyprint.exchange.binance_tr import BinanceTRClient, BinanceTRError
from moneyprint.indicators import atr, ema, rsi
from moneyprint.models import Candle
from moneyprint.risk import RiskManager
from moneyprint.state import load_state, save_state
from moneyprint.models import Position

HOUR = 3_600_000


def make_candles(closes, start=1_700_000_000_000):
    out = []
    prev = closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append(Candle(start + i * HOUR, o, max(o, c) * 1.002, min(o, c) * 0.998, c, 1.0,
                          start + (i + 1) * HOUR - 1))
        prev = c
    return out


# --- indicators -----------------------------------------------------------
def test_ema_matches_manual():
    vals = [1, 2, 3, 4, 5, 6]
    e = ema(vals, 3)
    assert e[:2] == [None, None]
    assert e[2] == pytest.approx(2.0)
    assert e[3] == pytest.approx(3.0)  # 4*0.5 + 2*0.5


def test_rsi_extremes():
    up = rsi(list(range(1, 30)), 14)
    assert up[-1] == 100.0
    down = rsi(list(range(30, 1, -1)), 14)
    assert down[-1] == pytest.approx(0.0)


def test_atr_positive():
    c = make_candles([100 + i for i in range(30)])
    a = atr(c, 14)
    assert a[13] is None and a[14] > 0


# --- risk -----------------------------------------------------------------
def test_reinvest_only_part_of_profit():
    rm = RiskManager(Settings(initial_capital=10_000, reinvest_ratio=0.5))
    assert rm.trading_capital(12_000) == pytest.approx(11_000)
    assert rm.reserved_profit(12_000) == pytest.approx(1_000)
    assert rm.trading_capital(8_000) == pytest.approx(8_000)


def test_position_size_respects_risk_and_cap():
    s = Settings(initial_capital=10_000, risk_per_trade=0.01, max_position_pct=0.25)
    rm = RiskManager(s)
    # risk 100 TL, stop mesafesi 10 -> 10 adet = 1000 TL (cap 2500 altında)
    assert rm.position_size(10_000, 10_000, 100, 90) == pytest.approx(10)
    # dar stop -> cap devreye girer: 2500 / 100 = 25 adet
    assert rm.position_size(10_000, 10_000, 100, 99.9) == pytest.approx(25)
    assert rm.position_size(10_000, 10_000, 100, 101) == 0


def test_daily_loss_limit_halts_and_resets():
    rm = RiskManager(Settings(daily_loss_limit=0.03))
    day1 = 1_700_000_000_000
    rm.update_day(10_000, day1)
    rm.update_day(9_600, day1 + HOUR)
    assert rm.can_open(0)[0] is False
    rm.update_day(9_600, day1 + 25 * HOUR)
    assert rm.can_open(0)[0] is True


# --- engine / backtest ----------------------------------------------------
def test_stop_loss_closes_position():
    s = Settings(initial_capital=10_000)
    eng = Engine(s, PaperBroker(10_000, 0.001, 0.0))
    eng.positions["BTC_TRY"] = Position("BTC_TRY", 1.0, 100, 95, 120, 0, 100.1)
    eng.broker.cash -= 100.1
    c = Candle(0, 99, 100, 90, 92, 1, HOUR)
    eng.on_candles("BTC_TRY", [c])
    assert "BTC_TRY" not in eng.positions
    t = eng.trades[0]
    assert t.reason == "stop-loss" and t.exit_price == 95
    assert t.pnl == pytest.approx(95 * 0.999 - 100.1)


def test_backtest_runs_and_trades():
    random.seed(1)
    closes, p = [], 100.0
    for i in range(1500):
        p *= 1 + 0.0005 + 0.004 * math.sin(i / 25) + random.gauss(0, 0.004)
        closes.append(p)
    s = Settings(initial_capital=10_000)
    eng = run_backtest(s, {"BTC_TRY": make_candles(closes)})
    summary = eng.summary()
    assert summary["islem_sayisi"] > 0
    assert not eng.positions
    assert summary["son_deger"] == pytest.approx(eng.broker.cash)
    # hiçbir işlem sermayenin %25'inden büyük olamaz (kâr payı dahil üst sınır)
    for t in eng.trades:
        assert t.qty * t.entry_price <= 0.25 * 2 * s.initial_capital


def test_state_roundtrip(tmp_path):
    path = tmp_path / "s.json"
    pos = {"BTC_TRY": Position("BTC_TRY", 0.1, 100, 90, 120, 5, 10.01)}
    save_state(str(path), pos, 1234.5)
    loaded, cash = load_state(str(path))
    assert loaded == pos and cash == 1234.5


# --- exchange client --------------------------------------------------------
class FakeResp:
    def __init__(self, payload, status=200):
        self._p, self.status_code = payload, status

    def json(self):
        return self._p


class FakeSession:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(("GET", url, params, headers))
        return FakeResp(self.payload)

    def request(self, method, url, data=None, headers=None, timeout=None):
        self.calls.append((method, url, data, headers))
        return FakeResp(self.payload)


def test_klines_parsing_and_symbol_format():
    row = [1, "10", "12", "9", "11", "5", 2, "55", 3, "1", "1", "0"]
    sess = FakeSession({"code": 0, "msg": "success", "data": [row]})
    c = BinanceTRClient(session=sess).klines("BTC_TRY", "1h", limit=5000)
    assert c[0].close == 11.0 and c[0].close_time == 2
    _, url, params, _ = sess.calls[0]
    assert params["symbol"] == "BTCTRY" and params["limit"] == 1000


def test_signed_order_signature():
    sess = FakeSession({"code": 0, "msg": "success", "data": {"orderId": "4"}})
    client = BinanceTRClient("key", "secret", session=sess)
    res = client.market_buy("BTC_TRY", 150)
    assert res["orderId"] == "4"
    method, url, data, headers = sess.calls[0]
    assert method == "POST" and url.endswith("/open/v1/orders")
    assert headers["X-MBX-APIKEY"] == "key"
    assert data["side"] == 0 and data["type"] == 2 and data["quoteOrderQty"] == "150.00"
    sig = data.pop("signature")
    from urllib.parse import urlencode
    expected = hmac.new(b"secret", urlencode(data).encode(), hashlib.sha256).hexdigest()
    assert sig == expected


def test_api_error_raises():
    sess = FakeSession({"code": 3210, "msg": "insufficient balance"})
    with pytest.raises(BinanceTRError, match="insufficient"):
        BinanceTRClient("k", "s", session=sess).balances()


def test_round_qty_uses_step_size():
    client = BinanceTRClient()
    client._symbols = {"BTC_TRY": {"symbol": "BTC_TRY",
                                   "filters": [{"filterType": "LOT_SIZE", "stepSize": "0.0001"}]}}
    assert client.round_qty("BTC_TRY", 0.123456) == "0.1234"


def test_live_broker_uses_own_budget_not_whole_account():
    class Client:
        def balances(self):
            return {"TRY": (1_000_000.0, 0.0)}

    broker = LiveBroker(Client(), budget=5_000)
    assert broker.cash == 5_000


def test_live_mode_requires_confirmation():
    assert Settings(mode="live").is_live is False
    assert Settings(mode="live", live_confirm="EVET").is_live is True


def test_bot_run_once_paper(tmp_path, monkeypatch):
    import moneyprint.bot as bot

    closes = [100 + i * 0.1 for i in range(300)]
    candles = make_candles(closes)

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def klines(self, symbol, interval, limit=400):
            return candles

        def sync_time(self):
            pass

    msgs = []
    monkeypatch.setattr(bot, "BinanceTRClient", FakeClient)
    monkeypatch.setattr(bot, "TelegramNotifier", lambda *a, **k: msgs.append)
    state = tmp_path / "state.json"
    bot.run(Settings(symbols=["BTC_TRY"]), state_path=str(state), once=True)
    assert state.exists()
    assert any("PAPER" in m for m in msgs) and any("Günlük rapor" in m for m in msgs)
    assert not any("hata" in m for m in msgs)


def test_bot_refuses_live_without_confirmation(tmp_path):
    import moneyprint.bot as bot
    with pytest.raises(SystemExit):
        bot.run(Settings(mode="live"), state_path=str(tmp_path / "s.json"), once=True)


def test_restricted_location_response_raises():
    sess = FakeSession({"code": 0, "msg": "Service unavailable from a restricted location"})
    with pytest.raises(BinanceTRError, match="restricted"):
        BinanceTRClient(session=sess).klines("BTC_TRY")


def test_server_time_reads_top_level_timestamp():
    sess = FakeSession({"code": 0, "msg": "Success", "data": None, "timestamp": 1797781514521})
    assert BinanceTRClient(session=sess).server_time() == 1797781514521


def test_symbols_list_and_step_size_from_real_shape():
    sess = FakeSession({"code": 0, "msg": "Success", "data": {"list": [
        {"symbol": "BTC_TRY", "filters": [{"filterType": "LOT_SIZE", "minQty": "0.00001",
                                           "stepSize": "0.00001"}]}]}})
    client = BinanceTRClient(session=sess)
    assert client.round_qty("BTC_TRY", 0.0123456) == "0.01234"
