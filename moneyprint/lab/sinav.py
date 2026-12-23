"""Gittikçe zorlaşan sınav: 5 basamak, her basamakta aynı 17 alan daha sert ölçülür. Basamak ancak bütün alanlar geçilirse
geçilmiş sayılır. Sınav dönemleri aday seçiminde hiç kullanılmaz: 2019-07..2021-06 (küresel) ve 2025-05'ten bugüne
(Binance TR). Sistem bu günlerde de gün gün ilerler: her kararda yalnızca o günden önce yaşananları bilir.

Sonuçlar eğitime geri verilmez. Şans testinde aile, bugüne kadar sınava giren bütün ekiplerdir.
En üst basamaktan sonra bir kez kasa (2018-05..2019-06, hiç bakılmamış günler), sonra canlı karne gelir.
"""

from __future__ import annotations

import numpy as np

from . import istatistik, zihin
from .nesil import Zincir

ELEME = ("2021-07-01", "2025-04-30")
SINAV_START = "2025-05-01"
KURESEL_SINAV = ("2019-07-01", "2021-06-30")
KASA = ("2018-05-01", "2019-06-30")
LEVELS = ["Isınma", "Kolay", "Orta", "Zor", "Çok zor"]
SEED = 144

# kod: (ad, anlatım, basamak sınırları)
TESTS = {
    "kar": ("Rastgele dönemler", "Yeri ve uzunluğu kurayla seçilen dönemlerin ne kadarında kazandı?", (50, 55, 60, 65, 70)),
    "rakip": ("Rakipler", "Sırayla sepeti, BTC'yi ve basit eğilim kurallarını geçmeli.", (1, 2, 3, 4, 5)),
    "yukselis": ("Yükselen haftalar", "BTC'nin yükseldiği haftalarda kazancın ne kadarını yakaladı?", (15, 20, 25, 30, 35)),
    "dusen": ("Düşen haftalar", "BTC'nin düştüğü haftalarda kaybın ne kadarını yedi?", (60, 50, 40, 30, 25)),
    "yatay": ("Yatay haftalar", "BTC yerinde sayarken yıllık getirisi", (-10, -5, -2, 0, 3)),
    "cokus": ("Çöküş haftaları", "Coin sepeti %10'dan çok düşerken kaybın ne kadarını yedi?", (50, 40, 30, 25, 20)),
    "dusus": ("En büyük düşüş", "Tepeden dibe en çok ne kadar kaybetti?", (40, 35, 30, 25, 20)),
    "yarim": ("Kötü yarıyıl", "En kötü yarıyılında ne kaybetti?", (20, 15, 12, 10, 8)),
    "yeni": ("Hiç görmediği coinler", "Eğitimde kullanılmayan coinlerde (BTC olmadan) yıllık getirisi; coin sepetini de geçmeli",
             (-5, 0, 2, 4, 6)),
    "masraf": ("Yüksek masraf", "Komisyon ve fiyat kayması katlanınca yıllık getirisi artıda mı?", (1.5, 2, 2.5, 3, 4)),
    "gecikme": ("Geç kalma", "Kararı gün geç uygulasa da yıllık getirisi artıda mı?", (1, 2, 3, 4, 5)),
    "eksik": ("Eksik veri", "Verinin bir kısmı hiç gelmese de yıllık getirisi artıda mı?", (10, 20, 30, 40, 50)),
    "bekle": ("Emin değilse bekleme", "Piyasada olduğu günlerin, dolarda beklediği günlere göre piyasa farkı (kanıt gücü)",
              (0, 0.5, 1, 1.5, 2)),
    "hata": ("Hatadan ders alma", "Hata freni, frensiz haline göre en büyük düşüşü ne kadar azalttı?", (-2, 0, 3, 6, 10)),
    "rastgele": ("Zamanlama", "Aynı kararları yanlış günlerde veren kopyaların yüzde kaçını geçti?", (80, 90, 95, 97.5, 99)),
    "sans": ("Şans testi", "Bu sonuç yalnızca şansla da çıkabilir miydi? (olasılık)", (0.5, 0.3, 0.2, 0.1, 0.05)),
    "ongoru": ("Öngörü isabeti", "%80 aralık tahmini gerçekte ne kadar tuttu (80'den sapma) ve basit tahminden iyi mi?",
               (10, 8, 6, 5, 4)),
}
LESS = {"dusen", "cokus", "dusus", "yarim", "sans", "ongoru"}  # küçük olan iyi


