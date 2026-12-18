#!/usr/bin/env python3
"""Build a fresh level-1 character .bic from a fixture
template.

There is no character-generation protocol on the wire
(CHARGEN_RESEARCH.md): the client builds the character
locally and uploads the finished .bic with (02, 0x13).
This tool is the local builder for that upload. It
starts from a known-legal level-1 template .bic (a
fixture that already passes the server's
ValidateCharacter) and changes only what a new
character needs:

  --first NAME / --last NAME
      Replace the language-0 entry of the root
      FirstName / LastName CExoLocString. Any length:
      the new LocString payload is appended to the
      field-data block and the field is repointed (the
      append-and-shift mechanics of gff_edit's --tag);
      other language entries are kept, but the strref
      is cleared to -1: a live TLK strref would make
      the game show the TLK string instead of the new
      name while lang-0 readback still verified.

  --class ID
      Set the character's class: ClassList[0].Class and
      LvlStatList[0].LvlStatClass are patched to ID and
      ClassLevel is held at 1. NOTE: this changes the
      class id only - it does not rebuild the template's
      skill ranks, feats or spell data for the new
      class, so a class the template's build does not
      legally support can still be refused by the
      server's ELC validation. The server is the judge;
      the builder guarantees structure, not legality.

  --tag VALUE
      Set the root Tag (gff_edit's --tag mechanics).

Experience and Gold are always reset to 0 and the
item lists (ItemList, Equip_ItemList) are emptied:
a new character starts at level 1 with no banked XP,
no imported wealth, and no gear (a played template
otherwise carries all three into the "new"
character). The server's new-character validation
refuses each outright - CharacterFail StrRefs 9176
"Server disallowed experience", 9175 "Server
disallowed gold", and 9174 "Server disallowed an
item", all hit live on the spike 2026-12-04 - so
none of this is cosmetic. Everything else -
abilities, skill ranks, feats - is the template's,
on the principle that the template is a legal
level-1 build and minimal edits keep it one.

The template must be a single-class level-1 character
(ClassList and LvlStatList with exactly one entry
each); anything else is refused rather than guessed at.

Wizard-rig mode (--wizard-rig, #114): the one exception.
A Wizard-1 rig cannot be class-patched from a non-caster
template (Int too low, no School/KnownList/MemorizedList
fields to patch, and gff_edit cannot add fields), so it
is downgraded from a genuine Wizard-2 sheet instead:
ClassLevel 2 -> 1, LvlStatList truncated to its level-1
record (which already carries the level-1 KnownLists,
skill ranks and feats exactly as chargen wrote them),
root SkillList/SkillPoints rewound to that record,
KnownList1 truncated to the six level-1 spells (the
level-2 picks are the tail), memorized lists emptied
(the fire order memorizes + rests + verifies Ready
rather than assuming a chargen memorized state), HP
rewound to the level-1 value (d4 + CON mod), BAB and
Will save rewound to level-1 bases, FactionID reset to
the fresh-upload value the other rigs carry, and the
usual XP/gold/items zeroing. Anything that is not a
single-class Wizard 2 with Magic Missile (107) among
its first six KnownList1 spells is refused.

Usage:
    python3 bic_builder.py <template.bic> <out.bic> \
        --first NAME [--last NAME] [--class ID] \
        [--tag VALUE]
    python3 bic_builder.py <wizard2.bic> <out.bic> \
        --wizard-rig [--first NAME] [--last NAME] \
        [--tag VALUE]

Every change is verified by re-parsing the written
file (names, class, XP, and the file's struct / field /
label counts against the template's).
"""

import os
import struct
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from gff_dump import GFF  # noqa: E402
from gff_edit import Editor, parse_path  # noqa: E402


def _validate_first_name(first_name):
    if not isinstance(first_name, str) or not first_name:
        raise ValueError("first name must be a non-empty "
                         "string, got %r" % (first_name,))


def _validate_class_id(class_id):
    # LvlStatClass is a BYTE field, so the writable range
    # is 0..255; anything else used to die as a cryptic
    # struct.error after ClassList[0].Class (an INT) had
    # already taken the bad value. bool/float/str are
    # refused rather than silently coerced by int().
    if isinstance(class_id, bool) \
            or not isinstance(class_id, int) \
            or not 0 <= class_id <= 255:
        raise ValueError("class id must be an int in "
                         "0..255, got %r" % (class_id,))
    return class_id


