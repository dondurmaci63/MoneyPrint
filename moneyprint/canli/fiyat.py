"""USDT paritesi mum verisi. Sunucular sırayla denenir, çalışan bir sonraki sefer önce sorulur."""

from __future__ import annotations

import requests

from ..models import Candle

SUNUCULAR = (
    "https://api.binance.me/api/v1/klines",
    "https://api.binance.com/api/v3/klines",
    "https://data-api.binance.vision/api/v3/klines",
)


class FiyatHatasi(RuntimeError):
    pass


class Fiyat:
    def __init__(self, session=None):
        self.session = session or requests.Session()
        self._ilk = 0

    def mumlar(self, coin: str, aralik: str, limit: int, start: int | None = None) -> list[Candle]:
        """Eskiden yeniye mumlar (sonuncusu henüz kapanmamış olabilir). `start` milisaniyedir."""
        params = {"symbol": f"{coin.upper()}USDT", "interval": aralik, "limit": min(int(limit), 1000)}
        if start is not None:
            params["startTime"] = int(start)
        hata = "yanıt yok"
        for i in range(len(SUNUCULAR)):
            sira = (self._ilk + i) % len(SUNUCULAR)
            try:
                yanit = self.session.get(SUNUCULAR[sira], params=params, timeout=10)
                yanit.raise_for_status()
                veri = yanit.json()
                if isinstance(veri, dict):
                    veri = veri.get("data")
                if not isinstance(veri, list):
                    raise ValueError("beklenmeyen yanıt")
                out = [Candle(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]),
                              float(k[5]), int(k[6])) for k in veri]
            except (requests.RequestException, ValueError, TypeError, LookupError) as e:
                hata = str(e)
                continue
            self._ilk = sira
            return out
        raise FiyatHatasi(f"{coin} {aralik} fiyatı alınamadı: {hata}")
