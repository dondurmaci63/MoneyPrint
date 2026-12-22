"""Eğitim turları ve sınavlar. Hepsi geçmiş veride çalışır; canlı deneme 1.7'ye bırakıldı.

Eğitim : Temmuz 2021 - Nisan 2025, TRY coinlerinin %70'i. Her turda binlerce ayar yarışır: yarısı tamamen yeni, yarısı
         şimdiye kadarki en iyilerin komşusu ya da melezi. Tur bitince sınav, sınav bitince ara vermeden yeni tur.
Sınav  : eğitimde hiç kullanılmayan veri. Her ayar ömründe bir kez girer, sonuçlar eğitime geri verilmez:
           zaman  : yeri ve uzunluğu her sınavda kurayla değişen dört dönem (2025-05 sonrası TRY, 2019-07 - 2021-06 küresel)
           coin   : eğitimde hiç görülmeyen %30 coin
           masraf : aynı dönemler, komisyon ve kayma iki katı
           kriz   : piyasanın çöktüğü haftalar
           zar    : zar atan 30 botun %95'inden iyi mi
           komşu  : ayarı bir basamak değişince de iyi mi (tek noktada parlayan ayar şanstır)
           şans   : bugüne kadarki BÜTÜN denemelerin en iyisi şansla ne kadar parlardı (Reality Check)
Kasa   : Mayıs 2018 - Haziran 2019 küresel piyasa. Bütün sınavları geçen ayar için bir kez açılır. Her açılış çıtayı
         yükseltir, çünkü aynı döneme çok bakmak onu da ezberletir.
"""

from __future__ import annotations

import calendar
import csv
import gzip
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
from .veri import read_json, screen_path, write_atomic, write_json


def _ts(y: int, m: int, d: int = 1) -> int:
    return calendar.timegm((y, m, d, 0, 0, 0)) * 1000


ELEME = (_ts(2021, 7), _ts(2025, 5) - 1)
SINAV_START = _ts(2025, 5)
KURESEL_SINAV = (_ts(2019, 7), _ts(2021, 7) - 1)
KASA = (_ts(2018, 5), _ts(2019, 7) - 1)
KRIZLER = [("kuresel", _ts(2020, 2, 10), _ts(2020, 4, 11)), ("kuresel", _ts(2021, 5, 1), _ts(2021, 7) - 1),
           ("tr", _ts(2025, 10, 1), _ts(2025, 11, 21))]
WINDOW_DAYS = (120, 270)
SEASON_TRIALS = 3000
FINALISTS = 30
RANDOM_BOTS = 30
VAULT_BOTS = 40
ELITES = 60
CHAMPIONS = 10
FLUSH_EVERY = 60
LUCK_P = 0.05
TESTS = {"zaman": "Belirsiz dönemler", "coin": "Yeni coinler", "masraf": "Çift masraf", "kriz": "Kriz haftaları",
         "zar": "Zar atanı geçme", "komsu": "Komşu ayarlar", "sans": "Şans testi"}
RESULT_COLS = ["skor", "getiri_usd", "yillik_usd", "getiri_tl", "dusus", "dusen_piyasa", "islem", "kazanma"]


def pools(symbols) -> tuple[frozenset, frozenset]:
    """Coinleri kalıcı olarak ikiye ayırır (adın özetine göre). BTC ve ETH hep eleme tarafındadır."""
    a, b = set(), set()
    for s in symbols:
        h = int(hashlib.sha1(s.encode()).hexdigest(), 16) % 100
        (a if s in ("BTC_TRY", "ETH_TRY") or h < 70 else b).add(s)
    return frozenset(a), frozenset(b)


