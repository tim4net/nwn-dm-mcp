#!/usr/bin/env python3
"""Dialog reply-echo parse: the (9, 12) frame.

Capture provenance (NOT pinned by this parser-only file):
the two golden bodies are verbatim from the live Celie
captures (INTERACT.md pass 21, 2026-12-08 05:35 CT,
taptest3 / legalplayer3 on the spike). Session-level
claims from those captures -- one (9, 12) per accepted
reply selection, zero at the open, kinds deltas, quest
state -- are capture-provenance claims; this file cannot
and does not witness them.

Parser-pinned here:
- Layout: OBJECTID speaker twice, plain length-prefixed
  CExoString (u32 len + reply text verbatim), 16-byte
  CResRef, OBJECTID target (high bit set), 1 trailing
  fragment byte (top 3 bits = bitpos 5, bit 4 locstring
  BOOL 0, bit 3 Helper BOOL 0, low 3 bits stale padding).
  Total length is 33 + len(text bytes).
- Exact tuple and field types for both goldens and a
  synthetic valid matrix (speaker/target boundaries,
  nonempty and full-length resrefs, non-ASCII and
  1-char text, every valid stale tail 0xa0-0xa7).
- Every documented validator (#331) refused in
  isolation with its exact message: differing/zero
  speaker, target without high bit, empty text, invalid
  UTF-8, resref junk after first NUL, resref charset,
  tail bitpos/BOOL bits.
- Input coercion both sides: bytes/bytearray/memoryview
  and lower/upper hex accepted; odd-length, non-hex,
  whitespace, 0x-prefixed hex and non-bytes/non-str
  inputs refused with exact messages.
- Length field mutated in isolation (ln-1, ln+1, ln=0,
  ln=0xffffffff) separate from truncation/trailing legs,
  plus the 33-byte empty-text / 34-byte 1-char boundary.

Audit-hardened (#539): every verdict goes through
check()/check_eq()/expect_raises() with an explicit
counter, so the verdict and its count survive
python3 -O identically (bare asserts vanish there and
the old PASS print was unconditional); an AST self-check
pins zero bare asserts in this file.

Run: python3 tests/test_dialog_reply_echo_parse.py
"""
import ast
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_dialog_reply_echo_frame)

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def expect_raises(message, fn, label):
    CHECKS[0] += 1
    try:
        fn()
    except ValueError as exc:
        if str(exc) != message:
            raise AssertionError(
                "check failed: %s\nmessage %r != %r"
                % (label, str(exc), message))
        return
    except Exception as exc:
        raise AssertionError(
            "check failed: %s\nraised %s: %s, want ValueError"
            % (label, type(exc).__name__, exc))
    raise AssertionError(
        "check failed: %s\naccepted, want ValueError refusal"
        % (label,))


# (9, 12) after selecting root reply 0 -- 79 bytes, text len 46.
ECHO_BAG = (
    "f5fffffff5ffffff2e00000044696420796f7520746965207468617420"
    "6e657720677269732d6772697320626167206f6e20746865206f616b3f"
    "00000000000000000000000000000000d34d0080a4")
BAG_TEXT = "Did you tie that new gris-gris bag on the oak?"
BAG_WANT = (0xfffffff5, BAG_TEXT, b"\x00" * 16, 0x80004dd3, 0xa4)

# (9, 12) after selecting entry-1 reply 0 -- 65 bytes, text len 32.
ECHO_HUB = (
    "f5fffffff5ffffff200000004c6574206d652061736b2061626f757420"
    "736f6d657468696e6720656c73652e000000000000000000000000"
    "00000000d34d0080a0")
HUB_WANT = (0xfffffff5, "Let me ask about something else.",
            b"\x00" * 16, 0x80004dd3, 0xa0)


def make(speaker=0xfffffff5, text=b"hi", resref=b"\x00" * 16,
         target=0x80004dd3, tail=0xa0, ln=None, speaker2=None):
    if isinstance(text, str):
        text = text.encode("utf-8")
    if speaker2 is None:
        speaker2 = speaker
    if ln is None:
        ln = len(text)
    return (struct.pack("<III", speaker, speaker2, ln) + text
            + resref + struct.pack("<I", target) + bytes([tail]))


def check_parse(body, want, label):
    got = parse_dialog_reply_echo_frame(body)
    check_eq(got, want, label + " exact tuple")
    check_eq([type(v) for v in got], [int, str, bytes, int, int],
             label + " field types")


