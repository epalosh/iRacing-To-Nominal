"""Live video: one persistent Nominal video resource, one pipeline per session.

Mirrors :class:`NominalWriter`. A single video resource is created once and
reused (its RID cached in ``connection_state.json`` alongside ``dataset_rid``);
the actual WHIP streaming pipeline is started and stopped per iRacing session by
:class:`~iracing_nominal.session.SessionManager`, in lockstep with the run.

The pipeline runs in a **separate process** (``video_worker.py``) so a GStreamer
crash or stall can never stall the 60 Hz telemetry loop, and stopping is a
guaranteed process terminate rather than relying on the native binding to
unblock from another thread. Frames carry absolute wall-clock timestamps, so the
run's time window slices the right segment with no manual offset.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from nominal.core import NominalClient

from .config import Config
from .util import read_state, update_state

log = logging.getLogger(__name__)

_WORKER = Path(__file__).resolve().parent / "video_worker.py"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows: no console pop-up


class VideoWriter:
    """Owns the persistent video resource and the per-session worker process."""

    def __init__(
        self,
        cfg: Config,
        config_path: str | Path,
        state_path: str | Path | None = None,
        on_event=None,
    ) -> None:
        self.cfg = cfg
        self.config_path = Path(config_path)
        self.state_path = Path(state_path) if state_path else None
        self.on_event = on_event  # optional callback(str) for UI/log
        self.client: NominalClient | None = None
        self.video = None  # persistent resource handle
        self.asset = None  # optional asset the video is attached to
        self._asset_linked = False  # video is in the asset's data scope
        self._proc: subprocess.Popen | None = None
        self._log_path = self.config_path.parent / "video_worker.log"
        self._log_fh = None

    @property
    def enabled(self) -> bool:
        return self.cfg.video.enabled

    @property
    def streaming(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def status(self) -> str:
        if not self.enabled:
            return "disabled"
        if self.video is None:
            return "unavailable"
        if self._proc is not None:
            rc = self._proc.poll()
            if rc is None:
                return "streaming"
            if rc != 0:
                # Worker died on its own (e.g. missing GStreamer) — see
                # video_worker.log next to config.toml for the cause.
                return "error"
        return "idle"

    def _notify(self, msg: str) -> None:
        if self.on_event:
            self.on_event(msg)

    # -- persistent resource (call once at startup) ------------------------

    def connect(self) -> None:
        """Create or fetch the persistent video resource. No-op when disabled.

        Reuse order: config.video.video_rid > saved state file > create new
        (persisting its RID so later launches reuse the same video). Failures are
        non-fatal: video stays "unavailable" and telemetry continues.
        """
        if not self.enabled:
            log.info("Video disabled in config")
            return

        v = self.cfg.video
        kwargs = {}
        if self.cfg.nominal.base_url:
            kwargs["base_url"] = self.cfg.nominal.base_url
        if self.cfg.nominal.workspace_rid:
            kwargs["workspace_rid"] = self.cfg.nominal.workspace_rid
        self.client = NominalClient.from_token(self.cfg.nominal.token, **kwargs)

        rid = v.video_rid or read_state(self.state_path).get("video_rid")
        if rid:
            try:
                self.video = self.client.get_video(rid)
                log.info("Reusing video %s", rid)
            except Exception:
                log.warning("Saved video %s unavailable; creating a new one", rid)
                self.video = None
        if self.video is None:
            self.video = self.client.create_video(
                v.video_name,
                description="iRacing live screen capture",
                labels=["iRacing"],
                properties={"source": "iRacing"},
            )
            log.info("Created video %s", getattr(self.video, "rid", "?"))
            update_state(self.state_path, video_rid=self.video.rid)

        # Prefer attaching the video to the ASSET once: every run created on the
        # asset then sees it over its own time window (synced by timestamp), so we
        # don't attach per run. Falls back to per-run only if no asset is set or
        # the asset link fails.
        if self.cfg.nominal.asset_rid:
            try:
                self.asset = self.client.get_asset(self.cfg.nominal.asset_rid)
                self._ensure_asset_video()
                self._asset_linked = True
            except Exception:
                log.exception("Could not attach video to asset; falling back to per-run")
                self.asset = None
                self._asset_linked = False

        self._notify("Video ready.")

    def _ensure_asset_video(self) -> None:
        """Attach the video to the asset's data scope under ``ref_name`` (idempotent)."""
        scope = self.cfg.video.ref_name
        try:
            existing = self.asset.get_video(scope)
            if existing is not None and getattr(existing, "rid", "") == self.video.rid:
                log.info("Video already linked to asset under scope %r", scope)
                return
        except Exception:
            pass  # scope not present (or lookup unsupported) — attach below
        self.asset.add_video(scope, self.video)
        log.info("Linked video to asset %s under scope %r", getattr(self.asset, "rid", "?"), scope)

    # -- per-session lifecycle --------------------------------------------

    def start_for_run(self, run) -> None:
        """Launch the streaming worker for this session.

        The video is normally linked to the asset (see ``connect``), so it's
        already in scope for runs on that asset. Only when there's no asset link
        do we attach it to the run directly.
        """
        if not self.enabled or self.video is None:
            return
        if self.streaming:
            # A previous session's pipeline is still up — stop it first.
            self.stop()

        if run is not None and not self._asset_linked:
            try:
                run.add_video(self.cfg.video.ref_name, self.video)
            except Exception:
                log.exception("Failed to attach video to run (continuing to stream)")

        try:
            self._log_fh = open(self._log_path, "w", encoding="utf-8")
            self._proc = subprocess.Popen(
                [
                    sys.executable,
                    str(_WORKER),
                    "--rid",
                    self.video.rid,
                    "--config",
                    str(self.config_path),
                ],
                stdout=self._log_fh,
                stderr=subprocess.STDOUT,
                creationflags=_NO_WINDOW,
            )
            log.info("Video worker started (pid %s)", self._proc.pid)
            self._notify("Video streaming started.")
        except Exception:
            log.exception("Failed to launch video worker")
            self._close_log()
            self._proc = None

    def stop(self) -> None:
        """Stop the worker process (terminate, then kill after a grace period)."""
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=self.cfg.video.stop_grace_seconds)
            except subprocess.TimeoutExpired:
                log.warning("Video worker did not exit; killing")
                proc.kill()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass
            self._notify("Video streaming stopped.")
        self._close_log()

    def close(self) -> None:
        self.stop()

    def _close_log(self) -> None:
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None