def _check_no_duplicate_labels(ed, struct_idx, what):
    """Refuse duplicate field labels in a struct we edit.

    Editor._fields is last-win, so with a duplicated
    label the earlier copy keeps its old value (banked
    XP, gold, a class) while edits and readback verify
    against the later copy only."""
    seen = set()
    for fi in ed.gff.struct_field_indices(struct_idx):
        label = ed.gff.labels[ed.gff.fields[fi][1]]
        if label in seen:
            raise ValueError("%s has duplicate %r fields; "
                             "refusing to guess which one "
                             "the server reads"
                             % (what, label))
        seen.add(label)


class Builder(Editor):
    """gff_edit.Editor plus any-length LocString names."""

    def _append_field_data(self, payload):
        """Append payload at the end of the field-data
        block, shifting the two later sections, and
        return the payload's offset within the block.
        Same mechanics as Editor.set_tag."""
        g = self.gff
        insert_at = g.field_data_off + g.field_data_count
        self.data[insert_at:insert_at] = payload
        shift = len(payload)
        struct.pack_into("<I", self.data, 36,
                         g.field_data_count + shift)
        struct.pack_into("<I", self.data, 40,
                         g.field_indices_off + shift)
        struct.pack_into("<I", self.data, 48,
                         g.list_indices_off + shift)
        self.gff = GFF(bytes(self.data))
        return g.field_data_count

    def set_name(self, field_label, new_name):
        """Replace the language-0 entry of a root
        CExoLocString field, keeping any other language
        entries and clearing the strref (see the module
        docstring). Any byte length."""
        if not isinstance(new_name, str):
            raise TypeError("%s must be a string, got %r"
                            % (field_label, new_name))
        g = self.gff
        fields = self._fields(0)
        if field_label not in fields:
            raise KeyError("no %s field" % field_label)
        fi, ftype, doo = fields[field_label]
        if ftype != 12:
            raise TypeError("%s is not a CExoLocString"
                            % field_label)
        _strref, subs = g.locstring_value(doo)
        old = next((t for lang, t in subs if lang == 0),
                   None)
        entries = []
        replaced = False
        for lang, text in subs:
            if lang == 0:
                entries.append((lang, new_name))
                replaced = True
            else:
                entries.append((lang, text))
        if not replaced:
            entries.insert(0, (0, new_name))
        body = struct.pack("<II", 0xFFFFFFFF, len(entries))
        for lang, text in entries:
            raw = text.encode("utf-8")
            body += struct.pack("<II", lang, len(raw)) + raw
        payload = struct.pack("<I", len(body)) + body
        new_off = self._append_field_data(payload)
        struct.pack_into("<I", self.data, self._rec_off(fi),
                         new_off)
        self.gff = GFF(bytes(self.data))
        self.changes.append(("name", field_label, old,
                             new_name))
        return old


