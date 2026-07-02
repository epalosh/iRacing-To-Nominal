"""Validate the Nominal-native leaderboard (and click-to-workbook) path.

Read-only by default — queries existing lap runs and prints the board:

    .venv\\Scripts\\python.exe scripts\\test_leaderboard.py

Pass --seed to first write a few synthetic session runs + lap runs (across two
cars/tracks) so there's something to rank. NOTE: --seed writes real runs into
your Nominal workspace.

    .venv\\Scripts\\python.exe scripts\\test_leaderboard.py --seed
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# The Windows console is often cp1252; keep the ⚡/em-dash output from crashing.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from iracing_nominal.config import load_config
from iracing_nominal.leaderboard import Leaderboard
from iracing_nominal.nominal_writer import NominalWriter
from iracing_nominal.workbooks import WorkbookManager

ROOT = Path(__file__).resolve().parents[1]

# (driver, track, config, car, [lap_times])
_SEED = [
    ("Ethan", "Okayama Short", "", "Global Mazda MX-5 Cup", [92.41, 91.88, 91.62]),
    ("Ethan", "Spa", "Grand Prix", "Global Mazda MX-5 Cup", [145.30, 144.95]),
    ("Sam", "Okayama Short", "", "Global Mazda MX-5 Cup", [93.02, 92.10]),
]


def seed(cfg, state_path) -> None:
    writer = NominalWriter(cfg, state_path=state_path)
    writer.connect()
    for driver, track, config, car, laps in _SEED:
        start = time.time_ns()
        props = {
            "kind": "session",
            "driver": driver, "track": track, "track_config": config,
            "car": car, "session_type": "Test", "source": "selftest",
            "session_id": f"seed-{driver}-{track}",
            "session_key": f"seed-{driver}-{track}",
        }
        writer.start_run(f"{driver} — {track} — seed", start, props, [driver, track, car])
        best = None
        for i, lt in enumerate(laps, 1):
            ts = start + i * 1_000_000_000
            is_best = best is None or lt < best
            best = min(best, lt) if best is not None else lt
            # Event for every lap (marker) + a lap run (what the board ranks).
            writer.lap_event(i, lt, ts, driver, is_session_best=is_best)
            writer.create_lap_run(
                lap=i, lap_time_s=lt,
                start_ns=ts - int(lt * 1e9), end_ns=ts,
                driver=driver, is_session_best=is_best,
            )
        writer.end_run(time.time_ns())
        print(f"  seeded {driver} @ {track} ({len(laps)} laps)")
    writer.close()


def main() -> None:
    cfg = load_config(ROOT / "config.toml")
    state_path = ROOT / "connection_state.json"

    if "--seed" in sys.argv:
        print("Seeding synthetic runs + laps…")
        seed(cfg, state_path)
        print("Waiting 5s for ingestion…")
        time.sleep(5)

    lb = Leaderboard.from_config(cfg)
    print("\nFacets:", lb.facets())

    print("\nOverall leaderboard (best lap per driver):")
    rows = lb.query(best_per_driver=True, limit=20)
    for r in rows:
        flag = "⚡PB" if r.is_personal_best else ""
        print(f"  {r.rank:>2}. {r.lap_time_str:>10}  {r.driver:<10} {r.car} @ {r.track} {r.track_config} {flag}")
    if not rows:
        print("  (no lap runs found — run with --seed, or drive a session first)")
        return

    # Click-to-workbook resolution for the top lap.
    wb = WorkbookManager(cfg, state_path=state_path)
    url = wb.open_lap(rows[0])
    print("\nTop lap opens ->", url or "(no template + no run link)")
    if not cfg.workbook.template_rid:
        print("  (set [workbook].template_rid to open a Lap Analysis workbook instead of the run page)")


if __name__ == "__main__":
    main()
