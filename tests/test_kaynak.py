"""Yeni kaynaklar: tek zip'ten üç seri, eski önbelleğin tamamlanması ve biten kaynağın işareti."""
import calendar
import io
import time
import zipfile

from moneyprint.lab import kaynak

GROUP = [k for k in kaynak.KAYNAKLAR if "acik_poz" in (k.ad, k.es)]
NOW = calendar.timegm((2021, 12, 6, 12, 0, 0))


class Metrics:
    """Her gün için iki satırlık metrics zip'i; istenen adresler sayılır."""

    def __init__(self):
        self.urls = []

    def get(self, url, timeout=0, **k):
        self.urls.append(url)
        day = url[-14:-4]
        text = ("create_time,symbol,sum_open_interest,count_long_short_ratio,sum_taker_long_short_vol_ratio\n"
                f"{day} 00:00:00,BTCUSDT,10,2.0,\n{day} 00:05:00,BTCUSDT,11,4.0,0.5\n")
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as z:
            z.writestr("m.csv", text)
        return type("R", (), {"status_code": 200, "content": raw.getvalue(), "raise_for_status": lambda s: None})()


def test_one_zip_feeds_three_series(tmp_path):
    s = Metrics()
    k = kaynak.Kaynaklar(str(tmp_path), s, GROUP)
    assert k.sync_next(NOW) == "acik_poz"
    assert len(s.urls) == len(set(s.urls)) == 5
    assert k.data["acik_poz"]["2021-12-01"] == 11
    assert k.data["uzun_kisa"]["2021-12-01"] == 3 and k.data["alici_satici"]["2021-12-01"] == 0.5
    assert k.sync_next(NOW + 60) == "" and len(s.urls) == 5


def test_old_cache_is_completed_not_broken(tmp_path):
    old = kaynak.Kaynaklar(str(tmp_path), Metrics(), GROUP[:1])  # 1.4.3: yalnız açık pozisyon
    old.sync_next(NOW)
    old.data["acik_poz"]["2021-11-30"] = 7.0  # yeniden taramanın dokunmadığı gün korunmalı
    path = old._path("acik_poz")
    kaynak.write_atomic(path, "\ufeffgun,deger\n" + "".join(f"{d},{v:.8g}\n" for d, v in sorted(old.data["acik_poz"].items())))
    before = open(path, "rb").read()

    s = Metrics()
    new = kaynak.Kaynaklar(str(tmp_path), s, GROUP)
    assert new.sync_next(NOW + 60) == "acik_poz"  # aynı gün olsa da eksik sütunlar hemen istenir
    assert open(path, "rb").read() == before and len(new.data["uzun_kisa"]) == 5
    again = kaynak.Kaynaklar(str(tmp_path), s, GROUP)
    assert again.data == new.data and again.sync_next(NOW + 120) == "" and len(s.urls) == 5


def test_finished_source_is_marked(tmp_path):
    k = kaynak.Kaynaklar(str(tmp_path), Metrics(), GROUP)
    k.sync_next(NOW)
    assert not any(r["bitti"] for r in k.summary(NOW))
    k.state["acik_poz"]["son"] = later = NOW + 20 * kaynak.DAY_S  # soruldu, yeni gün yok
    assert all(r["bitti"] and r["baslik"].endswith("(bitti)") for r in k.summary(later))
    k.state["acik_poz"]["hata"] = "ulaşılamadı"
    assert not any(r["bitti"] for r in k.summary(later))  # ulaşılamayan kaynak bitmiş sayılmaz


def test_monthly_lag_is_not_finished(tmp_path):
    one = [k for k in kaynak.KAYNAKLAR if k.ad == "eth_fon"]
    k = kaynak.Kaynaklar(str(tmp_path), None, one)
    now = time.time()
    k.data["eth_fon"] = {kaynak.day_str(now - 30 * kaynak.DAY_S): 0.01}
    k.state["eth_fon"] = {"son": int(now), "hata": "", "sonraki": 0}
    assert not k.summary(now)[0]["bitti"]
