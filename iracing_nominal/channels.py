"""Turn an iRacing telemetry tick into flat (channel_name, value) pairs.

iRacing exposes hundreds of telemetry variables. Most are scalars; some are
arrays indexed by car (``CarIdx*``) or by a fixed set (tire/shock groups). The
Nominal numeric write stream takes scalar values, so arrays are flattened to one
channel per element.

What actually streams is decided by a :class:`~iracing_nominal.channel_profiles.ChannelSelector`
(profile + category toggles + allow/deny). By default ``CarIdx*`` per-opponent
expansion is **off** — those names are session-unique and bloat the dataset —
and a small, stable, player-relative set (``GapAheadPct`` / ``GapBehindPct`` /
``OpponentCount``) is emitted instead.
"""

from __future__ import annotations

import re
from typing import Iterator

from .channel_profiles import ChannelSelector, classify

# Characters Nominal channel names tolerate best: keep it to word chars, dot,
# dash. Everything else (spaces, #, etc.) collapses to underscore.
_SAFE = re.compile(r"[^A-Za-z0-9_.\-]+")


def safe_name(value: str) -> str:
    return _SAFE.sub("_", str(value)).strip("_") or "unknown"


def build_car_index_map(ir) -> dict[int, str]:
    """Map CarIdx -> safe driver name for every real driver in the session.

    Excludes the pace car and empty slots so we only expand CarIdx arrays for
    cars that actually exist.
    """
    mapping: dict[int, str] = {}
    info = ir["DriverInfo"]
    if not info:
        return mapping
    for drv in info.get("Drivers", []) or []:
        idx = drv.get("CarIdx")
        if idx is None:
            continue
        if drv.get("CarIsPaceCar"):
            continue
        name = drv.get("UserName") or f"car{idx}"
        # Disambiguate duplicate names by appending the car index.
        mapping[idx] = f"{safe_name(name)}_{idx}"
    return mapping


def coerce_numeric(value) -> float | int | None:
    """Coerce a telemetry value to a numeric scalar, or None to skip it."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    return None  # strings/None are skipped on the numeric stream


def iter_relative_opponents(ir, car_map: dict[int, str]) -> Iterator[tuple[str, float | int]]:
    """Yield stable, player-relative opponent channels from the CarIdx arrays.

    Used when the ``opponents`` category is enabled but raw per-opponent
    expansion is off. These channel names are constant across sessions:

      - ``OpponentCount``  — number of real cars in the session
      - ``GapAheadPct``    — track-distance fraction (0..1) to the nearest car ahead
      - ``GapBehindPct``   — track-distance fraction (0..1) to the nearest car behind

    Gaps use ``CarIdxLapDistPct`` (well-defined, no per-car time assumptions) and
    are computed only over cars currently on track.
    """
    yield "OpponentCount", len(car_map)

    try:
        player_idx = ir["PlayerCarIdx"]
        pcts = ir["CarIdxLapDistPct"]
    except Exception:
        return
    if player_idx is None or not isinstance(pcts, list):
        return

    player_pct = pcts[player_idx] if 0 <= player_idx < len(pcts) else -1
    if not isinstance(player_pct, (int, float)) or player_pct < 0:
        return

    ahead = 1.0   # nearest car ahead, as a forward lap fraction
    behind = 1.0  # nearest car behind, as a backward lap fraction
    found = False
    for idx, other in enumerate(pcts):
        if idx == player_idx or idx not in car_map:
            continue
        if not isinstance(other, (int, float)) or other < 0:
            continue  # car not on track
        fwd = (other - player_pct) % 1.0  # distance ahead going forward
        if fwd == 0:
            continue
        ahead = min(ahead, fwd)
        behind = min(behind, 1.0 - fwd)
        found = True

    if found:
        yield "GapAheadPct", ahead
        yield "GapBehindPct", behind


def iter_channels(
    ir,
    car_map: dict[int, str],
    selector: ChannelSelector,
    *,
    numeric_only: bool = True,
) -> Iterator[tuple[str, float | int]]:
    """Yield (channel_name, numeric_value) for one frozen telemetry buffer,
    filtered through ``selector``.

    Call ``ir.freeze_var_buffer_latest()`` before iterating.
    """
    opponents_on = selector.category_enabled("opponents")

    for name in ir.var_headers_names:
        is_caridx = name.startswith("CarIdx")

        # Opponents: only raw-expand under an explicit expand request (full
        # profile). Otherwise the relative set below stands in for them.
        if is_caridx and not (opponents_on and selector.expand_opponents):
            continue

        try:
            value = ir[name]
        except Exception:
            continue

        category = classify(name)

        if isinstance(value, list):
            for idx, item in enumerate(value):
                if is_caridx:
                    driver = car_map.get(idx)
                    if driver is None:
                        continue  # empty slot / pace car
                    channel = f"{name}.{driver}"
                else:
                    channel = f"{name}.{idx}"
                if not selector.accepts(channel, category):
                    continue
                num = coerce_numeric(item)
                if num is None:
                    continue
                yield channel, num
        else:
            if not selector.accepts(name, category):
                continue
            num = coerce_numeric(value)
            if num is None:
                continue
            yield name, num

    # Stable player-relative opponent channels (instead of the per-driver firehose).
    if opponents_on and not selector.expand_opponents:
        yield from iter_relative_opponents(ir, car_map)
