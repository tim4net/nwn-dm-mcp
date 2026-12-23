#!/usr/bin/env python3
"""Save/export witness surface (#280, Batch 0 desk pin; audit #561).

Desk verdict: no mid-session export verb exists; the
supported contract is logout-only persistence via
player_disconnect, and the owed flip evidence is a
vault .bic diff (docs/save-export-logout-last.md).
That diff was not executable from the dump surface:
tools/gff_dump.py rendered every List as count plus
element field NAMES only, so the three checklist
families were invisible or ambiguous in a diff --
ItemList/Equip_ItemList showed no Tag, TemplateResRef
or StackSize (a stack-size-only mutation changed
nothing in the dump at all), and ClassList nested
MemorizedListN/KnownListN Spell and Ready values
never rendered. Location scalars (AreaId, X/Y/Z
position, orientation, NWNX_POS) already rendered.

These pins keep every checklist value in the dump,
while nested Struct contents (item VarTable, which
carries owner stamps) stay label-only per the
docs/bic-dumps/DIFF-NOTES.md hygiene rule.

Fixtures are shipped vault files: legalplayer1.bic
(15 carried items, 3 equipped) and
glimmer-20261207-0011.bic (wizard, MemorizedList1
holds Spell 24 Ready 1). Fixture size and sha256 are
pinned, so a swapped fixture carrying the same
substrings cannot pass.

Audit #561 hardening: counted check() verdict that
survives -O (no bare assert carries a verdict);
per-item bound (Tag, TemplateResRef, StackSize,
VarTable count) tuples in order, carried and
equipped separated, for both fixtures; full location
scalar set for both fixtures plus a synthetic
zero/negative-coordinate leg; exact VarTable count
rendering with every occurrence shape-checked on
both fixtures; class-bound memorized/known entries
with exact contents and counts; in-memory mutated
fixture legs (stack-size-only, Ready 1->0, drop,
location) asserting the dump delta names exactly
the mutated entry; repeat-dump determinism;
truncated/corrupt refusal and synthetic empty-list,
no-VarTable-item and no-memorized-class legs.

Residuals pinned, not endorsed: neither shipped
fixture contains a Ready=0 entry (the Ready=0 leg
is a mutated copy, not a shipped state); the drop
leg edits the list count in memory, it is not a
real logout save; pickup (count 15->16 with a new
struct) is not synthesized, only the drop direction
and exact carried/equipped tuples are witnessed.

Run: python3 tests/test_save_export_witness_surface.py
(plain and -O must report the identical check count)
"""
import hashlib
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gff_dump import GFF, Dumper  # noqa: E402

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check %d failed: %s" % (CHECKS[0], msg))


FIXTURES = {
    "legalplayer1.bic": (
        43020,
        "84a605d7dc2fcd24dd882c3b48a0ab5f0f3c93c890f33dc02d1f1d7f4b369e4e"),
    "glimmer-20261207-0011.bic": (
        49831,
        "640cb04bad09321a3287f5ccec0fe8b3584633eedc507d99229ca64a4257c6ca"),
}

# Bound per-item tuples in dump order:
# (Tag, TemplateResRef, StackSize, VarTable count).
LEGAL_EQUIP = [
    ("tgwvol01_315", "tgwvol01_315", 1, 2),
    ("largeshield010", "largeshield020", 1, 2),
    ("x3_it_pchide", "x3_it_pchide", 1, 2),
]
LEGAL_CARRIED = [
    ("NW_WBLMS001", "wblms003", 1, 2),
    ("NW_ARHE001", "nw_arhe001", 1, 2),
    ("dmfi_playerbook", "dmfi_playerbook", 1, 2),
    ("BloodstainedNote", "bloodstainednote", 1, 2),
    ("SubdualModeTog", "subdualmodetog", 1, 2),
    ("plns_toggle0", "plns_toggle0", 1, 2),
    ("habd_bandages", "habd_bandages", 1, 2),
    ("dmfi_pc_follow", "dmfi_pc_follow", 1, 2),
    ("dmfi_pc_dicebag", "dmfi_pc_dicebag", 1, 2),
    ("dmfi_pc_emote", "dmfi_pc_emote", 1, 2),
    ("NW_IT_TORCH001", "nw_it_torch001", 1, 2),
    ("NW_IT_MPOTION001", "nw_it_mpotion001", 3, 1),
    ("hlslang_8", "hlslang_8", 1, 2),
    ("tgwvol01_211", "tgwvol01_211", 1, 2),
    ("tgwvol01_141", "tgwvol01_141", 1, 2),
]
WIZ_EQUIP = [
    ("tgwvol01_387", "tgwvol01_387", 1, 4),
    ("NW_WBLCL001", "nw_wblcl001", 1, 4),
    ("base_prc_skin", "base_prc_skin", 1, 13),
]
WIZ_CARRIED = [
    ("tgwvol01_361", "tgwvol01_361", 1, 4),
    ("tgwvol01_204", "tgwvol01_204", 1, 4),
    ("NW_IT_MPOTION001", "nw_it_mpotion001", 3, 3),
    ("NW_IT_TORCH001", "nw_it_torch001", 1, 4),
    ("dmfi_pc_emote", "dmfi_pc_emote", 1, 4),
    ("dmfi_pc_dicebag", "dmfi_pc_dicebag", 1, 4),
    ("dmfi_pc_follow", "dmfi_pc_follow", 1, 4),
    ("habd_bandages", "habd_bandages", 1, 4),
    ("plns_toggle0", "plns_toggle0", 1, 4),
    ("SubdualModeTog", "subdualmodetog", 1, 4),
    ("BloodstainedNote", "bloodstainednote", 1, 4),
    ("dmfi_playerbook", "dmfi_playerbook", 1, 4),
]

