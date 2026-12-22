"""1.4 öğrenme modu: veri seti, botlar, turnuva, canlı lig, haber geçmişi ve ayrı süreç."""

import csv
import io
import json
import os
import random
import socket
import sys
import time
import zipfile

import pytest

from moneyprint.app.lab_process import LabProcess
from moneyprint.app.main import listen_for_second, show_running_app
from moneyprint.app.service import Service
from moneyprint.lab import bot, istatistik, lig, rapor, turnuva, veri, worker
from moneyprint.lab.haber import NewsData, _usable, news_gate, parse_timeline
from moneyprint.models import Candle

H, DAY = 3_600_000, 86_400_000
T0 = turnuva._ts(2021, 1)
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
    t0 = turnuva._ts(2018, 1)
    days = (turnuva._ts(2021, 7) - t0) // DAY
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
        t0 = turnuva._ts(int(mon[:4]), int(mon[5:]))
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
    a, b = (bot.evaluate(bot.random_bot(3), m, *turnuva.ELEME) for _ in range(2))
    assert a == b and a["islem"] > 0
    assert bot.evaluate(bot.random_bot(4), m, *turnuva.ELEME)["getiri_usd"] != a["getiri_usd"]


def test_double_cost_is_worse(m):
    p = bot.random_bot(3)
    e1, e2 = (bot.play(p, m, *turnuva.ELEME, cost=c).equity() for c in (1.0, 2.0))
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
    assert m.coins_at(turnuva._ts(2021, 3), 2) == {"BTC_TRY", "ADA_TRY"}
    assert m.coins_at(turnuva._ts(2021, 4), 2) == {"BTC_TRY", "SOL_TRY"}


# --- istatistik ------------------------------------------------------------------------
def test_luck_corrections_on_pure_noise():
    rng = random.Random(5)
    noise = [[rng.gauss(0, 0.02) for _ in range(200)] for _ in range(100)]
    srs = [istatistik.sharpe(r) for r in noise]
    best = noise[srs.index(max(srs))]
    import statistics
    assert istatistik.dsr(best, 100, statistics.variance(srs)) < 0.95  # en iyi gürültü geçmemeli
    assert 0.2 < istatistik.pbo(noise) < 0.8
    assert istatistik.luck(best, istatistik.boot_max(noise)) > 0.05
    a, b = istatistik.boot_max(noise[:50]), istatistik.boot_max(noise[50:])
    assert [max(x) for x in zip(a, b)] == istatistik.boot_max(noise)  # turlar sonradan birleştirilebilir
    skilled = noise[:-1] + [[0.02 + rng.gauss(0, 0.02) for _ in range(200)]]
    assert istatistik.pbo(skilled) < 0.05
    assert istatistik.luck(skilled[-1], istatistik.boot_max(skilled)) < 0.05


def test_luck_test_is_calibrated():
    """Tamamı şans olan 40 yarışın en iyisi, şans testini yaklaşık 20'de 1 geçmeli."""
    import statistics
    rng, passed = random.Random(3), 0
    for _ in range(40):
        market_move = [rng.gauss(0, 0.03) for _ in range(150)]
        trials = [[0.6 * x + rng.gauss(0, 0.02) for x in market_move] for _ in range(30)]
        trials = [[x - statistics.fmean(t) + rng.gauss(0, 0.03 / 150 ** 0.5) for x in t] for t in trials]
        best = max(trials, key=istatistik.sharpe)
        passed += istatistik.luck(best, istatistik.boot_max(trials, 60)) < 0.05
    assert passed <= 7


# --- turnuva ----------------------------------------------------------------------------
def play_exam(t, mk, n=12):
    a, b = turnuva.pools(mk["tr"].first_month)
    for p in t.next_candidates(n, []):
        t.add(p, bot.evaluate(p, mk["tr"], *turnuva.ELEME, pool=a))
    t.flush()
    plan, done = t.plan(mk["tr"].archive_end, True, [])
    assert not done
    return plan, {k: turnuva.run_job(mk, p, kind, plan, a, b) for k, p, kind in t.exam_jobs(plan)}


