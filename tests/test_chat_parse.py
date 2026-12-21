#!/usr/bin/env python3
"""Chat parse test: parse_chat_message against the receive
shapes documented in COMMANDS.md SS6 (short form talk /
whisper, full form shout / tell / party / DM channels,
server tell), the session recorder on bare sessions (no
connection), and garbage rejection. Hardened per #476:
golden frames pin the wire layout independently of the
builders, speaker identity normalization and every channel
minor are witnessed, tail/recorder edges are probed past
single points, and verdicts are explicit checks, never
bare asserts, so the verdict survives python3 -O (the
negatives leg AST-scans this file for Assert nodes).

Frames captured live on the test server are pinned
separately in test_chat_captured.py; the golden literals
below pin this file to the documented layout so a shared
builder/parser misunderstanding cannot pass here alone.

Run: python3 tests/test_chat_parse.py
Also under -O: same verdict, same check count.
"""
import ast
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.protocol import parse_chat_message  # noqa: E402
from nwn_dm_mcp.session import DMSession, PlayerSession  # noqa: E402

OID = 0x7FFFFFFB
OID2 = 0x7FFFFFF8

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise SystemExit("FAIL: " + msg)


def msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    b = text.encode() if isinstance(text, str) else text
    return struct.pack("<I", len(b)) + b


def loc(text, lang=0):
    b = text.encode() if isinstance(text, str) else text
    sub = struct.pack("<II", lang, len(b)) + b
    total = 4 + 4 + len(sub)  # string ref + count + substrings
    return struct.pack("<III", total, 0xFFFFFFFF, 1) + sub


def loc_count0(ref):
    return struct.pack("<III", 8, ref, 0)


def short(minor, oid, text, extra=b""):
    return msg(0x09, minor,
               struct.pack("<I", oid) + exo(text) + extra)


def full(minor, oid, text, name="Legal1", name2="Legal1",
         trailing="", pos=(10.5, 20.25, 0.5), boolw=1):
    body = struct.pack("<I", oid) + exo(text)
    body += struct.pack("<fff", *pos)
    if boolw == 1:
        body += b"\x01" + loc(name) + loc(name2) + b"\x00"
    else:
        body += struct.pack("<I", 1) + loc(name) + loc(name2)
        body += struct.pack("<I", 0)
    body += exo(trailing)
    return msg(0x09, minor, body)


def full_raw_tail(minor, oid, text, tail):
    return msg(0x09, minor,
               struct.pack("<I", oid) + exo(text) + tail)


def live(minor, oid, text, name="Alpha", name2="Beta",
         tail_byte=b"\xd1", pos=(1.5, 2.5, 3.5)):
    body = struct.pack("<I", oid) + exo(text)
    body += struct.pack("<fff", *pos)
    body += exo(name) + exo(name2) + tail_byte
    return msg(0x09, minor, body)


def expect(payload, want, label):
    got = parse_chat_message(payload)
    check(got == want, f"{label}: got {got!r} want {want!r}")
    return got


def core(channel, minor, oid, text, validated=False,
         speaker=None, wire="same"):
    if wire == "same":
        wire = oid
    if speaker is None and oid is not None:
        speaker = oid & 0x7FFFFFFF
    return {"channel": channel, "minor": minor,
            "speaker_id": speaker,
            "speaker_id_validated": validated,
            "wire_oid": wire, "speaker_name": None,
            "text": text, "decode_lossy": False}


