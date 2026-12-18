#!/usr/bin/env python3
"""bic_builder test: a fresh level-1 character built
from the legalplayer1 fixture - any-length first/last
names, class kept and class changed, XP and Gold
zeroed, item lists emptied, and the file's structure
(struct/field/label counts) unchanged, all read back
through the repo's unmodified GFF parser.

Run: python3 tests/test_bic_builder.py
"""
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from gff_dump import GFF, Dumper  # noqa: E402
from bic_builder import (  # noqa: E402
    build_character, build_wizard_rig, main as builder_main)
from gff_edit import Editor  # noqa: E402


def root_fields(g):
    out = {}
    for fi in g.struct_field_indices(0):
        ftype, label_idx, doo = g.fields[fi]
        out[g.labels[label_idx]] = (ftype, doo)
    return out


def name_of(g, label):
    ftype, doo = root_fields(g)[label]
    _sr, subs = g.locstring_value(doo)
    return next((t for lang, t in subs if lang == 0), None)


def scalar_of(g, label):
    ftype, doo = root_fields(g)[label]
    return g.scalar_value(ftype, doo)


def list_len_of(g, label):
    ftype, doo = root_fields(g)[label]
    return len(g.list_struct_indices(doo))


def class_of(g):
    ftype, doo = root_fields(g)["ClassList"]
    first = g.list_struct_indices(doo)[0]
    for fi in g.struct_field_indices(first):
        ft, li, d = g.fields[fi]
        if g.labels[li] == "Class":
            return g.scalar_value(ft, d)
    raise AssertionError("no Class field")


