import math
import random
import time

import pytest

from moneyprint.app import news as newsmod
from moneyprint.app import optimizer, updater
from moneyprint.app.service import Service
from moneyprint.app.settings import DEFAULTS, engine_settings, strategy_params, validate
from moneyprint.app.storage import DataStore
from moneyprint.config import Settings
from tests.test_core import make_candles


def synthetic(n=1200, seed=1, drift=0.0005):
    rng = random.Random(seed)
    closes, p = [], 100.0
    for i in range(n):
        p *= 1 + drift + 0.004 * math.sin(i / 25) + rng.gauss(0, 0.004)
        closes.append(p)
    now_ms = int(time.time() * 1000)
    start = now_ms - (n + 1) * 3_600_000
    return make_candles(closes, start=start)


# --- ayarlar -----------------------------------------------------------------
def test_validate_clamps_and_defaults():
    s = validate({"market": "xyz", "risk": {"risk_per_trade": 0.5, "reinvest_ratio": 3},
                  "crypto": {"symbols": [" btc_try ", ""]}})
    assert s["market"] == "crypto"
    assert s["risk"]["risk_per_trade"] == 0.05
    assert s["risk"]["reinvest_ratio"] == 1.0
    assert s["crypto"]["symbols"] == ["BTC_TRY"]
    assert s["news"]["rss"]  # varsayılanlar korunur


def test_optimized_params_used_only_when_auto():
    app = validate({"settings_version": 3, "optimized": {"crypto": {"ema_fast": 8}}})
    assert strategy_params(app, "crypto")["ema_fast"] == 8
    app["auto_optimize"] = False
    assert strategy_params(app, "crypto")["ema_fast"] == DEFAULTS["strategy"]["ema_fast"]


def test_crypto_only_and_try_pairs():
    app = validate({"mode": "live", "market": "both", "stock": {"symbols": ["THYAO"]}})
    assert app["market"] == "crypto" and "stock" not in app
    assert engine_settings(app, {}, "crypto", None).is_live
    assert all(x.endswith("_TRY") for x in DEFAULTS["crypto"]["symbols"])
    with pytest.raises(ValueError):
        validate({"crypto": {"symbols": ["BTC_USDT"]}})  # Binance TR'de USDT paritesi yok


# --- haberler ------------------------------------------------------------------
def test_sentiment_tr_en():
    assert newsmod.score_text("Bitcoin surges to record high as ETF inflows jump") > 0.5
    assert newsmod.score_text("Borsa sert düşüş yaşadı, satış baskısı sürüyor") < -0.5
    assert newsmod.score_text("Toplantı yarın yapılacak") == 0


def test_detect_assets_avoids_false_positive():
    assert "BTC" in newsmod.detect_assets("Bitcoin rallies")
    assert "SOL" not in newsmod.detect_assets("Sol şeritte kaza", ["SOL_TRY"])
    assert "#crypto" in newsmod.detect_assets("Kripto piyasası güne yükselişle başladı")
    assert "#stock" not in newsmod.detect_assets("Borsa İstanbul güne yükselişle başladı")


def test_asset_sentiment_decay_and_market_weight():
    now = time.time()
    news = [
        {"assets": "BTC", "score": -1.0, "published": now - 48 * 3600},
        {"assets": "BTC", "score": 1.0, "published": now},
        {"assets": "#crypto", "score": -1.0, "published": now},
    ]
    s = newsmod.asset_sentiment(news, "BTC_TRY", "crypto", now=now)
    assert 0.2 < s < 0.4  # yeni olumlu haber, eski olumsuzdan ve genel haberden ağır basar


class Resp:
    def __init__(self, content=b"", text="", status=200):
        self.content, self.text, self.status_code = content, text, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Test Feed</title>
