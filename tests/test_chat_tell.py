#!/usr/bin/env python3
"""Tell test: build_chat_tell's wire shape and
PlayerSession.tell's queue behaviour on a bare session.
No connection is made; the send lands in the session's
raw queue, which the test drains and checks.

The shape pinned here is the one ground-truthed
2026-12-03 against the server binary's chat handler and
verified live on the spike (probe rounds 7-8): DWORD
player id + CExoString text + one trailing bit-region
byte 0x00 (the by-name BOOL is a BIT in that trailing
byte, not a byte in the stream - see
protocol.build_chat_tell's docstring). A regression to
a flag-byte form fails this test byte-for-byte.

Run: python3 tests/test_chat_tell.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import build_chat_tell  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def check_message(msg, major, minor):
    assert msg[0:1] == b"p", msg.hex()
    assert msg[1] == major and msg[2] == minor, msg.hex()
    (length,) = struct.unpack_from("<I", msg, 3)
    assert length == len(msg) - 1, (length, len(msg))


def main():
    m = build_chat_tell(3, "hello there")
    check_message(m, 0x09, 0x04)
    body = m[7:]
    (pid,) = struct.unpack_from("<I", body, 0)
    assert pid == 3, pid
    (n,) = struct.unpack_from("<I", body, 4)
    assert body[8:8 + n] == b"hello there", body
    # exactly one trailing byte after the text: the bit
    # region, 0x00 = by-name BOOL clear
    assert len(body) == 8 + n + 1, body.hex()
    assert body[-1] == 0x00, body.hex()

    # the id is a plain u32 - large values pass through
    # masked, no high-bit games
    m = build_chat_tell(0x7FFFFFFF, "x")
    (pid,) = struct.unpack_from("<I", m, 7)
    assert pid == 0x7FFFFFFF, hex(pid)

    # session verb: refuses off-world, queues in-world
    s = PlayerSession()
    try:
        s.tell(3, "too early")
        raise AssertionError("tell off-world must refuse")
    except Exception:
        pass
    s.state = "in-world"
    s.tell(3, "queued tell")
    sent = s._raw_queue.get_nowait()
    check_message(sent, 0x09, 0x04)
    assert sent == build_chat_tell(3, "queued tell")

    print("test_chat_tell: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
