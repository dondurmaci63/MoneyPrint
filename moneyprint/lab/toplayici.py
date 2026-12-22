"""Veri setini sürekli büyüten arka plan işçisi. Ayrı bir iş parçacığında çalışır; ayarlar yarışırken indirme beklenmez.

Sırayla: güncel haberler, günlük haber ölçüleri (ton, konu yoğunlukları), geçmiş haber başlıkları, dış piyasalar.
Her adımda en çok birkaç istek yapılır, kaynak sınır koyarsa o kaynak bekler, ötekiler sürer. İnen her şey diske eklenir;
hiçbir gün iki kez indirilmez. Öğrenme döngüsü yalnızca buradaki hazır özetleri okur.
"""

from __future__ import annotations

import logging
import threading
import time

from .haber import SERIES_TITLES, NewsData
from .kaynak import TITLES, Kaynaklar

log = logging.getLogger("moneyprint.lab")

NEWS_EVERY = 1800
STUDY_EVERY = 600
NAMES = {**TITLES, **SERIES_TITLES}


class Toplayici:
    def __init__(self, folder: str, news: NewsData | None = None, sources: Kaynaklar | None = None):
        self.news = news or NewsData(folder)
        self.sources = sources or Kaynaklar(folder)
        self.symbols: list[str] = []
        self.btc: list[tuple[int, float]] = []  # dolar bazında günlük BTC, inceleme için
        self.items: list[dict] = []
        self.study: list[dict] = []
        self.words: dict = {}
        self.version = 0  # yeni veri geldikçe artar
        self._last_news = self._last_study = self._shown = 0.0
        self._studied = (-1, 0)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.summary: dict = {}
        self.source_rows: list[dict] = []
        self._refresh()

    # --- iş parçacığı ---------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="veri")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                busy = self.tick()
            except Exception as exc:  # noqa: BLE001 - veri toplama öğrenmeyi durdurmasın
                log.warning("Veri toplama hatası: %s", exc)
                busy = False
            self._stop.wait(2 if busy else 10)

    def tick(self, now: float | None = None) -> bool:
        """Bir tur toplama. True: yeni veri geldi, büyük olasılıkla devamı da var."""
        now, fresh = now or time.time(), False
        if now - self._last_news >= NEWS_EVERY:
            self._last_news = now
            try:
                self.items = self.news.collect(self.symbols)
            except Exception as exc:  # noqa: BLE001
                log.warning("Haberler toplanamadı: %s", exc)
        fresh |= self.news.sync_funding() > 0
        before = dict(self.news.state.get("alinan", {}))
        self.news.sync_history()
        fresh |= before != self.news.state.get("alinan", {})
        fresh |= self.news.sync_headlines()
        fresh |= bool(self.sources.sync_next())
        if fresh:
            self.version += 1
        if fresh or now - self._shown >= 60:  # özet bütün haber arşivini okur
            self._shown = now
            self._refresh()
        return fresh

    def _refresh(self) -> None:
        self.summary = self.news.summary()
        self.source_rows = self.sources.summary()
        now = time.time()
        if self.btc and self._studied != (self.version, len(self.btc)) and now - self._last_study >= STUDY_EVERY:
            self._last_study, self._studied = now, (self.version, len(self.btc))
            self.study, self.words = self.news.study(self.btc), self.news.words(self.btc)

    def snapshot(self) -> dict:
        """Botların kullanacağı her şey: piyasa filtreleri ve günlük bilgi serileri."""
        for _ in range(5):
            try:
                series = {k: dict(v) for k, v in self.sources.data.items() if len(v) >= 200}
                return {"filtre": self.news.moods(), "seri": {**series, **self.news.series()}}
            except RuntimeError:  # iş parçacığı o anda sözlüğü büyütüyordu
                time.sleep(0.05)
        return {"filtre": {}, "seri": {}}
