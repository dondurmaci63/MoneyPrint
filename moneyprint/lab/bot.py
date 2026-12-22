"""Sahte botlar: yöntem ve ayar uzayı, tek bir botun geçmişte ya da canlı ligde oynatılması ve puanı.

Öğrenme modu Ayarlar sekmesini hiç okumaz: her botun bütün ayarı burada üretilen `p` sözlüğündedir.
Yöntemler üç aileden gelir: hazır stratejiler (SPACE'in ilk dördü), kuralını kendi kuran ve veriden öğrenen botlar
("kural", "model") ve birkaç botun parayı eşit bölüştüğü "takim".
Bütün ölçüler dolar bazındadır (TL getirisi USDT/TRY'ye bölünür); TL'nin değer kaybı başarı gibi görünmesin.
"""

from __future__ import annotations

import bisect
import collections
import dataclasses
import functools
import hashlib
import json
import random
import statistics
import time
from types import SimpleNamespace
from typing import Callable, Iterable

import numpy as np

from ..backtest import run_backtest
from ..config import Settings
from ..engine import CASH_SYMBOL
from ..indicators import atr, ema
from ..models import Candle
from ..strategy import BaseStrategy, Signal
from . import ozellik

DAY = 86_400_000
WEEK = 7 * DAY
CAPITAL = 10_000.0
FEE = 0.001
SLIPPAGE = 0.0015  # küçük TRY paritelerinde fiyat kayması; 1.3'teki %0,05 fazla iyimserdi
DELIST = 3 * DAY
MIN_TRADES = 15
QUICK = 364 * DAY  # erken eleme bu kadarlık bölümde yapılır
EXTRA_MOODS = ("haber", "korku", "fonlama")  # mumlardan değil dış kaynaktan gelen filtreler

COMMON = {
    "interval": ["1d", "4h"],
    "coin_k": [3, 5, 8, 12],
    "coin_secim": ["hacim", "koklu", "koklu", "btc_eth"],
    "exposure": [0.5, 0.75, 1.0],
    "max_pos": [2, 4, 8],
    "cash_usdt": [True, True, False],
    "stop_atr": [1.5, 2.0, 3.0, 4.0, 6.0, 8.0],
    "take_profit_atr": [3.0, 5.0, 8.0, 1000.0, 1000.0],
    "trailing_atr": [0.0, 0.0, 2.0, 3.0, 5.0],
    "vol_target": [0.0, 0.0, 0.03, 0.05],
    "market_filter": ["yok", "yok", "btc50", "btc200", "genislik", "haber", "korku", "fonlama"],
    "max_dd_pct": [0.0, 0.0, 0.10, 0.20],
    "cooldown_candles": [0, 3, 8],
}
SPACE = {
    "regime": {"regime_lengths": ["10,20,50,100", "15,30,60,120", "20,30,50,100", "20,50,100,200", "50,100,150,200"],
               "regime_buy_votes": [2, 3, 4], "regime_sell_votes": [0, 1, 2]},
    "trend": {"ema_fast": [5, 8, 12, 20], "ema_slow": [20, 30, 50], "ema_trend": [50, 100, 200],
              "rsi_max_entry": [65.0, 75.0, 100.0]},
    "meanrev": {"bb_period": [14, 20, 30], "bb_k": [1.5, 2.0, 2.5], "rsi_low": [30.0, 40.0, 50.0],
                "ema_trend": [50, 100, 200]},
    "breakout": {"donchian": [10, 20, 40, 55], "ema_trend": [50, 100, 200], "rsi_max_entry": [70.0, 85.0, 100.0]},
}
OWN = ("kural", "model")  # yalnızca günlük mum
SPACE["kural"] = {"interval": ["1d"], "sat_kural": ["herhangi", "hepsi"]}
SPACE["model"] = {"interval": ["1d"], "tur": ["dogrusal", "agac"], "bilgi": ["fiyat", "piyasa", "haber", "hepsi"],
                  "ufuk": [3, 7, 14, 30], "egitim": [0, 1, 2], "esik": [0.6, 0.7, 0.8, 0.9, 0.95], "cikis": [0.2, 0.35, 0.5]}
