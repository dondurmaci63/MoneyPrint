"""İşlem motoru: strateji + risk + broker. Backtest ve canlı/paper döngüsü aynı motoru kullanır."""

from __future__ import annotations

import logging
from typing import Callable, Sequence

from .config import Settings
from .models import Candle, Position, Trade
from .risk import RiskManager
from .strategy import TrendStrategy

log = logging.getLogger("moneyprint")


class Engine:
    def __init__(self, settings: Settings, broker, notify: Callable[[str], None] | None = None):
        self.s = settings
        self.broker = broker
        self.strategy = TrendStrategy(settings)
        self.risk = RiskManager(settings)
        self.positions: dict[str, Position] = {}
        self.trades: list[Trade] = []
        self.last_prices: dict[str, float] = {}
        self.notify = notify or (lambda msg: None)

    def equity(self, cash: float | None = None) -> float:
        cash = self.broker.cash if cash is None else cash
        value = sum(p.qty * self.last_prices.get(sym, p.entry_price) for sym, p in self.positions.items())
        return cash + value

    def _close(self, symbol: str, price: float, ts: int, reason: str) -> None:
        pos = self.positions.pop(symbol)
        fill = self.broker.sell(symbol, pos.qty, price)
        pnl = fill.quote - pos.cost
        trade = Trade(symbol, pos.qty, pos.entry_price, fill.price, pos.opened_at, ts, pnl, reason)
        self.trades.append(trade)
        sign = "🟢" if pnl >= 0 else "🔴"
        self.notify(f"{sign} SAT {symbol} @ {fill.price:,.2f} | {reason} | K/Z: {pnl:+,.2f}")

    def on_candles(self, symbol: str, candles: Sequence[Candle]) -> None:
        """Bir sembol için en son KAPANMIŞ mum listesiyle çağrılır."""
        if not candles:
            return
        last = candles[-1]
        self.last_prices[symbol] = last.close
        cash = self.broker.cash  # canlıda tek API çağrısı
        self.risk.update_day(self.equity(cash), last.close_time)

        pos = self.positions.get(symbol)
        if pos:
            # Stop ve kâr al: mumun düşük/yüksek değerine göre (stop önce, temkinli varsayım)
            if last.low <= pos.stop_price:
                self._close(symbol, min(pos.stop_price, last.open), last.close_time, "stop-loss")
                return
            if last.high >= pos.take_profit:
                self._close(symbol, max(pos.take_profit, last.open), last.close_time, "kâr al")
                return

        signal = self.strategy.evaluate(candles, in_position=pos is not None)
        if signal.action == "sell" and pos:
            self._close(symbol, signal.price, last.close_time, signal.reason)
        elif signal.action == "buy" and not pos:
            ok, why = self.risk.can_open(len(self.positions))
            if not ok:
                log.info("%s alış sinyali atlandı: %s", symbol, why)
                return
            qty = self.risk.position_size(self.equity(cash), cash, signal.price, signal.stop_price)
            if qty <= 0:
                return
            fill = self.broker.buy(symbol, qty, signal.price)
            if fill is None:
                return
            self.positions[symbol] = Position(symbol, fill.qty, fill.price, signal.stop_price,
                                              signal.take_profit, last.close_time, fill.quote)
            self.notify(
                f"🔵 AL {symbol} @ {fill.price:,.2f} | adet {fill.qty:.6f} | stop {signal.stop_price:,.2f}"
                f" | hedef {signal.take_profit:,.2f} | {signal.reason}"
            )

    def summary(self) -> dict[str, float]:
        eq = self.equity()
        wins = [t for t in self.trades if t.pnl > 0]
        return {
            "baslangic": self.s.initial_capital,
            "son_deger": eq,
            "getiri_yuzde": (eq / self.s.initial_capital - 1) * 100 if self.s.initial_capital else 0.0,
            "islem_sayisi": len(self.trades),
            "kazanma_orani": (len(wins) / len(self.trades) * 100) if self.trades else 0.0,
            "kenara_ayrilan_kar": self.risk.reserved_profit(eq),
        }
