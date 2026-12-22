"""Stratejiler (sadece alış yönlü, spot).

- trend:    Hızlı EMA yavaş EMA'yı yukarı keser, fiyat trend EMA'sının üstünde, RSI aşırı alımda değil.
            Çıkış: EMA aşağı kesişimi.
- meanrev:  Dipten dönüş. Fiyat alt Bollinger bandının altına sarkıp RSI düşükken, uzun vadeli trend
            çökmemişse alır. Çıkış: fiyat orta banda dönünce.
- breakout: Kırılım. Fiyat son N mumun zirvesini aşar ve trend yukarıysa alır.
            Çıkış: son N/2 mumun dibinin altına düşerse.
Hepsinde ATR tabanlı stop ve kâr al seviyeleri vardır (motor yönetir).

Hız için göstergeler `prepare` ile tüm seri üzerinde bir kez hesaplanır, karar `at(i)` ile verilir.
Canlıda `evaluate` son mum için aynı kodu kullanır, yani backtest ve canlı aynı kuralla çalışır.
"""

from __future__ import annotations

import dataclasses
import zlib

from dataclasses import dataclass
from typing import Sequence

from .config import Settings
from .indicators import atr, bollinger, ema, rsi
from .models import Candle

STRATEGY_NAMES = {"trend": "Trend takibi", "meanrev": "Dipten dönüş", "breakout": "Kırılım",
                  "regime": "Rejim takibi (uzun vade)"}


@dataclass(frozen=True)
class Signal:
    action: str  # "buy" | "sell" | "hold"
    price: float
    stop_price: float = 0.0
    take_profit: float = 0.0
    reason: str = ""
    atr: float = 0.0  # oynaklığa göre pozisyon boyutu için


class BaseStrategy:
    def __init__(self, settings: Settings):
        self.s = settings

    @property
    def warmup(self) -> int:
        s = self.s
        return max(s.ema_slow, s.ema_trend, s.rsi_period, s.atr_period, s.bb_period, s.donchian) + 2

    def _buy(self, price: float, a: float, reason: str) -> Signal:
        s = self.s
        # stop asla sıfırın altına düşmesin (geniş ATR çarpanında emir reddedilirdi)
        return Signal("buy", price, stop_price=max(price - s.stop_atr * a, price * 0.1),
                      take_profit=price + s.take_profit_atr * a, reason=reason)

    def prepare(self, candles: Sequence[Candle]) -> dict:
        s = self.s
        closes = [c.close for c in candles]
        return {"close": closes, "high": [c.high for c in candles], "low": [c.low for c in candles],
                "trend": ema(closes, s.ema_trend), "rsi": rsi(closes, s.rsi_period),
                "atr": atr(candles, s.atr_period)}

    def evaluate(self, candles: Sequence[Candle], in_position: bool) -> Signal:
        """Son KAPANMIŞ mum üzerinden karar verir."""
        if len(candles) < self.warmup:
            return Signal("hold", candles[-1].close if candles else 0.0, reason="yetersiz veri")
        return self.at(self.prepare(candles), len(candles) - 1, in_position)

    def at(self, d: dict, i: int, in_position: bool) -> Signal:  # pragma: no cover
        raise NotImplementedError


class TrendStrategy(BaseStrategy):
    def prepare(self, candles):
        d = super().prepare(candles)
        d["fast"], d["slow"] = ema(d["close"], self.s.ema_fast), ema(d["close"], self.s.ema_slow)
        return d

    def at(self, d, i, in_position):
        s = self.s
        price = d["close"][i]
        fast, slow = d["fast"], d["slow"]
        if i < 1 or None in (fast[i], slow[i], fast[i - 1], slow[i - 1], d["trend"][i], d["rsi"][i], d["atr"][i]):
            return Signal("hold", price, reason="yetersiz veri")
        crossed_up = fast[i - 1] <= slow[i - 1] and fast[i] > slow[i]
        crossed_down = fast[i - 1] >= slow[i - 1] and fast[i] < slow[i]
        if in_position:
            return Signal("sell", price, reason="EMA aşağı kesişim") if crossed_down else Signal("hold", price)
        if crossed_up and price > d["trend"][i] and d["rsi"][i] < s.rsi_max_entry:
            return self._buy(price, d["atr"][i], f"trend: EMA yukarı kesişim, RSI {d['rsi'][i]:.0f}")
        return Signal("hold", price)


