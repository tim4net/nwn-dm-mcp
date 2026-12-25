#!/usr/bin/env python3
"""Regression tests for #376 (rig/bic_spells.py +
rig/lane2d_batched_check.py), audit-hardened (#640): spell
census levels 0..9 with absent-vs-empty, type/duplicate/
missing-Spell refusals, frame magic per frame, leftover/
anomaly/mismatch-gated verdict, schema-validated inputs.

Every verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O
(the old file had 22 bare asserts, a needle check that was
itself a bare assert, and a runner with no count pin that
could pass 0/0). An AST self-check pins zero bare asserts, a
negative control proves check() can fail, and the final line
pins the exact check and test counts, identical plain and -O.

Exact pins: full 0..9 census line lists (single and multi
class), exact refusal strings per branch (list-typed vs
missing Spell distinct; duplicate KnownList0/Spell/Ready/
Class/ClassList each named), one real-BIC positive parse leg
(fixtures/bic/rgxwiz1.bic through the real GFF parser), one
golden frame byte vector (fixed hex, not helper-generated),
exact split_frames (frames, leftover, problems) tuples for
first/second bad magic, empty, short header, bad checksum,
total-0, truncated, consume-rest both bases and the exact-
length boundary, exact walk_declared tuples (multi-message
success, trailing partial, length boundary/overrun, major
0/65, minor 255), analyze legs split by single cause (junk
leftover only, tuple-only only, excluded only, duplicate
only, wrong payload hex, wrong fid, extra record) with exact
(lines, clean, worst), schema matrix both directions with
exact messages and pinned load_inputs success values, and
CLI surfaces both directions (bic success/bad/argv, lane
clean/not-clean/argv) with exact rc and stdout/stderr.

Residuals pinned as-is, not endorsed: a duplicated batched
buffer also trips the fid-reorder problem, so duplicate-only
is two problems, not one; split_frames still returns the
frame alongside a checksum/total problem (the problem, not
removal, gates the verdict).

Run: python3 tests/test_bic_spells_lane2d_376.py
"""
import ast
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHECKS = [0]
EXPECTED_CHECKS = 93
EXPECTED_TESTS = 18


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError("%s: got %r want %r" % (label, got, want))


