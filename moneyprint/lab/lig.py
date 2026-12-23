"""Canlı lig: botlar gerçek zamanlı fiyatlarda 10.000 sahte TL ile yan yana çalışır.

Her botun durumu saklanmaz, katıldığı andan bugüne kapanmış mumlarla YENİDEN oynatılır. Böylece bilgisayar kapalı
kaldığında arada kaçan mumlar da işlenir ve her sonuç aynı veriyle birebir tekrar üretilebilir. İşlemi uygulamanın
ne zaman gördüğü ayrıca yazılır; bir saatten geç görülenler "sonradan tamamlandı" diye işaretlenir.
"""

from __future__ import annotations

import csv
import io
import os
import statistics
import time

from . import bot, istatistik
from .bot import CAPITAL, DAY, Market
from .veri import read_json, write_atomic, write_json

SLOTS = 12
RANDOM = 2
WIN_DAYS, WIN_TRADES = 90, 30
DROP_DAYS = 60
LATE_MS = 3_600_000


class League:
    def __init__(self, folder: str):
        self.dir = os.path.join(folder, "reports", "ogrenme_1.4.4")
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, "lig.json")
        self.state = read_json(self.path, {"botlar": [], "gorulen": {}, "yedek": [], "sayac": 0})
        self.tables: list[dict] = []

    def save(self) -> None:
        write_json(self.path, self.state)

    @property
    def active(self) -> list[dict]:
        return [b for b in self.state["botlar"] if not b["ayrildi"]]

    def _add(self, p: dict, source: str, now: int, **extra) -> dict:
        self.state["sayac"] += 1
        n = self.state["sayac"]
        b = {"no": n, "id": bot.key(p), "ad": f"{bot.NAMES[p['strategy_name']]}-{n:02d}", "p": p, "kaynak": source,
             "katildi": now, "ayrildi": 0, "neden": "", "haber": False, "sinav": None, **extra}
        if b["haber"]:
            b["ad"] += " Haberli"
        self.state["botlar"].append(b)
        return b

    def open(self, now: int) -> None:
        """İlk açılış: dört klasik strateji ve iki zar atan bot."""
        if not self.state["botlar"]:
            for p in bot.STARTERS:
                self._add(p, "başlangıç", now)
            for i in range(RANDOM):
                self._add(bot.random_bot(1000 + i), "zar", now)
            self.save()

    def _retire(self, b: dict, now: int, why: str) -> None:
        row = next((r for r in self.tables if r["no"] == b["no"]), None)
        if row:
            b["son"] = {k: row[k] for k in ("getiri", "getiri_usd", "dusus", "islem", "gun")}
        b.update(ayrildi=now, neden=why)

    # --- sınavdan lige -------------------------------------------------------------------
    def promote(self, exam: dict, now: int) -> list[dict]:
        """Sınavın en iyilerini lige alır. Sınavı tam geçemeyen de yer varsa girer ama öyle etiketlenir."""
        running = {b["id"] for b in self.active}
        picks: list[dict] = []
        for r in exam["adaylar"]:
            if r["id"] in running or any(istatistik.corr(r["haftalik"], q["haftalik"]) > 0.9 for q in picks):
                continue
            picks.append(r)
        for b in [b for b in self.active if b["kaynak"] == "başlangıç"]:
            self._retire(b, now, "yerini sınavdan gelen bota bıraktı")
        self.state["yedek"] = [_entry(r, exam["no"]) for r in picks]
        added = self._fill(now)
        bots = [b for b in self.active if b["kaynak"] == "sınav" and not b["haber"]]
        if bots and not any(b["haber"] for b in self.active):
            best = bots[0]
            added.append(self._add(best["p"], "sınav", now, haber=True, sinav=best["sinav"], ikiz=best["ad"]))
        self.save()
        return added

    def _fill(self, now: int) -> list[dict]:
        added = []
        reserve_twin = 0 if any(b["haber"] for b in self.active) else 1
        while self.state["yedek"] and sum(b["kaynak"] != "zar" for b in self.active) < SLOTS - reserve_twin:
            e = self.state["yedek"].pop(0)
            added.append(self._add(e["p"], "sınav", now, sinav=e["sinav"]))
        return added

    # --- oynatma ------------------------------------------------------------------------
    def update(self, m: Market, now: int, prices: dict[str, float] | None = None, news_ok=None) -> list[dict]:
        """Bütün aktif botları güncel mumlarla oynatır ve lig tablosunu üretir."""
        prices = prices or {}
        act = self.active
        if not act:
            return []
        common = max(b["katildi"] for b in act)
        rows = []
        for b in act:
            e = bot.play(b["p"], m, b["katildi"] + 1, now, close_end=False, news_ok=news_ok if b["haber"] else None)
            for s, px in prices.items():
                if s in e.last_prices or s in e.positions:
                    e.last_prices[s] = px
            curve = [(b["katildi"], CAPITAL)] + e.equity_curve + [(now, e.equity())]
            self._log_trades(b, e, now)
            rows.append(self._row(b, curve, m, now, common, e))
        start = min(b["katildi"] for b in act)
        for name, _ in bot.benchmarks(m, now - DAY, now).items():
            curve = self._hold(name, m, start, now, prices)
            rows.append(self._row({"no": 0, "id": name, "ad": name, "p": None, "kaynak": "kıyas", "katildi": start,
                                   "haber": False, "sinav": None}, curve, m, now, common, None))
        rank_key = "ortak" if now - common >= 7 * DAY else "getiri"
        rows.sort(key=lambda r: -r[rank_key])
        for i, r in enumerate(rows):
            r["sira"] = i + 1
        self._status(rows)
        self.tables = rows
        self.save()
        return rows

    @staticmethod
    def _hold(name: str, m: Market, start: int, now: int, prices: dict) -> list[tuple[int, float]]:
        """Kıyas satırı: katılış anındaki son fiyattan alıp bekleme, canlı fiyatla değerlenir."""
        syms = {"BTC al-bekle": ["BTC_TRY"], "USDT'de bekle": [bot.CASH_SYMBOL]}.get(
            name) or sorted(m.coins_at(start, 10))
        cost = (1 - bot.FEE) * (1 - bot.SLIPPAGE)
        series = {}
        for s in syms:
            cs = m.cash["4h"] if s == bot.CASH_SYMBOL else m.candles["4h"].get(s, [])
            first = [c.close for c in cs[-3000:] if c.close_time <= start][-1:]
            if first:
                pts = [(c.close_time, c.close / first[0]) for c in cs[-3000:] if c.close_time > start]
                if s in prices:
                    pts.append((now, prices[s] / first[0]))
                series[s] = dict(pts)
        if not series:
            return [(start, CAPITAL), (now, CAPITAL)]
        last = dict.fromkeys(series, 1.0)
        out = [(start, CAPITAL * cost)]
        for t in sorted({t for p in series.values() for t in p}):
            for s, p in series.items():
                last[s] = p.get(t, last[s])
            out.append((t, CAPITAL * cost * statistics.fmean(last.values())))
        return out

    def _row(self, b: dict, curve: list, m: Market, now: int, common: int, e) -> dict:
        vals = [v for _, v in curve]
        base = next((v for t, v in reversed(curve) if t <= common), vals[0])
        closed = e.trades if e else []
        wins = [t for t in closed if t.pnl > 0]
        step = max(1, len(curve) // 160)
        return {
            **{k: b[k] for k in ("no", "id", "ad", "p", "kaynak", "katildi", "haber", "sinav")},
            "deger": round(vals[-1], 2), "getiri": round((vals[-1] / CAPITAL - 1) * 100, 2),
            "ortak": round((vals[-1] / base - 1) * 100, 2),
            "getiri_usd": round((vals[-1] / m.usd(now) * m.usd(b["katildi"]) / CAPITAL - 1) * 100, 2),
            "dusus": round(bot.drawdown(vals), 2), "gun": round((now - b["katildi"]) / DAY, 1), "islem": len(closed),
            "kazanma": round(len(wins) / len(closed) * 100, 1) if closed else None,
            "egri": [[t, round(v, 1)] for t, v in curve[::step] + ([curve[-1]] if (len(curve) - 1) % step else [])],
            "acik": [{"coin": s, "giris": p.entry_price, "fiyat": e.last_prices.get(s, p.entry_price),
                      "kz": round((e.last_prices.get(s, p.entry_price) / p.entry_price - 1) * 100, 2),
                      "acildi": p.opened_at} for s, p in e.positions.items()] if e else [],
            "usdt": round(e.usdt_value(), 0) if e else 0,
        }

    def _status(self, rows: list[dict]) -> None:
        holds = [r["getiri"] for r in rows if r["kaynak"] == "kıyas"]
        for r in rows:
            if r["kaynak"] in ("kıyas", "zar"):
                r["durum"] = r["kaynak"]
                continue
            enough = r["gun"] >= WIN_DAYS and r["islem"] >= WIN_TRADES
            hold = [h["ortak"] for h in rows if h["kaynak"] in ("kıyas", "zar")]
            ahead = r["ortak"] > max(hold, default=0) if holds else False
            passed = bool(r["sinav"] and r["sinav"]["tam"])
            r["kosullar"] = {"sinav": passed, "gun": r["gun"] >= WIN_DAYS, "islem": r["islem"] >= WIN_TRADES,
                             "kiyas": ahead, "tutarli": self._consistent(r)}
            r["durum"] = ("kazandı" if enough and ahead and passed and r["kosullar"]["tutarli"]
                          else "önde" if ahead and r["gun"] >= 7 else "deneniyor")

    @staticmethod
    def _consistent(r: dict) -> bool:
        """Canlı getiri, sınavdaki haftalık getirilere göre beklenenin 2 standart sapma altına inmemiş olmalı."""
        s = r["sinav"]
        if not s or r["gun"] < 7:
            return False
        w = r["gun"] / 7
        return r["getiri_usd"] >= (s["hafta_ort"] * w - 2 * s["hafta_sapma"] * w ** 0.5) * 100

    # --- küme düşme -----------------------------------------------------------------------
    def relegate(self, now: int) -> list[dict]:
        """60 günü dolduran, hem sepetin hem zar atan botların ortalamasının gerisinde kalan bot düşer."""
        out = []
        rows = {r["no"]: r for r in self.tables if r["no"]}
        basket = [r["ortak"] for r in self.tables if r["ad"] == "10 coinlik sepet"]
        dice = [r["ortak"] for r in rows.values() if r["kaynak"] == "zar"]
        for b in self.active:
            r = rows.get(b["no"])
            if (r and b["kaynak"] == "sınav" and r["gun"] >= DROP_DAYS and basket and dice
                    and r["ortak"] < basket[0] and r["ortak"] < statistics.fmean(dice)):
                self._retire(b, now, "küme düştü: sepetin ve zar atan botların gerisinde")
                out.append(b)
        if out:
            self._fill(now)
        self.save()
        return out

    def retired(self) -> list[dict]:
        return [{k: b.get(k) for k in ("ad", "katildi", "ayrildi", "neden", "son", "kaynak")}
                for b in self.state["botlar"] if b["ayrildi"]]

    # --- işlem günlüğü -----------------------------------------------------------------------
    def _log_trades(self, b: dict, e, now: int) -> None:
        g = self.state["gorulen"].setdefault(str(b["no"]), {})
        for t in e.trades:
            g.setdefault(f"{t.symbol}|{t.opened_at}|S", _log(b, "SAT", t.symbol, t.closed_at, t.exit_price, now, t.reason,
                                                            round(t.pnl / (t.entry_price * t.qty) * 100, 2)))
        for p, why in [(p, e.buy_reasons.get((s, p.opened_at), "")) for s, p in e.positions.items()] + [
                (t, e.buy_reasons.get((t.symbol, t.opened_at), "")) for t in e.trades]:
            g.setdefault(f"{p.symbol}|{p.opened_at}|A", _log(b, "AL", p.symbol, p.opened_at, p.entry_price, now, why, None))

    def journal(self, limit: int = 300) -> list[dict]:
        rows = [x for g in self.state["gorulen"].values() for x in g.values()]
        return sorted(rows, key=lambda x: -x["ts"])[:limit]

    def export(self) -> None:
        rows = self.journal(10**9)
        if not rows:
            return
        buf = io.StringIO()
        w = csv.DictWriter(buf, list(rows[0]), extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "ts": _t(r["ts"]), "gorulme": _t(r["gorulme"])})
        write_atomic(os.path.join(self.dir, "lig_islemler.csv"), "\ufeff" + buf.getvalue())
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["bot", "zaman", "deger_tl"])
        for r in self.tables:
            w.writerows([r["ad"], _t(t), v] for t, v in r["egri"])
        write_atomic(os.path.join(self.dir, "lig_deger.csv"), "\ufeff" + buf.getvalue())


def _t(ms: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ms / 1000))


def _log(b, side, sym, ts, price, now, why, pnl) -> dict:
    return {"bot": b["ad"], "yon": side, "coin": sym.split("~")[0], "ts": ts, "fiyat": price, "neden": why,
            "kz_yuzde": pnl, "gorulme": now, "gec": now - ts > LATE_MS}


def _entry(r: dict, no: int) -> dict:
    w = r["haftalik"]
    return {"id": r["id"], "p": r["p"], "sinav": {
        "no": no, "not": r["not"], "tam": r["tam"], "gecti": r["gecti"], "zaman": r["zaman"], "dsr": r["dsr"],
        "hafta_ort": round(statistics.fmean(w), 6) if w else 0.0,
        "hafta_sapma": round(statistics.pstdev(w), 6) if w else 0.0}}
