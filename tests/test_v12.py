"""1.2: yalnızca Binance TR kripto, rejim stratejisi, 5 yıllık veri seti, geçmiş test, kurulum ile güncelleme."""

import io
import json
import random
import zipfile

import pytest

from moneyprint import __version__
from moneyprint.app import dataset, history_test, optimizer, updater
from moneyprint.app.service import Service
from moneyprint.app.settings import DEFAULTS, engine_settings, validate
from moneyprint.backtest import run_backtest
from moneyprint.config import Settings
from moneyprint.models import Candle
from moneyprint.risk import RiskManager
from moneyprint.strategy import STRATEGY_NAMES, make_strategy
from tests.test_core import make_candles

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


def test_version_and_crypto_only_defaults():
    assert __version__.startswith("1.3.")
    app = validate({})
    assert app["market"] == "crypto"
    assert app["strategy"]["strategy_name"] == "regime"
    assert app["crypto"]["interval"] == "1d"
    assert all(s.endswith("_TRY") for s in app["crypto"]["symbols"])
    assert "regime" in STRATEGY_NAMES


def test_regime_engine_settings_split_capital_equally():
    app = validate({"crypto": {"symbols": ["BTC_TRY", "ETH_TRY", "SOL_TRY", "XRP_TRY"]}})
    s = engine_settings(app, {}, "crypto")
    assert s.strategy_name == "regime" and s.regime_ensemble
    assert s.max_position_pct == pytest.approx(0.25)
    assert s.max_open_positions == 4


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


def test_regime_backtest_exits_in_crash():
    data = {"A_TRY": cycle(seed=1), "B_TRY": cycle(seed=2)}
    s = Settings(strategy_name="regime", regime_ensemble=True, stop_atr=6.0, take_profit_atr=1000.0,
                 max_position_pct=0.5, max_open_positions=2)
    res = history_test.run(s, data)
    assert res["islem"] >= 2
    assert res["max_dusus"] < res["al_tut_dusus"]  # düşüşte nakde geçtiği için daha az kayıp
    assert res["yillik"] and res["egri"]
    e = run_backtest(s, data)
    assert e.summary()["islem_sayisi"] >= 2


def test_buy_and_hold():
    data = {"A": daily([100, 50, 200]), "B": daily([100, 100, 100])}
    ret, dd = history_test.buy_and_hold(data, 0)
    assert ret == pytest.approx(50.0)
    assert dd == pytest.approx(25.0)


def test_parse_rows_milli_and_micro():
    milli = "1700000000000,1,2,0.5,1.5,10,1700003599999,0,0,0,0,0\n"
    micro = "1735689600000000,1,2,0.5,1.5,10,1735693199999999,0,0,0,0,0\n"
    a, b = dataset.parse_rows(milli)[0], dataset.parse_rows(micro)[0]
    assert a.open_time == 1700000000000 and a.close == 1.5
    assert b.open_time == 1735689600000 and b.close_time == 1735693199999
    assert dataset.parse_rows("open_time,open\n") == []


def test_aggregate_daily_skips_partial_last_day():
    start = 1_700_000_000_000 // DAY * DAY
    hours = make_candles([100 + i for i in range(24 * 2 + 5)], start=start)
    days = dataset.aggregate_daily(hours)
    assert len(days) == 2
    assert days[0].open == hours[0].open and days[0].close == hours[23].close
    assert days[0].high == max(c.high for c in hours[:24])
    assert days[1].open_time == start + DAY


def test_months_back():
    import calendar
    now = calendar.timegm((2026, 3, 15, 0, 0, 0))
    assert dataset.months_back(3, now) == ["2025-12", "2026-01", "2026-02"]


class ZipSess:
    def __init__(self):
        self.calls = 0

    def get(self, url, timeout=0):
        self.calls += 1

        class R:
            pass

        r = R()
        name = url.rsplit("/", 1)[-1].replace(".zip", ".csv")
        mon = name.rsplit("-", 2)[-2:]
        y, m = int(mon[0]), int(mon[1].split(".")[0])
        import calendar
        t0 = calendar.timegm((y, m, 1, 0, 0, 0)) * 1000
        rows = "".join(f"{t0 + i * H},1,2,0.5,{1 + i},5,{t0 + (i + 1) * H - 1},0,0,0,0,0\n" for i in range(48))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(name, rows)
        r.status_code, r.content = 200, buf.getvalue()
        return r


