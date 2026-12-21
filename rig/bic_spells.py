#!/usr/bin/env python3
"""Spell census of a .bic: HitPoints, class entries, and the
KnownList0..9 / MemorizedList0..9 contents of each (#376, #415).

Absent and empty lists print distinctly. Every censused field
carries a per-field type set and value range (a FLOAT Spell or
a CHAR Ready refuses instead of censusing as fact), duplicate
labels, aliased class/entry structs, duplicate Spell ids in one
list, an empty ClassList, out-of-range spell-list labels
(KnownList10+), unknown spell-entry fields, a memorized entry
with no Ready, and corrupt label/field/struct indices all
refuse by name. The census is built whole before printing so a
malformed file never leaves a partial census that reads as
complete. The GFF parser resolves by realpath relative to this
script, the imported module file must match that path, and the
header names the actual parser file with its sha256 prefix.
"""
import hashlib
import os
import sys

_TOOLS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.realpath(__file__))), "tools")
_PARSER = os.path.join(_TOOLS, "gff_dump.py")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
import gff_dump  # noqa: E402
from gff_dump import GFF  # noqa: E402

if os.path.realpath(gff_dump.__file__) != os.path.realpath(_PARSER):
    raise RuntimeError(
        "bic_spells: imported gff_dump from %r, not the parser "
        "beside this script %r; refusing a named-parser witness "
        "for a parser that did not run"
        % (gff_dump.__file__, _PARSER))

FT_LIST = 15
# GFF scalar type ids (tools/gff_dump.py TYPE_NAMES).
FT_BYTE, FT_WORD, FT_SHORT, FT_DWORD, FT_INT = 0, 2, 3, 4, 5
TYPE_NAMES = {0: "BYTE", 1: "CHAR", 2: "WORD", 3: "SHORT",
              4: "DWORD", 5: "INT", 6: "DWORD64", 7: "INT64",
              8: "FLOAT", 9: "DOUBLE"}
MAX_BIC_BYTES = 16 * 1024 * 1024

# name -> (allowed type ids, min value, max value). Type sets
# cover the shapes real .bic fixtures carry (HitPoints SHORT,
# Class INT, ClassLevel SHORT, Spell WORD, Ready BYTE) plus
# integer neighbours; FLOAT/DOUBLE/CHAR never census.
FIELD_RULES = {
    "HitPoints": (frozenset((FT_WORD, FT_SHORT, FT_DWORD, FT_INT)),
                  -100000, 1000000),
    "Class": (frozenset((FT_BYTE, FT_WORD, FT_SHORT, FT_DWORD,
                         FT_INT)), 0, 255),
    "ClassLevel": (frozenset((FT_BYTE, FT_WORD, FT_SHORT, FT_INT)),
                   1, 60),
    "Spell": (frozenset((FT_WORD, FT_DWORD)), 0, 65535),
    "Ready": (frozenset((FT_BYTE,)), 0, 1),
    # Known metamagic bits: empower/extend/maximize/quicken/
    # silent/still = 0x01..0x20; anything outside refuses.
    "MetaMagic": (frozenset((FT_BYTE,)), 0, 0x3F),
    # Real .bic fixtures carry SpellMetaMagic (BYTE).
    "SpellMetaMagic": (frozenset((FT_BYTE,)), 0, 0x3F),
}
ENTRY_FIELDS = frozenset(
    ("Spell", "Ready", "MetaMagic", "SpellMetaMagic"))


def fields_of(g, sidx):
    if isinstance(sidx, bool) or not isinstance(sidx, int) \
            or sidx < 0:
        raise ValueError("struct index %r is not a non-negative "
                         "int; refusing census" % (sidx,))
    try:
        indices = g.struct_field_indices(sidx)
    except (IndexError, KeyError, TypeError) as e:
        raise ValueError("struct %d field indices unreadable: %s"
                         % (sidx, e))
    out = {}
    for fi in indices:
        if isinstance(fi, bool) or not isinstance(fi, int) \
                or not 0 <= fi < len(g.fields):
            raise ValueError(
                "struct %d references field index %r outside "
                "0..%d; refusing census"
                % (sidx, fi, len(g.fields) - 1))
        ftype, label_idx, doff = g.fields[fi]
        if isinstance(label_idx, bool) \
                or not isinstance(label_idx, int) \
                or not 0 <= label_idx < len(g.labels):
            raise ValueError(
                "struct %d field %d label index %r outside "
                "0..%d; refusing census"
                % (sidx, fi, label_idx, len(g.labels) - 1))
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
    types, lo, hi = FIELD_RULES[name]
    if ftype not in types:
        raise ValueError(
            "%s field %r has type %s (%d), expected %s; refusing "
            "to census it as a %s value"
            % (where, name, TYPE_NAMES.get(ftype, "?"), ftype,
               "/".join(TYPE_NAMES[t] for t in sorted(types)), name))
    try:
        value = g.scalar_value(ftype, doff)
    except (IndexError, KeyError, TypeError) as e:
        raise ValueError("%s field %r unreadable: %s"
                         % (where, name, e))
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            "%s field %r value %r is not an int; refusing census"
            % (where, name, value))
    if not lo <= value <= hi:
        raise ValueError(
            "%s field %r value %d outside %d..%d; refusing "
            "census" % (where, name, value, lo, hi))
    return value


