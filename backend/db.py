"""Database singleton — aiosqlite connection with WAL mode."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import aiosqlite

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from pathlib import Path

Row = sqlite3.Row

_state: dict[str, aiosqlite.Connection] = {}
_lock = asyncio.Lock()

_DDL = """
CREATE TABLE IF NOT EXISTS users (
    username           TEXT PRIMARY KEY,
    pw_hash            TEXT    NOT NULL,
    theme              TEXT    NOT NULL DEFAULT 'amber',
    bio                TEXT    NOT NULL DEFAULT '',
    visibility         TEXT    NOT NULL DEFAULT 'public'
                               CHECK(visibility IN ('public', 'private')),
    last_active        INTEGER NOT NULL DEFAULT 0,
    last_seen_activity INTEGER NOT NULL DEFAULT 0,
    suspended_until    INTEGER
) STRICT;

CREATE TABLE IF NOT EXISTS matches (
    id         INTEGER PRIMARY KEY,
    difficulty TEXT    NOT NULL,
    visibility TEXT    NOT NULL,
    ts         INTEGER NOT NULL DEFAULT (UNIXEPOCH())
) STRICT;

CREATE TABLE IF NOT EXISTS guess_log (
    id       INTEGER PRIMARY KEY,
    username TEXT    NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    match_id INTEGER          REFERENCES matches(id),
    word     TEXT    NOT NULL,
    correct  INTEGER NOT NULL CHECK(correct IN (0, 1)),
    wpm      REAL             CHECK(wpm IS NULL OR wpm >= 0),
    tier     TEXT    NOT NULL,
    streak   INTEGER NOT NULL DEFAULT 0 CHECK(streak >= 0),
    ts       INTEGER NOT NULL DEFAULT (UNIXEPOCH())
) STRICT;

CREATE TABLE IF NOT EXISTS match_results (
    id        INTEGER PRIMARY KEY,
    username  TEXT    NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    match_id  INTEGER NOT NULL REFERENCES matches(id),
    rank      INTEGER NOT NULL CHECK(rank >= 1),
    elo_after REAL    NOT NULL DEFAULT 1000.0,
    ts        INTEGER NOT NULL DEFAULT (UNIXEPOCH()),
    UNIQUE(username, match_id)
) STRICT;

CREATE TABLE IF NOT EXISTS user_follows (
    from_user TEXT    NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    to_user   TEXT    NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    ts        INTEGER NOT NULL DEFAULT (UNIXEPOCH()),
    PRIMARY KEY (from_user, to_user)
) STRICT, WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS user_blocks (
    from_user TEXT    NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    to_user   TEXT    NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    ts        INTEGER NOT NULL DEFAULT (UNIXEPOCH()),
    PRIMARY KEY (from_user, to_user)
) STRICT, WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS user_badges (
    username  TEXT    NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    badge     TEXT    NOT NULL,
    earned_at INTEGER NOT NULL DEFAULT (UNIXEPOCH()),
    PRIMARY KEY (username, badge)
) STRICT, WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS ix_gl_user_ts     ON guess_log(username, ts);
CREATE INDEX IF NOT EXISTS ix_gl_correct_wpm ON guess_log(username, wpm DESC) WHERE correct = 1;
CREATE INDEX IF NOT EXISTS ix_gl_word        ON guess_log(word);
CREATE INDEX IF NOT EXISTS ix_gl_match       ON guess_log(match_id) WHERE match_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_mr_user_ts     ON match_results(username, ts DESC);
CREATE INDEX IF NOT EXISTS ix_mr_match       ON match_results(match_id);
CREATE INDEX IF NOT EXISTS ix_fol_to         ON user_follows(to_user);
CREATE INDEX IF NOT EXISTS ix_blk_to         ON user_blocks(to_user);
CREATE INDEX IF NOT EXISTS ix_fol_ts         ON user_follows(ts);
CREATE INDEX IF NOT EXISTS ix_ub_ts          ON user_badges(earned_at);

CREATE VIEW IF NOT EXISTS user_stats AS
SELECT
    u.username,
    u.theme,
    u.bio,
    u.visibility,
    u.last_active,
    u.suspended_until,
    CASE WHEN u.suspended_until > UNIXEPOCH() THEN 1 ELSE 0 END AS is_suspended,
    mr.member_since                  AS member_since,
    COALESCE(mr_elo.elo,     1000.0) AS elo,
    COALESCE(mr.games,            0) AS games,
    COALESCE(mr.wins,             0) AS wins,
    COALESCE(gl.words,            0) AS words,
    COALESCE(gl.correct,          0) AS correct,
    ROUND(
        100.0 * COALESCE(gl.correct, 0)
              / NULLIF(COALESCE(gl.words, 0), 0),
    1)                               AS accuracy,
    COALESCE(gl.best_streak,      0) AS best_streak,
    COALESCE(gb.best_wpm,         0) AS best_wpm,
    COALESCE(gb.best_word,       '') AS best_word
