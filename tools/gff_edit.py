#!/usr/bin/env python3
"""Surgical in-place GFF scalar patcher (NWN .bic and friends).

Usage:
    python3 gff_edit.py <in.bic> <out.bic> --set PATH=VALUE [--set ...]

PATH addresses a scalar field by label navigation:

    SkillList[10].Rank          top-level list, element 10, field Rank
    LvlStatList[0].SkillList[12].Rank
    SkillPoints                 top-level field

Only fields whose payload is stored inline in the field record
(payload size <= 4 bytes: BYTE/CHAR/WORD/SHORT/DWORD/INT/FLOAT)
can be patched; the file layout never changes, so every offset
in the file stays valid and the output differs from the input
only at the patched bytes. Each patch is verified by re-reading
the written file. The tool prints every change it makes.
"""

import struct
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from gff_dump import GFF, SCALAR_FMT, SCALAR_SIZE  # noqa: E402


def parse_path(text):
    parts = []
    for chunk in text.split("."):
        if chunk.endswith("]") and "[" in chunk:
            label, _, idx = chunk[:-1].partition("[")
            parts.append((label, int(idx)))
        else:
            parts.append((chunk, None))
    return parts


class Editor:
    def __init__(self, data):
        self.data = bytearray(data)
        self.gff = GFF(bytes(data))
        self.changes = []

    def _fields(self, struct_idx):
        g = self.gff
        out = {}
        for fi in g.struct_field_indices(struct_idx):
            ftype, label_idx, doo = g.fields[fi]
            out[g.labels[label_idx]] = (fi, ftype, doo)
        return out

    def resolve(self, parts):
        """Walk a parsed path to (field_index, ftype, data_or_off)."""
        struct_idx = 0
        for pos, (label, index) in enumerate(parts):
            fields = self._fields(struct_idx)
            if label not in fields:
                raise KeyError("no field %r in struct %d (has %s)"
                               % (label, struct_idx, sorted(fields)))
            fi, ftype, doo = fields[label]
            last = pos == len(parts) - 1
            if index is None:
                if not last:
                    if ftype != 14:
                        raise TypeError("%s is not a struct field" % label)
                    struct_idx = doo
                    continue
                return fi, ftype, doo
            if ftype != 15:
                raise TypeError("%s is not a list field" % label)
            members = self.gff.list_struct_indices(doo)
            if index >= len(members):
                raise IndexError("%s has %d elements, no [%d]"
                                 % (label, len(members), index))
            struct_idx = members[index]
            if last:
                raise ValueError("path ends at a list element; "
                                 "name a field inside it")
        raise ValueError("empty path")

    def set_scalar(self, path_text, value):
        parts = parse_path(path_text)
        fi, ftype, doo = self.resolve(parts)
        if ftype not in SCALAR_FMT or SCALAR_SIZE[ftype] > 4:
            raise TypeError("%s: field type %d is not an inline scalar"
                            % (path_text, ftype))
        old = self.gff.scalar_value(ftype, doo)
        # The value lives in the field record itself: the
        # DataOrOffset DWORD sits at byte 8 of the 12-byte
        # record (after the type byte, padding, and the label
        # index DWORD); the payload occupies its low bytes.
        rec_off = self.gff.field_off + fi * 12 + 8
        raw = struct.pack(SCALAR_FMT[ftype], value)
        self.data[rec_off:rec_off + len(raw)] = raw
        self.changes.append((path_text, ftype, old, value))
        return old

    def verify(self):
        g2 = GFF(bytes(self.data))
        for path_text, ftype, old, value in self.changes:
            parts = parse_path(path_text)
            ed = Editor.__new__(Editor)
            ed.gff = g2
            ed.data = self.data
            fi, ft2, doo = ed.resolve(parts)
            got = g2.scalar_value(ft2, doo)
            if got != value:
                raise AssertionError("%s: wrote %r, read back %r"
                                     % (path_text, value, got))


def main(argv):
    if len(argv) < 4:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = argv[1], argv[2]
    sets = []
    i = 3
    while i < len(argv):
        if argv[i] != "--set" or i + 1 >= len(argv):
            print("expected --set PATH=VALUE", file=sys.stderr)
            return 2
        path, _, val = argv[i + 1].partition("=")
        sets.append((path, int(val, 0)))
        i += 2
    with open(src, "rb") as fh:
        data = fh.read()
    ed = Editor(data)
    for path, val in sets:
        old = ed.set_scalar(path, val)
        print("%s: %s -> %s" % (path, old, val))
    ed.verify()
    with open(dst, "wb") as fh:
        fh.write(ed.data)
    diff = sum(1 for a, b in zip(data, ed.data) if a != b)
    print("wrote %s (%d bytes, %d byte(s) differ from %s)"
          % (dst, len(ed.data), diff, src))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
