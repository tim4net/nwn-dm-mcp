#!/usr/bin/env python3
"""Message-walk test: the in-world character message must be
found even when it is not the first message in a frame payload
(server frames bundle messages; checking only the first one
missed real in-world transitions).

Run: python3 tests/test_session_messages.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.session import iter_message_kinds  # noqa: E402


def msg(dirb, major, minor, body):
    return (dirb + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def main():
    status = msg(b"P", 0x01, 0x03, b"x" * 118)
    char = msg(b"P", 0x31, 0x03, b"y" * 43)
    settings = msg(b"P", 0x36, 0x01, b"z" * 20)

    kinds = list(iter_message_kinds(status))
    assert kinds == [(0x50, 0x01, 0x03)], kinds

    kinds = list(iter_message_kinds(status + char))
    assert kinds == [(0x50, 0x01, 0x03), (0x50, 0x31, 0x03)], kinds

    kinds = list(iter_message_kinds(settings + status + char))
    assert (0x50, 0x31, 0x03) in kinds and len(kinds) == 3, kinds

    assert list(iter_message_kinds(b"")) == []
    assert list(iter_message_kinds(b"P\x31")) == []
    print("test_session_messages: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
