"""Raporlar: okunur günlük/haftalık özet (.md) ve ayrıntılı analiz için ham tablolar (.csv).

Bütün dosyalar yalnızca kullanıcının klasörüne yazılır, hiçbir yere gönderilmez.
"""

from __future__ import annotations

import csv
import io
import os
import time

from .turnuva import RESULT_COLS, TESTS, Tournament
from .veri import write_atomic

LABELS = {
    "strategy_name": "Strateji", "interval": "Mum süresi", "coin_k": "Coin sayısı", "coin_secim": "Coin seçimi",
    "exposure": "Piyasaya giren pay", "max_pos": "En çok açık işlem", "cash_usdt": "Boş parayı USDT'de tut",
    "stop_atr": "Zarar durdur (ATR)", "take_profit_atr": "Kâr al (ATR)", "trailing_atr": "İz süren stop (ATR)",
    "vol_target": "Oynaklık ayarı", "market_filter": "Piyasa filtresi", "max_dd_pct": "Düşüşte mola",
    "cooldown_candles": "Satış sonrası bekleme", "regime_lengths": "Trend uzunlukları", "regime_buy_votes": "Alış oyu",
    "regime_sell_votes": "Satış oyu", "ema_fast": "Hızlı ortalama", "ema_slow": "Yavaş ortalama",
    "ema_trend": "Ana trend", "rsi_max_entry": "RSI üst sınırı", "bb_period": "Bollinger süresi",
    "bb_k": "Bollinger genişliği", "rsi_low": "RSI dip sınırı", "donchian": "Kırılım süresi"}
VALUES = {
    "strategy_name": {"regime": "Rejim takibi", "trend": "Trend takibi", "meanrev": "Dipten dönüş",
                      "breakout": "Kırılım", "random": "Zar atan"},
    "interval": {"1d": "günlük", "4h": "4 saatlik"},
    "coin_secim": {"hacim": "en hacimliler", "koklu": "en az 1 yıllık coinler", "btc_eth": "sadece BTC ve ETH"},
    "market_filter": {"yok": "filtre yok", "btc50": "BTC 50 gün üstünde", "btc200": "BTC 200 gün üstünde",
                      "genislik": "coinlerin çoğu yükselişte", "haber": "haber tonu kötü değilken",
                      "korku": "aşırı korku/coşku yokken", "fonlama": "vadelide aşırı alım yokken"},
    "cash_usdt": {"True": "evet", "False": "hayır"}, "trailing_atr": {"0.0": "kapalı"},
    "vol_target": {"0.0": "kapalı"}, "max_dd_pct": {"0.0": "kapalı", "0.1": "%10", "0.2": "%20"},
    "take_profit_atr": {"1000.0": "hedef yok"}, "exposure": {"0.5": "%50", "0.75": "%75", "1.0": "%100"},
    "cooldown_candles": {"0": "yok"}}


def label(name: str) -> str:
    strat, _, key = name.rpartition(".")
    return LABELS.get(key, key) + (f" ({VALUES['strategy_name'][strat]})" if strat else "")


def value(name: str, v) -> str:
    text = str(v)
    known = VALUES.get(name.rpartition(".")[2], {})
    try:
        plain = f"{float(text):g}".replace(".", ",")
    except ValueError:
        plain = text
    return known.get(text, plain)


