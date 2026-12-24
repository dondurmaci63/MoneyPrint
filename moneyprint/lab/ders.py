"""Ders defteri: sistem kendi kararlarından yazılı ders çıkarır, dersi yeni günlerde sınar, tutmayanı bırakır.

Ders şudur: "şu piyasa halinde payı kıssaydım / boştaki dolarla BTC ya da sepet alsaydım daha iyi olurdu".
Bir gözlem ancak 60 gün ve belirgin fark görünce ders olur (doğum). Dersi doğuran günler dersi kanıtlamaz: uygulanması için
doğumdan SONRAKİ günlerde de işe yaramalı. Yaramayınca ağırlığı kendiliğinden sıfıra iner.
Her şey 30 günde bir, yalnızca o güne kadar bilinenlerle güncellenir; geçmiş kararlar sonradan değişmez.
"""

from __future__ import annotations

import numpy as np

STEP, FIRST = 30, 300
BORN, SEEN, AFTER = 1.5, 60, 20  # doğum için kanıt gücü ve gün, uygulanmak için doğumdan sonraki gün
EXTRA_COST = 0.0002  # boştaki doların yarısını alıp satmanın günlük payı
SIDES = (("BTC uzun vadeli ortalamasının {} yerdeyken", ("çok altında bir", "yakınında bir", "çok üstünde bir")),
         ("son 30 günün gidişi {}", ("zayıfken", "ortayken", "güçlüyken")),
         ("oynaklık {}", ("düşükken", "ortayken", "yüksekken")),
         ("coinlerin genel katılımı {}", ("zayıfken", "ortayken", "güçlüyken")))
ACTS = (("Payı yarıya kıs", "kis"), ("Boştaki doların yarısıyla BTC al", "btc"), ("Boştaki doların yarısıyla coin sepeti al", "sepet"))


def _third(x: np.ndarray, usable: np.ndarray, t: int) -> np.ndarray:
    """t gününden önce görülenlere göre üçte birlik sınırlar (2 x sütun)."""
    seen = x[:t][usable[:t]]
    return np.quantile(seen if len(seen) > 50 else x[:t], [1 / 3, 2 / 3], axis=0)


def _cells(level: np.ndarray) -> np.ndarray:
    """Üçte birlik seviyelerden (gün x sütun, 0..2) piyasa halleri: tekler ve ikililer."""
    one = [level[:, j] == k for j in range(level.shape[1]) for k in range(3)]
    return np.stack(one + [one[a] & one[b] for a, b in PAIRS], 1)


