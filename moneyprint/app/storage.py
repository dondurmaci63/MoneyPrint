"""Veri klasörü: ayarlar, fiyatlar, haberler, işlemler ve analizler burada tutulur.

<klasör>/
  settings.json       uygulama ayarları
  secrets.json        API anahtarları (sadece bu bilgisayarda)
  moneyprint.db       SQLite: mumlar, haberler, işlemler, sinyaller, optimizasyonlar
  logs/               günlük kayıtlar
  reports/            dışa aktarılan raporlar
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
import threading
import time
from typing import Any, Iterable, Sequence

from ..models import Candle

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
    market TEXT, symbol TEXT, interval TEXT, open_time INTEGER,
    open REAL, high REAL, low REAL, close REAL, volume REAL, close_time INTEGER,
    PRIMARY KEY (market, symbol, interval, open_time)
);
CREATE TABLE IF NOT EXISTS news (
    id TEXT PRIMARY KEY, source TEXT, kind TEXT, title TEXT, url TEXT,
    published INTEGER, fetched INTEGER, score REAL, assets TEXT
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, market TEXT, mode TEXT, symbol TEXT,
    side TEXT, price REAL, qty REAL, pnl REAL, reason TEXT
);
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, market TEXT, symbol TEXT,
    action TEXT, price REAL, stop REAL, target REAL, reason TEXT
);
CREATE TABLE IF NOT EXISTS optimizations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, market TEXT, params TEXT,
    train_score REAL, test_score REAL, test_return REAL, adopted INTEGER, note TEXT
);
CREATE TABLE IF NOT EXISTS equity (
    ts INTEGER, market TEXT, value REAL, PRIMARY KEY (ts, market)
);
CREATE INDEX IF NOT EXISTS idx_news_pub ON news(published);
"""


def append_csv(path: str, row: dict, fields: Sequence[str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fresh = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", encoding="utf-8-sig" if fresh else "utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(fields), extrasaction="ignore")
        if fresh:
            w.writeheader()
        w.writerow(row)


class DataStore:
    def __init__(self, folder: str):
        self.folder = os.path.abspath(folder)
        os.makedirs(self.folder, exist_ok=True)
        os.makedirs(os.path.join(self.folder, "logs"), exist_ok=True)
        os.makedirs(os.path.join(self.folder, "reports"), exist_ok=True)
        self.db_path = os.path.join(self.folder, "moneyprint.db")
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def path(self, *parts: str) -> str:
        return os.path.join(self.folder, *parts)

    # --- JSON dosyaları -------------------------------------------------------
    def read_json(self, name: str, default: Any) -> Any:
        p = self.path(name)
        if not os.path.exists(p):
            return default
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def write_json(self, name: str, data: Any) -> None:
        p = self.path(name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)

    # --- SQL yardımcıları ------------------------------------------------------
    def _exec(self, sql: str, args: Sequence = ()) -> None:
        with self._lock:
            self._conn.execute(sql, args)
            self._conn.commit()

    def _many(self, sql: str, rows: Iterable[Sequence]) -> None:
        with self._lock:
            self._conn.executemany(sql, rows)
            self._conn.commit()

    def query(self, sql: str, args: Sequence = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    # --- mumlar ---------------------------------------------------------------
    def save_candles(self, market: str, symbol: str, interval: str, candles: Sequence[Candle]) -> None:
        self._many(
            "INSERT OR REPLACE INTO candles VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(market, symbol, interval, c.open_time, c.open, c.high, c.low, c.close, c.volume, c.close_time)
             for c in candles],
        )

    def load_candles(self, market: str, symbol: str, interval: str, limit: int = 5000) -> list[Candle]:
        rows = self.query(
            "SELECT * FROM (SELECT * FROM candles WHERE market=? AND symbol=? AND interval=? "
            "ORDER BY open_time DESC LIMIT ?) ORDER BY open_time",
            (market, symbol, interval, limit),
        )
        return [Candle(r["open_time"], r["open"], r["high"], r["low"], r["close"], r["volume"], r["close_time"])
                for r in rows]

    # --- haberler -------------------------------------------------------------
    def save_news(self, items: Iterable[dict]) -> int:
        rows = [(i["id"], i["source"], i["kind"], i["title"], i.get("url", ""), i["published"],
                 int(time.time()), i["score"], ",".join(i.get("assets", []))) for i in items]
        before = self.query("SELECT COUNT(*) AS n FROM news")[0]["n"]
        self._many("INSERT OR IGNORE INTO news VALUES (?,?,?,?,?,?,?,?,?)", rows)
        return self.query("SELECT COUNT(*) AS n FROM news")[0]["n"] - before

    def recent_news(self, since_ts: int, limit: int = 200) -> list[dict]:
        return self.query("SELECT * FROM news WHERE published>=? ORDER BY published DESC LIMIT ?",
                          (since_ts, limit))

    # --- işlemler, sinyaller, optimizasyon, değer ---------------------------
    def add_trade(self, market: str, mode: str, d: dict) -> None:
        path = self.path("reports", "islemler.csv")
        fresh = not os.path.exists(path)
        sig = d.get("signal_price") or d["price"]
        with open(path, "a", encoding="utf-8-sig" if fresh else "utf-8", newline="") as f:
            w = csv.writer(f)
            if fresh:
                w.writerow(["zaman", "mod", "parite", "yon", "sinyal_fiyati", "gerceklesen", "sapma_yuzde", "adet",
                            "kar_zarar", "neden"])
            w.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(d["ts"] / 1000)), mode, d["symbol"], d["side"],
                        sig, d["price"], round((d["price"] / sig - 1) * 100, 4) if sig else 0, d["qty"],
                        round(d["pnl"], 2), d["reason"]])
        self._exec("INSERT INTO trades (ts,market,mode,symbol,side,price,qty,pnl,reason) VALUES (?,?,?,?,?,?,?,?,?)",
                   (d["ts"], market, mode, d["symbol"], d["side"], d["price"], d["qty"], d["pnl"], d["reason"]))

    def add_signal(self, market: str, symbol: str, action: str, price: float, stop: float, target: float,
                   reason: str, ts: int) -> None:
        self._exec("INSERT INTO signals (ts,market,symbol,action,price,stop,target,reason) VALUES (?,?,?,?,?,?,?,?)",
                   (ts, market, symbol, action, price, stop, target, reason))

    def add_optimization(self, market: str, params: dict, train: float, test: float, test_ret: float,
                         adopted: bool, note: str) -> None:
        self._exec("INSERT INTO optimizations (ts,market,params,train_score,test_score,test_return,adopted,note) "
                   "VALUES (?,?,?,?,?,?,?,?)",
                   (int(time.time()), market, json.dumps(params), train, test, test_ret, int(adopted), note))

    def add_equity(self, market: str, ts: int, value: float) -> None:
        self._exec("INSERT OR REPLACE INTO equity VALUES (?,?,?)", (ts, market, value))