LEGAL_LOCATION = [
    "AreaId [DWORD] = 6533",
    "XPosition [FLOAT] = 37.80575942993164 bits=0x42173919",
    "YPosition [FLOAT] = 13.22100830078125 bits=0x41538940",
    "ZPosition [FLOAT] = 0.0 bits=0x00000000",
    "XOrientation [FLOAT] = 0.9785776734352112 bits=0x3f7a8411",
    "YOrientation [FLOAT] = -0.20587769150733948 bits=0xbe52d19a",
    "ZOrientation [FLOAT] = 0.0 bits=0x00000000",
    "NWNX_POS [CExoString] = ''",
]
WIZ_LOCATION = [
    "AreaId [DWORD] = 6535",
    "XPosition [FLOAT] = 40.71809768676758 bits=0x4222df55",
    "YPosition [FLOAT] = 17.005706787109375 bits=0x41880bb0",
    "ZPosition [FLOAT] = 0.0 bits=0x00000000",
    "XOrientation [FLOAT] = -0.15643444657325745 bits=0xbe20305a",
    "YOrientation [FLOAT] = 0.9876883625984192 bits=0x3f7cd925",
    "ZOrientation [FLOAT] = 0.0 bits=0x00000000",
    "NWNX_POS [CExoString] = ''",
]


def fixture_bytes(name):
    path = os.path.join(ROOT, "fixtures/bic", name)
    with open(path, "rb") as fh:
        return fh.read()


def dump_bytes(data):
    return Dumper(GFF(data)).dump()


def sections(text):
    """Map top-level List label -> element lines, in order."""
    out = {}
    cur = None
    for line in text.splitlines():
        m = re.match(r"^(\w+) \[List\] count=(\d+)$", line)
        if m:
            cur = m.group(1)
            check(cur not in out, "duplicate top-level list %s" % cur)
            out[cur] = (int(m.group(2)), [])
            continue
        if line and not line.startswith(" "):
            cur = None
        if cur is not None and re.match(r"^  \[\d+\] ", line):
            out[cur][1].append(line)
    return out


def item_tuples(rows):
    tuples = []
    for row in rows:
        tag = re.search(r"(?:^| )Tag='([^']*)'", row)
        res = re.search(r"(?:^| )TemplateResRef='([^']*)'", row)
        stack = re.search(r"(?:^| )StackSize=(\d+)(?: |$)", row)
        var = re.search(r"(?:^| )VarTable=<list count=(\d+)>", row)
        check(tag is not None, "item row without Tag: %s" % row[:200])
        check(res is not None,
              "item row without TemplateResRef: %s" % row[:200])
        check(stack is not None,
              "item row without StackSize: %s" % row[:200])
        check(var is not None,
              "item row without VarTable count: %s" % row[:200])
        tuples.append((tag.group(1), res.group(1),
                       int(stack.group(1)), int(var.group(1))))
    return tuples


