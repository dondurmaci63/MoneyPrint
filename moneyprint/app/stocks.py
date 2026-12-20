"""Borsa İstanbul verisi (Yahoo Finance üzerinden, ~15 dk gecikmeli olabilir).

Midas'ın API'si olmadığı için borsada emir verilmez: uygulama sinyal üretir,
sen Midas'ta elle uygularsın. Sinyallerin performansı sanal portföyde takip edilir.
"""

from __future__ import annotations

from ..models import Candle

INTERVAL_MS = {"1h": 3_600_000, "1d": 86_400_000, "15m": 900_000, "30m": 1_800_000}
PERIOD = {"1h": "720d", "1d": "5y", "15m": "60d", "30m": "60d"}


def yahoo_symbol(symbol: str) -> str:
    s = symbol.upper()
    return s if "." in s else f"{s}.IS"


def fetch_bist(symbol: str, interval: str = "1h", period: str | None = None) -> list[Candle]:
    import yfinance as yf

    df = yf.Ticker(yahoo_symbol(symbol)).history(period=period or PERIOD.get(interval, "720d"),
                                                 interval=interval, auto_adjust=False)
    step = INTERVAL_MS.get(interval, 3_600_000)
    out = []
    for ts, row in df.iterrows():
        if any(row[k] != row[k] for k in ("Open", "High", "Low", "Close")):  # NaN
            continue
        open_ms = int(ts.timestamp() * 1000)
        out.append(Candle(open_ms, float(row["Open"]), float(row["High"]), float(row["Low"]),
                          float(row["Close"]), float(row.get("Volume", 0) or 0), open_ms + step - 1))
    return out
