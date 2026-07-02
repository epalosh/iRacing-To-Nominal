"""Check that the live-video prerequisites are in place (NO iRacing, NO stream).

Verifies the nominal_video binding imports, GStreamer + the elements we rely on
are discoverable, and prints the resolved [video] config. Run this after
installing GStreamer + nominal[video] and before expecting video to work.

    .venv\\Scripts\\python.exe scripts\\probe_video.py
"""

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from iracing_nominal.util import ensure_gstreamer_env  # noqa: E402

OK, BAD = "[ ok ]", "[FAIL]"


def _check_import() -> bool:
    try:
        import nominal_video  # noqa: F401

        print(OK, "nominal_video binding importable")
        return True
    except Exception as e:
        print(BAD, "nominal_video import failed:", e)
        print("       -> pip install 'nominal[video]' AND install GStreamer 1.20+ (see README)")
        return False


def _check_gst() -> None:
    inspect = shutil.which("gst-inspect-1.0")
    if not inspect:
        print(BAD, "gst-inspect-1.0 not on PATH - GStreamer not installed / PATH not set")
        return
    print(OK, "gst-inspect-1.0:", inspect)
    # x264enc = software fallback; nvh264enc + d3d11screencapturesrc = GPU path.
    for element in ("x264enc", "nvh264enc", "d3d11screencapturesrc"):
        found = subprocess.run(
            [inspect, element], capture_output=True, text=True
        ).returncode == 0
        print(OK if found else "[miss]", f"gst element: {element}")


def _check_config() -> None:
    from iracing_nominal.config import load_config

    cfg = load_config(Path(__file__).resolve().parents[1] / "config.toml").video
    print(f"       [video] enabled={cfg.enabled} source={cfg.source} "
          f"monitor={cfg.monitor_index} {cfg.resolution}@{cfg.fps} "
          f"{cfg.bitrate_kbps}kbps {cfg.codec} custom={'yes' if cfg.custom_pipeline else 'no'}")


def main() -> int:
    ensure_gstreamer_env()
    from nominal.core import NominalClient

    print(OK if hasattr(NominalClient, "create_video") else BAD, "client.create_video available")
    ok = _check_import()
    _check_gst()
    try:
        _check_config()
    except Exception as e:
        print("       (could not read config.toml:", e, ")")
    print("\nReady for video." if ok else "\nNot ready - resolve the FAIL lines above.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
