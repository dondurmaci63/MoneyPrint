"""Eğitim turları ve sınavlar. Hepsi geçmiş veride çalışır; canlı deneme 1.7'ye bırakıldı.

Eğitim : Temmuz 2021 - Nisan 2025, TRY coinlerinin %70'i. Her turda binlerce ayar yarışır. Bir kısmı tamamen yeni, bir
         kısmını geçmiş denemelerden öğrenen "sezgi" seçer, kalanı en iyilerin komşusu ya da melezidir. Denemelerin
         yöntemlere dağılımını da sistem ayarlar (sezgi.py). İlk yılı umutsuz geçen ayar orada bırakılır.
Sınav  : eğitimde hiç kullanılmayan veri. Turun en iyi ve öncekilere BENZEMEYEN ayarları ömründe bir kez girer, sonuçlar
         eğitime geri verilmez:
           zaman  : yeri ve uzunluğu her sınavda kurayla değişen dört dönem (2025-05 sonrası TRY, 2019-07 - 2021-06 küresel)
           coin   : eğitimde hiç görülmeyen %30 coin
           masraf : aynı dönemler, komisyon ve kayma iki katı
           kriz   : piyasanın çöktüğü haftalar
           zar    : zar atan 30 botun %95'inden iyi mi
           komşu  : ayarı bir basamak değişince de iyi mi (tek noktada parlayan ayar şanstır)
           şans   : sınav verisinin tamamında, piyasanın kendi kazancı çıkarılınca, bugüne kadar sınava giren BÜTÜN
                    ayarların en iyisi şansla ne kadar parlardı (istatistik.luck)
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

import numpy as np

from . import bot, istatistik, sezgi
from .bot import DAY, Market
from .veri import read_json, screen_path, write_atomic, write_json


def _ts(y: int, m: int, d: int = 1) -> int:
    return calendar.timegm((y, m, d, 0, 0, 0)) * 1000


ELEME = (_ts(2021, 7), _ts(2025, 5) - 1)
SINAV_START = _ts(2025, 5)
KURESEL_SINAV = (_ts(2019, 7), _ts(2021, 7) - 1)
KASA = (_ts(2018, 5), _ts(2019, 7) - 1)
UZUN_END = _ts(2026, 12) - 1  # şans testi hep aynı haftalarda yapılır ki bütün ayarlar yan yana konabilsin
KRIZLER = [("kuresel", _ts(2020, 2, 10), _ts(2020, 4, 11)), ("kuresel", _ts(2021, 5, 1), _ts(2021, 7) - 1),
           ("tr", _ts(2025, 10, 1), _ts(2025, 11, 21))]
WINDOW_DAYS = (120, 270)
SEASON_TRIALS = 3000
FINALISTS = 12
RANDOM_BOTS = 30
VAULT_BOTS = 40
ELITES = 60
CHAMPIONS = 10
FLUSH_EVERY = 60
LUCK_P = 0.05
SAME_ELITE, SAME_EXAM = 0.95, 0.90  # haftalık ilişki bunun üstündeyse iki ayar aynı davranıyor sayılır
FREE = 0.08  # denemelerin bu kadarı erken elemeden muaf: eleme sınırı iyi ayarları kesiyor mu diye ölçmek için
OPEN_FLOOR = -1e9
FAT_ROUNDS = 20  # son bu kadar turun arşivi bütün ayrıntısıyla durur, daha eskiler inceltilir
SEEN_MAX = 300_000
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
        self.seen_path = os.path.join(os.path.dirname(screen_path(folder)), "denenen.bin")
        self.elite_path = os.path.join(self.dir, "elit.json")
        self.state = {"no": 1, "hedef": SEASON_TRIALS, "toplam": 0, "tur_bas": 0, "sinavlar": [], "sinanan": [], "yontem": {},
                      "tekrar": [], "gunce": [], "rekor": None, "ince": 0, **read_json(os.path.join(self.dir, "sezon.json"), {})}
        if (old := self.state.get("surum")) != 3:  # denemeler kalır; testleri farklı olan eski sınavlar ayrı tutulur
            self.state.update(
                surum=3, eski_sinavlar=self.state.get("eski_sinavlar", []) + self.state["sinavlar"], sinavlar=[], sinanan=[],
                tekrar=[e["p"] for e in self.state.get("elit", [])], ilk_toplam=self.state["toplam"])
            for k in ("elit", "sans"):
                self.state.pop(k, None)
        self.champions: list[dict] = read_json(os.path.join(self.dir, "sampiyonlar.json"), [])
        if old != 3 and self.champions:
            write_json(os.path.join(self.dir, "sampiyonlar_eski.json"), self.champions)
            self.champions = []
        self.elites: list[dict] = read_json(self.elite_path, [])
        self.vault = {"zar": [], "acilis": [], **read_json(os.path.join(self.dir, "kasa.json"), {})}
        self.trials: dict[str, dict] = {}
        self._unsaved: list[str] = []
        self._kind: dict[str, str] = {}
        self._free: set[str] = set()
        self._saved = time.time()
        for t in _read_lines(self.trials_path):
            if t["ts"] >= self.state["tur_bas"]:  # öncekiler arşivlendi
                self.trials[t["id"]] = t
        self.rng = random.Random(seed if seed is not None else time.time_ns())
        self.sezgi, self.past = sezgi.Sezgi(), []
        for n in range(max(1, self.state["no"] - 6), self.state["no"]):
            self.past = list(_read_lines(self._archive(n)))
            self.sezgi.learn(self.past)
        self.sezgi.accuracy = self.state.get("sezgi", self.sezgi.accuracy)
        self.seen = self._load_seen()
        self.family = self._load_family()
        self._floor: tuple[int, float | None] = (-1, None)
        self.save()

    def _load_seen(self) -> set[int]:
        """Bugüne kadar denenen ayarlar; aynı ayar ikinci kez hesaplanmaz. Dosya yoksa arşivlerden yeniden kurulur."""
        try:
            with open(self.seen_path, "rb") as f:
                raw = f.read()
            if raw and len(raw) % 5 == 0 and self.state["no"] > 1:
                return {int.from_bytes(raw[i: i + 5], "big") for i in range(max(0, len(raw) - 5 * SEEN_MAX), len(raw), 5)}
        except OSError:
            pass
        ids = [t["id"] for n in range(max(1, self.state["no"] - 100), self.state["no"]) for t in _read_lines(self._archive(n))]
        self._append_seen(ids, "wb")
        return {int(i, 16) for i in ids}

    def _append_seen(self, ids: list[str], mode: str = "ab") -> None:
        try:
            with open(self.seen_path, mode) as f:
                f.write(b"".join(bytes.fromhex(i) for i in ids))
        except OSError:  # yalnızca hız kaybettirir
            pass

    def _load_family(self) -> list[dict]:
        """Şans testinin ailesi: 1.4.3'ten beri sınava giren bütün ayarların haftalık serileri."""
        out = []
        for x in self.state["sinavlar"]:
            e = read_json(os.path.join(self.dir, "sinavlar", f"sinav-{x['no']:04d}.json"), None)
            out += (e or {}).get("aile", [])
        return out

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

    def shares(self) -> dict[str, float]:
        return sezgi.shares(self.state["yontem"], bot.METHODS)

    def _pools(self) -> dict[str, list[dict]]:
        """Yöntem başına en iyiler: önceki turlardan kalanlar ve bu turun ilk %5'i."""
        done = [t for t in self.trials.values() if not t.get("elendi")]
        top = sorted(done, key=lambda t: -t["skor"])[: max(10, len(self.trials) // 20)] if len(self.trials) >= 100 else []
        out: dict[str, list[dict]] = {}
        for t in {t["id"]: t for t in [*self.elites, *top]}.values():
            out.setdefault(t["p"]["strategy_name"], []).append(t["p"])
        return out

    def next_candidates(self, n: int, moods=None, infos=None) -> list[dict]:
        """%25 tamamen yeni, %25 sezginin seçtiği, %30 en iyilerin komşusu, %20 iki iyinin melezi. Yöntemi bütçe belirler."""
        out: list[dict] = []
        while self.state["tekrar"] and len(out) < n:  # önceki sürümün en iyileri yeni düzende baştan ölçülür
            p = self.state["tekrar"].pop()
            if bot.key(p) not in self.trials:
                self._kind[bot.key(p)] = "eski"
                out.append(p)
        rng, seen, pools = self.rng, {*self.trials, *map(bot.key, out)}, self._pools()
        every = [p for v in pools.values() for p in v]
        names, weights = zip(*self.shares().items())

        def fresh(method: str) -> dict:
            return bot.sample(rng, moods, method, infos, every)
        for _ in range(n * 50):
            if len(out) >= n:
                break
            dice, method = rng.random(), rng.choices(names, weights)[0]
            p, kind, top = None, "yeni", pools.get(method)
            if dice >= 0.7 and top:
                p, kind = next(iter(bot.neighbors(rng.choice(top), rng, 1, moods, infos)), None), "komsu"
            elif dice >= 0.5 and top:
                a = rng.choice(top)
                same = rng.random() < 0.7
                p, kind = bot.cross(a, rng.choice(top if same else every), rng), "melez"
            elif 0.25 <= dice < 0.5 and self.sezgi.w is not None:
                p, kind = max((fresh(method) for _ in range(12)), key=self.sezgi.predict), "sezgi"
            if p is None:
                p, kind = fresh(method), "yeni"
            k = bot.key(p)
            if k not in seen and int(k, 16) not in self.seen:
                seen.add(k)
                self._kind[k] = kind
                out.append(p)
        return out

    def floor(self, p: dict) -> float:
        """Bu denemenin erken eleme sınırı. Ayarların küçük bir kısmı muaftır; sınır onlarla sürekli ölçülür."""
        n = len(self.trials) // 250
        if self._floor[0] != n:
            self._floor = (n, self._find_floor())
        limit = self._floor[1]
        if limit is None or self.rng.random() < FREE:
            if limit is not None:
                self._free.add(bot.key(p))
            return OPEN_FLOOR
        return limit

    def _find_floor(self) -> float | None:
        """En iyi %5'in %97'sinin ilk yıl puanı bunun üstünde. Yeterli ölçüm yoksa eleme yapılmaz."""
        rows = [t for t in [*self.past, *self.trials.values()] if "ilk" in t and not t.get("elendi")]
        if len(rows) < 400:
            return None
        rows.sort(key=lambda t: -t["skor"])
        top = sorted((t["ilk"], 1 / FREE if t.get("muaf") and t["ilk"] < t["muaf"] else 1.0) for t in rows[: len(rows) // 20])
        need, limit = 0.03 * sum(w for _, w in top), top[0][0]
        for x, w in top:
            limit = x
            need -= w
            if need < 0:
                break
        every = sorted(t["ilk"] for t in [*self.past, *self.trials.values()] if "ilk" in t)
        return min(limit, every[int(len(every) * 0.7)])  # ne olursa olsun en az %30'u sonuna kadar gider

    def add(self, p: dict, r: dict) -> dict:
        k = bot.key(p)
        kind = self._kind.pop(k, "yeni")
        t = {"id": k, "ts": max(int(time.time()), self.state["tur_bas"]), "p": p, "kaynak": kind, "yakin": kind != "yeni",
             **{a: v for a, v in r.items() if a != "islemler"}}
        if k in self._free:
            self._free.discard(k)
            t["muaf"] = self._floor[1]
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
        """Her yöntemin kendi ilk %5'inden, ne birbirine ne de daha önce sınava girenlere benzeyenler. Benzeri zaten
        sınandıysa yeniden sınamak yeni bilgi vermez, yalnızca şansla geçme ihtimalini büyütür."""
        ids, groups = {x["id"] for x in self.family}, {}
        for t in self.trials.values():
            if not t.get("elendi") and t["islem"] >= bot.MIN_TRADES and t["id"] not in ids:
                groups.setdefault(t["p"]["strategy_name"], []).append(t)
        rows = [t for g in groups.values() for t in sorted(g, key=lambda t: -t["skor"])[: max(5, len(g) // 20)]]
        out: list[dict] = []
        done = [x["egitim"] for x in self.family]
        for t in sorted(rows, key=lambda t: -t["skor"]):
            same = sum(o["p"]["strategy_name"] == t["p"]["strategy_name"] for o in out)
            if same < max(1, n // 3) and _novel(t["haftalik"], done, SAME_EXAM):
                out.append(t)
                done.append(t["haftalik"])
                if len(out) >= n:
                    break
        return out

    def plan(self, end: int, world: bool, moods=None, infos=None) -> tuple[dict, dict[str, dict]]:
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
                "komsular": {t["id"]: bot.neighbors(t["p"], rng, 4, moods, infos) for t in fin}}
        return plan, {}

    def save_partial(self, plan: dict, results: dict[str, dict]) -> None:
        write_json(self.partial_path, {"plan": plan, "sonuc": results})

    def exam_jobs(self, plan: dict) -> list[tuple[str, dict, str]]:
        """(anahtar, ayar, sınav) işleri; hepsi bağımsız olduğundan paralel oynatılabilir."""
        jobs = [(f"zar|{i}", bot.random_bot(i), "zaman") for i in range(RANDOM_BOTS)]
        for i in plan["adaylar"]:
            p = self.trials[i]["p"]
            jobs += [(f"{i}|{k}", p, k) for k in ("zaman", "coin", "masraf", "kriz", "eleme", "uzun")]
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
        family = self.family + [{"id": i, "ad": bot_name(self.trials[i]["p"]), "egitim": self.trials[i]["haftalik"],
                                 "alfa": results[f"{i}|uzun"]["alfa"]} for i in plan["adaylar"]]
        size = len(family[-1]["alfa"])
        same = [x for x in family if len(x["alfa"]) == size]
        chance = dict(zip([x["id"] for x in same], istatistik.luck([x["alfa"] for x in same])))
        # dolarda bekleyip düşüşten kaçmak yetmez: BTC'nin kazandırdığı dönemlerden de en az çeyrek pay almalı
        share = max(0.0, marks["BTC al-bekle"]["getiri_usd"] * 0.25)
        rows, trades = [], {}
        for i in plan["adaylar"]:
            t = self.trials[i]
            r = {k.split("|")[1]: v for k, v in results.items() if k.startswith(i + "|")}
            near = [edge(v) for k, v in r.items() if k.startswith("komsu")]
            z, diff, luck = r["zaman"], edge(r["zaman"]), chance[i]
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
            "surum": 3, "no": plan["no"], "ts": int(time.time()), "bit": plan["bit"], "pencereler": wins,
            "deneme": self.total, "turda": len(self.trials),
            "pbo": istatistik.pbo([t["haftalik"] for t in self.trials.values() if not t.get("elendi")]),
            "kiyas": {k: _short(v) for k, v in marks.items()}, "kriz_sepet": fall, "zar95": round(dice95, 2),
            "gecen": sum(r["tam"] for r in rows), "kasadan": sum(bool(r["kasa"] and r["kasa"]["gecti"]) for r in rows),
            "aile_boyu": len(family), "aile": family[len(self.family):], "adaylar": rows, "gruplar": trade_groups(list(trades.values()), mk),
        }
        write_json(os.path.join(self.dir, "sinavlar", f"sinav-{exam['no']:04d}.json"), exam)
        self.family = family
        self._crown(rows, exam["no"])
        self.close_round(exam)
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

    def _pick_elites(self) -> list[dict]:
        """En iyiler, birbirinin kopyası olmadan ve hiçbir yöntem listeyi doldurmadan."""
        best: list[dict] = []
        series: list[list[float]] = []
        full = {t["id"]: t for t in [*self.elites, *self.trials.values()] if not t.get("elendi") and t["skor"] > -10}
        for t in sorted(full.values(), key=lambda t: -t["skor"])[:1500]:
            if sum(b["p"]["strategy_name"] == t["p"]["strategy_name"] for b in best) >= ELITES // 5:
                continue
            if _novel(t["haftalik"], series, SAME_ELITE):
                best.append({k: t[k] for k in ("id", "p", "skor", "haftalik")})
                series.append(t["haftalik"])
                if len(best) >= ELITES:
                    break
        return best

    def close_round(self, exam: dict | None) -> None:
        """Turdan öğrenir, günlüğe yazar, denemeleri arşivler ve yeni turu başlatır. exam None: sınanacak yeni ayar yoktu."""
        self.flush()
        no, trials = self.state["no"], list(self.trials.values())
        done = [t for t in trials if not t.get("elendi")]
        top = max(done, key=lambda t: t["skor"], default=None)
        before, old_ids = self.shares(), {e["id"] for e in self.elites}
        self.elites = self._pick_elites()
        write_json(self.elite_path, self.elites)
        sezgi.credit(self.state["yontem"], trials)
        self.sezgi.learn(trials)
        self.state["sezgi"] = self.sezgi.accuracy
        record = top is not None and (self.state["rekor"] is None or top["skor"] > self.state["rekor"])
        kinds: dict[str, list[int]] = {}
        for m in bot.METHODS:  # aynı yöntemin denemeleri arasında kıyaslanır, yoksa yöntem farkı seçim başarısı gibi görünür
            part = [t for t in trials if t["p"]["strategy_name"] == m]
            for t, x in zip(part, sezgi.ranks(part)):
                c = kinds.setdefault(t.get("kaynak", "yeni"), [0, 0])
                c[0] += 1
                c[1] += x >= 0.8
        self.state["gunce"] = [*self.state["gunce"], {
            "no": no, "ts": int(time.time()), "deneme": len(trials), "elenen": len(trials) - len(done),
            "en_iyi": {"ad": bot_name(top["p"]), "yontem": top["p"]["strategy_name"], "skor": top["skor"]} if top else None,
            "rekor": record, "yeni_elit": sum(e["id"] not in old_ids for e in self.elites), "sezgi": self.sezgi.accuracy,
            "kaynak": {k: [n, round(good / n * 100, 1)] for k, (n, good) in kinds.items()},
            "pay": {m: [round(before[m] * 100, 1), round(v * 100, 1)] for m, v in self.shares().items()},
            "sinav": {"aday": len(exam["adaylar"]), "gecen": exam["gecen"], "kasadan": exam["kasadan"],
                      "en_not": max((r["not"] for r in exam["adaylar"]), default=0)} if exam else None}][-200:]
        if record:
            self.state["rekor"] = top["skor"]
        self.past = [{k: v for k, v in t.items() if k != "haftalik"} | {"sharpe": round(istatistik.sharpe(t["haftalik"]), 4)}
                     for t in trials]
        self._write_archive(no, self.past)
        self._append_seen(list(self.trials))
        self.seen |= {int(i, 16) for i in self.trials}
        if exam:
            rows = exam["adaylar"]
            self.state["sinavlar"].append({
                **{k: exam[k] for k in ("no", "ts", "deneme", "turda", "pbo", "gecen", "kasadan")},
                "en_iyi": top["skor"] if top else None,
                "fark": round(statistics.fmean(r["fark"] for r in rows), 2) if rows else None,
                "en_not": max((r["not"] for r in rows), default=0)})
            self.state["sinanan"] += [r["id"] for r in rows]
            for r in rows:  # yalnızca gösterim: bütçe bunu kullanmaz
                s = self.state["yontem"][r["p"]["strategy_name"]]
                s["sinav"] = s.get("sinav", 0) + 1
                s["en_not"] = max(s.get("en_not", 0), r["not"])
        self.state.update(no=no + 1, toplam=self.total, hedef=SEASON_TRIALS, tur_bas=int(time.time()) + 1)
        self.save()
        self.trials.clear()
        self._floor = (-1, None)
        for path in (self.trials_path, self.partial_path):
            try:
                os.remove(path)
            except OSError:  # OneDrive tutuyorsa sorun değil: tur_bas ve no eskileri zaten dışarıda bırakır
                pass
        self._thin()

    def _write_archive(self, no: int, rows: list[dict]) -> None:
        write_atomic(self._archive(no), gzip.compress("".join(
            json.dumps(t, ensure_ascii=False) + "\n" for t in rows).encode(), 6, mtime=0))

    def _thin(self) -> None:
        """Eski arşivlerde ayar ve temel sonuçlar kalır, ara ölçümler atılır (OneDrive dolmasın)."""
        for no in range(self.state["ince"] + 1, min(self.state["ince"] + 4, self.state["no"] - FAT_ROUNDS)):
            rows = [{k: t[k] for k in ("id", "ts", "p", "skor", "getiri_usd", "dusus", "islem", "kaynak", "elendi") if k in t}
                    for t in _read_lines(self._archive(no))]
            if rows:
                self._write_archive(no, rows)
            self.state["ince"] = no
        self.save()

    def last_exam(self) -> dict | None:
        if not self.state["sinavlar"]:
            return None
        return read_json(os.path.join(self.dir, "sinavlar", f"sinav-{self.state['sinavlar'][-1]['no']:04d}.json"), None)

    # --- ne öğrendik --------------------------------------------------------------------
    def lessons(self, min_n: int = 20) -> list[dict]:
        """Her ayar değeri için, onunla denenenlerin yüzde kaçı en iyi beşte bire girdi (şans: %20).

        Yalnızca rastgele seçilenler, kendi aralarında kıyaslanır: iyi botların yakınından seçilenler, o botların ayarlarını olduğundan iyi
        gösterirdi. Önceki turun denemeleri de sayılır."""
        groups: dict[str, dict] = {}
        for part in (self.past, list(self.trials.values())):
            part = [t for t in part if not t.get("yakin") and t["p"]["strategy_name"] != "takim"]
            for t, x in zip(part, sezgi.ranks(part)):
                for k, v in t["p"].items():
                    name = k if k in bot.COMMON or k == "strategy_name" else f"{t['p']['strategy_name']}.{k}"
                    for item in {c[0] for c in v} if k in ("al", "sat") else (v,):
                        groups.setdefault(name, {}).setdefault(str(item), []).append(x >= 0.8)
        out = []
        for name, vals in groups.items():
            rows = [{"deger": v, "n": len(x), "pay": round(sum(x) / len(x) * 100, 1)} for v, x in vals.items() if len(x) >= min_n]
            if len(rows) > 1:
                rows.sort(key=lambda r: -r["pay"])
                n = min(rows[0]["n"], rows[-1]["n"])
                out.append({"ayar": name, "etki": round(rows[0]["pay"] - rows[-1]["pay"], 1), "az": n < 60, "degerler": rows})
        return sorted(out, key=lambda x: (x["az"], -x["etki"]))

    def export(self) -> None:
        """Önceki ve bu turun bütün denemeleri tek CSV'de (elenenler dahil)."""
        rows = [*self.past, *self.trials.values()]
        cols = sorted({k for t in rows for k in t["p"]})
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "zaman", "secim", "erken_elendi", *RESULT_COLS, "sharpe_haftalik", "donem_skorlari", *cols])
        for t in rows:
            w.writerow([t["id"], time.strftime("%Y-%m-%d %H:%M", time.localtime(t["ts"])), t.get("kaynak", ""),
                        int(bool(t.get("elendi"))), *(t.get(c) for c in RESULT_COLS),
                        t.get("sharpe", round(istatistik.sharpe(t.get("haftalik", [])), 4)), " ".join(map(str, t.get("donemler", []))),
                        *(_cell(t["p"].get(c, "")) for c in cols)])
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


def _cell(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v


def _novel(x: list[float], others: list[list[float]], limit: float) -> bool:
    """x, ötekilerin hiçbiriyle `limit`ten çok birlikte hareket etmiyor."""
    same = [o for o in others if len(o) == len(x)]
    if not same:
        return True
    a, b = np.asarray(x, float), np.asarray(same, float)
    a, b = a - a.mean(), b - b.mean(1, keepdims=True)
    return bool((b @ a <= limit * np.sqrt((b * b).sum(1) * (a @ a)) + 1e-15).all())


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
    if kind == "uzun":
        return {"alfa": [round(x, 5) for name, a, b in _long(mk) for x in istatistik.alpha(
            bot.evaluate(p, mk[name], a, b, strict=False)["haftalik"], _btc_weeks(mk[name], a, b))]}
    wins = plan["krizler" if kind == "kriz" else "pencereler"]
    if not wins:
        return bot.evaluate(p, mk["tr"], SINAV_START, plan["bit"])
    return bot.merge([bot.evaluate(p, mk[n], a, b, with_trades=kind == "zaman", cost=2.0 if kind == "masraf" else 1.0,
                                   strict=False) for n, a, b in wins],
                     0 if kind == "kriz" else sum(b - a for _, a, b in wins))


def _long(mk: dict[str, Market]) -> list[tuple]:
    return [("tr", SINAV_START, UZUN_END)] + ([("kuresel", *KURESEL_SINAV)] if "kuresel" in mk else [])


def _btc_weeks(m: Market, a: int, b: int) -> list[float]:
    if m.btc_weeks is None:
        m.btc_weeks = bot.measure(bot.hold_curve(m, ["BTC_TRY"], a, b), m, a, b)["haftalik"]
    return m.btc_weeks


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