METHODS = [*SPACE, "takim"]
MAX_BUY, MAX_SELL, TEAM = 4, 2, 4
NAMES = {"regime": "Rejim", "trend": "Trend", "meanrev": "Dip", "breakout": "Kırılım", "random": "Zar",
         "kural": "Kural", "model": "Model", "takim": "Takım"}
STARTERS = [
    {"strategy_name": "regime", "interval": "1d", "coin_k": 5, "coin_secim": "koklu", "exposure": 1.0, "max_pos": 8, "cash_usdt": True,
     "stop_atr": 6.0, "take_profit_atr": 1000.0, "trailing_atr": 0.0, "vol_target": 0.0, "market_filter": "yok",
     "max_dd_pct": 0.0, "cooldown_candles": 0, "regime_lengths": "20,30,50,100", "regime_buy_votes": 3,
     "regime_sell_votes": 1},
    {"strategy_name": "trend", "interval": "4h", "coin_k": 8, "coin_secim": "koklu", "exposure": 1.0, "max_pos": 4, "cash_usdt": True,
     "stop_atr": 3.0, "take_profit_atr": 1000.0, "trailing_atr": 3.0, "vol_target": 0.0, "market_filter": "btc50",
     "max_dd_pct": 0.0, "cooldown_candles": 3, "ema_fast": 12, "ema_slow": 30, "ema_trend": 100,
     "rsi_max_entry": 75.0},
    {"strategy_name": "meanrev", "interval": "4h", "coin_k": 8, "coin_secim": "koklu", "exposure": 0.75, "max_pos": 4, "cash_usdt": True,
     "stop_atr": 3.0, "take_profit_atr": 5.0, "trailing_atr": 0.0, "vol_target": 0.0, "market_filter": "btc200",
     "max_dd_pct": 0.0, "cooldown_candles": 3, "bb_period": 20, "bb_k": 2.0, "rsi_low": 40.0, "ema_trend": 100},
    {"strategy_name": "breakout", "interval": "1d", "coin_k": 8, "coin_secim": "koklu", "exposure": 1.0, "max_pos": 4, "cash_usdt": True,
     "stop_atr": 3.0, "take_profit_atr": 1000.0, "trailing_atr": 3.0, "vol_target": 0.0, "market_filter": "genislik",
     "max_dd_pct": 0.0, "cooldown_candles": 0, "donchian": 20, "ema_trend": 50, "rsi_max_entry": 85.0},
]


def random_bot(seed: int) -> dict:
    """Zar atan bot, tipik bir pozisyon düzeniyle (tohum ayarı da değiştirir)."""
    rng = random.Random(f"zar{seed}")
    return {"strategy_name": "random", "random_seed": seed, "interval": rng.choice(["1d", "4h"]),
            "coin_k": rng.choice([5, 8]), "coin_secim": "koklu", "exposure": 1.0, "max_pos": 4, "cash_usdt": True, "stop_atr": 4.0,
            "take_profit_atr": 1000.0, "trailing_atr": 0.0, "vol_target": 0.0, "market_filter": "yok",
            "max_dd_pct": 0.0, "cooldown_candles": 0}


def key(p: dict) -> str:
    return hashlib.sha1(json.dumps(p, sort_keys=True).encode()).hexdigest()[:10]


def valid(p: dict) -> bool:
    if p["strategy_name"] == "takim":
        return 2 <= len(p["uyeler"]) <= TEAM and len({key(q) for q in p["uyeler"]}) == len(p["uyeler"])
    if p["strategy_name"] == "kural":
        return bool(p["al"]) and bool(p["sat"]) and all(len({c[0] for c in p[k]}) == len(p[k]) for k in ("al", "sat"))
    if p["strategy_name"] == "model":
        return p["cikis"] < p["esik"]
    if p["strategy_name"] == "regime":
        return p["regime_sell_votes"] < p["regime_buy_votes"]
    if p["strategy_name"] == "trend":
        return p["ema_fast"] < p["ema_slow"] <= p["ema_trend"]
    return True


def space_of(p: dict) -> dict:
    return {**COMMON, **SPACE[p["strategy_name"]]}


def _condition(rng: random.Random, names: list[str]) -> list:
    n = rng.choice(names)
    return [n, rng.choice("<>"), rng.choice(ozellik.grid(n))]


def _own(p: dict) -> bool:
    return p["strategy_name"] in OWN


