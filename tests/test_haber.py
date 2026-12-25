import json
from datetime import datetime, timezone
from email.utils import formatdate

import pytest
import requests

from moneyprint.canli import haber, kimlik

NOW = 1_800_000_000
KALIP = {s: haber._kelime_re(s, k) for s, k in kimlik.coinler().items()}


class Yanit:
    def __init__(self, metin="", kod=200):
        self.text, self.content, self.status_code = metin, metin.encode(), kod

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return json.loads(self.text)


class Oturum:
    def __init__(self):
        self.sayfa, self.istek = {}, []

    def get(self, url, **kw):
        self.istek.append((url, kw.get("params")))
        y = self.sayfa.get(url, Yanit("<rss><channel></channel></rss>"))
        if isinstance(y, Exception):
            raise y
        return y


def rss(*haberler):
    return Yanit("<rss version='2.0'><channel>" + "".join(
        f"<item><title>{b}</title><link>https://x.test/{i}-{ts}</link><pubDate>{formatdate(ts)}</pubDate></item>"
        for i, (b, ts) in enumerate(haberler)) + "</channel></rss>")


def tg(*mesajlar):
    return Yanit("".join(
        f'<div class="tgme_widget_message_text js">{m}</div><a><time datetime="'
        f'{datetime.fromtimestamp(ts, timezone.utc).isoformat()}"></time></a>' for m, ts in mesajlar))


TG = "https://t.me/s/binance_announcements"


def kur(tmp_path, bildirim=None):
    o = Oturum()
    return haber.Haber(str(tmp_path), session=o, bildir=bildirim), o


def test_kimlik_yapisi():
    c = kimlik.coinler()
    assert list(c) == ("BTC ETH SOL XRP DOGE AVAX BNB ADA LINK LTC BCH NEAR UNI XLM TRX DOT ATOM APT SUI AAVE "
                       "FIL ARB OP INJ HBAR ICP ETC PEPE SHIB").split()
    assert [s for s, k in c.items() if k.get("midas") is False] == ["ETC"]
    for k in c.values():
        assert set(k) - {"midas"} == {"ad", "proje", "kurucular", "kurum", "resmi", "kelimeler", "dogrulandi", "kaynak"}
        assert set(k["resmi"]) == {"site", "blog_rss", "telegram", "github"}
        assert k["ad"] and k["proje"] and k["kelimeler"]


@pytest.mark.parametrize("baslik,beklenen", [
    ("Solana network hacked, $40M gone", {"SOL": "hack"}),
    ("Aave protocol suffers major exploit", {"AAVE": "hack"}),
    ("Hackers drain $5M from Uniswap", {"UNI": "hack"}),
    ("Exploit hits Sui as validators scramble", {"SUI": "hack"}),
    ("Ripple files for bankruptcy", {"XRP": "iflas"}),
    ("Binance Will Delist FIL, ICP and ARB on 2027-01-05", {"FIL": "listeden çıkarma", "ICP": "listeden çıkarma",
                                                            "ARB": "listeden çıkarma"}),
    ("Binance suspends SOL withdrawals", {"SOL": "çekim durdurma"}),
    ("Aptos withdrawals have been suspended", {"APT": "çekim durdurma"}),
    ("Bitcoin Cash network hacked", {"BCH": "hack"}),
    ("Binance will delist spot trading of FIL against BTC", {"FIL": "listeden çıkarma"}),
    ("Binance Will Delist FIL and Swap Balances to ETH", {"FIL": "listeden çıkarma"}),
])
def test_ciddi_basliklar(baslik, beklenen):
    assert haber.siniflandir(baslik, KALIP) == beklenen


@pytest.mark.parametrize("baslik", [
    "Solana recovers after hack",
    "Hackers drain $5M from Solana wallets",
    "Hackers exploit Ethereum smart contract bug",
    "Attacker drains $2M from Ethereum DeFi protocol",
    "Exchange to delist XYZ and cease trading against BTC",
    "Ethereum DAO hack anniversary: 10 years later",
    "2016: how Ethereum was hacked",
    "Was Cardano hacked?",
    "Cardano founder denies Cardano hacked rumors",
    "Solana-based DEX hacked for $3M",
    "DeFi protocol on Solana hacked",
    "Ethereum bridge exploited for $10M",
    "Attacker behind exploit of Ethereum lending app moves funds",
    "Bybit hacked: $1.4B in ETH stolen",
    "Upbit halts Solana withdrawals after hack",
    "Binance suspends USDC withdrawals on Solana upgrade",
    "Binance will suspend SOL withdrawals for network maintenance",
    "Binance will delist LINK/BTC trading pairs",
    "Binance Futures will delist SOLUSDT perpetual contract",
    "XRP delisting fears fade",
    "Sui price analysis: hack, what next",
    "Butter Network urges users to revoke token approvals as exploit losses top $3 million",
    "Paribu puts hot wallet theft at $13.6M as withdrawals resume",
    "Evernode to shut down and relaunch after hack, warns against buying EVR",
    "Markets near a hack as optimism fades and links break",
])
def test_yanlis_alarm_yok(baslik):
    assert haber.siniflandir(baslik, KALIP) == {}


