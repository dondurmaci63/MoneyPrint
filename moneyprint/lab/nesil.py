"""Gelişim: çekirdek uzman ekibi ve onu büyüten çıraklar.

Çekirdek sabittir. Arka planda sürekli yeni uzman adayları üretilir ve "ekibe katılsa ekip daha iyi olur muydu?" diye
denenir. Geçmişte iyi görünmek yetmez: ölçümlerimizde geçmişe göre seçilen kurallar sonraki dönemde çoğunlukla işe
yaramadı. Bu yüzden iki ayrı eğitim döneminde de katkı veren aday yalnızca ÇIRAK olur. Çırağın sesi vardır, parası yoktur:
doğduktan SONRA gelen yeni günlerde en az 90 gün izlenir, katkısı kanıtlanırsa ekibe katılır, zarar verirse gönderilir.
Ekibe katılan uzman geçmiş kararları değiştirmez (payı katıldığı günden başlar), böylece sınav sonradan güzelleşmez.
"""

from __future__ import annotations

import hashlib
import math

import numpy as np

from . import ozellik, zihin


TRAIN = ("2021-07-01", "2023-12-31")
CHECK = ("2024-01-01", "2025-04-30")
BLOCKS = 6
SAME = 0.97  # mevcut bir uzmanla günlük getirisi bu kadar benzeyen aday yeni bilgi getirmez
RISK = 2.0  # fayda = r - RISK * r²: oynak kazanç daha az sayılır
BAR = 2.0, 1.0  # adayın iki eğitim dönemindeki en az kanıt gücü
SLOTS = 8  # aynı anda en çok çırak
YOUNG = 30  # bu kadar gün izlenmemiş çırağın yerini daha iyi bir aday alabilir
NEAR = 0.6  # eşiği bir adım oynayan komşuların en az bu payı da katkı vermeli
SHUFFLES, LUCK = 200, 0.01  # kaydırılmış kopya sayısı; en çok bu payı adayı geçebilir
JOIN, LAST = 90, 180  # en erken karar ve en geç karar günü

