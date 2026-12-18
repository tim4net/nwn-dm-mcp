#!/usr/bin/env python3
"""Minimal stdlib GFF (NWN .bic/.git/.are etc.) field dumper.

Usage: python3 gff_dump.py <file.bic> [outfile.txt]

Prints a readable field dump: full scalar values at the top level,
and every list element on one diffable line with its direct field
values (nested lists inline, e.g. ClassList MemorizedListN Spell /
Ready; ItemList Tag / TemplateResRef / StackSize) so a vault .bic
before/after diff names the mutated record (#280). Nested struct
contents stay label-only, and item VarTable renders count only:
its entries carry owner stamps and must not render into a dump
(docs/bic-dumps/DIFF-NOTES.md). Large
binary payloads are recorded as label/type/size, not raw bytes.

Integrity: header section offsets/counts and every field-data /
indices offset are bounds-checked against the section they claim
to live in. A truncated or corrupt file raises ValueError instead
of silently dumping bytes borrowed from a neighbouring section
(or a short string reported at its declared length).
"""

import struct
import sys

HEADER = struct.Struct("<4s4s12I")
STRUCT = struct.Struct("<III")
FIELD = struct.Struct("<III")  # type is a full DWORD (Table 3.4a)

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

MAX_DEPTH_FULL = 2
MAX_INLINE_DEPTH = 3
MAX_STRING = 200


def decode_text(raw):
    return raw.decode("utf-8", errors="replace")


