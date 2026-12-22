"""Eleme ve sınav.

Eleme  : Temmuz 2021 - Nisan 2025, coinlerin %70'i. Binlerce ayar burada yarışır.
Sınav  : elemede hiç kullanılmayan veri. En iyi 50 ayar bir sezonda YALNIZCA BİR KEZ girer:
           zaman  : Mayıs 2025'ten bugüne, bütün coinler
           coin   : elemede hiç görülmeyen %30 coin
           masraf : komisyon ve kayma iki katı
           zar    : zar atan 30 botun %95'inden iyi mi
           komşu  : ayarı bir basamak değişince de iyi mi (tek noktada parlayan ayar şanstır)
           şans   : DSR; denenen TÜM ayarların sayısı arttıkça çıta yükselir
"""

from __future__ import annotations

import calendar
import csv
import hashlib
import io
import json
import os
import random
import statistics
import time
from typing import Callable

from . import bot, istatistik
from .bot import DAY, Market
from .veri import read_json, write_atomic, write_json


def _ts(y: int, m: int, d: int = 1) -> int:
    return calendar.timegm((y, m, d, 0, 0, 0)) * 1000


ELEME = (_ts(2021, 7), _ts(2025, 5) - 1)
SINAV_START = _ts(2025, 5)
SEASON_TRIALS = 2000
SEASON_DAYS = 30
FINALISTS = 50
RANDOM_BOTS = 30
FLUSH_EVERY = 120
TESTS = {"zaman": "Yeni dönem", "coin": "Yeni coinler", "masraf": "Çift masraf", "zar": "Zar atanı geçme",
         "komsu": "Komşu ayarlar", "sans": "Şans testi"}
RESULT_COLS = ["skor", "getiri_usd", "yillik_usd", "getiri_tl", "dusus", "dusen_piyasa", "islem", "kazanma"]


def pools(symbols) -> tuple[frozenset, frozenset]:
    """Coinleri kalıcı olarak ikiye ayırır (adın özetine göre). BTC ve ETH hep eleme tarafındadır."""
    a, b = set(), set()
    for s in symbols:
        h = int(hashlib.sha1(s.encode()).hexdigest(), 16) % 100
        (a if s in ("BTC_TRY", "ETH_TRY") or h < 70 else b).add(s)
    return frozenset(a), frozenset(b)