def load(name):
    path = os.path.join(ROOT, "rig", name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


bic = load("bic_spells")
lane = load("lane2d_batched_check")

FT_LIST, FT_DWORD, FT_BYTE, FT_WORD = 15, 4, 0, 2


def raises_eq(fn, want, label):
    try:
        fn()
    except ValueError as e:
        check_eq(str(e), want, label)
        return
    raise AssertionError("%s: expected ValueError %r" % (label, want))


class FakeGFF:
    """structs: {sidx: [(label, ftype, value_or_list_of_sidx)]}"""

    def __init__(self, structs):
        self.labels, self.fields, self._map = [], [], {}
        for sidx, fields in structs.items():
            idxs = []
            for label, ftype, val in fields:
                if label not in self.labels:
                    self.labels.append(label)
                idxs.append(len(self.fields))
                self.fields.append((ftype, self.labels.index(label), val))
            self._map[sidx] = idxs

    def struct_field_indices(self, sidx):
        return self._map[sidx]

    def list_struct_indices(self, doff):
        return list(doff)

    def scalar_value(self, ftype, doff):
        return doff


def make_gff(class_fields):
    return {0: [("HitPoints", FT_DWORD, 42),
                ("ClassList", FT_LIST, [1])],
            1: class_fields}


def base_class(extra):
    return [("Class", FT_BYTE, 10), ("ClassLevel", FT_BYTE, 17)] + extra


ABSENT_BLOCK = [
    "KnownList0 absent", "KnownList1 absent", "KnownList2 absent",
    "KnownList3 absent", "KnownList4 absent", "KnownList5 absent",
    "KnownList6 absent", "KnownList7 absent", "KnownList8 absent",
    "KnownList9 absent", "MemorizedList0 absent",
    "MemorizedList1 absent", "MemorizedList2 absent",
    "MemorizedList3 absent", "MemorizedList4 absent",
    "MemorizedList5 absent", "MemorizedList6 absent",
    "MemorizedList7 absent", "MemorizedList8 absent",
    "MemorizedList9 absent",
]


def test_level9_and_absent_vs_empty_exact():
    structs = make_gff(base_class([
        ("KnownList0", FT_LIST, []),
        ("MemorizedList9", FT_LIST, [2])]))
    structs[2] = [("Spell", FT_WORD, 123), ("Ready", FT_BYTE, 1)]
    check_eq(bic.census_lines(FakeGFF(structs)), [
        "HitPoints = 42",
        "Class entry 0: Class=10 ClassLevel=17",
        "KnownList0 count=0 []",
        "KnownList1 absent", "KnownList2 absent", "KnownList3 absent",
        "KnownList4 absent", "KnownList5 absent", "KnownList6 absent",
        "KnownList7 absent", "KnownList8 absent", "KnownList9 absent",
        "MemorizedList0 absent", "MemorizedList1 absent",
        "MemorizedList2 absent", "MemorizedList3 absent",
        "MemorizedList4 absent", "MemorizedList5 absent",
        "MemorizedList6 absent", "MemorizedList7 absent",
        "MemorizedList8 absent",
        "MemorizedList9 count=1 [{'Spell': 123, 'Ready': 1, "
        "'MetaMagic': 'absent'}]",
    ], "full census exact")


def test_multi_class_census_exact():
    structs = {0: [("HitPoints", FT_DWORD, 42),
                   ("ClassList", FT_LIST, [1, 2])],
               1: base_class([]),
               2: [("Class", FT_BYTE, 3), ("ClassLevel", FT_BYTE, 5)]}
    check_eq(bic.census_lines(FakeGFF(structs)),
             ["HitPoints = 42",
              "Class entry 0: Class=10 ClassLevel=17"] + ABSENT_BLOCK
             + ["Class entry 1: Class=3 ClassLevel=5"] + ABSENT_BLOCK,
             "multi-class census exact")


def test_census_refusals_exact():
    raises_eq(
        lambda: bic.census_lines(FakeGFF(
            {0: [("HitPoints", FT_DWORD, 1),
                 ("ClassList", FT_DWORD, 7)]})),
        "root field 'ClassList' has type 4, not List (15); refusing "
        "to read a scalar as a list offset", "scalar ClassList")
    raises_eq(
        lambda: bic.census_lines(FakeGFF(
            {0: [("HitPoints", FT_DWORD, 42),
                 ("ClassList", FT_LIST, [])]})),
        "ClassList is empty; a census of no classes is not a "
        "complete census, refusing", "empty ClassList")
    raises_eq(
        lambda: bic.census_lines(FakeGFF(
            {0: [("HitPoints", FT_DWORD, 42)]})),
        "root missing required field 'ClassList'", "missing ClassList")
    raises_eq(
        lambda: bic.census_lines(FakeGFF(
            make_gff([("ClassLevel", FT_BYTE, 17)]))),
        "class entry 0 missing required field 'Class'", "missing Class")
    raises_eq(
        lambda: bic.census_lines(FakeGFF(
            make_gff([("Class", FT_BYTE, 10)]))),
        "class entry 0 missing required field 'ClassLevel'",
        "missing ClassLevel")
    raises_eq(
        lambda: bic.census_lines(FakeGFF(make_gff(
            [("Class", 8, 10), ("ClassLevel", FT_BYTE, 17)]))),
        "class entry 0 field 'Class' has type FLOAT (8), expected "
        "BYTE/WORD/SHORT/DWORD/INT; refusing to census it as a "
        "Class value", "FLOAT Class")
    raises_eq(
        lambda: bic.census_lines(FakeGFF(make_gff(
            [("Class", FT_BYTE, 10), ("ClassLevel", FT_LIST, [1])]))),
        "class entry 0 field 'ClassLevel' has type ? (15), expected "
        "BYTE/WORD/SHORT/INT; refusing to census it as a "
        "ClassLevel value", "list ClassLevel")


def test_list_typed_vs_missing_spell_distinct():
    structs = make_gff(base_class([("KnownList0", FT_LIST, [2])]))
    structs[2] = [("Spell", FT_LIST, [3])]
    raises_eq(lambda: bic.census_lines(FakeGFF(structs)),
              "class entry 0 KnownList0 entry 0 field 'Spell' has "
              "type ? (15), expected WORD/DWORD; refusing to census "
              "it as a Spell value", "list-typed Spell")
    structs[2] = [("Ready", FT_BYTE, 1)]
    raises_eq(lambda: bic.census_lines(FakeGFF(structs)),
              "class entry 0 KnownList0 entry 0 missing required "
              "field 'Spell'", "missing Spell")


def test_duplicate_labels_each_named():
    cases = []
    cases.append((make_gff(base_class(
        [("KnownList0", FT_LIST, []), ("KnownList0", FT_LIST, [])])),
        "duplicate label 'KnownList0' in struct 1; refusing "
        "last-wins census"))
    for dup, ftype in (("Spell", FT_WORD), ("Ready", FT_BYTE)):
        s = make_gff(base_class([("MemorizedList0", FT_LIST, [2])]))
        s[2] = [("Spell", FT_WORD, 1), ("Ready", FT_BYTE, 1),
                (dup, ftype, 1)]
        cases.append((s, "duplicate label '%s' in struct 2; refusing "
                         "last-wins census" % dup))
    cases.append((make_gff([("Class", FT_BYTE, 10),
                            ("Class", FT_BYTE, 11),
                            ("ClassLevel", FT_BYTE, 17)]),
                  "duplicate label 'Class' in struct 1; refusing "
                  "last-wins census"))
    cases.append(({0: [("HitPoints", FT_DWORD, 42),
                       ("ClassList", FT_LIST, [1]),
                       ("ClassList", FT_LIST, [1])],
                   1: base_class([])},
                  "duplicate label 'ClassList' in struct 0; refusing "
                  "last-wins census"))
    for structs, want in cases:
        raises_eq(lambda s=structs: bic.census_lines(FakeGFF(s)),
                  want, want)


def test_real_bic_positive_parse():
    path = os.path.join(ROOT, "fixtures", "bic", "rgxwiz1.bic")
    with open(path, "rb") as fh:
        data = fh.read()
    check_eq(len(data), 49804, "fixture size")
    check_eq(bic.census_lines(bic.GFF(data)), [
        "HitPoints = 5",
        "Class entry 0: Class=10 ClassLevel=1",
        "KnownList0 count=7 [{'Spell': 424}, {'Spell': 37}, "
        "{'Spell': 439}, {'Spell': 416}, {'Spell': 100}, "
        "{'Spell': 144}, {'Spell': 151}]",
        "KnownList1 count=6 [{'Spell': 102}, {'Spell': 24}, "
        "{'Spell': 107}, {'Spell': 86}, {'Spell': 165}, "
        "{'Spell': 16}]",
        "KnownList2 absent", "KnownList3 absent", "KnownList4 absent",
        "KnownList5 absent", "KnownList6 absent", "KnownList7 absent",
        "KnownList8 absent", "KnownList9 absent",
        "MemorizedList0 count=0 []", "MemorizedList1 count=0 []",
        "MemorizedList2 absent", "MemorizedList3 absent",
        "MemorizedList4 absent", "MemorizedList5 absent",
        "MemorizedList6 absent", "MemorizedList7 absent",
        "MemorizedList8 absent", "MemorizedList9 absent",
    ], "real BIC census exact")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = bic.main([path])
    lines = out.getvalue().splitlines()
    check_eq(rc, 0, "bic main success rc")
    check_eq(err.getvalue(), "", "bic main success stderr")
    check_eq(len(lines), 23, "bic main success line count")
    check(lines[0].startswith(
        "bic: %r (49804 bytes) parser: " % path)
        and " sha256:" in lines[0], "bic main header shape")
    check_eq(lines[1], "HitPoints = 5", "bic main first census line")
    check_eq(lines[22], "MemorizedList9 absent", "bic main last line")


def test_bic_cli_bad_and_argv_exact():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "x.bic")
        with open(p, "wb") as f:
            f.write(b"not a gff")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = bic.main([p])
        check_eq(rc, 1, "bic bad rc")
        check_eq(out.getvalue(), "", "bic bad stdout empty")
        check_eq(err.getvalue(),
                 "bic_spells: truncated GFF header: 9 bytes, "
                 "need 56\n", "bic bad stderr exact")
    for argv in ([], ["a", "b"]):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = bic.main(argv)
        check_eq(rc, 2, "bic argv rc %r" % argv)
        check_eq(out.getvalue(), "", "bic argv stdout")
        check_eq(err.getvalue(), "usage: bic_spells.py <file.bic>\n",
                 "bic argv usage exact")


