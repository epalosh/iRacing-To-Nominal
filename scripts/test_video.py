"""Stream ~15s of screen capture to a Nominal video (NO iRacing needed).

Uses the same [video] config the app uses, creates (or reuses) the persistent
video resource, and streams from the configured source for a fixed duration.
Open the video in a Nominal workbook to confirm frames arrive and are timestamped.

    .venv\\Scripts\\python.exe scripts\\test_video.py [seconds]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from iracing_nominal.config import load_config
from iracing_nominal.util import ensure_gstreamer_env
from iracing_nominal.video_writer import VideoWriter

ensure_gstreamer_env()


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 15.0
    root = Path(__file__).resolve().parents[1]
    cfg = load_config(root / "config.toml")
    if not cfg.video.enabled:
        print("video.enabled is false in config.toml — enable it to test.")
        return 1

    # Reuse the production worker path directly: resolve/create the video,
    # then run the worker in the foreground for a fixed time.
    from nominal.core import NominalClient
    from nominal.experimental.video import VideoStream
    from iracing_nominal.video_worker import _build_options, _build_src

    vw = VideoWriter(cfg, root / "config.toml", root / "connection_state.json")
    vw.connect()
    print("video rid:", getattr(vw.video, "rid", "?"))

    client = vw.client or NominalClient.from_token(cfg.nominal.token)
    video = client.get_video(vw.video.rid)
    src, is_raw = _build_src(cfg.video)
    options = _build_options(cfg.video, is_raw)

    print(f"Streaming {cfg.video.source} for {seconds:.0f}s…")
    with VideoStream.create(video, src, options) as stream:
        stream.run(seconds)
    print("Done. Open the video in Nominal to verify.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
