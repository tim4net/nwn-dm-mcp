#!/usr/bin/env python3
"""#336 object-stream parser slice residual tests,
audit-hardened (#687).

Every verdict goes through counted check()/check_eq()
helpers raising AssertionError, so the verdict survives
python3 -O (the old file was 54 bare asserts with an
unconditional PASS print: under -O a repository
false-mint, a wrong body_len split, or a lost tail
still passed). An AST self-check pins zero bare
asserts, a negative control proves check() can fail,
and the final line pins the exact check and test
counts, identical plain and -O.

Exact pins, per the #687 defect classes: full
repository item dicts for every legal tag (C/R/M/c/r)
and op (A/D/U/M), P-op and undefined-tag exclusion,
slot-mask matrix (0, single bits to 0x20000, above
0x3FFFF, multi-bit, GID slot-delete), grid 32/33 and
oid boundaries (0, 1, 0x7EFFFFFF, 0x7F000000, high
bit clear), duplicate/conflicting exact dicts,
truncation matrix per op, name-mining boundaries
(run 3 vs 4, name at exact end, non-ASCII prefix,
space run), playerupdate_body_len exact lengths for
every group (0x0200 automap, 0x0100 item types
0x44/0x41 w1 matrix/0x53, 0x2000 oid lists, 0x0800
ability, 0x1000 header-only, unknown bits) and the
known-remainder heads, bundled Add legal exact dict
(position rounding, 0/1000 bounds, name record and
its refusal causes split by single cause), bundled
Delete exact dicts (duplicate, truncated-head tail
fields, stop-at-non-Delete), parse_object_update
framing/identity exact tails, area-object pair
matrix, PlayerUpdate exact record plus repository
confinement (pinned vs scan_unbound), records after
the bundled Delete run, standalone Delete walk forms,
UpdateObject position/target/ff/action groups exact,
unknown mask bits, and tail strings with offsets.
Non-bytes matrices (str/None/list/int/bytearray/
byte and non-byte memoryview) pin every entry point.

Residuals pinned as-is, not endorsed: a non-final
short repository record drops silently (only the
final one markers); a bundled Add of len 6-13 mints
with position None; a truncated Delete head with no
prior record returns [] (no marker) and a wrong-
subtype truncated head still markers as
truncated_delete_head; an UpdateObject subtype-9 or
wire-0x80000000 head with mask 0 is eaten by the
area-object pair walk before identity checks run;
repository_items after a Delete run lists before
the bundled_delete record; f32 scale 0.05 reads
0.0500000007 so it passes the >0.05 gate; action
target wire 0xFFFFFFFF decodes (only 0x80000000 and
0xFF000000 are excluded); a name run keeps its
leading/trailing spaces.

Run: python3 tests/test_object_stream_336_residual.py
"""
import ast
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    _bundled_add_records, _bundled_delete_records,
    parse_object_update, parse_repository_items,
    playerupdate_body_len)

CHECKS = [0]
EXPECTED_CHECKS = 296
EXPECTED_TESTS = 28


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (label, got, want))


def msg(body):
    total = 6 + len(body) + 1
    return (bytes([0x50, 0x05, 0x01])
            + total.to_bytes(4, "little") + body + b"\x00")


def add(tag, x, y, oid, base=17, name=b""):
    return (b"G" + tag + b"A" + bytes([x, y])
            + (oid | 0x80000000).to_bytes(4, "little")
            + bytes([base]) + b"\x00\x00" + name
            + b"\x00" * 8)


def item(tag, op, oid=9001, grid=None, base=None,
         slot=None, name=None, **flags):
    rec = {"tag": tag, "op": op,
           "object_id": oid,
           "wire_oid": (oid | 0x80000000)
           if oid is not None else None,
           "grid": grid, "base_item": base,
           "slot_mask": slot, "name": name,
           "signature_scan": True}
    rec.update(flags)
    return rec


def tail_rec(rtype, raw, strings=None, **flags):
    rec = {"kind": "unparsed_tail", "record_type": rtype,
           "tail_len": len(raw), "tail_hex": raw.hex(),
           "strings": strings or []}
    rec.update(flags)
    return rec


def badd(subtype, wire, x=37.0, y=33.6, extra=b""):
    return (bytes([0x41, subtype])
            + wire.to_bytes(4, "little")
            + struct.pack("<ff", x, y) + extra)


def bdel(wire, subtype=5):
    return (bytes([0x44, subtype])
            + wire.to_bytes(4, "little"))


DEL = {"kind": "bundled_delete", "object_id": 21844,
       "wire_oid": 0x80005554, "subtype": 5}
BADD = {"kind": "bundled_add", "object_id": 31788,
        "wire_oid": 0x80007C2C, "subtype": 5,
        "position": (37.0, 33.6), "name": None}
PU_WIRE = 0xFFFFFFCF
UO_WIRE = 0xFFFFFFDB


def pu_msg(rest, wire=PU_WIRE):
    return parse_object_update(
        msg(b"\x49" + wire.to_bytes(4, "little") + rest))


def uo(mask, payload=b"", wire=UO_WIRE, subtype=5):
    return parse_object_update(msg(
        b"\x55" + bytes([subtype])
        + wire.to_bytes(4, "little")
        + mask.to_bytes(4, "little") + payload))


def uo_rec(mask, payload_hex=b"", **over):
    rec = {"kind": "update_object",
           "object_id": UO_WIRE & 0x7FFFFFFF,
           "wire_oid": UO_WIRE, "mask": mask,
           "position": None, "target": None,
           "action_target_id": None,
           "action_target_wire_oid": None,
           "action_group_hex": None,
           "position_opaque_hex": None,
           "ff_group_hex": None,
           "record_hex": (b"\x55\x05"
                          + UO_WIRE.to_bytes(4, "little")
                          + mask.to_bytes(4, "little")
                          + payload_hex).hex()}
    rec.update(over)
    return rec


