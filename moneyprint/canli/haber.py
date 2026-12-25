"""Haber toplama ve ciddi kötü haber tespiti.

Seviye: "cikis" (hack, iflas, listeden çıkarma, çekim durdurma; resmi kaynakta ya da 24 saat içinde
iki ayrı kaynakta), "uyari" (aynısı tek kaynakta), "bilgi" (gerisi).
Yalnız başlığa bakılır ve coin, olayın öznesi ya da doğrudan nesnesi olmalıdır: emin olunmayan başlık
"bilgi" kalır.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit

import requests

from ..app import news
from . import kimlik

log = logging.getLogger("moneyprint")

COINTELEGRAPH = "https://cointelegraph.com/rss"
DECRYPT = "https://decrypt.co/feed"
BINANCE = "binance_announcements"
MIDAS = "https://www.midaskripto.com/listelenen-listeden-cikarilan-varlik-duyurulari/"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_ARA, GDELT_EN_UZUN = 900, 4 * 3600
GUN = 86400
SAKLA = 2000
DOMAIN_ADI = {"cointelegraph.com": "Cointelegraph", "decrypt.co": "Decrypt"}

HACK, IFLAS, LISTE, CEKIM = "hack", "iflas", "listeden çıkarma", "çekim durdurma"
YASAL = "kurucu ya da şirket hakkında yasal işlem"  # yalnız uyarır, tek başına sattırmaz

# --- başlık kalıpları (küçük harfe çevrilmiş başlıkta; coin adı yerine "§" konur) ---
_DOLGU = r"(?: (?:network|blockchain|chain|mainnet|protocol|foundation|labs|dao|token|\(§\)))*"
_OZNE = r"(?<!\bon )(?<!\bin )(?<!\bon the )(?<![\w-])§" + _DOLGU
_OLDU = r"(?: (?:has been|have been|was|were|is|got|gets))?"
_DURDUR = r"(?:halt|suspend|pause|freeze|stop)(?:s|ed|ing)?"
_CEKIM = r"(?:deposits? (?:and|&) )?withdrawals?"
# coinden sonra başka bir sözcük geliyorsa ("Solana wallets", "Ethereum bridge") olay coinin kendisinde değildir
_TEK = r"(?![\w'-])(?! (?!for\b|as\b|after\b|to\b|in\b|drains\b|leaves\b)\w)"
_KALIPLAR = [
    (HACK, _OZNE + _OLDU + r" (?:hacked|exploited|drained|compromised)\b"),
    (HACK, _OZNE + r"(?: (?:suffers|suffered|hit by|reports|confirms)(?: an?)?(?: major| massive)?)?"
           r" (?:hack|exploit|security breach)\b"),
    (HACK, r"\b(?:hack|exploit|attack|breach) (?:on|of|hits|strikes) (?:the )?§" + _DOLGU +
           _TEK),
    (HACK, r"\b(?:hackers?|attackers?) (?:hack|exploit|drain|breach)(?:s|ed)? (?:[$\d.,]+[mbk]? (?:million |billion )?from )?(?:the )?§" +
           _DOLGU + _TEK),
    (IFLAS, _OZNE + r" (?:(?:files|filed|filing) for (?:chapter 11|bankruptcy|insolvency)|"
            r"(?:goes|declares|declared) (?:bankrupt|bankruptcy|insolvent)|(?:is )?(?:insolvent|bankrupt)\b)"),
    (CEKIM, _OZNE + r" " + _DURDUR + r" (?:all )?(?:user )?" + _CEKIM),
    (CEKIM, _DURDUR + r" (?:all )?§ " + _CEKIM),
    (CEKIM, _DURDUR + r" " + _CEKIM + r" (?:on|via|for) (?:the )?§"),
    (CEKIM, _OZNE + r" " + _CEKIM + _OLDU + r" (?:temporarily )?(?:halted|suspended|paused|frozen)"),
    (LISTE, _OZNE + _OLDU + r" (?:to be |will be )?delisted\b"),
    (LISTE, _OZNE + r" (?:faces |to face )delisting\b"),
]
_YASAL = re.compile(r"(?<!\bof )(?<!\bagainst )§" + _DOLGU + r"(?:'s)?(?: (?:co-?)?founders?| ceo)?(?: §)?" + _OLDU +
                    r" (?:arrested|detained|indicted|jailed|convicted|charged (?:with|by|over)|pleads? guilty|"
                    r"pleaded guilty|sentenced)\b")
# Resmi kanalda coin adı geçmeyebilir: yalnız kanalın kendisinden söz eden kalıplar.
_RESMI = [
    (HACK, r"\b(?:we|our (?:protocol|network|bridge|contracts?|treasury|platform)) (?:have |has )?(?:been |was |were )?"
           r"(?:hacked|exploited|compromised)\b"),
    (HACK, r"^\W*(?:urgent: )?security incident\b"),
    (CEKIM, r"\bwe (?:are |have )?" + _DURDUR + r" (?:all )?" + _CEKIM),
    (CEKIM, r"^\W*(?:all )?" + _CEKIM + r" (?:are|have been) (?:temporarily )?(?:halted|suspended|paused)"),
]
_YOK_SAY = re.compile(
    r"\?|^(?:what|when|here'?s)\b|\b(?:how|why|recover(?:s|ed|y)?|resum(?:e|es|ed|ing)|rebound(?:s|ed)?|anniversary|"
    r"years? (?:ago|after|later|on)|months? (?:after|later)|since the|den(?:y|ies|ied)|debunk\w*|false|fake|hoax|"
    r"rumou?rs?|not (?:been )?(?:hacked|exploited|delist\w*)|no (?:hack|exploit|evidence)|unaffected|could|might|may|"
    r"would|if|fears?|risks?|prevent\w*|protect\w*|averts?|averted|foil\w*|thwart\w*|simulat\w*|post-?mortem|"
    r"lessons?|history|price (?:analysis|prediction)|repa(?:y|id)\w*|reimburs\w*|"
    r"(?:twitter|x|discord|social media) account)\b")
_BAKIM = re.compile(r"\b(?:maintenance|upgrade|hard ?fork|scheduled|planned|snapshot|token swap|rebrand\w*)\b")
_BORSA = re.compile(r"\b(?:upbit|bybit|coinbase|kraken|okx|kucoin|bitget|htx|huobi|gate\.io|mexc|bithumb|bitfinex|"
                    r"bitstamp|gemini|crypto\.com|paribu|btcturk|wazirx|coindcx|nobitex|phemex|bingx)\b")
_DELIST = re.compile(r"\bdelist(?:s|ing)?\b(?! (?:of )?(?:risk|fears?))")
_CIFT = re.compile(r"\b(?:pairs?|margin|futures|perpetual|contracts?|convert|loans?)\b|/")
_TR_LISTE = re.compile(r"listeden (?:çıkar|kaldır)(?:ıl(?:acak|dı|ıyor|ma)|acağ|ıyor)|delist|işleme kapat", re.I)
_TR_YOK = re.compile(r"çıkarılmayacak|kaldırılmayacak|iptal|ertelen|vazgeç|işlem çift|\?", re.I)
# sayfanın asıl satırı: "STORJ (Storj) 07.08.2026 tarihinde Midas Kripto'dan listeden çıkarıldı."
_MIDAS_SATIR = re.compile(r"(\w+) \(.*\),? (\d\d)\.(\d\d)\.(20\d\d) (?:tarihinde )?Midas Kripto\W?d[ae]n? "
                          r"(?:(listeden (?:çıkar|kaldır)ıl(?:dı|acak))|işleme açıl)", re.I)
MIDAS_EN_COK = 10  # tek okumada bundan çok yeni satır: sayfa biçimi değişmiştir, satış sinyali verilmez


def _kelime_re(sym: str, kayit: dict) -> re.Pattern:
    parcalar = [re.escape(sym)]
    for k in [*kayit.get("kelimeler", []), *kimlik.kurumlar(kayit)]:
        if k:
            parcalar.append(re.escape(k) if k[0].isupper() else f"(?i:{re.escape(k)})")
    parcalar.sort(key=len, reverse=True)
    return re.compile(r"(?<![\wçğıöşü])\$?(?:" + "|".join(parcalar) + r")(?![\wçğıöşü])")


def _kisi_re(kayit: dict) -> re.Pattern | None:
    adlar = [re.escape(a) for a in kayit.get("kurucular", [])]
    return re.compile(r"\b(?:" + "|".join(adlar) + r")\b") if adlar else None


def yasal(baslik: str, yerler: list[tuple[int, int]]) -> bool:
    """Başlık, yerleri verilen kurucu/şirket/coin hakkında gözaltı, dava, mahkûmiyet haberi mi?"""
    if _YOK_SAY.search(baslik.lower()):
        return False
    for a, b in sorted(yerler, reverse=True):
        baslik = baslik[:a] + "§" + baslik[b:]
    return bool(_YASAL.search(re.sub(r"\s+", " ", baslik.replace("’", "'").lower())))


def gecenler(baslik: str, kalip: dict[str, re.Pattern]) -> dict[str, list[tuple[int, int]]]:
    """Başlıkta geçen coinler ve yerleri. Daha uzun bir adın içinde kalan eşleşme sayılmaz
    ("Bitcoin Cash" BTC değildir)."""
    hepsi = [(m.start(), m.end(), s) for s, p in kalip.items() for m in p.finditer(baslik)]
    out: dict[str, list[tuple[int, int]]] = {}
    for a, b, s in hepsi:
        if not any(x <= a and b <= y and y - x > b - a for x, y, _ in hepsi):
            out.setdefault(s, []).append((a, b))
    return out


def siniflandir(baslik: str, kalip: dict[str, re.Pattern], resmi_coin: str | None = None) -> dict[str, str]:
    """{coin: neden}. Boş sözlük: ciddi kötü haber değil."""
    baslik = re.sub(r"https?://\S+", " ", baslik).replace("’", "'")
    kucuk = baslik.lower()
    yil = time.gmtime().tm_year
    if _YOK_SAY.search(kucuk) or any(int(y) < yil for y in re.findall(r"(?<![$\d.,-])\b(20[01]\d|202\d)\b(?![-.,]\d)", kucuk)):
        return {}
    bulunan = gecenler(baslik, kalip)
    out: dict[str, str] = {}
    if _DELIST.search(kucuk) and not _CIFT.search(kucuk):
        # "X will delist A, B and C": fiilden sonraki liste
        kuyruk = baslik[_DELIST.search(kucuk).end():]
        kuyruk = re.split(r"(?i)\b(?:on|from|after|amid|as|over|following|against|to|into|for|with|and (?:swap|convert)\w*)\b", kuyruk)[0]
        out = {s: LISTE for s in gecenler(kuyruk, kalip)}
    for sym, yerler in bulunan.items():
        metin = baslik
        for a, b in sorted(yerler, reverse=True):
            metin = metin[:a] + "§" + metin[b:]
        metin = re.sub(r"\s+", " ", metin.lower())
        for neden, k in _KALIPLAR:
            if neden in (HACK, IFLAS, CEKIM) and _BORSA.search(kucuk):
                continue
            if neden == CEKIM and _BAKIM.search(kucuk):
                continue
            if neden == LISTE and _CIFT.search(kucuk):
                continue
            if re.search(k, metin):
                out.setdefault(sym, neden)
    if resmi_coin:
        for neden, k in _RESMI:
            if re.search(k, kucuk) and not (neden == CEKIM and _BAKIM.search(kucuk)):
                out.setdefault(resmi_coin, neden)
        out = {s: n for s, n in out.items() if s == resmi_coin}
    return out


def midas_kalkan(metin: str, kalip: dict[str, re.Pattern], yil: int) -> set[str]:
    """Midas duyurusunda listeden çıkarılan coinler; geçmiş yılın satırı ve çevrilecek para sayılmaz."""
    if (m := _MIDAS_SATIR.match(metin)) and not _TR_YOK.search(metin):
        return {m[1].upper()} & set(kalip) if m[5] else set()
    m = _TR_LISTE.search(metin)
    if not m or _TR_YOK.search(metin) or any(int(y) < yil for y in re.findall(r"(?<!\d)20\d\d(?!\d)", metin)):
        return set()
    once = re.split(r"[.;:!]\s", metin[:m.start()])[-1]  # "A ve B listeden çıkarılacak"
    out = {s for s, yerler in gecenler(once, kalip).items()
           if any(not re.match(r"\)?(?:['’]?y?[ae]\b| olarak| karşılı| cinsinden)", once[b:]) for _, b in yerler)}
    if not out and (k := re.match(r"[^.:]{0,40}:(.*)", metin[m.end():])):  # "listeden çıkarılacak varlıklar: A, B"
        out = set(gecenler(re.split(r"[.;!]\s", k[1])[0], kalip))
    return out


class _Bloklar(HTMLParser):
    """Sayfayı blok blok düz metne çevirir; her bloğun ilk bağlantısını tutar."""

    _BLOK = {"p", "li", "h1", "h2", "h3", "h4", "h5", "tr", "div", "article", "br", "a"}

    def __init__(self):
        super().__init__()
        self.bloklar: list[tuple[str, str]] = []
        self._metin, self._url, self._atla = [], "", 0

    def _bitir(self):
        t = re.sub(r"\s+", " ", " ".join(self._metin)).strip()
        if t:
            self.bloklar.append((t, self._url))
        self._metin, self._url = [], ""

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._atla += 1
        if tag in self._BLOK:
            self._bitir()
        if tag == "a":
            self._url = dict(attrs).get("href") or ""

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._atla = max(0, self._atla - 1)  # sayfalarda sahipsiz </script> olabiliyor
        if tag in self._BLOK:
            self._bitir()

    def handle_data(self, data):
        if not self._atla:
            self._metin.append(data)


def _guvenli_url(url: str) -> str:
    return url if url.startswith(("https://", "http://")) else ""


def _son_parca(deger: str) -> str:
    return deger.strip().rstrip("/").split("/")[-1].lstrip("@")


class Haber:
    def __init__(self, klasor: str, session=None, bildir=None):
        self.dosya = os.path.join(klasor, "canli", "haber.json")
        self.session = session or requests.Session()
        self.bildir = bildir
        self.coin = kimlik.coinler()
        self._kalip = {s: _kelime_re(s, k) for s, k in self.coin.items()}
        self._kisi = {s: r for s, k in self.coin.items() if (r := _kisi_re(k))}
        self._kilit = threading.Lock()  # veri
        self._adim_kilidi = threading.Lock()  # aynı anda tek toplama
        self._haberler: dict[str, dict] = {}
        self._kaldirilan: set[str] = set()
        self._midas_gorulen: set[str] = set()  # sayfada tarih yok; eski satır yeniden "yeni" sayılmasın
        self._midas_okundu = False  # sayfa en az bir kez okundu (eşleşen satır olmasa da)
        self._durum: dict[str, dict] = {}  # kaynak adı -> son deneme, hata, gecikme
        self._gdelt_ara = GDELT_ARA
        self._gdelt_sonra = 0.0
        self._yukle()

    # --- kayıt -------------------------------------------------------------
    def _yukle(self) -> None:
        if not os.path.exists(self.dosya):
            return
        try:
            with open(self.dosya, encoding="utf-8") as f:
                veri = json.load(f)
            self._haberler = {h["id"]: h for h in veri["haberler"]}
            self._kaldirilan = set(veri["kaldirilan"])
            self._midas_gorulen = set(veri.get("midas_gorulen", []))
            self._midas_okundu = bool(veri.get("midas_okundu", self._midas_gorulen))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("Haber kaydı okunamadı: %s", exc)
            try:
                os.replace(self.dosya, self.dosya + ".bozuk")
            except OSError:
                pass

    def _kaydet(self) -> None:
        with self._kilit:
            sirali = sorted(self._haberler.values(), key=lambda h: h["goruldu"])[-SAKLA:]
            self._haberler = {h["id"]: h for h in sirali}
            veri = {"haberler": sirali, "kaldirilan": sorted(self._kaldirilan),
                    "midas_gorulen": sorted(self._midas_gorulen), "midas_okundu": self._midas_okundu}
            try:
                os.makedirs(os.path.dirname(self.dosya), exist_ok=True)
                with open(self.dosya + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(veri, f, ensure_ascii=False)
                os.replace(self.dosya + ".tmp", self.dosya)
            except OSError as exc:
                log.warning("Haber kaydı yazılamadı: %s", exc)

    # --- toplama -----------------------------------------------------------
    def adim(self, now: float, elde=(), aday=()) -> None:
        if not self._adim_kilidi.acquire(blocking=False):
            return
        try:
            elde = set(elde)
            degisti = False
            for ad, ara, getir in self._isler(elde | set(aday)):
                degisti |= self._calistir(now, ad, ara, getir, elde)
            degisti |= self._gdelt(now, elde)
            if degisti:
                self._kaydet()
        finally:
            self._adim_kilidi.release()

    def _isler(self, ilgili: set):
        yield "Cointelegraph", 90, lambda: self._rss(COINTELEGRAPH, "Cointelegraph")
        yield "Decrypt", 90, lambda: self._rss(DECRYPT, "Decrypt")
        yield "Binance duyuru", 60, lambda: self._telegram(BINANCE, "Binance duyuru")
        yield "Midas duyuru", 3600, self._midas
        for s in sorted(ilgili & set(self.coin)):
            resmi = self.coin[s].get("resmi", {})
            if resmi.get("blog_rss"):
                yield f"{s} blog", 90, lambda s=s, u=resmi["blog_rss"]: self._rss(u, f"{s} blog", s)
            if resmi.get("telegram"):
                yield (f"{s} Telegram", 90,
                       lambda s=s, k=_son_parca(resmi["telegram"]): self._telegram(k, f"{s} Telegram", s))
            if resmi.get("github"):
                depo = resmi["github"].strip().rstrip("/").split("github.com/")[-1]
                if "/" in depo:  # yalnız kuruluş adıysa sürüm beslemesi yok
                    yield f"{s} GitHub", 90, lambda s=s, d=depo: self._rss(
                        f"https://github.com/{d}/releases.atom", f"{s} GitHub", s)

    def _calistir(self, now: float, ad: str, ara: float, getir, elde: set) -> bool:
        d = self._durum.setdefault(ad, {"deneme": None, "son": None, "hata": None, "gecikme_dk": None})
        if d["deneme"] is not None and now - d["deneme"] < ara:
            return False
        d["deneme"] = now
        try:
            yeni = self._ekle(now, getir(), elde)
        except Exception as exc:  # noqa: BLE001 - bir kaynak hatası diğerlerini durdurmasın
            d["hata"] = str(exc)[:200]
            log.warning("Haber kaynağı okunamadı %s: %s", ad, exc)
            return False
        if yeni and d["son"] is not None:  # ilk okumadaki eski haberler gecikme sayılmaz
            d["gecikme_dk"] = round(min(now - h["ts"] for h in yeni) / 60, 1)
        d["son"], d["hata"] = now, None
        if ad == "Midas duyuru" and not self._midas_okundu:
            self._midas_okundu = True
            return True
        return bool(yeni)

    def _ham(self, kaynak: str, baslik: str, url: str, ts, coin: str | None = None, resmi: bool = False) -> dict:
        return {"kaynak": kaynak, "baslik": baslik, "url": _guvenli_url(url), "ts": ts,
                "coin": coin, "resmi": resmi or coin is not None}

    def _rss(self, url: str, kaynak: str, coin: str | None = None) -> list[dict]:
        return [self._ham(kaynak, n["title"], n["url"], n["published"], coin)
                for n in news.fetch_rss(url, session=self.session)]

    def _telegram(self, kanal: str, kaynak: str, coin: str | None = None) -> list[dict]:
        out = []
        for n in news.fetch_telegram(kanal, session=self.session):
            h = self._ham(kaynak, n["title"], n["url"], n["published"], coin, resmi=True)
            # news.py'de her mesajın url'si (dolayısıyla id'si) kanaldır: zaman ve metinle ayır
            h["anahtar"] = f"{n['published']}|{n['title']}"
            out.append(h)
        return out

    def _midas(self) -> list[dict]:
        resp = self.session.get(MIDAS, headers=news.UA, timeout=15)
        resp.raise_for_status()
        sayfa = _Bloklar()
        sayfa.feed(resp.text)
        sayfa.close()
        if not any(_MIDAS_SATIR.match(metin) or _TR_LISTE.search(metin) for metin, _ in sayfa.bloklar):
            raise ValueError("Midas duyuru sayfası tanınmadı")  # engel ya da bambaşka sayfa: okunmuş sayılmaz
        acilis: dict[str, str] = {}  # coin -> son işleme açılış günü
        for metin, _ in sayfa.bloklar:
            if (m := _MIDAS_SATIR.match(metin)) and not m[5]:
                acilis[m[1].upper()] = max(acilis.get(m[1].upper(), ""), m[4] + m[3] + m[2])
        out = []
        for metin, url in sayfa.bloklar:
            if (m := _MIDAS_SATIR.match(metin)) and acilis.get(m[1].upper(), "") > m[4] + m[3] + m[2]:
                continue  # çıkarılmış ama sonra yeniden açılmış
            if _TR_LISTE.search(metin) and gecenler(metin, self._kalip):
                h = self._ham("Midas duyuru", metin[:500], url or MIDAS, None, resmi=True)
                h["anahtar"] = h["baslik"]
                out.append(h)
        return out

    def _gdelt(self, now: float, elde: set) -> bool:
        """Her çağrıda en çok bir sorgu (GDELT sık isteği reddeder)."""
        if now < self._gdelt_sonra:
            return False
        for s in sorted(elde & set(self.coin)):
            d = self._durum.get(f"GDELT {s}")
            if d and d["deneme"] is not None and now - d["deneme"] < self._gdelt_ara:
                continue
            k = self.coin[s]
            adlar = dict.fromkeys(a.replace('"', "") for a in
                                  [*k.get("kurucular", []), *kimlik.kurumlar(k), k.get("proje", "")] if len(a) >= 3)
            if not adlar:
                continue
            terim = " OR ".join(f'"{a}"' for a in adlar)
            sorgu = f"({terim})" if len(adlar) > 1 else terim

            def getir(sorgu=sorgu):
                resp = self.session.get(GDELT, params={"query": sorgu, "mode": "artlist", "format": "json",
                                                       "timespan": "1d", "maxrecords": 50},
                                        headers=news.UA, timeout=15)
                if resp.status_code == 429:
                    self._gdelt_ara = min(self._gdelt_ara * 2, GDELT_EN_UZUN)
                    self._gdelt_sonra = now + self._gdelt_ara
                resp.raise_for_status()
                out = []
                for a in resp.json().get("articles", []):
                    alan = (a.get("domain") or urlsplit(a.get("url", "")).netloc).lower().removeprefix("www.")
                    try:
                        ts = datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                    except (KeyError, ValueError):
                        continue
                    h = self._ham(DOMAIN_ADI.get(alan, alan), str(a.get("title", ""))[:500], a.get("url", ""),
                                  int(ts.timestamp()))
                    if self._ilgili(h["baslik"]):
                        out.append(h)
                self._gdelt_ara = GDELT_ARA
                return out

            return self._calistir(now, f"GDELT {s}", 0, getir, elde)
        return False

    def _ilgili(self, baslik: str) -> dict[str, list[tuple[int, int]]]:
        """Başlıkta adı, şirketi ya da kurucusu geçen coinler."""
        out = gecenler(baslik, self._kalip)
        for s, p in self._kisi.items():
            if yer := [m.span() for m in p.finditer(baslik)]:
                out[s] = out.get(s, []) + yer
        return out

    def _ekle(self, now: float, hamlar: list[dict], elde: set) -> list[dict]:
        yeni, bildirilecek = [], []
        with self._kilit:
            for h in hamlar:
                anahtar = h.pop("anahtar", None) or h["url"] or h["baslik"]
                h["id"] = hashlib.sha1(f"{h['kaynak']}|{anahtar}".encode()).hexdigest()
            midas = {h["id"] for h in hamlar if h["kaynak"] == "Midas duyuru"} - self._midas_gorulen
            # ilk okumada satırların ne zaman yayınlandığı bilinmez: coin listeye alınmaz ama satış sinyali çıkmaz
            midas_sinyal = self._midas_okundu and len(midas) <= MIDAS_EN_COK
            for h in hamlar:
                hid = h["id"]
                midas_eski = hid in self._midas_gorulen
                if h["kaynak"] == "Midas duyuru":
                    self._midas_gorulen.add(hid)
                if hid in self._haberler or midas_eski or not h["baslik"]:
                    continue
                coin = h.pop("coin")
                if h["kaynak"] == "Midas duyuru":
                    nedenler = dict.fromkeys(midas_kalkan(h["baslik"], self._kalip, time.gmtime(now).tm_year), LISTE)
                    self._kaldirilan |= set(nedenler)
                    if not midas_sinyal:
                        nedenler = {}
                else:
                    nedenler = siniflandir(h["baslik"], self._kalip, coin)
                ilgili = self._ilgili(h["baslik"])
                if not nedenler and h["kaynak"] != "Midas duyuru":
                    nedenler = {s: YASAL for s, y in ilgili.items() if yasal(h["baslik"], y)}
                gecen = [coin] if coin else sorted(ilgili)
                h.update(ts=int(min(h["ts"] or now, now)), goruldu=int(now),
                         coinler=sorted(nedenler) or gecen,
                         seviye=("cikis" if h["resmi"] and YASAL not in nedenler.values() else "uyari") if nedenler else "bilgi",
                         neden=next(iter(nedenler.values()), ""))
                self._haberler[hid] = h
                yeni.append(h)
                if h["kaynak"] == "Binance duyuru":
                    self._kaldirilan |= {s for s, n in nedenler.items() if n == LISTE}
            for h in yeni:
                if h["seviye"] != "bilgi":
                    self._dogrula(h)
                    if elde & set(h["coinler"]) and now - h["ts"] < GUN:
                        bildirilecek.append(h)
        for h in bildirilecek:
            if self.bildir:
                try:
                    ne = "Ciddi kötü haber" if h["seviye"] == "cikis" else "Kötü haber uyarısı"
                    self.bildir(f"{ne} ({', '.join(h['coinler'])}, {h['neden']}): {h['baslik']} [{h['kaynak']}]")
                except Exception as exc:  # noqa: BLE001
                    log.warning("Haber bildirimi gönderilemedi: %s", exc)
        return yeni

    def _dogrula(self, h: dict) -> None:
        """24 saat içinde aynı coin için ikinci ayrı kaynak varsa ikisi de "cikis" olur.
        Birebir aynı başlık (kopya haber) ikinci kaynak sayılmaz."""
        if h["neden"] == YASAL:
            return
        baslik = re.sub(r"\W+", "", h["baslik"].lower())
        for o in self._haberler.values():
            if (o["seviye"] != "bilgi" and o["neden"] != YASAL and o["kaynak"] != h["kaynak"] and abs(o["ts"] - h["ts"]) <= GUN
                    and set(o["coinler"]) & set(h["coinler"])
                    and re.sub(r"\W+", "", o["baslik"].lower()) != baslik):
                o["seviye"] = h["seviye"] = "cikis"

    # --- sorgular ----------------------------------------------------------
    def _bul(self, coin: str, once_ts: float, seviyeler: tuple) -> dict | None:
        with self._kilit:
            uygun = [h for h in self._haberler.values() if h["seviye"] in seviyeler and coin in h["coinler"]
                     and h["ts"] > once_ts and h["goruldu"] > once_ts]
            return dict(max(uygun, key=lambda h: h["ts"])) if uygun else None

    def ciddi(self, coin: str, once_ts: float) -> dict | None:
        return self._bul(coin, once_ts, ("cikis", "uyari"))

    def cikis(self, coin: str, once_ts: float) -> dict | None:
        return self._bul(coin, once_ts, ("cikis",))

    def uyari(self, coin: str, once_ts: float) -> dict | None:
        return self._bul(coin, once_ts, ("uyari",))

    def kaldirilan(self) -> set[str]:
        with self._kilit:
            return set(self._kaldirilan)

    def akis(self, n: int) -> list[dict]:
        with self._kilit:
            return [dict(h) for h in sorted(self._haberler.values(), key=lambda h: h["ts"], reverse=True)[:n]]

    def kaynaklar(self) -> list[dict]:
        return [{"ad": ad, "son": d["son"], "hata": d["hata"], "gecikme_dk": d["gecikme_dk"]}
                for ad, d in list(self._durum.items())]
