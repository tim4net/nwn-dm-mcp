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
none of this is cosmetic. Played state is censused
(#457): hit points reset to MaxHitPoints, FactionID
to the fresh-upload value, memorized lists emptied,
non-empty VarTable/EffectList and spell lists past
level 1 refused, SkillPoints pinned to the level-1
grant. Everything else - abilities, skill ranks,
feats - is the template's, on the principle that the
template is a legal level-1 build and minimal edits
keep it one.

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
level-2 picks are the tail), KnownList0 pinned exactly
to the level-1 record, memorized lists emptied
(the fire order memorizes + rests + verifies Ready
rather than assuming a chargen memorized state), HP
rewound to the level-1 value (d4 + CON mod), BAB and
all three saves written at their absolute level-1
values (base + ability mod), FactionID reset to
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

import hashlib
import os
import stat
import struct
import sys

_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
import gff_dump as _gff_dump  # noqa: E402
import gff_edit as _gff_edit  # noqa: E402
from gff_dump import GFF  # noqa: E402
from gff_edit import Editor, parse_path  # noqa: E402


def _sibling_identity():
    """Stamp the exact sibling parser/editor modules in
    use (#457 class 8): they must live beside this file,
    and the success line carries their digests so a
    copied builder beside stale/substituted siblings is
    visible instead of silently self-verifying."""
    parts = []
    for mod in (_gff_dump, _gff_edit):
        path = os.path.abspath(getattr(mod, "__file__", ""))
        if os.path.dirname(path) != _TOOLS_DIR:
            raise ImportError(
                "sibling module %s resolved outside the "
                "builder directory: %r"
                % (mod.__name__, path))
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        parts.append("%s:%s" % (mod.__name__, digest[:12]))
    return ",".join(parts)


SIBLING_IDENTITY = _sibling_identity()

MAX_TEMPLATE_BYTES = 16 * 1024 * 1024
MAX_NAME_BYTES = 1024
MAX_TAG_BYTES = 256
# Played-state list fields that must not ride into a
# fresh upload (#457 class 3). Census is by label on the
# root and ClassList[0] structs; a present-but-empty
# list is fine, a non-empty one refuses.
PLAYED_STATE_LISTS = ("VarTable", "EffectList",
                      "CompanionList", "FamiliarList")
# Expected GFF field types per scalar label (#457
# class 5). A same-label field of another type is a
# template-shape refusal, never a misread.
EXPECTED_TYPES = {
    "Class": {5}, "ClassLevel": {3}, "LvlStatClass": {0},
    "Int": {0}, "Con": {0}, "Dex": {0}, "Wis": {0},
    "WillSaveThrow": {1}, "FortSaveThrow": {1},
    "RefSaveThrow": {1},
    "willbonus": {3}, "fortbonus": {3}, "refbonus": {3},
    "SkillPoints": {2}, "Rank": {0}, "Spell": {2},
    "Experience": {4}, "Gold": {4},
    "CurrentHitPoints": {3}, "HitPoints": {3},
    "MaxHitPoints": {3}, "PregameCurrent": {3},
    "BaseAttackBonus": {0}, "FactionID": {2},
}


def _validate_text(value, what, max_bytes, allow_empty):
    if not isinstance(value, str):
        raise TypeError("%s must be a string, got %r"
                        % (what, value))
    if not allow_empty and not value.strip():
        raise ValueError("%s must be non-empty, got %r"
                         % (what, value))
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F
           for ch in value):
        raise ValueError("%s carries control characters"
                         % what)
    if len(value.encode("utf-8")) > max_bytes:
        raise ValueError("%s exceeds %d bytes"
                         % (what, max_bytes))
    return value


def _validate_first_name(first_name):
    return _validate_text(first_name, "first name",
                          MAX_NAME_BYTES, False)


def _validate_last_name(last_name):
    return _validate_text(last_name, "last name",
                          MAX_NAME_BYTES, True)