# --- repository slice ---

def test_repository_exact_records():
    named = item("R", "A", grid=[1, 2], base=17,
                 name="Inventory Helm",
                 name_heuristic=True)
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001, name=b"Inventory Helm")),
        [named], "named add exact")
    plain = item("R", "A", grid=[1, 2], base=17)
    check_eq(parse_repository_items(add(b"R", 1, 2, 9001)),
             [plain], "nameless add exact, no heuristic")
    for tag in b"CRMcr":
        check_eq(parse_repository_items(
            add(bytes([tag]), 1, 2, 9001)),
            [item(chr(tag), "A", grid=[1, 2], base=17)],
            "legal tag %s exact" % chr(tag))
    # Slot-layout tags do not parse via the grid layout.
    for tag in b"Ii":
        check_eq(parse_repository_items(
            add(bytes([tag]), 1, 2, 9001)), None,
            "slot tag %s grid layout refused" % chr(tag))
    # Undefined lowercase tag m and panel op mint nothing.
    check_eq(parse_repository_items(add(b"m", 1, 2, 9001)),
             None, "undefined tag m refused")
    check_eq(parse_repository_items(b"GRP" + b"\x00" * 10),
             None, "P op excluded")
    wire = (9001 | 0x80000000).to_bytes(4, "little")
    check_eq(parse_repository_items(
        b"GRD" + wire), [item("R", "D")], "delete exact")
    check_eq(parse_repository_items(
        b"GRU" + wire + b"\x00" * 8), [item("R", "U")],
        "update exact")
    check_eq(parse_repository_items(
        b"GRM" + bytes([3, 4]) + wire + b"\x00" * 4),
        [item("R", "M", grid=[3, 4])], "move exact")
    check_eq(parse_repository_items(b""), None, "empty")
    check_eq(parse_repository_items(b"\x01\x02\x03\x04"),
             None, "no signature")


def test_repository_slot_mask_matrix():
    def slotadd(mask, oid=9003, tag=b"I"):
        return (b"G" + tag + b"A"
                + mask.to_bytes(4, "little")
                + (oid | 0x80000000).to_bytes(4, "little")
                + b"\x00" * 8)
    for mask in (1, 2, 0x20000):
        check_eq(parse_repository_items(slotadd(mask)),
                 [item("I", "A", oid=9003, slot=mask)],
                 "slot mask %s exact" % hex(mask))
    check_eq(parse_repository_items(slotadd(2, tag=b"i")),
             [item("i", "A", oid=9003, slot=2)],
             "lowercase i slot exact")
    for mask in (0, 0b101, 0x3FFFF, 0x40000, 0x80000):
        check_eq(parse_repository_items(slotadd(mask)),
                 None, "slot mask %s refused" % hex(mask))
    # GID slot-delete form: mask only, no oid.
    check_eq(parse_repository_items(
        b"GID" + (1).to_bytes(4, "little")),
        [item("I", "D", oid=None, slot=1)],
        "GID exact, oid None")
    check_eq(parse_repository_items(
        b"GID" + (3).to_bytes(4, "little")), None,
        "GID multi-bit refused")
    check_eq(parse_repository_items(
        b"GID" + (0).to_bytes(4, "little")), None,
        "GID mask 0 refused")


def test_repository_grid_oid_boundaries():
    check_eq(parse_repository_items(add(b"R", 32, 32, 9001)),
             [item("R", "A", grid=[32, 32], base=17)],
             "grid 32 legal")
    check_eq(parse_repository_items(add(b"R", 33, 2, 9001)),
             None, "grid x 33 refused")
    check_eq(parse_repository_items(add(b"R", 1, 33, 9001)),
             None, "grid y 33 refused")
    check_eq(parse_repository_items(add(b"R", 1, 2, 0)),
             None, "oid 0 refused")
    check_eq(parse_repository_items(add(b"R", 1, 2, 1)),
             [item("R", "A", oid=1, grid=[1, 2], base=17)],
             "oid 1 legal")
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 0x7EFFFFFF)),
        [item("R", "A", oid=0x7EFFFFFF, grid=[1, 2],
              base=17)], "oid below PC range legal")
    for oid in (0x7F000000, 0x7FFFFFFF):
        check_eq(parse_repository_items(
            add(b"R", 1, 2, oid)), None,
            "oid %s refused" % hex(oid))
    clear = (b"GRA" + bytes([1, 2])
             + (9001).to_bytes(4, "little")
             + b"\x11\x00\x00" + b"\x00" * 8)
    check_eq(parse_repository_items(clear), None,
             "high bit clear refused")
    # Move/delete share the oid gate.
    check_eq(parse_repository_items(
        b"GRM" + bytes([33, 4])
        + (9001 | 0x80000000).to_bytes(4, "little")
        + b"\x00" * 4), None, "move grid 33 refused")
    check_eq(parse_repository_items(
        b"GRD" + (0x80000000).to_bytes(4, "little")),
        None, "delete sentinel oid refused")


def test_repository_duplicate_conflict_exact():
    first = item("R", "A", grid=[1, 2], base=17,
                 duplicate_oid=True)
    second = item("R", "A", grid=[3, 4], base=17,
                  duplicate_oid=True)
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001) + add(b"R", 3, 4, 9001)),
        [first, second],
        "duplicate exact, no conflicting_ops")
    wire = (9001 | 0x80000000).to_bytes(4, "little")
    conf_a = item("R", "A", grid=[1, 2], base=17,
                  duplicate_oid=True, conflicting_ops=True)
    conf_d = item("R", "D", duplicate_oid=True,
                  conflicting_ops=True)
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001) + b"GRD" + wire),
        [conf_a, conf_d],
        "conflict sets duplicate too, exact")
    conf_a2 = item("R", "A", grid=[3, 4], base=17,
                   duplicate_oid=True,
                   conflicting_ops=True)
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001) + add(b"R", 3, 4, 9001)
        + b"GRD" + wire),
        [conf_a, conf_a2, conf_d], "triple exact")
    # Distinct oids flag nothing.
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001) + add(b"R", 3, 4, 9002)),
        [item("R", "A", grid=[1, 2], base=17),
         item("R", "A", oid=9002, grid=[3, 4], base=17)],
        "distinct oids unflagged")