def check_inventory(text, equip, carried, label):
    sec = sections(text)
    for name, expected in (("Equip_ItemList", equip),
                           ("ItemList", carried)):
        check(name in sec, "%s: %s section missing" % (label, name))
        count, rows = sec[name]
        check(count == len(expected),
              "%s %s count %d != %d" % (label, name, count, len(expected)))
        check(len(rows) == len(expected),
              "%s %s rows %d != %d" % (label, name, len(rows), len(expected)))
        got = item_tuples(rows)
        check(got == expected,
              "%s %s bound tuples differ:\n got %r\n exp %r"
              % (label, name, got, expected))
    # Exact StackSize occurrence count and value multiset:
    # no extra/duplicate rendering is absorbed.
    stacks = [int(v) for v in re.findall(r"StackSize=(\d+)", text)]
    expected_stacks = sorted(t[2] for t in equip + carried)
    check(sorted(stacks) == expected_stacks,
          "%s StackSize values %r != %r" % (label, stacks, expected_stacks))
    check(len(stacks) == len(equip) + len(carried),
          "%s StackSize occurrences %d" % (label, len(stacks)))
    return sec


def check_location(text, expected, label):
    lines = text.splitlines()
    for want in expected:
        check(lines.count(want) == 1,
              "%s location line %r occurs %d times"
              % (label, want, lines.count(want)))


def check_vartable(text, equip, carried, label):
    # Every VarTable occurrence, on either fixture, must be
    # exactly the count-only inline form with the pinned
    # count; alternate renderings (braced, named, bracketed,
    # suppressed) fail the shape check.
    occurrences = re.findall(r"VarTable\S*", text)
    counts = [int(v) for v in
              re.findall(r"VarTable=<list count=(\d+)>", text)]
    check(len(occurrences) == len(counts),
          "%s VarTable occurrences %r not all count-only"
          % (label, occurrences))
    check(sorted(counts) == sorted(t[3] for t in equip + carried),
          "%s VarTable counts %r" % (label, counts))
    for bad in ("VarTable=[", "VarTable={", "VarTable [",
                "VarTable=<suppressed>", "VarTable=(suppressed)"):
        check(bad not in text, "%s leaks %r" % (label, bad))


def diff_lines(before, after):
    a = before.splitlines()
    b = after.splitlines()
    removed = [line for line in a if line not in b]
    added = [line for line in b if line not in a]
    return removed, added


def mutate_field_doo(data, field_idx, new_doo):
    gff = GFF(data)
    out = bytearray(data)
    off = gff.field_off + field_idx * 12 + 8
    struct.pack_into("<I", out, off, new_doo)
    return bytes(out)


def find_fields(data, label):
    gff = GFF(data)
    return [(i, ftype, doo) for i, (ftype, li, doo)
            in enumerate(gff.fields) if gff.labels[li] == label]


def build_gff(structs, fields, labels, field_data, list_indices):
    """Minimal synthetic GFF: structs=[(type,[field idx])],
    fields=[(type,label idx,data_or_off)]."""
    field_indices = []
    struct_rows = []
    for stype, fidxs in structs:
        if len(fidxs) == 0:
            struct_rows.append((stype, 0, 0))
        elif len(fidxs) == 1:
            struct_rows.append((stype, fidxs[0], 1))
        else:
            struct_rows.append((stype, len(field_indices) * 4, len(fidxs)))
            field_indices.extend(fidxs)
    header_size = 56
    struct_off = header_size
    field_off = struct_off + len(struct_rows) * 12
    label_off = field_off + len(fields) * 12
    fd_off = label_off + len(labels) * 16
    fi_off = fd_off + len(field_data)
    li_off = fi_off + len(field_indices) * 4
    header = struct.pack(
        "<4s4s12I", b"BIC ", b"V3.2",
        struct_off, len(struct_rows),
        field_off, len(fields),
        label_off, len(labels),
        fd_off, len(field_data),
        fi_off, len(field_indices) * 4,
        li_off, len(list_indices))
    out = bytearray(header)
    for row in struct_rows:
        out += struct.pack("<III", *row)
    for row in fields:
        out += struct.pack("<III", *row)
    for lab in labels:
        raw = lab.encode("ascii")
        out += raw + b"\x00" * (16 - len(raw))
    out += field_data
    for fi in field_indices:
        out += struct.pack("<I", fi)
    out += list_indices
    return bytes(out)