def notes(lessons: list[dict], groups: dict, exam: dict | None, news: list[dict], trials: int) -> list[str]:
    """Sade cümleler. Yalnızca yeterli örneği olan sonuçlar yazılır."""
    if trials < 200:
        return [f"Şu ana kadar {trials} bot denendi. İlk dersler 200 denemeden sonra yazılır."]
    out = []
    for x in lessons[:5]:
        best, worst = x["degerler"][0], x["degerler"][-1]
        out.append(f"{label(x['ayar'])}: en iyisi \"{value(x['ayar'], best['deger'])}\", en zayıfı "
                   f"\"{value(x['ayar'], worst['deger'])}\" (ortanca puan farkı {_n(x['etki'])}, "
                   f"{best['n']} ve {worst['n']} deneme).")
    pz = {r["ad"]: r for r in groups.get("piyasa", [])}
    if len(pz) == 2:
        up, down = pz["Yükselen piyasa"], pz["Düşen piyasa"]
        out.append(f"Yükselen piyasada açılan işlem ortalama %{_n(up['ortalama'])}, düşen piyasada "
                   f"%{_n(down['ortalama'])} getirdi ({up['islem']} ve {down['islem']} işlem).")
    by = {r["durum"]: r for r in news}
    if "çok olumsuz haber" in by and "normal" in by:
        bad, normal = by["çok olumsuz haber"], by["normal"]
        out.append(f"Çok olumsuz haber günlerinden sonraki 7 günde BTC dolar bazında ortalama %{_n(bad['ort_7gun'])}, "
                   f"normal günlerden sonra %{_n(normal['ort_7gun'])} değişti ({bad['gun']} gün incelendi).")
    if exam:
        k = exam["gecen"]
        out.append(f"Son sınava giren {len(exam['adaylar'])} ayardan {k} tanesi {len(TESTS)} testin hepsini geçti."
                   + ("" if k else " Yani henüz güvenilecek bir ayar yok."))
        if exam.get("pbo") is not None:
            p = exam["pbo"] * 100
            out.append(f"Elemede en iyi görünen ayarın aslında ortalamanın altında kalma olasılığı %{p:.0f}. "
                       + ("Seçim şansa çok yakın." if p >= 40 else "Seçim şanstan daha iyi." if p < 20 else
                          "Seçimde şansın payı var."))
    return out


def _n(v: float, d: int = 1) -> str:
    return f"{v:.{d}f}".replace(".", ",")


def _d(ms: int) -> str:
    return time.strftime("%d.%m.%Y", time.gmtime(ms / 1000))


