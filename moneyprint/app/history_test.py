"""Uygulama içi geçmiş test: mevcut ayarlarla veri setinin tamamında sanal işlem yapar
ve sonucu "al ve tut" ile karşılaştırır. Ayrıca stratejileri yan yana kıyaslar."""

from __future__ import annotations

import calendar
import dataclasses
import time

from ..backtest import run_backtest
from ..config import Settings
from ..engine import CASH_SYMBOL
from ..models import Candle

COMPARE = {
    "regime": {"stop_atr": 6.0, "take_profit_atr": 1000.0, "trailing_atr": 0.0},
    "trend": {"stop_atr": 2.0, "take_profit_atr": 3.0, "trailing_atr": 2.0},
    "meanrev": {"stop_atr": 2.0, "take_profit_atr": 3.0, "trailing_atr": 0.0},
    "breakout": {"stop_atr": 2.0, "take_profit_atr": 3.0, "trailing_atr": 2.0},
}


def buy_and_hold(data: dict[str, list[Candle]], start_ts: int, with_curve: bool = False):
    """Eşit ağırlıklı al-tut: (getiri %, en büyük düşüş %[, eğri (ts, değer 1.0'dan)])."""
    firsts, maps = {}, {}
    for k, cs in data.items():
        after = [c for c in cs if c.close_time >= start_ts]
        if after:
            firsts[k] = after[0].close
            maps[k] = {c.close_time: c.close for c in after}
    if not firsts:
        return (0.0, 0.0, []) if with_curve else (0.0, 0.0)
    last = dict(firsts)
    peak = mdd = 0.0
    value = 1.0
    curve = []
    for t in sorted({t for m in maps.values() for t in m}):
        for k in firsts:
            last[k] = maps[k].get(t, last[k])
        value = sum(last[k] / firsts[k] for k in firsts) / len(firsts)
        peak = max(peak, value)
        mdd = max(mdd, (peak - value) / peak)
        curve.append((t, value))
    if with_curve:
        return (value - 1) * 100, mdd * 100, curve
    return (value - 1) * 100, mdd * 100


def _thin(curve: list, n: int = 300) -> list:
    return curve[:: max(1, len(curve) // n)] + (curve[-1:] if curve else [])


def _start(data: dict[str, list[Candle]], warmup: int, start_year: int | None, start_ts: int = 0) -> int:
    start = max(v[warmup].close_time for v in data.values())
    start = max(start, start_ts)
    if start_year:
        start = max(start, calendar.timegm((int(start_year), 1, 1, 0, 0, 0)) * 1000)
    return start


def run(settings: Settings, data: dict[str, list[Candle]], warmup: int = 210,
        start_year: int | None = None, start_ts: int = 0) -> dict:
    usd_prices = data.get(CASH_SYMBOL) or []
    cash = usd_prices if settings.cash_usdt else None
    data = {k: v for k, v in data.items() if len(v) > warmup + 30 and k != CASH_SYMBOL}
    if not data:
        raise ValueError("Veri seti boş. Önce 'Veri setini indir'e bas.")
    start = _start(data, warmup, start_year, start_ts)
    if start >= max(v[-1].close_time for v in data.values()):
        raise ValueError("Seçilen dönem için veri yok.")
    e = run_backtest(settings, {**data, CASH_SYMBOL: cash} if cash else data, start_ts=start)
    s = e.summary()
    bh, bh_dd, bh_curve = buy_and_hold(data, start, with_curve=True)
    yearly = {}
    curve = e.equity_curve
    prev = curve[0][1] if curve else 0.0
    for y in sorted({time.gmtime(t / 1000).tm_year for t, _ in curve}):
        pts = [v for t, v in curve if time.gmtime(t / 1000).tm_year == y]
        if pts and prev:
            yearly[str(y)] = (pts[-1] / prev - 1) * 100  # bir önceki yıl sonuna göre
            prev = pts[-1]
    cap = settings.initial_capital
    end = max(v[-1].close_time for v in data.values())
    # Dolar bazında karşılaştırma: TL getirisi büyük ölçüde TL'nin değer kaybından gelebilir
    usd = [c.close for c in usd_prices if start <= c.close_time <= end]
    usd_hold = (usd[-1] / usd[0] - 1) * 100 if len(usd) > 1 else None
    in_usd = ((1 + s["getiri_yuzde"] / 100) / (1 + usd_hold / 100) - 1) * 100 if usd_hold is not None else None
    return {
        "ts": int(time.time()),
        "baslangic": time.strftime("%Y-%m-%d", time.gmtime(start / 1000)),
        "bitis": time.strftime("%Y-%m-%d", time.gmtime(max(v[-1].close_time for v in data.values()) / 1000)),
        "semboller": sorted(data),
        "aralik": settings.interval,
        "strateji": settings.strategy_name,
        "usdt_nakit": bool(cash),
        "getiri": s["getiri_yuzde"], "max_dusus": s["max_dusus_yuzde"], "islem": s["islem_sayisi"],
        "kazanma": s["kazanma_orani"], "al_tut": bh, "al_tut_dusus": bh_dd, "yillik": yearly,
        "usdt_tut": usd_hold, "dolar_getiri": in_usd, "yil_sayisi": round((end - start) / (365.25 * 86_400_000), 2),
        "kilit": (time.strftime("%Y-%m-%d", time.gmtime(e.killed_at / 1000)) if e.killed else ""),
        "egri": [(t, round(v, 2)) for t, v in _thin(curve)],
        "al_tut_egri": [(t, round(v * cap, 2)) for t, v in _thin(bh_curve)],
    }


def compare(settings: Settings, data: dict[str, list[Candle]], start_year: int | None = None,
            start_ts: int = 0) -> list[dict]:
    """Dört stratejiyi aynı veri ve dönemde yan yana dener (her biri kendi makul ayarıyla)."""
    out = []
    for name, extra in COMPARE.items():
        s = dataclasses.replace(settings, strategy_name=name, **extra)
        if name != "regime":
            s = dataclasses.replace(s, max_position_pct=0.25, max_open_positions=3, sizing="risk")
        try:
            r = run(s, data, start_year=start_year, start_ts=start_ts)
        except ValueError:
            continue
        out.append({"strateji": name, "getiri": round(r["getiri"], 1), "max_dusus": round(r["max_dusus"], 1),
                    "islem": r["islem"], "kazanma": round(r["kazanma"], 0), "kilit": r["kilit"]})
    return out