def synthetic_empty():
    # Empty carried/equipped lists, a class element with no
    # memorized/known lists, and zero/negative location
    # scalars: none of these exist in the shipped fixtures.
    labels = ["ItemList", "Equip_ItemList", "ClassList", "Class",
              "AreaId", "XPosition", "YPosition", "ZPosition",
              "XOrientation", "YOrientation", "ZOrientation",
              "NWNX_POS"]
    li = {name: i for i, name in enumerate(labels)}
    # list-indices: ItemList count0 @0, Equip count0 @4,
    # ClassList count1 member struct1 @8.
    list_indices = struct.pack("<II", 0, 0) + struct.pack("<II", 1, 1)
    field_data = struct.pack("<I", 0)  # NWNX_POS empty string
    fbits = lambda v: struct.unpack("<I", struct.pack("<f", v))[0]  # noqa: E731
    fields = [
        (15, li["ItemList"], 0),
        (15, li["Equip_ItemList"], 4),
        (15, li["ClassList"], 8),
        (4, li["AreaId"], 0),
        (8, li["XPosition"], fbits(-1.5)),
        (8, li["YPosition"], fbits(0.0)),
        (8, li["ZPosition"], fbits(-0.25)),
        (8, li["XOrientation"], fbits(0.0)),
        (8, li["YOrientation"], fbits(-1.0)),
        (8, li["ZOrientation"], fbits(0.5)),
        (10, li["NWNX_POS"], 0),
        (0, li["Class"], 10),  # BYTE, class element field
    ]
    structs = [(0, list(range(11))), (2, [11])]
    return build_gff(structs, fields, labels, field_data, list_indices)


def synthetic_item_no_vartable():
    # One carried item with no VarTable field at all.
    labels = ["ItemList", "Tag", "TemplateResRef", "StackSize"]
    tag = b"LoneItem"
    res = b"loneitem"
    field_data = struct.pack("<I", len(tag)) + tag
    res_off = len(field_data)
    field_data += struct.pack("<B", len(res)) + res
    fields = [
        (15, 0, 0),            # ItemList @ list-indices 0
        (10, 1, 0),            # Tag CExoString
        (11, 2, res_off),      # TemplateResRef ResRef
        (2, 3, 7),             # StackSize WORD = 7
    ]
    list_indices = struct.pack("<II", 1, 1)
    structs = [(0, [0]), (0, [1, 2, 3])]
    return build_gff(structs, fields, labels, field_data, list_indices)


def expect_value_error(data, needle, label):
    try:
        dump_bytes(data)
    except ValueError as exc:
        check(needle in str(exc),
              "%s: error %r lacks %r" % (label, str(exc), needle))
        return
    check(False, "%s: expected ValueError, dump succeeded" % label)


