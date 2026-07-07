"""Event model and alert debouncing.

Editors fire bursts of filesystem events per save (vim: temp file, move,
chmod, write). v1 sent one @everyone ping per event. The Debouncer
suppresses repeats of the same (path, event_type) inside a cooldown
window so one intrusion produces one alert.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class HoneyEvent:
    path: str
    event_type: str  # MODIFIED / DELETED / MOVED / CREATED
    timestamp: str = ""
    suppressed_repeats: int = 0
    system: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "path": self.path,
            "event_type": self.event_type,
            "suppressed_repeats": self.suppressed_repeats,
            **{f"system_{k}": v for k, v in self.system.items()},
        }


class Debouncer:
    """Fixed-window debounce per (path, event_type): should_emit() returns
    True, then False for `cooldown` seconds after each emitted alert for
    that pair. Suppressed counts are tracked so alerts can say
    'plus N more events in the last 10s'."""

    def __init__(self, cooldown: float = 10.0, clock=time.monotonic):
        self.cooldown = cooldown
        self._clock = clock
        self._last_emit: dict[tuple[str, str], float] = {}
        self._suppressed: dict[tuple[str, str], int] = {}

    def should_emit(self, path: str, event_type: str) -> bool:
        key = (path, event_type)
        now = self._clock()
        last = self._last_emit.get(key)
        if last is not None and (now - last) < self.cooldown:
            self._suppressed[key] = self._suppressed.get(key, 0) + 1
            return False
        self._last_emit[key] = now
        return True

    def take_suppressed(self, path: str, event_type: str) -> int:
        """Return and reset the suppressed-event count for a pair."""
        return self._suppressed.pop((path, event_type), 0)
