#!/usr/bin/env python3
"""World-DB placement + bridge movement test: against a
temp SQLite DB with the module's two tables, the server
helpers must seed a missing location record (and only
then), queue a bridge move the way the module consumer
reads it (actor_tag + "area:x:y:z" location), and the
bridge move watch must report arrival when the record
moves - here a thread plays the module: it marks the
queue row done and writes the destination into the
location record.

Run: python3 tests/test_world_bridge.py
"""
import os
import sqlite3
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402

SCHEMA = """
CREATE TABLE arc1_player_location (
    account TEXT, charname TEXT, area_tag TEXT,
    area_resref TEXT, x REAL, y REAL, z REAL,
    facing REAL, updated_at TEXT,
    PRIMARY KEY (account, charname));
CREATE TABLE bridge_action_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT, actor_tag TEXT, action TEXT NOT NULL,
    target_tag TEXT, location TEXT, message TEXT,
    param TEXT, status TEXT NOT NULL, result TEXT,
    sent_at TEXT);
"""


def main():
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    cfg = {"db": path, "account": "acct", "charname": "Char",
           "bridge_tag": "RGX_PC9", "entry_area": "start_area",
           "entry_x": 54.0, "entry_y": 34.0}

    # No record -> seed -> record at the entry point; a
    # second seed is a no-op (INSERT OR IGNORE).
    assert server._world_location(path, "acct", "Char") is None
    assert server._world_seed_location(cfg) is True
    loc = server._world_location(path, "acct", "Char")
    assert (loc["x"], loc["y"]) == (54.0, 34.0), loc
    assert loc["area_tag"] == "start_area"
    assert server._world_seed_location(cfg) is False

    # Simulate the module: consume the queue row, walk the
    # creature, write the new position into the record.
    def module():
        for _ in range(100):
            con = sqlite3.connect(path, timeout=10)
            row = con.execute(
                "SELECT id, location FROM bridge_action_queue"
                " WHERE status = 'pending'").fetchone()
            if row:
                rid, locstr = row
                _area, xs, ys, _zs = locstr.split(":")
                con.execute(
                    "UPDATE bridge_action_queue SET"
                    " status = 'done', result = 'done: move'"
                    " WHERE id = ?", (rid,))
                con.execute(
                    "UPDATE arc1_player_location SET x = ?,"
                    " y = ?, updated_at = datetime('now')"
                    " WHERE account = 'acct'",
                    (float(xs), float(ys)))
                con.commit()
                con.close()
                return
            con.close()
            time.sleep(0.2)
        raise AssertionError("module never saw the queue row")

    t = threading.Thread(target=module, daemon=True)
    t.start()
    res = server._player_move_bridge(cfg, 48.0, 40.0, 0.0,
                                     timeout=60.0)
    t.join(timeout=5)
    assert res["outcome"] == "arrived", res
    assert res["from"] == (54.0, 34.0, 0.0), res
    assert res["end"] == (48.0, 40.0, 0.0), res
    assert res["bridge"]["status"] == "done", res

    # A refused row ends the watch with the module's reason.
    con = sqlite3.connect(path)
    con.execute(
        "INSERT INTO bridge_action_queue (created_at,"
        " actor_tag, action, status) VALUES"
        " (datetime('now'), 'RGX_PC9', 'move', 'pending')")
    con.commit()
    con.close()
    def last_row_id(*a):
        c = sqlite3.connect(path, timeout=10)
        try:
            return c.execute(
                "SELECT MAX(id) FROM bridge_action_queue"
            ).fetchone()[0]
        finally:
            c.close()

    orig = server._bridge_queue_move
    server._bridge_queue_move = last_row_id
    try:
        def refuser():
            time.sleep(1.0)
            c = sqlite3.connect(path, timeout=10)
            c.execute(
                "UPDATE bridge_action_queue SET"
                " status = 'refused', result = 'bad location'"
                " WHERE status = 'pending'")
            c.commit()
            c.close()
        threading.Thread(target=refuser, daemon=True).start()
        res = server._player_move_bridge(cfg, 1.0, 1.0, 0.0,
                                         timeout=30.0)
        assert res["outcome"] == "refused", res
        assert res["bridge"]["result"] == "bad location"
    finally:
        server._bridge_queue_move = orig
    os.unlink(path)
    print("world bridge: ok")


if __name__ == "__main__":
    main()
