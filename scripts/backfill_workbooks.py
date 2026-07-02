"""Backfill: create a Lap Analysis workbook for every driver's *current fastest*
lap on each board (car + track + config), and record its URL in the cloud lap row.

Idempotent and safe to re-run: laps that already have a ``workbook_url`` are
skipped, and workbook creation itself is cached per run. Workbook URLs are written
back to Supabase via the lapstore, so the leaderboard shows them as ready.

Usage (repo root, venv active):
    python -m scripts.backfill_workbooks
    python -m scripts.backfill_workbooks --dry-run     # list targets, create nothing
"""

from __future__ import annotations

import logging
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from iracing_nominal.config import load_config  # noqa: E402
from iracing_nominal.lapstore import LapStore  # noqa: E402
from iracing_nominal.leaderboard import rank_laps  # noqa: E402
from iracing_nominal.workbooks import WorkbookManager  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("backfill_workbooks")


def _title(r) -> str:
    return (
        f"Lap {r.lap} — {r.track}"
        + (f" {r.track_config}" if r.track_config else "")
        + f" — {r.car} — {r.lap_time_str}"
    )


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    cfg = load_config("config.toml")
    if not cfg.workbook.template_rid:
        log.error("No [workbook].template_rid configured; nothing to do.")
        return 2
    if not cfg.lapstore.enabled:
        log.error("[lapstore] is not enabled; this backfill targets the cloud index.")
        return 2

    store = LapStore.from_config(cfg)
    if not store.can_read:
        log.error("Lapstore not readable (check [lapstore] url/keys).")
        return 2

    records = store.all_records()
    log.info("Loaded %d laps from the index.", len(records))

    # Group by board, then take each driver's single fastest lap per board.
    boards: dict[tuple, list] = defaultdict(list)
    for r in records:
        boards[(r.track, r.track_config, r.car)].append(r)

    targets: list = []
    for recs in boards.values():
        targets.extend(rank_laps(recs, limit=10_000, best_per_driver=True))

    todo = [r for r in targets if not r.workbook_url]
    log.info(
        "%d board(s); %d fastest-per-driver laps; %d need a workbook.",
        len(boards), len(targets), len(todo),
    )
    if dry_run:
        for r in todo:
            log.info("  would create: %s — %s — %s", r.driver, r.car, r.lap_time_str)
        return 0

    wb = WorkbookManager(cfg, state_path=None, lapstore=store)
    made = 0
    for i, r in enumerate(todo, 1):
        log.info("[%d/%d] %s — %s @ %s (%s)", i, len(todo), r.driver, r.car, r.track, r.lap_time_str)
        try:
            url = wb.workbook_url_for_run(r.run_rid, title=_title(r))
        except Exception:
            log.exception("  failed for run %s", r.run_rid)
            continue
        if url:
            made += 1

    log.info("Done. Created %d workbook(s).", made)
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
