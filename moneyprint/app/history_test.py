"""Uygulama içi geçmiş test: mevcut ayarlarla veri setinin tamamında sanal işlem yapar
ve sonucu "al ve tut" ile karşılaştırır."""

from __future__ import annotations

import time

from ..backtest import run_backtest
from ..config import Settings
from ..models import Candle


def buy_and_hold(data: dict[str, list[Candle]], start_ts: int) -> tuple[float, float]:
    """Eşit ağırlıklı al-tut: (getiri %, en büyük düşüş %)."""
    firsts, maps = {}, {}
    for k, cs in data.items():
        after = [c for c in cs if c.close_time >= start_ts]
        if after:
            firsts[k] = after[0].close
            maps[k] = {c.close_time: c.close for c in after}
    if not firsts:
        return 0.0, 0.0
    last = dict(firsts)
    peak = mdd = 0.0
    value = 1.0
    for t in sorted({t for m in maps.values() for t in m}):
        for k in firsts:
            last[k] = maps[k].get(t, last[k])
        value = sum(last[k] / firsts[k] for k in firsts) / len(firsts)
        peak = max(peak, value)
        mdd = max(mdd, (peak - value) / peak)
    return (value - 1) * 100, mdd * 100


def run(settings: Settings, data: dict[str, list[Candle]], warmup: int = 210) -> dict:
    data = {k: v for k, v in data.items() if len(v) > warmup + 30}
    if not data:
        raise ValueError("Veri seti boş. Önce 'Veri setini indir'e bas.")
    start = max(v[warmup].close_time for v in data.values())
    e = run_backtest(settings, data, start_ts=start)
    s = e.summary()
    bh, bh_dd = buy_and_hold(data, start)
    yearly = {}
    curve = e.equity_curve
    prev = curve[0][1] if curve else 0.0
    for y in sorted({time.gmtime(t / 1000).tm_year for t, _ in curve}):
        pts = [v for t, v in curve if time.gmtime(t / 1000).tm_year == y]
        if pts and prev:
            yearly[str(y)] = (pts[-1] / prev - 1) * 100  # bir önceki yıl sonuna göre
            prev = pts[-1]
    return {
        "ts": int(time.time()),
        "baslangic": time.strftime("%Y-%m-%d", time.gmtime(start / 1000)),
        "bitis": time.strftime("%Y-%m-%d", time.gmtime(max(v[-1].close_time for v in data.values()) / 1000)),
        "semboller": sorted(data),
        "strateji": settings.strategy_name,
        "getiri": s["getiri_yuzde"], "max_dusus": s["max_dusus_yuzde"], "islem": s["islem_sayisi"],
        "kazanma": s["kazanma_orani"], "al_tut": bh, "al_tut_dusus": bh_dd, "yillik": yearly,
        "egri": [(t, round(v, 2)) for t, v in curve[:: max(1, len(curve) // 300)]],
    }
