"""Channel categories, named profiles, and the selector that decides what streams.

iRacing exposes ~250 telemetry variables. Streaming all of them — and especially
expanding ``CarIdx*`` arrays to one channel per opponent — bloats the Nominal
dataset with session-unique channel names that never recur. This module groups
vars into stable **categories**, bundles categories into **profiles**, and
resolves a profile (plus optional per-category overrides and allow/deny globs)
into a :class:`ChannelSelector` whose ``accepts`` predicate the streaming loop
consults per channel.

Categories are matched by var *name* with ordered rules (first match wins), so
they're robust to the exact var set on any given car. A var matching no category
falls into ``"other"`` (off except in the ``"full"`` profile).
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping

# -- categories -----------------------------------------------------------

# Each category is a predicate over the iRacing var name. Order matters:
# classify() returns the first category whose predicate matches. Keep the more
# specific categories (tires/suspension) before broader prefix rules.
_CORNER = re.compile(r"^(LF|RF|LR|RR)")
_SUSP = re.compile(r"^(LF|RF|LR|RR|CF|CR).*(shock|[Rr]ideHeight)")
_TIRE = re.compile(r"^(LF|RF|LR|RR)(temp|press|wear|cold|treadRemaining)", re.IGNORECASE)


def _exact(*names: str) -> Callable[[str], bool]:
    s = set(names)
    return lambda n: n in s


def _prefix(*prefixes: str) -> Callable[[str], bool]:
    return lambda n: n.startswith(prefixes)


def _any(*preds: Callable[[str], bool]) -> Callable[[str], bool]:
    return lambda n: any(p(n) for p in preds)


# Ordered: first match wins.
CATEGORY_RULES: list[tuple[str, Callable[[str], bool]]] = [
    ("opponents", _prefix("CarIdx")),
    ("tires", lambda n: bool(_TIRE.match(n))),
    ("suspension", lambda n: bool(_SUSP.match(n))),
    (
        "inputs",
        _any(
            _exact("Throttle", "Brake", "Clutch", "Gear", "HandbrakeRaw"),
            _prefix("ThrottleRaw", "BrakeRaw", "ClutchRaw", "Steering", "Brake Raw"),
        ),
    ),
    ("aids", _any(_prefix("dc", "dp"), _exact("BrakeABSactive"))),
    (
        "timing",
        _any(
            _prefix("Lap"),
            _exact("LapDist", "LapDistPct"),
        ),
    ),
    (
        "motion",
        _any(
            _exact("Speed", "RPM", "Yaw", "Pitch", "Roll", "YawNorth"),
            _prefix("Velocity"),
            lambda n: n.endswith(("Accel", "Rate")),
        ),
    ),
    ("position", _exact("Lat", "Lon", "Alt")),
    (
        "engine_fuel",
        _any(
            _prefix("Fuel", "Oil", "Water", "Manifold"),
            _exact("Voltage", "RPM", "EngineWarnings", "ShiftIndicatorPct",
                   "ShiftPowerPct", "ShiftGrindRPM"),
        ),
    ),
    (
        "weather",
        _any(
            _prefix("Wind", "TrackTemp", "Air"),
            _exact("RelativeHumidity", "Skies", "FogLevel", "Precipitation",
                   "WeatherDeclaredWet"),
        ),
    ),
    (
        "session_state",
        _any(
            _prefix("Session", "Player", "Pit", "On", "Is", "DriverMarker",
                    "EnterExitReset", "Cam", "Replay", "DisplayUnits"),
            _exact("OnPitRoad", "IsOnTrack", "IsInGarage", "TrackSurface",
                   "FrameRate", "CpuUsageBG", "GpuUsage"),
        ),
    ),
]

CATEGORY_NAMES: tuple[str, ...] = tuple(name for name, _ in CATEGORY_RULES) + ("other",)


def classify(name: str) -> str:
    """Return the category for an iRacing var name (``"other"`` if none match)."""
    for category, pred in CATEGORY_RULES:
        if pred(name):
            return category
    return "other"


# -- profiles -------------------------------------------------------------

# A profile is the set of categories enabled by default. Beginners pick one of
# these by name; power users override individual categories or use allow/deny.
_ESSENTIALS = {
    "timing", "inputs", "motion", "position", "engine_fuel", "session_state",
}
_RACE_ANALYSIS = _ESSENTIALS | {"tires", "suspension", "aids", "weather"}
_ALL = set(CATEGORY_NAMES)

PROFILES: dict[str, set[str]] = {
    "essentials": set(_ESSENTIALS),
    "race_analysis": set(_RACE_ANALYSIS),
    "full": set(_ALL),
    "custom": set(),  # categories come entirely from explicit overrides
}

DEFAULT_PROFILE = "essentials"


def profile_name_for(enabled: set[str], expand_opponents: bool = False) -> str:
    """Return the named profile matching this category set, or 'custom'."""
    for name in ("essentials", "race_analysis", "full"):
        if set(enabled) == PROFILES[name] and expand_opponents == (name == "full"):
            return name
    return "custom"


# -- selector -------------------------------------------------------------


@dataclass
class ChannelSelector:
    """Decides whether a fully-expanded channel name should stream.

    Resolution order for ``accepts(full_name, category)``:
      1. deny globs   -> reject
      2. allow globs  -> accept
      3. category gate -> accept iff the channel's category is enabled

    ``expand_opponents`` controls raw per-opponent ``CarIdx*`` expansion; it is
    only honored when the ``opponents`` category is enabled (i.e. the ``full``
    profile, or an explicit override). With opponents enabled but expansion off,
    the streaming loop emits a small, stable, player-relative set instead.
    """

    enabled: set[str] = field(default_factory=set)
    allow: list[str] = field(default_factory=list)
    deny: list[str] = field(default_factory=list)
    expand_opponents: bool = False

    def category_enabled(self, category: str) -> bool:
        return category in self.enabled

    def to_state(self) -> dict:
        """Serialize the live choices (for caching the UI's selection)."""
        return {
            "enabled": sorted(self.enabled),
            "allow": list(self.allow),
            "deny": list(self.deny),
            "expand_opponents": self.expand_opponents,
        }

    @classmethod
    def from_state(cls, d: dict) -> "ChannelSelector":
        return cls(
            enabled={c for c in d.get("enabled", []) if c in CATEGORY_NAMES},
            allow=list(d.get("allow", [])),
            deny=list(d.get("deny", [])),
            expand_opponents=bool(d.get("expand_opponents", False)),
        )

    def accepts(self, full_name: str, category: str | None = None) -> bool:
        if any(fnmatch.fnmatchcase(full_name, g) for g in self.deny):
            return False
        if any(fnmatch.fnmatchcase(full_name, g) for g in self.allow):
            return True
        if category is None:
            category = classify(full_name)
        return category in self.enabled

    @classmethod
    def resolve(
        cls,
        profile: str = DEFAULT_PROFILE,
        *,
        categories: Mapping[str, bool] | None = None,
        allow: Iterable[str] | None = None,
        deny: Iterable[str] | None = None,
        expand_opponents: bool = False,
    ) -> "ChannelSelector":
        """Build a selector from a profile name plus optional overrides.

        ``categories`` toggles individual categories on/off over the profile's
        defaults (e.g. ``{"tires": True, "weather": False}``).
        """
        enabled = set(PROFILES.get(profile, PROFILES[DEFAULT_PROFILE]))
        for cat, on in (categories or {}).items():
            if cat not in CATEGORY_NAMES:
                continue
            enabled.add(cat) if on else enabled.discard(cat)
        return cls(
            enabled=enabled,
            allow=list(allow or []),
            deny=list(deny or []),
            expand_opponents=expand_opponents or profile == "full",
        )
