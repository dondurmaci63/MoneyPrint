import json
import random
from datetime import datetime

import pytest
import requests

from moneyprint.canli import karne
from moneyprint.canli.cuzdan import TR, Cuzdan, basa_bas, gun_no, satis_vadesi, yeni_hesap
from moneyprint.canli.fiyat import SUNUCULAR, Fiyat, FiyatHatasi
from moneyprint.canli.gosterge import birlestir, supertrend
from moneyprint.canli.motor import Motor
from moneyprint.models import Candle

SN = {"1m": 60, "5m": 300, "1h": 3600, "4h": 14400, "1d": 86400}


def saat(h, m=0, g=10):
    return datetime(2026, 12, g, h, m, tzinfo=TR).timestamp()


def mum(ts, o, h=None, l=None, c=None, v=1.0, sn=60):
    c = o if c is None else c
    return Candle(int(ts * 1000), o, max(o, c) if h is None else h, min(o, c) if l is None else l, c, v,
                  int((ts + sn) * 1000) - 1)


class SahteFiyat:
    def __init__(self):
        self.veri = {}
        self.hata = False

    def koy(self, coin, aralik, mumlar):
        self.veri[(coin, aralik)] = mumlar

    def mumlar(self, coin, aralik, limit, start=None):
        if self.hata:
            raise FiyatHatasi("ağ yok")
        m = self.veri.get((coin, aralik), [])
        return [c for c in m if c.open_time >= start][:limit] if start is not None else m[-limit:]


class SahteHaber:
    def __init__(self):
        self.c, self.x, self.u, self.k = None, None, None, set()

    def ciddi(self, coin, once):
        return self.c

    def cikis(self, coin, once):
        return self.x

    def uyari(self, coin, once):
        return self.u

    def kaldirilan(self):
        return self.k


AYAR = {"saat_bas": 9, "saat_son": 24, "butce": 10000}
COINLER = lambda: {"BTC": {"ad": "Bitcoin"}, "AAA": {"ad": "A"}}


def motor(tmp_path, ayar=AYAR):
    mesaj = []
    m = Motor(str(tmp_path), SahteFiyat(), SahteHaber(), mesaj.append, dict(ayar), coinler=COINLER)
    m.mesaj = mesaj
    return m


def pozisyon(tmp_path, t, giris=100.0):
    """t anında alınmış açık pozisyonlu motor; coin listesi boş (yeni alış olmaz)."""
    m = motor(tmp_path)
    m._yukle(t)
    m._k["evren"] = {"gun": gun_no(t), "liste": [], "elenen": [], "tekrar": None}
    m._cuzdan("bot").al("AAA", giris, t, t - 300)
    return m


def akit(m, t, *satirlar):
    """t'den başlayarak dakikalık mumları (o,h,l,c) tek tek canlı verir."""
    eski = m.fiyat.veri.get(("AAA", "1m"), [])
    for i, (o, h, l, c) in enumerate(satirlar):
        eski = eski + [mum(t + 60 * i, o, h, l, c)]
        m.fiyat.koy("AAA", "1m", eski)
        m.adim(t + 60 * (i + 1) + 6)


def duz(f, n=1):
    return [(f, f, f, f)] * n


def acik(m):
    return m.durum()["cuzdan"]["acik"]


def islem(m):
    return m.durum()["islemler"][0]


# --- gösterge ve fiyat ----------------------------------------------------------
def test_supertrend_donus():
    cikan = [mum(i * 300, 100 + i, 101 + i, 99 + i, 100.5 + i, sn=300) for i in range(30)]
    assert supertrend(cikan)[-1]
    assert not supertrend(cikan + [mum(30 * 300, 129, 129, 80, 81, sn=300)])[-1]


def test_birlestir_yarim_dilimi_atar():
    bes = [mum(i * 300, i + 1, v=2, sn=300) for i in range(5)]
    b = birlestir(bes, 15)
    assert len(b) == 1 and (b[0].open, b[0].close, b[0].high, b[0].volume) == (1, 3, 3, 6)
    assert len(birlestir(bes + [mum(1500, 6, sn=300)], 15)) == 2
    assert bes[0].high == 1  # girdi değişmez


class Yanit:
    def __init__(self, kod, veri):
        self.kod, self.veri = kod, veri

    def raise_for_status(self):
        if self.kod >= 400:
            raise requests.HTTPError(str(self.kod))

    def json(self):
        return self.veri


