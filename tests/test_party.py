#!/usr/bin/env python3
"""Party test: the (14, minor) party-action builders against
the constructions read out of the client and server binaries
(2026-12-02, PLAYER.md party section), the party chat builder,
and the incoming-party recorder on a bare session (no
connection): a fabricated party-list message and a party chat
message in a DATA payload must land in party_snapshot().

Run: python3 tests/test_party.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_party_accept, build_party_action, build_party_chat,
    build_party_invite)
from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OID = 0x7FFFFFFB


def msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def main():
    # Send side: 'p' + major 14 + minor + u32 total length
    # (build_message convention: everything after the dir
    # byte) + one OBJECTID (u32 LE) + one trailing zero
    # byte inside the counted body. The length field and
    # the trailing byte are both required - SetReadMessage
    # drops bare party messages at its overflow gate, and
    # without the trailing byte the handler's oid read
    # overflows its bounds and yields 0 (protocol.py).
    # Accept is minor 11; decline is 12 (live-pinned).
    assert build_party_invite(OID) == \
        b"p\x0e\x09" + struct.pack("<I", 11) + \
        struct.pack("<I", OID) + b"\x00"
    assert build_party_accept(OID) == \
        b"p\x0e\x0b" + struct.pack("<I", 11) + \
        struct.pack("<I", OID) + b"\x00"
    assert build_party_action(2, 0) == \
        b"p\x0e\x02" + struct.pack("<I", 11) + \
        struct.pack("<I", 0) + b"\x00"
    assert build_party_chat("hi") == \
        b"p\x09\x06" + struct.pack("<I", 13) + \
        struct.pack("<I", 2) + b"hi" + b"\x00"

    # Receive side: the recorder picks party messages (14, *)
    # and party chat (9, 6) out of a bundled payload, and
    # ignores everything else.
    sess = PlayerSession()
    payload = (
        msg(0x01, 0x03, b"x" * 20)
        + msg(0x0E, 0x03, struct.pack("<II", 2, OID))
        + msg(0x09, 0x06, b"\xfb\xff\xff\x7f" + b"payload")
        + msg(0x12, 0x06, b"\xfb\xff\xff\x7f" + b"received")
        + msg(0x09, 0x01, b"talk is not party traffic"))
    sess._record_party(payload)
    snap = sess.party_snapshot()
    assert [ (m["major"], m["minor"]) for m in snap ] == \
        [(0x0E, 0x03), (0x09, 0x06), (0x12, 0x06)], snap
    assert snap[0]["body"] == struct.pack("<II", 2, OID).hex()

    sess._record_party(b"")
    assert len(sess.party_snapshot()) == 3

    # Tool layer (2026-12-11): player_party_say exposes the
    # session party_say that existed unexposed - Eltharion /
    # Tharivol had no party-send verb on their seats.
    names = {t["name"] for t in server.TOOLS}
    assert "player_party_say" in names, names

    # Accept-window warning (2026-12-11): the server prunes
    # party offers older than 30,000 ms, so every restore
    # accept at 33/47/53/88 s silently expired. The invite
    # and accept tool text must carry the 30-second window
    # so the next crew pre-arms instead of relearning it.
    desc = {t["name"]: t["description"] for t in server.TOOLS}
    assert "30 seconds" in desc["player_invite"], desc
    assert "30 seconds" in desc["player_accept"], desc

    # Short party_list is not a witness (2026-12-11): the
    # short-form body's last byte varied poll-to-poll
    # (61/63/73/7e/7a/7b in 108 s) with no state change, so
    # the tool text must say so and name the real witnesses.
    assert "NOT a party-state witness" in \
        desc["player_party_list"], desc
    assert "player_party_say cross-delivery" in \
        desc["player_party_list"], desc
    sess2 = PlayerSession()
    sess2.state = "in-world"
    saved = server.CTX.player
    server.CTX.player = sess2
    try:
        out = server.tool_player_party_say(
            {"text": "party witness"})
        assert "9/6" in out["content"][0]["text"], out
        assert sess2._raw_queue.get() == \
            build_party_chat("party witness")
        try:
            server.tool_player_party_say({"text": "  "})
            raise AssertionError("empty text queued")
        except server.ToolError as e:
            assert "non-empty" in str(e), e
        sess2.state = "disconnected"
        try:
            server.tool_player_party_say({"text": "hi"})
            raise AssertionError("queued while disconnected")
        except server.ToolError:
            pass
    finally:
        server.CTX.player = saved

    print("test_party: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
