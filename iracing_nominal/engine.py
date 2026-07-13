"""Background telemetry engine: reads iRacing, streams to Nominal, manages runs.

Runs in its own ``threading.Thread``. It is UI-agnostic: it talks to whatever
front end is attached purely through an ``emit(type, payload)`` callback
(``status`` / ``log`` / ``driver_request`` / ``fatal``) and a thread-safe queue
for the driver answer. The web layer turns those events into WebSocket messages;
nothing here knows about HTTP, Qt, or any presentation concern.
"""

from __future__ import annotations

import logging
import queue
import time
from typing import Any, Callable

from .channel_profiles import ChannelSelector
from .channels import build_car_index_map, iter_channels
from .setup import iter_setup_channels
from .config import Config
from .nominal_writer import NominalWriter
from .reader import TelemetryReader
from .roster import Roster
from .session import SessionManager, _track_name
from .util import read_state, update_state
from .video_writer import VideoWriter

log = logging.getLogger(__name__)

# Sentinel pushed onto the driver queue to unblock a pending prompt on shutdown.
_STOP = object()

# Event types emitted to the attached front end via the emit callback.
EmitFn = Callable[[str, Any], None]


class TelemetryEngine:
    """The telemetry link, driven from a background thread.

    Events emitted (``emit(type, payload)``):
      * ``"status"``         -> dict snapshot (~1 Hz) for the dashboard tiles
      * ``"log"``            -> str line for the activity console
      * ``"driver_request"`` -> {track, suggestions, default}: prompt "who's racing?"
      * ``"fatal"``          -> str: an unrecoverable startup error
    """

    def __init__(
        self,
        cfg: Config,
        roster: Roster,
        emit: EmitFn | None = None,
        state_path=None,
        config_path=None,
    ) -> None:
        self.cfg = cfg
        self.roster = roster
        self.state_path = state_path
        self.config_path = config_path
        self._emit: EmitFn = emit or (lambda _type, _payload: None)
        self._running = False
        self._driver_queue: "queue.Queue" = queue.Queue(maxsize=1)
        self._driver = cfg.session.default_driver
        self._driver_id = 0
        self._video = None
        # The live SessionManager (set while the worker is running) so the UI can
        # hot-swap the driver of the active run mid-session.
        self._session = None
        # Live channel selector; swappable from the UI mid-stream (atomic reassign).
        self._selector = self._initial_selector()
        # Live event/session tags stamped on every lap event. UI-editable and hot-
        # reloaded: the writer reads cfg.event live per lap, so a set_event() takes
        # effect on the next lap with no restart. A saved UI value wins over
        # config.toml, mirroring the channel selector.
        self._load_saved_event()

    def _log(self, msg: str) -> None:
        self._emit("log", msg)

    # -- called from the front-end / control thread -----------------------

    def _initial_selector(self) -> ChannelSelector:
        """The selector to start with: a saved UI choice if present, else the
        config defaults."""
        saved = read_state(self.state_path).get("channels")
        if saved:
            try:
                return ChannelSelector.from_state(saved)
            except Exception:
                log.exception("Bad saved channel state; using config defaults")
        return self.cfg.stream.build_selector()

    def current_selector(self) -> ChannelSelector:
        return self._selector

    def apply_channel_selector(self, selector: ChannelSelector, *, persist: bool = True) -> None:
        """Swap the live channel selector mid-stream (called off the worker thread).

        Reassignment is atomic under the GIL, so the streaming loop picks up the
        new selector on its next frame without locks. Optionally persisted to the
        state file so the choice survives a restart.
        """
        self._selector = selector
        if persist and self.state_path:
            update_state(self.state_path, channels=selector.to_state())
        self._log(
            f"Channels updated — {len(selector.enabled)} categories"
            + (" (opponents expanded)" if selector.expand_opponents else "")
        )

    def _load_saved_event(self) -> None:
        """Apply any UI-saved event/session tags over the config defaults."""
        saved = read_state(self.state_path)
        if "event_name" in saved:
            self.cfg.event.name = str(saved.get("event_name") or "")
        if "event_session" in saved:
            self.cfg.event.session = str(saved.get("event_session") or "")
        if "event_outing" in saved:
            self.cfg.event.outing = str(saved.get("event_outing") or "")

    def current_event(self) -> dict:
        """The event/session/outing tags currently stamped on lap events."""
        return {
            "name": self.cfg.event.name,
            "session": self.cfg.event.session,
            "outing": self.cfg.event.outing,
        }

    def set_event(
        self,
        name: str | None = None,
        session: str | None = None,
        outing: str | None = None,
        *,
        persist: bool = True,
    ) -> dict:
        """Update the event/session tags stamped on future lap events (UI hot-swap).

        Mutates the shared config in place; the writer reads ``cfg.event`` live on
        every lap, so the change lands on the next recorded lap with no restart —
        the same live-reassign approach used for the driver and channel selector.
        A ``None`` argument leaves that field unchanged. Persisted (like the channel
        selector) so the choice survives a restart. Returns the new values.
        """
        if name is not None:
            self.cfg.event.name = name.strip()
        if session is not None:
            self.cfg.event.session = session.strip()
        if outing is not None:
            self.cfg.event.outing = outing.strip()
        if persist and self.state_path:
            update_state(
                self.state_path,
                event_name=self.cfg.event.name,
                event_session=self.cfg.event.session,
                event_outing=self.cfg.event.outing,
            )
        self._log(
            f"Event tags updated — Event: {self.cfg.event.name or '—'} · "
            f"Session: {self.cfg.event.session or '—'} · "
            f"Outing: {self.cfg.event.outing or '—'}"
        )
        return self.current_event()

    def provide_driver(self, name: str) -> None:
        try:
            self._driver_queue.put_nowait(name)
        except queue.Full:
            pass

    def rename_driver(self, name: str) -> bool:
        """Hot-swap the driver of the ACTIVE run from the UI (no effect, returns
        False, when no run is in progress). Updates the engine's driver-id (so the
        ``DriverId`` channel follows) and delegates to the session, which re-attributes
        future laps and rewrites the live Nominal run's name/driver/labels."""
        n = (name or "").strip()
        s = self._session
        if not n or s is None or not s.active:
            return False
        self.roster.remember(n)
        self._driver = n
        self._driver_id = self.roster.id_for(n)
        try:
            return s.rename_driver(n)
        except Exception:
            log.exception("Driver rename failed")
            return False

    def stop(self) -> None:
        self._running = False
        try:
            self._driver_queue.put_nowait(_STOP)
        except queue.Full:
            pass

    # -- worker thread -----------------------------------------------------

    def run(self) -> None:
        try:
            writer = NominalWriter(self.cfg, self.state_path)
            writer.connect()
        except Exception as exc:
            log.exception("Failed to connect to Nominal")
            self._emit("fatal", f"Nominal connection failed: {exc}")
            return

        # Video is best-effort: a failure here must never stop telemetry.
        video = VideoWriter(
            self.cfg, self.config_path, self.state_path, on_event=self._log
        )
        if video.enabled:
            try:
                video.connect()
            except Exception as exc:
                log.exception("Video setup failed; continuing without video")
                self._log(f"Video unavailable: {exc}")
        self._video = video
        # Give the writer the video resource so lap runs can show video even when
        # there's no asset to carry the video data scope (no-op in asset mode).
        writer.live_video = getattr(video, "video", None)

        session = SessionManager(
            writer, video=video, on_event=self._log,
            laps_cfg=self.cfg.laps,
        )
        self._session = session
        reader = TelemetryReader()
        self._log(f"Channels — {len(self._selector.enabled)} categories active")
        self._running = True

        current_sid = None
        car_map: dict[int, str] = {}
        last_sess_update = -1
        setup_channels: list[tuple[str, float]] = []  # cached flattened car setup
        last_setup_ns = 0                              # ts of last setup emit (~1 Hz)
        pts = 0
        run_points = 0
        window_start = time.monotonic()

        self._log("Engine started — waiting for iRacing…")

        while self._running:
            change = reader.update_connection()

            if change == "connected":
                self._log("iRacing connected.")
                driver = self._await_driver(reader)
                if not self._running:
                    break
                self.roster.remember(driver)
                self._driver = driver
                self._driver_id = self.roster.id_for(driver)
                session.begin(reader, driver, time.time_ns())
                current_sid = reader.get("SessionUniqueID")
                car_map = {}
                last_sess_update = -1
                setup_channels = []
                last_setup_ns = 0
                run_points = 0
            elif change == "disconnected":
                self._log("iRacing disconnected.")
                session.end(time.time_ns())
                current_sid = None

            if not reader.connected:
                self._emit_status(False, session, 0.0, 0)
                time.sleep(1.0)
                continue

            ts = reader.next_frame_ts()
            if ts is None:
                continue

            # New session while still connected (e.g. practice -> race, re-join).
            sid = reader.get("SessionUniqueID")
            if current_sid is not None and sid != current_sid:
                session.end(ts)
                session.begin(reader, self._driver, ts)
                current_sid = sid
                run_points = 0

            # Refresh the CarIdx -> driver map only when session info changes
            # (parsing the YAML every tick would be far too slow).
            sess_update = getattr(reader.ir, "session_info_update", 0)
            if sess_update != last_sess_update:
                car_map = build_car_index_map(reader.ir)
                last_sess_update = sess_update
                # Car setup (rear wing angle, pressures, camber, ...) lives in the
                # session-info YAML and only *changes* when a setup is (re)loaded, so
                # re-read + cache it here (parsing the YAML every tick is expensive).
                # The cached values are streamed at ~1 Hz below.
                try:
                    setup_channels = list(iter_setup_channels(reader.ir))
                except Exception:
                    setup_channels = []
                    log.exception("Error reading car setup channels")

            try:
                n = 0
                for channel, value in iter_channels(
                    reader.ir,
                    car_map,
                    self._selector,
                    numeric_only=self.cfg.stream.numeric_only,
                ):
                    writer.enqueue(channel, ts, value)
                    n += 1

                # Dedicated driver channels: numeric id (for math/joins) plus the
                # name as a string channel (readable directly on the plot/tooltip).
                writer.enqueue("DriverId", ts, self._driver_id)
                writer.enqueue("Driver", ts, self._driver)
                n += 2

                # Car setup values, streamed ~once per second. They rarely change,
                # but a steady low-rate channel is easier to query/align than sparse
                # change-only points. Cache is refreshed on session-info change above.
                if setup_channels and ts - last_setup_ns >= 1_000_000_000:
                    for ch, val in setup_channels:
                        writer.enqueue(ch, ts, val)
                        n += 1
                    last_setup_ns = ts

                session.on_frame(
                    reader,
                    ts,
                    lambda c, t, v: writer.enqueue(c, t, v),
                )
                pts += n
                run_points += n
            except Exception as exc:
                log.exception("Error while streaming frame")
                self._log(f"Stream error: {exc}")

            now = time.monotonic()
            elapsed = now - window_start
            if elapsed >= 1.0:
                self._emit_status(True, session, pts / elapsed, run_points)
                pts = 0
                window_start = now

        # Shutdown
        session.end(time.time_ns())
        video.close()
        writer.close()
        self._log("Engine stopped.")

    # -- helpers -----------------------------------------------------------

    def _await_driver(self, reader) -> str:
        default = self.roster.last or self.cfg.session.default_driver
        # Drain any stale answer.
        try:
            self._driver_queue.get_nowait()
        except queue.Empty:
            pass
        self._emit(
            "driver_request",
            {
                "track": _track_name(reader),
                "suggestions": self.roster.names,
                "default": default,
            },
        )
        try:
            answer = self._driver_queue.get(timeout=self.cfg.session.driver_prompt_timeout)
        except queue.Empty:
            self._log(f"No driver entered — defaulting to {default}.")
            return default
        if answer is _STOP:
            return default
        return (answer or default).strip() or default

    def _emit_status(self, connected, session, pps, run_points) -> None:
        self._emit(
            "status",
            {
                "connected": connected,
                "run_active": session.active,
                "driver": session.driver if session.active else "",
                "track": session.track if session.active else "",
                "car": session.car if session.active else "",
                "session_type": session.session_type if session.active else "",
                "run_url": session.run_url if session.active else "",
                "points_per_sec": round(pps),
                "run_points": run_points,
                "last_lap_time": session.last_lap_time,
                "last_lap_num": session.last_lap_num,
                "video_enabled": self._video.enabled if self._video else False,
                "video_status": self._video.status if self._video else "disabled",
            },
        )