_CRC_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC_TABLE.append(_c)


def stamp(frame_bytes):
    crc = 0
    for b in frame_bytes[3:]:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    out = bytearray(frame_bytes)
    out[1] = (crc >> 8) & 0xFF
    out[2] = crc & 0xFF
    return bytes(out)


def frame(fid, ftype, payload, lenfield=None, ack=0, total=1):
    lf = len(payload) if lenfield is None else lenfield
    hdr = bytearray(12)
    hdr[0] = 0x4D
    hdr[3:5] = fid.to_bytes(2, "big")
    hdr[5:7] = ack.to_bytes(2, "big")
    hdr[7] = ftype
    hdr[8:10] = total.to_bytes(2, "big")
    hdr[10:12] = lf.to_bytes(2, "big")
    return stamp(bytes(hdr) + payload)


def msg(major, minor, body=b""):
    return (bytes([0x50, major, minor])
            + (6 + len(body)).to_bytes(4, "little") + body)


GOLDEN_FRAME = bytes.fromhex("4d8c63000100000a0001000750040106000000")
GOLDEN_MSG = bytes.fromhex("50040106000000")


def frame_dict(fid, ack, ftype, total, lenfield, payload,
               consume_rest=False):
    return {"fid": fid, "ack": ack, "ftype": ftype, "total": total,
            "lenfield": lenfield, "payload": payload,
            "consume_rest": consume_rest, "zeroed_header": False}


