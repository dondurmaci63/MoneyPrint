"""Bot durumunu (açık pozisyonlar, botun bütçesi) diske yazar.

Bot yeniden başlarsa kaldığı yerden devam eder.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict

from .models import Position


def save_state(path: str, positions: dict[str, Position], cash: float | None = None) -> None:
    tmp = path + ".tmp"
    data = {"positions": {k: asdict(v) for k, v in positions.items()}, "cash": cash}
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def load_state(path: str) -> tuple[dict[str, Position], float | None]:
    if not os.path.exists(path):
        return {}, None
    with open(path) as f:
        data = json.load(f)
    positions = {k: Position(**v) for k, v in data.get("positions", {}).items()}
    return positions, data.get("cash")