class Tournament:
    def __init__(self, folder: str, seed: int | None = None):
        self.dir = os.path.join(folder, "reports", "ogrenme_1.4")
        os.makedirs(self.dir, exist_ok=True)
        self.trials_path = os.path.join(self.dir, "denemeler.jsonl")
        self.state = read_json(os.path.join(self.dir, "sezon.json"),
                               {"no": 1, "hedef": SEASON_TRIALS, "son_sinav": 0, "sinavlar": []})
        self.trials: dict[str, dict] = {}
        self._unsaved: list[str] = []
        self._near: set[str] = set()
        self._saved = time.time()
        try:
            with open(self.trials_path, encoding="utf-8") as f:
                for line in f:
                    try:
                        t = json.loads(line)
                        self.trials[t["id"]] = t
                    except (ValueError, KeyError):  # yarım kalmış son satır
                        continue
        except OSError:
            pass
        self.rng = random.Random(seed if seed is not None else time.time_ns())

    def save(self) -> None:
        write_json(os.path.join(self.dir, "sezon.json"), self.state)

    # --- eleme ------------------------------------------------------------------------
    @property
    def pending(self) -> int:
        return max(0, self.state["hedef"] - len(self.trials))

    def next_candidates(self, n: int, moods=None) -> list[dict]:
        """%60 tamamen yeni, %40 şimdiye kadarki en iyi %5'in yakın komşusu. Aynı ayar iki kez denenmez."""
        out, seen = [], set(self.trials)
        top = sorted(self.trials.values(), key=lambda t: -t["skor"])[: max(10, len(self.trials) // 20)]
        for _ in range(n * 50):
            if len(out) >= n:
                break
            if len(self.trials) >= 100 and self.rng.random() < 0.4:
                near = bot.neighbors(self.rng.choice(top)["p"], self.rng, 1, moods)
                p = near[0] if near else bot.sample(self.rng, moods)
                if near:
                    self._near.add(bot.key(p))
            else:
                p = bot.sample(self.rng, moods)
            k = bot.key(p)
            if k not in seen:
                seen.add(k)
                out.append(p)
        return out

    def add(self, p: dict, r: dict) -> dict:
        t = {"id": bot.key(p), "ts": int(time.time()), "p": p, "yakin": bot.key(p) in self._near, **{k: v for k, v in r.items() if k != "islemler"}}
        self.trials[t["id"]] = t
        self._unsaved.append(json.dumps(t, ensure_ascii=False) + "\n")
        if time.time() - self._saved >= FLUSH_EVERY:
            self.flush()
        return t

    def flush(self) -> None:
        """Denemeler toplu yazılır: her birinde OneDrive'ın dosyayı yeniden yüklemesi önlenir."""
        if self._unsaved:
            with open(self.trials_path, "a", encoding="utf-8") as f:
                f.write("".join(self._unsaved))
            self._unsaved.clear()
        self._saved = time.time()

    # --- sınav ------------------------------------------------------------------------
    def exam_due(self, now: float | None = None) -> bool:
        return self.pending == 0 and (now or time.time()) - self.state["son_sinav"] >= SEASON_DAYS * 86400

    def finalists(self, n: int = FINALISTS) -> list[dict]:
        """En iyi puanlılar; birbirinin kopyası gibi davrananlardan (haftalık ilişki > 0,97) yalnızca biri."""
        out: list[dict] = []
        for t in sorted(self.trials.values(), key=lambda t: -t["skor"]):
            if t["islem"] < bot.MIN_TRADES:
                continue
            if all(istatistik.corr(t["haftalik"], o["haftalik"]) < 0.97 for o in out):
                out.append(t)
                if len(out) >= n:
                    break
        return out

    def exam_jobs(self, finalists: list[dict], end: int, moods=None) -> list[tuple]:
        """(aday, sınav, ayar) işleri; hepsi bağımsız olduğundan paralel oynatılabilir."""
        rng = random.Random(self.state["no"])
        jobs = [("zar", str(i), bot.random_bot(i), "zaman") for i in range(RANDOM_BOTS)]
        for t in finalists:
            jobs += [(t["id"], "zaman", t["p"], "zaman"), (t["id"], "coin", t["p"], "coin"),
                     (t["id"], "masraf", t["p"], "masraf"), (t["id"], "eleme", t["p"], "eleme")]
            jobs += [(t["id"], f"komsu{i}", q, "zaman") for i, q in enumerate(bot.neighbors(t["p"], rng, 4, moods))]
        return jobs

    def grade(self, finalists: list[dict], results: dict[tuple[str, str], dict], m: Market, end: int) -> dict:
        """Sınav sonuçlarını notlandırır, sezonu kapatır, yenisini açar."""
        self.flush()
        _, pool_b = pools(m.first_month)
        marks = {n: bot.measure(c, m, SINAV_START, end) for n, c in bot.benchmarks(m, SINAV_START, end).items()}
        marks_b = {n: bot.measure(c, m, *ELEME) for n, c in bot.benchmarks(m, *ELEME, pool=pool_b).items()}
        dice = sorted(r["skor"] for (who, _), r in results.items() if who == "zar")
        dice95 = dice[min(int(len(dice) * 0.95), len(dice) - 1)] if dice else 0.0
        n = len(self.trials)
        srs = [istatistik.sharpe(t["haftalik"]) for t in self.trials.values()]
        var = statistics.variance(srs) if len(srs) > 1 else 0.0
        bar = max(marks["BTC al-bekle"]["skor"], marks["10 coinlik sepet"]["skor"])
        bar_b = marks_b["10 coinlik sepet"]["skor"]
        rows, trades = [], {}
        for t in finalists:
            r = {k[1]: v for k, v in results.items() if k[0] == t["id"]}
            near = [v["skor"] for k, v in r.items() if k.startswith("komsu")]
            dsr = istatistik.dsr(t["haftalik"], n, var)
            passed = {
                "zaman": r["zaman"]["skor"] > bar and r["zaman"]["getiri_usd"] > 0,
                "coin": r["coin"]["skor"] > bar_b,
                "masraf": r["masraf"]["skor"] > bar,
                "zar": r["zaman"]["skor"] > dice95,
                "komsu": bool(near) and statistics.median(near) > bar,
                "sans": dsr >= 0.95,
            }
            for x in r["eleme"].get("islemler", []) + r["zaman"].get("islemler", []):
                trades[(x[0], x[1], x[2])] = x
            rows.append({
                "id": t["id"], "p": t["p"], "eleme": _short(t), "zaman": _short(r["zaman"]), "coin": _short(r["coin"]),
                "masraf": _short(r["masraf"]), "komsu": round(statistics.median(near), 2) if near else None,
                "dsr": round(dsr, 4), "gecti": passed, "not": sum(passed.values()),
                "tam": all(passed.values()), "haftalik": r["zaman"]["haftalik"]})
        rows.sort(key=lambda x: (-x["not"], -x["zaman"]["skor"]))
        exam = {
            "no": self.state["no"], "ts": int(time.time()), "bas": SINAV_START, "bit": end, "deneme": n,
            "pbo": istatistik.pbo([t["haftalik"] for t in self.trials.values()]),
            "kiyas": {k: _short(v) for k, v in marks.items()}, "zar95": round(dice95, 2),
            "gecen": sum(r["tam"] for r in rows), "adaylar": rows, "tekrar": self.state["no"] > 1,
        }
        write_json(os.path.join(self.dir, f"sinav-{exam['no']:02d}.json"), {**exam, "islemler": list(trades.values())})
        self.state["sinavlar"].append({k: exam[k] for k in ("no", "ts", "deneme", "pbo", "gecen")})
        self.state.update(no=self.state["no"] + 1, son_sinav=int(time.time()), hedef=n + SEASON_TRIALS)
        self.save()
        return {**exam, "islemler": list(trades.values())}

    def last_exam(self) -> dict | None:
        if not self.state["sinavlar"]:
            return None
        return read_json(os.path.join(self.dir, f"sinav-{self.state['sinavlar'][-1]['no']:02d}.json"), None)

    # --- ne öğrendik --------------------------------------------------------------------
    def lessons(self, min_n: int = 20) -> list[dict]:
        """Her ayar için değer bazında ortanca puan. Yalnızca rastgele seçilenler sayılır: iyi botların yakınından
        seçilenler, o botların ayarlarını olduğundan iyi gösterirdi."""
        groups: dict[str, dict] = {}
        for t in self.trials.values():
            if t.get("yakin"):
                continue
            for k, v in t["p"].items():
                name = k if k in bot.COMMON or k == "strategy_name" else f"{t['p']['strategy_name']}.{k}"
                groups.setdefault(name, {}).setdefault(str(v), []).append(t["skor"])
        out = []
        for name, vals in groups.items():
            rows = [{"deger": v, "n": len(x), "ortanca": round(statistics.median(x), 2)} for v, x in vals.items()
                    if len(x) >= min_n]
            if len(rows) > 1:
                rows.sort(key=lambda r: -r["ortanca"])
                out.append({"ayar": name, "etki": round(rows[0]["ortanca"] - rows[-1]["ortanca"], 2), "degerler": rows})
        return sorted(out, key=lambda x: -x["etki"])

    def export(self) -> None:
        """Bütün denemeler tek CSV'de (elenenler dahil)."""
        cols = sorted({k for t in self.trials.values() for k in t["p"]})
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "zaman", *RESULT_COLS, "sharpe_haftalik", "donem_skorlari", *cols])
        for t in self.trials.values():
            w.writerow([t["id"], time.strftime("%Y-%m-%d %H:%M", time.localtime(t["ts"])), *(t.get(c) for c in RESULT_COLS),
                        round(istatistik.sharpe(t["haftalik"]), 4), " ".join(map(str, t["donemler"])),
                        *(t["p"].get(c, "") for c in cols)])
        write_atomic(os.path.join(self.dir, "denemeler.csv"), "\ufeff" + buf.getvalue())


