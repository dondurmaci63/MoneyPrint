"""Haber toplama ve duygu analizi.

Kaynaklar:
- İnternet: RSS beslemeleri
- YouTube: kanalların herkese açık video beslemesi (API anahtarı gerekmez)
- Telegram: herkese açık kanalların web önizlemesi (t.me/s/<kanal>)
Duygu analizi Türkçe + İngilizce kelime listesiyle yapılır: -1 (çok olumsuz) ... +1 (çok olumlu).
"""

from __future__ import annotations

import calendar
import hashlib
import html
import logging
import math
import re
import time
from datetime import datetime
from typing import Iterable

import requests

log = logging.getLogger("moneyprint")

UA = {"User-Agent": "Mozilla/5.0 (MoneyPrint)"}

POSITIVE = {
    # EN
    "surge": 2, "surges": 2, "soar": 2, "soars": 2, "rally": 2, "rallies": 2, "bullish": 2, "record high": 2,
    "all-time high": 2, "gain": 1, "gains": 1, "rise": 1, "rises": 1, "jump": 1, "jumps": 1, "up": 0.5,
    "approval": 1.5, "approved": 1.5, "adoption": 1, "partnership": 1, "upgrade": 1, "beat": 1,
    "inflows": 1.5, "etf inflow": 2, "buy": 0.5, "growth": 1, "profit": 1, "recovery": 1, "rebound": 1.5,
    # TR
    "yükseliş": 1.5, "yükseldi": 1.5, "yükseliyor": 1.5, "rekor": 2, "zirve": 1.5, "artış": 1, "arttı": 1,
    "kazanç": 1, "kâr": 1, "kar açıkladı": 1.5, "olumlu": 1, "onay": 1.5, "onaylandı": 1.5, "büyüme": 1,
    "toparlanma": 1, "sıçrama": 2, "sıçradı": 2, "prim": 1, "temettü": 1, "anlaşma": 1, "ihale kazandı": 2,
    "boğa": 2, "alım": 0.5, "faiz indirimi": 1.5, "güçlü": 1,
}
NEGATIVE = {
    # EN
    "crash": 2.5, "crashes": 2.5, "plunge": 2, "plunges": 2, "dump": 2, "bearish": 2, "drop": 1, "drops": 1,
    "fall": 1, "falls": 1, "decline": 1, "loss": 1, "losses": 1, "hack": 2.5, "hacked": 2.5, "exploit": 2,
    "ban": 2, "banned": 2, "lawsuit": 1.5, "sues": 1.5, "sec charges": 2, "fraud": 2.5, "bankrupt": 3,
    "bankruptcy": 3, "outflows": 1.5, "liquidation": 1.5, "liquidations": 1.5, "sell-off": 2, "selloff": 2,
    "recession": 2, "inflation": 0.5, "rate hike": 1.5, "warning": 1, "down": 0.5, "slump": 2,
    # TR
    "düşüş": 1.5, "düştü": 1.5, "düşüyor": 1.5, "çöküş": 2.5, "çöktü": 2.5, "sert düşüş": 2.5, "kayıp": 1,
    "zarar": 1.5, "olumsuz": 1, "yasak": 2, "yasaklandı": 2, "dava": 1.5, "soruşturma": 1.5, "hack": 2.5,
    "dolandırıcılık": 2.5, "iflas": 3, "konkordato": 3, "satış baskısı": 2, "ayı": 1.5, "faiz artırımı": 1.5,
    "enflasyon": 0.5, "kriz": 2, "gerileme": 1.5, "geriledi": 1.5, "uyarı": 1, "tedbir": 1.5, "zayıf": 1,
}

# Varlık anahtar kelimeleri. Kripto sembolü baz varlığa göre eşleşir (BTC_TRY -> BTC).
ASSET_KEYWORDS = {
    "BTC": ["bitcoin", "btc"], "ETH": ["ethereum", "eth", "ether"], "SOL": ["solana"],
    "XRP": ["xrp", "ripple"], "BNB": ["bnb", "binance coin"], "AVAX": ["avalanche", "avax"],
    "DOGE": ["dogecoin", "doge"], "ADA": ["cardano"],
    "THYAO": ["thyao", "thy", "türk hava yolları", "turkish airlines"], "ASELS": ["asels", "aselsan"],
    "BIMAS": ["bimas", "bim"], "KCHOL": ["kchol", "koç holding"], "TUPRS": ["tuprs", "tüpraş"],
    "SISE": ["sise", "şişecam"], "EREGL": ["eregl", "ereğli", "erdemir"], "AKBNK": ["akbnk", "akbank"],
    "GARAN": ["garan", "garanti bbva"], "SAHOL": ["sahol", "sabancı"], "FROTO": ["froto", "ford otosan"],
}
MARKET_KEYWORDS = {
    "crypto": ["crypto", "kripto", "bitcoin", "altcoin", "blockchain", "stablecoin"],
    "stock": ["borsa", "bist", "borsa istanbul", "hisse", "endeks", "xu100"],
}


def base_asset(symbol: str) -> str:
    return symbol.split("_")[0].upper()


def _contains(text: str, word: str) -> bool:
    return re.search(r"(?<![\wçğıöşü])" + re.escape(word) + r"(?![\wçğıöşü])", text) is not None


