"""Öğrenme modu: sürekli sahte işlemle veri toplar, hatalarını ve başarı oranlarını analiz eder.

Her turda rastgele bir dönem ve coin grubu seçilir. Mevcut ayar ile rastgele bir aday ayar aynı sahnede
sahte parayla yarışır. Sonuçlar dosyaya yazılır:

  reports/ogrenme/denemeler.csv     her deneme (dönem, coinler, ayar, getiri, düşüş, kazandı mı)
  reports/ogrenme/analiz.json/.md   mevcut ayarın başarı oranı; coin, çıkış nedeni ve yıl bazında hatalar
  reports/ogrenme/ileri_test.csv    öğrenme başladığından beri stratejilerin gerçek zamanlı sahte sonucu

Çok sayıda farklı sahnede mevcut ayarı yenen adaylar optimizasyona önerilir. Orada görmedikleri
dönemlerde de kazanmadan benimsenmezler; böylece şans eseri iyi görünen ayara geçilmez. Bunun için aday
puanları yalnızca verinin ilk bölümündeki (optimizasyonun eğitim dönemi) sahnelerden toplanır.
"""

from __future__ import annotations

import collections
import csv
import dataclasses
import json
import os
import random
import statistics
import time
from typing import Sequence

from ..backtest import run_backtest
from ..config import Settings
from ..engine import CASH_SYMBOL
from ..models import Candle
from . import history_test, optimizer

WARMUP = 210
MIN_ROUNDS = 8  # bir aday en az bu kadar sahnede denenmeden önerilmez
FIELDS = ["zaman", "baslangic", "bitis", "coinler", "aday", "aday_getiri", "aday_dusus", "mevcut_getiri",
          "mevcut_dusus", "al_tut", "aday_kazandi"]


def _day(ms: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))


