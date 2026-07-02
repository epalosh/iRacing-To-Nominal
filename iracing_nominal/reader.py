"""Low-level pyirsdk wrapper: connection lifecycle and paced frame reads."""

from __future__ import annotations

import time

import irsdk


class TelemetryReader:
    """Owns the IRSDK handle. Detects connect/disconnect and paces at the sim's
    publish rate.

    ``freeze_var_buffer_latest()`` blocks internally on iRacing's data-valid
    event, so a loop that calls :meth:`next_frame_ts` runs at exactly the sim's
    tick rate (~60 Hz) without any manual sleep.
    """

    def __init__(self) -> None:
        self.ir = irsdk.IRSDK()
        self.connected = False
        self._last_tick = -1

    def update_connection(self) -> str | None:
        """Poll the connection. Returns 'connected', 'disconnected', or None."""
        if self.connected and not (self.ir.is_initialized and self.ir.is_connected):
            self.connected = False
            self._last_tick = -1
            self.ir.shutdown()
            return "disconnected"
        if (
            not self.connected
            and self.ir.startup()
            and self.ir.is_initialized
            and self.ir.is_connected
        ):
            self.connected = True
            return "connected"
        return None

    def next_frame_ts(self) -> int | None:
        """Block for the next telemetry tick; return wall-clock ns.

        Returns None if the buffer didn't advance (stale wake-up), so callers can
        avoid enqueuing duplicate samples.
        """
        self.ir.freeze_var_buffer_latest()
        ts = time.time_ns()
        tick = getattr(self.ir._var_buffer_latest, "tick_count", None)
        if tick is not None and tick == self._last_tick:
            return None
        if tick is not None:
            self._last_tick = tick
        return ts

    def get(self, key, default=None):
        """Read a telemetry var or session-info key, swallowing lookup errors."""
        try:
            value = self.ir[key]
        except Exception:
            return default
        return default if value is None else value