def yearly(r: np.ndarray) -> float:
    return zihin.stats(r)["yillik"]


def total(r: np.ndarray) -> float:
    return float(np.log1p(np.maximum(r, -0.99)).sum())


class Sistem:
    """Uzman ekibinin gerçek portföyü: uzmanlar tek hesapta birleşir, masraf net alım satımdan alınır."""

    def __init__(self, z: Zincir, h: zihin.Hafiza, roster: list[dict], live: np.ndarray | None = None):
        self.z, self.roster = z, roster
        self.r = np.stack([z.returns(p) for p in roster], 1)
        self.p, self.raw, self.brake = zihin.decide(h, self.r, live)
        self.w = [np.stack([z.weights(p, i) for p in roster]).astype(np.float32) for i in range(len(z.parts))]

    def split(self, x: np.ndarray) -> list[np.ndarray]:
        """Zincirdeki günlük dizi -> her piyasanın kendi günlerine (dışarıda kalan günler 0)."""
        out, a = [], 0
        for d, use, _, _ in self.z.parts:
            y = np.zeros((len(use), *x.shape[1:]))
            n = int(use.sum())
            y[use] = x[a:a + n]
            out.append(y)
            a += n
        return out

    def portfolio(self, shares: np.ndarray | None = None, w: list | None = None) -> list[np.ndarray]:
        return [np.einsum("te,etc->tc", p, x) for p, x in zip(self.split(self.p if shares is None else shares), w or self.w)]

    def run(self, port: list[np.ndarray], cost: float = 1.0, late: int = 0) -> np.ndarray:
        """Zincirdeki günlük net getiri."""
        out = []
        for (_, use, _, r), w in zip(self.z.parts, port):
            if late:
                w = np.concatenate([np.zeros_like(w[:late]), w[:-late]])
            out.append(zihin.net(w, r, zihin.COST * cost)[0][use])
        return np.concatenate(out)

    def simple(self, p: dict) -> np.ndarray:
        return self.z.returns(p)


def _weeks(*xs: np.ndarray) -> list[np.ndarray]:
    n = len(xs[0]) // 7 * 7
    return [np.prod(1 + x[len(x) - n:].reshape(-1, 7), 1) - 1 for x in xs]


def _share(a: np.ndarray, b: np.ndarray) -> float:
    s = float(b.sum())
    return float(a.sum()) / s * 100 if abs(s) > 1e-9 else 0.0


def areas(r: np.ndarray, btc: np.ndarray, basket: np.ndarray) -> dict[str, np.ndarray]:
    """Haftalık (sistem, BTC, sepet) satırları piyasa alanlarına ayrılmış."""
    w = np.stack(_weeks(r, btc, basket), 1)
    return {"yukselis": w[w[:, 1] > 0.03], "dusen": w[w[:, 1] < -0.03], "yatay": w[np.abs(w[:, 1]) <= 0.03],
            "cokus": w[w[:, 2] < -0.10], "hepsi": w}


