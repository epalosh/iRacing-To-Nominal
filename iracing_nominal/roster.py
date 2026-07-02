"""Persistent driver roster + stable numeric ids for the DriverId channel."""

from __future__ import annotations

import json
from pathlib import Path


class Roster:
    """Remembers driver names (most-recent first) and assigns each a stable
    integer id, used for the numeric ``DriverId`` channel in Nominal.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._names: list[str] = []
        self._ids: dict[str, int] = {}
        self._last: str | None = None
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self._names = data.get("names", [])
        self._ids = {k: int(v) for k, v in data.get("ids", {}).items()}
        self._last = data.get("last")

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"names": self._names, "ids": self._ids, "last": self._last}
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    @property
    def names(self) -> list[str]:
        return list(self._names)

    @property
    def last(self) -> str | None:
        return self._last

    def id_for(self, name: str) -> int:
        if name not in self._ids:
            self._ids[name] = (max(self._ids.values()) + 1) if self._ids else 1
            self._save()
        return self._ids[name]

    def remember(self, name: str) -> None:
        """Record a driver as used: move to front of the list, mark as last."""
        name = name.strip()
        if not name:
            return
        if name in self._names:
            self._names.remove(name)
        self._names.insert(0, name)
        self._last = name
        self.id_for(name)  # ensures id assigned + saves
        self._save()
