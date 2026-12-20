"""Trend takip stratejisi (sadece alış yönlü, spot).

Giriş: hızlı EMA yavaş EMA'yı yukarı keser, fiyat trend EMA'sının üstünde,
RSI aşırı alım bölgesinde değil.
Çıkış: ATR tabanlı stop / kâr al (motor yönetir) ya da hızlı EMA aşağı keserse.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .config import Settings
from .indicators import atr, ema, rsi
from .models import Candle


@dataclass(frozen=True)
class Signal:
    action: str  # "buy" | "sell" | "hold"
    price: float
    stop_price: float = 0.0
    take_profit: float = 0.0
    reason: str = ""


class TrendStrategy:
    def __init__(self, settings: Settings):
        self.s = settings

    @property
    def warmup(self) -> int:
        s = self.s
        return max(s.ema_slow, s.ema_trend, s.rsi_period, s.atr_period) + 2

    def evaluate(self, candles: Sequence[Candle], in_position: bool) -> Signal:
        """Son KAPANMIŞ mum üzerinden karar verir."""
        s = self.s
        if len(candles) < self.warmup:
            return Signal("hold", candles[-1].close if candles else 0.0, reason="yetersiz veri")

        closes = [c.close for c in candles]
        fast, slow, trend = ema(closes, s.ema_fast), ema(closes, s.ema_slow), ema(closes, s.ema_trend)
        r, a = rsi(closes, s.rsi_period), atr(candles, s.atr_period)
        i = len(candles) - 1
        price = closes[i]
        if None in (fast[i], slow[i], fast[i - 1], slow[i - 1], trend[i], r[i], a[i]):
            return Signal("hold", price, reason="yetersiz veri")

        crossed_up = fast[i - 1] <= slow[i - 1] and fast[i] > slow[i]
        crossed_down = fast[i - 1] >= slow[i - 1] and fast[i] < slow[i]

        if in_position:
            if crossed_down:
                return Signal("sell", price, reason="EMA aşağı kesişim")
            return Signal("hold", price)

        if crossed_up and price > trend[i] and r[i] < s.rsi_max_entry:
            return Signal(
                "buy",
                price,
                stop_price=price - s.stop_atr * a[i],
                take_profit=price + s.take_profit_atr * a[i],
                reason=f"EMA yukarı kesişim, RSI {r[i]:.0f}",
            )
        return Signal("hold", price)
