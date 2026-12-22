"""MoneyPrint masaüstü uygulamasını başlatır."""

from __future__ import annotations

import json
import logging
import os
import socket
import sys
import threading
import time

PORT = 47653  # yalnızca bu bilgisayar: ikinci kez açılınca çalışan pencereyi öne getirmek için
HELLO = b"moneyprint-goster\n"
MINI = (330, 168)


def resource_path(*parts: str) -> str:
    """PyInstaller paketinde ve kaynak kodda dosya yolunu bulur."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(base, "moneyprint", "app", *parts)
    return os.path.join(base, *parts)


def show_running_app(port: int = PORT) -> bool:
    """Uygulama zaten açıksa (küçük pencerede de olabilir) onu öne getirir. True: yenisi açılmamalı."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1) as c:
            c.settimeout(2)
            c.sendall(HELLO)
            return c.recv(16) == b"tamam\n"
    except OSError:
        return False


def listen_for_second(on_show, port: int = PORT) -> socket.socket | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        s.listen(2)
    except OSError:
        s.close()
        return None

    def loop():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            try:
                with c:
                    c.settimeout(2)
                    if c.recv(64) == HELLO:
                        c.sendall(b"tamam\n")
                        on_show()
            except OSError:
                continue
    threading.Thread(target=loop, name="moneyprint-single", daemon=True).start()
    return s


def _wait(check, seconds: float = 40) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.3)
    return False


def _selftest(window, api, path: str) -> None:
    """CI: gerçek pencerede tuşlara basar; arayüz, küçük pencere ve öğrenme süreci çalışıyor mu dosyaya yazar."""
    result = {"ok": False}
    try:
        result["yuklendi"] = _wait(lambda: window.evaluate_js("window.labReady === true"))
        views = ["learn", "exam", "compare", "data", "league"]
        titles = window.evaluate_js(json.dumps(views) + """.map((v) => {
            document.querySelector(`.nav-item[data-view=${v}]`).click();
            return document.querySelector("#viewTitle").textContent;
        })""")
        result.update(titles=titles, version=window.evaluate_js("document.querySelector('#version').textContent"))
        api._service.lab.set_on(True)
        result["surec"] = _wait(lambda: (api._service.lab.screen()["ekran"] or {}).get("ts", 0) > 0
                                and api._service.lab.running())
        api.to_mini()
        result["mini"] = _wait(lambda: api._mini.evaluate_js("window.miniReady === true"), 15)
        api.to_main()
        time.sleep(1)
        result["ok"] = (titles == ["Ne öğrendik", "Sınav", "Karşılaştır", "Veri ve raporlar", "Canlı lig"]
                        and result["version"] != "v…" and result["surec"] and result["mini"])
    except Exception as exc:  # noqa: BLE001
        import traceback
        result.update(error=str(exc), iz=traceback.format_exc()[-1500:])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f)
    api.quit()


def mini_position(webview) -> dict:
    """Ekranın sağ alt köşesi, görev çubuğunun üstü."""
    try:
        s = webview.screens[0]
        return {"x": s.x + s.width - MINI[0] - 24, "y": s.y + s.height - MINI[1] - 72}
    except Exception:  # noqa: BLE001 - ekran bilgisi yoksa işletim sistemi yerleştirir
        return {}


def main() -> None:
    selftest = os.environ.get("MONEYPRINT_SELFTEST")
    if not selftest and show_running_app():
        return

    import webview

    from moneyprint import __version__
    from moneyprint.app.api import Api

    if sys.stderr is not None and hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # Türkçe günlük satırı cp1252'de hata vermesin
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
    mini = webview.create_window(
        "MoneyPrint - arka planda",
        url=resource_path("web", "mini.html"),
        js_api=api,
        width=MINI[0],
        height=MINI[1],
        min_size=(200, 100),
        resizable=False,
        frameless=True,
        easy_drag=True,
        on_top=True,
        hidden=True,
        background_color="#0e1629",
        **mini_position(webview),
    )
    api._window, api._mini = window, mini
    single = None if selftest else listen_for_second(lambda: api._show(mini=False))

    def on_closing():
        # Ana pencere kapanınca öğrenme küçük pencerede sürer; tam çıkış için "Çıkış" düğmesi var.
        if api._background() and not api._quitting:
            api._show(mini=True)
            return False
        if not api._quitting:
            api.quit()  # gizli küçük pencere açık kalırsa uygulama kapanmaz
            return False
        return True

    def on_mini_closing():
        if api._quitting:
            return True
        api._show(mini=False)  # Alt+F4: arka planda görünmez kalmasın
        return False

    def on_loaded():
        target, args = (_selftest, (window, api, selftest)) if selftest else (api._service.resume, ())
        threading.Thread(target=target, args=args, name="moneyprint-loaded", daemon=True).start()

    window.events.closing += on_closing
    mini.events.closing += on_mini_closing
    window.events.loaded += on_loaded
    try:
        webview.start(debug=os.environ.get("MONEYPRINT_DEBUG") == "1")
    finally:
        if single:
            single.close()
        api._service.shutdown()


if __name__ == "__main__":
    main()
