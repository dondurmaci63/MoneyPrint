<p align="center"><img src="assets/logo.png" width="120" alt="MoneyPrint logosu"></p>

# MoneyPrint 🖨️💸

Kripto (Binance TR) ve Borsa İstanbul için risk yönetimli al-sat uygulaması. Kriptoda otomatik işlem yapar, borsada Midas için sinyal üretir. Önce **paper trading** (sahte para) ile denenir, sonuçlar iyiyse küçük bütçeyle canlıya geçilir.

## Masaüstü uygulaması (1.0)

1. [Releases](https://github.com/dondurmaci63/MoneyPrint/releases/latest) sayfasından `MoneyPrint.exe`'yi indir ve çift tıkla.
2. Sol menüden **Ayarlar**'a gir: Kripto / Borsa / İkisi seç, bütçeyi ve riski ayarla, **Kaydet**.
3. Sağ üstteki **▶ Başlat**'a bas.

- **Panel:** toplam değer, kâr/zarar, portföy grafiği, fiyatlar, haber havası, açık pozisyonlar.
- **Midas sinyalleri:** BIST için AL/SAT sinyalleri (emri Midas'ta sen verirsin).
- **Haberler:** internet (RSS), YouTube kanalları ve herkese açık Telegram kanallarından toplanır, olumlu/olumsuz puanlanır. Olumsuz haberde alım yapılmaz.
- **Akıllı ayar:** biriken veriyle strateji ayarlarını düzenli olarak dener; yeni ayar sadece görmediği son dönemde de daha iyiyse benimsenir.
- **Tek tıkla güncelleme:** yeni sürüm çıkınca sol altta "Tek tıkla güncelle" butonu çıkar.
- **Veri klasörü:** fiyatlar, haberler, işlemler, analizler ve ayarlar seçtiğin klasörde (`moneyprint.db`, `settings.json`, `logs/`). Varsayılan: Masaüstü\binance.

Kaynak koddan çalıştırmak için: `pip install -r requirements-app.txt` ve `python MoneyPrint.pyw`.

Yeni sürüm yayınlamak: `moneyprint/__init__.py` içindeki sürümü artır ve main'e birleştir. GitHub Actions exe'yi derleyip o sürüm için Release oluşturur; uygulama da "Tek tıkla güncelle" butonunu gösterir.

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
- [x] BIST için Midas sinyalleri
- [x] Otomatik ayar optimizasyonu
- [x] 1.1: 3 strateji (trend, dipten dönüş, kırılım) ve otomatik strateji seçimi
- [x] 1.1: korumalar (stop serisi molası, düşüş freni, satış sonrası bekleme, acil kilit), iz süren stop
- [x] 1.1: çok dönemli ileriye dönük test ile optimizasyon
- [x] 1.1: saat başı veri yenileme, Korku & Açgözlülük endeksi ([Alternative.me](https://alternative.me/crypto/fear-and-greed-index/))
- [x] 1.1: Windows şifrelemesiyle saklanan API anahtarları, SHA-256 doğrulamalı güncelleme, emir tutarı sınırı, acil durdur
- [ ] X (Twitter) kaynağı (ücretli API gerekiyor)
- [ ] Yapay zekâ ile daha derin haber analizi
