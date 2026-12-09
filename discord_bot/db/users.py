"""Manage the discord_users table."""

from __future__ import annotations

from typing import ClassVar, cast

from backend import db
from discord_bot.db.models import DiscordUser
from discord_bot.db.types import DiscordId, NotifyTier, UnixTimestamp, Username, _Row


def _row_to_user(row: _Row) -> DiscordUser:
    return DiscordUser(
        discord_id=DiscordId(str(row["discord_id"])),
        username=Username(str(row["username"])),
        notify_tier=cast(NotifyTier, row["notify_tier"]),
        flex_opt_in=bool(row["flex_opt_in"]),
        last_delivered_ts=UnixTimestamp(int(str(row["last_delivered_ts"]))),
        linked_at=UnixTimestamp(int(str(row["linked_at"]))),
    )


class DiscordUsersDB:
    """Query interface for the discord_users table."""

    TABLE: ClassVar[str] = "discord_users"

    async def link(self, discord_id: DiscordId, username: Username) -> DiscordUser:
        """Link a Discord account to a game username, replacing any existing link. linked_at is preserved on re-link so /newblood reflects original join date."""
        async with db.transaction() as conn:
            cur = await conn.execute(
                """
                INSERT INTO discord_users(discord_id, username)
                VALUES (?, ?)
                ON CONFLICT(discord_id) DO UPDATE
                    SET username = excluded.username
                RETURNING *
                """,
                (discord_id, username),
            )
            row = await cur.fetchone()
        assert row is not None
        return _row_to_user(row)

    async def unlink(self, discord_id: DiscordId) -> bool:
        """Remove a link and return True if a row was deleted."""
        async with db.transaction() as conn:
            cur = await conn.execute(
                "DELETE FROM discord_users WHERE discord_id = ? RETURNING discord_id",
                (discord_id,),
            )
            deleted = await cur.fetchone() is not None
        return deleted

    async def get_by_discord_id(self, discord_id: DiscordId) -> DiscordUser | None:
        """Fetch a linked user by their Discord snowflake ID."""
        row = await db.fetchone(
            "SELECT * FROM discord_users WHERE discord_id = ?",
            (discord_id,),
        )
        return _row_to_user(row) if row else None

    async def get_by_username(self, username: Username) -> DiscordUser | None:
        """Fetch a linked user by their game username."""
        row = await db.fetchone(
            "SELECT * FROM discord_users WHERE username = ?",
            (username,),
        )
        return _row_to_user(row) if row else None

    async def set_notify_tier(self, discord_id: DiscordId, tier: NotifyTier) -> None:
        """Set the notification verbosity tier for a user."""
        async with db.transaction() as conn:
            await conn.execute(
                "UPDATE discord_users SET notify_tier = ? WHERE discord_id = ?",
                (tier, discord_id),
            )

    async def set_flex_opt_in(self, discord_id: DiscordId, *, enabled: bool) -> None:
        """Enable or disable the flex-brag opt-in for a user."""
        async with db.transaction() as conn:
            await conn.execute(
                "UPDATE discord_users SET flex_opt_in = ? WHERE discord_id = ?",
                (int(enabled), discord_id),
            )

    async def get_notify_followers(self, username: Username) -> list[DiscordId]:
        """Return discord_ids of users following `username` with notify_tier >= 2."""
        rows = await db.fetchall(
            """
            SELECT du.discord_id
            FROM user_follows uf
            JOIN discord_users du ON du.username = uf.from_user
            WHERE uf.to_user = ? AND du.notify_tier >= 2
            """,
            (username,),
        )
        return [DiscordId(str(r["discord_id"])) for r in rows]

    async def advance_watermark(self, discord_id: DiscordId, ts: UnixTimestamp) -> None:
        """Advance the notification delivery watermark after a successful poll cycle."""
        async with db.transaction() as conn:
            await conn.execute(
                "UPDATE discord_users SET last_delivered_ts = ? WHERE discord_id = ?",
                (ts, discord_id),
            )
