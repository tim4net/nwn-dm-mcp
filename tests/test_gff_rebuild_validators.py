#!/usr/bin/env python3
"""gff_rebuild validator regressions: out-of-range spec/feat/set
values silently truncated on readback (spell 70000 -> 4464, exit
0), --set on list/string fields corrupted or silently dropped,
duplicate root labels last-win, add_feat partial add when the
level struct had no FeatList, long/NUL/non-ASCII labels
truncated or crashing at build, and traceback CLI errors.

Hardened for the #627 audit: every verdict goes through the
counted check() helper raising AssertionError explicitly, with
a negative control and a pinned discovery count, so the printed
count is identical plain and -O. Refusal legs pin the message
reason and deep unchanged builder state (labels/structs/fields/
lists/field-data). Positive builds read back exact stored
spec triples, feats in both lists, struct types, and list
lengths. Per-position type and exact-boundary matrices cover
spec/feat/set (every INT_RANGES type) and labels (dedup
identity included). add_feat legs cover the full missing/
duplicate/wrong-type/shared structure matrix, multi-level
untouched readback, and malformed existing spec entries.
Malformed/dangling legs use exact-boundary neighbours across
all field-data types plus header malformations. verify_output
legs induce one mismatch per compared surface with the surface
named in the message, plus garbage/truncated output. The CLI
matrix pins rc/stdout/stderr shape per leg, pre-existing output
preservation, duplicate/negative/empty ops, hardlink and
dotdot clobber aliases, all three happy-path effects, and
write failure at mkstemp/fsync/replace with temp cleanup.

Run: python3 tests/test_gff_rebuild_validators.py
     python3 -O tests/test_gff_rebuild_validators.py
"""
import contextlib
import copy
import io
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import gff_rebuild  # noqa: E402
from gff_dump import GFF, HEADER  # noqa: E402
from gff_rebuild import Rebuilder, main  # noqa: E402

FIXTURE = os.path.join(ROOT, "fixtures/bic/legalplayer1.bic")
with open(FIXTURE, "rb") as _fh:
    DATA = _fh.read()

CHECKS = [0]
EXPECTED_TESTS = 24


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


def snapshot(rb):
    return (rb.file_type, rb.file_version, list(rb.labels),
            copy.deepcopy(rb.structs),
            copy.deepcopy(rb.fields),
            copy.deepcopy(rb.lists), bytes(rb.field_data))


def expect_value_error(fn, needle, *args, rb=None):
    before = snapshot(rb) if rb is not None else None
    try:
        fn(*args)
    except ValueError as exc:
        check(needle in str(exc),
              "%s refusal %r lacks %r" % (
                  getattr(fn, "__name__", fn), str(exc), needle))
    else:
        raise AssertionError(
            "%s did not raise ValueError" % getattr(
                fn, "__name__", fn))
    if rb is not None:
        check(snapshot(rb) == before,
              "refused %s mutated builder state" % getattr(
                  fn, "__name__", fn))


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


def root_values(data, label):
    g = GFF(data)
    return [g.scalar_value(t, doo) for t, li, doo in g.fields
            if g.labels[li] == label]


def spec_readback(data):
    rb = Rebuilder(data)
    fi = rb.root_fields()["SpecAbilityList"]
    types = [rb.structs[s][0] for s in rb.lists[fi]]
    return rb._spec_triples(fi), types, len(rb.lists[fi])


def feat_readback(data):
    rb = Rebuilder(data)
    root = rb.root_fields()
    lvl = rb.lists[root["LvlStatList"]][0]
    lvl_fi = [fi for fi in rb.structs[lvl][1]
              if rb.labels[rb.fields[fi][1]] == "FeatList"][0]
    return (rb._feat_ids(root["FeatList"]),
            rb._feat_ids(lvl_fi),
            [rb.structs[s][0]
             for s in rb.lists[root["FeatList"]]])


def test_negative_control():
    try:
        check(False, "negative control")
    except AssertionError as exc:
        check(str(exc) == "negative control", repr(exc))
    else:
        raise AssertionError("check(False) did not raise")


