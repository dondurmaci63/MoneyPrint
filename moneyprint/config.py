"""Ayarlar: .env dosyasından ya da ortam değişkenlerinden okunur."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv opsiyonel
    load_dotenv = None


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "evet", "on"}


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


@dataclass
class Settings:
    # Binance TR
    api_key: str = ""
    api_secret: str = ""

    # İşlem
    symbols: list[str] = field(default_factory=lambda: ["BTC_TRY"])
    interval: str = "1h"
    mode: str = "paper"  # paper | live
    live_confirm: str = ""  # live için "EVET" yazılmalı

    # Sermaye ve kazancı yeniden yatırma
    initial_capital: float = 10_000.0
    reinvest_ratio: float = 0.5  # kârın ne kadarı tekrar işleme girsin (0-1)
    fee_rate: float = 0.001  # işlem başı komisyon (%0.1)

    # Risk
    risk_per_trade: float = 0.01  # işlem başı sermayenin %1'i riske girer
    max_position_pct: float = 0.25  # tek pozisyon en fazla sermayenin %25'i
    max_open_positions: int = 3
    daily_loss_limit: float = 0.03  # gün içi %3 zararda bot durur

    # Strateji: trend | meanrev | breakout
    strategy_name: str = "trend"
    bb_period: int = 20
    bb_k: float = 2.0
    rsi_low: float = 35.0
    donchian: int = 20
    regime_band: float = 0.02
    regime_ensemble: bool = True  # farklı trend uzunluklarının oylaması (tek parametreye bağımlılığı azaltır)
    regime_lengths: str = "50,100,150,200"  # oylamadaki EMA uzunlukları
    regime_buy_votes: int = 3  # en az bu kadar EMA fiyatın altındaysa al
    regime_sell_votes: int = 1  # en fazla bu kadar EMA fiyatın altında kalırsa sat
    cash_usdt: bool = False  # boştaki TL'yi USDT_TRY ile USDT'de tut
    vol_target: float = 0.0  # >0: pozisyonu oynaklığa göre ayarla (hedef günlük ATR oranı, ör. 0.04)
    random_seed: int = 0  # yalnızca zar atan kıyas botu
    # Pozisyon boyutu: "risk" = stop mesafesine göre, "allocation" = sermayenin sabit payı
    sizing: str = "risk"
    ema_fast: int = 12
    ema_slow: int = 26
    ema_trend: int = 100
    rsi_period: int = 14
    rsi_max_entry: float = 70.0
    atr_period: int = 14
    stop_atr: float = 2.0
    take_profit_atr: float = 3.0

    # İz süren stop: fiyat yükseldikçe stop da (en yüksek - trailing_atr * ATR) seviyesine çekilir. 0 = kapalı
    trailing_atr: float = 0.0

    # Korumalar
    cooldown_candles: int = 2  # satıştan sonra aynı varlığa bu kadar mum boyunca girme
    stoploss_guard_count: int = 3  # lookback içinde bu kadar stop olursa mola ver
    stoploss_guard_lookback: int = 24  # mum
    guard_pause_candles: int = 12  # mola süresi (mum)
    max_dd_lookback: int = 48  # mum
    max_dd_pct: float = 0.06  # bu sürede %6'dan fazla düşüşte mola
    kill_drawdown: float = 0.20  # bütçeden %20 kayıpta bot kilitlenir (elle açılır)
    max_order_value: float = 0.0  # tek emir üst tutarı, 0 = sınırsız
    risk_multiplier: float = 1.0  # piyasa havasına göre risk çarpanı (ör. aşırı açgözlülükte 0.5)

    # Haber filtresi: skor bunun altındaysa alış yapılmaz (-1..1)
    news_min_score: float = -0.3

    # Telegram
    telegram_token: str = ""
    telegram_chat_id: str = ""

    poll_seconds: int = 60

    @property
    def is_live(self) -> bool:
        return self.mode == "live" and self.live_confirm == "EVET"

    @classmethod
    def from_env(cls, env_file: str | None = ".env") -> "Settings":
        if load_dotenv and env_file and os.path.exists(env_file):
            load_dotenv(env_file)
        d = cls()
        symbols = os.getenv("SYMBOLS")
        return cls(
            api_key=os.getenv("BINANCE_TR_API_KEY", ""),
            api_secret=os.getenv("BINANCE_TR_API_SECRET", ""),
            symbols=[s.strip().upper() for s in symbols.split(",") if s.strip()] if symbols else d.symbols,
            interval=os.getenv("INTERVAL", d.interval),
            mode=os.getenv("MODE", d.mode).strip().lower(),
            live_confirm=os.getenv("LIVE_CONFIRM", "").strip(),
            initial_capital=_float("INITIAL_CAPITAL", d.initial_capital),
            reinvest_ratio=_float("REINVEST_RATIO", d.reinvest_ratio),
            fee_rate=_float("FEE_RATE", d.fee_rate),
            risk_per_trade=_float("RISK_PER_TRADE", d.risk_per_trade),
            max_position_pct=_float("MAX_POSITION_PCT", d.max_position_pct),
            max_open_positions=_int("MAX_OPEN_POSITIONS", d.max_open_positions),
            daily_loss_limit=_float("DAILY_LOSS_LIMIT", d.daily_loss_limit),
            ema_fast=_int("EMA_FAST", d.ema_fast),
            ema_slow=_int("EMA_SLOW", d.ema_slow),
            ema_trend=_int("EMA_TREND", d.ema_trend),
            rsi_period=_int("RSI_PERIOD", d.rsi_period),
            rsi_max_entry=_float("RSI_MAX_ENTRY", d.rsi_max_entry),
            atr_period=_int("ATR_PERIOD", d.atr_period),
            stop_atr=_float("STOP_ATR", d.stop_atr),
            take_profit_atr=_float("TAKE_PROFIT_ATR", d.take_profit_atr),
            telegram_token=os.getenv("TELEGRAM_TOKEN", ""),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
            poll_seconds=_int("POLL_SECONDS", d.poll_seconds),
        )
