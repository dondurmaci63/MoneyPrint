"""Tek tıkla güncelleme: GitHub Releases'teki en son MoneyPrint.exe'yi indirip kendini yeniler."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile

import requests

from .. import __version__

REPO = "dondurmaci63/MoneyPrint"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_NAME = "MoneyPrint.exe"
HASH_NAME = "MoneyPrint.exe.sha256"
ALLOWED_PREFIX = f"https://github.com/{REPO}/releases/download/"


def parse_version(v: str) -> tuple[int, ...]:
    v = v.strip().lstrip("vV")
    parts = []
    for x in v.split("."):
        num = "".join(ch for ch in x if ch.isdigit())
        parts.append(int(num) if num else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def check(session=None) -> dict:
    """{'current','latest','available','url','notes'} döner."""
    sess = session or requests
    resp = sess.get(LATEST_URL, headers={"Accept": "application/vnd.github+json"}, timeout=15)
    if resp.status_code == 404:
        return {"current": __version__, "latest": __version__, "available": False, "url": "", "notes": ""}
    resp.raise_for_status()
    data = resp.json()
    latest = data.get("tag_name", "0.0.0")
    assets = {a.get("name"): a.get("browser_download_url", "") for a in data.get("assets", [])}
    url, sha_url = assets.get(ASSET_NAME, ""), assets.get(HASH_NAME, "")
    return {
        "current": __version__,
        "latest": latest.lstrip("vV"),
        "available": parse_version(latest) > parse_version(__version__) and bool(url) and bool(sha_url),
        "url": url,
        "sha_url": sha_url,
        "notes": (data.get("body") or "")[:2000],
    }


def verify_url(url: str) -> None:
    if not url.startswith(ALLOWED_PREFIX):
        raise RuntimeError("Güncelleme adresi resmi MoneyPrint deposuna ait değil, iptal edildi.")


def expected_hash(sha_url: str, session=None) -> str:
    verify_url(sha_url)
    sess = session or requests
    r = sess.get(sha_url, timeout=15)
    r.raise_for_status()
    text = r.text.strip().split()[0].lower() if r.text.strip() else ""
    if len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text):
        raise RuntimeError("Doğrulama dosyası geçersiz, güncelleme iptal edildi.")
    return text


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_and_restart(url: str, sha_url: str, progress=None, session=None) -> str:
    """Yeni exe'yi indirir, SHA-256 ile doğrular, küçük bir betikle eskisinin yerine koyar ve yeniden açar."""
    if not is_frozen():
        raise RuntimeError("Uygulama kaynak koddan çalışıyor; güncelleme için 'git pull' yeterli.")
    verify_url(url)
    want = expected_hash(sha_url, session)
    exe = sys.executable
    sess = session or requests
    new_path = exe + ".new"
    with sess.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        done = 0
        with open(new_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 16):
                f.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done, total)
    if os.path.getsize(new_path) < 1_000_000 or file_sha256(new_path) != want:
        os.remove(new_path)
        raise RuntimeError("İndirilen dosya doğrulanamadı (SHA-256 uyuşmuyor), güncelleme iptal edildi.")

    bat = os.path.join(tempfile.gettempdir(), "moneyprint_update.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write(
            "@echo off\r\n"
            f"set PID={os.getpid()}\r\n"
            ":wait\r\n"
            'tasklist /FI "PID eq %PID%" | find "%PID%" >nul && (timeout /t 1 >nul & goto wait)\r\n'
            f'move /Y "{new_path}" "{exe}" >nul\r\n'
            f'start "" "{exe}"\r\n'
            'del "%~f0"\r\n'
        )
    subprocess.Popen(["cmd", "/c", bat], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return bat