class GFF:
    def __init__(self, data):
        self.data = data
        if len(data) < HEADER.size:
            raise ValueError("truncated GFF header: %d bytes, "
                             "need %d" % (len(data), HEADER.size))
        (self.file_type, self.file_version,
         self.struct_off, self.struct_count,
         self.field_off, self.field_count,
         self.label_off, self.label_count,
         self.field_data_off, self.field_data_count,
         self.field_indices_off, self.field_indices_count,
         self.list_indices_off, self.list_indices_count) = HEADER.unpack_from(data, 0)
        if self.file_version != b"V3.2":
            raise ValueError("unsupported GFF version %r, "
                             "expected V3.2" % self.file_version)
        for name, off, size in (
                ("struct", self.struct_off, self.struct_count * 12),
                ("field", self.field_off, self.field_count * 12),
                ("label", self.label_off, self.label_count * 16),
                ("field-data", self.field_data_off,
                 self.field_data_count),
                ("field-indices", self.field_indices_off,
                 self.field_indices_count),
                ("list-indices", self.list_indices_off,
                 self.list_indices_count)):
            if off + size > len(data):
                raise ValueError(
                    "truncated GFF: %s section at %d+%d runs past "
                    "end of file (%d bytes)"
                    % (name, off, size, len(data)))
        if self.field_indices_count % 4 or self.list_indices_count % 4:
            raise ValueError("indices byte counts must be multiples "
                             "of 4 (field %d, list %d)"
                             % (self.field_indices_count,
                                self.list_indices_count))
        self.structs = [STRUCT.unpack_from(data, self.struct_off + i * 12)
                        for i in range(self.struct_count)]
        self.fields = [FIELD.unpack_from(data, self.field_off + i * 12)
                       for i in range(self.field_count)]
        for fi, (ftype, _li, _doo) in enumerate(self.fields):
            if ftype > 15:
                raise ValueError("field %d has unknown type %d"
                                 % (fi, ftype))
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

    def _fd(self, data_or_off, size, what):
        """Field-data slice, refused if it leaves the block."""
        if data_or_off < 0 or size < 0 or \
                data_or_off + size > self.field_data_count:
            raise ValueError(
                "%s at field-data offset %d+%d runs past the "
                "field-data block (%d bytes)"
                % (what, data_or_off, size, self.field_data_count))
        off = self.field_data_off + data_or_off
        return self.data[off:off + size]

    def struct_field_indices(self, struct_idx):
        if not 0 <= struct_idx < self.struct_count:
            raise ValueError("struct index %d out of range "
                             "(%d structs)"
                             % (struct_idx, self.struct_count))
        stype, data_or_off, count = self.structs[struct_idx]
        if count == 0:
            return []
        if count == 1:
            indices = [data_or_off]
        else:
            if data_or_off % 4:
                raise ValueError("struct %d field-indices offset "
                                 "%d is not 4-byte aligned"
                                 % (struct_idx, data_or_off))
            base = data_or_off // 4
            if base + count > len(self.field_indices):
                raise ValueError(
                    "struct %d claims %d fields at field-indices "
                    "entry %d, past the %d entries present"
                    % (struct_idx, count, base,
                       len(self.field_indices)))
            indices = list(self.field_indices[base:base + count])
        for fi in indices:
            if fi >= self.field_count:
                raise ValueError("struct %d references field %d, "
                                 "past the %d fields present"
                                 % (struct_idx, fi, self.field_count))
        return indices

    def field_bytes(self, ftype, data_or_off):
        """Raw payload bytes for a field whose value lives in the field-data block."""
        size = SCALAR_SIZE.get(ftype)
        if size is not None and size <= 4:
            return struct.pack("<I", data_or_off)[:size]
        return self._fd(data_or_off, size, "scalar field") \
            if size else None

    def scalar_value(self, ftype, data_or_off):
        fmt = SCALAR_FMT[ftype]
        size = SCALAR_SIZE[ftype]
        if size <= 4:
            raw = struct.pack("<I", data_or_off)[:size]
        else:
            raw = self._fd(data_or_off, size, "scalar field")
        return struct.unpack(fmt, raw)[0]

    def string_value(self, data_or_off):
        (length,) = struct.unpack("<I", self._fd(data_or_off, 4,
                                                  "CExoString"))
        raw = self._fd(data_or_off + 4, length, "CExoString")
        return decode_text(raw)

    def resref_value(self, data_or_off):
        # On disk a ResRef is a length byte (0..16) followed by
        # that many characters; a 16-char resref therefore takes
        # 17 bytes of field data, not a fixed 16-byte slot.
        (length,) = struct.unpack("<B", self._fd(data_or_off, 1,
                                                  "ResRef"))
        if length > 16:
            raise ValueError("ResRef length %d exceeds 16" % length)
        raw = self._fd(data_or_off + 1, length, "ResRef")
        return raw.decode("ascii", errors="replace")

    def locstring_value(self, data_or_off):
        total, strref, count = struct.unpack(
            "<III", self._fd(data_or_off, 12, "CExoLocString"))
        # total counts every byte after the total field itself.
        end = data_or_off + 4 + total
        self._fd(data_or_off, 4 + total, "CExoLocString")
        pos = data_or_off + 12
        subs = []
        for _ in range(count):
            if pos + 8 > end:
                raise ValueError("CExoLocString substring header "
                                 "runs past its declared size")
            lang, length = struct.unpack(
                "<II", self._fd(pos, 8, "CExoLocString"))
            pos += 8
            if pos + length > end:
                raise ValueError("CExoLocString substring of %d "
                                 "bytes runs past its declared size"
                                 % length)
            subs.append((lang, decode_text(
                self._fd(pos, length, "CExoLocString"))))
            pos += length
        if pos != end:
            raise ValueError("CExoLocString substrings end at %d, "
                             "declared size ends at %d" % (pos, end))
        return strref, subs

    def void_value(self, data_or_off):
        (length,) = struct.unpack("<I", self._fd(data_or_off, 4,
                                                  "VOID"))
        return self._fd(data_or_off + 4, length, "VOID")

    def list_struct_indices(self, data_or_off):
        if data_or_off < 0 or data_or_off + 4 > self.list_indices_count:
            raise ValueError(
                "list at list-indices offset %d runs past the "
                "list-indices block (%d bytes)"
                % (data_or_off, self.list_indices_count))
        off = self.list_indices_off + data_or_off
        (count,) = struct.unpack_from("<I", self.data, off)
        if data_or_off + 4 + 4 * count > self.list_indices_count:
            raise ValueError(
                "list at list-indices offset %d claims %d "
                "elements, past the %d-byte block"
                % (data_or_off, count, self.list_indices_count))
        members = list(struct.unpack_from("<%dI" % count,
                                          self.data, off + 4))
        for m in members:
            if m >= self.struct_count:
                raise ValueError("list references struct %d, past "
                                 "the %d structs present"
                                 % (m, self.struct_count))
        return members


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
            if label_idx >= g.label_count:
                raise ValueError("field %d references label %d, "
                                 "past the %d labels present"
                                 % (fi, label_idx, g.label_count))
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
                if not 0 <= sub_idx < g.struct_count:
                    raise ValueError("struct field references "
                                     "struct %d, past the %d "
                                     "structs present"
                                     % (sub_idx, g.struct_count))
                _, _, sub_count = g.structs[sub_idx]
                sub_labels = [g.labels[g.fields[fi][1]]
                              if g.fields[fi][1] < g.label_count
                              else "<label %d>" % g.fields[fi][1]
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
            # Every element, values included (#280): a count
            # plus field names cannot diff an inventory or
            # memorized-spell mutation, and a stack-size-only
            # change left the old dump byte-identical.
            for mi, m in enumerate(members):
                mtype, _, mcount = g.structs[m]
                self.lines.append(
                    "%s  [%d] Struct #%d type=%d fields=%d %s" % (
                        indent, mi, m, mtype, mcount,
                        self._element_values(m, 0)))
        else:
            self.lines.append("%s%s [%s] (unhandled type)" % (indent, label, tname))

    def _element_values(self, struct_idx, depth):
        g = self.gff
        parts = []
        for fi in g.struct_field_indices(struct_idx):
            ftype, label_idx, data_or_off = g.fields[fi]
            if label_idx >= g.label_count:
                raise ValueError("field %d references label %d, "
                                 "past the %d labels present"
                                 % (fi, label_idx, g.label_count))
            label = g.labels[label_idx]
            if label == "VarTable" and ftype == 15:
                # Owner stamps ride item VarTable entries;
                # count only, never names/values (DIFF-NOTES
                # hygiene rule, #280).
                parts.append("VarTable=<list count=%d>" % len(
                    g.list_struct_indices(data_or_off)))
                continue
            parts.append("%s=%s" % (
                label,
                self._inline_value(ftype, data_or_off, depth)))
        return " ".join(parts)

    def _inline_value(self, ftype, data_or_off, depth):
        g = self.gff
        if ftype in SCALAR_FMT:
            return fmt_scalar(g.scalar_value(ftype, data_or_off),
                              ftype)
        if ftype == 10:
            return repr(g.string_value(data_or_off)[:MAX_STRING])
        if ftype == 11:
            return repr(g.resref_value(data_or_off))
        if ftype == 12:
            strref, subs = g.locstring_value(data_or_off)
            return "strref=%d(%s)" % (
                strref, "; ".join(
                    "lang%d=%r" % (lang, text[:MAX_STRING])
                    for lang, text in subs))
        if ftype == 13:
            return "<void len=%d>" % len(g.void_value(data_or_off))
        if ftype == 14:
            # Contents unrendered on purpose: item VarTable
            # carries owner stamps (DIFF-NOTES hygiene rule).
            if not 0 <= data_or_off < g.struct_count:
                raise ValueError("struct field references "
                                 "struct %d, past the %d "
                                 "structs present"
                                 % (data_or_off, g.struct_count))
            return "<struct fields=%d>" % g.structs[data_or_off][2]
        if ftype == 15:
            members = g.list_struct_indices(data_or_off)
            if depth >= MAX_INLINE_DEPTH:
                return "<list count=%d>" % len(members)
            return "[%s]" % "; ".join(
                self._element_values(m, depth + 1)
                for m in members)
        return "<type %d>" % ftype


def main(argv):
    if len(argv) < 2:
        print("usage: gff_dump.py <file.bic> [outfile.txt]", file=sys.stderr)
        return 2
    path = argv[1]
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        gff = GFF(data)
        return _dump(argv, path, data, gff)
    except (OSError, ValueError) as exc:
        print("gff_dump: %s" % exc, file=sys.stderr)
        return 1


def _dump(argv, path, data, gff):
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
    try:
        text = "\n".join(header_lines) + dumper.dump(0)
    except ValueError as exc:
        print("gff_dump: %s" % exc, file=sys.stderr)
        return 1
    if len(argv) >= 3:
        with open(argv[2], "w") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