def test_golden_frame_vector():
    check_eq(msg(4, 1), GOLDEN_MSG, "msg helper vs golden")
    check_eq(frame(1, 10, GOLDEN_MSG), GOLDEN_FRAME,
             "frame helper vs golden")
    check_eq(lane.split_frames(GOLDEN_FRAME),
             ([frame_dict(1, 0, 10, 1, 7, GOLDEN_MSG)], 0, []),
             "golden frame split exact")


def test_split_frames_magic_and_truncation_exact():
    bad = bytearray(frame(2, 10, msg(4, 1)))
    bad[0] = 0x00
    check_eq(lane.split_frames(GOLDEN_FRAME + bytes(bad)),
             ([frame_dict(1, 0, 10, 1, 7, GOLDEN_MSG)], 19,
              ["bad frame magic 0x00 at 19 (frame 1); refusing to "
               "mint frames on length fit alone"]),
             "second frame bad magic")
    check_eq(lane.split_frames(bytes(bad)),
             ([], 19,
              ["bad frame magic 0x00 at 0 (frame 0); refusing to "
               "mint frames on length fit alone"]),
             "first frame bad magic")
    check_eq(lane.split_frames(b""), ([], 0, []), "empty buffer")
    check_eq(lane.split_frames(b"\x4d\x00\x00"),
             ([], 3, ["truncated frame header at 0: 3 bytes left"]),
             "short header")
    check_eq(lane.split_frames(
        GOLDEN_FRAME + frame(2, 10, b"ab", lenfield=99)),
        ([frame_dict(1, 0, 10, 1, 7, GOLDEN_MSG)], 14,
         ["truncated frame at 19: declared payload 99 overruns "
          "buffer (2 bytes left)"]), "truncated second frame")
    check_eq(lane.split_frames(frame(1, 10, b"ab", lenfield=2)),
             ([frame_dict(1, 0, 10, 1, 2, b"ab")], 0, []),
             "exact length boundary")


def test_split_frames_checksum_total_consume_exact():
    corrupt = bytearray(GOLDEN_FRAME)
    corrupt[-1] ^= 1
    check_eq(lane.split_frames(bytes(corrupt)),
             ([frame_dict(1, 0, 10, 1, 7,
                          bytes.fromhex("50040106000001"))], 0,
              ["frame at 0 header checksum 0x8c63 does not match "
               "computed 0xbcf5 over header+payload; foreign or "
               "corrupted frame"]), "bad checksum")
    check_eq(lane.split_frames(frame(1, 10, msg(4, 1), ack=7, total=0)),
             ([frame_dict(1, 7, 10, 0, 7, GOLDEN_MSG)], 0,
              ["frame at 0 (ftype 0x0a) carries total-frames 0; a "
               "data/compressed frame belongs to a message of at "
               "least 1 frame"]), "total zero, ack pinned")
    check_eq(lane.split_frames(frame(1, 0x0F, b"payload-bytes",
                                     lenfield=0)),
             ([frame_dict(1, 0, 15, 1, 0, b"payload-bytes", True)], 0,
              ["consume-rest frame at 0 (ftype 0x0f, lenfield 0) "
               "swallows 13 bytes; any frame batched after it is "
               "invisible by construction"]), "consume-rest 0x0f")
    check_eq(lane.split_frames(frame(1, 0x08, b"xyz", lenfield=0)),
             ([frame_dict(1, 0, 8, 1, 0, b"xyz", True)], 0,
              ["consume-rest frame at 0 (ftype 0x08, lenfield 0) "
               "swallows 3 bytes; any frame batched after it is "
               "invisible by construction"]), "consume-rest 0x08")


