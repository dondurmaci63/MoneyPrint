"""Öngören sistem: geleceği görmeme, ekip hesabı, çırak kararları, sınav, hata defteri, kaldığı yerden sürme."""

import json
import os
import time

import numpy as np
import pytest

from moneyprint.lab import beyin, defter, istatistik, nesil, sinav, veri, worker, zihin
from moneyprint.lab.beyin import Beyin
from moneyprint.lab.haber import NewsData
from moneyprint.lab.kaynak import Kaynaklar
from moneyprint.lab.worker import NAMES
from tests.test_v14 import FakeNews, FakeSource, market, world

FULL = {"egitim": None, "yeni": None, "tam": None}


def ready(m):
    m.attach({}, frozenset(m.candles["1d"]))
    return m


@pytest.fixture(scope="module")
def mk():
    return {"tr": ready(market(1950)), "kuresel": ready(world())}


@pytest.fixture(scope="module")
def brain(mk, tmp_path_factory):
    d = tmp_path_factory.mktemp("beyin")
    b = Beyin(str(d / "rapor"), str(d / "tahmin"), NAMES)
    b.yenile(mk)
    return b


def clone(brain, tmp_path) -> Beyin:
    """Aynı modelleri kullanan ama kendi raporuna yazan taze sistem."""
    return Beyin(str(tmp_path / "rapor"), brain.cache, NAMES)


# --- geleceği görmeme --------------------------------------------------------------------
def test_past_decisions_do_not_change_when_new_days_arrive():
    roster = [p for _, _, p in nesil.CORE]
    out = []
    for days in (1000, 900):
        d = zihin.Panel(ready(market(days)), FULL)
        z = nesil.Zincir(d, None, sinav.KASA, "tam")
        out.append((sinav.Sistem(z, zihin.Hafiza(z.x, z.usable), roster), z))
    (long, zl), (short, zs) = out
    n = len(zs.day) - 1  # son günün sonucu kısa veride henüz yok
    assert n > 800 and (zl.day[:n] == zs.day[:n]).all() and short.p.sum() > 0
    np.testing.assert_allclose(long.p[:n], short.p[:n], atol=1e-5)
    np.testing.assert_allclose(long.brake[:n], short.brake[:n], atol=1e-5)
    np.testing.assert_allclose(long.portfolio()[0][:n], short.portfolio()[0][:n], atol=1e-5)


def test_candidates_never_see_exam_or_vault_days(brain):
    z = brain.zc
    seen = z.day[brain.train | brain.check]
    lo, hi = (nesil.day_of(x) for x in sinav.KURESEL_SINAV)
    assert z.day[-1] < nesil.day_of(sinav.SINAV_START) and not ((seen >= lo) & (seen <= hi)).any()
    vault = brain.zs.between(*sinav.KASA)
    assert vault.any() and not brain.zs.usable[vault].any()
    # kasadaki getiriler ne olursa olsun sistemin kararı aynı kalır
    r = np.stack([brain.zs.returns(p) for p in brain.core], 1)
    wild = r.copy()
    wild[vault] = 0.5
    np.testing.assert_allclose(brain.h.shares(brain.h.scores(wild)), brain.h.shares(brain.h.scores(r)), atol=1e-6)


def test_exam_days_do_not_change_which_candidates_look_good(brain):
    r = np.stack([brain.zc.returns(p) for p in brain.core if p["tip"] != "model"], 1)
    wild, use = r.copy(), brain.train | brain.check
    exam = brain.zc.between(*sinav.KURESEL_SINAV)
    wild[exam] *= -1
    a, b = (nesil.compare(nesil.Ekip(brain.hc, v[:, :-3]).add(v[:, -3:]), nesil.Ekip(brain.hc, v[:, :-3]).own, use) for v in (r, wild))
    first = np.flatnonzero(use)[0]  # sınavın son gününün kararı ilk eğitim gününde sonuçlanır; hafıza onu da bilmez
    assert exam.sum() > 700 and first > 0
    np.testing.assert_allclose(a[0], b[0], atol=1e-3)
    np.testing.assert_array_equal(a[2], b[2])


def test_changed_history_gets_new_predictions():
    m = ready(market(900))
    a = zihin.Panel(m, FULL)
    c = m.candles["1d"]["BTC_TRY"]
    c[300].close *= 1.01
    assert zihin.Panel(m, FULL).stamp != a.stamp