def _list_entries(g, fields, name, where):
    ftype, doff = _require(fields, name, where)
    if ftype != FT_LIST:
        raise ValueError(
            "%s field %r has type %d, not List (15); refusing "
            "to read a scalar as a list offset" % (where, name, ftype))
    try:
        entries = g.list_struct_indices(doff)
    except (IndexError, KeyError, TypeError) as e:
        raise ValueError("%s field %r list unreadable: %s"
                         % (where, name, e))
    return list(entries)


def census_lines(g):
    lines = []
    root = fields_of(g, 0)
    lines.append("HitPoints = %s" % scalar(g, root, "HitPoints", "root"))
    class_entries = _list_entries(g, root, "ClassList", "root")
    if not class_entries:
        raise ValueError(
            "ClassList is empty; a census of no classes is not "
            "a complete census, refusing")
    visited = {0}
    for ci, sidx in enumerate(class_entries):
        if sidx in visited:
            raise ValueError(
                "class entry %d aliases struct %r already "
                "censused; refusing double-count" % (ci, sidx))
        visited.add(sidx)
        f = fields_of(g, sidx)
        where = "class entry %d" % ci
        for label in f:
            for kind in ("KnownList", "MemorizedList"):
                if label.startswith(kind) and label not in [
                        "%s%d" % (kind, n) for n in range(10)]:
                    raise ValueError(
                        "%s carries out-of-range spell list %r; "
                        "the census only walks %s0..9 and would "
                        "miss its spells" % (where, label, kind))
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
                seen_spells = set()
                for ei, e in enumerate(entries):
                    if e in visited:
                        raise ValueError(
                            "%s %s entry %d aliases struct %r "
                            "already censused; refusing "
                            "double-count" % (where, lname, ei, e))
                    visited.add(e)
                    ef = fields_of(g, e)
                    ewhere = "%s %s entry %d" % (where, lname, ei)
                    unknown = sorted(set(ef) - ENTRY_FIELDS)
                    if unknown:
                        raise ValueError(
                            "%s carries unknown field(s) %s; "
                            "refusing a census that ignores them"
                            % (ewhere, ", ".join(unknown)))
                    # Spell is required: an entry without one is
                    # not a spell and must not inflate the count.
                    row = {"Spell": scalar(g, ef, "Spell", ewhere)}
                    if row["Spell"] in seen_spells:
                        raise ValueError(
                            "%s duplicates Spell %d already in "
                            "%s %s; refusing double-count"
                            % (ewhere, row["Spell"], where, lname))
                    seen_spells.add(row["Spell"])
                    if kind == "MemorizedList":
                        # Ready is the cast witness; its absence
                        # is slot-state-unknown, never silent.
                        row["Ready"] = scalar(g, ef, "Ready", ewhere)
                        meta = [k for k in
                                ("MetaMagic", "SpellMetaMagic")
                                if k in ef]
                        if len(meta) > 1:
                            raise ValueError(
                                "%s carries both MetaMagic and "
                                "SpellMetaMagic; refusing an "
                                "ambiguous census" % ewhere)
                        row["MetaMagic"] = (
                            scalar(g, ef, meta[0], ewhere)
                            if meta else "absent")
                    else:
                        for k in ("Ready", "MetaMagic",
                                  "SpellMetaMagic"):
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
            data = fh.read(MAX_BIC_BYTES + 1)
        if len(data) > MAX_BIC_BYTES:
            raise ValueError(
                "input exceeds %d bytes; refusing oversize .bic"
                % MAX_BIC_BYTES)
        lines = census_lines(GFF(data))
    except (OSError, ValueError, IndexError, KeyError,
            TypeError) as e:
        print("bic_spells: %s" % e, file=sys.stderr)
        return 1
    with open(os.path.realpath(gff_dump.__file__), "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()[:16]
    # repr(path): a newline in a filename must not forge lines.
    print("bic: %r (%d bytes) parser: %s sha256:%s"
          % (path, len(data),
             os.path.realpath(gff_dump.__file__), digest))
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
