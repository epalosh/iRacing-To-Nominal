"""Load configuration from config.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


def _clean(value: str | None) -> str | None:
    """Treat empty/placeholder strings as 'not set'."""
    if value is None:
        return None
    value = value.strip()
    if not value or value == "YOUR_NOMINAL_TOKEN":
        return None
    return value


@dataclass
class NominalCfg:
    token: str
    base_url: str | None = None
    workspace_rid: str | None = None
    dataset_rid: str | None = None
    dataset_name: str = "iRacing Telemetry"
    asset_rid: str | None = None


@dataclass
class StreamCfg:
    numeric_only: bool = True
    batch_size: int = 50_000
    max_wait_seconds: float = 1.0
    # Serialization for the write stream: "json" (default), "protobuf"/"experimental"
    # (require the nominal[protos] extra), or "rust_experimental".
    data_format: str = "json"
    # -- channel control (which telemetry actually streams) ----------------
    # Named bundle of categories: "essentials" | "race_analysis" | "full" | "custom".
    profile: str = "essentials"
    # Per-category on/off overrides over the profile defaults, e.g. {"tires": true}.
    categories: dict[str, bool] = field(default_factory=dict)
    # Explicit allow/deny globs (fnmatch) on fully-expanded channel names; deny
    # wins over allow, both win over the category gate. Used mainly with "custom".
    allow: list[str] = field(default_factory=list)
    deny: list[str] = field(default_factory=list)
    # Raw per-opponent CarIdx* expansion. Only honored when the opponents category
    # is on; "full" implies it. Off = stable player-relative gaps instead.
    expand_opponents: bool = False

    def build_selector(self):
        """Resolve this config into a ChannelSelector (imported lazily to keep
        config.py free of heavier deps)."""
        from .channel_profiles import ChannelSelector

        return ChannelSelector.resolve(
            self.profile,
            categories=self.categories,
            allow=self.allow,
            deny=self.deny,
            expand_opponents=self.expand_opponents,
        )


@dataclass
class SessionCfg:
    driver_prompt_timeout: float = 180.0
    default_driver: str = "Unknown Driver"


@dataclass
class VideoCfg:
    # Master switch. When false, no video resource is created and no pipeline runs.
    enabled: bool = False
    # Source kind: "display" (screen capture), "camera", "rtsp", "udp_rtp".
    source: str = "display"
    monitor_index: int = 0
    camera_index: int = 0
    # For rtsp/udp_rtp sources.
    url: str = ""
    port: int = 5000
    # Encoding (applied to raw sources like display/camera).
    resolution: str = "1280x720"
    fps: int = 30
    bitrate_kbps: int = 6000
    codec: str = "H264"
    overlay: bool = False
    # Persistent video resource: empty = auto-create (named video_name) and cache
    # its RID in connection_state.json so later launches reuse it.
    video_rid: str | None = None
    video_name: str = "iRacing Screen Capture"
    # Data-scope / ref name the video is attached to each run under.
    ref_name: str = "screen"
    # Tier-B escape hatch: a full GStreamer bin ending in a parser (e.g. for a
    # GPU-resident DXGI->NVENC path). When set, it overrides source/encoder and
    # is passed through verbatim via Src.custom(...).
    custom_pipeline: str = ""
    # Seconds to wait for the worker subprocess to exit on stop before killing it.
    stop_grace_seconds: float = 5.0


@dataclass
class LaunchPreset:
    name: str
    car: str = ""
    track: str = ""
    # Track layout/config (e.g. "Full Course", "Short"); substituted as {config}
    # in the recipe and used to pick the layout in the Test Drive flow.
    config: str = ""
    # Car name AS RECORDED IN TELEMETRY (e.g. iRacing's in-sim "Mazda MX-5 Cup"),
    # used to match lap events on the leaderboard. Defaults to `car` when unset.
    # Kept separate because `car` is the Test-Drive search term, which must stay
    # specific enough to return a single result (e.g. "Global Mazda MX-5 Cup").
    car_match: str = ""
    # Track name AS RECORDED IN TELEMETRY (TrackDisplayName), used to match laps on
    # the leaderboard. Defaults to `track` when unset. Kept separate because `track`
    # is the Test-Drive SEARCH term (must match the searchable UI name), which can
    # differ from the in-sim name — e.g. Tsukuba's "2000 Full" layout is searched as
    # "Tsukuba Circuit" but records in telemetry as "Tsukuba Circuit 2k Full".
    track_match: str = ""
    flow: str = "test_drive"
    # Optional JSON recipe file overriding the built-in step sequence (for
    # on-machine calibration without code edits).
    recipe_file: str | None = None


@dataclass
class LaunchCfg:
    # Master switch for the one-click launch buttons.
    enabled: bool = False
    # Path to the iRacing UI executable (started if not already running).
    iracing_ui_path: str = r"C:\Program Files (x86)\iRacing\ui\iRacingUI.exe"
    # Seconds to wait for the UI window to appear after launching it.
    ready_timeout: float = 90.0
    # Default per-step pause and template-match confidence for recipes.
    step_pause: float = 1.0
    match_confidence: float = 0.85
    # Resolution the recipe coordinates were calibrated at ("WxH"). Clicks are
    # scaled from this to the live screen, so recipes survive a monitor change. A
    # recipe file may override it with its own "base_resolution" field.
    base_resolution: str = "1920x1080"
    presets: list[LaunchPreset] = field(default_factory=list)


@dataclass
class LapsCfg:
    """Controls turning valid laps into their own Nominal runs.

    Every completed lap is always written as a timeline **event** on the session
    run regardless of these settings; these gate which laps additionally become a
    standalone **lap run** (a time-slice of the session run) that the leaderboard
    ranks and opens. A lap is valid only if it clears every enabled check below.
    """

    enabled: bool = True
    # Reject laps faster than this (seconds) as telemetry glitches / teleports.
    min_lap_time_s: float = 10.0
    # Max incident points allowed to accrue during the lap (0 = perfectly clean).
    max_incidents: int = 0
    # Invalidate a lap if the car went off-track (PlayerTrackSurface == OffTrack).
    require_clean_surface: bool = True
    # Invalidate laps that touch pit road (in-/out-laps).
    exclude_pit_laps: bool = True


@dataclass
class EventCfg:
    """Real-world event/session metadata stamped onto every recorded lap event.

    Purely descriptive tags (e.g. a hardware-test event and its session) added as
    properties to each lap's timeline event so laps can be grouped/filtered in
    Nominal by the real session they were driven in. Change these per event/session;
    a blank value is omitted from the event properties entirely.
    """

    name: str = ""
    session: str = ""
    outing: str = ""


@dataclass
class WorkbookCfg:
    # RID of a "Lap Analysis" workbook template built once in the Nominal UI.
    # When set, clicking a leaderboard lap instantiates this template against the
    # lap's run and opens it. Empty = fall back to opening the run page directly.
    template_rid: str | None = None
    # Whether to focus the opened workbook on the lap's time window via URL params
    # (best-effort; the exact param names are confirmed during verification).
    focus_on_lap: bool = True


@dataclass
class LapStoreCfg:
    """Optional shared cloud leaderboard index (Supabase / Postgres).

    When enabled, each valid lap is mirrored into a hosted table so leaderboards are
    fast, merge across rigs, and can feed a public website. Nominal stays the source
    of truth; this is just the ranked index. ``enabled`` is gated on having both a URL
    and a key (see :func:`load_config`), so shipping the section with blank keys is a
    safe no-op that leaves the Nominal-native leaderboard in place.
    """

    enabled: bool = False
    url: str = ""
    # Service-role key (full write, bypasses RLS). Rigs only — never the public site.
    write_key: str = ""
    # Anon/public key (read-only under RLS). Reads fall back to write_key when blank.
    read_key: str = ""
    table: str = "laps"
    facets_view: str = "lap_facets"
    timeout_s: float = 10.0


@dataclass
class Config:
    nominal: NominalCfg
    stream: StreamCfg
    session: SessionCfg
    video: VideoCfg
    workbook: WorkbookCfg
    laps: LapsCfg
    launch: LaunchCfg
    lapstore: LapStoreCfg = field(default_factory=LapStoreCfg)
    event: EventCfg = field(default_factory=EventCfg)


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"Config not found at {path}. Copy config.example.toml to config.toml "
            "and fill in your Nominal token."
        )
    data = tomllib.loads(path.read_text(encoding="utf-8"))

    n = data.get("nominal", {})
    token = _clean(n.get("token"))
    if not token:
        raise ValueError(
            "nominal.token is missing in config.toml. Set an API token "
            "(or run `python -m nominal auth set-token` and paste it here)."
        )
    nominal = NominalCfg(
        token=token,
        base_url=_clean(n.get("base_url")),
        workspace_rid=_clean(n.get("workspace_rid")),
        # Accept the new dataset_* keys, falling back to the old connection_* keys.
        dataset_rid=_clean(n.get("dataset_rid") or n.get("connection_rid")),
        dataset_name=n.get("dataset_name") or n.get("connection_name") or "iRacing Telemetry",
        asset_rid=_clean(n.get("asset_rid")),
    )

    s = data.get("stream", {})
    # Back-compat: the old expand_car_arrays key maps to expand_opponents.
    expand_opponents = bool(s.get("expand_opponents", s.get("expand_car_arrays", False)))
    cats = s.get("categories", {}) or {}
    stream = StreamCfg(
        numeric_only=s.get("numeric_only", True),
        batch_size=s.get("batch_size", 50_000),
        max_wait_seconds=s.get("max_wait_seconds", 1.0),
        data_format=s.get("data_format") or "json",
        profile=(s.get("profile") or "essentials").strip().lower(),
        categories={str(k): bool(v) for k, v in cats.items()},
        allow=[str(x) for x in (s.get("allow") or [])],
        deny=[str(x) for x in (s.get("deny") or [])],
        expand_opponents=expand_opponents,
    )

    ss = data.get("session", {})
    session = SessionCfg(
        driver_prompt_timeout=float(ss.get("driver_prompt_timeout", 180)),
        default_driver=ss.get("default_driver", "Unknown Driver"),
    )

    v = data.get("video", {})
    video = VideoCfg(
        enabled=bool(v.get("enabled", False)),
        source=(v.get("source") or "display").strip().lower(),
        monitor_index=int(v.get("monitor_index", 0)),
        camera_index=int(v.get("camera_index", 0)),
        url=_clean(v.get("url")) or "",
        port=int(v.get("port", 5000)),
        resolution=(v.get("resolution") or "1280x720").strip(),
        fps=int(v.get("fps", 30)),
        bitrate_kbps=int(v.get("bitrate_kbps", 6000)),
        codec=(v.get("codec") or "H264").strip().upper(),
        overlay=bool(v.get("overlay", False)),
        video_rid=_clean(v.get("video_rid")),
        video_name=v.get("video_name") or "iRacing Screen Capture",
        ref_name=(v.get("ref_name") or "screen").strip(),
        custom_pipeline=(v.get("custom_pipeline") or "").strip(),
        stop_grace_seconds=float(v.get("stop_grace_seconds", 5.0)),
    )

    w = data.get("workbook", {})
    workbook = WorkbookCfg(
        template_rid=_clean(w.get("template_rid")),
        focus_on_lap=bool(w.get("focus_on_lap", True)),
    )

    lp = data.get("laps", {})
    laps = LapsCfg(
        enabled=bool(lp.get("enabled", True)),
        min_lap_time_s=float(lp.get("min_lap_time_s", 10.0)),
        max_incidents=int(lp.get("max_incidents", 0)),
        require_clean_surface=bool(lp.get("require_clean_surface", True)),
        exclude_pit_laps=bool(lp.get("exclude_pit_laps", True)),
    )

    lc = data.get("launch", {})
    presets = [
        LaunchPreset(
            name=p.get("name") or f"{p.get('car', '?')} · {p.get('track', '?')}",
            car=p.get("car", ""),
            track=p.get("track", ""),
            config=p.get("config", ""),
            car_match=p.get("car_match", ""),
            track_match=p.get("track_match", ""),
            flow=(p.get("flow") or "test_drive").strip(),
            recipe_file=_clean(p.get("recipe_file")),
        )
        for p in (lc.get("preset") or [])
    ]
    launch = LaunchCfg(
        enabled=bool(lc.get("enabled", False)),
        iracing_ui_path=lc.get("iracing_ui_path")
        or r"C:\Program Files (x86)\iRacing\ui\iRacingUI.exe",
        ready_timeout=float(lc.get("ready_timeout", 90.0)),
        step_pause=float(lc.get("step_pause", 1.0)),
        match_confidence=float(lc.get("match_confidence", 0.85)),
        base_resolution=(lc.get("base_resolution") or "1920x1080").strip(),
        presets=presets,
    )

    ev = data.get("event", {})
    event = EventCfg(
        name=(ev.get("name") or "").strip(),
        session=(ev.get("session") or "").strip(),
        outing=(ev.get("outing") or "").strip(),
    )

    ls = data.get("lapstore", {})
    ls_url = _clean(ls.get("url")) or ""
    ls_write = _clean(ls.get("write_key")) or ""
    ls_read = _clean(ls.get("read_key")) or ""
    lapstore = LapStoreCfg(
        # Only truly enabled with a URL and at least one key, so the section can ship
        # with blank keys as a safe no-op (leaderboard stays Nominal-native).
        enabled=bool(ls.get("enabled", False)) and bool(ls_url) and bool(ls_write or ls_read),
        url=ls_url,
        write_key=ls_write,
        read_key=ls_read,
        table=ls.get("table") or "laps",
        facets_view=ls.get("facets_view") or "lap_facets",
        timeout_s=float(ls.get("timeout_s", 10.0)),
    )

    return Config(
        nominal=nominal,
        stream=stream,
        session=session,
        video=video,
        workbook=workbook,
        laps=laps,
        launch=launch,
        lapstore=lapstore,
        event=event,
    )
