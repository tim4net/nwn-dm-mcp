#!/usr/bin/env python3
"""gff_rebuild validator regressions: out-of-range spec/feat/set
values silently truncated on readback (spell 70000 -> 4464, exit
0), --set on list/string fields corrupted or silently dropped,
duplicate root labels last-win, add_feat partial add when the
level struct had no FeatList, long/NUL/non-ASCII labels
truncated or crashing at build, and traceback CLI errors.

Run: python3 tests/test_gff_rebuild_validators.py
"""
import contextlib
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
DATA = open(FIXTURE, "rb").read()


def expect_value_error(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError(
        "%s did not raise ValueError" % getattr(fn, "__name__", fn))


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


def test_spec_ability_range_and_type():
    rb = Rebuilder(DATA)
    for bad in [(70000, 1, 1), (-1, 1, 1), (480, 256, 1),
                (480, 1, -1), (480, 1, 256), (True, 1, 1),
                (480.0, 1, 1), ("480", 1, 1)]:
        expect_value_error(rb.add_spec_ability, *bad)
    # Failed adds must not have mutated the builder.
    assert "SpecAbilityList" not in rb.root_fields()
    rb.add_spec_ability(65535, 255, 255)
    GFF(rb.build())


def test_feat_range_type_and_duplicate():
    rb = Rebuilder(DATA)
    for bad in [70000, -1, True, 441.0, "441"]:
        expect_value_error(rb.add_feat, bad)
    rb.add_feat(441)
    expect_value_error(rb.add_feat, 441)
    GFF(rb.build())


def test_set_scalar_root_type_and_range():
    rb = Rebuilder(DATA)
    expect_value_error(rb.set_scalar_root, "NoSuchLabel", 1)
    expect_value_error(rb.set_scalar_root, "GoodEvil", 256)
    expect_value_error(rb.set_scalar_root, "GoodEvil", -1)
    expect_value_error(rb.set_scalar_root, "GoodEvil", True)
    # List and locstring root fields are not integer scalars:
    # setting them corrupted the field or was silently dropped.
    expect_value_error(rb.set_scalar_root, "FeatList", 12345)
    expect_value_error(rb.set_scalar_root, "FirstName", 999999)
    rb.set_scalar_root("GoodEvil", 85)
    g = GFF(rb.build())
    vals = [g.scalar_value(t, doo) for t, li, doo in g.fields
            if g.labels[li] == "GoodEvil"]
    assert vals == [85], vals


def test_set_scalar_root_signed_types():
    rb = Rebuilder(DATA)
    fi = rb.root_fields()["GoodEvil"]
    rb.fields[fi][0] = 3  # SHORT
    rb.set_scalar_root("GoodEvil", -5)
    g = GFF(rb.build())
    vals = [g.scalar_value(t, doo) for t, li, doo in g.fields
            if g.labels[li] == "GoodEvil"]
    assert vals == [-5], vals
    expect_value_error(rb.set_scalar_root, "GoodEvil", 32768)
    expect_value_error(rb.set_scalar_root, "GoodEvil", -32769)


def test_duplicate_root_label_refused():
    rb = Rebuilder(DATA)
    fi = rb.add_field(0, "GoodEvil", 7)
    rb.structs[0][1].append(fi)
    expect_value_error(rb.set_scalar_root, "GoodEvil", 85)


def test_add_feat_missing_structures_no_partial():
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    lvl = rb.lists[root["LvlStatList"]][0]
    rb.structs[lvl][1] = [
        fi for fi in rb.structs[lvl][1]
        if rb.labels[rb.fields[fi][1]] != "FeatList"]
    before = len(rb.lists[root["FeatList"]])
    expect_value_error(rb.add_feat, 441)
    assert len(rb.lists[root["FeatList"]]) == before

    rb = Rebuilder(DATA)
    root = rb.root_fields()
    rb.lists[root["LvlStatList"]] = []
    expect_value_error(rb.add_feat, 441)


def test_wrong_type_lists_refused():
    rb = Rebuilder(DATA)
    fi = rb.add_field(0, "SpecAbilityList", 3)
    rb.structs[0][1].append(fi)
    expect_value_error(rb.add_spec_ability, 480, 1, 1)

    rb = Rebuilder(DATA)
    root = rb.root_fields()
    rb.fields[root["FeatList"]][0] = 0
    del rb.lists[root["FeatList"]]
    expect_value_error(rb.add_feat, 441)


def test_label_validation():
    rb = Rebuilder(DATA)
    for bad in ["AVeryLongLabelNameOver16", "Bad\x00Label",
                "caf\u00e9", "", 42]:
        expect_value_error(rb.label_idx, bad)
    assert rb.labels[rb.label_idx("SixteenChars1234")] == \
        "SixteenChars1234"


def test_malformed_input_clean_value_error():
    g = GFF(DATA)
    off = g.field_off
    t, _li, doo = struct.unpack_from("<III", DATA, off)
    bad = DATA[:off] + struct.pack(
        "<III", t, g.label_count + 5, doo) + DATA[off + 12:]
    expect_value_error(Rebuilder, bad)

    bad = bytearray(DATA)
    bad[g.label_off] = 0xE9
    expect_value_error(Rebuilder, bytes(bad))

    hdr = list(HEADER.unpack_from(DATA, 0))
    hdr[3] = 0  # struct_count
    expect_value_error(Rebuilder, HEADER.pack(*hdr) + DATA[HEADER.size:])


def test_cli_clean_errors_no_output_written():
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "out.bic")
        cases = [
            (["x"], 2),
            (["x", os.path.join(td, "missing.bic"), out], 1),
            (["x", FIXTURE, out, "--spec"], 2),
            (["x", FIXTURE, out, "--spec", "1:2"], 2),
            (["x", FIXTURE, out, "--spec", "1:2:3:4"], 2),
            (["x", FIXTURE, out, "--spec", "a:b:c"], 2),
            (["x", FIXTURE, out, "--feat"], 2),
            (["x", FIXTURE, out, "--feat", "abc"], 2),
            (["x", FIXTURE, out, "--set"], 2),
            (["x", FIXTURE, out, "--set", "GoodEvil"], 2),
            (["x", FIXTURE, out, "--set", "GoodEvil=abc"], 2),
            (["x", FIXTURE, out, "--bogus"], 2),
            (["x", FIXTURE, out, "--spec", "70000:1:1"], 1),
            (["x", FIXTURE, out, "--set", "NoSuchLabel=1"], 1),
            (["x", FIXTURE, out, "--set", "GoodEvil=300"], 1),
        ]
        for argv, want in cases:
            rc, _out, err = run_cli(argv)
            assert rc == want, (argv, rc, err)
            assert err.strip(), argv
            assert not os.path.exists(out), argv