def test_closing_during_the_books_keeps_exam_count(brain, mk, tmp_path, monkeypatch):
    b = clone(brain, tmp_path)
    monkeypatch.setattr(defter, "mistakes", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        b.yenile(mk)
    monkeypatch.undo()
    again = clone(brain, tmp_path)
    assert len(again.s["sinavlar"]) == 1 and again.exam["no"] == 1
    again.yenile(mk)
    assert len(again.s["sinavlar"]) == 1 and again.ready


def test_cut_chain_equals_the_beginning_of_the_full_chain(brain):
    n = len(brain.zc.day)
    for p in brain.core:
        if p["tip"] != "model":
            np.testing.assert_allclose(brain.zc.returns(p)[:-1], brain.zt.returns(p)[:n - 1], atol=1e-6)


# --- ekip hesabı --------------------------------------------------------------------------
def test_fast_team_math_equals_full_recompute():
    rng = np.random.default_rng(3)
    h = zihin.Hafiza(rng.normal(size=(700, 5)), np.ones(700, bool))
    r, c = rng.normal(0.002, 0.02, (700, 4)), rng.normal(0.004, 0.02, (700, 2))
    own = lambda x: nesil.Ekip(h, x).own[:, 0]  # noqa: E731
    t = nesil.Ekip(h, r)
    p, _, _ = zihin.decide(h, r)
    np.testing.assert_allclose(t.own[1:, 0], (p[:-1] * r[1:]).sum(1), atol=1e-5)
    for i in range(2):
        np.testing.assert_allclose(t.add(c)[:, i], own(np.column_stack([r, c[:, i]])), atol=1e-5)
    for i in range(4):
        np.testing.assert_allclose(t.drop()[:, i], own(np.delete(r, i, 1)), atol=1e-5)
        np.testing.assert_allclose(t.swap([0, 1, 2, 3], c[:, 0])[:, i], own(np.column_stack([np.delete(r, i, 1), c[:, 0]])), atol=1e-5)
    np.testing.assert_allclose(t.without([0, 2]), own(r[:, [1, 3]]), atol=1e-5)


def test_verdict_needs_enough_new_days():
    v = nesil.verdict
    assert v(nesil.JOIN - 1, 50, 9) == v(nesil.JOIN - 1, -50, -9) == "izle"
    assert v(nesil.JOIN, 5, 1.5) == "katil" and v(nesil.JOIN, -5, -1) == "gonder"
    assert v(nesil.JOIN, 5, 0.5) == "izle" and v(nesil.LAST, 5, 0.5) == "gonder"


def test_generations_find_apprentices_only_from_training(brain, mk, tmp_path):
    b = clone(brain, tmp_path)
    b.yenile(mk)
    before = b.sys.p.copy()
    b.nesil()
    b.nesil()
    assert b.s["no"] == 2 and 500 < b.s["denenen"] <= 1000 and b.s["bugun"] == b.s["denenen"]
    assert len(b._seen) == b.s["denenen"]  # aynı tarif ikinci kez denenmez
    assert len(b.s["ciraklar"]) <= nesil.SLOTS and all(x["dogum"] == int(b.zs.day[-1]) for x in b.s["ciraklar"])
    b.yenile(mk)
    assert not b.s["katilan"]  # yaşanmış günlerle kimse ekibe giremez
    np.testing.assert_array_equal(b.sys.p, before)


def test_full_bench_changes_only_when_the_team_gets_better(brain, mk, tmp_path, monkeypatch):
    b = clone(brain, tmp_path)
    b.yenile(mk)
    monkeypatch.setattr(nesil, "SLOTS", 2)
    monkeypatch.setattr(nesil, "nominate", lambda team, c, tr, ch, most: [{"i": i, "puan": 9.0, "katki": 9.0} for i in range(most)])
    monkeypatch.setattr(b, "_solid", lambda *a: True)
    both, use = b.train | b.check, []
    for _ in range(6):
        b.nesil()
        o = b.team.own[both, 0]
        use.append(float((o - nesil.RISK * o * o).mean()))
    assert len(b.s["ciraklar"]) == 2 and use == sorted(use)


def test_joining_expert_leaves_the_past_untouched_and_state_survives_restart(brain, mk, tmp_path, monkeypatch):
    b = clone(brain, tmp_path)
    b.yenile(mk)
    before, day = b.sys.p.copy(), int(b.zs.day[-1])
    p = {"tip": "btc", "kapi": [["btc30", ">", 0.0]]}
    b.s["ciraklar"] = [{"p": p, "ad": "Deneme", "tur": "yükseliş", "no": 1, "dogum": day - 100, "puan": 1.2, "katki": 1.0, "gun": 0}]
    monkeypatch.setattr(nesil, "verdict", lambda d, g, t: "katil" if d == 100 else "izle")
    b.yenile(mk)
    x = b.s["katilan"][0]
    assert x["katildi"] == day and x["gun"] == 100 and b.s["eklenen"] == 1 and not b.s["ciraklar"]
    np.testing.assert_allclose(b.sys.p[:-1, :-1], before[:-1], atol=1e-9)
    assert (b.sys.p[:-1, -1] == 0).all()
    hidden = b.zs.day[b.zs.between(*sinav.KASA)]
    assert len(hidden) and not any(set(q["gun"]) & set(hidden.tolist()) for q in b.family)  # kasa sonucu dosyaya yazılmaz
    assert len(b.family) == 2 and len(b.s["sinavlar"]) == 2  # değişen ekip yeniden sınanır, şans testi ikisini de sayar
    again = Beyin(b.dir, b.cache, NAMES)
    assert json.dumps(again.s) == json.dumps(b.s) and again.exam == json.loads(json.dumps(b.exam))
    again.yenile(mk)
    assert len(again.s["sinavlar"]) == 2 and len(again.family) == 2  # aynı gün, aynı ekip: yeni sınav sayılmaz
    assert "Deneme" in [q["ad"] for q in again.staff()]


def test_daily_search_has_a_limit_and_memory_stays_small(brain, mk, tmp_path, monkeypatch):
    b = clone(brain, tmp_path)
    b.yenile(mk)
    b.s.update(bugun=beyin.DAILY - 500, denenen=100_000)
    assert not b.rested
    b.nesil()
    assert b.rested and b.s["denenen"] == 100_500 and len(b._seen) == 500
    monkeypatch.setattr(beyin, "SEEN", 1000)
    b.nesil()
    assert not b._seen and b.s["denenen"] == 101_000  # tarif hafızası boşalır, deneme sayısı silinmez
    monkeypatch.setattr(nesil, "fresh", lambda *a: [])
    b._seen.add("x")
    b.nesil()
    assert not b._seen and b.s["denenen"] == 101_000  # yeni tarif kalmadıysa baştan başlar, takılmaz
    b.yenile(mk)
    assert b.rested and not b.s["katilan"]  # aynı gün: sayaç sürer; ne kadar denenirse denensin geçmişle katılım yok
    b.s["gun"] -= 1
    b._seen.add("x")
    b.yenile(mk)
    assert not b.rested and b.s["denenen"] == 101_000 and b._seen  # yeni gün hak verir, eski tarifler unutulmaz


# --- sınav --------------------------------------------------------------------------------
def test_every_level_is_harder_than_the_one_before():
    assert len(sinav.TESTS) == 19 and sinav.TESTS["sans"][2][-1] == 0.05
    for code, (_, _, lim) in sinav.TESTS.items():
        assert len(lim) == len(sinav.LEVELS) == 5
        assert list(lim) == sorted(set(lim), reverse=code in sinav.LESS), code


def test_level_counts_only_unbroken_steps_and_vault_waits(brain):
    step = lambda *ok: [{"gecti": x} for x in ok]  # noqa: E731
    assert sinav.level(step(True, True, False, True, True)) == 2 and sinav.level(step(False, True)) == 0
    e = brain.exam
    assert [len(x["testler"]) for x in e["basamaklar"]] == [19] * 5
    assert e["seviye"] == sinav.level(e["basamaklar"])
    assert e["seviye"] == 5 or brain.s["kasa"] is None


def test_missing_measurement_never_passes():
    assert not any(t["gecti"] for x in sinav.judge({}) for t in x["testler"])


def test_vault_opens_once_after_the_last_level(brain, mk, tmp_path, monkeypatch):
    b, calls = clone(brain, tmp_path), []
    real = sinav.vault
    monkeypatch.setattr(sinav, "level", lambda ladder: 5)
    monkeypatch.setattr(sinav, "vault", lambda *a: calls.append(1) or real(*a))
    b.yenile(mk)
    b.yenile(mk)
    assert calls == [1] and b.s["kasa"]["acildi"] and "BTC" in b.s["kasa"]["metin"]


# --- hata defteri ---------------------------------------------------------------------------
def test_closing_while_schools_live_stops_and_continues(brain, mk, tmp_path):
    b = clone(brain, tmp_path)
    b.cache = str(tmp_path / "taze")
    calls = []

    def tick(pct):
        calls.append(pct)
        if len(calls) > 30:
            raise worker.Dur
    with pytest.raises(worker.Dur):
        b.yenile(mk, tick=tick)
    assert not b.ready and 0 < calls[-1] < 100
    b.yenile(mk)
    np.testing.assert_allclose(b.sys.p, brain.sys.p, atol=1e-6)


def test_mistake_book_tells_learned_from_not_learned():
    n = 1600
    x = np.zeros((n, 5))
    x[:, 0] = np.where(np.arange(n) % 2, 1.0, -1.0)  # tek günler yükseliş, çift günler düşüş
    x[:, 1] = x[:, 0]
    r = np.zeros(n)
    up = np.flatnonzero(x[:-1, 0] > 0) + 1
    r[up[:150]], r[up[150:]] = -0.01, 0.01  # yükselişte önce kaybedip sonra kazanıyor
    down = np.flatnonzero(x[:-1, 0] < 0) + 1
    r[down] = -0.01
    rows = {q["ad"]: q for q in defter.mistakes(x, np.ones(n, bool), r, np.full(n, 0.5))}
    assert len(rows) == 8
    a, b = rows["Yükseliş, sakin"], rows["Düşüş, sakin"]
    assert a["ilk"] < 0 < a["sonra"] and "sonra kazanmaya başladı" in a["ders"]
    assert b["sonra"] <= b["ilk"] < 0 and "öğrenemedi" in b["ders"]
    assert rows["Düşüş, sert"]["ilk"] is None


def test_luck_test_stays_strict():
    rng = np.random.default_rng(5)
    passed = 0
    for _ in range(60):
        rows = [istatistik.alpha(rng.normal(0, 0.03, 180), rng.normal(0, 0.05, 180)) for _ in range(20)]
        passed += float(istatistik.luck(rows)[-1]) <= sinav.TESTS["sans"][2][-1]
    assert passed <= 6  # becerisiz ekipler en üst basamağı neredeyse hiç geçemez


# --- ekran ve arka plan ----------------------------------------------------------------------
def test_screen_is_complete_and_valid_json(brain):
    s = brain.screen()
    text = json.dumps(s, allow_nan=False)
    assert len(text) < 400_000 and s["surum"] == 6 and len(s["nesil"]["kadro"]) >= len(nesil.CORE)
    t = s["bugun"]
    assert abs(sum(x["pay"] for x in t["paylar"]) + t["dolar"] - 100) < 5 and 0 <= t["dolar"] <= 100 and t["neden"]
    assert len(s["hatalar"]) == 8 and s["veri_karnesi"] and s["egriler"]["sistem"]
    brain.s["denenen"], old = 1_234_567, brain.s["denenen"]
    assert any(x.startswith("1.234.567 aday denendi, ") for x in brain.lessons())
    brain.s["denenen"] = old


def test_worker_learns_without_a_break_and_writes_reports(brain, mk, tmp_path, monkeypatch):
    monkeypatch.setattr("moneyprint.lab.haber.PACKED", str(tmp_path / "yok.csv"))
    lab = worker.Lab(str(tmp_path), news=NewsData(str(tmp_path), FakeNews()), sources=Kaynaklar(str(tmp_path), FakeSource()))
    lab.brain.cache = brain.cache
    lab.mk, lab.dirty = mk, True
    monkeypatch.setattr(lab, "sync", lambda: None)
    monkeypatch.setattr(lab, "pause", lambda s: None)
    seen = []
    lab.brain.s["bugun"] = 100_000
    wrote = []
    monkeypatch.setattr(lab, "reports", lambda f=lab.reports: wrote.append(1) or f())
    for i in range(4):
        if i == 3:
            lab.last["rapor"] -= worker.REPORT_EVERY + 1
        lab.step()
        lab.write_screen()
        e = json.loads(open(veri.screen_path(str(tmp_path)), encoding="utf-8").read(), parse_constant=pytest.fail)
        seen.append(e["is"]["is"].split(";")[0])
    assert seen == ["Öğrenen botlar günleri yaşıyor ve ders çıkarıyor", *["Yeni uzmanlar deneniyor"] * 3]
    assert lab.dir.endswith("ogrenme_1.4.6") and lab.brain.s["no"] == 3 and e["raporlar"]
    assert len(wrote) == 2  # yenilenince ve sonra saatte bir
    for name in e["raporlar"]:
        assert open(os.path.join(lab.dir, *name.split("/")), encoding="utf-8").read().startswith("# ")


def test_new_candles_are_asked_once_after_the_day_closes(tmp_path, monkeypatch):
    monkeypatch.setattr("moneyprint.lab.haber.PACKED", str(tmp_path / "yok.csv"))
    lab = worker.Lab(str(tmp_path), news=NewsData(str(tmp_path), FakeNews()))
    asked = []
    monkeypatch.setattr(lab.world, "ready", lambda: True)
    monkeypatch.setattr(lab, "_download", lambda ds, what: asked.append(what) or False)
    midnight = 1_800_000_000 // 86400 * 86400

    def at(now, son):
        asked.clear()
        lab.last["veri_dene"] = 0.0
        lab.data.state["son"] = son
        monkeypatch.setattr(time, "time", lambda: now)
        lab.sync()
        return len(asked)

    close = midnight + worker.AFTER_CLOSE
    assert at(close - 1, midnight - 3600) == 0  # gün kapandı ama mum henüz kesinleşmedi
    assert at(close, midnight - 3600) == 1
    assert at(close + 3600, close) == 0  # bugünün verisi alındı
    lab.sync()
    assert not asked
