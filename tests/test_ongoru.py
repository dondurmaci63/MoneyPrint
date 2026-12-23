"""Öngörü: geleceğe bakmama, kapsama, kasa ve canlı karne kuralları."""

from types import SimpleNamespace

import numpy as np
import pytest

from moneyprint.lab import ongoru
from moneyprint.lab.bot import DAY
from moneyprint.lab.zihin import _vol

END = DAY - 1


def panel(days=900, coins=6, seed=1):
    rng = np.random.default_rng(seed)
    vol = np.exp(np.convolve(rng.normal(0, 1, days + 29), np.ones(30) / 30, "valid") * 2) * 0.03
    px = 100 * np.exp(np.cumsum(rng.normal(0, 1, (days, coins)) * vol[:, None], 0))
    day = np.arange(18000, 18000 + days)
    names = ["BTC_TRY"] + [f"C{i}_TRY" for i in range(1, coins)]
    return SimpleNamespace(px=px, vol=_vol(px), day=day, ts=day * DAY + END, btc=0, coins=names,
                           use={"tam": np.ones((days, coins), bool)})


def run(d, banned=None):
    return ongoru.tahmin(d, d.use["tam"], np.zeros(len(d.px), bool) if banned is None else banned)


def test_no_future():
    a, b = panel(), panel()
    b.px[600:] *= np.exp(np.random.default_rng(9).normal(0, 0.2, b.px[600:].shape))
    b.vol = _vol(b.px)
    x, y = run(a), run(b)
    for k in x:
        np.testing.assert_array_equal(x[k][:600], y[k][:600])


def test_coverage_and_skill_report():
    d = panel(1500)
    t = run(d)
    s = ongoru.beceri(d, t, np.arange(1500) >= 300, np.zeros(1500, bool))
    assert 70 < s["model"]["kapsama"] < 90 and s["taban"]["pinball"] > 0
    assert np.isnan(t["alt"][:ongoru.START]).all()


def test_banned_days_never_train():
    a, b = panel(), panel()
    banned = np.arange(900) >= 500
    b.px[500:] *= 1.5  # kasadaki sıçrama 90 günlük pencereden çıkınca iz bırakmamalı
    b.vol = _vol(b.px)
    x, y = run(a, banned), run(b, banned)
    np.testing.assert_allclose(x["alt"][600:], y["alt"][600:])


def test_crash_hidden_without_evidence():
    d = panel()
    t = run(d)
    noise = np.random.default_rng(3).random(900)
    assert not ongoru._proven(noise, np.full(900, 0.5), np.zeros(900), np.zeros(900, bool))[:300].any()
    assert ongoru._proven(np.zeros(900), np.full(900, 0.5), np.zeros(900), np.zeros(900, bool))[-1]
    assert np.all(np.isnan(t["cokus"]) | (t["cokus"] == t["cokus_ham"]))


def test_karne_rules(tmp_path):
    d = panel(40, 3)
    k = ongoru.Karne(str(tmp_path / "karne.json"))
    gun = int(d.ts[20])
    args = ({"BTC_TRY": (-90, 900), "C1_TRY": (50, 60)}, {"BTC_TRY": 50})
    assert not k.add(gun, gun + DAY, *args)  # ertesi kapanıştan sonra
    assert not k.add(gun, gun, *args)
    assert k.add(gun, gun + 1000, *args)
    assert not k.add(gun, gun + 2000, {"BTC_TRY": (0, 1)}, {})
    assert k.ozet()["n"] == 0 and k.ozet()["isabet"] is None
    cut = SimpleNamespace(**{**vars(d), "px": d.px[:23], "day": d.day[:23], "vol": d.vol[:23]})
    assert k.resolve(cut) == 1  # yalnız portföy
    assert k.resolve(d) == 1
    assert k.resolve(d) == 0
    o = k.ozet()
    move = d.px[22, 0] / d.px[21, 0] - 1
    assert o["n"] == 1 and o["isabet"] == 50.0
    assert o["getiri"] == pytest.approx((0.5 * move - 0.5 * ongoru.COST) * 100, abs=0.051)
    assert o["son"][-1]["oldu"] == pytest.approx((d.px[28, 0] / d.px[21, 0] - 1) * 100, abs=0.051)


def test_karne_rejects_bad_input_and_keeps_corrupt_file(tmp_path):
    path = tmp_path / "karne.json"
    k = ongoru.Karne(str(path))
    for ranges, shares in (({"A": (2, 1)}, {}), ({"A": (np.nan, 1)}, {}), ({}, {"A": 120}), ({}, {"A": 60, "B": 60})):
        with pytest.raises(ValueError):
            k.add(END, END + 1, ranges, shares)
    path.write_text("{bozuk", encoding="utf-8")
    with pytest.raises(ValueError):
        k.add(END, END + 1, {}, {})
    assert path.read_text(encoding="utf-8") == "{bozuk"
