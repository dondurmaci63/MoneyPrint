"""Canlı botun motoru: coin listesi, piyasa kapısı, alış sinyali, sahte cüzdan ve karne.

Servis `adim(now)`'u 20 sn'de bir çağırır; `durum()` ve `ilgi()` son adımın hazır kopyasını verir.
Kayıt `<klasor>/canli/kayit.json`; eskisi silinmez, `canli/arsiv/` altına taşınır.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import os
import random
import statistics
import threading
import time

from . import karne as karne_mod
from .cuzdan import (CANLI_SN, EPS, KURALLAR, Cuzdan, gecerli_fiyat, gun_no, saat_metni, uyanik,
                     yeni_hesap)
from .gosterge import birlestir, supertrend

log = logging.getLogger("moneyprint")

STABIL = {"USDT", "USDC", "FDUSD", "TUSD", "DAI", "BUSD", "USDP", "USDE", "USD1", "EUR", "EURI", "TRY"}
ARALIK_SN = {"5m": 300, "1h": 3600, "4h": 14400}
LIMIT = {"5m": 1000, "1h": 750, "4h": 300}
EGRI_SN = 3600
SAAT_PAYI = 5  # sn; bilgisayar saati biraz ileriyse oluşan mum kapanmış sanılmasın
TEKRAR_SN = 600  # coin listesinde verisi alınamayan varsa yeniden deneme


class Motor:
    def __init__(self, klasor, fiyat, haber, bildir, ayar, coinler=None):
        self.dizin = os.path.join(klasor, "canli")
        self.yol = os.path.join(self.dizin, "kayit.json")
        self.fiyat, self.haber, self.bildir, self.ayar = fiyat, haber, bildir, ayar
        self._coinler = coinler
        self.rng = random.Random()
        self._kilit = threading.Lock()
        self._mumlar: dict = {}
        self._k: dict | None = None
        self._hata = ""
        self._adaylar: list = []
        self._piyasa = {"acik": False, "btc_1s": False, "btc_4s": False, "yukselen": 0, "toplam": 0,
                        "neden": "Henüz veri yok"}
        self._ilgi: tuple = (set(), set())
        self._durum: dict = {}
        try:
            self._yukle(None)
        except OSError as e:
            self._hata = f"Kayıt okunamadı: {e}"
        self._hazirla(self._k["son_ts"] if self._k else time.time())

    # --- dışarıya -----------------------------------------------------------------
    def durum(self) -> dict:
        return copy.deepcopy(self._durum)

    def ilgi(self) -> tuple[set, set]:
        elde, aday = self._ilgi
        return set(elde), set(aday)

    def adim(self, now: float) -> None:
        with self._kilit:
            self._hata = ""
            try:
                self._adim(now)
            except Exception as e:  # servis döngüsü durmasın
                log.exception("Motor adımı tamamlanamadı")
                self._hata = str(e) or type(e).__name__
            try:
                self._hazirla(now)
            except Exception as e:
                log.exception("Motor durumu hazırlanamadı")
                self._durum["hata"] = str(e)

    # --- kayıt --------------------------------------------------------------------
    def kurallar_no(self) -> str:
        sozluk = dict(KURALLAR, **{k: self.ayar[k] for k in ("saat_bas", "saat_son", "butce")})
        return hashlib.sha1(json.dumps(sozluk, sort_keys=True).encode()).hexdigest()[:8]

    def _arsivle(self, ad: str) -> None:
        hedef_dizin = os.path.join(self.dizin, "arsiv")
        os.makedirs(hedef_dizin, exist_ok=True)
        hedef, i = os.path.join(hedef_dizin, f"{ad}.json"), 1
        while os.path.exists(hedef):
            i += 1
            hedef = os.path.join(hedef_dizin, f"{ad}-{i}.json")
        os.replace(self.yol, hedef)

    def _yukle(self, now: float | None) -> None:
        """Kaydı açar. Kurallar değiştiyse ya da kayıt bozuksa arşivleyip sıfırdan başlar.

        `now` yoksa (ilk açılış) yalnız okur, yeni kayıt oluşturmaz."""
        no = self.kurallar_no()
        if self._k is None and os.path.exists(self.yol):
            try:
                with open(self.yol, encoding="utf-8") as f:
                    k = json.load(f)
                _dogrula(k)
                self._k = k
            except (ValueError, LookupError, TypeError, AttributeError):
                self._arsivle(f"bozuk-{int(now or os.path.getmtime(self.yol))}")
                self._hata = "Kayıt bozuktu; arşive taşındı, sayaç sıfırdan başladı"
                self._bildir(self._hata)
        if self._k is not None and self._k["kurallar_no"] != no:
            if now is None:
                return
            if os.path.exists(self.yol):
                self._arsivle(f"kayit-{int(now)}-{self._k['kurallar_no']}")
            self._k = None
            self._bildir("Kurallar değişti: eski kayıt arşivlendi, sayaç sıfırlandı")
        if self._k is None and now is not None:
            butce, gun = float(self.ayar["butce"]), gun_no(now)
            self._k = {"kurallar_no": no, "butce": butce, "baslangic": now, "son_ts": now, "egri": [],
                       "evren": None, "bot": yeni_hesap(butce, gun), "rastgele": yeni_hesap(butce, gun)}

    def _kaydet(self) -> None:
        os.makedirs(self.dizin, exist_ok=True)
        tmp = self.yol + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._k, f, ensure_ascii=False)
        os.replace(tmp, self.yol)

    def _bildir(self, metin: str) -> None:
        try:
            self.bildir(f"Sahte cüzdan | {metin}")
        except Exception:
            log.exception("Bildirim gönderilemedi")

    def _sorun(self, metin: str) -> None:
        log.warning(metin)
        self._hata = metin

    # --- fiyat --------------------------------------------------------------------
    def _kapali(self, coin: str, aralik: str, now: float) -> list:
        """Kapanmış mumlar; yeni mum kapanana kadar yeniden istenmez."""
        onbellek = self._mumlar.get((coin, aralik))
        if onbellek and now * 1000 < onbellek[-1].close_time + 1 + ARALIK_SN[aralik] * 1000:
            return onbellek
        liste = [c for c in self.fiyat.mumlar(coin, aralik, LIMIT[aralik]) if c.close_time < (now - SAAT_PAYI) * 1000]
        self._mumlar[(coin, aralik)] = liste
        return liste

    def _guncel(self, coin: str, aralik: str, now: float) -> list:
        """Kapanmış mumlar; veri eskiyse hata."""
        liste = self._kapali(coin, aralik, now)
        if not liste or now - (liste[-1].close_time + 1) / 1000 > 2 * ARALIK_SN[aralik]:
            raise ValueError(f"{coin} {aralik} verisi eski")
        return liste

    def _son_fiyat(self, coin: str, now: float) -> float:
        liste = [c for c in self.fiyat.mumlar(coin, "1m", 3) if c.close_time < (now - SAAT_PAYI) * 1000]
        if not liste or now - (liste[-1].close_time + 1) / 1000 > CANLI_SN or not gecerli_fiyat(liste[-1].close):
            raise ValueError(f"{coin} güncel fiyatı yok")
        return liste[-1].close

    def _yesil_1s(self, coin: str, now: float):
        try:
            return supertrend(self._guncel(coin, "1h", now))[-1]
        except Exception as e:
            self._sorun(str(e))
            return None

    # --- adım ---------------------------------------------------------------------
    def _adim(self, now: float) -> None:
        self._yukle(now)
        k = self._k
        k["son_ts"] = now
        bot, rast = self._cuzdan("bot"), self._cuzdan("rastgele")
        for c in (bot, rast):
            c.yeni_gun(gun_no(now))
        for c, ad in ((bot, "bot"), (rast, "rastgele")):
            for p in list(c.h["acik"]):
                self._yonet(c, p, now, ad == "bot")
        try:
            self._evren(now)
            self._degerlendir(now)
        except Exception as e:
            self._adaylar = []
            self._piyasa = dict(self._piyasa, acik=False, neden="Fiyat verisi alınamadı")
            self._sorun(str(e))
        for c in (bot, rast):  # zarar durdur sonrası günlük sınır, dolumdan önce işlesin
            c.guncelle()
        for c, ad in ((bot, "bot"), (rast, "rastgele")):
            for b in list(c.h["bekleyen"]):
                self._doldur(c, b, now, ad == "bot")
        for c in (bot, rast):
            c.guncelle()
        self._bot_al(bot, now)
        self._rastgele_al(rast, now)
        egri = k["egri"]
        if not egri or now - egri[-1][0] >= EGRI_SN:
            egri.append([int(now), round(bot.h["son_deger"], 2), round(rast.h["son_deger"], 2)])
        self._kaydet()

    def _cuzdan(self, ad: str) -> Cuzdan:
        return Cuzdan(self._k[ad], self.ayar["saat_bas"], self.ayar["saat_son"])

    def _yonet(self, c: Cuzdan, p: dict, now: float, bildir: bool) -> None:
        """Haber kurallarını ve işlenmemiş 1 dk mumlarını pozisyona uygular."""
        coin = p["coin"]
        olaylar: list[str] = []
        try:
            for _ in range(200):  # 200 x 1000 dk
                bas = int(p["islenen"] + 60) * 1000
                gelen = self.fiyat.mumlar(coin, "1m", 1000, start=bas)
                yeni = [m for m in gelen if m.open_time >= bas and m.close_time < (now - SAAT_PAYI) * 1000]
                for m in yeni:
                    olaylar += c.mum(p, m, now, lambda: self._yesil_1s(coin, now))
                    if p not in c.h["acik"]:
                        break
                if p not in c.h["acik"] or len(gelen) < 1000 or not yeni:
                    break
        except Exception as e:
            self._sorun(str(e))
        if p in c.h["acik"]:
            try:
                if self.haber.cikis(coin, p["sinyal_ts"]):
                    s = c.sinyal(p, 1, now, "ciddi kötü haber")
                    if s:
                        olaylar.append(s)
                u = self.haber.uyari(coin, p["sinyal_ts"])
                # güncel fiyat yoksa uyarı sonraki adıma kalır
                if u and u["id"] not in p["uyarilar"] and now - (p["islenen"] + 60) <= CANLI_SN:
                    p["uyarilar"].append(u["id"])
                    yeni_stop = p["fiyat"] * (1 - KURALLAR["uyari_stop"])
                    if yeni_stop > p["stop"]:
                        p["stop"] = yeni_stop
                        olaylar.append(f"{coin}: kötü haber uyarısı, stopu {yeni_stop:.8g} fiyatına çıkar: "
                                       f"{u.get('baslik', '')}")
            except Exception as e:
                self._sorun(f"Haber okunamadı: {e}")
        if bildir:
            for o in olaylar:
                self._bildir(o)

    # --- coin listesi -------------------------------------------------------------
    def _kimlik(self) -> dict:
        if self._coinler:
            return self._coinler()
        from .kimlik import coinler
        return coinler()

    def _evren(self, now: float) -> None:
        e = self._k["evren"]
        if e and e["gun"] == gun_no(now) and not (e["tekrar"] and now >= e["tekrar"]):
            return
        liste, elenen, eksik = [], [], 0
        kaldirilan = self.haber.kaldirilan()
        coinler = self._kimlik()
        for coin in coinler:
            try:
                neden = "stabil coin" if coin in STABIL else \
                    "Midas'ta yok" if coinler[coin].get("midas") is False else \
                    "listeden kaldırılacağı duyuruldu" if coin in kaldirilan else self._eleme(coin, now)
            except Exception as hata:
                neden, eksik = "veri alınamadı", eksik + 1
                log.warning("%s elenemedi: %s", coin, hata)
                if coin == "BTC":  # ağ yoksa bütün listeyi bekletme
                    raise
            if neden:
                elenen.append({"coin": coin, "neden": neden})
            else:
                liste.append(coin)
        self._k["evren"] = {"gun": gun_no(now), "liste": liste, "elenen": elenen,
                            "tekrar": now + TEKRAR_SN if eksik else None}

    def _eleme(self, coin: str, now: float) -> str | None:
        ilk = self.fiyat.mumlar(coin, "1d", 1, start=0)
        if not ilk or now - ilk[0].open_time / 1000 < KURALLAR["yas_gun"] * 86400:
            return "bir yıldan yeni"
        gunluk = [c for c in self.fiyat.mumlar(coin, "1d", 8) if c.close_time < (now - SAAT_PAYI) * 1000][-7:]
        # mumda yalnız coin hacmi var: USDT hacmi yaklaşık olarak hacim x kapanış
        if len(gunluk) < 7 or statistics.median(c.volume * c.close for c in gunluk) <= KURALLAR["hacim_usdt"]:
            return "günlük hacim 10 milyon USDT altında"
        k = [c.close for c in self._guncel(coin, "1h", now)][-(30 * 24 + 6):]
        hareket = [abs(k[i] / k[i - 6] - 1) for i in range(6, len(k))]
        if not hareket or statistics.median(hareket) < KURALLAR["hareket_6s"] - EPS:
            return "6 saatlik hareket çok küçük"
        return None

    # --- giriş koşulları ----------------------------------------------------------
    def _degerlendir(self, now: float) -> None:
        liste = self._k["evren"]["liste"]
        btc1 = supertrend(self._guncel("BTC", "1h", now))[-1]
        btc4 = supertrend(self._guncel("BTC", "4h", now))[-1]
        yon = {}
        for coin in liste:
            try:
                yon[coin] = supertrend(self._guncel(coin, "1h", now))[-1]
            except Exception as e:
                self._sorun(str(e))
        yukselen, toplam = sum(yon.values()), len(liste)
        cogunluk = yukselen * 2 > toplam
        neden = "BTC 1 saatlik yön aşağı" if not btc1 else "BTC 4 saatlik yön aşağı" if not btc4 else \
            "" if cogunluk else "coinlerin yarısından fazlası yükselmiyor"
        self._piyasa = {"acik": not neden, "btc_1s": btc1, "btc_4s": btc4, "yukselen": yukselen,
                        "toplam": toplam, "neden": neden or "Piyasa alıma açık"}
        coinler = self._kimlik()
        kaldirilan = self.haber.kaldirilan()
        adaylar = []
        for coin in yon:
            try:
                a = self._aday(coin, now, kaldirilan)
            except Exception as e:
                self._sorun(str(e))
                continue
            a["ad"] = coinler.get(coin, {}).get("ad", coin)
            if a["uygun"] and neden:
                a.update(uygun=False, neden=neden)
            adaylar.append(a)
        adaylar.sort(key=lambda a: (not a["uygun"], -a["hacim_kat"]))
        self._adaylar = adaylar

    def _aday(self, coin: str, now: float, kaldirilan: set) -> dict:
        bes = self._guncel(coin, "5m", now)
        yesil = {str(dk): supertrend(bes if dk == 5 else birlestir(bes, dk))[-1] for dk in KURALLAR["st_dk"]}
        degisim = bes[-1].close / bes[-73].close - 1
        saatlik = self._guncel(coin, "1h", now)
        son = saatlik[-1]
        hacimler = {c.open_time: c.volume for c in saatlik}
        onceki = [hacimler.get(son.open_time - g * 86_400_000) for g in range(1, KURALLAR["hacim_gun"] + 1)]
        onceki = [v for v in onceki if v is not None]
        ortanca = statistics.median(onceki) if len(onceki) == KURALLAR["hacim_gun"] else 0
        kat = son.volume / ortanca if ortanca > 0 else 0.0
        neden = ""
        if coin in kaldirilan:
            neden = "listeden kaldırılacağı duyuruldu"
        elif sum(yesil.values()) < KURALLAR["st_en_az"]:
            neden = "kısa vadeli yön yeterince yeşil değil"
        elif kat < KURALLAR["hacim_kat"] - EPS:
            neden = "hacim artışı yetersiz"
        elif degisim > KURALLAR["yukselis_6s"] + EPS:
            neden = "son 6 saatte %5'ten fazla yükselmiş"
        elif self.haber.ciddi(coin, now - KURALLAR["haber_saat"] * 3600):
            neden = "son 24 saatte ciddi kötü haber"
        return {"coin": coin, "fiyat": bes[-1].close, "degisim_6s": round(degisim * 100, 2), "yesil": yesil,
                "hacim_kat": round(kat, 2) if math.isfinite(kat) else 0.0, "uygun": not neden,
                "neden": neden or "bütün koşullar uygun"}

    # --- alış ---------------------------------------------------------------------
    def _emir(self, c: Cuzdan, coin: str, now: float) -> float | None:
        try:
            fiyat = self._son_fiyat(coin, now)
        except Exception as e:
            self._sorun(str(e))
            return None
        c.h["bekleyen"].append({"coin": coin, "ts": now, "fiyat": fiyat})
        return fiyat

    def _bot_al(self, c: Cuzdan, now: float) -> None:
        if not uyanik(now, c.saat_bas, c.saat_son):
            return
        for a in self._adaylar:  # hacim katı büyük olan önce
            if a["uygun"] and c.alabilir(a["coin"]):
                fiyat = self._emir(c, a["coin"], now)
                if fiyat:
                    self._bildir(f"{a['coin']}: alış sinyali, fiyat {fiyat:g}; "
                                 f"{saat_metni(now + KURALLAR['gecikme_sn'])} fiyatıyla işlenecek")

    def _rastgele_an(self, c: Cuzdan, bas: float) -> float:
        """`bas`tan sonraki 6 saatin alış saatlerine düşen rastgele bir an."""
        pencere = KURALLAR["rastgele_pencere_sn"]
        while True:
            dakikalar = [bas + s for s in range(0, pencere, 60) if uyanik(bas + s, c.saat_bas, c.saat_son)]
            if dakikalar:
                return self.rng.choice(dakikalar)
            bas += pencere

    def _rastgele_al(self, c: Cuzdan, now: float) -> None:
        planlar = c.h["planlar"]
        liste = self._k["evren"]["liste"] if self._k["evren"] else []
        for ts in sorted(planlar):
            if ts > now or not liste:
                continue
            if now - ts > CANLI_SN:  # uygulama kapalıyken kaçtı: yeniden çekilir
                planlar.remove(ts)
                planlar.append(self._rastgele_an(c, now))
                continue
            if not uyanik(now, c.saat_bas, c.saat_son):
                continue
            planlar.remove(ts)
            secenek = [x for x in liste if c.alabilir(x)]
            if not secenek:
                planlar.append(self._rastgele_an(c, now + 60))
            elif self._emir(c, self.rng.choice(secenek), now) is None:
                planlar.append(ts)  # fiyat yok: sonraki adımda yeniden

    def _doldur(self, c: Cuzdan, b: dict, now: float, gercek: bool) -> None:
        """Bekleyen alış: sinyalden 5 dk sonra başlayan 1 dk mumunun açılışından dolar."""
        coin, hedef = b["coin"], math.ceil((b["ts"] + KURALLAR["gecikme_sn"]) / 60) * 60
        if now < hedef + 60:
            return
        try:
            gelen = self.fiyat.mumlar(coin, "1m", 1, start=hedef * 1000)
            m = gelen[0] if gelen and gelen[0].close_time < (now - SAAT_PAYI) * 1000 else None
            haber = gercek and (self.haber.ciddi(coin, b["ts"] - KURALLAR["haber_saat"] * 3600)
                                or coin in self.haber.kaldirilan())
        except Exception as e:
            self._sorun(str(e))
            m, haber = None, False
            if now - hedef <= CANLI_SN:
                return
        iptal = ""
        if m is None:
            if now - hedef <= CANLI_SN:
                return
            iptal = "fiyat zamanında alınamadı"
        elif m.open_time != hedef * 1000 or (m.close_time + 1) / 1000 < now - CANLI_SN:
            iptal = "zamanında işlenemedi"
        elif abs(m.open / b["fiyat"] - 1) > KURALLAR["kayma_iptal"] + EPS:
            iptal = "fiyat %0,5'ten fazla oynadı"
        elif haber:
            iptal = "ciddi kötü haber"
        elif c.h["durdu"]:
            iptal = "günlük kayıp sınırı"
        c.h["bekleyen"].remove(b)
        p = None if iptal else c.al(coin, m.open, hedef, b["ts"])
        if not p:
            if gercek:
                self._bildir(f"{coin}: alış iptal ({iptal or 'nakit yok'})")
            else:  # bot yalnız gerçekleşen alış için plan üretir: karşılaştırma eşit sayıda kalsın
                c.h["planlar"].append(self._rastgele_an(c, now + 60))
            return
        if gercek:
            self._bildir(f"{coin}: {m.open:g} fiyatından alındı, zarar durdur {p['stop']:.8g}")
            rast = self._cuzdan("rastgele")
            rast.h["planlar"].append(self._rastgele_an(rast, now))
        self._yonet(c, p, now, gercek)

    # --- durum --------------------------------------------------------------------
    def _hazirla(self, now: float) -> None:
        k = self._k
        if k is None:
            butce = float(self.ayar["butce"])
            bot = yeni_hesap(butce, gun_no(now))
            k = {"butce": butce, "baslangic": now, "egri": [], "evren": None, "bot": bot,
                 "rastgele": bot}
        bot, butce = k["bot"], k["butce"]
        evren = k["evren"] or {"liste": [], "elenen": []}
        acik = []
        for p in bot["acik"]:
            b = p["bekleyen"]
            deger = p["adet"] * p["fiyat"] * (1 - KURALLAR["fark"]) * (1 - KURALLAR["komisyon"])
            sure = KURALLAR["uzun_sure_sn" if p["uzatildi"] else "sure_sn"]
            acik.append({
                "coin": p["coin"], "giris": p["giris"], "fiyat": p["fiyat"], "stop": p["stop"],
                "tepe": p["tepe"], "tutar": round(p["tutar"] * p["adet"] / p["adet0"], 2),
                "getiri": round(((p["gelen"] + deger) / p["tutar"] - 1) * 100, 2), "alis_ts": int(p["alis_ts"]),
                "yari_satildi": p["yari_satildi"], "son_ts": int(p["alis_ts"] + sure),
                "bekleyen": b and f"{'Tamamı' if b['oran'] >= 1 else 'Yarısı'} {saat_metni(b['vade'])} "
                                  f"satılacak: {b['neden']}"})
        egri = list(k["egri"])
        if egri and now > egri[-1][0]:
            egri.append([int(now), round(bot["son_deger"], 2), round(k["rastgele"]["son_deger"], 2)])
        if len(egri) > 500:
            egri = [egri[round(i * (len(egri) - 1) / 499)] for i in range(500)]
        self._ilgi = ({p["coin"] for p in bot["acik"]},
                      {b["coin"] for b in bot["bekleyen"]} |
                      {a["coin"] for a in self._adaylar if sum(a["yesil"].values()) >= KURALLAR["st_en_az"]})
        self._durum = copy.deepcopy({
            "ts": int(now), "hata": self._hata, "piyasa": self._piyasa, "adaylar": self._adaylar,
            "elenen": evren["elenen"],
            "cuzdan": {
                "toplam": round(bot["son_deger"], 2), "nakit": round(bot["nakit"], 2), "butce": butce,
                "getiri": round((bot["son_deger"] / butce - 1) * 100, 2),
                "gun_getiri": round((bot["son_deger"] / bot["gun_bas"] - 1) * 100, 2),
                "alim_durdu": bot["durdu"], "acik": acik,
                "bekleyen_alis": [{"coin": b["coin"], "ts": int(b["ts"]), "fiyat": b["fiyat"]}
                                  for b in bot["bekleyen"]]},
            "islemler": list(reversed(bot["islemler"][-100:])),
            "karne": karne_mod.karne(bot, k["rastgele"], butce, k["baslangic"], now),
            "egri": egri, "kurallar_no": self.kurallar_no()})


def _dogrula(k: dict) -> None:
    """Kayıtta beklenen alanlar ve türler yoksa hata."""
    ornek = yeni_hesap(1.0, 0)
    for ad in ("bot", "rastgele"):
        for alan, deger in ornek.items():
            tur = (int, float) if isinstance(deger, float) else type(deger)
            if not isinstance(k[ad][alan], tur):
                raise TypeError(alan)
        for p in k[ad]["acik"]:
            for alan in ("coin", "giris", "fiyat", "stop", "tepe", "adet", "adet0", "tutar", "gelen",
                         "satis_toplam", "islenen", "alis_ts", "sinyal_ts", "yari", "yari_satildi",
                         "uzatildi", "bekleyen", "uyarilar", "nedenler"):
                p[alan]
    k["kurallar_no"], k["egri"], k["evren"]
    float(k["butce"]), float(k["baslangic"]), float(k["son_ts"])