def _validate_tag(tag):
    if tag is None:
        return None
    return _validate_text(tag, "tag", MAX_TAG_BYTES, True)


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


def _pin_type(label, ftype):
    want = EXPECTED_TYPES.get(label)
    if want is not None and ftype not in want:
        raise TypeError(
            "%s field type %d, expected %s; refusing to "
            "misread a same-label field"
            % (label, ftype, sorted(want)))


def _census_played_state(ed, struct_indices):
    """Refuse non-empty played-state lists (#457
    class 3) and unexpected spell lists past level 1."""
    for si in struct_indices:
        for fi in ed.gff.struct_field_indices(si):
            ftype, label_idx, doo = ed.gff.fields[fi]
            label = ed.gff.labels[label_idx]
            if label in PLAYED_STATE_LISTS:
                if ftype != 15:
                    raise TypeError(
                        "%s is not a list" % label)
                if len(ed.gff.list_struct_indices(doo)):
                    raise ValueError(
                        "template carries non-empty %s "
                        "(played state); refusing to "
                        "carry it into a fresh upload"
                        % label)
            for prefix in ("KnownList", "MemorizedList"):
                if label.startswith(prefix):
                    suffix = label[len(prefix):]
                    if not suffix.isdigit() \
                            or int(suffix) > 1:
                        raise ValueError(
                            "template carries %s, past "
                            "the level-1 spell lists; "
                            "refusing" % label)
                    if ftype != 15:
                        raise TypeError(
                            "%s is not a list" % label)


def _scrub(text, limit=120):
    """One-line, length-capped rendering for log lines
    (#457 class 7): newline/ANSI cannot forge lines."""
    clean = "".join(
        ch if 0x20 <= ord(ch) != 0x7F else "?"
        for ch in str(text))
    if len(clean) > limit:
        clean = clean[:limit] + "...<%d chars>" % len(clean)
    return clean


class Builder(Editor):
    """gff_edit.Editor plus any-length LocString names."""

    def __init__(self, data):
        super().__init__(data)
        self.appended_bytes = 0

    def _append_field_data(self, payload):
        """Append payload at the end of the field-data
        block, shifting the two later sections, and
        return the payload's offset within the block.
        Same mechanics as Editor.set_tag. Header offsets
        are bounds/overflow-checked first (#457 class 6):
        the shift mechanics only hold when field-data
        precedes field-indices precedes list-indices."""
        if not isinstance(payload, (bytes, bytearray)) \
                or not payload:
            raise ValueError("append payload must be "
                             "non-empty bytes")
        g = self.gff
        insert_at = g.field_data_off + g.field_data_count
        if insert_at > len(self.data) \
                or g.field_data_off < 0 \
                or g.field_data_count < 0:
            raise ValueError(
                "field-data block [%d, %d) runs past the "
                "template (%d bytes)"
                % (g.field_data_off, insert_at,
                   len(self.data)))
        if not insert_at <= g.field_indices_off \
                <= g.list_indices_off:
            raise ValueError(
                "GFF sections out of append order "
                "(field-data ends %d, field-indices %d, "
                "list-indices %d); refusing to shift"
                % (insert_at, g.field_indices_off,
                   g.list_indices_off))
        shift = len(payload)
        for what, value in (
                ("field_data_count",
                 g.field_data_count + shift),
                ("field_indices_off",
                 g.field_indices_off + shift),
                ("list_indices_off",
                 g.list_indices_off + shift)):
            if value > 0xFFFFFFFF:
                raise ValueError(
                    "%s overflows 32 bits on append" % what)
        self.data[insert_at:insert_at] = payload
        struct.pack_into("<I", self.data, 36,
                         g.field_data_count + shift)
        struct.pack_into("<I", self.data, 40,
                         g.field_indices_off + shift)
        struct.pack_into("<I", self.data, 48,
                         g.list_indices_off + shift)
        self.gff = GFF(bytes(self.data))
        self.appended_bytes += shift
        return g.field_data_count

    def set_name(self, field_label, new_name):
        """Replace the language-0 entry of a root
        CExoLocString field, keeping any other language
        entries and clearing the strref (see the module
        docstring). Any byte length."""
        _validate_text(new_name, field_label,
                       MAX_NAME_BYTES, True)
        g = self.gff
        fields = self._fields(0)
        if field_label not in fields:
            raise KeyError("no %s field" % field_label)
        fi, ftype, doo = fields[field_label]
        if ftype != 12:
            raise TypeError("%s is not a CExoLocString"
                            % field_label)
        _strref, subs = g.locstring_value(doo)
        # Duplicate language entries (lang-0 above all)
        # are a shape chargen never writes; verify used
        # to read only the first (#457 class 4). Kept
        # entries are validated, not carried blind.
        langs = [lang for lang, _t in subs]
        if len(set(langs)) != len(langs):
            raise ValueError(
                "%s has duplicate language entries %r; "
                "refusing" % (field_label, langs))
        for lang, text in subs:
            if not 0 <= lang <= 0x7FFFFFFF:
                raise ValueError(
                    "%s language id %d out of range"
                    % (field_label, lang))
            _validate_text(text, field_label + " entry",
                           MAX_NAME_BYTES, True)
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

    def set_tag(self, value):
        _validate_tag(value)
        g = self.gff
        insert_at = g.field_data_off + g.field_data_count
        if insert_at > len(self.data):
            raise ValueError(
                "field-data block ends past the template")
        shift = 4 + len(value.encode("utf-8"))
        if g.field_data_count + shift > 0xFFFFFFFF:
            raise ValueError("field_data_count overflows "
                             "32 bits on append")
        old = super().set_tag(value)
        self.appended_bytes += shift
        return old