def test_walk_declared_exact():
    check_eq(lane.walk_declared(msg(4, 1) + msg(5, 2, b"xy")),
             ([(80, 4, 1), (80, 5, 2)], 16, None), "multi-message")
    check_eq(lane.walk_declared(GOLDEN_MSG),
             ([(80, 4, 1)], 7, None), "exact boundary")
    check_eq(lane.walk_declared(msg(4, 255)),
             ([(80, 4, 255)], 7, None), "minor unpinned")
    check_eq(lane.walk_declared(
        msg(4, 1) + bytes([0x50, 4, 1]) + (2).to_bytes(4, "little")),
        ([(80, 4, 1)], 7, "declared message length 2 < 6 at 7"),
        "corrupt length")
    check_eq(lane.walk_declared(msg(0, 1)),
             ([], 0, "implausible message major 0 at 0; walk "
                     "desynced"), "major 0")
    check_eq(lane.walk_declared(msg(65, 1)),
             ([], 0, "implausible message major 65 at 0; walk "
                     "desynced"), "major 65")
    check_eq(lane.walk_declared(msg(4, 1) + b"\x50\x04"),
             ([(80, 4, 1)], 7,
              "trailing 2 bytes too short for a message header at 7"),
             "trailing partial")
    check_eq(lane.walk_declared(
        bytes([0x50, 4, 1]) + (99).to_bytes(4, "little")),
        ([], 0, "declared message length 99 at 0 overruns payload "
                "(6 bytes left)"), "length overrun")


def clean_pair():
    bufs = [frame(1, 10, msg(4, 1)) + frame(2, 10, msg(5, 1))]
    records = [[1, 10, 7, msg(4, 1).hex()],
               [2, 10, 7, msg(5, 1).hex()]]
    return bufs, records


CLEAN_LINES = [
    "buffers: 1 framed: 1 excluded non-framed: 0 frames total: 2 "
    "data frames (masked 0x0A): 2 leftover bytes total: 0",
    "multi-frame datagrams: 1",
    "  buffer 0 [(1, 10, 7, 7), (2, 10, 7, 7)]",
    "  batched data buffer 0 fid 1 msgs: [(80, 4, 1)] end 7 len 7",
    "  batched data buffer 0 fid 2 msgs: [(80, 5, 1)] end 7 len 7",
    "single-frame data payloads max messages: 0",
    "lane2d_frames entries: 2 data entries: 2",
    "VERDICT batched data payloads max messages: 1",
]


def test_analyze_clean_exact():
    bufs, records = clean_pair()
    check_eq(lane.analyze(bufs, records), (CLEAN_LINES, True, 1),
             "clean analyze exact")