def test_spec_ability_range_and_type():
    rb = Rebuilder(DATA)
    bad = [
        ((65536, 1, 1), "Spell 65536 out of range"),
        ((70000, 1, 1), "out of range"),
        ((-1, 1, 1), "Spell -1 out of range"),
        ((480, 256, 1), "SpellFlags 256 out of range"),
        ((480, -1, 1), "SpellFlags -1 out of range"),
        ((480, 1, 256), "SpellCasterLevel 256 out of range"),
        ((480, 1, -1), "SpellCasterLevel -1 out of range"),
    ]
    for args, needle in bad:
        expect_value_error(rb.add_spec_ability, needle, *args,
                           rb=rb)
    for pos in range(3):
        for badval in (True, 1.0, "1", None):
            args = [480, 1, 1]
            args[pos] = badval
            expect_value_error(rb.add_spec_ability, "must be an int",
                               *args, rb=rb)
    check("SpecAbilityList" not in rb.root_fields(),
          "failed spec adds created SpecAbilityList")
    rb.add_spec_ability(65535, 255, 255)
    triples, types, length = spec_readback(rb.build())
    check(triples == [(65535, 255, 255)], repr(triples))
    check(types == [4] and length == 1, repr((types, length)))
    rb2 = Rebuilder(DATA)
    rb2.add_spec_ability(0, 0, 0)
    check(spec_readback(rb2.build())[0] == [(0, 0, 0)],
          "zero spec triple readback")


def test_feat_range_type_and_duplicate():
    rb = Rebuilder(DATA)
    for bad, needle in [(65536, "Feat 65536 out of range"),
                        (70000, "out of range"),
                        (-1, "Feat -1 out of range"),
                        (True, "must be an int"),
                        (441.0, "must be an int"),
                        ("441", "must be an int"),
                        (None, "must be an int")]:
        expect_value_error(rb.add_feat, needle, bad, rb=rb)
    root_before, lvl_before, _ = feat_readback(DATA)
    rb.add_feat(441)
    root_ids, lvl_ids, types = feat_readback(rb.build())
    check(root_ids == root_before + [441], repr(root_ids))
    check(lvl_ids == lvl_before + [441], repr(lvl_ids))
    check(types[-1] == 1 and len(root_ids) == len(root_before) + 1,
          repr(types))
    expect_value_error(rb.add_feat, "already in both", 441, rb=rb)
    for edge in (0, 65535):
        rb2 = Rebuilder(DATA)
        # 0 already present in fixture root list; use fresh feat
        # only when absent, else pin the duplicate refusal.
        if edge in root_before:
            expect_value_error(rb2.add_feat, "already", edge,
                               rb=rb2)
        else:
            rb2.add_feat(edge)
            r, l, _t = feat_readback(rb2.build())
            check(r[-1] == edge and l[-1] == edge,
                  "feat edge %d readback" % edge)


def test_set_scalar_root_type_and_range():
    rb = Rebuilder(DATA)
    expect_value_error(rb.set_scalar_root, "no root field",
                       "NoSuchLabel", 1, rb=rb)
    expect_value_error(rb.set_scalar_root, "out of range 0..255",
                       "GoodEvil", 256, rb=rb)
    expect_value_error(rb.set_scalar_root, "out of range",
                       "GoodEvil", -1, rb=rb)
    for badval in (True, 85.0, "85", None):
        expect_value_error(rb.set_scalar_root, "must be an int",
                           "GoodEvil", badval, rb=rb)
    # Non-inline-integer root fields: list, locstring, string,
    # resref, float, struct -- never write into their slot.
    for label, needle in [("FeatList", "not an inline integer"),
                          ("FirstName", "not an inline integer"),
                          ("Tag", "not an inline integer"),
                          ("Conversation", "not an inline integer"),
                          ("ChallengeRating",
                           "not an inline integer"),
                          ("CombatInfo", "not an inline integer")]:
        expect_value_error(rb.set_scalar_root, needle, label, 1,
                           rb=rb)
    rb.set_scalar_root("GoodEvil", 85)
    check(root_values(rb.build(), "GoodEvil") == [85],
          "GoodEvil readback")
    rb.set_scalar_root("GoodEvil", 0)
    check(root_values(rb.build(), "GoodEvil") == [0], "BYTE lo")
    rb.set_scalar_root("GoodEvil", 255)
    check(root_values(rb.build(), "GoodEvil") == [255], "BYTE hi")


