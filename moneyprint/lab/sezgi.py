"""Öğrenmenin kendisini hızlandıran iki parça. İkisi de yalnızca EĞİTİM sonuçlarını görür, sınav sonuçlarını görmez.

Sezgi : geçmiş denemelerden "bu ayar iyi çıkar mı" tahmini yapan küçük bir model. Yeni bir ayar denenmeden önce on iki
        ayar kâğıt üstünde kıyaslanır, en umutlusu gerçekten denenir. Ne kadar isabetli olduğu her tur ölçülür.
Bütçe : denemelerin yöntemlere dağılımı. İyi sonuç çıkaran yöntem daha çok deneme hakkı alır; hiçbiri tamamen kapanmaz.
"""

from __future__ import annotations

from typing import Iterable

import numpy as np

KEEP = 20_000  # son bu kadar deneme
MIN_LEARN = 300
LOW, HIGH, DECAY = 0.06, 0.40, 0.8


def tokens(p: dict) -> list[str]:
    """Bir ayarı var/yok özelliklerine çevirir."""
    name = p["strategy_name"]
    out = [name]
    if name == "takim":
        for q in p["uyeler"]:
            out += [f"uye:{q['strategy_name']}", *(f"uye:{k}={q[k]}" for k in ("market_filter", "coin_secim", "exposure"))]
        return out + [f"uye_sayisi={len(p['uyeler'])}"]
    for k, v in p.items():
        if k in ("al", "sat"):
            out.append(f"{k}#{len(v)}")
            for n, op, x in v:
                out += [f"{k}:{n}{op}", f"{k}:{n}{op}{x}"]
        elif k != "strategy_name":
            out += [f"{k}={v}", f"{name}.{k}={v}"]
    return out


def ranks(trials: list[dict]) -> list[float]:
    """Her denemenin kendi turundaki yeri (0 en kötü, 1 en iyi). Erken elenenler en alttadır."""
    order = sorted(range(len(trials)), key=lambda i: (not trials[i].get("elendi"), trials[i]["skor"]))
    out = [0.0] * len(trials)
    for r, i in enumerate(order):
        out[i] = (r + 0.5) / len(trials)
    return out


def spearman(a: Iterable[float], b: Iterable[float]) -> float:
    x, y = (np.argsort(np.argsort(np.asarray(list(v), float))).astype(float) for v in (a, b))
    return float(np.corrcoef(x, y)[0, 1]) if len(x) > 2 and x.std() > 0 and y.std() > 0 else 0.0


class Sezgi:
    def __init__(self):
        self.vocab: dict[str, int] = {}
        self.rows: list[list[int]] = []
        self.y: list[float] = []
        self.w: np.ndarray | None = None
        self.mean = 0.5
        self.accuracy: float | None = None

    def learn(self, trials: list[dict]) -> None:
        """Bir turun denemelerini ekler. Önce, bu turu görmeden yaptığı tahminlerin isabeti ölçülür."""
        if not trials:
            return
        y = ranks(trials)
        fresh = [i for i, t in enumerate(trials) if t.get("kaynak", "yeni") == "yeni"]
        if self.w is not None and len(fresh) >= 50:
            self.accuracy = round(spearman([self.predict(trials[i]["p"]) for i in fresh], [y[i] for i in fresh]), 2)
        for t, v in zip(trials, y):
            self.rows.append([self.vocab.setdefault(k, len(self.vocab)) for k in dict.fromkeys(tokens(t["p"]))])
            self.y.append(v)
        del self.rows[:-KEEP], self.y[:-KEEP]
        self._fit()

    def _fit(self, l2: float = 30.0) -> None:
        if len(self.rows) < MIN_LEARN:
            return
        n = len(self.vocab)
        a, b = np.eye(n) * l2, np.zeros(n)
        self.mean = float(np.mean(self.y))
        for s in range(0, len(self.rows), 2000):
            part = self.rows[s: s + 2000]
            x = np.zeros((len(part), n))
            for i, r in enumerate(part):
                x[i, r] = 1.0
            a += x.T @ x
            b += x.T @ (np.asarray(self.y[s: s + 2000]) - self.mean)
        self.w = np.linalg.solve(a, b)

    def predict(self, p: dict) -> float:
        if self.w is None:
            return 0.5
        ids = [i for k in dict.fromkeys(tokens(p)) if (i := self.vocab.get(k)) is not None and i < len(self.w)]
        return self.mean + float(self.w[ids].sum())


def shares(stats: dict[str, dict], methods: list[str]) -> dict[str, float]:
    """Yöntemlerin deneme payı. Başarı = kendi denemelerinden kaçı o turun en iyi onda birine girdi."""
    raw = np.array([((stats.get(m, {}).get("iyi", 0.0) + 10.0) / (stats.get(m, {}).get("n", 0.0) + 100.0)) ** 0.5 for m in methods])
    s = raw / raw.sum()
    for _ in range(20):  # sınırlara sıkıştırıp toplamı yeniden 1 yap
        s = np.clip(s, LOW, HIGH)
        free = (s > LOW) & (s < HIGH)
        gap = 1 - s.sum()
        if abs(gap) < 1e-9 or not free.any():
            break
        s[free] += gap * s[free] / s[free].sum()
    return {m: float(x) for m, x in zip(methods, s / s.sum())}


def credit(stats: dict[str, dict], trials: list[dict]) -> None:
    """Biten turun sonuçlarını işler; eski turların ağırlığı her turda azalır."""
    for s in stats.values():
        s["n"], s["iyi"] = round(s["n"] * DECAY, 2), round(s["iyi"] * DECAY, 2)
    for t, r in zip(trials, ranks(trials)):
        s = stats.setdefault(t["p"]["strategy_name"], {"n": 0.0, "iyi": 0.0, "toplam": 0, "en_iyi": None})
        s["n"] += 1
        s["iyi"] += r >= 0.9
        s["toplam"] += 1
        if not t.get("elendi") and (s["en_iyi"] is None or t["skor"] > s["en_iyi"]):
            s["en_iyi"] = t["skor"]
