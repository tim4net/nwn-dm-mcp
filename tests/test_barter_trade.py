#!/usr/bin/env python3
"""Player trade / barter builders (lane A, 2026-12-15):
major 35 minors pinned from the client senders
CNWCMessage::SendPlayerToServerBarter* cross-checked
against the server handlers (protocol.py barter note,
INTERACT.md lane-4 pass). No connection is made.

Run: python3 tests/test_barter_trade.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    OBJECT_INVALID, build_barter_accept,
    build_barter_add_item, build_barter_close,
    build_barter_lock_list, build_barter_move_item,
    build_barter_remove_item, build_barter_start,
    build_barter_window, fragment_byte, parse_barter_reply)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OID = 0x11223344
OTHER = 0x55667788


def check_message(msg, minor):
    assert msg[0:1] == b"p", msg.hex()
    assert msg[1] == 0x23 and msg[2] == minor, msg.hex()
    (length,) = struct.unpack_from("<I", msg, 3)
    assert length == len(msg) - 1, (length, len(msg))


def main():
    # Start (35, 1): recipient oid FIRST, initiator second.
    m = build_barter_start(OTHER, OID)
    check_message(m, 1)
    assert m[7:11] == struct.pack("<I", OTHER), m.hex()
    assert m[11:15] == struct.pack("<I", OID), m.hex()
    assert m[15] == 0x00 and len(m) == 16, m.hex()
    m = build_barter_start(OTHER)
    assert m[11:15] == struct.pack("<I", OBJECT_INVALID)

    # Item verbs: add 5 / remove 6 / move 13, OID + x + y.
    for builder, minor in ((build_barter_add_item, 5),
                           (build_barter_remove_item, 6),
                           (build_barter_move_item, 13)):
        m = builder(OID, 2, 9)
        check_message(m, minor)
        assert m[7:11] == struct.pack("<I", OID), m.hex()
        assert m[11] == 2 and m[12] == 9, m.hex()
        assert m[13] == 0x00 and len(m) == 14, m.hex()
        try:
            builder(OID, 300, 0)
        except ValueError:
            pass
        else:
            raise AssertionError("byte field wrapped")

    # BOOL verbs ride the fragment byte: close 3 (true),
    # lock 7, accept 9, window 12.
    for builder, minor, arg in (
            (build_barter_close, 3, None),
            (build_barter_lock_list, 7, True),
            (build_barter_lock_list, 7, False),
            (build_barter_accept, 9, True),
            (build_barter_accept, 9, False),
            (build_barter_window, 12, True)):
        m = builder() if arg is None else builder(arg)
        check_message(m, minor)
        want = fragment_byte([True if arg is None else arg])
        assert m[7] == want and len(m) == 8, m.hex()
    assert fragment_byte([True]) == 0x90
    assert fragment_byte([False]) == 0x80

    # Reply parser: start / close / lock / accept / reject.
    body = struct.pack("<II", OID, OTHER)
    r = parse_barter_reply(2, body)
    assert r["kind"] == "start" and r["object_id"] == OID
    assert r["other_id"] == OTHER, r
    r = parse_barter_reply(4, bytes([0x90]))
    assert r["kind"] == "close" and r["flag"] is True, r
    r = parse_barter_reply(8, bytes([fragment_byte(
        [True, False])]))
    assert r["kind"] == "lock_list", r
    assert r["flags"] == [True, False], r
    r = parse_barter_reply(10, bytes([fragment_byte(
        [True, True])]))
    assert r["kind"] == "accept", r
    assert r["flags"] == [True, True], r
    # Reject: reason BYTE, constant BYTE, recipient OID.
    r = parse_barter_reply(
        11, bytes([5, 1]) + struct.pack("<I", OTHER))
    assert r["kind"] == "reject", r
    assert r["reason_name"] == "too_far_away", r
    assert r["object_id"] == OTHER, r
    assert parse_barter_reply(11, b"\x01") is None
    assert parse_barter_reply(99, b"\x00" * 8) is None

    # Session methods queue the builders, refuse pre-world.
    s = PlayerSession()
    for call in (lambda: s.barter_start(OTHER, OID),
                 lambda: s.barter_add_item(OID),
                 lambda: s.barter_lock_list(),
                 lambda: s.barter_accept(),
                 lambda: s.barter_close()):
        try:
            call()
        except Exception:
            pass
        else:
            raise AssertionError("pre-world call accepted")
    s.state = "in-world"
    s.barter_start(OTHER, OID)
    s.barter_add_item(OID, 1, 2)
    s.barter_remove_item(OID)
    s.barter_move_item(OID, 0, 3)
    s.barter_lock_list()
    s.barter_accept()
    s.barter_close()
    s.barter_window(False)
    q = [s._raw_queue.get_nowait() for _ in range(8)]
    assert q[0] == build_barter_start(OTHER, OID)
    assert q[1] == build_barter_add_item(OID, 1, 2)
    assert q[2] == build_barter_remove_item(OID)
    assert q[3] == build_barter_move_item(OID, 0, 3)
    assert q[4] == build_barter_lock_list()
    assert q[5] == build_barter_accept()
    assert q[6] == build_barter_close()
    assert q[7] == build_barter_window(False)

    # Witnessed start: silence honest; a recorded reject
    # is a verdict, not a success.
    res = s.barter_start_witnessed(OTHER, OID, timeout=0.2)
    assert res["witnessed"] is False, res
    s._raw_queue.get_nowait()
    import threading
    import time
    threading.Timer(0.05, lambda: s.barter_events.append({
        "major": 0x23, "minor": 11,
        "parsed": parse_barter_reply(
            11, bytes([2, 1]) + struct.pack("<I", OTHER)),
        "body": b"", "at": time.time()})).start()
    res = s.barter_start_witnessed(OTHER, OID, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["witness"]["parsed"]["reason_name"] == \
        "busy_recipient", res
    s._raw_queue.get_nowait()

    # Recorder: a (35, 2) frame in a payload is parsed.
    # Server-shaped body (two OBJECTIDs, exact length
    # per #328) - not the client builder frame, whose
    # trailing zero byte is client framing slack.
    reply_body = struct.pack("<II", OTHER, OID)
    payload = (b"P" + bytes([0x23, 2])
               + struct.pack("<I", 2 + 4 + len(reply_body))
               + reply_body)
    s._record_barter(payload)
    assert s.barter_events[-1]["minor"] == 2
    assert s.barter_events[-1]["parsed"]["kind"] == "start"

    print("test_barter_trade: ok")


if __name__ == "__main__":
    main()
