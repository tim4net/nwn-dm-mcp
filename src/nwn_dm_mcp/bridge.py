"""SQLite bridge queue writer.

DM actions that are impractical to reverse at the wire level are
routed server-side instead (SPIKE.md SS11): the MCP server writes
one row per action into the `bridge_action_queue` table of the
world database, and a server-side consumer (an NWNX/NWScript
poller on a ~6 s heartbeat) executes or refuses each row.

Row contract (mirrors the in-module queue exactly):

    id          INTEGER PRIMARY KEY AUTOINCREMENT
    created_at  TEXT  'YYYY-MM-DD HH:MM:SS' (UTC, SQLite
                      CURRENT_TIMESTAMP format)
    actor_tag   TEXT  creature tag to drive; empty = the
                      consumer's default actor (the stand-in for
                      inhabitant verbs; DM verbs default to the
                      DM avatar)
    action      TEXT NOT NULL  the verb ('jump', 'spawn', ...)
    target_tag  TEXT  target creature/placeable/waypoint tag
    location    TEXT  point as "area_tag:x:y:z"
    message     TEXT  free text (e.g. a speak line)
    param       TEXT  verb-specific parameter
    status      TEXT NOT NULL  'pending' on insert; the consumer
                      claims it ('processing') then moves it to
                      'done' or 'refused'
    result      TEXT  outcome / refusal reason (consumer-written)
    sent_at     TEXT  completion time (consumer-written)
"""
import os
import sqlite3
from datetime import datetime, timezone

QUEUE_TABLE = "bridge_action_queue"

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS bridge_action_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT,
    actor_tag TEXT,
    action TEXT NOT NULL,
    target_tag TEXT,
    location TEXT,
    message TEXT,
    param TEXT,
    status TEXT NOT NULL,
    result TEXT,
    sent_at TEXT
)
"""


class BridgeError(Exception):
    """Bridge write failed; message is safe to show."""


class BridgeQueue:
    def __init__(self, db_path: str):
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        if not os.path.isdir(parent):
            raise BridgeError(
                f"bridge DB directory does not exist: {parent}")
        try:
            self._conn = sqlite3.connect(db_path)
            self._conn.execute(CREATE_TABLE_SQL)
            self._conn.commit()
        except sqlite3.Error as e:
            raise BridgeError(
                f"cannot open bridge DB {db_path}: {e}") from e

    def enqueue(self, action: str, actor_tag: str = "",
                target_tag: str = None, location: str = None,
                message: str = None, param: str = None) -> int:
        """Insert one pending action row; returns its row id."""
        created_at = datetime.now(timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S")
        try:
            cur = self._conn.execute(
                "INSERT INTO bridge_action_queue "
                "(created_at, actor_tag, action, target_tag, "
                " location, message, param, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')",
                (created_at, actor_tag, action, target_tag,
                 location, message, param))
            self._conn.commit()
        except sqlite3.Error as e:
            raise BridgeError(f"bridge insert failed: {e}") from e
        return cur.lastrowid

    def row(self, row_id: int) -> dict:
        cur = self._conn.execute(
            "SELECT id, created_at, actor_tag, action, target_tag,"
            " location, message, param, status, result, sent_at"
            " FROM bridge_action_queue WHERE id = ?", (row_id,))
        r = cur.fetchone()
        if r is None:
            return None
        cols = [d[0] for d in cur.description]
        return dict(zip(cols, r))

    def close(self):
        self._conn.close()