def test_repository_truncation_matrix():
    good = item("R", "A", grid=[1, 2], base=17)
    trunc_a = item("R", "A", oid=None, truncated=True)
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001) + b"GRA\x01"),
        [good, trunc_a], "truncated final add marker")
    check_eq(parse_repository_items(b"GRA\x01"),
             [trunc_a], "truncated only record")
    # Residual: non-final short record drops silently.
    check_eq(parse_repository_items(
        b"GRA\x01" + add(b"R", 1, 2, 9001)), [good],
        "non-final short dropped (residual)")
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001) + b"GRD\x01\x02"),
        [good, item("R", "D", oid=None, truncated=True)],
        "truncated final delete marker")
    check_eq(parse_repository_items(b"GRU\x01"),
             [item("R", "U", oid=None, truncated=True)],
             "truncated update marker")
    check_eq(parse_repository_items(b"GRM\x01\x02"),
             [item("R", "M", oid=None, truncated=True)],
             "truncated move marker")
    check_eq(parse_repository_items(b"GIA\x01\x02\x03"),
             [item("I", "A", oid=None, truncated=True)],
             "truncated slot marker")


def test_repository_name_mining():
    plain = item("R", "A", grid=[1, 2], base=17)
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001, name=b"Abc\x00")), [plain],
        "run of 3 not a name")
    at_end = (b"GRA" + bytes([1, 2])
              + (9001 | 0x80000000).to_bytes(4, "little")
              + b"\x11\x00\x00Helm")
    check_eq(parse_repository_items(at_end),
             [item("R", "A", grid=[1, 2], base=17,
                   name="Helm", name_heuristic=True)],
             "run of 4 at exact end")
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001, name=b"\xff\xfeHelm\x00")),
        [item("R", "A", grid=[1, 2], base=17, name="Helm",
              name_heuristic=True)],
        "non-ASCII prefix skipped")
    check_eq(parse_repository_items(
        add(b"R", 1, 2, 9001, name=b"  Helm  \x00")),
        [item("R", "A", grid=[1, 2], base=17,
              name="  Helm  ", name_heuristic=True)],
        "space run kept verbatim (residual)")


def test_repository_nonbytes_matrix():
    good = [item("R", "A", grid=[1, 2], base=17)]
    raw = add(b"R", 1, 2, 9001)
    for bad in ("GRA....", None, [0x47, 0x52, 0x41], 123):
        check_eq(parse_repository_items(bad), None,
                 "non-bytes %s refused"
                 % type(bad).__name__)
    check_eq(parse_repository_items(bytearray(raw)), good,
             "bytearray accepted")
    check_eq(parse_repository_items(memoryview(raw)), good,
             "byte memoryview accepted")
    check_eq(parse_repository_items(
        memoryview(b"GRAA").cast("H")), None,
        "non-byte memoryview refused")


# --- playerupdate_body_len ---

def pu(mask, body=b""):
    return mask.to_bytes(2, "little") + body


def test_playerupdate_mask_and_remainder():
    check_eq(playerupdate_body_len(b""), None, "empty")
    check_eq(playerupdate_body_len(b"\x00"), None,
             "rest under 2 bytes")
    check_eq(playerupdate_body_len(pu(0)), 2, "zero mask")
    check_eq(playerupdate_body_len(pu(0, b"\x01\x02\x03")),
             None, "zero mask garbage remainder")
    for head in (0x41, 0x44, 0x47, 0x49, 0x55):
        check_eq(playerupdate_body_len(
            pu(0, bytes([head]))), 2,
            "remainder head %s known" % hex(head))
    check_eq(playerupdate_body_len(pu(0x1000)), 2,
             "0x1000 header-only")
    check_eq(playerupdate_body_len(pu(0x1000, b"\x47")), 2,
             "0x1000 before repository")
    for bit in (0x0001, 0x4000, 0x8000, 0x0040):
        check_eq(playerupdate_body_len(pu(bit)), None,
                 "unknown mask bit %s" % hex(bit))


def test_playerupdate_groups_exact():
    check_eq(playerupdate_body_len(
        pu(0x0200, bytes([8]) + bytes(8))), 11,
        "automap n=8")
    check_eq(playerupdate_body_len(
        pu(0x0200, bytes([1]) + bytes(1))), 4,
        "automap n=1")
    check_eq(playerupdate_body_len(
        pu(0x0200, bytes([32]) + bytes(32))), 35,
        "automap n=32")
    check_eq(playerupdate_body_len(
        pu(0x0200, bytes([0]))), None, "automap n=0")
    check_eq(playerupdate_body_len(
        pu(0x0200, bytes([33]) + bytes(33))), None,
        "automap n=33")
    check_eq(playerupdate_body_len(
        pu(0x0200, bytes([8]) + bytes(4))), None,
        "automap truncated")
    check_eq(playerupdate_body_len(pu(0x0200)), None,
             "automap no count")
    check_eq(playerupdate_body_len(pu(0x0800, bytes(12))),
             14, "ability 12 bytes")
    check_eq(playerupdate_body_len(pu(0x0800, bytes(11))),
             None, "ability truncated")
    check_eq(playerupdate_body_len(pu(0x2000, bytes(8))),
             10, "oid lists 0,0")
    check_eq(playerupdate_body_len(pu(
        0x2000, (1).to_bytes(4, "little") + bytes(4)
        + (1).to_bytes(4, "little") + bytes(4))), 18,
        "oid lists 1,1")
    check_eq(playerupdate_body_len(pu(
        0x2000, (2).to_bytes(4, "little") + bytes(4))),
        None, "oid list truncated")
    check_eq(playerupdate_body_len(pu(0x2000, bytes(4))),
             None, "oid list second count missing")
    check_eq(playerupdate_body_len(pu(
        0x2B00, bytes([8]) + bytes(8) + b"\x00"
        + bytes(8) + bytes(12))), 32,
        "entry mask 0x2b00 combo exact")
    check_eq(playerupdate_body_len(pu(
        0x2A00, bytes([8]) + bytes(8) + bytes(8)
        + bytes(12))), 31, "entry mask 0x2a00 exact")


