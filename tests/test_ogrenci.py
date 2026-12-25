"""1.4.6 öğrenen botlar ve ders defteri: geleceği görmeme, kaldığı yerden sürme, kasa günleri, yeni okul, çöküş bulma."""

import numpy as np
import pytest

from moneyprint.lab import nesil, sinav, zihin
from moneyprint.lab.ders import Ders
from moneyprint.lab.ogrenci import Gecmis, Okul
from tests.test_beyin import FULL, ready
from tests.test_v14 import market

N = 800


def life(n=N, usable=None, experts=4, live=None):
    """Durumu bilen uzmanın kazandığı sahte bir geçmiş."""
    rng = np.random.default_rng(3)
    x = np.cumsum(rng.normal(0, 0.15, (N, 4)), 0) * 0.3
    r = rng.normal(0, 0.02, (N, 5))
    r[1:, 0] += 0.01 * np.sign(x[:-1, 0])
    use = np.ones(N, bool) if usable is None else usable
    return Gecmis(r[:n, :experts], x[:n], use[:n], None if live is None else live[:n])


@pytest.fixture(scope="module")
def full():
    return Okul(1).run(life())


def test_school_never_changes_the_past(full):
    short = Okul(1).run(life(700))
    np.testing.assert_allclose(full.p[:699], short.p[:699], atol=1e-5)
    assert full.changed > 5 and full.p.sum() > 0 and full.p.sum(1).max() <= 1 + 1e-5


def test_resumed_school_equals_one_lived_from_the_start(full, tmp_path):
    for n in (500, 640, N):
        s = Okul(1).run(life(n), str(tmp_path))
    assert np.array_equal(s.p, full.p) and np.array_equal(s.genes, full.genes)


def test_closing_midway_continues_from_there(full, tmp_path):
    def tick(done):
        if done > 0.6:
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        Okul(1).run(life(), str(tmp_path), tick)
    seen = []
    s = Okul(1).run(life(), str(tmp_path), seen.append)
    assert seen[0] > 0.6 and np.array_equal(s.p, full.p)


def test_broken_or_foreign_cache_starts_over(full, tmp_path):
    Okul(1).run(life(), str(tmp_path))
    f = tmp_path / "okul-1.npz"
    f.write_bytes(f.read_bytes()[:2000])  # elektrik gitti, dosya yarım kaldı
    assert np.array_equal(Okul(1).run(life(), str(tmp_path)).p, full.p)
    raw = bytearray(f.read_bytes())
    raw[raw.index(b"PK\x01\x02") + 6] = 102  # tek bayt bozuldu: numpy bunu NotImplementedError ile bildirir
    f.write_bytes(bytes(raw))
    assert np.array_equal(Okul(1).run(life(), str(tmp_path)).p, full.p)
    live = np.ones((N, 5), bool)
    live[:, 4] = False
    Okul(1).run(life(experts=5, live=live), str(tmp_path))  # 5 uzmanlı ekip, sonra yeniden 4
    assert np.array_equal(Okul(1).run(life(), str(tmp_path)).p, full.p)


def test_joining_expert_is_silent_until_it_joins(full, tmp_path):
    Okul(1).run(life(600), str(tmp_path))
    live = np.ones((N, 5), bool)
    live[:700, 4] = False
    s = Okul(1).run(life(experts=5, live=live), str(tmp_path))
    assert not s.p[:700, 4].any()
    np.testing.assert_allclose(s.p[:700, :4], full.p[:700], atol=1e-5)


def test_school_and_lessons_never_learn_from_vault_days():
    use = np.ones(N, bool)
    use[400:500] = False
    a, b = life(usable=use), life(usable=use)
    b.next[400:500], b.sq[400:500] = 0.5, 0.25  # kasada ne olursa olsun kararlar aynı kalır
    p, q = Okul(1).run(a).p, Okul(1).run(b).p
    np.testing.assert_allclose(p[500:], q[500:], atol=1e-5)
    r, inv = a.r.astype(float), np.ones((N, 4))
    wild = r.copy()
    wild[401:501] = 0.5
    share = np.full((N, 4), 0.1)
    np.testing.assert_allclose(Ders(a.x, use, share, r, inv).act, Ders(a.x, use, share, wild, inv).act)


def test_lessons_are_learned_kept_and_never_rewrite_the_past():
    g = life()
    r, inv, p = g.r.astype(float), np.ones((N, 4)), np.full((N, 4), 0.05)
    p[:, 0] = 0.0
    r[1:, 0] = 0.02 * np.sign(g.x[:-1, 0]) + r[1:, 1] * 0.2  # BTC, uzun vadeli ortalamasının üstündeyken hep kazandırıyor
    long, short = Ders(g.x, g.usable, p, r, inv), Ders(g.x[:650], g.usable[:650], p[:650], r[:650], inv[:650])
    np.testing.assert_allclose(long.p[:650], short.p, atol=1e-9)
    assert not long.act[:300].any() and long.act[:, 1].max() > 0.5
    assert (long.p * inv).sum(1).max() <= 1 + 1e-9
    book = long.book(np.arange(N))
    assert book[0]["durum"] == "uygulanıyor" and book[0]["guc"] > 0 and all(x["ogrenildi"] >= 299 for x in book)


def test_new_school_speaks_only_after_its_birthday():
    d = zihin.Panel(ready(market(900)), FULL)
    z = nesil.Zincir(d, None, sinav.KASA, "tam")
    h, roster = zihin.Hafiza(z.x, z.usable), [p for _, _, p in nesil.CORE]
    g = Gecmis(np.stack([z.returns(p) for p in roster], 1), z.x, z.usable)
    one, two = Okul(1).run(g), Okul(2).run(g)
    k = len(z.day) - 60
    old = sinav.Sistem(z, h, roster, okul=[(one, 0)])
    new = sinav.Sistem(z, h, roster, okul=[(one, 0), (two, int(z.day[k]))])
    np.testing.assert_allclose(old.ogr[:k + 1], new.ogr[:k + 1], atol=1e-9)
    assert not np.allclose(old.ogr[k + 1:], new.ogr[k + 1:])
    np.testing.assert_array_equal(old.p, new.p)  # okullar gölgede: ana karara karışmaz


def test_crashes_are_found_from_top_to_bottom():
    day = np.arange(60)
    px = np.concatenate([np.linspace(100, 120, 10), np.linspace(115, 60, 20), np.linspace(65, 130, 15), np.linspace(128, 110, 15)])
    btc = np.concatenate([[0], px[1:] / px[:-1] - 1])
    (c,) = sinav.crashes(day, btc)
    assert (c["bas"], c["dip"]) == (9, 29) and px[c["son"]] >= 120 and px[c["son"] - 1] < 120
    btc[30:] = 0
    assert sinav.crashes(day, btc)[0]["son"] is None
