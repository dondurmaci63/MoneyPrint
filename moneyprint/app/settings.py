"""Uygulama ayarları (settings.json) ve gizli anahtarlar (secrets.json)."""

from __future__ import annotations

import copy
from typing import Any

from ..config import Settings

STRATEGY_KEYS = ["strategy_name", "regime_ensemble", "regime_band", "regime_lengths", "regime_buy_votes",
                 "regime_sell_votes", "ema_fast", "ema_slow", "ema_trend", "rsi_max_entry", "bb_period", "bb_k",
                 "rsi_low", "donchian", "stop_atr", "take_profit_atr", "trailing_atr"]

# 1.2 varsayılanları 5 yıllık geçmiş testin sonuçlarına göre seçildi (README > 5 yıllık test):
# günlük mumlar, TL pariteleri (Binance TR'de yalnızca _TRY pariteleri var), rejim takibi stratejisi.
SETTINGS_VERSION = 3  # 1.0/1.1 = yok, 1.2+ = 3

DEFAULTS: dict[str, Any] = {
    "settings_version": SETTINGS_VERSION,
    "market": "crypto",
    "mode": "paper",  # paper | live
    "crypto": {
        "symbols": ["BTC_TRY", "ETH_TRY", "SOL_TRY", "XRP_TRY", "AVAX_TRY", "BNB_TRY"],
        "interval": "1d",
        "budget": 1000.0,
    },
    "risk": {
        "reinvest_ratio": 1.0,
        "exposure": 1.0,  # rejim takibinde sermayenin piyasaya girecek en fazla oranı
        "cash_usdt": True,  # boştaki TL'yi USDT'de tut (5 yıllık testte TL erimesine karşı +%10-35)
        "risk_per_trade": 0.01,
        "max_position_pct": 0.25,
        "max_open_positions": 3,
        "daily_loss_limit": 0.03,
        "fee_rate": 0.001,
    },
    "strategy": {
        "strategy_name": "regime",  # regime | trend | meanrev | breakout
        "regime_ensemble": True,
        "regime_band": 0.02,
        # 1.3: daha hızlı oylama. 5 yılda TL'de +%620 / düşüş %33 (eski 50-200: +%345 / %42),
        # USDT paritelerinde ve 2024 sonrası dönemde de eskisinden iyi.
        "regime_lengths": "20,30,50,100",
        "regime_buy_votes": 3,
        "regime_sell_votes": 1,
        "ema_fast": 12,
        "ema_slow": 26,
        "ema_trend": 100,
        "rsi_max_entry": 70.0,
        "bb_period": 20,
        "bb_k": 2.0,
        "rsi_low": 35.0,
        "donchian": 20,
        "stop_atr": 6.0,
        "take_profit_atr": 1000.0,
        "trailing_atr": 0.0,
    },
    "protections": {
        # Günlük rejim stratejisinde kısa vadeli korumalar kapalı (testte getiriyi düşürdü);
        # kısa vadeli stratejilere geçilirse açılabilir.
        "cooldown_candles": 0,
        "stoploss_guard_count": 0,
        "stoploss_guard_lookback": 24,
        "guard_pause_candles": 12,
        "max_dd_lookback": 48,
        "max_dd_pct": 0.0,
        "kill_drawdown": 0.50,  # 5 yıllık testte en büyük düşüş ~%44'tü
        "max_order_value": 0.0,
        "fear_greed": True,  # aşırı açgözlülükte riski yarıya indir (kripto)
    },
    # Optimizasyonun bulduğu ayarlar (pazar bazında). Otomatik optimize açıksa bunlar kullanılır.
    "optimized": {"crypto": {}},
    "auto_optimize": True,
    "optimize_every_hours": 24,  # günlük mumlarda günde bir yeterli
    "refresh_every_minutes": 60,  # saat başı veri yenileme
    "news": {
        "enabled": True,
        "use_filter": True,
        "min_score": -0.3,
        "every_minutes": 30,
        "rss": [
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
    "notify": {"telegram": False, "daily_summary": True},
    "learning_mode": False,  # arkada sürekli sahte işlemle öğren
    "autostart": False,  # Windows açılışında uygulamayı aç
    "autorun": False,  # uygulama açılınca botu kendiliğinden başlat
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


OLD_DEFAULT_SYMBOLS = (["BTC_TRY", "ETH_TRY"], ["BTC_TRY"])


def migrate(raw: dict) -> dict:
    """Eski sürümün kayıtlı ayarlarını yeni sürüme taşır.

    1.0/1.1 ayarları saatlik mum, 2 parite ve kısa stop/hedef içeriyordu. Bunlar 1.2'nin günlük rejim
    stratejisiyle birlikte kalınca bot zarar ediyordu (5 yıllık testte -%50). Bütçe, risk, haber,
    bildirim ve anahtarlar korunur; strateji, mum aralığı ve korumalar 1.2 varsayılanlarına geçer.
    """
    raw = copy.deepcopy(raw or {})
    if int(raw.get("settings_version", 0) or 0) >= SETTINGS_VERSION:
        return raw
    if raw:
        crypto = raw.setdefault("crypto", {})
        crypto["interval"] = DEFAULTS["crypto"]["interval"]
        if not crypto.get("symbols") or crypto.get("symbols") in OLD_DEFAULT_SYMBOLS:
            crypto["symbols"] = list(DEFAULTS["crypto"]["symbols"])
        raw["strategy"] = copy.deepcopy(DEFAULTS["strategy"])
        raw["protections"] = copy.deepcopy(DEFAULTS["protections"])
        raw["optimized"] = {"crypto": {}}
        raw["optimize_every_hours"] = DEFAULTS["optimize_every_hours"]
    raw["settings_version"] = SETTINGS_VERSION
    return raw


def warnings(app: dict) -> list[str]:
    """Birlikte kötü çalışan ayar kombinasyonları için kullanıcıya uyarılar."""
    out = []
    p = strategy_params(app, "crypto")
    interval = app["crypto"]["interval"]
    if p.get("strategy_name") == "regime":
        if interval != "1d":
            out.append(f"Rejim takibi günlük (1d) mum için tasarlandı; şu an {interval}. "
                       "Saatlik mumda çok fazla işlem açar ve testte zarar etti.")
        if float(p.get("take_profit_atr", 1000)) < 50:
            out.append("Rejim takibinde kâr al hedefi kapalı olmalı (1000). Kısa hedef yükselişleri erken keser.")
        if float(p.get("stop_atr", 6)) < 4:
            out.append("Rejim takibinde stop en az 4 ATR olmalı; dar stop normal dalgalanmada satar.")
    if len(app["crypto"]["symbols"]) < 3:
        out.append("3'ten az parite riski tek coine toplar; 5 yıllık testte 6 parite daha dengeliydi.")
    return out


def validate(s: dict) -> dict:
    """Kullanıcının girdiği değerleri güvenli aralıklara çeker."""
    s = deep_merge(DEFAULTS, migrate(s))
    s["market"] = "crypto"
    s.pop("stock", None)
    s["optimized"] = {"crypto": dict((s.get("optimized") or {}).get("crypto") or {})}
    if s["mode"] not in ("paper", "live"):
        s["mode"] = "paper"
    r = s["risk"]
    r["reinvest_ratio"] = min(max(float(r["reinvest_ratio"]), 0.0), 1.0)
    r["risk_per_trade"] = min(max(float(r["risk_per_trade"]), 0.001), 0.05)
    r["max_position_pct"] = min(max(float(r["max_position_pct"]), 0.01), 1.0)
    r["exposure"] = min(max(float(r.get("exposure", 1.0)), 0.1), 1.0)
    r["cash_usdt"] = bool(r.get("cash_usdt", True))
    r["max_open_positions"] = int(min(max(int(r["max_open_positions"]), 1), 20))
    r["daily_loss_limit"] = min(max(float(r["daily_loss_limit"]), 0.005), 0.2)
    c = s["crypto"]
    c["symbols"] = [x.strip().upper().replace("/", "_") for x in c["symbols"] if str(x).strip()]
    bad = [x for x in c["symbols"] if not x.endswith("_TRY")]
    if bad:
        raise ValueError("Binance TR'de yalnızca TL pariteleri var (ör. BTC_TRY). Geçersiz: " + ", ".join(bad))
    if not c["symbols"]:
        c["symbols"] = list(DEFAULTS["crypto"]["symbols"])
    c["budget"] = max(float(c["budget"]), 0.0)
    st = s["strategy"]
    if st["strategy_name"] not in ("regime", "trend", "meanrev", "breakout"):
        st["strategy_name"] = "regime"
    st["regime_band"] = min(max(float(st["regime_band"]), 0.0), 0.2)
    st["regime_ensemble"] = bool(st["regime_ensemble"])
    try:
        lens = sorted({int(x) for x in str(st["regime_lengths"]).replace(" ", "").split(",") if x})
    except ValueError:
        lens = []
    lens = [n for n in lens if 2 <= n <= 400]
    st["regime_lengths"] = ",".join(map(str, lens)) if len(lens) >= 2 else DEFAULTS["strategy"]["regime_lengths"]
    n_len = len(st["regime_lengths"].split(","))
    st["regime_buy_votes"] = int(min(max(int(st["regime_buy_votes"]), 1), n_len))
    st["regime_sell_votes"] = int(min(max(int(st["regime_sell_votes"]), 0), st["regime_buy_votes"] - 1))
    st["ema_fast"] = int(st["ema_fast"])
    st["ema_slow"] = max(int(st["ema_slow"]), st["ema_fast"] + 1)
    st["ema_trend"] = int(st["ema_trend"])
    for k in ("bb_period", "donchian"):
        st[k] = int(min(max(int(st[k]), 5), 200))
    st["trailing_atr"] = min(max(float(st["trailing_atr"]), 0.0), 10.0)
    pr = s["protections"]
    pr["kill_drawdown"] = min(max(float(pr["kill_drawdown"]), 0.02), 0.9)
    pr["max_dd_pct"] = min(max(float(pr["max_dd_pct"]), 0.0), 0.9)
    pr["max_order_value"] = max(float(pr["max_order_value"]), 0.0)
    for k in ("cooldown_candles", "stoploss_guard_count", "stoploss_guard_lookback", "guard_pause_candles",
              "max_dd_lookback"):
        pr[k] = int(min(max(int(pr[k]), 0), 1000))
    s["refresh_every_minutes"] = int(min(max(int(s["refresh_every_minutes"]), 15), 1440))
    s["optimize_every_hours"] = int(min(max(int(s["optimize_every_hours"]), 1), 168))
    return s


def strategy_params(app: dict, market: str) -> dict:
    """Kullanılacak strateji ayarları: otomatik optimize açıksa optimizasyonun bulduğu değerler."""
    params = dict(app["strategy"])
    if app.get("auto_optimize"):
        params.update(app.get("optimized", {}).get(market) or {})
    return params


def engine_settings(app: dict, secrets: dict, market: str, params: dict | None = None,
                    risk_multiplier: float = 1.0) -> Settings:
    m, r, pr = app[market], app["risk"], app["protections"]
    p = params if params is not None else strategy_params(app, market)
    news = app["news"]
    return Settings(
        api_key=secrets.get("binance_tr_api_key", ""),
        api_secret=secrets.get("binance_tr_api_secret", ""),
        symbols=list(m["symbols"]),
        interval=m["interval"],
        mode=app["mode"],
        live_confirm="EVET" if app["mode"] == "live" else "",
        initial_capital=float(m["budget"]),
        reinvest_ratio=r["reinvest_ratio"],
        fee_rate=r["fee_rate"],
        risk_per_trade=r["risk_per_trade"],
        daily_loss_limit=r["daily_loss_limit"],
        strategy_name=str(p.get("strategy_name", "regime")),
        regime_ensemble=bool(p.get("regime_ensemble", True)),
        regime_band=float(p.get("regime_band", 0.02)),
        regime_lengths=str(p.get("regime_lengths", DEFAULTS["strategy"]["regime_lengths"])),
        regime_buy_votes=int(p.get("regime_buy_votes", 3)),
        regime_sell_votes=int(p.get("regime_sell_votes", 1)),
        cash_usdt=bool(r.get("cash_usdt", False)),
        ema_fast=int(p["ema_fast"]),
        ema_slow=int(p["ema_slow"]),
        ema_trend=int(p["ema_trend"]),
        rsi_max_entry=float(p["rsi_max_entry"]),
        bb_period=int(p.get("bb_period", 20)),
        bb_k=float(p.get("bb_k", 2.0)),
        rsi_low=float(p.get("rsi_low", 35.0)),
        donchian=int(p.get("donchian", 20)),
        # rejim dışı stratejilerde rejimin geniş stop/hedef değerleri anlamsız: makul değerlere dön
        stop_atr=float(p["stop_atr"]) if p.get("strategy_name") == "regime" or float(p["take_profit_atr"]) < 50
        else 2.0,
        take_profit_atr=float(p["take_profit_atr"]) if p.get("strategy_name") == "regime"
        or float(p["take_profit_atr"]) < 50 else 3.0,
        trailing_atr=float(p.get("trailing_atr", 0.0)),
        cooldown_candles=pr["cooldown_candles"],
        stoploss_guard_count=pr["stoploss_guard_count"],
        stoploss_guard_lookback=pr["stoploss_guard_lookback"],
        guard_pause_candles=pr["guard_pause_candles"],
        max_dd_lookback=pr["max_dd_lookback"],
        max_dd_pct=pr["max_dd_pct"],
        kill_drawdown=pr["kill_drawdown"],
        max_order_value=pr["max_order_value"],
        # rejim stratejisinde sermaye pariteler arasında eşit bölünür
        max_position_pct=(float(r.get("exposure", 1.0)) / max(len(m["symbols"]), 1)) if p.get("strategy_name", "regime") == "regime"
        else r["max_position_pct"],
        max_open_positions=max(len(m["symbols"]), 1) if p.get("strategy_name", "regime") == "regime"
        else r["max_open_positions"],
        risk_multiplier=risk_multiplier,
        news_min_score=float(news["min_score"]),
        telegram_token=secrets.get("telegram_token", ""),
        telegram_chat_id=secrets.get("telegram_chat_id", ""),
    )