def test_playerupdate_0100_items():
    check_eq(playerupdate_body_len(pu(0x0100, b"\x00")), 3,
             "count 0")
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x00\x01")), None,
        "count 0 garbage remainder")
    for head in (0x41, 0x44, 0x47, 0x49, 0x55):
        check_eq(playerupdate_body_len(
            pu(0x0100, b"\x00" + bytes([head]))), 3,
            "0100 remainder head %s" % hex(head))
    check_eq(playerupdate_body_len(pu(0x0100)), None,
             "no count byte")
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x01\x44" + bytes(4))), 8, "0x44 item")
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x01\x44" + bytes(3))), None,
        "0x44 truncated")
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x01\x53" + bytes(8))), 12, "0x53 item")
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x01\x53" + bytes(7))), None,
        "0x53 truncated")
    # w1 drives OBJECTID (w1 & 0xfffd), 3 FLOAT
    # (w1 in 0,2,4,16,19), DWORD (w1 in 4,19).
    for w1, total in ((0, 20), (1, 12), (2, 20), (3, 12),
                      (4, 28), (16, 24), (19, 28),
                      (0x8000, 12)):
        body = (b"\x01\x41" + w1.to_bytes(2, "little")
                + b"\x00\x00" + bytes(total - 8))
        check_eq(playerupdate_body_len(pu(0x0100, body)),
                 total, "0x41 w1 %s exact" % hex(w1))
        check_eq(playerupdate_body_len(
            pu(0x0100, body[:-1])), None,
            "0x41 w1 %s truncated" % hex(w1))
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x01\x41\x00")), None,
        "0x41 head truncated")
    check_eq(playerupdate_body_len(pu(
        0x0100, b"\x02\x44" + bytes(4) + b"\x53"
        + bytes(8))), 17, "multi-item exact")
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x02\x44" + bytes(4))), None,
        "count overruns items")
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x01\x99" + bytes(8))), None,
        "unknown item type refused")
    check_eq(playerupdate_body_len(
        pu(0x0100, b"\x01\x47" + bytes(8))), None,
        "0x47 is not an item type")


def test_playerupdate_nonbytes_matrix():
    for bad in ("0001", None, [0, 0], 7):
        check_eq(playerupdate_body_len(bad), None,
                 "non-bytes %s refused"
                 % type(bad).__name__)
    check_eq(playerupdate_body_len(bytearray(pu(0))), 2,
             "bytearray accepted")
    check_eq(playerupdate_body_len(memoryview(pu(0))), 2,
             "byte memoryview accepted")
    check_eq(playerupdate_body_len(
        memoryview(b"\x00\x00").cast("H")), None,
        "non-byte memoryview refused")


# --- bundled Add / Delete ---

def test_bundled_add_legal_exact():
    check_eq(_bundled_add_records(badd(5, 0x80007C2C)),
             [BADD], "legal add exact dict")
    check_eq(_bundled_add_records(
        badd(5, 0x80007C2C, x=28.723, y=117.746)),
        [dict(BADD, position=(28.72, 117.75))],
        "position rounding exact")
    check_eq(_bundled_add_records(
        badd(5, 0x80007C2C, x=0.0, y=1000.0)),
        [dict(BADD, position=(0.0, 1000.0))],
        "position bounds 0 and 1000 legal")
    # Residual: len 6-13 mints with position None.
    short = dict(BADD, position=None)
    check_eq(_bundled_add_records(
        b"\x41\x05" + (0x80007C2C).to_bytes(4, "little")),
        [short], "len 6 position None (residual)")
    check_eq(_bundled_add_records(badd(5, 0x80007C2C)[:13]),
             [short], "len 13 position None (residual)")
    check_eq(_bundled_add_records(badd(5, 0x80007C2C)[:14]),
             [BADD], "len 14 position pinned")


def test_bundled_add_refusals():
    for subtype in (0, 4, 6, 9, 255):
        check_eq(_bundled_add_records(
            badd(subtype, 0x80007C2C)), [],
            "subtype %d refused" % subtype)
    for wire in (0xFFFFFFFF, 0xFF000000, 0x80000000, 0,
                 0x00007C2C):
        check_eq(_bundled_add_records(badd(5, wire)), [],
                 "wire %s refused" % hex(wire))
    for label, kw in (("x NaN", {"x": math.nan}),
                      ("y NaN", {"y": math.nan}),
                      ("x inf", {"x": math.inf}),
                      ("y -inf", {"y": -math.inf}),
                      ("x negative", {"x": -5.0}),
                      ("y negative", {"y": -0.1}),
                      ("x over 1000", {"x": 1000.1}),
                      ("y over 1000", {"y": 1000.1})):
        check_eq(_bundled_add_records(
            badd(5, 0x80007C2C, **kw)), [],
            "position %s refused" % label)
    check_eq(_bundled_add_records(
        b"\x42\x05" + (0x80007C2C).to_bytes(4, "little")
        + struct.pack("<ff", 1, 2)), [],
        "wrong head byte refused")
    check_eq(_bundled_add_records(b"\x41\x05\x01\x02\x03"),
             [], "short head under 6 refused")
    check_eq(_bundled_add_records(b""), [], "empty")


