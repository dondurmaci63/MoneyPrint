"""Sahte cüzdan: dolum, masraf ve çıkış kuralları. Bot ve kontrol hesabı aynı sınıfı kullanır.

Tutarlar TL, fiyatlar USDT'dir; getiri yalnız USDT fiyat değişiminden hesaplanır (kur yok sayılır).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from ..models import Candle

# Bu sözlük (ve saatler, bütçe) değişirse sayaç sıfırlanır.
KURALLAR = {
    "surum": 1,
    "hacim_usdt": 10_000_000, "yas_gun": 365, "hareket_6s": 0.003,
    "st": [10, 3], "st_dk": [5, 15, 30, 60], "st_en_az": 3,
    "hacim_kat": 2.0, "hacim_gun": 20, "yukselis_6s": 0.05, "haber_saat": 24,
    "coin_pay": 0.25, "en_cok_acik": 3, "gun_dusus": 0.02,
    "gecikme_sn": 300, "kayma_iptal": 0.005, "komisyon": 0.0015, "fark": 0.001,
    "stop": 0.02, "hedef": 0.03, "iz": 0.015, "kar_en_erken_sn": 900,
    "sure_sn": 6 * 3600, "uzun_sure_sn": 24 * 3600, "uyari_stop": 0.01,
    "rastgele_pencere_sn": 6 * 3600,
}
TR = timezone(timedelta(hours=3))
CANLI_SN = 180  # bundan eski kapanmış mum "uygulama kapalıyken" sayılır: yalnız stop işler
EPS = 1e-9


def gun_no(ts: float) -> int:
    return int((ts + 3 * 3600) // 86400)


def saat_metni(ts: float) -> str:
    return datetime.fromtimestamp(ts, TR).strftime("%H:%M")


def uyanik(ts: float, bas: int, son: int) -> bool:
    return bas <= datetime.fromtimestamp(ts, TR).hour < son


def satis_vadesi(ts: float, bas: int, son: int) -> float:
    """Satış sinyali 5 dk sonra dolar; uyku saatinde verilen sinyal sabahı bekler."""
    if not uyanik(ts, bas, son):
        an = datetime.fromtimestamp(ts, TR)
        sabah = an.replace(hour=bas, minute=0, second=0, microsecond=0)
        if sabah <= an:
            sabah += timedelta(days=1)
        ts = sabah.timestamp()
    return ts + KURALLAR["gecikme_sn"]


def net_oran() -> float:
    """Piyasa fiyatından satışta ele geçen pay."""
    return (1 - KURALLAR["fark"]) * (1 - KURALLAR["komisyon"])


def basa_bas(giris: float) -> float:
    """Masraf dahil ne kâr ne zarar eden satış fiyatı."""
    return giris * (1 + KURALLAR["fark"]) / (net_oran() * (1 - KURALLAR["komisyon"]))


def yeni_hesap(butce: float, gun: int) -> dict:
    return {"nakit": butce, "acik": [], "bekleyen": [], "islemler": [], "planlar": [], "gunler": {},
            "gun": gun, "gun_bas": butce, "durdu": False, "son_deger": butce, "zirve": butce, "dusus": 0.0}


class Cuzdan:
    def __init__(self, hesap: dict, saat_bas: int, saat_son: int):
        self.h = hesap
        self.saat_bas, self.saat_son = saat_bas, saat_son

    # --- değer ve sınırlar ------------------------------------------------------
    def deger(self) -> float:
        """Nakit + açık pozisyonlar şimdi satılsa ele geçecek tutar."""
        return self.h["nakit"] + sum(p["adet"] * p["fiyat"] * net_oran() for p in self.h["acik"])

    def yeni_gun(self, gun: int) -> None:
        if gun != self.h["gun"]:
            self.h.update(gun=gun, gun_bas=self.h["son_deger"], durdu=False)

    def guncelle(self) -> None:
        h, v = self.h, self.deger()
        h["son_deger"] = v
        h["gunler"][str(h["gun"])] = v
        h["zirve"] = max(h["zirve"], v)
        h["dusus"] = max(h["dusus"], 1 - v / h["zirve"])
        if v <= h["gun_bas"] * (1 - KURALLAR["gun_dusus"]) + 1e-6:
            h["durdu"] = True

    def alabilir(self, coin: str) -> bool:
        h = self.h
        dolu = [p["coin"] for p in h["acik"]] + [b["coin"] for b in h["bekleyen"]]
        return not h["durdu"] and coin not in dolu and len(dolu) < KURALLAR["en_cok_acik"] and h["nakit"] >= 1

    # --- alış ve satış ----------------------------------------------------------
    def al(self, coin: str, fiyat: float, ts: float, sinyal_ts: float) -> dict | None:
        tutar = min(self.deger() * KURALLAR["coin_pay"], self.h["nakit"])
        if tutar < 1:
            return None
        adet = tutar * (1 - KURALLAR["komisyon"]) / (fiyat * (1 + KURALLAR["fark"]))
        p = {"coin": coin, "alis_ts": ts, "sinyal_ts": sinyal_ts, "giris": fiyat, "fiyat": fiyat,
             "tepe": fiyat, "stop": fiyat * (1 - KURALLAR["stop"]), "adet": adet, "adet0": adet,
             "tutar": tutar, "gelen": 0.0, "satis_toplam": 0.0, "islenen": ts - 60, "yari": False,
             "yari_satildi": False, "uzatildi": False, "bekleyen": None, "uyarilar": [], "nedenler": []}
        self.h["nakit"] -= tutar
        self.h["acik"].append(p)
        return p

    def sat(self, p: dict, oran: float, fiyat: float, ts: float, neden: str) -> str:
        adet = p["adet"] * oran
        gelen = adet * fiyat * net_oran()
        self.h["nakit"] += gelen
        p["adet"] -= adet
        p["gelen"] += gelen
        p["satis_toplam"] += adet * fiyat
        p["nedenler"].append(neden)
        if oran < 1:
            p["yari_satildi"] = True
            return f"{p['coin']}: yarısı {fiyat:g} fiyatından satıldı ({neden})"
        self.h["acik"].remove(p)
        net = p["gelen"] - p["tutar"]
        self.h["islemler"].append({
            "coin": p["coin"], "alis_ts": p["alis_ts"], "satis_ts": ts, "giris": p["giris"],
            "cikis": p["satis_toplam"] / p["adet0"], "getiri": round(net / p["tutar"] * 100, 4),
            "net_tl": round(net, 2), "neden": ", ".join(p["nedenler"])})
        return f"{p['coin']}: {fiyat:g} fiyatından satıldı ({neden}), sonuç %{net / p['tutar'] * 100:+.2f}"

    def sinyal(self, p: dict, oran: float, ts: float, neden: str) -> str | None:
        """Gecikmeli satış sinyali. Bekleyen yarım satış tam satışa yükseltilebilir."""
        b = p["bekleyen"]
        if b and (b["oran"] >= 1 or oran < 1):
            return None
        vade = satis_vadesi(ts, self.saat_bas, self.saat_son)
        p["bekleyen"] = {"oran": oran, "vade": min(vade, b["vade"]) if b else vade, "neden": neden}
        ne = "tamamını" if oran >= 1 else "yarısını"
        return f"{p['coin']}: {ne} sat sinyali ({neden}), işlem saati {saat_metni(p['bekleyen']['vade'])}"

    def mum(self, p: dict, m: Candle, now: float, yesil_1s) -> list[str]:
        """Kapanmış bir 1 dakikalık mumu pozisyona uygular. `yesil_1s()` -> True/False/None (veri yok)."""
        olay: list[str] = []
        ac, son = m.open_time / 1000, (m.close_time + 1) / 1000
        p["islenen"] = ac
        p["fiyat"] = m.close
        canli = son >= now - CANLI_SN
        b = p["bekleyen"]
        # kaçan satış uyku saatine denk geldiyse yeniden sabaha bırakılır
        if b and canli and ac - b["vade"] > CANLI_SN and not uyanik(ac, self.saat_bas, self.saat_son):
            b["vade"] = satis_vadesi(ac, self.saat_bas, self.saat_son)
        if b and canli and ac >= b["vade"]:
            p["bekleyen"] = None
            olay.append(self.sat(p, b["oran"], m.open, ac, b["neden"]))
            if b["oran"] >= 1:
                return olay
        if m.open <= p["stop"] * (1 + EPS):
            olay.append(self.sat(p, 1, m.open, ac, "zarar durdur"))
            return olay
        if m.low <= p["stop"] * (1 + EPS):
            olay.append(self.sat(p, 1, p["stop"], ac, "zarar durdur"))
            return olay
        p["tepe"] = max(p["tepe"], m.close)
        if not canli:
            return olay
        yas = son - p["alis_ts"]
        k = KURALLAR
        s = None
        if yas >= k["uzun_sure_sn"]:
            s = self.sinyal(p, 1, son, "24 saat doldu")
        elif yas >= k["sure_sn"] and not p["uzatildi"] and not (p["bekleyen"] and p["bekleyen"]["oran"] >= 1):
            kar = m.close > basa_bas(p["giris"])
            yesil = yesil_1s() if kar else False
            if yesil:
                p["uzatildi"] = True
                p["stop"] = max(p["stop"], basa_bas(p["giris"]))
                olay.append(f"{p['coin']}: 24 saate kadar tutuluyor, stop {p['stop']:.8g} fiyatına çekildi")
            elif yesil is not None:
                s = self.sinyal(p, 1, son, "6 saat doldu")
        if s:
            olay.append(s)
        if yas >= k["kar_en_erken_sn"]:
            if p["yari"] and m.close <= p["tepe"] * (1 - k["iz"]) * (1 + EPS):
                s = self.sinyal(p, 1, son, "tepeden %1,5 düşüş")
            elif not p["yari"] and m.close >= p["giris"] * (1 + k["hedef"]) * (1 - EPS):
                s = self.sinyal(p, 0.5, son, "%3 kâr")
                p["yari"] = True
            else:
                return olay
            if s:
                olay.append(s)
        return olay


def gecerli_fiyat(x: float) -> bool:
    return math.isfinite(x) and x > 0