class Oturum:
    def __init__(self, yanitlar):
        self.yanitlar, self.istekler = yanitlar, []

    def get(self, url, params=None, timeout=None):
        self.istekler.append((url, params))
        return self.yanitlar[url]


def test_fiyat_sunuculari_sirayla_dener():
    satir = [[0, "1", "2", "0.5", "1.5", "10", 59999, "0"]]
    o = Oturum({SUNUCULAR[0]: Yanit(451, None), SUNUCULAR[1]: Yanit(200, {"code": 0, "msg": "yok"}),
                SUNUCULAR[2]: Yanit(200, satir)})
    f = Fiyat(o)
    assert f.mumlar("btc", "1m", 5000, start=7)[0].close == 1.5
    assert o.istekler[0][1] == {"symbol": "BTCUSDT", "interval": "1m", "limit": 1000, "startTime": 7}
    o.istekler.clear()
    f.mumlar("BTC", "1m", 1)
    assert [u for u, _ in o.istekler] == [SUNUCULAR[2]]
    o.yanitlar[SUNUCULAR[2]] = Yanit(500, None)
    with pytest.raises(FiyatHatasi):
        f.mumlar("BTC", "1m", 1)


# --- çıkış kuralları --------------------------------------------------------------
def test_stop_sinirda_ve_boslukta(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    akit(m, t, (100, 100, 98.01, 99))
    assert acik(m)
    akit(m, t + 60, (99, 99, 98.0, 98.5))
    assert not acik(m) and islem(m)["cikis"] == pytest.approx(98)
    m = pozisyon(tmp_path / "b", t)
    akit(m, t, (100, 100, 100, 100), (95, 96, 94, 95))  # stopun altında açılış
    assert islem(m)["cikis"] == 95


def test_masraf_iki_yonde(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    assert m._k["bot"]["nakit"] == 7500
    akit(m, t, (100, 100, 98, 99))
    beklenen = 2500 * 0.9985 / (100 * 1.001) * 98 * 0.999 * 0.9985
    assert islem(m)["net_tl"] == pytest.approx(beklenen - 2500, abs=0.01)
    assert m.durum()["cuzdan"]["nakit"] == pytest.approx(7500 + beklenen, abs=0.01)


def test_kar_15_dk_yari_satis_ve_iz(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    akit(m, t, *duz(103, 14))
    assert acik(m)[0]["bekleyen"] is None  # 15. dakikadan önce yok
    akit(m, t + 840, *duz(103))
    assert acik(m)[0]["bekleyen"].startswith("Yarısı 10:20")
    akit(m, t + 900, *duz(103, 4))
    assert not acik(m)[0]["yari_satildi"]  # 5 dk dolmadı
    akit(m, t + 1140, *duz(104), *duz(102.45))
    a = acik(m)[0]
    assert a["yari_satildi"] and a["tutar"] == 1250 and a["bekleyen"] is None  # 104*0,985=102,44
    akit(m, t + 1260, *duz(102.44))
    assert acik(m)[0]["bekleyen"].startswith("Tamamı")
    akit(m, t + 1320, *duz(102, 6))
    assert not acik(m)
    assert islem(m)["neden"] == "%3 kâr, tepeden %1,5 düşüş" and islem(m)["cikis"] == pytest.approx((102.45 + 102) / 2)


def test_alti_saat_satar_veya_uzatir(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    akit(m, t + 6 * 3600 - 60, *duz(100.4))  # masraf sonrası kâr yok (başa baş ~100,50)
    assert "6 saat doldu" in acik(m)[0]["bekleyen"]
    m = pozisyon(tmp_path / "b", t)
    m.fiyat.koy("AAA", "1h", [mum(t + 3600 * i, 90 + i, sn=3600) for i in range(6)])
    akit(m, t + 6 * 3600 - 60, *duz(101))
    a = acik(m)[0]
    assert a["bekleyen"] is None and a["stop"] == pytest.approx(basa_bas(100)) and a["son_ts"] == t + 86400
    akit(m, t + 24 * 3600 - 60, *duz(101))
    assert "24 saat doldu" in acik(m)[0]["bekleyen"]


def test_gece_satis_sabaha_kalir_stop_calisir(tmp_path):
    assert satis_vadesi(saat(23, 59), 9, 24) == saat(23, 59) + 300
    assert satis_vadesi(saat(0, 0, 11), 9, 24) == saat(9, 5, 11)
    assert satis_vadesi(saat(8, 59, 11), 9, 24) == saat(9, 5, 11)
    t = saat(1)
    m = pozisyon(tmp_path, t)
    m.haber.x = {"id": "h1"}
    akit(m, t, *duz(100, 10))
    assert acik(m)[0]["bekleyen"].startswith("Tamamı 09:05")
    akit(m, saat(9, 4), *duz(100))
    assert acik(m)
    akit(m, saat(9, 5), *duz(101))
    assert islem(m)["neden"] == "ciddi kötü haber" and islem(m)["cikis"] == 101
    m = pozisyon(tmp_path / "b", t)
    m.haber.x = {"id": "h1"}
    akit(m, t, *duz(100), *duz(97))
    assert islem(m)["neden"] == "zarar durdur"


def test_uyari_stopu_yukseltir_indirmez(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    m.haber.u = {"id": "u1", "baslik": "x"}
    akit(m, t, *duz(101))
    assert acik(m)[0]["stop"] == pytest.approx(101 * 0.99)
    m.haber.u = {"id": "u2"}
    akit(m, t + 60, *duz(100))
    assert acik(m)[0]["stop"] == pytest.approx(101 * 0.99)
    assert sum("uyarısı" in x for x in m.mesaj) == 1


def test_kapaliyken_yalniz_stop_ve_yeniden_acilis(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    akit(m, t, *duz(100))
    # kapalıyken +%3 ve 6 saat geçti: hiçbir kural işlemez, açılışta 6 saat kuralı işler
    fiyatlar = [mum(t + 60 * i, 103 if i < 100 else 100) for i in range(7 * 60)]
    m2 = motor(tmp_path)
    assert acik(m2)[0]["coin"] == "AAA"
    m2._k["evren"]["gun"] = gun_no(t)
    m2.fiyat.koy("AAA", "1m", fiyatlar)
    m2.adim(t + 7 * 3600 + 5)
    a = acik(m2)[0]
    assert not a["yari_satildi"] and "6 saat doldu" in a["bekleyen"]
    # kapalıyken stop (1000'den fazla mum: sayfalı okuma)
    m3 = motor(tmp_path)
    m3.fiyat.koy("AAA", "1m", fiyatlar + [mum(t + 60 * i, 100) for i in range(420, 1500)]
                 + [mum(t + 60 * 1500, 100, 100, 90, 100)] + [mum(t + 60 * i, 100) for i in range(1501, 1600)])
    m3.adim(t + 60 * 1600 + 5)
    assert not acik(m3) and islem(m3)["neden"] == "zarar durdur" and islem(m3)["satis_ts"] == t + 90000


def test_ag_hatasinda_bozulmadan_doner(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    m.fiyat.hata = True
    m.adim(t + 61)
    assert acik(m) and m.durum()["hata"]
    assert m.ilgi() == ({"AAA"}, set())


def test_gunluk_yuzde_iki_dususte_alim_durur(tmp_path):
    h = yeni_hesap(10000, 1)
    c = Cuzdan(h, 9, 24)
    h["nakit"] = 9800.01
    c.guncelle()
    assert c.alabilir("AAA")
    h["nakit"] = 9800
    c.guncelle()
    assert not c.alabilir("AAA")
    c.yeni_gun(2)
    assert c.alabilir("AAA") and h["gun_bas"] == 9800


def test_en_cok_uc_ve_ayni_coin(tmp_path):
    c = Cuzdan(yeni_hesap(10000, 1), 9, 24)
    c.al("A", 1, 0, 0)
    assert not c.alabilir("A") and c.alabilir("B")
    c.al("B", 1, 0, 0)
    c.h["bekleyen"].append({"coin": "C"})
    assert not c.alabilir("D")
    assert all(p["tutar"] <= 2500 for p in c.h["acik"])


# --- kayıt ----------------------------------------------------------------------
def test_bozuk_kayit_arsivlenir(tmp_path):
    (tmp_path / "canli").mkdir()
    for i, icerik in enumerate(("{bozuk", '{"bot": {}}', "[]")):
        (tmp_path / "canli" / "kayit.json").write_text(icerik, encoding="utf-8")
        m = motor(tmp_path)
        assert "bozuk" in m.durum()["hata"].lower()
        assert len(list((tmp_path / "canli" / "arsiv").glob("bozuk-*.json"))) == i + 1
    m.adim(saat(10))


def test_kural_degisince_arsiv_ve_sifir(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    akit(m, t, *duz(100))
    no = m.durum()["kurallar_no"]
    m2 = motor(tmp_path, dict(AYAR, saat_bas=10))
    assert acik(m2)  # ilk adıma kadar dosyaya dokunulmaz
    m2.adim(t + 120)
    assert not acik(m2) and m2.durum()["kurallar_no"] != no
    eski = list((tmp_path / "canli" / "arsiv").glob("kayit-*.json"))
    assert len(eski) == 1 and json.loads(eski[0].read_text(encoding="utf-8"))["bot"]["acik"]


# --- giriş, dolum, kontrol hesabı ------------------------------------------------
def piyasa(m, t, hacim_kat=2.0, yukselis=0.01, coinler=("BTC", "AAA")):
    """t anında bütün koşulları sağlayan sahte piyasa (t tam saat)."""
    for coin in coinler:
        def seri(sn, n, son, adim):
            return [mum(t - sn * (n - i), son - adim * (n - i), c=son - adim * (n - i - 1), sn=sn) for i in range(n)]
        f = m.fiyat
        f.koy(coin, "5m", seri(300, 1000, 100, yukselis / (1 + yukselis) / 72 * 100))
        bir = seri(3600, 750, 100, 0.1)
        for c in bir:
            c.volume = 100.0
        bir[-1].volume = 100.0 * hacim_kat
        f.koy(coin, "1h", bir)
        f.koy(coin, "4h", seri(14400, 300, 100, 0.1))
        f.koy(coin, "1d", [mum(t - 86400 * (400 - i), 100, v=200_000, sn=86400) for i in range(400)])
        f.koy(coin, "1m", [mum(t - 60 * (5 - i), 100) for i in range(5)])


def test_sinyal_dolum_ve_rastgele_plan(tmp_path):
    t = saat(10)
    m = motor(tmp_path)
    piyasa(m, t)
    m.adim(t + 5)
    d = m.durum()
    assert d["hata"] == "" and d["piyasa"]["acik"] and d["piyasa"]["yukselen"] == 2
    assert d["adaylar"][0]["uygun"] and d["adaylar"][0]["hacim_kat"] == 2.0
    assert {b["coin"] for b in d["cuzdan"]["bekleyen_alis"]} == {"BTC", "AAA"}
    for coin in ("BTC", "AAA"):
        m.fiyat.veri[(coin, "1m")] += [mum(t + 60 * i, 100.5) for i in range(0, 7)]  # t+360 mumu t+420'de kapanır
    m.adim(t + 7 * 60 + 5)  # sinyal t+5, dolum t+360 mumunun açılışı; fiyat tam %0,5 oynadı
    a = acik(m)
    assert len(a) == 2 and a[0]["alis_ts"] == t + 360 and a[0]["giris"] == 100.5
    plan = m._k["rastgele"]["planlar"]
    assert len(plan) == 2 and all(t + 360 <= p < t + 360 + 6 * 3600 for p in plan)
    # kontrol hesabı: piyasa kapısı ve giriş kuralı yok
    m.haber.c = {"id": "kötü"}
    an = max(plan)
    for coin in ("BTC", "AAA"):
        m.fiyat.koy(coin, "1m", [mum(an - 120 + 60 * i, 100) for i in range(2)])
    m._k["rastgele"]["planlar"] = [an]
    m.adim(an + 1)
    assert [b["coin"] for b in m._k["rastgele"]["bekleyen"]]


def test_kayma_iptali_ve_haberle_iptal(tmp_path):
    t = saat(10)
    for i, (fiyat, haber) in enumerate(((100.51, None), (99.49, None), (100, {"id": "x"}))):
        m = motor(tmp_path / str(i))
        piyasa(m, t)
        m.adim(t + 5)
        m.haber.c = haber
        for coin in ("BTC", "AAA"):
            m.fiyat.veri[(coin, "1m")] += [mum(t + 60 * j, fiyat) for j in range(0, 7)]
        m.adim(t + 425)
        assert not acik(m) and any("iptal" in x for x in m.mesaj)


@pytest.mark.parametrize("an,kat,yukselis,uygun", [
    (10, 1.99, 0.01, False), (10, 2.0, 0.049, True), (10, 2.0, 0.06, False), (3, 3.0, 0.01, True)])
def test_giris_sinirlari_ve_saat(tmp_path, an, kat, yukselis, uygun):
    t = saat(an)
    m = motor(tmp_path)
    piyasa(m, t, kat, yukselis)
    m.adim(t + 5)
    assert m.durum()["adaylar"][0]["uygun"] is uygun
    assert bool(m.durum()["cuzdan"]["bekleyen_alis"]) is (uygun and an >= 9)


def test_elenenler(tmp_path):
    t = saat(10)
    m = motor(tmp_path)
    piyasa(m, t)
    m.fiyat.koy("AAA", "1d", [mum(t - 86400 * (364 - i), 100, v=200_000, sn=86400) for i in range(364)])
    m.adim(t + 5)
    assert m.durum()["elenen"] == [{"coin": "AAA", "neden": "bir yıldan yeni"}]
    m = motor(tmp_path / "b")
    piyasa(m, t)
    for c in m.fiyat.veri[("AAA", "1d")]:
        c.volume = 100_000  # tam 10M: yetmez
    m.haber.k = {"BTC"}
    m.adim(t + 5)
    assert [e["neden"] for e in m.durum()["elenen"]] == ["listeden kaldırılacağı duyuruldu",
                                                         "günlük hacim 10 milyon USDT altında"]
    m = motor(tmp_path / "c")
    piyasa(m, t)
    m._coinler = lambda: {"BTC": {"ad": "Bitcoin"}, "AAA": {"ad": "A", "midas": False}}
    m.adim(t + 5)
    assert m.durum()["elenen"] == [{"coin": "AAA", "neden": "Midas'ta yok"}]


def test_rastgele_an_alis_saatinde(tmp_path):
    m = motor(tmp_path)
    m._yukle(saat(23))
    m.rng = random.Random(1)
    c = m._cuzdan("rastgele")
    for _ in range(50):
        assert saat(23) <= m._rastgele_an(c, saat(23)) < saat(24 - 1, 59) + 60


# --- karne ----------------------------------------------------------------------
def test_karne_sartlari():
    def hesap(son):
        h = yeni_hesap(10000, 0)
        h["son_deger"] = son
        h["islemler"] = [{"getiri": 1 + i % 2, "net_tl": 1} for i in range(100)]
        h["gunler"] = {str(i): 10000 * (1.01 + 0.001 * (i % 2)) ** (i + 1) for i in range(30)}
        return h
    bot, r = hesap(11000), hesap(10000)
    k = karne.karne(bot, r, 10000, 0, 30 * 86400)
    assert all(s["tamam"] for s in k["sartlar"]) and k["kazanma"] == 100
    assert not all(s["tamam"] for s in karne.karne(bot, r, 10000, 0, 30 * 86400 - 1)["sartlar"])
    bot["gunler"] = {"0": 11000.0, "1": 11000.0}  # gün t'si küçükse o sayılır
    assert karne.karne(bot, r, 10000, 0, 30 * 86400)["t"] == 1.0
    bot["dusus"] = 0.10
    assert not karne.karne(bot, r, 10000, 0, 30 * 86400)["sartlar"][-1]["tamam"]


def test_saat_ileriyse_kapanmamis_mum_islenmez(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    m.fiyat.koy("AAA", "1m", [mum(t, 100)])
    m.adim(t + 62)  # saat birkaç saniye ileri olabilir: mum hâlâ oluşuyor sayılır
    m.fiyat.koy("AAA", "1m", [mum(t, 100, l=97)])
    m.adim(t + 66)
    assert islem(m)["neden"] == "zarar durdur"


def test_rastgele_alis_iptal_olursa_yeniden_planlanir(tmp_path):
    t = saat(10)
    m = pozisyon(tmp_path, t)
    m._k["rastgele"]["bekleyen"] = [{"coin": "AAA", "ts": t + 5, "fiyat": 100}]
    m.fiyat.koy("AAA", "1m", [mum(t + 60 * i, 101) for i in range(7)])  # %0,5'ten fazla kaydı
    m.adim(t + 426)
    h = m._k["rastgele"]
    assert not h["bekleyen"] and not h["acik"] and len(h["planlar"]) == 1
    h["planlar"] = [t + 480]  # liste boş değil ama alınabilir coin yok
    m._k["evren"]["liste"] = ["AAA"]
    m._cuzdan("rastgele").h["durdu"] = True
    m.fiyat.koy("AAA", "1m", [mum(t + 60 * i, 101) for i in range(8)])
    m.adim(t + 486)
    assert len(h["planlar"]) == 1 and h["planlar"][0] > t + 486
