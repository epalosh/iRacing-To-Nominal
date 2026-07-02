"""Optional system-tray icon for the windowless dashboard.

The app runs as a background web server (started at logon, no window). The tray
icon is the user's handle on it: left-click or "Open dashboard" launches the
browser at the local URL, "Quit" stops the server. Built on ``pystray`` + Pillow
so it carries no Qt dependency; if either is missing the app simply runs headless
and the dashboard is reached by its bookmarked URL.
"""

from __future__ import annotations

import logging
import threading
import webbrowser
from typing import Callable

log = logging.getLogger(__name__)


def _build_image():
    """The app mark: ascending data bars (matches the dashboard brand mark,
    favicon, and desktop icon). Neutral gray so it reads on light or dark
    taskbars; live state lives in the dashboard, not this icon."""
    from PIL import Image, ImageDraw

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    gray = (102, 106, 114, 255)

    # SVG viewBox 24: four ascending bars, each 4 wide, baseline y=23.
    bars = [(0, 15), (6, 11), (12, 6), (18, 0)]
    pad = 11
    scale = (size - 2 * pad) / 23.0
    ox = (size - 22 * scale) / 2
    oy = pad
    for bx, y_top in bars:
        x0 = ox + bx * scale
        d.rectangle([x0, oy + y_top * scale, x0 + 4 * scale, oy + 23 * scale], fill=gray)
    return img


def run_tray(url: str, on_quit: Callable[[], None], app_name: str) -> "object | None":
    """Start the tray icon on a daemon thread. Returns the icon (or None if the
    optional deps aren't installed). Never raises — the app must run without it."""
    try:
        import pystray
    except Exception:
        log.info("pystray/Pillow not installed — running headless (open %s).", url)
        return None

    try:
        image = _build_image()
    except Exception:
        log.info("Pillow not available for the tray image — running headless.")
        return None

    def _open(icon=None, item=None) -> None:
        webbrowser.open(url)

    def _quit(icon, item) -> None:
        icon.visible = False
        icon.stop()
        on_quit()

    menu = pystray.Menu(
        pystray.MenuItem("Open dashboard", _open, default=True),
        pystray.MenuItem("Quit", _quit),
    )
    icon = pystray.Icon("iracing_nominal", image, app_name, menu)
    threading.Thread(target=icon.run, name="tray", daemon=True).start()
    return icon
