"""Öğrenen botlar: ne alacağını değil, NASIL öğreneceğini geliştiren küçük bot nüfusu.

Her botun geni bir öğrenme biçimidir: ne kadar geriye bakar, hangi piyasa verisine kulak verir, ne kadar kanıt ister, kendi
hatasından sonra ne kadar frene basar. Bir "okul" 24 bottan oluşur ve bütün geçmişi baştan sona gün gün yaşar:
  her gün    bot, o güne en çok benzeyen geçmiş günlerde kazanan uzmanlara pay verir; sonucu ertesi gün görür
  her gün    son sonuçları iyi olan botun okulda sözü artar, kötü olanınki azalır
  30 günde   en zayıf bot elenir, yerine iyi bir botun üç değiştirilmiş kopyasından en iyisi geçer
Hiçbir karar geleceği bilmez, yeni gün gelince geçmiş kararlar değişmez. Kasa günlerinden (usable=False) hiç öğrenilmez.
"""

from __future__ import annotations

import hashlib
import os

import numpy as np

BOTS, STEP, START, OLD = 24, 30, 360, 180  # nüfus, evrim aralığı, ilk evrim günü, elenebilmek için en az yaş
LOOK, KIDS, WAIT = 720, 3, 120  # uygunluk penceresi, bir elemedeki kopya sayısı, ısınma
RISK, SPEED, HALF = 5.0, 5.0, 180  # dalgalanma cezası, sözün değişme hızı, sözün yarı ömrü
BLOCK = STEP * 8
# gen: log(bakış ömrü), log(benzerlik genişliği), kanıt eşiği, fren eğimi, fren tabanı, dört piyasa verisinin önemi
LOW = np.array([np.log(100), np.log(0.5), 0, 0, 0, 0, 0, 0, 0.0])
HIGH = np.array([np.log(3000), np.log(1.8), 1.5, 2, 2, 1.5, 1.5, 1.5, 1.5])


def worth(g: np.ndarray) -> np.ndarray:
    return g - RISK * g * g