def pick_windows(rng: random.Random, end: int, world: bool) -> list[list]:
    """Kurayla dört ayrı dönem. Her dönem havuzunun iki yarısından birer tane, böylece birbirinin üstüne binmezler."""
    out = []
    for market, a, b in [("tr", SINAV_START, end)] + ([("kuresel", *KURESEL_SINAV)] if world else []):
        half = (b + 1 - a) // DAY // 2 * DAY
        for i in range(2):
            lo = a + i * half
            days = min(rng.randint(*WINDOW_DAYS), half // DAY - 1)
            start = lo + rng.randint(0, half // DAY - 1 - days) * DAY
            out.append([market, start, start + days * DAY - 1])
    return out


def bot_name(p: dict) -> str:
    return f"{bot.NAMES[p['strategy_name']]}-{bot.key(p)[:3].upper()}"


class Tournament:
    def __init__(self, folder: str, seed: int | None = None):
        self.dir = os.path.join(folder, "reports", "ogrenme_1.4")
        os.makedirs(self.dir, exist_ok=True)
        self.trials_path = os.path.join(self.dir, "denemeler.jsonl")
        self.partial_path = os.path.join(os.path.dirname(screen_path(folder)), "sinav_ara.json")
        self.state = {"no": 1, "hedef": SEASON_TRIALS, "toplam": 0, "tur_bas": 0, "sinavlar": [], "elit": [],
                      "sans": [], "sinanan": [], **read_json(os.path.join(self.dir, "sezon.json"), {})}
        if self.state.get("surum") != 2:  # 1.4.0: denemeler kalır, eski sınavlar ayrı tutulur (testleri farklıydı)
            self.state.update(surum=2, eski_sinavlar=self.state["sinavlar"], sinavlar=[])
        self.champions: list[dict] = read_json(os.path.join(self.dir, "sampiyonlar.json"), [])
        self.vault = {"zar": [], "acilis": [], **read_json(os.path.join(self.dir, "kasa.json"), {})}
        self.trials: dict[str, dict] = {}
        self._unsaved: list[str] = []
        self._kind: dict[str, str] = {}
        self._saved = time.time()
        for t in _read_lines(self.trials_path):
            if t["ts"] >= self.state["tur_bas"]:  # öncekiler arşivlendi
                self.trials[t["id"]] = t
        self.past = list(_read_lines(self._archive(self.state["no"] - 1)))
        self.rng = random.Random(seed if seed is not None else time.time_ns())

    def _archive(self, no: int) -> str:
        return os.path.join(self.dir, "arsiv", f"tur-{no:04d}.jsonl.gz")

    def save(self) -> None:
        write_json(os.path.join(self.dir, "sezon.json"), self.state)

    # --- eğitim ------------------------------------------------------------------------
    @property
    def total(self) -> int:
        return self.state["toplam"] + len(self.trials)

    @property
    def pending(self) -> int:
        return max(0, self.state["hedef"] - len(self.trials))

    def _elites(self) -> list[dict]:
        top = sorted(self.trials.values(), key=lambda t: -t["skor"])[: max(10, len(self.trials) // 20)]
        return self.state["elit"] + (top if len(self.trials) >= 100 else [])

    def next_candidates(self, n: int, moods=None) -> list[dict]:
        """Yarısı tamamen yeni, %30'u en iyilerin yakın komşusu, %20'si iki iyinin melezi. Aynı ayar yeniden denenmez."""
        out, seen = [], {*self.trials, *self.state["sinanan"]}
        top = self._elites()
        for _ in range(n * 50):
            if len(out) >= n:
                break
            dice, p, kind = self.rng.random() if top else 0.0, None, "yeni"
            if dice >= 0.7:
                p, kind = next(iter(bot.neighbors(self.rng.choice(top)["p"], self.rng, 1, moods)), None), "komsu"
            elif dice >= 0.5:
                p, kind = bot.cross(self.rng.choice(top)["p"], self.rng.choice(top)["p"], self.rng), "melez"
            if p is None:
                p, kind = bot.sample(self.rng, moods), "yeni"
            k = bot.key(p)
            if k not in seen:
                seen.add(k)
                self._kind[k] = kind
                out.append(p)
        return out

    def add(self, p: dict, r: dict) -> dict:
        k = bot.key(p)
        kind = self._kind.pop(k, "yeni")
        t = {"id": k, "ts": max(int(time.time()), self.state["tur_bas"]), "p": p, "kaynak": kind, "yakin": kind != "yeni",
             **{a: v for a, v in r.items() if a != "islemler"}}
        self.trials[k] = t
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
    def finalists(self, n: int = FINALISTS) -> list[dict]:
        """En iyi puanlılar; birbirinin kopyası gibi davrananlardan (haftalık ilişki > 0,97) yalnızca biri."""
        out: list[dict] = []
        done = set(self.state["sinanan"])
        for t in sorted(self.trials.values(), key=lambda t: -t["skor"]):
            if t["islem"] < bot.MIN_TRADES or t["id"] in done:
                continue
            if all(istatistik.corr(t["haftalik"], o["haftalik"]) < 0.97 for o in out):
                out.append(t)
                if len(out) >= n:
                    break
        return out

    def plan(self, end: int, world: bool, moods=None) -> tuple[dict, dict[str, dict]]:
        """Bu turun sınav planı ve varsa yarım kalmış sonuçları. Kapat-aç sonrası aynı plan kaldığı yerden sürer."""
        old = read_json(self.partial_path, None)
        if old and old["plan"]["no"] == self.state["no"] and all(i in self.trials for i in old["plan"]["adaylar"]) \
                and old["plan"]["kuresel"] == world:
            return old["plan"], old["sonuc"]
        rng = random.Random()  # dönemler önceden bilinemez
        fin = self.finalists()
        plan = {"no": self.state["no"], "bit": end, "kuresel": world, "pencereler": pick_windows(rng, end, world),
                "krizler": [list(k) for k in KRIZLER if (world or k[0] == "tr") and k[2] <= end],
                "adaylar": [t["id"] for t in fin],
                "komsular": {t["id"]: bot.neighbors(t["p"], rng, 4, moods) for t in fin}}
        return plan, {}

    def save_partial(self, plan: dict, results: dict[str, dict]) -> None:
        write_json(self.partial_path, {"plan": plan, "sonuc": results})

    def exam_jobs(self, plan: dict) -> list[tuple[str, dict, str]]:
        """(anahtar, ayar, sınav) işleri; hepsi bağımsız olduğundan paralel oynatılabilir."""
        jobs = [(f"zar|{i}", bot.random_bot(i), "zaman") for i in range(RANDOM_BOTS)]
        for i in plan["adaylar"]:
            p = self.trials[i]["p"]
            jobs += [(f"{i}|{k}", p, k) for k in ("zaman", "coin", "masraf", "kriz", "eleme")]
            jobs += [(f"{i}|komsu{n}", q, "zaman") for n, q in enumerate(plan["komsular"][i])]
        return jobs

    def grade(self, plan: dict, results: dict[str, dict], mk: dict[str, Market]) -> dict:
        """Sınav sonuçlarını notlandırır, geçen varsa kasayı açar, turu arşivler ve yenisini başlatır."""
        self.flush()
        tr, wins = mk["tr"], plan["pencereler"]
        marks = _marks(mk, wins)
        crash = _marks(mk, plan["krizler"])
        _, pool_b = pools(tr.first_month)
        bar_b = bot.measure(bot.benchmarks(tr, *ELEME, pool=pool_b)["10 coinlik sepet"], tr, *ELEME)["skor"]
        bars = [max(x) for x in zip(*(marks[k]["donemler"] for k in ("BTC al-bekle", "10 coinlik sepet")))]

        def edge(r: dict) -> float:
            """Dönem dönem kıyasların iyisine göre puan farkının ortancası: tek bir uçuk dönem sonucu belirlemez."""
            return statistics.median(a - b for a, b in zip(r["donemler"], bars))
        dice = sorted(edge(r) for k, r in results.items() if k.startswith("zar|"))
        dice95 = dice[min(int(len(dice) * 0.95), len(dice) - 1)] if dice else 0.0
        fall = crash["10 coinlik sepet"]["getiri_usd"] if plan["krizler"] else 0.0
        active = [t["haftalik"] for t in self.trials.values() if t["islem"] >= bot.MIN_TRADES]
        maxima = istatistik.boot_max(active)
        old = self.state["sans"]
        maxima = [max(a, b) for a, b in zip(maxima, old)] if len(old) == len(maxima) else maxima or old
        # dolarda bekleyip düşüşten kaçmak yetmez: BTC'nin kazandırdığı dönemlerden de en az çeyrek pay almalı
        share = max(0.0, marks["BTC al-bekle"]["getiri_usd"] * 0.25)
        rows, trades = [], {}
        for i in plan["adaylar"]:
            t = self.trials[i]
            r = {k.split("|")[1]: v for k, v in results.items() if k.startswith(i + "|")}
            near = [edge(v) for k, v in r.items() if k.startswith("komsu")]
            z, diff, luck = r["zaman"], edge(r["zaman"]), istatistik.luck(t["haftalik"], maxima)
            passed = {
                "zaman": diff > 0 and z["getiri_usd"] > share and z["islem"] >= bot.MIN_TRADES,
                "coin": r["coin"]["skor"] > bar_b,
                "masraf": edge(r["masraf"]) > 0 and r["masraf"]["getiri_usd"] > 0,
                "kriz": r["kriz"]["getiri_usd"] > min(0.0, fall / 2),
                "zar": diff > dice95,
                "komsu": bool(near) and statistics.median(near) > 0,
                "sans": luck < LUCK_P,
            }
            for x in r["eleme"].get("islemler", []) + z.get("islemler", []):
                trades[(x[0], x[1], x[2])] = x
            loss = z["getiri_usd"] - r["masraf"]["getiri_usd"]  # bir kat ek masrafın götürdüğü
            rows.append({
                "id": i, "ad": bot_name(t["p"]), "p": t["p"], "eleme": _short(t),
                **{k: _short(r[k]) for k in ("zaman", "coin", "masraf", "kriz")},
                "komsu": round(statistics.median(near), 2) if near else None, "sans_p": round(luck, 4),
                "fark": round(diff, 2),
                "basabas": round(min(1 + z["getiri_usd"] / loss, 20), 1) if loss > 0 and z["getiri_usd"] > 0 else None,
                "gecti": passed, "not": sum(passed.values()), "tam": all(passed.values()), "kasa": None})
        rows.sort(key=lambda x: (-x["not"], -x["fark"]))
        for r in rows:
            if r["tam"] and "kuresel" in mk:
                r["kasa"] = self.open_vault(r["p"], mk["kuresel"])
        exam = {
            "surum": 2, "no": plan["no"], "ts": int(time.time()), "bit": plan["bit"], "pencereler": wins,
            "deneme": self.total, "turda": len(self.trials),
            "pbo": istatistik.pbo([t["haftalik"] for t in self.trials.values()]),
            "kiyas": {k: _short(v) for k, v in marks.items()}, "kriz_sepet": fall, "zar95": round(dice95, 2),
            "gecen": sum(r["tam"] for r in rows), "kasadan": sum(bool(r["kasa"] and r["kasa"]["gecti"]) for r in rows),
            "adaylar": rows, "gruplar": trade_groups(list(trades.values()), mk),
        }
        write_json(os.path.join(self.dir, "sinavlar", f"sinav-{exam['no']:04d}.json"), exam)
        self.state["sans"] = [round(x, 5) for x in maxima]
        self._crown(rows, exam["no"])
        self._close_season(exam, plan)
        return {**exam, "islemler": list(trades.values())}

    def open_vault(self, p: dict, g: Market) -> dict:
        """Hiç dokunulmamış son dönem. Bir ayar için ömründe bir kez açılır, n'inci açılışta sınır %5/n'dir."""
        k = bot.key(p)
        for x in self.vault["acilis"]:
            if x["id"] == k:
                return x
        if len(self.vault["zar"]) < VAULT_BOTS:
            self.vault["zar"] = [bot.evaluate(bot.random_bot(5000 + i), g, *KASA)["skor"] for i in range(VAULT_BOTS)]
        n = len(self.vault["acilis"]) + 1
        dice = sorted(self.vault["zar"])
        limit = dice[min(int(len(dice) * (1 - 0.05 / n)), len(dice) - 1)]
        marks = _marks({"kuresel": g}, [["kuresel", *KASA]])
        r = bot.evaluate(p, g, *KASA)
        bar = max(limit, *(v["skor"] for v in marks.values()))
        x = {"id": k, "ts": int(time.time()), "sira": n, "skor": r["skor"], "getiri_usd": r["getiri_usd"],
             "dusus": r["dusus"], "sinir": round(bar, 2), "gecti": r["skor"] > bar and r["getiri_usd"] > 0}
        self.vault["acilis"].append(x)
        write_json(os.path.join(self.dir, "kasa.json"), self.vault)
        return x

    def _crown(self, rows: list[dict], no: int) -> None:
        """Şampiyonlar: bütün turların sınavda en başarılı ayarları. Yalnızca gösterilir, eğitime geri verilmez."""
        pool = self.champions + [{**{k: v for k, v in r.items() if k != "eleme"}, "tur": no} for r in rows]
        pool.sort(key=lambda r: (-bool(r["kasa"] and r["kasa"]["gecti"]), -r["not"], -r["fark"]))
        out: list[dict] = []
        for r in pool:
            if len(out) < CHAMPIONS and all(_distance(r["p"], o["p"]) > 3 for o in out):
                out.append(r)
        self.champions = out
        self.save_champions()

    def save_champions(self) -> None:
        write_json(os.path.join(self.dir, "sampiyonlar.json"), self.champions)

    def _close_season(self, exam: dict, plan: dict) -> None:
        best: list[dict] = []
        for t in sorted([*self.state["elit"], *self.trials.values()], key=lambda t: -t["skor"]):
            same = sum(b["p"]["strategy_name"] == t["p"]["strategy_name"] for b in best)
            if same < ELITES * 0.4 and all(b["id"] != t["id"] for b in best):  # tek stratejiye saplanmasın
                best.append({"id": t["id"], "p": t["p"], "skor": t["skor"]})
                if len(best) >= ELITES:
                    break
        self.past = [{k: v for k, v in t.items() if k != "haftalik"} | {"sharpe": round(istatistik.sharpe(t["haftalik"]), 4)}
                     for t in self.trials.values()]
        write_atomic(self._archive(plan["no"]), gzip.compress("".join(
            json.dumps(t, ensure_ascii=False) + "\n" for t in self.past).encode(), 6, mtime=0))
        rows = exam["adaylar"]
        self.state["sinavlar"].append({
            **{k: exam[k] for k in ("no", "ts", "deneme", "turda", "pbo", "gecen", "kasadan")},
            "en_iyi": max((t["skor"] for t in self.trials.values()), default=None),
            "fark": round(statistics.fmean(r["fark"] for r in rows), 2) if rows else None,
            "en_not": max((r["not"] for r in rows), default=0)})
        self.state.update(no=plan["no"] + 1, toplam=self.total, hedef=SEASON_TRIALS, elit=best,
                          tur_bas=int(time.time()) + 1, sinanan=self.state["sinanan"] + plan["adaylar"])
        self.save()
        self.trials.clear()
        for path in (self.trials_path, self.partial_path):
            try:
                os.remove(path)
            except OSError:  # OneDrive tutuyorsa sorun değil: tur_bas ve no eskileri zaten dışarıda bırakır
                pass

    def last_exam(self) -> dict | None:
        if not self.state["sinavlar"]:
            return None
        return read_json(os.path.join(self.dir, "sinavlar", f"sinav-{self.state['sinavlar'][-1]['no']:04d}.json"), None)

    # --- ne öğrendik --------------------------------------------------------------------
    def lessons(self, min_n: int = 20) -> list[dict]:
        """Her ayar için değer bazında ortanca puan. Yalnızca rastgele seçilenler sayılır: iyi botların yakınından
        seçilenler, o botların ayarlarını olduğundan iyi gösterirdi. Önceki turun denemeleri de sayılır."""
        groups: dict[str, dict] = {}
        for t in [*self.past, *self.trials.values()]:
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
        """Önceki ve bu turun bütün denemeleri tek CSV'de (elenenler dahil)."""
        rows = [*self.past, *self.trials.values()]
        cols = sorted({k for t in rows for k in t["p"]})
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "zaman", *RESULT_COLS, "sharpe_haftalik", "donem_skorlari", *cols])
        for t in rows:
            w.writerow([t["id"], time.strftime("%Y-%m-%d %H:%M", time.localtime(t["ts"])), *(t.get(c) for c in RESULT_COLS),
                        t.get("sharpe", round(istatistik.sharpe(t.get("haftalik", [])), 4)), " ".join(map(str, t["donemler"])),
                        *(t["p"].get(c, "") for c in cols)])
        write_atomic(os.path.join(self.dir, "denemeler.csv"), "\ufeff" + buf.getvalue())


def _read_lines(path: str):
    try:
        with (gzip.open if path.endswith(".gz") else open)(path, "rt", encoding="utf-8") as f:
            for line in f:
                try:
                    t = json.loads(line)
                    t["id"], t["ts"], t["p"], t["skor"]
                except (ValueError, KeyError, TypeError):  # yarım kalmış son satır
                    continue
                yield t
    except (OSError, EOFError):
        return


def _distance(a: dict, b: dict) -> int:
    return sum(a.get(k) != b.get(k) for k in {*a, *b})


def _short(r: dict) -> dict:
    return {k: r[k] for k in RESULT_COLS}


def _market(mk: dict[str, Market], ts: int) -> Market:
    return mk["kuresel"] if ts < ELEME[0] and "kuresel" in mk else mk["tr"]


def _marks(mk: dict[str, Market], wins: list) -> dict[str, dict]:
    """Kıyasların bu dönemlerdeki birleşik sonucu."""
    per: dict[str, list[dict]] = {}
    for name, a, b in wins:
        for k, c in bot.benchmarks(mk[name], a, b).items():
            per.setdefault(k, []).append(bot.measure(c, mk[name], a, b))
    return {k: bot.merge(v) for k, v in per.items()}


def run_job(mk: dict[str, Market], p: dict, kind: str, plan: dict, pool_a: frozenset, pool_b: frozenset) -> dict:
    if kind == "eleme":
        return bot.evaluate(p, mk["tr"], *ELEME, pool=pool_a, with_trades=True)
    if kind == "coin":
        return bot.evaluate(p, mk["tr"], *ELEME, pool=pool_b)
    wins = plan["krizler" if kind == "kriz" else "pencereler"]
    if not wins:
        return bot.evaluate(p, mk["tr"], SINAV_START, plan["bit"])
    return bot.merge([bot.evaluate(p, mk[n], a, b, with_trades=kind == "zaman", cost=2.0 if kind == "masraf" else 1.0,
                                   strict=False) for n, a, b in wins],
                     0 if kind == "kriz" else sum(b - a for _, a, b in wins))


def curve(m: Market, points, end: int) -> list[list]:
    """Karşılaştırma grafiği: sınav döneminin tamamında dolar bazında yüzde değişim, en çok 200 nokta."""
    pts = bot.daily(points, SINAV_START, end)
    usd0 = m.usd(pts[0][0])
    out = [[t, round((v / bot.CAPITAL * usd0 / m.usd(t) - 1) * 100, 2)] for t, v in pts]
    step = max(1, len(out) // 200)
    return out[::step] + ([out[-1]] if (len(out) - 1) % step else [])


def trade_groups(trades: list, mk: dict, min_n: int = 10) -> dict[str, list[dict]]:
    """Tekrarsız işlemler: coin, yıl, piyasa ve çıkış nedenine göre başarı."""
    out = {}
    keys: dict[str, Callable] = {
        "coin": lambda x: x[0].split("~")[0], "yil": lambda x: time.strftime("%Y", time.gmtime(x[2] / 1000)),
        "piyasa": lambda x: "Yükselen piyasa" if _market(mk, x[1]).good_mood("btc200", x[1]) else "Düşen piyasa",
        "cikis": lambda x: x[4]}
    for name, fn in keys.items():
        g: dict[str, list[float]] = {}
        for x in trades:
            g.setdefault(fn(x), []).append(x[3])
        out[name] = sorted(({"ad": k, "islem": len(v), "basari": round(sum(a > 0 for a in v) / len(v) * 100, 1),
                             "ortalama": round(statistics.fmean(v), 2)} for k, v in g.items() if len(v) >= min_n),
                           key=lambda r: r["ad"] if name == "yil" else -r["ortalama"])
    return out
