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


def crash(folder: str, e: dict) -> str:
    """Büyük çöküşlerde sistem ne kadar ayakta kaldı?"""
    rows = e["cokusler"]["liste"]
    days = lambda c, k: ("devamı saklı" if c["sakli"] else "henüz dönmedi") if (v := c[k]) is None else "hiç eksiye düşmedi" if v == 0 else f"{v} günde"  # noqa: E731
    date = lambda d: _d(d * 86_400_000)  # noqa: E731
    lines = ["# Büyük çöküşlerde ayakta kalma raporu", "", "BTC'nin tepeden dibe en az %25 düştüğü dönemler. Sayılar dolar bazında, masraf dahil, sahte paradır.",
             "**Sınav** yazan dönemler uzman seçiminde hiç kullanılmadı, bu yüzden daha güçlü kanıttır. **Eğitim** dönemlerine sistem daha önce bakmıştı.", ""]
    lines += _table(["Dönem", "Tür", "BTC", "Coin sepeti", "Öğrenen botlar (gölge)", "Sistem", "Sistemin en büyük düşüşü", "Ortalama dolarda", "Sistem parasına döndü", "BTC döndü"], [
        [f"{date(c['bas'])} - {date(c['dip'])}", "Sınav" if c["sinav"] else "Eğitim", _p(c["btc"]), _p(c["sepet"]), _p(c["ogrenen"]), _p(c["sistem"]), _p(c["dusus"]),
         _p(c["dolar"], 0), days(c, "donus"), days(c, "donus_btc")] for c in rows])
    for name, some in (("Sınav", [c for c in rows if c["sinav"]]), ("Eğitim", [c for c in rows if not c["sinav"]])):
        if some:
            worst = min(some, key=lambda c: c["sistem"])
            lines.append(f"- {name}: {len(some)} çöküşün {sum(c['sistem'] > c['btc'] for c in some)} tanesinde BTC'den az kaybetti. "
                         f"En kötüsü {date(worst['bas'])} tepesinden sonra: sistem {_p(worst['sistem'])}, BTC {_p(worst['btc'])}.")
    lines += ["", "## Bu gece çökse?", f"Bütün coinler bir gecede %30 düşse bugünkü dağılımla kayıp yaklaşık {_p(e['cokusler']['gece'])} olurdu.", "",
              "Geri dönüş süresi çöküşün başından sayılır. \"Devamı saklı\": 05.2018 ile 06.2019 arası son sınav için kapalıdır, o günlere hiç bakılmaz. Geçmişte ayakta kalmak gelecek çöküş için söz vermez."]
    path = os.path.join(folder, "COKUS_RAPORU.md")
    write_atomic(path, "\n".join(lines) + "\n")
    return path


def _shadow(e: dict) -> list[str]:
    g = e["golge"]
    if not g:
        return []
    lines = ["## Canlı kıyas (gölge yarışı)", f"Paylar sonuç belli olmadan yazıldı. Sonucu belli olan yeni gün: {g['gun']}. Söz hakkına {g['kalan']} gün sonra bakılacak.", ""]
    lines += _table(["Yarışmacı", "Kararda sözü var mı", "Getiri", "En büyük düşüş", "BTC artarken günlük", "BTC düşerken günlük", "Ana karardan fark", "Kanıt gücü"], [
        [x["ad"], "-" if x["kod"] == "btc" else "evet" if x["soz"] else "hayır", _p(x["getiri"]), _p(x["dusus"]), _p(x["artan"], 2), _p(x["azalan"], 2),
         _n(x["fark"]), _n(x["guc"], 2)] for x in g["satirlar"]])
    return lines + [f"Söz almak için fark artı, kanıt gücü {_n(g['sinir'], 2)} üstünde olmalı. Bu sınır sonuç görülmeden kondu ve sıkıdır: küçük bir üstünlüğün kanıtlanması yıllar sürebilir.", ""]


