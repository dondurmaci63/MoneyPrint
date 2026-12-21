"""MoneyPrint masaüstü uygulamasını başlatır."""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time


def resource_path(*parts: str) -> str:
    """PyInstaller paketinde ve kaynak kodda dosya yolunu bulur."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(base, "moneyprint", "app", *parts)
    return os.path.join(base, *parts)


def _selftest(window, api, path: str) -> None:
    """CI: gerçek pencerede tuşlara basar, arayüzün tepki verdiğini dosyaya yazar ve çıkar."""
    result = {"ok": False}
    try:
        deadline = time.time() + 40
        while time.time() < deadline and not window.evaluate_js("typeof state !== 'undefined' && state !== null"):
            time.sleep(0.5)
        titles = window.evaluate_js("""["settings", "history", "learning", "dashboard"].map((v) => {
            document.querySelector(`.nav-item[data-view=${v}]`).click();
            return document.querySelector("#viewTitle").textContent;
        })""")
        result = {"titles": titles, "version": window.evaluate_js("document.querySelector('#version').textContent")}
        result["ok"] = titles == ["Ayarlar", "Geçmiş test", "Öğrenme", "Panel"] and result["version"] != "v…"
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f)
    api._quitting = True
    window.destroy()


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

    def on_closing():
        # Öğrenme modu açıkken pencere kapanmaz, simge durumuna iner; tam çıkış için menüde "Çıkış" var.
        # minimize ayrı iş parçacığında: burada çağrılırsa arayüz iş parçacığı kilitlenir.
        if api._service.app.get("learning_mode") and not api._quitting:
            threading.Thread(target=window.minimize, daemon=True).start()
            return False
        return True

    def on_loaded():
        selftest = os.environ.get("MONEYPRINT_SELFTEST")
        target, args = (_selftest, (window, api, selftest)) if selftest else (api._service.resume, ())
        threading.Thread(target=target, args=args, name="moneyprint-loaded", daemon=True).start()

    window.events.closing += on_closing
    window.events.closed += lambda: api._service.shutdown()
    window.events.loaded += on_loaded
    webview.start(debug=os.environ.get("MONEYPRINT_DEBUG") == "1")


if __name__ == "__main__":
    main()
