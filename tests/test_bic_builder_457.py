#!/usr/bin/env python3
"""bic_builder #457 residual regressions.

Run: python3 tests/test_bic_builder_457.py
Also under -O: verdicts raise SystemExit, never assert.
"""
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

from gff_dump import GFF  # noqa: E402
import bic_builder as bb  # noqa: E402
from bic_builder import build_character, build_wizard_rig  # noqa: E402
from gff_edit import Editor  # noqa: E402

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise SystemExit("FAIL: " + msg)


def refused(fn, msg):
    CHECKS[0] += 1
    try:
        fn()
    except (ValueError, TypeError, KeyError):
        return
    raise SystemExit("FAIL (accepted): " + msg)


def root_map(g):
    out = {}
    for fi in g.struct_field_indices(0):
        ft, li, doo = g.fields[fi]
        out[g.labels[li]] = (fi, ft, doo, li)
    return out


def scalar(g, label):
    ft, doo = root_map(g)[label][1:3]
    return g.scalar_value(ft, doo)


def relabel(data, struct_idx, old_label, new_label):
    g = GFF(data)
    data = bytearray(data)
    for fi in g.struct_field_indices(struct_idx):
        ft, li, doo = g.fields[fi]
        if g.labels[li] == old_label:
            struct.pack_into(
                "<I", data, g.field_off + fi * 12 + 4,
                g.labels.index(new_label))
            return bytes(data)
    raise SystemExit("no field " + old_label)


def class_si(g):
    return g.list_struct_indices(root_map(g)["ClassList"][2])[0]


