"""Uygulama ayarları (settings.json) ve gizli anahtarlar (secrets.json)."""

from __future__ import annotations

import copy
from typing import Any

from ..config import Settings

STRATEGY_KEYS = ["ema_fast", "ema_slow", "ema_trend", "rsi_max_entry", "stop_atr", "take_profit_atr"]

DEFAULTS: dict[str, Any] = {
    "market": "crypto",  # crypto | stock | both
    "mode": "paper",  # paper | live (sadece kripto)
    "crypto": {
        "symbols": ["BTC_TRY", "ETH_TRY"],
        "interval": "1h",
        "budget": 10000.0,
    },
    "stock": {
        # BIST hisseleri (Midas'ta elle uygulanacak sinyaller)
        "symbols": ["THYAO", "ASELS", "BIMAS", "KCHOL", "TUPRS"],
        "interval": "1h",
        "budget": 10000.0,
    },
    "risk": {
        "reinvest_ratio": 0.5,
        "risk_per_trade": 0.01,
        "max_position_pct": 0.25,
        "max_open_positions": 3,
        "daily_loss_limit": 0.03,
        "fee_rate": 0.001,
    },
    "strategy": {
        "ema_fast": 12,
        "ema_slow": 26,
        "ema_trend": 100,
        "rsi_max_entry": 70.0,
        "stop_atr": 2.0,
        "take_profit_atr": 3.0,
    },
    # Optimizasyonun bulduğu ayarlar (pazar bazında). Otomatik optimize açıksa bunlar kullanılır.
    "optimized": {"crypto": {}, "stock": {}},
    "auto_optimize": True,
    "optimize_every_hours": 6,
    "news": {
        "enabled": True,
        "use_filter": True,
        "min_score": -0.3,
        "every_minutes": 15,
        "rss": [
            "https://www.coindesk.com/arc/outboundfeeds/rss/",
            "https://cointelegraph.com/rss",
            "https://decrypt.co/feed",
            "https://www.aa.com.tr/tr/rss/default?cat=ekonomi",
            "https://www.bloomberght.com/rss",
        ],
        # YouTube kanal kimlikleri (UC... ile başlar)
        "youtube_channels": [],
        # Herkese açık Telegram kanal kullanıcı adları (t.me/<ad>)
        "telegram_channels": [],
    },
    "notify": {"telegram": False},
    "ui": {"theme": "dark"},
}

SECRET_DEFAULTS = {
    "binance_tr_api_key": "",
    "binance_tr_api_secret": "",
    "telegram_token": "",
    "telegram_chat_id": "",
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def validate(s: dict) -> dict:
    """Kullanıcının girdiği değerleri güvenli aralıklara çeker."""
    s = deep_merge(DEFAULTS, s)
    if s["market"] not in ("crypto", "stock", "both"):
        s["market"] = "crypto"
    if s["mode"] not in ("paper", "live"):
        s["mode"] = "paper"
    r = s["risk"]
    r["reinvest_ratio"] = min(max(float(r["reinvest_ratio"]), 0.0), 1.0)
    r["risk_per_trade"] = min(max(float(r["risk_per_trade"]), 0.001), 0.05)
    r["max_position_pct"] = min(max(float(r["max_position_pct"]), 0.01), 1.0)
    r["max_open_positions"] = int(min(max(int(r["max_open_positions"]), 1), 20))
    r["daily_loss_limit"] = min(max(float(r["daily_loss_limit"]), 0.005), 0.2)
    for m in ("crypto", "stock"):
        s[m]["symbols"] = [x.strip().upper() for x in s[m]["symbols"] if str(x).strip()]
        s[m]["budget"] = max(float(s[m]["budget"]), 0.0)
    st = s["strategy"]
    st["ema_fast"] = int(st["ema_fast"])
    st["ema_slow"] = max(int(st["ema_slow"]), st["ema_fast"] + 1)
    st["ema_trend"] = int(st["ema_trend"])
    return s


def strategy_params(app: dict, market: str) -> dict:
    """Kullanılacak strateji ayarları: otomatik optimize açıksa optimizasyonun bulduğu değerler."""
    params = dict(app["strategy"])
    if app.get("auto_optimize"):
        params.update(app.get("optimized", {}).get(market) or {})
    return params


def engine_settings(app: dict, secrets: dict, market: str, params: dict | None = None) -> Settings:
    m, r = app[market], app["risk"]
    p = params if params is not None else strategy_params(app, market)
    news = app["news"]
    return Settings(
        api_key=secrets.get("binance_tr_api_key", ""),
        api_secret=secrets.get("binance_tr_api_secret", ""),
        symbols=list(m["symbols"]),
        interval=m["interval"],
        mode=app["mode"] if market == "crypto" else "paper",
        live_confirm="EVET" if (market == "crypto" and app["mode"] == "live") else "",
        initial_capital=float(m["budget"]),
        reinvest_ratio=r["reinvest_ratio"],
        fee_rate=r["fee_rate"],
        risk_per_trade=r["risk_per_trade"],
        max_position_pct=r["max_position_pct"],
        max_open_positions=r["max_open_positions"],
        daily_loss_limit=r["daily_loss_limit"],
        ema_fast=int(p["ema_fast"]),
        ema_slow=int(p["ema_slow"]),
        ema_trend=int(p["ema_trend"]),
        rsi_max_entry=float(p["rsi_max_entry"]),
        stop_atr=float(p["stop_atr"]),
        take_profit_atr=float(p["take_profit_atr"]),
        news_min_score=float(news["min_score"]),
        telegram_token=secrets.get("telegram_token", ""),
        telegram_chat_id=secrets.get("telegram_chat_id", ""),
    )