def build_character(template, first_name, last_name="",
                    class_id=None, tag=None):
    """Return the bytes of a fresh level-1 character
    built from the template .bic bytes. See the module
    docstring for what is and is not changed."""
    _validate_first_name(first_name)
    _validate_last_name(last_name)
    _validate_tag(tag)
    if class_id is not None:
        class_id = _validate_class_id(class_id)
    if not isinstance(template, (bytes, bytearray)) \
            or len(template) > MAX_TEMPLATE_BYTES:
        raise ValueError("template must be bytes of at "
                         "most %d bytes"
                         % MAX_TEMPLATE_BYTES)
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
    lvl_stat = g.list_struct_indices(doo)[0]
    _check_no_duplicate_labels(ed, lvl_stat, "LvlStatList[0]")
    lvl = _scalar(ed, "ClassList[0].ClassLevel")
    if lvl != 1:
        raise ValueError("template ClassLevel is %d, not 1"
                         % lvl)
    # Played-state census (#457 class 3): refuse what
    # cannot be reset, reset+verify the rest below.
    _census_played_state(ed, [0, first_class])
    # Companion/familiar name+type are chargen choices,
    # not played state, and carry as the template build.
    # Type-pin every scalar read/written below before
    # any edit (#457 class 5).
    for path in ("Experience", "Gold"):
        _scalar(ed, path)
    if class_id is not None:
        _scalar(ed, "ClassList[0].Class")
        _scalar(ed, "LvlStatList[0].LvlStatClass")
    max_hp = None
    if "MaxHitPoints" in root:
        max_hp = _scalar(ed, "MaxHitPoints")
        if max_hp < 1:
            raise ValueError("template MaxHitPoints %d; "
                             "refusing a dead rig" % max_hp)
    hp_labels = [label for label in
                 ("CurrentHitPoints", "HitPoints",
                  "PregameCurrent") if label in root]
    for label in hp_labels:
        _scalar(ed, label)
    if hp_labels and max_hp is None:
        raise ValueError("template has hit-point fields "
                         "but no MaxHitPoints to reset to")
    skill_points = None
    if "SkillPoints" in root:
        skill_points = _scalar(ed, "SkillPoints")
        lvl_fields = ed._fields(lvl_stat)
        if "SkillPoints" in lvl_fields:
            granted = _scalar(
                ed, "LvlStatList[0].SkillPoints")
            if skill_points > granted:
                raise ValueError(
                    "template SkillPoints %d exceeds the "
                    "level-1 grant %d (played state); "
                    "refusing" % (skill_points, granted))
    class_labels = set(ed._fields(first_class))
    if "FactionID" in root:
        _scalar(ed, "FactionID")

    ed.set_name("FirstName", first_name)
    ed.set_name("LastName", last_name)
    if class_id is not None:
        ed.set_scalar("ClassList[0].Class", class_id)
        ed.set_scalar("LvlStatList[0].LvlStatClass",
                      class_id)
    ed.set_scalar("Experience", 0)
    ed.set_scalar("Gold", 0)
    # Damaged/played state resets to the fresh values.
    for label in hp_labels:
        ed.set_scalar(label, max_hp)
    if "FactionID" in root:
        ed.set_scalar("FactionID", 9)
    if tag is not None:
        ed.set_tag(tag)
    # A fresh upload must arrive itemless (StrRef 9174,
    # see the docstring): empty the item lists last,
    # after every append-style edit, so the list-indices
    # rebuild is the final structural change.
    present = {label for _fi, label, _doo, _m
               in ed._all_list_fields()}
    for label in ("ItemList", "Equip_ItemList",
                  "MemorizedList0", "MemorizedList1"):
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
        got = [t for lang, t in subs if lang == 0]
        if got != [want]:
            raise AssertionError("%s reads %r, want %r"
                                 % (label, got, want))
    for label in ("Experience", "Gold"):
        if _scalar(root2, label) != 0:
            raise AssertionError("%s was not zeroed" % label)
    for label in hp_labels:
        if _scalar(root2, label) != max_hp:
            raise AssertionError("%s was not reset" % label)
    if "FactionID" in f2 and _scalar(root2, "FactionID") != 9:
        raise AssertionError("FactionID was not reset")
    if skill_points is not None and _scalar(
            root2, "SkillPoints") != skill_points:
        raise AssertionError("SkillPoints changed")
    for label in ("MemorizedList0", "MemorizedList1"):
        if label in class_labels and len(_list_members(
                root2, "ClassList[0]." + label)) != 0:
            raise AssertionError("%s was not emptied" % label)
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
    if g2.field_data_count != g.field_data_count \
            + ed.appended_bytes:
        raise AssertionError(
            "field-data growth %d does not match appended "
            "bytes %d" % (g2.field_data_count
                          - g.field_data_count,
                          ed.appended_bytes))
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
            if ftype != 15:
                raise TypeError("%s is not a list" % path)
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
    _pin_type(parse_path(path)[-1][0], ftype)
    return ed.gff.scalar_value(ftype, doo)


