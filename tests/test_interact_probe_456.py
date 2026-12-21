#!/usr/bin/env python3
"""Desk tests for issue #456 (rig/interact_probe.py
second-residual audit). No connection: fakes only.
Check-based (no assert) so the verdict survives -O.

Run: python3 tests/test_interact_probe_456.py
     python3 -O tests/test_interact_probe_456.py
"""
import datetime
import json
import os
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "rig"))

import interact_probe as ip  # noqa: E402

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise SystemExit("FAIL: %s" % msg)


def raises(fn, exc=Exception):
    try:
        fn()
    except exc:
        return True
    return False


class FakeSeat:
    def __init__(self, stream=None, own=0x1111):
        self._stream = stream or []
        self._own = own
        self.examine_replies = []
        self.kind_counts = {}
        self.census = []
        self.server_messages = []
        self.disconnected = False
        self.reply_oid = None

    def object_stream_snapshot(self):
        return list(self._stream)

    def perception_snapshot(self):
        return {"own": {"object_id": self._own},
                "server_texts": [],
                "stream": {"area_loaded_sent": True}}

    def examine(self, oid):
        if self.reply_oid is not None:
            self.examine_replies.append(
                {"oid": self.reply_oid, "raw": "aa"})

    def chat_snapshot(self, n):
        return []

    def disconnect(self):
        self.disconnected = True
        return True


def instant_wait(s, mark, oid=None, deadline_s=6.0,
                 poll_s=0.25):
    parsed = [ip.parse_reply(r)
              for r in s.examine_replies[mark:]]
    bound = (ip._bound_replies(parsed, oid)
             if oid is not None else
             [p for p in parsed if not p.get("error")
              and p.get("oid") is not None])
    return parsed, bound


