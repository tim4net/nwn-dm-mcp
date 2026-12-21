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

Hardened per #479: every verdict is an explicit check()
that raises, never a bare assert, so the verdict survives
python3 -O (the negatives leg AST-scans this file for
Assert nodes). Captured, derivative and constructed
coverage are counted and reported separately, so the PASS
line never mints wire confidence for a constructed leg.
Builder text/type matrix, exact-dict capture pins including
speaker identity, framing negatives, tail-byte/flag
matrices on mutated captures, oid sentinel matrix, full
ring entry-shape with since_seq/limit edges, and the
decode-lossy matrix are all witnessed here.

Run: python3 tests/test_chat_captured.py
Also under -O: same verdict, same check count.
"""
import ast
import os
import struct
import sys

# realpath, not abspath: a symlinked invocation must test
# the tree this file actually lives in (#479 class 9).
ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_dm_chat, build_player_chat, parse_chat_message)

# PlayerSession is imported lazily in the ring section so a
# session import breakage cannot mask the builder/parser
# capture pins above it (#479 class 9).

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

CHECKS = {"captured": 0, "derivative": 0, "constructed": 0}


def check(cond, msg, section="constructed"):
    CHECKS[section] += 1
    if not cond:
        raise SystemExit("FAIL [%s]: %s" % (section, msg))


def check_refuses(fn, msg, section="constructed"):
    CHECKS[section] += 1
    try:
        fn()
    except ValueError:
        return
    raise SystemExit("FAIL [%s]: %s (no ValueError)"
                     % (section, msg))


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    b = text.encode() if isinstance(text, str) else text
    return struct.pack("<I", len(b)) + b


def talk_frame(text=TEXT, oid=OID, extra=b"\x00", minor=0x01):
    return server_msg(0x09, minor,
                      struct.pack("<I", oid) + exo(text) + extra)


def full_frame(pos=(1.0, 2.0, 3.0), name=b"A", name2=b"B",
               trail=b"\xd1", text=b"hi", oid=0xFFFFFFFB):
    body = struct.pack("<I", oid) + exo(text)
    body += struct.pack("<fff", *pos)
    body += exo(name) + exo(name2) + trail
    return server_msg(0x09, 0x02, body)


def refix_length(frame):
    return (frame[:3] + struct.pack("<I", len(frame) - 1)
            + frame[7:])


def main():
    # ---- Captured: recorded send frames + builders ----
    check(len(RECORDED_SHORT) == 24, "short capture length",
          "captured")
    check(len(RECORDED_FULL) == 29, "full capture length",
          "captured")
    check(RECORDED_SHORT[3:7] == struct.pack("<I", len(TEXT)),
          "short capture carries bare CExoString length",
          "captured")
    check(RECORDED_FULL[3:7] == struct.pack("<I", 28),
          "full capture declared length", "captured")
    check(struct.unpack_from("<I", RECORDED_FULL, 3)[0]
          == len(RECORDED_FULL) - 1,
          "full capture declared length fits frame", "captured")
    check(RECORDED_FULL[-1] == 0x00, "full capture trailing",
          "captured")

    built = build_player_chat(TEXT)
    check(type(built) is bytes, "builder returns bytes",
          "captured")
    check(built == RECORDED_FULL, built.hex(), "captured")
    check(built != RECORDED_SHORT,
          "builder never produces the dropped short form",
          "captured")

    # ---- Derivative: DM talk, no independent capture ----
    dm = build_dm_chat(TEXT)
    check(type(dm) is bytes, "dm builder returns bytes",
          "derivative")
    check(dm[:3] == b"p\x09\x0e", dm.hex(), "derivative")
    check(dm[3:] == RECORDED_FULL[3:], dm.hex(), "derivative")

    # Builder text matrix, golden hex per form. The
    # non-ASCII leg pins byte-length (6), not char-length
    # (5), in the CExoString field.
    golden = [
        ("x", "7009010c000000010000007800",
         "70090e0c000000010000007800"),
        ("héllo", "700901110000000600000068c3a96c6c6f00",
         "70090e110000000600000068c3a96c6c6f00"),
    ]
    for text, player_hex, dm_hex in golden:
        check(build_player_chat(text).hex() == player_hex,
              "player golden %r" % text, "derivative")
        check(build_dm_chat(text).hex() == dm_hex,
              "dm golden %r" % text, "derivative")

    # Long text: structural pins at 100 chars and at the
    # 16384-byte cap; one byte past the cap refuses.
    long_built = build_player_chat("a" * 100)
    check(len(long_built) == 112
          and struct.unpack_from("<I", long_built, 3)[0] == 111
          and struct.unpack_from("<I", long_built, 7)[0] == 100
          and long_built[11:111] == b"a" * 100
          and long_built[111] == 0x00,
          "long player chat framing", "derivative")
    check(len(build_dm_chat("a" * 100)) == 112,
          "long dm chat length", "derivative")
    check(len(build_player_chat("a" * 16384)) == 16396,
          "cap-sized text builds", "derivative")
    check_refuses(lambda: build_player_chat("a" * 16385),
                  "past-cap text refuses", "derivative")
    check_refuses(lambda: build_dm_chat("a" * 16385),
                  "past-cap dm text refuses", "derivative")

    # Builder refusals: empty, whitespace, embedded
    # NUL/control, and invalid types, for both builders.
    for bad in ("", "   ", "a\x00b", "a\tb", "a\x7fb",
                b"bytes", None, 42, True, ["x"]):
        check_refuses(lambda bad=bad: build_player_chat(bad),
                      "player refuses %r" % (bad,),
                      "derivative")
        check_refuses(lambda bad=bad: build_dm_chat(bad),
                      "dm refuses %r" % (bad,), "derivative")

    # ---- Captured: live receive frames, exact dicts ----
    check(struct.unpack_from("<I", TELL, 3)[0] == len(TELL) - 1,
          "tell declared length fits frame", "captured")
    check(struct.unpack_from("<I", SHOUT, 3)[0]
          == len(SHOUT) - 1,
          "shout declared length fits frame", "captured")
    e = parse_chat_message(TELL)
    check(e == {
        "channel": "tell", "minor": 4,
        "speaker_id": 2147483646,
        "speaker_id_validated": True,
        "wire_oid": 4294967294,
        "speaker_name": "Tharivol",
        "text": "TT2-TELL-GUI gui tell probe",
        "decode_lossy": False,
        # Exact float32 pin, not a tolerance.
        "position": (35.365997314453125, 41.37226486206055,
                     0.0),
        "speaker_name2": "Ironhelm",
        "trailing": "d1", "tail_ok": True,
    }, "tell exact dict: %r" % (e,), "captured")
    e = parse_chat_message(SHOUT)
    check(e == {
        "channel": "shout", "minor": 2,
        "speaker_id": 2147483623,
        "speaker_id_validated": True,
        "wire_oid": 4294967271,
        "speaker_name": "Eltharion",
        "text": "TT1-SHOUT protocol shout probe",
        "decode_lossy": False,
        "position": (0.0, 0.0, 0.0),
        "speaker_name2": "Moonwatcher",
        "trailing": "d1", "tail_ok": True,
    }, "shout exact dict: %r" % (e,), "captured")

    # Mutated captures: tail-byte matrix on the real tell.
    e = parse_chat_message(refix_length(TELL[:-1] + b"\xd0"))
    check(e["trailing"] == "d0" and e["tail_ok"] is True,
          "own-echo 0xd0 tail validates: %r" % (e,), "captured")
    e = parse_chat_message(refix_length(TELL[:-1] + b"\x42"))
    check(e["trailing"] == "42" and e["tail_ok"] is False
          and e.get("trailing_byte_unvalidated") is True,
          "unvalidated tail byte flagged: %r" % (e,), "captured")
    e = parse_chat_message(refix_length(TELL[:-1]))
    check(e["trailing"] == "" and e["tail_ok"] is False
          and e.get("trailing_byte_missing") is True,
          "missing tail byte flagged: %r" % (e,), "captured")
    e = parse_chat_message(refix_length(TELL + b"\x00"))
    check(e["tail_ok"] is False and "position" not in e
          and e["text"] == "TT2-TELL-GUI gui tell probe",
          "extra byte after tail unvalidates, text kept: %r"
          % (e,), "captured")

    # ---- Constructed: receive talk + tail matrix ----
    e = parse_chat_message(talk_frame())
    check(e == {
        "channel": "talk", "minor": 1, "speaker_id": OID,
        "speaker_id_validated": False, "wire_oid": OID,
        "speaker_name": None, "text": TEXT,
        "decode_lossy": False, "tail_ok": True,
    }, "constructed talk exact dict: %r" % (e,))

    # Short-form tail: rest must be empty or one 0x00.
    for extra, tail_ok in [(b"", True), (b"\x00", True),
                           (b"\x07", False),
                           (b"\x00\x00", False),
                           (b"\x00\x07", False),
                           (b"\x07\x08", False)]:
        e = parse_chat_message(talk_frame(extra=extra))
        check(e is not None and e["text"] == TEXT
              and e["tail_ok"] is tail_ok,
              "short tail %r -> %r: %r" % (extra, tail_ok, e))

    # Speaker identity: high-bit normalization, validated
    # flag, and sentinels minting no speaker_id.
    for oid, speaker_id, validated in [
            (OID, OID, False), (1, 1, False),
            (0x80000001, 1, True),
            (0xFFFFFFFB, OID, True),
            (0, None, False), (0x80000000, None, False),
            (0xFFFFFFFF, None, False)]:
        e = parse_chat_message(talk_frame("hi", oid=oid))
        check(e["speaker_id"] == speaker_id
              and e["speaker_id_validated"] is validated
              and e["wire_oid"] == oid and e["text"] == "hi",
              "oid %#x identity: %r" % (oid, e))

    # Framing negatives through the real header path.
    good = talk_frame("hi")
    negatives = [
        ("wrong leading byte", b"p" + good[1:]),
        ("wrong major", good[:1] + b"\x08" + good[2:]),
        ("unknown minor",
         server_msg(0x09, 0x7F, b"12345678")),
        ("declared length +1",
         good[:3] + struct.pack("<I", len(good)) + good[7:]),
        ("declared length -1",
         good[:3] + struct.pack("<I", len(good) - 2)
         + good[7:]),
        ("truncated", good[:-1]),
        ("overlong", good + b"\x00"),
        ("payload under 7 bytes", good[:6]),
        ("empty payload", b""),
        ("text length overruns body",
         server_msg(0x09, 0x01, struct.pack("<I", OID)
                    + struct.pack("<I", 999) + b"hi")),
        ("text length over cap",
         server_msg(0x09, 0x01, struct.pack("<I", OID)
                    + struct.pack("<I", 20000) + b"hi")),
    ]
    for label, frame in negatives:
        check(parse_chat_message(frame) is None,
              "framing negative %s" % label)
    for bad in ("hi", None, 42, [1, 2]):
        check(parse_chat_message(bad) is None,
              "non-bytes input %r" % (bad,))
    check(parse_chat_message(bytearray(good))["text"] == "hi",
          "bytearray parses like bytes")
    check(parse_chat_message(memoryview(good))["text"] == "hi",
          "byte memoryview parses like bytes")

    # Decode matrix: empty, non-ASCII, lossy, embedded NUL.
    for raw, text, lossy in [
            (b"", "", False),
            ("héllo".encode(), "héllo", False),
            (b"\xff\xfe", "��", True),
            (b"a\x00b", "a\x00b", False)]:
        e = parse_chat_message(talk_frame(raw))
        check(e["text"] == text
              and e["decode_lossy"] is lossy,
              "decode %r: %r" % (raw, e))

    # Full-form tail flags on constructed frames: empty
    # names, lossy name, non-finite and out-of-range
    # positions.
    e = parse_chat_message(full_frame(name=b"", name2=b""))
    check(e["speaker_name"] == "" and e["speaker_name2"] == ""
          and e.get("speaker_name_empty") is True
          and e.get("speaker_name2_empty") is True
          and e["tail_ok"] is True,
          "empty names flagged: %r" % (e,))
    e = parse_chat_message(full_frame(name=b"\xff"))
    check(e["decode_lossy"] is True
          and e["speaker_name"] == "�",
          "lossy name flagged: %r" % (e,))
    for pos in [(float("nan"), 0.0, 0.0),
                (float("inf"), 0.0, 0.0),
                (0.0, float("-inf"), 0.0)]:
        e = parse_chat_message(full_frame(pos=pos))
        check(e["tail_ok"] is False and "position" not in e
              and e["text"] == "hi",
              "non-finite position %r: %r" % (pos, e))
    for pos in [(10001.0, 0.0, 0.0), (0.0, -10001.0, 0.0)]:
        e = parse_chat_message(full_frame(pos=pos))
        check(e["tail_ok"] is False
              and e.get("position_out_of_range") is True
              and e["position"] == pos,
              "out-of-range position %r: %r" % (pos, e))

    # ---- Constructed: session ring witness ----
    from nwn_dm_mcp.session import PlayerSession

    sess = PlayerSession()
    sess._record_chat(talk_frame())
    sess._record_chat(talk_frame("psst", extra=b"",
                                 minor=0x03))
    snap = sess.chat_snapshot()
    check(len(snap) == 2, "ring holds both frames: %r"
          % (snap,))
    for entry in snap:
        check(type(entry["age_s"]) is float
              and 0.0 <= entry["age_s"] < 60.0,
              "age_s is a fresh float: %r" % (entry,))
        del entry["age_s"]
    check(snap[0] == {
        "channel": "talk", "minor": 1, "speaker_id": OID,
        "speaker_id_validated": False, "wire_oid": OID,
        "speaker_name": None, "text": TEXT,
        "decode_lossy": False, "tail_ok": True,
        "raw": "50090120000000fbffff7f11000000"
               "54414c4b4d41524b2066756c6c2074776f00",
        "seq": 1,
    }, "ring entry 1 exact shape: %r" % (snap[0],))
    check(snap[1] == {
        "channel": "whisper", "minor": 3, "speaker_id": OID,
        "speaker_id_validated": False, "wire_oid": OID,
        "speaker_name": None, "text": "psst",
        "decode_lossy": False, "tail_ok": True,
        "raw": "50090312000000fbffff7f0400000070737374",
        "seq": 2,
    }, "ring entry 2 exact shape: %r" % (snap[1],))

    # since_seq / limit edges.
    check([x["seq"] for x in sess.chat_snapshot(since_seq=0)]
          == [1, 2], "since_seq=0 returns all")
    check([x["seq"] for x in sess.chat_snapshot(since_seq=1)]
          == [2], "since_seq=1 returns newer")
    check(sess.chat_snapshot(since_seq=2) == [],
          "since_seq at end returns none")
    check(sess.chat_snapshot(since_seq=999) == [],
          "since_seq beyond end returns none")
    check([x["seq"] for x in sess.chat_snapshot(limit=1)]
          == [2], "limit=1 keeps most recent")
    for kw in ({"limit": 0}, {"limit": True},
               {"limit": "2"}, {"limit": None},
               {"since_seq": -1}, {"since_seq": True},
               {"since_seq": 1.5}):
        check_refuses(
            lambda kw=kw: sess.chat_snapshot(**kw),
            "snapshot refuses %r" % (kw,))

    # Snapshot mutation isolation.
    snap = sess.chat_snapshot()
    snap[0]["text"] = "mutated"
    snap.append({"text": "injected"})
    fresh = sess.chat_snapshot()
    check([x["text"] for x in fresh] == [TEXT, "psst"],
          "snapshot mutation does not reach the ring")

    # Duplicate frames record twice with distinct seqs.
    sess._record_chat(talk_frame())
    check([x["seq"] for x in sess.chat_snapshot()] == [1, 2, 3],
          "duplicate frame records again")

    # Bundled delivery: two messages in one payload both
    # record, in order, through the real framing walk.
    bundled = PlayerSession()
    bundled._record_chat(talk_frame("one") + talk_frame("two"))
    check([(x["seq"], x["text"])
           for x in bundled.chat_snapshot()]
          == [(1, "one"), (2, "two")],
          "bundled payload records both")

    # Declared-length lie: the walk records nothing rather
    # than guessing a boundary.
    lie = bytearray(talk_frame("lie"))
    lie[3] += 5
    lied = PlayerSession()
    lied._record_chat(bytes(lie))
    check(lied.chat_snapshot() == [],
          "length-lie payload records nothing")

    # Known minor, unparseable body: recorded raw, never
    # silently dropped.
    raw_sess = PlayerSession()
    raw_sess._record_chat(server_msg(0x09, 0x01, b"\x01\x02"))
    snap = raw_sess.chat_snapshot()
    check(len(snap) == 1, "unparsed frame recorded")
    del snap[0]["age_s"]
    check(snap[0] == {
        "channel": "talk", "minor": 1, "speaker_id": None,
        "speaker_name": None, "text": None, "unparsed": True,
        "raw": "500901080000000102", "seq": 1,
    }, "unparsed entry exact shape: %r" % (snap[0],))

    # Eviction: the 200-entry ring drops oldest, seq keeps
    # counting past the cap.
    evict = PlayerSession()
    for i in range(205):
        evict._record_chat(talk_frame("m%d" % i))
    snap = evict.chat_snapshot(limit=500)
    check(len(snap) == 200 and snap[0]["seq"] == 6
          and snap[0]["text"] == "m5"
          and snap[-1]["seq"] == 205,
          "ring evicts oldest past 200")

    # -O leg: no bare asserts anywhere in this file, so
    # the verdict cannot vanish under optimisation.
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check(not asserts, "no Assert nodes in this file")

    total = sum(CHECKS.values())
    print("test_chat_captured: PASS (%d checks: %d captured, "
          "%d derivative, %d constructed)"
          % (total, CHECKS["captured"], CHECKS["derivative"],
             CHECKS["constructed"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
