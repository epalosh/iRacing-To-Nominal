"""Open a Nominal workbook for a leaderboard lap.

Clicking a lap on the leaderboard should land you in a Nominal workbook showing
that lap with all its telemetry (and the run's video). Mechanism:

  - A **"Lap Analysis" workbook template** is built once in the Nominal UI (panels:
    Speed/Throttle/Brake/Steering/Gear/RPM vs time, a Lat/Lon track map, the video
    panel) and its RID pinned in config (``[workbook].template_rid``). Because the
    redesigned channels have **stable names**, one template works for every run.
  - Each leaderboard row is itself a **lap run** that bounds the lap exactly, so we
    instantiate that template against the lap run
    (``WorkbookTemplate.create_workbook(run=...)``) and cache the resulting workbook
    URL per lap run. The workbook already shows just that lap — no time-window
    deep-link needed.

If no template is configured we fall back to opening the lap run page directly.
"""

from __future__ import annotations

import logging
from pathlib import Path

from nominal.core import NominalClient

from .config import Config
from .leaderboard import LapRecord
from .util import read_state, update_state

log = logging.getLogger(__name__)

_STATE_KEY = "run_workbooks"  # { run_rid: workbook_url }


class WorkbookManager:
    """Resolves a leaderboard lap to a Nominal URL to open. Worker-thread safe."""

    def __init__(
        self,
        cfg: Config,
        client: NominalClient | None = None,
        state_path: str | Path | None = None,
        lapstore=None,
    ) -> None:
        self.cfg = cfg
        self.state_path = Path(state_path) if state_path else None
        self._client = client
        self._template = None
        self._template_tried = False
        # Optional cloud lapstore: when set, a freshly created workbook's URL is
        # written back to the lap row so every reader (dashboard / public site)
        # knows a workbook exists. Built lazily from config if not provided.
        self._lapstore = lapstore
        self._lapstore_tried = lapstore is not None

    @property
    def client(self) -> NominalClient:
        if self._client is None:
            from .leaderboard import _client_from_config

            self._client = _client_from_config(self.cfg)
        return self._client

    def _get_lapstore(self):
        """The cloud lapstore for writing back workbook URLs (or None)."""
        if not self._lapstore_tried:
            self._lapstore_tried = True
            if self.cfg.lapstore.enabled:
                try:
                    from .lapstore import LapStore

                    self._lapstore = LapStore.from_config(self.cfg)
                except Exception:
                    log.exception("Could not init lapstore for workbook URL write-back")
        return self._lapstore

    def _get_template(self):
        """Fetch the configured Lap Analysis template once (or None)."""
        if self._template_tried:
            return self._template
        self._template_tried = True
        rid = self.cfg.workbook.template_rid
        if not rid:
            return None
        try:
            self._template = self.client.get_workbook_template(rid)
        except Exception:
            log.exception("Lap Analysis template %s unavailable", rid)
            self._template = None
        return self._template

    # -- cache of run -> workbook url -------------------------------------

    def _cached_url(self, run_rid: str) -> str | None:
        return read_state(self.state_path).get(_STATE_KEY, {}).get(run_rid)

    def _cache_url(self, run_rid: str, url: str) -> None:
        mapping = dict(read_state(self.state_path).get(_STATE_KEY, {}))
        mapping[run_rid] = url
        update_state(self.state_path, **{_STATE_KEY: mapping})

    # -- public -----------------------------------------------------------

    def workbook_url_for_run(self, run_rid: str, title: str | None = None) -> str | None:
        """Return a workbook URL for a run (creating + caching one if needed).

        None if there's no template configured and so nothing to create.
        """
        if not run_rid:
            return None
        cached = self._cached_url(run_rid)
        if cached:
            return cached
        template = self._get_template()
        if template is None:
            return None
        try:
            run = self.client.get_run(run_rid)
            wb = template.create_workbook(
                run=run, title=title or "Lap Analysis"
            )
            url = wb.nominal_url
            self._cache_url(run_rid, url)
            log.info("Created Lap Analysis workbook %s for run %s", url, run_rid)
            # Publish to the cloud lap row so the leaderboard shows it as ready.
            store = self._get_lapstore()
            if store is not None:
                store.set_workbook_url(run_rid, url)
            return url
        except Exception:
            log.exception("Failed to create workbook for run %s", run_rid)
            return None

    def open_lap(self, record: LapRecord) -> str:
        """Resolve a leaderboard lap to the best URL to open, and return it.

        Each row is itself a lap run that bounds the lap exactly, so a Lap Analysis
        workbook created against it already shows just that lap — no time-window
        deep-link needed. Preference: workbook → the lap run page → empty string.
        """
        title = (
            f"Lap {record.lap} — {record.track}"
            + (f" {record.track_config}" if record.track_config else "")
            + f" — {record.car} — {record.lap_time_str}"
        )
        url = self.workbook_url_for_run(record.run_rid, title=title)
        # Fallback: the lap run page itself (already scoped to the lap).
        return url or record.run_url or ""
