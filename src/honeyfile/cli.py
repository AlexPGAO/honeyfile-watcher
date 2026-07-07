"""honeyfile CLI.

    honeyfile init                  create config.toml + .env skeleton
    honeyfile deploy                generate missing decoy files
    honeyfile watch                 run the monitor
    honeyfile events [-n 20]       print recent events from the DB
    honeyfile dashboard [-o f] [--serve] [--port 8777]
    honeyfile test-alert [--send]   fire a fake event through the pipeline

Config resolution: --config flag, else ./config.toml, else
~/.honeyfile/config.toml.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import __version__, alerts, config, dashboard, decoys, sysinfo
from .config import Config, ConfigError
from .events import HoneyEvent
from .storage import EventStore, JsonlLogger

DEFAULT_LOCATIONS = (Path("config.toml"), Path("~/.honeyfile/config.toml").expanduser())


def _find_config(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    for candidate in DEFAULT_LOCATIONS:
        if candidate.is_file():
            return candidate
    return DEFAULT_LOCATIONS[0]


def _load(args) -> Config:
    try:
        return config.load(_find_config(args.config))
    except ConfigError as e:
        print(f"✗ {e}", file=sys.stderr)
        sys.exit(1)


def _example_text(name: str) -> str:
    # Packaged alongside the module via MANIFEST-free data lookup: fall back
    # to repo-root copies during development.
    for base in (Path(__file__).parent, Path(__file__).parents[2]):
        p = base / name
        if p.is_file():
            return p.read_text()
    raise FileNotFoundError(name)


def cmd_init(args) -> None:
    target = Path(args.path or "config.toml").expanduser()
    if target.exists() and not args.force:
        print(f"✗ {target} already exists (use --force to overwrite)")
        sys.exit(1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_example_text("config.example.toml"))
    env_target = target.parent / ".env"
    if not env_target.exists():
        env_target.write_text(_example_text(".env.example"))
    print(f"✓ wrote {target}")
    print(f"✓ wrote {env_target}")
    print("\nnext steps:")
    print(f"  1. edit {target} — set your honeyfile paths")
    print(f"  2. edit {env_target} — paste your Discord webhook URL")
    print("  3. honeyfile deploy")
    print("  4. honeyfile watch")


def cmd_deploy(args) -> None:
    cfg = _load(args)
    for path, status in decoys.deploy(cfg.honeyfiles, force=args.force):
        icon = "✓" if status == "created" else "·"
        print(f"{icon} {status}: {path}")


def cmd_watch(args) -> None:
    from . import watcher  # deferred: keeps watchdog optional for other commands

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    watcher.watch(_load(args))


def cmd_events(args) -> None:
    cfg = _load(args)
    store = EventStore(cfg.db_file)
    try:
        rows = store.recent(args.number)
    finally:
        store.close()
    if not rows:
        print("no events recorded")
        return
    for r in rows:
        dup = f" (+{r['suppressed_repeats']} dup)" if r["suppressed_repeats"] else ""
        print(f"{r['timestamp']}  {r['event_type']:<9} {r['path']}{dup}")


def cmd_dashboard(args) -> None:
    cfg = _load(args)
    if args.serve:
        dashboard.serve(cfg.db_file, port=args.port)
    else:
        out = dashboard.generate(cfg.db_file, Path(args.output).expanduser())
        print(f"✓ dashboard written: {out}")


def cmd_test_alert(args) -> None:
    cfg = _load(args)
    ev = HoneyEvent(
        path=str(next(iter(sorted(cfg.honeypaths)))),
        event_type="MODIFIED",
        system=sysinfo.collect(),
    )
    print(alerts.format_console(ev))
    JsonlLogger(cfg.log_file).write(ev)
    store = EventStore(cfg.db_file)
    try:
        store.insert(ev)
    finally:
        store.close()
    print(f"\n✓ logged to {cfg.log_file} and {cfg.db_file}")
    if args.send:
        d = alerts.send_discord(cfg.discord, ev)
        e = alerts.send_email(cfg.email, ev)
        print(f"✓ discord: {'sent' if d else 'skipped/failed'}  email: {'sent' if e else 'skipped/failed'}")
    else:
        print("· remote alerts not sent (use --send to fire Discord/email)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="honeyfile", description="Honeyfile intrusion detection")
    p.add_argument("--version", action="version", version=f"honeyfile-monitor {__version__}")
    p.add_argument("-c", "--config", help="path to config.toml")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("init", help="create config.toml and .env skeleton")
    sp.add_argument("--path", help="where to write config.toml (default: ./config.toml)")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("deploy", help="generate missing decoy files")
    sp.add_argument("--force", action="store_true", help="regenerate even if files exist")
    sp.set_defaults(func=cmd_deploy)

    sp = sub.add_parser("watch", help="run the monitor")
    sp.set_defaults(func=cmd_watch)

    sp = sub.add_parser("events", help="print recent events")
    sp.add_argument("-n", "--number", type=int, default=20)
    sp.set_defaults(func=cmd_events)

    sp = sub.add_parser("dashboard", help="generate or serve the HTML dashboard")
    sp.add_argument("-o", "--output", default="honeyfile-dashboard.html")
    sp.add_argument("--serve", action="store_true", help="serve live at localhost")
    sp.add_argument("--port", type=int, default=8777)
    sp.set_defaults(func=cmd_dashboard)

    sp = sub.add_parser("test-alert", help="fire a fake event through the pipeline")
    sp.add_argument("--send", action="store_true", help="actually send Discord/email")
    sp.set_defaults(func=cmd_test_alert)

    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