class Gecmis:
    """Okulların yaşadığı geçmiş. r: gün x uzman net getiri, x: piyasa durumu (4 sütun), usable: öğrenilebilir gün,
    live: uzman o gün ekipte miydi. t'deki kararın sonucu t+1'in getirisidir."""

    def __init__(self, r: np.ndarray, x: np.ndarray, usable: np.ndarray, live: np.ndarray | None = None):
        self.n, self.usable = len(r), np.asarray(usable, bool)
        self.r, self.x = r.astype(np.float32), x.astype(np.float32)
        self.live = None if live is None or live.all() else live.astype(np.float32)
        self.next = np.zeros_like(self.r)
        self.next[:-1] = self.r[1:]
        self.sq = self.next * self.next
        self.blocks: dict[int, tuple] = {}  # uzaklıklar: gen değişse de aynı

    def key(self, n: int) -> str:
        """İlk n günün parmak izi: aynıysa okul kaldığı yerden sürer."""
        on = np.ones(self.r.shape[1], bool) if self.live is None else self.live[:n].any(0)  # sonradan katılan uzman geçmişi değiştirmez
        h = hashlib.sha1(repr((n, int(on.sum()))).encode())
        for a in (self.r[:n, on], self.x[:n], self.usable[:n], *([] if self.live is None or self.live[:n, on].all() else [self.live[:n, on]])):
            h.update(np.ascontiguousarray(a).tobytes())
        return h.hexdigest()

    def _block(self, i: int) -> tuple:
        if i not in self.blocks:
            a, e = i * BLOCK, min((i + 1) * BLOCK, self.n)
            age = np.arange(a, e, dtype=np.float32)[:, None] - np.arange(e, dtype=np.float32)
            self.blocks[i] = ([np.subtract.outer(self.x[a:e, j], self.x[:e, j]) ** 2 for j in range(self.x.shape[1])], age, (age > 0) & self.usable[:e])
        return self.blocks[i]

    def rows(self, q: np.ndarray, a: int, e: int, g: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Bir botun [a, e) günlerindeki (aynı blokta) frensiz payları ve freni. g: frensiz günlük sonucu, yerinde doldurulur."""
        i = a // BLOCK
        dist, age, past = self._block(i)
        s = slice(a - i * BLOCK, e - i * BLOCK)
        k = weigh(q, [d[s, :e] for d in dist], past[s, :e], age[s, :e])
        p = pays(q, k, self.next[:e], self.sq[:e], None if self.live is None else self.live[a:e])
        p[:max(0, WAIT - a)] = 0
        g[a:e] = (p * self.next[a:e]).sum(1)
        return p, brake(q, k, g[:e])

    def life(self, q: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
        """Botun ilk n gününü baştan yaşatır: frensiz ve frenli sonuçları."""
        g, b = np.zeros(n, np.float32), np.zeros(n, np.float32)
        for a in range(0, n, BLOCK):
            e = min(a + BLOCK, n)
            b[a:e] = self.rows(q, a, e, g)[1]
        return g, g * b


def weigh(q, dist: list[np.ndarray], past: np.ndarray, age: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
    """Hangi geçmiş gün ne kadar sayılır: (ağırlık, etkin gün sayısının karekökü)."""
    k = np.zeros(past.shape, np.float32) if age is None else age * np.float32(-np.log(2) / np.exp(q[0]))
    wide = 1 / (2 * np.exp(2 * q[1]))
    for j, d in enumerate(dist):
        k -= np.float32(q[5 + j] * wide) * d
    np.exp(k, k)
    k *= past
    total = k.sum(1) + np.float32(1e-9)
    ne = np.sqrt(total * total / (np.einsum("ij,ij->i", k, k) + np.float32(1e-9)))
    k /= total[:, None]
    return k, ne


def pays(q, k: tuple, nxt: np.ndarray, sq: np.ndarray, live: np.ndarray | None) -> np.ndarray:
    mu = k[0] @ nxt
    var = np.maximum(k[0] @ sq - mu * mu, 0)
    p = np.maximum(mu / np.sqrt(var + np.float32(1e-7)) * k[1][:, None] - np.float32(q[2]), 0) * np.float32(0.5)
    if live is not None:
        p = p * live
    return p / np.maximum(p.sum(1, keepdims=True), 1)


def brake(q, k: tuple, g: np.ndarray) -> np.ndarray:
    mu = k[0] @ g
    var = np.maximum(k[0] @ (g * g) - mu * mu, 0)
    return 1 / (1 + np.exp(-(mu / np.sqrt(var + np.float32(1e-7)) * k[1] * np.float32(q[3]) + np.float32(q[4]))))


class Okul:
    """Tohumu belli bir okul. Aynı geçmiş ve tohum her zaman aynı kararları verir."""

    def __init__(self, seed: int):
        self.seed, self.t = seed, 0  # t: yaşanmış ve kesinleşmiş gün sayısı
        self.turn = seed * 7 % STEP  # okullar aynı gün değil sırayla evrimleşir: hemen her gün bir okulda bir şey değişir
        r = np.random.default_rng([146, seed])
        self.genes = r.uniform(LOW, HIGH, (BOTS, len(LOW)))
        self.born, self.said = np.zeros(BOTS, int), np.zeros(BOTS)
        self.raw, self.net = np.zeros((0, BOTS), np.float32), np.zeros((0, BOTS), np.float32)
        self.free = self.p = None  # okulun frensiz ve frenli uzman payları
        self.changed = 0

    def _evolve(self, z: Gecmis, t: int) -> None:
        r = np.random.default_rng([146, self.seed, t])
        look = np.flatnonzero(z.usable[:t])[-LOOK:]
        fit = lambda g: float(worth(g[look].astype(float)).mean())  # noqa: E731
        f = np.array([fit(self.net[:, i]) for i in range(BOTS)])
        old = np.flatnonzero(t - self.born >= OLD)
        if not len(old) or not len(look):
            return
        bad, good = old[np.argmin(f[old])], np.argsort(-f, kind="stable")[:BOTS // 2]
        kids = [np.clip(self.genes[r.choice(good)] + r.normal(0, 0.2, len(LOW)) * (HIGH - LOW), LOW, HIGH) for _ in range(KIDS)]
        lives = [z.life(q, t) for q in kids]
        k = int(np.argmax([fit(g) for _, g in lives]))
        self.genes[bad], self.born[bad], self.said[bad] = kids[k], t, np.median(self.said)
        self.raw[:, bad], self.net[:, bad] = lives[k]
        self.changed += 1

    def run(self, z: Gecmis, folder: str = "", tick=lambda done: None) -> "Okul":
        """Geçmişi (kaldığı yerden) bugüne kadar yaşar. Yarım kalan 30 günlük dilim diske yazılmaz, her gün yeniden hesaplanır.
        tick(oran) her dilimde çağrılır; hata fırlatırsa (uygulama kapanıyor) yaşananlar yazılır, sonra oradan sürülür."""
        self._load(z, folder)
        fade, e_n = 0.5 ** (1 / HALF), z.r.shape[1]
        if self.p is None:
            self.free = self.p = np.zeros((0, e_n), np.float32)
        while self.t < z.n:
            a = self.t
            try:
                tick(a / z.n)
            except BaseException:
                self._save(z, folder)
                raise
            turn = (a - self.turn) % STEP
            if turn == 0 and a >= START:
                if a + STEP >= z.n:
                    self._save(z, folder)
                self._evolve(z, a)
            e = min(a + STEP - turn, (a // BLOCK + 1) * BLOCK, z.n)
            part = np.zeros((BOTS, e - a, e_n), np.float32)
            b = np.zeros((e - a, BOTS), np.float32)
            raw = np.concatenate([self.raw, np.zeros((e - a, BOTS), np.float32)])
            for i in range(BOTS):
                g = raw[:, i].copy()
                part[i], b[:, i] = z.rows(self.genes[i], a, e, g)
                raw[:, i] = g
            net = np.concatenate([self.net, raw[a:e] * b])
            say = np.zeros((e - a, BOTS), np.float32)
            for t in range(a, e):
                w = np.exp(SPEED * (self.said - self.said.max()))
                say[t - a] = w / w.sum()
                if z.usable[t]:
                    self.said = self.said * fade + worth(net[t].astype(float))
            self.raw, self.net = raw, net
            self.free = np.concatenate([self.free, np.einsum("ti,ite->te", say, part)])
            self.p = np.concatenate([self.p, np.einsum("ti,ite->te", say * b, part)])
            self.t = e
        self.say = say[-1]
        return self

    # --- disk: okul kapanınca kaybolmasın, her gün baştan yaşamasın ----------------------------------
    KEEP = ("genes", "born", "said", "raw", "net", "free", "p")

    def _file(self, folder: str) -> str:
        return os.path.join(folder, f"okul-{self.seed}.npz")

    def _save(self, z: Gecmis, folder: str) -> None:
        if not folder:
            return
        os.makedirs(folder, exist_ok=True)
        tmp = f"{self._file(folder)}.{os.getpid()}.npz"
        np.savez(tmp, t=self.t, changed=self.changed, key=z.key(self.t), **{k: getattr(self, k) for k in self.KEEP})
        os.replace(tmp, self._file(folder))

    def _load(self, z: Gecmis, folder: str) -> None:
        if not folder or not os.path.exists(self._file(folder)):
            return
        try:
            with np.load(self._file(folder)) as f:
                t = int(f["t"])
                if t > z.n or str(f["key"]) != z.key(t):
                    return
                got, changed = {k: f[k] for k in self.KEEP}, int(f["changed"])
            more = z.r.shape[1] - got["p"].shape[1]  # bu arada ekibe katılan uzmanların geçmiş payı sıfırdır
            if more < 0:  # ekip küçülmüş: dosya başka bir ekibin, baştan yaşa
                return
            for k in ("p", "free"):
                got[k] = np.pad(got[k], ((0, 0), (0, more)))
            self.t, self.changed = t, changed
            for k, v in got.items():
                setattr(self, k, v)
        except Exception:  # bozuk dosya çok çeşitli hatalar verir; önbellektir, baştan yaşanır
            return

    def ask(self, z: Gecmis, x: np.ndarray, learn: np.ndarray) -> np.ndarray:
        """Bugünkü bot nüfusunun hiç yaşamadığı günlerdeki (kasa) payları. learn: hafızaya bakılabilecek günler."""
        out = np.zeros((len(x), z.r.shape[1]))
        dist = [np.subtract.outer(x[:, j].astype(np.float32), z.x[:, j]) ** 2 for j in range(z.x.shape[1])]
        for i, q in enumerate(self.genes):
            k = weigh(q, dist, np.broadcast_to(learn, (len(x), z.n)), None)
            out += self.say[i] * pays(q, k, z.next, z.sq, None) * brake(q, k, self.raw[:, i])[:, None]
        return out
