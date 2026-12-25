<p align="center"><img src="assets/logo.png" width="120" alt="MoneyPrint logosu"></p>

# MoneyPrint 🖨️💸

Kripto piyasasını izleyen, **öngören ve kendi hatasından öğrenen** bir uzman ekibini sahte parayla çalıştıran Windows uygulaması. 1.4 yalnızca öğrenme modudur: hesap, API anahtarı ya da para istemez, gerçek işlem yapmaz.

## Kurulum (Windows)

1. [Releases](https://github.com/dondurmaci63/MoneyPrint/releases/latest) sayfasından `MoneyPrint-Setup.exe`'yi indir ve çift tıkla. Yönetici izni gerekmez.
2. Uygulama açılınca veri setini kendisi indirir ve öğrenmeye başlar. Hız sağ üstten seçilir: otomatik (bilgisayar boştayken hızlanır, sen kullanırken yavaşlar), hafif, normal, tam güç.
3. Pencereyi kapatınca sağ altta küçük bir pencere kalır ve öğrenme sürer. Tamamen çıkmak için **Tamamen kapat**.
4. Yeni sürüm çıkınca sol altta **Tek tıkla güncelle** görünür: indirir, doğrular (SHA-256), kurar ve yeniden açar.

## Nasıl öğreniyor?

1. **Uzman ekibi:** 28 uzman (güç, eğilim, dipten dönüş, haber, korku, dolar, faiz, dünya borsaları, öğrenen modeller; yükseliş, düşüş ve yatay piyasa uzmanları) aynı günü yorumlar.
2. **Hafıza:** sistem her gün "bugüne en çok benzeyen geçmiş günlerde kim haklı çıktı?" diye bakar ve sözü ona verir. Kanıt yoksa almaz, dolarda bekler.
3. **Hata freni ve hata defteri:** kendi kararları benzer günlerde para kaybettirdiyse payını küçültür. Hedef pay %2'den az oynadıysa işlem yapmaz, böylece masraf azalır. Hangi piyasa durumunda ilk seferinde ve sonrasında ne yaptığı ekranda yazar.
4. **Öğrenen botlar gölgede:** 24'er botluk okullar geçmişi gün gün yaşar, zayıf bot elenir, iyi botun değiştirilmiş kopyası yerine geçer. Sistem kendi kararlarından ders de yazar. Ama hiçbiri kararlara doğrudan karışmaz: öğrenen botlar, trend topluluğu (5 günden 360 güne 9 pencere) ve üçünün ortalaması her gün paylarını önceden yazar, sonuç **Canlı kıyas** tablosunda görünür. 90 yeni günde bir bakılır, ana kararı güçlü kanıtla geçen söz alır, sonra zarar verirse sözü geri alınır.
5. **Öngörü:** her coin için 7 günlük fiyat aralığı yazar. Sonuç belli olmadan kaydedilir, sonra değiştirilemez, tahmin karnesinde kaçının tuttuğu görünür.
6. **Çıraklar:** günde en çok 10.000 yeni uzman adayı denenir, çünkü çok denemek yalnızca şansla iyi görünen adayı çoğaltır. Aday, kaydırılmış günlerdeki kopyalarını ve komşu ayarları da geçmek zorundadır. Geçen yalnızca çırak olur, en az 90 yeni gün izlenir, işe yaradığını gösterirse ekibe katılır.
7. **Gittikçe zorlaşan sınav:** 5 basamak, her basamakta 19 alan (yükseliş, düşüş, yatay, çöküş, BTC'nin en büyük düşüşleri, görmediği coinler, yüksek masraf, geç kalma, eksik veri, şans testi, öngörü isabeti ve diğerleri). Bir basamak ancak bütün alanlar geçilirse geçilir. Sınav dönemleri (2019-07 / 2021-06 ve 2025-05'ten bugüne) uzman seçerken kullanılmaz; sistem o günlerde gün gün ilerler ve yalnızca öncesini bilir. BTC'nin en az %25 düştüğü her dönemde sistemin ne kadar ayakta kaldığı `COKUS_RAPORU.md` dosyasında yazar.
8. **Son sınav:** 2018-05 ile 2019-06 arası hiçbir yerde kullanılmaz, yalnızca 5 basamak da geçilince bir kez açılır.

Yeni gün kapanınca son saatler iner ve bütün sistem yenilenip yeniden sınanır. Günlük aday hakkı bitince yeni günü bekler; bilgisayarı ne kadar kullanacağını Hafif, Otomatik ya da Tam güçle seçersin. Canlı fiyatlarla lig 1.7'ye bırakıldı.

Uygulama ne zaman kapanırsa kapansın kaldığı yerden sürer: inen aylar, çıraklar, tahminler ve sınav sonuçları diske yazılır.

Ayarlar ekranı öğrenmeyi etkilemez. Başarı dolar bazında ölçülür, TL'nin değer kaybı kazanç gibi görünmez.

## Veri

- 117 TRY paritesi, 2020-10'dan bugüne saatlik mumlar. Sonradan listeden kalkanlar da vardır, coin listesi her çeyrekte yalnızca o gün bilinen hacimle kurulur.
- 42 küresel USDT paritesi, 2017-08'den 2021-06'ya saatlik mumlar. Bir kez iner, yalnızca sınavlarda kullanılır.
- İlk açılışta paket bir kez iner, sonra yalnızca son kayıttan sonraki saatler dosyanın sonuna eklenir.
- Haberler: 2017'den bugüne günlük haber tonu (uygulamayla birlikte gelir), altı konunun haber yoğunluğu (hack, yasak, kurumsal ilgi, faiz, çöküş, rekor), hafta hafta geriye doğru inen geçmiş haber başlıkları, korku ve açgözlülük endeksi, BTC fonlama oranı, güncel haber arşivi. Uygulama hangi olay ve kelimelerden sonra BTC'nin ne yaptığını, kanıt gücüyle birlikte gösterir. Bir günün haberi en erken ertesi gün kullanılır.
- Dış kaynaklar: S&P 500, dolar endeksi, VIX, ABD faizi, altın, BTC'de alıcı payı ve işlem sayısı, ETH fonlaması, BTC vadeli açık pozisyonu.
- Kaynaklar: [Binance arşivi](https://data.binance.vision), Binance TR, [GDELT Project](https://www.gdeltproject.org), [Alternative.me](https://alternative.me/crypto/fear-and-greed-index/), [Yahoo Finance](https://finance.yahoo.com), haber siteleri. Fiyat verisi her kullanıcının bilgisayarına kaynağından iner, bu depoda paylaşılmaz. `moneyprint/lab/haber_gecmisi.csv` içindeki günlük haber tonu The GDELT Project verisidir (https://www.gdeltproject.org).

Her şey seçtiğin klasördedir (varsayılan Masaüstü\binance): `veri_seti_1.4/` ve `reports/ogrenme_1.4.6/`. Rapor klasöründeki `OKUBENI.md` dosyaları anlatır. Hiçbir rapor bir yere gönderilmez.

## Son ölçüm (1.4.7)

Dolar bazında, masraf dahil:

| Sınav dönemi | Sistem | 1.4.6 | BTC al-bekle | Coin sepeti |
|---|---|---|---|---|
| 2019-07 / 2021-06 (küresel) | +238% | +164% | +223% | +260% |
| 2025-05 / 2026-11 (Binance TR) | -8% | -5% | -37% | -61% |

Sınav seviyesi hâlâ 0/5: ilk basamakta 19 alanın 18'ini geçti (1.4.6'da 17), hiç görmediği coinlerde sepeti geçemedi. Yükselişi daha iyi yakalıyor, karşılığında düşüşte biraz daha çok kaybediyor: en büyük düşüşü %26'dan %29,5'e çıktı. Büyük 8 çöküşün 7'sinde BTC'den az kaybetti.

Bu artışın hepsi yeni kanıt sayılmaz: öğrenen botları gölgeye alma kararı, sınav yıllarını da içeren eski sonuçlar görüldükten sonra verildi. Asıl kanıt bundan sonraki günlerin Canlı kıyas tablosudur.

Sahte para sonuçları gerçek kazanç garantisi değildir, yatırım tavsiyesi değildir.

Kaynak koddan çalıştırmak için: `pip install -r requirements-app.txt` ve `python MoneyPrint.pyw`.

Yeni sürüm yayınlamak: `moneyprint/__init__.py` içindeki sürümü artır ve main'e birleştir. GitHub Actions kurulum dosyasını derler, kurup açılışını test eder ve o sürüm için Release oluşturur.

## Komut satırı botu

> ⚠️ **Uyarı:** Bu bot kazanç garantisi vermez. Kripto çok oynaktır, para kaybedebilirsin. Sadece kaybetmeyi göze alabileceğin parayla, önce paper modda dene. Yatırım tavsiyesi değildir.

## Ne yapıyor?

- Binance TR'den mum verisini çeker (EMA, RSI, ATR hesaplar).
- **Strateji:** Hızlı EMA yavaş EMA'yı yukarı keserse, fiyat trendin üstündeyse ve RSI aşırı alımda değilse alır. ATR'ye göre stop-loss ve kâr al seviyesi koyar.
- **Risk yöneticisi:** İşlem başı en fazla sermayenin %1'i riske girer, tek pozisyon en fazla %25, aynı anda en fazla 3 pozisyon. Gün içinde %3 zarar olursa bot o gün yeni işlem açmaz.
- **Kazancı yeniden yatırma:** Kârın `REINVEST_RATIO` kadarı tekrar işleme girer, kalanı kenarda durur.
- **Bütçe sınırı:** Canlı modda bot hesabındaki tüm paraya değil, sadece `INITIAL_CAPITAL` kadar bütçeye dokunur.
- Telegram'a alım/satım bildirimi ve günlük rapor gönderir.

## Kurulum

```bash
git clone https://github.com/dondurmaci63/MoneyPrint.git
cd MoneyPrint
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
```

## Kullanım

```bash
# 1) Geçmiş veriyle test (Binance TR'den 2000 saatlik mum çeker)
python -m moneyprint backtest --fetch 2000

# 2) Paper trading (sahte para, gerçek fiyatlar)
python -m moneyprint run

# Veriyi CSV olarak indirip tekrar tekrar test etmek için
python -m moneyprint download --symbol BTC_TRY --bars 3000 --out btc.csv
python -m moneyprint backtest --csv btc.csv --symbol BTC_TRY
```

### Canlıya geçiş (en az 1-2 ay paper sonrası!)

1. Binance TR'de API anahtarı oluştur. **Sadece işlem izni** ver, **para çekme iznini açma**, mümkünse IP kısıtlaması koy.
2. `.env` içinde `BINANCE_TR_API_KEY`, `BINANCE_TR_API_SECRET` doldur.
3. `MODE=live` ve `LIVE_CONFIRM=EVET` yap, `INITIAL_CAPITAL`'i küçük tut.
4. `python -m moneyprint run`

Bot durumu `bot_state_paper.json` / `bot_state_live.json` dosyasına yazar, kapatıp açınca kaldığı yerden devam eder.

**Not:** Stop-loss ve kâr al seviyeleri bot tarafından takip edilir; bot kapalıyken çalışmaz. Botu sürekli açık bir bilgisayarda ya da sunucuda çalıştır.

## Telegram bildirimleri

1. Telegram'da `@BotFather` ile bot oluştur, token'ı al.
2. Bota bir mesaj at, sonra `https://api.telegram.org/bot<TOKEN>/getUpdates` adresinden `chat.id` değerini bul.
3. `.env` içine `TELEGRAM_TOKEN` ve `TELEGRAM_CHAT_ID` yaz.

## Testler

```bash
pip install -r requirements-dev.txt
pytest
```

## Yol haritası

- [x] Binance TR istemcisi, strateji, risk yönetimi, backtest, paper trading, Telegram
- [x] Masaüstü uygulaması, tek tıkla güncelleme
- [x] Haber takibi (web, YouTube, Telegram) ve duygu puanlama
- [x] Otomatik ayar optimizasyonu
- [x] 1.4: yalnızca öğrenme modu (gerçek işlem ekranları kodda duruyor, görünmüyor)
- [x] 1.4.2: kaldığı yerden sürme, 2017'ye uzanan veri paketi, belirsiz dönemli sınavlar, sürekli eğitim
- [x] 1.4.3: yöntem yarışı, öğrenen modeller, sezgi, erken eleme, haber konuları ve başlıkları, dış kaynaklar, öğrenme günlüğü
- [x] 1.4.4: öngören ve hatasından öğrenen uzman ekibi, çıraklar, hata defteri, tahmin karnesi, 5 basamaklı 17 alanlı sınav
- [x] 1.4.5: günlük aday sınırı kalktı, öğrenme hiç durmaz
- [x] 1.4.6: öğrenen botlar, ders defteri, büyük çöküş sınavı ve raporu
- [x] 1.4.7: gölge yarışı ve canlı kıyas, trend topluluğu, işlem bandı, adaylara sağlamlık testi
- [ ] 1.7: canlı fiyatlarla lig
- [x] 1.1: 3 strateji (trend, dipten dönüş, kırılım) ve otomatik strateji seçimi
- [x] 1.1: korumalar (stop serisi molası, düşüş freni, satış sonrası bekleme, acil kilit), iz süren stop
- [x] 1.1: çok dönemli ileriye dönük test ile optimizasyon
- [x] 1.1: saat başı veri yenileme, Korku & Açgözlülük endeksi ([Alternative.me](https://alternative.me/crypto/fear-and-greed-index/))
- [x] 1.1: Windows şifrelemesiyle saklanan API anahtarları, SHA-256 doğrulamalı güncelleme, emir tutarı sınırı, acil durdur
- [x] 1.2: sadece Binance TR kripto (Midas/BIST kaldırıldı), TL pariteleri
- [x] 1.2: rejim takibi stratejisi (varsayılan), 5 yıllık veri seti, uygulama içi geçmiş test
- [x] 1.2: Windows kurulum dosyası ve sessiz tek tık güncelleme
- [x] 1.3: "En iyi ayarlar" sihirbazı, eski ayarların otomatik taşınması, uyumsuz ayar uyarıları
- [x] 1.3: bot ve al-tut grafiği, strateji karşılaştırması, boş TL'yi USDT'de tutma
- [x] 1.3: öğrenme modu, tüm test ve işlemlerin dosyaya kaydı, günlük Telegram özeti
- [x] 1.3: borsanın en düşük emir tutarı kontrolü, Windows ile açılma, CI'da gerçek pencerede tuş testi
- [ ] X (Twitter) kaynağı (ücretli API gerekiyor)