def main():
    # ---- Golden frames (#476 class 2): literal bytes, exact
    # dicts, independent of msg()/exo()/loc() above. Short
    # talk: P 09 01, length 0x19 == len-1, oid, exo text.
    golden_short = bytes.fromhex(
        "50090119000000fbffff7f0b000000"
        "68656c6c6f20776f726c64")
    want = core("talk", 1, OID, "hello world")
    want["tail_ok"] = True
    expect(golden_short, want, "golden short talk")
    check(golden_short == short(0x01, OID, "hello world"),
          "golden short matches builder byte-for-byte")
    # Full shout, LocString form, distinct names, nonempty
    # trailing: pins length convention, loc totals, bool
    # bytes and field order all at once.
    golden_full = bytes.fromhex(
        "5009025d000000fbffff7f0700000048454152204d45"
        "000028410000a2410000003f01"
        "15000000ffffffff0100000000000000050000004669727374"
        "14000000ffffffff0100000000000000040000004c617374"
        "00050000007461696c21")
    want = core("shout", 2, OID, "HEAR ME")
    want.update({"speaker_name": "First",
                 "position": (10.5, 20.25, 0.5),
                 "speaker_name2": "Last", "trailing": "tail!",
                 "tail_ok": True})
    expect(golden_full, want, "golden full shout")
    check(golden_full == full(0x02, OID, "HEAR ME",
                              name="First", name2="Last",
                              trailing="tail!"),
          "golden full matches builder byte-for-byte")

    # ---- Channel matrix (#476 class 4): every minor in
    # CHAT_CHANNELS, pinning channel + minor + form. Short
    # form carries no position; full form validates its
    # tail; server tell has no speaker at all.
    for minor, channel in ((0x01, "talk"), (0x03, "whisper")):
        want = core(channel, minor, OID2, "psst")
        want["tail_ok"] = True
        expect(short(minor, OID2, "psst"), want,
               f"short channel {channel}")
    for minor, channel in ((0x02, "shout"), (0x04, "tell"),
                           (0x06, "party"),
                           (0x0E, "silent shout"),
                           (0x11, "DM talk"),
                           (0x13, "DM whisper"),
                           (0x1E, "DM silent shout")):
        want = core(channel, minor, OID, "with me")
        want.update({"speaker_name": "A B",
                     "position": (10.5, 20.25, 0.5),
                     "speaker_name2": "C D", "trailing": "",
                     "tail_ok": True})
        expect(full(minor, OID, "with me", name="A B",
                    name2="C D"), want,
               f"full channel {channel}")
    want = {"channel": "server tell", "minor": 5,
            "speaker_id": None, "wire_oid": None,
            "speaker_id_validated": False,
            "speaker_name": None, "text": "server says",
            "decode_lossy": False, "tail_ok": True}
    expect(msg(0x09, 0x05, exo("server says")), want,
           "server tell exact shape")
    # Unknown minors: 0x07 and 0x12 (adjacent to DM talk
    # 0x11 / DM whisper 0x13, where a swapped label hides).
    for minor in (0x07, 0x12, 0x00, 0x1F):
        check(parse_chat_message(short(minor, OID, "nope"))
              is None, f"unknown minor {minor:#x} rejected")
        check(parse_chat_message(full(minor, OID, "nope"))
              is None,
              f"unknown minor {minor:#x} rejected full form")

    # ---- Speaker identity (#476 class 3): high bit stripped
    # and validated, bare oid kept unvalidated, sentinels
    # mint no speaker but keep wire_oid and the text.
    want = core("talk", 1, OID | 0x80000000, "x",
                validated=True)
    want["tail_ok"] = True
    expect(short(0x01, OID | 0x80000000, "x"), want,
           "high-bit oid stripped and validated")
    want = core("talk", 1, OID, "x", validated=False)
    want["tail_ok"] = True
    expect(short(0x01, OID, "x"), want,
           "bare oid unvalidated")
    for sentinel in (0, 0x80000000, 0xFFFFFFFF):
        want = core("talk", 1, sentinel, "ghost",
                    validated=False, speaker=None,
                    wire=sentinel)
        want["speaker_id"] = None
        want["tail_ok"] = True
        expect(short(0x01, sentinel, "ghost"), want,
               f"sentinel wire oid {sentinel:#x} no speaker")
    want = core("talk", 1, 1, "x", validated=False)
    want["tail_ok"] = True
    expect(short(0x01, 1, "x"), want, "small bare oid kept")

    # ---- Tail validation (#476 class 5).
    # Distinct names + nonempty trailing already pinned by
    # the golden full frame; 4-byte BOOL width variant:
    want = core("shout", 2, OID, "hi")
    want.update({"speaker_name": "A",
                 "position": (1.0, 2.0, 3.0),
                 "speaker_name2": "B", "trailing": "t",
                 "tail_ok": True})
    expect(full(0x02, OID, "hi", name="A", name2="B",
                trailing="t", pos=(1.0, 2.0, 3.0), boolw=4),
           want, "4-byte bool tail validates")
    # Live-observed form: plain exo names + one tail byte.
    for tail_byte, tail_ok, flag in (
            (b"\xd1", True, None), (b"\xd0", True, None),
            (b"", False, "trailing_byte_missing"),
            (b"\x42", False, "trailing_byte_unvalidated")):
        want = core("shout", 2, OID, "live")
        want.update({"speaker_name": "Alpha",
                     "position": (1.5, 2.5, 3.5),
                     "speaker_name2": "Beta",
                     "trailing": tail_byte.hex(),
                     "tail_ok": tail_ok})
        if flag:
            want[flag] = True
        expect(live(0x02, OID, "live", tail_byte=tail_byte),
               want, f"live tail byte {tail_byte.hex()!r}")
    # Position bounds: at the bound validates, past it (both
    # signs, both forms) is flagged, NaN/inf kills the tail
    # but keeps the core text witness.
    e = parse_chat_message(full(0x02, OID, "hi",
                                pos=(10000.0, -10000.0, 0.0)))
    check(e["tail_ok"] is True
          and e["position"] == (10000.0, -10000.0, 0.0),
          f"position at bound validates: {e!r}")
    for pos in ((20000.0, 0.0, 0.0), (0.0, -10000.5, 0.0),
                (0.0, 0.0, 10001.0)):
        e = parse_chat_message(full(0x02, OID, "hi", pos=pos))
        check(e["tail_ok"] is False
              and e.get("position_out_of_range") is True
              and e["position"] == pos
              and e["speaker_name"] == "Legal1",
              f"position {pos} out of range flagged: {e!r}")
        e = parse_chat_message(live(0x02, OID, "hi", pos=pos))
        check(e["tail_ok"] is False
              and e.get("position_out_of_range") is True,
              f"live position {pos} out of range: {e!r}")
    for pos in ((float("nan"), 0.0, 0.0),
                (float("inf"), 0.0, 0.0),
                (0.0, float("-inf"), 0.0)):
        want = core("shout", 2, OID, "hi")
        want["tail_ok"] = False
        expect(full(0x02, OID, "hi", pos=pos), want,
               f"non-finite position {pos} tail dropped")
    # A tail that does not validate at all still yields core.
    want = core("shout", 2, OID, "core survives")
    want["tail_ok"] = False
    expect(full_raw_tail(0x02, OID, "core survives",
                         b"\xde\xad\xbe\xef"), want,
           "junk tail keeps core fields")
    # Short/server trailing bytes: single zero accepted, any
    # other trailing bytes flagged, text survives either way.
    for extra, tail_ok in ((b"", True), (b"\x00", True),
                           (b"\x01", False),
                           (b"\x00\x00", False),
                           (b"\xff", False)):
        e = parse_chat_message(short(0x01, OID, "x",
                                     extra=extra))
        check(e["tail_ok"] is tail_ok and e["text"] == "x",
              f"short trailing {extra.hex()} tail_ok "
              f"{tail_ok}: {e!r}")
        e = parse_chat_message(
            msg(0x09, 0x05, exo("s") + extra))
        check(e["tail_ok"] is tail_ok and e["text"] == "s",
              f"server trailing {extra.hex()} tail_ok "
              f"{tail_ok}: {e!r}")
    # Empty names (count=0, no-ref forms) carry empty flags;
    # a count=0 name with a real string ref is unresolved
    # and unvalidates the tail.
    def full_loc(l1, l2):
        tail = struct.pack("<fff", 1.0, 2.0, 3.0)
        tail += b"\x01" + l1 + l2 + b"\x00" + exo("")
        return full_raw_tail(0x02, OID, "hi", tail)
    e = parse_chat_message(full_loc(loc_count0(0xFFFFFFFF),
                                    loc_count0(0)))
    check(e["speaker_name"] == "" and e["speaker_name2"] == ""
          and e.get("speaker_name_empty") is True
          and e.get("speaker_name2_empty") is True
          and e["tail_ok"] is True,
          f"empty names flagged, tail ok: {e!r}")
    e = parse_chat_message(full_loc(loc_count0(123), loc("B")))
    check(e["speaker_name"] == ""
          and e.get("speaker_name_ref_unresolved") is True
          and "speaker_name_empty" not in e
          and e["tail_ok"] is False,
          f"unresolved name ref flagged: {e!r}")
    e = parse_chat_message(full_loc(loc("A"),
                                    loc_count0(456)))
    check(e.get("speaker_name2_ref_unresolved") is True
          and e["tail_ok"] is False,
          f"unresolved name2 ref flagged: {e!r}")
    # Lossy decode: non-UTF8 text and name bytes surface as
    # decode_lossy True with replacement chars, never silent.
    e = parse_chat_message(short(0x01, OID, b"a\xffb"))
    check(e["decode_lossy"] is True
          and e["text"] == "a\ufffdb",
          f"lossy text flagged: {e!r}")
    e = parse_chat_message(full(0x02, OID, "hi",
                                name=b"N\xffme", name2="B"))
    check(e["decode_lossy"] is True
          and e["speaker_name"] == "N\ufffdme",
          f"lossy name flagged: {e!r}")
    e = parse_chat_message(msg(0x09, 0x05, exo(b"\xff")))
    check(e["decode_lossy"] is True and e["text"] == "\ufffd",
          f"lossy server text flagged: {e!r}")
    e = parse_chat_message(short(0x01, OID, "clean"))
    check(e["decode_lossy"] is False,
          f"clean text not lossy: {e!r}")

    # ---- Header/type gates (#476 class 6).
    good = short(0x01, OID, "hello")
    check(parse_chat_message(b"") is None, "empty rejected")
    check(parse_chat_message(b"P\x09\x01") is None,
          "3-byte stub rejected")
    check(parse_chat_message(msg(0x31, 0x03, b"x" * 20))
          is None, "wrong major rejected")
    check(parse_chat_message(b"Q" + good[1:]) is None,
          "wrong magic rejected")
    check(parse_chat_message(good[:-1]) is None,
          "truncated payload length mismatch rejected")
    check(parse_chat_message(good + b"\x00") is None,
          "over-long payload length mismatch rejected")
    declared = bytearray(good)
    declared[3] += 1
    check(parse_chat_message(bytes(declared)) is None,
          "declared length +1 rejected")
    declared[3] -= 2
    check(parse_chat_message(bytes(declared)) is None,
          "declared length -1 rejected")
    bad = msg(0x09, 0x01,
              struct.pack("<I", OID) + struct.pack("<I", 99)
              + b"short")
    check(parse_chat_message(bad) is None,
          "over-declared exo length rejected")
    # Non-bytes contract: None/str/int/list return None (no
    # TypeError escapes to the recorder); bytearray and
    # memoryview parse exactly like bytes.
    for value in (None, "hello", 3, [1, 2], {"a": 1}):
        check(parse_chat_message(value) is None,
              f"non-bytes {type(value).__name__} returns None")
    want = parse_chat_message(good)
    check(parse_chat_message(bytearray(good)) == want,
          "bytearray parses like bytes")
    check(parse_chat_message(memoryview(good)) == want,
          "memoryview parses like bytes")
    # Text happy-path edges: empty, 1-byte, non-ASCII.
    for text in ("", "a", "caf\u00e9", "\u4e2d\u6587"):
        e = parse_chat_message(short(0x01, OID, text))
        check(e is not None and e["text"] == text
              and e["decode_lossy"] is False,
              f"text {text!r} round-trips: {e!r}")

    # ---- Recorder (#476 class 7).
    sess = PlayerSession()
    first = short(0x01, OID, "first")
    second = full(0x06, OID2, "second", name="A", name2="B")
    payload = (msg(0x01, 0x03, b"x" * 20)
               + first
               + short(0x07, OID, "ignored")
               + second
               + bad)
    sess._record_chat(payload)
    snap = sess.chat_snapshot()
    check([e["text"] for e in snap] == ["first", "second", None],
          f"bundle order/texts: {snap!r}")
    check([e["seq"] for e in snap] == [1, 2, 3],
          f"bundle seqs monotonic from 1: {snap!r}")
    check(snap[0]["raw"] == first.hex()
          and snap[1]["raw"] == second.hex()
          and snap[2]["raw"] == bad.hex(),
          "raw pins the exact message bytes per entry")
    check(all(isinstance(e["age_s"], float)
              and 0.0 <= e["age_s"] < 60.0 for e in snap),
          f"age_s valued, fresh: {snap!r}")
    check(snap[0]["channel"] == "talk" and snap[0]["minor"] == 1
          and snap[0]["speaker_id"] == OID,
          f"first entry identity: {snap[0]!r}")
    check(snap[1]["channel"] == "party"
          and snap[1]["position"] == [10.5, 20.25, 0.5],
          f"second entry identity/position list: {snap[1]!r}")
    stub = snap[2]
    check(stub.get("unparsed") is True
          and stub["channel"] == "talk" and stub["minor"] == 1
          and stub["speaker_id"] is None
          and stub["speaker_name"] is None
          and stub["text"] is None,
          f"unparsed stub identity pinned: {stub!r}")
    check([e["text"] for e in sess.chat_snapshot(limit=1)]
          == [None], "limit=1 keeps most recent")
    check([e["text"] for e in sess.chat_snapshot(limit=3)]
          == ["first", "second", None], "limit=3 keeps all")
    check([e["text"]
           for e in sess.chat_snapshot(since_seq=1)]
          == ["second", None], "since_seq filters heard-after")
    # Limit edges: zero/negative/bool/float/str/None refuse
    # by name, never alias to a slice.
    for limit in (0, -1, True, 1.5, "2", None):
        try:
            sess.chat_snapshot(limit=limit)
        except ValueError as exc:
            check("limit must be a positive int" in str(exc),
                  f"limit {limit!r} named refusal: {exc}")
        else:
            check(False, f"limit {limit!r} must refuse")
    # Default limit is 20 of the most recent.
    sess25 = PlayerSession()
    for i in range(25):
        sess25._record_chat(short(0x01, OID, f"m{i}"))
    snap = sess25.chat_snapshot()
    check(len(snap) == 20 and snap[0]["text"] == "m5"
          and snap[-1]["text"] == "m24",
          f"default limit 20 most recent: {len(snap)}")
    # Snapshot mutation isolation: mutating a returned entry
    # (including its position list) never reaches the ring.
    snap = sess.chat_snapshot()
    snap[1]["text"] = "MUTATED"
    snap[1]["position"][0] = -999.0
    snap[0]["raw"] = "00"
    again = sess.chat_snapshot()
    check(again[1]["text"] == "second"
          and again[1]["position"] == [10.5, 20.25, 0.5]
          and again[0]["raw"] == first.hex(),
          f"snapshot mutation isolated: {again!r}")
    # Truncated trailing message / mid-bundle desync: the
    # walk stops, earlier chat survives, nothing after the
    # break is minted.
    sess_t = PlayerSession()
    sess_t._record_chat(first + short(0x01, OID, "second")[:10])
    check([e["text"] for e in sess_t.chat_snapshot()]
          == ["first"], "truncated trailing message dropped")
    sess_d = PlayerSession()
    badlen = b"P\x09\x01" + struct.pack("<I", 999) + b"junkjunk"
    sess_d._record_chat(first + badlen
                        + short(0x01, OID, "third"))
    check([e["text"] for e in sess_d.chat_snapshot()]
          == ["first"], "mid-bundle desync drops the rest")
    sess_g = PlayerSession()
    sess_g._record_chat(first + b"\x00\x01\x02"
                        + short(0x01, OID, "third"))
    check([e["text"] for e in sess_g.chat_snapshot()]
          == ["first"], "garbage between messages stops walk")
    # Ring cap boundaries: exactly 200 kept whole, 201st
    # evicts exactly the oldest.
    sess_cap = PlayerSession()
    for i in range(200):
        sess_cap._record_chat(short(0x01, OID, f"m{i}"))
    snap = sess_cap.chat_snapshot(limit=500)
    check(len(snap) == 200 and snap[0]["text"] == "m0"
          and snap[-1]["text"] == "m199",
          "cap boundary 200 kept whole")
    sess_cap._record_chat(short(0x01, OID, "m200"))
    snap = sess_cap.chat_snapshot(limit=500)
    check(len(snap) == 200 and snap[0]["text"] == "m1"
          and snap[-1]["text"] == "m200",
          "cap boundary 201 evicts oldest only")
    for i in range(201, 205):
        sess_cap._record_chat(short(0x01, OID, f"m{i}"))
    snap = sess_cap.chat_snapshot(limit=500)
    check(len(snap) == 200 and snap[0]["text"] == "m5"
          and snap[-1]["text"] == "m204",
          "ring stays bounded past cap")
    # DM session: same path, plus its own stub and cap legs.
    dm = DMSession()
    dm._record_chat(short(0x01, OID, "dm hears") + bad)
    snap = dm.chat_snapshot()
    check([e["text"] for e in snap] == ["dm hears", None]
          and snap[1].get("unparsed") is True
          and snap[1]["raw"] == bad.hex(),
          f"DM recorder + stub: {snap!r}")
    for i in range(205):
        dm._record_chat(short(0x01, OID, f"d{i}"))
    snap = dm.chat_snapshot(limit=500)
    check(len(snap) == 200 and snap[-1]["text"] == "d204",
          "DM ring bounded at cap")

    # ---- Verdict integrity (#476 class 1): no Assert nodes
    # anywhere in this file, so -O cannot hollow the verdict.
    with open(os.path.abspath(__file__), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check(not asserts,
          f"no bare asserts (found {len(asserts)}); "
          "verdict must survive -O")
    check(CHECKS[0] > 100,
          f"check count substantive: {CHECKS[0]}")

    print(f"test_chat_parse: PASS ({CHECKS[0]} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
