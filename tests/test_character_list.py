#!/usr/bin/env python3
"""Character-list (P 11 02) parse regression tests (#490 audit).

Both payloads are live captures from the test server
(2026-12-02). The first holds two characters with EMPTY
last names - the only shape the original parser handled,
because it mistook the empty last name's length field for
a "four zero bytes" field. The second holds a character
WITH a last name; the original parser returned [] for it,
which stalled player entry (no list entry -> no select ->
no load) and, masked by a lobby in-world false positive,
sent the 2026-12-02 party test down a dead end.

Hardened per the #490 desk audit: every verdict goes
through the explicit check() counter so the result
survives python3 -O (bare asserts would be stripped and
the runner would still print PASS); the well-formed empty
list [] is asserted beside the malformed None cases;
portrait/marker/tail fields, the count field, in-entry
truncations and length lies, and name-join/identity edges
are pinned; fixtures carry field offsets and length pins;
and the exact-offset caller contract is pinned (session
callers slice payload[off:off + total] before calling, so
prefix/offset/bundle forms refuse here).

Malformed is None, never a partial list, distinct from a
well-formed empty list [] (#319): a partial/garbage list
must never select or fire the empty-list direct load.

Run: python3 tests/test_character_list.py
     python3 -O tests/test_character_list.py  (same count)
"""
import ast
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                "src"))

from nwn_dm_mcp.protocol import parse_character_list  # noqa: E402

# ------------------------------------------------------------ verdict
CHECKS = [0]
FAILURES = []


def check(condition, label):
    CHECKS[0] += 1
    if not condition:
        FAILURES.append(label)
        print("FAIL check:", label)
    return bool(condition)


def expect(payload, want, label):
    got = parse_character_list(payload)
    check(got == want, "%s: got %r want %r" % (label, got, want))
    return got


def expect_none(payload, label):
    got = parse_character_list(payload)
    check(got is None, "%s: got %r want None" % (label, got))


# ------------------------------------------------------------ fixtures
# Field map, both captures: [0] direction 0x50, [1] major
# 0x11, [2] minor 0x02, [3:7] u32 LE declared length
# (total - 1), [7:9] u16 LE count, then per entry a
# CExoString first name (u32 LE length + bytes), a
# CExoString last name, the 16-byte resref field, and the
# 25-byte tail (marker 11 ff ff, 16-byte portrait resref,
# 6 opaque trailing bytes), then one fragment byte.
#
# CAPTURE_NO_LASTNAME (120 bytes, declared 0x77, count 2):
#   entry 1 at 9:  first len [9:13]=6 "kitteh" [13:19],
#     last len [19:23]=0, resref [23:39] "kitteh",
#     marker [39:42], portrait [42:58] "po_shkitsune9t_",
#     tail6 [58:64] 01 03 00 00 00 01
#   entry 2 at 64: first len [64:68]=6 "Legal1" [68:74],
#     last len [74:78]=0, resref [78:94] "legalplayer1",
#     marker [94:97], portrait [97:113], tail6 [113:119]
#   fragment [119] = e1
CAPTURE_NO_LASTNAME = bytes.fromhex(
    "501102770000000200060000006b6974746568000000006b69747465"
    "680000000000000000000011ffff706f5f73686b697473756e653974"
    "5f00010300000001060000004c6567616c31000000006c6567616c70"
    "6c61796572310000000011ffff706f5f73686b697473756e6539745f"
    "00010300000001e1")
# CAPTURE_WITH_LASTNAME (79 bytes, declared 0x4e, count 1):
#   entry at 9: first len [9:13]=9 "Eltharion" [13:22],
#     last len [22:26]=11 "Moonwatcher" [26:37],
#     resref [37:53] "legalplayer2", marker [53:56],
#     portrait [56:72] "po_shkitsune9t_",
#     tail6 [72:78] 01 03 00 00 00 01, fragment [78] = a1
CAPTURE_WITH_LASTNAME = bytes.fromhex(
    "5011024e000000010009000000456c74686172696f6e0b0000004d6f"
    "6f6e776174636865726c6567616c706c61796572320000000011ffff"
    "706f5f73686b697473756e6539745f00010300000001a1")

WANT_NO_LASTNAME = [("kitteh", "kitteh"),
                    ("Legal1", "legalplayer1")]
WANT_WITH_LASTNAME = [("Eltharion Moonwatcher", "legalplayer2")]


