#!/usr/bin/env python3
"""Rebuild a GFF (.bic) adding SpecAbilityList entries / feats.

gff_edit.py patches scalars in place; it cannot add a label, a
struct, or a list element. This tool does the structural edit
by full rebuild: labels/structs/fields are re-emitted with the
additions, the field-data block is preserved verbatim (so every
existing field-data offset stays valid), and the field/list
indices blocks are recomputed. A no-op rebuild is dump-identical
to the input (verified on fixtures/bic/legalplayer1.bic).

Why: the SLA live-fire hunt (#89, 2026-12-15). Created harper
(class 28, feats 441/442) and assassin (30, 468/469) .bics
carrying a native-shape SpecAbilityList (struct type 4, Spell
WORD / SpellFlags BYTE / SpellCasterLevel BYTE - shape verified
against air001.utc) are accepted by ELC and class+feats survive
the save, but the PC load path ignores SpecAbilityList and the
save writer strips it: player_cast_spell_like fires silent.
The grant route is in-world (rougaroux rgx_sla_grant.nss,
NWNX_Creature_AddSpecialAbility). This builder remains the way
to stage such .bics and to prove that negative.

Values are validated against their on-disk types before any
mutation: an out-of-range spell/feat/set value is refused
instead of truncating silently on readback, --set only touches
inline integer scalars, and a feat add that cannot land in both
the root and level FeatLists refuses instead of half-adding.
Residual hardening (#294): shared root/level list fields and
shared --set targets refuse, half-added feats are completed
rather than duplicated, Feat/spec entries are type-strict and
duplicate-checked, dangling struct/field-data references refuse
at load, the output is semantically verified against the
builder state, and the write is atomic with input-clobber
refusal.

Usage:
    python3 gff_rebuild.py <in.bic> <out.bic> \
        [--spec SPELL:FLAGS:CASTER_LEVEL ...] \
        [--feat ID ...] [--set LABEL=VALUE ...]
"""
import os
import struct
import sys
import tempfile

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from gff_dump import GFF, HEADER, STRUCT, FIELD, TYPE_NAMES  # noqa: E402

# Inline integer scalar types and their value ranges. Types 6/7
# (DWORD64/INT64) and 8/9 (FLOAT/DOUBLE) keep their payload in
# the field-data block, so the field slot is an offset, not a
# value -- --set must never write into it.
INT_RANGES = {
    0: (0, 0xFF),            # BYTE
    1: (-0x80, 0x7F),        # CHAR
    2: (0, 0xFFFF),          # WORD
    3: (-0x8000, 0x7FFF),    # SHORT
    4: (0, 0xFFFFFFFF),      # DWORD
    5: (-0x80000000, 0x7FFFFFFF),  # INT
}


def _check_int(name, value, lo, hi):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("%s must be an int, got %r" % (name, value))
    if not lo <= value <= hi:
        raise ValueError("%s %d out of range %d..%d"
                         % (name, value, lo, hi))
    return value