def main():
    with open(os.path.join(HERE, "..", "fixtures", "bic",
                           "legalplayer1.bic"), "rb") as fh:
        template = fh.read()
    g0 = GFF(template)
    assert name_of(g0, "FirstName") == "Legal1"
    assert scalar_of(g0, "Experience") == 3026
    assert scalar_of(g0, "Gold") == 1190
    assert class_of(g0) == 3
    # The played template carries gear: 15 inventory
    # items, 3 equipped.
    assert list_len_of(g0, "ItemList") == 15
    assert list_len_of(g0, "Equip_ItemList") == 3

    # Any-length names (shorter AND longer than the
    # template's), class kept, XP zeroed.
    out = build_character(template, "Test", "Builder")
    g = GFF(out)
    assert name_of(g, "FirstName") == "Test", name_of(
        g, "FirstName")
    assert name_of(g, "LastName") == "Builder"
    assert scalar_of(g, "Experience") == 0
    # Played wealth must not carry into a fresh build:
    # the server refuses it (CharacterFail StrRef 9175).
    assert scalar_of(g, "Gold") == 0
    # Neither may played gear: the server refuses an
    # uploaded item (CharacterFail StrRef 9174), so a
    # fresh build's item lists are empty.
    assert list_len_of(g, "ItemList") == 0
    assert list_len_of(g, "Equip_ItemList") == 0
    assert class_of(g) == 3
    assert (g.struct_count, g.field_count, g.label_count) \
        == (g0.struct_count, g0.field_count, g0.label_count)
    # The whole file still dumps without error.
    Dumper(g).dump()

    # Class set: ClassList and LvlStatList stay in sync.
    out = build_character(template, "Scratch", "Build",
                          class_id=4, tag="RGX_TEST")
    g = GFF(out)
    assert name_of(g, "FirstName") == "Scratch"
    assert class_of(g) == 4, class_of(g)
    ftype, doo = root_fields(g)["LvlStatList"]
    first = g.list_struct_indices(doo)[0]
    from gff_dump import SCALAR_FMT
    vals = {}
    for fi in g.struct_field_indices(first):
        ft, li, d = g.fields[fi]
        if ft in SCALAR_FMT:
            vals[g.labels[li]] = g.scalar_value(ft, d)
    assert vals["LvlStatClass"] == 4, vals
    assert scalar_of(g, "Experience") == 0
    assert scalar_of(g, "Gold") == 0
    assert list_len_of(g, "ItemList") == 0
    assert list_len_of(g, "Equip_ItemList") == 0
    Dumper(g).dump()


    # Wizard rig (#114): downgrade the genuine Wizard-2
    # sheet to a fresh Wizard 1. The level-1 record is
    # the truth: KnownList1 head, ranks, feats.
    with open(os.path.join(HERE, "..", "fixtures", "bic",
                           "glimmer-20261207-0011.bic"),
              "rb") as fh:
        wiz_template = fh.read()
    out = build_wizard_rig(wiz_template)
    g = GFF(out)
    assert name_of(g, "FirstName") == "Rig"
    assert name_of(g, "LastName") == "Wizard"
    assert scalar_of(g, "Experience") == 0
    assert scalar_of(g, "Gold") == 0
    assert scalar_of(g, "Int") == 16
    assert scalar_of(g, "MaxHitPoints") == 5
    assert scalar_of(g, "BaseAttackBonus") == 0
    assert list_len_of(g, "ItemList") == 0
    assert list_len_of(g, "Equip_ItemList") == 0
    assert list_len_of(g, "LvlStatList") == 1
    assert class_of(g) == 10
    # ClassList[0] spell lists: six level-1 known with
    # Magic Missile 107, nothing memorized.
    ftype, doo = root_fields(g)["ClassList"]
    first = g.list_struct_indices(doo)[0]
    class_lists = {}
    for fi in g.struct_field_indices(first):
        ft, li, d = g.fields[fi]
        if ft == 15:
            spells = []
            for si in g.list_struct_indices(d):
                for fi2 in g.struct_field_indices(si):
                    ft2, li2, d2 = g.fields[fi2]
                    if g.labels[li2] == "Spell":
                        spells.append(g.scalar_value(ft2, d2))
            class_lists[g.labels[li]] = spells
    assert class_lists["KnownList1"] == \
        [102, 24, 107, 86, 165, 16], class_lists
    assert class_lists["KnownList0"] == \
        [424, 37, 439, 416, 100, 144, 151], class_lists
    assert class_lists["MemorizedList0"] == []
    assert class_lists["MemorizedList1"] == []
    Dumper(g).dump()
    # A non-wizard template is refused, not patched.
    try:
        build_wizard_rig(template)
    except ValueError:
        pass
    else:
        raise AssertionError("druid template accepted")

    # --- audit regressions (2026-12-18) ---
    def refused(fn, kinds=(ValueError, TypeError)):
        try:
            fn()
        except kinds:
            return
        raise AssertionError("accepted, want refusal")

    # A nameless fresh character and a nonsense class id
    # are refused, not written: empty/None first name,
    # negative / fractional / bool / oversized class
    # (LvlStatClass is a BYTE, so >255 used to die as a
    # cryptic struct.error halfway through the edit).
    refused(lambda: build_character(template, ""))
    refused(lambda: build_character(template, None))
    refused(lambda: build_character(template, "X",
                                    class_id=-5))
    refused(lambda: build_character(template, "X",
                                    class_id=4.9))
    refused(lambda: build_character(template, "X",
                                    class_id=True))
    refused(lambda: build_character(template, "X",
                                    class_id=99999))
    refused(lambda: build_wizard_rig(wiz_template,
                                     first_name=""))

    # Duplicate root labels: _fields is last-win, so a
    # second Experience field earlier in the struct used
    # to keep its XP while the zeroed copy verified.
    data = bytearray(template)
    g0d = GFF(template)
    root0 = {}
    for fi in g0d.struct_field_indices(0):
        ft, li, doo = g0d.fields[fi]
        root0[g0d.labels[li]] = (fi, ft, doo, li)
    cand = next(fi for lab, (fi, ft, doo, li) in root0.items()
                if ft == 4 and lab not in ("Experience", "Gold"))
    rec = g0d.field_off + cand * 12
    struct.pack_into("<I", data, rec + 4,
                     root0["Experience"][3])
    struct.pack_into("<I", data, rec + 8, 7777)
    refused(lambda: build_character(bytes(data), "X"))

    # A FirstName with a live TLK strref: keeping the
    # strref makes the game show the TLK string, not the
    # new name, while lang-0 readback verifies. The
    # rename must clear the strref to -1.
    data = bytearray(template)
    _fi, _ft, doo = root0["FirstName"][:3]
    struct.pack_into("<I", data,
                     g0d.field_data_off + doo + 4, 12345)
    out = build_character(bytes(data), "NewName")
    g = GFF(out)
    _ft, doo = root_fields(g)["FirstName"]
    strref, subs = g.locstring_value(doo)
    assert strref == 0xFFFFFFFF, strref
    assert subs == [(0, "NewName")], subs

    # Wizard rig: a Con so low the level-1 HP lands at
    # 0 or below, and a Will save with nothing to rewind,
    # are refused instead of written as a dead rig.
    for con in (3, 1):
        ed = Editor(wiz_template)
        ed.set_scalar("Con", con)
        refused(lambda ed=ed: build_wizard_rig(bytes(ed.data)))
    ed = Editor(wiz_template)
    ed.set_scalar("WillSaveThrow", 0)
    refused(lambda: build_wizard_rig(bytes(ed.data)))

    # Wizard rig with no MemorizedList fields at all is
    # already unmemorized, not a KeyError crash.
    gw = GFF(wiz_template)
    rootw = {}
    for fi in gw.struct_field_indices(0):
        ft, li, doo = gw.fields[fi]
        rootw[gw.labels[li]] = (ft, doo)
    first = gw.list_struct_indices(rootw["ClassList"][1])[0]
    data = bytearray(wiz_template)
    spare = [gw.labels.index("FirstName"),
             gw.labels.index("LastName")]
    for fi in gw.struct_field_indices(first):
        ft, li, doo = gw.fields[fi]
        if gw.labels[li] in ("MemorizedList0",
                             "MemorizedList1"):
            struct.pack_into("<I", data,
                             gw.field_off + fi * 12 + 4,
                             spare.pop())
    out = build_wizard_rig(bytes(data))
    assert name_of(GFF(out), "FirstName") == "Rig"

    # CLI: missing option value, bad --class, missing
    # template, --class beside --wizard-rig (silently
    # ignored before), duplicate options, and writing
    # over the template itself all fail cleanly with a
    # nonzero return, never a traceback or a silent win.
    tpl = os.path.join(HERE, "..", "fixtures", "bic",
                       "legalplayer1.bic")
    wiz_tpl = os.path.join(HERE, "..", "fixtures", "bic",
                           "glimmer-20261207-0011.bic")
    with tempfile.TemporaryDirectory() as td:
        dst = os.path.join(td, "out.bic")
        assert builder_main(["bic_builder.py", tpl, dst,
                             "--first"]) == 2
        assert builder_main(["bic_builder.py", tpl, dst,
                             "--first", "X", "--class",
                             "abc"]) == 2
        assert builder_main(["bic_builder.py",
                             os.path.join(td, "nope.bic"),
                             dst, "--first", "X"]) == 1
        assert builder_main(["bic_builder.py", wiz_tpl, dst,
                             "--wizard-rig", "--class",
                             "4"]) == 2
        assert builder_main(["bic_builder.py", tpl, dst,
                             "--first", "A", "--first",
                             "B"]) == 2
        assert builder_main(["bic_builder.py", tpl, tpl,
                             "--first", "X"]) == 2
        assert builder_main(["bic_builder.py", tpl, dst,
                             "--first", ""]) == 1
        assert not os.path.exists(dst)

    print("test_bic_builder: PASS")


if __name__ == "__main__":
    main()