def test_set_scalar_root_signed_types():
    # Every INT_RANGES type: exact lo/hi stored, neighbours refuse.
    ranges = {0: (0, 255), 1: (-128, 127), 2: (0, 65535),
              3: (-32768, 32767), 4: (0, 4294967295),
              5: (-2147483648, 2147483647)}
    check(set(ranges) == set(gff_rebuild.INT_RANGES),
          "INT_RANGES census drift")
    for ftype, (lo, hi) in sorted(ranges.items()):
        check(gff_rebuild.INT_RANGES[ftype] == (lo, hi),
              "INT_RANGES[%d]" % ftype)
        rb = Rebuilder(DATA)
        fi = rb.root_fields()["GoodEvil"]
        rb.fields[fi][0] = ftype
        for val in (lo, hi):
            rb.set_scalar_root("GoodEvil", val)
            check(root_values(rb.build(), "GoodEvil") == [val],
                  "type %d value %d readback" % (ftype, val))
        expect_value_error(rb.set_scalar_root, "out of range",
                           "GoodEvil", lo - 1, rb=rb)
        expect_value_error(rb.set_scalar_root, "out of range",
                           "GoodEvil", hi + 1, rb=rb)
        expect_value_error(rb.set_scalar_root, "must be an int",
                           "GoodEvil", True, rb=rb)


def test_duplicate_root_label_refused():
    rb = Rebuilder(DATA)
    fi = rb.add_field(0, "GoodEvil", 7)
    rb.structs[0][1].append(fi)
    expect_value_error(rb.set_scalar_root, "fields labelled",
                       "GoodEvil", 85, rb=rb)
    expect_value_error(rb.root_fields, "duplicate fields", rb=rb)
    # Duplicate list labels refuse via add_feat / add_spec too.
    rb = Rebuilder(DATA)
    fi = rb.add_field(15, "FeatList", 0)
    rb.lists[fi] = []
    rb.structs[0][1].append(fi)
    expect_value_error(rb.add_feat, "fields labelled", 441, rb=rb)
    rb = Rebuilder(DATA)
    rb.add_spec_ability(480, 1, 1)
    fi = rb.add_field(15, "SpecAbilityList", 0)
    rb.lists[fi] = []
    rb.structs[0][1].append(fi)
    expect_value_error(rb.add_spec_ability, "fields labelled",
                       481, 1, 1, rb=rb)


def _lvl_feat_list_fi(rb):
    root = rb.root_fields()
    lvl = rb.lists[root["LvlStatList"]][0]
    return root, [fi for fi in rb.structs[lvl][1]
                  if rb.labels[rb.fields[fi][1]] == "FeatList"][0]


def test_add_feat_missing_structures_no_partial():
    # Missing level FeatList.
    rb = Rebuilder(DATA)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    lvl = rb.lists[root["LvlStatList"]][0]
    rb.structs[lvl][1] = [fi for fi in rb.structs[lvl][1]
                          if fi != lvl_fi]
    expect_value_error(rb.add_feat, "0 FeatList fields", 441,
                       rb=rb)
    # Duplicate level FeatList fields.
    rb = Rebuilder(DATA)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    lvl = rb.lists[root["LvlStatList"]][0]
    rb.structs[lvl][1].append(lvl_fi)
    expect_value_error(rb.add_feat, "2 FeatList fields", 441,
                       rb=rb)
    # Wrong-type level FeatList.
    rb = Rebuilder(DATA)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    rb.fields[lvl_fi][0] = 0
    del rb.lists[lvl_fi]
    expect_value_error(rb.add_feat, "not a List", 441, rb=rb)
    # Empty LvlStatList.
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    rb.lists[root["LvlStatList"]] = []
    expect_value_error(rb.add_feat, "LvlStatList is empty", 441,
                       rb=rb)
    # Missing / wrong-type root FeatList and LvlStatList.
    for label in ("FeatList", "LvlStatList"):
        rb = Rebuilder(DATA)
        fi = rb.root_fields()[label]
        rb.structs[0][1] = [x for x in rb.structs[0][1] if x != fi]
        expect_value_error(rb.add_feat, "no root field", 441,
                           rb=rb)
        rb = Rebuilder(DATA)
        fi = rb.root_fields()[label]
        rb.fields[fi][0] = 0
        del rb.lists[fi]
        expect_value_error(rb.add_feat, "not a List", 441, rb=rb)


