#!/usr/bin/env python3
"""Spell census of a .bic: HitPoints, class entries, and the
KnownList0..9 / MemorizedList0..9 contents of each (#376).

Absent and empty lists print distinctly, field types are checked
(List for lists, inline scalar for Spell/Ready/MetaMagic/Class/
ClassLevel/HitPoints), duplicate labels and entry structs with
no Spell refuse, and the census is built whole before printing
so a malformed file never leaves a partial census that reads as
complete. The GFF parser resolves relative to this script's repo
and both paths are named in the header.
"""
import os
import sys

_TOOLS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from gff_dump import GFF  # noqa: E402

FT_LIST = 15
INLINE_SCALAR_TYPES = frozenset(range(10))  # BYTE..DOUBLE


def fields_of(g, sidx):
    out = {}
    for fi in g.struct_field_indices(sidx):
        ftype, label_idx, doff = g.fields[fi]
        label = g.labels[label_idx]
        if label in out:
            raise ValueError(
                "duplicate label %r in struct %d; refusing "
                "last-wins census" % (label, sidx))
        out[label] = (ftype, doff)
    return out


def _require(fields, name, where):
    if name not in fields:
        raise ValueError("%s missing required field %r" % (where, name))
    return fields[name]


def scalar(g, fields, name, where):
    ftype, doff = _require(fields, name, where)
    if ftype not in INLINE_SCALAR_TYPES:
        raise ValueError(
            "%s field %r has type %d, not an inline scalar; "
            "refusing to read an offset as a value"
            % (where, name, ftype))
    return g.scalar_value(ftype, doff)


def _list_entries(g, fields, name, where):
    ftype, doff = _require(fields, name, where)
    if ftype != FT_LIST:
        raise ValueError(
            "%s field %r has type %d, not List (15); refusing "
            "to read a scalar as a list offset" % (where, name, ftype))
    return g.list_struct_indices(doff)


def census_lines(g):
    lines = []
    root = fields_of(g, 0)
    lines.append("HitPoints = %s" % scalar(g, root, "HitPoints", "root"))
    class_entries = _list_entries(g, root, "ClassList", "root")
    for ci, sidx in enumerate(class_entries):
        f = fields_of(g, sidx)
        where = "class entry %d" % ci
        lines.append("Class entry %d: Class=%s ClassLevel=%s" % (
            ci, scalar(g, f, "Class", where),
            scalar(g, f, "ClassLevel", where)))
        for kind in ("KnownList", "MemorizedList"):
            for level in range(10):
                lname = "%s%d" % (kind, level)
                if lname not in f:
                    lines.append("%s absent" % lname)
                    continue
                entries = _list_entries(g, f, lname, where)
                spells = []
                for ei, e in enumerate(entries):
                    ef = fields_of(g, e)
                    ewhere = "%s %s entry %d" % (where, lname, ei)
                    # Spell is required: an entry without one is
                    # not a spell and must not inflate the count.
                    row = {"Spell": scalar(g, ef, "Spell", ewhere)}
                    for k in ("Ready", "MetaMagic"):
                        if k in ef:
                            row[k] = scalar(g, ef, k, ewhere)
                    spells.append(row)
                lines.append("%s count=%d %s"
                             % (lname, len(spells), spells))
    return lines


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: bic_spells.py <file.bic>", file=sys.stderr)
        return 2
    path = argv[0]
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        lines = census_lines(GFF(data))
    except (OSError, ValueError) as e:
        print("bic_spells: %s" % e, file=sys.stderr)
        return 1
    print("bic: %s (%d bytes) parser: %s"
          % (path, len(data), os.path.join(_TOOLS, "gff_dump.py")))
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
