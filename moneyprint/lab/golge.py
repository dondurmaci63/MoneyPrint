"""Gölge yarışı: yarışmacılar her gün pay yazar ama kararlara karışmaz. Söz hakkı ancak yeni günlerde kazanılır.

Kurallar sonuç görülmeden yazıldı, sonuca bakıp değiştirilmez:
  yarışmacılar  öğrenen botlar (okullar + ders defteri), trend topluluğu, üçünün eşit ortalaması
  kıyas         ana karar (28 uzman), aynı işlem bandı ve aynı masrafla
  söz           her 90 yeni günde bir bakılır; fark artı ve kanıt gücü SOZ_T'nin üstündeyse o günden sonra ana kararla eşit ortalanır
  geri alma     söz aldıktan sonraki 90 ve daha çok günde belirgin zarar verirse biter
Pay, sonucu belli olmadan bir kez yazılır; sonra değişmez.
"""

from __future__ import annotations

import os

import numpy as np

from . import nesil, zihin
from .bot import DAY
from .veri import read_json, write_json

WINDOWS = (5, 10, 20, 30, 60, 90, 150, 250, 360)  # trend topluluğunun pencereleri (gün)
CALM = 0.25  # trendin yıllık hedef oynaklığı
BAND = 0.02  # hedef pay bundan az oynadıysa işlem yapılmaz
LOOK = 90  # söz hakkına bu kadar yeni günde bir bakılır
SOZ_T = 2.64  # tek yönlü %5, 3 yarışmacı x yılda 4 bakışa bölünmüş
OUT_T = -1.0
NAMES = {"cekirdek": "Ana karar (28 uzman)", "ogrenen": "Öğrenen botlar", "trend": "Trend topluluğu", "uclu": "Üçünün ortalaması"}
RIVALS = ("ogrenen", "trend", "uclu")


def trend_signal(px: np.ndarray) -> np.ndarray:
    """0..1: kaç pencere yükseliş diyor. Pencere, fiyat n günün zirvesine gelince açılır; yalnız yükselen orta çizginin altına inince kapanır."""
    out, count = np.zeros(px.shape), np.zeros(px.shape)
    ok = np.isfinite(px)
    for n in WINDOWS:
        if len(px) < n:
            continue
        view = np.lib.stride_tricks.sliding_window_view(np.where(ok, px, 0.0), n, 0)
        full = np.lib.stride_tricks.sliding_window_view(ok, n, 0).all(-1)
        hi, lo = view.max(-1), view.min(-1)
        pos, stop = np.zeros(px.shape[1], bool), np.full(px.shape[1], -np.inf)
        for i, t in enumerate(range(n - 1, len(px))):
            k, p, mid = full[i], np.where(ok[t], px[t], 0.0), (hi[i] + lo[i]) / 2
            stay, new = pos & k & (p > stop), ~pos & k & (p >= hi[i])
            stop = np.where(stay, np.maximum(stop, mid), np.where(new, mid, -np.inf))
            pos = stay | new
            out[t] += pos
            count[t] += k
    return out / np.maximum(count, 1)


def trend(d: zihin.Panel, pool: str) -> np.ndarray:
    """Trend topluluğunun gün x coin hedef payları."""
    u = d.use[pool]
    n = np.maximum(u.sum(1, keepdims=True), 4)
    with np.errstate(invalid="ignore", divide="ignore"):
        w = np.where(u, np.nan_to_num(trend_signal(d.px) * np.minimum(CALM / (d.vol * 365 ** 0.5), 1)), 0)
    w = np.minimum(w / n * 2, zihin.CAP)
    return w / np.maximum(w.sum(1, keepdims=True), 1)


def band(w: np.ndarray, r: np.ndarray, k: float = BAND) -> np.ndarray:
    """Küçük oynamalarda işlem yapmaz: coin, hedefi k kadar uzaklaşınca ya da hedef sıfırlanınca alınıp satılır."""
    out, held = np.zeros_like(w), np.zeros(w.shape[1])
    for t in range(len(w)):
        o = np.where((np.abs(w[t] - held) > k) | ((w[t] == 0) & (held > 0)), w[t], held)
        o = out[t] = o / max(o.sum(), 1.0)
        held = o * (1 + r[t]) / (1 + (o * r[t]).sum())
    return out