def test_bundled_add_name_record():
    wire = 0x80007C2C

    def namerec(w, name):
        return (b"\x50\x05" + w.to_bytes(4, "little")
                + b"\xff\xff"
                + len(name).to_bytes(4, "little") + name)

    check_eq(_bundled_add_records(
        badd(5, wire) + namerec(wire, b"Commoner")),
        [dict(BADD, name="Commoner")], "named add exact")
    check_eq(_bundled_add_records(
        badd(5, wire) + namerec(wire, b"A" * 64)),
        [dict(BADD, name="A" * 64)], "nlen 64 legal")
    for label, extra in (
            ("behind another Add head",
             b"\x41\x05" + namerec(wire, b"Commoner")),
            ("nlen 0", namerec(wire, b"")),
            ("nlen 65", namerec(wire, b"A" * 65)),
            ("name truncated",
             b"\x50\x05" + wire.to_bytes(4, "little")
             + b"\xff\xff" + (10).to_bytes(4, "little")
             + b"Ab"),
            ("non-UTF8", namerec(wire, b"\xff\xfe")),
            ("non-printable", namerec(wire, b"Ab\x01cd")),
            ("wrong wire", namerec(0x80001111, b"Commoner"))):
        check_eq(_bundled_add_records(
            badd(5, wire) + extra), [BADD],
            "name %s refused, add still mints" % label)


def test_bundled_delete_exact():
    check_eq(_bundled_delete_records(bdel(0x80005554)),
             [DEL], "legal delete exact")
    check_eq(_bundled_delete_records(
        bdel(0x80005554) + bdel(0x80005555)),
        [DEL, dict(DEL, object_id=21845,
                   wire_oid=0x80005555)],
        "delete run exact")
    check_eq(_bundled_delete_records(
        bdel(0x80005554) + bdel(0x80005554)),
        [DEL, dict(DEL, duplicate_oid=True)],
        "duplicate exact, first unflagged")
    check_eq(_bundled_delete_records(
        bdel(0x80005554) + b"\x41\x05" + bytes(4)), [DEL],
        "stop at non-Delete remainder")


def test_bundled_delete_truncation_and_refusals():
    for wire in (0xFFFFFFFF, 0xFF000000, 0x80000000, 0):
        check_eq(_bundled_delete_records(bdel(wire)), [],
                 "sentinel %s refused" % hex(wire))
    check_eq(_bundled_delete_records(bdel(0x80005554, 9)),
             [], "subtype 9 refused here")
    check_eq(_bundled_delete_records(
        b"\x45\x05" + (0x80005554).to_bytes(4, "little")),
        [], "wrong head byte refused")
    check_eq(_bundled_delete_records(
        bdel(0xFFFFFFFF) + bdel(0x80005554)), [],
        "sentinel first stops the walk")
    for raw in (b"\x44", b"\x44\x05\x01",
                b"\x44\x05\x01\x02\x03", b"\x44\x09\x01"):
        check_eq(_bundled_delete_records(
            bdel(0x80005554) + raw),
            [DEL, tail_rec(0x44, raw,
                           truncated_delete_head=True)],
            "truncated head %s exact marker" % raw.hex())
    # Residual: no prior record, no marker.
    check_eq(_bundled_delete_records(b"\x44\x05\x01"), [],
             "truncated head alone returns [] (residual)")


def test_bundled_nonbytes_matrix():
    for bad in ("4105", None, [0x41], 7):
        check_eq(_bundled_add_records(bad), [],
                 "add non-bytes %s" % type(bad).__name__)
        check_eq(_bundled_delete_records(bad), [],
                 "delete non-bytes %s" % type(bad).__name__)
    check_eq(_bundled_add_records(
        bytearray(badd(5, 0x80007C2C))), [BADD],
        "add bytearray accepted")
    check_eq(_bundled_delete_records(
        memoryview(bdel(0x80005554))), [DEL],
        "delete memoryview accepted")
    check_eq(_bundled_add_records(
        memoryview(b"\x41\x05\x00\x00").cast("H")), [],
        "add non-byte memoryview refused")


# --- parse_object_update ---

def test_parse_framing_exact():
    good = msg(bdel(0x80005554))
    check_eq(parse_object_update(good), [DEL],
             "legal delete exact")
    check_eq(parse_object_update(msg(b"")), [],
             "empty body returns []")
    check_eq(parse_object_update(b"\x50\x05\x01"), None,
             "payload under 7 refused")
    for label, head in (("direction", (0x51, 0x05, 0x01)),
                        ("major", (0x50, 0x06, 0x01)),
                        ("minor", (0x50, 0x05, 0x02))):
        check_eq(parse_object_update(
            bytes(head) + (7).to_bytes(4, "little")
            + b"\x00"), None, "wrong %s refused" % label)
    for delta in (5, -5):
        bad = bytearray(good)
        bad[3:7] = (len(good) + delta).to_bytes(4, "little")
        check_eq(parse_object_update(bytes(bad)), None,
                 "declared length %+d refused" % delta)
    check_eq(parse_object_update(good + b"\x00"), None,
             "extra trailing byte refused")
    for bad in ("P\x05\x01....", None, [0x50], 7):
        check_eq(parse_object_update(bad), None,
                 "non-bytes %s refused"
                 % type(bad).__name__)
    check_eq(parse_object_update(bytearray(good)), [DEL],
             "bytearray accepted")
    check_eq(parse_object_update(memoryview(good)), [DEL],
             "byte memoryview accepted")
    check_eq(parse_object_update(
        memoryview(good[:8]).cast("H")), None,
        "non-byte memoryview refused")


