"""Backfill the shared cloud leaderboard (Supabase) from existing Nominal lap runs.

One-off reconciliation: reads every ``kind == "lap"`` run from Nominal and UPSERTs it
into the lapstore table (keyed on ``run_rid``, so it is safe to re-run). New laps are
mirrored live by NominalWriter; this seeds history created before lapstore was turned
on, or anything missed after a transient write failure.

Usage (from the repo root):

    .venv\\Scripts\\python.exe -m scripts.backfill_lapstore [path\\to\\config.toml]
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from iracing_nominal.config import load_config
from iracing_nominal.lapstore import LapStore, row_from_record
from iracing_nominal.leaderboard import Leaderboard

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("backfill_lapstore")


def main(argv: list[str]) -> int:
    cfg_path = (
        Path(argv[1]) if len(argv) > 1
        else Path(__file__).resolve().parents[1] / "config.toml"
    )
    cfg = load_config(cfg_path)

    store = LapStore.from_config(cfg)
    if not store.can_write:
        log.error(
            "[lapstore] needs `enabled = true`, a `url`, and a `write_key` "
            "(service-role key) in %s to backfill. Nothing written.",
            cfg_path,
        )
        return 2

    lb = Leaderboard.from_config(cfg)
    log.info("Reading lap runs from Nominal…")
    records = lb.all_records()
    total = len(records)
    log.info("Found %d lap run(s); upserting into '%s'…", total, cfg.lapstore.table)

    ok = failed = skipped = 0
    for i, r in enumerate(records, 1):
        if not r.run_rid:
            skipped += 1
            continue
        if store.upsert_lap_row(row_from_record(r)):
            ok += 1
        else:
            failed += 1
        if i % 50 == 0 or i == total:
            log.info("  %d/%d (ok=%d failed=%d)", i, total, ok, failed)

    log.info("Done. Upserted %d lap(s); %d failed, %d skipped (no RID).", ok, failed, skipped)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