def test_add_feat_shared_and_multilevel():
    # Level FeatList aliasing root FeatList.
    rb = Rebuilder(DATA)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    lvl = rb.lists[root["LvlStatList"]][0]
    rb.structs[lvl][1] = [root["FeatList"] if fi == lvl_fi else fi
                          for fi in rb.structs[lvl][1]]
    expect_value_error(rb.add_feat, "distinct fields", 441, rb=rb)
    # Level FeatList aliasing LvlStatList itself.
    rb = Rebuilder(DATA)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    lvl = rb.lists[root["LvlStatList"]][0]
    rb.structs[lvl][1] = [root["LvlStatList"] if fi == lvl_fi
                          else fi for fi in rb.structs[lvl][1]]
    # Label of the aliased field is LvlStatList, so the level
    # FeatList lookup itself refuses before distinctness.
    expect_value_error(rb.add_feat, "0 FeatList fields", 441,
                       rb=rb)
    # Root FeatList aliasing LvlStatList.
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    rb.structs[0][1] = [root["LvlStatList"]
                        if fi == root["FeatList"] else fi
                        for fi in rb.structs[0][1]]
    expect_value_error(rb.add_feat, "no root field", 441, rb=rb)
    # Multi-level: only the first level receives the feat.
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    lf = rb.add_field(15, "FeatList", 0)
    rb.lists[lf] = []
    second = rb.add_struct(0, [lf])
    rb.lists[root["LvlStatList"]].append(second)
    rb.add_feat(441)
    check(rb.lists[lf] == [], "second level FeatList touched")
    r, l, _t = feat_readback(rb.build())
    check(r[-1] == 441 and l[-1] == 441, "multilevel readback")
    rb2 = Rebuilder(rb.build())
    check(len(rb2.lists[rb2.root_fields()["LvlStatList"]]) == 2,
          "level count readback")


def test_wrong_type_lists_refused():
    rb = Rebuilder(DATA)
    fi = rb.add_field(0, "SpecAbilityList", 3)
    rb.structs[0][1].append(fi)
    expect_value_error(rb.add_spec_ability, "not a List",
                       480, 1, 1, rb=rb)
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    rb.fields[root["FeatList"]][0] = 0
    del rb.lists[root["FeatList"]]
    expect_value_error(rb.add_feat, "not a List", 441, rb=rb)


def test_label_validation():
    rb = Rebuilder(DATA)
    for bad in ["12345678901234567", "AVeryLongLabelNameOver16",
                "Bad\x00Label", "Bad\x7fLabel", "Bad\tLabel",
                "Bad\nLabel", "caf\u00e9", "", 42, None,
                b"BytesLabel"]:
        expect_value_error(rb.label_idx, "label", bad, rb=rb)
    check(rb.labels[rb.label_idx("SixteenChars1234")] ==
          "SixteenChars1234", "16-char label")
    one = rb.label_idx("Z")
    check(rb.labels[one] == "Z", "1-char label")
    # Dedup identity: existing label returns same index, no growth.
    before = len(rb.labels)
    check(rb.label_idx("GoodEvil") ==
          rb.labels.index("GoodEvil"), "existing label dedup")
    check(rb.label_idx("Z") == one, "new label dedup")
    check(len(rb.labels) == before, "dedup grew labels")