def test_parse_area_pair_matrix():
    def pair(oid, word=0x8000):
        return (oid.to_bytes(4, "little")
                + word.to_bytes(2, "little"))

    check_eq(parse_object_update(msg(pair(0x1234))),
             [{"kind": "area_object", "object_id": 0x1234}],
             "legal pair exact")
    check_eq(parse_object_update(
        msg(pair(0x1234) + pair(0x5678))),
        [{"kind": "area_object", "object_id": 0x1234},
         {"kind": "area_object", "object_id": 0x5678}],
        "two pairs exact")
    check_eq(parse_object_update(msg(pair(0x7EFFFFFF))),
             [{"kind": "area_object",
               "object_id": 0x7EFFFFFF}],
             "pair boundary legal")
    for label, raw in (("oid 0", pair(0)),
                       ("high bit", pair(0x80001234)),
                       ("PC range", pair(0x7F000000)),
                       ("wrong word", pair(0x1234, 0x8001))):
        check_eq(parse_object_update(msg(raw)),
                 [tail_rec(raw[0], raw)],
                 "pair %s tails exact" % label)


def test_parse_identity_refusals_exact():
    for wire in (0, 0x80000000, 0xFF000000, 0xFFFFFFFF):
        raw = b"\x49" + wire.to_bytes(4, "little") + b"\x00\x00"
        check_eq(pu_msg(b"\x00\x00", wire=wire),
                 [tail_rec(0x49, raw)],
                 "player subject %s tails" % hex(wire))
    check_eq(parse_object_update(msg(b"\x49\x01\x02")),
             [tail_rec(0x49, b"\x49\x01\x02")],
             "truncated subject tails")
    for wire in (0, 0xFF000000, 0xFFFFFFFF):
        raw = (b"\x55\x05" + wire.to_bytes(4, "little")
               + (0).to_bytes(4, "little"))
        check_eq(uo(0, wire=wire), [tail_rec(0x55, raw)],
                 "update wire %s tails" % hex(wire))
    # Residual: subtype-9 / wire-0x80000000 heads with
    # mask 0 satisfy the area-pair shape and are eaten
    # by that walk before identity checks run.
    check_eq(uo(0, wire=0x80005554, subtype=9),
             [{"kind": "area_object",
               "object_id": 1431570773},
              tail_rec(0, b"\x00\x00\x00\x00")],
             "subtype 9 eaten by pair walk (residual)")
    check_eq(uo(0, wire=0x80000000),
             [{"kind": "area_object", "object_id": 1365},
              tail_rec(0, b"\x00\x00\x00\x00")],
             "wire 0x80000000 eaten by pair walk (residual)")
    check_eq(uo(0), [uo_rec(0)], "legal update exact")
    check_eq(parse_object_update(msg(b"\x55\x05\x01\x02")),
             [tail_rec(0x55, b"\x55\x05\x01\x02")],
             "truncated update head tails")


def test_parse_playerupdate_exact_and_confinement():
    check_eq(pu_msg(b"\x00\x00"),
             [{"kind": "player_update",
               "object_id": PU_WIRE & 0x7FFFFFFF,
               "wire_oid": PU_WIRE, "rest_len": 2,
               "rest_hex": "0000", "mask": 0,
               "body_len": 2, "bundled_hex": ""}],
             "player_update exact dict")
    check_eq(pu_msg(b""),
             [{"kind": "player_update",
               "object_id": PU_WIRE & 0x7FFFFFFF,
               "wire_oid": PU_WIRE, "rest_len": 0,
               "rest_hex": "", "mask": None,
               "body_len": None, "bundled_hex": None}],
             "no rest exact")
    check_eq(pu_msg(b"\x00")[0]["mask"], None,
             "rest 1 byte mask None")
    # G-signature inside the pinned body mints nothing.
    gra_oid = int.from_bytes(b"GRA\x01", "little")
    rest = (bytes.fromhex("0020")
            + (1).to_bytes(4, "little")
            + gra_oid.to_bytes(4, "little")
            + (0).to_bytes(4, "little"))
    recs = pu_msg(rest)
    check_eq([r["kind"] for r in recs], ["player_update"],
             "repository confined to bundled remainder")
    check_eq(recs[0]["body_len"], 14, "confined body_len")
    check_eq(recs[0]["bundled_hex"], "", "confined bundled")
    # Legal repository after a pinned body, exact.
    repo = add(b"R", 1, 2, 9001)
    recs = pu_msg(b"\x00\x00" + repo)
    check_eq(recs[1],
             {"kind": "repository_items", "record_type": 0x47,
              "tail_len": len(repo), "tail_hex": repo.hex(),
              "strings": [],
              "items": [item("R", "A", grid=[1, 2],
                             base=17)],
              "after_player_update": True},
             "repository after player exact")
    # Unpinned body: whole-rest scan, flagged.
    recs = pu_msg(b"\x01\x00" + repo)
    check_eq(recs[0]["body_len"], None, "unbound body_len")
    check_eq(recs[0]["bundled_hex"], None,
             "unbound bundled_hex")
    check_eq(recs[1]["scan_unbound"], True,
             "scan_unbound flagged")
    check_eq(recs[1]["items"],
             [item("R", "A", grid=[1, 2], base=17)],
             "scan_unbound items exact")
    check_eq(recs[1]["tail_len"], 2 + len(repo),
             "scan_unbound covers whole rest")


