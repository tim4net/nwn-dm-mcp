#!/usr/bin/env python3
"""World-DB placement + bridge movement test: against a
temp SQLite DB with the module's two tables, the server
helpers must seed a missing location record (and only
then), queue a bridge move the way the module consumer
reads it (actor_tag + "area:x:y:z" location), and the
bridge move watch must report arrival when the record
moves - here hooks and one real thread play the module:
they mark the queue row done and write the destination
into the location record.

Audit-hardened (#540): every verdict goes through
check()/check_eq()/expect_raises() with an explicit
counter, so the verdict and its count survive
python3 -O identically (bare asserts vanish there and
the old PASS print was unconditional); an AST self-check
pins zero bare asserts in this file. The full seed
record, queue row, and result dict are pinned exactly;
arrival-radius (1.0) and movement-threshold (0.05)
boundaries, timeout / stuck (65 s) / refused /
no-record / deleted-mid-watch outcomes are witnessed
deterministically with a fake clock seam (server.time
patched, restored in finally), which also pins the
3.0 s poll sleep. Arrival being area/z-blind (dist on
x/y only) is pinned as current intended behaviour.
The hand-copied SCHEMA column sets are pinned exactly
so drift from the module tables is a conscious edit.
Temp DB cleanup runs in finally.

Run: python3 tests/test_world_bridge.py
"""
import ast
import copy
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def expect_raises(exc_type, message, fn, label):
    CHECKS[0] += 1
    try:
        fn()
    except exc_type as exc:
        if str(exc) != message:
            raise AssertionError(
                "check failed: %s\n got: %r\nwant: %r"
                % (label, str(exc), message))
        return
    raise AssertionError(
        "check failed: %s (no %s raised)"
        % (label, exc_type.__name__))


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

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
RESULT_KEYS = {"outcome", "from", "destination", "end",
               "elapsed_s", "samples", "bridge_row", "bridge"}


class FakeTime:
    """Deterministic clock seam for _player_move_bridge:
    sleep(n) records n, advances the fake clock by n, and
    runs hook(sleep_index) so a leg can mutate the DB
    exactly as the module would between polls."""

    def __init__(self, hook=None):
        self.now = 1000.0
        self.sleeps = []
        self.hook = hook

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        if self.hook is not None:
            self.hook(len(self.sleeps))