<item><title>Bitcoin surges after ETF approval</title><link>https://x.test/1</link>
<pubDate>Sun, 20 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Exchange hacked, prices crash</title><link>https://x.test/2</link></item>
</channel></rss>"""

TG = """<div class="tgme_widget_message_text js-message_text" dir="auto">Bitcoin yükseliş rekor!</div>
<a class="tgme_widget_message_date"><time datetime="2026-12-20T10:00:00+00:00" class="time">10:00</time></a>"""


class Sess:
    def get(self, url, headers=None, timeout=None):
        if "t.me" in url:
            return Resp(text=TG)
        if "bad" in url:
            return Resp(status=500)
        return Resp(content=RSS)


def test_collect_all_rss_youtube_telegram_and_errors():
    cfg = {"rss": ["https://ok.test/rss", "https://bad.test/rss"], "youtube_channels": ["UCabc"],
           "telegram_channels": ["@kanal"]}
    items, errors = newsmod.collect_all(cfg, ["BTC_TRY"], Sess())
    kinds = {i["kind"] for i in items}
    assert kinds == {"web", "youtube", "telegram"}
    assert len(errors) == 1 and "bad.test" in errors[0]
    tg = [i for i in items if i["kind"] == "telegram"][0]
    assert tg["score"] > 0 and "BTC" in tg["assets"]


# --- depolama ------------------------------------------------------------------
def test_storage_roundtrip(tmp_path):
    st = DataStore(str(tmp_path))
    c = synthetic(50)
    st.save_candles("crypto", "BTC_TRY", "1h", c)
    st.save_candles("crypto", "BTC_TRY", "1h", c)  # tekrar yazınca çoğalmaz
    assert st.load_candles("crypto", "BTC_TRY", "1h") == c
    assert st.save_news([{"id": "a", "source": "s", "kind": "web", "title": "t", "published": 1, "score": 0.5,
                          "assets": ["BTC"]}]) == 1
    assert st.save_news([{"id": "a", "source": "s", "kind": "web", "title": "t", "published": 1, "score": 0.5,
                          "assets": ["BTC"]}]) == 0


# --- optimizasyon ----------------------------------------------------------------
def test_optimizer_returns_valid_params():
    data = {"X": synthetic(1500)}
    cur = dict(DEFAULTS["strategy"])
    res = optimizer.optimize(Settings(), data, cur, trials=12, seed=3)
    assert res.params.get("strategy_name") in ("regime", "trend", "meanrev", "breakout")
    if res.params["strategy_name"] == "trend":
        assert res.params["ema_fast"] < res.params["ema_slow"]
    if not res.adopted:
        assert res.params == cur


def test_optimizer_needs_data():
    res = optimizer.optimize(Settings(), {"X": synthetic(100)}, dict(DEFAULTS["strategy"]))
    assert not res.adopted and "veri" in res.note


# --- güncelleme ------------------------------------------------------------------
def test_version_compare():
    assert updater.parse_version("v1.2.0") > updater.parse_version("1.1.9")
    assert updater.parse_version("1.0") == (1, 0, 0)


def test_update_check(monkeypatch):
    class R:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"tag_name": "v9.0.0", "body": "yenilikler",
                    "assets": [{"name": "MoneyPrint-Setup.exe", "browser_download_url": "https://github.com/x.exe"},
                               {"name": "MoneyPrint-Setup.exe.sha256", "browser_download_url": "https://github.com/x.sha"}]}

    class S:
        def get(self, *a, **k):
            return R()

    info = updater.check(S())
    assert info["available"] and info["latest"] == "9.0.0"


def test_download_refuses_when_not_frozen():
    with pytest.raises(RuntimeError):
        updater.download_and_restart("https://x", "https://y")


# --- servis ------------------------------------------------------------------------
def test_service_end_to_end(tmp_path):
    data = {"BTC_TRY": synthetic(1200, 1), "ETH_TRY": synthetic(1200, 2)}
    fetch = lambda sym, interval: data[sym]  # noqa: E731
    svc = Service(str(tmp_path), fetchers={"crypto": fetch}, news_session=Sess())
    svc.save_settings({"crypto": {"symbols": ["BTC_TRY", "ETH_TRY"]},
                       "news": {"rss": ["https://ok.test/rss"], "every_minutes": 999}})
    svc._build_runners()
    for r in svc.runners.values():
        r.tick()
    svc.refresh_news()
    st = svc.state()
    assert set(st["markets"]) == {"crypto"}
    assert st["markets"]["crypto"]["params"]["strategy_name"] == "regime"
    assert st["markets"]["crypto"]["prices"]["BTC_TRY"]["price"] > 0
    assert st["news"]
    assert (tmp_path / "settings.json").exists() and (tmp_path / "moneyprint.db").exists()

    svc._optimize_all()
    assert svc.store.query("SELECT COUNT(*) AS n FROM optimizations")[0]["n"] == 1
    assert not svc.opt_status["running"]


def test_service_live_requires_key(tmp_path):
    svc = Service(str(tmp_path))
    with pytest.raises(ValueError):
        svc.save_settings({"mode": "live"})


def test_secrets_masked(tmp_path):
    svc = Service(str(tmp_path))
    svc.save_settings({}, {"telegram_token": "123456789:ABCDEF"})
    assert svc.get_settings()["secrets"]["telegram_token"] == "••••CDEF"
    svc.save_settings({}, {"telegram_token": "••••CDEF"})  # maskeli değer geri gelirse eskisi korunur
    assert svc.secrets["telegram_token"] == "123456789:ABCDEF"