def test_cli_happy_path():
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "out.bic")
        rc, _out, err = run_cli(
            ["x", FIXTURE, out, "--spec", "480:1:1",
             "--feat", "441", "--set", "GoodEvil=85"])
        assert rc == 0, err
        g = GFF(open(out, "rb").read())
        spells = [g.scalar_value(t, doo) for t, li, doo in g.fields
                  if g.labels[li] == "Spell"]
        assert spells == [480], spells


def _lvl_feat_list_fi(rb):
    root = rb.root_fields()
    lvl = rb.lists[root["LvlStatList"]][0]
    return root, [fi for fi in rb.structs[lvl][1]
                  if rb.labels[rb.fields[fi][1]] == "FeatList"][0]


def test_shared_featlist_field_refused():
    rb = Rebuilder(DATA)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    lvl = rb.lists[root["LvlStatList"]][0]
    rb.structs[lvl][1] = [root["FeatList"] if fi == lvl_fi else fi
                          for fi in rb.structs[lvl][1]]
    before = len(rb.lists[root["FeatList"]])
    expect_value_error(rb.add_feat, 441)
    assert len(rb.lists[root["FeatList"]]) == before


def test_set_shared_field_refused():
    rb = Rebuilder(DATA)
    fi = rb.root_fields()["GoodEvil"]
    rb.structs[1][1].append(fi)  # non-root struct shares the field
    expect_value_error(rb.set_scalar_root, "GoodEvil", 85)


def test_add_feat_completes_half_added():
    # Level-only: complete the root side, do not duplicate level.
    rb = Rebuilder(DATA)
    rb.add_feat(441)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    rb.lists[root["FeatList"]].pop()
    lvl_before = len(rb.lists[lvl_fi])
    rb.add_feat(441)
    assert rb._feat_ids(root["FeatList"]).count(441) == 1
    assert len(rb.lists[lvl_fi]) == lvl_before
    expect_value_error(rb.add_feat, 441)  # now in both: refuse
    # Root-only: complete the level side, do not duplicate root.
    rb = Rebuilder(DATA)
    rb.add_feat(441)
    root, lvl_fi = _lvl_feat_list_fi(rb)
    rb.lists[lvl_fi].pop()
    root_before = len(rb.lists[root["FeatList"]])
    rb.add_feat(441)
    assert rb._feat_ids(lvl_fi).count(441) == 1
    assert len(rb.lists[root["FeatList"]]) == root_before
    GFF(rb.build())


