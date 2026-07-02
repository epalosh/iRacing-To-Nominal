"""Standalone telemetry probe — NO Nominal required.

Verifies the iRacing reader + channel enumeration end-to-end. Start an iRacing
session, then run:

    .venv\\Scripts\\python.exe scripts\\probe_telemetry.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from iracing_nominal.channel_profiles import ChannelSelector
from iracing_nominal.channels import build_car_index_map, iter_channels
from iracing_nominal.reader import TelemetryReader

# Probe shows whatever profile you pass (default "full" to see every channel):
#   .venv\Scripts\python.exe scripts\probe_telemetry.py essentials
_PROFILE = sys.argv[1] if len(sys.argv) > 1 else "full"
_SELECTOR = ChannelSelector.resolve(_PROFILE)


def fmt(sample: dict, key: str, spec: str = ".2f") -> str:
    val = sample.get(key)
    if val is None:
        return f"{key}=--"
    try:
        return f"{key}={format(val, spec)}"
    except (TypeError, ValueError):
        return f"{key}={val}"


def main() -> None:
    reader = TelemetryReader()
    print("Waiting for iRacing… (load into a session)")
    frame = 0
    try:
        while True:
            change = reader.update_connection()
            if change == "connected":
                print("\nConnected to iRacing.")
            elif change == "disconnected":
                print("\nDisconnected.")

            if not reader.connected:
                time.sleep(1.0)
                continue

            ts = reader.next_frame_ts()
            if ts is None:
                continue

            frame += 1
            if frame % 15 != 0:  # print ~4x/sec instead of 60
                continue

            car_map = build_car_index_map(reader.ir)
            sample = dict(iter_channels(reader.ir, car_map, _SELECTOR))
            line = "  ".join(
                [
                    f"chans={len(sample)}",
                    fmt(sample, "Speed", ".1f"),
                    fmt(sample, "RPM", ".0f"),
                    fmt(sample, "Gear", "d"),
                    fmt(sample, "Throttle"),
                    fmt(sample, "Brake"),
                    fmt(sample, "SteeringWheelAngle", ".3f"),
                    fmt(sample, "LatAccel"),
                    fmt(sample, "LapDistPct", ".3f"),
                ]
            )
            print(line.ljust(110), end="\r", flush=True)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