def _table(head: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + [
        "| " + " | ".join(str(c) for c in r) + " |" for r in rows] + [""]


def champion_table(rows: list[dict]) -> list[str]:
    return _table(["Ayar", "Geçtiği test", "Son sınav (kasa)", "Kıyasa fark (puan)", "Dönem başına $ %", "Düşüş %", "Tur"], [
        [r["ad"], f"{r['not']}/{len(TESTS)}", "geçti" if r["kasa"] and r["kasa"]["gecti"] else "kaldı" if r["kasa"] else "girmedi",
         _n(r["fark"]), _n(r["zaman"]["getiri_usd"]), _n(r["zaman"]["dusus"]), r["tur"]] for r in rows])


def progress_table(rows: list[dict]) -> list[str]:
    return _table(["Tur", "Denenen", "Eğitimde en iyi puan", "Sınavda kıyasa fark", "En çok geçilen test", "Hepsini geçen"], [
        [x["no"], x["turda"], _n(x["en_iyi"] or 0), _n(x["fark"] or 0), f"{x['en_not']}/{len(TESTS)}", x["gecen"]] for x in rows])


def daily(folder: str, screen: dict) -> str:
    """Kısa günlük özet."""
    day = time.strftime("%Y-%m-%d")
    s = screen["sezon"]
    lines = [f"# Öğrenme günlüğü {day}", "", f"Toplam {s['deneme']} ayar denendi, {screen['sinav_sayisi']} sınav yapıldı.", "",
             "## Şampiyonlar", *champion_table(screen["sampiyonlar"]),
             "## Bugün ne öğrendik", *[f"- {n}" for n in screen["dersler"]["notlar"]], "",
             "## Turdan tura", *progress_table(screen["turlar"]),
             "Geçmiş veride sahte para ile yapılan denemelerdir, gelecekteki kazancı garanti etmez."]
    path = os.path.join(folder, "gunluk", f"{day}.md")
    write_atomic(path, "\n".join(lines) + "\n")
    return path


def weekly(folder: str, screen: dict, exam: dict | None) -> str:
    """Ayrıntılı haftalık rapor."""
    d, les, s = screen["veri"], screen["dersler"], screen["sezon"]
    lines = [f"# Haftalık öğrenme raporu {time.strftime('%Y-%m-%d')}", "", "## Özet",
             *[f"- {n}" for n in les["notlar"]], "", "## Şampiyonlar", *champion_table(screen["sampiyonlar"]),
             "## Turdan tura", *progress_table(screen["turlar"]),
             f"Kasa (hiç dokunulmayan son sınav) {screen['kasa']['acilis']} kez açıldı, {screen['kasa']['gecen']} ayar geçti.", ""]
    if exam:
        lines += [f"## Sınav {exam['no']}", f"{exam['deneme']} ayar arasından seçildi. Geçen: {exam['gecen']}.", "",
                  "Sınav dönemleri kurayla seçildi: " + ", ".join(
                      f"{_d(a)} - {_d(b)} ({'küresel' if m == 'kuresel' else 'TRY'})" for m, a, b in exam["pencereler"]) + ".", "",
                  *_table(["Ayar", *TESTS.values(), "Dönem başına $ %", "Düşüş %"], [
                      [r["ad"], *("✓" if r["gecti"][t] else "✗" for t in TESTS), _n(r["zaman"]["getiri_usd"]),
                       _n(r["zaman"]["dusus"])] for r in exam["adaylar"][:20]]),
                  "Kıyas:", "", *_table(["Kıyas", "Puan", "Dönem başına $ %", "Düşüş %"], [
                      [k, _n(v["skor"]), _n(v["getiri_usd"]), _n(v["dusus"])] for k, v in exam["kiyas"].items()])]
    lines += ["## Ayarların etkisi", *_table(["Ayar", "Değer", "Deneme", "Ortanca puan"], [
        [label(x["ayar"]), value(x["ayar"], r["deger"]), r["n"], _n(r["ortanca"])]
        for x in les["ayarlar"] for r in x["degerler"]])]
    for key, title in (("piyasa", "Piyasa türü"), ("yil", "Yıl"), ("coin", "Coin"), ("cikis", "Çıkış nedeni")):
        rows = les["gruplar"].get(key)
        if rows:
            lines += [f"## {title} bazında tekrarsız işlemler", *_table([title, "İşlem", "Başarı %", "Ortalama %"], [
                [r["ad"], r["islem"], _n(r["basari"]), _n(r["ortalama"])] for r in rows])]
    if les["haber"]:
        lines += ["## Haberden sonraki 7 gün (BTC, dolar)", *_table(["Durum", "Gün", "Ortalama %", "Artan %"], [
            [r["durum"], r["gun"], _n(r["ort_7gun"]), _n(r["artan"])] for r in les["haber"]])]
    lines += ["## Veri", f"{d['coin']} coin, {d['mum']} saatlik mum, {d['ilk']} - {d['son']}, tamlık %{_n(d['tamlik'], 2)}.",
              f"Eksik saat {d['eksik_saat']}, ani sıçrama {d['ani_sicrama']}, bozuk mum {d['bozuk']}.", "",
              f"Küresel bölüm: {d['kuresel']['coin']} coin, {d['kuresel']['mum']} saatlik mum, {d['kuresel']['ilk']} - {d['kuresel']['son']}.", "",
              f"Tur {s['no']}, toplam {s['deneme']} deneme.", "",
              "Geçmiş veride sahte para ile yapılan denemelerdir, gelecekteki kazancı garanti etmez."]
    path = os.path.join(folder, "haftalik", f"{time.strftime('%G-H%V')}.md")
    write_atomic(path, "\n".join(lines) + "\n")
    return path


def export_exam(folder: str, exam: dict) -> None:
    buf = io.StringIO()
    w = csv.writer(buf)
    kinds = ("eleme", "zaman", "coin", "masraf", "kriz")
    keys = sorted({k for r in exam["adaylar"] for k in r["p"]})
    w.writerow(["sinav", "id", "gecilen_test", "sans_olasiligi", "komsu_ortanca", "kiyasa_fark", "basabas_masraf", "kasa", *(f"gecti_{t}" for t in TESTS),
                *(f"{k}_{c}" for k in kinds for c in RESULT_COLS), *keys])
    for r in exam["adaylar"]:
        w.writerow([exam["no"], r["id"], r["not"], r["sans_p"], r["komsu"], r["fark"], r["basabas"],
                    "" if not r["kasa"] else int(r["kasa"]["gecti"]), *(int(r["gecti"][t]) for t in TESTS),
                    *(r[k][c] for k in kinds for c in RESULT_COLS), *(r["p"].get(k, "") for k in keys)])
    write_atomic(os.path.join(folder, "sinavlar", f"sinav-{exam['no']:04d}.csv"), "\ufeff" + buf.getvalue())
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["coin", "acilis", "kapanis", "kz_yuzde", "cikis"])
    f = "%Y-%m-%d %H:%M"
    for x in sorted(exam["islemler"], key=lambda x: x[1]):
        w.writerow([x[0], time.strftime(f, time.gmtime(x[1] / 1000)), time.strftime(f, time.gmtime(x[2] / 1000)), x[3], x[4]])
    write_atomic(os.path.join(folder, "son-sinav-islemler.csv"), "\ufeff" + buf.getvalue())


