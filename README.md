<p align="center"><img src="assets/logo.png" width="120" alt="MoneyPrint logosu"></p>

# MoneyPrint 🖨️💸

Kripto alım satım ayarlarını **sahte parayla** yarıştırıp hangisinin gerçekten işe yaradığını bulan Windows uygulaması. 1.4 yalnızca öğrenme modudur: hesap, API anahtarı ya da para istemez, gerçek işlem yapmaz.

## Kurulum (Windows)

1. [Releases](https://github.com/dondurmaci63/MoneyPrint/releases/latest) sayfasından `MoneyPrint-Setup.exe`'yi indir ve çift tıkla. Yönetici izni gerekmez.
2. Uygulama açılınca veri setini kendisi indirir ve öğrenmeye başlar. Hız sağ üstten seçilir: otomatik (bilgisayar boştayken hızlanır, sen kullanırken yavaşlar), hafif, normal, tam güç.
3. Pencereyi kapatınca sağ altta küçük bir pencere kalır ve öğrenme sürer. Tamamen çıkmak için **Tamamen kapat**.
4. Yeni sürüm çıkınca sol altta **Tek tıkla güncelle** görünür: indirir, doğrular (SHA-256), kurar ve yeniden açar.

## Nasıl öğreniyor?

1. **Eğitim:** her turda 3.000 farklı ayar 2021-07 ile 2025-04 arasında oynatılır. Yedi yöntem yarışır: rejim, trend, dipten dönüş, kırılım, **kendi al-sat kuralını kuran** botlar, **veriden öğrenen** modeller ve bunların birleştiği **takımlar**. İyi sonuç çıkaran yöntem daha çok deneme hakkı alır, hiçbiri tamamen kapanmaz.
   - Denemelerin bir kısmı rastgele, bir kısmı geçmiş denemelerden öğrenilen "sezgi" ile, kalanı en iyilerin komşusu ya da melezi olarak seçilir.
   - İlk yılı umutsuz geçen ayar orada bırakılır, denenmiş ayar bir daha hesaplanmaz.
   - Her tur sonunda ne denendiği ve ne öğrenildiği günlüğe sade cümlelerle yazılır.
2. **Sınav:** turun öncekilerden farklı davranan en iyi 12 ayarı 7 testten geçer: yeri ve uzunluğu her sınavda kurayla değişen dört dönem, hiç görmediği coinler, çift masraf, kriz haftaları (Mart 2020 gibi), zar atan botlar, komşu ayarlar ve şans testi. Her ayar ömründe bir kez girer, sonuçlar eğitime geri verilmez. Şans testi piyasanın kendi kazancını çıkarır ve bugüne kadar sınava giren bütün ayarları hesaba katar.
3. **Son sınav:** 2018-05 ile 2019-06 arası hiçbir yerde kullanılmaz. Yalnızca 7 testin hepsini geçen ayar girer ve her açılışta sınır yükselir. Bunu da geçen ayar "güvenilir" sayılır.
4. Bu sırada arka planda veri seti büyür: güncel haberler, geçmiş haber başlıkları, dış piyasalar. Yeni bilgiler tur başında devreye girer.
5. Sınav bitince ara vermeden yeni tur başlar. Canlı fiyatlarla deneme 1.7'ye bırakıldı.

Uygulama ne zaman kapanırsa kapansın kaldığı yerden sürer: inen aylar, denenen ayarlar ve yarım kalan sınav diske yazılır.

Ayarlar ekranı öğrenmeyi etkilemez. Başarı dolar bazında ölçülür, TL'nin değer kaybı kazanç gibi görünmez.

## Veri

- 117 TRY paritesi, 2020-10'dan bugüne saatlik mumlar. Sonradan listeden kalkanlar da vardır, coin listesi her çeyrekte yalnızca o gün bilinen hacimle kurulur.
- 42 küresel USDT paritesi, 2017-08'den 2021-06'ya saatlik mumlar. Bir kez iner, yalnızca sınavlarda kullanılır.
- İlk açılışta paket bir kez iner, sonra yalnızca son kayıttan sonraki saatler dosyanın sonuna eklenir.
- Haberler: 2017'den bugüne günlük haber tonu (uygulamayla birlikte gelir), altı konunun haber yoğunluğu (hack, yasak, kurumsal ilgi, faiz, çöküş, rekor), hafta hafta geriye doğru inen geçmiş haber başlıkları, korku ve açgözlülük endeksi, BTC fonlama oranı, güncel haber arşivi. Uygulama hangi olay ve kelimelerden sonra BTC'nin ne yaptığını, kanıt gücüyle birlikte gösterir. Bir günün haberi en erken ertesi gün kullanılır.
- Dış kaynaklar: S&P 500, dolar endeksi, VIX, ABD faizi, altın, BTC'de alıcı payı ve işlem sayısı, ETH fonlaması, BTC vadeli açık pozisyonu.
- Kaynaklar: [Binance arşivi](https://data.binance.vision), Binance TR, [GDELT Project](https://www.gdeltproject.org), [Alternative.me](https://alternative.me/crypto/fear-and-greed-index/), [Yahoo Finance](https://finance.yahoo.com), haber siteleri. Fiyat verisi her kullanıcının bilgisayarına kaynağından iner, bu depoda paylaşılmaz. `moneyprint/lab/haber_gecmisi.csv` içindeki günlük haber tonu The GDELT Project verisidir (https://www.gdeltproject.org).

Her şey seçtiğin klasördedir (varsayılan Masaüstü\binance): `veri_seti_1.4/` ve `reports/ogrenme_1.4/`. Rapor klasöründeki `OKUBENI.md` dosyaları anlatır. Hiçbir rapor bir yere gönderilmez.

## İlk tam deneme (1.4.0, 2.000 ayar)

| Sınav dönemi 2025-05 → 2026-11, dolar bazında | Getiri |
|---|---|
| USDT'de bekle | -0,2% |
| BTC al-bekle | -38% |
| 10 coinlik sepet | -70% |
| Sınavın en iyisi (günlük trend, BTC 200 gün ortalamasının üstündeyken) | +31% (10 işlem) |

50 adaydan 27'si 6 testin 5'ini geçti, hiçbiri şans testini geçemedi. Yani henüz güvenilir bir kazanan yok. 1.3'te yazan +%679'un büyük kısmı TL'nin değer kaybından ve bugün hâlâ ayakta olan coinlerin seçilmesinden geliyordu.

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