def build_character(template, first_name, last_name="",
                    class_id=None, tag=None):
    """Return the bytes of a fresh level-1 character
    built from the template .bic bytes. See the module
    docstring for what is and is not changed."""
    _validate_first_name(first_name)
    if class_id is not None:
        class_id = _validate_class_id(class_id)
    ed = Builder(template)
    g = ed.gff
    _check_no_duplicate_labels(ed, 0, "template root")
    root = ed._fields(0)

    def list_len(label):
        _fi, ftype, doo = root[label]
        if ftype != 15:
            raise TypeError("%s is not a list" % label)
        return len(g.list_struct_indices(doo))

    if list_len("ClassList") != 1 \
            or list_len("LvlStatList") != 1:
        raise ValueError(
            "template must be single-class level 1 "
            "(ClassList and LvlStatList with one entry "
            "each); refusing to guess at a level reset")
    _fi, _ft, doo = root["ClassList"]
    first_class = g.list_struct_indices(doo)[0]
    _check_no_duplicate_labels(ed, first_class,
                               "ClassList[0]")
    _fi, _ft, doo = root["LvlStatList"]
    _check_no_duplicate_labels(
        ed, g.list_struct_indices(doo)[0], "LvlStatList[0]")
    lvl = ed.gff.scalar_value(
        *ed._fields(first_class)["ClassLevel"][1:])
    if lvl != 1:
        raise ValueError("template ClassLevel is %d, not 1"
                         % lvl)

    ed.set_name("FirstName", first_name)
    ed.set_name("LastName", last_name)
    if class_id is not None:
        ed.set_scalar("ClassList[0].Class", class_id)
        ed.set_scalar("LvlStatList[0].LvlStatClass",
                      class_id)
    ed.set_scalar("Experience", 0)
    ed.set_scalar("Gold", 0)
    if tag is not None:
        ed.set_tag(tag)
    # A fresh upload must arrive itemless (StrRef 9174,
    # see the docstring): empty the item lists last,
    # after every append-style edit, so the list-indices
    # rebuild is the final structural change.
    present = {label for _fi, label, _doo, _m
               in ed._all_list_fields()}
    for label in ("ItemList", "Equip_ItemList"):
        if label in present:
            ed.empty_lists(label)

    # Verify against a fresh parse: names, XP, class and
    # the file's shape (struct/field/label counts move
    # only by appended field data, never by structure).
    g2 = GFF(bytes(ed.data))
    root2 = Builder.__new__(Builder)
    root2.gff = g2
    root2.data = ed.data
    f2 = root2._fields(0)
    for label, want in (("FirstName", first_name),
                        ("LastName", last_name)):
        _sr, subs = g2.locstring_value(f2[label][2])
        got = next((t for lang, t in subs if lang == 0),
                   None)
        if got != want:
            raise AssertionError("%s reads %r, want %r"
                                 % (label, got, want))
    fi, ftype, doo = f2["Experience"]
    if g2.scalar_value(ftype, doo) != 0:
        raise AssertionError("Experience was not zeroed")
    fi, ftype, doo = f2["Gold"]
    if g2.scalar_value(ftype, doo) != 0:
        raise AssertionError("Gold was not zeroed")
    for label in ("ItemList", "Equip_ItemList"):
        if label in f2:
            _fi, _ft, doo = f2[label]
            if len(g2.list_struct_indices(doo)) != 0:
                raise AssertionError("%s was not emptied"
                                     % label)
    if class_id is not None:
        for path in ("ClassList[0].Class",
                     "LvlStatList[0].LvlStatClass"):
            fi, ftype, doo = root2.resolve(parse_path(path))
            if g2.scalar_value(ftype, doo) != class_id:
                raise AssertionError("%s was not set" % path)
    if tag is not None:
        _fi, _ft, doo = f2["Tag"]
        if g2.string_value(doo) != tag:
            raise AssertionError("Tag was not set")
    if (g2.struct_count, g2.field_count, g2.label_count) \
            != (g.struct_count, g.field_count,
                g.label_count):
        raise AssertionError("file structure changed")
    return bytes(ed.data)


WIZARD_CLASS = 10
SPELL_MAGIC_MISSILE = 107
# Level-1 KnownList1 for the rig: 3 + Int-mod(16) = 6,
# the first six entries of the template sheet (its
# level-2 picks sit in the tail and are truncated off).
WIZARD_RIG_KNOWN_L1 = [102, 24, SPELL_MAGIC_MISSILE,
                       86, 165, 16]


def _list_members(ed, path):
    si = 0
    parts = parse_path(path)
    for pos, (label, index) in enumerate(parts):
        fields = ed._fields(si)
        if label not in fields:
            raise KeyError("no field %r (path %s)"
                           % (label, path))
        _fi, ftype, doo = fields[label]
        if index is not None:
            si = ed.gff.list_struct_indices(doo)[index]
            if pos == len(parts) - 1:
                return si
        else:
            if pos == len(parts) - 1:
                if ftype != 15:
                    raise TypeError("%s is not a list" % path)
                return list(ed.gff.list_struct_indices(doo))
            si = doo
    raise ValueError("empty path")


def _scalar(ed, path):
    _fi, ftype, doo = ed.resolve(parse_path(path))
    return ed.gff.scalar_value(ftype, doo)


def _list_field_values(ed, path, field):
    values = []
    for si in _list_members(ed, path):
        _fi, ftype, doo = ed._fields(si)[field]
        values.append(ed.gff.scalar_value(ftype, doo))
    return values