def test_analyze_single_cause_gates_exact():
    bufs, records = clean_pair()
    # Junk leftover only (payload-bound record, so tuple-only
    # cannot be carrying the verdict).
    junk = [frame(1, 10, msg(4, 1)) + b"junkjunkjunk"]
    check_eq(lane.analyze(junk, [[1, 10, 7, msg(4, 1).hex()]]), ([
        "buffers: 1 framed: 1 excluded non-framed: 0 frames total: 1 "
        "data frames (masked 0x0A): 1 leftover bytes total: 12",
        "multi-frame datagrams: 0",
        "single-frame data payloads max messages: 1",
        "lane2d_frames entries: 1 data entries: 1",
        "PROBLEMS (2):",
        "  buffer 0: bad frame magic 0x6a at 19 (frame 1); refusing "
        "to mint frames on length fit alone",
        "  no batched data frames in capture; a batched maximum "
        "over nothing batched is vacuous, verdict INCOMPLETE for "
        "the batched question",
        "VERDICT NOT-CLEAN batched data payloads max messages "
        "(lower bound only): 0",
    ], False, 0), "junk leftover only")
    # Tuple-only only (clean buffers).
    lines, clean, worst = lane.analyze(bufs, [[1, 10, 7], [2, 10, 7]])
    check_eq((clean, worst), (False, 1), "tuple-only verdict/worst")
    check_eq(lines[-3:], [
        "PROBLEMS (1):",
        "  lane2d_frames.json has 2 tuple-only entries (first at "
        "entry 0); [fid, ftype, lenfield] binds no payload or "
        "session, so agreement cannot mint CLEAN",
        "VERDICT NOT-CLEAN batched data payloads max messages "
        "(lower bound only): 1",
    ], "tuple-only problem exact")
    check_eq(lines[:7], CLEAN_LINES[:7], "tuple-only head lines")
    # Excluded only.
    lines, clean, worst = lane.analyze([b"\x01\x02"] + bufs, records)
    check_eq((clean, worst), (False, 1), "excluded-only verdict/worst")
    check_eq(lines[-3:], [
        "PROBLEMS (1):",
        "  buffer 0 excluded as non-framed (first byte 0x01); "
        "batched frames inside an excluded buffer would be "
        "invisible to the verdict",
        "VERDICT NOT-CLEAN batched data payloads max messages "
        "(lower bound only): 1",
    ], "excluded-only problem exact")
    # Duplicate only (residual: also trips fid reorder).
    lines, clean, worst = lane.analyze(
        bufs + bufs, records + records)
    check_eq((clean, worst), (False, 1), "duplicate-only verdict/worst")
    check_eq(lines[-4:], [
        "PROBLEMS (2):",
        "  duplicate buffer 1 identical to buffer 0; a duplicated "
        "capture segment double-counts frames (a genuine "
        "retransmit is indistinguishable from a duplicated "
        "segment here)",
        "  buffer 1 fid 1 follows fid 2; frame ids reordered or "
        "capture spliced (wrap-aware)",
        "VERDICT NOT-CLEAN batched data payloads max messages "
        "(lower bound only): 1",
    ], "duplicate-only problems exact")


def test_analyze_crosscheck_mismatches_exact():
    bufs, records = clean_pair()
    cases = [
        ([[1, 10, 7, msg(9, 1).hex()], records[1]],
         "  lane2d_frames.json entry 0 payload differs from walked "
         "frame 0 payload; files disagree"),
        ([[9, 10, 7, msg(4, 1).hex()], records[1]],
         "  lane2d_frames.json sequence (2 entries) does not match "
         "the walked frame sequence (2 frames); first divergence "
         "at entry 0: recorded (9, 10, 7) vs walked (1, 10, 7); "
         "files disagree (stale, permuted, or mismatched capture)"),
    ]
    for recs, problem in cases:
        lines, clean, worst = lane.analyze(bufs, recs)
        check_eq((clean, worst), (False, 1), "mismatch verdict/worst")
        check_eq(lines[-3:],
                 ["PROBLEMS (1):", problem,
                  "VERDICT NOT-CLEAN batched data payloads max "
                  "messages (lower bound only): 1"],
                 "mismatch problem exact")
    lines, clean, worst = lane.analyze(
        bufs, records + [[3, 10, 7, msg(5, 1).hex()]])
    check_eq((clean, worst), (False, 1), "extra record verdict/worst")
    check_eq(lines[-4:], [
        "PROBLEMS (2):",
        "  lane2d_frames.json entry 2 payload has no walked frame "
        "to bind to; files disagree",
        "  lane2d_frames.json sequence (3 entries) does not match "
        "the walked frame sequence (2 frames); files disagree "
        "(stale, permuted, or mismatched capture)",
        "VERDICT NOT-CLEAN batched data payloads max messages "
        "(lower bound only): 1",
    ], "extra record problems exact")


def write_inputs(td, examine, frames):
    if examine is not None:
        with open(os.path.join(td, "examine_lane2d.json"), "w") as f:
            f.write(examine if isinstance(examine, str)
                    else json.dumps(examine))
    if frames is not None:
        with open(os.path.join(td, "lane2d_frames.json"), "w") as f:
            f.write(frames if isinstance(frames, str)
                    else json.dumps(frames))


