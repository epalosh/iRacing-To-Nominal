"""Validate Nominal connectivity by streaming synthetic data (NO iRacing).

Reads config.toml, opens the streaming connection, creates a short run, streams
~10s of synthetic channels, emits a couple of lap events, then closes.

    .venv\\Scripts\\python.exe scripts\\test_nominal.py
"""

import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from iracing_nominal.config import load_config
from iracing_nominal.nominal_writer import NominalWriter

DRIVER = "Test Driver"


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    cfg = load_config(root / "config.toml")
    writer = NominalWriter(cfg, state_path=root / "connection_state.json")

    print("Connecting to Nominal…")
    dataset = writer.connect()
    print("  dataset:", getattr(dataset, "rid", dataset))
    print("  dataset url:", writer.dataset_url)

    start = time.time_ns()
    run = writer.start_run(
        "iRacing→Nominal smoke test",
        start,
        {"driver": DRIVER, "track": "Test Track", "source": "selftest"},
        [DRIVER, "selftest"],
    )
    url = getattr(run, "nominal_url", "")
    print("  run:", url or "(created)")

    print("Streaming ~10s of synthetic data at 60 Hz…")
    for i in range(600):
        ts = time.time_ns()
        writer.enqueue("Speed", ts, 40 + 20 * math.sin(i / 30))
        writer.enqueue("RPM", ts, 6000 + 1500 * math.sin(i / 10))
        writer.enqueue("Throttle", ts, (math.sin(i / 20) + 1) / 2)
        writer.enqueue("DriverId", ts, 1)
        if i % 200 == 199:
            writer.enqueue("CompletedLapTime", ts, 92.345)
            writer.lap_event(i // 200 + 1, 92.345, ts, DRIVER)
        time.sleep(1 / 60)

    writer.end_run(time.time_ns())
    writer.close()
    print("Done. Open the run in Nominal:", url)


if __name__ == "__main__":
    main()