@pytest.fixture
def exam(mk, tmp_path, monkeypatch):
    monkeypatch.setattr(turnuva, "RANDOM_BOTS", 4)
    monkeypatch.setattr(turnuva, "FINALISTS", 3)
    t = turnuva.Tournament(str(tmp_path), seed=1)
    monkeypatch.setattr(t.finalists.__func__, "__defaults__", (3,))
    plan, res = play_exam(t, mk)
    return t, t.grade(plan, res, mk)


def test_exam_grades_archives_and_next_round_learns(exam, tmp_path):
    t, e = exam
    assert e["adaylar"] and set(e["adaylar"][0]["gecti"]) == set(turnuva.TESTS)
    assert e["gecen"] == sum(all(r["gecti"].values()) for r in e["adaylar"])
    again = turnuva.Tournament(str(tmp_path))
    assert again.total == 12 and not again.trials and len(again.past) == 12  # denemeler arşivde, sayı kaybolmaz
    assert again.state["no"] == 2 and again.last_exam()["no"] == 1 and again.pending == turnuva.SEASON_TRIALS
    assert again.champions and len(again.state["elit"]) == 12
    ids = {r["id"] for r in e["adaylar"]}
    assert ids <= set(again.state["sinanan"])
    ps = again.next_candidates(60, [])
    kinds = set(again._kind.values())
    assert kinds == {"yeni", "komsu", "melez"} and all(bot.valid(p) for p in ps)
    assert not ids & {bot.key(p) for p in ps}  # sınava giren ayar yeniden sınanmaz
    rapor.export_exam(t.dir, e)
    t.export()
    with open(os.path.join(t.dir, "denemeler.csv"), encoding="utf-8-sig") as f:
        assert len(list(csv.DictReader(f))) == 12


def test_exam_windows_are_drawn_and_never_touch_training_or_vault():
    end = turnuva._ts(2026, 12) - 1
    seen = set()
    for i in range(200):
        w = turnuva.pick_windows(random.Random(i), end, True)
        assert [x[0] for x in w] == ["tr", "tr", "kuresel", "kuresel"]
        for (n, a, b) in w:
            lo, hi = (turnuva.SINAV_START, end) if n == "tr" else turnuva.KURESEL_SINAV
            assert lo <= a < b <= hi and a % DAY == 0 and 119 <= (b - a) / DAY <= 271
        assert w[0][2] < w[1][1] and w[2][2] < w[3][1]
        seen.add(json.dumps(w))
    assert len(seen) == 200
    assert turnuva.KASA[1] < turnuva.KURESEL_SINAV[0] and turnuva.KURESEL_SINAV[1] < turnuva.ELEME[0]
    assert all(a > turnuva.KASA[1] and (b < turnuva.ELEME[0] or a > turnuva.ELEME[1]) for _, a, b in turnuva.KRIZLER)


def test_half_finished_exam_resumes_with_same_plan(mk, tmp_path, monkeypatch):
    monkeypatch.setattr(turnuva, "RANDOM_BOTS", 3)
    lab = worker.Lab(str(tmp_path), news=NewsData(str(tmp_path), FakeNews()))
    lab.mk, lab.pools = mk, turnuva.pools(mk["tr"].first_month)
    monkeypatch.setattr(lab.t.finalists.__func__, "__defaults__", (2,))
    for p in lab.t.next_candidates(8, []):
        lab.t.add(p, bot.evaluate(p, mk["tr"], *turnuva.ELEME, pool=lab.pools[0]))
    lab.t.flush()
    turns = []
    monkeypatch.setattr(lab, "stopping", lambda: len(turns) >= 4 or turns.append(1) and False)
    assert not lab.exam()
    saved = veri.read_json(lab.t.partial_path, None)
    assert len(saved["sonuc"]) == 4
    calls, real = [], turnuva.run_job
    monkeypatch.setattr(turnuva, "run_job", lambda *a: calls.append(1) or real(*a))
    lab = worker.Lab(str(tmp_path), news=NewsData(str(tmp_path), FakeNews()))
    lab.mk, lab.pools = mk, turnuva.pools(mk["tr"].first_month)
    assert lab.exam() and len(calls) == len(lab_jobs(saved["plan"])) - 4
    assert lab._exam["pencereler"] == saved["plan"]["pencereler"] and not os.path.exists(lab.t.partial_path)
    e = lab.screen()
    assert e["sampiyonlar"][0]["egri"] and set(e["kiyaslar"]) > {"BTC al-bekle", "Zar atan bot"} and e["sinav_sayisi"] == 1


