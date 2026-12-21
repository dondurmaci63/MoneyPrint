"""MoneyPrint masaüstü uygulamasını başlatır."""

from __future__ import annotations

import logging
import os
import sys
import threading


def resource_path(*parts: str) -> str:
    """PyInstaller paketinde ve kaynak kodda dosya yolunu bulur."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(base, "moneyprint", "app", *parts)
    return os.path.join(base, *parts)


def main() -> None:
    import webview

    from moneyprint import __version__
    from moneyprint.app.api import Api

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    api = Api()
    window = webview.create_window(
        f"MoneyPrint {__version__}",
        url=resource_path("web", "index.html"),
        js_api=api,
        width=1360,
        height=860,
        min_size=(1000, 680),
        background_color="#070c18",
    )
    api._window = window

    def on_closed():
        api._service.stop()

    window.events.closed += on_closed

    def on_loaded():
        # "Açılınca botu başlat" ayarı: arayüz hazır olunca arka planda başlat
        if api._service.app.get("autorun") and not api._service.running:
            threading.Thread(target=api._service.start, name="moneyprint-autorun", daemon=True).start()

    window.events.loaded += on_loaded
    webview.start(debug=os.environ.get("MONEYPRINT_DEBUG") == "1")


if __name__ == "__main__":
    main()
