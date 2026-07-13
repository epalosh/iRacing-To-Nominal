"""Per-session run lifecycle and lap-completion event detection."""

from __future__ import annotations

import logging
import re
from datetime import datetime

from .config import LapsCfg
from .nominal_writer import NominalWriter
from .util import fmt_laptime

log = logging.getLogger(__name__)

# Frames farther apart than this (seconds) are treated as a stall / pause / reconnect
# rather than real motion, so the Distance odometer never integrates across dead time.
_MAX_FRAME_GAP_S = 0.5


def _slug(text: str) -> str:
    """Lowercase alnum-with-dashes slug for stable session keys."""
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "x"


def _session_id(reader, fallback: int) -> str:
    """A stable join key shared by a session run and its lap runs."""
    sub = (reader.get("WeekendInfo") or {}).get("SubSessionID")
    uniq = reader.get("SessionUniqueID")
    return "-".join(str(x) for x in (sub, uniq) if x) or str(fallback)


def _track_name(reader) -> str:
    wk = reader.get("WeekendInfo") or {}
    return wk.get("TrackDisplayName") or wk.get("TrackName") or "Unknown Track"


def _track_config(reader) -> str:
    """The track layout/configuration (e.g. 'Grand Prix', 'Oval'). Empty if the
    track has no distinct configs."""
    wk = reader.get("WeekendInfo") or {}
    cfg = wk.get("TrackConfigName")
    # iRacing reports "N/A" or empty for configless tracks; normalize to "".
    if not cfg or str(cfg).strip().upper() in ("N/A", "NONE"):
        return ""
    return str(cfg).strip()


def _session_type(reader) -> str:
    try:
        num = reader.get("SessionNum", 0)
        sessions = (reader.get("SessionInfo") or {}).get("Sessions", [])
        return sessions[num].get("SessionType", "Session")
    except Exception:
        return "Session"


def _car_name(reader) -> str:
    try:
        info = reader.get("DriverInfo") or {}
        idx = info.get("DriverCarIdx")
        for drv in info.get("Drivers", []) or []:
            if drv.get("CarIdx") == idx:
                return drv.get("CarScreenName") or drv.get("CarPath") or "Unknown Car"
    except Exception:
        pass
    return "Unknown Car"


