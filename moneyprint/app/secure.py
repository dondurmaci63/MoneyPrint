"""API anahtarlarını şifreleme.

Windows'ta DPAPI (CryptProtectData) kullanılır: şifreli değer sadece aynı Windows kullanıcısı tarafından
aynı bilgisayarda çözülebilir. secrets.json OneDrive ile başka yere kopyalansa bile anahtarlar okunamaz.
Diğer sistemlerde (test/Linux) değer olduğu gibi saklanır.
"""

from __future__ import annotations

import base64
import sys

PREFIX = "dpapi:"


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = BLOB()
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(blob_in), "MoneyPrint" if encrypt else None, None, None, None, 0x01,
            ctypes.byref(blob_out))
    if not ok:
        raise OSError("Windows şifreleme işlemi başarısız")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def available() -> bool:
    return sys.platform == "win32"


def protect(value: str) -> str:
    if not value or not available() or value.startswith(PREFIX):
        return value
    return PREFIX + base64.b64encode(_dpapi(value.encode("utf-8"), True)).decode("ascii")


def unprotect(value: str) -> str:
    if not value or not value.startswith(PREFIX):
        return value
    if not available():
        return ""
    try:
        return _dpapi(base64.b64decode(value[len(PREFIX):]), False).decode("utf-8")
    except (OSError, ValueError):
        return ""  # başka bilgisayar/kullanıcıdan gelen anahtar çözülemez


def protect_all(secrets: dict) -> dict:
    return {k: protect(v) if isinstance(v, str) else v for k, v in secrets.items()}


def unprotect_all(secrets: dict) -> dict:
    return {k: unprotect(v) if isinstance(v, str) else v for k, v in secrets.items()}
