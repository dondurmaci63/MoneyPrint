"""Windows açılışında MoneyPrint'i başlatma (kullanıcı kayıt defteri, yönetici izni gerekmez)."""

from __future__ import annotations

import logging
import sys

log = logging.getLogger("moneyprint")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "MoneyPrint"


def supported() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def apply(enabled: bool) -> bool:
    """Açılışta başlatmayı açar/kapatır. Desteklenmeyen ortamda (kaynak kod, Linux) hiçbir şey yapmaz."""
    if not supported():
        return False
    import winreg  # noqa: PLC0415 - yalnızca Windows

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{sys.executable}"')
            else:
                try:
                    winreg.DeleteValue(key, NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        log.warning("Açılışta başlatma ayarlanamadı: %s", exc)
        return False
