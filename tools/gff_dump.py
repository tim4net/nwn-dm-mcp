#!/usr/bin/env python3
"""Minimal stdlib GFF (NWN .bic/.git/.are etc.) field dumper.

Usage: python3 gff_dump.py <file.bic> [outfile.txt]

Prints a readable field dump: full scalar values at the top level,
nested structs/lists summarized by field label and type. Large binary
or list payloads are recorded as label/type/size, not raw bytes.
"""

import struct
import sys

HEADER = struct.Struct("<4s4s12I")
STRUCT = struct.Struct("<III")
FIELD = struct.Struct("<B3xII")

TYPE_NAMES = {
    0: "BYTE", 1: "CHAR", 2: "WORD", 3: "SHORT", 4: "DWORD",
    5: "INT", 6: "DWORD64", 7: "INT64", 8: "FLOAT", 9: "DOUBLE",
    10: "CExoString", 11: "ResRef", 12: "CExoLocString", 13: "VOID",
    14: "Struct", 15: "List",
}
# size of inline-scalar payloads; None means variable / in field-data block
SCALAR_SIZE = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 8, 7: 8, 8: 4, 9: 8}
SCALAR_FMT = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i",
              6: "<Q", 7: "<q", 8: "<f", 9: "<d"}

MAX_LIST_ELEMENTS_FULL = 5
MAX_DEPTH_FULL = 2
MAX_STRING = 200


def decode_text(raw):
    return raw.decode("utf-8", errors="replace")


