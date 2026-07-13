"""Extract the loaded car setup as numeric channels.

Unlike speed/throttle/etc., car **setup** (rear wing angle, tire pressures,
camber, ride heights, ARB settings, ...) is NOT a real-time telemetry var. iRacing
exposes it under the session-info YAML key ``CarSetup`` (a nested dict), which only
changes when a setup is (re)loaded — so the engine emits these channels on
session-info changes, not every tick (parsing the YAML per frame is expensive).

Setup values are unit-bearing strings (e.g. ``"138 kPa"``, ``"-3.2 deg"``,
``"11.0"``); we pull out the leading numeric value so each parameter — e.g. the
rear wing angle — streams as a plottable number under a ``Setup.<...>`` channel
that mirrors the YAML hierarchy (dotted, so it nests in the Nominal channel tree).
"""

from __future__ import annotations

import re
from typing import Iterator

from .channels import safe_name

# First signed decimal number in a string, e.g. "138 kPa" -> 138, "-3.2 deg" -> -3.2.
_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")
# Meta keys inside CarSetup that aren't tunable setup parameters.
_SKIP_KEYS = {"UpdateCount"}


def _num(value) -> float | None:
    """Coerce a setup value to a float, or None to skip it."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = _NUM.search(value)
        if m:
            return float(m.group())
    return None


def _flatten(node, prefix: str) -> Iterator[tuple[str, float]]:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in _SKIP_KEYS:
                continue
            yield from _flatten(v, f"{prefix}.{safe_name(k)}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _flatten(v, f"{prefix}.{i}")
    else:
        num = _num(node)
        if num is not None:
            yield prefix, num


def iter_setup_channels(ir) -> Iterator[tuple[str, float]]:
    """Yield ``(channel_name, value)`` for every numeric field of the loaded car
    setup, or nothing if no setup is available yet.

    Channel names look like ``Setup.Chassis.Rear.RearWingSetting`` — the ``CarSetup``
    YAML path, dot-delimited so the channels nest under ``Setup`` in the Nominal
    channel tree. Call this only when session info has changed.
    """
    try:
        setup = ir["CarSetup"]
    except Exception:
        return
    if not isinstance(setup, dict):
        return
    yield from _flatten(setup, "Setup")