def score_text(text: str) -> float:
    t = text.lower()
    pos = sum(w for k, w in POSITIVE.items() if _contains(t, k))
    neg = sum(w for k, w in NEGATIVE.items() if _contains(t, k))
    if pos + neg == 0:
        return 0.0
    return max(-1.0, min(1.0, (pos - neg) / (pos + neg + 1)))


def detect_assets(text: str, extra_symbols: Iterable[str] = ()) -> list[str]:
    t = text.lower()
    found = [a for a, words in ASSET_KEYWORDS.items() if any(_contains(t, w) for w in words)]
    for sym in extra_symbols:
        b = base_asset(sym)
        if b not in found and b not in ASSET_KEYWORDS and _contains(t, b.lower()):
            found.append(b)
    for market, words in MARKET_KEYWORDS.items():
        if any(_contains(t, w) for w in words):
            found.append("#" + market)
    return found


def _item(source: str, kind: str, title: str, url: str, published: int, symbols: Iterable[str]) -> dict:
    title = html.unescape(re.sub(r"\s+", " ", title)).strip()
    return {
        "id": hashlib.sha1(f"{kind}|{url or title}".encode()).hexdigest(),
        "source": source, "kind": kind, "title": title[:500], "url": url, "published": published,
        "score": score_text(title), "assets": detect_assets(title, symbols),
    }


# --- toplayıcılar ------------------------------------------------------------
def fetch_rss(url: str, kind: str = "web", symbols: Iterable[str] = (), session=None) -> list[dict]:
    import feedparser

    sess = session or requests
    resp = sess.get(url, headers=UA, timeout=15)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    source = feed.feed.get("title", url) if hasattr(feed, "feed") else url
    out = []
    for e in feed.entries[:50]:
        ts = e.get("published_parsed") or e.get("updated_parsed")
        published = int(calendar.timegm(ts)) if ts else int(time.time())
        text = e.get("title", "")
        summary = re.sub(r"<[^>]+>", " ", e.get("summary", ""))[:300]
        item = _item(source, kind, text, e.get("link", ""), published, symbols)
        if summary:
            item["score"] = score_text(text + " " + summary)
            item["assets"] = detect_assets(text + " " + summary, symbols)
        out.append(item)
    return out


def fetch_youtube(channel_id: str, symbols: Iterable[str] = (), session=None) -> list[dict]:
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    return fetch_rss(url, kind="youtube", symbols=symbols, session=session)


_TG_MSG = re.compile(
    r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>.*?<time[^>]*datetime="([^"]+)"', re.S)


def fetch_telegram(channel: str, symbols: Iterable[str] = (), session=None) -> list[dict]:
    channel = channel.strip().lstrip("@").replace("https://t.me/", "").replace("s/", "")
    sess = session or requests
    resp = sess.get(f"https://t.me/s/{channel}", headers=UA, timeout=15)
    resp.raise_for_status()
    out = []
    for body, dt in _TG_MSG.findall(resp.text):
        text = re.sub(r"<[^>]+>", " ", body)
        try:
            published = int(datetime.fromisoformat(dt).timestamp())
        except ValueError:
            published = int(time.time())
        out.append(_item(f"Telegram @{channel}", "telegram", text, f"https://t.me/{channel}", published, symbols))
    return out[-30:]


def collect_all(news_cfg: dict, symbols: Iterable[str], session=None) -> tuple[list[dict], list[str]]:
    """Tüm kaynakları toplar. (haberler, hatalar) döner; bir kaynak çökse de diğerleri devam eder."""
    symbols = list(symbols)
    items, errors = [], []
    jobs = [("web", u) for u in news_cfg.get("rss", [])]
    jobs += [("youtube", c) for c in news_cfg.get("youtube_channels", [])]
    jobs += [("telegram", c) for c in news_cfg.get("telegram_channels", [])]
    for kind, target in jobs:
        try:
            if kind == "web":
                items += fetch_rss(target, "web", symbols, session)
            elif kind == "youtube":
                items += fetch_youtube(target, symbols, session)
            else:
                items += fetch_telegram(target, symbols, session)
        except Exception as exc:  # noqa: BLE001 - bir kaynak hatası diğerlerini durdurmasın
            errors.append(f"{kind} {target}: {exc}")
            log.warning("Haber kaynağı okunamadı %s: %s", target, exc)
    return items, errors


def asset_sentiment(news: Iterable[dict], symbol: str, market: str, now: float | None = None,
                    half_life_h: float = 6.0) -> float:
    """Son haberlerden varlık skoru. Yeni haber daha ağır basar; genel piyasa haberi yarım ağırlıklı."""
    now = now or time.time()
    b = base_asset(symbol)
    total = weight = 0.0
    for n in news:
        assets = n["assets"].split(",") if isinstance(n["assets"], str) else n["assets"]
        if b in assets:
            w = 1.0
        elif "#" + market in assets:
            w = 0.5
        else:
            continue
        age_h = max(0.0, (now - n["published"]) / 3600)
        w *= math.pow(0.5, age_h / half_life_h)
        total += w * n["score"]
        weight += w
    return total / weight if weight > 0 else 0.0
