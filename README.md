<p align="center"><img src="assets/logo.png" width="120" alt="MoneyPrint logosu"></p>

# MoneyPrint 🖨️💸

Binance TR için risk yönetimli, otomatik kripto al-sat uygulaması. Önce **paper trading** (sahte para) ile denenir, sonuçlar iyiyse küçük bütçeyle canlıya geçilir.

## Kurulum (Windows)

1. [Releases](https://github.com/dondurmaci63/MoneyPrint/releases/latest) sayfasından `MoneyPrint-Setup.exe`'yi indir ve çift tıkla. Yönetici izni gerekmez; masaüstüne kısayol koyar ve uygulamayı açar.
2. Sağ üstteki **▶ Başlat**'a bas. Varsayılan ayarlar 5 yıllık testten seçildi, değiştirmen gerekmez.
3. Sonraki sürümlerde sol altta **Tek tıkla güncelle** çıkar: indirir, doğrular (SHA-256), sessizce kurar ve uygulamayı yeniden açar.

> 1.0'daki tek dosya `MoneyPrint.exe` bazı bilgisayarlarda "Failed to load Python DLL" hatası verdi. 1.2'den itibaren uygulama klasör halinde kurulur, bu hata oluşmaz.

- **Panel:** toplam değer, kâr/zarar, portföy grafiği, fiyatlar, haber havası, açık pozisyonlar, Korku & Açgözlülük.
- **Geçmiş test:** Binance'in resmi arşivinden (data.binance.vision) son 5 yılın saatlik verisini veri klasörüne indirir (`veri_seti/`) ve mevcut ayarlarla sanal işlem yapar; "al ve tut" ile karşılaştırır.
- **Haberler:** internet (RSS), YouTube ve herkese açık Telegram kanallarından toplanır, olumlu/olumsuz puanlanır.
- **Akıllı ayar:** biriken veriyle 4 stratejiyi (rejim takibi, trend, dipten dönüş, kırılım) dener; yeni ayar ancak görmediği dönemlerin çoğunda da daha iyiyse benimsenir.
- **Veri klasörü:** fiyatlar, veri seti, haberler, işlemler, raporlar ve ayarlar seçtiğin klasörde. Varsayılan: Masaüstü\binance.

Binance TR'de yalnızca TL pariteleri var (BTC_TRY, ETH_TRY ...). Varsayılan: BTC, ETH, SOL, XRP, AVAX, BNB.

## Geçmiş veri testi (1.3)

6 TL paritesi, Binance arşivi, komisyon %0.1 + kayma %0.05, 2022-06 → 2026-11, kârın tamamı yeniden yatırılır:

| | Getiri (TL) | En büyük düşüş |
|---|---|---|
| 1.2 rejim takibi (EMA 50/100/150/200) | +345% | 42% |
| **1.3 rejim takibi (EMA 20/30/50/100, boş para USDT'de)** | **+679%** | **31%** |
| Al ve tut (eşit ağırlık) | +522% | 59% |
| Sadece USDT tut | +202% | - |

Bu sayıları okurken:

- Getirinin büyük kısmı TL'nin değer kaybından geliyor. USDT bu dönemde TL karşısında yaklaşık üçe katlandı.
- Dönemin ilk yarısında bot al-tutun gerisinde kaldı, farkı ikinci yarıdaki düşüşlerde yarattı.
- Ayarlar aynı veride 25'ten fazla deneme arasından seçildi, bu yüzden gelecekteki sonuç büyük ihtimalle daha düşük olur.
- İşlemlerin yalnızca yaklaşık %30'u kârla kapanıyor. Kazanç az sayıdaki büyük trendden geliyor.

Geçmiş sonuç gelecek garantisi değildir.

## Öğrenme modu ve raporlar

Öğrenme sayfasındaki anahtar açıkken uygulama sahte parayla sürekli deneme yapar ve ayarlarını rakip ayarlarla yarıştırır. Gerçek para kullanmaz. İyi çıkan adaylar, ayrı tutulan dönemde optimizasyonun testini geçmeden kullanılmaz. Pencere kapatılınca simge durumunda çalışmaya devam eder, tamamen kapatmak için menüdeki **Çıkış** kullanılır.

Veri klasöründeki `reports/`: `islemler.csv` (sinyal ve gerçekleşen fiyat farkı dahil), `gecmis_test_gunlugu.csv`, `optimizasyon_gunlugu.csv`, `testler/` ve `ogrenme/`.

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
- [ ] Yapay zekâ ile daha derin haber analizi
