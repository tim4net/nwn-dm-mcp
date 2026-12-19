#!/usr/bin/env python3
"""Bridge queue row-shape test against a scratch SQLite file.

Run: python3 tests/test_bridge.py
Asserts the exact row contract the server-side consumer polls:
columns, 'pending' status on insert, created_at format, and the
five DM action verbs used by the MCP bridge tools.
"""
import os
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                "src"))

from nwn_dm_mcp import bridge as bridge_mod  # noqa: E402
from nwn_dm_mcp.bridge import BridgeError, BridgeQueue  # noqa: E402
from nwn_dm_mcp.server import TOOLS, ToolError, tool_freeze, tool_give, tool_inspect  # noqa: E402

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
            "give": q.enqueue("give", target_tag="Lueur",
                              message="1", param="nw_it_medkit001"),
        }
        conn = sqlite3.connect(path)
        cols = [d[1] for d in conn.execute(
            "PRAGMA table_info(bridge_action_queue)")]
        assert cols == EXPECTED_COLS, cols
        rows = conn.execute(
            "SELECT action, status, created_at, target_tag,"
            " location, param, message FROM bridge_action_queue"
            " ORDER BY id").fetchall()
        assert [r[0] for r in rows] == ["jump", "spawn", "freeze",
                                        "inspect", "give"], rows
        for r in rows:
            assert r[1] == "pending", r
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:"
                                r"\d{2}", r[2]), r
        assert rows[0][3] == "wp_entry"
        assert rows[1][4] == "area1:1:2:3"
        assert rows[1][5] == "nw_goblin"
        assert rows[2][3] == "boss_01"
        # give row contract: param=resref, message=stack,
        # target_tag=recipient (PC name allowed)
        assert rows[4][3] == "Lueur" and rows[4][5] == "nw_it_medkit001" \
            and rows[4][6] == "1", rows[4]
        back = q.row(ids["inspect"])
        assert back["action"] == "inspect" \
            and back["status"] == "pending", back
        q.close()
        # dm_inspect nth: garbage refuses tool-side before enqueue
        # (consumer refuses too; a queued garbage row would only
        # fail a heartbeat later). Valid nth rides in param.
        for bad in ({"target_tag": "door_01", "nth": "2"},
                    {"target_tag": "door_01", "nth": -1},
                    {"target_tag": "door_01", "nth": True},
                    {"target_tag": "door_01", "nth": 1.5},
                    # Consumer IsIntegerString caps nth at 9
                    # digits ("bad nth" before resolution);
                    # a 10+-digit nth is a doomed row (#90).
                    {"target_tag": "door_01",
                     "nth": 1000000000},
                    {"target_tag": "door_01",
                     "nth": 10 ** 30}):
            try:
                tool_inspect(bad)
            except ToolError:
                pass
            else:
                raise AssertionError(f"tool_inspect accepted {bad!r}")
        os.environ["NWN_BRIDGE_DB"] = path
        try:
            tool_inspect({"target_tag": "door_01", "nth": 2})
        finally:
            del os.environ["NWN_BRIDGE_DB"]
        conn2 = sqlite3.connect(path)
        nth_row = conn2.execute(
            "SELECT action, param FROM bridge_action_queue"
            " ORDER BY id DESC LIMIT 1").fetchone()
        assert nth_row == ("inspect", "2"), nth_row
        # Boundary: the largest 9-digit nth is consumer-legal
        # (existence is the consumer call) and queues verbatim.
        os.environ["NWN_BRIDGE_DB"] = path
        try:
            tool_inspect({"target_tag": "door_01",
                          "nth": 999999999})
        finally:
            del os.environ["NWN_BRIDGE_DB"]
        nth_row = conn2.execute(
            "SELECT action, param FROM bridge_action_queue"
            " ORDER BY id DESC LIMIT 1").fetchone()
        assert nth_row == ("inspect", "999999999"), nth_row
        # dm_freeze description states the param contract verbatim
        # (unfreeze-by-0 must be discoverable from the tool surface).
        freeze = [x for x in TOOLS if x["name"] == "dm_freeze"][0]
        for frag in ("empty = indefinite", "'0' = ",
                     "unfreeze", "positive number = seconds",
                     "anything else refuses"):
            assert frag in freeze["description"], freeze["description"]
        inspect_tool = [x for x in TOOLS
                        if x["name"] == "dm_inspect"][0]
        assert "nth" in inspect_tool["inputSchema"]["properties"]
        assert inspect_tool["inputSchema"]["properties"][
            "nth"]["maximum"] == 999999999
        # dm_give tool-side validation: refusals raise before enqueue
        for bad in ({}, {"resref": "nw_it_medkit001"},
                    {"target_tag": "Lueur"},
                    {"resref": "nw_it_medkit001", "target_tag": "Lueur",
                     "stack": 0},
                    {"resref": "nw_it_medkit001", "target_tag": "Lueur",
                     "stack": "3"},
                    {"resref": "nw_it_medkit001", "target_tag": "Lueur",
                     "stack": 101},
                    # Consumer hard-refuses resref >16 chars;
                    # refuse before enqueue, like the stack bound.
                    {"resref": "a" * 17, "target_tag": "Lueur"},
                    {"resref": 7, "target_tag": "Lueur"}):
            try:
                tool_give(bad)
            except ToolError:
                pass
            else:
                raise AssertionError(f"tool_give accepted {bad!r}")
        assert "dm_give" in [t["name"] for t in TOOLS]
        # dm_freeze param validation: the consumer hard-refuses
        # a non-numeric or negative duration ("bad duration",
        # DoDmFreeze) before touching state; refuse before
        # enqueue so no doomed row is minted (#90).
        for bad_param in ("abc", "5s", "-5", "-0.5", "+5",
                          "1e3", " 5", "-", ".", "1.2.3",
                          30, 0, True, ["5"]):
            try:
                tool_freeze({"target_tag": "boss_01",
                             "param": bad_param})
            except ToolError:
                pass
            else:
                raise AssertionError(
                    f"tool_freeze accepted param {bad_param!r}")
        # Legal durations queue verbatim: omitted/empty =
        # indefinite, '0'/'-0' = unfreeze (StringToFloat("-0")
        # is 0.0, not < 0), positive = seconds.
        os.environ["NWN_BRIDGE_DB"] = path
        try:
            for good_param in (None, "", "0", "-0", "30",
                               "1.5", ".5", "5."):
                args = {"target_tag": "boss_01"}
                if good_param is not None:
                    args["param"] = good_param
                res = tool_freeze(args)
                assert res["isError"] is False, (good_param, res)
        finally:
            del os.environ["NWN_BRIDGE_DB"]
        conn3 = sqlite3.connect(path)
        freeze_params = [r[0] for r in conn3.execute(
            "SELECT param FROM bridge_action_queue"
            " WHERE action = 'freeze' ORDER BY id")]
        # Leading None is the row-shape freeze row above.
        assert freeze_params == [None, None, "", "0", "-0",
                                 "30", "1.5", ".5",
                                 "5."], freeze_params
        # --- #303 residual hardening ---
        def expect_bridge_error(fn, label):
            try:
                fn()
            except BridgeError:
                return
            raise AssertionError(f"{label} did not raise BridgeError")

        # Class 1: private/temporary/non-str DB paths refuse
        # before connecting (a queued row nobody polls is a
        # false success).
        for bad_path in (":memory:", "", "   ", None, 7, b"x.db"):
            expect_bridge_error(
                lambda p=bad_path: BridgeQueue(p),
                f"BridgeQueue({bad_path!r})")
        # Class 4: pre-existing incompatible queue table refuses
        # by name at construction, not later on enqueue/row.
        fd2, wrong = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd2)
        try:
            wconn = sqlite3.connect(wrong)
            wconn.execute(
                "CREATE TABLE bridge_action_queue "
                "(id INTEGER PRIMARY KEY, action TEXT)")
            wconn.commit()
            wconn.close()
            expect_bridge_error(lambda: BridgeQueue(wrong),
                                "wrong-schema BridgeQueue")
            # A view with the queue name is not a queue table.
            os.unlink(wrong)
            wconn = sqlite3.connect(wrong)
            wconn.execute(
                "CREATE VIEW bridge_action_queue AS SELECT 1 AS id")
            wconn.commit()
            wconn.close()
            expect_bridge_error(lambda: BridgeQueue(wrong),
                                "view BridgeQueue")
        finally:
            if os.path.exists(wrong):
                os.unlink(wrong)
        # Class 3: explicit busy timeout for poll-vs-consumer.
        q2 = BridgeQueue(path)
        assert q2._conn.execute(
            "PRAGMA busy_timeout").fetchone()[0] >= 1000
        # Class 6: writer-side field contract.
        for label, kwargs in (
                ("empty action", {"action": ""}),
                ("blank action", {"action": "  "}),
                ("non-str action", {"action": 7}),
                ("None actor", {"action": "jump",
                                "actor_tag": None}),
                ("int target", {"action": "jump",
                                "target_tag": 7}),
                ("bytes message", {"action": "give",
                                   "message": b"1"}),
                ("huge message", {"action": "give",
                                  "message": "x" * 100000}),
                ("huge param", {"action": "spawn",
                                "param": "x" * 100000})):
            expect_bridge_error(
                lambda k=kwargs: q2.enqueue(**k), label)
        # Class 7: row id must be a real in-range int.
        legal_id = q2.enqueue("inspect", target_tag="door_01")
        assert q2.row(legal_id)["action"] == "inspect"
        assert q2.row(0) is None  # in-range miss stays a miss
        for bad_id in ("1", 1.0, True, None, 2 ** 63,
                       -(2 ** 63) - 1):
            expect_bridge_error(lambda i=bad_id: q2.row(i),
                                f"row({bad_id!r})")
        # Class 5: failed insert leaves no phantom row on reuse.
        tconn = sqlite3.connect(path)
        tconn.execute(
            "CREATE TRIGGER fail_jump BEFORE INSERT ON "
            "bridge_action_queue WHEN NEW.action = 'jump' "
            "BEGIN SELECT RAISE(ABORT, 'nope'); END")
        tconn.commit()
        tconn.close()
        expect_bridge_error(
            lambda: q2.enqueue("jump", target_tag="wp_entry"),
            "trigger-aborted enqueue")
        tconn = sqlite3.connect(path)
        tconn.execute("DROP TRIGGER fail_jump")
        tconn.commit()
        before = tconn.execute(
            "SELECT COUNT(*) FROM bridge_action_queue "
            "WHERE action = 'jump'").fetchone()[0]
        tconn.close()
        q2.enqueue("jump", target_tag="wp_entry")
        tconn = sqlite3.connect(path)
        after = tconn.execute(
            "SELECT COUNT(*) FROM bridge_action_queue "
            "WHERE action = 'jump'").fetchone()[0]
        tconn.close()
        assert after == before + 1, (before, after)
        # Class 5: commit failure rolls back (fake connection).
        class CommitFailConn:
            def __init__(self):
                self.rolled_back = False

            def execute(self, *a):
                class Cur:
                    lastrowid = 1
                return Cur()

            def commit(self):
                raise sqlite3.OperationalError("commit boom")

            def rollback(self):
                self.rolled_back = True

            def close(self):
                pass
        real_conn = q2._conn
        fake = CommitFailConn()
        q2._conn = fake
        expect_bridge_error(lambda: q2.enqueue("jump"),
                            "commit-failure enqueue")
        assert fake.rolled_back
        q2._conn = real_conn
        # Class 2: row()/close() stay inside BridgeError.
        q2.close()
        q2.close()  # idempotent
        expect_bridge_error(lambda: q2.row(legal_id),
                            "row after close")
        expect_bridge_error(lambda: q2.enqueue("jump"),
                            "enqueue after close")
        # Class 5: __init__ failure closes the connection.
        closed = []
        real_connect = bridge_mod.sqlite3.connect

        class InitFailConn:
            def execute(self, sql, *a):
                self._sql = sql
                return self

            def fetchall(self):
                # Legal schema, so construction reaches commit.
                return [(i, name, typ, nn, None, pk)
                        for i, (name, typ, nn, pk) in enumerate(
                            bridge_mod._QUEUE_SCHEMA)]

            def commit(self):
                raise sqlite3.OperationalError("init boom")

            def rollback(self):
                pass

            def close(self):
                closed.append(True)
        bridge_mod.sqlite3.connect = lambda *a, **k: InitFailConn()
        try:
            expect_bridge_error(lambda: BridgeQueue(path),
                                "init commit failure")
        finally:
            bridge_mod.sqlite3.connect = real_connect
        assert closed == [True], closed
        print("bridge row-shape test: PASS "
              f"(5 rows, ids {sorted(ids.values())}, "
              "dm_give validation ok)")
        return 0
    finally:
        if os.path.exists(path):
            os.unlink(path)


if __name__ == "__main__":
    sys.exit(main())