class SessionManager:
    """Owns the active run. Created/closed by the engine on connect/disconnect
    (or when SessionUniqueID changes). Detects lap completions and forwards them
    to the writer as both a discrete channel point and a Nominal event.
    """

    def __init__(
        self,
        writer: NominalWriter,
        video=None,
        on_event=None,
        laps_cfg: LapsCfg | None = None,
    ) -> None:
        self.writer = writer
        self.video = video  # optional VideoWriter; per-session live stream
        self.on_event = on_event  # optional callback(str) for UI/status
        self.laps_cfg = laps_cfg or LapsCfg()
        self.active = False
        self.driver = ""
        self.track = ""
        self.track_config = ""
        self.car = ""
        self.session_type = ""
        self.run_url = ""
        self.last_lap_time = None
        self.last_lap_num = 0
        self._last_completed = -1
        self._session_best = None  # best VALID lap time seen this session (seconds)
        # Per-lap cleanliness tracking (reset at each completion / session begin).
        self._lap_boundary_ns = None  # ts of last completion = start of current lap
        self._incidents_at_lap_start = 0
        self._lap_went_off = False
        self._lap_touched_pits = False
        self._pending = None  # a completed lap awaiting its settled official lap time
        # Session odometer (meters). Held at 0 until the first pit-out of the session
        # (armed), then integrates Speed x dt every frame and never resets. See
        # _update_distance; reset per run in begin().
        self._distance_m = 0.0
        self._distance_armed = False
        self._last_frame_ns = None

    def _notify(self, msg: str) -> None:
        if self.on_event:
            self.on_event(msg)

    def begin(self, reader, driver: str, ts_ns: int) -> None:
        self.driver = driver
        self.track = _track_name(reader)
        self.track_config = _track_config(reader)
        self.session_type = _session_type(reader)
        self.car = _car_name(reader)
        self.last_lap_time = None
        self.last_lap_num = 0
        self._session_best = None
        now = datetime.now()
        name = f"{driver} — {self.track} — {self.session_type} — {now:%Y-%m-%d %H:%M}"
        properties = {
            "kind": "session",
            "driver": driver,
            "track": self.track,
            "track_config": self.track_config,
            "session_type": self.session_type,
            "car": self.car,
            "source": "iRacing",
            "session_id": _session_id(reader, ts_ns),
            "session_key": f"{_slug(driver)}-{_slug(self.track)}-{now:%Y%m%d-%H%M%S}",
        }
        labels = [driver, self.track, self.session_type, self.car]
        # Cached so a mid-session driver rename can rebuild the run's name/labels/
        # properties with just the driver swapped (see rename_driver).
        self._run_name = name
        self._run_props = properties
        self._run_labels = labels
        run = self.writer.start_run(name, ts_ns, properties, labels)
        self.run_url = getattr(run, "nominal_url", "") or ""
        if self.video is not None:
            self.video.start_for_run(run)

        completed = reader.get("LapCompleted", 0)
        self._last_completed = completed if isinstance(completed, int) else 0
        # Open a fresh lap window for this session/stint.
        self._lap_boundary_ns = None
        self._pending = None
        self._incidents_at_lap_start = self._incident_count(reader)
        self._lap_went_off = False
        self._lap_touched_pits = False
        # Reset the session odometer for the new run/session.
        self._distance_m = 0.0
        self._distance_armed = False
        self._last_frame_ns = ts_ns
        self.active = True
        self._notify(f"Run started: {name}")

    def rename_driver(self, new_driver: str) -> bool:
        """Reassign the driver of the ACTIVE run mid-session (UI hot-swap).

        Updates ``self.driver`` so every subsequent lap event / lap run / status is
        attributed to the new name, and rewrites the live Nominal session run's name,
        ``driver`` property and label so the run itself reflects the change. Laps and
        the session run already recorded under the old name are left as-is (history);
        only going-forward attribution changes. Returns True if anything changed.
        """
        new = (new_driver or "").strip()
        if not self.active or not new or new == self.driver:
            return False
        old = self.driver
        self.driver = new
        props = dict(self._run_props)
        props["driver"] = new
        labels = [new if lbl == old else lbl for lbl in self._run_labels]
        name = self._run_name
        if name.startswith(old + " — "):
            name = new + name[len(old):]
        self._run_name, self._run_props, self._run_labels = name, props, labels
        self.writer.update_run(name=name, properties=props, labels=labels)
        self._notify(f"Driver reassigned to {new} (was {old}) for the live run.")
        return True

    def on_frame(self, reader, ts_ns: int, enqueue_driver_channel) -> None:
        """Per-tick hook for lap detection. ``enqueue_driver_channel`` writes the
        discrete CompletedLapTime point on the numeric stream."""
        if not self.active:
            return
        # Fold this frame into the in-progress lap's cleanliness flags.
        self._accumulate(reader)
        # Integrate + stream the cumulative session distance (odometer).
        self._update_distance(reader, ts_ns, enqueue_driver_channel)
        completed = reader.get("LapCompleted", self._last_completed)
        if (
            isinstance(completed, int)
            and completed > self._last_completed
            and completed > 0
        ):
            # A lap just completed (S/F crossing). iRacing's LapLastLapTime is one
            # frame STALE at this tick — reading it now yields the PREVIOUS lap's time,
            # which silently mis-stamps every lap. So snapshot the lap here (window +
            # cleanliness are already correct) and defer recording until the official
            # time settles a frame or two later (see _try_emit_pending). LapCompleted
            # counts the out-lap as 1 with no run, so number = completed - 1 to make
            # the first flying lap "Lap 1".
            if self._pending is not None:
                # A real lap is seconds long, far longer than the settle window, so
                # this is not expected — but never drop a lap.
                self._try_emit_pending(reader, ts_ns, enqueue_driver_channel, force=True)
            self._pending = {
                "lap_num": completed - 1,
                "start_ns": self._lap_boundary_ns,
                "end_ns": ts_ns,
                "has_window": self._lap_boundary_ns is not None,
                "incidents": max(0, self._incident_count(reader) - self._incidents_at_lap_start),
                "went_off": self._lap_went_off,
                "touched_pits": self._lap_touched_pits,
                "stale_lap_time": reader.get("LapLastLapTime", -1),
            }
            # Advance the lap window and reset accumulators for the new lap (on any
            # completion, even one without a valid time = still an S/F crossing).
            self._lap_boundary_ns = ts_ns
            self._incidents_at_lap_start = self._incident_count(reader)
            self._lap_went_off = False
            self._lap_touched_pits = False
            self._last_completed = completed

        # Once a pending lap's official time has settled, record it.
        if self._pending is not None:
            self._try_emit_pending(reader, ts_ns, enqueue_driver_channel)

    def _try_emit_pending(self, reader, ts_ns: int, enqueue_driver_channel, force: bool = False) -> None:
        """Emit the pending (just-completed) lap once iRacing's LapLastLapTime has
        refreshed from the value seen at the S/F tick, or after a short timeout."""
        p = self._pending
        if p is None:
            return

        def _fl(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return -1.0

        llt = _fl(reader.get("LapLastLapTime", -1))
        settled = llt > 0 and abs(llt - _fl(p["stale_lap_time"])) > 1e-6
        timed_out = (ts_ns - p["end_ns"]) > 1_000_000_000  # 1s safety net
        if not (settled or timed_out or force):
            return
        self._pending = None
        if settled:
            lt = llt
        elif p["has_window"]:
            lt = max(0.0, (p["end_ns"] - p["start_ns"]) / 1e9)  # fallback: window length
        else:
            lt = -1.0
        self._emit_pending(p, lt, enqueue_driver_channel)

    def _emit_pending(self, p: dict, lt: float, enqueue_driver_channel) -> None:
        """Record one completed lap — discrete channel point, timeline event, and (for
        valid laps) a standalone lap run — all stamped with the lap's OWN settled time."""
        if lt <= 0:
            log.info("Lap %s completed but no valid lap time (stale=%r)",
                     p["lap_num"], p["stale_lap_time"])
            return
        valid, reason = self._classify_lap(
            lt, p["incidents"], p["has_window"], p["went_off"], p["touched_pits"]
        )
        is_session_best = valid and (self._session_best is None or lt < self._session_best)
        if is_session_best:
            self._session_best = lt
        log.info(
            "Lap %s: %.3fs valid=%s reason=%s window=%s incidents=%s%s",
            p["lap_num"], lt, valid, reason or "-", p["has_window"], p["incidents"],
            " [session-best]" if is_session_best else "",
        )
        if enqueue_driver_channel is not None:
            enqueue_driver_channel("CompletedLapTime", p["end_ns"], lt)
            # LapTime mirrors the lap time but is stamped at the MIDDLE of the lap's
            # window so the point sits inside the lap's timeline event
            # [end - lt, end] (end_ns - lt/2 is that event's center). Matches the
            # one-time historical backfill so live + historical laps are consistent.
            enqueue_driver_channel("LapTime", p["end_ns"] - int(round(lt * 1e9 / 2.0)), lt)
        self.writer.lap_event(
            p["lap_num"], lt, p["end_ns"], self.driver,
            is_session_best=is_session_best, valid=valid, invalid_reason=reason,
        )
        # Create a discrete lap run for EVERY lap with a time window (valid or
        # not) so Nominal holds all laps. has_window is the technical prerequisite
        # for a time-slice run; validity only gates the leaderboard mirror, which
        # create_lap_run handles from the valid flag passed here.
        if p["has_window"] and self.laps_cfg.enabled:
            self.writer.create_lap_run(
                lap=p["lap_num"], lap_time_s=lt,
                start_ns=p["start_ns"], end_ns=p["end_ns"],
                driver=self.driver, is_session_best=is_session_best,
                incidents=p["incidents"],
                valid=valid, invalid_reason=reason,
            )
        self.last_lap_time = lt
        self.last_lap_num = p["lap_num"]
        best = " ⚡PB-session" if is_session_best else ""
        tag = "" if valid else f" ✗{reason}"
        self._notify(f"Lap {p['lap_num']}: {fmt_laptime(lt)}{best}{tag}")

    # -- session odometer --------------------------------------------------

    def _update_distance(self, reader, ts_ns: int, enqueue) -> None:
        """Integrate ground speed over time into a cumulative session odometer
        (meters) and stream it as the ``Distance`` channel every frame.

        The odometer holds at 0 until the first frame the car is off pit road this
        session (the first pit-out); from then on it accumulates ``Speed`` x dt on
        every frame and never resets, so it reads total meters travelled since
        leaving the pits. Later pit stops do NOT reset it. Frame gaps larger than
        ``_MAX_FRAME_GAP_S`` (a pause / stall / reconnect) are skipped so the
        odometer never jumps across dead time. Derived like ``CompletedLapTime``, so
        it streams regardless of the active channel profile.
        """
        last, self._last_frame_ns = self._last_frame_ns, ts_ns
        if not self._distance_armed:
            if reader.get("OnPitRoad", False):
                # Still in the pits — hold a flat-zero baseline until the first pit-out.
                if enqueue is not None:
                    enqueue("Distance", ts_ns, self._distance_m)
                return
            self._distance_armed = True  # first pit-out of the session
        if last is not None:
            dt = (ts_ns - last) / 1e9
            if 0.0 < dt <= _MAX_FRAME_GAP_S:
                self._distance_m += self._safe_speed(reader) * dt
        if enqueue is not None:
            enqueue("Distance", ts_ns, self._distance_m)

    @staticmethod
    def _safe_speed(reader) -> float:
        """iRacing ground speed in m/s, clamped to >= 0 (negative = reverse/garbage)."""
        try:
            s = float(reader.get("Speed", 0.0))
        except (TypeError, ValueError):
            return 0.0
        return s if s > 0.0 else 0.0

    # -- lap validity ------------------------------------------------------

    def _accumulate(self, reader) -> None:
        """Fold the current frame into the in-progress lap's cleanliness flags."""
        surface = reader.get("PlayerTrackSurface", None)
        # irsdk_TrkLoc: 0 == OffTrack (sufficiently off); -1 == NotInWorld.
        if isinstance(surface, int) and surface == 0:
            self._lap_went_off = True
        if reader.get("OnPitRoad", False):
            self._lap_touched_pits = True

    def _incident_count(self, reader) -> int:
        try:
            return int(reader.get("PlayerCarMyIncidentCount", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _classify_lap(self, lap_time_s: float, incidents: int, has_window: bool,
                      went_off: bool, touched_pits: bool) -> tuple[bool, str]:
        """Return ``(is_valid, reason)``; reason is '' when valid. Cleanliness flags are
        passed in (snapshotted at completion) because the lap is recorded a few frames
        later, by which point the live flags already track the next lap."""
        c = self.laps_cfg
        if not has_window:
            return False, "outlap"
        if lap_time_s < c.min_lap_time_s:
            return False, "too_short"
        if c.exclude_pit_laps and touched_pits:
            return False, "pit"
        if c.require_clean_surface and went_off:
            return False, "offtrack"
        if incidents > c.max_incidents:
            return False, "incident"
        return True, ""

    def end(self, ts_ns: int) -> None:
        if self.active:
            # Flush a not-yet-settled final lap: no later completion will arrive to
            # settle its official time, so use the measured window length.
            if self._pending is not None:
                p = self._pending
                self._pending = None
                lt = max(0.0, (p["end_ns"] - p["start_ns"]) / 1e9) if p["has_window"] else -1.0
                self._emit_pending(p, lt, None)
            if self.video is not None:
                self.video.stop()
            self.writer.end_run(ts_ns)
            self.active = False
            self._notify("Run ended")
