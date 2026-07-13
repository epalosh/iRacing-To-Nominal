"""Cross-run leaderboards, built Nominal-native from lap runs.

Every completed lap is written as its own Nominal **run** (see
:meth:`~iracing_nominal.nominal_writer.NominalWriter.create_lap_run`) carrying
``lap_time_s``, ``driver``, ``track``, ``track_config``, ``car``, a ``valid`` flag
and a back-pointer to its session run. A leaderboard is therefore just a filtered
``search_runs`` (``kind == "lap"`` **and** ``valid == "true"``) ranked client-side
by ``lap_time_s`` — no separate database. Because each row *is* a lap run that
bounds the lap exactly, clicking it opens a workbook straight onto that lap.
(Invalid laps are still recorded as runs so the full dataset lives in Nominal, but
the ``valid`` filter keeps them off the board.)

For a shared / public leaderboard across multiple rigs, the same ranked records can
instead be served from a cloud index — see :mod:`iracing_nominal.lapstore`, which
mirrors valid laps into Postgres and reuses :func:`rank_laps` for identical ordering.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterable, Sequence

from nominal.core import NominalClient

from .config import Config

log = logging.getLogger(__name__)

# Marker property set on every lap event; filters search to laps only.
_LAP_KIND = "lap"


@dataclass(frozen=True)
class LapRecord:
    """One ranked lap on a leaderboard."""

    rank: int
    driver: str
    track: str
    track_config: str
    car: str
    lap_time_s: float
    lap: int
    run_rid: str
    run_url: str
    event_rid: str
    start_ns: int
    duration_ns: int
    is_session_best: bool
    is_personal_best: bool = False
    # URL of a Nominal workbook created for this lap's run, or "" if none exists yet.
    workbook_url: str = ""

    @property
    def lap_time_str(self) -> str:
        from .util import fmt_laptime

        return fmt_laptime(self.lap_time_s)


def _client_from_config(cfg: Config) -> NominalClient:
    kwargs = {}
    if cfg.nominal.base_url:
        kwargs["base_url"] = cfg.nominal.base_url
    if cfg.nominal.workspace_rid:
        kwargs["workspace_rid"] = cfg.nominal.workspace_rid
    return NominalClient.from_token(cfg.nominal.token, **kwargs)


def _f(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class Leaderboard:
    """Read-only view over lap events. Safe to call from a worker thread."""

    def __init__(self, client: NominalClient) -> None:
        self.client = client

    @classmethod
    def from_config(cls, cfg: Config) -> "Leaderboard":
        return cls(_client_from_config(cfg))

    # -- core query --------------------------------------------------------

    def _search(
        self,
        *,
        track: str | None = None,
        track_config: str | None = None,
        car: str | None = None,
        driver: str | None = None,
    ) -> Sequence:
        # Exact-match properties (all must be present on the run). Only include
        # filters the caller actually set; always restrict to lap runs. Every lap
        # (valid or not) is now its own run, so the leaderboard must also require
        # valid=="true" to keep penalized/invalid laps off the board.
        props = {"kind": _LAP_KIND, "valid": "true"}
        if track:
            props["track"] = track
        if track_config:
            props["track_config"] = track_config
        if car:
            props["car"] = car
        if driver:
            props["driver"] = driver
        try:
            return self.client.search_runs(properties=props)
        except Exception:
            log.exception("Leaderboard search_runs failed")
            return []

    def _to_records(self, runs: Iterable) -> list[LapRecord]:
        records: list[LapRecord] = []
        for run in runs:
            p = dict(getattr(run, "properties", {}) or {})
            if p.get("kind") != _LAP_KIND:
                continue
            # Invalid laps are runs too now, but never leaderboard entries.
            if p.get("valid") != "true":
                continue
            start_ns = int(getattr(run, "start", 0) or 0)
            end = getattr(run, "end", None)
            duration_ns = int(end) - start_ns if end else 0
            lap_time = _f(p.get("lap_time_s"))
            if lap_time <= 0:
                # Fall back to the run's own duration if the property is missing.
                lap_time = duration_ns / 1e9
            if lap_time <= 0:
                continue
            records.append(
                LapRecord(
                    rank=0,
                    driver=p.get("driver", "Unknown"),
                    track=p.get("track", ""),
                    track_config=p.get("track_config", ""),
                    car=p.get("car", ""),
                    lap_time_s=lap_time,
                    lap=int(_f(p.get("lap"))),
                    # The lap run itself — clicking it opens a workbook on this run.
                    run_rid=getattr(run, "rid", ""),
                    run_url=getattr(run, "nominal_url", "") or "",
                    event_rid="",
                    start_ns=start_ns,
                    duration_ns=max(0, duration_ns),
                    is_session_best=str(p.get("is_session_best", "")).lower() == "true",
                )
            )
        return records

    def query(
        self,
        *,
        track: str | None = None,
        track_config: str | None = None,
        car: str | None = None,
        driver: str | None = None,
        limit: int = 50,
        best_per_driver: bool = False,
    ) -> list[LapRecord]:
        """Return laps matching the filters, fastest first.

        ``best_per_driver`` collapses to each driver's single fastest lap (a
        classic leaderboard). Personal-best is derived here (a driver's fastest
        lap in the result set), so it never goes stale.
        """
        records = self._to_records(self._search(
            track=track, track_config=track_config, car=car, driver=driver
        ))
        return rank_laps(records, limit=limit, best_per_driver=best_per_driver)

    def all_records(self) -> list[LapRecord]:
        """Every recorded lap as unranked records (for facets and backfill)."""
        return self._to_records(self._search())

    # -- facets (for filter dropdowns) ------------------------------------

    def facets(self) -> dict[str, list[str]]:
        """Distinct tracks / cars / configs across all recorded laps."""
        records = self.all_records()
        tracks = sorted({r.track for r in records if r.track})
        cars = sorted({r.car for r in records if r.car})
        configs = sorted({r.track_config for r in records if r.track_config})
        return {"tracks": tracks, "cars": cars, "configs": configs}


def _with_rank(r: LapRecord, rank: int) -> LapRecord:
    return LapRecord(**{**r.__dict__, "rank": rank})


def _with_pb(r: LapRecord) -> LapRecord:
    return LapRecord(**{**r.__dict__, "is_personal_best": True})


def rank_laps(
    records: list[LapRecord],
    *,
    limit: int = 50,
    best_per_driver: bool = False,
) -> list[LapRecord]:
    """Sort fastest-first, PB-flag, optionally collapse per driver, then rank + limit.

    Shared by the Nominal-native :class:`Leaderboard` and the cloud
    :class:`~iracing_nominal.lapstore.LapStore` so a board ranks identically no matter
    where its rows came from. ``best_per_driver`` keeps each driver's single fastest
    lap; personal-best is each driver's fastest lap in the input set, so it never goes
    stale.
    """
    records = sorted(records, key=lambda r: r.lap_time_s)

    # Mark each driver's fastest lap in this result set as their PB.
    best_seen: set[str] = set()
    pb_flagged: list[LapRecord] = []
    for r in records:
        is_pb = r.driver not in best_seen
        if is_pb:
            best_seen.add(r.driver)
        pb_flagged.append(_with_pb(r) if is_pb else r)

    if best_per_driver:
        seen: set[str] = set()
        collapsed: list[LapRecord] = []
        for r in pb_flagged:
            if r.driver in seen:
                continue
            seen.add(r.driver)
            collapsed.append(r)
        pb_flagged = collapsed

    # Assign ranks after any collapse, honoring the limit.
    return [_with_rank(r, i + 1) for i, r in enumerate(pb_flagged[: max(0, limit)])]
