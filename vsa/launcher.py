"""Desktop launcher for the installed app (Mac .app, Windows .exe, Linux AppImage).

Starts the dashboard on this computer only (127.0.0.1), opens it in the browser and shows a
menu-bar / tray icon with Open, Licence and Quit. On first run it creates the user's own folder:

  macOS    ~/Library/Application Support/SceneSift
  Windows  %LOCALAPPDATA%\\SceneSift
  Linux    ~/.local/share/scenesift

with config.yaml, data/ (database, thumbnails, licence) and the bundled models. Reinstalling or
upgrading the app never touches that folder.

Run from source:  .venv/bin/python -m vsa.launcher
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "SceneSift"


def bundle_root() -> Path:
    """Where the app's read-only files are: the PyInstaller bundle, or the project folder."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def user_home() -> Path:
    if os.environ.get("VSA_HOME"):
        return Path(os.environ["VSA_HOME"]).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "scenesift"


def prepare(home: Path, root: Path) -> Path:
    """Create the user folder on first run and copy in the default config and bundled models."""
    (home / "data" / "models").mkdir(parents=True, exist_ok=True)
    (home / "logs").mkdir(exist_ok=True)
    cfg = home / "config.yaml"
    if not cfg.exists():
        default = root / "config.default.yaml"
        shutil.copy2(default if default.exists() else root / "config.yaml", cfg)
    bundled = root / "models"
    if bundled.is_dir():
        for src in bundled.rglob("*"):
            dest = home / "data" / "models" / src.relative_to(bundled)
            if src.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            elif not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
    return cfg


def running_instance(home: Path) -> int | None:
    """Port of an already-running copy, if there is one."""
    try:
        port = int((home / "app.port").read_text())
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/licence", timeout=2) as r:
            json.load(r)
        return port
    except Exception:
        return None


def free_port(preferred: int = 8765) -> int:
    for port in [preferred, *range(preferred + 1, preferred + 40), 0]:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("No free port")


def _icon_image():
    from PIL import Image

    return Image.open(Path(__file__).resolve().parent / "static" / "icon-180.png").convert("RGBA").resize((64, 64))


def main():
    root, home = bundle_root(), user_home()
    cfg_path = prepare(home, root)
    logging.basicConfig(filename=home / "logs" / "app.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("launcher")

    port = running_instance(home)
    if port:  # second launch: just show the dashboard
        webbrowser.open(f"http://127.0.0.1:{port}/")
        return

    os.environ["VSA_CONFIG"] = str(cfg_path)
    os.chdir(home)  # model downloads or stray files land in the user folder, not the app bundle
    import uvicorn

    from vsa.server import app

    port = free_port()
    url = f"http://127.0.0.1:{port}/"
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None))
    thread = threading.Thread(target=server.run, name="server", daemon=True)
    thread.start()
    for _ in range(300):
        if server.started:
            break
        time.sleep(0.1)
    (home / "app.port").write_text(str(port))
    log.info("dashboard on %s, data in %s", url, home)
    webbrowser.open(url)

    def quit_app(icon=None, _item=None):
        server.should_exit = True
        if icon:
            icon.stop()

    try:
        import pystray

        menu = pystray.Menu(
            pystray.MenuItem("Open dashboard", lambda *_: webbrowser.open(url), default=True),
            pystray.MenuItem("Licence", lambda *_: webbrowser.open(url + "licence")),
            pystray.MenuItem("Show data folder", lambda *_: _reveal(home)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(f"Quit {APP_NAME}", quit_app),
        )
        pystray.Icon("scenesift", _icon_image(), APP_NAME, menu).run()  # blocks on the main thread
    except Exception:
        log.exception("no menu-bar icon; running until the process is stopped")
        while thread.is_alive():
            thread.join(1)
    server.should_exit = True
    thread.join(timeout=10)
    (home / "app.port").unlink(missing_ok=True)


def _reveal(path: Path):
    import subprocess

    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif os.name == "nt":
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", str(path)])


if __name__ == "__main__":
    main()
