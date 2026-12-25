<p align="center"><img src="assets/logo.png" width="120" alt="MoneyPrint logosu"></p>

# MoneyPrint 🖨️💸

Kripto fiyatlarını ve haberleri izleyip **sahte parayla** (10.000 TL) al-sat yapan Windows uygulaması. Hesap, API anahtarı ya da para istemez; gerçek işlem yapmaz. Amaç, kuralların işe yarayıp yaramadığını ölçmektir. Kazanç sözü vermez, yatırım tavsiyesi değildir.

## Kurulum (Windows)

1. [Releases](https://github.com/dondurmaci63/MoneyPrint/releases/latest) sayfasından `MoneyPrint-Setup.exe`'yi indir ve çift tıkla. Yönetici izni gerekmez.
2. Uygulama açılınca haberleri okur ve bot çalışmaya başlar. Sağ üstteki **Başlat/Durdur** ile yönetilir; seçimin hatırlanır.
3. Pencereyi kapatınca sağ altta küçük bir pencere kalır ve bot sürer. Tamamen çıkmak için **Tamamen kapat**.
4. Yeni sürüm çıkınca sol altta **Tek tıkla güncelle** görünür: indirir, doğrular (SHA-256), kurar ve yeniden açar.

## Ekranlar

- **Piyasa:** alım yapılabilir mi, elde tutulanlar, aday coinler ve neden alınıp alınmadıkları.
- **Sahte cüzdan:** toplam, açık alımlar, kapanan işlemler.
- **Haberler:** coinleri ilgilendiren haberler ve okunan kaynaklar.
- **Test karnesi:** botun sonucu, rastgele alım yapan ikinci sahte hesapla karşılaştırma ve geçmesi gereken şartlar (en az 30 gün ve 100 işlem gibi).
- **Ayarlar:** alış saatleri, Telegram, Windows ile açılma, klasör, kayıtlar. Alış saatlerini değiştirmek karneyi sıfırlar.

## Bot ne zaman alır, ne zaman satar?

- Alış için hepsi gerekir: BTC 1 ve 4 saatlikte yükseliyor, coinlerin yarısından fazlası yükseliyor, coinin kısa vadeli yönlerinden en az üçü yukarı, hareketlilik her zamankinin en az 2 katı, son 6 saatte %5'ten fazla yükselmemiş, son 24 saatte ciddi kötü haber yok.
- Aynı anda en çok 3 alım, her biri cüzdanın en fazla dörtte biri. Gün içinde %2 kayıpta yeni alım durur.
- Satış zarar sınırı, kâr hedefi, süre ve haber kurallarıyla yapılır. Masraf hesaba katılır. Dolar kuru hesaba katılmaz.
- Telegram açıksa alış, satış ve ciddi haberler telefona gelir.

## Kayıtlar

Her şey seçtiğin klasördedir (varsayılan Masaüstü\binance): sahte cüzdan ve haberler `canli/` altında, günlük `logs/` altında. Hiçbiri bir yere gönderilmez.

1.x sürümlerindeki öğrenme bölümü kaldırıldı. Eski dosyaların silinmez; ilk açılışta kısa bir özet `reports/ogrenme_son_durum.md` dosyasına yazılır.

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

- [x] 2.0: öğrenme bölümü yerine canlı fiyat ve haberle çalışan sahte cüzdan ve test karnesi
- [ ] Test karnesi şartları sağlanmadan gerçek para yok
