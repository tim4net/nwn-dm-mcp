#!/usr/bin/env python3
"""Desk tests for issue #383 (rig/interact_probe.py audit).

No connection is made: sessions, bridge queues and sleeps
are fakes. Covers the acceptance list: use <oid> reaches
the stone sweep, failed connect / empty stream is
INCOMPLETE non-zero, mismatched-oid replies do not satisfy
probe_examine, db_pos/self_pos track the probe seat, a
mid-phase exception still disconnects, a pending bridge
row blocks, and evidence is run-stamped/atomic.

Run: python3 tests/test_interact_probe_383.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "rig"))

import interact_probe as ip  # noqa: E402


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
        self.disconnected = False
        self.sent = []

    def object_stream_snapshot(self):
        return list(self._stream)

    def perception_snapshot(self):
        return {"own": {"object_id": self._own}}

    def examine(self, oid):
        self.sent.append(oid)

    def disconnect(self):
        self.disconnected = True
        return True


def main():
    ip.time.sleep = lambda *_a: None

    # 1. Documented use <oid> reaches the stone sweep; bare
    # use is the candidate sweep; arity/ranges validated.
    assert ip.parse_args(["use", "0x1234"]) == ("use_stone",
                                                (0x1234,))
    assert ip.parse_args(["use"]) == ("use_candidates", ())
    assert ip.phase_use_stone is not ip.phase_use_candidates
    for bad in ([], ["use", "1", "2"], ["use", "0x123456789"],
                ["door", "1"], ["door", "1", "999"],
                ["examine", "x"], ["nope"]):
        assert raises(lambda b=bad: ip.parse_args(b),
                      ValueError), bad
    assert ip.main(["use", "0x123456789"]) == 2
    assert ip.main([]) == 2

    # 2. Connect / stream gates + verdict exit codes.
    assert raises(lambda: ip.require_in_world(
        {"phase": "connecting", "state": "x"}),
        ip.ProbeIncomplete)
    ip.require_in_world({"phase": "in-world", "state": "ok"})
    assert raises(lambda: ip.wait_stream(FakeSeat([]),
                                         timeout=0.01),
                  ip.ProbeIncomplete)
    orig_examine = ip.phase_examine
    ip.phase_examine = lambda: (_ for _ in ()).throw(
        ip.ProbeIncomplete("empty"))
    try:
        assert ip.main(["examine"]) == 2
    finally:
        ip.phase_examine = orig_examine

    # 3. Replies bound to the target form; dedupe.
    seat = FakeSeat()
    real_parse = ip.parse_reply
    ip.parse_reply = lambda r: {"oid": r["oid"],
                                "kind": "creature",
                                "strings": [], "raw": r["raw"]}
    try:
        def send_mismatch(oid):
            seat.examine_replies.append(
                {"oid": 0x9999, "raw": "aa"})
        seat.examine = send_mismatch
        log = []
        seen = ip.probe_examine(seat, 0x2222, "t", log)
        assert seen == [], seen

        def send_match(oid):
            seat.examine_replies.append(
                {"oid": oid, "raw": "bb"})
            seat.examine_replies.append(
                {"oid": oid, "raw": "bb"})
        seat.examine = send_match
        seen = ip.probe_examine(seat, 0x2222, "t2", log)
        assert len(seen) == 1 and seen[0]["oid"] == 0x2222
    finally:
        ip.parse_reply = real_parse
    # Malformed reply shapes are guarded, not indexed blind.
    assert ip.parse_reply(None)["error"]
    assert ip.parse_reply({"minor": 999, "body": b"x"})["error"]
    assert ip.parse_reply({"minor": 3, "body": "no"})["error"]

    # 4. Witnesses track the probe seat.
    assert ip.CHARNAME == ip.SEATS["a"]["character"]
    assert ip.CHARNAME != "Tharivol Ironhelm"
    stream = [
        {"kind": "creature", "object_id": 0x9999,
         "wire_oid": 0x80009999, "position": (1, 1, 0)},
        {"kind": "creature", "object_id": 0x1111,
         "wire_oid": 0x80001111, "position": (2, 2, 0)},
    ]
    assert ip.self_pos(FakeSeat(stream)) == (2, 2, 0)

    # 5. Mid-phase exception still disconnects (finally).
    fake = FakeSeat()
    orig_connect, orig_wait = ip.connect, ip.wait_stream
    ip.connect = lambda: fake
    ip.wait_stream = lambda s: (_ for _ in ()).throw(
        RuntimeError("boom"))
    try:
        assert raises(lambda: ip.phase_examine(), RuntimeError)
    finally:
        ip.connect, ip.wait_stream = orig_connect, orig_wait
    assert fake.disconnected

    # 6. Pending/refused bridge rows block; done passes;
    # the queue closes on every path.
    class FakeQ:
        def __init__(self, status):
            self.status = status
            self.closed = False

        def row(self, _id):
            return {"status": self.status}

        def close(self):
            self.closed = True

    for status in ("pending", "refused", "failed"):
        q = FakeQ(status)
        assert raises(
            lambda q=q: ip.await_bridge_row(q, 1, wait_s=0.01),
            ip.ProbeIncomplete), status
        assert q.closed
    q = FakeQ("done")
    assert ip.await_bridge_row(q, 1, wait_s=5)["status"] == "done"
    assert q.closed

    # 7. Census excludes (5,1), is bounded, hook restores.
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
    kinds = {(c["major"], c["minor"]) for c in sess.census}
    assert kinds == {(0x1B, 0x03)}, kinds
    assert sess.census_dropped == 1  # out-of-bounds slice
    orig_recv = ip.NWNSession.recv_plaintext
    ip.FRAME_KINDS[("x", ())] = 5
    ip.install_frame_hook()
    assert ip.NWNSession.recv_plaintext is not orig_recv
    assert ip.FRAME_KINDS == {}
    ip.restore_frame_hook()
    assert ip.NWNSession.recv_plaintext is orig_recv

    # 8. Evidence: run-stamped, atomic, envelope-marked,
    # prior runs never truncated.
    with tempfile.TemporaryDirectory() as td:
        orig_out = ip.OUT
        ip.OUT = td
        try:
            p1 = ip.write_evidence("/interact_examine.json",
                                   {"phase": "examine", "n": 1})
            first = open(p1).read()
            p2 = ip.write_evidence("/interact_examine.json",
                                   {"phase": "examine", "n": 2},
                                   complete=False)
            assert open(p1).read() == first
            env = json.loads(open(p2).read())
            assert env["complete"] is False
            assert env["run_id"] == ip.RUN_ID
            assert env["data"]["n"] == 2
            assert not [f for f in os.listdir(td)
                        if f.endswith(".tmp")]
        finally:
            ip.OUT = orig_out

    print("PASS test_interact_probe_383")


if __name__ == "__main__":
    main()