def lab_jobs(plan):
    return [1] * 3 + [1 for i in plan["adaylar"] for _ in range(5 + len(plan["komsular"][i]))]


def test_vault_opens_once_per_bot_and_gets_harder(mk, tmp_path, monkeypatch):
    monkeypatch.setattr(turnuva, "VAULT_BOTS", 20)
    t = turnuva.Tournament(str(tmp_path))
    first = t.open_vault(params(), mk["kuresel"])
    assert t.open_vault(params(), mk["kuresel"]) == first and len(t.vault["acilis"]) == 1
    limits = [first["sinir"]] + [t.open_vault(bot.random_bot(i), mk["kuresel"])["sinir"] for i in range(3)]
    assert limits == sorted(limits) and turnuva.Tournament(str(tmp_path)).vault["acilis"] == t.vault["acilis"]


def test_old_trials_from_1_4_0_are_not_lost(tmp_path):
    d = tmp_path / "reports" / "ogrenme_1.4"
    p = params()
    row = {"id": bot.key(p), "ts": 5, "p": p, "yakin": False, **{k: 1.0 for k in turnuva.RESULT_COLS},
           "donemler": [1.0], "haftalik": [0.01, 0.02]}
    veri.write_atomic(str(d / "denemeler.jsonl"), json.dumps(row) + "\n" + '{"yarim')
    veri.write_json(str(d / "sezon.json"), {"no": 2, "hedef": 4000, "son_sinav": 9, "sinavlar": [{"no": 1}]})
    t = turnuva.Tournament(str(tmp_path))
    assert t.total == 1 and t.pending == 3999 and t.last_exam() is None and t.state["eski_sinavlar"] == [{"no": 1}]
    t.export()


def test_filters_stay_neutral_where_data_is_missing(m):
    m2 = market(400)
    m2.refresh_moods({"haber": ([T0 + 100 * DAY], [False])})
    assert m2.good_mood("haber", T0 + DAY)  # veri başlamadan önce filtre karışmaz
    assert not m2.good_mood("haber", T0 + 101 * DAY) and m2.good_mood("haber", T0 + 200 * DAY)


def test_selection_and_exam_periods_do_not_overlap():
    assert turnuva.ELEME[1] < turnuva.SINAV_START
    a, b = turnuva.pools(veri.load_universe()["aylar"])
    assert not a & b and {"BTC_TRY", "ETH_TRY"} <= a and len(b) > 15


# --- canlı lig --------------------------------------------------------------------------
def test_league_code_is_kept_working_for_1_7(m, tmp_path):
    picks = [params(), params(stop_atr=6.0), bot.STARTERS[0]]
    done = {k: 1.0 for k in turnuva.RESULT_COLS}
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
        days = [turnuva._ts(2020, 1) + i * DAY for i in range(700)]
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
    assert [n.sync_history(t), n.sync_history(t + 1), n.sync_history(t + 30), n.sync_history(t + 60)] == [
        False, False, False, True]
    assert s.calls == 4  # korku endeksi + üç seri; aralık dolmadan istek yok
    assert not n.sync_history(t + 3600) and s.calls == 4  # bir gün boyunca yeniden istenmez
    again = NewsData(str(tmp_path), FakeNews())
    assert len(again.history) >= 700 and set(again.moods()) == {"haber", "korku"}
    assert _usable("2021-01-01") == turnuva._ts(2021, 1, 3) - 1  # gün bitmeden kullanılamaz
    assert again.study([(turnuva._ts(2020, 1) + i * DAY, 100 + i) for i in range(700)])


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
    done = [n.sync_history(t + i * 30) for i in range(3)]
    assert done == [False, False, True] and not n.summary()["hata"]


def test_packed_news_history_only_downloads_new_days(tmp_path):
    """Haber geçmişi uygulamayla gelir; ilk açılışta filtre hazırdır, yalnızca son günler istenir."""
    n = NewsData(str(tmp_path), FakeNews(fail=True))
    assert "haber" in n.moods() and min(n.history) <= "2017-01-02" and n.summary()["gecmis_gun"] > 3000
    now = 1_800_000_000
    assert n._start("genel_ton", now) >= time.strftime("%Y%m%d", time.gmtime(turnuva._ts(2026, 12) / 1000))