def test_schema_matrix_exact():
    hex_err = ("examine_lane2d.json buffer 0: hex must be an "
               "even-length hex string with no whitespace")
    cases = [
        ({"buffers": [{"hex": "4d 00"}]}, [], hex_err),
        ({"buffers": [{"nope": 1}]}, [], hex_err),
        ({"buffers": [{"hex": 123}]}, [], hex_err),
        ({"buffers": {}}, [],
         "examine_lane2d.json: expected object with a buffers list"),
        ({"buffers": [], "zzz": 1}, [],
         "examine_lane2d.json: unknown key(s) zzz; refusing input "
         "the walk would ignore"),
        ({"buffers": []}, [[1, 10]],
         "lane2d_frames.json entry 0: expected [fid, ftype, "
         "lenfield] or [fid, ftype, lenfield, payload_hex]"),
        ({"buffers": []}, 123, "lane2d_frames.json: expected a list"),
    ]
    for examine, frames, want in cases:
        with tempfile.TemporaryDirectory() as td:
            write_inputs(td, examine, frames)
            raises_eq(lambda td=td: lane.load_inputs(td), want, want)
    with tempfile.TemporaryDirectory() as td:
        write_inputs(td, "{not json", [])
        raises_eq(lambda: lane.load_inputs(td),
                  "cannot load lane2d inputs from %r: Expecting "
                  "property name enclosed in double quotes: line 1 "
                  "column 2 (char 1)" % td, "malformed JSON")
        missing = os.path.join(td, "missing")
        raises_eq(lambda: lane.load_inputs(missing),
                  "TAPWORK %r is not a directory" % missing,
                  "missing directory")


def test_schema_success_values_pinned():
    with tempfile.TemporaryDirectory() as td:
        write_inputs(td, {"buffers": []}, [])
        check_eq(lane.load_inputs(td), ([], []), "empty inputs load")
        write_inputs(td, {"buffers": [{"hex": "4d00"}]}, [[1, 10, 7]])
        check_eq(lane.load_inputs(td), ([b"M\x00"], [[1, 10, 7]]),
                 "success values exact")


def test_lane_main_clean_not_clean_argv_exact():
    bufs, records = clean_pair()
    with tempfile.TemporaryDirectory() as td:
        write_inputs(td, {"buffers": [{"hex": bufs[0].hex()}]}, records)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = lane.main([], tap=td)
        check_eq(rc, 0, "lane clean rc")
        check_eq(out.getvalue(), "\n".join(CLEAN_LINES) + "\n",
                 "lane clean stdout exact")
        check_eq(err.getvalue(), "", "lane clean stderr")
        junk = frame(1, 10, msg(4, 1)) + b"junkjunkjunk"
        write_inputs(td, {"buffers": [{"hex": junk.hex()}]},
                     [[1, 10, 7]])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = lane.main([], tap=td)
        check_eq(rc, 1, "lane not-clean rc")
        check_eq(out.getvalue().splitlines()[-1],
                 "VERDICT NOT-CLEAN batched data payloads max "
                 "messages (lower bound only): 0",
                 "lane not-clean verdict line")
        check_eq(err.getvalue(), "", "lane not-clean stderr")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = lane.main(["x"])
    check_eq(rc, 2, "lane argv rc")
    check_eq(out.getvalue(), "", "lane argv stdout")
    check_eq(err.getvalue(),
             "usage: lane2d_batched_check.py (no arguments; "
             "TAPWORK selects the capture dir)\n",
             "lane argv usage exact")


def test_self_check():
    with open(os.path.abspath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree) if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError as e:
        check_eq(str(e), "negative control", "check can fail")
    else:
        raise AssertionError("check(False) did not raise")
    check_eq(CHECKS[0], before + 2, "negative control counted")


TESTS = [
    test_level9_and_absent_vs_empty_exact,
    test_multi_class_census_exact,
    test_census_refusals_exact,
    test_list_typed_vs_missing_spell_distinct,
    test_duplicate_labels_each_named,
    test_real_bic_positive_parse,
    test_bic_cli_bad_and_argv_exact,
    test_golden_frame_vector,
    test_split_frames_magic_and_truncation_exact,
    test_split_frames_checksum_total_consume_exact,
    test_walk_declared_exact,
    test_analyze_clean_exact,
    test_analyze_single_cause_gates_exact,
    test_analyze_crosscheck_mismatches_exact,
    test_schema_matrix_exact,
    test_schema_success_values_pinned,
    test_lane_main_clean_not_clean_argv_exact,
    test_self_check,
]

if __name__ == "__main__":
    if len(TESTS) != EXPECTED_TESTS:
        print("FAIL test count %d != %d" % (len(TESTS), EXPECTED_TESTS))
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
        print("FAIL check count %d != %d" % (CHECKS[0], EXPECTED_CHECKS))
        sys.exit(1)
    sys.exit(1 if failed else 0)