def build_wizard_rig(template, first_name="Rig",
                     last_name="Wizard", tag="RGX_WIZ1"):
    """Return the bytes of a fresh Wizard-1 rig .bic
    downgraded from a genuine Wizard-2 template sheet.
    See the module docstring for exactly what is rewound
    and what is kept as chargen wrote it."""
    _validate_first_name(first_name)
    ed = Builder(template)
    _check_no_duplicate_labels(ed, 0, "template root")
    if len(_list_members(ed, "ClassList")) != 1:
        raise ValueError("template must be single-class")
    if _scalar(ed, "ClassList[0].Class") != WIZARD_CLASS:
        raise ValueError("template is not a Wizard")
    if _scalar(ed, "ClassList[0].ClassLevel") != 2:
        raise ValueError("template must be Wizard 2 "
                         "(the downgrade source)")
    if len(_list_members(ed, "LvlStatList")) != 2:
        raise ValueError("template LvlStatList must hold "
                         "exactly the level-1 and level-2 "
                         "records")
    if _scalar(ed, "Int") < 11:
        raise ValueError("template Int cannot cast "
                         "1st-level spells")
    known_l1 = _list_field_values(
        ed, "ClassList[0].KnownList1", "Spell")
    if known_l1[:6] != WIZARD_RIG_KNOWN_L1:
        raise ValueError(
            "template KnownList1 head %r is not the rig "
            "level-1 list %r (107 must be known at "
            "level 1)" % (known_l1[:6], WIZARD_RIG_KNOWN_L1))
    # Level-1 truth comes from the level-1 record, not
    # from a spec table: root ranks/points rewind to it.
    lvl1_ranks = _list_field_values(
        ed, "LvlStatList[0].SkillList", "Rank")
    lvl1_points = _scalar(ed, "LvlStatList[0].SkillPoints")
    con_mod = (_scalar(ed, "Con") - 10) // 2
    hp = 4 + con_mod  # Wizard d4, max at level 1
    if hp < 1:
        raise ValueError("template Con %d gives level-1 "
                         "HP %d; refusing to build a dead "
                         "rig" % (_scalar(ed, "Con"), hp))
    will = _scalar(ed, "WillSaveThrow")
    if will < 1:
        raise ValueError("template WillSaveThrow %d has "
                         "nothing to rewind to level 1; "
                         "not a genuine Wizard-2 sheet"
                         % will)
    _check_no_duplicate_labels(
        ed, _list_members(ed, "ClassList")[0], "ClassList[0]")
    class_labels = set(ed._fields(
        _list_members(ed, "ClassList")[0]))
    root_labels = set(ed._fields(0))

    ed.set_name("FirstName", first_name)
    ed.set_name("LastName", last_name)
    if tag is not None:
        ed.set_tag(tag)
    ed.set_scalar("ClassList[0].ClassLevel", 1)
    ed.set_scalar("Experience", 0)
    ed.set_scalar("Gold", 0)
    for label in ("CurrentHitPoints", "HitPoints",
                  "MaxHitPoints"):
        ed.set_scalar(label, hp)
    ed.set_scalar("BaseAttackBonus", 0)
    # Will base 3 (Wizard 2) -> 2 (Wizard 1); Fort/Ref
    # bases are 0 at both levels, so they stand.
    ed.set_scalar("WillSaveThrow", will - 1)
    # Played-save faction does not carry into a fresh
    # upload; 9 is the value the other rig fixtures and
    # the genuine chargen upload carry.
    ed.set_scalar("FactionID", 9)
    for i, rank in enumerate(lvl1_ranks):
        ed.set_scalar("SkillList[%d].Rank" % i, rank)
    ed.set_scalar("SkillPoints", lvl1_points)
    # Structural edits last, list-indices rebuilds final:
    # drop the level-2 record and the level-2 spell
    # picks, empty memorized + item lists.
    ed.truncate_list("ClassList[0].KnownList1", 6)
    ed.truncate_list("LvlStatList", 1)
    present = {label for _fi, label, _doo, _m
               in ed._all_list_fields()}
    for label in ("MemorizedList0", "MemorizedList1",
                  "ItemList", "Equip_ItemList"):
        if label in present:
            ed.empty_lists(label)

    # Verify against a fresh parse.
    g2 = GFF(bytes(ed.data))
    ed2 = Builder.__new__(Builder)
    ed2.gff = g2
    ed2.data = ed.data
    checks = [
        ("ClassList[0].Class", WIZARD_CLASS),
        ("ClassList[0].ClassLevel", 1),
        ("Experience", 0), ("Gold", 0),
        ("CurrentHitPoints", hp), ("HitPoints", hp),
        ("MaxHitPoints", hp),
        ("BaseAttackBonus", 0), ("SkillPoints", lvl1_points),
        ("WillSaveThrow", will - 1), ("FactionID", 9),
    ]
    for path, want in checks:
        got = _scalar(ed2, path)
        if got != want:
            raise AssertionError("%s reads %r, want %r"
                                 % (path, got, want))
    if len(_list_members(ed2, "LvlStatList")) != 1:
        raise AssertionError("LvlStatList not truncated")
    if _list_field_values(ed2, "ClassList[0].KnownList1",
                          "Spell") != WIZARD_RIG_KNOWN_L1:
        raise AssertionError("KnownList1 mismatch")
    if _list_field_values(ed2, "SkillList", "Rank") \
            != lvl1_ranks:
        raise AssertionError("root SkillList not rewound")
    # A list the template does not carry at all is
    # already empty; only verify the ones present.
    for label in ("MemorizedList0", "MemorizedList1"):
        if label in class_labels and len(_list_members(
                ed2, "ClassList[0]." + label)) != 0:
            raise AssertionError("%s was not emptied" % label)
    for label in ("ItemList", "Equip_ItemList"):
        if label in root_labels and len(
                _list_members(ed2, label)) != 0:
            raise AssertionError("%s was not emptied" % label)
    f2 = ed2._fields(0)
    for label, want in (("FirstName", first_name),
                        ("LastName", last_name)):
        _sr, subs = g2.locstring_value(f2[label][2])
        got = next((t for lang, t in subs if lang == 0),
                   None)
        if got != want:
            raise AssertionError("%s reads %r, want %r"
                                 % (label, got, want))
    if tag is not None and g2.string_value(
            f2["Tag"][2]) != tag:
        raise AssertionError("Tag was not set")
    return bytes(ed.data)


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = argv[1], argv[2]
    if os.path.realpath(src) == os.path.realpath(dst):
        print("output must not overwrite the template %r"
              % src, file=sys.stderr)
        return 2
    opts = {}
    i = 3
    while i < len(argv):
        op = argv[i]
        if op in ("--first", "--last", "--class", "--tag"):
            if op[2:] in opts:
                print("duplicate option %r" % op,
                      file=sys.stderr)
                return 2
            if i + 1 >= len(argv):
                print("option %r needs a value" % op,
                      file=sys.stderr)
                return 2
            opts[op[2:]] = argv[i + 1]
            i += 2
        elif op == "--wizard-rig":
            if "wizard-rig" in opts:
                print("duplicate option %r" % op,
                      file=sys.stderr)
                return 2
            opts["wizard-rig"] = True
            i += 1
        else:
            print("unknown option %r" % op, file=sys.stderr)
            return 2
    if opts.get("wizard-rig") and "class" in opts:
        print("--class does not apply to --wizard-rig",
              file=sys.stderr)
        return 2
    class_id = None
    if "class" in opts:
        try:
            class_id = _validate_class_id(
                int(opts["class"], 0))
        except ValueError:
            print("--class must be an int in 0..255, got %r"
                  % opts["class"], file=sys.stderr)
            return 2
    if not opts.get("wizard-rig") and "first" not in opts:
        print("--first is required", file=sys.stderr)
        return 2
    try:
        with open(src, "rb") as fh:
            template = fh.read()
        if opts.get("wizard-rig"):
            out = build_wizard_rig(
                template, opts.get("first", "Rig"),
                opts.get("last", "Wizard"),
                tag=opts.get("tag", "RGX_WIZ1"))
            what = "wizard rig, Wizard 1, XP 0"
        else:
            out = build_character(
                template, opts["first"], opts.get("last", ""),
                class_id=class_id, tag=opts.get("tag"))
            what = "%s %s, class %s, XP 0" % (
                opts["first"], opts.get("last", ""),
                opts.get("class", "(template)"))
        with open(dst, "wb") as fh:
            fh.write(out)
    except (OSError, ValueError, KeyError, IndexError,
            TypeError, struct.error) as exc:
        print("bic_builder: %s" % exc, file=sys.stderr)
        return 1
    print("wrote %s (%d bytes) from %s: %s"
          % (dst, len(out), src, what))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
