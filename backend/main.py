import ctypes
import os
import sys
import threading
import time
import urllib.request
from typing import Any
from PIL import Image, ImageDraw
import pystray
import uvicorn
import webview
from loguru import logger
from backend.api.server import app, winston
from backend.core.config import APP_DIR, BUNDLE_DIR, settings
from backend.ui.overlay import ScreenOverlay


def setup_logging() -> None:
    os.chdir(APP_DIR)
    logger.remove()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    logger.add(
        settings.data_dir / "winston.log",
        rotation="5 MB",
        retention="7 days",
        level="DEBUG",
    )
    if sys.stderr is not None:
        logger.add(sys.stderr, level="ERROR")


def _load_official_icon() -> Image.Image:
    """Carga el icono oficial assets/winston.ico o genera uno de respaldo."""
    ico_path = BUNDLE_DIR / "assets" / "winston.ico"
    if ico_path.exists():
        try:
            return Image.open(ico_path).convert("RGBA")
        except Exception as e:
            logger.debug(f"No se pudo abrir {ico_path}: {e}")

    img = Image.new("RGBA", (64, 64), (7, 11, 20, 255))
    draw = ImageDraw.Draw(img)
    draw.ellipse((6, 6, 58, 58), outline=(56, 189, 248, 255), width=4)
    draw.ellipse((18, 18, 46, 46), fill=(56, 189, 248, 255))
    return img


def _apply_window_icon(window_title: str) -> None:
    """Aplica el icono oficial .ico a la ventana y barra de tareas de Windows."""
    ico_path = BUNDLE_DIR / "assets" / "winston.ico"
    if not ico_path.exists():
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = 0
        for _ in range(30):
            hwnd = user32.FindWindowW(None, window_title)
            if hwnd:
                break
            time.sleep(0.1)
        if not hwnd:
            return

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        WM_SETICON = 0x0080
        hicon_small = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        hicon_big = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_small)
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_big)
    except Exception as e:
        logger.debug(f"No se pudo fijar el icono Win32: {e}")


def _start_backend(host: str, port: int) -> None:
    uvicorn.run(app, host=host, port=port, log_config=None)


def _wait_for_server(url: str, timeout: float = 12.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0):
                return
        except Exception:
            time.sleep(0.15)


def run_desktop_app() -> None:
    setup_logging()
    host, port = "127.0.0.1", 8000
    url = f"http://{host}:{port}"

    server_thread = threading.Thread(target=_start_backend, args=(host, port), daemon=True)
    server_thread.start()
    _wait_for_server(url)

    overlay = ScreenOverlay(events=winston.events)
    threading.Thread(target=overlay.run, daemon=True).start()

    hud_window = webview.create_window(
        title="W.I.N.S.T.O.N.",
        url=url,
        width=1280,
        height=820,
        min_size=(960, 640),
        background_color="#070b14",
    )

    def on_hud_closing() -> bool:
        hud_window.hide()
        return False

    hud_window.events.closing += on_hud_closing

    def show_hud(icon: Any = None, item: Any = None) -> None:
        hud_window.show()
        hud_window.restore()

    def quit_app(icon: Any = None, item: Any = None) -> None:
        if icon:
            icon.stop()
        try:
            hud_window.destroy()
        except Exception:
            pass
        os._exit(0)

    def start_tray() -> None:
        menu = pystray.Menu(
            pystray.MenuItem("Abrir Panel W.I.N.S.T.O.N.", show_hud, default=True),
            pystray.MenuItem("Cerrar Winston completamente", quit_app),
        )
        tray = pystray.Icon("Winston", _load_official_icon(), "W.I.N.S.T.O.N. — En línea", menu)
        tray.run()

    def on_gui_ready() -> None:
        threading.Thread(target=_apply_window_icon, args=("W.I.N.S.T.O.N.",), daemon=True).start()
        threading.Thread(target=start_tray, daemon=True).start()

    webview.start(on_gui_ready)


if __name__ == "__main__":
    run_desktop_app()