CORE = [  # (ad, tür, tarif)
    ("BTC al-bekle", "genel", {"tip": "btc"}),
    ("Coin sepeti", "genel", {"tip": "sepet"}),
    ("7 günlük güç", "genel", {"tip": "guc", "bilgi": "hiz7"}),
    ("14 günlük güç", "genel", {"tip": "guc", "bilgi": "hiz14"}),
    ("30 günlük güç", "genel", {"tip": "guc", "bilgi": "hiz30"}),
    ("90 günlük güç", "genel", {"tip": "guc", "bilgi": "hiz90"}),
    ("20 gün ortalaması üstü", "genel", {"tip": "esik", "bilgi": "ort20", "op": ">", "x": 0.0}),
    ("50 gün ortalaması üstü", "genel", {"tip": "esik", "bilgi": "ort50", "op": ">", "x": 0.0}),
    ("200 gün ortalaması üstü", "genel", {"tip": "esik", "bilgi": "ort200", "op": ">", "x": 0.0}),
    ("Zirveye yakın coinler", "genel", {"tip": "esik", "bilgi": "zirve", "op": ">", "x": 0.95}),
    ("BTC uzun eğilim", "yükseliş", {"tip": "btc", "kapi": [["btc200", ">", 0.0]]}),
    ("En güçlü 3 coin", "genel", {"tip": "ilk", "bilgi": "hiz30", "k": 3}),
    ("Çoğunluk yükselirken sepet", "yükseliş", {"tip": "sepet", "kapi": [["genis", ">", 0.5]]}),
    ("Korku yüksekken sepet", "veri", {"tip": "sepet", "kapi": [["korku_sira", "<", 0.2]]}),
    ("Moral düzelirken sepet", "veri", {"tip": "sepet", "kapi": [["korku_fark", ">", 0.0]]}),
    ("Fonlama sakinken sepet", "veri", {"tip": "sepet", "kapi": [["fonlama_sira", "<", 0.5]]}),
    ("Borsa sakinken sepet", "veri", {"tip": "sepet", "kapi": [["vix_sira", "<", 0.5]]}),
    ("S&P 500 yükselirken sepet", "veri", {"tip": "sepet", "kapi": [["sp500_fark", ">", 0.0]]}),
    ("Dolar zayıflarken sepet", "veri", {"tip": "sepet", "kapi": [["dolar_fark", "<", 0.0]]}),
    ("Haber tonu iyiyken sepet", "veri", {"tip": "sepet", "kapi": [["genel_ton_sira", ">", 0.5]]}),
    ("Doğrusal model", "model", {"tip": "model", "cins": "dogrusal", "ufuk": 7, "bilgi": "hepsi"}),
    ("Karar ağaçları", "model", {"tip": "model", "cins": "agac", "ufuk": 7, "bilgi": "hepsi"}),
    ("Hızlanan BTC", "yükseliş", {"tip": "btc", "kapi": [["btc200", ">", 0.0], ["btc30", ">", 0.0]]}),
    ("Yükselişte en güçlü 3", "yükseliş", {"tip": "ilk", "bilgi": "hiz30", "k": 3, "kapi": [["btc200", ">", 0.0], ["genis", ">", 0.5]]}),
    ("Sakin piyasada dipten dönüş", "yatay", {"tip": "esik", "bilgi": "rsi", "op": "<", "x": 0.35, "kapi": [["btc_oynak", "<", 0.5]]}),
    ("Sakin piyasada düşeni al", "yatay", {"tip": "esik", "bilgi": "hiz7", "op": "<", "x": -1.0, "kapi": [["btc_oynak", "<", 0.5]]}),
    ("Düşüşte dayananlar", "düşüş", {"tip": "ilk", "bilgi": "goreli", "k": 3, "kapi": [["btc200", "<", 0.0]]}),
    ("Düşüşte tepki alımı", "düşüş", {"tip": "esik", "bilgi": "rsi", "op": "<", "x": 0.25, "kapi": [["btc200", "<", 0.0]]}),
]
_NAMES = {zihin.key(p): (ad, tur) for ad, tur, p in CORE}


def pools(symbols) -> tuple[frozenset, frozenset]:
    """Coinleri kalıcı olarak ikiye ayırır (adın özetine göre). BTC ve ETH hep eğitim tarafındadır."""
    a, b = set(), set()
    for s in symbols:
        h = int(hashlib.sha1(s.encode()).hexdigest(), 16) % 100
        (a if s in ("BTC_TRY", "ETH_TRY") or h < 70 else b).add(s)
    return frozenset(a), frozenset(b)


def name_of(p: dict, titles: dict[str, str]) -> tuple[str, str]:
    """(okunur ad, tür)"""
    known = _NAMES.get(zihin.key(p))
    if known:
        return known
    n = ozellik.label(p["bilgi"], titles) if "bilgi" in p else ""
    side = {">": "üstü", "<": "altı"}
    num = lambda x: f"{x:g}".replace(".", ",")  # noqa: E731
    base = {"btc": "BTC", "sepet": "Coin sepeti", "guc": f"{n} gücü", "ilk": f"{n} en iyi {p.get('k')} coin",
            "esik": f"{n} {num(p.get('x', 0))} {side.get(p.get('op'), '')}", "model": "Model"}[p["tip"]]
    gates = p.get("kapi", [])
    if gates:
        base += " (" + ", ".join(f"{ozellik.label(a, titles)} {num(x)} {side[op]}yken" for a, op, x in gates) + ")"
    kinds = [("yükseliş" if op == ">" else "düşüş") if a in ("btc200", "btc30", "genis") else
             ("yatay" if op == "<" else "genel") if a == "btc_oynak" else "veri" for a, op, _ in gates]
    return base, kinds[0] if kinds else "genel"