FROM users u
LEFT JOIN (
    SELECT username,
           COUNT(*)                         AS games,
           COUNT(*) FILTER (WHERE rank = 1) AS wins,
           MIN(ts)                          AS member_since
    FROM match_results
    GROUP BY username
) mr ON mr.username = u.username
LEFT JOIN (
    -- Single MAX drives the bare-column trick; elo_after comes from the latest match row.
    SELECT username,
           MAX(ts)   AS _ts,
           elo_after AS elo
    FROM match_results
    GROUP BY username
) mr_elo ON mr_elo.username = u.username
LEFT JOIN (
    SELECT username,
           COUNT(*)                              AS words,
           COUNT(*) FILTER (WHERE correct = 1)  AS correct,
           MAX(streak)                           AS best_streak
    FROM guess_log
    GROUP BY username
) gl ON gl.username = u.username
LEFT JOIN (
    SELECT username,
           MAX(wpm) AS best_wpm,
           word     AS best_word
    FROM guess_log
    WHERE correct = 1
    GROUP BY username
) gb ON gb.username = u.username;

CREATE VIEW IF NOT EXISTS word_stats AS
SELECT
    a.word,
    MIN(a.tier)                                                           AS tier,
    COUNT(*)                                                              AS attempts,
    COUNT(*) FILTER (WHERE a.correct = 1)                                AS correct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE a.correct = 1) / COUNT(*), 1)  AS accuracy,
    COUNT(DISTINCT a.username)                                            AS unique_players,
    b.fastest_wpm,
    b.fastest_by
FROM guess_log a
LEFT JOIN (
    -- Single MAX; bare username comes from the max-wpm correct-guess row.
    SELECT word, MAX(wpm) AS fastest_wpm, username AS fastest_by
    FROM guess_log
    WHERE correct = 1 AND tier != ''
    GROUP BY word
) b ON b.word = a.word
WHERE a.tier != ''
GROUP BY a.word;

CREATE VIEW IF NOT EXISTS user_tier_stats AS
SELECT
    username,
    tier,
    COUNT(*)                                                              AS attempts,
    COUNT(*) FILTER (WHERE correct = 1)                                  AS correct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE correct = 1) / COUNT(*), 1)    AS accuracy,
    MAX(wpm)                                                             AS best_wpm
FROM guess_log
WHERE tier != ''
GROUP BY username, tier;

CREATE VIEW IF NOT EXISTS daily_activity AS
SELECT
    username,
    DATE(ts, 'unixepoch')                      AS day,
    COUNT(*)                                   AS attempts,
    COUNT(*) FILTER (WHERE correct = 1)        AS correct
FROM guess_log
GROUP BY username, day;

CREATE VIEW IF NOT EXISTS activity_feed AS
    SELECT to_user  AS username, 'followed_by' AS type, from_user AS detail, ts
    FROM   user_follows
UNION ALL
    SELECT username, 'badge',  badge,          earned_at AS ts FROM user_badges
UNION ALL
    SELECT mr.username, 'match',
           json_object('id', mr.match_id, 'rank', mr.rank, 'elo', mr.elo_after,
                       'visibility', m.visibility),
           mr.ts
    FROM   match_results mr
    JOIN   matches m ON m.id = mr.match_id;

CREATE VIEW IF NOT EXISTS head_to_head AS
SELECT
    a.username                                         AS player,
    b.username                                         AS opponent,
    COUNT(*)                                           AS games,
    COUNT(*) FILTER (WHERE a.rank < b.rank)            AS wins,
    COUNT(*) FILTER (WHERE a.rank > b.rank)            AS losses
FROM match_results a
JOIN match_results b
    ON  a.match_id = b.match_id
    AND a.username != b.username
JOIN matches m ON m.id = a.match_id
WHERE m.visibility NOT IN ('private', 'local')
GROUP BY a.username, b.username;
"""


async def init(path: Path) -> None:
    conn = await aiosqlite.connect(path)
    conn.row_factory = sqlite3.Row
    await conn.execute("PRAGMA journal_mode = WAL")
    await conn.execute("PRAGMA foreign_keys = ON")
    await conn.execute("PRAGMA busy_timeout = 5000")
    await conn.execute("PRAGMA synchronous = NORMAL")
    await conn.execute("PRAGMA cache_size = -32000")
    await conn.execute("PRAGMA temp_store = MEMORY")
    await conn.executescript(_DDL)
    await conn.commit()
    _state["conn"] = conn


async def close() -> None:
    conn = _state.pop("conn", None)
    if conn:
        await conn.close()


def get() -> aiosqlite.Connection:
    try:
        return _state["conn"]
    except KeyError:
        msg = "db.init() not called"
        raise RuntimeError(msg) from None


async def fetchone(sql: str, params: tuple = ()) -> Row | None:
    cursor = await get().execute(sql, params)
    return await cursor.fetchone()


async def fetchall(sql: str, params: tuple = ()) -> list[Row]:
    return list(await get().execute_fetchall(sql, params))


async def execute(sql: str, params: tuple = ()) -> None:
    await get().execute(sql, params)


@asynccontextmanager
async def transaction() -> AsyncGenerator[aiosqlite.Connection, None]:
    """Serialize multi-statement read-modify-write sequences."""
    async with _lock:
        conn = get()
        try:
            yield conn
        except BaseException:
            await conn.rollback()
            raise
        else:
            await conn.commit()