def append_csv(path: str, row: dict, fields: Sequence[str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fresh = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", encoding="utf-8-sig" if fresh else "utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(fields), extrasaction="ignore")
        if fresh:
            w.writeheader()
        w.writerow(row)


class Learner:
    def __init__(self, folder: str, seed: int | None = None):
        self.dir = os.path.join(folder, "reports", "ogrenme")
        os.makedirs(self.dir, exist_ok=True)
        self.rng = random.Random(seed)
        self._state_path = os.path.join(self.dir, "durum.json")
        self.state = self._load()

    def _load(self) -> dict:
        state = {"baslangic": int(time.time() * 1000), "tur": 0, "adaylar": {}, "mevcut": "", "islemler": []}
        try:
            with open(self._state_path, encoding="utf-8") as f:
                state.update(json.load(f))
        except (OSError, ValueError):
            pass
        return state

    def save(self) -> None:
        self._write("durum.json", json.dumps(self.state, ensure_ascii=False))

    def _write(self, name: str, text: str) -> None:
        path = os.path.join(self.dir, name)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(path + ".tmp", path)

    # --- tek deneme ------------------------------------------------------------------
    def _scene(self, data: dict[str, list[Candle]]) -> tuple[dict[str, list[Candle]], int, bool]:
        coins = [k for k in data if k != CASH_SYMBOL and len(data[k]) > WARMUP + 120]
        if not coins:
            raise ValueError("Öğrenme için önce günlük veri seti inmeli.")
        picked = sorted(self.rng.sample(coins, self.rng.randint(min(2, len(coins)), len(coins))))
        # ortak zaman ekseninde rastgele 4-18 aylık pencere
        first = max(data[k][WARMUP].close_time for k in picked)
        times = [c.close_time for c in data[picked[0]] if c.close_time >= first]
        # Denemelerin %60'ı eğitim döneminde: aday puanı yalnızca buradan gelir. Kalanı tüm geçmişte (analiz için).
        axis = sorted({c.close_time for k in coins for c in data[k]})
        cut = axis[int(len(axis) * optimizer.FOLDS[0])]
        early = [t for t in times if t < cut]
        if len(early) > 121 and self.rng.random() < 0.6:
            times = early
        span = min(self.rng.randint(120, 540), len(times) - 1)
        i = self.rng.randint(0, len(times) - 1 - span)
        start, end = times[i], times[i + span]
        keys = picked + ([CASH_SYMBOL] if data.get(CASH_SYMBOL) else [])
        return {k: [c for c in data[k] if c.close_time <= end] for k in keys}, start, end < cut

    def _play(self, base: Settings, params: dict, scene: dict, start: int):
        s = optimizer.apply_params(base, params)
        n = len([k for k in scene if k != CASH_SYMBOL])
        if s.strategy_name == "regime":
            exposure = min(base.max_position_pct * max(len(base.symbols), 1), 1.0)
            s = dataclasses.replace(s, max_position_pct=exposure / n, max_open_positions=n)
        else:
            s = dataclasses.replace(s, max_position_pct=0.25, max_open_positions=3)
        return run_backtest(s, scene, start_ts=start)

    def step(self, base: Settings, current: dict, data: dict[str, list[Candle]]) -> dict:
        """Bir sahte işlem turu oynar, sonucu dosyaya ekler ve döndürür."""
        key = json.dumps(current, sort_keys=True)
        if self.state["mevcut"] != key:  # ayar değiştiyse eski kıyaslar geçersiz
            self.state.update(mevcut=key, adaylar={}, islemler=[])
        scene, start, scored = self._scene(data)
        cand = self._pick_candidate()
        cur, new = self._play(base, current, scene, start), self._play(base, cand, scene, start)
        cs, ns = cur.summary(), new.summary()
        coins = {k: v for k, v in scene.items() if k != CASH_SYMBOL}
        diff = (ns["getiri_yuzde"] - 0.5 * ns["max_dusus_yuzde"]) - (cs["getiri_yuzde"] - 0.5 * cs["max_dusus_yuzde"])
        row = {
            "zaman": time.strftime("%Y-%m-%d %H:%M:%S"), "baslangic": _day(start),
            "bitis": _day(max(v[-1].close_time for v in coins.values())), "coinler": " ".join(sorted(coins)),
            "aday": json.dumps(cand, sort_keys=True), "aday_getiri": round(ns["getiri_yuzde"], 2),
            "aday_dusus": round(ns["max_dusus_yuzde"], 2), "mevcut_getiri": round(cs["getiri_yuzde"], 2),
            "mevcut_dusus": round(cs["max_dusus_yuzde"], 2),
            "al_tut": round(history_test.buy_and_hold(coins, start)[0], 2), "aday_kazandi": int(diff > 0),
        }
        append_csv(os.path.join(self.dir, "denemeler.csv"), row, FIELDS)
        if scored:
            self.state["adaylar"].setdefault(row["aday"], []).append(round(diff, 2))
        self._prune()
        self.state["islemler"] += [[t.symbol, t.reason.split(":")[0], _day(t.closed_at)[:4], round(t.pnl / (
            t.entry_price * t.qty) * 100, 2)] for t in cur.trades if t.entry_price * t.qty > 0]
        self.state["islemler"] = self.state["islemler"][-5000:]
        self.state["tur"] += 1
        self.save()
        return row

    def _pick_candidate(self) -> dict:
        """Yarı yarıya: yeni rastgele aday ya da umut veren eski adayı başka bir sahnede tekrar dene."""
        promising = [k for k, d in self.state["adaylar"].items() if statistics.mean(d) > 0 and len(d) < 40]
        if promising and self.rng.random() < 0.5:
            return json.loads(max(self.rng.sample(promising, min(3, len(promising))),
                                  key=lambda k: statistics.mean(self.state["adaylar"][k])))
        return optimizer.sample(self.rng)

    def _prune(self) -> None:
        a = self.state["adaylar"]
        if len(a) > 300:
            for k in sorted(a, key=lambda k: statistics.mean(a[k]))[:100]:
                del a[k]

    def best_candidates(self, n: int = 3) -> list[dict]:
        """Birçok sahnede mevcut ayarı yenen adaylar (en az MIN_ROUNDS deneme, %60 galibiyet)."""
        ok = [(statistics.mean(d), k) for k, d in self.state["adaylar"].items()
              if len(d) >= MIN_ROUNDS and statistics.mean(d) > 0 and sum(x > 0 for x in d) / len(d) >= 0.6]
        return [json.loads(k) for _, k in sorted(ok, reverse=True)[:n]]

    # --- hata / başarı analizi ---------------------------------------------------------
    def analyze(self, real_trades: Sequence[dict] = ()) -> dict:
        """Sahte denemelerdeki ve botun kendi işlemlerindeki başarı oranlarını çıkarır, dosyaya yazar."""
        def group(rows, idx):
            g = collections.defaultdict(list)
            for r in rows:
                g[r[idx]].append(r[3])
            return {k: {"islem": len(v), "basari": round(sum(x > 0 for x in v) / len(v) * 100, 1),
                        "ortalama": round(statistics.mean(v), 2)} for k, v in sorted(g.items())}

        rows = self.state["islemler"]
        pnl = [r[3] for r in rows]
        wins, losses = [x for x in pnl if x > 0], [x for x in pnl if x <= 0]
        closed = [t for t in real_trades if t.get("side") == "sell"]
        out = {
            "ts": int(time.time()), "tur": self.state["tur"], "baslangic": _day(self.state["baslangic"]),
            "islem": len(pnl), "basari": round(len(wins) / len(pnl) * 100, 1) if pnl else 0.0,
            "ort_kazanc": round(statistics.mean(wins), 2) if wins else 0.0,
            "ort_kayip": round(statistics.mean(losses), 2) if losses else 0.0,
            "coin": group(rows, 0), "cikis": group(rows, 1), "yil": group(rows, 2),
            "bot_islem": len(closed),
            "bot_basari": round(sum(t["pnl"] > 0 for t in closed) / len(closed) * 100, 1) if closed else 0.0,
            "bot_kz": round(sum(t["pnl"] for t in closed), 2),
            "aday_sayisi": len(self.state["adaylar"]), "umutlu_aday": len(self.best_candidates(100)),
        }
        out["notlar"] = self._notes(out)
        self._write("analiz.json", json.dumps(out, ensure_ascii=False, indent=2))
        self._write("analiz.md", self._markdown(out))
        return out

    @staticmethod
    def _notes(a: dict) -> list[str]:
        notes = []
        if a["islem"] < 30:
            return ["Henüz az işlem var; anlamlı sonuç için en az 30 kapanan işlem gerekiyor."]
        notes.append(f"Her 100 işlemin {a['basari']:.0f} tanesi kârlı. Ortalama kazanç %{a['ort_kazanc']}, "
                     f"ortalama kayıp %{a['ort_kayip']}.")
        coins = [(v["ortalama"], k) for k, v in a["coin"].items() if v["islem"] >= 10]
        if len(coins) > 1:
            notes.append(f"En iyi coin {max(coins)[1]} (işlem başı %{max(coins)[0]}), "
                         f"en zayıf {min(coins)[1]} (%{min(coins)[0]}).")
        years = [(v["ortalama"], k) for k, v in a["yil"].items() if v["islem"] >= 10]
        if len(years) > 1:
            notes.append(f"En çok zorlandığı yıl {min(years)[1]} (işlem başı %{min(years)[0]}).")
        return notes

    @staticmethod
    def _markdown(a: dict) -> str:
        def table(title, d):
            return [f"\n## {title}\n", "| | İşlem | Başarı | Ortalama |", "|---|---|---|---|"] + [
                f"| {k} | {v['islem']} | %{v['basari']} | %{v['ortalama']} |" for k, v in d.items()]

        lines = ["# Öğrenme modu analizi", "",
                 f"{a['tur']} deneme, {a['islem']} sahte işlem. Botun kendi kapanan işlemi: {a['bot_islem']} "
                 f"(başarı %{a['bot_basari']}, K/Z {a['bot_kz']} TL).", ""]
        lines += [f"- {n}" for n in a["notlar"]]
        lines += table("Coin", a["coin"]) + table("Çıkış nedeni", a["cikis"]) + table("Yıl", a["yil"])
        lines += ["", "Denemeler geçmiş veride oynanır; gelecekteki kazancı garanti etmez."]
        return "\n".join(lines) + "\n"

    def forward_test(self, base: Settings, data: dict[str, list[Candle]]) -> list[dict]:
        """Öğrenme başladığından beri gelen YENİ mumlarda stratejilerin sahte sonucu (geçmişe uyum riski yok)."""
        try:
            rows = history_test.compare(base, data, start_ts=self.state["baslangic"])
        except ValueError:
            return []
        for r in rows:
            append_csv(os.path.join(self.dir, "ileri_test.csv"),
                       {"tarih": time.strftime("%Y-%m-%d"), "baslangic": _day(self.state["baslangic"]), **r},
                       ["tarih", "baslangic", "strateji", "getiri", "max_dusus", "islem", "kazanma"])
        return rows
