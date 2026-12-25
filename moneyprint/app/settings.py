"""Uygulama ayarları (settings.json) ve gizli anahtarlar (secrets.json).

Eski sürümlerin ayar dosyasındaki alanlar (canlı mod, Binance anahtarı, strateji...) kullanılmaz ama
dosyadan silinmez: yalnızca bilinen alanlar denetlenir, gerisi olduğu gibi durur.
"""

from __future__ import annotations

import copy
from typing import Any

BUTCE = 10_000  # sahte para (TL)

DEFAULTS: dict[str, Any] = {
    "saat_bas": 9,  # alış saatleri (TR saati)
    "saat_son": 24,
    "bot_acik": True,  # uygulama açılınca bot çalışsın mı (Başlat/Durdur ile değişir)
    "notify": {"telegram": False},
    "autostart": False,  # Windows açılışında uygulamayı aç
}

SECRET_DEFAULTS = {"telegram_token": "", "telegram_chat_id": ""}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _saat(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def validate(s: dict) -> dict:
    """Bilinen alanları güvenli değerlere çeker; bozuk saat aralığı varsayılana döner."""
    s = deep_merge(DEFAULTS, s if isinstance(s, dict) else {})
    bas, son = _saat(s["saat_bas"], DEFAULTS["saat_bas"]), _saat(s["saat_son"], DEFAULTS["saat_son"])
    if not 0 <= bas < son <= 24:
        bas, son = DEFAULTS["saat_bas"], DEFAULTS["saat_son"]
    s["saat_bas"], s["saat_son"] = bas, son
    s["bot_acik"] = bool(s["bot_acik"])
    s["autostart"] = bool(s["autostart"])
    if not isinstance(s["notify"], dict):
        s["notify"] = dict(DEFAULTS["notify"])
    return s


def ayar(app: dict) -> dict:
    """Motorun beklediği ayar sözlüğü."""
    return {"saat_bas": app["saat_bas"], "saat_son": app["saat_son"], "butce": BUTCE}