def main():
    texts = {}
    for name, (size, digest) in sorted(FIXTURES.items()):
        data = fixture_bytes(name)
        check(len(data) == size,
              "%s size %d != %d" % (name, len(data), size))
        check(hashlib.sha256(data).hexdigest() == digest,
              "%s sha256 drift" % name)
        text = dump_bytes(data)
        texts[name] = text
        # Repeat-dump determinism, fresh parse each time:
        # an unstable-order dump makes every diff noisy.
        check(dump_bytes(data) == text, "%s dump not deterministic" % name)
        check(dump_bytes(fixture_bytes(name)) == text,
              "%s re-read dump differs" % name)

    legal = texts["legalplayer1.bic"]
    wiz = texts["glimmer-20261207-0011.bic"]

    # Inventory family, bound per item, both fixtures.
    check_inventory(legal, LEGAL_EQUIP, LEGAL_CARRIED, "legal")
    check_inventory(wiz, WIZ_EQUIP, WIZ_CARRIED, "wiz")

    # Location family, full scalar set, both fixtures
    # (distinct Y/orientation values between them).
    check_location(legal, LEGAL_LOCATION, "legal")
    check_location(wiz, WIZ_LOCATION, "wiz")

    # VarTable hygiene, exact counts, both fixtures.
    check_vartable(legal, LEGAL_EQUIP, LEGAL_CARRIED, "legal")
    check_vartable(wiz, WIZ_EQUIP, WIZ_CARRIED, "wiz")

    # Memorized/known family, bound to the single class
    # entry with exact contents and counts.
    sec = sections(wiz)
    check("ClassList" in sec, "wiz ClassList missing")
    count, rows = sec["ClassList"]
    check(count == 1 and len(rows) == 1,
          "wiz ClassList count %d rows %d" % (count, len(rows)))
    row = rows[0]
    check(re.search(r"(?:^| )Class=10(?: |$)", row) is not None,
          "wiz Class=10 not exact-delimited: %s" % row[:200])
    check(re.search(r"(?:^| )ClassLevel=2(?: |$)", row) is not None,
          "wiz ClassLevel=2 missing")
    expected_lists = {
        "KnownList0": "Spell=424; Spell=37; Spell=439; Spell=416; "
                      "Spell=100; Spell=144; Spell=151",
        "KnownList1": "Spell=102; Spell=24; Spell=107; Spell=86; "
                      "Spell=165; Spell=16; Spell=66; Spell=417",
        "MemorizedList0": "Spell=100 Ready=1 SpellMetaMagic=0; "
                          "Spell=37 Ready=1 SpellMetaMagic=0; "
                          "Spell=151 Ready=1 SpellMetaMagic=0",
        "MemorizedList1": "Spell=24 Ready=1 SpellMetaMagic=0",
    }
    for name, want in sorted(expected_lists.items()):
        m = re.search(name + r"=\[([^\]]*)\]", row)
        check(m is not None, "wiz %s missing" % name)
        check(m.group(1) == want,
              "wiz %s %r != %r" % (name, m.group(1), want))
        entries = m.group(1).split("; ") if m.group(1) else []
        check(len(entries) == want.count("Spell="),
              "wiz %s entry count %d" % (name, len(entries)))
    for absent in ("MemorizedList2", "KnownList2"):
        check(absent not in wiz, "wiz unexpectedly has %s" % absent)
    check(wiz.count("Ready=1") == 4,
          "wiz Ready=1 count %d" % wiz.count("Ready=1"))
    check("Ready=0" not in wiz,
          "wiz shipped fixture unexpectedly has Ready=0 (residual pin)")

    # Diff contract: mutated-copy legs. The delta must
    # name exactly the mutated entry and nothing else.
    legal_data = fixture_bytes("legalplayer1.bic")
    wiz_data = fixture_bytes("glimmer-20261207-0011.bic")

    # Stack-size-only mutation 3 -> 4 on the potion.
    stack3 = [i for i, _t, doo in find_fields(legal_data, "StackSize")
              if doo == 3]
    check(len(stack3) == 1, "legal StackSize=3 fields %r" % stack3)
    mutated = dump_bytes(mutate_field_doo(legal_data, stack3[0], 4))
    removed, added = diff_lines(legal, mutated)
    check(len(removed) == 1 and len(added) == 1,
          "stack diff removed %d added %d" % (len(removed), len(added)))
    check("Tag='NW_IT_MPOTION001'" in removed[0]
          and "StackSize=3" in removed[0],
          "stack diff removed line does not name potion at 3")
    check("Tag='NW_IT_MPOTION001'" in added[0]
          and "StackSize=4" in added[0],
          "stack diff added line does not name potion at 4")

    # Ready 1 -> 0 cast mutation on MemorizedList1 Spell 24.
    gff = GFF(wiz_data)
    ready_idx = None
    for i in range(len(gff.fields) - 1):
        ftype, li, doo = gff.fields[i]
        ntype, nli, ndoo = gff.fields[i + 1]
        if (gff.labels[li] == "Spell" and doo == 24
                and gff.labels[nli] == "Ready" and ndoo == 1):
            check(ready_idx is None, "multiple Spell24+Ready fields")
            ready_idx = i + 1
    check(ready_idx is not None, "wiz Spell24 Ready field not found")
    mutated = dump_bytes(mutate_field_doo(wiz_data, ready_idx, 0))
    removed, added = diff_lines(wiz, mutated)
    check(len(removed) == 1 and len(added) == 1,
          "ready diff removed %d added %d" % (len(removed), len(added)))
    check("MemorizedList1=[Spell=24 Ready=1" in removed[0],
          "ready diff removed line lacks Ready=1 spell")
    check("MemorizedList1=[Spell=24 Ready=0" in added[0],
          "ready diff added line lacks Ready=0 spell")
    check(re.search(r"(?:^| )Class=10(?: |$)", added[0]) is not None,
          "ready diff line not bound to Class=10 entry")
    check(mutated.count("Ready=0") == 1 and mutated.count("Ready=1") == 3,
          "mutated Ready counts 0:%d 1:%d"
          % (mutated.count("Ready=0"), mutated.count("Ready=1")))

    # Drop mutation: ItemList count 15 -> 14 in memory.
    item_fields = find_fields(legal_data, "ItemList")
    check(len(item_fields) == 1,
          "legal ItemList fields %r" % (item_fields,))
    gff = GFF(legal_data)
    list_off = gff.list_indices_off + item_fields[0][2]
    check(struct.unpack_from("<I", legal_data, list_off)[0] == 15,
          "legal ItemList list count is not 15")
    dropped = bytearray(legal_data)
    struct.pack_into("<I", dropped, list_off, 14)
    mutated = dump_bytes(bytes(dropped))
    check("ItemList [List] count=14" in mutated.splitlines(),
          "drop dump lacks ItemList count=14")
    removed, added = diff_lines(legal, mutated)
    check(added == ["ItemList [List] count=14"],
          "drop diff added %r" % (added,))
    check(len(removed) == 2 and "ItemList [List] count=15" in removed,
          "drop diff removed %d lines" % len(removed))
    gone = [line for line in removed if "count=15" not in line]
    check(len(gone) == 1 and "Tag='tgwvol01_141'" in gone[0],
          "drop diff does not name exactly the dropped item")

    # Location mutation: XPosition to exactly 38.0.
    xbits = struct.unpack("<I", struct.pack("<f", 37.80575942993164))[0]
    xfields = [i for i, _t, doo in find_fields(legal_data, "XPosition")
               if doo == xbits]
    check(len(xfields) == 1, "legal XPosition fields %r" % xfields)
    newbits = struct.unpack("<I", struct.pack("<f", 38.0))[0]
    mutated = dump_bytes(mutate_field_doo(legal_data, xfields[0], newbits))
    removed, added = diff_lines(legal, mutated)
    check(removed == [LEGAL_LOCATION[1]],
          "location diff removed %r" % (removed,))
    check(len(added) == 1
          and added[0].startswith("XPosition [FLOAT] = 38.0 bits="),
          "location diff added %r" % (added,))

    # Synthetic boundary legs.
    empty_text = dump_bytes(synthetic_empty())
    sec = sections(empty_text)
    for name in ("ItemList", "Equip_ItemList"):
        check(sec[name] == (0, []),
              "synthetic %s not empty: %r" % (name, sec.get(name)))
    check(sec["ClassList"][0] == 1 and len(sec["ClassList"][1]) == 1,
          "synthetic ClassList shape %r" % (sec.get("ClassList"),))
    crow = sec["ClassList"][1][0]
    check(re.search(r"(?:^| )Class=10(?: |$)", crow) is not None,
          "synthetic class row lacks Class=10")
    for absent in ("MemorizedList0", "KnownList0", "VarTable"):
        check(absent not in empty_text,
              "synthetic empty dump unexpectedly has %s" % absent)
    check_location(empty_text, [
        "AreaId [DWORD] = 0",
        "XPosition [FLOAT] = -1.5 bits=0xbfc00000",
        "YPosition [FLOAT] = 0.0 bits=0x00000000",
        "ZPosition [FLOAT] = -0.25 bits=0xbe800000",
        "XOrientation [FLOAT] = 0.0 bits=0x00000000",
        "YOrientation [FLOAT] = -1.0 bits=0xbf800000",
        "ZOrientation [FLOAT] = 0.5 bits=0x3f000000",
        "NWNX_POS [CExoString] = ''",
    ], "synthetic")

    lone_text = dump_bytes(synthetic_item_no_vartable())
    sec = sections(lone_text)
    check(sec["ItemList"][0] == 1 and len(sec["ItemList"][1]) == 1,
          "lone ItemList shape %r" % (sec.get("ItemList"),))
    lrow = sec["ItemList"][1][0]
    check("Tag='LoneItem'" in lrow
          and "TemplateResRef='loneitem'" in lrow
          and "StackSize=7" in lrow,
          "lone item row unbound: %s" % lrow[:200])
    check("VarTable" not in lone_text,
          "lone item dump unexpectedly mentions VarTable")

    # Negative legs: truncated / corrupt fixtures refuse
    # with ValueError, never a partial dump.
    expect_value_error(b"", "truncated GFF header", "empty")
    expect_value_error(legal_data[:20], "truncated GFF header", "short")
    expect_value_error(legal_data[:-10], "runs past end of file", "tail-cut")
    bad_version = bytearray(legal_data)
    bad_version[4:8] = b"V9.9"
    expect_value_error(bytes(bad_version), "unsupported GFF version",
                       "version")
    expect_value_error(b"\x00" * 200, "not printable ASCII", "zeroed")

    print("test_save_export_witness_surface: PASS (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