GUIDE = """# Bu klasörde ne var?

Raporlar yalnızca bu bilgisayarda durur. Claude'a "raporları incele" dediğinde buradan okur.

| Dosya | İçerik |
|---|---|
| gunluk/ | Her günün kısa özeti |
| haftalik/ | Ayrıntılı haftalık rapor |
| denemeler.csv | Önceki ve bu turda, elenenler dahil bütün denenen ayarlar ve sonuçları |
| arsiv/tur-NNNN.jsonl.gz | Önceki turların bütün denemeleri |
| sinavlar/sinav-NNNN.csv, .json | O turun sınavına giren ayarların bütün testleri |
| son-sinav-islemler.csv | Son sınava giren ayarların tekrarsız işlemleri (UTC) |
| sampiyonlar.json | Bütün turların sınavda en başarılı ayarları ve değer eğrileri |
| kasa.json | Hiç dokunulmayan son sınavın her açılışı |
| lig_*.csv | 1.4.0'daki canlı ligin kayıtları (canlı deneme 1.7'de sürecek) |
| ../../veri_seti_1.4/kuresel/ | 2017-2021 küresel piyasa (dolar fiyatlı, yalnızca sınavlarda kullanılır) |
| ../../veri_seti_1.4/kalite.csv | Coin bazında veri kalitesi |
| ../../veri_seti_1.4/haber/ | Geçmiş haber tonu, korku endeksi, fonlama oranı ve haber arşivi |

## Sütunlar
- **skor**: altı aylık dönemlerin (dolar getirisi - düşüşün dörtte biri) ortalaması, eksi dalgalanmanın dörtte biri, eksi düşen
  piyasadaki yıllık zararın dörtte biri. İşlemi çok az olan bottan 20 puan düşülür. USDT'de beklemek yaklaşık 0 puandır.
- **getiri_usd / yillik_usd**: dolar bazında toplam ve yıllık getiri (%). **getiri_tl**: TL bazında (%).
- **dusus**: en büyük tepe-dip kaybı (%). **dusen_piyasa**: BTC 200 günlük ortalamasının altındayken yıllık getiri (%).
- **sans_olasiligi**: hiçbir ayar gerçekten iyi olmasa bile, bunca denemenin en iyisinin bu kadar parlama olasılığı
  (White Reality Check, sınır 0,05'in altı).
- **kiyasa_fark**: her sınav döneminde BTC al-bekle ile 10 coinlik sepetin iyisine göre puan farkı, dönemlerin ortancası.
- **basabas_masraf**: kârın sıfırlanması için komisyon ve kaymanın kaç katına çıkması gerektiği (yaklaşık).
- **kasa**: Mayıs 2018 - Haziran 2019 küresel piyasadaki son sınav; yalnızca bütün testleri geçen ayar bir kez girer.
- Komisyon %0,1, fiyat kayması %0,15 her alış ve satışta düşülür.
"""


def export_all(folder: str, t: Tournament) -> None:
    t.export()
    write_atomic(os.path.join(folder, "OKUBENI.md"), GUIDE)
