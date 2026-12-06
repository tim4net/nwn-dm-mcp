#!/usr/bin/env python3
"""Interaction test: the examine / use / door-state
builders' wire shapes, the ExamineGui reply parser
against a synthetic placeable reply, and the session
methods' queue behaviour on a bare session. No connection
is made; sends land in the session's raw queue, which the
test drains and checks.

The wire map is INTERACT.md (dispatcher read sequences
cross-checked against the published registry); the live
probe that settles the Use bit byte and produces real
reply fixtures is the probe pass recorded there.

Run: python3 tests/test_interaction.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    USE_BIT_CLOSE_INVENTORY, USE_BIT_LEFT_CLICK,
    build_input_change_door_state, build_input_examine,
    build_input_use_object, parse_examine_reply)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OID = 0x11223344


def check_message(msg, major, minor):
    assert msg[0:1] == b"p", msg.hex()
    assert msg[1] == major and msg[2] == minor, msg.hex()
    (length,) = struct.unpack_from("<I", msg, 3)
    assert length == len(msg) - 1, (length, len(msg))


def main():
    # Examine (6, 5): OBJECTID + trailing zero byte.
    m = build_input_examine(OID)
    check_message(m, 0x06, 0x05)
    assert m[7:11] == struct.pack("<I", OID), m.hex()
    assert m[11] == 0x00 and len(m) == 12, m.hex()

    # UseObject (6, 0x0B): OBJECTID + bit byte; the named
    # masks are the ReadBOOL cursor positions (close first).
    assert USE_BIT_CLOSE_INVENTORY == 0x80
    assert USE_BIT_LEFT_CLICK == 0x40
    for bits in (0x00, 0x40, 0x80, 0xC0):
        m = build_input_use_object(OID, bits)
        check_message(m, 0x06, 0x0B)
        assert m[7:11] == struct.pack("<I", OID), m.hex()
        assert m[11] == bits and len(m) == 12, m.hex()
    m = build_input_use_object(OID)
    assert m[11] == USE_BIT_LEFT_CLICK, m.hex()

    # ChangeDoorState (6, 3): OBJECTID + WORD + zero byte.
    m = build_input_change_door_state(OID, 2)
    check_message(m, 0x06, 0x03)
    assert m[7:11] == struct.pack("<I", OID), m.hex()
    assert m[11:13] == struct.pack("<H", 2), m.hex()
    assert m[13] == 0x00 and len(m) == 14, m.hex()

    # Reply parser: a synthetic PlaceableData body -
    # OBJECTID, a BOOL byte, a CExoString name.
    name = b"The Real Heroes' Stone"
    body = (struct.pack("<I", OID) + b"\x01"
            + struct.pack("<I", len(name)) + name)
    payload = (b"P" + bytes([0x1B, 0x04])
               + struct.pack("<I", 2 + 4 + len(body)) + body)
    r = parse_examine_reply(payload)
    assert r is not None and r["kind"] == "placeable", r
    assert r["target_oid"] == OID, r
    assert (5, "The Real Heroes' Stone") in r["strings"], r
    # Non-examine payloads are refused.
    assert parse_examine_reply(b"P\x09\x01xxxxxxx") is None
    assert parse_examine_reply(b"P\x1B\x09xxxxxxx") is None

    # Session methods queue the builders and refuse
    # pre-world calls.
    s = PlayerSession()
    for call in (lambda: s.examine(OID),
                 lambda: s.use_object(OID),
                 lambda: s.change_door_state(OID, 1)):
        try:
            call()
        except Exception:
            pass
        else:
            raise AssertionError("pre-world call accepted")
    s.state = "in-world"
    s.examine(OID)
    s.use_object(OID, 0xC0)
    s.change_door_state(OID, 1)
    q = [s._raw_queue.get_nowait() for _ in range(3)]
    assert q[0] == build_input_examine(OID), q[0].hex()
    assert q[1] == build_input_use_object(OID, 0xC0), q[1].hex()
    assert q[2] == build_input_change_door_state(OID, 1), \
        q[2].hex()

    # The recorder keeps (0x1B, 0x02-0x06) bodies only.
    s._record_examine_replies(payload)
    assert len(s.examine_replies) == 1, s.examine_replies
    assert s.examine_replies[0]["minor"] == 0x04
    assert s.examine_replies[0]["body"] == body
    other = (b"P" + bytes([0x1B, 0x09])
             + struct.pack("<I", 6) + b"")
    s._record_examine_replies(other)
    assert len(s.examine_replies) == 1, s.examine_replies

    print("test_interaction: ok")


if __name__ == "__main__":
    main()
