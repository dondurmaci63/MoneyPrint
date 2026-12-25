"""Sistemin bütünü: verileri zincire dizer, uzman ekibini çalıştırır, büyütür, sınar ve ekranda görünen her şeyi üretir.

İki iş vardır:
  yenile()  yeni gün ya da yeni veri gelince: tablolar, çırak kararları, okullar ve ders defteri, sınav, hata defteri, karne
  nesil()   günde en çok DAILY aday: yeni uzman adayları dener. Ölçtük, çok denemek iyi uzman bulmuyor, yalnızca şansı
            büyütüyor. Deneme kimseyi ekibe sokmaz: çırak, doğumundan sonraki yeni günlerle kanıtlarsa katılır.
Okullar (ogrenci.py) her yeni günün sonucunu yaşar, 30 günde bir evrimleşir; uygulamanın çalıştığı her yeni gün bir okul
daha açılır. Öğrenen botlar ve trend topluluğu gölgededir (golge.py): söz hakkını ancak yeni günlerde kazanırlar.
Durum her adımda diske yazılır, süreç nerede kapanırsa oradan sürer.
"""

from __future__ import annotations

import logging
import os
import time

import numpy as np

from . import defter, golge, model, nesil, ongoru, ozellik, sinav, zihin
from .bot import Market
from .ogrenci import BOTS, Gecmis, Okul
from .veri import read_json, write_atomic, write_json

log = logging.getLogger("moneyprint.lab")
BATCH = 500  # bir nesildeki aday
DAILY = 10_000  # bir günde en çok aday
SEEN = 300_000  # tekrar denenmesin diye akılda tutulan en çok tarif (bellek dolmasın)
NEED = 700  # sistemin çalışması için en az gün
OKUL, MOST = 4, 16  # ilk gün açılan okul, en çok okul (seçim yok: hepsi eşit söz alır)
NEW = {"surum": 5, "no": 0, "denenen": 0, "bugun": 0, "gun": 0, "ciraklar": [], "katilan": [], "cikan": [], "eklenen": 0, "ayrilan": 0,
       "okullar": [], "gunluk": [], "egri": [], "sinavlar": [], "en_iyi": 0, "kasa": None, "puan": None}


def _tr(v: float, d: int = 1) -> str:
    return f"{v:.{d}f}".replace(".", ",")


