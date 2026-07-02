"""Standalone video-streaming worker (one short-lived process per session).

Run as a subprocess by :class:`iracing_nominal.video_writer.VideoWriter`. It owns
the blocking GStreamer/WHIP pipeline so a native crash or stall can never take
down the telemetry app. The parent stops it by terminating the process; this
worker only needs to (a) stream until killed and (b) report startup failures
(e.g. missing GStreamer) clearly so the parent can surface "video unavailable".

    python video_worker.py --rid <video_rid> --config <config.toml>

Imports of the heavy video stack are deferred into ``main`` so an import error
(missing ``nominal_video`` / GStreamer) becomes a clean, logged exit instead of
a process that never starts.
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from pathlib import Path

# Allow running by file path (the parent launches us this way, not via -m).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from iracing_nominal.config import VideoCfg, load_config  # noqa: E402
from iracing_nominal.util import ensure_gstreamer_env  # noqa: E402

log = logging.getLogger("iracing_nominal.video_worker")


def _build_src(cfg: VideoCfg):
    """Construct the GStreamer source from config. Returns (Src, is_raw)."""
    from nominal.experimental.video import Src

    if cfg.custom_pipeline:
        # Tier-B passthrough: a full bin ending in a parser (e.g. DXGI->NVENC).
        # Encoding options do not apply — the frames are already compressed.
        return Src.custom(cfg.custom_pipeline), False

    source = cfg.source
    if source == "display":
        return Src.display(monitor_index=cfg.monitor_index), True
    if source == "camera":
        return Src.camera(device_index=cfg.camera_index), True
    if source == "rtsp":
        if not cfg.url:
            raise ValueError("video.url is required for source = 'rtsp'")
        return Src.rtsp(cfg.url), False
    if source == "udp_rtp":
        return Src.udp_rtp(cfg.port), False
    raise ValueError(f"Unknown video.source {source!r}")


def _build_options(cfg: VideoCfg, is_raw: bool):
    """Encoding options. Only meaningful for raw sources; for encoded/custom
    sources we leave options unset (set transcode=True there only if you want
    to re-encode, which defeats the GPU-passthrough point)."""
    from nominal.experimental.video import Codec, StreamOptions

    if not is_raw:
        return None
    codecs = {"H264": Codec.H264, "H265": Codec.H265, "AV1": Codec.AV1}
    codec = codecs.get(cfg.codec.upper())
    if codec is None:
        raise ValueError(f"Unknown video.codec {cfg.codec!r} (use H264, H265, or AV1)")
    return StreamOptions(
        codec=codec,
        bitrate=cfg.bitrate_kbps,
        resolution=cfg.resolution or None,
        fps=cfg.fps,
        overlay=cfg.overlay,
    )


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s video_worker: %(message)s",
    )
    ap = argparse.ArgumentParser()
    ap.add_argument("--rid", required=True, help="Nominal video RID to stream to")
    ap.add_argument("--config", required=True, help="Path to config.toml")
    args = ap.parse_args()

    cfg = load_config(args.config)
    vcfg = cfg.video

    # Ensure GStreamer is discoverable before importing the video extension.
    ensure_gstreamer_env()

    # Defer the heavy imports so a missing GStreamer/nominal_video is a clean exit.
    try:
        from nominal.core import NominalClient
        from nominal.experimental.video import VideoStream
    except ImportError as exc:
        log.error("Video stack unavailable: %s", exc)
        return 3

    kwargs = {}
    if cfg.nominal.base_url:
        kwargs["base_url"] = cfg.nominal.base_url
    if cfg.nominal.workspace_rid:
        kwargs["workspace_rid"] = cfg.nominal.workspace_rid
    client = NominalClient.from_token(cfg.nominal.token, **kwargs)
    video = client.get_video(args.rid)

    try:
        src, is_raw = _build_src(vcfg)
        options = _build_options(vcfg, is_raw)
    except Exception:
        log.exception("Failed to build video source")
        return 4

    stream = VideoStream.create(video, src, options)
    try:
        stream.open()
    except Exception:
        log.exception("Failed to open video pipeline (GStreamer element missing?)")
        return 5

    # Best-effort graceful stop: the parent sends CTRL_BREAK / SIGTERM, then
    # hard-kills after a grace period, so this only has to try.
    def _stop(signum, _frame):
        log.info("Signal %s received — closing pipeline", signum)
        try:
            stream.close()
        except Exception:
            log.exception("Error closing stream on signal")

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _stop)
        except (ValueError, OSError):
            pass
    if hasattr(signal, "SIGBREAK"):  # Windows CTRL_BREAK_EVENT
        try:
            signal.signal(signal.SIGBREAK, _stop)
        except (ValueError, OSError):
            pass

    log.info("Streaming to video %s (source=%s)", args.rid, vcfg.source)
    try:
        stream.run(None)  # blocks until killed, source ends, or error
    except KeyboardInterrupt:
        pass
    except Exception:
        log.exception("Video stream ended with an error")
        return 1
    finally:
        try:
            stream.close()
        except Exception:
            pass
    log.info("Video worker exiting cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