def test_dataset_download_writes_folder_and_skips_existing(tmp_path):
    sess = ZipSess()
    out = dataset.download(str(tmp_path), ["BTC_TRY"], months=2, session=sess)
    assert len(out["BTC_TRY"]) == 96
    files = sorted(p.name for p in (tmp_path / "veri_seti" / "BTCTRY").iterdir())
    assert len(files) == 2 and files[0].startswith("BTCTRY-1h-")
    dataset.download(str(tmp_path), ["BTC_TRY"], months=2, session=sess)
    assert sess.calls == 2  # ikinci sefer indirmez


def test_service_dataset_and_history_test(tmp_path):
    svc = Service(str(tmp_path), fetchers={"crypto": lambda s, i: []}, dataset_session=ZipSess())
    svc.save_settings({"crypto": {"symbols": ["BTC_TRY"]}})
    svc.dataset_status["running"] = True
    svc._sync_dataset()
    assert svc.dataset_status["last"] > 0 and not svc.dataset_status["running"]
    assert svc.store.load_candles("crypto", "BTC_TRY", "1h", 10_000)
    assert svc.store.load_candles("crypto", "BTC_TRY", "1d", 10_000)
    assert (tmp_path / "veri_seti_durum.json").exists()
    # gerçekçi bir günlük seri ile geçmiş test
    svc.store.save_candles("crypto", "BTC_TRY", "1d", cycle())
    svc._history_test()
    assert "getiri" in svc.last_test, svc.test_status
    saved = json.loads((tmp_path / "reports" / "gecmis_test.json").read_text(encoding="utf-8"))
    assert saved["semboller"] == ["BTC_TRY"]
    st = svc.state()
    assert st["history_test"]["strateji"] == "regime" and "dataset" in st


def test_history_test_needs_data():
    with pytest.raises(ValueError):
        history_test.run(Settings(), {"X": daily([1, 2, 3])})


def test_optimizer_regime_candidates():
    rng = random.Random(1)
    p = optimizer.sample(rng, "regime")
    assert p["strategy_name"] == "regime" and p["take_profit_atr"] >= 50 and "ema_fast" not in p
    data = {"A_TRY": cycle(seed=3), "B_TRY": cycle(seed=4)}
    base = Settings(strategy_name="regime", max_position_pct=0.5, max_open_positions=2)
    cur = dict(DEFAULTS["strategy"])
    res = optimizer.optimize(base, data, cur, trials=10, seed=2, min_candles=300)
    assert res.params["strategy_name"] in STRATEGY_NAMES
    if not res.adopted:
        assert res.params == cur


def test_updater_uses_setup_installer():
    assert updater.ASSET_NAME == "MoneyPrint-Setup.exe"
    assert updater.HASH_NAME == "MoneyPrint-Setup.exe.sha256"
    with pytest.raises(RuntimeError):
        updater.verify_url("https://github.com/someone/else/releases/download/v1/MoneyPrint-Setup.exe")


def test_no_stock_or_midas_left():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1] / "moneyprint"
    text = "".join(p.read_text(encoding="utf-8").lower() for p in root.rglob("*")
                   if p.suffix in (".py", ".js", ".html"))
    for word in ("midas", "bist", "thyao", "yfinance"):
        assert word not in text, word


def test_js_api_exposes_only_methods(tmp_path):
    """pywebview js_api nesnesini özyinelemeli tarar; pencere ya da servis açık alan olursa
    Windows'ta arayüz kilitlenir (1.2.0'daki "yanıt vermiyor" hatası)."""
    import inspect

    from moneyprint.app.api import Api

    api = Api(str(tmp_path))
    api._window = object()
    public = [n for n in dir(api) if not n.startswith("_")]
    assert public and all(inspect.ismethod(getattr(api, n)) for n in public), public
    assert {"state", "start", "stop", "sync_dataset", "run_history_test"} <= set(public)
    api._service.store.close()
