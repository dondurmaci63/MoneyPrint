"""Hata defteri ve veri karnesi: sistem nerede yanıldı, hangi veri türü ne işe yarıyor?

İkisi de yalnızca gösterilir ve raporlanır; hiçbir uzman bu tablolara göre seçilmez.
"""

from __future__ import annotations

import numpy as np

from . import nesil
from .bot import DAY

FIRST_DAYS = 60  # bir durumla "ilk karşılaşma" sayılan en çok gün

# veri türü: (ad, anlatım, bilgi adlarının başlangıcı)
KINDS = [
    ("Fiyat hızı", "Coinlerin son 3-90 günde ne kadar hızlı gittiği", ("hiz",)),
    ("Ortalamalar ve zirve", "Fiyatın 20/50/200 günlük ortalamaya ve zirveye uzaklığı", ("ort", "zirve")),
    ("Aşırı alım satım (RSI)", "Fiyatın kısa sürede fazla şişip şişmediği", ("rsi",)),
    ("Oynaklık", "Coinin ne kadar sert dalgalandığı", ("oynaklik",)),
    ("Hacim", "İşlem hacminin olağandan sapması", ("hacim",)),
    ("BTC'ye göre güç", "Coinin BTC'den iyi gidip gitmediği", ("goreli",)),
    ("Kripto piyasası", "BTC'nin eğilimi, oynaklığı ve yükselen coin payı", ("btc", "genis")),
    ("Dünya borsaları", "S&P 500, Nasdaq ve borsa korkusu (VIX)", ("sp500", "nasdaq", "vix")),
    ("Dolar, faiz, altın", "Dünya ekonomisinin gidişi", ("dolar", "faiz", "altin")),
    ("Alıcı payı ve işlem sayısı", "BTC'de alanların payı ve işlem kalabalığı", ("alici_", "islem")),
    ("Fonlama oranı", "Vadeli işlemde yükselişe oynamanın bedeli", ("eth_fon", "fonlama")),
    ("Vadeli pozisyonlar", "Açık pozisyon, uzun/kısa ve alıcı/satıcı oranı", ("acik_poz", "uzun_kisa", "alici_satici")),
    ("Haberler", "Haber tonu, kötü haber yoğunluğu, konular ve başlıklar", ("genel_", "olumsuz_", "konu_", "baslik_")),
    ("Korku endeksi", "Piyasadaki korku ve coşku", ("korku",)),
]


def kind_of(name: str) -> int:
    """En uzun eşleşen başlangıç kazanır (alici_satici, alici_ değildir). Bilinmeyen: -1."""
    hits = [(len(s), i) for i, (_, _, starts) in enumerate(KINDS) for s in starts if name.startswith(s)]
    return max(hits)[1] if hits else -1


def uses(p: dict) -> set[int]:
    names = [k[0] for k in p.get("kapi", [])] + ([p["bilgi"]] if p["tip"] != "model" and "bilgi" in p else [])
    return {kind_of(n) for n in names}


# --- hata defteri ------------------------------------------------------------------------------
def regimes(x: np.ndarray) -> np.ndarray:
    """Zincirin piyasa durumundan (Panel.context) 0..7 arası durum numarası."""
    return (x[:, 0] <= 0) * 4 + (x[:, 1] <= 0) * 2 + (x[:, 2] > 0)


def regime_text(i: int) -> tuple[str, str]:
    down, slow, wild = i & 4, i & 2, i & 1
    name = {(0, 0): "Yükseliş", (0, 2): "Yükselişte soluklanma", (4, 0): "Düşüşte tepki", (4, 2): "Düşüş"}[down, slow]
    return f"{name}, {'sert' if wild else 'sakin'}", (
        f"BTC uzun vadeli ortalamasının {'altında' if down else 'üstünde'}, son 30 günde {'geriliyor' if slow else 'ilerliyor'}, "
        f"fiyat oynaklığı {'yüksek' if wild else 'düşük'}")


def _pct(v: float) -> str:
    return f"%{v:+.2f}".replace(".", ",")