def _learners(e: dict) -> list[str]:
    o = e["ogrenen"]
    lines = ["## Öğrenen botlar", f"{o['okul']} okulda {o['bot']} bot. Zayıf botların yerine {o['evrim']} kez yenisi doğdu. "
             f"Bu sürüm kurulduktan sonra {o['yeni_gun']} yeni gün yaşandı.", ""]
    lines += _table(["Yıl", "Sınav günü", "Sistem", "Öğrenen botlar", "Trend topluluğu", "Üçünün ortalaması", "BTC", "Coin sepeti", "Sistemin en büyük düşüşü"], [
        [y["yil"], f"%{y['sinav']}", _p(y["sistem"]), _p(y["ogrenen"]), _p(y["trend"]), _p(y["uclu"]), _p(y["btc"]), _p(y["sepet"]), _p(y["dusus"])] for y in o["yillar"]])
    lines += ["2018-05 ile 2019-06 arası son sınav için saklıdır; 2018 ve 2019 satırları o günleri içermez.", ""]
    lines += ["## Ders defteri", "Dersler yalnızca öğrenen botların payını etkiler. Fayda: ders öğrenildikten SONRAKİ günlerde toplam kaç puan kazandırdı (riske göre düzeltilmiş).", ""] + _table(
        ["Ders", "Öğrenildi", "Sonraki gün", "Fayda", "Gücü", "Durum"],
        [[x["ders"], _d(x["ogrenildi"] * 86_400_000), x["gun"], _n(x["fayda"]), f"%{x['guc']}", x["durum"]] for x in o["defter"]])
    return lines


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
    lines = [f"# {now} günlük rapor", "", *_today(e), *_shadow(e), "## Dersler", *(f"- {t}" for t in e["dersler"]), "", "## Son nesiller"]
    for d in g["gunluk"][-5:]:
        lines.append(f"- Nesil {d['no']}: {_i(d['denenen'])} aday denendi" + "".join(
            f", {t}: {'; '.join(d[k])}" for t, k in (("giren", "eklenen"), ("çıkan", "cikan")) if d[k]))
    path = os.path.join(folder, "gunluk", f"{now}.md")
    write_atomic(path, "\n".join(lines) + "\n")
    return path


def weekly(folder: str, e: dict, study: list[dict], words: dict) -> str:
    g, x, d = e["nesil"], e["sinav"], e["veri"]
    lines = [f"# {time.strftime('%G')} yılı {time.strftime('%V')}. hafta raporu", "", "## Dersler", *(f"- {t}" for t in e["dersler"]), "", *_today(e), *_shadow(e)]
    lines += [f"## Sınav: seviye {x['seviye']}/5", "Bir basamak ancak 19 alanın hepsi geçilirse geçilir. Sınav dönemleri uzman seçerken kullanılmaz; sistem o günlerde gün gün ilerler ve yalnızca öncesini bilir.", ""]
    lines += _table(["Alan", *(f"{b['no']}. {b['ad']}" for b in x["basamaklar"]), "Sonuç"], [
        [t["ad"], *(_ok(b["testler"][i]["gecti"]) for b in x["basamaklar"]), t["deger"]] for i, t in enumerate(x["basamaklar"][0]["testler"])])
    lines += [f"Saklı son sınav: {'açıldı, ' + _ok(e['kasa']['gecti']) if e['kasa']['acildi'] else 'kapalı'}. {e['kasa']['metin']}", ""]
    lines += ["## Alan alan karşılaştırma"] + _table(["Alan", "Sistem", "BTC", "Coin sepeti"], [
        [a["ad"], _p(a["sistem"]), _p(a["btc"]), _p(a["sepet"])] for a in e["alanlar"]])
    lines += _learners(e)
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
Önceki sürümlerin istatistikleri burada değildir; özetleri `ozel_rapor` klasöründedir.

