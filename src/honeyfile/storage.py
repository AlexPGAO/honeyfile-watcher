"""Persistence: SQLite event store + JSON-lines log.

Two sinks, two audiences:
  - events.db     -> powers `honeyfile events` and `honeyfile dashboard`
  - events.jsonl  -> one JSON object per line, ready for Wazuh/Splunk/ELK
                     (point a file monitor at it and every field is parsed)
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from .events import HoneyEvent

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    path TEXT NOT NULL,
    event_type TEXT NOT NULL,
    suppressed_repeats INTEGER DEFAULT 0,
    system TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(timestamp);
CREATE INDEX IF NOT EXISTS idx_events_path ON events(path);
"""


class EventStore:
    """Thread-safe: watchdog dispatches events from its observer thread,
    so the connection allows cross-thread use and every statement runs
    under a lock."""

    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)

    def insert(self, ev: HoneyEvent) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (timestamp, path, event_type, suppressed_repeats, system) "
                "VALUES (?, ?, ?, ?, ?)",
                (ev.timestamp, ev.path, ev.event_type, ev.suppressed_repeats, json.dumps(ev.system)),
            )
            self._conn.commit()

    def recent(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def all_events(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM events ORDER BY id DESC").fetchall()
        return [self._row_to_dict(r) for r in rows]

    def counts_by_type(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT event_type, COUNT(*) AS n FROM events GROUP BY event_type"
            ).fetchall()
        return {r["event_type"]: r["n"] for r in rows}

    def counts_by_path(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT path, COUNT(*) AS n FROM events GROUP BY path ORDER BY n DESC"
            ).fetchall()
        return {r["path"]: r["n"] for r in rows}

    def total(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["system"] = json.loads(d.get("system") or "{}")
        return d


class JsonlLogger:
    """Append-only JSON-lines writer. One flat object per event."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path

    def write(self, ev: HoneyEvent) -> None:
        with open(self._path, "a") as f:
            f.write(json.dumps(ev.to_dict(), default=str) + "\n")