PAIRS = [(a, b) for a in range(12) for b in range(a // 3 * 3 + 3, 12)]


def _name(cell: int) -> str:
    ids = (cell,) if cell < 12 else PAIRS[cell - 12]
    s = " ve ".join(SIDES[i // 3][0].format(SIDES[i // 3][1][i % 3]) for i in ids)
    return s[0].upper() + s[1:]


def _level(x: np.ndarray, cut: np.ndarray) -> np.ndarray:
    return (x > cut[0]).astype(int) + (x > cut[1])


class Ders:
    """x: piyasa durumu, usable: öğrenilebilir gün, p: uzman payları, r: uzman getirileri, inv: uzmanların yatırım oranı.
    0 numaralı uzman BTC'yi, 1 numaralı uzman sepeti hep elinde tutar; ders eklemesi onların payına yazılır."""

    def __init__(self, x: np.ndarray, usable: np.ndarray, p: np.ndarray, r: np.ndarray, inv: np.ndarray):
        n = len(x)
        nxt = np.zeros_like(r)
        nxt[:-1] = r[1:]
        base = (p * nxt).sum(1)
        free = np.clip(1 - (p * inv).sum(1), 0, 1)
        gain = np.stack([-0.5 * base, free * (0.5 * nxt[:, 0] - EXTRA_COST), free * (0.5 * nxt[:, 1] - EXTRA_COST)], 1)
        worth = lambda g: g - 2 * g * g  # noqa: E731  (nesil.compare ile aynı fayda)
        diff = np.where(usable[:, None], worth(base[:, None] + gain) - worth(base)[:, None], 0)
        level = np.zeros(x.shape, int)
        for t in range(0, n, STEP):
            level[t:t + STEP] = _level(x[t:t + STEP], _third(x, usable, t)) if t else 1
        self.cells = _cells(level)
        k = self.cells.shape[1]
        hit = np.repeat(self.cells & usable[:, None], 3, 1)
        e = hit * np.tile(diff, (1, k))
        c1, c2, cn = np.cumsum(e, 0), np.cumsum(e * e, 0), np.cumsum(hit, 0)
        self.born = np.full(3 * k, -1)
        self.act = np.zeros((n, 3))
        self.weight = np.zeros(3 * k)
        for t in range(FIRST, n, STEP):
            i = t - 1  # t'de bilinen son sonuç t-1'in kararıdır
            new = (self.born < 0) & (c1[i] / np.sqrt(c2[i] + 1e-12) > BORN) & (cn[i] >= SEEN)
            self.born[new] = i
            live = np.flatnonzero(self.born >= 0)
            b = self.born[live]
            days = cn[i, live] - cn[b, live]
            f = (c1[i, live] - c1[b, live]) / np.sqrt(np.maximum(c2[i, live] - c2[b, live], 0) + 1e-9)
            self.weight[:] = 0
            self.weight[live] = np.clip(f / 2, 0, 1) * (days >= AFTER)
            self.act[t:t + STEP] = self._acts(self.cells[t:t + STEP])
        self.p = apply(p, inv, self.act)
        self.day_count, self.sum = cn, c1

    def _acts(self, cells: np.ndarray) -> np.ndarray:
        """O günün halinde geçerli derslerin toplam gücü (kıs, BTC, sepet); kısma varsa ekleme o kadar azalır."""
        out = np.zeros((len(cells), 3))
        for a in range(3):
            out[:, a] = (cells * self.weight[a::3]).max(1)
        out[:, 1:] *= 1 - out[:, :1]
        out[:, 1:] /= np.maximum(out[:, 1:].sum(1, keepdims=True), 1)
        return out

    def ask(self, x: np.ndarray, usable: np.ndarray, old: np.ndarray, p: np.ndarray, inv: np.ndarray) -> np.ndarray:
        """Bugün geçerli derslerin hiç yaşanmamış günlere (kasa) uygulanması. old: sınırların çıkarılacağı geçmiş."""
        return apply(p, inv, self._acts(_cells(_level(x, _third(old, usable, len(old))))))

    def book(self, day: np.ndarray) -> list[dict]:
        """Ders defteri: önce şimdi uygulananlar, sonra bekleyen ve bırakılanlar."""
        out, last = [], len(day) - 2
        for i in np.flatnonzero(self.born >= 0):
            b, cell = int(self.born[i]), int(i) // 3
            n = int(self.day_count[last, i] - self.day_count[b, i])
            g = float(self.sum[last, i] - self.sum[b, i]) * 100
            w = float(self.weight[i])
            state = "uygulanıyor" if w > 0 else "sınanıyor" if n < AFTER else "bırakıldı"
            out.append({"ders": f"{_name(cell)}: {ACTS[int(i) % 3][0][0].lower()}{ACTS[int(i) % 3][0][1:]}.", "ogrenildi": int(day[b]), "gun": n, "fayda": round(g, 2),
                        "guc": round(w * 100), "durum": state, "bugun": bool(self.cells[-1, cell] and w > 0)})
        order = {"uygulanıyor": 0, "sınanıyor": 1, "bırakıldı": 2}
        return sorted(out, key=lambda q: (order[q["durum"]], -q["guc"], -q["fayda"]))


def apply(p: np.ndarray, inv: np.ndarray, act: np.ndarray) -> np.ndarray:
    out = p * (1 - 0.5 * act[:, :1])
    free = np.clip(1 - (p * inv).sum(1), 0, 1)
    out[:, 0] += act[:, 1] * free * 0.5
    out[:, 1] += act[:, 2] * free * 0.5
    return out