class MeanReversionStrategy(BaseStrategy):
    def prepare(self, candles):
        d = super().prepare(candles)
        d["mid"], _, d["lower"] = bollinger(d["close"], self.s.bb_period, self.s.bb_k)
        return d

    def at(self, d, i, in_position):
        s = self.s
        price = d["close"][i]
        mid, lower, trend, r, a = d["mid"][i], d["lower"][i], d["trend"][i], d["rsi"][i], d["atr"][i]
        if None in (mid, lower, trend, r, a):
            return Signal("hold", price, reason="yetersiz veri")
        if in_position:
            return Signal("sell", price, reason="orta banda döndü") if price >= mid else Signal("hold", price)
        # Sert çöküşte bıçak yakalamamak için fiyat uzun vadeli trendin çok altına inmemiş olmalı
        if price < lower and r < s.rsi_low and price > trend * 0.9:
            return self._buy(price, a, f"dipten dönüş: alt bant altı, RSI {r:.0f}")
        return Signal("hold", price)


class BreakoutStrategy(BaseStrategy):
    def at(self, d, i, in_position):
        s = self.s
        price = d["close"][i]
        trend, r, a = d["trend"][i], d["rsi"][i], d["atr"][i]
        if None in (trend, r, a):
            return Signal("hold", price, reason="yetersiz veri")
        if in_position:
            n = max(2, s.donchian // 2)
            exit_level = min(d["low"][max(0, i - n):i])
            return Signal("sell", price, reason="kırılım bozuldu") if price < exit_level else Signal("hold", price)
        if price > max(d["high"][max(0, i - s.donchian):i]) and price > trend and r < s.rsi_max_entry:
            return self._buy(price, a, f"kırılım: {s.donchian} mumun zirvesi aşıldı")
        return Signal("hold", price)


class RegimeStrategy(BaseStrategy):
    """Uzun vadeli rejim takibi: fiyat trend EMA'sının üstündeyken pozisyonda kal, altına inince nakde geç.

    5 yıllık testte en iyi sonucu veren yaklaşım: yükseliş dönemlerinin çoğunu yakalar,
    büyük düşüşlerde nakitte bekler. İşlem sayısı az olduğu için komisyon yükü düşüktür.
    """

    @property
    def lengths(self) -> tuple[int, ...]:
        try:
            ls = tuple(sorted({int(x) for x in str(self.s.regime_lengths).split(",") if x.strip()}))
        except ValueError:
            ls = ()
        return ls or (50, 100, 150, 200)

    @property
    def warmup(self) -> int:
        return max(self.lengths) + 2 if self.s.regime_ensemble else super().warmup

    def prepare(self, candles):
        d = super().prepare(candles)
        if self.s.regime_ensemble:
            d["ens"] = [ema(d["close"], n) for n in self.lengths]
        return d

    def at(self, d, i, in_position):
        s = self.s
        price = d["close"][i]
        trend, a = d["trend"][i], d["atr"][i]
        if s.regime_ensemble:
            emas = [e[i] for e in d["ens"]]
            if None in emas or a is None:
                return Signal("hold", price, reason="yetersiz veri")
            votes, n = sum(price > e for e in emas), len(emas)
            if in_position:
                if votes <= s.regime_sell_votes:
                    return Signal("sell", price, reason=f"rejim bozuldu: {n} trendden {votes} tanesi yukarı")
                return Signal("hold", price)
            if votes >= s.regime_buy_votes:
                return dataclasses.replace(self._buy(price, a, f"rejim: {n} trendden {votes} tanesi yukarı"), atr=a)
            return Signal("hold", price)
        if None in (trend, a) or i < 1 or d["trend"][i - 1] is None:
            return Signal("hold", price, reason="yetersiz veri")
        band = s.regime_band
        if in_position:
            if price < trend * (1 - band):
                return Signal("sell", price, reason="rejim bozuldu: fiyat trendin altına indi")
            return Signal("hold", price)
        if price > trend * (1 + band):
            return self._buy(price, a, "rejim: fiyat uzun vadeli trendin üstünde")
        return Signal("hold", price)


class RandomStrategy(BaseStrategy):
    """Zar atan bot: hiçbir şey bilmeden al-sat yapar. Onu geçemeyen strateji bir şey bilmiyor demektir.

    Zar mumdan ve tohumdan türetilir; aynı veride her seferinde aynı sonucu verir.
    """

    def prepare(self, candles):
        d = super().prepare(candles)
        d["dice"] = [zlib.crc32(f"{self.s.random_seed}:{c.open_time}:{c.close}".encode()) / 2**32 for c in candles]
        return d

    def at(self, d, i, in_position):
        price, a, x = d["close"][i], d["atr"][i], d["dice"][i]
        if a is None:
            return Signal("hold", price, reason="yetersiz veri")
        if in_position:
            return Signal("sell", price, reason="zar: sat") if x > 0.93 else Signal("hold", price)
        return self._buy(price, a, "zar: al") if x < 0.05 else Signal("hold", price)


def make_strategy(settings: Settings) -> BaseStrategy:
    return {"meanrev": MeanReversionStrategy, "breakout": BreakoutStrategy, "regime": RegimeStrategy,
            "random": RandomStrategy}.get(
        settings.strategy_name, TrendStrategy)(settings)
