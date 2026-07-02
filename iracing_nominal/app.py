"""Application entrypoint: serve the local dashboard and run the engine.

Replaces the old Qt desktop app. This boots a windowless local web server
(uvicorn + FastAPI) that runs the telemetry engine in a background thread and
serves the React dashboard at http://127.0.0.1:8000. A tray icon (optional)
opens the dashboard and quits the server; otherwise it runs fully headless and
you reach it by its bookmarked URL.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.toml"
ROSTER_PATH = PROJECT_ROOT / "roster.json"
STATE_PATH = PROJECT_ROOT / "connection_state.json"
LOG_PATH = PROJECT_ROOT / "iracing_nominal.log"
DIST_DIR = Path(__file__).resolve().parent / "web" / "static" / "dist"
APP_NAME = "iRacing → Nominal"

HOST = "127.0.0.1"
PORT = int(os.environ.get("IRN_PORT", "8000"))

log = logging.getLogger(__name__)


def _port_in_use(host: str, port: int) -> bool:
    """True if something already listens on host:port (i.e. a live instance).

    This is the single-instance guard: a redundant launch would open its own
    Nominal run and a competing video stream, so the second copy exits instead.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return False
        except OSError:
            return True


def main() -> int:
    # Under pythonw.exe (the windowless desktop/tray launcher) sys.stdout and
    # sys.stderr are None. uvicorn's logging config calls sys.stdout.isatty(),
    # which would raise AttributeError and kill the app before it ever binds the
    # port — a silent failure (no window, no log). Give them a real sink first.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

    multiprocessing.freeze_support()
    multiprocessing.set_executable(sys.executable)

    logging.basicConfig(
        level=logging.INFO,
        filename=str(LOG_PATH),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    url = f"http://{HOST}:{PORT}"

    # Single-instance guard before any heavy work. The app lives in the
    # background (tray + web server), so re-launching from the shortcut should
    # never boot a second copy — but it should always land the user on the UI.
    # If a live instance is already serving, just open its dashboard and exit.
    if _port_in_use(HOST, PORT):
        log.info("Another instance is already serving %s:%s — opening browser.", HOST, PORT)
        webbrowser.open(url)
        return 0

    # Imports are deferred until after the single-instance check so a redundant
    # launch is cheap, and so a missing web dependency surfaces a clear error.
    import uvicorn

    from .config import load_config
    from .roster import Roster
    from .web.server import create_app
    from .web.tray import run_tray

    try:
        cfg = load_config(CONFIG_PATH)
    except Exception as exc:  # missing/invalid config
        log.error("Configuration error: %s", exc)
        sys.stderr.write(f"{APP_NAME}: {exc}\n")
        return 1

    roster = Roster(ROSTER_PATH)
    app = create_app(
        cfg,
        roster,
        state_path=STATE_PATH,
        config_path=CONFIG_PATH,
        dist_dir=DIST_DIR,
        app_name=APP_NAME,
    )

    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_level="warning"))

    run_tray(url, on_quit=lambda: setattr(server, "should_exit", True), app_name=APP_NAME)

    # Open the dashboard once the server is actually accepting connections.
    if DIST_DIR.is_dir():
        threading.Thread(
            target=_open_when_ready, args=(url,), name="open-browser", daemon=True
        ).start()
    else:
        log.warning("Front-end build missing at %s — run the Vite build.", DIST_DIR)

    log.info("Serving dashboard at %s", url)
    server.run()  # blocks the main thread until should_exit
    return 0


def _open_when_ready(url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((HOST, PORT)) == 0:
                webbrowser.open(url)
                return
        time.sleep(0.2)


if __name__ == "__main__":
    raise SystemExit(main())
