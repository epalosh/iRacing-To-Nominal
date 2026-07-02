"""Shared cloud leaderboard index (Supabase / PostgREST).

Nominal stays the source of truth for telemetry, video and replay; this module
mirrors each **valid lap** into a hosted Postgres table so leaderboards can be read
fast, merged across rigs, and served to a public website — none of which a per-rig
``search_runs`` can do. Writes use a privileged *service-role* key held only on rigs;
reads use the public *anon* key under row-level security (see
``db/supabase_schema.sql``).

:class:`LapStore` is a drop-in for :class:`~iracing_nominal.leaderboard.Leaderboard`:
both expose ``query(...)`` and ``facets()`` returning identical shapes, so the web
API swaps between them on config alone. Ranking/dedup/PB logic is shared via
:func:`~iracing_nominal.leaderboard.rank_laps`, so a board ranks the same whether it
comes from Nominal or from here.

``httpx`` is imported at module load, so this module is only imported when the
``[lapstore]`` section is configured (keeping httpx an optional dependency).
"""

from __future__ import annotations

import logging

import httpx

from .config import Config
from .leaderboard import LapRecord, rank_laps

log = logging.getLogger(__name__)

# Backstop so a mis-filed (e.g. unfiltered) read can never pull the whole table.
# A single track+car+config board is far under this; a hit is logged in _select.
_MAX_ROWS = 10_000