class GFF:
    def __init__(self, data):
        self.data = data
        (self.file_type, self.file_version,
         self.struct_off, self.struct_count,
         self.field_off, self.field_count,
         self.label_off, self.label_count,
         self.field_data_off, self.field_data_count,
         self.field_indices_off, self.field_indices_count,
         self.list_indices_off, self.list_indices_count) = HEADER.unpack_from(data, 0)
        self.structs = [STRUCT.unpack_from(data, self.struct_off + i * 12)
                        for i in range(self.struct_count)]
        self.fields = [FIELD.unpack_from(data, self.field_off + i * 12)
                       for i in range(self.field_count)]
        self.labels = []
        for i in range(self.label_count):
            raw = data[self.label_off + i * 16: self.label_off + (i + 1) * 16]
            self.labels.append(raw.split(b"\x00", 1)[0].decode("ascii", errors="replace"))
        # NOTE: the two indices counts in the header are BYTE counts,
        # not entry counts (verified against the section offsets).
        self.field_indices = struct.unpack_from(
            "<%dI" % (self.field_indices_count // 4), data, self.field_indices_off) \
            if self.field_indices_count else ()
        self.list_indices = struct.unpack_from(
            "<%dI" % (self.list_indices_count // 4), data, self.list_indices_off) \
            if self.list_indices_count else ()

    def struct_field_indices(self, struct_idx):
        stype, data_or_off, count = self.structs[struct_idx]
        if count == 1:
            return [data_or_off]
        base = data_or_off // 4
        return list(self.field_indices[base:base + count])

    def field_bytes(self, ftype, data_or_off):
        """Raw payload bytes for a field whose value lives in the field-data block."""
        size = SCALAR_SIZE.get(ftype)
        if size is not None and size <= 4:
            return struct.pack("<I", data_or_off)[:size]
        return self.data[self.field_data_off + data_or_off:
                         self.field_data_off + data_or_off + (size or 0)] \
            if size else None

    def scalar_value(self, ftype, data_or_off):
        fmt = SCALAR_FMT[ftype]
        size = SCALAR_SIZE[ftype]
        if size <= 4:
            raw = struct.pack("<I", data_or_off)[:size]
        else:
            raw = self.data[self.field_data_off + data_or_off:
                            self.field_data_off + data_or_off + size]
        return struct.unpack(fmt, raw)[0]

    def string_value(self, data_or_off):
        off = self.field_data_off + data_or_off
        (length,) = struct.unpack_from("<I", self.data, off)
        raw = self.data[off + 4: off + 4 + length]
        return decode_text(raw)

    def resref_value(self, data_or_off):
        # On disk a ResRef is 16 bytes: byte 0 is the string length,
        # bytes 1..length are the string, the rest is padding.
        off = self.field_data_off + data_or_off
        raw = self.data[off: off + 16]
        length = raw[0]
        if 0 < length <= 15:
            return raw[1:1 + length].decode("ascii", errors="replace")
        return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")

    def locstring_value(self, data_or_off):
        off = self.field_data_off + data_or_off
        total, strref, count = struct.unpack_from("<III", self.data, off)
        off += 12
        subs = []
        for _ in range(count):
            lang, length = struct.unpack_from("<II", self.data, off)
            off += 8
            raw = self.data[off: off + length]
            off += length
            subs.append((lang, decode_text(raw)))
        return strref, subs

    def void_value(self, data_or_off):
        off = self.field_data_off + data_or_off
        (length,) = struct.unpack_from("<I", self.data, off)
        return self.data[off + 4: off + 4 + length]

    def list_struct_indices(self, data_or_off):
        off = self.list_indices_off + data_or_off
        (count,) = struct.unpack_from("<I", self.data, off)
        return list(struct.unpack_from("<%dI" % count, self.data, off + 4))


def fmt_scalar(value, ftype):
    if ftype in (8, 9):
        return repr(round(value, 6))
    return repr(value)


class Dumper:
    def __init__(self, gff):
        self.gff = gff
        self.lines = []

    def dump(self, struct_idx=0):
        self._struct(struct_idx, 0, top=True)
        return "\n".join(self.lines) + "\n"

    def _struct(self, struct_idx, depth, top=False):
        g = self.gff
        stype, _, count = g.structs[struct_idx]
        indent = "  " * depth
        if not top:
            self.lines.append("%sStruct #%d type=%d fields=%d" % (indent, struct_idx, stype, count))
        for fi in g.struct_field_indices(struct_idx):
            ftype, label_idx, data_or_off = g.fields[fi]
            label = g.labels[label_idx]
            tname = TYPE_NAMES.get(ftype, "T%d" % ftype)
            self._field(label, tname, ftype, data_or_off, depth + (0 if top else 1))

    def _field(self, label, tname, ftype, data_or_off, depth):
        g = self.gff
        indent = "  " * depth
        if ftype in SCALAR_FMT:
            val = g.scalar_value(ftype, data_or_off)
            self.lines.append("%s%s [%s] = %s" % (indent, label, tname, fmt_scalar(val, ftype)))
        elif ftype == 10:
            val = g.string_value(data_or_off)
            self.lines.append("%s%s [%s] = %r" % (indent, label, tname,
                                                   val[:MAX_STRING]))
        elif ftype == 11:
            val = g.resref_value(data_or_off)
            self.lines.append("%s%s [%s] = %r" % (indent, label, tname, val))
        elif ftype == 12:
            strref, subs = g.locstring_value(data_or_off)
            sub = "; ".join("lang%d=%r" % (lang, text[:MAX_STRING])
                            for lang, text in subs)
            self.lines.append("%s%s [%s] strref=%d (%s)" % (indent, label, tname, strref, sub))
        elif ftype == 13:
            raw = g.void_value(data_or_off)
            if len(raw) <= 32:
                self.lines.append("%s%s [%s] len=%d hex=%s" % (indent, label, tname,
                                                                len(raw), raw.hex()))
            else:
                self.lines.append("%s%s [%s] len=%d bytes (not dumped)" % (indent, label, tname,
                                                                            len(raw)))
        elif ftype == 14:
            sub_idx = data_or_off
            if depth >= MAX_DEPTH_FULL:
                _, _, sub_count = g.structs[sub_idx]
                sub_labels = [g.labels[g.fields[fi][1]]
                              for fi in g.struct_field_indices(sub_idx)]
                self.lines.append("%s%s [%s] -> Struct #%d type=%d fields=%d (%s)" % (
                    indent, label, tname, sub_idx, g.structs[sub_idx][0],
                    sub_count, ", ".join(sub_labels)))
            else:
                self.lines.append("%s%s [%s] ->" % (indent, label, tname))
                self._struct(sub_idx, depth + 1)
        elif ftype == 15:
            members = g.list_struct_indices(data_or_off)
            self.lines.append("%s%s [%s] count=%d" % (indent, label, tname, len(members)))
            if depth < MAX_DEPTH_FULL and members and len(members) <= MAX_LIST_ELEMENTS_FULL:
                for mi, m in enumerate(members):
                    mtype, _, mcount = g.structs[m]
                    mlabels = [g.labels[g.fields[fi][1]]
                               for fi in g.struct_field_indices(m)]
                    self.lines.append("%s  [%d] Struct #%d type=%d fields=%d (%s)" % (
                        indent, mi, m, mtype, mcount, ", ".join(mlabels)))
            elif members:
                first = members[0]
                mlabels = [g.labels[g.fields[fi][1]]
                           for fi in g.struct_field_indices(first)]
                self.lines.append("%s  element fields: %s" % (indent, ", ".join(mlabels)))
        else:
            self.lines.append("%s%s [%s] (unhandled type)" % (indent, label, tname))


def main(argv):
    if len(argv) < 2:
        print("usage: gff_dump.py <file.bic> [outfile.txt]", file=sys.stderr)
        return 2
    path = argv[1]
    with open(path, "rb") as fh:
        data = fh.read()
    gff = GFF(data)
    dumper = Dumper(gff)
    header_lines = [
        "GFF dump: %s" % path.split("/")[-1],
        "File type: %r version: %r size: %d bytes" % (
            gff.file_type.decode("ascii", errors="replace"),
            gff.file_version.decode("ascii", errors="replace"), len(data)),
        "Structs: %d  Fields: %d  Labels: %d  FieldData: %d bytes  "
        "FieldIndices: %d  ListIndices: %d" % (
            gff.struct_count, gff.field_count, gff.label_count,
            gff.field_data_count, gff.field_indices_count, gff.list_indices_count),
        "",
    ]
    text = "\n".join(header_lines) + dumper.dump(0)
    if len(argv) >= 3:
        with open(argv[2], "w") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
