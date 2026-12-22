"""İşlem motoru: strateji + risk + broker. Backtest ve canlı/paper döngüsü aynı motoru kullanır."""

from __future__ import annotations

import collections
import logging
from typing import Callable, Sequence

from .config import Settings
from .models import Candle, Position, Trade
from .risk import RiskManager
from .indicators import atr
from .strategy import make_strategy

log = logging.getLogger("moneyprint")

CASH_SYMBOL = "USDT_TRY"  # boştaki TL'nin park edildiği parite (TL'nin değer kaybına karşı)


class Engine:
    def __init__(self, settings: Settings, broker, notify: Callable[[str], None] | None = None,
                 sentiment: Callable[[str], float] | None = None,
                 on_event: Callable[[str, dict], None] | None = None):
        self.s = settings
        self.broker = broker
        self.strategy = make_strategy(settings)
        self.risk = RiskManager(settings)
        self.atr_cache: dict | None = None  # geçmiş denemeler aynı mumların ATR'sini paylaşır
        self.positions: dict[str, Position] = {}
        self.trades: list[Trade] = []
        self.last_prices: dict[str, float] = {}
        self.notify = notify or (lambda msg: None)
        # Haber skoru (-1 olumsuz ... +1 olumlu). None ise haber filtresi kapalı.
        self.sentiment = sentiment
        self.on_event = on_event or (lambda kind, data: None)
        self.equity_curve: list[tuple[int, float]] = []
        # Korumalar
        self.last_exit: dict[str, int] = {}  # sembol -> son satış zamanı (ms)
        self.stop_times: list[int] = []  # stop-loss zamanları (ms)
        self.paused_until = 0  # ms; bu zamana kadar yeni alış yok
        self.pause_reason = ""
        self.killed = False  # büyük zararda kilit; elle açılır
        self.killed_at = 0
        self.candle_ms = 3_600_000
        self._dd_window: collections.deque = collections.deque()  # (ts, equity) düşüş freni penceresi
        self.buy_reasons: dict[tuple[str, int], str] = {}  # (sembol, açılış) -> alış nedeni, işlem günlüğü için
        self.usdt_qty = 0.0  # boştaki nakdin USDT olarak tutulan kısmı

    def equity(self, cash: float | None = None) -> float:
        cash = self.broker.cash if cash is None else cash
        value = sum(p.qty * self.last_prices.get(sym, p.entry_price) for sym, p in self.positions.items())
        return cash + value + self.usdt_value()

    # --- boştaki nakit USDT'de -------------------------------------------------------
    def usdt_value(self) -> float:
        return self.usdt_qty * self.last_prices.get(CASH_SYMBOL, 0.0) if self.usdt_qty > 0 else 0.0

    def on_cash_price(self, ts: int, price: float) -> None:
        """USDT/TRY fiyatı geldi: ayar açıksa boştaki TL'yi USDT'ye çevir, kapalıysa geri TL'ye."""
        if price <= 0:
            return
        self.last_prices[CASH_SYMBOL] = price
        if not self.s.cash_usdt:
            if self.usdt_qty > 0:
                self.unpark_cash(float("inf"))
            return
        cash = self.broker.cash
        # çok küçük tutarlar için komisyon ödemeye değmez; %1 TL tampon kalır
        idle = cash - 0.01 * self.equity(cash)
        if idle > max(50.0, 0.02 * self.equity(cash)):
            qty = idle * 0.995 / (1 + self.s.fee_rate) / price
            fill = self.broker.buy(CASH_SYMBOL, qty, price)
            if fill is not None:
                self.usdt_qty += fill.qty

    def unpark_cash(self, need_tl: float) -> None:
        """Alış için gereken TL'yi USDT satarak hazırlar (hepsi için need_tl=inf)."""
        price = self.last_prices.get(CASH_SYMBOL, 0.0)
        if self.usdt_qty <= 0 or price <= 0 or need_tl <= 0:
            return
        qty = min(self.usdt_qty, need_tl / (price * (1 - self.s.fee_rate) * 0.995))
        if self.usdt_qty - qty < 1e-6 or (self.usdt_qty - qty) * price < 10:
            qty = self.usdt_qty  # küçük kırıntı bırakma
        self.broker.sell(CASH_SYMBOL, qty, price)
        self.usdt_qty -= qty

    def _close(self, symbol: str, price: float, ts: int, reason: str) -> None:
        pos = self.positions.pop(symbol)
        fill = self.broker.sell(symbol, pos.qty, price)
        self.last_exit[symbol] = ts
        if reason == "stop-loss":
            self.stop_times.append(ts)
        pnl = fill.quote - pos.cost
        trade = Trade(symbol, pos.qty, pos.entry_price, fill.price, pos.opened_at, ts, pnl, reason)
        self.trades.append(trade)
        self.on_event("trade", {"symbol": symbol, "side": "sell", "price": fill.price, "qty": pos.qty,
                                "signal_price": price,
                                "pnl": pnl, "reason": reason, "ts": ts})
        sign = "🟢" if pnl >= 0 else "🔴"
        self.notify(f"{sign} SAT {symbol} @ {fill.price:,.2f} | {reason} | K/Z: {pnl:+,.2f}")

    def on_candles(self, symbol: str, candles: Sequence[Candle], signal=None) -> None:
        """Bir sembol için en son KAPANMIŞ mum listesiyle çağrılır.

        signal verilirse strateji tekrar hesaplanmaz (backtest hızlandırması).
        """
        if not candles:
            return
        last = candles[-1]
        self.candle_ms = max(last.close_time - last.open_time + 1, 60_000)
        self.last_prices[symbol] = last.close
        cash = self.broker.cash  # canlıda tek API çağrısı
        eq = self.equity(cash)
        self.risk.update_day(eq, last.close_time)
        if not self.equity_curve or self.equity_curve[-1][0] != last.close_time:
            self.equity_curve.append((last.close_time, eq))
            self._dd_window.append((last.close_time, eq))

        self._check_protections(eq, last.close_time)

        pos = self.positions.get(symbol)
        if pos:
            # İz süren stop: önceki mumların zirvesine göre stop yukarı çekilir (asla aşağı inmez)
            if self.s.trailing_atr > 0 and len(candles) > self.s.atr_period + 1:
                k = (symbol, candles[-2].close_time, len(candles) > self.s.atr_period * 3 + 1)
                a = self.atr_cache.get(k) if self.atr_cache is not None else None
                if a is None:
                    a = atr(candles[-(self.s.atr_period * 3 + 2):-1], self.s.atr_period)[-1]
                    if self.atr_cache is not None:
                        self.atr_cache[k] = a
                if a:
                    trail = candles[-2].high - self.s.trailing_atr * a
                    if trail > pos.stop_price and trail > pos.entry_price:
                        pos.stop_price = trail
            # Stop ve kâr al: mumun düşük/yüksek değerine göre (stop önce, temkinli varsayım)
            if last.low <= pos.stop_price:
                self._close(symbol, min(pos.stop_price, last.open), last.close_time, "stop-loss")
                return
            if last.high >= pos.take_profit:
                self._close(symbol, max(pos.take_profit, last.open), last.close_time, "kâr al")
                return

        if signal is None:
            signal = self.strategy.evaluate(candles, in_position=pos is not None)
        elif callable(signal):
            signal = signal(pos is not None)
        if signal.action == "sell" and pos:
            self._close(symbol, signal.price, last.close_time, signal.reason)
        elif signal.action == "buy" and not pos:
            blocked = self._entry_block(symbol, last.close_time)
            if blocked:
                log.info("%s alış sinyali atlandı: %s", symbol, blocked)
                self.on_event("skip", {"symbol": symbol, "reason": blocked, "ts": last.close_time})
                return
            if self.sentiment is not None:
                score = self.sentiment(symbol)
                if score < self.s.news_min_score:
                    log.info("%s alış sinyali haber skoru yüzünden atlandı (%.2f)", symbol, score)
                    self.on_event("skip", {"symbol": symbol, "reason": f"olumsuz haber ({score:+.2f})",
                                           "ts": last.close_time})
                    return
            ok, why = self.risk.can_open(len(self.positions))
            if not ok:
                log.info("%s alış sinyali atlandı: %s", symbol, why)
                return
            usable = cash + self.usdt_value() * (1 - self.s.fee_rate) * 0.995
            qty = self.risk.position_size(self.equity(cash), usable, signal.price, signal.stop_price,
                                          atr=getattr(signal, "atr", 0.0))
            if qty <= 0:
                return
            need = qty * signal.price * (1 + self.s.fee_rate) * 1.002
            if need > cash and self.usdt_qty > 0:
                self.unpark_cash(need - cash)
            fill = self.broker.buy(symbol, qty, signal.price)
            if fill is None:
                return
            self.positions[symbol] = Position(symbol, fill.qty, fill.price, signal.stop_price,
                                              signal.take_profit, last.close_time, fill.quote)
            self.buy_reasons[(symbol, last.close_time)] = signal.reason
            self.on_event("trade", {"symbol": symbol, "side": "buy", "price": fill.price, "qty": fill.qty,
                                    "signal_price": signal.price,
                                    "pnl": 0.0, "reason": signal.reason, "ts": last.close_time})
            self.notify(
                f"🔵 AL {symbol} @ {fill.price:,.2f} | adet {fill.qty:.6f} | stop {signal.stop_price:,.2f}"
                f" | hedef {signal.take_profit:,.2f} | {signal.reason}"
            )

    def mark(self, ts: int) -> None:
        """Bu mumda hiçbir coin işlenmediyse değer eğrisine yine de bir nokta koyar."""
        if not self.equity_curve or self.equity_curve[-1][0] != ts:
            eq = self.equity()
            self.equity_curve.append((ts, eq))
            self._dd_window.append((ts, eq))
            self._check_protections(eq, ts)

    # --- korumalar ---------------------------------------------------------------
    def _check_protections(self, equity: float, now: int) -> None:
        s = self.s
        budget = s.initial_capital
        if not self.killed and budget > 0 and s.kill_drawdown > 0 and equity <= budget * (1 - s.kill_drawdown):
            self.killed = True
            self.killed_at = now
            self.notify(f"🛑 Acil kilit: değer bütçenin %{s.kill_drawdown * 100:.0f} altına indi. "
                        "Bot yeni işlem açmıyor, ayarlardan kilidi açman gerekiyor.")
        lookback = s.stoploss_guard_lookback * self.candle_ms
        self.stop_times = [t for t in self.stop_times if now - t <= lookback]
        if s.stoploss_guard_count > 0 and len(self.stop_times) >= s.stoploss_guard_count and now >= self.paused_until:
            self._pause(now, f"son {s.stoploss_guard_lookback} mumda {len(self.stop_times)} stop oldu")
            self.stop_times.clear()
        if s.max_dd_pct > 0 and now >= self.paused_until:
            horizon = s.max_dd_lookback * self.candle_ms
            while self._dd_window and now - self._dd_window[0][0] > horizon:
                self._dd_window.popleft()
            if self._dd_window:
                peak = max(v for _, v in self._dd_window)
                if peak > 0 and (peak - equity) / peak >= s.max_dd_pct:
                    self._pause(now, f"son {s.max_dd_lookback} mumda %{(peak - equity) / peak * 100:.1f} düşüş")

    def _pause(self, now: int, reason: str) -> None:
        self.paused_until = now + self.s.guard_pause_candles * self.candle_ms
        self.pause_reason = reason
        self.notify(f"⏸️ Koruma devrede: {reason}. {self.s.guard_pause_candles} mum boyunca yeni alış yok.")

    def _entry_block(self, symbol: str, now: int) -> str:
        if self.killed:
            return "acil kilit açık"
        if now < self.paused_until:
            return f"koruma molası ({self.pause_reason})"
        last = self.last_exit.get(symbol)
        if last is not None and now - last < self.s.cooldown_candles * self.candle_ms:
            return "satış sonrası bekleme süresi"
        return ""

    def protection_state(self) -> dict:
        return {"killed": self.killed, "paused_until": self.paused_until, "pause_reason": self.pause_reason,
                "last_exit": dict(self.last_exit), "stop_times": list(self.stop_times)}

    def load_protection_state(self, d: dict) -> None:
        self.killed = bool(d.get("killed", False))
        self.paused_until = int(d.get("paused_until", 0))
        self.pause_reason = d.get("pause_reason", "")
        self.last_exit = {k: int(v) for k, v in d.get("last_exit", {}).items()}
        self.stop_times = [int(t) for t in d.get("stop_times", [])]

    def max_drawdown(self) -> float:
        """En büyük tepe-dip düşüşü (0.12 = %12)."""
        peak, mdd = 0.0, 0.0
        for _, v in self.equity_curve:
            peak = max(peak, v)
            if peak > 0:
                mdd = max(mdd, (peak - v) / peak)
        return mdd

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
            "max_dusus_yuzde": self.max_drawdown() * 100,
        }
