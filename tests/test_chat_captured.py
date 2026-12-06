#!/usr/bin/env python3
"""Chat captured-frames test: the talk wire form pinned to
Saskia's two-seat spike captures (2026-12-02), and
parse_chat_message against two frames captured live on the
spike (2026-12-03).

Recorded send frames (marker "TALKMARK full two", 17 chars):

  short, DROPPED by the server (24 B):
    7009011100000054414c4b4d41524b2066756c6c2074776f
  full, HEARD both directions twice (29 B):
    7009011c0000001100000054414c4b4d41524b2066756c6c2074776f00

These are client -> server send captures: the short form
carries the CExoString with no message length field and no
trailing byte; the full form is build_message(9, 1,
CExoString + 0x00). The builder is pinned byte-for-byte to
the recorded full frame, and the short frame is pinned as
the refuted form the builder must never produce.

Receive-side talk fixtures below are constructed to the
COMMANDS.md SS6 receive shape (speaker OBJECTID + CExoString)
carrying the recorded text, with and without the trailing
zero byte: no server -> client talk frame has been captured
yet (the paired spike capture is still owed), so these pin
parser behaviour, not wire truth. Channels without recorded
frames keep their synthetic coverage in test_chat_parse.py.

The 2026-12-03 receive captures are a GUI player's tell and
a protocol seat's shout, both delivered to a protocol
player seat. The tell's speaker position is independently
confirmed by the server's own location record for that
player at that minute (35.366, 41.372). The full-form tail
on the wire is: Vector position, the speaker's two name
forms as plain CExoStrings, one trailing byte (0xd1 here;
a seat's own shout echo carries 0xd0). This is the layout
_parse_chat_tail now accepts first; the Dec 1 decompile
layout stays as fallback and is covered by
test_chat_parse.py.

DM talk (9, 14) carries the same patched build form; its
live confirmation is still pending (the DM phases of the
two-seat test never ran).

Run: python3 tests/test_chat_captured.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_dm_chat, build_player_chat, parse_chat_message)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

TEXT = "TALKMARK full two"
RECORDED_SHORT = bytes.fromhex(
    "7009011100000054414c4b4d41524b2066756c6c2074776f")
RECORDED_FULL = bytes.fromhex(
    "7009011c0000001100000054414c4b4d41524b2066756c6c2074776f00")
OID = 0x7FFFFFFB

# (9, 4) tell, GUI player -> protocol seat, spike
# 2026-12-03 15:14 CST. Speaker Tharivol Ironhelm.
TELL = bytes.fromhex(
    "5009044e000000feffffff1b000000"
    "5454322d54454c4c2d475549206775692074656c6c2070726f6265"
    "c8760d42337d254200000000"
    "080000005468617269766f6c"
    "0800000049726f6e68656c6d"
    "d1")

# (9, 2) shout, protocol seat -> protocol seat, spike
# 2026-12-03 15:04 CST. Speaker Eltharion Moonwatcher
# (fixture); position (0, 0, 0) - a direct-loaded creature
# stands at the area origin until something moves it.
SHOUT = bytes.fromhex(
    "50090255000000e7ffffff1e000000"
    "5454312d53484f55542070726f746f636f6c2073686f75742070726f6265"
    "000000000000000000000000"
    "09000000456c74686172696f6e"
    "0b0000004d6f6f6e77617463686572"
    "d1")


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    b = text.encode()
    return struct.pack("<I", len(b)) + b


def main():
    # The recorded frames are what the verdict says they are.
    assert len(RECORDED_SHORT) == 24
    assert len(RECORDED_FULL) == 29
    assert RECORDED_SHORT[3:7] == struct.pack("<I", len(TEXT))
    assert RECORDED_FULL[3:7] == struct.pack("<I", 28)
    assert RECORDED_FULL[-1] == 0x00

    # Builder pins: talk builds the recorded full form,
    # byte for byte, and never the dropped short form.
    built = build_player_chat(TEXT)
    assert built == RECORDED_FULL, built.hex()
    assert built != RECORDED_SHORT

    # DM talk (9, 14): same body form under the DM minor.
    # Build-form pin only - live confirmation still pending.
    dm = build_dm_chat(TEXT)
    assert dm[:3] == b"p\x09\x0e", dm.hex()
    assert dm[3:] == RECORDED_FULL[3:], dm.hex()

    # Receive talk, constructed to the SS6 shape with the
    # recorded text: speaker + text + trailing zero byte
    # parses clean; without the byte also parses; other
    # trailing bytes flag tail_ok False but keep the text.
    e = parse_chat_message(server_msg(
        0x09, 0x01,
        struct.pack("<I", OID) + exo(TEXT) + b"\x00"))
    assert e is not None, "talk with trailing byte must parse"
    assert e["channel"] == "talk" and e["minor"] == 1, e
    assert e["speaker_id"] == OID and e["text"] == TEXT, e
    assert e["tail_ok"] is True, e

    e = parse_chat_message(server_msg(
        0x09, 0x01, struct.pack("<I", OID) + exo(TEXT)))
    assert e is not None and e["text"] == TEXT, e
    assert e["tail_ok"] is True, e

    e = parse_chat_message(server_msg(
        0x09, 0x01,
        struct.pack("<I", OID) + exo(TEXT) + b"\x07\x08"))
    assert e is not None and e["text"] == TEXT, e
    assert e["tail_ok"] is False, e

    # The witness records the recorded-text talk frame with
    # a sequence number, readable via since_seq polling.
    sess = PlayerSession()
    sess._record_chat(server_msg(
        0x09, 0x01,
        struct.pack("<I", OID) + exo(TEXT) + b"\x00"))
    snap = sess.chat_snapshot()
    assert [x["text"] for x in snap] == [TEXT], snap
    assert snap[0]["seq"] == 1, snap
    assert sess.chat_snapshot(since_seq=1) == []
    sess._record_chat(server_msg(
        0x09, 0x03, struct.pack("<I", OID) + exo("psst")))
    assert [x["text"] for x in
            sess.chat_snapshot(since_seq=1)] == ["psst"]

    # The 2026-12-03 live receive captures parse with the
    # live-form tail: names, position, tail_ok.
    e = parse_chat_message(TELL)
    assert e is not None, "tell did not parse"
    assert e["channel"] == "tell", e
    assert e["text"] == "TT2-TELL-GUI gui tell probe", e
    assert e["speaker_name"] == "Tharivol", e
    assert e["speaker_name2"] == "Ironhelm", e
    assert e["tail_ok"] is True, e
    x, y, z = e["position"]
    assert abs(x - 35.366) < 0.01 and abs(y - 41.372) < 0.01, e
    assert z == 0.0, e

    e = parse_chat_message(SHOUT)
    assert e is not None, "shout did not parse"
    assert e["channel"] == "shout", e
    assert e["text"] == "TT1-SHOUT protocol shout probe", e
    assert e["speaker_name"] == "Eltharion", e
    assert e["speaker_name2"] == "Moonwatcher", e
    assert e["tail_ok"] is True, e
    assert e["position"] == (0.0, 0.0, 0.0), e

    print("test_chat_captured: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