class Beyin:
    def __init__(self, folder: str, cache: str, titles: dict[str, str]):
        self.dir, self.cache, self.titles = folder, cache, titles
        self.s = {**NEW, **{k: ([] if isinstance(v, list) else v) for k, v in NEW.items()}, **read_json(self._p("gelisim.json"), {})}
        self.family = read_json(self._p("aile.json"), [])
        self.karne = ongoru.Karne(self._p("karne.json"))
        self.yaris = golge.Yaris(self._p("golge.json"))
        self.exam: dict | None = read_json(self._p("son_sinav.json"), None)
        self.parts: dict = {}  # ekranın hazır parçaları
        self.ready, self.speed = False, 0.0
        self._seen: set[str] = set()

    def _p(self, name: str) -> str:
        return os.path.join(self.dir, name)

    def save(self) -> None:
        write_json(self._p("gelisim.json"), self.s)

    # --- ekip -------------------------------------------------------------------------------------
    @property
    def core(self) -> list[dict]:
        return [p for _, _, p in nesil.CORE]

    @property
    def joined(self) -> list[dict]:
        return [x for x in self.s["katilan"] if not x.get("son")]

    def used(self) -> tuple[list[dict], np.ndarray]:
        """Kullanılan ekip ve her uzmanın hangi günlerde ekipte olduğu. Sonradan katılan geçmişi değiştirmez, ayrılanın geçmişi silinmez."""
        roster = self.core + [x["p"] for x in self.s["katilan"]]
        live = np.ones((len(self.zs.day), len(roster)), bool)
        for i, x in enumerate(self.s["katilan"], len(self.core)):
            live[:, i] = (self.zs.day >= x["katildi"]) & (self.zs.day < (x.get("son") or 1 << 40))
        return roster, live

    # --- yeni gün ----------------------------------------------------------------------------------
    def yenile(self, mk: dict[str, Market], now: float | None = None, tick=lambda pct: None) -> None:
        """tick(yüzde) okullar geçmişi yaşarken çağrılır; hata fırlatırsa iş yarıda kesilir ve sonra oradan sürer."""
        t0, now = time.time(), now or time.time()
        self.h = self.hc = self.team = self.team_s = None  # eski büyük tablolar yenileriyle aynı anda bellekte durmasın
        a, b = nesil.pools(mk["tr"].first_month)
        panels = {name: zihin.Panel(m, {"egitim": a, "yeni": b, "tam": None}) for name, m in mk.items()}
        tr, old = panels["tr"], panels.get("kuresel")
        chain = lambda pool: nesil.Zincir(tr, old, sinav.KASA, pool, self.cache)  # noqa: E731
        self.zt, self.zs, self.zy = chain("egitim"), chain("tam"), chain("yeni")
        if len(self.zs.day) < NEED:
            raise ValueError("Öğrenmek için yeterli gün yok")
        self.h = zihin.Hafiza(self.zs.x, self.zs.usable)
        n = int((self.zs.day <= nesil.day_of(nesil.CHECK[1])).sum())
        self.zc = self.zt.cut(n)
        # aday seçerken hafıza sınav günlerini hiç bilmez; yoksa sınavda iyi olan adaylar kayırılırdı
        self.hc = zihin.Hafiza(self.zc.x, self.zc.usable & ~self.zc.between(*sinav.KURESEL_SINAV))
        self.train, self.check = self.zc.between(*nesil.TRAIN), self.zc.between(*nesil.CHECK)
        names = [d.names for d, *_ in self.zs.parts]
        self.coin = {k: v[1] for k, v in ozellik.COIN.items()}
        self.market = {k: ozellik.grid(k) for k in names[0] if k not in ozellik.COIN and all(k in x for x in names)}
        day = int(self.zs.day[-1])
        if day != self.s["gun"]:
            if not self.s["okullar"]:
                self.s["okullar"] = [{"no": i + 1, "dogum": 0} for i in range(OKUL)]
            elif day > self.s["gun"] and len(self.s["okullar"]) < MOST:
                self.s["okullar"].append({"no": len(self.s["okullar"]) + 1, "dogum": day})
            self.s.update(gun=day, bugun=0)
        self._judge(day)
        self._race(tr, day)
        self._teach()
        self._school(tick)
        self._today(tr, now)
        self._exam_and_books(day)
        model.clean_cache(self.cache, {d.stamp for d, *_ in self.zs.parts})
        self.save()
        self.ready = True
        log.info("Sistem yenilendi: gün %s, seviye %d, %.1f sn", np.datetime64(day, "D"), self.exam["seviye"], time.time() - t0)

    def _judge(self, day: int) -> None:
        """Çırakların ve sonradan katılanların yeni günlerdeki karnesi. Zaten yaşanmış günlerle değil, doğumdan sonrakilerle."""
        s = self.s
        roster = self.core + [x["p"] for x in self.joined]
        self.team_s = nesil.Ekip(self.h, np.stack([self.zs.returns(p) for p in roster], 1))
        left, came = [], []
        for x in list(s["ciraklar"]):
            live = self.zs.day > x["dogum"]
            x["gun"], x["canli"], x["t_canli"] = int(live.sum()), None, 0.0
            if x["gun"] >= 10:
                g, t, _ = nesil.compare(self.team_s.add(self.zs.returns(x["p"])[:, None]), self.team_s.own, live)
                x["canli"], x["t_canli"] = round(float(g[0]), 2), round(float(t[0]), 2)
            v = nesil.verdict(x["gun"], x["canli"] or 0, x["t_canli"])
            if v != "izle":
                s["ciraklar"].remove(x)
                if v == "katil":
                    s["katilan"].append({**x, "katildi": day})
                    s["eklenen"] += 1
                    came.append(x["ad"])
                else:
                    left.append({**x, "neden": "yeni günlerde fayda etmedi"})
        gain = self.team_s.drop()
        for x in s["katilan"]:
            if x.get("son") or x["p"] not in roster:
                continue
            i = roster.index(x["p"])
            recent = self.zs.day > max(x["katildi"], day - nesil.LAST)
            if recent.sum() >= nesil.JOIN:
                g, t, _ = nesil.compare(self.team_s.own, gain[:, i], recent)
                x["canli"], x["t_canli"] = round(float(g[0]), 2), round(float(t[0]), 2)
                if t[0] < -1:
                    x["son"] = day
                    left.append({**x, "neden": "ekipteyken zarar vermeye başladı"})
        s["cikan"] = (s["cikan"] + left)[-50:]
        if came or left:
            self._note(0, came, [x["ad"] for x in left])

    def _race(self, tr: zihin.Panel, day: int) -> None:
        """Gölge yarışının biten günlerini işler; söz hakkı değiştiyse bugünkü karardan başlar."""
        try:
            self.yaris.resolve(tr)
            for text in self.yaris.judge(day):
                log.info("%s", text)
            self.soz = self.yaris.soz()
        except ValueError as exc:
            log.warning("%s", exc)
            self.soz = []

    def _teach(self) -> None:
        """Aday denemelerinin karşısına çıkacağı ekip: çekirdek + katılanlar + çıraklar, yalnızca eğitim günlerinde."""
        self.roster = self.core + [x["p"] for x in self.joined + self.s["ciraklar"]]
        r = np.stack([(self.zt.returns(p)[:len(self.zc.day)] if p["tip"] == "model" else self.zc.returns(p)) for p in self.roster], 1)
        self.team = nesil.Ekip(self.hc, r)
        both = self.train | self.check
        self.gain = nesil.compare(self.team.own, self.team.drop(), both)[0] if r.shape[1] else np.zeros(0)
        k = len(self.core) + len(self.joined)  # puan yalnızca kararlara katılan ekibin: çıraklar geçmişte seçildiği için şişirirdi
        own = self.team.own if r.shape[1] == k else nesil.Ekip(self.hc, r[:, :k]).own
        self.s["puan"] = round(zihin.stats(own[both, 0])["yillik"], 2)
        if not self.s["egri"] or self.s["egri"][-1][1] != self.s["puan"]:
            self.s["egri"] = (self.s["egri"] + [[self.s["no"], self.s["puan"]]])[-400:]

    def _school(self, tick) -> None:
        """Bütün okullar geçmişi kaldığı yerden bugüne kadar yaşar; sistem onların kararlarıyla kurulur."""
        roster, live = self.used()
        g = Gecmis(np.stack([self.zs.returns(p) for p in roster], 1), self.zs.x, self.zs.usable, live)
        rows, folder, out = self.s["okullar"], os.path.join(self.cache, "okul"), []
        for i, x in enumerate(rows):
            out.append((Okul(x["no"]).run(g, folder, lambda done, i=i: tick((i + done) / len(rows) * 100)), x["dogum"]))
        self.sys = sinav.Sistem(self.zs, self.h, roster, live, out, self.soz)

    def _today(self, tr: zihin.Panel, now: float) -> None:
        roster, _ = self.used()
        self.port = self.sys.portfolio()
        w, share = self.port[-1][-1], self.sys.p[-1]
        d = self.forecast = {id(p): ongoru.tahmin(p, p.use["egitim"], banned) for p, _, banned, _ in self.zs.parts}
        lo, hi, crash = d[id(tr)]["alt"][-1], d[id(tr)]["ust"][-1], d[id(tr)]["cokus"][-1]
        tidy = lambda v: round(float(v), 1) if np.isfinite(v) else None  # noqa: E731
        pays = {c: float(w[j]) * 100 for j, c in enumerate(tr.coins)}
        shown = sorted(((c, v) for c, v in pays.items() if v >= 0.5), key=lambda x: -x[1])
        at = {c: j for j, c in enumerate(tr.coins)}
        code = int(defter.regimes(self.zs.x)[-1])
        name, text = defter.regime_text(code)
        top = [(float(share[i]) * 100, nesil.name_of(roster[i], self.titles)[0]) for i in np.argsort(-share) if share[i] > 0.005]
        brake, cash = float(self.sys.brake[-1]), 100 - sum(pays.values())
        k = self.h.own[0][-1]
        near = [i for i in np.argsort(-k)[:60] if k[i] > 0][:30]
        real = self.sys.r[:, 1][np.minimum(np.array(near, int) + 1, len(self.zs.day) - 1)] if near else np.zeros(1)
        why = [f"Bugüne en çok benzeyen {len(near)} geçmiş günün ertesinde coin sepeti günde ortalama %{_tr(abs(real.mean()) * 100, 2)} {'kazandırmış' if real.mean() > 0 else 'kaybettirmiş'}, "
               f"günlerin %{(real > 0).mean() * 100:.0f} kadarı artıda bitmiş."] if near else []
        why.append(("En çok söz hakkı olan uzmanlar: " + ", ".join(n for _, n in top[:3]) + ".") if top else
                   "Hiçbir uzman benzer günlerde yeterince kanıtlı kazanmamış, bu yüzden bekliyor.")
        why.append(f"Hata freni yetkinin %{brake * 100:.0f} kadarını veriyor: sistemin kendi kararları benzer günlerde "
                   + ("iyi gitmiş." if brake > 0.75 else "ortalama gitmiş." if brake > 0.6 else "para kaybettirmiş, bu yüzden pay küçültülüyor."))
        why += [f"{golge.NAMES[x['ad']]} yeni günlerde söz hakkı kazandı, kararda payı var." for x in self.soz if x["son"] is None]
        self.parts["bugun"] = {
            "gun": int(tr.ts[-1]), "dolar": round(cash, 1), "fren": round(brake, 2), "durum": {"ad": name, "anlat": text},
            "paylar": [{"coin": c, "pay": round(v, 1), "alt": tidy(lo[at[c]]), "ust": tidy(hi[at[c]])} for c, v in shown],
            "cokus": None if not np.isfinite(crash) else round(float(crash) * 100, 1),
            "uzmanlar": [{"ad": n, "pay": round(v, 1)} for v, n in top[:10]], "neden": why}
        # canlı karne: tahmin sonuç belli olmadan yazılır, sonra değiştirilemez
        ranges = {c: (float(lo[j]), float(hi[j])) for c, j in at.items() if tr.use["tam"][-1, j] and np.isfinite(lo[j] + hi[j])}
        try:
            self.karne.add(int(tr.ts[-1]), int(now * 1000), ranges, {c: round(v, 3) for c, v in pays.items() if v > 0})
            self.karne.resolve(tr)
            self.parts["karne"] = self.karne.ozet()
        except ValueError as exc:
            log.warning("%s", exc)
            self.parts["karne"] = None
        try:
            self.yaris.add(int(tr.ts[-1]), int(now * 1000), {k: self._shares(tr, self.sys.rival(k)[-1][-1]) for k in golge.NAMES})
            self.parts["golge"] = self.yaris.ozet()
        except ValueError as exc:
            log.warning("%s", exc)
            self.parts["golge"] = None

    @staticmethod
    def _shares(tr: zihin.Panel, w: np.ndarray) -> dict[str, float]:
        return {c: round(float(v) * 100, 3) for c, v in zip(tr.coins, w) if v > 0}

    def _forecast_skill(self) -> dict | None:
        """Sınav dönemlerinde aralık tahmininin karnesi (iki piyasa, ölçüm sayısına göre ağırlıklı)."""
        rows = []
        for (d, _, banned, _), (a, b) in zip(self.zs.parts[::-1], ((sinav.SINAV_START, "2100-01-01"), sinav.KURESEL_SINAV)):
            q = ongoru.beceri(d, self.forecast[id(d)], (d.day >= nesil.day_of(a)) & (d.day <= nesil.day_of(b)), banned)
            if q["n"]:
                rows.append((q["n"], q["model"]["kapsama"], q["beceri"]))
        if not rows:
            return None
        n, cover, skill = (np.array(v, float) for v in zip(*rows))
        return {"kapsama": round(float((n * cover).sum() / n.sum()), 1), "beceri": round(float((n * skill).sum() / n.sum()), 1)}

    def _exam_and_books(self, day: int) -> None:
        roster, live = self.used()
        team = "-".join(["bant", *sorted(zihin.key(x["p"]) + str(x["katildi"]) + str(x.get("son") or "") for x in self.s["katilan"]),
                         *(f"{x['ad']}{x['bas']}{x['son'] or ''}" for x in self.soz)])
        z = self.zs
        new = sinav.Sistem(self.zy, self.h, roster, live)
        rivals = {k: self.sys.run(self.sys.rival(k)) for k in golge.RIVALS}
        # yarışmacılar aynı günlerde denendi: şans testi onları da birer deneme sayar
        m = sinav.measure(self.sys, new, [*rivals.values(), *self._relatives(team, self.sys.run(self.port))], self._forecast_skill())
        ladder = sinav.judge(m)
        lvl, r = sinav.level(ladder), m["getiri"]
        chain = [len(z.parts), int(z.day[0]), len(z.day)]  # küresel geçmiş sonradan inerse sınav yenilenir
        fresh = not self.exam or self.exam["gun"] != day or self.exam["ekip"] != team or self.exam["zincir"] != chain
        if fresh:
            self.exam = {"no": len(self.s["sinavlar"]) + 1, "ts": int(time.time()), "gun": day, "ekip": team, "zincir": chain, "seviye": lvl,
                         "basamaklar": ladder, "ozet": m["ozet"], "alanlar": self._areas(m, ladder, lvl)}
            self.s["sinavlar"].append([self.exam["no"], self.exam["ts"], lvl, sum(x["gecti"] for b in ladder for x in b["testler"])])
            self.s["en_iyi"] = max(self.s["en_iyi"], lvl)
            self.save()  # kitaplar yavaş; burada kapanırsa sınav sayısı ve dosyası çelişmesin
            write_json(self._p("son_sinav.json"), self.exam)
            write_json(self._p(os.path.join("sinavlar", f"sinav-{self.exam['no']:04d}.json")), self.exam)
        if not any(x["ekip"] == team for x in self.family):
            seen = ~z.between(*sinav.KASA)  # kasa açılmadan sonucu dosyaya da yazılmaz
            self.family.append({"ekip": team, "gun": z.day[seen].tolist(), "getiri": [round(float(v), 6) for v in r[seen]]})
            write_json(self._p("aile.json"), self.family)
        if lvl == len(sinav.LEVELS) and self.s["kasa"] is None and len(z.parts) > 1:
            v = sinav.vault(self.sys)
            self.s["kasa"] = {"acildi": True, "ts": int(time.time()), **v}
        btc, basket = z.returns({"tip": "btc"}), z.returns({"tip": "sepet"})
        keep = z.usable.copy()
        keep[-1] = True
        self.parts["egriler"] = {k: defter.weekly_curve(z.day, v, keep) for k, v in (("sistem", r), ("btc", btc), ("sepet", basket))}
        self.parts["ogrenen"] = self._growth(rivals, r, btc, basket)
        self.parts["cokusler"] = {"liste": sinav.report(self.sys, rivals["ogrenen"], r), "gece": round(float(self.port[-1][-1].sum()) * 30, 1)}
        self.parts["hatalar"] = defter.mistakes(z.x, z.usable, r, self.sys.brake)
        exam_days = (z.between(*sinav.KURESEL_SINAV) | z.between(sinav.SINAV_START, "2100-01-01")) & z.usable
        used = self.core + [x["p"] for x in self.joined]
        self.team_s = nesil.Ekip(self.h, np.stack([z.returns(p) for p in used], 1))
        self.parts["veri_karnesi"] = defter.data_card(self.zc, z, self.h, self.hc, used, self.team, self.team_s, self.train | self.check, exam_days)
        rows = ["gun,sistem,btc,sepet,dolar_payi,fren"]
        cash = 1 - np.concatenate([w.sum(1)[u] for w, (_, u, _, _) in zip(self.port, z.parts)])
        for i in np.flatnonzero(keep):
            rows.append(f"{np.datetime64(int(z.day[i]), 'D')},{r[i]:.6f},{btc[i]:.6f},{basket[i]:.6f},{cash[i]:.4f},{self.sys.brake[i]:.3f}")
        write_atomic(self._p("gunluk_getiri.csv"), "\n".join(rows) + "\n")

    def _growth(self, rivals: dict[str, np.ndarray], r: np.ndarray, btc: np.ndarray, basket: np.ndarray) -> dict:
        """Öğrenen botların ekranı: okullar, ders defteri ve yıl yıl ana kararla kıyas (kasa günleri hariç)."""
        z, rows = self.zs, []
        year = z.day.astype("datetime64[D]").astype("datetime64[Y]").astype(int) + 1970
        keep = ~z.between(*sinav.KASA) & (np.arange(len(z.day)) >= zihin.WARMUP)
        exam = z.between(*sinav.KURESEL_SINAV) | z.between(sinav.SINAV_START, "2100-01-01")
        for y in np.unique(year[keep]):
            q = keep & (year == y)
            a = zihin.stats(r[q])
            rows.append({"yil": int(y), "gun": int(q.sum()), "sinav": round(float(exam[q].mean()) * 100), "sistem": a["getiri"], "dusus": a["dusus"],
                         **{k: zihin.stats(v[q])["getiri"] for k, v in {**rivals, "btc": btc, "sepet": basket}.items()}})
        first = self.s.setdefault("ilk_gun", int(z.day[-1]))
        return {"okul": len(self.s["okullar"]), "en_cok": MOST, "bot": len(self.s["okullar"]) * BOTS, "evrim": sum(o.changed for o, _ in self.sys.okul),
                "yeni_gun": int((z.day > first).sum()), "yillar": rows, "defter": self.sys.ders.book(z.day)}

    def _relatives(self, team: str, now: np.ndarray) -> list[np.ndarray]:
        """Şans testinin ailesi: daha önce sınanan başka ekipler, bugünkü günlere hizalanmış."""
        day, out = self.zs.day, []
        for x in self.family:
            if x["ekip"] != team:
                own = now.copy()
                k = np.array(x["gun"])
                at = np.searchsorted(day, k)
                ok = (at < len(day)) & (day[np.minimum(at, len(day) - 1)] == k)
                own[at[ok]] = np.array(x["getiri"])[ok]
                out.append(own)
        return out

    @staticmethod
    def _areas(m: dict, ladder: list[dict], lvl: int) -> list[dict]:
        """Alan alan sistem, BTC ve sepet; geçti mi sütunu bir sonraki basamağın sınırına göredir."""
        ok = {x["kod"]: x["gecti"] for x in ladder[min(lvl, len(ladder) - 1)]["testler"]}
        week = {"yukselis": ("Yükselen haftalar", "BTC %3'ten çok artarken"), "dusen": ("Düşen haftalar", "BTC %3'ten çok düşerken"),
                "yatay": ("Yatay haftalar", "BTC yerinde sayarken"), "cokus": ("Çöküş haftaları", "Sepet %10'dan çok düşerken"),
                "hepsi": ("Bütün haftalar", "Sınavdaki her hafta")}
        rows = [{"ad": week[k][0], "anlat": f"{week[k][1]}, haftalık ortalama ({v[3]} hafta)", "sistem": round(v[0], 2), "btc": round(v[1], 2),
                 "sepet": round(v[2], 2), "gecti": ok.get(k)} for k, v in m["alanlar"].items()]
        for x in m["ozet"]:
            rows.append({"ad": x["ad"], "anlat": f"Dönemin toplamı, sistemin en büyük düşüşü %{_tr(x['sistem']['dusus'])}", "sistem": x["sistem"]["getiri"],
                         "btc": x["btc"]["getiri"], "sepet": x["sepet"]["getiri"], "gecti": None})
        if "yeni" in m:
            rows.append({"ad": "Hiç görmediği coinler", "anlat": "BTC olmadan, yıllık", "sistem": m["yeni"], "btc": None, "sepet": m["yeni_sepet"], "gecti": ok["yeni"]})
        for code, title in (("masraf", "{} kat masraf"), ("gecikme", "{} gün geç kalma"), ("eksik", "Verinin yüzde {} kadarı eksik")):
            for k in (list(m[code])[0], list(m[code])[-1]):
                rows.append({"ad": title.format(str(k).replace(".", ",")), "anlat": "Yıllık", "sistem": m[code][k], "btc": None, "sepet": None, "gecti": m[code][k] > 0})
        return rows

    # --- gelişim -------------------------------------------------------------------------------------
    def nesil(self) -> None:
        """Bir nesil: BATCH aday denenir, iki eğitim döneminde de katkı veren ve sağlamlık testini geçen çırak olur."""
        t0, s = time.time(), self.s
        s["no"] += 1
        c = nesil.fresh(np.random.default_rng([s["no"], 1444]), self.roster, self.coin, self.market, BATCH, self._seen)
        came, left = [], []
        if c:
            r = np.stack([self.zc.returns(p) for p in c], 1)
            self.zc.forget({zihin.key(p) for p in self.roster})
            for x in nesil.nominate(self.team, r, self.train, self.check, 2):
                p = c[x["i"]]
                if not self._solid(p, r[:, x["i"]], s["no"]):
                    continue
                ad, tur = nesil.name_of(p, self.titles)
                if len(s["ciraklar"]) >= nesil.SLOTS:  # yer yoksa: ancak değiş tokuş ekibin eğitim faydasını artırıyorsa
                    young = [q for q in s["ciraklar"] if q.get("gun", 0) < nesil.YOUNG]
                    if not young:
                        continue
                    first = len(self.roster) - len(s["ciraklar"])
                    new = self.team.swap([first + s["ciraklar"].index(q) for q in young], r[:, x["i"]])
                    g = nesil.compare(new, self.team.own, self.train | self.check)[0]
                    if g.max() <= 0:
                        continue
                    weak = young[int(g.argmax())]
                    s["ciraklar"].remove(weak)
                    left.append({**weak, "neden": "yerini daha iyi bir aday aldı"})
                s["ciraklar"].append({"p": p, "ad": ad, "tur": tur, "no": s["no"], "dogum": int(self.zs.day[-1]), "puan": x["puan"], "katki": x["katki"], "gun": 0})
                came.append(ad)
                self._teach()
        if not c or len(self._seen) >= SEEN:
            self._seen.clear()
        s["denenen"] += len(c)
        s["bugun"] += len(c)
        s["cikan"] = (s["cikan"] + left)[-50:]
        self._note(len(c), came, [x["ad"] for x in left])
        self.save()
        if c:
            one = (time.time() - t0) / len(c)
            self.speed = one if not self.speed else 0.8 * self.speed + 0.2 * one

    @property
    def rested(self) -> bool:
        """Bugünün deneme hakkı bitti mi? Yeni gün gelince yeniden açılır."""
        return self.s["bugun"] >= DAILY

    def _solid(self, p: dict, r: np.ndarray, no: int) -> bool:
        """Aday şans eseri mi? Eşikleri bir adım oynayınca da işe yaramalı ve kararları yanlış günlere kaydırılmış kopyaları geçmeli."""
        both = self.train | self.check
        gain = lambda c: nesil.compare(self.team.add(c), self.team.own, both)[0]  # noqa: E731
        near = nesil.neighbours(p, self.coin, self.market)
        if near and float((gain(np.stack([self.zc.returns(q) for q in near], 1)) > 0).mean()) < nesil.NEAR:
            return False
        n = len(r)
        fake = np.stack([np.roll(r, int(k)) for k in np.random.default_rng([no, 147]).integers(60, n - 60, nesil.SHUFFLES)], 1)
        return float((gain(fake) >= gain(r[:, None])[0]).mean()) <= nesil.LUCK

    def _note(self, tried: int, came: list[str], left: list[str]) -> None:
        """Günce: değişiklik olmayan nesiller tek satırda toplanır."""
        g, s = self.s["gunluk"], self.s
        if not g or g[-1]["eklenen"] or g[-1]["cikan"] or g[-1]["gun"] != s["gun"]:
            g.append({"no": s["no"], "gun": s["gun"], "ts": 0, "denenen": 0, "eklenen": [], "cikan": [], "once": g[-1]["sonra"] if g else s["puan"], "sonra": s["puan"]})
        s["ayrilan"] += len(left)
        g[-1].update(no=s["no"], ts=int(time.time()), denenen=g[-1]["denenen"] + tried, eklenen=came, cikan=left, sonra=s["puan"])
        s["gunluk"] = g[-60:]

    # --- ekran ------------------------------------------------------------------------------------------
    def staff(self) -> list[dict]:
        roster, _ = self.used()
        share = self.sys.p[-1]
        out = []
        for i, (ad, tur, p) in enumerate(nesil.CORE):
            out.append({"id": zihin.key(p), "ad": ad, "tur": tur, "nesil": 0, "pay": round(float(share[i]) * 100, 1), "katki": round(float(self.gain[i]), 2)})
        for i, x in enumerate(self.s["katilan"], len(self.core)):
            if not x.get("son") and i < len(roster):
                out.append({"id": zihin.key(x["p"]), "ad": x["ad"], "tur": x["tur"], "nesil": x["no"], "pay": round(float(share[i]) * 100, 1) if i < len(share) else 0,
                            "katki": x.get("canli")})
        for x in self.s["ciraklar"]:
            out.append({"id": zihin.key(x["p"]), "ad": f"{x['ad']} · çırak, {x.get('gun', 0)}/{nesil.JOIN} gün", "tur": x["tur"], "nesil": x["no"], "pay": 0.0, "katki": x["katki"]})
        return out

    def lessons(self) -> list[str]:
        s, ex = self.s, self.exam
        now = ex["ozet"][-1]
        out = [f"Sınavda {ex['seviye']}/{len(sinav.LEVELS)} basamağı geçti (en iyi {s['en_iyi']}).",
               f"{now['ad']}: sistem %{_tr(now['sistem']['getiri'])}, BTC %{_tr(now['btc']['getiri'])}, coin sepeti %{_tr(now['sepet']['getiri'])}. "
               f"En büyük düşüş sistemde %{_tr(now['sistem']['dusus'])}, BTC'de %{_tr(now['btc']['dusus'])}."]
        i = min(ex["seviye"], len(ex["basamaklar"]) - 1)
        miss = [x["ad"] for x in ex["basamaklar"][i]["testler"] if not x["gecti"]]
        if miss:
            out.append(f"{i + 1}. basamakta takıldığı alanlar: {', '.join(miss)}.")
        w = self.parts["ogrenen"]
        used = [x for x in w["defter"] if x["durum"] == "uygulanıyor"]
        g = self.parts["golge"]
        if g:
            out.append(f"Gölge yarışında {g['gun']} yeni gün sonuçlandı, söz hakkı için sonraki bakışa {g['kalan']} gün var.")
        out.append(f"{w['okul']} okulda {w['bot']} bot öğreniyor. Kendi çıkardığı {len(w['defter'])} dersin {len(used)} tanesini uyguluyor, "
                   f"{sum(x['durum'] == 'bırakıldı' for x in w['defter'])} tanesini tutmadığı için bıraktı.")
        fall = [x for x in self.parts["cokusler"]["liste"] if x["sinav"]]
        if fall:
            x = fall[-1]
            out.append(f"Sınavdaki son büyük çöküşte BTC %{_tr(-x['btc'])} düşerken sistemin sonucu %{_tr(x['sistem'])} oldu.")
        bad = [x["ad"] for x in self.parts["hatalar"] if (x["sonra"] or 0) < -0.01]
        if bad:
            out.append(f"Hâlâ kaybettiği piyasa durumları: {' · '.join(bad)}.")
        for word, text in (("yarıyor", "Sınavda ekibe ek fayda getiren veriler"), ("yaramıyor", "Sınavda ek fayda getirmeyen veriler")):
            hit = [x["ad"] for x in self.parts["veri_karnesi"] if x["durum"] == word]
            if hit:
                out.append(f"{text}: {' · '.join(hit)}.")
        tried = f"{s['denenen']:,}".replace(",", ".")
        out.append(f"{tried} aday denendi, {len(s['ciraklar'])} çırak yeni günlerde izleniyor, {len(self.joined)} uzman ekibe sonradan katıldı.")
        if self.parts["bugun"]["cokus"] is None:
            out.append("Çöküş uyarısı denendi, sıklıktan daha iyi bilemediği için gösterilmiyor.")
        return out

    def screen(self) -> dict:
        """Ekranın öğrenme bölümleri (veri, haber ve raporları worker ekler)."""
        s, ex = self.s, self.exam
        out = {"surum": 6, "nesil": {"no": s["no"], "denenen": s["denenen"], "eklenen": s["eklenen"], "cikan": s["ayrilan"],
                                     "sn_deneme": round(self.speed, 4) or None, "gunluk": s["gunluk"][-20:], "egri": s["egri"], "kadro": []},
               "sinav": ex and {"seviye": ex["seviye"], "en_iyi": s["en_iyi"], "ts": ex["ts"], "sayi": len(s["sinavlar"]), "basamaklar": ex["basamaklar"]},
               "alanlar": ex["alanlar"] if ex else [], "kasa": s["kasa"] or {"acildi": False, "gecti": None, "metin": ""},
               "bugun": None, "karne": None, "egriler": {}, "ogrenen": None, "cokusler": None, "hatalar": [], "veri_karnesi": [], "dersler": [], "golge": None}
        if self.ready:
            out.update(self.parts, dersler=self.lessons())
            out["nesil"]["kadro"] = self.staff()
        return out
