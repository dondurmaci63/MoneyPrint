"""Coin kimlikleri: kimlik.json'dan okunur (ad, proje, kurucu, kurum, resmi kanallar, anahtar kelimeler).

kelimeler: küçük harfle başlayan büyük/küçük harf ayırmadan, büyük harfle başlayan aynen aranır.
Sembol (BTC, LINK...) her zaman yalnız büyük harfle aranır.
kurum: birden çoksa ";" ile ayrılır.
kurucular: haberde aranan kişiler. Birden çok projede kurucu olan kişi yalnız şimdi çalıştığı projeye yazılır
(Charles Hoskinson ADA, Gavin Wood DOT, Jed McCaleb XLM), yoksa haberi yanlış coine de yazılırdı.
midas: false ise coin Midas Kripto'da yok; haberde tanınır ama alınmaz (25 Aralık 2026 listesi).
dogrulandi boşsa bilgi yalnız arama sonucunda görülmüştür.
"""

from __future__ import annotations

import json
import os

DOSYA = os.path.join(os.path.dirname(__file__), "kimlik.json")


def coinler() -> dict[str, dict]:
    with open(DOSYA, encoding="utf-8") as f:
        return json.load(f)


def kurumlar(kayit: dict) -> list[str]:
    return [k.strip() for k in kayit.get("kurum", "").split(";") if k.strip()]