def test_parse_after_bundled_run():
    base = bytes.fromhex("0020") + bytes(8)

    def kinds(rest):
        return [r["kind"] for r in pu_msg(base + rest)]

    recs = pu_msg(base + bdel(0x80005554)
                  + b"\x55\x05"
                  + UO_WIRE.to_bytes(4, "little")
                  + (0).to_bytes(4, "little"))
    check_eq([r["kind"] for r in recs],
             ["player_update", "bundled_delete",
              "unparsed_tail"], "update after delete run")
    check_eq(recs[2], tail_rec(
        0x55, b"\x55\x05" + UO_WIRE.to_bytes(4, "little")
        + (0).to_bytes(4, "little")),
        "update after delete tail exact")
    check_eq(kinds(bdel(0x80005554) + b"\x49"
                   + PU_WIRE.to_bytes(4, "little")
                   + b"\x00\x00"),
             ["player_update", "bundled_delete",
              "unparsed_tail"], "player after delete run")
    # Residual order: repository record lists before
    # the bundled_delete it rode behind.
    check_eq(kinds(bdel(0x80005554) + add(b"R", 1, 2, 9001)),
             ["player_update", "repository_items",
              "bundled_delete"],
             "repository after delete run (residual order)")
    check_eq(kinds(bdel(0x80005554) + badd(5, 0x80007C2C)),
             ["player_update", "bundled_delete",
              "bundled_add"], "add after delete run")
    check_eq(kinds(badd(5, 0x80007C2C) + bdel(0x80005554)),
             ["player_update", "bundled_add"],
             "add first, trailing delete unwalked")
    check_eq(kinds(badd(5, 0x80007C2C)),
             ["player_update", "bundled_add"], "add only")
    recs = pu_msg(base + bdel(0x80005554) + b"\x44\x05\x01")
    check_eq(recs[2], tail_rec(0x44, b"\x44\x05\x01",
                               truncated_delete_head=True),
             "truncated delete suppresses add, marker exact")


def test_parse_standalone_delete_walk():
    uo_raw = (b"\x55\x05" + UO_WIRE.to_bytes(4, "little")
              + (0).to_bytes(4, "little"))
    check_eq(parse_object_update(
        msg(bdel(0x80005554, 9) + uo_raw)),
        [tail_rec(0x44, bdel(0x80005554, 9), subtype=9,
                  object_id=21844, wire_oid=0x80005554),
         uo_rec(0)],
        "subtype 9 bounded skip, walk continues")
    raw = bdel(0x80005554, 7) + uo_raw
    check_eq(parse_object_update(msg(raw)),
             [tail_rec(0x44, raw)],
             "unknown subtype tails whole")
    check_eq(parse_object_update(msg(b"\x44\x05\x01")),
             [tail_rec(0x44, b"\x44\x05\x01")],
             "truncated standalone head tails")
    check_eq(parse_object_update(
        msg(bdel(0x80005554) + bdel(0x80005555) + uo_raw)),
        [DEL, dict(DEL, object_id=21845,
                   wire_oid=0x80005555), uo_rec(0)],
        "delete run then update exact")
    check_eq(parse_object_update(
        msg(bdel(0x80005554) + b"\x44\x05\x01")),
        [DEL, tail_rec(0x44, b"\x44\x05\x01",
                       truncated_delete_head=True)],
        "truncated head after standalone delete")


POS = struct.pack("<HH", 5000, 3700) + b"\x01\x02\x03" \
    + struct.pack("<f", 1.0)


def test_update_object_position_group():
    check_eq(uo(0x07, POS),
             [uo_rec(0x07, POS, position=(50.0, 37.0),
                     position_opaque_hex="010203")],
             "legal position exact")
    for scale in (0.051, 19.9):
        grp = (struct.pack("<HH", 5000, 3700)
               + b"\x00\x00\x00" + struct.pack("<f", scale))
        check_eq(uo(0x07, grp)[0]["position"], (50.0, 37.0),
                 "scale %s legal" % scale)
    # Residual: f32 0.05 is 0.0500000007, passes >0.05.
    grp = (struct.pack("<HH", 5000, 3700) + b"\x00\x00\x00"
           + struct.pack("<f", 0.05))
    check_eq(uo(0x07, grp)[0]["position"], (50.0, 37.0),
             "scale 0.05 f32 passes (residual)")
    for scale in (20.0, math.inf, -1.0, 0.0, math.nan):
        grp = (struct.pack("<HH", 5000, 3700)
               + b"\x00\x00\x00" + struct.pack("<f", scale))
        check_eq(uo(0x07, grp),
                 [uo_rec(0x07, grp,
                         position_opaque_hex="000000",
                         position_group_invalid=True)],
                 "scale %s invalid exact" % scale)
    check_eq(uo(0x03, POS),
             [uo_rec(0x03), tail_rec(POS[0], POS)],
             "partial position mask tails group")
    check_eq(uo(0x07, POS[:8]),
             [uo_rec(0x07), tail_rec(POS[0], POS[:8])],
             "truncated position group tails")


def test_update_object_target_ff_groups():
    flag0 = (0).to_bytes(4, "little") + b"\x09"
    check_eq(uo(0x07, POS + flag0),
             [uo_rec(0x07, POS + flag0, position=(50.0, 37.0),
                     position_opaque_hex="010203")],
             "target flag 0 exact, target None")
    nonzero = ((1).to_bytes(4, "little") + b"\x09"
               + struct.pack("<HH", 6000, 4100))
    check_eq(uo(0x07, POS + nonzero),
             [uo_rec(0x07, POS + nonzero,
                     position=(50.0, 37.0),
                     target=(60.0, 41.0),
                     position_opaque_hex="010203")],
             "target nonzero exact")
    trunc = (1).to_bytes(4, "little") + b"\x09\x01\x02"
    check_eq(uo(0x07, POS + trunc),
             [uo_rec(0x07, POS, position=(50.0, 37.0),
                     position_opaque_hex="010203"),
              tail_rec(trunc[0], trunc)],
             "target truncated tails")
    ff = b"\xff\xff\x01\x00\x00\x01"
    check_eq(uo(0x47, POS + ff),
             [uo_rec(0x47, POS + ff, position=(50.0, 37.0),
                     position_opaque_hex="010203",
                     ff_group_hex=ff.hex())],
             "ff group legal exact")
    ff2 = b"\xff\xff\x02\x00\x00\x01"
    check_eq(uo(0x47, POS + ff + ff2),
             [uo_rec(0x47, POS + ff, position=(50.0, 37.0),
                     position_opaque_hex="010203",
                     ff_group_hex=ff.hex()),
              tail_rec(0xFF, ff2)],
             "repeat ff refused, tails")
    check_eq(uo(0x07, POS + ff),
             [uo_rec(0x07, POS, position=(50.0, 37.0),
                     position_opaque_hex="010203"),
              tail_rec(0xFF, ff)],
             "ff without mask 0x40 not consumed")
    bad_ff = b"\xff\xff\x09\x09\x09\x09"
    check_eq(uo(0x40, bad_ff),
             [uo_rec(0x40), tail_rec(0xFF, bad_ff)],
             "ff without pinned tail not consumed")
    for mask in (0x08, 0x88, 0x47 | 0x80):
        payload = POS + ff if mask & 0x40 else b"\x01\x02\x03"
        recs = uo(mask, payload)
        check_eq(recs[0]["unknown_mask_bits"], mask & ~0x47,
                 "unknown bits %s flagged" % hex(mask))
        check_eq(recs[0]["ff_group_hex"], None,
                 "unknown bits %s ff not consumed"
                 % hex(mask))
        check_eq(recs[-1]["kind"], "unparsed_tail",
                 "unknown bits %s remainder tails"
                 % hex(mask))


