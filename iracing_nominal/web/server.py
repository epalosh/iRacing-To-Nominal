"""FastAPI application: REST + WebSocket control surface for the engine.

``create_app`` wires the telemetry engine, the :class:`EventBus`, and the blocking
Nominal/launch helpers behind a small HTTP API and a single WebSocket. The engine
runs in a background thread started by the app's lifespan; every browser action is
a request here, and every live update arrives over ``/ws``.

Blocking calls (leaderboard queries, workbook creation, the iRacing launcher) are
handled by **sync** (``def``) routes, which FastAPI runs in a worker threadpool so
they never stall the event loop.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException


class SPAStaticFiles(StaticFiles):
    """StaticFiles that falls back to index.html for unknown paths, so client-side
    routes (e.g. /leaderboards) deep-link correctly. Real files are still served
    as-is; only missing paths become the SPA shell. API/WS routes are registered
    first, so they are never shadowed by this fallback.

    Note: Starlette's StaticFiles *raises* HTTPException(404) for a missing path
    (it does not return a 404 response), so the fallback is done in an except."""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise

from ..channel_profiles import CATEGORY_NAMES, PROFILES, ChannelSelector, profile_name_for
from ..config import Config
from ..engine import TelemetryEngine
from ..leaderboard import Leaderboard, LapRecord
from ..roster import Roster
from .events import EventBus

log = logging.getLogger(__name__)


# -- request/response models ----------------------------------------------


class ChannelsUpdate(BaseModel):
    enabled: list[str] = Field(default_factory=list)
    allow: list[str] = Field(default_factory=list)
    deny: list[str] = Field(default_factory=list)
    expand_opponents: bool = False


class DriverAnswer(BaseModel):
    name: str = ""


class EventUpdate(BaseModel):
    # All optional so the UI can PATCH one field; None leaves that field as-is.
    name: str | None = None
    session: str | None = None
    outing: str | None = None


class LaunchRequest(BaseModel):
    name: str


class LapRecordModel(BaseModel):
    rank: int = 0
    driver: str = ""
    track: str = ""
    track_config: str = ""
    car: str = ""
    lap_time_s: float = 0.0
    lap: int = 0
    run_rid: str = ""
    run_url: str = ""
    event_rid: str = ""
    start_ns: int = 0
    duration_ns: int = 0
    is_session_best: bool = False
    is_personal_best: bool = False
    workbook_url: str = ""


def _selector_state(sel: ChannelSelector) -> dict:
    state = sel.to_state()
    state["profile"] = profile_name_for(sel.enabled, sel.expand_opponents)
    return state


def _lap_to_dict(r: LapRecord) -> dict:
    return {
        "rank": r.rank,
        "driver": r.driver,
        "track": r.track,
        "track_config": r.track_config,
        "car": r.car,
        "lap_time_s": r.lap_time_s,
        "lap_time_str": r.lap_time_str,
        "lap": r.lap,
        "run_rid": r.run_rid,
        "run_url": r.run_url,
        "event_rid": r.event_rid,
        "start_ns": r.start_ns,
        "duration_ns": r.duration_ns,
        "is_session_best": r.is_session_best,
        "is_personal_best": r.is_personal_best,
        "workbook_url": r.workbook_url,
    }


def create_app(
    cfg: Config,
    roster: Roster,
    *,
    state_path: Path | None = None,
    config_path: Path | None = None,
    dist_dir: Path | None = None,
    app_name: str = "iRacing → Nominal",
) -> FastAPI:
    bus = EventBus()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        bus.bind_loop(asyncio.get_running_loop())
        broadcaster = asyncio.create_task(bus.run_broadcaster())

        engine = TelemetryEngine(
            cfg, roster, bus.emit, state_path=state_path, config_path=config_path
        )
        app.state.engine = engine
        thread = threading.Thread(target=engine.run, name="telemetry-engine", daemon=True)
        thread.start()

        try:
            yield
        finally:
            engine.stop()
            thread.join(timeout=8.0)
            broadcaster.cancel()

    app = FastAPI(title=app_name, lifespan=lifespan)
    app.state.cfg = cfg
    app.state.bus = bus
    app.state.app_name = app_name
    # Blocking Nominal/launch helpers, created lazily on first use (each opens a
    # NominalClient). A lock guards the one-time construction across threadpool threads.
    app.state.services = {}
    app.state.services_lock = threading.Lock()
    # Cancel signal for the in-flight one-click launch (one at a time). Set by
    # /api/launch/cancel; polled by the launcher between steps.
    app.state.launch_cancel = None

    # -- live channel ------------------------------------------------------

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.accept()
        await bus.connect(websocket)
        try:
            while True:
                # We don't expect inbound messages, but keep the socket draining
                # so close frames are processed promptly.
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            bus.disconnect(websocket)

    # -- bootstrap + status ------------------------------------------------

    @app.get("/api/bootstrap")
    async def bootstrap() -> dict:
        engine: TelemetryEngine = app.state.engine
        launch_cfg = cfg.launch
        return {
            "app_name": app_name,
            "categories": list(CATEGORY_NAMES),
            "profiles": {name: sorted(cats) for name, cats in PROFILES.items()},
            "selector": _selector_state(engine.current_selector()),
            # Known drivers (most-recent first) — powers the driver autocomplete.
            "drivers": roster.names,
            # Event/session tags stamped on lap events (UI-editable, hot-reloaded).
            "event": engine.current_event(),
            "launch": {
                "enabled": bool(launch_cfg.enabled),
                "presets": [
                    {
                        "name": p.name,
                        "car": p.car,
                        "track": p.track,
                        "config": p.config,
                        "car_match": p.car_match,
                        "track_match": p.track_match,
                    }
                    for p in launch_cfg.presets
                ],
            },
            "workbook_enabled": bool(cfg.workbook.template_rid),
        }

    @app.get("/api/status")
    async def status() -> dict:
        return {"status": bus.latest_status}

    # -- channels ----------------------------------------------------------

    @app.get("/api/channels")
    async def get_channels() -> dict:
        engine: TelemetryEngine = app.state.engine
        return _selector_state(engine.current_selector())

    @app.post("/api/channels")
    async def set_channels(update: ChannelsUpdate) -> dict:
        engine: TelemetryEngine = app.state.engine
        enabled = {c for c in update.enabled if c in CATEGORY_NAMES}
        selector = ChannelSelector(
            enabled=enabled,
            allow=list(update.allow),
            deny=list(update.deny),
            expand_opponents=update.expand_opponents and "opponents" in enabled,
        )
        engine.apply_channel_selector(selector)
        return _selector_state(selector)

    # -- driver prompt -----------------------------------------------------

    @app.post("/api/driver")
    async def answer_driver(answer: DriverAnswer) -> dict:
        engine: TelemetryEngine = app.state.engine
        engine.provide_driver(answer.name)
        bus.broadcast_soon("driver_cleared")
        return {"ok": True}

    @app.post("/api/driver/rename")
    async def rename_driver(answer: DriverAnswer) -> dict:
        """Hot-swap the driver on the LIVE run (UI dropdown changed mid-session).
        No-op (changed=False) when no run is active — the UI still keeps the name
        locally for the next session."""
        engine: TelemetryEngine = app.state.engine
        changed = bool(engine.rename_driver(answer.name))
        if changed:
            bus.broadcast_soon("log", f"Driver reassigned to {answer.name} for the live run.")
        return {"ok": True, "changed": changed}

    @app.post("/api/driver/remember")
    async def remember_driver(answer: DriverAnswer) -> dict:
        """Persist a driver to the roster straight from the UI — no live session or
        valid lap required. Used when a name is picked/added so it's remembered for
        future sessions. remember() dedupes and moves the name to the front."""
        name = (answer.name or "").strip()
        if name:
            roster.remember(name)
        return {"ok": True}

    # -- event/session tags ------------------------------------------------

    @app.post("/api/event")
    async def set_event(update: EventUpdate) -> dict:
        """Hot-swap the event/session tags stamped on future lap events. Applies
        immediately (the writer reads them live on the next lap) and is persisted so
        it survives a restart. Works whether or not a run is currently active."""
        engine: TelemetryEngine = app.state.engine
        current = engine.set_event(update.name, update.session, update.outing)
        return {"ok": True, **current}

    # -- leaderboards (blocking -> threadpool) -----------------------------

    def _leaderboard():
        """The leaderboard read source: the shared cloud lapstore when configured,
        else the Nominal-native search. Both expose query()/facets() identically."""
        with app.state.services_lock:
            lb = app.state.services.get("leaderboard")
            if lb is None:
                if cfg.lapstore.enabled:
                    from ..lapstore import LapStore

                    lb = LapStore.from_config(cfg)
                    log.info("Leaderboard reads served from cloud lapstore")
                else:
                    lb = Leaderboard.from_config(cfg)
                app.state.services["leaderboard"] = lb
            return lb

    @app.get("/api/leaderboard")
    def leaderboard(
        track: str | None = None,
        car: str | None = None,
        track_config: str | None = None,
        best_per_driver: bool = True,
        limit: int = 100,
    ) -> dict:
        try:
            records = _leaderboard().query(
                track=track,
                car=car,
                track_config=track_config,
                best_per_driver=best_per_driver,
                limit=limit,
            )
            return {"records": [_lap_to_dict(r) for r in records]}
        except Exception as exc:
            log.exception("Leaderboard query failed")
            return JSONResponse({"error": str(exc)}, status_code=502)

    @app.get("/api/leaderboard/facets")
    def leaderboard_facets() -> dict:
        try:
            return _leaderboard().facets()
        except Exception as exc:
            log.exception("Leaderboard facets failed")
            return JSONResponse({"error": str(exc)}, status_code=502)

    @app.post("/api/leaderboard/open")
    def open_lap(record: LapRecordModel) -> dict:
        from ..workbooks import WorkbookManager

        with app.state.services_lock:
            wb = app.state.services.get("workbook")
            if wb is None:
                wb = WorkbookManager(cfg, state_path=state_path)
                app.state.services["workbook"] = wb
        try:
            url = wb.open_lap(LapRecord(**record.model_dump()))
        except Exception as exc:
            log.exception("Workbook open failed")
            return JSONResponse({"error": str(exc)}, status_code=502)
        if not url:
            return JSONResponse(
                {
                    "error": "No workbook template configured and no run link for this "
                    "lap. Set [workbook].template_rid to enable click-to-workbook."
                },
                status_code=422,
            )
        return {"url": url}

    # -- one-click launch (long-running -> background thread) --------------

    @app.get("/api/launch/presets")
    async def launch_presets() -> dict:
        return {
            "enabled": bool(cfg.launch.enabled),
            "presets": [
                {"name": p.name, "car": p.car, "track": p.track, "config": p.config}
                for p in cfg.launch.presets
            ],
        }

    @app.post("/api/launch")
    async def launch(req: LaunchRequest) -> JSONResponse:
        if not cfg.launch.enabled:
            return JSONResponse(
                {"error": "One-click launch is disabled. Set [launch].enabled = true."},
                status_code=409,
            )
        preset = next((p for p in cfg.launch.presets if p.name == req.name), None)
        if preset is None:
            return JSONResponse({"error": f"Unknown preset: {req.name}"}, status_code=404)

        cancel = threading.Event()
        app.state.launch_cancel = cancel

        def _run() -> None:
            from ..launcher import Launcher

            assets_dir = (config_path.parent / "assets") if config_path else None
            launcher = Launcher(
                cfg,
                assets_dir=assets_dir,
                on_event=lambda m: bus.emit("log", m),
                on_progress=lambda p: bus.emit("launch", {"preset": preset.name, **p}),
            )
            bus.emit("log", f"Launching: {preset.name}…")
            bus.emit(
                "launch",
                {"phase": "requested", "message": f"Launching {preset.name}…", "preset": preset.name},
            )
            result = launcher.launch(preset, is_cancelled=cancel.is_set)
            bus.emit("log", ("✓ " if result.ok else "✗ ") + result.message)

        threading.Thread(target=_run, name="iracing-launch", daemon=True).start()
        return JSONResponse({"started": True}, status_code=202)

    @app.post("/api/launch/cancel")
    async def cancel_launch() -> dict:
        cancel = getattr(app.state, "launch_cancel", None)
        if cancel is not None:
            cancel.set()
        # Tell clients immediately; the launcher also emits "cancelled" when it
        # notices, but the click path may be mid-sleep for up to a step.
        bus.broadcast_soon("launch", {"phase": "cancelled", "message": "Launch cancelled.", "ok": False})
        bus.broadcast_soon("log", "Launch cancelled by user.")
        return {"ok": True}

    # -- static front end (built React bundle) -----------------------------
    # Registered last so it never shadows the API/WS routes above.
    if dist_dir and dist_dir.is_dir():
        app.mount("/", SPAStaticFiles(directory=str(dist_dir), html=True), name="dist")
    else:
        @app.get("/")
        async def missing_build() -> JSONResponse:
            return JSONResponse(
                {
                    "error": "Front-end build not found.",
                    "expected": str(dist_dir) if dist_dir else None,
                    "hint": "Run `npm install && npm run build` in web/frontend, "
                    "or `npm run dev` for a hot-reloading dev server on :5173.",
                },
                status_code=503,
            )

    return app
