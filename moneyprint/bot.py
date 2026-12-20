"""Paper / canlı işlem döngüsü."""

from __future__ import annotations

import logging
import time

from .broker import LiveBroker, PaperBroker
from .config import Settings
from .engine import Engine
from .exchange import BinanceTRClient, BinanceTRError
from .notifier import TelegramNotifier
from .state import load_state, save_state

log = logging.getLogger("moneyprint")


def build_engine(settings: Settings, client: BinanceTRClient, notify, state_path: str) -> Engine:
    positions, cash = load_state(state_path)
    budget = cash if cash is not None else settings.initial_capital
    if settings.is_live:
        quote = settings.symbols[0].split("_")[-1]
        broker = LiveBroker(client, budget, quote_asset=quote, fee_rate=settings.fee_rate)
    else:
        broker = PaperBroker(budget, settings.fee_rate)
    engine = Engine(settings, broker, notify)
    engine.positions = positions
    return engine


def run(settings: Settings, state_path: str = "bot_state.json", once: bool = False) -> None:
    if settings.mode == "live" and not settings.is_live:
        raise SystemExit("Canlı mod için .env içinde LIVE_CONFIRM=EVET yazmalısın. Şimdilik paper modda kal.")
    quotes = {s.split("_")[-1] for s in settings.symbols}
    if settings.is_live and len(quotes) > 1:
        raise SystemExit("Canlı modda tüm semboller aynı para biriminde olmalı (ör. hepsi _TRY).")

    client = BinanceTRClient(settings.api_key, settings.api_secret)
    notify = TelegramNotifier(settings.telegram_token, settings.telegram_chat_id)
    engine = build_engine(settings, client, notify, state_path)
    mode = "CANLI 💸" if settings.is_live else "PAPER (sahte para) 🧪"
    notify(f"MoneyPrint başladı: {mode} | {', '.join(settings.symbols)} | {settings.interval}")

    last_seen: dict[str, int] = {}
    last_report_day = ""
    while True:
        try:
            if settings.is_live:
                client.sync_time()
            now_ms = int(time.time() * 1000)
            for symbol in settings.symbols:
                candles = client.klines(symbol, settings.interval, limit=400)
                closed = [c for c in candles if c.close_time < now_ms]  # sadece kapanmış mumlar
                if not closed or last_seen.get(symbol) == closed[-1].close_time:
                    continue
                last_seen[symbol] = closed[-1].close_time
                engine.on_candles(symbol, closed)
                ledger = engine.broker.ledger if isinstance(engine.broker, LiveBroker) else engine.broker.cash
                save_state(state_path, engine.positions, ledger)

            day = time.strftime("%Y-%m-%d")
            if day != last_report_day and engine.last_prices:
                last_report_day = day
                s = engine.summary()
                notify(
                    f"📊 Günlük rapor: değer {s['son_deger']:,.2f} ({s['getiri_yuzde']:+.2f}%) | "
                    f"işlem {s['islem_sayisi']} | açık pozisyon {len(engine.positions)} | "
                    f"kenara ayrılan kâr {s['kenara_ayrilan_kar']:,.2f}"
                )
        except BinanceTRError as exc:
            notify(f"⚠️ Binance TR hatası: {exc}")
        except Exception as exc:  # beklenmeyen hata: logla, döngü devam etsin
            log.exception("Beklenmeyen hata")
            notify(f"⚠️ Beklenmeyen hata: {exc}")
        if once:
            return
        time.sleep(settings.poll_seconds)
