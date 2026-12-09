"""Nominal types and protocols shared across all bot-database modules.

Using NewType for DiscordId, GuildId, Username, and UnixTimestamp encodes
the invariant that these are not interchangeable plain strings or ints — the
type checker rejects a GuildId where a DiscordId is expected, catching an
entire class of argument-transposition bugs at analysis time rather than
at runtime.

Literal aliases for NotifyTier and GoalMetric mirror the CHECK constraints
in the schema; invalid values become static errors before they reach SQLite.
"""

from __future__ import annotations

from typing import Literal, NewType, Protocol, overload


# ── Nominal string types ───────────────────────────────────────────────────────

DiscordId = NewType("DiscordId", str)
"""A Discord snowflake ID.

Distinct from GuildId and Username even though all are stored as TEXT.
"""

GuildId = NewType("GuildId", str)
"""A Discord guild (server) snowflake ID."""

Username = NewType("Username", str)
"""A game-account username — the primary key of the game DB users table."""


# ── Nominal int types ──────────────────────────────────────────────────────────

UnixTimestamp = NewType("UnixTimestamp", int)
"""A Unix epoch timestamp in whole seconds, as stored by UNIXEPOCH()."""


# ── Constrained value aliases ──────────────────────────────────────────────────

type NotifyTier = Literal[1, 2, 3, 4]
"""Notification verbosity level stored in discord_users.notify_tier.

Mirrors CHECK(notify_tier BETWEEN 1 AND 4) in the schema.
"""

type GoalMetric = Literal["correct", "attempts", "matches", "wins"]
"""The measurable quantity tracked by a guild goal.

Mirrors CHECK(metric IN (...)) in the schema.
"""


# ── Protocol ───────────────────────────────────────────────────────────────────

class _Row(Protocol):
    """Structural type for an aiosqlite / sqlite3 Row with named-column access.

    Using a Protocol rather than importing aiosqlite.Row directly keeps DB
    modules free of a hard aiosqlite import at the conversion-function level
    and satisfies python.txt "Prefer Protocols for Arguments".
    """

    @overload
    def __getitem__(self, key: int | str, /) -> object: ...
    @overload
    def __getitem__(self, key: slice, /) -> tuple[object, ...]: ...
    def __getitem__(self, key: int | str | slice, /) -> object | tuple[object, ...]:
        """Return the column value for the given column name, index, or slice."""
        ...
