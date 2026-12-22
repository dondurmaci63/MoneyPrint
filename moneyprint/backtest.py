"""Geçmiş veriyle test. Veri CSV'den ya da Binance TR'den gelir."""

from __future__ import annotations

import csv
from typing import Sequence

from .broker import PaperBroker
from .config import Settings
from .engine import CASH_SYMBOL, Engine
from .models import Candle


def load_csv(path: str) -> list[Candle]:
    """Sütunlar: open_time,open,high,low,close,volume,close_time"""
    with open(path, newline="") as f:
        return [
            Candle(int(r["open_time"]), float(r["open"]), float(r["high"]), float(r["low"]),
                   float(r["close"]), float(r["volume"]), int(r["close_time"]))
            for r in csv.DictReader(f)
        ]


def save_csv(path: str, candles: Sequence[Candle]) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["open_time", "open", "high", "low", "close", "volume", "close_time"])
        for c in candles:
            w.writerow([c.open_time, c.open, c.high, c.low, c.close, c.volume, c.close_time])


def fetch_history(client, symbol: str, interval: str, total: int) -> list[Candle]:
    """Geriye doğru sayfalayarak `total` kadar mum çeker."""
    out: list[Candle] = []
    end_time = None
    while len(out) < total:
        batch = client.klines(symbol, interval, limit=min(1000, total - len(out)), end_time=end_time)
        if not batch:
            break
        out = batch + out
        end_time = batch[0].open_time - 1
        if len(batch) < 1000:
            break
    return out[-total:]


def _hold(price: float):
    from .strategy import Signal

    return Signal("hold", price)


def run_backtest(settings: Settings, data: dict[str, Sequence[Candle]], start_ts: int = 0,
                 sentiment=None, *, end_ts: int | None = None, slippage: float = 0.0005, allow=None,
                 prepare=None, close_end: bool = True, delist_ms: int = 0,
                 atr_cache: dict | None = None, strategy=None, check=None) -> Engine:
    """Tüm semboller zaman sırasına göre birlikte oynatılır.

    start_ts verilirse bu zamandan önceki mumlar sadece göstergelerin ısınması için kullanılır,
    işlem açılmaz (ileriye dönük test için).

    end_ts: bu zamandan sonraki mumlar hiç oynatılmaz. allow(sembol, ts): False ise yeni alış yok (satış serbest).
    prepare(strateji, sembol, mumlar): göstergeleri önbellekten vermek için. close_end=False açık pozisyonları
    açık bırakır (canlı lig). delist_ms>0: verisi bu kadar erken biten coin son mumunda satılır.
    check=(ts, fonksiyon): o ana gelince bir kez sorulur, True dönerse test yarıda kesilir (umutsuz ayara vakit harcanmaz).
    """
    broker = PaperBroker(settings.initial_capital, settings.fee_rate, slippage)
    engine = Engine(settings, broker, sentiment=sentiment)
    engine.atr_cache = atr_cache
    if strategy is not None:  # öğrenme modunun kendi kurduğu yöntemler
        engine.strategy = strategy(settings)
    timeline = sorted({c.close_time for candles in data.values() for c in candles
                       if c.close_time >= start_ts and (end_ts is None or c.close_time <= end_ts)})
    cash_prices = {c.close_time: c.close for c in data.get(CASH_SYMBOL, [])} if settings.cash_usdt else {}
    data = {k: v for k, v in data.items() if k != CASH_SYMBOL}
    index = {sym: 0 for sym in data}
    # Göstergeler her sembol için tüm seride bir kez hesaplanır (çok daha hızlı)
    prepared = {sym: prepare(engine.strategy, sym, candles) if prepare else engine.strategy.prepare(candles)
                for sym, candles in data.items()}

    def decide(sym, d, j, ts, in_pos):
        if not in_pos and allow is not None and not allow(sym, ts):
            return _hold(d["close"][j])
        return engine.strategy.at(d, j, in_pos)

    warm = engine.strategy.warmup
    for ts in timeline:
        if check and ts > check[0]:
            if check[1](engine):
                return engine
            check = None
        if ts in cash_prices:
            engine.on_cash_price(ts, cash_prices[ts])
        for sym, candles in data.items():
            i = index[sym]
            if i == 0:
                # ısınma bölgesini atla
                while i < len(candles) and candles[i].close_time < ts:
                    i += 1
            while i < len(candles) and candles[i].close_time <= ts:
                i += 1
            if i != index[sym]:
                index[sym] = i
                j = i - 1
                if j + 1 < warm:
                    window = candles[: j + 1]
                    engine.on_candles(sym, window, signal=lambda _p: _hold(candles[j].close))
                    continue
                d = prepared[sym]
                if allow is not None and sym not in engine.positions and not allow(sym, ts):
                    engine.last_prices[sym] = candles[j].close  # listede olmayan coin: hızlı geç
                    continue
                window = candles[max(0, j - 60): j + 1]
                engine.on_candles(sym, window, signal=lambda in_pos, sym=sym, d=d, j=j, ts=ts: decide(sym, d, j, ts, in_pos))
                if delist_ms and i == len(candles) and sym in engine.positions and timeline[-1] - ts > delist_ms:
                    engine._close(sym, candles[j].close, candles[j].close_time, "listeden kalktı")
        if allow is not None:
            engine.mark(ts)
    if not close_end:
        if timeline:
            engine.equity_curve.append((timeline[-1], engine.equity()))
        return engine
    # açık pozisyonları son fiyattan kapat
    for sym in list(engine.positions):
        last = data[sym][index[sym] - 1]
        engine._close(sym, last.close, last.close_time, "test sonu")
    if engine.usdt_qty > 0:
        engine.unpark_cash(float("inf"))
    if timeline:
        engine.equity_curve.append((timeline[-1], engine.broker.cash))
    return engine
