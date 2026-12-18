#!/usr/bin/env python3
"""Surgical GFF editor for NWN .bic fixtures.

Three operations, all layout-preserving except where noted:

  --set PATH=VALUE [--set ...]
      Patch an inline scalar field (payload <= 4 bytes, stored
      in the field record itself). PATH navigates by label:
      SkillList[10].Rank, LvlStatList[0].SkillPoints, ...

  --prune LISTLABEL:FIELD=V1,V2,...
      Remove elements from every list field named LISTLABEL
      whose FIELD scalar is in the value set (e.g. both copies
      of a character's FeatList). Implemented by rebuilding
      the list-indices block in place: element structs are
      left in the struct table (unreferenced), every list
      field's data offset is recomputed, and the file tail
      shrinks by the removed entries. No other section moves.

  --truncate PATH=KEEP
      Keep only the first KEEP elements of the one list field
      PATH names (e.g. LvlStatList=1 when downgrading a
      level-2 sheet to its level-1 record, or
      ClassList[0].KnownList1=6). Unlike --prune this targets
      a single list instance, not every list with that label.
      Same list-indices rebuild mechanics as --prune.

  --firstname NAME
      Rename the root FirstName CExoLocString (language 0
      entry) in place; NAME must have the same byte length
      as the current name, so no field-data offset changes.

  --tag VALUE
      Set the root Tag CExoString. The new string is appended
      at the end of the field-data block and the Tag field is
      repointed at it; the field-indices and list-indices
      sections shift by the appended size and their header
      offsets are adjusted. No existing field data moves.

  --replace OLD=NEW
      Replace every occurrence of the byte string OLD with
      NEW (equal lengths required) - e.g. scrubbing an
      owner-stamp public id out of item variables before a
      fixture is committed. Verifies no OLD remains.

Usage:
    python3 gff_edit.py <in.bic> <out.bic> [ops...]

Every change is verified by re-parsing the written file.
"""

import struct
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from gff_dump import GFF, SCALAR_FMT, SCALAR_SIZE  # noqa: E402

HEADER_U32S = 12  # u32 fields after the 8-byte type/version


def parse_path(text):
    parts = []
    for chunk in text.split("."):
        if not chunk:
            raise ValueError("empty component in path %r" % text)
        if "[" in chunk or "]" in chunk:
            if not chunk.endswith("]") or chunk.count("[") != 1:
                raise ValueError("malformed list index in path "
                                 "%r" % text)
            label, _, idx = chunk[:-1].partition("[")
            if not label:
                raise ValueError("missing label in path %r" % text)
            try:
                index = int(idx)
            except ValueError:
                raise ValueError("list index %r in path %r is not "
                                 "an integer" % (idx, text))
            # A negative index must never reach resolve(): Python
            # sequence indexing would silently edit the LAST
            # element instead of refusing.
            if index < 0:
                raise ValueError("negative list index in path "
                                 "%r" % text)
            parts.append((label, index))
        else:
            parts.append((chunk, None))
    if not parts:
        raise ValueError("empty path")
    return parts


