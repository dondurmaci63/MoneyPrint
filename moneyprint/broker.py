"""Emir uygulayıcılar: PaperBroker (sahte para) ve LiveBroker (Binance TR)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .exchange import BinanceTRClient, BinanceTRError

log = logging.getLogger("moneyprint")


@dataclass(frozen=True)
class Fill:
    qty: float
    price: float
    quote: float  # alımda ödenen, satımda alınan tutar (komisyon dahil/düşülmüş)


class PaperBroker:
    """Gerçek emir göndermez; komisyon ve kaymayı (slippage) simüle eder."""

    def __init__(self, cash: float, fee_rate: float = 0.001, slippage: float = 0.0005):
        self.cash = cash
        self.fee_rate = fee_rate
        self.slippage = slippage

    def buy(self, symbol: str, qty: float, price: float) -> Fill | None:
        px = price * (1 + self.slippage)
        cost = qty * px * (1 + self.fee_rate)
        if qty <= 0 or cost > self.cash + 1e-9:
            return None
        self.cash -= cost
        return Fill(qty, px, cost)

    def sell(self, symbol: str, qty: float, price: float) -> Fill:
        px = price * (1 - self.slippage)
        proceeds = qty * px * (1 - self.fee_rate)
        self.cash += proceeds
        return Fill(qty, px, proceeds)


class LiveBroker:
    """Binance TR'de gerçek piyasa emri verir. Sadece MODE=live ve LIVE_CONFIRM=EVET iken kullanılır."""

    def __init__(self, client: BinanceTRClient, budget: float, quote_asset: str = "TRY",
                 fee_rate: float = 0.001):
        self.client = client
        self.ledger = budget  # botun kendi bütçesi: hesaptaki paranın tamamına dokunmaz
        self.quote_asset = quote_asset
        self.fee_rate = fee_rate

    @property
    def cash(self) -> float:
        free, _ = self.client.balances().get(self.quote_asset, (0.0, 0.0))
        return max(min(self.ledger, free), 0.0)

    def _fill_from_order(self, order_id: str, fallback_qty: float, fallback_price: float,
                         fallback_quote: float) -> Fill:
        for _ in range(5):
            try:
                d = self.client.order_detail(order_id)
            except BinanceTRError:
                d = {}
            qty = float(d.get("executedQty") or 0)
            quote = float(d.get("executedQuoteQty") or d.get("cummulativeQuoteQty") or 0)
            if qty > 0 and quote > 0:
                return Fill(qty, quote / qty, quote)
            time.sleep(1)
        return Fill(fallback_qty, fallback_price, fallback_quote)

    def buy(self, symbol: str, qty: float, price: float) -> Fill | None:
        quote = qty * price
        if qty <= 0 or quote > self.cash:
            return None
        least = self.client.min_notional(symbol)
        if quote < least:
            log.warning("%s alışı atlandı: %.2f TL, borsanın en düşük emir tutarı %.2f TL", symbol, quote, least)
            return None
        res = self.client.market_buy(symbol, quote)
        fill = self._fill_from_order(str(res.get("orderId")), qty, price, quote)
        self.ledger -= fill.quote
        # Komisyon alınan coinden kesilebilir; satarken bakiye yetmezliği olmasın diye payı düş.
        return Fill(fill.qty * (1 - self.fee_rate), fill.price, fill.quote)

    def sell(self, symbol: str, qty: float, price: float) -> Fill:
        res = self.client.market_sell(symbol, qty)
        fill = self._fill_from_order(str(res.get("orderId")), qty, price, qty * price * (1 - self.fee_rate))
        self.ledger += fill.quote
        return fill