def mistakes(x: np.ndarray, usable: np.ndarray, r: np.ndarray, brake: np.ndarray) -> list[dict]:
    """Her piyasa durumunda sistemin ilk karşılaşmaları ile sonrakiler. r[t+1]: t günündeki kararın sonucu."""
    code, out = regimes(x), []
    nxt = np.append(r[1:], 0.0)
    ok = usable & (brake > 0)
    for i in range(8):
        d = np.flatnonzero(ok & (code == i))
        name, text = regime_text(i)
        row = {"ad": name, "anlat": text, "gun": len(d), "ilk": None, "sonra": None, "fren": None, "ders": "Bu durumla henüz yeterince karşılaşmadı."}
        if len(d) >= 30:
            k = min(FIRST_DAYS, len(d) // 3)
            a, b = float(nxt[d[:k]].mean()) * 100, float(nxt[d[k:]].mean()) * 100
            f = float(brake[d[-30:]].mean())
            late = nxt[d[k:]]
            sure = abs(late.mean()) / (late.std() / len(late) ** 0.5 + 1e-12) > 2
            if b > 0:
                text = "Başta kaybediyordu, sonra kazanmaya başladı." if a < 0 else "Bu durumda baştan beri kazanıyor."
            elif round(b, 3) > round(a, 3):
                text = "Hâlâ kaybediyor ama kayıp küçüldü."
            else:
                text = "Bu durumda henüz öğrenemedi, kaybı küçülmedi."
            text += (" Fren burada parayı kısıyor." if f < 0.6 else "") + ("" if sure else " Fark küçük, şans da olabilir.")
            row.update(ilk=round(a, 3), sonra=round(b, 3), fren=round(f, 2), ders=text)
        out.append(row)
    return sorted(out, key=lambda q: -q["gun"])


# --- veri karnesi --------------------------------------------------------------------------------
def probes(kind: int, names: list[str]) -> list[dict]:
    """Bir veri türünü tek başına sınayan küçük uzmanlar."""
    out = []
    for n in names:
        if kind_of(n) != kind:
            continue
        if n in nesil.ozellik.COIN:
            grid = nesil.ozellik.grid(n)
            out += [{"tip": "esik", "bilgi": n, "op": op, "x": v} for op in "<>" for v in (grid[1], grid[len(grid) // 2], grid[-2])]
            if n.startswith("hiz") or n == "goreli":
                out += [{"tip": "guc", "bilgi": n}, {"tip": "ilk", "bilgi": n, "k": 3}]
        else:
            mid = 0.0 if n.endswith("_fark") or n in ("btc30", "btc200") else 0.5
            out += [{"tip": t, "kapi": [[n, op, mid]]} for t in ("sepet", "btc") for op in "<>"]
    return out


def data_card(zt: "nesil.Zincir", zs: "nesil.Zincir", h, hc, roster: list[dict], team_t: "nesil.Ekip", team_s: "nesil.Ekip",
              train: np.ndarray, exam: np.ndarray) -> list[dict]:
    """zt/hc/team_t: eğitim zinciri (kesik), zs/h/team_s: bugüne kadarki zincir. Her türün en iyi sınayıcısı YALNIZCA eğitimde
    seçilir, sonra hiç görülmeyen sınav günlerinde ne kattığına bakılır."""
    rows, names = [], sorted({n for d, *_ in zs.parts for n in d.names})
    own = team_s.own[:, 0]
    for i, (name, text, _) in enumerate(KINDS):
        ps = probes(i, names)
        row = {"ad": name, "anlat": text, "uzman": sum(i in uses(p) for p in roster), "katki": None, "olmasa": None, "sinav": None, "durum": "kararsız"}
        rows.append(row)
        if not ps:
            continue
        gain, t, _ = nesil.compare(team_t.add(np.stack([zt.returns(p) for p in ps], 1)), team_t.own, train)
        best = int(np.argmax(t))
        g2, t2, _ = nesil.compare(team_s.add(zs.returns(ps[best])[:, None]), team_s.own, exam)
        users = [j for j, p in enumerate(roster) if i in uses(p)]
        if users:
            row["olmasa"] = round(float(nesil.compare(team_s.without(users)[:, None], own, zs.usable)[0][0]), 2)
        ok = "yarıyor" if gain[best] > 0 and t2[0] > 1 else "yaramıyor" if g2[0] <= 0 else "kararsız"
        row.update(katki=round(float(gain[best]), 2), sinav=round(float(g2[0]), 2), durum=ok)
    return rows


def weekly_curve(day: np.ndarray, r: np.ndarray, keep: np.ndarray) -> list[list]:
    """[[ms, birikimli %], ...] haftada bir nokta."""
    c = (np.cumprod(1 + np.where(keep, r, 0)) - 1) * 100
    at = [i for i in range(len(day)) if keep[i] and (i % 7 == 0 or i == len(day) - 1)]
    return [[int(day[i] + 1) * DAY, round(float(c[i]), 1)] for i in at]