def day_of(text: str) -> int:
    return int(np.datetime64(text, "D").astype(int))


class Zincir:
    """İki piyasanın günleri tek zaman çizgisinde: önce küresel geçmiş, sonra Binance TR."""

    def __init__(self, tr: zihin.Panel, eski: zihin.Panel | None, vault: tuple[str, str], pool: str, cache: str = ""):
        self.pool, self.cache, self.parts = pool, cache, []
        start = int(tr.day[0])
        for d, use in ([(eski, eski.day < day_of("2021-07-01"))] if eski else []) + [(tr, tr.day >= day_of("2021-07-01") if eski else tr.day >= start)]:
            banned = (d.day >= day_of(vault[0])) & (d.day <= day_of(vault[1]))
            self.parts.append((d, use, banned, d.returns()))
        self.day = np.concatenate([d.day[u] for d, u, _, _ in self.parts])
        self.x = np.concatenate([d.context()[u] for d, u, _, _ in self.parts])
        self.usable = ~np.concatenate([b[u] for _, u, b, _ in self.parts])
        # tablonun son günü ve kasaya açılan son gün: kararın sonucu bilinmiyor / kasada
        self.usable[:-1] &= self.usable[1:]
        self._done: dict[str, np.ndarray] = {}

    def weights(self, p: dict, i: int, pool: str | None = None) -> np.ndarray:
        d, _, banned, _ = self.parts[i]
        return zihin.weights(p, d, pool or self.pool, lambda q: zihin.predict(q, d, d.use["egitim"], banned, self.cache))

    def returns(self, p: dict) -> np.ndarray:
        """Uzmanın bütün zincirdeki günlük net getirisi."""
        k = zihin.key(p)
        if k not in self._done:
            r = np.concatenate([zihin.net(self.weights(p, i), r)[0][u] for i, (_, u, _, r) in enumerate(self.parts)])
            self._done[k] = r.astype(np.float32)
        return self._done[k]

    def cut(self, n: int) -> "Zincir":
        """Yalnızca ilk n gün: aday denemesi sınav günlerini hiç görmez ve hızlanır."""
        z = Zincir.__new__(Zincir)
        z.pool, z.cache, z.day, z.x, z.usable, z._done, z.parts = self.pool, self.cache, self.day[:n], self.x[:n], self.usable[:n], {}, []
        for d, use, banned, r in self.parts:
            k = int(np.flatnonzero(use)[:n][-1]) + 1 if n > 0 and use.any() else 0
            n -= int(use[:k].sum())
            if k:
                z.parts.append((d.cut(k), use[:k], banned[:k], r[:k]))
        return z

    def forget(self, keep: set[str]) -> None:
        self._done = {k: v for k, v in self._done.items() if k in keep}

    def between(self, a: str, b: str) -> np.ndarray:
        return (self.day >= day_of(a)) & (self.day <= day_of(b))