def _short(r: dict) -> dict:
    return {k: r[k] for k in RESULT_COLS}


def run_job(m: Market, p: dict, kind: str, end: int, pool_a: frozenset, pool_b: frozenset) -> dict:
    if kind == "eleme":
        return bot.evaluate(p, m, *ELEME, pool=pool_a, with_trades=True)
    if kind == "coin":
        return bot.evaluate(p, m, *ELEME, pool=pool_b)
    return bot.evaluate(p, m, SINAV_START, end, with_trades=kind == "zaman", cost=2.0 if kind == "masraf" else 1.0)


def trade_groups(trades: list, m: Market, min_n: int = 10) -> dict[str, list[dict]]:
    """Tekrarsız işlemler: coin, yıl, piyasa ve çıkış nedenine göre başarı."""
    out = {}
    keys: dict[str, Callable] = {
        "coin": lambda x: x[0].split("~")[0], "yil": lambda x: time.strftime("%Y", time.gmtime(x[2] / 1000)),
        "piyasa": lambda x: "Yükselen piyasa" if m.good_mood("btc200", x[1]) else "Düşen piyasa",
        "cikis": lambda x: x[4]}
    for name, fn in keys.items():
        g: dict[str, list[float]] = {}
        for x in trades:
            g.setdefault(fn(x), []).append(x[3])
        out[name] = sorted(({"ad": k, "islem": len(v), "basari": round(sum(a > 0 for a in v) / len(v) * 100, 1),
                             "ortalama": round(statistics.fmean(v), 2)} for k, v in g.items() if len(v) >= min_n),
                           key=lambda r: r["ad"] if name == "yil" else -r["ortalama"])
    return out
