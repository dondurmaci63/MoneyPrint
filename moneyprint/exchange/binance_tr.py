"""Binance TR Open API istemcisi.

Doküman: https://www.binance.tr/apidocs
- İmza: HMAC SHA256, secret ile `query string + body` imzalanır.
- Emir tarafı: 0 = BUY, 1 = SELL. Tip: 1 = LIMIT, 2 = MARKET.
- Mum verisi (symbolType 1): https://api.binance.me/api/v1/klines, sembol alt çizgisiz (BTCTRY).
Binance TR'nin test ağı yok; paper modda sadece veri uçları kullanılır.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from decimal import ROUND_DOWN, Decimal
from typing import Any
from urllib.parse import urlencode

import requests

from ..models import Candle

BASE_URL = "https://www.binance.tr"
KLINES_URL = "https://api.binance.me/api/v1/klines"

SIDE_BUY, SIDE_SELL = 0, 1
TYPE_LIMIT, TYPE_MARKET = 1, 2


class BinanceTRError(RuntimeError):
    pass


class BinanceTRClient:
    def __init__(self, api_key: str = "", api_secret: str = "", session: requests.Session | None = None,
                 timeout: float = 10.0):
        self.api_key = api_key
        self.api_secret = api_secret
        self.session = session or requests.Session()
        self.timeout = timeout
        self._time_offset = 0
        self._symbols: dict[str, dict[str, Any]] | None = None

    # --- yardımcılar ---------------------------------------------------------
    def sign(self, params: dict[str, Any]) -> str:
        if not self.api_secret:
            raise BinanceTRError("API secret tanımlı değil (.env içindeki BINANCE_TR_API_SECRET)")
        query = urlencode(params)
        return hmac.new(self.api_secret.encode(), query.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _unwrap(payload: Any) -> Any:
        """Yanıt {code, msg, data} şeklindeyse data'yı döndürür, hata varsa fırlatır."""
        if isinstance(payload, dict) and "code" in payload:
            if payload.get("code") not in (0, "0", 200, "200"):
                msg = payload.get("msg") or payload.get("message") or "bilinmeyen hata"
                raise BinanceTRError(f"Binance TR hatası {payload.get('code')}: {msg}")
            if "data" not in payload:
                # ör. bölge kısıtlaması: code 0 ama data yok, sadece açıklama var
                raise BinanceTRError(f"Binance TR beklenmeyen yanıt: {payload.get('msg') or payload}")
            return payload.get("data")
        return payload

    def _request(self, method: str, url: str, params: dict[str, Any] | None = None,
                 signed: bool = False) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        headers = {}
        if signed:
            if not self.api_key:
                raise BinanceTRError("API key tanımlı değil (.env içindeki BINANCE_TR_API_KEY)")
            params["timestamp"] = int(time.time() * 1000) + self._time_offset
            params.setdefault("recvWindow", 5000)
            params["signature"] = self.sign(params)
            headers["X-MBX-APIKEY"] = self.api_key
        if method == "GET":
            resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
        else:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            resp = self.session.request(method, url, data=params, headers=headers, timeout=self.timeout)
        if resp.status_code in (418, 429):
            raise BinanceTRError(f"İstek limiti aşıldı (HTTP {resp.status_code}), biraz bekleyin")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise BinanceTRError(f"Geçersiz yanıt (HTTP {resp.status_code})") from exc
        if resp.status_code >= 400 and not (isinstance(payload, dict) and "code" in payload):
            raise BinanceTRError(f"HTTP {resp.status_code}: {payload}")
        return self._unwrap(payload)

    # --- herkese açık uçlar --------------------------------------------------
    def server_time(self) -> int:
        # Yanıt: {"code":0,"msg":"Success","data":null,"timestamp":...}; zaman üst seviyede
        resp = self.session.get(f"{BASE_URL}/open/v1/common/time", timeout=self.timeout)
        try:
            payload = resp.json()
        except ValueError as exc:
            raise BinanceTRError(f"Sunucu zamanı alınamadı (HTTP {resp.status_code})") from exc
        self._unwrap(payload)
        data = payload.get("data")
        if isinstance(data, dict) and data.get("serverTime"):
            return int(data["serverTime"])
        if isinstance(data, (int, float)) and data:
            return int(data)
        return int(payload["timestamp"])

    def sync_time(self) -> None:
        self._time_offset = self.server_time() - int(time.time() * 1000)

    def symbols(self) -> dict[str, dict[str, Any]]:
        if self._symbols is None:
            data = self._request("GET", f"{BASE_URL}/open/v1/common/symbols")
            items = data.get("list", data) if isinstance(data, dict) else data
            self._symbols = {item["symbol"]: item for item in items or [] if "symbol" in item}
        return self._symbols

    def klines(self, symbol: str, interval: str = "1h", limit: int = 500,
               start_time: int | None = None, end_time: int | None = None) -> list[Candle]:
        data = self._request("GET", KLINES_URL, {
            "symbol": symbol.replace("_", ""),
            "interval": interval,
            "limit": min(limit, 1000),
            "startTime": start_time,
            "endTime": end_time,
        })
        return [
            Candle(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]), int(k[6]))
            for k in data or []
        ]

    # --- hesap ve emir (imzalı) ---------------------------------------------
    def balances(self) -> dict[str, tuple[float, float]]:
        data = self._request("GET", f"{BASE_URL}/open/v1/account/spot", signed=True)
        return {a["asset"]: (float(a["free"]), float(a["locked"])) for a in data.get("accountAssets", [])}

    def step_size(self, symbol: str) -> str | None:
        info = self.symbols().get(symbol, {})
        for f in info.get("filters", []):
            if f.get("filterType") == "LOT_SIZE" and f.get("stepSize"):
                return str(f["stepSize"])
        return None

    def min_notional(self, symbol: str) -> float:
        """Borsanın kabul ettiği en düşük emir tutarı (bilinmiyorsa 0)."""
        for f in self.symbols().get(symbol, {}).get("filters", []):
            if f.get("filterType") in ("MIN_NOTIONAL", "NOTIONAL") and f.get("minNotional"):
                return float(f["minNotional"])
        return 0.0

    def round_qty(self, symbol: str, qty: float) -> str:
        step = self.step_size(symbol) or "0.000001"
        d_step = Decimal(step).normalize()
        rounded = (Decimal(str(qty)) / d_step).to_integral_value(ROUND_DOWN) * d_step
        return format(rounded.normalize(), "f")

    def market_buy(self, symbol: str, quote_amount: float) -> dict[str, Any]:
        """quote_amount kadar TRY/USDT harcayarak piyasa alımı."""
        return self._request("POST", f"{BASE_URL}/open/v1/orders", {
            "symbol": symbol, "side": SIDE_BUY, "type": TYPE_MARKET,
            "quoteOrderQty": f"{quote_amount:.2f}",
        }, signed=True)

    def market_sell(self, symbol: str, qty: float) -> dict[str, Any]:
        return self._request("POST", f"{BASE_URL}/open/v1/orders", {
            "symbol": symbol, "side": SIDE_SELL, "type": TYPE_MARKET,
            "quantity": self.round_qty(symbol, qty),
        }, signed=True)

    def order_detail(self, order_id: str) -> dict[str, Any]:
        return self._request("GET", f"{BASE_URL}/open/v1/orders/detail", {"orderId": order_id}, signed=True)
