"""Configuration: config.toml for settings, env vars / .env for secrets.

Precedence for secrets (highest wins):
    1. Real environment variables (HONEYFILE_*)
    2. .env file next to config.toml
    3. Values in config.toml itself (allowed, but discouraged)
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ENV_DISCORD_WEBHOOK = "HONEYFILE_DISCORD_WEBHOOK_URL"
ENV_EMAIL_PASSWORD = "HONEYFILE_EMAIL_PASSWORD"

DECOY_TYPES = ("xlsx", "docx", "csv", "txt")


class ConfigError(Exception):
    """Raised when the config file is missing or invalid."""


@dataclass
class Honeyfile:
    path: Path
    type: str = "txt"


@dataclass
class DiscordConfig:
    enabled: bool = False
    webhook_url: str = ""
    mention_everyone: bool = False

    @property
    def usable(self) -> bool:
        return (
            self.enabled
            and self.webhook_url.startswith("https://discord.com/api/webhooks/")
            and "CHANGE_ME" not in self.webhook_url
        )


@dataclass
class EmailConfig:
    enabled: bool = False
    from_addr: str = ""
    to_addr: str = ""
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 587
    password: str = ""

    @property
    def usable(self) -> bool:
        return self.enabled and bool(self.from_addr and self.to_addr and self.password)


@dataclass
class Config:
    honeyfiles: list[Honeyfile] = field(default_factory=list)
    cooldown_seconds: float = 10.0
    log_file: Path = Path("~/.honeyfile/events.jsonl").expanduser()
    db_file: Path = Path("~/.honeyfile/events.db").expanduser()
    discord: DiscordConfig = field(default_factory=DiscordConfig)
    email: EmailConfig = field(default_factory=EmailConfig)

    @property
    def honeypaths(self) -> set[Path]:
        return {h.path for h in self.honeyfiles}


def load_dotenv(path: Path) -> dict[str, str]:
    """Minimal .env parser (KEY=VALUE lines). Does not override real env vars."""
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded[key] = value
    return loaded


def load(config_path: str | Path) -> Config:
    config_path = Path(config_path).expanduser()
    if not config_path.is_file():
        raise ConfigError(
            f"Config not found: {config_path}\n"
            f"Run `honeyfile init` to create one."
        )

    # Secrets from a .env sitting next to the config file
    load_dotenv(config_path.parent / ".env")

    with open(config_path, "rb") as f:
        try:
            raw = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"Invalid TOML in {config_path}: {e}") from e

    cfg = Config()

    mon = raw.get("monitor", {})
    cfg.cooldown_seconds = float(mon.get("cooldown_seconds", cfg.cooldown_seconds))
    cfg.log_file = Path(mon.get("log_file", str(cfg.log_file))).expanduser()
    cfg.db_file = Path(mon.get("db_file", str(cfg.db_file))).expanduser()

    for entry in raw.get("honeyfiles", []):
        if "path" not in entry:
            raise ConfigError("Every [[honeyfiles]] entry needs a `path`")
        ftype = entry.get("type", "txt").lower()
        if ftype not in DECOY_TYPES:
            raise ConfigError(
                f"Unknown honeyfile type '{ftype}' (choose from {', '.join(DECOY_TYPES)})"
            )
        cfg.honeyfiles.append(Honeyfile(path=Path(entry["path"]).expanduser(), type=ftype))

    if not cfg.honeyfiles:
        raise ConfigError("Config defines no [[honeyfiles]] — nothing to watch")

    dis = raw.get("alerts", {}).get("discord", {})
    cfg.discord = DiscordConfig(
        enabled=bool(dis.get("enabled", False)),
        webhook_url=os.environ.get(ENV_DISCORD_WEBHOOK, dis.get("webhook_url", "")),
        mention_everyone=bool(dis.get("mention_everyone", False)),
    )

    em = raw.get("alerts", {}).get("email", {})
    cfg.email = EmailConfig(
        enabled=bool(em.get("enabled", False)),
        from_addr=em.get("from_addr", ""),
        to_addr=em.get("to_addr", ""),
        smtp_server=em.get("smtp_server", "smtp.gmail.com"),
        smtp_port=int(em.get("smtp_port", 587)),
        password=os.environ.get(ENV_EMAIL_PASSWORD, em.get("password", "")),
    )

    return cfg
