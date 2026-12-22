"""1.3: ayar göçü, en iyi ayarlar sihirbazı, USDT nakit, öğrenme modu, rapor dosyaları, canlı emir kuralları."""

import csv
import dataclasses

import pytest

from moneyprint.app import history_test, optimizer, wizard
from moneyprint.app.service import Service
from moneyprint.app.settings import DEFAULTS, engine_settings, strategy_params, validate, warnings
from moneyprint.backtest import run_backtest
from moneyprint.broker import LiveBroker, PaperBroker
from moneyprint.config import Settings
from moneyprint.engine import CASH_SYMBOL, Engine
from moneyprint.exchange import BinanceTRClient
from tests.test_v12 import cycle, daily

OLD = {  # 1.0'dan kalan gerçek ayar dosyasının biçimi
    "crypto": {"symbols": ["BTC_TRY", "ETH_TRY"], "interval": "1h", "budget": 10000.0},
    "strategy": {"strategy_name": "regime", "stop_atr": 2.0, "take_profit_atr": 3.0},
    "risk": {"reinvest_ratio": 0.5}, "optimized": {"crypto": {"ema_fast": 8}, "stock": {}},
}


def market(n=900):
    data = {s: cycle(n, seed=i) for i, s in enumerate(DEFAULTS["crypto"]["symbols"])}
    data[CASH_SYMBOL] = daily([10 * 1.001 ** i for i in range(n)])
    return data


def base(**kw):
    return dataclasses.replace(engine_settings(validate({}), {}, "crypto"), **kw)


# --- ayarlar -------------------------------------------------------------------
def test_old_settings_migrate_but_budget_stays():
    app = validate(OLD)
    assert app["crypto"]["interval"] == "1d" and app["crypto"]["symbols"] == DEFAULTS["crypto"]["symbols"]
    assert app["strategy"] == DEFAULTS["strategy"] and app["optimized"] == {"crypto": {}}
    assert app["crypto"]["budget"] == 10000.0 and app["risk"]["reinvest_ratio"] == 0.5
    assert warnings(app) == []


def test_new_settings_are_not_migrated_and_warn():
    app = validate({"crypto": {"interval": "1d"}})
    app["crypto"].update(interval="1h", symbols=["BTC_TRY"])
    app["strategy"]["take_profit_atr"] = 3.0
    app = validate(app)
    assert app["crypto"]["interval"] == "1h"  # kullanıcının bilerek yaptığı seçim korunur
    assert len(warnings(app)) == 3


@pytest.mark.parametrize("bad", ["", "abc", "20", "0,1"])
def test_bad_regime_lengths_fall_back(bad):
    app = validate({"settings_version": 3, "strategy": {"regime_lengths": bad}})
    assert app["strategy"]["regime_lengths"] == DEFAULTS["strategy"]["regime_lengths"]


# --- nakit ---------------------------------------------------------------------
def test_full_allocation_is_not_rejected():
    s = Settings(strategy_name="regime", max_position_pct=0.5, max_open_positions=2, initial_capital=1000)
    e = Engine(s, PaperBroker(1000, s.fee_rate))
    for sym in ("A_TRY", "B_TRY"):
        cs = daily([100 * 1.01 ** i for i in range(260)])
        e.on_candles(sym, cs)
    assert set(e.positions) == {"A_TRY", "B_TRY"}


def test_idle_cash_moves_to_usdt_and_back():
    e = Engine(base(initial_capital=1000), PaperBroker(1000, 0.001))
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


def test_backtest_usdt_cash_helps_when_lira_falls():
    data = market()
    with_usdt = history_test.run(base(cash_usdt=True), data)
    without = history_test.run(base(cash_usdt=False), data)
    assert with_usdt["getiri"] > without["getiri"]
    assert CASH_SYMBOL not in with_usdt["semboller"]


# --- geçmiş test ----------------------------------------------------------------
def test_history_curves_compare_and_kill():
    data = market()
    r = history_test.run(base(), data)
    assert r["al_tut_egri"][-1][0] == r["egri"][-1][0]
    assert {c["strateji"] for c in history_test.compare(base(), data)} == {"regime", "trend", "meanrev", "breakout"}
    crash = data["BTC_TRY"][345].close_time  # düşüş başlarken giren bot kilide takılır
    assert history_test.run(base(kill_drawdown=0.01), data, start_ts=crash)["kilit"]
    late = history_test.run(base(), data, start_year=2022)
    assert late["baslangic"].startswith("2022")


