import dataclasses
import time

import pytest

from moneyprint.app import market_data, secure, updater
from moneyprint.app.service import Service
from moneyprint.broker import PaperBroker
from moneyprint.config import Settings
from moneyprint.engine import Engine
from moneyprint.models import Candle, Position
from moneyprint.strategy import BreakoutStrategy, MeanReversionStrategy, TrendStrategy, make_strategy
from tests.test_app import synthetic
from tests.test_core import HOUR, make_candles


# --- stratejiler ---------------------------------------------------------------
def test_make_strategy():
    assert isinstance(make_strategy(Settings(strategy_name="meanrev")), MeanReversionStrategy)
    assert isinstance(make_strategy(Settings(strategy_name="breakout")), BreakoutStrategy)
    assert isinstance(make_strategy(Settings(strategy_name="xyz")), TrendStrategy)


def test_meanrev_buys_dip_and_exits_at_mid():
    s = Settings(strategy_name="meanrev", ema_trend=50, rsi_low=40)
    closes = [100 + (i % 2) * 0.5 for i in range(120)] + [97, 95.5]
    st = make_strategy(s)
    sig = st.evaluate(make_candles(closes), in_position=False)
    assert sig.action == "buy" and sig.stop_price < sig.price < sig.take_profit
    back = closes + [100.5]
    assert st.evaluate(make_candles(back), in_position=True).action == "sell"


def test_breakout_buys_new_high():
    s = Settings(strategy_name="breakout", ema_trend=50, donchian=20, rsi_max_entry=99)
    closes = [100 + i * 0.05 + (i % 3) * 0.4 for i in range(150)] + [112]
    assert make_strategy(s).evaluate(make_candles(closes), in_position=False).action == "buy"


# --- korumalar ---------------------------------------------------------------------
def _engine(**kw):
    s = Settings(initial_capital=10_000, **kw)
    return Engine(s, PaperBroker(10_000, 0.001, 0.0))


def _c(t, o, h, l, c):
    return Candle(t * HOUR, o, h, l, c, 1, (t + 1) * HOUR - 1)


def test_trailing_stop_moves_up_only():
    e = _engine(trailing_atr=1.0, atr_period=3)
    e.positions["X"] = Position("X", 1, 100, 95, 1000, 0, 100)
    e.broker.cash -= 100
    cs = [_c(i, 100 + i, 101 + i, 99 + i, 100 + i) for i in range(10)]
    e.on_candles("X", cs)
    stop1 = e.positions["X"].stop_price
    assert stop1 > 100  # kâra geçince stop girişin üstüne çekildi
    cs2 = cs + [_c(10, 109, 109.5, 108.5, 109)]
    e.on_candles("X", cs2)
    assert e.positions["X"].stop_price >= stop1


def test_cooldown_blocks_reentry():
    e = _engine(cooldown_candles=3)
    e.last_exit["X"] = 5 * HOUR
    assert "bekleme" in e._entry_block("X", 6 * HOUR)
    assert e._entry_block("X", 9 * HOUR) == ""


def test_stoploss_guard_pauses():
    e = _engine(stoploss_guard_count=2, stoploss_guard_lookback=10, guard_pause_candles=5)
    e.candle_ms = HOUR
    e.stop_times = [1 * HOUR, 2 * HOUR]
    e._check_protections(10_000, 3 * HOUR)
    assert "koruma" in e._entry_block("Y", 4 * HOUR)
    assert e._entry_block("Y", 9 * HOUR) == ""


def test_kill_switch_on_big_loss():
    e = _engine(kill_drawdown=0.2)
    e._check_protections(7_900, HOUR)
    assert e.killed and "kilit" in e._entry_block("X", 2 * HOUR)


