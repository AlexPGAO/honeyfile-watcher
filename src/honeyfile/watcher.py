"""Filesystem watcher: watchdog observers over every honeyfile's parent
directory, filtered to configured paths, debounced, fanned out to sinks
(console, JSONL, SQLite, Discord, email).

MOVED events check both src_path and dest_path — v1 only checked
src_path, so a file moved INTO the honeypath (restoring/overwriting the
decoy) went unnoticed.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Callable

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from . import alerts, sysinfo
from .config import Config
from .events import Debouncer, HoneyEvent
from .storage import EventStore, JsonlLogger

log = logging.getLogger(__name__)


class HoneyHandler(FileSystemEventHandler):
    def __init__(self, honeypaths: set[str], debouncer: Debouncer, emit: Callable[[HoneyEvent], None]):
        self._paths = honeypaths
        self._debounce = debouncer
        self._emit = emit

    def _match(self, event: FileSystemEvent) -> str | None:
        src = str(getattr(event, "src_path", "") or "")
        dest = str(getattr(event, "dest_path", "") or "")
        if src in self._paths:
            return src
        if dest in self._paths:
            return dest
        return None

    def _handle(self, event_type: str, event: FileSystemEvent) -> None:
        path = self._match(event)
        if path is None:
            return
        if not self._debounce.should_emit(path, event_type):
            return
        ev = HoneyEvent(
            path=path,
            event_type=event_type,
            suppressed_repeats=self._debounce.take_suppressed(path, event_type),
            system=sysinfo.collect(),
        )
        self._emit(ev)

    def on_modified(self, event):
        self._handle("MODIFIED", event)

    def on_deleted(self, event):
        self._handle("DELETED", event)

    def on_moved(self, event):
        self._handle("MOVED", event)

    def on_created(self, event):
        self._handle("CREATED", event)


def build_emitter(cfg: Config, store: EventStore, jsonl: JsonlLogger) -> Callable[[HoneyEvent], None]:
    def emit(ev: HoneyEvent) -> None:
        print(alerts.format_console(ev))
        jsonl.write(ev)
        store.insert(ev)
        alerts.send_discord(cfg.discord, ev)
        alerts.send_email(cfg.email, ev)

    return emit


def make_observer(cfg: Config, emit: Callable[[HoneyEvent], None]) -> Observer:
    debouncer = Debouncer(cooldown=cfg.cooldown_seconds)
    handler = HoneyHandler({str(p) for p in cfg.honeypaths}, debouncer, emit)
    observer = Observer()
    for directory in {p.parent for p in cfg.honeypaths}:
        observer.schedule(handler, path=str(directory), recursive=False)
    return observer


def watch(cfg: Config) -> None:
    missing = [p for p in cfg.honeypaths if not p.exists()]
    if missing:
        log.warning(
            "Honeyfiles missing (run `honeyfile deploy`): %s",
            ", ".join(str(p) for p in missing),
        )

    store = EventStore(cfg.db_file)
    jsonl = JsonlLogger(cfg.log_file)
    observer = make_observer(cfg, build_emitter(cfg, store, jsonl))
    observer.start()

    print("🍯 honeyfile-monitor watching:")
    for p in sorted(cfg.honeypaths):
        print(f"   {p}")
    print(f"   log: {cfg.log_file}  |  db: {cfg.db_file}")
    print(f"   discord: {'on' if cfg.discord.usable else 'off'}  |  email: {'on' if cfg.email.usable else 'off'}")
    print("   Ctrl+C to stop")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n🛑 stopping…")
    finally:
        observer.stop()
        observer.join()
        store.close()
