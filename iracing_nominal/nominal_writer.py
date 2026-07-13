"""Nominal streaming: one persistent dataset, one run per iRacing session.

Numeric telemetry is streamed into a **dataset** (the supported path —
`create_streaming_connection` is deprecated in favor of `create_dataset`).
Datasets are directly browsable in the Nominal UI; each iRacing session becomes
a run that references the dataset over its time window.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Mapping

from nominal.core import NominalClient
from nominal.core.event import EventType

from .config import Config
from .util import fmt_laptime, read_state, update_state

log = logging.getLogger(__name__)

RUN_DATASET_REF = "iracing"


class NominalWriter:
    """Wraps the Nominal client. One streaming **dataset** is created once and
    reused; runs are created/closed per session as time-window slices over it.
    """

    def __init__(self, cfg: Config, state_path: str | Path | None = None) -> None:
        self.cfg = cfg
        self.state_path = Path(state_path) if state_path else None
        kwargs = {}
        if cfg.nominal.base_url:
            kwargs["base_url"] = cfg.nominal.base_url
        if cfg.nominal.workspace_rid:
            kwargs["workspace_rid"] = cfg.nominal.workspace_rid
        self.client = NominalClient.from_token(cfg.nominal.token, **kwargs)

        # Optional shared cloud leaderboard index (Supabase/Postgres). When the
        # [lapstore] section is configured, each valid lap is mirrored here
        # (best-effort) so leaderboards are fast and merge across rigs. Imported
        # lazily so httpx stays an optional dependency.
        self._lapstore = None
        if cfg.lapstore.enabled:
            try:
                from .lapstore import LapStore

                self._lapstore = LapStore.from_config(cfg)
                log.info("Lapstore mirror enabled (%s)", cfg.lapstore.url)
            except Exception:
                log.exception("Could not initialize lapstore; leaderboard mirror disabled")

        self.dataset = None
        self.asset = None
        self.stream = None
        self.run = None
        # Set by the engine after video connects; only used to give lap runs a
        # video when there's no asset to carry the video data scope.
        self.live_video = None
        self._run_name = ""
        self._run_track = ""
        self._run_config = ""
        self._run_car = ""
        self._run_session_type = ""
        self._session_id = ""
        self._session_key = ""
        # Single worker so per-lap event + run creates never stall the read loop
        # and stay ordered. Drained on run end / close.
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nominal-write")
        self._jobs: list[Future] = []
        # Lazily-built workbook manager for auto-creating a Lap Analysis workbook
        # when a lap lands in a board's top-10 as the driver's new PB.
        self._workbooks = None

    @property
    def dataset_url(self) -> str:
        return getattr(self.dataset, "nominal_url", "") if self.dataset else ""

    # -- dataset / stream (persistent) ------------------------------------

    def _load_saved_rid(self) -> str | None:
        return read_state(self.state_path).get("dataset_rid")

    def _save_rid(self, rid: str) -> None:
        # Merge (not overwrite): connection_state.json is shared with the video
        # writer (video_rid) and the engine (event_name/event_session), so writing
        # the whole file here would clobber those keys.
        update_state(self.state_path, dataset_rid=rid)

    def connect(self):
        """Create or fetch the persistent streaming dataset and open the
        non-blocking write stream. Call once at startup.

        Reuse order: config.connection_rid (treated as a dataset rid) > saved
        state file > create new (persisting its rid so later launches reuse the
        same dataset). Channels are viewable by hierarchy using '.' tiers.
        """
        n = self.cfg.nominal

        # Optionally bind runs to an existing asset so each session shows up under
        # that asset. The asset is the SOURCE OF TRUTH for the dataset: we stream into
        # its own 'iracing' scope, so runs created on the asset resolve the telemetry.
        self.asset = None
        if n.asset_rid:
            try:
                self.asset = self.client.get_asset(n.asset_rid)
                log.info("Linking runs to asset %s", n.asset_rid)
            except Exception:
                log.warning("Asset %s unavailable; runs will not be asset-linked", n.asset_rid)
                self.asset = None

        self.dataset = None
        if self.asset is not None:
            try:
                self.dataset = self.asset.get_dataset(RUN_DATASET_REF)
                log.info("Using asset's '%s' dataset %s", RUN_DATASET_REF, self.dataset.rid)
            except Exception:
                log.info("Asset has no '%s' dataset scope yet; resolving/creating one", RUN_DATASET_REF)

        if self.dataset is None:
            rid = n.dataset_rid or self._load_saved_rid()
            if rid:
                try:
                    self.dataset = self.client.get_dataset(rid)
                    log.info("Reusing dataset %s", rid)
                except Exception:
                    log.warning("Saved dataset %s unavailable; creating a new one", rid)
                    self.dataset = None
            if self.dataset is None:
                self.dataset = self.client.create_dataset(
                    n.dataset_name, prefix_tree_delimiter="."
                )
                log.info("Created dataset %s (%s)", getattr(self.dataset, "rid", "?"), self.dataset_url)
                self._save_rid(self.dataset.rid)
            if self.asset is not None:
                self._ensure_asset_dataset_scope()

        self._open_stream()
        return self.dataset

    def _make_stream(self, dataset):
        """Build (but don't store) a write stream on ``dataset`` with the configured
        batching/format."""
        df = self.cfg.stream.data_format
        return dataset.get_write_stream(
            batch_size=self.cfg.stream.batch_size,
            max_wait=timedelta(seconds=self.cfg.stream.max_wait_seconds),
            data_format=(df if df and df != "json" else None),
        )

    def _open_stream(self) -> None:
        """(Re)open the non-blocking write stream on the current dataset."""
        self.stream = self._make_stream(self.dataset)
        log.info(
            "Write stream open (format=%s, max_wait=%ss)",
            self.cfg.stream.data_format, self.cfg.stream.max_wait_seconds,
        )

    def _ensure_asset_dataset_scope(self) -> None:
        """Guarantee the streaming dataset is in the asset's data scope under
        ``RUN_DATASET_REF``, so runs created on the asset actually surface telemetry.

        In asset mode ``start_run`` relies on the asset already scoping this dataset
        (it does NOT call ``run.add_dataset`` — only the standalone-run branch does).
        A brand-new asset (e.g. on a fresh endpoint) has no such scope, so its runs
        show no data even though the dataset is full. This self-links the dataset the
        same way the video writer self-links the video. Idempotent and best-effort:
        an already-correct scope is left alone; failures only log.
        """
        try:
            scopes = dict(self.asset.list_data_scopes())
        except Exception:
            log.exception("Could not read asset data scopes; run data may not surface")
            return
        # Already scoped under ANY ref? A pre-existing asset may carry the dataset
        # under a different ref (e.g. 'default'); adding a second 'iracing' ref for
        # the same dataset is redundant, so leave the asset untouched.
        for ref, ds in scopes.items():
            if getattr(ds, "rid", None) == self.dataset.rid:
                log.info("Dataset already scoped on asset under '%s'", ref)
                return
        try:
            self.asset.add_dataset(RUN_DATASET_REF, self.dataset)
            log.info(
                "Added dataset to asset %s under scope '%s'",
                self.asset.rid, RUN_DATASET_REF,
            )
        except Exception:
            log.exception(
                "Failed to add dataset to asset scope '%s'; runs may show no data",
                RUN_DATASET_REF,
            )

    def enqueue(self, channel: str, ts_ns: int, value: float | int | str) -> None:
        """Non-blocking; the background batcher handles the network.

        Data is streamed untagged (the doc's basic pattern), so it is always
        visible in the dataset and in every run/asset over its time window.
        Driver identity is carried by the run property + label, the DriverId /
        Driver channels, and lap-event properties — not by per-point tags.

        ``value`` may be numeric or a string; Nominal types the channel from the
        value (a string value creates a string channel, e.g. the ``Driver`` name).
        """
        self.stream.enqueue(channel, ts_ns, value)

    # -- run lifecycle (per session) --------------------------------------

    def start_run(
        self,
        name: str,
        start_ns: int,
        properties: Mapping[str, str],
        labels: list[str],
    ):
        self._run_name = name
        self._run_track = properties.get("track", "")
        self._run_config = properties.get("track_config", "")
        self._run_car = properties.get("car", "")
        self._run_session_type = properties.get("session_type", "")
        self._session_id = properties.get("session_id", "")
        self._session_key = properties.get("session_key", "")
        if self.asset is not None:
            # Creating the run on the asset links it automatically and pulls in
            # the asset's data scope (our dataset) for the run's time window.
            self.run = self.asset.create_run(
                name=name,
                start=start_ns,
                end=None,
                properties=dict(properties),
                labels=labels,
            )
        else:
            self.run = self.client.create_run(
                name=name,
                start=start_ns,
                end=None,
                properties=dict(properties),
                labels=labels,
            )
            self.run.add_dataset(RUN_DATASET_REF, self.dataset)
        log.info("Started run %s", getattr(self.run, "nominal_url", name))
        return self.run

    def lap_event(
        self,
        lap: int,
        lap_time_s: float,
        ts_ns: int,
        driver: str,
        *,
        is_session_best: bool = False,
        valid: bool = True,
        invalid_reason: str = "",
    ) -> None:
        """Write a timeline event for a completed lap on the session run.

        Fired for EVERY lap (valid or not) as a marker. ``valid`` /
        ``invalid_reason`` record whether the lap also became a standalone lap
        run. The network call is offloaded so it never stalls the read loop.
        """
        run = self.run
        if run is None:
            return
        name = f"Lap {lap}: {fmt_laptime(lap_time_s)}"
        # Labels mirror the lap-run labels (driver / track / car / config) for
        # consistent timeline filtering.
        labels = [driver, self._run_track, self._run_car]
        if self._run_config:
            labels.append(self._run_config)
        lt = float(lap_time_s)
        # Anchor the event to the lap's actual window: it ends at the S/F crossing
        # (ts_ns) and lasts the official lap time.
        start_ns = ts_ns - int(lt * 1e9)
        properties = {
            "lap": str(lap),
            "lap_time_s": f"{lt:.3f}",
            "driver": driver,
            "track": self._run_track,
            "track_config": self._run_config,
            "car": self._run_car,
            "session_type": self._run_session_type,
            "session_id": self._session_id,
            "is_session_best": str(bool(is_session_best)).lower(),
            "valid": str(bool(valid)).lower(),
            "invalid_reason": invalid_reason,
            "kind": "lap",
            # Reference back to the session run this lap belongs to.
            "run_rid": getattr(run, "rid", ""),
            "run_url": getattr(run, "nominal_url", "") or "",
        }
        # Real-world event/session tags (config-driven). Omitted when blank so
        # events stay clean when no event is configured.
        if self.cfg.event.name:
            properties["Event Name"] = self.cfg.event.name
        if self.cfg.event.session:
            properties["Session"] = self.cfg.event.session
        if self.cfg.event.outing:
            properties["Outing"] = self.cfg.event.outing
        self._submit(self._do_create_event, run, name, start_ns, lt, properties, labels)

    def create_lap_run(
        self,
        *,
        lap: int,
        lap_time_s: float,
        start_ns: int,
        end_ns: int,
        driver: str,
        is_session_best: bool = False,
        incidents: int = 0,
        valid: bool = True,
        invalid_reason: str = "",
    ) -> None:
        """Create a standalone run for one completed lap (valid or not).

        A lap run is a time-slice of the session run over the same dataset, named
        ``Lap N - <session run name>``, so it carries identical channels and (in
        asset mode) video — meaning the pinned Lap Analysis workbook template opens
        it directly from the leaderboard. Offloaded so it never stalls the read loop.

        A run is created for every lap so Nominal holds the full dataset; only
        **valid** laps (``valid=True``) are mirrored to the shared cloud
        leaderboard — see :meth:`_mirror_lap_to_store`, which gates on the ``valid``
        property set below.
        """
        run = self.run
        if run is None:
            return
        lt = float(lap_time_s)
        name = f"Lap {lap} - {self._run_name}"
        properties = {
            "source": "iRacing",
            "kind": "lap",
            "driver": driver,
            "car": self._run_car,
            "track": self._run_track,
            "track_config": self._run_config,
            "session_type": self._run_session_type,
            "session_id": self._session_id,
            "session_key": self._session_key,
            "lap": str(lap),
            "lap_time_s": f"{lt:.3f}",
            "is_session_best": str(bool(is_session_best)).lower(),
            "valid": str(bool(valid)).lower(),
            "invalid_reason": invalid_reason,
            "incidents": str(int(incidents)),
            # Back-pointers to the parent session run.
            "session_run_rid": getattr(run, "rid", ""),
            "session_run_url": getattr(run, "nominal_url", "") or "",
        }
        labels = [driver, self._run_track, self._run_car, "lap"]
        if self._run_config:
            labels.append(self._run_config)
        self._submit(self._do_create_lap_run, name, start_ns, end_ns, properties, labels)

    # -- offloaded Nominal writes (events + lap runs) ----------------------

    def _do_create_event(self, run, name, start_ns, lap_time_s, properties, labels) -> None:
        try:
            run.create_event(
                name=name,
                type=EventType.INFO,
                start=start_ns,
                duration=timedelta(seconds=lap_time_s),
                properties=properties,
                labels=labels,
            )
        except Exception:  # never let event creation kill the stream
            log.exception("Failed to create lap event %s", name)

    def _do_create_lap_run(self, name, start_ns, end_ns, properties, labels) -> None:
        try:
            if self.asset is not None:
                # On the asset: inherits the asset's data scope (dataset + video).
                lap_run = self.asset.create_run(
                    name=name, start=start_ns, end=end_ns,
                    properties=properties, labels=labels,
                )
            else:
                lap_run = self.client.create_run(
                    name=name, start=start_ns, end=end_ns,
                    properties=properties, labels=labels,
                )
                lap_run.add_dataset(RUN_DATASET_REF, self.dataset)
                # No asset to carry the video scope — attach the live video to the
                # lap run directly so its workbook still shows video.
                if self.live_video is not None:
                    try:
                        lap_run.add_video(self.cfg.video.ref_name, self.live_video)
                    except Exception:
                        log.exception("Failed to attach video to lap run %s", name)
            log.info("Created lap run %s", name)
            # Mirror into the shared cloud leaderboard (best-effort; see method).
            self._mirror_lap_to_store(lap_run, start_ns, end_ns, properties)
        except Exception:
            log.exception("Failed to create lap run %s", name)

    def _mirror_lap_to_store(self, lap_run, start_ns, end_ns, properties) -> None:
        """Best-effort mirror of a freshly created lap run into the shared cloud
        leaderboard index. No-op unless [lapstore] is configured; the upsert swallows
        its own errors, so Nominal stays the source of truth and
        scripts/backfill_lapstore.py can reconcile any miss.

        Only **valid** laps reach the leaderboard: every lap gets a Nominal run, but
        an invalid one (penalty/incident, off-track, pit, etc.) is not a
        leaderboard-eligible time, so it is neither mirrored nor considered for a PB
        workbook."""
        store = self._lapstore
        if store is None:
            return
        if properties.get("valid") != "true":
            return
        run_rid = getattr(lap_run, "rid", "") or ""
        if not run_rid:
            return
        from .lapstore import row_from_lap_props

        row = row_from_lap_props(
            properties,
            run_rid=run_rid,
            run_url=getattr(lap_run, "nominal_url", "") or "",
            start_ns=start_ns,
            end_ns=end_ns,
        )
        store.upsert_lap_row(row)
        # After the row is in the index, auto-create a workbook if this lap is a
        # top-10, new-PB effort. Done off-thread — create_workbook is slow and must
        # never stall the lap-write pool.
        threading.Thread(
            target=self._maybe_create_top10_pb_workbook,
            args=(run_rid, dict(properties)),
            name="workbook-autocreate",
            daemon=True,
        ).start()

    def _get_workbooks(self):
        """Lazily build the workbook manager, reusing this writer's Nominal client
        and lapstore (so URLs are written back to the cloud lap rows)."""
        if self._workbooks is None:
            if not self.cfg.workbook.template_rid:
                return None
            from .workbooks import WorkbookManager

            self._workbooks = WorkbookManager(
                self.cfg, client=self.client, state_path=self.state_path,
                lapstore=self._lapstore,
            )
        return self._workbooks

    def _maybe_create_top10_pb_workbook(self, run_rid: str, properties: Mapping) -> None:
        """Create a Lap Analysis workbook iff this lap is in its board's top 10 AND
        is the driver's fastest lap on that board (a new PB). Best-effort."""
        store = self._lapstore
        if store is None or not run_rid or not self.cfg.workbook.template_rid:
            return
        try:
            board = store.query(
                track=properties.get("track") or None,
                track_config=properties.get("track_config") or None,
                car=properties.get("car") or None,
                best_per_driver=False,
                limit=1000,
            )
            me = next((r for r in board if r.run_rid == run_rid), None)
            # rank<=10 on the board; is_personal_best => the driver's fastest here.
            if me is None or me.rank > 10 or not me.is_personal_best or me.workbook_url:
                return
            wb = self._get_workbooks()
            if wb is None:
                return
            title = (
                f"Lap {me.lap} — {me.track}"
                + (f" {me.track_config}" if me.track_config else "")
                + f" — {me.car} — {me.lap_time_str}"
            )
            url = wb.workbook_url_for_run(run_rid, title=title)
            if url:
                log.info("Auto-created top-10 PB workbook for %s (%s)", me.driver, run_rid)
        except Exception:
            log.exception("Auto workbook creation failed for %s", run_rid)

    def update_run(self, *, name=None, properties=None, labels=None) -> None:
        """Update the live session run's name/properties/labels (driver hot-swap).

        Offloaded to the writer thread so a user-triggered rename never blocks the
        60 Hz read loop; best-effort (Nominal stays correct on the next write either
        way). No-op if there is no active run.
        """
        run = self.run
        if run is None:
            return
        # Refresh the cached run name immediately (on the caller's thread) so every
        # lap run created after the rename — see create_lap_run — is titled with the
        # new name, even though the session run's own update is offloaded below.
        if name is not None:
            self._run_name = name
        self._submit(self._do_update_run, run, name, properties, labels)

    def _do_update_run(self, run, name, properties, labels) -> None:
        try:
            run.update(
                name=name,
                properties=dict(properties) if properties is not None else None,
                labels=list(labels) if labels is not None else None,
            )
            log.info("Updated run (driver rename) -> %s", name)
        except Exception:
            log.exception("Failed to update run on driver rename")

    def _submit(self, fn, *args) -> None:
        """Run a Nominal create off the read loop on the single writer thread.

        Lap completions are ~1/min, so one worker keeps them ordered while the
        60 Hz reader never blocks on the network. Done futures are pruned here.
        """
        self._jobs = [f for f in self._jobs if not f.done()]
        try:
            self._jobs.append(self._pool.submit(fn, *args))
        except RuntimeError:
            # Pool already shut down (app closing) — drop silently.
            pass

    def _drain(self, timeout: float = 15.0) -> None:
        """Block until queued events / lap-run creations finish (best-effort)."""
        pending, self._jobs = self._jobs, []
        for f in pending:
            try:
                f.result(timeout=timeout)
            except Exception:
                log.exception("Offloaded Nominal write failed during drain")

    def end_run(self, end_ns: int) -> None:
        if self.run is not None:
            # Finish queued events / lap runs while the parent run is still set.
            self._drain()
            try:
                self.run.update(end=end_ns)
            except Exception:
                log.exception("Failed to set run end bound")
            self.run = None

    def close(self) -> None:
        self._drain()
        self._pool.shutdown(wait=True)
        if self.stream is not None:
            try:
                self.stream.close(wait=True)
            except Exception:
                log.exception("Error closing write stream")
            self.stream = None