def _check_label(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 16:
        raise ValueError("label must be 1..16 chars, got %r" % (name,))
    if any(not 0x20 <= ord(c) < 0x7F for c in name):
        raise ValueError(
            "label %r is not printable ASCII; it would not "
            "survive the 16-byte label slot" % (name,))
    return name


class Rebuilder:
    def __init__(self, data):
        g = GFF(data)
        if g.struct_count < 1:
            raise ValueError("GFF has no root struct")
        for lab in g.labels:
            try:
                lab.encode("ascii")
            except UnicodeEncodeError:
                raise ValueError(
                    "label %r is not ASCII; rebuild cannot "
                    "re-emit it" % (lab,)) from None
        for fi, (_t, li, _doo) in enumerate(g.fields):
            if li >= g.label_count:
                raise ValueError(
                    "field %d references label %d, past the %d "
                    "labels present" % (fi, li, g.label_count))
        # Dangling references must not pass through verbatim:
        # type-14 slots are struct indices, and types whose
        # payload lives in the field-data block (6/7/9 scalars,
        # 10-13 variable) carry offsets into it. The gff_dump
        # accessors bounds-check each payload shape.
        for fi, (t, _li, doo) in enumerate(g.fields):
            if t == 14:
                if doo >= g.struct_count:
                    raise ValueError(
                        "field %d references struct %d, past the "
                        "%d structs present"
                        % (fi, doo, g.struct_count))
            elif t in (6, 7, 9):
                g.scalar_value(t, doo)
            elif t == 10:
                g.string_value(doo)
            elif t == 11:
                g.resref_value(doo)
            elif t == 12:
                g.locstring_value(doo)
            elif t == 13:
                g.void_value(doo)
        self.file_type, self.file_version = g.file_type, g.file_version
        self.labels = list(g.labels)
        self.structs = [[t, g.struct_field_indices(i)]
                        for i, (t, _doo, _c) in enumerate(g.structs)]
        self.fields = [[t, li, doo] for (t, li, doo) in g.fields]
        self.field_data = data[g.field_data_off:
                               g.field_data_off + g.field_data_count]
        self.lists = {}
        for i, (t, _li, doo) in enumerate(g.fields):
            if t == 15:
                self.lists[i] = g.list_struct_indices(doo)

    def label_idx(self, name):
        _check_label(name)
        if name in self.labels:
            return self.labels.index(name)
        self.labels.append(name)
        return len(self.labels) - 1

    def add_field(self, ftype, label, doo):
        _check_int("field type", ftype, 0, 15)
        _check_int("field data-or-offset", doo, 0, 0xFFFFFFFF)
        self.fields.append([ftype, self.label_idx(label), doo])
        return len(self.fields) - 1

    def add_struct(self, stype, field_idxs):
        _check_int("struct type", stype, 0, 0xFFFFFFFF)
        self.structs.append([stype, list(field_idxs)])
        return len(self.structs) - 1

    def root_fields(self):
        out = {}
        for i in self.structs[0][1]:
            label = self.labels[self.fields[i][1]]
            if label in out:
                raise ValueError(
                    "root has duplicate fields labelled %r; "
                    "refusing to guess which one" % (label,))
            out[label] = i
        return out

    def root_field(self, label):
        """The single root field index for label; refuse missing
        or duplicate (last-win would patch the wrong field)."""
        hits = [i for i in self.structs[0][1]
                if self.labels[self.fields[i][1]] == label]
        if not hits:
            raise ValueError("no root field labelled %r" % (label,))
        if len(hits) > 1:
            raise ValueError(
                "root has %d fields labelled %r; refusing to "
                "guess which one" % (len(hits), label))
        return hits[0]

    def _list_field(self, label, field_idx=None):
        fi = self.root_field(label) if field_idx is None else field_idx
        if self.fields[fi][0] != 15 or fi not in self.lists:
            raise ValueError(
                "%s is type %s, not a List" % (
                    label, TYPE_NAMES.get(self.fields[fi][0],
                                          self.fields[fi][0])))
        return fi

    def set_scalar_root(self, label, value):
        fi = self.root_field(label)
        ftype = self.fields[fi][0]
        if ftype not in INT_RANGES:
            raise ValueError(
                "%s is type %s, not an inline integer scalar; "
                "--set would corrupt it" % (
                    label, TYPE_NAMES.get(ftype, ftype)))
        lo, hi = INT_RANGES[ftype]
        _check_int(label, value, lo, hi)
        shared = [si for si in range(1, len(self.structs))
                  if fi in self.structs[si][1]]
        if shared:
            raise ValueError(
                "%s field %d is also referenced by non-root "
                "struct(s) %s; a root-only set would patch "
                "them too" % (label, fi, shared))
        self.fields[fi][2] = value & 0xFFFFFFFF

    def add_spec_ability(self, spell, flags, caster_level):
        _check_int("Spell", spell, 0, 0xFFFF)
        _check_int("SpellFlags", flags, 0, 0xFF)
        _check_int("SpellCasterLevel", caster_level, 0, 0xFF)
        existing = None
        if any(self.labels[self.fields[i][1]] == "SpecAbilityList"
               for i in self.structs[0][1]):
            existing = self._list_field("SpecAbilityList")
            if (spell, flags, caster_level) in \
                    self._spec_triples(existing):
                raise ValueError(
                    "spec ability %d:%d:%d already in "
                    "SpecAbilityList; refusing a duplicate"
                    % (spell, flags, caster_level))
        f1 = self.add_field(2, "Spell", spell)
        f2 = self.add_field(0, "SpellFlags", flags)
        f3 = self.add_field(0, "SpellCasterLevel", caster_level)
        s = self.add_struct(4, [f1, f2, f3])
        if existing is not None:
            self.lists[existing].append(s)
        else:
            lf = self.add_field(15, "SpecAbilityList", 0)
            self.lists[lf] = [s]
            self.structs[0][1].append(lf)
        return s

    def _spec_triples(self, list_fi):
        want = (("Spell", 2), ("SpellFlags", 0),
                ("SpellCasterLevel", 0))
        triples = []
        for s in self.lists[list_fi]:
            vals = []
            for label, ftype in want:
                hits = [fi for fi in self.structs[s][1]
                        if self.labels[self.fields[fi][1]] == label]
                if len(hits) != 1 or \
                        self.fields[hits[0]][0] != ftype:
                    raise ValueError(
                        "SpecAbilityList struct %d must carry "
                        "exactly one %s field of type %s"
                        % (s, label, TYPE_NAMES[ftype]))
                vals.append(self.fields[hits[0]][2])
            triples.append(tuple(vals))
        return triples

    def _feat_ids(self, list_fi):
        ids = []
        for s in self.lists[list_fi]:
            hits = [fi for fi in self.structs[s][1]
                    if self.labels[self.fields[fi][1]] == "Feat"]
            if len(hits) != 1 or self.fields[hits[0]][0] != 2:
                raise ValueError(
                    "FeatList struct %d must carry exactly one "
                    "Feat field of type WORD" % s)
            ids.append(self.fields[hits[0]][2])
        return ids

    def add_feat(self, feat):
        _check_int("Feat", feat, 0, 0xFFFF)
        # Resolve every landing spot before mutating, so a
        # missing level FeatList cannot half-add the feat.
        root_list = self._list_field("FeatList")
        lvl_list = self._list_field("LvlStatList")
        if not self.lists[lvl_list]:
            raise ValueError("LvlStatList is empty; no level "
                             "struct to carry the feat")
        lvl_struct = self.lists[lvl_list][0]
        lvl_hits = [fi for fi in self.structs[lvl_struct][1]
                    if self.labels[self.fields[fi][1]] == "FeatList"]
        if len(lvl_hits) != 1:
            raise ValueError(
                "first LvlStatList struct has %d FeatList "
                "fields, expected 1" % len(lvl_hits))
        lvl_feat_list = self._list_field("FeatList", lvl_hits[0])
        if len({root_list, lvl_list, lvl_feat_list}) != 3:
            raise ValueError(
                "root FeatList, LvlStatList and level FeatList "
                "must be distinct fields (got %d, %d, %d); a "
                "shared field would land the feat twice in one "
                "list" % (root_list, lvl_list, lvl_feat_list))
        in_root = feat in self._feat_ids(root_list)
        in_lvl = feat in self._feat_ids(lvl_feat_list)
        if in_root and in_lvl:
            raise ValueError(
                "feat %d already in both root and level "
                "FeatLists" % feat)

        def feat_struct():
            f = self.add_field(2, "Feat", feat)
            return self.add_struct(1, [f])
        # Complete a half-added feat: add only where missing.
        if not in_root:
            self.lists[root_list].append(feat_struct())
        if not in_lvl:
            self.lists[lvl_feat_list].append(feat_struct())

    def build(self):
        field_indices = []
        struct_recs = []
        for stype, fidxs in self.structs:
            if len(fidxs) == 1:
                struct_recs.append((stype, fidxs[0], 1))
            elif len(fidxs) == 0:
                struct_recs.append((stype, 0, 0))
            else:
                off = len(field_indices) * 4
                field_indices.extend(fidxs)
                struct_recs.append((stype, off, len(fidxs)))
        list_indices = []
        fields = [list(f) for f in self.fields]
        for fi, elems in self.lists.items():
            off = len(list_indices) * 4
            list_indices.append(len(elems))
            list_indices.extend(elems)
            fields[fi][2] = off
        struct_off = HEADER.size
        field_off = struct_off + len(struct_recs) * 12
        label_off = field_off + len(fields) * 12
        field_data_off = label_off + len(self.labels) * 16
        field_indices_off = field_data_off + len(self.field_data)
        list_indices_off = field_indices_off + len(field_indices) * 4
        out = bytearray()
        out += HEADER.pack(
            self.file_type, self.file_version,
            struct_off, len(struct_recs), field_off, len(fields),
            label_off, len(self.labels),
            field_data_off, len(self.field_data),
            field_indices_off, len(field_indices) * 4,
            list_indices_off, len(list_indices) * 4)
        for r in struct_recs:
            out += STRUCT.pack(*r)
        for t, li, doo in fields:
            out += FIELD.pack(t, li, doo)
        for lab in self.labels:
            raw = lab.encode("ascii")
            if len(raw) > 16:
                raise ValueError("label %r exceeds 16 bytes" % (lab,))
            out += raw + b"\x00" * (16 - len(raw))
        out += self.field_data
        for v in field_indices:
            out += struct.pack("<I", v)
        for v in list_indices:
            out += struct.pack("<I", v)
        return bytes(out)

    def verify_output(self, out):
        """Re-parse built bytes and compare semantically
        against this builder state; a bare re-parse would pass
        output that dropped or altered a record."""
        other = Rebuilder(out)
        problems = []
        if (other.file_type, other.file_version) != \
                (self.file_type, self.file_version):
            problems.append("file type/version")
        if other.labels != self.labels:
            problems.append("labels")
        if other.structs != self.structs:
            problems.append("structs")
        if other.field_data != self.field_data:
            problems.append("field-data")
        if other.lists != self.lists:
            problems.append("lists")
        # List fields carry a recomputed offset in the output;
        # their membership is compared via lists above.
        mine = [[t, li, 0 if t == 15 else doo]
                for t, li, doo in self.fields]
        theirs = [[t, li, 0 if t == 15 else doo]
                  for t, li, doo in other.fields]
        if theirs != mine:
            problems.append("fields")
        if problems:
            raise ValueError(
                "verify re-parse mismatch: %s"
                % ", ".join(problems))


def _usage():
    print("usage: gff_rebuild.py <in.bic> <out.bic> "
          "[--spec SPELL:FLAGS:CASTER_LEVEL ...] "
          "[--feat ID ...] [--set LABEL=VALUE ...]",
          file=sys.stderr)
    return 2


def main(argv):
    if len(argv) < 3:
        return _usage()
    same = os.path.realpath(argv[2]) == os.path.realpath(argv[1])
    if not same and os.path.exists(argv[2]):
        try:
            same = os.path.samefile(argv[2], argv[1])
        except OSError:
            same = False
    if same:
        print("gff_rebuild: output %s is the input file; "
              "refusing to clobber it" % argv[2], file=sys.stderr)
        return 1
    try:
        with open(argv[1], "rb") as fh:
            data = fh.read()
        rb = Rebuilder(data)
    except (OSError, ValueError) as exc:
        print("gff_rebuild: %s" % exc, file=sys.stderr)
        return 1
    args = argv[3:]
    while args:
        op, args = args[0], args[1:]
        if op not in ("--spec", "--feat", "--set"):
            print("gff_rebuild: unknown op %s" % op, file=sys.stderr)
            return _usage()
        if not args:
            print("gff_rebuild: %s needs a value" % op,
                  file=sys.stderr)
            return _usage()
        value, args = args[0], args[1:]
        # Parse first (usage errors, exit 2), then apply
        # (refused values, exit 1, nothing written).
        try:
            if op == "--spec":
                parts = value.split(":")
                if len(parts) != 3:
                    raise ValueError("shape")
                parsed = tuple(int(x) for x in parts)
            elif op == "--feat":
                parsed = (int(value),)
            else:
                label, sep, raw = value.partition("=")
                if not sep or not label:
                    raise ValueError("shape")
                parsed = (label, int(raw))
        except ValueError:
            print("gff_rebuild: bad %s value %r" % (op, value),
                  file=sys.stderr)
            return _usage()
        try:
            if op == "--spec":
                rb.add_spec_ability(*parsed)
            elif op == "--feat":
                rb.add_feat(*parsed)
            else:
                rb.set_scalar_root(*parsed)
        except ValueError as exc:
            print("gff_rebuild: %s" % exc, file=sys.stderr)
            return 1
    try:
        out = rb.build()
        rb.verify_output(out)
        # Atomic: temp file in the target directory, fsync,
        # replace. A failed write leaves any prior output intact.
        target_dir = os.path.dirname(
            os.path.abspath(argv[2]))
        fd, tmp = tempfile.mkstemp(dir=target_dir,
                                   prefix=".gff_rebuild-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(out)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, argv[2])
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except (OSError, ValueError, struct.error) as exc:
        print("gff_rebuild: %s" % exc, file=sys.stderr)
        return 1
    print("wrote %s (%d bytes)" % (argv[2], len(out)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
