"""Manage guild_config and guild_members tables.

Guild-scoped game queries scope their results via the guild_linked_users
view defined in bot_schema.sql:

    WHERE username IN (SELECT username FROM guild_linked_users WHERE guild_id = ?)

This replaces the previous Python-side get_linked_usernames() roundtrip.
The view is the public interface; this module handles only membership writes
and config reads.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import ClassVar

from backend import db
from discord_bot.db.models import GuildConfig
from discord_bot.db.types import DiscordId, GuildId, Username, _Row


def _row_to_config(row: _Row) -> GuildConfig:
    raw_channel = row["announce_channel_id"]
    raw_role = row["linked_role_id"]
    return GuildConfig(
        guild_id=GuildId(str(row["guild_id"])),
        announce_channel_id=DiscordId(str(raw_channel)) if raw_channel is not None else None,
        linked_role_id=DiscordId(str(raw_role)) if raw_role is not None else None,
        leaderboard_post=bool(row["leaderboard_post"]),
    )


class GuildDB:
    """Query interface for guild_config and guild_members tables."""

    CONFIG_TABLE: ClassVar[str] = "guild_config"
    MEMBERS_TABLE: ClassVar[str] = "guild_members"

    # ── Config ─────────────────────────────────────────────────────────────

    async def get_config(self, guild_id: GuildId) -> GuildConfig | None:
        """Fetch the current configuration for a guild, or None if unconfigured."""
        row = await db.fetchone(
            "SELECT * FROM guild_config WHERE guild_id = ?",
            (guild_id,),
        )
        return _row_to_config(row) if row else None

    async def set_announce_channel(self, guild_id: GuildId, channel_id: DiscordId | None) -> None:
        """Set or clear the announcements channel for a guild."""
        async with db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO guild_config(guild_id, announce_channel_id)
                VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE
                    SET announce_channel_id = excluded.announce_channel_id
                """,
                (guild_id, channel_id),
            )

    async def set_linked_role(self, guild_id: GuildId, role_id: DiscordId | None) -> None:
        """Set or clear the role auto-assigned when a member links their account."""
        async with db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO guild_config(guild_id, linked_role_id)
                VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE
                    SET linked_role_id = excluded.linked_role_id
                """,
                (guild_id, role_id),
            )

    async def set_leaderboard_post(self, guild_id: GuildId, *, enabled: bool) -> None:
        """Enable or disable the Sunday auto-digest for a guild."""
        async with db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO guild_config(guild_id, leaderboard_post)
                VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE
                    SET leaderboard_post = excluded.leaderboard_post
                """,
                (guild_id, int(enabled)),
            )

    # ── Members ────────────────────────────────────────────────────────────

    async def add_member(self, guild_id: GuildId, discord_id: DiscordId) -> None:
        """Record a linked member in the guild cache.

        No-ops if the pair already exists. Raises IntegrityError if discord_id
        is not yet in discord_users — only call this after a successful link().
        """
        async with db.transaction() as conn:
            await conn.execute(
                "INSERT OR IGNORE INTO guild_members(guild_id, discord_id) VALUES (?, ?)",
                (guild_id, discord_id),
            )

    async def remove_member(self, guild_id: GuildId, discord_id: DiscordId) -> None:
        """Remove a member from the guild cache on a member_remove Discord event."""
        async with db.transaction() as conn:
            await conn.execute(
                "DELETE FROM guild_members WHERE guild_id = ? AND discord_id = ?",
                (guild_id, discord_id),
            )

    async def get_announce_channels_for_username(self, username: Username) -> list[DiscordId]:
        """Return announce_channel_ids for guilds where `username` is a linked member."""
        rows = await db.fetchall(
            """
            SELECT gc.announce_channel_id
            FROM guild_config gc
            JOIN guild_members gm ON gm.guild_id = gc.guild_id
            JOIN discord_users du ON du.discord_id = gm.discord_id
            WHERE du.username = ? AND gc.announce_channel_id IS NOT NULL
            """,
            (username,),
        )
        return [DiscordId(str(r["announce_channel_id"])) for r in rows]

    async def bulk_add_members(self, guild_id: GuildId, discord_ids: Iterable[DiscordId]) -> None:
        """Populate the guild cache from a Discord API member list in one query.

        Selects from discord_users so only linked members are inserted —
        unlinked discord_ids are filtered at the SQL level, not the call site.
        Safe to re-run; INSERT OR IGNORE skips existing pairs.
        """
        ids = list(discord_ids)
        if not ids:
            return
        placeholders = ",".join("?" * len(ids))
        async with db.transaction() as conn:
            await conn.execute(
                f"""
                INSERT OR IGNORE INTO guild_members(guild_id, discord_id)
                SELECT ?, discord_id FROM discord_users WHERE discord_id IN ({placeholders})
                """,
                (guild_id, *ids),
            )
