"""Teknik göstergeler. Yeterli veri yoksa ilgili değer None olur."""

from __future__ import annotations

from typing import Sequence

from .models import Candle


def ema(values: Sequence[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    k = 2 / (period + 1)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def rsi(values: Sequence[float], period: int = 14) -> list[float | None]:
    """Wilder RSI."""
    out: list[float | None] = [None] * len(values)
    if len(values) <= period:
        return out
    gains = losses = 0.0
    for i in range(1, period + 1):
        diff = values[i] - values[i - 1]
        gains += max(diff, 0.0)
        losses += max(-diff, 0.0)
    avg_gain, avg_loss = gains / period, losses / period

    def _calc(g: float, l: float) -> float:
        if l == 0:
            return 100.0 if g > 0 else 50.0
        return 100 - 100 / (1 + g / l)

    out[period] = _calc(avg_gain, avg_loss)
    for i in range(period + 1, len(values)):
        diff = values[i] - values[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(diff, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-diff, 0.0)) / period
        out[i] = _calc(avg_gain, avg_loss)
    return out


def atr(candles: Sequence[Candle], period: int = 14) -> list[float | None]:
    """Wilder ATR."""
    out: list[float | None] = [None] * len(candles)
    if len(candles) <= period:
        return out
    trs = [candles[0].high - candles[0].low]
    for i in range(1, len(candles)):
        c, p = candles[i], candles[i - 1]
        trs.append(max(c.high - c.low, abs(c.high - p.close), abs(c.low - p.close)))
    prev = sum(trs[1 : period + 1]) / period
    out[period] = prev
    for i in range(period + 1, len(candles)):
        prev = (prev * (period - 1) + trs[i]) / period
        out[i] = prev
    return out


def sma(values: Sequence[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    total = sum(values[:period])
    out[period - 1] = total / period
    for i in range(period, len(values)):
        total += values[i] - values[i - period]
        out[i] = total / period
    return out


def bollinger(values: Sequence[float], period: int = 20, k: float = 2.0):
    """(orta, üst, alt) bant listeleri. Kayan toplamlarla O(n)."""
    n = len(values)
    mid: list[float | None] = [None] * n
    upper: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n
    if period <= 0 or n < period:
        return mid, upper, lower
    s1 = sum(values[:period])
    s2 = sum(v * v for v in values[:period])
    for i in range(period - 1, n):
        if i >= period:
            old, new = values[i - period], values[i]
            s1 += new - old
            s2 += new * new - old * old
        m = s1 / period
        var = max(s2 / period - m * m, 0.0)
        sd = var ** 0.5
        mid[i], upper[i], lower[i] = m, m + k * sd, m - k * sd
    return mid, upper, lower


def highest(values: Sequence[float], period: int, end: int) -> float:
    """values[end-period:end] içindeki en yüksek (son mum hariç kullanmak için end=i)."""
    return max(values[max(0, end - period) : end])


def lowest(values: Sequence[float], period: int, end: int) -> float:
    return min(values[max(0, end - period) : end])
