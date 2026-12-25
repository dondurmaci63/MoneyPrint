"""1.4.7 gölge yarışı: geleceği görmeme, değişmeyen kayıt, söz hakkı kuralı, geri alma, adayın sağlamlık testi."""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from moneyprint.lab import golge, nesil, sinav, zihin
from moneyprint.lab.bot import DAY
from moneyprint.lab.zihin import Panel
from tests.test_beyin import FULL, brain, clone, mk, ready  # noqa: F401
from tests.test_v14 import market

RNG = np.random.default_rng(147)


# --- trend ve işlem bandı -------------------------------------------------------------------
def test_trend_does_not_see_the_future():
    long, short = (Panel(ready(market(n)), FULL) for n in (900, 800))
    a, b = golge.trend(long, "tam"), golge.trend(short, "tam")
    n = len(short.day)
    assert (long.day[:n] == short.day).all() and b.sum() > 0
    np.testing.assert_allclose(a[:n], b, atol=1e-9)
    assert (b >= 0).all() and b.sum(1).max() <= 1 + 1e-9


def test_trend_buys_strength_and_leaves_after_the_fall():
    up, down = np.linspace(100, 300, 400), np.linspace(299, 100, 200)
    s = golge.trend_signal(np.concatenate([up, down])[:, None])[:, 0]
    assert s[399] == 1 and s[-1] == 0
    s = golge.trend_signal(np.linspace(300, 100, 500)[:, None])
    assert s.max() == 0


def test_band_skips_small_trades_and_never_looks_ahead():
    w = np.array([[0.30], [0.31], [0.33], [0.0], [0.01]])
    r = np.zeros((5, 1))
    np.testing.assert_allclose(golge.band(w, r)[:, 0], [0.30, 0.30, 0.33, 0, 0])
    w, r = RNG.dirichlet(np.ones(6), 300)[:, :5], RNG.normal(0, 0.04, (300, 5))
    wild = r.copy()
    wild[200:] = 0.5
    a, b = golge.band(w, r), golge.band(w, wild)
    np.testing.assert_array_equal(a[:201], b[:201])  # 200. günün getirisi ancak ertesi günün payını etkiler
    assert a.sum(1).max() <= 1 + 1e-9


# --- kayıt --------------------------------------------------------------------------------
def pay(v=50.0):
    return {k: {"BTC_TRY": v} for k in golge.NAMES}


def test_shares_are_written_once_and_on_time(tmp_path):
    y = golge.Yaris(str(tmp_path / "golge.json"))
    g = 20_000 * DAY + DAY - 1
    assert not y.add(g, g + DAY, pay()) and not y.add(g, g - 5, pay())
    assert y.add(g, g + 1000, pay())
    before = (tmp_path / "golge.json").read_bytes()
    assert not y.add(g, g + 2000, pay(90.0)) and (tmp_path / "golge.json").read_bytes() == before
    with pytest.raises(ValueError):
        y.add(g + DAY, g + DAY + 1000, pay(120.0))
    (tmp_path / "golge.json").write_text("[]")
    with pytest.raises(ValueError):
        y.load()


def test_result_uses_the_day_after_tomorrow_and_pays_costs(tmp_path):
    y = golge.Yaris(str(tmp_path / "golge.json"))
    for d in (100, 101):
        y.add(d * DAY + DAY - 1, d * DAY + DAY + 9, pay())
    px = np.array([[100.0], [200.0], [220.0], [110.0]])
    d = SimpleNamespace(day=np.array([100, 101, 102]), coins=["BTC_TRY"], px=px[:3], btc=0)
    assert y.resolve(d) == 1
    d = SimpleNamespace(day=np.array([100, 101, 102, 103]), coins=["BTC_TRY"], px=px, btc=0)
    first = json.dumps(y.load()["kayit"][0])
    assert y.resolve(d) == 1 and json.dumps(y.load()["kayit"][0]) == first
    a, b = (x["sonuc"]["cekirdek"] for x in y.load()["kayit"])
    assert a == pytest.approx((0.5 * 0.10 - 0.5 * zihin.COST) * 100, abs=1e-4)
    held = 0.5 * 1.1 / 1.05
    assert b == pytest.approx((0.5 * -0.5 - (held - 0.5) * zihin.COST) * 100, abs=1e-4)


