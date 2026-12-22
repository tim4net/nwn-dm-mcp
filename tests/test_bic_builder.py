#!/usr/bin/env python3
"""bic_builder test: a fresh level-1 character built
from the legalplayer1 fixture - any-length first/last
names, class kept and class changed, XP and Gold
zeroed, item lists emptied, and the file's structure
(struct/field/label counts) unchanged, all read back
through the repo's unmodified GFF parser.

Audit-hardened (#534): every verdict goes through
check()/check_eq()/expect_raises() with an explicit
counter, so the verdict survives python3 -O (bare
asserts vanish there and the old PASS print was
unconditional). Readback helpers refuse duplicate
labels and pin field types; fixtures are pinned by
size/hash/header and exact sheet values; each build
pins its exact root-field diff, counts, determinism,
and tag/name/class boundary matrices; the wizard rig
pins fixture preconditions, the exact downgraded
sheet, and dead-rig boundaries; the CLI is witnessed
on success and failure with stdout/stderr pinned and
per-invocation destination state.

Run: python3 tests/test_bic_builder.py
"""
import contextlib
import hashlib
import io
import os
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from gff_dump import GFF, Dumper, SCALAR_FMT  # noqa: E402
from bic_builder import (  # noqa: E402
    build_character, build_wizard_rig, main as builder_main)
from gff_edit import Editor  # noqa: E402

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def guard(cond, label):
    """Structural guard inside a readback helper:
    raises explicitly (survives -O) without inflating
    the check count on every helper call."""
    if not cond:
        raise AssertionError(
            "readback guard failed: " + str(label))


def expect_raises(exc_type, message, fn, label):
    CHECKS[0] += 1
    try:
        fn()
    except exc_type as exc:
        if message not in str(exc):
            raise AssertionError(
                "check failed: %s\nmessage %r does not "
                "contain %r" % (label, str(exc), message))
        return
    except Exception as exc:
        raise AssertionError(
            "check failed: %s\nraised %s: %s, want %s"
            % (label, type(exc).__name__, exc,
               exc_type.__name__))
    raise AssertionError(
        "check failed: %s\naccepted, want %s refusal"
        % (label, exc_type.__name__))


# Expected GFF field types for the labels this test
# reads back: a same-label field re-typed under the
# readback must fail here, not read green (#534
# class 2).
EXPECTED_FTYPE = {
    "FirstName": 12, "LastName": 12, "Tag": 10,
    "Experience": 4, "Gold": 4, "ClassList": 15,
    "LvlStatList": 15, "ItemList": 15,
    "Equip_ItemList": 15, "SkillList": 15,
    "FeatList": 15, "Int": 0, "Con": 0, "Dex": 0,
    "Wis": 0, "Str": 0, "Cha": 0, "MaxHitPoints": 3,
    "CurrentHitPoints": 3, "HitPoints": 3,
    "PregameCurrent": 3, "BaseAttackBonus": 0,
    "FortSaveThrow": 1, "RefSaveThrow": 1,
    "WillSaveThrow": 1, "SkillPoints": 2,
    "FactionID": 2,
}


def root_fields(g):
    """Root label -> (ftype, data-or-offset), refusing
    duplicate labels instead of last-win collapsing
    them before any assertion sees them."""
    out = {}
    for fi in g.struct_field_indices(0):
        ftype, label_idx, doo = g.fields[fi]
        label = g.labels[label_idx]
        guard(label not in out,
              "duplicate root label %r" % label)
        out[label] = (ftype, doo)
    return out


def field_of(g, label):
    ftype, doo = root_fields(g)[label]
    guard(ftype == EXPECTED_FTYPE[label],
          "%s ftype %r, want %r"
          % (label, ftype, EXPECTED_FTYPE[label]))
    return ftype, doo


def locstring_of(g, label):
    _ftype, doo = field_of(g, label)
    return g.locstring_value(doo)


def name_of(g, label):
    """Exact name readback: strref cleared and the
    full substring list is the single lang-0 entry -
    no first-match masking of duplicates."""
    strref, subs = locstring_of(g, label)
    guard(strref == 0xFFFFFFFF,
          "%s strref %r" % (label, strref))
    guard(len(subs) == 1 and subs[0][0] == 0,
          "%s substrings %r" % (label, subs))
    return subs[0][1]


def tag_of(g):
    _ftype, doo = field_of(g, "Tag")
    return g.string_value(doo)


def scalar_of(g, label):
    ftype, doo = field_of(g, label)
    return g.scalar_value(ftype, doo)


def list_len_of(g, label):
    _ftype, doo = field_of(g, label)
    return len(g.list_struct_indices(doo))


def struct_entries(g, struct_idx):
    """Exact field census of one struct: label ->
    (ftype, scalar value / list length / raw offset),
    duplicate labels refused."""
    out = {}
    for fi in g.struct_field_indices(struct_idx):
        ft, li, d = g.fields[fi]
        label = g.labels[li]
        guard(label not in out,
              "duplicate struct label %r" % label)
        if ft in SCALAR_FMT:
            out[label] = (ft, g.scalar_value(ft, d))
        elif ft == 15:
            out[label] = (ft, len(g.list_struct_indices(d)))
        else:
            out[label] = (ft, d)
    return out


def class_entries(g):
    """Every ClassList entry, exact - not entry [0]
    subset-asserted (#534 class 5)."""
    _ftype, doo = field_of(g, "ClassList")
    return [struct_entries(g, si)
            for si in g.list_struct_indices(doo)]


def lvlstat_entries(g):
    _ftype, doo = field_of(g, "LvlStatList")
    return [struct_entries(g, si)
            for si in g.list_struct_indices(doo)]