def test_malformed_input_clean_value_error():
    g = GFF(DATA)
    off = g.field_off
    t, _li, doo = struct.unpack_from("<III", DATA, off)
    for li in (g.label_count, g.label_count + 5):
        bad = DATA[:off] + struct.pack(
            "<III", t, li, doo) + DATA[off + 12:]
        expect_value_error(Rebuilder, "references label", bad)
    bad = bytearray(DATA)
    bad[g.label_off] = 0xE9
    expect_value_error(Rebuilder, "not ASCII", bytes(bad))
    hdr = list(HEADER.unpack_from(DATA, 0))
    hdr[3] = 0  # struct_count
    expect_value_error(Rebuilder, "no root struct",
                       HEADER.pack(*hdr) + DATA[HEADER.size:])
    # Truncated header, bad version, bad file type, section EOF.
    expect_value_error(Rebuilder, "truncated GFF header",
                       DATA[:20])
    expect_value_error(Rebuilder, "truncated GFF header", b"")
    bad = bytearray(DATA)
    bad[4:8] = b"V9.9"
    expect_value_error(Rebuilder, "unsupported GFF version",
                       bytes(bad))
    bad = bytearray(DATA)
    bad[0] = 0x01
    expect_value_error(Rebuilder, "not printable ASCII",
                       bytes(bad))
    hdr = list(HEADER.unpack_from(DATA, 0))
    hdr[5] = g.field_count + 100000  # field section past EOF
    expect_value_error(Rebuilder, "runs past",
                       HEADER.pack(*hdr) + DATA[HEADER.size:])


def test_cli_clean_errors_no_output_written():
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "out.bic")
        cases = [
            (["x"], 2, "usage:"),
            (["x", os.path.join(td, "missing.bic"), out], 1,
             "gff_rebuild:"),
            (["x", FIXTURE, out, "--spec"], 2, "needs a value"),
            (["x", FIXTURE, out, "--spec", "1:2"], 2, "bad --spec"),
            (["x", FIXTURE, out, "--spec", "1:2:3:4"], 2,
             "bad --spec"),
            (["x", FIXTURE, out, "--spec", "a:b:c"], 2,
             "bad --spec"),
            (["x", FIXTURE, out, "--feat"], 2, "needs a value"),
            (["x", FIXTURE, out, "--feat", "abc"], 2, "bad --feat"),
            (["x", FIXTURE, out, "--set"], 2, "needs a value"),
            (["x", FIXTURE, out, "--set", "GoodEvil"], 2,
             "bad --set"),
            (["x", FIXTURE, out, "--set", "=85"], 2, "bad --set"),
            (["x", FIXTURE, out, "--set", "GoodEvil=abc"], 2,
             "bad --set"),
            (["x", FIXTURE, out, "--bogus"], 2, "unknown op"),
            (["x", FIXTURE, out, "extra"], 2, "unknown op"),
            (["x", FIXTURE, out, "--spec", "70000:1:1"], 1,
             "out of range"),
            (["x", FIXTURE, out, "--spec", "-1:1:1"], 1,
             "out of range"),
            (["x", FIXTURE, out, "--feat", "-1"], 1, "out of range"),
            (["x", FIXTURE, out, "--feat", "65536"], 1,
             "out of range"),
            (["x", FIXTURE, out, "--set", "NoSuchLabel=1"], 1,
             "no root field"),
            (["x", FIXTURE, out, "--set", "GoodEvil=300"], 1,
             "out of range"),
            (["x", FIXTURE, out, "--spec", "480:1:1",
              "--spec", "480:1:1"], 1, "already in SpecAbilityList"),
            (["x", FIXTURE, out, "--feat", "441",
              "--feat", "441"], 1, "already in both"),
        ]
        for argv, want, needle in cases:
            rc, stdout, err = run_cli(argv)
            check(rc == want, (argv, rc, err))
            check(stdout == "", (argv, stdout))
            check(needle in err, (argv, err))
            check("Traceback" not in err, (argv, err))
            check(not os.path.exists(out), argv)
        # Malformed input file and missing output directory.
        junk = os.path.join(td, "junk.bic")
        with open(junk, "wb") as fh:
            fh.write(b"junk")
        rc, stdout, err = run_cli(["x", junk, out, "--feat", "441"])
        check(rc == 1 and stdout == "" and "gff_rebuild:" in err,
              (rc, stdout, err))
        check(not os.path.exists(out), "junk input wrote output")
        missing_dir_out = os.path.join(td, "nope", "out.bic")
        rc, stdout, err = run_cli(
            ["x", FIXTURE, missing_dir_out, "--feat", "441"])
        check(rc == 1 and stdout == "" and err.strip(),
              (rc, stdout, err))
        check(not os.path.exists(missing_dir_out),
              "missing-dir output exists")
        # Pre-existing output preserved on a refused op.
        with open(out, "wb") as fh:
            fh.write(b"sentinel")
        rc, stdout, err = run_cli(
            ["x", FIXTURE, out, "--feat", "70000"])
        check(rc == 1 and stdout == "", (rc, stdout, err))
        with open(out, "rb") as fh:
            check(fh.read() == b"sentinel",
                  "refused op clobbered prior output")


