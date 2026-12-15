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

Usage:
    python3 gff_rebuild.py <in.bic> <out.bic> \
        [--spec SPELL:FLAGS:CASTER_LEVEL ...] \
        [--feat ID ...] [--set LABEL=VALUE ...]
"""
import struct
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from gff_dump import GFF, HEADER, STRUCT, FIELD  # noqa: E402


class Rebuilder:
    def __init__(self, data):
        g = GFF(data)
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
        if name in self.labels:
            return self.labels.index(name)
        self.labels.append(name)
        return len(self.labels) - 1

    def add_field(self, ftype, label, doo):
        self.fields.append([ftype, self.label_idx(label), doo])
        return len(self.fields) - 1

    def add_struct(self, stype, field_idxs):
        self.structs.append([stype, list(field_idxs)])
        return len(self.structs) - 1

    def root_fields(self):
        return {self.labels[self.fields[i][1]]: i
                for i in self.structs[0][1]}

    def set_scalar_root(self, label, value):
        self.fields[self.root_fields()[label]][2] = value

    def add_spec_ability(self, spell, flags, caster_level):
        f1 = self.add_field(2, "Spell", spell)
        f2 = self.add_field(0, "SpellFlags", flags)
        f3 = self.add_field(0, "SpellCasterLevel", caster_level)
        s = self.add_struct(4, [f1, f2, f3])
        root = self.root_fields()
        if "SpecAbilityList" in root:
            self.lists[root["SpecAbilityList"]].append(s)
        else:
            lf = self.add_field(15, "SpecAbilityList", 0)
            self.lists[lf] = [s]
            self.structs[0][1].append(lf)
        return s

    def add_feat(self, feat):
        def feat_struct():
            f = self.add_field(2, "Feat", feat)
            return self.add_struct(1, [f])
        root = self.root_fields()
        self.lists[root["FeatList"]].append(feat_struct())
        lvl_struct = self.lists[root["LvlStatList"]][0]
        for fi in self.structs[lvl_struct][1]:
            if self.labels[self.fields[fi][1]] == "FeatList":
                self.lists[fi].append(feat_struct())
                break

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
            raw = lab.encode("ascii")[:16]
            out += raw + b"\x00" * (16 - len(raw))
        out += self.field_data
        for v in field_indices:
            out += struct.pack("<I", v)
        for v in list_indices:
            out += struct.pack("<I", v)
        return bytes(out)


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    rb = Rebuilder(open(argv[1], "rb").read())
    args = argv[3:]
    while args:
        op, args = args[0], args[1:]
        if op == "--spec":
            spell, flags, cl = (int(x) for x in args[0].split(":"))
            rb.add_spec_ability(spell, flags, cl)
            args = args[1:]
        elif op == "--feat":
            rb.add_feat(int(args[0]))
            args = args[1:]
        elif op == "--set":
            label, value = args[0].split("=", 1)
            rb.set_scalar_root(label, int(value))
            args = args[1:]
        else:
            print("unknown op", op)
            return 2
    out = rb.build()
    GFF(out)  # verify re-parse
    open(argv[2], "wb").write(out)
    print("wrote %s (%d bytes)" % (argv[2], len(out)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
