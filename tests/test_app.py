import json
import math
import os
import random
import socket
import threading
import time

import pytest

from moneyprint import __version__
from moneyprint.app import news as newsmod
from moneyprint.app import secure, updater
from moneyprint.app.api import Api
from moneyprint.app.main import listen_for_second, show_running_app
from moneyprint.app.service import Service
from moneyprint.app.settings import ayar, validate
from moneyprint.app.storage import DataStore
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


# --- ayarlar -------------------------------------------------------------------
def test_validate_defaults_and_bad_hours():
    s = validate({})
    assert ayar(s) == {"saat_bas": 9, "saat_son": 24, "butce": 10_000}
    assert s["bot_acik"] and not s["notify"]["telegram"] and not s["autostart"]
    for bad in ({"saat_bas": 12, "saat_son": 12}, {"saat_bas": -1}, {"saat_son": 25}, {"saat_bas": "x"}, {"saat_bas": None}):
        assert ayar(validate(bad)) == ayar(s)
    assert validate({"notify": "x"})["notify"] == {"telegram": False}


# --- sahte motor ve haber -----------------------------------------------------------
class FakeMotor:
    made: list = []

    def __init__(self, klasor, fiyat, haber, bildir, ayar):
        self.ayar, self.steps, self.fail = ayar, 0, False
        FakeMotor.made.append(self)

    def adim(self, now):
        self.steps += 1
        if self.fail:
            raise RuntimeError("fiyat alınamadı")

    def durum(self):
        return {"ts": self.steps, "hata": "", "cuzdan": {"toplam": 10_100.0, "getiri": 1.0, "acik": [{"coin": "BTC"}]}}

    def ilgi(self):
        return {"BTC"}, {"ETH"}


class FakeHaber:
    def __init__(self, klasor, bildir=None):
        self.calls = []

    def adim(self, now, elde, aday):
        self.calls.append((elde, aday))

    def akis(self, n):
        return [{"id": "1", "baslik": "x"}]

    def kaynaklar(self):
        return [{"ad": "k", "son": 0, "hata": "", "gecikme_dk": 0}]


@pytest.fixture
def make(tmp_path):
    made = []

    def build():
        svc = Service(str(tmp_path), motor_kur=FakeMotor, haber_kur=FakeHaber)
        made.append(svc)
        return svc

    FakeMotor.made = []
    yield build
    for svc in made:
        svc.close()


def wait(cond, timeout=5):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "zaman aşımı"
        time.sleep(0.01)


# --- servis --------------------------------------------------------------------------
def test_start_stop_threads_and_state(make):
    svc = make()
    svc.resume()
    wait(lambda: svc.motor.steps and svc.haber.calls)
    st = svc.state()
    assert st["running"] and st["durum"]["ts"] >= 1 and st["haberler"] and st["kaynaklar"]
    assert svc.mini() == {"running": True, "hata": "", "toplam": 10_100.0, "getiri": 1.0, "acik": 1}
    svc.stop()
    assert not svc.state()["running"] and not svc.app["bot_acik"]
    threads = list(svc._threads)
    svc.shutdown()
    assert not any(t.is_alive() for t in threads)


def test_stopped_choice_is_remembered_and_news_still_read(make):
    make().stop()
    svc = make()
    svc.resume()
    wait(lambda: svc.haber.calls)
    time.sleep(0.05)
    assert not svc.running and svc.motor.steps == 0


def test_motor_error_is_shown_not_fatal(make):
    svc = make()
    svc.motor.fail = True
    svc.resume()
    wait(lambda: svc.state()["hata"])
    assert "fiyat alınamadı" in svc.mini()["hata"]
    assert any(t.name == "moneyprint-bot" and t.is_alive() for t in svc._threads)


def test_hours_change_rebuilds_motor(make):
    svc = make()
    svc.save_settings({"autostart": False})
    assert len(FakeMotor.made) == 1
    svc.save_settings({"saat_bas": 10, "saat_son": 22})
    assert len(FakeMotor.made) == 2 and svc.motor.ayar == {"saat_bas": 10, "saat_son": 22, "butce": 10_000}
    with pytest.raises(ValueError):
        svc.save_settings({"saat_bas": 23, "saat_son": 8})
    assert svc.app["saat_bas"] == 10 and len(FakeMotor.made) == 2