def test_funding_filter_reads_monthly_archives(tmp_path, monkeypatch):
    monkeypatch.setattr("moneyprint.lab.haber.months_back", lambda n, now=None: [f"2020-{i:02d}" for i in range(1, 13)] + ["2021-01", "2021-02"])

    class Archive:
        calls = 0

        def get(self, url, timeout=0):
            Archive.calls += 1
            mon = url[-11:-4]
            r = type("R", (), {"status_code": 404 if mon == "2021-02" else 200, "raise_for_status": lambda s: None})()
            t0 = turnuva._ts(int(mon[:4]), int(mon[5:]))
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
def test_lab_loop_writes_screen_and_reports(tmp_path, monkeypatch):
    now_day = int(time.time() * 1000) // DAY * DAY
    days = (now_day - T0) // DAY
    big = market(days)
    lab = worker.Lab(str(tmp_path), client=None, news=NewsData(str(tmp_path), FakeNews()))
    monkeypatch.setattr(worker.Lab, "sync", lambda s: None)
    monkeypatch.setattr(worker.Lab, "news_tick", lambda s: None)
    monkeypatch.setattr(worker.Lab, "sync_news_history", lambda s: None)
    lab.mk, lab.pools = {"tr": big}, turnuva.pools(big.first_month)
    lab.t.state["toplam"] = 300
    for _ in range(3):
        lab.step()
    lab.write_screen()
    e = veri.read_json(veri.screen_path(str(tmp_path)), None)
    assert e["sezon"]["deneme"] == 303 and e["sezon"]["sezonda"] == 3 and e["dersler"]["notlar"]
    assert "lig" not in e and not (tmp_path / "reports" / "ogrenme_1.4" / "lig.json").exists()  # canlı lig 1.7'ye kadar kapalı
    assert isinstance(e["haber"]["liste"], list) and isinstance(e["haber"]["son"], str)
    d = tmp_path / "reports" / "ogrenme_1.4"
    assert list((d / "gunluk").iterdir()) and list((d / "haftalik").iterdir()) and (d / "OKUBENI.md").exists()
    json.dumps(e, allow_nan=False)  # arayüz JSON'u NaN kabul etmez


def test_lab_process_start_stop_and_ui_state(tmp_path):
    code = ("import os,sys,time\n"
            "d=sys.argv[1]\n"
            "while not os.path.exists(os.path.join(d,'reports','ogrenme_1.4','dur')): time.sleep(.05)\n")
    p = LabProcess(str(tmp_path), command=[sys.executable, "-c", code, str(tmp_path)])
    assert p.on and not p.running()
    p.set_on(True)
    veri.write_json(veri.screen_path(str(tmp_path)), {"surum": 2, "ts": time.time(), "is": {"is": "x"}, "sezon": {"deneme": 5},
                                                         "testler": turnuva.TESTS, "sampiyonlar": [{"ad": "T", "not": 4}]})
    assert p.screen()["calisiyor"] and p.mini()["lider"] == {"ad": "T", "not": 4, "test": 7}
    with pytest.raises(ValueError):
        p.set_power("çok")
    p.set_power("tam")
    p.set_on(False)
    assert not p.running() and not p.screen()["acik"]
    again = LabProcess(str(tmp_path))
    assert not again.on and again.control["guc"] == "tam"  # tercih hatırlanır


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
        d = tmp_path / "reports" / "ogrenme_1.4"
        veri.write_atomic(str(d / "gunluk" / "2026-12-22.md"), "# Merhaba")
        assert api.lab_report("gunluk/2026-12-22.md") == {"ok": True, "data": "# Merhaba"}
        for bad in ("gunluk/../kontrol.json", "../../ayarlar.json", "gunluk/..%5Cx.md", "C:/x.md"):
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
    lab.mk, t = {"tr": market(400)}, [1_800_000_000]
    monkeypatch.setattr("moneyprint.lab.haber.time.time", lambda: t[0])
    for _ in range(6):
        lab.sync_news_history()
        t[0] += 30
    assert "haber" in lab.moods()


def test_packaged_files_reach_the_installer():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".github", "workflows", "release.yml"), encoding="utf-8") as f:
        text = f.read()
    for n in os.listdir(os.path.join(root, "moneyprint", "lab")):
        if n.endswith((".json", ".csv")):
            assert f"moneyprint/lab/{n};" in text
