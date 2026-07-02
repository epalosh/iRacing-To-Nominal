"""Small shared helpers."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Default GStreamer MSVC install roots (the installer sets the env var below at
# the machine level, but a process launched from a stale environment won't see
# it — so we fall back to these on disk).
_GST_ROOTS = (
    r"C:\Program Files\GStreamer\1.0\msvc_x86_64",
    r"C:\gstreamer\1.0\msvc_x86_64",
)
_GST_ROOT_ENV = "GSTREAMER_1_0_ROOT_MSVC_X86_64"


def gstreamer_root() -> str | None:
    """Return the GStreamer MSVC root dir (one containing ``bin/``), or None.

    Prefers the env var the installer sets; falls back to the known install
    locations on disk (so it works even from a stale environment).
    """
    if sys.platform != "win32":
        return None
    root = os.environ.get(_GST_ROOT_ENV)
    if root and os.path.isdir(os.path.join(root, "bin")):
        return root
    return next((r for r in _GST_ROOTS if os.path.isdir(os.path.join(r, "bin"))), None)


def ensure_gstreamer_env() -> None:
    """On Windows, make GStreamer discoverable before nominal_video is imported.

    Two things are needed and the installer only guarantees the first:
      1. ``GSTREAMER_1_0_ROOT_MSVC_X86_64`` so nominal_video can
         ``os.add_dll_directory`` the bin for its own .pyd deps (Python 3.8+
         ignores PATH for extension-DLL resolution); and
      2. the bin directory on the process ``PATH`` so GStreamer *plugins* loaded
         at runtime (e.g. ``d3d11``) can resolve their sibling DLLs — plugins are
         loaded via LoadLibrary, which searches PATH, not add_dll_directory.

    Call before importing nominal.experimental.video. No-op off Windows.
    """
    root = gstreamer_root()
    if root is None:
        return
    os.environ[_GST_ROOT_ENV] = root
    gbin = os.path.join(root, "bin")
    path = os.environ.get("PATH", "")
    if gbin.lower() not in path.lower():
        os.environ["PATH"] = gbin + os.pathsep + path
    try:
        os.add_dll_directory(gbin)
    except (OSError, AttributeError):
        pass


def gstreamer_subprocess_env() -> dict:
    """A copy of os.environ with GStreamer's root + bin guaranteed, for spawning
    gst-launch from a process that may have a stale environment."""
    env = dict(os.environ)
    root = gstreamer_root()
    if root:
        env[_GST_ROOT_ENV] = root
        gbin = os.path.join(root, "bin")
        if gbin.lower() not in env.get("PATH", "").lower():
            env["PATH"] = gbin + os.pathsep + env.get("PATH", "")
    return env


def read_state(path: str | Path | None) -> dict:
    """Read the JSON state file (cached RIDs), returning {} on any problem."""
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except (OSError, json.JSONDecodeError):
        return {}


def update_state(path: str | Path | None, **values) -> None:
    """Merge ``values`` into the JSON state file, preserving other keys.

    Used by both the telemetry and video writers, which cache different RIDs in
    the same file — so each must merge rather than overwrite.
    """
    if not path:
        return
    p = Path(path)
    data = read_state(p)
    data.update(values)
    try:
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def fmt_laptime(seconds: float) -> str:
    """Format a lap time in seconds as M:SS.mmm (or SS.mmm under a minute)."""
    if seconds is None or seconds < 0:
        return "--:--.---"
    minutes, secs = divmod(float(seconds), 60.0)
    if minutes:
        return f"{int(minutes)}:{secs:06.3f}"
    return f"{secs:.3f}"
