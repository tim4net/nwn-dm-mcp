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
import re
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


_INSPECT_RESULT_RE = re.compile(
    r"(?:RESULT:)?oid:(?P<oid>[0-9a-fA-F]+)"
    r"(?:\s+type:(?P<type>-?\d+))?"
    r"(?:\s+loc:(?P<area>[^:\s]*):"
    r"(?P<x>-?\d+(?:\.\d+)?):(?P<y>-?\d+(?:\.\d+)?):"
    r"(?P<z>-?\d+(?:\.\d+)?))?"
    r"(?:\s+nth:(?P<nth>\d+))?")

_INSPECT_DONE_RE = re.compile(
    r"done: inspect type=(?P<type>\S+)"
    r"(?:\s+oid:(?P<oid>[0-9a-fA-F]+))?"
    r".*?\barea=(?P<area>\S*)"
    r"\s+pos=\((?P<x>-?\d+(?:\.\d+)?),"
    r"(?P<y>-?\d+(?:\.\d+)?),(?P<z>-?\d+(?:\.\d+)?)\)"
    r"(?:.*?\bnth=(?P<nth>\d+))?")

_INSPECT_AREA_RE = re.compile(
    r"done: inspect type=area"
    r"(?:\s+oid:(?P<oid>[0-9a-fA-F]+))?"
    r"\s+tag=(?P<tag>\S+)"
    r"(?:.*?\bnth=(?P<nth>\d+))?")


def parse_inspect_result(result):
    """Parse a bridge inspect/spawn RESULT payload.

    Consumer form (rgx_bridge_poll): "RESULT:oid:<hex>
    type:<int> loc:<area_tag>:<x>:<y>:<z> nth:<n>" - the
    deployed consumer omits the RESULT: prefix (live
    row 2026-12-15: "oid:7ffffffe type:1
    loc:TheReachingWoodsSouth:28.72:117.74:0.00 nth:0"),
    so the prefix is optional here. ObjectToString
    renders the oid as bare hex, type/nth may be absent
    on older consumers, and loc coordinates may be
    negative. The reconciled consumer answers
    "done: inspect type=creature oid:<hex> tag=<tag>
    name=... area=<area> pos=(x,y,z) hp=<cur>/<max>
    pc=<0/1> nth=<n>" (area targets: "type=area
    oid:<hex> tag=<tag> ... nth=0", no position). The
    first reconciled build omitted the oid field
    (2026-12-15 tag->oid regression); rows from it still
    parse, with oid None.
    Returns {"oid": int or None, "type": int/str or
    None, "area_tag": str or None, "position": (x, y, z)
    or None, "nth": int or None}, or None when the
    payload is neither form (a refusal reason, an
    empty result, garbage)."""
    if not result:
        return None
    # Done-form first: it carries oid: too, and the RESULT
    # pattern would match that field alone and drop the
    # area/position/nth the done form carries.
    m2 = _INSPECT_DONE_RE.search(result)
    if m2 is not None:
        return {
            "oid": (int(m2.group("oid"), 16)
                    if m2.group("oid") is not None else None),
            "type": m2.group("type"),
            "area_tag": m2.group("area") or None,
            "position": (float(m2.group("x")),
                         float(m2.group("y")),
                         float(m2.group("z"))),
            "nth": (int(m2.group("nth"))
                    if m2.group("nth") is not None
                    else None),
        }
    m3 = _INSPECT_AREA_RE.search(result)
    if m3 is not None:
        return {
            "oid": (int(m3.group("oid"), 16)
                    if m3.group("oid") is not None else None),
            "type": "area",
            "area_tag": m3.group("tag") or None,
            "position": None,
            "nth": (int(m3.group("nth"))
                    if m3.group("nth") is not None
                    else None),
        }
    m = _INSPECT_RESULT_RE.search(result)
    if m is None:
        return None
    pos = None
    if m.group("x") is not None:
        pos = (float(m.group("x")), float(m.group("y")),
               float(m.group("z")))
    return {
        "oid": int(m.group("oid"), 16),
        "type": (int(m.group("type"))
                 if m.group("type") is not None else None),
        "area_tag": m.group("area") or None,
        "position": pos,
        "nth": (int(m.group("nth"))
                if m.group("nth") is not None else None),
    }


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
        except (sqlite3.Error, UnicodeEncodeError) as e:
            # A lone-surrogate path raises
            # UnicodeEncodeError, not sqlite3.Error.
            raise BridgeError(
                f"cannot open bridge DB {db_path!r}: {e}") from e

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
        except (sqlite3.Error, UnicodeEncodeError) as e:
            # A lone-surrogate field raises
            # UnicodeEncodeError from the sqlite
            # parameter binding, not sqlite3.Error:
            # it escaped every BridgeError wrap.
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
