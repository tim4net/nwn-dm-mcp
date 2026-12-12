#!/usr/bin/env python3
"""Movement test: the Input-family builders' wire shapes,
and PlayerSession.move_to's watch logic on a bare session
with a scripted position provider (arrived / stuck /
unverifiable). No connection is made; the walk send lands
in the session's raw queue, which the test drains and
checks.

Live status: the pre-2026-12-11 WalkTo body inlined its
two BOOLs as byte-stream bytes (25 counted bytes vs the
handler's 23) and died on read underflow - see
INTERACT.md, WalkTo pin. This test pins the corrected
wire shapes and the watch, not the server's answer.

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
    m = build_input_walk_to(0x7F000000, 35.37, 41.37, 0.0)
    check_message(m, 0x06, 0x01)
    body = m[7:]
    # Handler read order: OBJECTID + Vector + BYTE + BOOL +
    # BOOL + BYTE + OBJECTID, BOOLs in the trailing
    # bit-region byte: 4+12+1+1+4 counted + 1 bit = 23.
    assert len(body) == 23, len(body)
    (area,) = struct.unpack_from("<I", body, 0)
    x, y, z = struct.unpack_from("<fff", body, 4)
    assert body[16] == 0 and body[17] == 0, body[16:18].hex()
    (target,) = struct.unpack_from("<I", body, 18)
    assert area == 0x7F000000, hex(area)
    assert (round(x, 2), round(y, 2), z) == (35.37, 41.37, 0.0)
    assert target == OBJECT_INVALID, hex(target)
    assert body[-1] == 0, "trailing bit byte missing"

    m = build_input_walk_to(0x7F000000, 1.0, 2.0, 0.0,
                            byte1=3, bool1=True, byte2=1)
    body = m[7:]
    assert len(body) == 23 and body[16] == 3 and body[17] == 1
    assert body[-1] == 0x80, hex(body[-1])
    m = build_input_walk_to(0x7F000000, 1.0, 2.0, 0.0,
                            bool2=True)
    assert m[7:][-1] == 0x40, hex(m[7:][-1])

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

    # drive_to: destination -> direction+heading stream,
    # byte2=1 engaged, abort last (live semantics
    # 2026-12-12: floats are direction, word heading x10)
    s4 = PlayerSession()
    s4.state = "in-world"
    path = iter([(0.0, 0.0, 0.0), (1.5, 0.0, 0.0),
                 (3.0, 0.0, 0.0), (3.8, 0.0, 0.0)])
    res = s4.drive_to(4.0, 0.0, area_oid=0x1987,
                      timeout=10.0, poll_s=0.05,
                      stuck_after=5.0, resend_s=0.01,
                      position_provider=lambda: next(
                          path, (3.8, 0.0, 0.0)))
    assert res["outcome"] == "arrived", res
    assert res["area_oid"] == 0x1987 and res["sends"] >= 1
    sent = []
    while not s4._raw_queue.empty():
        sent.append(s4._raw_queue.get_nowait())
    check_message(sent[-1], 0x06, 0x21)
    drives = sent[:-1]
    assert drives, "no DriveControl sends queued"
    for m in drives:
        check_message(m, 0x06, 0x1D)
        body = m[7:]
        fx, fy = struct.unpack_from("<ff", body, 0)
        (area,) = struct.unpack_from("<I", body, 8)
        assert area == 0x1987, hex(area)
        assert abs(fx - 1.0) < 0.01 and abs(fy) < 0.01, (fx, fy)
        assert body[13] == 0 and body[14] == 1, body.hex()

    # drive_to without area_oid refuses, nothing queued
    s5 = PlayerSession()
    s5.state = "in-world"
    try:
        s5.drive_to(4.0, 0.0,
                    position_provider=lambda: (0, 0, 0))
        raise AssertionError("drive_to fired blind")
    except SessionError as e:
        assert "area_oid" in str(e), e
    assert s5._raw_queue.empty()

    print("test_movement: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