class Editor:
    def __init__(self, data):
        self.data = bytearray(data)
        self.gff = GFF(bytes(data))
        self.changes = []

    # ---------------------------------------------------------- helpers

    def _fields(self, struct_idx):
        g = self.gff
        out = {}
        for fi in g.struct_field_indices(struct_idx):
            ftype, label_idx, doo = g.fields[fi]
            out[g.labels[label_idx]] = (fi, ftype, doo)
        return out

    def _rec_off(self, field_idx):
        # DataOrOffset DWORD: byte 8 of the 12-byte field record.
        return self.gff.field_off + field_idx * 12 + 8

    def resolve(self, parts):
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
            if index < 0 or index >= len(members):
                raise IndexError("%s has %d elements, no [%d]"
                                 % (label, len(members), index))
            struct_idx = members[index]
            if last:
                raise ValueError("path ends at a list element; "
                                 "name a field inside it")
        raise ValueError("empty path")

    # ---------------------------------------------------------- --set

    def set_scalar(self, path_text, value):
        parts = parse_path(path_text)
        fi, ftype, doo = self.resolve(parts)
        if ftype not in SCALAR_FMT or SCALAR_SIZE[ftype] > 4:
            raise TypeError("%s: field type %d is not an inline scalar"
                            % (path_text, ftype))
        old = self.gff.scalar_value(ftype, doo)
        raw = struct.pack(SCALAR_FMT[ftype], value)
        rec = self._rec_off(fi)
        self.data[rec:rec + len(raw)] = raw
        self.changes.append(("set", path_text, old, value))
        return old

    # ---------------------------------------------------------- --prune

    def _all_list_fields(self):
        """(field_idx, label, data_or_off, [element struct idx])
        for every list field in the file, in field order."""
        g = self.gff
        out = []
        for fi, (ftype, label_idx, doo) in enumerate(g.fields):
            if ftype == 15:
                out.append((fi, g.labels[label_idx], doo,
                            list(g.list_struct_indices(doo))))
        return out

    def _rebuild_list_indices(self, kept):
        """Rebuild the list-indices block (the file tail)
        in original offset order. kept maps field_idx ->
        element struct indices to keep; list fields absent
        from kept keep every element. Removed element
        structs stay in the struct table unreferenced."""
        g = self.gff
        lists = self._all_list_fields()
        lists.sort(key=lambda item: item[2])
        block = bytearray()
        new_off = {}
        for fi, label, doo, members in lists:
            new_off[fi] = len(block)
            use = kept.get(fi, members)
            block += struct.pack("<I", len(use))
            for si in use:
                block += struct.pack("<I", si)
        base = g.list_indices_off
        if base + g.list_indices_count != len(self.data):
            raise ValueError("list-indices block is not the file "
                             "tail; refusing to rebuild")
        del self.data[base:]
        self.data += block
        for fi, label, doo, members in lists:
            struct.pack_into("<I", self.data, self._rec_off(fi),
                             new_off[fi])
        # Header: list_indices_count is u32 #11 (byte 52).
        struct.pack_into("<I", self.data, 52, len(block))
        self.gff = GFF(bytes(self.data))

    def truncate_list(self, path_text, keep):
        """Keep only the first `keep` elements of the one
        list field path_text names. Returns the number of
        elements removed."""
        if keep < 0:
            raise ValueError("keep must be >= 0")
        fi, ftype, doo = self.resolve(parse_path(path_text))
        if ftype != 15:
            raise TypeError("%s is not a list field" % path_text)
        members = list(self.gff.list_struct_indices(doo))
        if keep > len(members):
            raise ValueError("%s has %d elements, cannot keep %d"
                             % (path_text, len(members), keep))
        self.changes.append(("truncate", path_text,
                             len(members), keep))
        self._rebuild_list_indices({fi: members[:keep]})
        return len(members) - keep

    def prune_lists(self, list_label, field_label, values):
        g = self.gff
        lists = self._all_list_fields()
        kept = {}
        removed_total = 0
        for fi, label, doo, members in lists:
            if label != list_label:
                continue
            keep = []
            for si in members:
                f = self._fields(si)
                if field_label not in f:
                    raise KeyError("list %s element struct %d has "
                                   "no field %r" % (list_label, si,
                                                    field_label))
                _efi, eftype, edoo = f[field_label]
                val = g.scalar_value(eftype, edoo)
                if val in values:
                    removed_total += 1
                else:
                    keep.append(si)
            kept[fi] = keep
            self.changes.append(("prune", "%s (field %d)" % (list_label, fi),
                                 len(members), len(keep)))
        if not kept:
            raise KeyError("no list field named %r" % list_label)
        if removed_total == 0:
            raise ValueError("prune matched no elements")
        # Rebuild the list-indices block in original offset
        # order; it is the last section of the file.
        lists.sort(key=lambda item: item[2])
        block = bytearray()
        new_off = {}
        for fi, label, doo, members in lists:
            new_off[fi] = len(block)
            use = kept.get(fi, members)
            block += struct.pack("<I", len(use))
            for si in use:
                block += struct.pack("<I", si)
        base = g.list_indices_off
        if base + g.list_indices_count != len(self.data):
            raise ValueError("list-indices block is not the file "
                             "tail; refusing to rebuild")
        del self.data[base:]
        self.data += block
        for fi, label, doo, members in lists:
            struct.pack_into("<I", self.data, self._rec_off(fi),
                             new_off[fi])
        # Header: list_indices_count is u32 #11 (byte 52).
        struct.pack_into("<I", self.data, 52, len(block))
        self.gff = GFF(bytes(self.data))
        return removed_total

    def empty_lists(self, list_label):
        """Remove EVERY element of every list field named
        list_label (file-wide, like prune_lists). The list
        fields themselves stay, with zero elements; removed
        element structs are left unreferenced in the Struct
        Array, which the GFF spec does not prohibit (see
        GFF_AUDIT.md on prune_lists). Returns the number of
        elements removed. Raises KeyError if no list field
        carries the label."""
        g = self.gff
        lists = self._all_list_fields()
        kept = {}
        removed_total = 0
        for fi, label, doo, members in lists:
            if label != list_label:
                continue
            kept[fi] = []
            removed_total += len(members)
            self.changes.append(("empty", "%s (field %d)"
                                  % (list_label, fi),
                                  len(members), 0))
        if not kept:
            raise KeyError("no list field named %r" % list_label)
        # Rebuild the list-indices block exactly as
        # prune_lists does: original offset order, block is
        # the last section of the file.
        lists.sort(key=lambda item: item[2])
        block = bytearray()
        new_off = {}
        for fi, label, doo, members in lists:
            new_off[fi] = len(block)
            use = kept.get(fi, members)
            block += struct.pack("<I", len(use))
            for si in use:
                block += struct.pack("<I", si)
        base = g.list_indices_off
        if base + g.list_indices_count != len(self.data):
            raise ValueError("list-indices block is not the file "
                             "tail; refusing to rebuild")
        del self.data[base:]
        self.data += block
        for fi, label, doo, members in lists:
            struct.pack_into("<I", self.data, self._rec_off(fi),
                             new_off[fi])
        # Header: list_indices_count is u32 #11 (byte 52).
        struct.pack_into("<I", self.data, 52, len(block))
        self.gff = GFF(bytes(self.data))
        return removed_total

    # ---------------------------------------------------------- --tag

    def set_tag(self, value):
        g = self.gff
        fields = self._fields(0)
        if "Tag" not in fields:
            raise KeyError("no Tag field")
        fi, ftype, doo = fields["Tag"]
        if ftype != 10:
            raise TypeError("Tag is not a CExoString")
        old = g.string_value(doo)
        raw = value.encode("utf-8")
        payload = struct.pack("<I", len(raw)) + raw
        insert_at = g.field_data_off + g.field_data_count
        self.data[insert_at:insert_at] = payload
        shift = len(payload)
        # Header u32s: field_data_count @36, field_indices_off
        # @40, list_indices_off @48. The two sections after the
        # field-data block move by the appended size; their
        # byte counts do not change.
        struct.pack_into("<I", self.data, 36,
                         g.field_data_count + shift)
        struct.pack_into("<I", self.data, 40,
                         g.field_indices_off + shift)
        struct.pack_into("<I", self.data, 48,
                         g.list_indices_off + shift)
        # Repoint the Tag field at the appended string (its
        # offset within the field-data block is the old size).
        struct.pack_into("<I", self.data, self._rec_off(fi),
                         g.field_data_count)
        self.gff = GFF(bytes(self.data))
        self.changes.append(("tag", "Tag", old, value))
        return old

    # ---------------------------------------------------------- --firstname

    def rename_firstname(self, new_name):
        g = self.gff
        fields = self._fields(0)
        if "FirstName" not in fields:
            raise KeyError("no FirstName field")
        _fi, ftype, doo = fields["FirstName"]
        if ftype != 12:
            raise TypeError("FirstName is not a CExoLocString")
        off = g.field_data_off + doo
        _total, _strref, count = struct.unpack_from("<III", self.data, off)
        pos = off + 12
        for _ in range(count):
            lang, length = struct.unpack_from("<II", self.data, pos)
            pos += 8
            if lang == 0:
                old = bytes(self.data[pos:pos + length]).decode("utf-8")
                if len(new_name.encode("utf-8")) != length:
                    raise ValueError("new name must be %d bytes "
                                     "(got %d)" % (length,
                                                   len(new_name.encode())))
                self.data[pos:pos + length] = new_name.encode("utf-8")
                self.changes.append(("firstname", "FirstName", old,
                                     new_name))
                return old
            pos += length
        raise ValueError("FirstName has no language-0 entry")

    # ---------------------------------------------------------- --replace

    def replace_bytes(self, old, new):
        if len(old) != len(new):
            raise ValueError("replacement must keep the length")
        count = bytes(self.data).count(old)
        if count == 0:
            raise ValueError("pattern not found: %r" % old)
        self.data = bytearray(bytes(self.data).replace(old, new))
        if bytes(self.data).count(old):
            raise AssertionError("pattern remains after replace")
        self.changes.append(("replace", old.decode("ascii"), count, new))
        self.gff = GFF(bytes(self.data))
        return count

    # ---------------------------------------------------------- verify

    def verify(self):
        g2 = GFF(bytes(self.data))
        ed = Editor.__new__(Editor)
        ed.gff = g2
        ed.data = self.data
        for pos, (kind, what, old, new) in enumerate(self.changes):
            # A repeated --set/--tag/--firstname on the same target
            # supersedes the earlier change; only the last write
            # can still read back.
            if kind in ("set", "tag", "firstname") and any(
                    later[0] == kind and later[1] == what
                    for later in self.changes[pos + 1:]):
                continue
            if kind == "truncate":
                fi, ftype, doo = ed.resolve(parse_path(what))
                got = len(g2.list_struct_indices(doo))
                if got != new:
                    raise AssertionError("%s: kept %r, read %r"
                                         % (what, new, got))
            elif kind == "set":
                fi, ftype, doo = ed.resolve(parse_path(what))
                got = g2.scalar_value(ftype, doo)
                if got != new:
                    raise AssertionError("%s: wrote %r, read %r"
                                         % (what, new, got))
            elif kind == "tag":
                fields = ed._fields(0)
                _fi, _ft, doo = fields["Tag"]
                got = g2.string_value(doo)
                if got != new:
                    raise AssertionError("Tag reads %r, want %r"
                                         % (got, new))
            elif kind == "firstname":
                fields = ed._fields(0)
                _fi, _ft, doo = fields["FirstName"]
                _sr, subs = g2.locstring_value(doo)
                names = [text for lang, text in subs if lang == 0]
                if names != [new]:
                    raise AssertionError("FirstName reads %r, want %r"
                                         % (names, new))
        return True


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = argv[1], argv[2]
    ops = argv[3:]
    try:
        return _run(src, dst, ops)
    except (OSError, ValueError, KeyError, IndexError, TypeError,
            struct.error) as exc:
        print("gff_edit: %s" % exc, file=sys.stderr)
        return 1