def main():
    tpl = open(os.path.join(
        HERE, "..", "fixtures", "bic",
        "legalplayer1.bic"), "rb").read()
    wiz = open(os.path.join(
        HERE, "..", "fixtures", "bic",
        "glimmer-20261207-0011.bic"), "rb").read()

    # Class 3 positive: damaged/faction state resets.
    out = GFF(build_character(tpl, "Fresh"))
    check(scalar(out, "CurrentHitPoints")
          == scalar(out, "MaxHitPoints"), "HP reset")
    check(scalar(out, "FactionID") == 9, "faction reset")
    check(scalar(out, "SkillPoints")
          == scalar(GFF(tpl), "SkillPoints"),
          "skill points pinned unchanged")

    # Class 1: KnownList0 mismatch vs level-1 record,
    # and a KnownList2-shaped class field, both refuse.
    ed = Editor(wiz)
    ed.set_scalar("ClassList[0].KnownList0[0].Spell", 999)
    refused(lambda: build_wizard_rig(bytes(ed.data)),
            "KnownList0 tail/mismatch")
    # Relabel MemorizedList1 -> KnownList1 would dup;
    # use a spare label slot: rename the field record
    # label to VarTable is class 3 below. For KnownList2
    # there is no label in the fixture, so census unit:
    fake = bb.Builder(wiz)
    # Direct census probe via a relabelled memorized list
    # to EffectList (played-state list, non-empty).
    bad = relabel(wiz, class_si(GFF(wiz)),
                  "MemorizedList1", "EffectList")
    refused(lambda: build_wizard_rig(bad),
            "non-empty EffectList in wizard class")
    check(fake is not None, "builder constructs")

    # Class 2: nonzero Fort/Ref residue is overwritten
    # with the absolute level-1 values, bonuses refuse.
    ed = Editor(wiz)
    ed.set_scalar("FortSaveThrow", 9)
    ed.set_scalar("RefSaveThrow", 8)
    out = GFF(build_wizard_rig(bytes(ed.data)))
    check(scalar(out, "FortSaveThrow") == 1, "fort absolute")
    check(scalar(out, "RefSaveThrow") == 1, "ref absolute")
    check(scalar(out, "WillSaveThrow") == 2, "will absolute")
    ed = Editor(wiz)
    ed.set_scalar("fortbonus", 2)
    refused(lambda: build_wizard_rig(bytes(ed.data)),
            "fortbonus residue")
    ed = Editor(wiz)
    ed.set_scalar("WillSaveThrow", 7)
    refused(lambda: build_wizard_rig(bytes(ed.data)),
            "will not genuine wizard-2")

    # Class 3: non-empty root VarTable refuses; skill
    # points above the level-1 grant refuse; memorized
    # state on the fresh path is emptied.
    bad = relabel(tpl, 0, "ItemList", "VarTable")
    refused(lambda: build_character(bad, "X"),
            "non-empty root VarTable")
    ed = Editor(tpl)
    ed.set_scalar("SkillPoints", 99)
    refused(lambda: build_character(bytes(ed.data), "X"),
            "skill points above grant")
    ed = Editor(wiz)
    ed.set_scalar("ClassList[0].ClassLevel", 1)
    ed.truncate_list("LvlStatList", 1)
    # Root SkillPoints (3) vs level-1 grant (0) would
    # refuse as played state; pin to the grant first.
    ed.set_scalar("SkillPoints", 0)
    out = build_character(bytes(ed.data), "FreshWiz")
    g = GFF(out)
    si = class_si(g)
    for fi in g.struct_field_indices(si):
        ft, li, doo = g.fields[fi]
        if g.labels[li].startswith("MemorizedList"):
            check(len(g.list_struct_indices(doo)) == 0,
                  "memorized emptied on fresh path")

    # Class 4: duplicate lang-0 entries refuse; oversized
    # and whitespace/control names refuse.
    ed = bb.Builder(tpl)
    body = struct.pack("<II", 0xFFFFFFFF, 2)
    for text in (b"One", b"Two"):
        body += struct.pack("<II", 0, len(text)) + text
    payload = struct.pack("<I", len(body)) + body
    off = ed._append_field_data(payload)
    fi = root_map(ed.gff)["FirstName"][0]
    struct.pack_into("<I", ed.data, ed._rec_off(fi), off)
    refused(lambda: build_character(bytes(ed.data), "X"),
            "duplicate lang-0")
    refused(lambda: build_character(tpl, "   "),
            "whitespace-only first name")
    refused(lambda: build_character(tpl, "A" * 2000),
            "oversized first name")
    refused(lambda: build_character(tpl, "Ok", last_name=3),
            "non-string last name")
    refused(lambda: build_character(tpl, "Ok", tag="a\nb"),
            "control character in tag")

    # Class 5: wrong field type on a read path refuses
    # pre-edit (ClassLevel SHORT -> DWORD, same value).
    g = GFF(tpl)
    data = bytearray(tpl)
    si = class_si(g)
    for fi in g.struct_field_indices(si):
        ft, li, doo = g.fields[fi]
        if g.labels[li] == "ClassLevel":
            struct.pack_into(
                "<I", data, g.field_off + fi * 12, 4)
    refused(lambda: build_character(bytes(data), "X"),
            "ClassLevel wrong type")
    ed = Editor(wiz)
    # Int BYTE -> WORD via field record.
    g = GFF(wiz)
    data = bytearray(wiz)
    fi = root_map(g)["Int"][0]
    struct.pack_into("<I", data, g.field_off + fi * 12, 2)
    refused(lambda: build_wizard_rig(bytes(data)),
            "Int wrong type")

    # Class 6: append bounds/overflow refuse.
    ed = bb.Builder(tpl)
    ed.gff.field_data_count = len(tpl) + 10
    refused(lambda: ed._append_field_data(b"x"),
            "append past EOF")
    ed = bb.Builder(tpl)
    ed.gff.field_data_count = 0xFFFFFFFF
    ed.gff.field_data_off = 0
    refused(lambda: ed._append_field_data(b"xy"),
            "append overflow")
    refused(lambda: bb.Builder(tpl)._append_field_data(b""),
            "empty append")

    # Class 7: CLI option-like value, FIFO src, symlink
    # dst refuse; success line is scrubbed + stamped.
    tpl_path = os.path.join(
        HERE, "..", "fixtures", "bic", "legalplayer1.bic")
    with tempfile.TemporaryDirectory() as td:
        dst = os.path.join(td, "out.bic")
        check(bb.main(["bic_builder.py", tpl_path, dst,
                       "--first", "--wizard-rig"]) == 2,
              "option-like value refused")
        check(not os.path.exists(dst), "no output on refusal")
        fifo = os.path.join(td, "fifo.bic")
        os.mkfifo(fifo)
        check(bb.main(["bic_builder.py", fifo, dst,
                       "--first", "X"]) == 2,
              "FIFO template refused")
        link = os.path.join(td, "link.bic")
        os.symlink(os.path.join(td, "target.bic"), link)
        check(bb.main(["bic_builder.py", tpl_path, link,
                       "--first", "X"]) == 2,
              "symlink output refused")
        check(bb.main(["bic_builder.py", tpl_path, dst,
                       "--first", "Ok"]) == 0,
              "clean CLI build")
        check(os.path.exists(dst), "output written")
    check("\n" not in bb._scrub("a\nb\x1b[31m"),
          "scrub strips newline/ANSI")
    check(len(bb._scrub("x" * 500)) < 200, "scrub caps")

    # Class 8: sibling identity stamp is present and
    # names both modules with digests.
    check(bb.SIBLING_IDENTITY.startswith("gff_dump:"),
          "identity stamp gff_dump")
    check(",gff_edit:" in bb.SIBLING_IDENTITY,
          "identity stamp gff_edit")

    print("test_bic_builder_457: PASS (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
