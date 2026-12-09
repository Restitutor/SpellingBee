"""Typed return values for all bot-database queries.

Plain frozen dataclasses with no logic and no Discord imports.
Every DB module converts raw aiosqlite.Row objects into one of these
at the module boundary so callers never reference column-name strings.
"""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.db.types import (
    DiscordId,
    GuildId,
    GoalMetric,
    NotifyTier,
    UnixTimestamp,
    Username,
)


@dataclass(slots=True, frozen=True)
class DiscordUser:
    """A linked Discord account row."""

    discord_id: DiscordId
    username: Username
    notify_tier: NotifyTier
    flex_opt_in: bool
    last_delivered_ts: UnixTimestamp
    linked_at: UnixTimestamp


@dataclass(slots=True, frozen=True)
class GuildConfig:
    """Per-guild bot configuration."""

    guild_id: GuildId
    announce_channel_id: DiscordId | None
    linked_role_id: DiscordId | None
    leaderboard_post: bool


@dataclass(slots=True, frozen=True)
class GuildGoal:
    """A server's active collective goal."""

    id: int
    guild_id: GuildId
    metric: GoalMetric
    target: int
    start_ts: UnixTimestamp
    deadline_ts: UnixTimestamp | None