def main():
    # AST self-check: zero bare asserts in this file.
    with open(os.path.abspath(__file__), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts in this file")

    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    try:
        run(path)
    finally:
        if os.path.exists(path):
            os.unlink(path)
    check(not os.path.exists(path), "temp DB cleaned up")
    print("world bridge: ok (%d checks)" % CHECKS[0])


def run(path):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.commit()

    # Class 8: hand-copied schema pinned exactly (name,
    # type, notnull, pk per column, in order).
    def columns(table):
        return [(r[1], r[2], r[3], r[5]) for r in con.execute(
            "PRAGMA table_info(%s)" % table)]
    check_eq(columns("arc1_player_location"), [
        ("account", "TEXT", 0, 1), ("charname", "TEXT", 0, 2),
        ("area_tag", "TEXT", 0, 0), ("area_resref", "TEXT", 0, 0),
        ("x", "REAL", 0, 0), ("y", "REAL", 0, 0),
        ("z", "REAL", 0, 0), ("facing", "REAL", 0, 0),
        ("updated_at", "TEXT", 0, 0)],
        "location table column set pinned")
    check_eq(columns("bridge_action_queue"), [
        ("id", "INTEGER", 0, 1), ("created_at", "TEXT", 0, 0),
        ("actor_tag", "TEXT", 0, 0), ("action", "TEXT", 1, 0),
        ("target_tag", "TEXT", 0, 0), ("location", "TEXT", 0, 0),
        ("message", "TEXT", 0, 0), ("param", "TEXT", 0, 0),
        ("status", "TEXT", 1, 0), ("result", "TEXT", 0, 0),
        ("sent_at", "TEXT", 0, 0)],
        "queue table column set pinned")
    con.close()

    cfg = {"db": path, "account": "acct", "charname": "Char",
           "bridge_tag": "RGX_PC9", "entry_area": "start_area",
           "entry_x": 54.0, "entry_y": 34.0}
    cfg_before = copy.deepcopy(cfg)

    def sql(statement, args=()):
        c = sqlite3.connect(path, timeout=10)
        try:
            cur = c.execute(statement, args)
            rows = cur.fetchall()
            c.commit()
            return rows
        finally:
            c.close()

    def queue_rows():
        c = sqlite3.connect(path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in c.execute(
                "SELECT * FROM bridge_action_queue ORDER BY id")]
        finally:
            c.close()

    def set_location(x, y, z=0.0, area="start_area"):
        sql("UPDATE arc1_player_location SET x=?, y=?, z=?,"
            " area_tag=? WHERE account='acct' AND charname='Char'",
            (x, y, z, area))

    def clear_queue():
        sql("DELETE FROM bridge_action_queue")

    # --- Seed record: full shape pinned (class 2). ---
    check(server._world_location(path, "acct", "Char") is None,
          "no record before seed")
    check(server._world_seed_location(cfg) is True,
          "first seed inserts")
    loc = server._world_location(path, "acct", "Char")
    check_eq(set(loc), {"area_tag", "area_resref", "x", "y",
                        "z", "facing", "updated_at"},
             "location exact key set")
    check_eq({k: loc[k] for k in loc if k != "updated_at"}, {
        "area_tag": "start_area", "area_resref": "start_area",
        "x": 54.0, "y": 34.0, "z": 0.0, "facing": 0.0},
        "seed record exact (resref mirrors entry_area, z/facing 0)")
    check(TS_RE.match(loc["updated_at"]) is not None,
          "seed updated_at shape: %r" % loc["updated_at"])
    check_eq([type(loc[k]) for k in ("x", "y", "z", "facing")],
             [float, float, float, float], "seed coord types")

    # Second seed is a no-op AND does not overwrite, even
    # with different entry values in cfg.
    moved_cfg = dict(cfg, entry_area="other_area",
                     entry_x=1.0, entry_y=2.0)
    check(server._world_seed_location(moved_cfg) is False,
          "second seed returns False")
    check_eq(server._world_location(path, "acct", "Char"), loc,
             "second seed leaves record untouched")

    # Wrong account vs wrong charname separately; a record
    # for a different identity does not block seeding.
    check(server._world_location(path, "nope", "Char") is None,
          "wrong account -> None")
    check(server._world_location(path, "acct", "Nope") is None,
          "wrong charname -> None")
    other_cfg = dict(cfg, account="acct2", charname="Other")
    check(server._world_seed_location(other_cfg) is True,
          "seed inserts for different identity")
    check_eq(server._world_location(path, "acct2", "Other")["x"],
             54.0, "other identity record readable")
    sql("DELETE FROM arc1_player_location WHERE account='acct2'")

    # Missing cfg keys and missing tables surface exactly.
    expect_raises(KeyError, "'entry_area'",
                  lambda: server._world_seed_location(
                      {k: v for k, v in cfg.items()
                       if k != "entry_area"}),
                  "seed missing entry_area")
    fd2, empty_path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd2)
    try:
        expect_raises(
            sqlite3.OperationalError,
            "no such table: arc1_player_location",
            lambda: server._world_location(empty_path, "a", "b"),
            "location with missing table")
        expect_raises(
            sqlite3.OperationalError,
            "no such table: arc1_player_location",
            lambda: server._world_seed_location(
                dict(cfg, db=empty_path)),
            "seed with missing table")
    finally:
        os.unlink(empty_path)
    check_eq(cfg, cfg_before, "cfg unmutated by seed legs")

    # --- Queue row contract, direct (class 3). ---
    rid = server._bridge_queue_move(cfg, "start_area",
                                    48.0, 40.0, 2.5)
    check_eq(type(rid), int, "queue move returns int id")
    rows = queue_rows()
    check_eq(len(rows), 1, "one queue row after direct queue")
    row = dict(rows[0])
    created = row.pop("created_at")
    check(TS_RE.match(created) is not None,
          "queue created_at shape: %r" % created)
    check_eq(row, {
        "id": rid, "actor_tag": "RGX_PC9", "action": "move",
        "target_tag": "", "location": "start_area:48.0:40.0:2.5",
        "message": "", "param": "", "status": "pending",
        "result": None, "sent_at": None},
        "queue row exact (all columns, exact location string)")
    check_eq(server._bridge_row(path, rid),
             {"status": "pending", "result": None},
             "bridge_row exact pending shape")
    check(server._bridge_row(path, rid + 999) is None,
          "bridge_row missing id -> None")
    rid2 = server._bridge_queue_move(cfg, "start_area", 1, 2, 3)
    check(rid2 > rid, "second queue id increases")
    check_eq(queue_rows()[1]["location"], "start_area:1:2:3",
             "int coords format without decimals in location")
    clear_queue()
    check_eq(cfg, cfg_before, "cfg unmutated by queue legs")

    def run_move(x, y, z, timeout, hook=None):
        fake = FakeTime(hook)
        orig_time = server.time
        server.time = fake
        try:
            res = server._player_move_bridge(cfg, x, y, z, timeout)
        finally:
            server.time = orig_time
        check_eq(fake.sleeps, [3.0] * len(fake.sleeps),
                 "poll sleep pinned at 3.0 s")
        check_eq(set(res), RESULT_KEYS, "result exact key set")
        return res, fake

    def pending_row():
        rows = [r for r in queue_rows() if r["status"] == "pending"]
        check_eq(len(rows), 1, "exactly one pending row in hook")
        return rows[0]

    # --- Arrived, exact: queue row witnessed before the
    # module consumes it; area/z-blindness pinned. ---
    captured = {}

    def arrive_hook(n):
        if n == 1:
            row = pending_row()
            captured.update(row)
            sql("UPDATE bridge_action_queue SET status='done',"
                " result='done: move' WHERE id=?", (row["id"],))
            # Destination x/y, but a different area and z:
            # arrival must still fire (dist on x/y only).
            set_location(48.0, 40.0, z=99.0, area="other_area")

    set_location(54.0, 34.0)
    clear_queue()
    res, fake = run_move(48.0, 40.0, 2.5, 60.0, arrive_hook)
    check_eq(captured["actor_tag"], "RGX_PC9",
             "arrived leg queue actor_tag")
    check_eq(captured["location"], "start_area:48.0:40.0:2.5",
             "arrived leg queue location exact")
    check_eq(captured["action"], "move", "arrived leg action")
    check_eq(res, {
        "outcome": "arrived", "from": (54.0, 34.0, 0.0),
        "destination": (48.0, 40.0, 2.5),
        "end": (48.0, 40.0, 99.0), "elapsed_s": 3.0,
        "samples": 1, "bridge_row": captured["id"],
        "bridge": {"status": "done", "result": "done: move"}},
        "arrived result exact (end is last_pos, z-blind)")
    check_eq(fake.sleeps, [3.0], "arrived after one poll")

    # --- Arrival radius boundary: dist == 1.0 arrives. ---
    def boundary_hook(n):
        if n == 1:
            row = pending_row()
            sql("UPDATE bridge_action_queue SET status='done',"
                " result='done: move' WHERE id=?", (row["id"],))
            set_location(49.0, 40.0)

    set_location(54.0, 34.0)
    clear_queue()
    res, fake = run_move(48.0, 40.0, 0.0, 60.0, boundary_hook)
    check_eq(res["outcome"], "arrived", "dist == 1.0 arrives")
    check_eq(res["end"], (49.0, 40.0, 0.0),
             "boundary end distinguished from destination")
    check_eq(res["destination"], (48.0, 40.0, 0.0),
             "boundary destination pinned")

    # --- Just outside radius: timeout, row never consumed
    # to done, samples/elapsed exact under fake clock. ---
    def outside_hook(n):
        if n == 1:
            set_location(49.000001, 40.0)

    set_location(54.0, 34.0)
    clear_queue()
    res, fake = run_move(48.0, 40.0, 0.0, 7.0, outside_hook)
    check_eq(res["outcome"], "timeout",
             "dist 1.0+epsilon does not arrive")
    check_eq(res["samples"], 3, "timeout samples exact")
    check_eq(res["elapsed_s"], 9.0, "timeout elapsed exact")
    check_eq(res["end"], (49.000001, 40.0, 0.0),
             "timeout end is last moved pos")
    check_eq(res["bridge"], {"status": "pending", "result": None},
             "timeout bridge still pending")

    # --- Movement threshold: 0.05 exactly is not movement
    # (end stays at start); 0.06 is. ---
    def threshold_hook(n):
        if n == 1:
            set_location(0.05, 0.0)

    set_location(0.0, 0.0)
    clear_queue()
    res, fake = run_move(10.0, 0.0, 0.0, 4.0, threshold_hook)
    check_eq(res["outcome"], "timeout", "threshold leg timeout")
    check_eq(res["end"], (0.0, 0.0, 0.0),
             "0.05 move does not update last_pos")
    check_eq(res["from"], (0.0, 0.0, 0.0), "threshold from")

    def above_threshold_hook(n):
        if n == 1:
            set_location(0.06, 0.0)

    set_location(0.0, 0.0)
    clear_queue()
    res, fake = run_move(10.0, 0.0, 0.0, 4.0,
                         above_threshold_hook)
    check_eq(res["end"], (0.06, 0.0, 0.0),
             "0.06 move updates last_pos")

    # --- Refused: bound by returned row id, args recorded,
    # stale pending row not absorbed (class 6), partial
    # movement before refusal pinned. ---
    set_location(54.0, 34.0)
    clear_queue()
    sql("INSERT INTO bridge_action_queue (created_at, actor_tag,"
        " action, target_tag, location, message, param, status)"
        " VALUES (datetime('now'), 'STALE', 'move', '',"
        " 'start_area:0:0:0', '', '', 'pending')")
    stale_id = queue_rows()[0]["id"]
    recorded = {}
    orig_queue = server._bridge_queue_move

    def recording_queue(cfg_arg, area_tag, x, y, z):
        recorded["args"] = (cfg_arg, area_tag, x, y, z)
        recorded["id"] = orig_queue(cfg_arg, area_tag, x, y, z)
        return recorded["id"]

    def refuse_hook(n):
        if n == 1:
            set_location(50.0, 37.0)  # partial movement
        elif n == 2:
            sql("UPDATE bridge_action_queue SET"
                " status='refused', result='bad location'"
                " WHERE id=?", (recorded["id"],))

    server._bridge_queue_move = recording_queue
    try:
        res, fake = run_move(1.0, 1.0, 0.0, 30.0, refuse_hook)
    finally:
        server._bridge_queue_move = orig_queue
    check(recorded["args"][0] is cfg, "queue called with cfg")
    check_eq(recorded["args"][1:], ("start_area", 1.0, 1.0, 0.0),
             "queue args recorded (area from start record)")
    check(recorded["id"] != stale_id,
          "refused leg binds returned id, not stale row")
    check_eq(res, {
        "outcome": "refused", "from": (54.0, 34.0, 0.0),
        "destination": (1.0, 1.0, 0.0),
        "end": (50.0, 37.0, 0.0), "elapsed_s": 6.0,
        "samples": 1, "bridge_row": recorded["id"],
        "bridge": {"status": "refused",
                   "result": "bad location"}},
        "refused-after-partial result exact")
    stale = [r for r in queue_rows() if r["id"] == stale_id][0]
    check_eq(stale["status"], "pending",
             "stale pending row not absorbed by refused leg")

    # --- No location record: ToolError before queueing,
    # no queue row inserted, no poll sleep (class 5). ---
    clear_queue()
    sql("DELETE FROM arc1_player_location"
        " WHERE account='acct' AND charname='Char'")
    fake = FakeTime()
    orig_time = server.time
    server.time = fake
    try:
        expect_raises(
            server.ToolError,
            "no location record for this character - the "
            "seat is not placed (reconnect so player_connect "
            "can seed one, or check NWN_PLAYER_WORLD_DB)",
            lambda: server._player_move_bridge(
                cfg, 1.0, 1.0, 0.0, 30.0),
            "no-record ToolError exact")
    finally:
        server.time = orig_time
    check_eq(queue_rows(), [], "no-record leg queues no row")
    check_eq(fake.sleeps, [], "no-record leg never polls")
    check(server._world_seed_location(cfg) is True,
          "re-seed after delete")

    # --- Record deleted mid-watch: poll skipped (not a
    # sample), arrival after restore. ---
    def delete_record_hook(n):
        if n == 1:
            sql("DELETE FROM arc1_player_location"
                " WHERE account='acct' AND charname='Char'")
        elif n == 2:
            sql("INSERT INTO arc1_player_location VALUES"
                " ('acct', 'Char', 'start_area', 'start_area',"
                " 48.0, 40.0, 0.0, 0.0, datetime('now'))")
            row = pending_row()
            sql("UPDATE bridge_action_queue SET status='done',"
                " result='done: move' WHERE id=?", (row["id"],))

    set_location(54.0, 34.0)
    clear_queue()
    res, fake = run_move(48.0, 40.0, 0.0, 60.0,
                         delete_record_hook)
    check_eq(res["outcome"], "arrived",
             "arrived after mid-watch record delete/restore")
    check_eq(res["samples"], 1,
             "deleted-record poll is not a sample")
    check_eq(res["elapsed_s"], 6.0, "delete-record elapsed")

    # --- Bridge row deleted mid-watch: bridge None,
    # arrival still detected from the record. ---
    def delete_row_hook(n):
        if n == 1:
            row = pending_row()
            sql("DELETE FROM bridge_action_queue WHERE id=?",
                (row["id"],))
            set_location(50.0, 37.0)
        elif n == 2:
            set_location(48.0, 40.0)

    set_location(54.0, 34.0)
    clear_queue()
    res, fake = run_move(48.0, 40.0, 0.0, 60.0, delete_row_hook)
    check_eq(res["outcome"], "arrived",
             "arrived with bridge row deleted mid-watch")
    check(res["bridge"] is None, "deleted bridge row -> None")
    check_eq(res["samples"], 2, "delete-row samples")

    # --- Stuck: bridge done, no movement, 65 s constant
    # pinned behaviourally (stuck at 66 s of 3 s polls,
    # not at 63 s). ---
    def stuck_hook(n):
        if n == 1:
            row = pending_row()
            sql("UPDATE bridge_action_queue SET status='done',"
                " result='done: move' WHERE id=?", (row["id"],))

    set_location(54.0, 34.0)
    clear_queue()
    res, fake = run_move(48.0, 40.0, 0.0, 200.0, stuck_hook)
    check_eq(res["outcome"], "stuck", "done + no move -> stuck")
    check_eq(res["elapsed_s"], 66.0,
             "stuck fires first poll at/after 65 s")
    check_eq(res["samples"], 22, "stuck samples exact")
    check_eq(res["end"], (54.0, 34.0, 0.0), "stuck end is start")
    check_eq(res["bridge"], {"status": "done",
                             "result": "done: move"},
             "stuck bridge state")

    # Movement resets the stuck clock: move at 60 s, so
    # stuck lands at 126 s, not 66 s.
    def stuck_reset_hook(n):
        if n == 1:
            row = pending_row()
            sql("UPDATE bridge_action_queue SET status='done',"
                " result='done: move' WHERE id=?", (row["id"],))
        elif n == 20:
            set_location(54.1, 34.0)

    set_location(54.0, 34.0)
    clear_queue()
    res, fake = run_move(48.0, 40.0, 0.0, 300.0,
                         stuck_reset_hook)
    check_eq(res["outcome"], "stuck", "stuck after late move")
    check_eq(res["elapsed_s"], 126.0,
             "movement resets 65 s stuck clock")
    check_eq(res["end"], (54.1, 34.0, 0.0),
             "stuck-reset end is moved pos")

    # --- Real-thread module leg (class 7): event
    # synchronization, thread errors propagated, join
    # liveness checked. Real clock: one 3 s poll. ---
    set_location(54.0, 34.0)
    clear_queue()
    seen = threading.Event()
    errors = []
    thread_captured = {}

    def module():
        try:
            deadline = time.time() + 20.0
            while time.time() < deadline:
                rows = [r for r in queue_rows()
                        if r["status"] == "pending"]
                if rows:
                    row = rows[0]
                    thread_captured.update(row)
                    area, xs, ys, zs = row["location"].split(":")
                    thread_captured["parsed"] = (area, xs, ys, zs)
                    sql("UPDATE bridge_action_queue SET"
                        " status='done', result='done: move'"
                        " WHERE id=?", (row["id"],))
                    set_location(float(xs), float(ys),
                                 z=float(zs), area=area)
                    seen.set()
                    return
                time.sleep(0.05)
            raise AssertionError("module never saw the queue row")
        except BaseException as exc:  # propagated below
            errors.append(exc)
            seen.set()

    t = threading.Thread(target=module, daemon=True)
    t.start()
    res = server._player_move_bridge(cfg, 48.0, 40.0, 0.0,
                                     timeout=60.0)
    t.join(timeout=5)
    check(not t.is_alive(), "module thread finished")
    check(seen.is_set(), "module thread signalled")
    check_eq(errors, [], "module thread errors propagated: %r"
             % (errors,))
    check_eq(thread_captured["parsed"],
             ("start_area", "48.0", "40.0", "0.0"),
             "module parsed area:x:y:z exactly")
    check_eq(set(res), RESULT_KEYS, "thread leg result keys")
    check_eq(res["outcome"], "arrived", "thread leg arrived")
    check_eq(res["from"], (54.0, 34.0, 0.0), "thread leg from")
    check_eq(res["end"], (48.0, 40.0, 0.0), "thread leg end")
    check_eq(res["destination"], (48.0, 40.0, 0.0),
             "thread leg destination")
    check_eq(res["bridge_row"], thread_captured["id"],
             "thread leg bridge_row binding")
    check_eq(res["bridge"], {"status": "done",
                             "result": "done: move"},
             "thread leg bridge state")
    check(res["elapsed_s"] >= 3.0,
          "thread leg paid at least one 3 s poll: %r"
          % res["elapsed_s"])
    check(res["samples"] >= 1, "thread leg sampled")
    check_eq(cfg, cfg_before, "cfg unmutated by move legs")


if __name__ == "__main__":
    main()
