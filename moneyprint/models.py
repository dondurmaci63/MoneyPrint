from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)  # yüz binlerce mum bellekte tutulur
class Candle:
    open_time: int  # ms
    open: float
    high: float
    low: float
    close: float
    volume: float
    close_time: int  # ms


@dataclass
class Position:
    symbol: str
    qty: float
    entry_price: float
    stop_price: float
    take_profit: float
    opened_at: int
    cost: float  # komisyon dahil ödenen tutar


@dataclass
class Trade:
    symbol: str
    qty: float
    entry_price: float
    exit_price: float
    opened_at: int
    closed_at: int
    pnl: float  # komisyonlar düşülmüş net kâr/zarar
    reason: str
