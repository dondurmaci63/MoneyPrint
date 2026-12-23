"""Raporlar: okunur günlük ve haftalık özet (.md). Ham sayılar JSON ve CSV olarak yanlarında durur.

Bütün dosyalar yalnızca kullanıcının klasörüne yazılır, hiçbir yere gönderilmez.
"""

from __future__ import annotations

import os
import time

from .veri import write_atomic, write_json


def _i(v: int) -> str:
    return f"{v:,}".replace(",", ".")


def _n(v: float | None, d: int = 1) -> str:
    return "-" if v is None else f"{v:.{d}f}".replace(".", ",")


def _p(v: float | None, d: int = 1) -> str:
    return "-" if v is None else f"%{_n(v, d)}"


def _d(ms: int) -> str:
    return time.strftime("%d.%m.%Y", time.gmtime(ms / 1000))


def _ok(v: bool | None) -> str:
    return "-" if v is None else "geçti" if v else "kaldı"


def _table(head: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + [
        "| " + " | ".join(str(c) for c in r) + " |" for r in rows] + [""]


def _coin(name: str) -> str:
    return name.replace("_TRY", "")


def _today(e: dict) -> list[str]:
    b, k = e["bugun"], e["karne"]
    lines = [f"## Sistemin {_d(b['gun'])} kapanışındaki kararı (sahte para)", f"Piyasanın durumu: **{b['durum']['ad']}**. {b['durum']['anlat']}.", ""]
    lines += _table(["Nerede", "Pay", "7 günlük tahmin (%80 olasılıkla)"], [
        [_coin(x["coin"]), _p(x["pay"]), f"{_p(x['alt'])} ile {_p(x['ust'])} arası"] for x in b["paylar"]] + [["Dolar", _p(b["dolar"]), "-"]])
    lines += [f"- {t}" for t in b["neden"]] + [""]
    if k:
        lines += ["## Tahmin karnesi", f"Sonuç belli olmadan yazılan {k['n']}/{k['gerek']} günlük kayıt. " + (
            f"Aralık tahminlerinin {_p(k['isabet'])} kadarı tuttu (hedef %{k['hedef']}). Sistem {_p(k['getiri'])}, aynı günlerde BTC {_p(k['btc'])}."
            if k["isabet"] is not None else "Sonucu belli olan tahmin henüz yok."), ""]
    return lines


def daily(folder: str, e: dict) -> str:
    g, now = e["nesil"], time.strftime("%Y-%m-%d")
    lines = [f"# {now} günlük rapor", "", *_today(e), "## Dersler", *(f"- {t}" for t in e["dersler"]), "", "## Son nesiller"]
    for d in g["gunluk"][-5:]:
        lines.append(f"- Nesil {d['no']}: {_i(d['denenen'])} aday denendi" + "".join(
            f", {t}: {'; '.join(d[k])}" for t, k in (("giren", "eklenen"), ("çıkan", "cikan")) if d[k]))
    path = os.path.join(folder, "gunluk", f"{now}.md")
    write_atomic(path, "\n".join(lines) + "\n")
    return path


def weekly(folder: str, e: dict, study: list[dict], words: dict) -> str:
    g, x, d = e["nesil"], e["sinav"], e["veri"]
    lines = [f"# {time.strftime('%G')} yılı {time.strftime('%V')}. hafta raporu", "", "## Dersler", *(f"- {t}" for t in e["dersler"]), "", *_today(e)]
    lines += [f"## Sınav: seviye {x['seviye']}/5", "Bir basamak ancak 17 alanın hepsi geçilirse geçilir. Sınav dönemleri uzman seçerken kullanılmaz; sistem o günlerde gün gün ilerler ve yalnızca öncesini bilir.", ""]
    lines += _table(["Alan", *(f"{b['no']}. {b['ad']}" for b in x["basamaklar"]), "Sonuç"], [
        [t["ad"], *(_ok(b["testler"][i]["gecti"]) for b in x["basamaklar"]), t["deger"]] for i, t in enumerate(x["basamaklar"][0]["testler"])])
    lines += [f"Saklı son sınav: {'açıldı, ' + _ok(e['kasa']['gecti']) if e['kasa']['acildi'] else 'kapalı'}. {e['kasa']['metin']}", ""]
    lines += ["## Alan alan karşılaştırma"] + _table(["Alan", "Sistem", "BTC", "Coin sepeti"], [
        [a["ad"], _p(a["sistem"]), _p(a["btc"]), _p(a["sepet"])] for a in e["alanlar"]])
    lines += ["## Hata defteri", "Sütunlar: o durumdaki günlerin ertesinde sistemin ortalama günlük getirisi.", ""] + _table(
        ["Piyasa durumu", "Gün", "İlk karşılaşmalar", "Sonrası", "Yetki", "Ders"],
        [[h["ad"], h["gun"], _p(h["ilk"], 2), _p(h["sonra"], 2), "-" if h["fren"] is None else f"%{h['fren'] * 100:.0f}", h["ders"]] for h in e["hatalar"]])
    lines += ["## Hangi veri ne işe yarıyor?", "Yılda yüzde kaç puan (riske göre düzeltilmiş). Ek katkı: bu veri türünden bir uzman daha eklenince. "
              "Olmasaydı: ekipteki kullanıcıları çıkarılsaydı sistem ne kaybederdi (eksi: onlarsız daha iyi olurdu).", ""] + _table(
        ["Veri", "Kullanan uzman", "Eğitimde ek katkı", "Sınavda ek katkı", "Olmasaydı", "Durum"],
        [[v["ad"], v["uzman"], _n(v["katki"]), _n(v["sinav"]), _n(v["olmasa"]), v["durum"]] for v in e["veri_karnesi"]])
    lines += ["## Ekip"] + _table(["Uzman", "Tür", "Bugünkü payı", "Eğitimde katkısı"], [[u["ad"], u["tur"], _p(u["pay"]), _n(u["katki"])] for u in g["kadro"]])
    if study:
        lines += ["## Haberden sonraki 7 gün (BTC, dolar)", "t: sıradan haftalardan farkın gürültüye oranı, 2'nin altı kanıt değildir.", "",
                  *_table(["Durum", "Olay", "Ortalama %", "Artan %", "t"], [
                      [r["durum"], r["gun"], _n(r["ort_7gun"]), _n(r["artan"]), _n(r["t"])] for r in study])]
    if (words or {}).get("liste"):
        lines += [f"## Başlıklardaki kelimeler ({words['baslik']} başlık, {words['kelime']} kelime)",
                  f"Bu kadar kelime arasından şansla öne çıkmamak için t en az {_n(words['sinir'])} olmalı; {words['kesin']} kelime bunu geçti.", "",
                  *_table(["Kelime", "Olay", "Ortalama %", "t"], [
                      [r["durum"], r["gun"], _n(r["ort_7gun"]), _n(r["t"])] for r in words["liste"]])]
    lines += ["## Dış kaynaklar", *_table(["Kaynak", "Gün", "İlk", "Son"], [
        [k["baslik"], k["gun"], k["ilk"], k["son"]] for k in e["kaynaklar"]])]
    lines += ["## Veri", f"{d['coin']} coin, {_i(d['mum'])} saatlik mum, {d['ilk']} - {d['son']}, tamlık %{_n(d['tamlik'], 2)}.",
              f"Eksik saat {d['eksik_saat']}, ani sıçrama {d['ani_sicrama']}, bozuk mum {d['bozuk']}.", "",
              f"Küresel bölüm: {d['kuresel']['coin']} coin, {_i(d['kuresel']['mum'])} saatlik mum, {d['kuresel']['ilk']} - {d['kuresel']['son']}.", "",
              "Geçmiş veride sahte para ile yapılan denemelerdir, gelecekteki kazancı garanti etmez."]
    path = os.path.join(folder, "haftalik", f"{time.strftime('%G-H%V')}.md")
    write_atomic(path, "\n".join(lines) + "\n")
    return path


GUIDE = """# Bu klasörde ne var?

Raporlar yalnızca bu bilgisayarda durur. Claude'a "raporları incele" dediğinde buradan okur.
Önceki sürümlerin istatistikleri burada değildir; özetleri `ozel_rapor/OGRENME_OZET_RAPORU.md` dosyasındadır.

| Dosya | İçerik |
|---|---|
| gunluk/ | Her günün kararı, nedeni ve dersleri |
| haftalik/ | Ayrıntılı rapor: sınav, hata defteri, veri karnesi, ekip |
| gelisim.json | Çıraklar, katılan ve ayrılan uzmanlar, nesil günlüğü |
| karne.json | Sonuç belli olmadan yazılan günlük tahminler ve sonuçları (sonradan değiştirilmez) |
| gunluk_getiri.csv | Geçmiş veride sistemin, BTC'nin ve coin sepetinin gün gün getirisi, dolarda bekleyen pay, hata freni |
| son_sinav.json, sinavlar/ | Sınavların 5 basamağı ve 17 alanı |
| aile.json | Bugüne kadar sınanan farklı ekipler (şans testi bunlara göre sertleşir) |
| son_durum.json | Ekranda görünen her şey |
| ../../veri_seti_1.4/ | Fiyatlar, haberler ve dış kaynaklar |

## Sistem nasıl karar verir?
- **Uzman ekibi**: her uzmanın tek bir fikri vardır (ör. "dolar zayıflarken sepet"). Sistem bugüne en çok benzeyen geçmiş günleri
  bulur ve o günlerin ertesinde kanıtlı kazanmış uzmanlara pay verir. Hiçbiri kanıtlı değilse dolarda bekler.
- **Hata freni**: benzer günlerde sistemin kendi kararları kaybettirdiyse payı küçültür.
- **Çırak**: araştırmada bulunan yeni uzman. Eğitimin iki ayrı döneminde de ekibe katkı vermiş olması gerekir. Parası yoktur;
  doğduğu günden sonraki en az 90 yeni günde de fayda ederse ekibe girer.
- **Sınav** hiçbir uzmanın seçiminde kullanılmaz; yalnızca sistemin ne kadar iyi olduğunu ölçer.

## Sütunlar
- Getiriler dolar bazındadır; komisyon %0,1 ve fiyat kayması %0,15 her alış ve satışta düşülür.
- **katkı**: uzman ekibe girince riske göre düzeltilmiş yıllık getirinin kaç puan değiştiği.
- **puan**: ekip ve çırakların eğitim günlerindeki yıllık getirisi. Yükselmesi tek başına başarı değildir, asıl ölçü sınav ve karnedir.
"""


def write_all(folder: str, e: dict, study: list[dict], words: dict) -> None:
    daily(folder, e)
    weekly(folder, e, study, words)
    write_json(os.path.join(folder, "son_durum.json"), e)
    write_atomic(os.path.join(folder, "OKUBENI.md"), GUIDE)