def test_risk_multiplier_and_order_cap():
    from moneyprint.risk import RiskManager
    s = Settings(initial_capital=10_000, risk_per_trade=0.01, max_position_pct=1.0)
    full = RiskManager(s).position_size(10_000, 10_000, 100, 90)
    half = RiskManager(dataclasses.replace(s, risk_multiplier=0.5)).position_size(10_000, 10_000, 100, 90)
    assert half == pytest.approx(full / 2)
    capped = RiskManager(dataclasses.replace(s, max_order_value=300)).position_size(10_000, 10_000, 100, 90)
    assert capped * 100 == pytest.approx(300)


def test_protection_state_roundtrip():
    e = _engine()
    e.killed, e.paused_until, e.last_exit = True, 123, {"X": 5}
    e2 = _engine()
    e2.load_protection_state(e.protection_state())
    assert e2.killed and e2.paused_until == 123 and e2.last_exit == {"X": 5}


# --- piyasa verisi ------------------------------------------------------------------
class R:
    def __init__(self, data, text=""):
        self._d, self.text, self.status_code = data, text, 200

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


def test_fear_greed_parse_and_multiplier():
    class S:
        def get(self, *a, **k):
            return R({"data": [{"value": "82", "value_classification": "Extreme Greed", "timestamp": "200"},
                               {"value": "60", "value_classification": "Greed", "timestamp": "100"}]})

    fg = market_data.fetch_fear_greed(S())
    assert fg["value"] == 82 and fg["label"] == "Aşırı açgözlülük" and fg["history"][0] == (100, 60)
    assert market_data.risk_multiplier(82) == 0.5
    assert market_data.risk_multiplier(50) == 1.0


# --- güvenlik -------------------------------------------------------------------------
def test_secure_passthrough_off_windows():
    assert secure.protect("abc") == "abc" or secure.protect("abc").startswith(secure.PREFIX)
    assert secure.unprotect("plain") == "plain"


def test_updater_rejects_foreign_url():
    with pytest.raises(RuntimeError):
        updater.verify_url("https://evil.example/MoneyPrint.exe")
    updater.verify_url("https://github.com/dondurmaci63/MoneyPrint/releases/download/v1.1.0/MoneyPrint.exe")


def test_updater_hash_file_validation():
    good = "a" * 64

    class S:
        def __init__(self, text):
            self.t = text

        def get(self, *a, **k):
            return R({}, self.t)

    url = "https://github.com/dondurmaci63/MoneyPrint/releases/download/v1.1.0/MoneyPrint.exe.sha256"
    assert updater.expected_hash(url, S(f"{good}  MoneyPrint.exe")) == good
    with pytest.raises(RuntimeError):
        updater.expected_hash(url, S("bozuk"))


def test_file_sha256(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"moneyprint")
    import hashlib
    assert updater.file_sha256(str(p)) == hashlib.sha256(b"moneyprint").hexdigest()


# --- servis: saatlik yenileme, acil durdur, kilit -------------------------------------
def test_refresh_panic_unlock(tmp_path):
    data = {"BTC_TRY": synthetic(800, 1), "ETH_TRY": synthetic(800, 2)}

    class S:
        def get(self, url, *a, **k):
            return R({"data": [{"value": "85", "value_classification": "Extreme Greed", "timestamp": "1"}]})

    svc = Service(str(tmp_path), fetchers={"crypto": lambda s, i: data[s]}, news_session=S())
    svc._build_runners()
    res = svc.refresh_data()
    assert res["candles"] >= 1500 and res["fear_greed"] == 85
    assert svc.runners["crypto"].settings.risk_multiplier == 0.5
    r = svc.runners["crypto"]
    r.tick()
    r.engine.positions["BTC_TRY"] = Position("BTC_TRY", 1, 100, 90, 120, 0, 100)
    r.engine.broker.cash -= 100
    r.engine.killed = True
    r.save()
    assert svc.panic() == 1 and not r.engine.positions
    svc.unlock()
    st = svc.store.read_json("state_crypto_paper.json", {})
    assert st["protections"]["killed"] is False
    assert svc.state()["fear_greed"]["value"] == 85