def sample(rng: random.Random, moods: Iterable[str] | None = None, method: str | None = None,
           infos: list[str] | None = None, elites: list[dict] | None = None) -> dict:
    """Rastgele bot. moods: verisi inmiş piyasa filtreleri (haber geçmişi inmediyse o filtre denenmez).
    infos: kuralların kurulabileceği bilgiler. elites: takım kurulacak denenmiş botlar."""
    name = method or rng.choice([k for k in SPACE if k not in OWN])
    if name == "takim":
        pool = [e for e in elites or [] if e["strategy_name"] != "takim"]
        for _ in range(20):
            if len({key(e) for e in pool}) < 2:
                break
            p = {"strategy_name": "takim", "uyeler": sorted(rng.sample(pool, min(len(pool), rng.randint(2, TEAM))), key=key)}
            if valid(p):
                return p
        name = "model"
    while True:
        p = {"strategy_name": name, **{k: rng.choice(v) for k, v in {**COMMON, **SPACE[name]}.items()}}
        if name == "kural":
            names = infos or list(ozellik.COIN)
            p["al"] = sorted(_condition(rng, names) for _ in range(rng.randint(1, MAX_BUY)))
            p["sat"] = sorted(_condition(rng, names) for _ in range(rng.randint(1, MAX_SELL)))
        if valid(p) and (moods is None or p["market_filter"] == "yok" or p["market_filter"] in moods):
            return p


def _rewrites(p: dict, rng: random.Random, infos: list[str]) -> list[dict]:
    """Kuralın kendisini değiştirir: sınır bir basamak kayar, koşul eklenir, çıkar ya da yenisiyle değişir."""
    out = []
    for side, limit in (("al", MAX_BUY), ("sat", MAX_SELL)):
        cs = p[side]
        for i, (n, op, x) in enumerate(cs):
            rest, g = cs[:i] + cs[i + 1:], ozellik.grid(n)
            j = min(range(len(g)), key=lambda q: abs(g[q] - x))
            out += [{**p, side: sorted(rest + [[n, op, g[q]]])} for q in (j - 1, j + 1) if 0 <= q < len(g)]
            out.append({**p, side: sorted(rest + [_condition(rng, infos)])})
            if rest:
                out.append({**p, side: rest})
        if len(cs) < limit:
            out.append({**p, side: sorted(cs + [_condition(rng, infos)])})
    return out


def neighbors(p: dict, rng: random.Random, n: int, moods: Iterable[str] | None = None,
              infos: list[str] | None = None) -> list[dict]:
    """Tek ayarı bir basamak değişmiş komşular."""
    out = {}
    if p["strategy_name"] == "takim":  # üyelerden biri kendi komşusuyla değişir
        for i, q in enumerate(p["uyeler"]):
            for nb in neighbors(q, rng, 2, moods, infos):
                t = {**p, "uyeler": sorted(p["uyeler"][:i] + [nb] + p["uyeler"][i + 1:], key=key)}
                if valid(t):
                    out[key(t)] = t
        items = list(out.values())
        return rng.sample(items, min(n, len(items)))
    for k, vals in space_of(p).items():
        if k == "market_filter" and moods is not None:
            vals = [v for v in vals if v == "yok" or v in moods]
        vs = list(dict.fromkeys(vals))
        i = vs.index(p[k]) if p[k] in vs else 0
        for j in (i - 1, i + 1):
            if 0 <= j < len(vs):
                q = {**p, k: vs[j]}
                if valid(q):
                    out[key(q)] = q
    if p["strategy_name"] == "kural":
        for q in _rewrites(p, rng, infos or list(ozellik.COIN)):
            if valid(q) and key(q) != key(p):
                out[key(q)] = q
    items = list(out.values())
    return rng.sample(items, min(n, len(items)))


def cross(a: dict, b: dict, rng: random.Random) -> dict | None:
    """İki iyi botun karışımı: her ayar birinden gelir. Strateji a'nınkidir, b'den yalnızca ortak ayarlar alınır."""
    if "takim" in (a["strategy_name"], b["strategy_name"]):
        members = {key(q): q for t in (a, b) for q in (t["uyeler"] if t["strategy_name"] == "takim" else [t])}
        p = {"strategy_name": "takim", "uyeler": sorted(rng.sample(list(members.values()), min(TEAM, len(members))), key=key)}
        return p if valid(p) and p != a and p != b else None
    same = a["strategy_name"] == b["strategy_name"]
    p = {k: (b[k] if k in b and (same or k in COMMON and not (k == "interval" and _own(a))) and rng.random() < 0.5 else v)
         for k, v in a.items()}
    return p if valid(p) and p != a and p != b else None