class Ekip:
    """Uzmanların ortak kararı. Aday ekleme/çıkarma denemesi, bütün ekibi yeniden hesaplamadan toplu yapılır."""

    def __init__(self, h: zihin.Hafiza, r: np.ndarray):
        self.h, self.r = h, r.astype(np.float32)
        nxt = np.zeros_like(self.r)
        nxt[:-1] = self.r[1:]
        self.nxt = nxt
        self.a = self._amounts(h.scores(self.r))
        self.total, self.gain = self.a.sum(2), (self.a * nxt).sum(2)
        self.own, self.brake = self._system(self.total[..., None], self.gain[..., None])

    @staticmethod
    def _amounts(s: np.ndarray) -> np.ndarray:
        return np.concatenate([np.maximum(s - p, 0) * 0.5 for p in zihin.PRIORS])  # (hafıza x öncül, gün, uzman)

    def _system(self, total: np.ndarray, gain: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        raw = (gain / np.maximum(total, 1)).mean(0) * self.h.ready[:, None]  # t kararının t+1 sonucu
        own = np.zeros_like(raw)
        own[1:] = raw[:-1]
        b = self.h.brake(own)
        out = np.zeros_like(raw)
        out[1:] = raw[:-1] * b[:-1]
        return out, b

    def add(self, c: np.ndarray) -> np.ndarray:
        """c: gün x aday getiri -> her aday tek başına eklenince sistemin günlük getirisi."""
        c = c.astype(np.float32)
        nxt = np.zeros_like(c)
        nxt[:-1] = c[1:]
        a = self._amounts(self.h.scores(c))
        return self._system(self.total[..., None] + a, self.gain[..., None] + a * nxt)[0]

    def swap(self, outs: list[int], c: np.ndarray) -> np.ndarray:
        """c (gün), outs'taki uzmanların her birinin yerine tek tek girince sistemin günlük getirisi."""
        c = c.astype(np.float32)[:, None]
        nxt = np.zeros_like(c)
        nxt[:-1] = c[1:]
        a, old = self._amounts(self.h.scores(c)), self.a[:, :, outs]
        return self._system(self.total[..., None] - old + a, self.gain[..., None] - old * self.nxt[:, outs] + a * nxt)[0]

    def without(self, group: list[int]) -> np.ndarray:
        """Bir grup uzman birlikte çıkarılınca sistemin günlük getirisi."""
        a = self.a[:, :, group]
        return self._system((self.total - a.sum(2))[..., None], (self.gain - (a * self.nxt[:, group]).sum(2))[..., None])[0][:, 0]

    def drop(self) -> np.ndarray:
        """Her uzman tek başına çıkarılınca sistemin günlük getirisi."""
        return self._system(self.total[..., None] - self.a, self.gain[..., None] - self.a * self.nxt)[0]


def compare(new: np.ndarray, old: np.ndarray, train: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(yıllık katkı %, kanıt gücü t, kazandığı blok sayısı); new: gün x aday."""
    old = old if old.ndim > 1 else old[:, None]
    u = (new - RISK * new * new - old + RISK * old * old)[train]
    t = u.mean(0) / (u.std(0) + 1e-9) * math.sqrt(len(u))
    wins = sum((b.mean(0) > 0).astype(int) for b in np.array_split(u, BLOCKS))
    return u.mean(0) * 36500, t, wins


# --- aday üretimi ---------------------------------------------------------------------------
def birth(rng: np.random.Generator, roster: list[dict], coin: dict[str, list[float]], market: dict[str, list[float]]) -> dict:
    """Yeni aday: sıfırdan kural, mevcut uzmanın komşusu ya da iki uzmanın melezi. coin/market: {bilgi: olası eşikler}."""
    pick = lambda v: v[int(rng.integers(len(v)))]  # noqa: E731

    def gate():
        n = pick(sorted(market))
        return [n, pick(["<", ">"]), pick(market[n])]

    rules = [p for p in roster if p["tip"] != "model"]
    x = rng.random()
    if x < 0.45 and rules:
        p = {**pick(rules)}
        p["kapi"] = [list(k) for k in p.get("kapi", [])]
        y = rng.random()
        if y < 0.4 and len(p["kapi"]) < 2:
            p["kapi"].append(gate())
        elif y < 0.6 and p["kapi"]:
            p["kapi"][int(rng.integers(len(p["kapi"])))] = gate()
        elif "x" in p:
            p["x"] = pick(coin[p["bilgi"]])
        elif "k" in p:
            p["k"] = pick([1, 2, 3, 5, 8])
        elif "bilgi" in p:
            p["bilgi"] = pick(["hiz7", "hiz14", "hiz30", "hiz90", "goreli"])
        else:
            p["kapi"] = [gate()]
        other = pick(rules).get("kapi")
        if y > 0.85 and other and len(p["kapi"]) < 2:
            p["kapi"].append(list(pick(other)))
    else:
        tip = pick(["btc", "sepet", "guc", "esik", "esik", "ilk", "ilk"])
        p = {"tip": tip}
        if tip == "guc":
            p["bilgi"] = pick(["hiz3", "hiz7", "hiz14", "hiz30", "hiz90", "goreli"])
        elif tip == "esik":
            n = pick(sorted(coin))
            p.update(bilgi=n, op=pick(["<", ">"]), x=pick(coin[n]))
        elif tip == "ilk":
            p.update(bilgi=pick(["hiz3", "hiz7", "hiz14", "hiz30", "hiz90", "goreli", "hacim"]), k=pick([1, 2, 3, 5, 8]))
        p["kapi"] = [gate() for _ in range(int(rng.integers(0 if tip not in ("btc", "sepet") else 1, 3)))]
    p["kapi"] = sorted(p["kapi"])
    if not p["kapi"]:
        del p["kapi"]
    return p


def _same(c: np.ndarray, team: np.ndarray) -> np.ndarray:
    """Her adayın ekipteki en benzer uzmanla günlük ilişkisi."""
    a, b = (v - v.mean(0) for v in (c, team))
    return (a.T @ b / (np.sqrt((a * a).sum(0))[:, None] * np.sqrt((b * b).sum(0)) + 1e-12)).max(1)


def fresh(rng: np.random.Generator, roster: list[dict], coin: dict, market: dict, size: int, seen: set[str],
          extra: list[dict] = ()) -> list[dict]:
    """Daha önce denenmemiş adaylar; seen'e eklenir."""
    out = []
    for p in [*extra, *(birth(rng, roster, coin, market) for _ in range(size * 3))]:
        k = zihin.key(p)
        if k not in seen and len(out) < size:
            seen.add(k)
            out.append(p)
    return out


def nominate(team: Ekip, c: np.ndarray, train: np.ndarray, check: np.ndarray, most: int) -> list[dict]:
    """Çıraklığa değer adaylar (en iyisi başta). c: gün x aday getiri; yalnızca eğitim günlerine bakılır."""
    with_c, both = team.add(c), train | check
    gain, t, wins = compare(with_c, team.own, train)
    late = compare(with_c, team.own, check)[1]
    ok = (t > BAR[0]) & (late > BAR[1]) & (wins >= BLOCKS - 2) & (c[both].std(0) > 0)
    score = np.where(ok, np.minimum(t / BAR[0], late / BAR[1]), 0)
    out: list[dict] = []
    for i in np.argsort(-score):
        if not ok[i] or len(out) >= most:
            break
        if _same(c[both][:, [i]], np.column_stack([team.r[both], *(c[both][:, x["i"]] for x in out)]))[0] < SAME:
            out.append({"i": int(i), "puan": round(float(score[i]), 3), "katki": round(float(gain[i]), 2)})
    return out


def neighbours(p: dict, coin: dict[str, list[float]], market: dict[str, list[float]]) -> list[dict]:
    """Adayın her sayısını ızgarada bir adım oynatan komşular."""
    out = []

    def steps(grid, v):
        i = int(np.argmin(np.abs(np.array(grid, float) - v)))
        return [grid[j] for j in (i - 1, i + 1) if 0 <= j < len(grid)]
    if "x" in p:
        out += [{**p, "x": v} for v in steps(coin[p["bilgi"]], p["x"])]
    if "k" in p:
        out += [{**p, "k": v} for v in steps([1, 2, 3, 5, 8], p["k"])]
    for i, (name, op, x) in enumerate(p.get("kapi", [])):
        out += [{**p, "kapi": [[name, op, v] if j == i else k for j, k in enumerate(p["kapi"])]} for v in steps(market[name], x)] if name in market else []
    return out


def verdict(days: int, gain: float, t: float) -> str:
    """Çırağın canlı günlerine göre karar: katil, gonder ya da izle."""
    if days >= JOIN and gain > 0 and t > 1:
        return "katil"
    if days >= LAST or days >= JOIN and t < 0:
        return "gonder"
    return "izle"
