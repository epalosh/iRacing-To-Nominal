"""EventBus: bridge the engine's background thread to async WebSocket clients.

The :class:`~iracing_nominal.engine.TelemetryEngine` emits events synchronously
from its own (non-async) worker thread. The web layer needs those events on the
asyncio event loop so they can be fanned out to every connected browser. This bus
is the one safe crossing point:

  engine thread ── emit() ──▶ loop.call_soon_threadsafe ──▶ asyncio.Queue
                                                               │
                            broadcaster task ◀────────────────┘
                                   │ send_json to each client

It also keeps a little server-side memory so a *newly* connected (or reloaded)
browser is brought fully up to date immediately: the latest status snapshot, a
ring buffer of recent log lines, and any pending "who is racing?" request.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from typing import Any

log = logging.getLogger(__name__)

_LOG_HISTORY = 250  # recent console lines replayed to a fresh client


class EventBus:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[dict] = asyncio.Queue()
        self._clients: set[Any] = set()  # set[WebSocket]
        # Server-side memory for late joiners.
        self._latest_status: dict | None = None
        self._logs: deque[dict] = deque(maxlen=_LOG_HISTORY)
        self._pending_driver: dict | None = None
        # Latest one-click-launch progress, so a tab opened (or reloaded) mid-launch
        # resumes the full-screen loading view instead of dropping to the console.
        self._latest_launch: dict | None = None

    # -- lifecycle (async side) -------------------------------------------

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Capture the running event loop. Must be called from inside it before
        the engine thread can emit anything."""
        self._loop = loop

    # -- producer side (called from the engine's worker thread) -----------

    def emit(self, type_: str, payload: Any) -> None:
        """Thread-safe. Schedule an event onto the event loop from any thread."""
        loop = self._loop
        if loop is None:
            return
        message = self._to_message(type_, payload)
        try:
            loop.call_soon_threadsafe(self._queue.put_nowait, message)
        except RuntimeError:
            # Loop already closed (shutdown in progress) — drop the event.
            pass

    @staticmethod
    def _to_message(type_: str, payload: Any) -> dict:
        if type_ == "log":
            return {"type": "log", "data": {"ts": time.time(), "message": str(payload)}}
        return {"type": type_, "data": payload}

    # -- consumer side (async broadcaster task) ---------------------------

    async def run_broadcaster(self) -> None:
        """Drain the queue forever, updating server-side memory and fanning each
        event out to all connected clients. Cancelled on shutdown."""
        while True:
            message = await self._queue.get()
            self._remember(message)
            await self._broadcast(message)

    def _remember(self, message: dict) -> None:
        kind = message.get("type")
        data = message.get("data")
        if kind == "status":
            self._latest_status = data
            # A live run means any outstanding driver prompt is resolved, and the
            # launch sequence has reached its goal — clear it so a reload lands in
            # the live console, not back on the loading screen.
            if isinstance(data, dict) and data.get("run_active"):
                self._pending_driver = None
                self._latest_launch = None
        elif kind == "log":
            self._logs.append(data)
        elif kind == "driver_request":
            self._pending_driver = data
        elif kind == "driver_cleared":
            self._pending_driver = None
        elif kind == "launch":
            self._latest_launch = data

    async def _broadcast(self, message: dict) -> None:
        if not self._clients:
            return
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    def broadcast_soon(self, type_: str, payload: Any = None) -> None:
        """Emit an event from async/HTTP code (already on the loop)."""
        message = self._to_message(type_, payload)
        self._remember(message)
        self._queue.put_nowait(message)

    # -- client registration ----------------------------------------------

    async def connect(self, ws: Any) -> None:
        """Register a client and send it a full snapshot of current state."""
        self._clients.add(ws)
        await ws.send_json(
            {
                "type": "snapshot",
                "data": {
                    "status": self._latest_status,
                    "logs": list(self._logs),
                    "driver_request": self._pending_driver,
                    "launch": self._latest_launch,
                },
            }
        )

    def disconnect(self, ws: Any) -> None:
        self._clients.discard(ws)

    # -- read accessors (for the tray / health checks) --------------------

    @property
    def latest_status(self) -> dict | None:
        return self._latest_status