# --- söz hakkı ----------------------------------------------------------------------------
def fake(tmp_path, n, edge, soz=(), start=1000, bakis=0):
    """Öğrenen botlar ana karardan her gün 'edge' puan iyi; diğerleri ana kararla aynı."""
    noise, rows = np.random.default_rng(1).normal(0, 1, n), []
    for i in range(n):
        base = float(noise[i])
        rows.append({"gun": (start + i) * DAY, "yazildi": 0, "pay": pay(),
                     "sonuc": {"cekirdek": base, "ogrenen": base + edge + 0.05 * (-1) ** i, "trend": base, "uclu": base, "btc": base}})
    y = golge.Yaris(str(tmp_path / "golge.json"))
    golge.write_json(y.path, {"kayit": rows, "soz": list(soz), "bakis": bakis})
    return y


def test_voice_is_won_only_with_proof_and_only_on_look_days(tmp_path):
    y = fake(tmp_path, golge.LOOK - 1, 0.5)
    assert y.judge(1200) == [] and y.soz() == []
    y = fake(tmp_path, golge.LOOK, 0.5)
    assert len(y.judge(1200)) == 1 and y.soz() == [{"ad": "ogrenen", "bas": 1200, "son": None, "satir": 90}]
    assert y.judge(1200) == []  # aynı güne ikinci kez bakılmaz
    y = fake(tmp_path, golge.LOOK, 0.001)
    assert y.judge(1200) == [] and y.soz() == []  # küçük fark yetmez
    s = y.ozet()
    assert s["gun"] == 90 and [x["kod"] for x in s["satirlar"]] == [*golge.NAMES, "btc"] and [x["soz"] for x in s["satirlar"]] == [True, False, False, False, False]


def test_voice_is_lost_after_harm_but_not_on_old_days(tmp_path):
    old = [{"ad": "ogrenen", "bas": 1000, "son": None, "satir": 0}]
    y = fake(tmp_path, 180, -0.5, old, bakis=1)
    assert len(y.judge(1190)) == 1 and y.soz() == [{"ad": "ogrenen", "bas": 1000, "son": 1190, "satir": 0}]
    y = fake(tmp_path, 180, -0.5, [{"ad": "ogrenen", "bas": 1150, "son": None, "satir": 150}], bakis=1)
    assert y.judge(1190) == [] and y.soz()[0]["son"] is None  # söz aldıktan sonra 90 gün geçmedi


def test_voice_is_checked_again_after_exactly_ninety_days(tmp_path):
    """Günlük akış: son günün sonucu geç gelir, yine de zarar veren 90 yeni gün sonra bırakır."""
    full = fake(tmp_path, 180, 0.5).load()["kayit"]
    for x in full[90:]:
        x["sonuc"]["ogrenen"] = x["sonuc"]["cekirdek"] - 0.5 + x["gun"] // DAY % 2 * 0.1
    y, state = golge.Yaris(str(tmp_path / "golge.json")), {"kayit": [], "soz": [], "bakis": 0}
    for n in range(1, 181):  # n gün sonuçlandı, sonraki iki günün payı yazılı ama sonucu yok
        wait = [{k: v for k, v in x.items() if k != "sonuc"} for x in full[n:n + 2]]
        golge.write_json(y.path, {**state, "kayit": full[:n] + wait})
        y.judge(1000 + n + 1)
        state = y.load()
    assert state["soz"] == [{"ad": "ogrenen", "bas": 1091, "son": 1181, "satir": 90}]


