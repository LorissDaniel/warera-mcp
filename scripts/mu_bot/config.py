"""Settings from environment variables, optionally loaded from a ``.env`` file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_env_file(path: Path) -> None:
    """KEY=value lines; real environment variables win. No dependency needed."""
    if not path.is_file():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def _discord_id(name: str, value: str) -> int:
    if not value.isdigit():
        raise SystemExit(f"{name}: {value!r} non è un id Discord (solo cifre, vedi il README)")
    return int(value)


def _ids(name: str) -> frozenset[int]:
    """Comma-separated Discord ids."""
    parts = [v.strip() for v in os.environ.get(name, "").split(",")]
    return frozenset(_discord_id(name, v) for v in parts if v)


def _id(name: str) -> int | None:
    value = os.environ.get(name, "").strip()
    return _discord_id(name, value) if value else None


@dataclass(frozen=True)
class Settings:
    token: str
    mu_id: str
    guild_id: int | None  # commands sync instantly to this server; None = global sync
    leader_role_ids: frozenset[int]  # may start and close recons, unlink others
    ping_role_id: int | None  # mentioned when a recon opens
    db_path: str

    def __repr__(self) -> str:  # never print the token
        return (
            f"Settings(mu_id={self.mu_id!r}, guild_id={self.guild_id}, "
            f"leader_role_ids={sorted(self.leader_role_ids)}, ping_role_id={self.ping_role_id}, "
            f"db_path={self.db_path!r})"
        )

    @classmethod
    def from_env(cls) -> Settings:
        load_env_file(Path(os.environ.get("MU_BOT_ENV", ".env")))
        missing = [k for k in ("DISCORD_TOKEN", "MU_ID") if not os.environ.get(k)]
        if missing:
            raise SystemExit(f"variabili mancanti: {', '.join(missing)} (vedi .env.example)")
        return cls(
            token=os.environ["DISCORD_TOKEN"],
            mu_id=os.environ["MU_ID"].strip(),
            guild_id=_id("GUILD_ID"),
            leader_role_ids=_ids("LEADER_ROLE_IDS"),
            ping_role_id=_id("PING_ROLE_ID"),
            db_path=os.environ.get("DB_PATH", "mu_bot.db"),
        )