class Yaris:
    """Canlı kıyas günlüğü (golge.json). Kayıt: gun ve yazildi ms; pay {yarışmacı: {coin: %}}; sonuc {yarışmacı: %, btc: %}."""

    def __init__(self, path: str):
        self.path = path

    def load(self) -> dict:
        if not os.path.exists(self.path):
            return {"kayit": [], "soz": [], "bakis": 0}
        data = read_json(self.path, None)
        if not isinstance(data, dict) or not isinstance(data.get("kayit"), list) or not isinstance(data.get("soz"), list):
            raise ValueError(f"gölge günlüğü okunamadı, üzerine yazılmadı: {self.path}")
        if not (all(isinstance(x, dict) and {"gun", "yazildi", "pay"} <= x.keys() for x in data["kayit"])
                and all(isinstance(x, dict) and {"ad", "bas", "son", "satir"} <= x.keys() for x in data["soz"])):
            raise ValueError(f"gölge günlüğünde eksik kayıt var, üzerine yazılmadı: {self.path}")
        return data

    def soz(self) -> list[dict]:
        """[{ad, bas, son, satir}]: hangi yarışmacı hangi günlerde (gün numarası) kararlara katılır. satir: söz verilirken sonuçlanmış gün sayısı."""
        return self.load()["soz"]

    def add(self, gun: int, now: int, pay: dict[str, dict[str, float]]) -> bool:
        """Günün paylarını yazar. Geç kalan ya da ikinci yazım reddedilir."""
        if not all(np.isfinite(v) and 0 <= v <= 100.01 for p in pay.values() for v in p.values()) or any(sum(p.values()) > 100.1 for p in pay.values()):
            raise ValueError("gölge payları 0..100 arasında ve toplamı en çok 100 olmalı")
        if not gun < now < gun + DAY:
            return False
        data = self.load()
        if any(x["gun"] // DAY == gun // DAY for x in data["kayit"]):
            return False
        data["kayit"] = sorted([*data["kayit"], {"gun": int(gun), "yazildi": int(now), "pay": pay}], key=lambda x: x["gun"])
        write_json(self.path, data)
        return True

    def resolve(self, d: zihin.Panel) -> int:
        """Sonucu belli olan günleri doldurur. Karar ertesi günün kapanışında uygulanmış sayılır (canlı karneyle aynı)."""
        data = self.load()
        at, col, done = {day: i for i, day in enumerate(d.day.tolist())}, {c: j for j, c in enumerate(d.coins)}, 0
        held: dict[str, dict[str, float]] = {}
        for x in data["kayit"]:
            day = x["gun"] // DAY
            a, b = at.get(day + 1), at.get(day + 2)
            if a is None or b is None:
                continue  # sonuç henüz belli değil ya da o günün mumu yok
            move = np.nan_to_num(d.px[b] / d.px[a] - 1)
            gone = {}
            for k, p in x["pay"].items():
                old = held.get(k, {})
                traded = sum(abs(p.get(c, 0) - old.get(c, 0)) for c in {*p, *old}) / 100
                gain = sum(v / 100 * float(move[col[c]]) for c, v in p.items() if c in col)
                held[k] = {c: v * (1 + (float(move[col[c]]) if c in col else 0)) / (1 + gain) for c, v in p.items()}
                gone[k] = round((gain - traded * zihin.COST) * 100, 5)
            if "sonuc" not in x:
                x["sonuc"] = {**gone, "btc": round(float(move[d.btc]) * 100, 5)}
                done += 1
        if done:
            write_json(self.path, data)
        return done

    @staticmethod
    def _table(rows: list[dict]) -> dict[str, np.ndarray]:
        return {k: np.array([x["sonuc"][k] for x in rows]) / 100 for k in (*NAMES, "btc")}

    def judge(self, today: int) -> list[str]:
        """Yalnızca her LOOK yeni günde bir karar verir. Değişiklik olduysa anlatan cümleler."""
        data = self.load()
        rows = [x for x in data["kayit"] if "sonuc" in x]
        if len(rows) // LOOK <= data.get("bakis", 0):
            return []
        data["bakis"], out = len(rows) // LOOK, []
        for k in RIVALS:
            now = next((s for s in data["soz"] if s["ad"] == k and s["son"] is None), None)
            part = rows[now["satir"]:] if now else rows  # güne göre süzülse son günün sonucu geç geldiği için bakış 90 gün kayardı
            if len(part) < LOOK:
                continue
            t = self._table(part)
            gain, power, _ = nesil.compare(t[k][:, None], t["cekirdek"], np.ones(len(part), bool))
            if not now and gain[0] > 0 and power[0] > SOZ_T:
                data["soz"].append({"ad": k, "bas": int(today), "son": None, "satir": len(rows)})
                out.append(f"{NAMES[k]} yeni günlerde ana kararı geçti ve söz aldı.")
            elif now and power[0] < OUT_T:
                now["son"] = int(today)
                out.append(f"{NAMES[k]} söz aldıktan sonra zarar verdi, sözü geri alındı.")
        write_json(self.path, data)
        return out

    def ozet(self) -> dict:
        """Ekranın ve raporun canlı kıyas tablosu."""
        data = self.load()
        rows = [x for x in data["kayit"] if "sonuc" in x]
        live = {s["ad"] for s in data["soz"] if s["son"] is None}
        out = {"gun": len(rows), "yazilan": len(data["kayit"]), "gerek": LOOK, "kalan": LOOK - len(rows) % LOOK, "sinir": SOZ_T, "satirlar": []}
        t = self._table(rows) if rows else None
        for k in (*NAMES, "btc"):
            x = {"kod": k, "ad": NAMES.get(k, "BTC"), "soz": k == "cekirdek" or k in live, "getiri": None, "dusus": None, "artan": None, "azalan": None,
                 "fark": None, "guc": None}
            if t:
                r, up = t[k], t["btc"] > 0
                q = zihin.stats(r)
                x.update(getiri=q["getiri"], dusus=q["dusus"], artan=round(float(r[up].mean()) * 100, 2) if up.any() else None,
                         azalan=round(float(r[~up].mean()) * 100, 2) if (~up).any() else None)
                if k in RIVALS:
                    x["fark"] = round(q["getiri"] - zihin.stats(t["cekirdek"])["getiri"], 1)
                    if len(rows) >= 10:
                        x["guc"] = round(float(nesil.compare(r[:, None], t["cekirdek"], np.ones(len(r), bool))[1][0]), 2)
            out["satirlar"].append(x)
        return out