def test_coin_eslesmesi():
    assert set(haber.gecenler("Bitcoin Cash and Ethereum Classic rally", KALIP)) == {"BCH", "ETC"}
    assert not haber.gecenler("Market optimism near record; click the link", KALIP)


def test_resmi_kanal_coin_adi_gecmeden():
    assert haber.siniflandir("Security incident: please revoke approvals", KALIP, "AAVE") == {"AAVE": "hack"}
    assert haber.siniflandir("KelpDAO was exploited, Aave is fine", KALIP, "AAVE") == {}


def test_tek_kaynak_uyari_iki_kaynak_cikis(tmp_path):
    bildirim = []
    h, o = kur(tmp_path, bildirim.append)
    o.sayfa[haber.COINTELEGRAPH] = rss(("Solana network hacked", NOW - 100))
    h.adim(NOW, {"SOL"}, set())
    assert h.uyari("SOL", NOW - 3600)["seviye"] == "uyari"
    assert h.cikis("SOL", NOW - 3600) is None
    assert h.ciddi("SOL", NOW - 3600) and h.ciddi("BTC", NOW - 3600) is None
    o.sayfa[haber.DECRYPT] = rss(("Hackers exploit Solana", NOW + 50))
    h.adim(NOW + 90, {"SOL"}, set())
    assert h.cikis("SOL", NOW - 3600)["kaynak"] == "Decrypt"
    assert h.uyari("SOL", NOW - 3600) is None
    assert len(bildirim) == 2 and "SOL" in bildirim[0]
    # alıştan önce yayınlanan haber sayılmaz
    assert h.cikis("SOL", NOW + 60) is None


def test_24_saatten_uzak_ya_da_kopya_dogrulamaz(tmp_path):
    h, o = kur(tmp_path)
    o.sayfa[haber.COINTELEGRAPH] = rss(("Solana network hacked", NOW - 90000))
    o.sayfa[haber.DECRYPT] = rss(("Hackers exploit Solana", NOW))
    h.adim(NOW)
    assert h.cikis("SOL", 0) is None
    o.sayfa[haber.COINTELEGRAPH] = rss(("Hackers exploit Solana", NOW + 10))
    h.adim(NOW + 90)
    assert h.cikis("SOL", 0) is None


def test_eski_yayin_yeni_gorulse_de_sayilmaz(tmp_path):
    h, o = kur(tmp_path)
    o.sayfa[TG] = tg(("Binance Will Delist FIL on 2027-01-05", NOW - 1000))
    h.adim(NOW)
    assert h.cikis("FIL", NOW - 500) is None
    assert h.cikis("FIL", NOW - 2000)["resmi"]


def test_binance_resmi_ve_mesaj_kimlikleri_ayri(tmp_path):
    h, o = kur(tmp_path)
    o.sayfa[TG] = tg(("Binance Will List ABC", NOW - 20), ("Binance Will Delist FIL on 2027-01-05", NOW - 10))
    h.adim(NOW)
    assert len(h.akis(10)) == 2 and h.kaldirilan() == {"FIL"}
    assert h.cikis("FIL", NOW - 100)["neden"] == "listeden çıkarma"
    h2 = haber.Haber(str(tmp_path), session=Oturum())
    assert h2.kaldirilan() == {"FIL"} and len(h2.akis(10)) == 2


def midas(*satirlar):
    return Yanit("<h1>Listelenen ve Listeden Çıkarılan Varlık Duyuruları</h1><ul>" +
                 "".join(f"<li><a href='https://www.midaskripto.com/d{i}'>{x}</a></li>"
                         for i, x in enumerate(satirlar)) + "</ul>")


