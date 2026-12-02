#!/usr/bin/env python3
"""Incoming chat parser test (major 9 receive, build order #1).

Covers: short form (talk/whisper), server tell, full form
(shout) under the parser's stated tail assumptions, tail
degradation when the assumptions do not validate, malformed
heads refusing cleanly, payload extraction (bundled messages,
desync fallback, false signatures), text encodings, and the
session witness buffer (chat_tail ordering, since_seq,
refusal counting).

The full-form frames are synthetic, built with the same bit
packing the parser assumes (LSB-first bits, 32-bit IEEE-754
FLOATs, GFF-style LocStrings) - they pin parser behaviour
under those assumptions, not wire truth. Recorded spike
frames replace them when a capture lands.

Run: python3 tests/test_chat_parser.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    OBJECT_INVALID, ChatParseError, parse_chat_message,
    parse_chat_payload)
from nwn_dm_mcp.session import DMSession, PlayerSession  # noqa: E402


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def cexo(text):
    raw = text.encode() if isinstance(text, str) else text
    return struct.pack("<I", len(raw)) + raw


def short_chat(minor, speaker, text):
    return server_msg(9, minor,
                      struct.pack("<I", speaker) + cexo(text))


class BitWriter:
    """Mirror of the parser's assumed bit packing."""

    def __init__(self):
        self.bits = []

    def write_bits(self, value, n):
        for i in range(n):
            self.bits.append((value >> i) & 1)

    def write_bool(self, v):
        self.write_bits(1 if v else 0, 1)

    def write_u32(self, v):
        self.write_bits(v, 32)

    def write_bytes(self, raw):
        for b in raw:
            self.write_bits(b, 8)

    def write_float(self, v):
        self.write_bytes(struct.pack("<f", v))

    def write_locstring(self, strref, text):
        raw = text.encode()
        self.write_u32(strref)
        self.write_u32(1)
        self.write_u32(0)  # language
        self.write_u32(len(raw))
        self.write_bytes(raw)

    def bytes(self):
        out = bytearray((len(self.bits) + 7) // 8)
        for i, bit in enumerate(self.bits):
            if bit:
                out[i >> 3] |= 1 << (i & 7)
        return bytes(out)


def full_chat(minor, speaker, text, position=(10.5, -3.25, 0.0),
              flag1=True, name1="Celie Broussard",
              name2="Celie", flag2=False, trailing="trail"):
    bw = BitWriter()
    for v in position:
        bw.write_float(v)
    bw.write_bool(flag1)
    bw.write_locstring(0xFFFFFFFF, name1)
    bw.write_locstring(0xFFFFFFFF, name2)
    bw.write_bool(flag2)
    bw.write_u32(len(trailing.encode()))
    bw.write_bytes(trailing.encode())
    body = struct.pack("<I", speaker) + cexo(text) + bw.bytes()
    return server_msg(9, minor, body)


def expect_refusal(message, label):
    try:
        parse_chat_message(message)
    except ChatParseError:
        return
    raise AssertionError(f"{label}: expected ChatParseError")


def main():
    # ---- short form: talk + whisper
    e = parse_chat_message(short_chat(1, 0x12345, "Hail, traveler."))
    assert e["channel"] == "talk" and e["form"] == "short", e
    assert e["speaker_id"] == 0x12345, e
    assert e["text"] == "Hail, traveler.", e
    assert e["tail_parsed"] is True and e["tail_raw"] == b"", e

    e = parse_chat_message(short_chat(3, OBJECT_INVALID, "psst"))
    assert e["channel"] == "whisper" and e["form"] == "short", e
    assert e["speaker_id"] == OBJECT_INVALID, e
    assert e["tail_parsed"] is True and e["notes"] == [], e

    # Short form with unexpected tail: text still witnessed,
    # anomaly flagged, tail preserved.
    e = parse_chat_message(server_msg(
        9, 1, struct.pack("<I", 7) + cexo("hi") + b"\xde\xad"))
    assert e["text"] == "hi" and e["tail_raw"] == b"\xde\xad", e
    assert e["tail_parsed"] is False and e["notes"], e

    # ---- server tell: bare string, no speaker
    e = parse_chat_message(server_msg(9, 5, cexo("Server restarting")))
    assert e["channel"] == "server_tell", e
    assert e["speaker_id"] is None and e["text"] == "Server restarting", e
    assert e["tail_parsed"] is True, e

    # ---- full form under stated assumptions
    e = parse_chat_message(full_chat(2, 0x99, "To arms!"))
    assert e["channel"] == "shout" and e["form"] == "full", e
    assert e["speaker_id"] == 0x99 and e["text"] == "To arms!", e
    assert e["tail_parsed"] is True and e["tail_uncertain"] is True, e
    assert e["position"] == (10.5, -3.25, 0.0), e
    assert e["flags"] == (True, False), e
    assert e["speaker_name"] == "Celie Broussard", e
    assert e["name_forms"][1]["text"] == "Celie", e
    assert e["trailing"] == "trail", e

    # DM channels are full form too.
    e = parse_chat_message(full_chat(0x11, 0x42, "The DM speaks."))
    assert e["channel"] == "dm_talk" and e["tail_parsed"] is True, e
    e = parse_chat_message(full_chat(0x13, 0x42, "quietly now"))
    assert e["channel"] == "dm_whisper" and e["form"] == "full", e
    assert e["tail_parsed"] is True, e

    # Full form, garbage tail: head witnessed, tail raw.
    e = parse_chat_message(server_msg(
        9, 2, struct.pack("<I", 5) + cexo("shouted") + b"\xff" * 40))
    assert e["text"] == "shouted" and e["speaker_id"] == 5, e
    assert e["tail_parsed"] is False and e["speaker_name"] is None, e
    assert e["tail_raw"] == b"\xff" * 40, e

    # Full form, tail missing entirely.
    e = parse_chat_message(server_msg(
        9, 6, struct.pack("<I", 5) + cexo("party line")))
    assert e["channel"] == "party" and e["text"] == "party line", e
    assert e["tail_parsed"] is False and e["notes"], e

    # Full form, implausible position: tail refused, head kept.
    e = parse_chat_message(full_chat(
        2, 5, "far away", position=(1e30, 0.0, 0.0)))
    assert e["text"] == "far away" and e["tail_parsed"] is False, e

    # ---- encodings
    e = parse_chat_message(short_chat(1, 1, "Célie, écoute!"))
    assert e["text"] == "Célie, écoute!", e
    assert e["text_encoding"] == "utf-8", e
    e = parse_chat_message(server_msg(
        9, 1, struct.pack("<I", 1) + cexo(b"caf\xe9")))
    assert e["text"] == "café" and e["text_encoding"] == "latin-1", e

    # ---- malformed heads refuse cleanly
    expect_refusal(b"", "empty")
    expect_refusal(b"P\x09\x01", "short header")
    expect_refusal(b"p" + short_chat(1, 1, "x")[1:], "client dir")
    expect_refusal(server_msg(8, 1, b"\x00" * 8), "wrong major")
    expect_refusal(server_msg(9, 0x77, b"\x00" * 8), "unknown minor")
    expect_refusal(server_msg(9, 1, b"\x01\x02"), "truncated speaker")
    expect_refusal(server_msg(9, 1, struct.pack("<I", 1)),
                   "missing text")
    expect_refusal(server_msg(
        9, 1, struct.pack("<I", 1) + struct.pack("<I", 500) + b"hi"),
        "text overrun")
    expect_refusal(server_msg(9, 5, struct.pack("<I", 500) + b"hi"),
                   "server tell overrun")
    bad_len = bytearray(short_chat(1, 1, "hello"))
    bad_len[3:7] = struct.pack("<I", 9999)
    expect_refusal(bytes(bad_len), "length beyond message")
    bad_len[3:7] = struct.pack("<I", 3)
    expect_refusal(bytes(bad_len), "length below minimum")

    # ---- payload extraction: bundled messages
    status = server_msg(0x01, 0x03, b"x" * 40)
    chat1 = short_chat(1, 11, "first")
    chat2 = full_chat(2, 12, "second")
    char = server_msg(0x31, 0x03, b"y" * 20)
    entries, refusals = parse_chat_payload(
        status + chat1 + char + chat2)
    assert [e["text"] for e in entries] == ["first", "second"], entries
    assert refusals == [], refusals

    # A malformed chat message in the walk is a counted refusal.
    broken = server_msg(9, 1, b"\x01")
    entries, refusals = parse_chat_payload(chat1 + broken + chat2)
    assert [e["text"] for e in entries] == ["first", "second"], entries
    assert len(refusals) == 1 and refusals[0][0] == len(chat1), refusals

    # Desync fallback: a bare 3-byte message breaks the walk;
    # chat after it is still found by signature scan.
    entries, refusals = parse_chat_payload(
        status + b"P\x02\x10" + chat1)
    assert [e["text"] for e in entries] == ["first"], entries

    # False signature inside another message's body (walk
    # consumes it correctly) is not extracted.
    settings = server_msg(0x36, 0x01, b"P\x09\x01" + b"\xff" * 30)
    entries, refusals = parse_chat_payload(settings)
    assert entries == [] and refusals == [], (entries, refusals)

    # False signature after a desync, with a bogus length:
    # scan rejects it silently.
    entries, refusals = parse_chat_payload(
        b"P\x02\x10" + b"P\x09\x01\xff\xff\xff\xffjunk")
    assert entries == [] and refusals == [], (entries, refusals)

    assert parse_chat_payload(b"") == ([], [])
    assert parse_chat_payload(b"P\x31") == ([], [])

    # ---- session witness buffer
    s = DMSession()
    s._capture_chat(chat1 + broken + chat2)
    tail = s.chat_tail()
    assert [e["text"] for e in tail] == ["first", "second"], tail
    assert [e["seq"] for e in tail] == [1, 2], tail
    assert all("received_at" in e for e in tail), tail
    assert s.chats_received == 2 and s.chats_refused == 1, (
        s.chats_received, s.chats_refused)
    assert [e["text"] for e in s.chat_tail(limit=1)] == ["second"]
    assert [e["text"] for e in s.chat_tail(since_seq=1)] == ["second"]
    st = s.status()
    assert st["chats_received"] == 2 and st["chats_refused"] == 1, st

    # Player session captures through the same path.
    p = PlayerSession()
    p._capture_chat(short_chat(3, 3, "a whisper"))
    assert [e["channel"] for e in p.chat_tail()] == ["whisper"]
    assert p.status()["chats_received"] == 1

    # Buffer is bounded.
    for i in range(250):
        s._capture_chat(short_chat(1, i, f"line {i}"))
    assert len(s.chat_tail(limit=200)) == 200
    assert s.chat_tail(limit=1)[0]["text"] == "line 249"

    print("test_chat_parser: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
