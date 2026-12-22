"""Risk yöneticisi ve kazancı yeniden yatırma hesabı."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .config import Settings


@dataclass
class RiskState:
    day: str = ""
    day_start_equity: float = 0.0
    halted: bool = False


class RiskManager:
    def __init__(self, settings: Settings):
        self.s = settings
        self.state = RiskState()
        self._day_no, self._day = -1, ""

    # --- Kazancı yeniden yatırma -------------------------------------------
    def trading_capital(self, equity: float) -> float:
        """İşlemde kullanılacak sermaye.

        Kârın sadece `reinvest_ratio` kadarı işleme geri girer, kalanı kenarda
        durur. Zararda ise sermaye doğal olarak küçülür (zarar telafi edilmez).
        """
        base = self.s.initial_capital
        profit = equity - base
        if profit <= 0:
            return max(equity, 0.0)
        return base + profit * self.s.reinvest_ratio

    def reserved_profit(self, equity: float) -> float:
        """Kenara ayrılan (tekrar işleme sokulmayan) kâr."""
        return max(equity - self.trading_capital(equity), 0.0)

    # --- Pozisyon boyutu ---------------------------------------------------
    def _spendable(self, cash: float) -> float:
        """Komisyon ve piyasa emrindeki kayma için %0.5 pay bırakır; yoksa son alım nakit
        yetmediği için reddedilir (5 yıllık testte tüm parayla girildiğinde alımların bir kısmı kaçıyordu)."""
        return max(cash, 0.0) * 0.995 / (1 + self.s.fee_rate)

    def position_size(self, equity: float, cash: float, price: float, stop_price: float,
                      atr: float = 0.0) -> float:
        """Alınacak miktar (coin adedi). 0 dönerse işlem yapılmaz."""
        if price <= 0 or stop_price <= 0 or stop_price >= price:
            return 0.0
        capital = self.trading_capital(equity)
        if self.s.sizing == "allocation" or self.s.strategy_name == "regime":
            value = capital * self.s.max_position_pct * max(self.s.risk_multiplier, 0.0)
            if self.s.vol_target > 0 and atr > 0:
                # sakin coine biraz daha, çok oynak coine daha az para (0.5x - 1.5x)
                value *= min(max(self.s.vol_target / (atr / price), 0.5), 1.5)
            value = min(value, self._spendable(cash))
            if self.s.max_order_value > 0:
                value = min(value, self.s.max_order_value)
            return max(value / price, 0.0)
        risk_amount = capital * self.s.risk_per_trade * max(self.s.risk_multiplier, 0.0)
        qty = risk_amount / (price - stop_price)
        max_value = min(capital * self.s.max_position_pct, self._spendable(cash))
        if self.s.max_order_value > 0:
            max_value = min(max_value, self.s.max_order_value)
        if qty * price > max_value:
            qty = max_value / price
        return max(qty, 0.0)

    # --- Günlük zarar limiti -----------------------------------------------
    def update_day(self, equity: float, now_ms: int) -> None:
        if now_ms // 86_400_000 != self._day_no:
            self._day_no = now_ms // 86_400_000
            self._day = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        day = self._day
        if day != self.state.day:
            self.state = RiskState(day=day, day_start_equity=equity, halted=False)
        elif self.state.day_start_equity > 0:
            loss = (self.state.day_start_equity - equity) / self.state.day_start_equity
            if loss >= self.s.daily_loss_limit:
                self.state.halted = True

    def can_open(self, open_positions: int) -> tuple[bool, str]:
        if self.state.halted:
            return False, "günlük zarar limiti doldu, bot yarına kadar yeni işlem açmıyor"
        if open_positions >= self.s.max_open_positions:
            return False, "en fazla açık pozisyon sayısına ulaşıldı"
        return True, ""