# ------------------------------------------------------------ builders
def server_msg(body, direction=b"P", major=0x11, minor=0x02):
    return (direction + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    raw = text if isinstance(text, bytes) else text.encode()
    return struct.pack("<I", len(raw)) + raw


def entry(first, last, resref, portrait=b"po_hu_m_01",
          tail6=b"\x01\x03\x00\x00\x00\x01",
          marker=b"\x11\xff\xff"):
    field = resref if isinstance(resref, bytes) else \
        resref.encode().ljust(16, b"\x00")
    pfield = portrait if len(portrait) == 16 else \
        portrait.ljust(16, b"\x00")
    return exo(first) + exo(last) + field + marker + pfield + tail6


def char_list(entries, trailing=b"\xe1", count=None):
    n = len(entries) if count is None else count
    return server_msg(struct.pack("<H", n)
                      + b"".join(entries) + trailing)


def mutated(payload, offset, value):
    buf = bytearray(payload)
    buf[offset] = value
    return bytes(buf)


# ------------------------------------------------------------ tests
def test_fixture_length_and_offset_pins():
    check(len(CAPTURE_NO_LASTNAME) == 120, "capture1 length 120")
    check(len(CAPTURE_WITH_LASTNAME) == 79, "capture2 length 79")
    for cap, declared, count in (
            (CAPTURE_NO_LASTNAME, 0x77, 2),
            (CAPTURE_WITH_LASTNAME, 0x4E, 1)):
        check(cap[0:3] == b"P\x11\x02", "signature pin")
        check(struct.unpack_from("<I", cap, 3)[0] == declared,
              "declared length pin")
        check(declared == len(cap) - 1, "declared is total-1")
        check(struct.unpack_from("<H", cap, 7)[0] == count,
              "count offset pin")
    check(CAPTURE_NO_LASTNAME[39:42] == b"\x11\xff\xff",
          "capture1 entry1 marker offset")
    check(CAPTURE_NO_LASTNAME[42:57] == b"po_shkitsune9t_",
          "capture1 entry1 portrait offset")
    check(CAPTURE_NO_LASTNAME[94:97] == b"\x11\xff\xff",
          "capture1 entry2 marker offset")
    check(CAPTURE_NO_LASTNAME[119] == 0xE1, "capture1 fragment")
    check(CAPTURE_WITH_LASTNAME[53:56] == b"\x11\xff\xff",
          "capture2 marker offset")
    check(CAPTURE_WITH_LASTNAME[56:71] == b"po_shkitsune9t_",
          "capture2 portrait offset")
    check(CAPTURE_WITH_LASTNAME[72:78]
          == b"\x01\x03\x00\x00\x00\x01", "capture2 tail6 offset")
    check(CAPTURE_WITH_LASTNAME[78] == 0xA1, "capture2 fragment")


def test_golden_captures_exact():
    expect(CAPTURE_NO_LASTNAME, WANT_NO_LASTNAME,
           "two empty-last-name entries")
    expect(CAPTURE_WITH_LASTNAME, WANT_WITH_LASTNAME,
           "joined first+last name")
    # bytearray is an accepted input type, same verdict.
    expect(bytearray(CAPTURE_WITH_LASTNAME), WANT_WITH_LASTNAME,
           "bytearray input")


def test_empty_list_is_not_none():
    for trailing in (b"\xe1", b"", b"\x00", b"\xff"):
        got = expect(char_list([], trailing=trailing), [],
                     "well-formed empty list trailing %r"
                     % (trailing,))
        check(got is not None, "empty list is not None")
        check(type(got) is list, "empty list type is list")
    # The garbage shapes that must NOT read as empty.
    for garbage in (b"", b"P\x11\x03", b"P\x11\x02\x01\x00"):
        expect_none(garbage, "garbage %r" % (garbage,))


def test_count_field_contradictions():
    good = entry("Kitteh", "", "kitteh")
    other = entry("Other", "", "other1")
    expect_none(char_list([good], count=0),
                "count 0 with entry trailing")
    expect_none(char_list([good], count=2),
                "count greater than entries present")
    expect_none(char_list([good, other], count=1),
                "count smaller than entries present")
    expect_none(char_list([good], count=0xFFFF),
                "count 0xffff")
    expect_none(char_list([], count=1), "count 1, no entries")
    expect(char_list([good], count=1), [("Kitteh", "kitteh")],
           "count agrees")
    # Trailing garbage past the one fragment byte refuses,
    # with and without entries.
    expect_none(char_list([good], trailing=b"\xe1\xe1"),
                "two trailing bytes")
    expect_none(char_list([], trailing=b"\x00" * 8),
                "empty list, 8 trailing bytes")
    expect_none(char_list([good], trailing=b"junk"),
                "trailing junk word")


def test_portrait_marker_tail_mutations():
    cap = CAPTURE_WITH_LASTNAME
    # Each marker byte is load-bearing.
    for j in range(3):
        expect_none(mutated(cap, 53 + j, cap[53 + j] ^ 0x01),
                    "marker byte %d mutated" % j)
    # Portrait is validated as a strict resref field but
    # never surfaces in the output: a different valid
    # portrait parses identically, an invalid one refuses.
    expect(char_list([entry("Kitteh", "", "kitteh",
                            portrait=b"po_dw_f_99_")]),
           [("Kitteh", "kitteh")], "different valid portrait")
    expect_none(char_list([entry("Kitteh", "", "kitteh",
                                 portrait=b"\x00" * 16)]),
                "empty portrait field")
    expect_none(mutated(cap, 56, 0x00), "portrait emptied")
    expect(cap[:71] + b"A" + cap[72:], WANT_WITH_LASTNAME,
           "portrait filled to full 16 chars still valid")
    expect(mutated(cap, 70, 0x00), WANT_WITH_LASTNAME,
           "portrait shortened by earlier NUL still valid")
    expect_none(char_list([entry(
        "Kitteh", "", "kitteh",
        portrait=b"po\x00junkjunkjunk")]),
        "portrait junk after NUL")
    # The 6 tail bytes after the portrait are opaque (no
    # documented constants in this message, unlike the
    # roster tail): every single-byte flip parses the same.
    for j in range(6):
        expect(mutated(cap, 72 + j, cap[72 + j] ^ 0xFF),
               WANT_WITH_LASTNAME, "tail6 byte %d opaque" % j)
    expect(char_list([entry("Kitteh", "", "kitteh",
                            tail6=b"\x00" * 6)]),
           [("Kitteh", "kitteh")], "tail6 all zero")
    expect(char_list([entry("Kitteh", "", "kitteh",
                            tail6=b"\xff" * 6)]),
           [("Kitteh", "kitteh")], "tail6 all ff")
    # Fragment byte: any single byte, or none, is accepted.
    expect(mutated(cap, 78, 0x00), WANT_WITH_LASTNAME,
           "fragment byte 00")
    reframed = (cap[:3] + struct.pack("<I", 77) + cap[7:78])
    expect(reframed, WANT_WITH_LASTNAME,
           "fragment byte absent, reframed")
    # Resref field screening at the capture offsets.
    expect_none(mutated(cap, 37, 0x20), "resref leading space")
    expect_none(mutated(cap, 52, 0x41), "resref junk after NUL")
    expect(mutated(cap, 49, 0x41),
           [("Eltharion Moonwatcher", "legalplayer2A")],
           "resref extended into first NUL still valid")
    expect_none(mutated(cap, 50, 0x41),
                "resref junk after terminator")


def test_truncation_every_cut():
    # Raw truncation: declared length disagrees, always None.
    # Reframed truncation (declared length corrected): the
    # bounds checks past the header must refuse every cut
    # except dropping only the fragment byte.
    for cap, want, name in (
            (CAPTURE_NO_LASTNAME, WANT_NO_LASTNAME, "capture1"),
            (CAPTURE_WITH_LASTNAME, WANT_WITH_LASTNAME,
             "capture2")):
        for cut in range(len(cap)):
            expect_none(cap[:cut],
                        "%s raw trunc %d" % (name, cut))
            trunc = cap[:cut]
            if len(trunc) >= 7:
                trunc = (trunc[:3]
                         + struct.pack("<I", len(trunc) - 1)
                         + trunc[7:])
            if cut == len(cap) - 1:
                expect(trunc, want,
                       "%s reframed drop-fragment" % name)
            else:
                expect_none(trunc,
                            "%s reframed trunc %d" % (name, cut))


def test_length_lies_both_directions():
    cap = CAPTURE_WITH_LASTNAME
    # First-name length at [9:13]=9, last-name at [22:26]=11.
    for offset, true_len, field in ((9, 9, "first"),
                                    (22, 11, "last")):
        for lied in (true_len - 2, true_len - 1, true_len + 1,
                     true_len + 2, 65, 0xFFFFFFFF):
            buf = bytearray(cap)
            struct.pack_into("<I", buf, offset, lied)
            expect_none(bytes(buf),
                        "%s length lie %d" % (field, lied))
    # Declared message length lies refuse in both directions.
    for delta in (-1, 1):
        buf = bytearray(cap)
        struct.pack_into("<I", buf, 3, len(cap) - 1 + delta)
        expect_none(bytes(buf), "declared length %+d" % delta)


def test_name_join_and_identity_edges():
    expect(char_list([entry("Mary Jane", "Watson", "mj")]),
           [("Mary Jane Watson", "mj")], "internal-space first")
    expect(char_list([entry("Kit", "   ", "kitteh")]),
           [("Kit", "kitteh")], "whitespace-only last collapses")
    expect(char_list([entry("  Kit  ", "Moon", "kitteh")]),
           [("Kit   Moon", "kitteh")],
           "join is first + space + last, outer strip only")
    expect(char_list([entry("Ren\u00e9e", "C\u00f4t\u00e9",
                            "renee")]),
           [("Ren\u00e9e C\u00f4t\u00e9", "renee")],
           "UTF-8 names")
    expect(char_list([entry("O'Brien", "", "obrien")]),
           [("O'Brien", "obrien")], "apostrophe name")
    # Duplicate display names with distinct resrefs parse:
    # identity is the resref, select-by-name ambiguity is a
    # caller concern pinned here as accepted at this layer.
    expect(char_list([entry("Same", "", "aaa"),
                      entry("Same", "", "bbb")]),
           [("Same", "aaa"), ("Same", "bbb")],
           "duplicate display names, distinct resrefs")
    # Duplicate resrefs refuse, case-insensitively.
    expect_none(char_list([entry("A", "", "kitteh"),
                           entry("B", "", "KITTEH")]),
                "duplicate resref case-insensitive")
    # Ordering is wire order, beyond two entries.
    expect(char_list([entry("C", "", "c3"), entry("A", "", "a1"),
                      entry("B", "", "b2")]),
           [("C", "c3"), ("A", "a1"), ("B", "b2")],
           "three entries wire order")
    # First name must be present and non-blank even when a
    # last name exists; control/format bytes refuse.
    for bad_first in ("", "   ", b"A\x00B", b"A\x01B",
                      b"A\tB", b"A\x7fB", b"\xff\xfe",
                      "A\u200bB", "A\u202eB"):
        expect_none(char_list([entry(bad_first, "Moon", "x1")]),
                    "bad first name %r" % (bad_first,))
    for bad_last in (b"A\x00B", b"\xff\xfe", "A\u200bB"):
        expect_none(char_list([entry("Kit", bad_last, "x1")]),
                    "bad last name %r" % (bad_last,))
    # Name length cap: 64 accepted, 65 refused, both fields.
    expect(char_list([entry("A" * 64, "", "x1")]),
           [("A" * 64, "x1")], "first name 64")
    expect_none(char_list([entry("A" * 65, "", "x1")]),
                "first name 65")
    expect(char_list([entry("A", "B" * 64, "x1")]),
           [("A " + "B" * 64, "x1")], "last name 64")
    expect_none(char_list([entry("A", "B" * 65, "x1")]),
                "last name 65")


def test_exact_offset_caller_contract():
    cap = CAPTURE_WITH_LASTNAME
    # Callers slice the walked message before calling
    # (session.py payload[off:off + total]); anything else
    # refuses here rather than scanning for the signature.
    expect_none(b"\x00" + cap, "one prefix byte")
    expect_none(b"XX" + cap, "signature at offset 2")
    expect_none(cap + cap, "appended bundle frame raw")
    expect_none(server_msg(cap[7:] + cap),
                "appended bundle frame reframed")
    expect_none(server_msg(cap[7:], direction=b"p"),
                "wrong direction byte")
    expect_none(server_msg(cap[7:], major=0x12),
                "wrong major byte")
    expect_none(server_msg(cap[7:], minor=0x03),
                "wrong minor byte")
    for bad_type in (None, "P\x11\x02", 5, [1, 2],
                     memoryview(cap)):
        expect_none(bad_type, "non-bytes input %r"
                    % (type(bad_type).__name__,))


def test_no_bare_asserts_in_this_file():
    # The verdict must survive -O: no assert statements
    # anywhere in this file (AST check, itself check()-ed).
    with open(os.path.abspath(__file__), "rb") as fh:
        tree = ast.parse(fh.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check(asserts == [], "no bare assert statements")
    check(CHECKS[0] > 0, "check counter is live")


EXPECTED_TESTS = [
    "test_count_field_contradictions",
    "test_empty_list_is_not_none",
    "test_exact_offset_caller_contract",
    "test_fixture_length_and_offset_pins",
    "test_golden_captures_exact",
    "test_length_lies_both_directions",
    "test_name_join_and_identity_edges",
    "test_no_bare_asserts_in_this_file",
    "test_portrait_marker_tail_mutations",
    "test_truncation_every_cut",
]

if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    names = [n for n, _ in tests]
    check(names == EXPECTED_TESTS,
          "discovered tests exact: %r" % (names,))
    crashed = 0
    for name, fn in tests:
        before = len(FAILURES)
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - report all
            crashed += 1
            FAILURES.append("%s crashed %s: %s"
                            % (name, type(exc).__name__, exc))
            print("FAIL", name, type(exc).__name__, exc)
            continue
        print(("PASS " if len(FAILURES) == before else "FAIL ")
              + name)
    print("%d checks, %d failures, %d/%d tests passed"
          % (CHECKS[0], len(FAILURES),
             len(tests) - crashed, len(tests)))
    print("test_character_list: "
          + ("PASS" if not FAILURES else "FAIL"))
    sys.exit(1 if FAILURES else 0)