def test_cli_happy_path():
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "out.bic")
        rc, stdout, err = run_cli(
            ["x", FIXTURE, out, "--spec", "480:1:1",
             "--feat", "441", "--set", "GoodEvil=85"])
        check(rc == 0, err)
        check(err == "", repr(err))
        check(stdout.startswith("wrote %s (" % out) and
              stdout.rstrip().endswith("bytes)"), repr(stdout))
        with open(out, "rb") as fh:
            data = fh.read()
        check(spec_readback(data)[0] == [(480, 1, 1)],
              "CLI spec readback")
        r, l, _t = feat_readback(data)
        check(r[-1] == 441 and l[-1] == 441, "CLI feat readback")
        check(root_values(data, "GoodEvil") == [85],
              "CLI set readback")
        # Repeated distinct ops in order.
        out2 = os.path.join(td, "out2.bic")
        rc, stdout, err = run_cli(
            ["x", FIXTURE, out2, "--spec", "480:1:1",
             "--spec", "480:1:2", "--feat", "441",
             "--feat", "442"])
        check(rc == 0 and err == "", (rc, err))
        with open(out2, "rb") as fh:
            data = fh.read()
        check(spec_readback(data)[0] ==
              [(480, 1, 1), (480, 1, 2)], "CLI spec order")
        r, l, _t = feat_readback(data)
        check(r[-2:] == [441, 442] and l[-2:] == [441, 442],
              "CLI feat order")


def test_shared_featlist_field_refused():
    rb = Rebuilder(DATA)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    lvl = rb.lists[root["LvlStatList"]][0]
    rb.structs[lvl][1] = [root["FeatList"] if fi == lvl_fi else fi
                          for fi in rb.structs[lvl][1]]
    expect_value_error(rb.add_feat, "distinct fields", 441, rb=rb)


def test_set_shared_field_refused():
    rb = Rebuilder(DATA)
    fi = rb.root_fields()["GoodEvil"]
    rb.structs[1][1].append(fi)
    expect_value_error(rb.set_scalar_root, "also referenced",
                       "GoodEvil", 85, rb=rb)


def test_add_feat_completes_half_added():
    rb = Rebuilder(DATA)
    rb.add_feat(441)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    rb.lists[root["FeatList"]].pop()
    lvl_before = len(rb.lists[lvl_fi])
    rb.add_feat(441)
    r, l, _t = feat_readback(rb.build())
    check(r.count(441) == 1 and l.count(441) == 1,
          repr((r, l)))
    check(len(rb.lists[lvl_fi]) == lvl_before,
          "level duplicated on completion")
    expect_value_error(rb.add_feat, "already in both", 441,
                       rb=rb)
    rb = Rebuilder(DATA)
    rb.add_feat(441)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    rb.lists[lvl_fi].pop()
    root_before = len(rb.lists[root["FeatList"]])
    rb.add_feat(441)
    r, l, _t = feat_readback(rb.build())
    check(r.count(441) == 1 and l.count(441) == 1,
          repr((r, l)))
    check(len(rb.lists[root["FeatList"]]) == root_before,
          "root duplicated on completion")


def test_feat_ids_type_strict():
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    rb.lists[root["FeatList"]].append(rb.add_struct(1, []))
    expect_value_error(rb.add_feat, "exactly one Feat field",
                       441, rb=rb)
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    f1 = rb.add_field(2, "Feat", 7)
    f2 = rb.add_field(2, "Feat", 8)
    rb.lists[root["FeatList"]].append(rb.add_struct(1, [f1, f2]))
    expect_value_error(rb.add_feat, "exactly one Feat field",
                       441, rb=rb)
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    s = rb.lists[root["FeatList"]][0]
    fi = rb.structs[s][1][0]
    rb.fields[fi][0] = 4
    rb.fields[fi][2] = 0x10000 + 441
    expect_value_error(rb.add_feat, "WORD", 441, rb=rb)


