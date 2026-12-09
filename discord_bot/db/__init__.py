"""Bot database initialiser and query-module container.

Loads bot_schema.sql against the shared game database and exposes the
query modules as attributes.

Usage in bot startup:

    bot_db = BotDB()
    await bot_db.post_init()

    # Command handlers:
    user = await bot_db.users.get_by_discord_id(discord_id)
    cfg  = await bot_db.guilds.get_config(guild_id)
"""

from __future__ import annotations

from pathlib import Path

from backend import db
from discord_bot.db.guilds import GuildDB
from discord_bot.db.users import DiscordUsersDB

__all__ = ["BotDB"]

_BOT_SCHEMA = (Path(__file__).parent.parent / "bot_schema.sql").read_text()


class BotDB:
    """Container for all bot-owned query modules."""

    def __init__(self) -> None:
        self.users = DiscordUsersDB()
        self.guilds = GuildDB()

    async def post_init(self) -> None:
        """Apply bot_schema.sql to the shared game database."""
        async with db.transaction() as conn:
            await conn.executescript(_BOT_SCHEMA)
