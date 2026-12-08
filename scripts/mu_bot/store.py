"""SQLite state: Discord ↔ WarEra links, recons and who joined them.

Plain ``sqlite3``: a few rows, written on clicks, so blocking calls are fine even on a Pi.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    discord_id INTEGER PRIMARY KEY,
    warera_id  TEXT NOT NULL UNIQUE,
    username   TEXT NOT NULL,
    linked_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recons (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id   INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER,
    battle_id  TEXT NOT NULL,
    title      TEXT NOT NULL,
    bonus      REAL NOT NULL,
    food       TEXT NOT NULL,
    note       TEXT,
    started_by INTEGER NOT NULL,
    status     TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    closed_at  TEXT
);
-- at most one open recon at a time: the first must be closed before opening another
CREATE UNIQUE INDEX IF NOT EXISTS one_open_recon ON recons (status) WHERE status = 'open';
CREATE TABLE IF NOT EXISTS participants (
    recon_id   INTEGER NOT NULL REFERENCES recons(id),
    discord_id INTEGER NOT NULL,
    warera_id  TEXT NOT NULL,
    joined_at  TEXT NOT NULL,
    PRIMARY KEY (recon_id, discord_id)
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Link:
    discord_id: int
    warera_id: str
    username: str


@dataclass(frozen=True)
class Recon:
    id: int
    guild_id: int
    channel_id: int
    message_id: int | None
    battle_id: str
    title: str
    bonus: float
    food: str
    note: str | None
    started_by: int
    status: str  # "open" | "closed"
    created_at: str
    closed_at: str | None

    @property
    def is_open(self) -> bool:
        return self.status == "open"


class ReconAlreadyOpen(Exception):
    """Another recon is still open."""

    def __init__(self, recon: Recon) -> None:
        super().__init__(recon.id)
        self.recon = recon


class LinkTaken(Exception):
    """The WarEra account is already linked to another Discord user."""

    def __init__(self, owner: int) -> None:
        super().__init__(owner)
        self.owner = owner


class Store:
    def __init__(self, path: str) -> None:
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ------------------------------------------------------------------ links

    def link(self, discord_id: int, warera_id: str, username: str) -> None:
        row = self.db.execute(
            "SELECT discord_id FROM links WHERE warera_id = ?", (warera_id,)
        ).fetchone()
        if row and row["discord_id"] != discord_id:
            raise LinkTaken(row["discord_id"])
        with self.db:
            self.db.execute(
                "INSERT INTO links VALUES (?, ?, ?, ?) ON CONFLICT(discord_id) DO UPDATE SET "
                "warera_id = excluded.warera_id, username = excluded.username, "
                "linked_at = excluded.linked_at",
                (discord_id, warera_id, username, _now()),
            )

    def unlink(self, discord_id: int) -> bool:
        with self.db:
            return (
                self.db.execute("DELETE FROM links WHERE discord_id = ?", (discord_id,)).rowcount
                > 0
            )

    def get_link(self, discord_id: int) -> Link | None:
        row = self.db.execute(
            "SELECT discord_id, warera_id, username FROM links WHERE discord_id = ?",
            (discord_id,),
        ).fetchone()
        return Link(**dict(row)) if row else None

    # ----------------------------------------------------------------- recons

    def create_recon(
        self,
        *,
        guild_id: int,
        channel_id: int,
        battle_id: str,
        title: str,
        bonus: float,
        food: str,
        note: str | None,
        started_by: int,
    ) -> Recon:
        try:
            with self.db:
                cur = self.db.execute(
                    "INSERT INTO recons (guild_id, channel_id, battle_id, title, bonus, food, "
                    "note, started_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        guild_id,
                        channel_id,
                        battle_id,
                        title,
                        bonus,
                        food,
                        note,
                        started_by,
                        _now(),
                    ),
                )
        except sqlite3.IntegrityError:
            current = self.open_recon()
            if current is None:
                raise
            raise ReconAlreadyOpen(current) from None
        recon = self.get_recon(int(cur.lastrowid or 0))
        if recon is None:
            raise RuntimeError("recon not stored")
        return recon

    def set_message(self, recon_id: int, message_id: int) -> None:
        with self.db:
            self.db.execute("UPDATE recons SET message_id = ? WHERE id = ?", (message_id, recon_id))

    def close_recon(self, recon_id: int) -> None:
        with self.db:
            self.db.execute(
                "UPDATE recons SET status = 'closed', closed_at = ? "
                "WHERE id = ? AND status = 'open'",
                (_now(), recon_id),
            )

    def get_recon(self, recon_id: int) -> Recon | None:
        row = self.db.execute("SELECT * FROM recons WHERE id = ?", (recon_id,)).fetchone()
        return Recon(**dict(row)) if row else None

    def open_recon(self) -> Recon | None:
        rows = self.open_recons()
        return rows[0] if rows else None

    def open_recons(self) -> list[Recon]:
        rows = self.db.execute("SELECT * FROM recons WHERE status = 'open' ORDER BY id").fetchall()
        return [Recon(**dict(r)) for r in rows]

    # ----------------------------------------------------------- participants

    def join(self, recon_id: int, discord_id: int, warera_id: str) -> bool:
        """True if newly joined (or switched WarEra account), False if already in."""
        with self.db:
            cur = self.db.execute(
                "INSERT INTO participants VALUES (?, ?, ?, ?) "
                "ON CONFLICT(recon_id, discord_id) DO UPDATE SET warera_id = excluded.warera_id "
                "WHERE participants.warera_id != excluded.warera_id",
                (recon_id, discord_id, warera_id, _now()),
            )
            return cur.rowcount > 0

    def leave(self, recon_id: int, discord_id: int) -> bool:
        with self.db:
            return (
                self.db.execute(
                    "DELETE FROM participants WHERE recon_id = ? AND discord_id = ?",
                    (recon_id, discord_id),
                ).rowcount
                > 0
            )

    def participants(self, recon_id: int) -> dict[str, int]:
        """WarEra id → Discord id, in join order."""
        rows = self.db.execute(
            "SELECT warera_id, discord_id FROM participants WHERE recon_id = ? ORDER BY joined_at",
            (recon_id,),
        ).fetchall()
        return {r["warera_id"]: r["discord_id"] for r in rows}