def test_spec_triples_type_strict():
    # Malformed existing SpecAbilityList entries refuse.
    for label in ("Spell", "SpellFlags", "SpellCasterLevel"):
        for mode in ("missing", "duplicate", "wrong-type"):
            rb = Rebuilder(DATA)
            rb.add_spec_ability(480, 1, 1)
            fi = rb.root_fields()["SpecAbilityList"]
            s = rb.lists[fi][0]
            hits = [x for x in rb.structs[s][1]
                    if rb.labels[rb.fields[x][1]] == label]
            check(len(hits) == 1, (label, hits))
            if mode == "missing":
                rb.structs[s][1] = [x for x in rb.structs[s][1]
                                    if x != hits[0]]
            elif mode == "duplicate":
                rb.structs[s][1].append(hits[0])
            else:
                rb.fields[hits[0]][0] = 4
            expect_value_error(
                rb.add_spec_ability,
                "exactly one %s field" % label, 481, 1, 1, rb=rb)


def test_spec_ability_duplicate_refused():
    rb = Rebuilder(DATA)
    rb.add_spec_ability(480, 1, 1)
    expect_value_error(rb.add_spec_ability,
                       "already in SpecAbilityList", 480, 1, 1,
                       rb=rb)
    rb.add_spec_ability(480, 1, 2)
    triples, types, length = spec_readback(rb.build())
    check(triples == [(480, 1, 1), (480, 1, 2)], repr(triples))
    check(types == [4, 4] and length == 2, repr((types, length)))
    rb2 = Rebuilder(rb.build())
    expect_value_error(rb2.add_spec_ability, "already",
                       480, 1, 1, rb=rb2)
    expect_value_error(rb2.add_spec_ability, "already",
                       480, 1, 2, rb=rb2)


def test_dangling_refs_refused_at_load():
    g = GFF(DATA)
    for doo in (g.struct_count, g.struct_count + 50):
        bad = bytearray(DATA)
        struct.pack_into("<III", bad, g.field_off, 14, 0, doo)
        expect_value_error(Rebuilder, "references struct",
                           bytes(bad))
    # Every field-data type at the exact boundary and past it.
    for ftype in (6, 7, 9, 10, 11, 12, 13):
        for doo in (g.field_data_count,
                    g.field_data_count + 100):
            bad = bytearray(DATA)
            struct.pack_into("<III", bad, g.field_off, ftype, 0,
                             doo)
            try:
                Rebuilder(bytes(bad))
            except ValueError as exc:
                check(str(exc) != "",
                      "empty refusal type %d" % ftype)
            else:
                raise AssertionError(
                    "dangling type %d offset %d accepted"
                    % (ftype, doo))


def test_root_fields_duplicate_refused():
    rb = Rebuilder(DATA)
    fi = rb.add_field(0, "GoodEvil", 7)
    rb.structs[0][1].append(fi)
    expect_value_error(rb.root_fields, "duplicate fields", rb=rb)


