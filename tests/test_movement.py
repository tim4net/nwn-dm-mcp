#!/usr/bin/env python3
"""Movement test: the Input-family builders' wire shapes,
and PlayerSession.move_to's watch logic on a bare session
with a scripted position provider (arrived / stuck /
unverifiable). No connection is made; the walk send lands
in the session's raw queue, which the test drains and
checks.

Live status (spike, 2026-12-03): the constructions are
sent and silently accepted and the creature does not
move - see PLAYER.md, Movement. 2026-12-09 client-binary
RE (Saskia): the WalkTo body was 2 bytes too long (BOOLs
inlined mid-stream instead of the trailing bit region),
so the server dropped it whole; the builder now emits
the real client's 23-byte counted body, pinned below.
Live re-check still owed. This test pins the wire shapes
and the watch, not the server's answer.

Run: python3 tests/test_movement.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    OBJECT_INVALID,
    build_input_abort_drive_control,
    build_input_drive_control,
    build_input_follow,
    build_input_turn_on_spot,
    build_input_walk_to)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)


def check_message(msg, major, minor):
    assert msg[0:1] == b"p", msg.hex()
    assert msg[1] == major and msg[2] == minor, msg.hex()
    (length,) = struct.unpack_from("<I", msg, 3)
    assert length == len(msg) - 1, (length, len(msg))


def main():
    # WalkToWayPoint (6, 1): counted body exactly 23 bytes
    # (22 stream + 1 bit-region). Stream: OBJECTID area,
    # f32 x/y/z, BYTE, BYTE, OBJECTID target; the two
    # BOOLs ride the trailing bit-region byte. The pre-RE
    # 25-byte body was dropped whole by the server.
    m = build_input_walk_to(0x7F000000, 35.37, 41.37, 0.0)
    check_message(m, 0x06, 0x01)
    body = m[7:]
    assert len(body) == 23, (len(body), m.hex())
    (area,) = struct.unpack_from("<I", body, 0)
    x, y, z = struct.unpack_from("<fff", body, 4)
    (target,) = struct.unpack_from("<I", body, 18)
    assert area == 0x7F000000, hex(area)
    assert (round(x, 2), round(y, 2), z) == (35.37, 41.37, 0.0)
    assert body[16] == 0 and body[17] == 0, m.hex()
    assert target == OBJECT_INVALID, hex(target)
    assert body[22] == 0, "bit-region byte missing"
    # Flag bytes land in-stream at 16/17; BOOL bits land in
    # the trailing bit-region byte, never mid-stream.
    m = build_input_walk_to(0x7F000000, 1.0, 2.0, 0.0,
                            target_oid=0x11223344,
                            flag_byte1=0xAA, flag_byte2=0xBB,
                            bool_bits=0xC0)
    body = m[7:]
    assert len(body) == 23, (len(body), m.hex())
    assert body[16] == 0xAA and body[17] == 0xBB, m.hex()
    (target,) = struct.unpack_from("<I", body, 18)
    assert target == 0x11223344, hex(target)
    assert body[22] == 0xC0, m.hex()

    m = build_input_follow(0x7FFFFFDE)
    check_message(m, 0x06, 0x1B)
    oid, neg = struct.unpack_from("<Ii", m, 7)
    assert oid == 0x7FFFFFDE and neg == -5, (hex(oid), neg)

    m = build_input_turn_on_spot(10.0, 20.0)
    check_message(m, 0x06, 0x1C)
    fx, fy = struct.unpack_from("<ff", m, 7)
    assert (fx, fy) == (10.0, 20.0), (fx, fy)

    # DriveControl (6, 0x1D): FLOAT x, FLOAT y, OBJECTID
    # area, WORD(12) split main byte + trailing nibble,
    # BYTE, BYTE: 15 main + 1 bit byte = 16 counted.
    m = build_input_drive_control(35.0, 40.0, 0x1234,
                                  word=0xABC, byte1=1, byte2=2)
    check_message(m, 0x06, 0x1D)
    body = m[7:]
    assert len(body) == 16, len(body)
    fx, fy = struct.unpack_from("<ff", body, 0)
    (area,) = struct.unpack_from("<I", body, 8)
    assert (fx, fy, area) == (35.0, 40.0, 0x1234)
    assert body[12] == 0xAB and body[13] == 1 and body[14] == 2
    assert body[15] == 0xC0, hex(body[15])

    m = build_input_abort_drive_control()
    check_message(m, 0x06, 0x21)
    assert m[7:] == b"\x00", m.hex()

    # move_to watch: scripted approach -> arrived
    s = PlayerSession()
    s.state = "in-world"
    path = iter([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                 (2.5, 0.0, 0.0), (3.6, 0.0, 0.0),
                 (3.9, 0.0, 0.0)])
    res = s.move_to(4.0, 0.0, timeout=10.0, poll_s=0.02,
                    stuck_after=5.0,
                    position_provider=lambda: next(path, None))
    assert res["outcome"] == "arrived", res
    assert res["from"] == (0.0, 0.0, 0.0), res
    sent = s._raw_queue.get_nowait()
    check_message(sent, 0x06, 0x01)

    # move_to watch: no movement -> stuck
    s2 = PlayerSession()
    s2.state = "in-world"
    res = s2.move_to(9.0, 9.0, timeout=10.0, poll_s=0.02,
                     stuck_after=0.3,
                     position_provider=lambda: (0.0, 0.0, 0.0))
    assert res["outcome"] == "stuck", res
    assert res["end"] == (0.0, 0.0, 0.0), res

    # move_to watch: no position at all -> unverifiable
    s3 = PlayerSession()
    s3.state = "in-world"
    res = s3.move_to(9.0, 9.0, timeout=0.2, poll_s=0.02,
                     position_provider=lambda: None)
    assert res["outcome"] == "unverifiable", res

    # drive_to: area oid resolves from the latest
    # area_object record; zeroed word/bytes on the wire
    s4 = PlayerSession()
    s4.state = "in-world"
    s4.object_stream = {
        0x1111: {"object_id": 0x1111, "kind": "area",
                 "seen_at": 100.0},
        0x2222: {"object_id": 0x2222, "kind": "area",
                 "seen_at": 200.0},
        0x3333: {"object_id": 0x3333, "kind": "creature",
                 "seen_at": 300.0},
    }
    path = iter([(0.0, 0.0, 0.0), (2.0, 0.0, 0.0),
                 (3.9, 0.0, 0.0)])
    res = s4.drive_to(4.0, 0.0, timeout=10.0, poll_s=0.02,
                      stuck_after=5.0,
                      position_provider=lambda: next(
                          path, None))
    assert res["outcome"] == "arrived", res
    assert res["area_oid"] == 0x2222, res
    assert "latest area_object" in res["area_source"], res
    sent = s4._raw_queue.get_nowait()
    check_message(sent, 0x06, 0x1D)
    body = sent[7:]
    (area,) = struct.unpack_from("<I", body, 8)
    assert area == 0x2222, hex(area)
    assert body[12:] == b"\x00\x00\x00\x00", body.hex()

    # drive_to: no area record -> refuse, nothing queued
    # (a guessed oid would queue nothing server-side,
    # silently)
    s5 = PlayerSession()
    s5.state = "in-world"
    try:
        s5.drive_to(4.0, 0.0, timeout=0.2, poll_s=0.02,
                    position_provider=lambda: (0, 0, 0))
        raise AssertionError("drive_to fired blind")
    except SessionError as e:
        assert "area_oid" in str(e), e
    assert s5._raw_queue.empty()

    # drive_to: explicit area oid + out-of-range word
    # raises instead of truncating
    s6 = PlayerSession()
    s6.state = "in-world"
    try:
        s6.drive_to(4.0, 0.0, area_oid=0x2222, word=0x1000,
                    position_provider=lambda: (0, 0, 0))
        raise AssertionError("word truncated silently")
    except SessionError as e:
        assert "word" in str(e), e
    assert s6._raw_queue.empty()
    res = s6.drive_to(1.0, 0.0, area_oid=0x2222,
                      timeout=0.2, poll_s=0.02,
                      stuck_after=0.1,
                      position_provider=lambda: (0.0, 0.0, 0.0))
    assert res["area_source"] == "explicit", res
    check_message(s6._raw_queue.get_nowait(), 0x06, 0x1D)

    # drive_abort queues (6, 0x21)
    s6.drive_abort()
    sent = s6._raw_queue.get_nowait()
    check_message(sent, 0x06, 0x21)
    assert sent[7:] == b"\x00", sent.hex()

    print("test_movement: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
