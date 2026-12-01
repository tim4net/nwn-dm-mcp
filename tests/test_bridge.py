#!/usr/bin/env python3
"""Bridge queue row-shape test against a scratch SQLite file.

Run: python3 tests/test_bridge.py
Asserts the exact row contract the server-side consumer polls:
columns, 'pending' status on insert, created_at format, and the
four DM action verbs used by the MCP bridge tools.
"""
import os
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                "src"))

from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402

EXPECTED_COLS = ["id", "created_at", "actor_tag", "action",
                 "target_tag", "location", "message", "param",
                 "status", "result", "sent_at"]


def main():
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.unlink(path)  # let BridgeQueue create it fresh
    try:
        q = BridgeQueue(path)
        ids = {
            "jump": q.enqueue("jump", target_tag="wp_entry"),
            "spawn": q.enqueue("spawn", location="area1:1:2:3",
                               param="nw_goblin"),
            "freeze": q.enqueue("freeze", target_tag="boss_01"),
            "inspect": q.enqueue("inspect", target_tag="door_01"),
        }
        conn = sqlite3.connect(path)
        cols = [d[1] for d in conn.execute(
            "PRAGMA table_info(bridge_action_queue)")]
        assert cols == EXPECTED_COLS, cols
        rows = conn.execute(
            "SELECT action, status, created_at, target_tag,"
            " location, param FROM bridge_action_queue"
            " ORDER BY id").fetchall()
        assert [r[0] for r in rows] == ["jump", "spawn", "freeze",
                                        "inspect"], rows
        for r in rows:
            assert r[1] == "pending", r
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:"
                                r"\d{2}", r[2]), r
        assert rows[0][3] == "wp_entry"
        assert rows[1][4] == "area1:1:2:3"
        assert rows[1][5] == "nw_goblin"
        assert rows[2][3] == "boss_01"
        back = q.row(ids["inspect"])
        assert back["action"] == "inspect" \
            and back["status"] == "pending", back
        q.close()
        print("bridge row-shape test: PASS "
              f"(4 rows, ids {sorted(ids.values())})")
        return 0
    finally:
        if os.path.exists(path):
            os.unlink(path)


if __name__ == "__main__":
    sys.exit(main())
