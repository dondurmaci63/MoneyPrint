"""Supertrend ve 5 dakikalık mumlardan büyük mum üretimi. Yalnız kapanmış mum verilmelidir."""

from __future__ import annotations

from typing import Sequence

from ..models import Candle

BES_DK_MS = 5 * 60_000


def supertrend(mumlar: Sequence[Candle], n: int = 10, m: float = 3.0) -> list[bool]:
    """Her mum için Supertrend yönü: True = yeşil."""
    yesil: list[bool] = []
    atr = ust = alt = onceki = 0.0
    for i, c in enumerate(mumlar):
        pc = onceki if i else c.close
        tr = max(c.high - c.low, abs(c.high - pc), abs(c.low - pc))
        atr = atr + (tr - atr) / n if i else tr
        orta = (c.high + c.low) / 2
        u, a = orta + m * atr, orta - m * atr
        if not i:
            yesil.append(True)
        else:
            yon = True if c.close > ust else False if c.close < alt else yesil[-1]
            if pc <= ust:
                u = min(u, ust)
            if pc >= alt:
                a = max(a, alt)
            yesil.append(yon)
        ust, alt, onceki = u, a, c.close
    return yesil


def birlestir(mumlar: Sequence[Candle], dakika: int) -> list[Candle]:
    """5 dakikalık mumları `dakika`lık mumlara çevirir; tamamlanmamış son dilim atılır."""
    ms = dakika * 60_000
    out: list[Candle] = []
    for c in mumlar:
        bas = c.open_time - c.open_time % ms
        if out and out[-1].open_time == bas:
            b = out[-1]
            b.high, b.low, b.close = max(b.high, c.high), min(b.low, c.low), c.close
            b.volume += c.volume
        else:
            out.append(Candle(bas, c.open, c.high, c.low, c.close, c.volume, bas + ms - 1))
    if out and mumlar[-1].open_time + BES_DK_MS < out[-1].open_time + ms:
        out.pop()
    return out