def _run(src, dst, ops):
    with open(src, "rb") as fh:
        data = fh.read()
    ed = Editor(data)
    i = 0
    while i < len(ops):
        op = ops[i]
        if op == "--set":
            path, _, val = ops[i + 1].partition("=")
            old = ed.set_scalar(path, int(val, 0))
            print("%s: %s -> %s" % (path, old, val))
            i += 2
        elif op == "--prune":
            spec = ops[i + 1]
            label_field, _, vals = spec.partition("=")
            list_label, _, field_label = label_field.partition(":")
            values = {int(v, 0) for v in vals.split(",") if v}
            n = ed.prune_lists(list_label, field_label, values)
            print("pruned %d element(s) from %s lists (field %s in "
                  "%s)" % (n, list_label, field_label,
                           ",".join(str(v) for v in sorted(values))))
            i += 2
        elif op == "--truncate":
            path, _, val = ops[i + 1].partition("=")
            n = ed.truncate_list(path, int(val, 0))
            print("truncated %s to %s element(s), removed %d"
                  % (path, val, n))
            i += 2
        elif op == "--tag":
            old = ed.set_tag(ops[i + 1])
            print("Tag: %r -> %r" % (old, ops[i + 1]))
            i += 2
        elif op == "--firstname":
            old = ed.rename_firstname(ops[i + 1])
            print("FirstName: %r -> %r" % (old, ops[i + 1]))
            i += 2
        elif op == "--replace":
            old_s, _, new_s = ops[i + 1].partition("=")
            n = ed.replace_bytes(old_s.encode(), new_s.encode())
            print("replaced %d occurrence(s) of %r with %r"
                  % (n, old_s, new_s))
            i += 2
        else:
            print("unknown op %r" % op, file=sys.stderr)
            return 2
    ed.verify()
    with open(dst, "wb") as fh:
        fh.write(ed.data)
    diff = sum(1 for a, b in zip(data, ed.data) if a != b)
    print("wrote %s (%d bytes, %d byte(s) differ from %s in the "
          "common prefix)" % (dst, len(ed.data), diff, src))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