def test_verify_output_semantic_compare():
    rb = Rebuilder(DATA)
    rb.add_feat(441)
    rb.add_spec_ability(480, 1, 1)
    rb.set_scalar_root("GoodEvil", 85)
    out = rb.build()
    check(rb.verify_output(out) is None,
          "combined-op verify return")
    # One induced mismatch per compared surface, named.
    def mutated(mutate):
        r = Rebuilder(DATA)
        r.add_feat(441)
        built = r.build()
        mutate(r)
        return r, built
    cases = [
        (lambda r: setattr(r, "file_type", b"XXXX"),
         "file type/version"),
        (lambda r: r.labels.__setitem__(0, "MutatedLabel"),
         "labels"),
        (lambda r: r.structs.__setitem__(
            1, [999, r.structs[1][1]]), "structs"),
        (lambda r: setattr(r, "field_data",
                           r.field_data + b"x"), "field-data"),
        (lambda r: r.lists.__setitem__(
            r.root_fields()["FeatList"],
            r.lists[r.root_fields()["FeatList"]][:-1]), "lists"),
        (lambda r: r.fields.__setitem__(
            r.root_fields()["GoodEvil"],
            [0, r.fields[r.root_fields()["GoodEvil"]][1], 99]),
         "fields"),
    ]
    for mutate, surface in cases:
        r, built = mutated(mutate)
        expect_value_error(r.verify_output,
                           "verify re-parse mismatch: %s" % surface
                           if surface != "fields" else "fields",
                           built)
    # Corrupted built bytes: label flip and field overwrite.
    g = GFF(out)
    bad = bytearray(out)
    bad[g.label_off] ^= 0x01
    expect_value_error(rb.verify_output, "mismatch", bytes(bad))
    bad = bytearray(out)
    struct.pack_into("<I", bad, g.field_off + 8, 123456)
    expect_value_error(rb.verify_output, "mismatch", bytes(bad))
    # Garbage and truncated output.
    expect_value_error(rb.verify_output, "truncated", b"junk")
    expect_value_error(rb.verify_output, "truncated",
                       out[:len(out) // 2])


def test_cli_output_is_input_refused():
    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "in.bic")
        with open(inp, "wb") as fh:
            fh.write(DATA)
        link = os.path.join(td, "link.bic")
        os.symlink(inp, link)
        hard = os.path.join(td, "hard.bic")
        os.link(inp, hard)
        sub = os.path.join(td, "sub")
        os.mkdir(sub)
        dotdot = os.path.join(sub, "..", "in.bic")
        for out in (inp, link, hard, dotdot):
            rc, stdout, err = run_cli(
                ["x", inp, out, "--feat", "441"])
            check(rc == 1, (out, rc, err))
            check(stdout == "" and "is the input file" in err,
                  (out, stdout, err))
            with open(inp, "rb") as fh:
                check(fh.read() == DATA, "input clobbered")


def test_cli_failed_write_leaves_prior_output():
    stages = []
    real_replace = os.replace
    real_fsync = os.fsync
    real_mkstemp = tempfile.mkstemp

    def boom_replace(*_a, **_k):
        raise OSError("simulated replace failure")

    def boom_fsync(*_a, **_k):
        raise OSError("simulated fsync failure")

    def boom_mkstemp(*_a, **_k):
        raise OSError("simulated mkstemp failure")
    stages = [
        ("replace", lambda: setattr(gff_rebuild.os, "replace",
                                    boom_replace),
         lambda: setattr(gff_rebuild.os, "replace", real_replace)),
        ("fsync", lambda: setattr(gff_rebuild.os, "fsync",
                                  boom_fsync),
         lambda: setattr(gff_rebuild.os, "fsync", real_fsync)),
        ("mkstemp",
         lambda: setattr(gff_rebuild.tempfile, "mkstemp",
                         boom_mkstemp),
         lambda: setattr(gff_rebuild.tempfile, "mkstemp",
                         real_mkstemp)),
    ]
    for name, install, restore in stages:
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "out.bic")
            with open(out, "wb") as fh:
                fh.write(b"sentinel")
            install()
            try:
                rc, stdout, err = run_cli(
                    ["x", FIXTURE, out, "--feat", "441"])
            finally:
                restore()
            check(rc == 1, (name, rc, err))
            check(stdout == "" and "simulated" in err,
                  (name, stdout, err))
            with open(out, "rb") as fh:
                check(fh.read() == b"sentinel",
                      "%s failure clobbered prior" % name)
            check(os.listdir(td) == ["out.bic"],
                  "%s failure left temp: %r" % (name,
                                                os.listdir(td)))


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_")]
    if len(tests) != EXPECTED_TESTS:
        print("FAIL discovery count %d != %d"
              % (len(tests), EXPECTED_TESTS))
        sys.exit(1)
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as exc:  # noqa: BLE001 - report all
            failed += 1
            print("FAIL", name, type(exc).__name__, exc)
    print("%d/%d passed (%d checks)"
          % (len(tests) - failed, len(tests), CHECKS[0]))
    sys.exit(1 if failed else 0)