def class_of(g):
    entries = class_entries(g)
    guard(len(entries) == 1,
          "ClassList entry count %d" % len(entries))
    guard(entries[0]["Class"][0] == 5,
          "Class ftype %r" % (entries[0]["Class"][0],))
    return entries[0]["Class"][1]


def ranks_of(g):
    _ftype, doo = field_of(g, "SkillList")
    ranks = []
    for si in g.list_struct_indices(doo):
        entry = struct_entries(g, si)
        guard(sorted(entry) == ["Rank"]
              and entry["Rank"][0] == 0,
              "SkillList entry %r" % (entry,))
        ranks.append(entry["Rank"][1])
    return ranks


def feats_of(g):
    _ftype, doo = field_of(g, "FeatList")
    return [struct_entries(g, si)
            for si in g.list_struct_indices(doo)]


def spell_entries(g, class_label):
    """Exact spell-entry structs of a ClassList[0]
    list field - every field of every entry, not
    just Spell collected into a last-win dict."""
    _ftype, doo = field_of(g, "ClassList")
    first = g.list_struct_indices(doo)[0]
    found = []
    for fi in g.struct_field_indices(first):
        ft, li, d = g.fields[fi]
        if g.labels[li] == class_label:
            guard(ft == 15,
                  "%s ftype %r" % (class_label, ft))
            found.append(d)
    guard(len(found) == 1,
          "%s field count in ClassList[0] is %d"
          % (class_label, len(found)))
    return [struct_entries(g, si)
            for si in g.list_struct_indices(found[0])]


def root_diff(g_before, g_after):
    """Exact root-field diff between two parses:
    label -> (before, after) for scalars, strings,
    locstrings, and list lengths; ftype changes and
    added/removed labels are reported too, so carried
    played state outside the asserted subset cannot
    pass unreported (#534 class 3)."""
    before = root_fields(g_before)
    after = root_fields(g_after)
    diff = {}
    for label in sorted(set(before) | set(after)):
        if label not in before or label not in after:
            diff[label] = ("present" if label in before
                           else "absent",
                           "present" if label in after
                           else "absent")
            continue
        ft0, doo0 = before[label]
        ft1, doo1 = after[label]
        if ft0 != ft1:
            diff[label] = (("ftype", ft0), ("ftype", ft1))
        elif ft0 in SCALAR_FMT:
            v0 = g_before.scalar_value(ft0, doo0)
            v1 = g_after.scalar_value(ft1, doo1)
            if v0 != v1:
                diff[label] = (v0, v1)
        elif ft0 == 15:
            l0 = len(g_before.list_struct_indices(doo0))
            l1 = len(g_after.list_struct_indices(doo1))
            if l0 != l1:
                diff[label] = (("listlen", l0),
                               ("listlen", l1))
        elif ft0 == 12:
            v0 = g_before.locstring_value(doo0)
            v1 = g_after.locstring_value(doo1)
            if v0 != v1:
                diff[label] = (v0, v1)
        elif ft0 == 10:
            v0 = g_before.string_value(doo0)
            v1 = g_after.string_value(doo1)
            if v0 != v1:
                diff[label] = (v0, v1)
        elif doo0 != doo1:
            diff[label] = (doo0, doo1)
    return diff


def counts_of(g):
    return (g.struct_count, g.field_count,
            g.label_count)


def check_dump(g, label):
    dump = Dumper(g).dump()
    check(isinstance(dump, str) and len(dump) > 0,
          label + " dump is non-empty text")
    check("Experience" in dump,
          label + " dump names Experience")


def load_fixture(name):
    with open(os.path.join(HERE, "..", "fixtures",
                           "bic", name), "rb") as fh:
        return fh.read()


