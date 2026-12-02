#!/usr/bin/env python3
"""Chat parse test: parse_chat_message against the receive
shapes documented in COMMANDS.md SS6 (short form talk /
whisper, full form shout / tell / party / DM channels,
server tell), the session recorder on bare sessions (no
connection), and garbage rejection.

The frames here are built to the documented layout; frames
captured live on the test server are pinned separately in
test_chat_captured.py.

Run: python3 tests/test_chat_parse.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import parse_chat_message  # noqa: E402
from nwn_dm_mcp.session import DMSession, PlayerSession  # noqa: E402

OID = 0x7FFFFFFB
OID2 = 0x7FFFFFF8


def msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    b = text.encode()
    return struct.pack("<I", len(b)) + b


def loc(text, lang=0):
    b = text.encode()
    sub = struct.pack("<II", lang, len(b)) + b
    total = 4 + 4 + len(sub)  # string ref + count + substrings
    return struct.pack("<III", total, 0xFFFFFFFF, 1) + sub


def short(minor, oid, text):
    return msg(0x09, minor, struct.pack("<I", oid) + exo(text))


def full(minor, oid, text, name="Legal1", name2="Legal1",
         trailing=""):
    body = struct.pack("<I", oid) + exo(text)
    body += struct.pack("<fff", 10.5, 20.25, 0.5)
    body += b"\x01" + loc(name) + loc(name2) + b"\x00"
    body += exo(trailing)
    return msg(0x09, minor, body)


def main():
    # Short form: talk and whisper are speaker + text only.
    e = parse_chat_message(short(0x01, OID, "hello world"))
    assert e is not None, "talk must parse"
    assert e["channel"] == "talk" and e["minor"] == 1, e
    assert e["speaker_id"] == OID, e
    assert e["text"] == "hello world", e
    assert "position" not in e, e

    e = parse_chat_message(short(0x03, OID2, "psst"))
    assert e["channel"] == "whisper", e
    assert e["speaker_id"] == OID2 and e["text"] == "psst", e

    # Full form: shout carries position and the name forms.
    e = parse_chat_message(full(0x02, OID, "HEAR ME"))
    assert e is not None, "shout must parse"
    assert e["channel"] == "shout", e
    assert e["text"] == "HEAR ME", e
    assert e["tail_ok"] is True, e
    assert e["position"] == (10.5, 20.25, 0.5), e
    assert e["speaker_name"] == "Legal1", e
    assert e["speaker_name2"] == "Legal1", e
    assert e["trailing"] == "", e

    # Full form: party and DM talk parse on the same shape.
    e = parse_chat_message(full(0x06, OID, "with me", name="A B"))
    assert e["channel"] == "party", e
    assert e["speaker_name"] == "A B", e
    e = parse_chat_message(full(0x11, OID2, "dm here"))
    assert e["channel"] == "DM talk", e

    # A full-form message whose tail does not validate still
    # yields its core fields (the text is the witness).
    body = struct.pack("<I", OID) + exo("core survives") \
        + b"\xde\xad\xbe\xef"
    e = parse_chat_message(msg(0x09, 0x02, body))
    assert e is not None and e["text"] == "core survives", e
    assert e["tail_ok"] is False, e

    # Server tell: bare CExoString, no speaker.
    e = parse_chat_message(msg(0x09, 0x05, exo("server says")))
    assert e is not None, "server tell must parse"
    assert e["channel"] == "server tell", e
    assert e["speaker_id"] is None, e
    assert e["text"] == "server says", e

    # Rejections: not chat, unknown minor, truncated core.
    assert parse_chat_message(b"") is None
    assert parse_chat_message(b"P\x09\x01") is None
    assert parse_chat_message(
        msg(0x31, 0x03, b"x" * 20)) is None
    assert parse_chat_message(short(0x07, OID, "nope")) is None
    bad = msg(0x09, 0x01,
              struct.pack("<I", OID) + struct.pack("<I", 99)
              + b"short")
    assert parse_chat_message(bad) is None

    # Recorder: a bundled payload lands in chat_snapshot,
    # oldest first, with ages; non-chat and unknown-minor
    # messages are ignored; a broken body on a known minor
    # is kept as an unparsed stub.
    sess = PlayerSession()
    payload = (msg(0x01, 0x03, b"x" * 20)
               + short(0x01, OID, "first")
               + short(0x07, OID, "ignored")
               + full(0x06, OID2, "second")
               + bad)
    sess._record_chat(payload)
    snap = sess.chat_snapshot()
    assert [e["text"] for e in snap] == \
        ["first", "second", None], snap
    assert snap[0]["channel"] == "talk", snap
    assert snap[1]["channel"] == "party", snap
    assert snap[2].get("unparsed") is True, snap
    assert all("age_s" in e and "raw" in e for e in snap), snap
    assert [e["text"] for e in sess.chat_snapshot(limit=1)] == \
        [None], sess.chat_snapshot(limit=1)

    # The DM session records through the same path.
    dm = DMSession()
    dm._record_chat(short(0x01, OID, "dm hears"))
    assert [e["text"] for e in dm.chat_snapshot()] == \
        ["dm hears"]

    # The ring is bounded: the oldest fall off past the cap.
    sess2 = PlayerSession()
    for i in range(205):
        sess2._record_chat(short(0x01, OID, f"m{i}"))
    snap = sess2.chat_snapshot(limit=500)
    assert len(snap) == 200, len(snap)
    assert snap[0]["text"] == "m5", snap[0]
    assert snap[-1]["text"] == "m204", snap[-1]

    print("test_chat_parse: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
