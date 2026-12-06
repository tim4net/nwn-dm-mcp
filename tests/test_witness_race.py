#!/usr/bin/env python3
"""Witness-race regression test: in-world detection must
not strand the chat witness when a (31, 03) races ahead of
the entry request.

The 2026-12-02 failure: the server pushed (31, 03) before
the session's entry flags were set (same bundle as the
character list, or ahead of the select), the hold-loop
guard filtered it out, no second push came, and connect()
timed out - the DM joined server-side twice (spike log
14:55:57, 14:59:28 CT) while the client waited. Chat
buffered during the window was stranded behind the failed
connect.

The fix under test: sightings are latched and re-evaluated
whenever entry is requested or new evidence lands
(_note_kinds / _maybe_mark_in_world); the roster names the
pushed characters, so our own early push confirms entry
while a lobby neighbour's still cannot; world traffic
after the entry request also confirms; chat recording runs
from session start and chat reads answer in any state.

Bare sessions only - payloads are driven through the same
_note_kinds + _handle_data_payload order the hold loop
uses, with _send_data stubbed.

Run: python3 tests/test_witness_race.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.server import ToolError, _tool_chat  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    DMSession, PlayerSession, iter_message_kinds)

OID_SELF = 0x7FFFFFFB
OID_OTHER = 0x7FFFFFF8


def msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    b = text.encode()
    return struct.pack("<I", len(b)) + b


def p3103(oid, first, last=""):
    body = struct.pack("<I", oid) + exo(first) + exo(last)
    body += struct.pack("<H", 0xFFFF)
    body += b"po_hu_m_01".ljust(16, b"\x00")
    body += bytes([0x01, 0x04, 0x01, 0xD1])
    return msg(0x31, 0x03, body)


def p1102(entries):
    body = struct.pack("<H", len(entries))
    for first, last, resref in entries:
        body += exo(first) + exo(last)
        body += resref.encode().ljust(16, b"\x00")[:16]
        body += b"\x11\xff\xff" + b"po_hu_m_01".ljust(16, b"\x00")
        body += b"\x00" * 6
    return msg(0x11, 0x02, body)


def talk(oid, text):
    return msg(0x09, 0x01,
               struct.pack("<I", oid) + exo(text) + b"\x00")


def drive(sess, payload):
    """One hold-loop iteration's payload handling, in the
    loop's own order: kinds latch, then payload records."""
    kinds = {(maj, mino) for d, maj, mino
             in iter_message_kinds(payload) if d == 0x50}
    sess._note_kinds(kinds)
    sess._handle_data_payload(payload)


def bare(cls=DMSession):
    sess = cls()
    sess._send_data = lambda *a, **k: None
    sess._want_character = "legalplayer1"
    return sess


def main():
    charlist = p1102([("Legal1", "", "legalplayer1")])

    # Scenario A - the race: (31, 03) for OUR character and
    # a talk message arrive in the same bundle as the
    # character list, before the select is sent. The old
    # guard filtered the push and stranded the session;
    # the latch + roster re-check must fire in-world once
    # the select goes out, and the talk heard during the
    # window must be in the witness ring.
    sess = bare()
    drive(sess, p3103(OID_SELF, "Legal1") + charlist
          + talk(OID_OTHER, "heard during the race"))
    assert sess._in_world_evt.is_set(), \
        "early (31,03) for self must confirm entry on select"
    assert sess.state == "in-world", sess.state
    assert [e["text"] for e in sess.chat_snapshot()] == \
        ["heard during the race"], sess.chat_snapshot()

    # Scenario B - lobby protection: an early (31, 03) for
    # ANOTHER character must not flip the session in-world
    # when the select goes out; our own push afterwards
    # must.
    sess = bare()
    drive(sess, p3103(OID_OTHER, "Neighbour") + charlist)
    assert not sess._in_world_evt.is_set(), \
        "neighbour's (31,03) must not confirm our entry"
    assert sess._select_sent and sess._ifo_sent
    drive(sess, p3103(OID_SELF, "Legal1"))
    assert sess._in_world_evt.is_set(), \
        "our own (31,03) after entry request must confirm"

    # Scenario C - world-traffic fallback: after the entry
    # request, traffic the pre-world phase never produces
    # confirms entry even with no (31, 03) at all.
    sess = bare()
    drive(sess, charlist)
    assert not sess._in_world_evt.is_set()
    drive(sess, msg(0x0C, 0x0B, b"script traffic"))
    assert sess._in_world_evt.is_set(), \
        "post-entry world traffic must confirm entry"

    # Scenario D - witness independence: chat heard with no
    # entry ever requested is recorded, and the chat tool
    # answers for it after a disconnect instead of
    # stranding the record behind a connection error.
    sess = bare(PlayerSession)
    sess._record_chat(talk(OID_OTHER, "before any entry"))
    assert not sess._in_world_evt.is_set()
    assert [e["text"] for e in sess.chat_snapshot()] == \
        ["before any entry"]
    sess.state = "disconnected"
    out = _tool_chat(sess, "player", {})
    text = out["content"][0]["text"]
    assert "before any entry" in text, text
    assert "disconnected" in text, text
    out = _tool_chat(sess, "player", {"since_seq": 1})
    assert "before any entry" not in \
        out["content"][0]["text"]

    # A disconnected session that heard nothing still
    # errors honestly.
    empty = bare(PlayerSession)
    try:
        _tool_chat(empty, "player", {})
    except ToolError:
        pass
    else:
        raise AssertionError(
            "empty disconnected session must raise ToolError")

    print("test_witness_race: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