def _list_field_values(ed, path, field):
    values = []
    for si in _list_members(ed, path):
        _fi, ftype, doo = ed._fields(si)[field]
        _pin_type(field, ftype)
        values.append(ed.gff.scalar_value(ftype, doo))
    return values


def build_wizard_rig(template, first_name="Rig",
                     last_name="Wizard", tag="RGX_WIZ1"):
    """Return the bytes of a fresh Wizard-1 rig .bic
    downgraded from a genuine Wizard-2 template sheet.
    See the module docstring for exactly what is rewound
    and what is kept as chargen wrote it."""
    _validate_first_name(first_name)
    _validate_last_name(last_name)
    _validate_tag(tag)
    if not isinstance(template, (bytes, bytearray)) \
            or len(template) > MAX_TEMPLATE_BYTES:
        raise ValueError("template must be bytes of at "
                         "most %d bytes"
                         % MAX_TEMPLATE_BYTES)
    ed = Builder(template)
    g0 = ed.gff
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
    # KnownList0 (cantrips) pins to the level-1 record
    # exactly (#457 class 1): a level-2 cantrip tail, or
    # any KnownListN past 1, refuses instead of shipping
    # spells chargen at level 1 did not grant.
    class_si = _list_members(ed, "ClassList")[0]
    _census_played_state(ed, [0, class_si])
    lvl_records = _list_members(ed, "LvlStatList")
    lvl1_fields = ed._fields(lvl_records[0])
    if "KnownList0" not in lvl1_fields:
        raise ValueError("level-1 record carries no "
                         "KnownList0 to pin cantrips to")
    lvl1_known0 = _list_field_values(
        ed, "LvlStatList[0].KnownList0", "Spell")
    class_known0 = _list_field_values(
        ed, "ClassList[0].KnownList0", "Spell")
    if class_known0 != lvl1_known0:
        raise ValueError(
            "template KnownList0 %r does not match the "
            "level-1 record %r; refusing a cantrip tail "
            "chargen did not grant"
            % (class_known0, lvl1_known0))
    lvl2_fields = ed._fields(lvl_records[1])
    if "KnownList0" in lvl2_fields and _list_field_values(
            ed, "LvlStatList[1].KnownList0", "Spell"):
        raise ValueError(
            "level-2 record claims KnownList0 picks the "
            "class list does not carry; inconsistent "
            "template, refusing")
    # Level-1 truth comes from the level-1 record, not
    # from a spec table: root ranks/points rewind to it.
    lvl1_ranks = _list_field_values(
        ed, "LvlStatList[0].SkillList", "Rank")
    root_ranks = _list_field_values(ed, "SkillList", "Rank")
    if len(root_ranks) != len(lvl1_ranks):
        raise ValueError(
            "root SkillList has %d ranks, level-1 record "
            "%d; refusing a partial rewind"
            % (len(root_ranks), len(lvl1_ranks)))
    lvl1_points = _scalar(ed, "LvlStatList[0].SkillPoints")
    con_mod = (_scalar(ed, "Con") - 10) // 2
    dex_mod = (_scalar(ed, "Dex") - 10) // 2
    wis_mod = (_scalar(ed, "Wis") - 10) // 2
    hp = 4 + con_mod  # Wizard d4, max at level 1
    if hp < 1:
        raise ValueError("template Con %d gives level-1 "
                         "HP %d; refusing to build a dead "
                         "rig" % (_scalar(ed, "Con"), hp))
    # Saves are absolute, never assumed (#457 class 2):
    # Wizard bases Fort/Ref 0 at both levels, Will 3 at
    # level 2 -> 2 at level 1, plus the ability mod.
    # Non-zero save bonuses are played effect residue.
    root_fields = ed._fields(0)
    for bonus in ("willbonus", "fortbonus", "refbonus"):
        if bonus in root_fields and _scalar(ed, bonus) != 0:
            raise ValueError(
                "template %s is non-zero (played effect "
                "residue); refusing" % bonus)
    will = _scalar(ed, "WillSaveThrow")
    if will != 3 + wis_mod:
        raise ValueError(
            "template WillSaveThrow %d is not the genuine "
            "Wizard-2 value %d; refusing" % (will, 3 + wis_mod))
    fort_want = con_mod
    ref_want = dex_mod
    will_want = 2 + wis_mod
    for path in ("Experience", "Gold", "BaseAttackBonus",
                 "FactionID", "SkillPoints",
                 "CurrentHitPoints", "HitPoints",
                 "MaxHitPoints", "FortSaveThrow",
                 "RefSaveThrow"):
        _scalar(ed, path)
    _check_no_duplicate_labels(ed, class_si, "ClassList[0]")
    class_labels = set(ed._fields(class_si))
    root_labels = set(root_fields)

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
    if "PregameCurrent" in root_labels:
        _scalar(ed, "PregameCurrent")
        ed.set_scalar("PregameCurrent", hp)
    ed.set_scalar("BaseAttackBonus", 0)
    ed.set_scalar("WillSaveThrow", will_want)
    ed.set_scalar("FortSaveThrow", fort_want)
    ed.set_scalar("RefSaveThrow", ref_want)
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
        ("WillSaveThrow", will_want), ("FactionID", 9),
        ("FortSaveThrow", fort_want),
        ("RefSaveThrow", ref_want),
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
    if _list_field_values(ed2, "ClassList[0].KnownList0",
                          "Spell") != lvl1_known0:
        raise AssertionError("KnownList0 mismatch")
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
        got = [t for lang, t in subs if lang == 0]
        if got != [want]:
            raise AssertionError("%s reads %r, want %r"
                                 % (label, got, want))
    if tag is not None and g2.string_value(
            f2["Tag"][2]) != tag:
        raise AssertionError("Tag was not set")
    if g2.field_data_count != g0.field_data_count \
            + ed.appended_bytes:
        raise AssertionError(
            "field-data growth does not match appended "
            "bytes")
    return bytes(ed.data)



