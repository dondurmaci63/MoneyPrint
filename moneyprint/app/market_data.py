"""Ek piyasa verileri.

Kripto Korku & Açgözlülük Endeksi: https://alternative.me/crypto/fear-and-greed-index/
(Kaynak: Alternative.me. Kullanım şartı gereği arayüzde kaynak belirtilir.)
"""

from __future__ import annotations

import requests

FNG_URL = "https://api.alternative.me/fng/"

CLASS_TR = {
    "Extreme Fear": "Aşırı korku",
    "Fear": "Korku",
    "Neutral": "Nötr",
    "Greed": "Açgözlülük",
    "Extreme Greed": "Aşırı açgözlülük",
}


def fetch_fear_greed(session=None, limit: int = 30) -> dict:
    """{'value': int, 'label': str, 'ts': int, 'history': [(ts, value), ...]} döner."""
    sess = session or requests
    resp = sess.get(FNG_URL, params={"limit": limit}, timeout=15)
    resp.raise_for_status()
    data = resp.json().get("data") or []
    if not data:
        raise ValueError("Korku & Açgözlülük verisi boş geldi")
    latest = data[0]
    return {
        "value": int(latest["value"]),
        "label": CLASS_TR.get(latest.get("value_classification", ""), latest.get("value_classification", "")),
        "ts": int(latest["timestamp"]),
        "history": [(int(d["timestamp"]), int(d["value"])) for d in reversed(data)],
    }


def risk_multiplier(fng_value: int | None) -> float:
    """Aşırı açgözlülükte (balon riski) işlem başı riski yarıya indir, açgözlülükte biraz azalt."""
    if fng_value is None:
        return 1.0
    if fng_value >= 80:
        return 0.5
    if fng_value >= 70:
        return 0.75
    return 1.0
