"""1.4 öğrenme modu: veri seti, botlar, turnuva, canlı lig, haber geçmişi ve ayrı süreç."""

import io
import json
import os
import random
import socket
import sys
import time
import zipfile

import numpy as np
import pytest

from moneyprint.app.lab_process import LabProcess
from moneyprint.app.main import listen_for_second, show_running_app
from moneyprint.app.service import Service
from moneyprint.lab import bot, istatistik, kaynak, lig, nesil, sinav, veri, worker
from moneyprint.lab.haber import SERIES, NewsData, _effect, _usable, news_gate, parse_timeline
from moneyprint.models import Candle

H, DAY = 3_600_000, 86_400_000
ELEME = tuple(int(np.datetime64(d, "ms").astype("int64")) for d in sinav.ELEME)


def _ts(y, mo, d=1):
    return int(np.datetime64(f"{y}-{mo:02d}-{d:02d}", "ms").astype("int64"))


T0 = _ts(2021, 1)
COINS = ["BTC_TRY", "ETH_TRY", "ADA_TRY", "SOL_TRY", "XRP_TRY", "DOGE_TRY", "AVAX_TRY", "LTC_TRY"]


@pytest.fixture(autouse=True)
def local_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "yerel"))


def series(seed, days, span=DAY, t0=T0, vol=0.03, drift=0.0005, px=100.0):
    rng, out = random.Random(seed), []
    for i in range(days * DAY // span):
        o = px
        px *= 1 + drift + rng.gauss(0, vol * (span / DAY) ** 0.5)
        t = t0 + i * span
        out.append(Candle(t, o, max(o, px) * 1.003, min(o, px) * 0.997, px, 1000.0, t + span - 1))
    return out


def market(days=2100, coins=COINS, t0=T0):
    c = {iv: {s: series(s, days, span, t0) for s in coins} for iv, span in veri.SPANS.items()}
    for iv, span in veri.SPANS.items():
        c[iv]["USDT_TRY"] = series("usd", days, span, t0, 0.002, 0.0008, 8.0)
    return bot.Market(c, {f"{y}Q{q}": coins for y in range(2021, 2028) for q in range(1, 5)})


@pytest.fixture(scope="module")
def m():
    return market()


def world(coins=COINS):
    """Küresel bölüm: 2018 başından 2021 ortasına, dolar fiyatlı, USDT/TRY serisi yok."""
    t0 = _ts(2018, 1)
    days = (_ts(2021, 7) - t0) // DAY
    c = {iv: {s: series("k" + s, days, span, t0) for s in coins} for iv, span in veri.SPANS.items()}
    return bot.Market(c, {f"{y}Q{q}": coins for y in range(2018, 2022) for q in range(1, 5)})


@pytest.fixture(scope="module")
def mk(m):
    return {"tr": m, "kuresel": world()}


def params(**kw):
    return {**bot.STARTERS[1], "coin_k": 3, "interval": "1d", **kw}


# --- veri seti ---------------------------------------------------------------------
def test_aggregate_matches_hours_and_skips_unfinished():
    hours = series(1, 3, H)
    d = veri.aggregate(hours[:-5], DAY)
    assert len(d) == 2  # üçüncü gün dolmadı
    assert d[0].open == hours[0].open and d[0].close == hours[23].close
    assert d[0].high == max(c.high for c in hours[:24]) and d[0].close_time == T0 + DAY - 1


def test_quality_and_segments_find_gaps():
    hours = series(1, 20, H)
    gap = hours[:100] + hours[110:]
    q = veri.quality(gap, len(gap) + 2)
    assert q["eksik_saat"] == 10 and q["en_uzun_bosluk_saat"] == 10 and q["tekrar"] == 2 and q["bozuk"] == 0
    parts = veri.split_segments("LUNA_TRY", hours[:100] + hours[300:])
    assert list(parts) == ["LUNA_TRY", "LUNA_TRY~2"]


class FakeArchive:
    """data.binance.vision yerine: her ay 48 saatlik mum, bazı aylar yok, ilk istekte geçici hata."""

    def __init__(self):
        self.calls, self.failed = [], False

    def get(self, url, timeout=0, params=None):
        self.calls.append(url)
        r = type("R", (), {"status_code": 200, "content": b""})()
        mon = url[-11:-4]
        if not self.failed:
            self.failed = True
            r.status_code = 503
            return r
        if mon == "2026-02":
            r.status_code = 404
            return r
        t0 = _ts(int(mon[:4]), int(mon[5:]))
        rows = "".join(f"{c.open_time},{c.open},{c.high},{c.low},{c.close},{c.volume},{c.close_time},0,0,0,0,0\n"
                       for c in series(mon, 2, H, t0))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("x.csv", rows)
        r.content = buf.getvalue()
        return r


def test_download_is_incremental_and_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(veri, "months_back", lambda n, now=None: ["2026-01", "2026-02", "2026-03"][-n:])
    monkeypatch.setattr(veri.time, "sleep", lambda s: None)
    s = FakeArchive()
    d = veri.Dataset(str(tmp_path), s)
    res = d.sync(symbols=["BTC_TRY", "ETH_TRY"])
    assert res["hata"] == 0 and d.summary()["coin"] == 2 and d.summary()["mum"] == 4 * 48
    assert (tmp_path / "veri_seti_1.4" / "kalite.csv").exists()
    n = len(s.calls)
    again = veri.Dataset(str(tmp_path), s)
    assert again.sync(symbols=["BTC_TRY", "ETH_TRY"])["indirilen"] == 0 and len(s.calls) == n


def test_stopped_download_keeps_finished_months(tmp_path, monkeypatch):
    months = [f"2025-{i:02d}" for i in range(1, 13)]
    monkeypatch.setattr(veri, "months_back", lambda n, now=None: months[-n:])
    monkeypatch.setattr(veri.time, "sleep", lambda s: None)
    s, seen = FakeArchive(), []
    d = veri.Dataset(str(tmp_path), s)
    syms = ["BTC_TRY", "ETH_TRY", "ADA_TRY", "SOL_TRY", "XRP_TRY", "LTC_TRY", "DOGE_TRY"]
    res = d.sync(lambda i, n, c: seen.append((i, n)), stop=lambda: len(seen) >= 3, symbols=syms)
    kept = sum(len(v) for v in d.state["aylar"].values())
    assert res["durdu"] and 3 <= kept < 84 and d.state["son"] == 0
    s.calls.clear()
    seen2 = []
    again = veri.Dataset(str(tmp_path), s)
    again.sync(lambda i, n, c: seen2.append((i, n)), symbols=syms)
    assert len(s.calls) == 84 - kept  # inen aylar bir daha istenmez
    assert seen2[0] == (kept + 1, 84) and seen2[-1] == (84, 84)  # ilerleme kaldığı yerden sayılır


def test_recent_hours_are_appended_not_redownloaded(tmp_path, monkeypatch):
    monkeypatch.setattr(veri, "months_back", lambda n, now=None: ["2026-01"])
    now = int(time.time() * 1000) // H * H
    hours = series(1, 30, H, now - 30 * DAY)

    class Client:
        asked = []

        def klines(self, sym, iv, limit):
            self.asked.append(limit)
            return hours[-limit:]
    d = veri.Dataset(str(tmp_path))
    d._store("BTC_TRY", hours[:-5], ["2026-01"], [])
    raw = open(d.path("saatlik", "BTC_TRY-1h.csv.gz"), "rb").read()
    c = Client()
    d.sync(client=c, symbols=["BTC_TRY"])
    assert c.asked and c.asked[0] <= 8  # yalnızca eksik saatler
    new = open(d.path("saatlik", "BTC_TRY-1h.csv.gz"), "rb").read()
    assert new.startswith(raw) and [x.close for x in veri.load_csv(d.path("saatlik", "BTC_TRY-1h.csv.gz"))] == [x.close for x in hours]
    c.asked.clear()
    d.sync(client=c, symbols=["BTC_TRY"])
    assert not c.asked  # kayıt güncel: istek yok


def test_world_market_downloads_once(tmp_path):
    w = veri.Dataset(str(tmp_path), market="kuresel")
    assert len(w.symbols) > 40 and w.pair("BTC_TRY") == "BTCUSDT" and not w.ready()
    assert w.wanted_months("BTC_TRY")[0] == "2017-08" and w.wanted_months("BTC_TRY")[-1] == "2021-06"
    w.state.update(son=1, aylar={s: w.wanted_months(s) for s in w.symbols})
    assert w.ready()


def test_failed_months_are_retried_next_time(tmp_path, monkeypatch):
    monkeypatch.setattr(veri, "months_back", lambda n, now=None: ["2026-01"])
    monkeypatch.setattr(veri.time, "sleep", lambda s: None)

    class Down:
        def get(self, *a, **k):
            raise OSError("kapalı")
    d = veri.Dataset(str(tmp_path), Down())
    assert d.sync(symbols=["BTC_TRY"])["hata"] == 1
    assert d.state["son"] == 0 and d.wanted_months("BTC_TRY") == ["2026-01"]


def test_live_candles_never_change_once_seen(tmp_path):
    d = veri.Dataset(str(tmp_path))
    a = series(1, 3)
    assert d.record_live("BTC_TRY", "1d", a) == 3
    assert d.record_live("BTC_TRY", "1d", series(2, 4)) == 1
    assert veri.load_csv(d.path("canli", "BTC_TRY-1d.csv"))[0].close == a[0].close


def test_unchanged_file_is_not_rewritten(tmp_path):
    p = str(tmp_path / "a.json")
    veri.write_json(p, {"a": 1})
    os.utime(p, (1, 1))
    veri.write_json(p, {"a": 1})
    assert os.path.getmtime(p) == 1
    veri.write_json(p, {"a": 2})
    assert os.path.getmtime(p) > 1


def test_packaged_universe_has_no_survivorship_bias():
    u = veri.load_universe()
    gone = [s for s, (_, last) in u["aylar"].items() if last]
    assert len(u["aylar"]) > 100 and len(gone) >= 10
    listed = {s for v in u["ceyrekler"].values() for s in v}
    assert set(gone) & listed  # sonradan kapanan coinler o günün listesinde duruyor
    assert listed <= set(u["aylar"])


# --- botlar --------------------------------------------------------------------------
def test_market_append_extends_without_lookahead():
    small = market(400)
    p = params()
    end = small.candles["1d"]["BTC_TRY"][300].close_time
    before = bot.play(p, small, T0 + 200 * DAY, end, close_end=False)
    # gelecekteki fiyatlar bozulsa da bugüne kadarki sonuç değişmemeli
    broken = market(400)
    for cs in broken.candles["1d"].values():
        for i in range(301, len(cs)):
            cs[i] = Candle(cs[i].open_time, 1, 1, 1, 1, 1, cs[i].close_time)
    after = bot.play(p, broken, T0 + 200 * DAY, end, close_end=False)
    assert [(t.symbol, t.opened_at, t.pnl) for t in before.trades] == [(t.symbol, t.opened_at, t.pnl) for t in after.trades]
    assert before.equity() == pytest.approx(after.equity())


def test_replay_is_deterministic_and_dice_bots_differ(m):
    a, b = (bot.evaluate(bot.random_bot(3), m, *ELEME) for _ in range(2))
    assert a == b and a["islem"] > 0
    assert bot.evaluate(bot.random_bot(4), m, *ELEME)["getiri_usd"] != a["getiri_usd"]


def test_double_cost_is_worse(m):
    p = bot.random_bot(3)
    e1, e2 = (bot.play(p, m, *ELEME, cost=c).equity() for c in (1.0, 2.0))
    assert e2 < e1


def test_random_settings_are_valid_and_neighbours_change_one_thing():
    rng = random.Random(1)
    for _ in range(200):
        p = bot.sample(rng, ["btc50"])
        assert bot.valid(p) and p["market_filter"] in ("yok", "btc50")
        for q in bot.neighbors(p, rng, 3):
            assert sum(p[k] != q[k] for k in p) == 1


def test_learning_ignores_settings_tab(m, tmp_path):
    """Ayarlar sekmesi ne olursa olsun botların ayarı değişmez."""
    p = params()
    s = bot.to_settings(p)
    svc = Service(str(tmp_path), fetchers={"crypto": lambda s, i: []})
    svc.save_settings({"strategy": {"strategy_name": "meanrev", "stop_atr": 9.0}, "news": {"enabled": False}})
    svc.shutdown()
    assert bot.to_settings(p) == s and s.strategy_name == p["strategy_name"] and s.mode == "paper"


def test_coin_list_uses_only_known_quarter():
    c = {iv: {s: series(s, 500, span) for s in COINS + ["USDT_TRY"]} for iv, span in veri.SPANS.items()}
    m = bot.Market(c, {"2021Q1": ["BTC_TRY", "ADA_TRY"], "2021Q2": ["BTC_TRY", "SOL_TRY"]})
    assert m.coins_at(_ts(2021, 3), 2) == {"BTC_TRY", "ADA_TRY"}
    assert m.coins_at(_ts(2021, 4), 2) == {"BTC_TRY", "SOL_TRY"}


# --- istatistik ------------------------------------------------------------------------
def test_luck_corrections_on_pure_noise():
    rng = random.Random(5)
    noise = [[rng.gauss(0, 0.02) for _ in range(200)] for _ in range(100)]
    srs = [istatistik.sharpe(r) for r in noise]
    assert 0.2 < istatistik.pbo(noise) < 0.8
    p = istatistik.luck(noise)
    assert min(p) > 0.05 and p.index(min(p)) == srs.index(max(srs))
    skilled = noise[:-1] + [[0.02 + rng.gauss(0, 0.02) for _ in range(200)]]
    assert istatistik.pbo(skilled) < 0.05 and istatistik.luck(skilled)[-1] < 0.05
    assert istatistik.luck([[0.0] * 200, noise[0]])[0] == 1.0  # hiç işlem yapmayan


def test_luck_test_is_calibrated():
    """Tamamı şans olan 40 yarışın en iyisi, şans testini yaklaşık 20'de 1 geçmeli; az işlem yapan botlar da olsa."""
    rng, passed = random.Random(3), 0
    for _ in range(40):
        trials = [[rng.gauss(0, 0.03) if rng.random() < share else 0.0 for _ in range(150)]
                  for share in (1.0, 0.5, 0.1) for _ in range(20)]
        passed += min(istatistik.luck(trials, boots=500)) < 0.05
    assert passed <= 6


def test_alpha_removes_what_the_market_gave():
    rng = random.Random(1)
    btc = [rng.gauss(0.01, 0.05) for _ in range(150)]
    a = istatistik.alpha([0.7 * x for x in btc], btc)
    assert max(map(abs, a)) < 1e-12
    b = istatistik.alpha([0.7 * x + 0.005 for x in btc], btc)
    assert abs(sum(b) / len(b) - 0.005) < 1e-9


# --- turnuva ----------------------------------------------------------------------------
def test_filters_stay_neutral_where_data_is_missing(m):
    m2 = market(400)
    m2.refresh_moods({"haber": ([T0 + 100 * DAY], [False])})
    assert m2.good_mood("haber", T0 + DAY)  # veri başlamadan önce filtre karışmaz
    assert not m2.good_mood("haber", T0 + 101 * DAY) and m2.good_mood("haber", T0 + 200 * DAY)


def test_selection_and_exam_periods_do_not_overlap():
    assert sinav.ELEME[1] < sinav.SINAV_START
    a, b = nesil.pools(veri.load_universe()["aylar"])
    assert not a & b and {"BTC_TRY", "ETH_TRY"} <= a and len(b) > 15


# --- canlı lig --------------------------------------------------------------------------
def test_league_code_is_kept_working_for_1_7(m, tmp_path):
    picks = [params(), params(stop_atr=6.0), bot.STARTERS[0]]
    done = {k: 1.0 for k in ("skor", "getiri_usd", "yillik_usd", "getiri_tl", "dusus", "dusen_piyasa", "islem", "kazanma")}
    e = {"no": 1, "adaylar": [{"id": bot.key(p), "p": p, "not": 5, "tam": False, "gecti": {}, "zaman": done, "dsr": 0.1,
                               "haftalik": [random.Random(i * 99 + j).gauss(0, 1) for j in range(50)]}
                              for i, p in enumerate(picks)]}
    lg = lig.League(str(tmp_path))
    now = m.archive_end - 120 * DAY
    lg.open(now)
    assert sum(b["kaynak"] == "zar" for b in lg.active) == 2
    lg.promote(e, now)
    act = lg.active
    assert not any(b["kaynak"] == "başlangıç" for b in act) and sum(b["haber"] for b in act) == 1
    rows = lg.update(m, m.archive_end)
    assert {r["kaynak"] for r in rows} == {"sınav", "zar", "kıyas"}
    j = lg.journal()
    assert j and all(x["neden"] for x in j if x["yon"] == "AL") and {"AL", "SAT"} == {x["yon"] for x in j}
    again = lig.League(str(tmp_path))  # aynı veriyle yeniden açılınca aynı tablo
    assert [r["deger"] for r in again.update(m, m.archive_end)] == [r["deger"] for r in rows]
    for r in lg.tables:
        r["ortak"] = -50.0 if r["kaynak"] == "sınav" else 5.0
    out = lg.relegate(m.archive_end)
    assert out and all("küme düştü" in b["neden"] and b["son"] for b in out)
    assert len(lg.retired()) >= len(out)  # sonuçları silinmez
    lg.export()
    assert os.path.exists(os.path.join(lg.dir, "lig_islemler.csv"))


def test_winner_needs_every_condition():
    row = {"kaynak": "sınav", "gun": 100, "islem": 40, "ortak": 20.0, "getiri": 20.0, "getiri_usd": 10.0,
           "sinav": {"tam": True, "hafta_ort": 0.005, "hafta_sapma": 0.03}}
    ref = {"kaynak": "kıyas", "ortak": 5.0, "getiri": 5.0}
    lg = lig.League.__new__(lig.League)

    def status(**kw):
        r = {**row, **kw}
        lg._status([r, dict(ref)])
        return r["durum"]
    assert status() == "kazandı"
    assert status(gun=80) == status(islem=10) == status(sinav={**row["sinav"], "tam": False}) == "önde"
    assert status(ortak=1.0) == "deneniyor"


# --- haber --------------------------------------------------------------------------------
class FakeNews:
    def __init__(self, fail=False):
        self.calls, self.fail = 0, fail

    def get(self, url, params=None, timeout=0, **k):
        self.calls += 1
        if self.fail:
            raise OSError("kapalı")
        days = [_ts(2020, 1) + i * DAY for i in range(700)]
        if "alternative" in url:
            data = {"data": [{"timestamp": str(d // 1000), "value": str(10 + i % 80)} for i, d in enumerate(days)]}
        else:
            data = {"timeline": [{"data": [{"date": time.strftime("%Y%m%dT000000Z", time.gmtime(d / 1000)), "value": i % 7 - 3}
                                           for i, d in enumerate(days)]}]}
        return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: data})()


def test_news_history_builds_filters_without_lookahead(tmp_path, monkeypatch):
    s, t = FakeNews(), 1_800_000_000
    monkeypatch.setattr("moneyprint.lab.haber.PACKED", str(tmp_path / "yok.csv"))
    n = NewsData(str(tmp_path), s)
    total = len(SERIES)
    assert not n.sync_history(t) and not n.sync_history(t + 1) and s.calls == 2  # aralık dolmadan istek yok
    assert [n.sync_history(t + 30 * i) for i in range(1, total)] == [False] * (total - 2) + [True]
    assert s.calls == 1 + total  # korku endeksi + seriler
    assert not n.sync_history(t + 3600) and s.calls == 1 + total  # bir gün boyunca yeniden istenmez
    again = NewsData(str(tmp_path), FakeNews())
    assert len(again.history) >= 700 and set(again.moods()) == {"haber", "korku"}
    assert _usable("2021-01-01") == _ts(2021, 1, 3) - 1  # gün bitmeden kullanılamaz
    assert again.study([(_ts(2020, 1) + i * DAY, 100 + i) for i in range(700)])


def test_news_rate_limit_backs_off_and_resumes(tmp_path, monkeypatch):
    import requests

    class Busy(FakeNews):
        busy = True

        def get(self, url, **k):
            if self.busy and "gdelt" in url:
                self.calls += 1
                r = requests.Response()
                r.status_code = 429
                return r
            return super().get(url, **k)
    s, t = Busy(), 1_800_000_000
    n = NewsData(str(tmp_path), s)
    waits = []
    for _ in range(9):
        assert not n.sync_history(t)
        waits.append(n.state["sonraki"] - t)
        t = n.state["sonraki"]
    assert waits[:3] == [60, 120, 240] and max(waits) == 3600
    assert n.summary()["hata"] == "yoğun"  # ekrana ham hata ya da adres çıkmaz
    s.busy = False
    n = NewsData(str(tmp_path), s)  # kapat-aç sonrası da sürer
    done = [n.sync_history(t + i * 30) for i in range(len(SERIES))]
    assert done == [False] * (len(SERIES) - 1) + [True] and not n.summary()["hata"]


def test_packed_news_history_only_downloads_new_days(tmp_path):
    """Haber geçmişi uygulamayla gelir; ilk açılışta filtre hazırdır, yalnızca son günler istenir."""
    n = NewsData(str(tmp_path), FakeNews(fail=True))
    assert "haber" in n.moods() and min(n.history) <= "2017-01-02" and n.summary()["gecmis_gun"] > 3000
    now = 1_800_000_000
    assert n._start("genel_ton", now) >= time.strftime("%Y%m%d", time.gmtime(_ts(2026, 12) / 1000))


def test_funding_filter_reads_monthly_archives(tmp_path, monkeypatch):
    monkeypatch.setattr("moneyprint.lab.haber.months_back", lambda n, now=None: [f"2020-{i:02d}" for i in range(1, 13)] + ["2021-01", "2021-02"])

    class Archive:
        calls = 0

        def get(self, url, timeout=0):
            Archive.calls += 1
            mon = url[-11:-4]
            r = type("R", (), {"status_code": 404 if mon == "2021-02" else 200, "raise_for_status": lambda s: None})()
            t0 = _ts(int(mon[:4]), int(mon[5:]))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("x.csv", "calc_time,funding_interval_hours,last_funding_rate\n" + "".join(
                    f"{t0 + i * 8 * H},8,{0.001 if mon == '2020-06' else 0.0001}\n" for i in range(28 * 3)))
            r.content = buf.getvalue()
            return r
    n = NewsData(str(tmp_path), Archive())
    n.funding.update({f"2019-{m:02d}-{d:02d}": 0.01 for m in range(1, 13) for d in range(1, 28)})
    assert n.sync_funding() == 13 * 28 and n.sync_funding() == 0 and Archive.calls == 14
    days, ok = n.moods()["fonlama"]
    assert not ok[days.index(_usable("2020-06-10"))] and ok[days.index(_usable("2020-05-10"))]


def test_news_source_down_does_not_block(tmp_path):
    n = NewsData(str(tmp_path), FakeNews(fail=True))
    assert not n.sync_history() and n.state["son"] == 0 and n.summary()["hata"] == "ulaşılamadı"


def test_timeline_parser_ignores_junk():
    assert parse_timeline({}) == {}
    assert parse_timeline({"timeline": [{"data": [{"date": "x"}, {"date": "20240102T000000Z", "value": 2}]}]}) == {"2024-01-02": 2}


def test_news_gate_uses_only_news_seen_by_then(tmp_path):
    n = NewsData(str(tmp_path), FakeNews())
    now = 1_700_000_000
    items = [{"published": now - 3600, "seen": now + 600, "score": -1.0, "assets": ["BTC"]}]
    gate = news_gate(items, n)
    assert gate("BTC_TRY", now * 1000)  # haber henüz görülmemişti
    assert not gate("BTC_TRY", (now + 700) * 1000)


# --- döngü ve ayrı süreç -------------------------------------------------------------------
def test_lab_process_start_stop_and_ui_state(tmp_path):
    code = ("import os,sys,time\n"
            "d=sys.argv[1]\n"
            "while not os.path.exists(os.path.join(d,'reports','ogrenme_1.4.6','dur')): time.sleep(.05)\n")
    p = LabProcess(str(tmp_path), command=[sys.executable, "-c", code, str(tmp_path)])
    assert p.on and not p.running()
    p.set_on(True)
    veri.write_json(veri.screen_path(str(tmp_path)), {"surum": 6, "ts": time.time(), "is": {"is": "x"}, "nesil": {"no": 5},
                                                         "sinav": {"seviye": 2}, "bugun": {"dolar": 40.0}})
    mini = p.mini()
    assert p.screen()["calisiyor"] and (mini["nesil"], mini["seviye"], mini["dolar"]) == (5, 2, 40.0)
    first = os.stat(veri.screen_path(str(tmp_path))).st_mtime_ns
    veri.write_json(veri.screen_path(str(tmp_path)), {"surum": 4, "ts": time.time(), "is": {"is": "eski"}, "sezon": {"no": 9}})
    os.utime(veri.screen_path(str(tmp_path)), ns=(first, first))  # Windows saati kaba: iki yazma aynı anı alabilir
    assert p.mini()["is"] is None  # eski sürümün ekranı yeni sayı gibi gösterilmez
    with pytest.raises(ValueError):
        p.set_power("çok")
    p.set_power("tam")
    p.set_on(False)
    assert not p.running() and not p.screen()["acik"]
    again = LabProcess(str(tmp_path))
    assert not again.on and again.control["guc"] == "tam"  # tercih hatırlanır


def test_new_version_starts_clean_but_keeps_the_switches(tmp_path):
    """1.4.6 istatistikleri sıfırlar: eski rapor klasörü durur, yalnızca aç/kapa ve güç seçimi taşınır."""
    old = tmp_path / "reports" / "ogrenme_1.4.4"
    veri.write_json(str(tmp_path / "reports" / "ogrenme_1.4" / "kontrol.json"), {"acik": True, "guc": "hafif"})  # daha eskisine bakılmaz
    veri.write_json(str(old / "kontrol.json"), {"acik": False, "guc": "tam", "baska": 1})
    veri.write_json(str(old / "sezon.json"), {"no": 74})
    p = LabProcess(str(tmp_path))
    assert not p.on and p.control["guc"] == "tam" and "baska" not in p.control
    assert veri.read_json(str(old / "sezon.json"), None) == {"no": 74}
    assert worker.Beyin(worker.reports_dir(str(tmp_path)), "", {}).s["no"] == 0


def test_worker_exits_when_app_is_gone(tmp_path):
    """Uygulama zorla kapatılırsa öğrenme süreci arkada kalmaz."""
    import subprocess
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    lab = worker.Lab(str(tmp_path), parent=dead.pid)
    assert lab.stopping()


def test_live_trading_never_starts_by_itself(tmp_path, monkeypatch):
    svc = Service(str(tmp_path), fetchers={"crypto": lambda s, i: []})
    svc.save_settings({"mode": "live", "autostart": False}, {"binance_tr_api_key": "k", "binance_tr_api_secret": "s"})
    started = []
    monkeypatch.setattr(svc.lab, "start", lambda: started.append(1))
    svc.resume()
    assert started and not svc.running
    svc.shutdown()


def test_old_learning_reports_are_kept(tmp_path):
    old = tmp_path / "reports" / "ogrenme"
    old.mkdir(parents=True)
    (old / "analiz.md").write_text("eski", encoding="utf-8")
    Service(str(tmp_path), fetchers={"crypto": lambda s, i: []}).shutdown()
    assert (tmp_path / "reports" / "ogrenme_1.3_arsiv" / "analiz.md").read_text(encoding="utf-8") == "eski"


def test_second_launch_shows_first_window():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert not show_running_app(port)
    shown = []
    srv = listen_for_second(lambda: shown.append(1), port)
    try:
        assert show_running_app(port)
        time.sleep(0.1)
        assert shown
    finally:
        srv.close()


def test_ui_only_shows_learning():
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "moneyprint", "app", "web")
    with open(os.path.join(web, "index.html"), encoding="utf-8") as f:
        html = f.read()
    visible = html[html.index('<nav class="nav">'):html.index('id="botNav"')]
    assert visible.count("data-view=") == 5 and 'class="nav hidden" id="botNav"' in html
    with open(os.path.join(web, "lab.css"), encoding="utf-8") as f:
        assert "#toggleBtn, #statusDot, #modeBadge, #marketBadge, #warnBox, #botNav { display: none !important; }" in f.read()
    assert os.path.exists(os.path.join(web, "mini.html"))


def test_report_view_and_package_leak_nothing(tmp_path):
    from moneyprint.app.api import Api
    api = Api(str(tmp_path))
    try:
        d = tmp_path / "reports" / "ogrenme_1.4.6"
        veri.write_atomic(str(d / "gunluk" / "2026-12-22.md"), "# Merhaba")
        assert api.lab_report("gunluk/2026-12-22.md") == {"ok": True, "data": "# Merhaba"}
        veri.write_atomic(str(d / "COKUS_RAPORU.md"), "# Çöküş")
        assert api.lab_report("COKUS_RAPORU.md")["data"] == "# Çöküş"
        for bad in ("OKUBENI.md", "x/COKUS_RAPORU.md", "gunluk/../kontrol.json", "../../ayarlar.json", "gunluk/..%5Cx.md", "C:/x.md"):
            assert not api.lab_report(bad)["ok"]
        api.save_settings({}, {"binance_tr_api_key": "GIZLI", "binance_tr_api_secret": "GIZLI"})
        with zipfile.ZipFile(api.lab_package()["data"]) as z:
            assert "gunluk/2026-12-22.md" in z.namelist()
            assert not any(b"GIZLI" in z.read(n) for n in z.namelist())
    finally:
        api._service.shutdown()


def test_late_news_history_becomes_a_filter(tmp_path, monkeypatch):
    monkeypatch.setattr("moneyprint.lab.haber.PACKED", str(tmp_path / "yok.csv"))
    lab = worker.Lab(str(tmp_path), news=NewsData(str(tmp_path), FakeNews()))
    lab.mk = {"tr": market(400)}
    lab.sync_info()
    assert "haber" not in (lab.m.mood or {})
    monkeypatch.setattr("moneyprint.lab.worker.INFO_EVERY", 0)
    for i in range(len(SERIES)):
        lab.collector.news.sync_history(1_800_000_000 + 30 * i)
    lab.collector.version += 1
    lab.sync_info()  # yepyeni bir seri: turun bitmesi beklenmez
    assert "haber" in (lab.m.mood or {}) and "konu_yasak_fark" in lab.m.infos()
    assert "konu_yasak" in veri.read_json(worker.local_path(str(tmp_path), "bilgi.json"), {})["seri"]  # yardımcılar buradan okur


# --- 1.4.3: yöntemler, sezgi, bütçe, erken eleme, kaynaklar ------------------------------------
def own(method, m, seed=1, **kw):
    return {**bot.sample(random.Random(seed), [], method, m.infos()), "market_filter": "yok", "coin_k": 5, **kw}


@pytest.mark.parametrize("method", ["kural", "model"])
def test_own_methods_never_see_the_future(method):
    """Son 200 günü değiştirmek, o günden önceki tek bir kararı bile değiştirmemeli."""
    long, cut = market(1000), 800
    short = bot.Market({iv: {s: cs[: cut * (DAY // veri.SPANS[iv])] for s, cs in {**d, **({"USDT_TRY": long.cash[iv]})}.items()}
                        for iv, d in long.candles.items()}, long.universe)
    ps = [own(method, long, seed) for seed in range(8)]
    if method == "model":
        ps = [{**p, "tur": k, "bilgi": g, "ufuk": 7, "egitim": 0} for p, k, g in zip(ps, ["dogrusal", "agac"], ["hepsi", "fiyat"])]
    seen = 0
    for p in ps:
        a, b = (x.own_signals(p)(None, "ADA_TRY", x.candles["1d"]["ADA_TRY"]) for x in (long, short))
        assert a["al"][:cut] == b["al"] and a["sat"][:cut] == b["sat"]
        seen += sum(b["al"])
    assert seen > 0


def test_model_never_trains_on_reserved_coins():
    """Sınav coinlerinin fiyatı değişince eğitim coinlerinin tahmini değişmemeli."""
    a = market(900)
    c = {iv: {**{s: cs for s, cs in d.items()}, "USDT_TRY": a.cash[iv]} for iv, d in a.candles.items()}
    c["1d"] = {**c["1d"], "LTC_TRY": series("bambaşka", 900)}
    b = bot.Market(c, a.universe)
    pool = frozenset(COINS) - {"LTC_TRY"}
    p = {"tur": "dogrusal", "bilgi": "fiyat", "ufuk": 7, "egitim": 0}
    for x in (a, b):
        x.attach(None, pool)
    x, y = a.tahmin.get(p), b.tahmin.get(p)
    assert (np.nan_to_num(x["ADA_TRY"]) == np.nan_to_num(y["ADA_TRY"])).all() and np.nansum(x["ADA_TRY"]) > 0


def test_model_finds_a_planted_pattern():
    """Dün çok yükselen coin yarın da yükseliyorsa model bunu bulmalı."""
    rng, c = random.Random(2), {}
    for s in COINS:
        px, r, out = 100.0, 0.0, []
        for i in range(900):
            o, r = px, 0.9 * r + rng.gauss(0, 0.01)
            px *= 1 + r + rng.gauss(0, 0.005)
            t = T0 + i * DAY
            out.append(Candle(t, o, max(o, px), min(o, px), px, 1000.0, t + DAY - 1))
        c[s] = out
    m2 = bot.Market({"1d": c, "4h": {}}, {"2021Q1": COINS})
    m2.attach(None, frozenset(COINS))
    for kind in ("dogrusal", "agac"):
        t = m2.tahmin.get({"tur": kind, "bilgi": "fiyat", "ufuk": 3, "egitim": 0})
        x = np.concatenate([t[s][400:-3] for s in COINS])
        y = np.concatenate([m2.bilgi.forward(s, 3)[400:-3] for s in COINS])
        assert np.nanmean(y[x > 0.8]) > np.nanmean(y[x < 0.2]) + 0.01


def test_model_cache_is_shared_and_ignores_broken_files(tmp_path):
    a, p = market(500), {"tur": "dogrusal", "bilgi": "fiyat", "ufuk": 7, "egitim": 0}
    a.attach(None, None, str(tmp_path / "t"))
    x = a.tahmin.get(p)
    (f,) = (tmp_path / "t").iterdir()
    b = market(500)
    b.attach(None, None, str(tmp_path / "t"))
    assert (np.nan_to_num(b.tahmin.get(p)["ADA_TRY"]) == np.nan_to_num(x["ADA_TRY"])).all()
    f.write_bytes(b"bozuk")
    b.attach(None, None, str(tmp_path / "t"))
    assert (np.nan_to_num(b.tahmin.get(p)["ADA_TRY"]) == np.nan_to_num(x["ADA_TRY"])).all()


def test_rule_bot_family_operations_stay_valid(m):
    rng, infos = random.Random(4), m.infos() if m.bilgi else None
    a, b = (bot.sample(rng, None, "kural", infos) for _ in range(2))
    for p in [a, b, *bot.neighbors(a, rng, 20, None, infos), *[x for _ in range(20) if (x := bot.cross(a, b, rng))]]:
        assert bot.valid(p) and 1 <= len(p["al"]) <= bot.MAX_BUY and p["interval"] == "1d"
    team = bot.sample(rng, None, "takim", infos, [a, b, params()])
    assert team["strategy_name"] == "takim" and bot.valid(team) and bot.neighbors(team, rng, 3, None, infos)
    json.loads(json.dumps(team))


def test_team_shares_the_money(m):
    a, b = params(), bot.STARTERS[3]
    end = m.archive_end
    parts = [bot.daily(bot.play(p, m, *ELEME).equity_curve, *ELEME) for p in (a, b)]
    team = bot.play({"strategy_name": "takim", "uyeler": [a, b]}, m, *ELEME)
    assert end and team.equity_curve[-1][1] == pytest.approx((parts[0][-1][1] + parts[1][-1][1]) / 2)


class FakeSource:
    def __init__(self):
        self.urls = []

    def get(self, url, params=None, timeout=0, **k):
        self.urls.append(url)
        t0 = 1_700_000_000 - 300 * 86400
        ts = [t0 + i * 86400 for i in range(300)]
        data = {"chart": {"result": [{"timestamp": ts, "indicators": {"quote": [{"close": [None, *range(1, 300)]}]}}]}}
        return type("R", (), {"raise_for_status": lambda s: None, "status_code": 200, "json": lambda s: data})()


def test_sources_grow_and_back_off(tmp_path):
    one = [k for k in kaynak.KAYNAKLAR if k.tur == "yahoo"][:1]
    s = FakeSource()
    k = kaynak.Kaynaklar(str(tmp_path), s, one)
    now = 1_700_000_000
    assert k.sync_next(now) == one[0].ad and len(k.data[one[0].ad]) == 299 - 0
    assert k.sync_next(now + 60) == "" and len(s.urls) == 1  # aynı gün yeniden istenmez
    again = kaynak.Kaynaklar(str(tmp_path), s, one)
    assert again.data == k.data and again.summary()[0]["gun"] == 299

    class Down:
        def get(self, *a, **k):
            raise OSError("kapalı")
    k = kaynak.Kaynaklar(str(tmp_path / "x"), Down(), one)
    assert k.sync_next(now) == "" and k.state[one[0].ad]["sonraki"] == now + 120 and k.summary()[0]["hata"] == "ulaşılamadı"


class Headlines(FakeNews):
    def get(self, url, params=None, **k):
        if (params or {}).get("mode") != "artlist":
            return super().get(url, params, **k)
        self.calls += 1
        d = params["STARTDATETIME"][:8]
        arts = [{"title": f"Bitcoin hacked again , number {i}", "seendate": f"{d}T000000Z", "domain": "a.com"} for i in range(5)] * 2
        return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: {"articles": arts}})()


def test_headlines_fill_backwards_once(tmp_path):
    s, now = Headlines(), 1_800_000_000
    n = NewsData(str(tmp_path), s)
    n.state["sonraki"] = 0
    assert n.sync_headlines(now) and not n.sync_headlines(now + 1)  # istekler arasında beklenir
    assert n.sync_headlines(now + 60)
    a, b = n.state["haftalar"]
    assert a - b == 7 * 86400 and len(n.titles()) == 10 and "again, number" in n.titles()[0][1]  # aynı başlık bir kez
    again = NewsData(str(tmp_path), s)
    assert again.titles() == n.titles() and again.sync_headlines(now + 200) and len(again.state["haftalar"]) == 3


def test_event_study_counts_overlapping_days_once():
    closes = {i: 100.0 * (1.01 if i % 40 < 7 else 1.0) ** (i % 40) for i in range(18262, 18262 + 800)}
    days = [time.strftime("%Y-%m-%d", time.gmtime(k * 86400)) for k in closes]
    r = _effect("x", days, closes, 7)
    assert 100 <= r["gun"] <= 115  # 800 gün, yedişer günlük ayrı pencereler
    assert abs(r["t"]) < 2


def test_packaged_files_reach_the_installer():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".github", "workflows", "release.yml"), encoding="utf-8") as f:
        text = f.read()
    for n in os.listdir(os.path.join(root, "moneyprint", "lab")):
        if n.endswith((".json", ".csv")):
            assert f"moneyprint/lab/{n};" in text