def main():
    # AST self-check: zero bare asserts anywhere in this file.
    with open(os.path.abspath(__file__), "rb") as fh:
        tree = ast.parse(fh.read())
    check_eq(sum(1 for node in ast.walk(tree)
                 if isinstance(node, ast.Assert)), 0,
             "zero bare asserts")

    # Goldens: exact tuple, exact types, fragment decode.
    check_parse(ECHO_BAG, BAG_WANT, "golden bag hex")
    check_parse(ECHO_HUB, HUB_WANT, "golden hub hex")
    for want, bit2 in ((BAG_WANT, 1), (HUB_WANT, 0)):
        tail = want[4]
        check_eq(tail >> 5, 5, "golden tail bitpos")
        check_eq((tail >> 4) & 1, 0, "golden locstring BOOL")
        check_eq((tail >> 3) & 1, 0, "golden Helper BOOL")
        check_eq((tail >> 2) & 1, bit2, "golden stale bit 2")

    # Coercion, accept side: same golden every shape.
    bag = bytes.fromhex(ECHO_BAG)
    check_parse(bag, BAG_WANT, "bytes input")
    check_parse(bytearray(bag), BAG_WANT, "bytearray input")
    check_parse(memoryview(bag), BAG_WANT, "memoryview input")
    check_parse(ECHO_BAG.upper(), BAG_WANT, "uppercase hex")
    check_parse(ECHO_BAG[:40].upper() + ECHO_BAG[40:],
                BAG_WANT, "mixed-case hex")

    # Synthetic valid matrix, one field varied at a time.
    valid = [
        ("low speaker 1", make(speaker=1),
         (1, "hi", b"\x00" * 16, 0x80004dd3, 0xa0)),
        ("speaker high-bit boundary low side",
         make(speaker=0x7fffffff),
         (0x7fffffff, "hi", b"\x00" * 16, 0x80004dd3, 0xa0)),
        ("speaker 0xffffffff", make(speaker=0xffffffff),
         (0xffffffff, "hi", b"\x00" * 16, 0x80004dd3, 0xa0)),
        ("target 0x80000000", make(target=0x80000000),
         (0xfffffff5, "hi", b"\x00" * 16, 0x80000000, 0xa0)),
        ("target 0xffffffff", make(target=0xffffffff),
         (0xfffffff5, "hi", b"\x00" * 16, 0xffffffff, 0xa0)),
        ("nonempty resref NUL padded",
         make(resref=b"rgx_celie\x00" + b"\x00" * 6),
         (0xfffffff5, "hi", b"rgx_celie\x00" + b"\x00" * 6,
          0x80004dd3, 0xa0)),
        ("full 16-char resref no NUL",
         make(resref=b"Abcdefghij0123_4"),
         (0xfffffff5, "hi", b"Abcdefghij0123_4",
          0x80004dd3, 0xa0)),
        ("non-ASCII strict UTF-8 text",
         make(text="Célie — gris-gris"),
         (0xfffffff5, "Célie — gris-gris", b"\x00" * 16,
          0x80004dd3, 0xa0)),
        ("1-char minimal text 34-byte body", make(text=b"x"),
         (0xfffffff5, "x", b"\x00" * 16, 0x80004dd3, 0xa0)),
    ]
    for label, body, want in valid:
        check_parse(body, want, label)
    check_eq(len(make(text=b"x")), 34, "minimal body length")

    # Every valid stale tail 0xa0-0xa7 accepted exactly.
    for tail in range(0xa0, 0xa8):
        check_parse(make(tail=tail),
                    (0xfffffff5, "hi", b"\x00" * 16,
                     0x80004dd3, tail),
                    "valid stale tail %#04x" % tail)

    # Validators, each isolated, exact message.
    refusals = [
        ("differing speaker oids", make(speaker2=0xfffffff4),
         "dialog reply echo speaker oids differ"),
        ("zero speaker oid", make(speaker=0),
         "dialog reply echo speaker oid is zero"),
        ("target zero lacks high bit", make(target=0),
         "dialog reply echo target oid 0x0 lacks high bit"),
        ("target 0x7fffffff lacks high bit",
         make(target=0x7fffffff),
         "dialog reply echo target oid 0x7fffffff lacks high bit"),
        ("empty text 33-byte boundary", make(text=b""),
         "dialog reply echo text is empty"),
        ("invalid UTF-8 text", make(text=b"\xff\xfe"),
         "dialog reply echo text is not valid UTF-8"),
        ("resref junk after first NUL",
         make(resref=b"abc\x00x" + b"\x00" * 11),
         "dialog reply echo resref malformed: %r"
         % (b"abc\x00x" + b"\x00" * 11,)),
        ("resref hyphen charset", make(resref=b"bad-name" + b"\x00" * 8),
         "dialog reply echo resref malformed: %r"
         % (b"bad-name" + b"\x00" * 8,)),
        ("resref space charset", make(resref=b"bad name" + b"\x00" * 8),
         "dialog reply echo resref malformed: %r"
         % (b"bad name" + b"\x00" * 8,)),
        ("resref dot charset", make(resref=b"bad.name" + b"\x00" * 8),
         "dialog reply echo resref malformed: %r"
         % (b"bad.name" + b"\x00" * 8,)),
        ("resref non-ASCII charset",
         make(resref=b"caf\xc3\xa9" + b"\x00" * 11),
         "dialog reply echo resref malformed: %r"
         % (b"caf\xc3\xa9" + b"\x00" * 11,)),
        ("tail bitpos 4", make(tail=0x80),
         "dialog reply echo fragment tail 0x80 is not "
         "bitpos 5 with both BOOLs 0"),
        ("tail bitpos 6", make(tail=0xc0),
         "dialog reply echo fragment tail 0xc0 is not "
         "bitpos 5 with both BOOLs 0"),
        ("tail locstring BOOL set", make(tail=0xb0),
         "dialog reply echo fragment tail 0xb0 is not "
         "bitpos 5 with both BOOLs 0"),
        ("tail Helper BOOL set", make(tail=0xa8),
         "dialog reply echo fragment tail 0xa8 is not "
         "bitpos 5 with both BOOLs 0"),
        ("tail both BOOLs set", make(tail=0xb8),
         "dialog reply echo fragment tail 0xb8 is not "
         "bitpos 5 with both BOOLs 0"),
    ]
    for label, body, message in refusals:
        expect_raises(
            message,
            lambda b=body: parse_dialog_reply_echo_frame(b),
            label)
    check_eq(len(make(text=b"")), 33, "empty-text body length")

    # Length legs: truncation/trailing separate from field.
    length_refusals = [
        ("empty body", b"",
         "dialog reply echo frame too short: 0 bytes"),
        ("32 zero bytes", b"\x00" * 32,
         "dialog reply echo frame too short: 32 bytes"),
        ("mid-truncation 40 bytes", bag[:40],
         "dialog reply echo length mismatch: "
         "len field 46, body 40"),
        ("one byte short", bag[:-1],
         "dialog reply echo length mismatch: "
         "len field 46, body 78"),
        ("one trailing byte", bag + b"\x00",
         "dialog reply echo length mismatch: "
         "len field 46, body 80"),
        ("length field ln-1", make(ln=1),
         "dialog reply echo length mismatch: "
         "len field 1, body 35"),
        ("length field ln+1", make(ln=3),
         "dialog reply echo length mismatch: "
         "len field 3, body 35"),
        ("length field ln=0 full body", make(ln=0),
         "dialog reply echo length mismatch: "
         "len field 0, body 35"),
        ("length field ln=0xffffffff", make(ln=0xffffffff),
         "dialog reply echo length mismatch: "
         "len field 4294967295, body 35"),
    ]
    for label, body, message in length_refusals:
        expect_raises(
            message,
            lambda b=body: parse_dialog_reply_echo_frame(b),
            label)

    # Coercion, refuse side, exact messages.
    hex_msg = "dialog reply echo frame body is not strict hex"
    coercion_refusals = [
        ("odd-length hex", ECHO_BAG[:-1], hex_msg),
        ("non-hex hex", "zz" + ECHO_BAG[2:], hex_msg),
        ("whitespace hex", ECHO_BAG[:20] + " " + ECHO_BAG[21:],
         hex_msg),
        ("0x-prefixed hex", "0x" + ECHO_BAG, hex_msg),
        ("empty hex decodes empty then too short", "",
         "dialog reply echo frame too short: 0 bytes"),
        ("None input", None,
         "dialog reply echo frame body is not bytes or hex: "
         "NoneType"),
        ("int input", 123,
         "dialog reply echo frame body is not bytes or hex: int"),
        ("list input", [1, 2],
         "dialog reply echo frame body is not bytes or hex: list"),
        ("dict input", {},
         "dialog reply echo frame body is not bytes or hex: dict"),
    ]
    for label, body, message in coercion_refusals:
        expect_raises(
            message,
            lambda b=body: parse_dialog_reply_echo_frame(b),
            label)

    print("test_dialog_reply_echo_parse: PASS (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