def to_settings(p: dict, capital: float = CAPITAL) -> Settings:
    names = {f.name for f in dataclasses.fields(Settings)}
    if _own(p):
        p = {**p, "strategy_name": "regime"}  # sinyaller OwnStrategy'den gelir, motorun geri kalanı aynıdır
    slots = min(2 if p["coin_secim"] == "btc_eth" else p["coin_k"], p["max_pos"])
    return Settings(
        mode="paper", initial_capital=capital, reinvest_ratio=1.0, fee_rate=FEE, sizing="allocation",
        max_position_pct=p["exposure"] / slots, max_open_positions=slots, daily_loss_limit=10.0, kill_drawdown=0.0,
        stoploss_guard_count=0, regime_ensemble=True, max_dd_lookback=30, guard_pause_candles=10,
        **{k: v for k, v in p.items() if k in names})


def base_symbol(sym: str) -> str:
    return sym.split("~")[0]


def quarter(ts: int) -> str:
    return _quarter(ts // DAY)


@functools.lru_cache(maxsize=None)
def _quarter(day: int) -> str:
    t = time.gmtime(day * 86400)
    return f"{t.tm_year}Q{(t.tm_mon - 1) // 3 + 1}"


class OwnStrategy(BaseStrategy):
    """Kural kuran ve öğrenen botların sinyali: günlük al/sat dizileri önceden hesaplanmıştır."""
    warmup = 36

    def at(self, d, i, in_position):
        price, a = d["close"][i], d["atr"][i]
        if a is None:
            return Signal("hold", price, reason="yetersiz veri")
        if in_position:
            return Signal("sell", price, reason=d["sat_neden"]) if d["sat"][i] else Signal("hold", price)
        return dataclasses.replace(self._buy(price, a, d["al_neden"]), atr=a) if d["al"][i] else Signal("hold", price)


class Market:
    """Bellekteki piyasa: mumlar, o günkü coin listesi (hayatta kalma yanılgısı olmadan) ve piyasa havası."""

    def __init__(self, candles: dict[str, dict[str, list[Candle]]], universe: dict[str, list[str]],
                 extra_mood: dict | None = None):
        self.universe = universe
        self.cash = {iv: d.get(CASH_SYMBOL, []) for iv, d in candles.items()}
        self.candles = {iv: {k: v for k, v in sorted(d.items()) if k != CASH_SYMBOL and v} for iv, d in candles.items()}
        self.usd_days = [c.close_time for c in self.cash["1d"]]
        self.usd_vals = [c.close for c in self.cash["1d"]]
        self._cache: collections.OrderedDict = collections.OrderedDict()
        self._allowed: dict = {}
        self._atrs: dict[str, dict] = {}
        self._base: dict[str, dict] = {}
        self._quarters = sorted(universe)
        self.first_month = {}
        for k, v in self.candles["1d"].items():
            b, mon = base_symbol(k), time.strftime("%Y-%m", time.gmtime(v[0].open_time / 1000))
            self.first_month[b] = min(mon, self.first_month.get(b, mon))
        self.data_start = min(self.first_month.values(), default="")  # veri buradan başlıyor, coin daha eski olabilir
        self.mood = self._moods()
        self.mood.update(extra_mood or {})
        self.bilgi: ozellik.Bilgi | None = None  # attach() ile gelir
        self.tahmin = None
        self.btc_weeks: list[float] | None = None  # sınav dönemindeki haftalık BTC getirisi
        # sınav sonu: hâlâ işlem gören coinlerin çoğunun verisinin ulaştığı gün
        lasts = sorted(v[-1].close_time for v in self.candles["1d"].values())
        lasts = [t for t in lasts if t >= lasts[-1] - 60 * DAY]
        self.archive_end = lasts[len(lasts) // 5] if lasts else 0

    def append(self, sym: str, interval: str, candles: list[Candle]) -> None:
        """Canlıda yeni kapanan mumları ekler; bu coinin gösterge önbelleği yenilenir."""
        if sym == CASH_SYMBOL:
            self.cash[interval].extend(candles)
            if interval == "1d":
                self.usd_days += [c.close_time for c in candles]
                self.usd_vals += [c.close for c in candles]
            return
        d = self.candles[interval]
        names = [k for k in d if base_symbol(k) == sym]
        k = max(names, key=lambda k: d[k][-1].close_time) if names else sym
        d.setdefault(k, []).extend(candles)
        self._base.pop(k, None)
        for sig in [s for s in self._cache if s[0] == interval and s[1] == k]:
            del self._cache[sig]

    def refresh_moods(self, extra: dict | None = None) -> None:
        self.mood = {**self._moods(), **(extra or {})}

    # --- coin listesi ------------------------------------------------------------------
    def coins_at(self, ts: int, k: int, pool: frozenset | None = None, how: str = "hacim") -> frozenset:
        """ts anındaki üç aylık listeden k coin (liste yalnızca önceki dönemin hacmiyle kurulur).

        hacim: en yüksek hacimliler. koklu: çeyrek başında en az bir yıldır işlem görenler. btc_eth: yalnızca ikisi
        (ayrılmış coin sınavında BTC/ETH olmadığından yerine iki köklü coin kullanılır).
        """
        q = quarter(ts)
        ck = (q, k, pool, how)
        if ck not in self._allowed:
            i = bisect.bisect_right(self._quarters, q) - 1
            ranked = self.universe[self._quarters[i]] if i >= 0 else []
            ranked = [s for s in ranked if pool is None or s in pool]
            if how == "btc_eth" and (pool is None or "BTC_TRY" in pool):
                ranked = ["BTC_TRY", "ETH_TRY"]
            elif how != "hacim":
                y, n = int(q[:4]), int(q[-1])
                old = f"{y - 1}-{3 * n - 2:02d}"
                ranked = [s for s in ranked if self.first_month.get(s, "9999") <= max(old, self.data_start)]
                k = 2 if how == "btc_eth" else k
            self._allowed[ck] = frozenset(ranked[:k])
        return self._allowed[ck]

    def symbols_between(self, start: int, end: int, k: int, pool: frozenset | None,
                        how: str = "hacim") -> set[str]:
        out, t = set(), start
        while t <= end:
            out |= self.coins_at(t, k, pool, how)
            t += 30 * DAY
        return out | self.coins_at(end, k, pool, how)

    def usd(self, ts: int) -> float:
        i = bisect.bisect_right(self.usd_days, ts) - 1
        return self.usd_vals[max(i, 0)] if self.usd_vals else 1.0

    # --- piyasa havası (yalnızca kapanmış günlük mumlar) -------------------------------------
    def _moods(self) -> dict[str, tuple[list[int], list[bool]]]:
        out = {}
        btc = self.candles["1d"].get("BTC_TRY", [])
        closes = [c.close / self.usd(c.close_time) for c in btc]
        for n in (50, 200):
            e = ema(closes, n)
            out[f"btc{n}"] = ([c.close_time for c in btc], [bool(x and c > x) for c, x in zip(closes, e)])
        up, total = collections.Counter(), collections.Counter()
        for cs in self.candles["1d"].values():
            e = ema([c.close for c in cs], 50)
            for c, x in zip(cs, e):
                if x:
                    total[c.close_time] += 1
                    up[c.close_time] += c.close > x
        ts = sorted(total)
        out["genislik"] = (ts, [up[t] * 2 > total[t] for t in ts])
        return out

    def good_mood(self, name: str, ts: int) -> bool:
        days, ok = self.mood[name]
        i = bisect.bisect_right(days, ts) - 1
        if name in EXTRA_MOODS and (i < 0 or ts - days[i] > 45 * DAY):
            return True  # o tarihte bu veri yok: filtre karışmaz
        return ok[i] if i >= 0 else False

    # --- kendi kuralını kuran ve öğrenen botlar --------------------------------------------
    def attach(self, sources: dict | None = None, pool: frozenset | None = None, folder: str = "") -> None:
        """Bilgi panelini ve model tahminlerini hazırlar. pool: modellerin eğitilebileceği coinler."""
        from .model import Tahmin
        self.bilgi = ozellik.Bilgi(self, sources)
        self.tahmin = Tahmin(self.bilgi, pool if pool is not None else frozenset(self.first_month), folder)

    def infos(self) -> list[str]:
        return self.bilgi.names if self.bilgi else list(ozellik.COIN)

    def own_signals(self, p: dict):
        """run_backtest'in prepare'i: bir coinin al/sat dizileri."""
        if self.bilgi is None:
            self.attach()
        b, scores = self.bilgi, self.tahmin.get(p) if p["strategy_name"] == "model" else None
        market = {n for n in b.names if n not in ozellik.COIN}

        def test(f: np.ndarray, cond: list, missing: bool) -> np.ndarray:
            n, op, x = cond
            if n not in b.row:  # kaynağı henüz inmemiş bilgi
                return np.full(f.shape[1], missing)
            v = f[b.row[n]]
            with np.errstate(invalid="ignore"):
                ok = v > x if op == ">" else v < x
            return np.where(np.isnan(v), missing if n in market else False, ok)

        def fn(_strategy, sym, candles):
            base = self._base.get(sym)
            if base is None:
                base = self._base[sym] = {"close": [c.close for c in candles], "atr": atr(candles, 14)}
            if scores is not None:
                v = np.nan_to_num(scores[sym], nan=-1.0) if sym in scores else np.full(len(candles), -1.0)
                buy, sell = v >= p["esik"], (v >= 0) & (v <= p["cikis"])
                why = ("model: yükseliş bekliyor", "model: beklenti düştü")
            else:
                f = b.coin(sym)
                buy = np.all([test(f, c, True) for c in p["al"]], axis=0)
                hits = [test(f, c, False) for c in p["sat"]]
                sell = np.all(hits, axis=0) if p["sat_kural"] == "hepsi" else np.any(hits, axis=0)
                buy &= ~sell
                why = ("kural: alış koşulları tamam", "kural: satış koşulu")
            return {**base, "al": buy.tolist(), "sat": sell.tolist(), "al_neden": why[0], "sat_neden": why[1]}
        return fn

    # --- gösterge önbelleği --------------------------------------------------------------
    def atrs(self, interval: str) -> dict:
        d = self._atrs.setdefault(interval, {})
        if len(d) > 200_000:  # bellek sınırı
            d.clear()
        return d

    def prepare(self, interval: str):
        def fn(strategy, sym, candles):
            s = strategy.s
            sig = (interval, sym, s.strategy_name, s.ema_trend, *{
                "regime": (s.regime_lengths,), "trend": (s.ema_fast, s.ema_slow), "meanrev": (s.bb_period, s.bb_k),
                "random": (s.random_seed,)}.get(s.strategy_name, ()))
            if sig not in self._cache:
                self._cache[sig] = strategy.prepare(candles)
                if len(self._cache) > 60:  # fazlası hız kazandırmıyor, süreç başına yüzlerce MB yiyor
                    self._cache.popitem(last=False)
            else:
                self._cache.move_to_end(sig)
            return self._cache[sig]
        return fn


def play(p: dict, m: Market, start: int, end: int, pool: frozenset | None = None, *, close_end: bool = True,
         news_ok: Callable[[str, int], bool] | None = None, cost: float = 1.0, check=None):
    """Botu [start, end] aralığında oynatır, motoru döndürür. Canlı lig de aynı kodla yeniden oynatılır."""
    if p["strategy_name"] == "takim":  # para üyelere eşit bölünür, her üye kendi payını yönetir
        parts = [play(q, m, start, end, pool, close_end=close_end, news_ok=news_ok, cost=cost) for q in p["uyeler"]]
        curves = [dict(daily(e.equity_curve, start, end)) for e in parts]
        return SimpleNamespace(equity_curve=[(t, statistics.fmean([c[t] for c in curves])) for t in curves[0]],
                               trades=[t for e in parts for t in e.trades])
    s = dataclasses.replace(to_settings(p), fee_rate=FEE * cost)
    iv, k, mood, how = p["interval"], p["coin_k"], p["market_filter"], p["coin_secim"]
    names = m.symbols_between(start, end, k, pool, how)
    data = {sym: cs for sym, cs in m.candles[iv].items()
            if base_symbol(sym) in names and cs[0].close_time <= end and cs[-1].close_time >= start}
    if s.cash_usdt and m.cash[iv]:
        data[CASH_SYMBOL] = m.cash[iv]

    base = {sym: base_symbol(sym) for sym in data}
    now, coins = -1, frozenset()

    def allow(sym: str, ts: int) -> bool:
        nonlocal now, coins
        if ts != now:  # aynı anda bütün coinler için tek sorgu
            now = ts
            coins = m.coins_at(ts, k, pool, how) if mood == "yok" or m.good_mood(mood, ts) else frozenset()
        return base[sym] in coins and (news_ok is None or news_ok(base[sym], ts))

    return run_backtest(s, data, start_ts=start, end_ts=end, slippage=SLIPPAGE * cost, allow=allow,
                        prepare=m.own_signals(p) if _own(p) else m.prepare(iv), strategy=OwnStrategy if _own(p) else None,
                        close_end=close_end, delist_ms=DELIST, atr_cache=m.atrs(iv), check=check)


# --- eğri ve puan ----------------------------------------------------------------------
def daily(curve: Iterable[tuple[int, float]], start: int, end: int, capital: float = CAPITAL) -> list[tuple[int, float]]:
    """Her gün sonu için son değer (boş günler önceki değerle dolar)."""
    by_day = {t // DAY: v for t, v in curve}
    out, last = [], capital
    for d in range(start // DAY, end // DAY + 1):
        last = by_day.get(d, last)
        out.append(((d + 1) * DAY - 1, last))
    return out


def drawdown(vals: Iterable[float]) -> float:
    peak = dd = 0.0
    for v in vals:
        peak = max(peak, v)
        if peak > 0:
            dd = max(dd, (peak - v) / peak)
    return dd * 100


def measure(curve, m: Market, start: int, end: int, trades: Iterable = ()) -> dict:
    """Puan = altı aylık dönemlerin (dolar getirisi - düşüşün dörtte biri) ortalaması - dalgalanmanın dörtte
    biri - düşen piyasadaki yıllık zararın dörtte biri. Tek bir parlak dönemle yüksek puan alınamaz."""
    tl = daily(curve, start, end)
    usd0 = m.usd(tl[0][0])
    usd = [(t, v / m.usd(t) * usd0) for t, v in tl]
    vals = [v for _, v in usd]
    n = max(1, round((end - start) / (182 * DAY)))
    size = max(2, len(vals) // n)
    periods = []
    for i in range(n):
        part = vals[max(i * size - 1, 0): (i + 1) * size if i < n - 1 else len(vals)]
        if len(part) > 1 and part[0] > 0:
            periods.append((part[-1] / part[0] - 1) * 100 - 0.25 * drawdown(part))
    bear, bear_days = 1.0, 0
    for (t0, a), (_, b) in zip(usd, usd[1:]):
        if not m.good_mood("btc200", t0):
            bear *= b / a if a > 0 else 1.0
            bear_days += 1
    years = max((end - start) / (365.25 * DAY), 1e-6)
    bear_year = (max(bear, 1e-9) ** (365.25 / bear_days) - 1) * 100 if bear_days > 30 else 0.0
    trades = list(trades)
    score = statistics.fmean(periods) - 0.25 * statistics.pstdev(periods) + 0.25 * min(0.0, bear_year)
    weekly = [v for v in vals[::7]]
    return {
        "skor": round(score, 2), "getiri_tl": round((tl[-1][1] / CAPITAL - 1) * 100, 1),
        "getiri_usd": round((vals[-1] / CAPITAL - 1) * 100, 1),
        "yillik_usd": round((max(vals[-1] / CAPITAL, 1e-9) ** (1 / years) - 1) * 100, 1),
        "dusus": round(drawdown(vals), 1), "dusen_piyasa": round(bear_year, 1), "islem": len(trades),
        "kazanma": round(sum(t.pnl > 0 for t in trades) / len(trades) * 100, 1) if trades else 0.0,
        "donemler": [round(x, 1) for x in periods],
        "haftalik": [round(b / a - 1, 5) if a > 0 else 0.0 for a, b in zip(weekly, weekly[1:])],
    }


def evaluate(p: dict, m: Market, start: int, end: int, pool: frozenset | None = None, with_trades: bool = False,
             cost: float = 1.0, strict: bool = True, floor: float | None = None) -> dict:
    """strict=False: kısa bir sınav döneminde az işlem cezalandırılmaz (ceza dönemler birleşince verilir).
    floor: ilk yılın puanı bunun altındaysa deneme orada biter ("elendi")."""
    first, stop = {}, start + QUICK - 1

    def hopeless(e) -> bool:
        first.update(measure(e.equity_curve, m, start, stop, e.trades))
        return first["skor"] < floor
    quick = floor is not None and p["strategy_name"] != "takim"
    e = play(p, m, start, end, pool, cost=cost, check=(stop, hopeless) if quick else None)
    if first and first["skor"] < floor:
        return {**first, "ilk": first["skor"], "haftalik": [], "elendi": True}
    r = measure(e.equity_curve, m, start, end, e.trades)
    if strict and too_few(len(e.trades), end - start):
        r["skor"] = round(r["skor"] - 20, 2)  # çok az işlemle gelen sonuç kanıt sayılmaz
    if first:
        r["ilk"] = first["skor"]
    if with_trades:
        r["islemler"] = [[t.symbol, t.opened_at, t.closed_at, round(t.pnl / (t.entry_price * t.qty) * 100, 2),
                          t.reason.split(":")[0]] for t in e.trades if t.entry_price * t.qty > 0]
    return r


def too_few(trades: int, span: int) -> bool:
    return trades < MIN_TRADES * span / (365.25 * DAY) / 3


def merge(rs: list[dict], span: int = 0) -> dict:
    """Birbirinden ayrı dönemlerin sonuçları tek sonuç olur: puan ve getiri ortalama, düşüş en kötüsü."""
    n = sum(r["islem"] for r in rs)
    mean = {k: round(statistics.fmean([r[k] for r in rs]), 2)
            for k in ("skor", "getiri_tl", "getiri_usd", "yillik_usd", "dusen_piyasa")}
    if span and too_few(n, span):
        mean["skor"] = round(mean["skor"] - 20, 2)
    return {**mean, "dusus": max(r["dusus"] for r in rs), "islem": n,
            "kazanma": round(sum(r["kazanma"] * r["islem"] for r in rs) / n, 1) if n else 0.0,
            "donemler": [r["skor"] for r in rs], "haftalik": [x for r in rs for x in r["haftalik"]],
            **({"islemler": [x for r in rs for x in r["islemler"]]} if all("islemler" in r for r in rs) else {})}


def hold_curve(m: Market, symbols: Iterable[str], start: int, end: int) -> list[tuple[int, float]]:
    """Eşit dağıtıp bekleme. Listeden kalkan coin son fiyatından satılmış sayılır, komisyon ve kayma düşülür."""
    maps = {}
    for s in symbols:
        cs = m.cash["1d"] if s == CASH_SYMBOL else m.candles["1d"].get(s, [])
        pts = {c.close_time // DAY: c.close for c in cs if start <= c.close_time <= end}
        if pts:
            maps[s] = pts
    if not maps:
        return [(start, CAPITAL), (end, CAPITAL)]
    first = {s: pts[min(pts)] for s, pts in maps.items()}
    last, out, cost = dict(first), [], (1 - FEE) * (1 - SLIPPAGE)
    for d in range(start // DAY, end // DAY + 1):
        for s, pts in maps.items():
            last[s] = pts.get(d, last[s])
        out.append(((d + 1) * DAY - 1, CAPITAL * cost * statistics.fmean([last[s] / first[s] for s in maps])))
    return out


def basket_curve(m: Market, start: int, end: int, k: int = 10, pool: frozenset | None = None) -> list[tuple[int, float]]:
    """Her üç ayda bir o günkü en büyük k coine yeniden eşit dağıtılan sepet."""
    out, value, t = [], CAPITAL, start
    while t <= end:
        q = quarter(t)
        stop = t
        while stop + DAY <= end and quarter(stop + DAY) == q:
            stop += DAY
        part = hold_curve(m, sorted(m.coins_at(t, k, pool)), t, stop)
        out += [(ts, v / CAPITAL * value) for ts, v in part]
        value = out[-1][1]
        t = stop + DAY
    return out


def benchmarks(m: Market, start: int, end: int, pool: frozenset | None = None) -> dict[str, list]:
    return {"BTC al-bekle": hold_curve(m, ["BTC_TRY"], start, end),
            "10 coinlik sepet": basket_curve(m, start, end, pool=pool),
            "USDT'de bekle": hold_curve(m, [CASH_SYMBOL], start, end)}