def test_midas(tmp_path, monkeypatch):
    h, o = kur(tmp_path)
    eski = ["Filecoin (FIL) listeden çıkarılacaktır", "2023 yılında LTC listeden çıkarıldı", "Aave (AAVE) listelendi"]
    o.sayfa[haber.MIDAS] = midas(*eski)
    h.adim(NOW)
    assert h.kaldirilan() == {"FIL"} and h.cikis("FIL", 0) is None  # ilk okuma: tarih belli değil, satış yok
    o.sayfa[haber.MIDAS] = midas(*eski, "Injective (INJ) listeden çıkarılacak, bakiyeler BTC olarak aktarılacak")
    h.adim(NOW + 3600, {"INJ"})
    assert h.kaldirilan() == {"FIL", "INJ"}
    assert h.cikis("INJ", NOW)["url"] == "https://www.midaskripto.com/d3" and h.cikis("BTC", 0) is None
    # kayıt dolup budansa da eski satır yeniden haber olmaz
    monkeypatch.setattr(haber, "SAKLA", 1)
    o.sayfa[haber.COINTELEGRAPH] = rss(("Market up", NOW + 7000), ("Market down", NOW + 7100))
    h.adim(NOW + 7200)
    h2 = haber.Haber(str(tmp_path), session=o)
    h2.adim(NOW + 10800, {"INJ"})
    assert h2.cikis("INJ", 0) is None and h2.kaldirilan() == {"FIL", "INJ"}


def test_midas_ilk_okuma_bos(tmp_path):
    """İlk okumada coin satırı yoksa da sonraki yeni duyuru satış sinyali verir; tanınmayan sayfa okuma sayılmaz."""
    h, o = kur(tmp_path)
    o.sayfa[haber.MIDAS] = Yanit("<h1>Robot musunuz?</h1>")
    h.adim(NOW)
    o.sayfa[haber.MIDAS] = midas("FIL listeden çıkarılacak")
    h.adim(NOW + 3600)
    assert h.cikis("FIL", 0) is None
    h, o = kur(tmp_path / "b")
    o.sayfa[haber.MIDAS] = midas("AAVE (Aave) 01.12.2026 tarihinde Midas Kripto'da işleme açıldı.")
    h.adim(NOW)
    h = haber.Haber(str(tmp_path / "b"), session=o)
    o.sayfa[haber.MIDAS] = midas("FIL listeden çıkarılacak")
    h.adim(NOW + 3600)
    assert h.cikis("FIL", 0)


def test_midas_gercek_bicim(tmp_path):
    """25 Aralık 2026'da canlı sayfadan alınan yapı: sahipsiz </script>, yorumlar, tarihli satırlar."""
    satir = ["FIL (Filecoin) 13.10.2025 tarihinde Midas Kripto'dan listeden çıkarıldı.",
             "SUI (Sui), 24.11.2025 tarihinde Midas Kripto'da işleme açıldı.",
             "SUI (Sui) 18.06.2025 tarihinde Midas Kripto'da listeden kaldırıldı.",
             "VFY (zkVerify) 13.10.2026 tarihinde Midas Kripto'dan listeden çıkarıldı."]

    def sayfa(satirlar):
        return Yanit("<title>Listeden Çıkarılan</title><script>a()</script></script><style>b</style><script>c</script>"
                     "<main><h1><h1>Duyurular</h1></h1><div><!-- wp:list --><ul>" +
                     "".join(f"<!-- wp:list-item -->\n<li>{x}</li>\n" for x in satirlar) + "</ul></div></main>")
    h, o = kur(tmp_path)
    o.sayfa[haber.MIDAS] = sayfa(satir)
    h.adim(NOW)
    assert h.kaldirilan() == {"FIL"} and h.cikis("FIL", 0) is None
    o.sayfa[haber.MIDAS] = sayfa(["INJ (Injective) 26.12.2026 tarihinde Midas Kripto'dan listeden çıkarılacaktır.", *satir])
    h.adim(NOW + 3600)
    assert h.kaldirilan() == {"FIL", "INJ"} and h.cikis("INJ", 0)["neden"] == haber.LISTE


@pytest.mark.parametrize("baslik", ["Hackers exploit Solana to steal $100M",
                                    "Hackers drain $5M from Solana in latest attack"])
def test_hack_ek_sozcuk(baslik):
    assert haber.siniflandir(baslik, KALIP, None) == {"SOL": haber.HACK}


def test_midas_bicim_degisirse_satis_yok(tmp_path):
    h, o = kur(tmp_path)
    o.sayfa[haber.MIDAS] = midas("FIL listeden çıkarılacak")
    h.adim(NOW)
    o.sayfa[haber.MIDAS] = midas(*[f"Duyuru {i}: SUI listeden çıkarılacak" for i in range(haber.MIDAS_EN_COK + 1)])
    h.adim(NOW + 3600)
    assert h.cikis("SUI", 0) is None


@pytest.mark.parametrize("metin,beklenen", [
    ("Sui (SUI), Aave (AAVE) ve INJ listeden çıkarılacak", {"SUI", "AAVE", "INJ"}),
    ("Listeden çıkarılacak varlıklar: FIL, ICP. Bakiyeler BTC olarak ödenir", {"FIL", "ICP"}),
    ("SUI listeden çıkarılmayacak", set()),
    ("SOL/BTC işlem çifti listeden çıkarılacak", set()),
    ("BTC'ye çevrilecek FIL listeden çıkarılacak", {"FIL"}),
    ("12.03.2023 LTC listeden çıkarıldı", set()),
])
def test_midas_kalkan(metin, beklenen):
    assert haber.midas_kalkan(metin, KALIP, 2026) == beklenen


