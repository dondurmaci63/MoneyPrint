"""Test karnesi: sahte hesabın sonucu şartlara göre ölçülür. Kazanç sözü vermez."""

from __future__ import annotations

import math
import statistics

EN_AZ_GUN, EN_AZ_ISLEM, EN_AZ_T, EN_COK_DUSUS = 30, 100, 2.0, 10.0


def t_degeri(xs: list[float]) -> float:
    """Ortalamanın sıfırdan farkı için t. Dağılım yoksa (ya da tek gözlem) 0."""
    if len(xs) < 2:
        return 0.0
    s = statistics.stdev(xs)
    return statistics.fmean(xs) / (s / math.sqrt(len(xs))) if s > 1e-12 else 0.0


def gunluk_getiriler(hesap: dict, butce: float) -> list[float]:
    out, onceki = [], butce
    for gun in sorted(hesap["gunler"], key=int):
        v = hesap["gunler"][gun]
        out.append(v / onceki - 1)
        onceki = v
    return out


def karne(bot: dict, rastgele: dict, butce: float, baslangic: float, now: float) -> dict:
    gun = int(max(0, now - baslangic) // 86400)
    islemler = bot["islemler"]
    n = len(islemler)
    getiri = (bot["son_deger"] / butce - 1) * 100
    r_getiri = (rastgele["son_deger"] / butce - 1) * 100
    t = min(t_degeri([i["getiri"] for i in islemler]), t_degeri(gunluk_getiriler(bot, butce)))
    dusus = bot["dusus"] * 100

    def sart(ad, deger, hedef, tamam):
        return {"ad": ad, "deger": deger, "hedef": hedef, "tamam": bool(tamam)}

    sartlar = [
        sart("Gün sayısı", gun, f"en az {EN_AZ_GUN}", gun >= EN_AZ_GUN),
        sart("Kapanan işlem", n, f"en az {EN_AZ_ISLEM}", n >= EN_AZ_ISLEM),
        sart("Net getiri (%)", round(getiri, 2), "0'dan büyük", getiri > 0),
        sart("Şans payı puanı", round(t, 2), "2'den büyük", t > EN_AZ_T),
        sart("Rastgele alıma fark (%)", round(getiri - r_getiri, 2), "0'dan büyük", getiri > r_getiri),
        sart("Nakitte beklemeye fark (%)", round(getiri, 2), "0'dan büyük", getiri > 0),
        sart("En büyük düşüş (%)", round(dusus, 2), "%10'dan küçük", dusus < EN_COK_DUSUS),
    ]
    if not (sartlar[0]["tamam"] and sartlar[1]["tamam"]):
        sonuc = "Henüz karar için erken: yeterli gün ve işlem birikmedi."
    elif all(s["tamam"] for s in sartlar):
        sonuc = "Şartların hepsi sağlandı. Bu, ileride kazanç sağlayacağı anlamına gelmez."
    else:
        sonuc = "Şartlar sağlanmadı."
    return {"gun": gun, "islem": n, "getiri": round(getiri, 2), "t": round(t, 2), "dusus": round(dusus, 2),
            "kazanma": round(100 * sum(i["net_tl"] > 0 for i in islemler) / n, 2) if n else 0.0,
            "rastgele": {"getiri": round(r_getiri, 2), "islem": len(rastgele["islemler"])},
            "sartlar": sartlar, "sonuc": sonuc, "baslangic": int(baslangic)}