def main():
    real_sleep = ip.time.sleep
    ip.time.sleep = lambda *_a: None
    real_parse = ip.parse_reply
    ip.parse_reply = lambda r: {
        "oid": r.get("oid"), "kind": "creature",
        "strings": [], "raw": r.get("raw"),
        **({"error": "x"} if r.get("error") else {})}
    real_wait = ip._wait_for_replies
    ip._wait_for_replies = instant_wait
    orig_out = ip.OUT
    td = tempfile.mkdtemp()
    ip.OUT = td
    orig_db_pos = ip.db_pos
    ip.db_pos = lambda *a, **k: [("taptest3", 1, 2, 0, "now")]
    orig_connect, orig_stream = ip.connect, ip.wait_stream
    try:
        # 1. Complete-flag ordering + empty-witness gate:
        # examine with no bound reply writes complete=False
        # and raises; with a bound reply complete=True.
        stream = [{"kind": "creature", "object_id": 0x2222,
                   "wire_oid": 0x80002222,
                   "position": (1, 1, 0)}]
        seat = FakeSeat(stream)
        ip.connect = lambda: seat
        ip.wait_stream = lambda s: 1
        check(raises(ip.phase_examine, ip.ProbeIncomplete),
              "examine silent must be INCOMPLETE")
        envs = [json.load(open(os.path.join(td, f)))
                for f in os.listdir(td) if f.endswith(".json")]
        check(envs and all(e["complete"] is False
                           for e in envs),
              "failed examine evidence complete=False")
        seat2 = FakeSeat(stream)
        seat2.reply_oid = 0x2222
        ip.connect = lambda: seat2
        ip.phase_examine()
        envs = [json.load(open(os.path.join(td, f)))
                for f in os.listdir(td) if f.endswith(".json")]
        check(any(e["complete"] is True for e in envs),
              "bound examine evidence complete=True")
        # hunt: controls + column silent = INCOMPLETE.
        seat3 = FakeSeat(stream)
        ip.connect = lambda: seat3
        check(raises(ip.phase_hunt, ip.ProbeIncomplete),
              "hunt silent controls+column INCOMPLETE")
        # use_candidates: no witness on any variant.
        seat4 = FakeSeat([{"kind": "creature",
                           "object_id": 0x1111,
                           "wire_oid": 0x80001111,
                           "position": (5, 5, 0)}])
        seat4.use_object = lambda oid, bit_byte=0: None
        ip.connect = lambda: seat4
        check(raises(ip.phase_use_candidates,
                     ip.ProbeIncomplete),
              "use candidates unwitnessed INCOMPLETE")
        # door: baseline unbound = INCOMPLETE, partial save.
        seat5 = FakeSeat(stream)
        ip.connect = lambda: seat5
        check(raises(lambda: ip.phase_door(0x2222, 0x40),
                     ip.ProbeIncomplete),
              "door baseline unbound INCOMPLETE")
        # use_stone: confirm unbound gates before sweep.
        seat6 = FakeSeat(stream)
        seat6.use_object = lambda oid, bits: check(
            False, "sweep ran without confirm")
        ip.connect = lambda: seat6
        check(raises(lambda: ip.phase_use_stone(0x2222),
                     ip.ProbeIncomplete),
              "stone confirm unbound INCOMPLETE")
    finally:
        ip.connect, ip.wait_stream = orig_connect, orig_stream

    # 2. Restore failure changes the verdict.
    orig_home = ip.bridge_move_home
    ip.bridge_move_home = lambda: (_ for _ in ()).throw(
        RuntimeError("bridge down"))
    try:
        check(raises(lambda: ip._teardown(
            {"_npc_moved": True}), ip.ProbeIncomplete),
            "restore failure raises")
        # ...but never masks an in-flight exception.
        try:
            raise ValueError("orig")
        except ValueError:
            errs = ip._teardown({"_npc_moved": True})
        check(len(errs) == 1, "restore error recorded")
    finally:
        ip.bridge_move_home = orig_home

    # 3. Evidence provenance / strict JSON / census ride-along.
    os.environ["PROBE_MAIN_SHA"] = "deadbeef" * 5
    try:
        p = ip.write_evidence("/x.json",
                              {"phase": "t", "b": b"\x01\x02"},
                              complete=False)
        env = json.load(open(p))
        check(env["main_sha"] != "deadbeef" * 5,
              "main_sha not caller-asserted")
        check(env["main_sha_env_claim"] == "deadbeef" * 5,
              "env claim recorded separately")
        check(env["data"]["b"] == {"__bytes_hex__": "0102"},
              "bytes tagged, not stringified")
        check("census" in env, "census accounting in envelope")
        check(raises(lambda: ip.write_evidence(
            "/x.json", {"phase": "t", "o": object()}),
            ip.ProbeIncomplete), "unserializable raises")
        check(not [f for f in os.listdir(td)
                    if f.endswith(".tmp")], "no tmp left")
    finally:
        del os.environ["PROBE_MAIN_SHA"]

    # 4. Census kept/excluded/dropped accounting.
    sess = object.__new__(ip.CensusSession)
    sess.census, sess.census_dropped, sess.kind_counts = [], 0, {}
    orig_walk = ip._walk_messages
    orig_super = ip.PlayerSession._handle_data_payload
    ip.PlayerSession._handle_data_payload = lambda s, p: None
    ip._walk_messages = lambda p: [
        (0, 0x50, 0x05, 0x01, 10), (0, 0x50, 0x36, 0x02, 10),
        (0, 0x50, 0x1B, 0x03, 10), (0, 0x50, 0x06, 0x05, 999)]
    try:
        sess._handle_data_payload(b"\x00" * 20)
    finally:
        ip._walk_messages = orig_walk
        ip.PlayerSession._handle_data_payload = orig_super
    acct = sess.census_accounting()
    check(acct["kept"] == 1 and acct["dropped"] == 1,
          "census kept/dropped split")
    check(acct["excluded_counts"] == {"5,1": 1, "54,2": 1},
          "excluded families accounted")
    check(acct["kept_counts"] == {"27,3": 1},
          "kept counts not inflated")
    check(acct["dropped_reasons"] == {"out_of_bounds": 1},
          "drop reason recorded")

    # 5. Identity: seat validation, db_pos gating, bridge actor.
    bad = {"a": dict(ip.SEATS["a"], account=""),
           "b": ip.SEATS["b"]}
    check(raises(lambda: ip.validate_seat_config(bad),
                 ip.ProbeIncomplete), "empty account refused")
    bad2 = {"a": ip.SEATS["a"],
            "b": dict(ip.SEATS["b"], accounts=["bot4", ""])}
    check(raises(lambda: ip.validate_seat_config(bad2),
                 ip.ProbeIncomplete), "empty b account refused")
    ip.validate_seat_config()
    with tempfile.TemporaryDirectory() as d:
        db = os.path.join(d, "t.sqlite3")
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE arc1_player_location "
                    "(account TEXT, charname TEXT, x REAL, "
                    "y REAL, z REAL, updated_at TEXT)")
        now = datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        old = "2020-01-01 00:00:00"
        orig_db = ip.DB
        ip.DB = db
        try:
            check(raises(lambda: orig_db_pos(),
                         ip.ProbeIncomplete), "db_pos 0 rows")
            con.execute("INSERT INTO arc1_player_location "
                        "VALUES ('taptest3', ?, 1, 2, 0, ?)",
                        (ip.CHARNAME, old))
            con.commit()
            check(raises(lambda: orig_db_pos(),
                         ip.ProbeIncomplete), "db_pos stale")
            con.execute("UPDATE arc1_player_location "
                        "SET updated_at = ?", (now,))
            con.commit()
            check(len(orig_db_pos()) == 1, "db_pos fresh ok")
            check(raises(lambda: orig_db_pos(
                account="someoneelse"), ip.ProbeIncomplete),
                "db_pos wrong account")
            con.execute("INSERT INTO arc1_player_location "
                        "VALUES ('taptest3', ?, 1, 2, 0, ?)",
                        (ip.CHARNAME, now))
            con.commit()
            check(raises(lambda: orig_db_pos(),
                         ip.ProbeIncomplete), "db_pos dup rows")
        finally:
            ip.DB = orig_db
            con.close()
    seen_actor = {}

    class FakeBridge:
        def __init__(self, db):
            pass

        def enqueue(self, action, actor_tag=None,
                    location=None):
            seen_actor["tag"] = actor_tag
            return 7

        def row(self, _id):
            return {"status": "done", "result": "moved"}

        def close(self):
            pass

    orig_bridge = ip.BridgeQueue
    ip.BridgeQueue = FakeBridge
    try:
        ip.bridge_move(None, "area:1:2:0")
        check(seen_actor["tag"] == ip.SEATS["a"]["actor_tag"],
              "bridge actor from seat record")
    finally:
        ip.BridgeQueue = orig_bridge

    # 6. Oid forms, parse_reply, door_reply, strict args.
    check(ip._oid_matches(0x2222, 0x80002222),
          "masked match")
    check(not ip._oid_matches(0x2222, 0x80002222,
                              exact=True), "exact rejects alias")
    check(ip._oid_matches(0x80002222, 0x80002222,
                          exact=True), "exact match")
    check(not ip._oid_matches(True, 1), "bool oid rejected")
    ip.parse_reply = real_parse
    check(ip.parse_reply({"minor": True,
                          "body": b"x"})["error"],
          "bool minor rejected")
    unp = ip.parse_reply({"minor": 0x7F, "body": b"\x01\x02"})
    check(unp.get("error"), "unparseable marked")
    check(ip._bound_replies([unp], 0x2222) == [],
          "unparseable never counts")
    ip.parse_reply = lambda r: {"oid": r["oid"], "raw": r["raw"]}
    seat = FakeSeat()
    seat.examine_replies = [{"oid": 0x2222, "raw": "first"},
                            {"oid": 0x2222, "raw": "stale"}]
    check(ip.door_reply(seat, 0x2222, 0)["raw"] == "first",
          "door_reply first bound wins")
    for bad_args in (["use", "0"], ["use", "1_000"],
                     ["use", " 12"], ["use", "+12"],
                     ["use", "0b101"], ["door", "0", "1"],
                     ["door", "12", "-1"]):
        check(raises(lambda b=bad_args: ip.parse_args(b),
                     ValueError), "strict args %r" % bad_args)
    check(ip.parse_args(["door", "0x10", "0"]) ==
          ("door", (16, 0)), "door bits 0 allowed")

    # 7. wait_stream membership, self_pos, frame hook caps.
    ip._wait_for_replies = real_wait
    ip.time.sleep = real_sleep
    snaps = [[{"object_id": 1, "wire_oid": 1, "kind": "c"}],
             [{"object_id": 2, "wire_oid": 2, "kind": "c"}]] * 10

    class ChurnSeat:
        def object_stream_snapshot(self):
            return snaps.pop(0) if snaps else []

    check(raises(lambda: ip.wait_stream(ChurnSeat(),
                                        timeout=0.3),
                 ip.ProbeIncomplete),
          "same-count membership churn not stable")
    stable = FakeSeat([{"kind": "creature",
                        "object_id": 0x1111,
                        "wire_oid": 0x80001111,
                        "position": (0.0, 0.0, 0.0)}])
    check(ip.wait_stream(stable, timeout=5) == 1,
          "stable stream returns")
    check(ip.self_pos(stable) == (0.0, 0.0, 0.0),
          "origin position is a position")
    dup = FakeSeat([
        {"kind": "creature", "object_id": 0x1111,
         "wire_oid": 0x80001111, "position": (1, 1, 0)},
        {"kind": "creature", "object_id": 0x1111,
         "wire_oid": 0x80001111, "position": (2, 2, 0)}])
    check(raises(lambda: ip.self_pos(dup),
                 ip.ProbeIncomplete), "self_pos ambiguous")
    orig_max = ip.MAX_FRAMES
    ip.MAX_FRAMES = 2
    frames = []
    orig_recv = ip.NWNSession.recv_plaintext
    ip.NWNSession.recv_plaintext = lambda s, timeout=None: \
        b"\x4d\x00\x01"
    try:
        ip.install_frame_hook(frames)
        fake_self = object.__new__(ip.NWNSession)
        for _ in range(4):
            ip.NWNSession.recv_plaintext(fake_self)
        check(len(frames) == 2
              and ip.FRAMES_OVERFLOW[0] == 2,
              "frames capped, overflow surfaced")
        check(frames[0]["sess_seq"] >= 1, "session seq tagged")
    finally:
        ip.restore_frame_hook()
        ip.NWNSession.recv_plaintext = orig_recv
        ip.MAX_FRAMES = orig_max

    # 8. Bridge row validation + result gate; dm_call rc.
    class FakeQ:
        def __init__(self, row):
            self._row = row
            self.closed = False

        def row(self, _id):
            return self._row

        def close(self):
            self.closed = True

    for bad_wait in (0, -1, float("nan"), True, 9999):
        q = FakeQ({"status": "done"})
        check(raises(lambda q=q, w=bad_wait:
                     ip.await_bridge_row(q, 1, wait_s=w),
                     ip.ProbeIncomplete),
              "bad wait_s %r" % bad_wait)
        check(q.closed, "queue closed on bad wait")
    q = FakeQ({"status": "done",
               "result": "refused: no stand-in in world"})
    check(raises(lambda: ip.await_bridge_row(q, 1, wait_s=5),
                 ip.ProbeIncomplete),
          "done+refusal result gated")
    q = FakeQ({"status": "done", "result": "moved"})
    check(ip.await_bridge_row(q, 1, wait_s=5)["status"]
          == "done", "done row passes")

    class FakeProc:
        returncode = 3
        stdout = ""
        stderr = "boom"

    orig_run = ip.subprocess.run
    ip.subprocess.run = lambda *a, **k: FakeProc()
    try:
        check(raises(lambda: ip._dm_call("status"),
                     ip.ProbeIncomplete), "dm rc checked")
    finally:
        ip.subprocess.run = orig_run

    # 9. Flood bounds.
    with tempfile.TemporaryDirectory() as d:
        empty = os.path.join(d, "f.txt")
        open(empty, "w").write("\n\n")
        check(raises(lambda: ip._load_flood(empty),
                     ip.ProbeIncomplete), "empty flood refused")
        badhex = os.path.join(d, "g.txt")
        open(badhex, "w").write("zz\n")
        check(raises(lambda: ip._load_flood(badhex),
                     ip.ProbeIncomplete), "bad flood hex")
        good = os.path.join(d, "h.txt")
        open(good, "w").write("0102\n03\n")
        check(ip._load_flood(good) == [b"\x01\x02", b"\x03"],
              "flood loads")

    ip.db_pos = orig_db_pos
    ip.OUT = orig_out
    print("PASS test_interact_probe_456 (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