@pytest.mark.parametrize("bad", [{"kayit": [{}], "soz": [], "bakis": 0}, {"kayit": [], "soz": [{}], "bakis": 0}])
def test_broken_diary_is_reported_not_crashed(tmp_path, bad):
    y = golge.Yaris(str(tmp_path / "golge.json"))
    golge.write_json(y.path, bad)
    with pytest.raises(ValueError):
        y.load()


def test_voice_changes_only_its_own_days(brain):  # noqa: F811
    s, z = brain.sys, brain.zs
    a, b = int(z.day[-200]), int(z.day[-100])
    talk = sinav.Sistem.__new__(sinav.Sistem)
    talk.__dict__.update(s.__dict__, soz=[{"ad": "trend", "bas": a, "son": b}])
    old, new, w = s.portfolio()[-1], talk.portfolio()[-1], z.parts[-1][0].day
    np.testing.assert_array_equal(old[w < a], new[w < a])
    assert not np.allclose(old[(w >= a) & (w < b)], new[(w >= a) & (w < b)])
    assert new.sum(1).max() <= 1 + 1e-6
    np.testing.assert_array_equal(talk.portfolio(soz=False)[-1], old)


# --- arka plan ----------------------------------------------------------------------------
def test_screen_shows_the_race_and_shares_match_the_decision(brain, mk, tmp_path, monkeypatch):  # noqa: F811
    last = int(brain.zs.parts[-1][0].ts[-1])
    monkeypatch.setattr("time.time", lambda: last / 1000 + 3600)
    brain = clone(brain, tmp_path)
    brain.yenile(mk)
    g = brain.screen()["golge"]
    assert g["yazilan"] == 1 and g["gun"] == 0 and [x["kod"] for x in g["satirlar"]] == [*golge.NAMES, "btc"]
    (x,) = brain.yaris.load()["kayit"]
    assert set(x["pay"]) == set(golge.NAMES)
    now = {q["coin"]: q["pay"] for q in brain.screen()["bugun"]["paylar"]}
    assert all(x["pay"]["cekirdek"][c] == pytest.approx(v, abs=0.06) for c, v in now.items())


def test_lucky_or_fragile_candidate_is_refused(brain, mk, tmp_path, monkeypatch):  # noqa: F811
    b = clone(brain, tmp_path)
    b.yenile(mk)
    both, n = b.train | b.check, len(b.zc.day)
    own = b.team.own[:, 0]
    good = np.where(both, 0.02 * np.sign(np.random.default_rng(3).normal(size=n)), 0)
    p = {"tip": "btc", "kapi": [["btc30", ">", 0.0]]}
    gain = lambda c: float(nesil.compare(b.team.add(c[:, None]), b.team.own, both)[0][0])  # noqa: E731
    assert own.shape == (n,) and np.isfinite(gain(good))
    monkeypatch.setattr(nesil, "neighbours", lambda *a: [])
    real = nesil.compare
    monkeypatch.setattr(nesil, "compare", lambda new, old, use: (np.where(np.arange(new.shape[1]) == 0, 5.0, 1.0), None, None))
    assert b._solid(p, good, 1)
    monkeypatch.setattr(nesil, "compare", lambda new, old, use: (np.full(new.shape[1], 5.0), None, None))
    assert not b._solid(p, good, 1)  # kaydırılmış kopyalar da aynı kazancı veriyor: şans
    monkeypatch.setattr(nesil, "compare", real)


def test_neighbours_move_one_number_by_one_step():
    market_grid = {"btc30": [-0.1, 0.0, 0.1]}
    p = {"tip": "coin", "bilgi": "guc", "x": 2, "k": 3, "kapi": [["btc30", ">", 0.0]]}
    out = nesil.neighbours(p, {"guc": [1, 2, 3]}, market_grid)
    assert len(out) == 6 and all(sum(q[k] != p[k] for k in p) == 1 for q in out) and p["kapi"] == [["btc30", ">", 0.0]]
