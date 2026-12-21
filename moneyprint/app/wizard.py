"""'En iyi ayarlar' sihirbazı: kullanıcının hedefini sorar, adayları 5 yıllık veride dener
ve hedefe en uygun ayarı seçer.

Adaylar hep 5 yıllık testte en iyi çıkan günlük rejim takibidir; değişen şeyler hangi pariteler,
sermayenin ne kadarının piyasaya gireceği (exposure) ve rejim bandıdır. Seçim kuralı:
- Önce kullanıcının dayanabileceği en büyük düşüşü aşmayan adaylar,
- sonra hedefe göre skor: yıllık getiri - ağırlık x en büyük düşüş
  (ağırlık: koruma 2.0, dengeli 1.0, büyüme 0.2).
Veri yoksa hedefe göre sabit bir ayar seti kullanılır. Geçmiş sonuç gelecek garantisi değildir.
"""

from __future__ import annotations

import copy
import itertools
from typing import Callable

from ..engine import CASH_SYMBOL
from ..models import Candle
from . import history_test
from .settings import DEFAULTS, engine_settings, validate

GOALS = {
    "koruma": {"name": "Paramı korumak", "dd_weight": 2.0},
    "dengeli": {"name": "Dengeli büyüme", "dd_weight": 1.0},
    "buyume": {"name": "En yüksek büyüme", "dd_weight": 0.2},
}
PAIR_SETS = {
    "BTC + ETH": ["BTC_TRY", "ETH_TRY"],
    "BTC + ETH + BNB": ["BTC_TRY", "ETH_TRY", "BNB_TRY"],
    "6 büyük coin": list(DEFAULTS["crypto"]["symbols"]),
}
EXPOSURES = (0.5, 0.75, 1.0)
BANDS = (0.02,)

# Veri yokken kullanılacak sabit seçimler (5 yıllık testin genel bulgularına göre)
FALLBACK = {
    "koruma": ("BTC + ETH", 0.5),
    "dengeli": ("6 büyük coin", 0.75),
    "buyume": ("6 büyük coin", 1.0),
}


def _clean_answers(a: dict) -> dict:
    goal = a.get("goal") if a.get("goal") in GOALS else "dengeli"
    max_dd = min(max(float(a.get("max_drawdown", 0.35) or 0.35), 0.1), 0.8)
    budget = max(float(a.get("budget", 1000) or 0), 0.0)
    reinvest = min(max(float(a.get("reinvest", 1.0)), 0.0), 1.0)
    return {"goal": goal, "max_drawdown": max_dd, "budget": budget, "reinvest": reinvest}


def build(app: dict, answers: dict, pairs: list[str], exposure: float, band: float = 0.02) -> dict:
    """Mevcut ayarların üstüne sihirbazın seçtiği değerleri koyar (anahtarlar, haberler korunur)."""
    a = _clean_answers(answers)
    new = copy.deepcopy(app)
    new["crypto"]["symbols"] = list(pairs)
    new["crypto"]["interval"] = "1d"
    if a["budget"] > 0:
        new["crypto"]["budget"] = a["budget"]
    new["risk"]["reinvest_ratio"] = a["reinvest"]
    new["risk"]["exposure"] = exposure
    new["strategy"] = copy.deepcopy(DEFAULTS["strategy"])
    new["strategy"]["regime_band"] = band
    new["protections"] = copy.deepcopy(DEFAULTS["protections"])
    # acil kilit: kullanıcının dayanabileceği düşüşün biraz üstü (normal dalgalanmada tetiklenmesin)
    new["protections"]["kill_drawdown"] = round(min(a["max_drawdown"] + 0.10, 0.8), 2)
    new["auto_optimize"] = True
    new["optimized"] = {"crypto": {}}
    new["wizard"] = {"goal": a["goal"], "max_drawdown": a["max_drawdown"]}
    return validate(new)


def recommend(app: dict, answers: dict, data: dict[str, list[Candle]],
              progress: Callable[[int, int], None] | None = None) -> dict:
    """{'settings', 'chosen', 'results', 'note'} döner. data: parite -> günlük mumlar."""
    a = _clean_answers(answers)
    weight = GOALS[a["goal"]]["dd_weight"]
    combos = [(n, p, e, b) for (n, p), e, b in itertools.product(PAIR_SETS.items(), EXPOSURES, BANDS)
              if all(len(data.get(s, [])) > 300 for s in p)]
    results = []
    for i, (name, pairs, exp, band) in enumerate(combos):
        cand = build(app, answers, pairs, exp, band)
        s = engine_settings(cand, {}, "crypto")
        r = history_test.run(s, {k: data[k] for k in [*pairs, CASH_SYMBOL] if k in data})
        yearly = ((max(1 + r["getiri"] / 100, 0.01)) ** (1 / max(r["yil_sayisi"], 0.25)) - 1) * 100
        results.append({"yillik": round(yearly, 1), "pariteler": name, "yatirim_orani": exp, "getiri": round(r["getiri"], 1),
                        "max_dusus": round(r["max_dusus"], 1), "islem": r["islem"],
                        "skor": round(yearly - weight * r["max_dusus"], 1),
                        "baslangic": r["baslangic"], "bitis": r["bitis"], "_pairs": pairs, "_band": band})
        if progress:
            progress(i + 1, len(combos))

    if not results:
        name, exp = FALLBACK[a["goal"]]
        settings = build(app, answers, PAIR_SETS[name], exp)
        return {"settings": settings, "chosen": {"pariteler": name, "yatirim_orani": exp}, "results": [],
                "note": "Veri seti henüz yok; hedefine göre hazır ayar seçildi. Veri seti inince tekrar dene."}

    limit = a["max_drawdown"] * 100
    fits = [r for r in results if r["max_dusus"] <= limit]
    if fits:
        best = max(fits, key=lambda r: r["skor"])
        note = (f"{len(results)} aday 5 yıllık veride denendi. Düşüşü %{limit:.0f} sınırını aşmayan en iyi aday seçildi.")
    else:
        best = min(results, key=lambda r: r["max_dusus"])
        note = (f"Hiçbir aday geçmişte %{limit:.0f} düşüş sınırında kalamadı; en az düşüş yaşayan seçildi "
                f"(%{best['max_dusus']:.0f}). Kripto bu kadar düşük düşüşe uygun olmayabilir.")
    settings = build(app, answers, best["_pairs"], best["yatirim_orani"], best["_band"])
    clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in results]
    chosen = {k: v for k, v in best.items() if not k.startswith("_")}
    return {"settings": settings, "chosen": chosen, "results": clean, "note": note}