def test_kaynak_hatasi_digerini_durdurmaz_ve_siklik(tmp_path):
    h, o = kur(tmp_path)
    o.sayfa[haber.COINTELEGRAPH] = requests.ConnectionError("kapalı")
    o.sayfa[haber.DECRYPT] = rss(("Bitcoin rises", NOW - 60))
    h.adim(NOW)
    k = {x["ad"]: x for x in h.kaynaklar()}
    assert k["Cointelegraph"]["hata"] and k["Decrypt"]["son"] == NOW
    assert h.akis(5)[0]["coinler"] == ["BTC"]
    n = len(o.istek)
    h.adim(NOW + 30)
    assert len(o.istek) == n
    o.sayfa[haber.DECRYPT] = rss(("Bitcoin falls", NOW + 30))
    h.adim(NOW + 90)
    assert {x["ad"]: x for x in h.kaynaklar()}["Decrypt"]["gecikme_dk"] == 1.0


def test_resmi_kanallar_yalniz_ilgili_coin(tmp_path):
    h, o = kur(tmp_path)
    h.coin["AAVE"]["resmi"].update(blog_rss="https://blog.test/rss", github="https://github.com/o/r",
                                   telegram="https://t.me/s/aavetest")
    h.adim(NOW)
    assert not any("test" in u for u, _ in o.istek)
    o.sayfa["https://blog.test/rss"] = rss(("We have been exploited", NOW + 50))
    h.adim(NOW + 90, set(), {"AAVE"})
    urls = [u for u, _ in o.istek]
    assert "https://github.com/o/r/releases.atom" in urls and "https://t.me/s/aavetest" in urls
    assert h.cikis("AAVE", NOW)["resmi"]


def test_gdelt_yalniz_elde_ve_429_bekler(tmp_path):
    h, o = kur(tmp_path)
    o.sayfa[haber.GDELT] = Yanit("", 429)
    h.adim(NOW, set(), {"BTC"})
    assert not any(u == haber.GDELT for u, _ in o.istek)
    say = lambda: sum(u == haber.GDELT for u, _ in o.istek)  # noqa: E731
    h.adim(NOW + 1, {"BTC"}, set())
    h.adim(NOW + 1000, {"BTC"}, set())
    assert say() == 1
    seen = datetime.fromtimestamp(NOW + 1700, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    o.sayfa[haber.GDELT] = Yanit(json.dumps({"articles": [
        {"title": "Bitcoin network hacked", "url": "https://a.test/1", "domain": "a.test", "seendate": seen},
        {"title": "Unrelated story", "url": "javascript:x", "domain": "a.test", "seendate": seen}]}))
    h.adim(NOW + 1802, {"BTC"}, set())
    assert say() == 2 and len(h.akis(9)) == 1 and h.uyari("BTC", NOW)["kaynak"] == "a.test"


def test_bozuk_kayit(tmp_path):
    (tmp_path / "canli").mkdir()
    (tmp_path / "canli" / "haber.json").write_text("{bozuk", encoding="utf-8")
    h, _ = kur(tmp_path)
    assert h.akis(5) == [] and (tmp_path / "canli" / "haber.json.bozuk").exists()


def test_kurucu_haberi_coine_yazilir_ve_yalniz_uyarir(tmp_path):
    h, o = kur(tmp_path)
    o.sayfa[haber.COINTELEGRAPH] = rss(("Justin Sun arrested in Hong Kong", NOW - 60),
                                       ("Vitalik Buterin proposes new gas limit", NOW - 50),
                                       ("Kidnappers of Charlie Lee arrested", NOW - 40))
    o.sayfa[haber.DECRYPT] = rss(("TRON founder Justin Sun detained by police", NOW - 30))
    h.adim(NOW)
    assert h.uyari("TRX", NOW - 3600)["neden"] == haber.YASAL
    assert h.cikis("TRX", NOW - 3600) is None  # iki kaynak da olsa kendiliğinden sattırmaz
    assert h.ciddi("ETH", 0) is None and h.ciddi("LTC", 0) is None
    assert {c for x in h.akis(9) for c in x["coinler"]} == {"TRX", "ETH", "LTC"}


def test_birden_cok_kurum_ayri_ayri_aranir():
    assert set(haber.gecenler("Parity Technologies ships update", KALIP)) == {"DOT"}
    assert set(haber.gecenler("Web3 Foundation grants", KALIP)) == {"DOT"}
