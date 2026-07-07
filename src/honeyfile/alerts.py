"""Alert formatting and delivery (Discord webhook + SMTP email).

Discord goes through urllib.request so `requests` is no longer a
dependency. The v1 placeholder-guard bug ("YOUER_...") is gone: the
config layer validates the webhook URL shape before we ever get here.
"""

from __future__ import annotations

import json
import logging
import smtplib
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from .config import DiscordConfig, EmailConfig
from .events import HoneyEvent

log = logging.getLogger(__name__)

_DISCORD_FIELD_LIMIT = 1024


def format_console(ev: HoneyEvent) -> str:
    s = ev.system
    suppressed = (
        f"\n(+{ev.suppressed_repeats} duplicate events coalesced)"
        if ev.suppressed_repeats
        else ""
    )
    logged_in = ", ".join(s.get("logged_in", [])) or "none detected"
    return (
        f"\n🚨 HONEYFILE {ev.event_type}: {ev.path}\n"
        f"   time:        {ev.timestamp}\n"
        f"   host:        {s.get('hostname')} | {s.get('os')}\n"
        f"   ip/mac:      {s.get('local_ip')} / {s.get('mac_address')}\n"
        f"   logged in:   {logged_in}\n"
        f"   connections: {s.get('active_connections')}\n"
        f"   watcher as:  {s.get('watcher_user')} (uid {s.get('watcher_uid')})"
        f"{suppressed}"
    )


def _truncate(text: str, limit: int = _DISCORD_FIELD_LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def send_discord(cfg: DiscordConfig, ev: HoneyEvent) -> bool:
    if not cfg.usable:
        if cfg.enabled:
            log.warning("Discord enabled but webhook URL missing/invalid — skipping")
        return False

    s = ev.system
    fields = [
        {"name": "File", "value": _truncate(f"`{ev.path}`"), "inline": False},
        {"name": "Event", "value": ev.event_type, "inline": True},
        {"name": "Host", "value": _truncate(str(s.get("hostname", "?"))), "inline": True},
        {"name": "Local IP", "value": str(s.get("local_ip", "?")), "inline": True},
        {"name": "OS", "value": _truncate(str(s.get("os", "?"))), "inline": True},
        {
            "name": "Logged-in users",
            "value": _truncate(", ".join(s.get("logged_in", [])) or "none detected"),
            "inline": True,
        },
        {
            "name": "Active connections",
            "value": str(s.get("active_connections", "?")),
            "inline": True,
        },
    ]
    if ev.suppressed_repeats:
        fields.append(
            {
                "name": "Coalesced",
                "value": f"+{ev.suppressed_repeats} duplicate events",
                "inline": True,
            }
        )

    payload = {
        "content": "@everyone" if cfg.mention_everyone else "",
        "embeds": [
            {
                "title": f"🚨 Honeyfile {ev.event_type}",
                "color": 15158332,
                "timestamp": ev.timestamp,
                "fields": fields,
                "footer": {"text": "honeyfile-monitor"},
            }
        ],
    }

    req = urllib.request.Request(
        cfg.webhook_url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "honeyfile-monitor"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            ok = resp.status in (200, 204)
            (log.info if ok else log.error)("Discord alert status %s", resp.status)
            return ok
    except OSError as e:
        log.error("Discord alert failed: %s", e)
        return False


def send_email(cfg: EmailConfig, ev: HoneyEvent) -> bool:
    if not cfg.usable:
        if cfg.enabled:
            log.warning("Email enabled but from/to/password incomplete — skipping")
        return False
    try:
        msg = MIMEMultipart()
        msg["From"] = cfg.from_addr
        msg["To"] = cfg.to_addr
        msg["Subject"] = f"🚨 Honeyfile {ev.event_type}: {ev.path}"
        msg.attach(MIMEText(format_console(ev), "plain"))

        with smtplib.SMTP(cfg.smtp_server, cfg.smtp_port, timeout=15) as server:
            server.starttls()
            server.login(cfg.from_addr, cfg.password)
            server.send_message(msg)
        log.info("Email alert sent")
        return True
    except (OSError, smtplib.SMTPException) as e:
        log.error("Email alert failed: %s", e)
        return False