def test_feat_ids_type_strict():
    # List struct with no Feat field: silently skipped pre-fix.
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    rb.lists[root["FeatList"]].append(rb.add_struct(1, []))
    expect_value_error(rb.add_feat, 441)
    # Struct with two Feat fields.
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    f1 = rb.add_field(2, "Feat", 7)
    f2 = rb.add_field(2, "Feat", 8)
    rb.lists[root["FeatList"]].append(rb.add_struct(1, [f1, f2]))
    expect_value_error(rb.add_feat, 441)
    # DWORD Feat holding 0x10000+441: refuse as wrong type,
    # never mask it down to a false duplicate of 441.
    rb = Rebuilder(DATA)
    root = rb.root_fields()
    s = rb.lists[root["FeatList"]][0]
    fi = rb.structs[s][1][0]
    rb.fields[fi][0] = 4
    rb.fields[fi][2] = 0x10000 + 441
    try:
        rb.add_feat(441)
    except ValueError as exc:
        assert "WORD" in str(exc), exc
    else:
        raise AssertionError("DWORD Feat field was accepted")


def test_spec_ability_duplicate_refused():
    rb = Rebuilder(DATA)
    rb.add_spec_ability(480, 1, 1)
    expect_value_error(rb.add_spec_ability, 480, 1, 1)
    rb.add_spec_ability(480, 1, 2)  # different triple is fine
    rb2 = Rebuilder(rb.build())  # duplicate already on disk
    expect_value_error(rb2.add_spec_ability, 480, 1, 1)
    expect_value_error(rb2.add_spec_ability, 480, 1, 2)


def test_dangling_refs_refused_at_load():
    g = GFF(DATA)
    # Type-14 Struct field pointing past the struct table.
    bad = bytearray(DATA)
    struct.pack_into("<III", bad, g.field_off, 14, 0,
                     g.struct_count + 50)
    expect_value_error(Rebuilder, bytes(bad))
    # Field-data offset past the block (CExoString, then DWORD64).
    for ftype in (10, 6, 11, 12, 13):
        bad = bytearray(DATA)
        struct.pack_into("<III", bad, g.field_off, ftype, 0,
                         g.field_data_count + 100)
        expect_value_error(Rebuilder, bytes(bad))


def test_root_fields_duplicate_refused():
    rb = Rebuilder(DATA)
    fi = rb.add_field(0, "GoodEvil", 7)
    rb.structs[0][1].append(fi)
    expect_value_error(rb.root_fields)


def test_verify_output_semantic_compare():
    rb = Rebuilder(DATA)
    rb.add_feat(441)
    out = rb.build()
    rb.verify_output(out)
    g = GFF(out)
    bad = bytearray(out)
    bad[g.label_off] ^= 0x01  # relabel a field
    expect_value_error(rb.verify_output, bytes(bad))
    bad = bytearray(out)
    struct.pack_into("<I", bad, g.field_off + 8, 123456)
    expect_value_error(rb.verify_output, bytes(bad))


def test_cli_output_is_input_refused():
    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "in.bic")
        with open(inp, "wb") as fh:
            fh.write(DATA)
        for out in (inp, os.path.join(td, "link.bic")):
            if out != inp:
                os.symlink(inp, out)
            rc, _o, err = run_cli(["x", inp, out, "--feat", "441"])
            assert rc == 1, (out, rc, err)
            assert open(inp, "rb").read() == DATA


def test_cli_failed_write_leaves_prior_output():
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "out.bic")
        with open(out, "wb") as fh:
            fh.write(b"sentinel")
        real_replace = os.replace

        def boom(*_a, **_k):
            raise OSError("simulated replace failure")
        gff_rebuild.os.replace = boom
        try:
            rc, _o, err = run_cli(
                ["x", FIXTURE, out, "--feat", "441"])
        finally:
            gff_rebuild.os.replace = real_replace
        assert rc == 1, (rc, err)
        assert open(out, "rb").read() == b"sentinel"
        assert os.listdir(td) == ["out.bic"], os.listdir(td)


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as exc:  # noqa: BLE001 - report all
            failed += 1
            print("FAIL", name, type(exc).__name__, exc)
    print("%d/%d passed" % (len(tests) - failed, len(tests)))
    sys.exit(1 if failed else 0)