def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = argv[1], argv[2]
    if src.startswith("--") or dst.startswith("--"):
        print("template/output paths must not look like "
              "options", file=sys.stderr)
        return 2
    if os.path.realpath(src) == os.path.realpath(dst):
        print("output must not overwrite the template %s"
              % _scrub(src), file=sys.stderr)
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
            value = argv[i + 1]
            if value.startswith("--"):
                print("option %r value %s looks like an "
                      "option; refusing"
                      % (op, _scrub(value)), file=sys.stderr)
                return 2
            opts[op[2:]] = value
            i += 2
        elif op == "--wizard-rig":
            if "wizard-rig" in opts:
                print("duplicate option %r" % op,
                      file=sys.stderr)
                return 2
            opts["wizard-rig"] = True
            i += 1
        else:
            print("unknown option %s" % _scrub(op),
                  file=sys.stderr)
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
            print("--class must be an int in 0..255, got %s"
                  % _scrub(opts["class"]), file=sys.stderr)
            return 2
    if not opts.get("wizard-rig") and "first" not in opts:
        print("--first is required", file=sys.stderr)
        return 2
    try:
        # Regular-file + size caps (#457 class 7): a FIFO
        # src would block on open, a symlink dst would
        # write wherever it points.
        src_stat = os.stat(src)
        if not stat.S_ISREG(src_stat.st_mode):
            print("template %s is not a regular file"
                  % _scrub(src), file=sys.stderr)
            return 2
        if src_stat.st_size > MAX_TEMPLATE_BYTES:
            print("template exceeds %d bytes"
                  % MAX_TEMPLATE_BYTES, file=sys.stderr)
            return 2
        if os.path.islink(dst):
            print("output %s is a symlink; refusing"
                  % _scrub(dst), file=sys.stderr)
            return 2
        if os.path.exists(dst) and not stat.S_ISREG(
                os.stat(dst).st_mode):
            print("output %s is not a regular file"
                  % _scrub(dst), file=sys.stderr)
            return 2
        with open(src, "rb") as fh:
            template = fh.read(MAX_TEMPLATE_BYTES + 1)
        if len(template) > MAX_TEMPLATE_BYTES:
            print("template exceeds %d bytes"
                  % MAX_TEMPLATE_BYTES, file=sys.stderr)
            return 2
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
        print("bic_builder: %s" % _scrub(exc),
              file=sys.stderr)
        return 1
    print("wrote %s (%d bytes) from %s: %s siblings=%s"
          % (_scrub(dst), len(out), _scrub(src),
             _scrub(what), SIBLING_IDENTITY))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
