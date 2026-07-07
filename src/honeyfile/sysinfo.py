"""System context collected at alert time.

Honesty note (this was a v1 bug): everything here describes the machine
and the account RUNNING THE WATCHER — not the user who touched the file.
Filesystem events from inotify don't carry accessor identity. v1 labeled
os.getuid() as "the file accessor", which was misleading: it printed the
daemon's own user every time. True accessor attribution needs auditd or
fanotify (on the roadmap); until then, labels say what they mean.
"""

from __future__ import annotations

import logging
import os
import platform
import socket
import subprocess
import uuid

log = logging.getLogger(__name__)


def collect() -> dict:
    info: dict = {}

    info["hostname"] = socket.gethostname()
    info["os"] = f"{platform.system()} {platform.release()} ({platform.machine()})"

    try:
        info["local_ip"] = socket.gethostbyname(socket.gethostname())
    except OSError:
        info["local_ip"] = "unknown"

    mac = uuid.getnode()
    info["mac_address"] = ":".join(f"{mac:012X}"[i : i + 2] for i in range(0, 12, 2))

    # The account the WATCHER runs as — not the file accessor (see module docstring)
    info["watcher_user"] = os.environ.get("USER") or os.environ.get("LOGNAME", "unknown")
    try:
        info["watcher_uid"] = os.getuid()
    except AttributeError:  # non-POSIX
        info["watcher_uid"] = -1

    try:
        with open("/proc/uptime") as f:
            info["uptime_hours"] = round(float(f.readline().split()[0]) / 3600, 2)
    except (OSError, ValueError):
        info["uptime_hours"] = None

    # Logged-in users at the moment of access — the most useful lead
    # inotify-level monitoring can give you about who was on the box
    try:
        who = subprocess.check_output(["who"], text=True, timeout=3).strip()
        info["logged_in"] = [line.split()[0] + "@" + line.split()[1] for line in who.splitlines()] or []
    except (OSError, subprocess.SubprocessError, IndexError):
        info["logged_in"] = []

    try:
        ss = subprocess.check_output(
            ["ss", "-tun"], text=True, timeout=3, stderr=subprocess.DEVNULL
        )
        info["active_connections"] = sum(1 for line in ss.splitlines() if "ESTAB" in line)
    except (OSError, subprocess.SubprocessError):
        info["active_connections"] = None

    return info