def _f(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def row_from_lap_props(
    properties: dict,
    *,
    run_rid: str,
    run_url: str,
    start_ns: int,
    end_ns: int,
) -> dict:
    """Build a ``laps`` row from NominalWriter's lap-run properties + run identity.

    Centralizes the column mapping used by the live mirror path so the DB schema
    is described in exactly one place (alongside :func:`row_from_record`).
    """
    return {
        "run_rid": run_rid,
        "session_run_rid": properties.get("session_run_rid", "") or "",
        "driver": properties.get("driver", "Unknown") or "Unknown",
        "track": properties.get("track", "") or "",
        "track_config": properties.get("track_config", "") or "",
        "car": properties.get("car", "") or "",
        "lap_time_s": _f(properties.get("lap_time_s")),
        "lap_number": int(_f(properties.get("lap"))),
        "start_ns": int(start_ns or 0),
        "duration_ns": max(0, int(end_ns or 0) - int(start_ns or 0)),
        "run_url": run_url or "",
        "session_id": properties.get("session_id", "") or "",
        "is_session_best": str(properties.get("is_session_best", "")).lower() == "true",
        # NB: workbook_url is intentionally omitted — it's written only by
        # set_workbook_url(), so re-mirroring a lap never clobbers an existing
        # workbook (merge-duplicates only updates columns present in the payload).
    }


def row_from_record(r: LapRecord) -> dict:
    """Build a ``laps`` row from a ranked :class:`LapRecord` (used by backfill)."""
    return {
        "run_rid": r.run_rid,
        "session_run_rid": "",
        "driver": r.driver or "Unknown",
        "track": r.track or "",
        "track_config": r.track_config or "",
        "car": r.car or "",
        "lap_time_s": float(r.lap_time_s),
        "lap_number": int(r.lap),
        "start_ns": int(r.start_ns or 0),
        "duration_ns": int(r.duration_ns or 0),
        "run_url": r.run_url or "",
        "session_id": "",
        "is_session_best": bool(r.is_session_best),
    }


def _record_from_row(row: dict) -> LapRecord:
    return LapRecord(
        rank=0,
        driver=row.get("driver") or "Unknown",
        track=row.get("track") or "",
        track_config=row.get("track_config") or "",
        car=row.get("car") or "",
        lap_time_s=_f(row.get("lap_time_s")),
        lap=int(_f(row.get("lap_number"))),
        run_rid=row.get("run_rid") or "",
        run_url=row.get("run_url") or "",
        event_rid="",
        start_ns=int(_f(row.get("start_ns"))),
        duration_ns=int(_f(row.get("duration_ns"))),
        is_session_best=bool(row.get("is_session_best")),
        workbook_url=row.get("workbook_url") or "",
    )


class LapStore:
    """Cloud-backed leaderboard index. Drop-in for :class:`Leaderboard`."""

    def __init__(self, cfg: Config) -> None:
        lc = cfg.lapstore
        self._cfg_enabled = bool(lc.enabled)
        self._base = (lc.url.rstrip("/") + "/rest/v1") if lc.url else ""
        self._table = lc.table
        self._facets_view = lc.facets_view
        self._write_key = lc.write_key
        # Reads prefer the (public, read-only) anon key, falling back to the write
        # key when only that is configured (e.g. a rig that also serves the board).
        self._read_key = lc.read_key or lc.write_key
        self._timeout = lc.timeout_s
        # One pooled, keep-alive client per instance (lazily built). Reused across
        # every read and write so the TLS handshake to Supabase is paid once, not
        # per request — cold it is ~2s, pooled it is ~150ms. httpx.Client is
        # thread-safe, so the server threadpool and the writer thread can share one.
        self._client: httpx.Client | None = None

    @classmethod
    def from_config(cls, cfg: Config) -> "LapStore":
        return cls(cfg)

    def _conn(self) -> httpx.Client:
        """The shared, pooled HTTP client (built on first use)."""
        if self._client is None:
            self._client = httpx.Client(
                timeout=self._timeout,
                limits=httpx.Limits(max_keepalive_connections=8, keepalive_expiry=60.0),
            )
        return self._client

    def close(self) -> None:
        """Release the pooled connections (optional; process exit also frees them)."""
        if self._client is not None:
            self._client.close()
            self._client = None

    @property
    def can_read(self) -> bool:
        return bool(self._cfg_enabled and self._base and self._read_key)

    @property
    def can_write(self) -> bool:
        return bool(self._cfg_enabled and self._base and self._write_key)

    # -- headers -----------------------------------------------------------

    def _headers(self, key: str, extra: dict | None = None) -> dict:
        h = {"apikey": key, "Authorization": f"Bearer {key}"}
        if extra:
            h.update(extra)
        return h

    # -- writes (rig, privileged) -----------------------------------------

    def upsert_lap_row(self, row: dict) -> bool:
        """Idempotent UPSERT keyed on ``run_rid``. Best-effort: never raises.

        Returns True on success. On failure it only logs — Nominal still holds the
        lap, and ``scripts/backfill_lapstore.py`` can reconcile later.
        """
        if not self.can_write or not row.get("run_rid"):
            return False
        try:
            resp = self._conn().post(
                f"{self._base}/{self._table}",
                params={"on_conflict": "run_rid"},
                headers=self._headers(
                    self._write_key,
                    {
                        "Content-Type": "application/json",
                        # merge-duplicates => UPSERT; return=minimal => no body back.
                        "Prefer": "resolution=merge-duplicates,return=minimal",
                    },
                ),
                json=row,
            )
            resp.raise_for_status()
            return True
        except Exception:
            log.warning("Lapstore upsert failed for %s", row.get("run_rid"), exc_info=True)
            return False

    def set_workbook_url(self, run_rid: str, url: str) -> bool:
        """Record the Nominal workbook URL for a lap (PATCH by run_rid).

        The only writer of the ``workbook_url`` column, so the live mirror and
        reconcile paths never clobber it. Best-effort: logs and returns False on
        failure (the workbook still exists in Nominal regardless)."""
        if not self.can_write or not run_rid:
            return False
        try:
            resp = self._conn().patch(
                f"{self._base}/{self._table}",
                params={"run_rid": f"eq.{run_rid}"},
                headers=self._headers(
                    self._write_key,
                    {"Content-Type": "application/json", "Prefer": "return=minimal"},
                ),
                json={"workbook_url": url or ""},
            )
            resp.raise_for_status()
            return True
        except Exception:
            log.warning("Lapstore workbook_url update failed for %s", run_rid, exc_info=True)
            return False

    # -- reads (dashboard / public) ---------------------------------------

    def _select(self, resource: str, params: dict) -> list[dict]:
        merged = {"select": "*", "limit": str(_MAX_ROWS)}
        merged.update(params)
        resp = self._conn().get(
            f"{self._base}/{resource}",
            params=merged,
            headers=self._headers(self._read_key),
        )
        resp.raise_for_status()
        rows = resp.json()
        if isinstance(rows, list) and len(rows) >= _MAX_ROWS:
            log.warning(
                "Lapstore read of '%s' hit the %d-row cap; results may be truncated",
                resource, _MAX_ROWS,
            )
        return rows if isinstance(rows, list) else []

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

        Fetches the scoped rows (a single board is small) and feeds them through the
        shared :func:`rank_laps`, so PB-flagging, ``best_per_driver`` collapse and
        ranking are identical to the Nominal-native path.
        """
        if not self.can_read:
            return []
        params: dict[str, str] = {"order": "lap_time_s.asc"}
        if track:
            params["track"] = f"eq.{track}"
        if track_config:
            params["track_config"] = f"eq.{track_config}"
        if car:
            params["car"] = f"eq.{car}"
        if driver:
            params["driver"] = f"eq.{driver}"
        try:
            rows = self._select(self._table, params)
        except Exception:
            log.exception("Lapstore query failed")
            return []
        records = [_record_from_row(r) for r in rows]
        return rank_laps(records, limit=limit, best_per_driver=best_per_driver)

    def all_records(self) -> list[LapRecord]:
        """Every lap in the index as unranked records (for backfill / grouping)."""
        if not self.can_read:
            return []
        try:
            rows = self._select(self._table, {"order": "lap_time_s.asc"})
        except Exception:
            log.exception("Lapstore all_records failed")
            return []
        return [_record_from_row(r) for r in rows]

    def facets(self) -> dict[str, list[str]]:
        """Distinct tracks / cars / configs (read from the lap_facets view)."""
        empty = {"tracks": [], "cars": [], "configs": []}
        if not self.can_read:
            return empty
        try:
            rows = self._select(self._facets_view, {})
        except Exception:
            log.exception("Lapstore facets failed")
            return empty
        tracks = sorted({r.get("track") for r in rows if r.get("track")})
        cars = sorted({r.get("car") for r in rows if r.get("car")})
        configs = sorted({r.get("track_config") for r in rows if r.get("track_config")})
        return {"tracks": tracks, "cars": cars, "configs": configs}