def test_update_object_action_group():
    def action(awire, tail=b"\x00\x00\x01"):
        return (bytes([0xD7]) + awire.to_bytes(4, "little")
                + b"\xff\xff\xff" + bytes([0x1A]) + tail)

    grp = action(0x80007C2C)
    check_eq(uo(0x42, grp),
             [uo_rec(0x42, grp, action_target_id=31788,
                     action_target_wire_oid=0x80007C2C,
                     action_group_hex=grp.hex())],
             "action group legal exact")
    for awire in (0x80000000, 0xFF000000, 0x00007C2C):
        grp = action(awire)
        check_eq(uo(0x42, grp),
                 [uo_rec(0x42), tail_rec(0xD7, grp)],
                 "action wire %s refused" % hex(awire))
    # Residual: 0xFFFFFFFF is not in the exclusion list.
    grp = action(0xFFFFFFFF)
    check_eq(uo(0x42, grp)[0]["action_target_id"],
             0x7FFFFFFF, "action wire ffffffff decodes")
    grp = action(0x80007C2C, tail=b"\x00\x00\x02")
    check_eq(uo(0x42, grp),
             [uo_rec(0x42), tail_rec(0xD7, grp)],
             "action bad tail refused")
    raw = (b"\x55\x05" + UO_WIRE.to_bytes(4, "little")
           + (0x42).to_bytes(4, "little")
           + action(0x80007C2C) + bdel(0x80005554))
    recs = parse_object_update(msg(raw))
    check_eq([r["kind"] for r in recs],
             ["update_object", "bundled_delete"],
             "delete after action group walks")


def test_tail_strings_exact():
    raw = b"\x99SomeItemName\x00"
    check_eq(parse_object_update(msg(raw)),
             [tail_rec(0x99, raw, strings=[
                 {"offset": 1, "text": "SomeItemName",
                  "heuristic": True}])],
             "tail string offset/text exact")
    raw = b"\x99FirstName\x00\x01SecondName\x00"
    check_eq(parse_object_update(msg(raw))[0]["strings"],
             [{"offset": 1, "text": "FirstName",
               "heuristic": True},
              {"offset": 12, "text": "SecondName",
               "heuristic": True}],
             "multiple tail strings exact")
    check_eq(parse_object_update(msg(b"\x99Abc\x00")),
             [tail_rec(0x99, b"\x99Abc\x00")],
             "sub-4-char run not a string")
    check_eq(parse_object_update(msg(b"\x99")),
             [tail_rec(0x99, b"\x99")], "single byte tail")


def test_self_check():
    with open(os.path.abspath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    before = CHECKS[0]
    try:
        check(False, "negative control")
        raised = False
    except AssertionError:
        raised = True
    check(raised, "check() can fail")
    check_eq(CHECKS[0], before + 2,
             "negative control counted")


TESTS = [
    test_repository_exact_records,
    test_repository_slot_mask_matrix,
    test_repository_grid_oid_boundaries,
    test_repository_duplicate_conflict_exact,
    test_repository_truncation_matrix,
    test_repository_name_mining,
    test_repository_nonbytes_matrix,
    test_playerupdate_mask_and_remainder,
    test_playerupdate_groups_exact,
    test_playerupdate_0100_items,
    test_playerupdate_nonbytes_matrix,
    test_bundled_add_legal_exact,
    test_bundled_add_refusals,
    test_bundled_add_name_record,
    test_bundled_delete_exact,
    test_bundled_delete_truncation_and_refusals,
    test_bundled_nonbytes_matrix,
    test_parse_framing_exact,
    test_parse_area_pair_matrix,
    test_parse_identity_refusals_exact,
    test_parse_playerupdate_exact_and_confinement,
    test_parse_after_bundled_run,
    test_parse_standalone_delete_walk,
    test_update_object_position_group,
    test_update_object_target_ff_groups,
    test_update_object_action_group,
    test_tail_strings_exact,
    test_self_check,
]

if __name__ == "__main__":
    if len(TESTS) != EXPECTED_TESTS:
        print("FAIL test count %d != %d"
              % (len(TESTS), EXPECTED_TESTS))
        sys.exit(1)
    failed = 0
    for fn in TESTS:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, repr(e))
    print("%d/%d passed, %d checks"
          % (len(TESTS) - failed, len(TESTS), CHECKS[0]))
    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        print("FAIL check count %d != %d"
              % (CHECKS[0], EXPECTED_CHECKS))
        sys.exit(1)
    sys.exit(1 if failed else 0)