def main():
    template = load_fixture("legalplayer1.bic")
    g0 = GFF(template)
    # Fixture identity pinned whole, not at six values:
    # size, hash, header, counts (#534 class 3).
    check_eq(len(template), 43020, "template size")
    check_eq(hashlib.sha256(template).hexdigest(),
             "84a605d7dc2fcd24dd882c3b48a0ab5f0f3c93c890"
             "f33dc02d1f1d7f4b369e4e", "template sha256")
    check_eq(template[:8], b"BIC V3.2",
             "template GFF header")
    check_eq(counts_of(g0), (230, 1549, 288),
             "template counts")
    # Hand-computed field-record offset: 56-byte GFF
    # header + 12 bytes per struct record. Mutation
    # legs below use this, not the parser under test
    # alone (#534 class 7).
    check_eq(g0.field_off, 56 + g0.struct_count * 12,
             "template field_off hand-computed")
    check_eq(name_of(g0, "FirstName"), "Legal1",
             "template FirstName")
    check_eq(name_of(g0, "LastName"), "",
             "template LastName")
    check_eq(tag_of(g0), "RGX_PC1", "template Tag")
    check_eq(scalar_of(g0, "Experience"), 3026,
             "template Experience")
    check_eq(scalar_of(g0, "Gold"), 1190,
             "template Gold")
    check_eq(class_of(g0), 3, "template class")
    check_eq(class_entries(g0),
             [{"Class": (5, 3), "ClassLevel": (3, 1)}],
             "template ClassList exact")
    check_eq(lvlstat_entries(g0),
             [{"LvlStatHitDie": (0, 8),
               "LvlStatClass": (0, 3),
               "EpicLevel": (0, 0),
               "SkillPoints": (2, 4),
               "SkillList": (15, 28),
               "FeatList": (15, 7)}],
             "template LvlStatList exact")
    # The played template carries gear: 15 inventory
    # items, 3 equipped.
    check_eq(list_len_of(g0, "ItemList"), 15,
             "template ItemList")
    check_eq(list_len_of(g0, "Equip_ItemList"), 3,
             "template Equip_ItemList")
    for label, want in (("Str", 14), ("Dex", 13),
                        ("Con", 13), ("Int", 10),
                        ("Wis", 16), ("Cha", 10),
                        ("MaxHitPoints", 10),
                        ("CurrentHitPoints", 8),
                        ("HitPoints", 8),
                        ("PregameCurrent", 10),
                        ("BaseAttackBonus", 0),
                        ("FortSaveThrow", 4),
                        ("RefSaveThrow", 2),
                        ("WillSaveThrow", 5),
                        ("SkillPoints", 4),
                        ("FactionID", 9)):
        check_eq(scalar_of(g0, label), want,
                 "template " + label)
    check_eq(ranks_of(g0),
             [4, 4] + [0] * 10 + [2] + [0] * 15,
             "template ranks exact")
    check_eq(feats_of(g0),
             [{"Feat": (2, 0)}, {"Feat": (2, 3)},
              {"Feat": (2, 4)}, {"Feat": (2, 32)},
              {"Feat": (2, 48)}, {"Feat": (2, 198)},
              {"Feat": (2, 199), "Uses": (0, 1)}],
             "template feats exact")

    # Any-length names (shorter AND longer than the
    # template's), class kept, XP zeroed.
    out = build_character(template, "Test", "Builder")
    g = GFF(out)
    check_eq(name_of(g, "FirstName"), "Test",
             "kept FirstName")
    check_eq(name_of(g, "LastName"), "Builder",
             "kept LastName")
    check_eq(scalar_of(g, "Experience"), 0,
             "kept Experience")
    # Played wealth must not carry into a fresh build:
    # the server refuses it (CharacterFail StrRef 9175).
    check_eq(scalar_of(g, "Gold"), 0, "kept Gold")
    # Neither may played gear: the server refuses an
    # uploaded item (CharacterFail StrRef 9174), so a
    # fresh build's item lists are empty.
    check_eq(list_len_of(g, "ItemList"), 0,
             "kept ItemList")
    check_eq(list_len_of(g, "Equip_ItemList"), 0,
             "kept Equip_ItemList")
    check_eq(class_of(g), 3, "kept class")
    check_eq(tag_of(g), "RGX_PC1",
             "kept Tag unchanged without tag argument")
    check_eq(counts_of(g), counts_of(g0),
             "kept counts unchanged")
    # Exact unchanged-fields diff: only the intended
    # resets move at root.
    check_eq(root_diff(g0, g), {
        "FirstName": ((0xFFFFFFFF, [(0, "Legal1")]),
                      (0xFFFFFFFF, [(0, "Test")])),
        "LastName": ((0xFFFFFFFF, [(0, "")]),
                     (0xFFFFFFFF, [(0, "Builder")])),
        "Gold": (1190, 0),
        "HitPoints": (8, 10),
        "CurrentHitPoints": (8, 10),
        "Experience": (3026, 0),
        "Equip_ItemList": (("listlen", 3),
                           ("listlen", 0)),
        "ItemList": (("listlen", 15), ("listlen", 0)),
    }, "kept build exact root diff")
    check_eq(ranks_of(g), ranks_of(g0),
             "kept ranks unchanged")
    check_eq(feats_of(g), feats_of(g0),
             "kept feats unchanged")
    check_dump(g, "kept build")
    # Determinism and idempotence: same inputs give
    # identical bytes; rebuilding from the output is
    # a clean fresh character again.
    check_eq(build_character(template, "Test", "Builder"),
             out, "kept build deterministic")
    rebuilt = GFF(build_character(out, "Test", "Builder"))
    check_eq(name_of(rebuilt, "FirstName"), "Test",
             "rebuilt FirstName")
    check_eq(scalar_of(rebuilt, "Experience"), 0,
             "rebuilt Experience")
    check_eq(scalar_of(rebuilt, "Gold"), 0,
             "rebuilt Gold")
    check_eq(list_len_of(rebuilt, "ItemList"), 0,
             "rebuilt ItemList")
    check_eq(class_of(rebuilt), 3, "rebuilt class")

    # Class set: ClassList and LvlStatList stay in
    # sync, exact entries, and the tag is read back
    # (#534 class 4: tag was passed once and never
    # asserted).
    out = build_character(template, "Scratch", "Build",
                          class_id=4, tag="RGX_TEST")
    g = GFF(out)
    check_eq(name_of(g, "FirstName"), "Scratch",
             "class-set FirstName")
    check_eq(name_of(g, "LastName"), "Build",
             "class-set LastName")
    check_eq(tag_of(g), "RGX_TEST", "class-set Tag")
    check_eq(class_of(g), 4, "class-set class")
    check_eq(class_entries(g),
             [{"Class": (5, 4), "ClassLevel": (3, 1)}],
             "class-set ClassList exact")
    check_eq(lvlstat_entries(g),
             [{"LvlStatHitDie": (0, 8),
               "LvlStatClass": (0, 4),
               "EpicLevel": (0, 0),
               "SkillPoints": (2, 4),
               "SkillList": (15, 28),
               "FeatList": (15, 7)}],
             "class-set LvlStatList exact")
    check_eq(scalar_of(g, "Experience"), 0,
             "class-set Experience")
    check_eq(scalar_of(g, "Gold"), 0, "class-set Gold")
    check_eq(list_len_of(g, "ItemList"), 0,
             "class-set ItemList")
    check_eq(list_len_of(g, "Equip_ItemList"), 0,
             "class-set Equip_ItemList")
    check_eq(counts_of(g), counts_of(g0),
             "class-set counts unchanged")
    check_dump(g, "class-set build")
    check_eq(build_character(template, "Scratch",
                             "Build", class_id=4,
                             tag="RGX_TEST"),
             out, "class-set build deterministic")

    # Name/tag boundary matrix (#534 class 4): empty
    # last name and empty tag are legal and read back
    # exact; None/non-string, whitespace-only first
    # name, control/NUL/DEL, and overlong values are
    # refused with pinned messages; non-ASCII and
    # exact byte-limit names succeed.
    g = GFF(build_character(template, "Solo", "",
                            tag=""))
    check_eq(name_of(g, "LastName"), "",
             "empty LastName readback")
    check_eq(tag_of(g), "", "empty Tag readback")
    g = GFF(build_character(
        template, "Ren\u00e9e", "Ch\u00eane"))
    check_eq(name_of(g, "FirstName"), "Ren\u00e9e",
             "non-ASCII FirstName readback")
    check_eq(name_of(g, "LastName"), "Ch\u00eane",
             "non-ASCII LastName readback")
    g = GFF(build_character(template, "A" * 1024))
    check_eq(name_of(g, "FirstName"), "A" * 1024,
             "1024-byte FirstName readback")
    g = GFF(build_character(template, "\u00e9" * 512))
    check_eq(name_of(g, "FirstName"), "\u00e9" * 512,
             "1024-byte UTF-8 FirstName readback")
    g = GFF(build_character(template, "X",
                            tag="T" * 256))
    check_eq(tag_of(g), "T" * 256,
             "256-byte Tag readback")
    expect_raises(
        TypeError, "last name must be a string, got None",
        lambda: build_character(template, "X", None),
        "None last name refused")
    expect_raises(
        TypeError, "last name must be a string, got 5",
        lambda: build_character(template, "X", 5),
        "int last name refused")
    expect_raises(
        ValueError, "first name must be non-empty",
        lambda: build_character(template, "   "),
        "whitespace-only first name refused")
    for bad, what in (("A\x01B", "control"),
                      ("A\x00B", "NUL"),
                      ("A\x7fB", "DEL")):
        expect_raises(
            ValueError,
            "first name carries control characters",
            lambda bad=bad: build_character(template,
                                            bad),
            what + " in first name refused")
    expect_raises(
        ValueError, "first name exceeds 1024 bytes",
        lambda: build_character(template, "A" * 1025),
        "1025-byte first name refused")
    expect_raises(
        ValueError, "first name exceeds 1024 bytes",
        lambda: build_character(template,
                                "\u00e9" * 513),
        "1026-byte UTF-8 first name refused")
    expect_raises(
        TypeError, "tag must be a string, got 5",
        lambda: build_character(template, "X", tag=5),
        "int tag refused")
    expect_raises(
        ValueError, "tag carries control characters",
        lambda: build_character(template, "X",
                                tag="A\nB"),
        "control in tag refused")
    expect_raises(
        ValueError, "tag exceeds 256 bytes",
        lambda: build_character(template, "X",
                                tag="T" * 257),
        "257-byte tag refused")

    # Class boundary matrix (#534 class 5): 0 and 255
    # are writable and read back exact in both lists;
    # 256, string, and float ids are refused pinned.
    for cid in (0, 255):
        g = GFF(build_character(template, "X",
                                class_id=cid))
        check_eq(class_entries(g),
                 [{"Class": (5, cid),
                   "ClassLevel": (3, 1)}],
                 "class %d ClassList exact" % cid)
        check_eq(lvlstat_entries(g)[0]["LvlStatClass"],
                 (0, cid),
                 "class %d LvlStatClass exact" % cid)
    for cid in (256, "4", 4.0):
        expect_raises(
            ValueError,
            "class id must be an int in 0..255, got %r"
            % (cid,),
            lambda cid=cid: build_character(
                template, "X", class_id=cid),
            "class %r refused" % (cid,))

    # Wizard rig (#114): downgrade the genuine
    # Wizard-2 sheet to a fresh Wizard 1. The level-1
    # record is the truth: KnownList1 head, ranks,
    # feats. Fixture preconditions pinned first, so
    # fixture drift is not silent (#534 class 6).
    wiz_template = load_fixture(
        "glimmer-20261207-0011.bic")
    gw0 = GFF(wiz_template)
    check_eq(len(wiz_template), 49831,
             "wizard template size")
    check_eq(hashlib.sha256(wiz_template).hexdigest(),
             "640cb04bad09321a3287f5ccec0fe8b3584633eed"
             "c507d99229ca64a4257c6ca",
             "wizard template sha256")
    check_eq(wiz_template[:8], b"BIC V3.2",
             "wizard template GFF header")
    check_eq(counts_of(gw0), (348, 1733, 299),
             "wizard template counts")
    check_eq(gw0.field_off, 56 + gw0.struct_count * 12,
             "wizard field_off hand-computed")
    check_eq(name_of(gw0, "FirstName"), "Glimmer",
             "wizard template FirstName")
    check_eq(name_of(gw0, "LastName"), "Beausoleil",
             "wizard template LastName")
    check_eq(tag_of(gw0), "RGX_LUEUR",
             "wizard template Tag")
    check_eq(scalar_of(gw0, "Experience"), 3001,
             "wizard template Experience")
    check_eq(scalar_of(gw0, "Gold"), 1300,
             "wizard template Gold")
    check_eq(class_entries(gw0),
             [{"Class": (5, 10), "ClassLevel": (3, 2),
               "School": (0, 0), "KnownList0": (15, 7),
               "KnownList1": (15, 8),
               "MemorizedList0": (15, 3),
               "MemorizedList1": (15, 1)}],
             "wizard template ClassList exact")
    check_eq([e["LvlStatClass"]
              for e in lvlstat_entries(gw0)],
             [(0, 10), (0, 10)],
             "wizard template LvlStat classes")
    check_eq(list_len_of(gw0, "LvlStatList"), 2,
             "wizard template LvlStatList length")
    for label, want in (("Str", 10), ("Dex", 13),
                        ("Con", 12), ("Int", 16),
                        ("Wis", 11), ("Cha", 14),
                        ("MaxHitPoints", 10),
                        ("CurrentHitPoints", 9),
                        ("BaseAttackBonus", 1),
                        ("FortSaveThrow", 1),
                        ("RefSaveThrow", 1),
                        ("WillSaveThrow", 3),
                        ("SkillPoints", 3),
                        ("FactionID", 23)):
        check_eq(scalar_of(gw0, label), want,
                 "wizard template " + label)
    check_eq(list_len_of(gw0, "ItemList"), 12,
             "wizard template ItemList")
    check_eq(list_len_of(gw0, "Equip_ItemList"), 3,
             "wizard template Equip_ItemList")

    out = build_wizard_rig(wiz_template)
    g = GFF(out)
    check_eq(name_of(g, "FirstName"), "Rig",
             "wizard FirstName")
    check_eq(name_of(g, "LastName"), "Wizard",
             "wizard LastName")
    check_eq(tag_of(g), "RGX_WIZ1", "wizard Tag")
    check_eq(scalar_of(g, "Experience"), 0,
             "wizard Experience")
    check_eq(scalar_of(g, "Gold"), 0, "wizard Gold")
    # Exact downgraded sheet: abilities carried,
    # HP/BAB/saves at absolute level-1 values,
    # SkillPoints rewound to the level-1 grant.
    for label, want in (("Str", 10), ("Dex", 13),
                        ("Con", 12), ("Int", 16),
                        ("Wis", 11), ("Cha", 14),
                        ("MaxHitPoints", 5),
                        ("CurrentHitPoints", 5),
                        ("HitPoints", 5),
                        ("PregameCurrent", 5),
                        ("BaseAttackBonus", 0),
                        ("FortSaveThrow", 1),
                        ("RefSaveThrow", 1),
                        ("WillSaveThrow", 2),
                        ("SkillPoints", 0),
                        ("FactionID", 9)):
        check_eq(scalar_of(g, label), want,
                 "wizard " + label)
    check_eq(list_len_of(g, "ItemList"), 0,
             "wizard ItemList")
    check_eq(list_len_of(g, "Equip_ItemList"), 0,
             "wizard Equip_ItemList")
    check_eq(list_len_of(g, "LvlStatList"), 1,
             "wizard LvlStatList length")
    check_eq(class_of(g), 10, "wizard class")
    check_eq(class_entries(g),
             [{"Class": (5, 10), "ClassLevel": (3, 1),
               "School": (0, 0), "KnownList0": (15, 7),
               "KnownList1": (15, 6),
               "MemorizedList0": (15, 0),
               "MemorizedList1": (15, 0)}],
             "wizard ClassList exact")
    check_eq(lvlstat_entries(g),
             [{"LvlStatHitDie": (0, 4),
               "LvlStatClass": (0, 10),
               "EpicLevel": (0, 0),
               "KnownList0": (15, 7),
               "KnownList1": (15, 6),
               "SkillPoints": (2, 0),
               "SkillList": (15, 39),
               "FeatList": (15, 5)}],
             "wizard LvlStatList exact")
    # ClassList[0] spell lists exact per entry: six
    # level-1 known with Magic Missile 107, seven
    # cantrips, nothing memorized.
    check_eq(spell_entries(g, "KnownList1"),
             [{"Spell": (2, s)} for s in
              (102, 24, 107, 86, 165, 16)],
             "wizard KnownList1 exact")
    check_eq(spell_entries(g, "KnownList0"),
             [{"Spell": (2, s)} for s in
              (424, 37, 439, 416, 100, 144, 151)],
             "wizard KnownList0 exact")
    check_eq(spell_entries(g, "MemorizedList0"), [],
             "wizard MemorizedList0 empty")
    check_eq(spell_entries(g, "MemorizedList1"), [],
             "wizard MemorizedList1 empty")
    # Root ranks rewound to the level-1 record exact;
    # feats carried exact.
    check_eq(ranks_of(g),
             [0, 4, 0, 0, 0, 0, 0, 4, 0, 0, 0, 0, 2, 0,
              2, 0, 4] + [0] * 22,
             "wizard ranks exact")
    check_eq(feats_of(g),
             [{"Feat": (2, 51)}, {"Feat": (2, 170)},
              {"Feat": (2, 180)},
              {"Feat": (2, 303), "Uses": (0, 1)},
              {"Feat": (2, 945)}],
             "wizard feats exact")
    check_eq(counts_of(g), counts_of(gw0),
             "wizard counts unchanged")
    check_eq(root_diff(gw0, g), {
        "FirstName": ((0xFFFFFFFF, [(0, "Glimmer")]),
                      (0xFFFFFFFF, [(0, "Rig")])),
        "LastName": ((0xFFFFFFFF, [(0, "Beausoleil")]),
                     (0xFFFFFFFF, [(0, "Wizard")])),
        "Tag": ("RGX_LUEUR", "RGX_WIZ1"),
        "Gold": (1300, 0),
        "BaseAttackBonus": (1, 0),
        "WillSaveThrow": (3, 2),
        "HitPoints": (9, 5),
        "CurrentHitPoints": (9, 5),
        "MaxHitPoints": (10, 5),
        "PregameCurrent": (10, 5),
        "Experience": (3001, 0),
        "FactionID": (23, 9),
        "LvlStatList": (("listlen", 2), ("listlen", 1)),
        "SkillPoints": (3, 0),
        "Equip_ItemList": (("listlen", 3),
                           ("listlen", 0)),
        "ItemList": (("listlen", 12), ("listlen", 0)),
    }, "wizard build exact root diff")
    check_dump(g, "wizard build")
    check_eq(build_wizard_rig(wiz_template), out,
             "wizard build deterministic")
    # Custom name/tag path and tag=None keeping the
    # template tag, read back exact.
    g = GFF(build_wizard_rig(wiz_template,
                             first_name="Custom",
                             last_name="", tag="T1"))
    check_eq(name_of(g, "FirstName"), "Custom",
             "wizard custom FirstName")
    check_eq(name_of(g, "LastName"), "",
             "wizard custom empty LastName")
    check_eq(tag_of(g), "T1", "wizard custom Tag")
    g = GFF(build_wizard_rig(wiz_template, tag=None))
    check_eq(tag_of(g), "RGX_LUEUR",
             "wizard tag=None keeps template Tag")
    expect_raises(
        TypeError, "last name must be a string, got None",
        lambda: build_wizard_rig(wiz_template,
                                 last_name=None),
        "wizard None last name refused")
    # A non-wizard template is refused, not patched,
    # message pinned; the wizard sheet as a plain
    # template is refused for its two level records.
    expect_raises(
        ValueError, "template is not a Wizard",
        lambda: build_wizard_rig(template),
        "druid template refused as wizard rig")
    expect_raises(
        ValueError,
        "template must be single-class level 1",
        lambda: build_character(wiz_template, "X"),
        "wizard sheet refused as plain template")
    expect_raises(
        ValueError, "template must be bytes",
        lambda: build_character("nope", "X"),
        "string template refused")
    expect_raises(
        ValueError, "template must be bytes",
        lambda: build_character(None, "X"),
        "None template refused")

    # --- audit regressions (2026-12-18), messages
    # pinned (#534 class 5) ---
    # A nameless fresh character and a nonsense class
    # id are refused, not written: empty/None first
    # name, negative / fractional / bool / oversized
    # class (LvlStatClass is a BYTE, so >255 used to
    # die as a cryptic struct.error halfway through
    # the edit).
    expect_raises(
        ValueError, "first name must be non-empty, got ''",
        lambda: build_character(template, ""),
        "empty first name refused")
    expect_raises(
        TypeError, "first name must be a string, got None",
        lambda: build_character(template, None),
        "None first name refused")
    for cid in (-5, 4.9, True, 99999):
        expect_raises(
            ValueError,
            "class id must be an int in 0..255, got %r"
            % (cid,),
            lambda cid=cid: build_character(
                template, "X", class_id=cid),
            "class %r refused" % (cid,))
    expect_raises(
        ValueError, "first name must be non-empty, got ''",
        lambda: build_wizard_rig(wiz_template,
                                 first_name=""),
        "wizard empty first name refused")

    # Duplicate root labels (#534 class 7): a second
    # copy of a guarded label - before or after the
    # genuine field, type-mismatched or not - is
    # refused pinned, for each guarded label. Field
    # records are located by hand-computed offset
    # (56 + struct_count*12 + fi*12, label index at
    # +4), cross-checked against the parser.
    field_off = 56 + g0.struct_count * 12
    root_index = {}
    for fi in g0.struct_field_indices(0):
        ft, li, doo = g0.fields[fi]
        root_index[g0.labels[li]] = (fi, ft, doo, li)
    cand = next(fi for lab, (fi, ft, doo, li)
                in root_index.items()
                if ft == 4 and lab not in ("Experience",
                                           "Gold"))
    data = bytearray(template)
    struct.pack_into("<I", data,
                     field_off + cand * 12 + 4,
                     root_index["Experience"][3])
    struct.pack_into("<I", data,
                     field_off + cand * 12 + 8, 7777)
    expect_raises(
        ValueError,
        "template root has duplicate 'Experience' "
        "fields",
        lambda: build_character(bytes(data), "X"),
        "duplicate Experience before genuine refused")
    # Duplicate after the genuine field: MovementRate
    # sits after Experience in the root struct.
    check(root_index["MovementRate"][0]
          > root_index["Experience"][0],
          "MovementRate after Experience in root")
    data = bytearray(template)
    struct.pack_into(
        "<I", data,
        field_off + root_index["MovementRate"][0] * 12 + 4,
        root_index["Experience"][3])
    struct.pack_into(
        "<I", data,
        field_off + root_index["MovementRate"][0] * 12 + 8,
        7777)
    expect_raises(
        ValueError,
        "template root has duplicate 'Experience' "
        "fields",
        lambda: build_character(bytes(data), "X"),
        "duplicate Experience after genuine refused")
    # Type-mismatched duplicates of the other guarded
    # labels: DataMigration (ftype 5) relabeled.
    for target in ("Gold", "FirstName", "ClassList"):
        data = bytearray(template)
        struct.pack_into(
            "<I", data,
            field_off + root_index["DataMigration"][0]
            * 12 + 4,
            g0.labels.index(target))
        expect_raises(
            ValueError,
            "template root has duplicate %r fields"
            % target,
            lambda data=data: build_character(
                bytes(data), "X"),
            "duplicate %s refused" % target)

    # A name with a live TLK strref: keeping the
    # strref makes the game show the TLK string, not
    # the new name, while lang-0 readback verifies.
    # The rename must clear the strref to -1 - for
    # LastName as well as FirstName (#534 class 7).
    for label, strref in (("FirstName", 12345),
                          ("LastName", 54321)):
        data = bytearray(template)
        _fi, _ft, doo, _li = root_index[label]
        struct.pack_into("<I", data,
                         g0.field_data_off + doo + 4,
                         strref)
        g = GFF(build_character(bytes(data), "NewName",
                                "NewLast"))
        check_eq(locstring_of(g, "FirstName"),
                 (0xFFFFFFFF, [(0, "NewName")]),
                 label + " strref leg FirstName exact")
        check_eq(locstring_of(g, "LastName"),
                 (0xFFFFFFFF, [(0, "NewLast")]),
                 label + " strref leg LastName exact")

    # Wizard rig dead-rig boundaries (#534 class 6):
    # Con 5/4 land level-1 HP at exactly 1 and build;
    # Con 3 lands at 0 and is refused pinned. Will
    # must be the genuine Wizard-2 value 3: 2 (the
    # level-1 value), 4, and 0 are all refused pinned.
    for con in (5, 4):
        ed = Editor(wiz_template)
        ed.set_scalar("Con", con)
        g = GFF(build_wizard_rig(bytes(ed.data)))
        check_eq(scalar_of(g, "MaxHitPoints"), 1,
                 "wizard Con %d HP exactly 1" % con)
        check_eq(scalar_of(g, "CurrentHitPoints"), 1,
                 "wizard Con %d current HP 1" % con)
    for con in (3, 1):
        ed = Editor(wiz_template)
        ed.set_scalar("Con", con)
        expect_raises(
            ValueError, "refusing to build a dead rig",
            lambda ed=ed: build_wizard_rig(
                bytes(ed.data)),
            "wizard Con %d refused" % con)
    for will in (0, 2, 4):
        ed = Editor(wiz_template)
        ed.set_scalar("WillSaveThrow", will)
        expect_raises(
            ValueError,
            "template WillSaveThrow %d is not the "
            "genuine Wizard-2 value 3" % will,
            lambda ed=ed: build_wizard_rig(
                bytes(ed.data)),
            "wizard Will %d refused" % will)

    # Wizard rig with no MemorizedList fields at all
    # is already unmemorized, not a KeyError crash.
    # The mutation relabels those class-struct fields
    # to FirstName/LastName; the output class struct
    # carries exactly those labels, no MemorizedList
    # labels, known lists intact (#534 class 6).
    gw = GFF(wiz_template)
    rootw = root_fields(gw)
    first = gw.list_struct_indices(rootw["ClassList"][1])[0]
    wiz_field_off = 56 + gw.struct_count * 12
    data = bytearray(wiz_template)
    spare = [gw.labels.index("FirstName"),
             gw.labels.index("LastName")]
    for fi in gw.struct_field_indices(first):
        ft, li, doo = gw.fields[fi]
        if gw.labels[li] in ("MemorizedList0",
                             "MemorizedList1"):
            struct.pack_into(
                "<I", data, wiz_field_off + fi * 12 + 4,
                spare.pop())
    g = GFF(build_wizard_rig(bytes(data)))
    check_eq(name_of(g, "FirstName"), "Rig",
             "memorized-relabel FirstName")
    check_eq(tag_of(g), "RGX_WIZ1",
             "memorized-relabel Tag")
    _ftype, doo = field_of(g, "ClassList")
    class_first = g.list_struct_indices(doo)[0]
    check_eq([g.labels[g.fields[fi][1]]
              for fi in g.struct_field_indices(
                  class_first)],
             ["Class", "ClassLevel", "School",
              "KnownList0", "KnownList1", "LastName",
              "FirstName"],
             "memorized-relabel class labels exact")
    check_eq(spell_entries(g, "KnownList1"),
             [{"Spell": (2, s)} for s in
              (102, 24, 107, 86, 165, 16)],
             "memorized-relabel KnownList1 exact")

    # CLI (#534 class 8): success legs plain and
    # --wizard-rig with output read back through the
    # same assertions, stdout shape pinned, stderr
    # empty; failure legs pin return code AND stderr
    # per invocation, with destination absence checked
    # per invocation, not once at the end.
    tpl = os.path.join(HERE, "..", "fixtures", "bic",
                       "legalplayer1.bic")
    wiz_tpl = os.path.join(HERE, "..", "fixtures",
                           "bic",
                           "glimmer-20261207-0011.bic")

    def run_cli(args):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            rc = builder_main(args)
        return rc, stdout.getvalue(), stderr.getvalue()

    with tempfile.TemporaryDirectory() as td:
        dst = os.path.join(td, "out.bic")
        rc, stdout, stderr = run_cli(
            ["bic_builder.py", tpl, dst, "--first",
             "Cli", "--last", "Test", "--class", "4",
             "--tag", "RGX_CLI"])
        check_eq(rc, 0, "CLI plain success rc")
        check_eq(stderr, "", "CLI plain success stderr")
        check(re.match(
            r"^wrote %s \(\d+ bytes\) from %s: Cli Test, "
            r"class 4, XP 0 siblings=gff_dump:[0-9a-f]"
            r"{12},gff_edit:[0-9a-f]{12}\n$"
            % (re.escape(dst), re.escape(tpl)), stdout)
            is not None,
            "CLI plain success stdout shape: %r" % stdout)
        with open(dst, "rb") as fh:
            written = fh.read()
        check_eq(len(written),
                 int(re.search(r"\((\d+) bytes\)",
                               stdout).group(1)),
                 "CLI plain stdout byte count = dst size")
        g = GFF(written)
        check_eq(name_of(g, "FirstName"), "Cli",
                 "CLI plain FirstName")
        check_eq(name_of(g, "LastName"), "Test",
                 "CLI plain LastName")
        check_eq(tag_of(g), "RGX_CLI", "CLI plain Tag")
        check_eq(class_of(g), 4, "CLI plain class")
        check_eq(scalar_of(g, "Experience"), 0,
                 "CLI plain Experience")
        check_eq(scalar_of(g, "Gold"), 0,
                 "CLI plain Gold")
        check_eq(list_len_of(g, "ItemList"), 0,
                 "CLI plain ItemList")

        wiz_dst = os.path.join(td, "wiz.bic")
        rc, stdout, stderr = run_cli(
            ["bic_builder.py", wiz_tpl, wiz_dst,
             "--wizard-rig"])
        check_eq(rc, 0, "CLI wizard success rc")
        check_eq(stderr, "", "CLI wizard success stderr")
        check(re.match(
            r"^wrote %s \(\d+ bytes\) from %s: wizard "
            r"rig, Wizard 1, XP 0 siblings=gff_dump:"
            r"[0-9a-f]{12},gff_edit:[0-9a-f]{12}\n$"
            % (re.escape(wiz_dst), re.escape(wiz_tpl)),
            stdout) is not None,
            "CLI wizard stdout shape: %r" % stdout)
        with open(wiz_dst, "rb") as fh:
            g = GFF(fh.read())
        check_eq(name_of(g, "FirstName"), "Rig",
                 "CLI wizard FirstName")
        check_eq(tag_of(g), "RGX_WIZ1", "CLI wizard Tag")
        check_eq(class_of(g), 10, "CLI wizard class")
        check_eq(spell_entries(g, "KnownList1"),
                 [{"Spell": (2, s)} for s in
                  (102, 24, 107, 86, 165, 16)],
                 "CLI wizard KnownList1 exact")

        # Overwriting an existing regular destination
        # is a success and replaces the content.
        rc, _stdout, stderr = run_cli(
            ["bic_builder.py", tpl, dst, "--first",
             "Again"])
        check_eq(rc, 0, "CLI overwrite rc")
        check_eq(stderr, "", "CLI overwrite stderr")
        with open(dst, "rb") as fh:
            g = GFF(fh.read())
        check_eq(name_of(g, "FirstName"), "Again",
                 "CLI overwrite FirstName")

        # Failure legs: missing option value, bad
        # --class, missing template, --class beside
        # --wizard-rig, duplicate options, writing over
        # the template, empty first name, unknown
        # option, extra positional, --opt=value form,
        # missing --first, option-looking value,
        # destination a directory, missing parent dir.
        # Each pins rc + stderr and leaves no dst.
        failures = [
            (["--first"], 2,
             "option '--first' needs a value\n"),
            (["--first", "X", "--class", "abc"], 2,
             "--class must be an int in 0..255, "
             "got abc\n"),
            (["--first", "X", "--bogus"], 2,
             "unknown option --bogus\n"),
            (["extra", "--first", "X"], 2,
             "unknown option extra\n"),
            (["--first=X"], 2,
             "unknown option --first=X\n"),
            ([], 2, "--first is required\n"),
            (["--first", "--last"], 2,
             "option '--first' value --last looks "
             "like an option; refusing\n"),
            (["--first", "A", "--first", "B"], 2,
             "duplicate option '--first'\n"),
            (["--first", ""], 1,
             "bic_builder: first name must be "
             "non-empty, got ''\n"),
        ]
        for i, (opts, want_rc, want_stderr) in \
                enumerate(failures):
            fail_dst = os.path.join(td, "fail%d.bic" % i)
            rc, stdout, stderr = run_cli(
                ["bic_builder.py", tpl, fail_dst] + opts)
            check_eq(rc, want_rc,
                     "CLI failure %r rc" % (opts,))
            check_eq(stdout, "",
                     "CLI failure %r stdout" % (opts,))
            check_eq(stderr, want_stderr,
                     "CLI failure %r stderr" % (opts,))
            check(not os.path.exists(fail_dst),
                  "CLI failure %r leaves no dst" % (opts,))

        fail_dst = os.path.join(td, "fail-wiz.bic")
        rc, stdout, stderr = run_cli(
            ["bic_builder.py", wiz_tpl, fail_dst,
             "--wizard-rig", "--class", "4"])
        check_eq(rc, 2, "CLI class+wizard rc")
        check_eq(stderr,
                 "--class does not apply to "
                 "--wizard-rig\n",
                 "CLI class+wizard stderr")
        check(not os.path.exists(fail_dst),
              "CLI class+wizard leaves no dst")

        fail_dst = os.path.join(td, "fail-missing.bic")
        rc, stdout, stderr = run_cli(
            ["bic_builder.py",
             os.path.join(td, "nope.bic"), fail_dst,
             "--first", "X"])
        check_eq(rc, 1, "CLI missing template rc")
        check(stderr.startswith(
            "bic_builder: [Errno 2] No such file or "
            "directory: ") and "nope.bic" in stderr,
            "CLI missing template stderr: %r" % stderr)
        check(not os.path.exists(fail_dst),
              "CLI missing template leaves no dst")

        rc, stdout, stderr = run_cli(
            ["bic_builder.py", tpl, tpl, "--first", "X"])
        check_eq(rc, 2, "CLI overwrite template rc")
        check_eq(stderr,
                 "output must not overwrite the "
                 "template %s\n" % tpl,
                 "CLI overwrite template stderr")

        rc, stdout, stderr = run_cli(
            ["bic_builder.py", tpl, td, "--first", "X"])
        check_eq(rc, 2, "CLI dst-is-dir rc")
        check_eq(stderr,
                 "output %s is not a regular file\n" % td,
                 "CLI dst-is-dir stderr")

        fail_dst = os.path.join(td, "no", "x.bic")
        rc, stdout, stderr = run_cli(
            ["bic_builder.py", tpl, fail_dst,
             "--first", "X"])
        check_eq(rc, 1, "CLI missing parent rc")
        check(stderr.startswith(
            "bic_builder: [Errno 2] No such file or "
            "directory: ") and "x.bic" in stderr,
            "CLI missing parent stderr: %r" % stderr)
        check(not os.path.exists(fail_dst),
              "CLI missing parent leaves no dst")

        rc, stdout, stderr = run_cli(["bic_builder.py"])
        check_eq(rc, 2, "CLI too-few-args rc")
        check_eq(stdout, "", "CLI too-few-args stdout")
        check(stderr.startswith(
            "Build a fresh level-1 character .bic"),
            "CLI too-few-args stderr is usage")

    print("test_bic_builder: PASS (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