def measure(s: Sistem, new: Sistem | None, family: list[np.ndarray], forecast: dict | None, seed: int = SEED) -> dict:
    """Bütün ölçümler bir kez yapılır; basamaklar aynı ölçümlere farklı sınırlarla bakar.

    family: daha önce sınava giren ekiplerin zincirdeki günlük getirisi. new: hiç görülmeyen coinlerin zinciri."""
    z, rng = s.z, np.random.default_rng(seed)
    groups = [z.between(*KURESEL_SINAV), z.between(SINAV_START, "2100-01-01")]
    ex = groups[0] | groups[1]
    port = s.portfolio()
    r = s.run(port)
    btc, basket = s.simple({"tip": "btc"}), s.simple({"tip": "sepet"})
    rival = [("coin sepeti", {"tip": "sepet"}), ("BTC", {"tip": "btc"}), ("200 gün kuralı", {"tip": "btc", "kapi": [["btc200", ">", 0.0]]}),
             ("aylık eğilim", {"tip": "guc", "bilgi": "hiz30"}), ("iki haftalık eğilim", {"tip": "guc", "bilgi": "hiz14"})]
    a = areas(r[ex], btc[ex], basket[ex])
    mine = total(r[ex])
    out = {"rakip": [(n, mine - total(s.simple(p)[ex])) for n, p in rival],
           "yukselis": _share(a["yukselis"][:, 0], a["yukselis"][:, 1]), "dusen": _share(a["dusen"][:, 0], a["dusen"][:, 1]),
           "yatay": float(a["yatay"][:, 0].mean()) * 5200 if len(a["yatay"]) else 0.0, "cokus": _share(a["cokus"][:, 0], a["cokus"][:, 2]),
           "dusus": max(zihin.stats(r[g])["dusus"] for g in groups if g.any()),
           "masraf": {k: yearly(s.run(port, k)[ex]) for k in TESTS["masraf"][2]},
           "gecikme": {k: yearly(s.run(port, 1, k)[ex]) for k in TESTS["gecikme"][2]}}
    halves = [b for g in groups if g.any() for b in np.array_split(np.flatnonzero(g), max(1, round(g.sum() / 182)))]
    out["yarim"] = max(0.0, -min(zihin.stats(r[b])["getiri"] for b in halves))
    days = [np.flatnonzero(g) for g in groups if g.sum() > 120]
    wins = []
    for i in range(400):
        d = days[i % len(days)]
        n = int(rng.integers(30, min(240, len(d) - 1)))
        a0 = int(rng.integers(0, len(d) - n))
        wins.append(r[d[a0:a0 + n]].sum() > 0)
    out["kar"] = float(np.mean(wins)) * 100
    # eksik veri: dış kaynağa bakan uzmanlar o günlerde susar, coinlerin bir kısmı hiç gelmez
    out["eksik"] = {}
    for f in TESTS["eksik"][2]:
        w = []
        for x in s.w:
            e, t, c = x.shape
            down = np.repeat(rng.random((e, t // 10 + 1)) < f / 100, 10, 1)[:, :t, None]
            w.append(np.where(down | (np.repeat(rng.random((t // 10 + 1, c)) < f / 100, 10, 0)[:t]), 0, x))
        out["eksik"][f] = yearly(s.run(s.portfolio(w=w))[ex])
    # piyasada olma kararı: t'deki pay, t+1'in sepet getirisi
    inv = np.concatenate([w.sum(1)[u] for w, (_, u, _, _) in zip(port, z.parts)])
    nxt = np.append(basket[1:], 0.0)
    hi = inv > np.median(inv[ex])
    x, y = nxt[ex & hi], nxt[ex & ~hi]
    out["bekle"] = float((x.mean() - y.mean()) / np.sqrt(x.var() / len(x) + y.var() / len(y) + 1e-12)) if len(x) > 9 and len(y) > 9 else 0.0
    # hata freninin etkisi (ortalama yetkiye göre eşitlenmiş: her zaman az oynamak beceri değildir)
    even = float((s.brake[ex] * inv[ex]).sum() / max(inv[ex].sum(), 1e-9))
    free = s.run(s.portfolio(s.p / np.maximum(s.brake, 1e-6)[:, None] * even))
    out["hata"] = max(zihin.stats(free[g])["dusus"] for g in groups if g.any()) - out["dusus"]
    # zamanlama: paylar zincirde kaydırılır
    n = len(r)
    own = np.zeros(n)
    own[1:] = (s.p[:-1] * s.r[1:]).sum(1)
    base, shift = own[ex].sum(), rng.integers(60, n - 60, 400)
    fake = np.array([(np.roll(s.p, int(k) + 1, 0) * s.r).sum(1)[ex].sum() for k in shift])
    out["rastgele"] = float((fake < base).mean()) * 100
    rows = [istatistik.alpha(*_weeks(q[ex], btc[ex])) for q in [*family, r]]
    out["sans"] = float(istatistik.luck(rows)[-1])
    if new:
        w = [x.copy() for x in new.w]
        for (d, *_), x in zip(new.z.parts, w):
            x[:, :, d.btc] = 0
        q = new.run(new.portfolio(s.p, w))
        out["yeni"], out["yeni_sepet"] = yearly(q[ex]), yearly(new.simple({"tip": "sepet"})[ex])
    out["ongoru"] = forecast
    out["ozet"] = [{"ad": n, "sistem": zihin.stats(r[g]), "btc": zihin.stats(btc[g]), "sepet": zihin.stats(basket[g])}
                   for n, g in zip(("2019-07 / 2021-06 (küresel)", "2025-05 / bugün (Binance TR)"), groups) if g.any()]
    out["alanlar"] = {k: [float(v) * 100 for v in m.mean(0)] + [len(m)] for k, m in a.items() if len(m)}
    out["getiri"] = r
    return out


def _n(v: float, d: int = 1) -> str:
    return f"{v:.{d}f}".replace(".", ",").replace("-0,0", "0,0") if d else f"{v:.0f}"


def judge(m: dict) -> list[dict]:
    """Ölçümlerden 5 basamağın karnesi."""
    ladder = []
    for i, name in enumerate(LEVELS):
        rows = []
        for code, (title, text, limits) in TESTS.items():
            lim = limits[i]
            v = m.get(code)
            if v is None:
                ok, val, need = False, "ölçülemedi", ""
            elif code == "rakip":
                beat = [n for n, x in v[:lim] if x > 0]
                ok, val, need = len(beat) == lim, f"{len(beat)}/{lim} rakip", "geçemediği: " + (", ".join(n for n, x in v[:lim] if x <= 0) or "yok")
            elif code in ("masraf", "gecikme", "eksik"):
                ok, val = v[lim] > 0, f"yılda %{_n(v[lim])}"
                need = {"masraf": f"{_n(lim)} kat masrafla", "gecikme": f"{lim} gün geç", "eksik": f"verinin %{lim}'i yok"}[code] + ", %0 üstü"
            elif code == "yeni":
                ok, val, need = v > lim and v > m["yeni_sepet"], f"yılda %{_n(v)} (sepet %{_n(m['yeni_sepet'])})", f"%{_n(lim)} ve sepet üstü"
            elif code == "ongoru":
                gap = abs(v["kapsama"] - 80)
                ok, val, need = gap <= lim and v["beceri"] > 0, f"%{_n(v['kapsama'])} tuttu, basit tahminden %{_n(v['beceri'])} iyi", f"%80'den en çok {lim} puan sapma"
            else:
                ok = v <= lim if code in LESS else v >= lim
                unit = "" if code in ("bekle", "sans") else "%"
                digits = 2 if code in ("bekle", "sans") else 1
                val, need = f"{unit}{_n(v, digits)}", f"{'en çok' if code in LESS else 'en az'} {unit}{_n(lim, digits)}"
            rows.append({"kod": code, "ad": title, "anlat": text, "gecti": bool(ok), "deger": val, "esik": need})
        ladder.append({"no": i + 1, "ad": name, "gecti": all(x["gecti"] for x in rows), "testler": rows})
    return ladder


def level(ladder: list[dict]) -> int:
    """Alttan başlayarak aralıksız geçilen basamak sayısı."""
    n = 0
    for x in ladder:
        if not x["gecti"]:
            break
        n += 1
    return n


def vault(z: Zincir, chain: zihin.Hafiza, roster: list[dict]) -> dict:
    """Kasa: hiçbir yerde kullanılmamış günler. Hafıza yalnızca eğitim günlerinden öğrenir."""
    q, train = z.between(*KASA), z.between(*ELEME)
    r = np.stack([z.returns(p) for p in roster], 1)
    _, own, _ = zihin.decide(chain, r)
    h = zihin.Hafiza(z.x, train & z.usable, ask=z.x[q])
    b = 1 / (1 + np.exp(-(h._score(h.own, own.astype(np.float32)) + 1.0)))
    p = h.shares(h.scores(r)) * b[:, None]
    x, btc = r[q], z.returns({"tip": "btc"})[q]
    mine = np.zeros(len(x))
    mine[1:] = (p[:-1] * x[1:]).sum(1)
    s, k = zihin.stats(mine), zihin.stats(btc)
    ok = s["getiri"] > 0 and s["oran"] > k["oran"] and s["dusus"] < k["dusus"]
    return {"gecti": bool(ok), "metin": f"Sistem %{_n(s['getiri'])} (en büyük düşüş %{_n(s['dusus'])}), BTC %{_n(k['getiri'])} (düşüş %{_n(k['dusus'])})"}
