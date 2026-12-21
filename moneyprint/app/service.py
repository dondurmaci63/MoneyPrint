"""Uygulamanın arka plan motoru: piyasa döngüleri, haberler, optimizasyon ve arayüz için durum."""

from __future__ import annotations

import collections
import dataclasses
import json
import logging
import threading
import time
import traceback
from typing import Callable

from ..backtest import fetch_history
from ..broker import LiveBroker, PaperBroker
from ..engine import CASH_SYMBOL, Engine
from ..exchange import BinanceTRClient
from ..models import Position
from ..notifier import TelegramNotifier
from . import market_data
from . import news as newsmod
from . import optimizer
from . import secure
from . import autostart, dataset, history_test, learning, wizard
from .settings import DEFAULTS, SECRET_DEFAULTS, STRATEGY_KEYS, deep_merge, engine_settings, strategy_params, validate
from .settings import warnings as settings_warnings
from .storage import DataStore

log = logging.getLogger("moneyprint")

MARKET_NAMES = {"crypto": "Kripto (Binance TR)"}


class MarketRunner:
    """Tek bir pazar için motor: veri çeker, strateji/risk uygular, durumu saklar."""

    def __init__(self, market: str, app: dict, secrets: dict, store: DataStore,
                 notify: Callable[[str], None], sentiment: Callable[[str], float] | None,
                 fetch: Callable[[str, str], list] | None = None, client: BinanceTRClient | None = None,
                 risk_multiplier: float = 1.0):
        self.market = market
        self.app = app
        self.store = store
        self.notify = notify
        self.settings = engine_settings(app, secrets, market, risk_multiplier=risk_multiplier)
        self.mode = "live" if self.settings.is_live else "paper"
        self.client = client or BinanceTRClient(self.settings.api_key, self.settings.api_secret)
        self._fetch = fetch
        self.state_file = f"state_{market}_{self.mode}.json"
        st = store.read_json(self.state_file, {})
        cash = st.get("cash")
        budget = cash if cash is not None else self.settings.initial_capital
        if self.settings.is_live:
            quote = self.settings.symbols[0].split("_")[-1] if self.settings.symbols else "TRY"
            broker = LiveBroker(self.client, budget, quote_asset=quote, fee_rate=self.settings.fee_rate)
        else:
            broker = PaperBroker(budget, self.settings.fee_rate)
        self.engine = Engine(self.settings, broker, notify=self._notify, sentiment=sentiment,
                             on_event=self._on_event)
        self.engine.positions = {k: Position(**v) for k, v in st.get("positions", {}).items()}
        self.engine.load_protection_state(st.get("protections", {}))
        self.engine.usdt_qty = float(st.get("usdt_qty", 0.0))
        if st.get("usdt_price"):
            self.engine.last_prices[CASH_SYMBOL] = float(st["usdt_price"])
        self.last_seen: dict[str, int] = {}
        self.candles: dict[str, list] = {}
        self.last_error = ""

    # --- olaylar ---------------------------------------------------------------
    def _notify(self, msg: str) -> None:
        self.notify(msg)

    def _on_event(self, kind: str, d: dict) -> None:
        if kind == "trade":
            self.store.add_trade(self.market, self.mode, d)

    def save(self) -> None:
        b = self.engine.broker
        cash = b.ledger if isinstance(b, LiveBroker) else b.cash
        self.store.write_json(self.state_file, {
            "cash": cash, "positions": {k: v.__dict__ for k, v in self.engine.positions.items()},
            "usdt_qty": self.engine.usdt_qty, "usdt_price": self.engine.last_prices.get(CASH_SYMBOL, 0.0),
            "protections": self.engine.protection_state()})

    def backfill(self) -> int:
        """Saatlik veri yenileme: her sembol için geçmiş mumları baştan çekip veri setini günceller."""
        n = 0
        for symbol in self.settings.symbols + ([CASH_SYMBOL] if self.settings.cash_usdt else []):
            try:
                candles = self.fetch(symbol, initial=True)
                now_ms = int(time.time() * 1000)
                closed = [c for c in candles if c.close_time < now_ms]
                self.store.save_candles(self.market, symbol, self.settings.interval, closed)
                n += len(closed)
            except Exception as exc:  # noqa: BLE001
                log.warning("%s %s veri yenileme hatası: %s", self.market, symbol, exc)
        return n

    def close_all(self, reason: str = "acil durdur") -> int:
        """Tüm açık pozisyonları son fiyattan kapatır (canlıda piyasa emriyle)."""
        n = 0
        for sym in list(self.engine.positions):
            price = self.engine.last_prices.get(sym, self.engine.positions[sym].entry_price)
            self.engine._close(sym, price, int(time.time() * 1000), reason)
            n += 1
        self.engine.unpark_cash(float("inf"))  # USDT'deki nakit de TL'ye döner
        self.save()
        return n

    def _tick_cash(self) -> None:
        """Boştaki nakit: USDT/TRY fiyatını günceller, gerekirse TL <-> USDT çevirir."""
        if not self.settings.cash_usdt and self.engine.usdt_qty <= 0:
            return
        try:
            candles = self.fetch(CASH_SYMBOL, initial=False)
            if candles:
                before = self.engine.usdt_qty
                self.engine.on_cash_price(candles[-1].close_time, candles[-1].close)
                if self.engine.usdt_qty != before:
                    self.save()
        except Exception as exc:  # noqa: BLE001
            log.warning("USDT nakit güncellenemedi: %s", exc)

    # --- veri --------------------------------------------------------------------
    def fetch(self, symbol: str, initial: bool) -> list:
        if self._fetch:
            return self._fetch(symbol, self.settings.interval)
        if initial:
            return fetch_history(self.client, symbol, self.settings.interval, 2000)
        return self.client.klines(symbol, self.settings.interval, limit=400)

    def tick(self) -> None:
        now_ms = int(time.time() * 1000)
        if self.settings.is_live:
            self.client.sync_time()
        for symbol in self.settings.symbols:
            try:
                candles = self.fetch(symbol, initial=symbol not in self.candles)
                closed = [c for c in candles if c.close_time < now_ms]
                if not closed:
                    continue
                self.store.save_candles(self.market, symbol, self.settings.interval, closed)
                self.candles[symbol] = closed[-400:]
                self.engine.last_prices[symbol] = candles[-1].close  # en güncel fiyat (kapanmamış mum dahil)
                if self.last_seen.get(symbol) == closed[-1].close_time:
                    continue
                self.last_seen[symbol] = closed[-1].close_time
                self.engine.on_candles(symbol, closed[-400:])
                self.engine.last_prices[symbol] = candles[-1].close
                self.save()
                self.last_error = ""
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"{symbol}: {exc}"
                log.warning("%s %s veri/işlem hatası: %s", self.market, symbol, exc)
        self._tick_cash()  # önce coin sinyalleri işlenir, kalan nakit USDT'ye geçer
        eq = self.engine.equity()
        self.store.add_equity(self.market, int(time.time() // 3600 * 3600), eq)

    def snapshot(self) -> dict:
        e = self.engine
        try:
            cash = e.broker.cash
        except Exception:  # noqa: BLE001 - canlı bakiyeye ulaşılamazsa
            cash = getattr(e.broker, "ledger", 0.0)
        eq = e.equity(cash)
        positions = []
        for sym, p in e.positions.items():
            px = e.last_prices.get(sym, p.entry_price)
            positions.append({"symbol": sym, "qty": p.qty, "entry": p.entry_price, "price": px,
                              "stop": p.stop_price, "target": p.take_profit,
                              "pnl": p.qty * px - p.cost, "pnl_pct": (px / p.entry_price - 1) * 100})
        prices = {}
        for sym, cs in self.candles.items():
            if cs:
                last = e.last_prices.get(sym, cs[-1].close)
                # 24 saat önceki kapanış (mum aralığından bağımsız)
                span = max(cs[-1].close_time - cs[-2].close_time, 1) if len(cs) > 1 else 3_600_000
                back = max(1, min(len(cs) - 1, round(86_400_000 / span)))
                ref = cs[-1 - back].close if len(cs) > back else cs[0].close
                prices[sym] = {"price": last, "change24": (last / ref - 1) * 100,
                               "chart": [round(c.close, 6) for c in cs[-120:]]}
        budget = self.settings.initial_capital
        return {
            "market": self.market, "name": MARKET_NAMES[self.market], "mode": self.mode,
            "equity": eq, "cash": cash, "budget": budget,
            "pnl": eq - budget, "pnl_pct": (eq / budget - 1) * 100 if budget else 0.0,
            "reserved": e.risk.reserved_profit(eq), "halted": e.risk.state.halted,
            "positions": positions, "prices": prices, "usdt": e.usdt_value(), "error": self.last_error,
            "params": {k: getattr(self.settings, k) for k in STRATEGY_KEYS},
            "risk_multiplier": self.settings.risk_multiplier,
            "protection": {"killed": e.killed, "paused": e.paused_until > int(time.time() * 1000),
                           "pause_reason": e.pause_reason, "paused_until": e.paused_until},
        }


class Service:
    def __init__(self, folder: str, fetchers: dict | None = None, news_session=None, dataset_session=None):
        self.store = DataStore(folder)
        self.app = validate(self.store.read_json("settings.json", {}))
        stored = self.store.read_json("secrets.json", {})
        self.secrets = deep_merge(SECRET_DEFAULTS, secure.unprotect_all(stored))
        if secure.available() and any(v and not str(v).startswith(secure.PREFIX) for v in stored.values()):
            self.store.write_json("secrets.json", secure.protect_all(self.secrets))  # eski düz metni şifrele
        self.store.write_json("settings.json", self.app)
        self.logs: collections.deque = collections.deque(maxlen=300)
        self.runners: dict[str, MarketRunner] = {}
        self.running = False
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._fetchers = fetchers or {}
        self._news_session = news_session
        self._dataset_session = dataset_session
        self.news_cache: list[dict] = []
        self.news_errors: list[str] = []
        self.last_news = 0.0
        self.last_opt = 0.0
        self.last_refresh = 0.0
        self.fear_greed: dict | None = self.store.read_json("fear_greed.json", None)
        self.opt_status = {"running": False, "progress": 0, "message": "henüz çalışmadı"}
        self.dataset_status = {"running": False, "progress": 0, "message": "", "last": 0}
        self.dataset_status["last"] = int(self.store.read_json("veri_seti_durum.json", {}).get("last", 0))
        self.test_status = {"running": False, "message": ""}
        self.last_test = self.store.read_json("reports/gecmis_test.json", None)
        self.learner = learning.Learner(self.store.folder)
        self._learn_thread: threading.Thread | None = None
        self._learn_stop = threading.Event()
        self.learn_status = {"running": False, "message": "kapalı", "last": None, "forward": [],
                             "analysis": self.store.read_json("reports/ogrenme/analiz.json", None)}
        self._telegram = TelegramNotifier()
        self._last_summary_day = self.store.read_json("gunluk_ozet.json", {}).get("day", "")
        self._attach_log_handler()

    # --- log ---------------------------------------------------------------------
    def _attach_log_handler(self) -> None:
        svc = self

        class H(logging.Handler):
            def emit(self, record):
                svc.logs.append({"ts": int(record.created), "level": record.levelname, "msg": record.getMessage()})

        h = H(level=logging.INFO)
        lg = logging.getLogger("moneyprint")
        lg.setLevel(logging.INFO)
        lg.addHandler(h)
        fh = logging.FileHandler(self.store.path("logs", "moneyprint.log"), encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg.addHandler(fh)

    def notify(self, msg: str) -> None:
        self._telegram.token = self.secrets.get("telegram_token", "")
        self._telegram.chat_id = self.secrets.get("telegram_chat_id", "")
        if not self.app["notify"].get("telegram"):
            log.info(msg)
            return
        self._telegram(msg)

    # --- ayarlar -----------------------------------------------------------------
    def get_settings(self) -> dict:
        masked = {k: ("••••" + v[-4:] if v and len(v) > 4 else ("" if not v else "••••"))
                  for k, v in self.secrets.items()}
        return {"settings": self.app, "secrets": masked, "defaults": DEFAULTS, "folder": self.store.folder}

    def save_settings(self, new: dict, secrets: dict | None = None) -> dict:
        with self._lock:
            new = validate(deep_merge(self.app, new))
            if new["mode"] == "live" and not (self.secrets.get("binance_tr_api_key") or (secrets or {}).get(
                    "binance_tr_api_key")):
                raise ValueError("Canlı mod için önce Binance TR API anahtarını girmelisin.")
            old_autostart = self.app.get("autostart")
            self.app = new
            self.store.write_json("settings.json", self.app)
            if bool(new.get("autostart")) != bool(old_autostart):
                autostart.apply(bool(new.get("autostart")))
            if secrets:
                for k, v in secrets.items():
                    if k in SECRET_DEFAULTS and v is not None and not str(v).startswith("••••"):
                        self.secrets[k] = str(v).strip()
                self.store.write_json("secrets.json", secure.protect_all(self.secrets))
            was_running = self.running
        if was_running:
            self.stop()
            self.start()
        log.info("Ayarlar kaydedildi")
        return self.get_settings()

    # --- çalıştırma --------------------------------------------------------------
    def risk_multiplier(self, market: str) -> float:
        if market != "crypto" or not self.app["protections"].get("fear_greed") or not self.fear_greed:
            return 1.0
        return market_data.risk_multiplier(self.fear_greed.get("value"))

    def markets(self) -> list[str]:
        return ["crypto"]

    def sentiment_for(self, market: str) -> Callable[[str], float] | None:
        if not (self.app["news"]["enabled"] and self.app["news"]["use_filter"]):
            return None
        return lambda sym: newsmod.asset_sentiment(self.news_cache, sym, market)

    def _build_runners(self) -> None:
        self.runners = {}
        for m in self.markets():
            self.runners[m] = MarketRunner(m, self.app, self.secrets, self.store, self.notify,
                                           self.sentiment_for(m), fetch=self._fetchers.get(m),
                                           risk_multiplier=self.risk_multiplier(m))

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            self._build_runners()
            self.running = True
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="moneyprint-loop", daemon=True)
            self._thread.start()
        if time.time() - self.dataset_status.get("last", 0) > 24 * 3600 and not self._fetchers:
            self.sync_dataset_async()  # günde bir 5 yıllık veri setini tamamla
        modes = ", ".join(f"{MARKET_NAMES[m]}: {'CANLI' if r.mode == 'live' else 'paper'}"
                          for m, r in self.runners.items())
        self.notify(f"▶️ MoneyPrint başladı ({modes})")

    def stop(self) -> None:
        with self._lock:
            if not self.running:
                return
            self.running = False
            self._stop.set()
            t = self._thread
        if t and t is not threading.current_thread():
            t.join(timeout=30)
        for r in self.runners.values():
            r.save()
        self.notify("⏸️ MoneyPrint durduruldu")

    def _loop(self) -> None:
        last_market: dict[str, float] = {}
        while not self._stop.is_set():
            try:
                now = time.time()
                if now - self.last_refresh >= self.app["refresh_every_minutes"] * 60:
                    self.refresh_data()
                if self.app["news"]["enabled"] and now - self.last_news >= self.app["news"]["every_minutes"] * 60:
                    self.refresh_news()
                for m, r in list(self.runners.items()):
                    every = 30
                    if now - last_market.get(m, 0) >= every:
                        last_market[m] = now
                        r.tick()
                self._maybe_daily_summary()
                if (self.app["auto_optimize"] and not self.opt_status["running"]
                        and now - self.last_opt >= self.app["optimize_every_hours"] * 3600):
                    self.run_optimize_async()
            except Exception:  # noqa: BLE001
                log.error("Döngü hatası: %s", traceback.format_exc(limit=3))
            self._stop.wait(5)

    # --- saatlik veri yenileme --------------------------------------------------------
    def refresh_data(self) -> dict:
        self.last_refresh = time.time()
        result = {"candles": 0, "fear_greed": None}
        for r in list(self.runners.values()):
            result["candles"] += r.backfill()
        if "crypto" in self.markets():
            try:
                old_mult = self.risk_multiplier("crypto")
                self.fear_greed = market_data.fetch_fear_greed(self._news_session)
                self.store.write_json("fear_greed.json", self.fear_greed)
                result["fear_greed"] = self.fear_greed["value"]
                new_mult = self.risk_multiplier("crypto")
                if new_mult != old_mult and "crypto" in self.runners:
                    self.runners["crypto"].settings.risk_multiplier = new_mult
                    log.info("Korku & Açgözlülük %s (%s): risk çarpanı %.2f",
                             self.fear_greed["value"], self.fear_greed["label"], new_mult)
            except Exception as exc:  # noqa: BLE001
                log.warning("Korku & Açgözlülük endeksi alınamadı: %s", exc)
        log.info("Veri yenilendi: %d mum", result["candles"])
        return result

    # --- 5 yıllık veri seti ve geçmiş test ------------------------------------------------
    def sync_dataset_async(self) -> bool:
        if self.dataset_status["running"]:
            return False
        self.dataset_status.update(running=True, progress=0, message="başladı")
        threading.Thread(target=self._sync_dataset, name="moneyprint-data", daemon=True).start()
        return True

    def _sync_dataset(self) -> None:
        try:
            # sihirbaz ve öğrenme modu için varsayılan coinler ve USDT/TRY de her zaman iner
            syms = list(dict.fromkeys(self.app["crypto"]["symbols"] + DEFAULTS["crypto"]["symbols"] + [CASH_SYMBOL]))

            def prog(i, n, label):
                self.dataset_status.update(progress=int(i / n * 100), message=f"indiriliyor: {label}")

            data = dataset.download(self.store.folder, syms, months=60, session=self._dataset_session,
                                    progress=prog)
            n = 0
            for sym, cs in data.items():
                self.store.save_candles("crypto", sym, "1h", cs)
                daily = dataset.aggregate_daily(cs)
                self.store.save_candles("crypto", sym, "1d", daily)
                n += len(cs)
            self.dataset_status.update(last=int(time.time()), message=f"{n:,} saatlik mum hazır".replace(",", "."))
            self.store.write_json("veri_seti_durum.json", {"last": self.dataset_status["last"], "mumlar": n})
            log.info("Veri seti güncellendi: %d saatlik mum", n)
        except Exception as exc:  # noqa: BLE001
            self.dataset_status["message"] = f"hata: {exc}"
            log.error("Veri seti hatası: %s", traceback.format_exc(limit=3))
        finally:
            self.dataset_status.update(running=False, progress=100)

    def run_history_test_async(self, start_year: int | None = None) -> bool:
        if self.test_status["running"]:
            return False
        self.test_status = {"running": True, "message": "çalışıyor"}
        threading.Thread(target=self._history_test, args=(start_year,), name="moneyprint-test", daemon=True).start()
        return True

    def _history_test(self, start_year: int | None = None) -> None:
        try:
            s = engine_settings(self.app, self.secrets, "crypto")
            data = self._load(s.symbols, s.interval)
            res = history_test.run(s, data, start_year=start_year or None)
            res["karsilastirma"] = history_test.compare(s, data, start_year=start_year or None)
            res["uyarilar"] = settings_warnings(self.app)
            self.last_test = res
            self.store.write_json("reports/gecmis_test.json", res)
            self._archive("gecmis_test", res, {
                "strateji": res["strateji"], "aralik": res["aralik"], "coinler": " ".join(res["semboller"]),
                "baslangic": res["baslangic"], "bitis": res["bitis"], "getiri": round(res["getiri"], 2),
                "max_dusus": round(res["max_dusus"], 2), "al_tut": round(res["al_tut"], 2),
                "islem": res["islem"], "kazanma": round(res["kazanma"], 1), "kilit": res["kilit"]})
            self.test_status = {"running": False,
                                "message": f"bot %{res['getiri']:.1f} / al-tut %{res['al_tut']:.1f}"}
            log.info("Geçmiş test bitti: bot %.1f%%, al-tut %.1f%%", res["getiri"], res["al_tut"])
        except Exception as exc:  # noqa: BLE001
            self.test_status = {"running": False, "message": f"hata: {exc}"}

    # --- en iyi ayarlar sihirbazı -----------------------------------------------------
    def best_settings(self, answers: dict, apply: bool = False) -> dict:
        """Hedefe göre adayları 5 yıllık günlük veride dener; apply=True ise seçileni kaydeder."""
        syms = {s for pairs in wizard.PAIR_SETS.values() for s in pairs}
        res = wizard.recommend(self.app, answers or {}, self._load(syms, "1d"))
        if apply:
            new = res["settings"]
            new["mode"] = self.app["mode"]  # sihirbaz canlı/paper modunu asla değiştirmez
            self.save_settings(new)
            log.info("En iyi ayarlar uygulandı: %s", res["chosen"])
        res.pop("settings", None)
        self._archive("en_iyi_ayarlar", {"cevaplar": answers, **res})
        return res

    # --- raporlar ----------------------------------------------------------------------
    def _load(self, symbols, interval: str) -> dict:
        syms = list(dict.fromkeys(list(symbols) + [CASH_SYMBOL]))
        data = {s: self.store.load_candles("crypto", s, interval, 100_000) for s in syms}
        return {s: v for s, v in data.items() if v}

    def _archive(self, kind: str, data: dict, summary: dict | None = None) -> None:
        """Her testi ayrı dosyaya kaydeder; özetleri tek CSV'de biriktirir."""
        self.store.write_json(f"reports/testler/{time.strftime('%Y-%m-%d_%H%M%S')}_{kind}.json", data)
        if summary:
            learning.append_csv(self.store.path("reports", f"{kind}_gunlugu.csv"),
                                {"zaman": time.strftime("%Y-%m-%d %H:%M:%S"), **summary}, ["zaman", *summary])

    # --- öğrenme modu --------------------------------------------------------------------
    def set_learning(self, on: bool) -> bool:
        with self._lock:
            self.app["learning_mode"] = bool(on)
            self.store.write_json("settings.json", self.app)
        if on:
            self._start_learning()
            if not self.running and self.app["mode"] == "paper":
                self.start()  # güncel fiyatlarla sahte işlem de sürsün; canlı mod asla kendiliğinden başlamaz
        else:
            self._stop_learning()
        return bool(on)

    def resume(self) -> None:
        """Uygulama açılınca: açık bırakılan öğrenme modunu ve otomatik başlatmayı devam ettirir."""
        if self.app.get("learning_mode"):
            self.set_learning(True)
        if self.app.get("autorun") and not self.running:
            self.start()

    def shutdown(self) -> None:
        self._stop_learning()
        self.stop()

    def _start_learning(self) -> None:
        with self._lock:
            if self._learn_thread and self._learn_thread.is_alive():
                return
            # her iş parçacığı kendi durdurma işaretini kullanır: hızlı kapat-aç'ta iki döngü birlikte çalışmaz
            self._learn_stop = threading.Event()
            self._learn_thread = threading.Thread(target=self._learn_loop, args=(self._learn_stop,),
                                                  name="moneyprint-learn", daemon=True)
            self._learn_thread.start()

    def _stop_learning(self) -> None:
        with self._lock:
            t, self._learn_thread = self._learn_thread, None
            self._learn_stop.set()
        if t and t is not threading.current_thread():
            t.join(timeout=20)
        self.learn_status.update(running=False, message="kapalı")

    def _learn_loop(self, stop: threading.Event) -> None:
        data, loaded = {}, 0.0
        self.learn_status.update(running=True, message="başlıyor")
        while not stop.is_set():
            wait = 15.0
            try:
                if time.time() - loaded > 3600 or not data:
                    data, loaded = self._load(DEFAULTS["crypto"]["symbols"], "1d"), time.time()
                if len(data) < 3:
                    data = {}
                    if not self._fetchers:
                        self.sync_dataset_async()
                    self.learn_status["message"] = "veri setinin inmesini bekliyor"
                else:
                    self._learn_once(data)
            except Exception as exc:  # noqa: BLE001
                self.learn_status["message"] = f"hata: {exc}"
                log.warning("Öğrenme turu hatası: %s", traceback.format_exc(limit=3))
                wait = 60.0
            stop.wait(wait)

    def _learn_once(self, data: dict) -> dict:
        base = dataclasses.replace(engine_settings(self.app, self.secrets, "crypto"), interval="1d")
        current = strategy_params(self.app, "crypto")
        row = self.learner.step(base, current, data)
        n = self.learner.state["tur"]
        self.learn_status.update(message=f"{n}. deneme: {row['baslangic']} → {row['bitis']}", last=row)
        if n % 10 == 1 or not self.learn_status["analysis"]:
            trades = self.store.query("SELECT * FROM trades WHERE mode='paper' ORDER BY id")
            self.learn_status["analysis"] = self.learner.analyze(trades)
        today = time.strftime("%Y-%m-%d")
        if self.learner.state.get("ileri_gun") != today:
            self.learner.state["ileri_gun"] = today
            self.learn_status["forward"] = self.learner.forward_test(base, data)
            self.learner.save()
        return row

    def daily_summary(self) -> str:
        st = self.state()
        ms = list(st["markets"].values())
        eq = sum(m.get("equity", 0) for m in ms)
        budget = sum(m.get("budget", 0) for m in ms)
        pos = sum(len(m.get("positions", [])) for m in ms)
        pct = (eq / budget - 1) * 100 if budget else 0.0
        fg = st.get("fear_greed") or {}
        msg = (f"📊 MoneyPrint günlük özet\nDeğer: {eq:,.2f} ₺ ({pct:+.2f}%)\nAçık pozisyon: {pos}\n"
               f"Kapanan işlem: {st['stats']['closed']}")
        if fg:
            msg += f"\nKorku & Açgözlülük: {fg.get('value')} ({fg.get('label')})"
        return msg

    def _maybe_daily_summary(self) -> None:
        if not self.app["notify"].get("daily_summary", True):
            return
        lt = time.localtime()
        today = time.strftime("%Y-%m-%d", lt)
        if lt.tm_hour >= 9 and self._last_summary_day != today:
            self._last_summary_day = today
            self.store.write_json("gunluk_ozet.json", {"day": today})
            self.notify(self.daily_summary())

    # --- acil durumlar ------------------------------------------------------------------
    def panic(self) -> int:
        """Acil durdur: tüm pozisyonları kapat ve botu durdur."""
        if not self.runners:
            self._build_runners()
        n = sum(r.close_all() for r in self.runners.values())
        self.stop()
        self.notify(f"🛑 Acil durdur: {n} pozisyon kapatıldı, bot durduruldu.")
        return n

    def unlock(self) -> bool:
        """Büyük zarar kilidini ve koruma molalarını elle kaldırır."""
        for r in self.runners.values():
            r.engine.killed = False
            r.engine.paused_until = 0
            r.engine.pause_reason = ""
            r.save()
        for m in ("crypto",):
            for mode in ("paper", "live"):
                name = f"state_{m}_{mode}.json"
                st = self.store.read_json(name, None)
                if st and st.get("protections"):
                    st["protections"].update(killed=False, paused_until=0, pause_reason="")
                    self.store.write_json(name, st)
        log.info("Kilit elle kaldırıldı")
        return True

    # --- haberler ------------------------------------------------------------------
    def refresh_news(self) -> int:
        self.last_news = time.time()
        symbols = self.app["crypto"]["symbols"]
        items, errors = newsmod.collect_all(self.app["news"], symbols, self._news_session)
        added = self.store.save_news(items)
        self.news_errors = errors
        self.news_cache = self.store.recent_news(int(time.time()) - 3 * 86400, 1000)
        if added:
            log.info("%d yeni haber toplandı", added)
        return added

    # --- optimizasyon -----------------------------------------------------------------
    def run_optimize_async(self) -> bool:
        if self.opt_status["running"]:
            return False
        self.opt_status = {"running": True, "progress": 0, "message": "başladı"}
        threading.Thread(target=self._optimize_all, name="moneyprint-opt", daemon=True).start()
        return True

    def _optimize_all(self) -> None:
        self.last_opt = time.time()
        msgs = []
        adopted = False
        try:
            for m in self.markets():
                base = engine_settings(self.app, self.secrets, m)
                data = {s: self.store.load_candles(m, s, base.interval, 3000) for s in base.symbols}
                current = strategy_params(self.app, m)

                def prog(i, n, m=m):
                    self.opt_status.update(progress=int(i / n * 100), message=f"{MARKET_NAMES[m]}: {i}/{n}")

                extra = self.learner.best_candidates()  # öğrenme modunun umut veren adayları
                res = optimizer.optimize(base, data, current, trials=40, progress=prog, extra=extra)
                learning.append_csv(self.store.path("reports", "optimizasyon_gunlugu.csv"), {
                    "zaman": time.strftime("%Y-%m-%d %H:%M:%S"), "benimsendi": int(res.adopted),
                    "test_skoru": round(res.test_score, 2), "test_getirisi": round(res.test_return, 2),
                    "ayar": json.dumps(res.params, sort_keys=True), "not": res.note},
                    ["zaman", "benimsendi", "test_skoru", "test_getirisi", "ayar", "not"])
                self.store.add_optimization(m, res.params, res.train_score, res.test_score, res.test_return,
                                            res.adopted, res.note)
                if res.adopted:
                    adopted = True
                    with self._lock:
                        self.app["optimized"][m] = res.params
                        self.store.write_json("settings.json", self.app)
                    self.notify(f"🧠 {MARKET_NAMES[m]}: {res.note}")
                msgs.append(f"{MARKET_NAMES[m]}: {res.note}")
            if adopted and self.running:
                # yeni ayarlarla motorları yeniden kur (pozisyonlar korunur)
                self.stop()
                self.start()
        except Exception as exc:  # noqa: BLE001
            msgs.append(f"hata: {exc}")
            log.error("Optimizasyon hatası: %s", traceback.format_exc(limit=3))
        finally:
            self.opt_status = {"running": False, "progress": 100, "message": " | ".join(msgs) or "bitti"}

    # --- arayüz için durum ----------------------------------------------------------------
    def state(self) -> dict:
        markets = {m: r.snapshot() for m, r in self.runners.items()}
        sentiments = {}
        for m in self.markets():
            for s in self.app[m]["symbols"]:
                sentiments[s] = round(newsmod.asset_sentiment(self.news_cache, s, m), 3)
        trades = self.store.query("SELECT * FROM trades ORDER BY id DESC LIMIT 50")
        opts = self.store.query("SELECT * FROM optimizations ORDER BY id DESC LIMIT 10")
        eq = self.store.query("SELECT ts, market, value FROM equity WHERE ts>=? ORDER BY ts",
                              (int(time.time()) - 30 * 86400,))
        closed = [t for t in trades if t["side"] == "sell"]
        wins = [t for t in closed if t["pnl"] > 0]
        return {
            "running": self.running,
            "market": self.app["market"],
            "mode": self.app["mode"],
            "markets": markets,
            "trades": trades,
            "news": self.news_cache[:60],
            "news_errors": self.news_errors[:10],
            "sentiments": sentiments,
            "optimizer": self.opt_status,
            "optimizations": opts,
            "equity": eq,
            "stats": {"closed": len(closed), "win_rate": (len(wins) / len(closed) * 100) if closed else 0.0,
                      "realized": sum(t["pnl"] for t in closed)},
            "logs": list(self.logs)[-80:],
            "fear_greed": self.fear_greed,
            "dataset": self.dataset_status,
            "history_test": self.last_test,
            "test_status": self.test_status,
            "warnings": settings_warnings(self.app),
            "learning": {**self.learn_status, "on": bool(self.app.get("learning_mode")),
                         "rounds": self.learner.state["tur"]},
            "last_refresh": int(self.last_refresh),
            "secure_keys": secure.available(),
            "folder": self.store.folder,
        }
