"""Stratejiler (sadece alış yönlü, spot).

- trend:    Hızlı EMA yavaş EMA'yı yukarı keser, fiyat trend EMA'sının üstünde, RSI aşırı alımda değil.
            Çıkış: EMA aşağı kesişimi.
- meanrev:  Dipten dönüş. Fiyat alt Bollinger bandının altına sarkıp RSI düşükken, uzun vadeli trend
            çökmemişse alır. Çıkış: fiyat orta banda dönünce.
- breakout: Kırılım. Fiyat son N mumun zirvesini aşar ve trend yukarıysa alır.
            Çıkış: son N/2 mumun dibinin altına düşerse.
Hepsinde ATR tabanlı stop ve kâr al seviyeleri vardır (motor yönetir).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .config import Settings
from .indicators import atr, bollinger, ema, highest, lowest, rsi
from .models import Candle

STRATEGY_NAMES = {"trend": "Trend takibi", "meanrev": "Dipten dönüş", "breakout": "Kırılım"}


@dataclass(frozen=True)
class Signal:
    action: str  # "buy" | "sell" | "hold"
    price: float
    stop_price: float = 0.0
    take_profit: float = 0.0
    reason: str = ""


class BaseStrategy:
    def __init__(self, settings: Settings):
        self.s = settings

    @property
    def warmup(self) -> int:
        s = self.s
        return max(s.ema_slow, s.ema_trend, s.rsi_period, s.atr_period, s.bb_period, s.donchian) + 2

    def _buy(self, price: float, a: float, reason: str) -> Signal:
        s = self.s
        return Signal("buy", price, stop_price=price - s.stop_atr * a,
                      take_profit=price + s.take_profit_atr * a, reason=reason)

    def evaluate(self, candles: Sequence[Candle], in_position: bool) -> Signal:
        """Son KAPANMIŞ mum üzerinden karar verir."""
        if len(candles) < self.warmup:
            return Signal("hold", candles[-1].close if candles else 0.0, reason="yetersiz veri")
        return self._evaluate(candles, in_position)

    def _evaluate(self, candles: Sequence[Candle], in_position: bool) -> Signal:  # pragma: no cover
        raise NotImplementedError


class TrendStrategy(BaseStrategy):
    def _evaluate(self, candles, in_position):
        s = self.s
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
            return Signal("sell", price, reason="EMA aşağı kesişim") if crossed_down else Signal("hold", price)
        if crossed_up and price > trend[i] and r[i] < s.rsi_max_entry:
            return self._buy(price, a[i], f"trend: EMA yukarı kesişim, RSI {r[i]:.0f}")
        return Signal("hold", price)


class MeanReversionStrategy(BaseStrategy):
    def _evaluate(self, candles, in_position):
        s = self.s
        closes = [c.close for c in candles]
        mid, _, lower = bollinger(closes, s.bb_period, s.bb_k)
        trend = ema(closes, s.ema_trend)
        r, a = rsi(closes, s.rsi_period), atr(candles, s.atr_period)
        i = len(candles) - 1
        price = closes[i]
        if None in (mid[i], lower[i], trend[i], r[i], a[i]):
            return Signal("hold", price, reason="yetersiz veri")
        if in_position:
            return Signal("sell", price, reason="orta banda döndü") if price >= mid[i] else Signal("hold", price)
        # Sert çöküşte bıçak yakalamamak için fiyat uzun vadeli trendin çok altına inmemiş olmalı
        if price < lower[i] and r[i] < s.rsi_low and price > trend[i] * 0.9:
            return self._buy(price, a[i], f"dipten dönüş: alt bant altı, RSI {r[i]:.0f}")
        return Signal("hold", price)


class BreakoutStrategy(BaseStrategy):
    def _evaluate(self, candles, in_position):
        s = self.s
        closes = [c.close for c in candles]
        highs = [c.high for c in candles]
        lows = [c.low for c in candles]
        trend = ema(closes, s.ema_trend)
        r, a = rsi(closes, s.rsi_period), atr(candles, s.atr_period)
        i = len(candles) - 1
        price = closes[i]
        if None in (trend[i], r[i], a[i]):
            return Signal("hold", price, reason="yetersiz veri")
        if in_position:
            exit_level = lowest(lows, max(2, s.donchian // 2), i)
            return Signal("sell", price, reason="kırılım bozuldu") if price < exit_level else Signal("hold", price)
        if price > highest(highs, s.donchian, i) and price > trend[i] and r[i] < s.rsi_max_entry:
            return self._buy(price, a[i], f"kırılım: {s.donchian} mumun zirvesi aşıldı")
        return Signal("hold", price)


def make_strategy(settings: Settings) -> BaseStrategy:
    return {"meanrev": MeanReversionStrategy, "breakout": BreakoutStrategy}.get(
        settings.strategy_name, TrendStrategy)(settings)