# --- sihirbaz --------------------------------------------------------------------
def test_wizard_respects_drawdown_limit_and_mode():
    app = validate({"mode": "live"})
    r = wizard.recommend(app, {"goal": "buyume", "max_drawdown": 0.5, "budget": 5000, "reinvest": 0.5}, market())
    assert r["chosen"]["max_dusus"] <= 50 and len(r["results"]) == 9
    s = r["settings"]
    assert s["crypto"]["budget"] == 5000 and s["risk"]["reinvest_ratio"] == 0.5 and s["mode"] == "live"
    assert warnings(s) == [] or r["chosen"]["pariteler"] != "6 büyük coin"


def test_wizard_without_data_uses_fallback():
    r = wizard.recommend(validate({}), {"goal": "koruma"}, {})
    assert r["results"] == [] and r["settings"]["risk"]["exposure"] == 0.5


# --- raporlar -----------------------------------------------------------------------
def test_service_reports(tmp_path):
    data = market()
    svc = Service(str(tmp_path), fetchers={"crypto": lambda s, i: data[s]})
    svc.save_settings({"news": {"enabled": False}, "auto_optimize": False,
                       "protections": {"fear_greed": False}})
    svc.refresh_data = lambda: {}
    for s, cs in data.items():
        svc.store.save_candles("crypto", s, "1d", cs)
    svc.shutdown()
    svc._history_test()
    assert svc.last_test["karsilastirma"], svc.test_status
    res = svc.best_settings({"goal": "dengeli", "max_drawdown": 0.5, "budget": 2000}, apply=True)
    assert res["chosen"] and svc.app["crypto"]["budget"] == 2000 and svc.app["mode"] == "paper"
    names = [p.name for p in (tmp_path / "reports" / "testler").iterdir()]
    assert any("gecmis_test" in n for n in names) and any("en_iyi_ayarlar" in n for n in names)
    assert (tmp_path / "reports" / "gecmis_test_gunlugu.csv").exists()


def test_usdt_cash_survives_restart(tmp_path):
    data = {k: v[:540] for k, v in market().items()}  # düşüş ortası: bot nakitte bekler
    svc = Service(str(tmp_path), fetchers={"crypto": lambda s, i: data[s]})
    svc._build_runners()
    r = svc.runners["crypto"]
    r.tick()
    qty, eq = r.engine.usdt_qty, r.engine.equity()
    assert qty > 0 and r.snapshot()["usdt"] > 0
    svc._build_runners()
    assert svc.runners["crypto"].engine.usdt_qty == qty
    svc.runners["crypto"].tick()
    assert svc.runners["crypto"].engine.equity() == pytest.approx(eq, rel=0.01)
    svc.runners["crypto"].close_all()
    assert svc.runners["crypto"].engine.usdt_qty == 0


def test_trades_are_exported_with_slippage(tmp_path):
    svc = Service(str(tmp_path), fetchers={"crypto": lambda s, i: []})
    svc.store.add_trade("crypto", "live", {"ts": 1_700_000_000_000, "symbol": "BTC_TRY", "side": "buy", "price": 101.0,
                                          "signal_price": 100.0, "qty": 1, "pnl": 0, "reason": "x"})
    with open(tmp_path / "reports" / "islemler.csv", encoding="utf-8-sig") as f:
        assert float(next(csv.DictReader(f))["sapma_yuzde"]) == pytest.approx(1.0)


# --- canlı emir kuralları -----------------------------------------------------------
def test_live_buy_below_min_notional_is_skipped():
    c = BinanceTRClient("k", "s")
    c._symbols = {"BTC_TRY": {"symbol": "BTC_TRY", "filters": [{"filterType": "MIN_NOTIONAL", "minNotional": "100"}]}}
    assert c.min_notional("BTC_TRY") == 100 and c.min_notional("YOK_TRY") == 0
    c.balances = lambda: {"TRY": (1000.0, 0.0)}
    c.market_buy = lambda *a: pytest.fail("emir gönderilmemeliydi")
    assert LiveBroker(c, 1000).buy("BTC_TRY", 1, 50) is None


def test_optimizer_accepts_extra_candidates():
    extra = {**DEFAULTS["strategy"], "regime_lengths": "10,20,50,100"}
    res = optimizer.optimize(base(), market(), strategy_params(validate({}), "crypto"), trials=3, seed=1, extra=[extra])
    assert res.params
    assert run_backtest(optimizer.apply_params(base(), extra), market()).trades