| Dosya | İçerik |
|---|---|
| gunluk/ | Her günün kararı, nedeni ve dersleri |
| COKUS_RAPORU.md | Büyük çöküşlerde sistem ne kadar ayakta kaldı |
| golge.json | Canlı kıyas: yarışmacıların sonuç belli olmadan yazılan payları ve sonuçları |
| haftalik/ | Ayrıntılı rapor: sınav, öğrenen botlar, ders defteri, hata defteri, veri karnesi, ekip |
| gelisim.json | Çıraklar, okullar, katılan ve ayrılan uzmanlar, nesil günlüğü |
| karne.json | Sonuç belli olmadan yazılan günlük tahminler ve sonuçları (sonradan değiştirilmez) |
| gunluk_getiri.csv | Geçmiş veride sistemin, BTC'nin ve coin sepetinin gün gün getirisi, dolarda bekleyen pay, hata freni |
| son_sinav.json, sinavlar/ | Sınavların 5 basamağı ve 19 alanı |
| aile.json | Bugüne kadar sınanan farklı ekipler (şans testi bunlara göre sertleşir) |
| son_durum.json | Ekranda görünen her şey |
| ../../veri_seti_1.4/ | Fiyatlar, haberler ve dış kaynaklar |

## Sistem nasıl karar verir?
- **Uzman ekibi**: her uzmanın tek bir fikri vardır (ör. "dolar zayıflarken sepet"). Sistem bugüne en çok benzeyen geçmiş günleri
  bulur ve o günlerin ertesinde kanıtlı kazanmış uzmanlara pay verir. Hiçbiri kanıtlı değilse dolarda bekler.
- **Hata freni**: benzer günlerde sistemin kendi kararları kaybettirdiyse payı küçültür.
- **Öğrenen botlar**: her okulda 24 bot geçmişi gün gün yaşar. Nasıl öğrendiklerini (ne kadar geriye bakacaklarını, ne kadar cesur
  olacaklarını) genleri belirler. Zayıf botun yerine 30 günde bir iyilerin çocuğu geçer. Kararlara karışmazlar, gölgede yarışırlar.
- **Gölge yarışı**: öğrenen botlar, trend topluluğu ve üçünün ortalaması her gün payını yazar. Ana kararı yeni günlerde açık farkla geçen söz alır,
  zarar veren sözünü kaybeder. Trend topluluğu dokuz ayrı pencerede (5 ile 360 gün) zirveye çıkan coini alır, yükselen orta çizginin altına inince satar.
- **İşlem bandı**: hedef pay yüzde 2 puandan az oynadıysa alım satım yapılmaz, masraf azalır.
- **Ders defteri**: sistem kendi hatalarından "şu halde payı kıs" gibi dersler çıkarır. Ders ancak öğrenildikten sonraki günlerde de
  işe yararsa uygulanır, yaramazsa bırakılır. Yalnızca öğrenen botların payını etkiler.
- **Çırak**: araştırmada bulunan yeni uzman. Eğitimin iki ayrı döneminde de ekibe katkı vermiş,
  ayarı biraz oynayınca bozulmamış ve kararları yanlış günlere kaydırılmış kopyalarını geçmiş olması gerekir. Parası yoktur;
  doğduğu günden sonraki en az 90 yeni günde de fayda ederse ekibe girer.
- **Sınav** hiçbir uzmanın seçiminde kullanılmaz; yalnızca sistemin ne kadar iyi olduğunu ölçer.

## Sütunlar
- Getiriler dolar bazındadır; komisyon %0,1 ve fiyat kayması %0,15 her alış ve satışta düşülür.
- **katkı**: uzman ekibe girince riske göre düzeltilmiş yıllık getirinin kaç puan değiştiği.
- **puan**: uzman ekibinin eğitim günlerindeki yıllık getirisi. Yükselmesi tek başına başarı değildir, asıl ölçü sınav ve karnedir.
"""


def write_all(folder: str, e: dict, study: list[dict], words: dict) -> None:
    daily(folder, e)
    weekly(folder, e, study, words)
    crash(folder, e)
    write_json(os.path.join(folder, "son_durum.json"), e)
    write_atomic(os.path.join(folder, "OKUBENI.md"), GUIDE)