def test_old_settings_and_exchange_keys_survive(tmp_path, make):
    old = {"settings_version": 3, "mode": "live", "market": "crypto", "crypto": {"budget": 5000},
           "notify": {"telegram": True}}
    keys = {"binance_tr_api_key": "ANAHTAR", "binance_tr_api_secret": "GIZLI", "telegram_token": "123456:abcdef"}
    (tmp_path / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    (tmp_path / "secrets.json").write_text(json.dumps(keys), encoding="utf-8")
    svc = make()
    svc.save_settings({"saat_bas": 8}, {"telegram_token": "••••cdef", "telegram_chat_id": "42", "binance_tr_api_key": "x"})
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["mode"] == "live" and saved["crypto"] == {"budget": 5000} and saved["saat_bas"] == 8
    stored = json.loads((tmp_path / "secrets.json").read_text(encoding="utf-8"))
    assert {k: secure.unprotect(stored[k]) for k in stored} == {**keys, "telegram_chat_id": "42"}
    shown = svc.get_settings()["secrets"]
    assert set(shown) == {"telegram_token", "telegram_chat_id"} and shown["telegram_token"] == "••••cdef"


def test_broken_settings_file_is_kept(tmp_path, make):
    (tmp_path / "settings.json").write_text("{bozuk", encoding="utf-8")
    assert make().app["saat_bas"] == 9
    assert next(tmp_path.glob("settings.json.bozuk-*")).read_text(encoding="utf-8") == "{bozuk"


def test_telegram_token_never_reaches_logs(tmp_path, make):
    svc = make()
    svc.save_settings({}, {"telegram_token": "123456:GIZLITOKEN"})
    import logging
    logging.getLogger("moneyprint").warning("hata: %s", "https://api.telegram.org/bot123456:GIZLITOKEN/sendMessage")
    assert "GIZLITOKEN" not in json.dumps(svc.state())
    assert "GIZLITOKEN" not in (tmp_path / "logs" / "moneyprint.log").read_text(encoding="utf-8")


def test_old_learning_summary_is_written_once(tmp_path, make):
    for name, gun in (("ogrenme", 1), ("ogrenme_1.4.6", 7)):
        d = tmp_path / "reports" / name
        d.mkdir(parents=True)
        (d / "son_durum.json").write_text(json.dumps({"ts": 1_790_000_000, "karne": {"n": gun}}), encoding="utf-8")
    make()
    out = tmp_path / "reports" / "ogrenme_son_durum.md"
    assert "Tahmin sayılan gün: 7" in out.read_text(encoding="utf-8")
    out.write_text("elle", encoding="utf-8")
    make()
    assert out.read_text(encoding="utf-8") == "elle"
    assert (tmp_path / "reports" / "ogrenme" / "son_durum.json").exists()


def test_no_learning_folder_no_summary(tmp_path, make):
    make()
    assert not (tmp_path / "reports" / "ogrenme_son_durum.md").exists()


# --- arayüz ve paket ---------------------------------------------------------------
def test_js_api_exposes_only_methods(tmp_path):
    api = Api(str(tmp_path), motor_kur=FakeMotor, haber_kur=FakeHaber)
    try:
        public = [n for n in dir(api) if not n.startswith("_")]
        assert all(callable(getattr(api, n)) for n in public)
        assert api.state()["ok"] and api.mini()["ok"] and api.version()["data"]["version"] == __version__
        assert not api.save_settings({"saat_bas": 30})["ok"]
        assert api.open_folder("..")["data"] == str(tmp_path)  # bilinmeyen yol açılmaz
    finally:
        api._service.close()


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def test_version_screens_and_packaged_files():
    assert __version__ == "2.0.0"
    html = read("moneyprint", "app", "web", "index.html")
    assert [v for v in ("piyasa", "cuzdan", "haber", "karne", "ayar") if f'data-view="{v}"' in html] \
        == ["piyasa", "cuzdan", "haber", "karne", "ayar"]
    release = read(".github", "workflows", "release.yml")
    assert "moneyprint/canli/kimlik.json;moneyprint/canli" in release
    assert "moneyprint/lab" not in release and "ogrenme-test" not in release
    assert "numpy" not in read("requirements.txt")


def test_second_launch_shows_first_window():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert not show_running_app(port)
    shown = threading.Event()
    srv = listen_for_second(shown.set, port)
    try:
        assert show_running_app(port)
        assert shown.wait(2)
    finally:
        srv.close()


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
