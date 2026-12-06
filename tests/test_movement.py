#!/usr/bin/env python3
"""Movement test: the Input-family builders' wire shapes,
and PlayerSession.move_to's watch logic on a bare session
with a scripted position provider (arrived / stuck /
unverifiable). No connection is made; the walk send lands
in the session's raw queue, which the test drains and
checks.

Live status (spike, 2026-12-03): the constructions are
sent and silently accepted and the creature does not
move - see PLAYER.md, Movement. This test pins the wire
shapes and the watch, not the server's answer.

Run: python3 tests/test_movement.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (OBJECT_INVALID,  # noqa: E402
                                 build_input_follow,
                                 build_input_turn_on_spot,
                                 build_input_walk_to)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def check_message(msg, major, minor):
    assert msg[0:1] == b"p", msg.hex()
    assert msg[1] == major and msg[2] == minor, msg.hex()
    (length,) = struct.unpack_from("<I", msg, 3)
    assert length == len(msg) - 1, (length, len(msg))


def main():
    m = build_input_walk_to(0x7F000000, 35.37, 41.37, 0.0)
    check_message(m, 0x06, 0x01)
    body = m[7:]
    (area,) = struct.unpack_from("<I", body, 0)
    x, y, z = struct.unpack_from("<fff", body, 4)
    (target,) = struct.unpack_from("<I", body, len(body) - 5)
    assert area == 0x7F000000, hex(area)
    assert (round(x, 2), round(y, 2), z) == (35.37, 41.37, 0.0)
    assert target == OBJECT_INVALID, hex(target)
    assert body[-1] == 0, "trailing zero byte missing"

    m = build_input_follow(0x7FFFFFDE)
    check_message(m, 0x06, 0x1B)
    oid, neg = struct.unpack_from("<Ii", m, 7)
    assert oid == 0x7FFFFFDE and neg == -5, (hex(oid), neg)

    m = build_input_turn_on_spot(10.0, 20.0)
    check_message(m, 0x06, 0x1C)
    fx, fy = struct.unpack_from("<ff", m, 7)
    assert (fx, fy) == (10.0, 20.0), (fx, fy)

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

    print("test_movement: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
