#!/usr/bin/env python3
"""Surgical GFF editor for NWN .bic fixtures.

Three operations, all layout-preserving except where noted:

  --set PATH=VALUE [--set ...]
      Patch an inline scalar field (payload <= 4 bytes, stored
      in the field record itself). PATH navigates by label:
      SkillList[10].Rank, LvlStatList[0].SkillPoints, ...

  --prune LISTLABEL:FIELD=V1,V2,...
      Remove elements from every reachable list field named
      LISTLABEL whose FIELD scalar is in the value set (e.g.
      both copies of a character's FeatList). Orphan list
      fields no struct references are left alone and never
      counted toward success. Implemented by rebuilding the
      list-indices block in place: element structs are left in
      the struct table (unreferenced), every list field's data
      offset is recomputed, and the file tail shrinks by the
      removed entries. No other section moves.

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
      repointed at it; every section physically after the
      insert point shifts by the appended size and its header
      offset is adjusted. No existing field data moves.

  --replace OLD=NEW
      Replace every occurrence of the byte string OLD with
      NEW (equal lengths required, neither empty, OLD != NEW)
      - e.g. scrubbing an owner-stamp public id out of item
      variables before a fixture is committed. Verifies no
      OLD remains.

Usage:
    python3 gff_edit.py <in.bic> <out.bic> [ops...]

Every change is verified by re-parsing the written file.
A struct carrying two fields with the same label is refused
rather than resolved last-wins, and a change record a later
op invalidates (a truncate/prune/empty removing or shifting
its target, a replace rewriting its bytes) is superseded
instead of verified against the wrong target.
"""

import os
import struct
import sys
import tempfile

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
            if label_idx >= g.label_count:
                raise ValueError("field %d references label %d, "
                                 "past the %d labels present"
                                 % (fi, label_idx, g.label_count))
            label = g.labels[label_idx]
            if label in out:
                # Last-wins would edit one copy while verify
                # read the same copy back and PASSed, leaving
                # the other copy at its old value.
                raise ValueError("struct %d has duplicate %r "
                                 "fields; refusing to guess "
                                 "which one the server reads"
                                 % (struct_idx, label))
            out[label] = (fi, ftype, doo)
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
                if label_idx >= g.label_count:
                    raise ValueError(
                        "field %d references label %d, past the "
                        "%d labels present"
                        % (fi, label_idx, g.label_count))
                out.append((fi, g.labels[label_idx], doo,
                            list(g.list_struct_indices(doo))))
        return out

    def _reachable_field_indices(self):
        """Field indices reachable from the root struct,
        following struct and list fields (cycle-safe)."""
        g = self.gff
        seen_structs = set()
        reachable = set()
        stack = [0]
        while stack:
            struct_idx = stack.pop()
            if struct_idx in seen_structs:
                continue
            seen_structs.add(struct_idx)
            for fi in g.struct_field_indices(struct_idx):
                reachable.add(fi)
                ftype, _label_idx, doo = g.fields[fi]
                if ftype == 14:
                    if not 0 <= doo < g.struct_count:
                        raise ValueError(
                            "struct field %d references struct "
                            "%d, past the %d structs present"
                            % (fi, doo, g.struct_count))
                    stack.append(doo)
                elif ftype == 15:
                    stack.extend(g.list_struct_indices(doo))
        return reachable

    def _rebuild_list_indices(self, kept):
        """Rebuild the list-indices block (the file tail)
        in original offset order. kept maps field_idx ->
        element struct indices to keep; list fields absent
        from kept keep every element. Removed element
        structs stay in the struct table unreferenced."""
        g = self.gff
        lists = self._all_list_fields()
        # Two list fields sharing one offset are aliased
        # copies; a rebuild would give each a private copy
        # and silently break the sharing. Refuse up front,
        # before anything moves.
        seen_off = {}
        for fi, label, doo, _members in lists:
            if doo in seen_off:
                raise ValueError(
                    "list fields %d and %d share list-indices "
                    "offset %d; refusing to rebuild aliased "
                    "lists" % (seen_off[doo], fi, doo))
            seen_off[doo] = fi
        base = g.list_indices_off
        if base + g.list_indices_count != len(self.data):
            raise ValueError("list-indices block is not the file "
                             "tail; refusing to rebuild")
        lists.sort(key=lambda item: item[2])
        block = bytearray()
        new_off = {}
        for fi, label, doo, members in lists:
            new_off[fi] = len(block)
            use = kept.get(fi, members)
            block += struct.pack("<I", len(use))
            for si in use:
                block += struct.pack("<I", si)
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
        self._rebuild_list_indices({fi: members[:keep]})
        self.changes.append(("truncate", path_text,
                             len(members), keep))
        return len(members) - keep

    def prune_lists(self, list_label, field_label, values):
        g = self.gff
        reachable = self._reachable_field_indices()
        kept = {}
        removed_total = 0
        named = False
        for fi, label, doo, members in self._all_list_fields():
            if label != list_label:
                continue
            named = True
            if fi not in reachable:
                # Orphan copy: not the list the server reads;
                # removing from it must not count as success.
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
            kept[fi] = (len(members), keep)
        if not named:
            raise KeyError("no list field named %r" % list_label)
        if removed_total == 0:
            raise ValueError("prune matched no reachable elements")
        self._rebuild_list_indices(
            {fi: keep for fi, (_n, keep) in kept.items()})
        for fi, (count, keep) in kept.items():
            self.changes.append(("prune",
                                 "%s (field %d)" % (list_label, fi),
                                 count, len(keep)))
        return removed_total

    def empty_lists(self, list_label):
        """Remove EVERY element of every reachable list field
        named list_label (file-wide, like prune_lists). The
        list fields themselves stay, with zero elements;
        removed element structs are left unreferenced in the
        Struct Array, which the GFF spec does not prohibit
        (see GFF_AUDIT.md on prune_lists). Orphan copies are
        left alone. Returns the number of elements removed
        (0 when only orphan copies exist). Raises KeyError
        if no list field carries the label."""
        reachable = self._reachable_field_indices()
        kept = {}
        removed_total = 0
        named = False
        for fi, label, doo, members in self._all_list_fields():
            if label != list_label:
                continue
            named = True
            if fi not in reachable:
                continue
            kept[fi] = (len(members), [])
            removed_total += len(members)
        if not named:
            raise KeyError("no list field named %r" % list_label)
        if not kept:
            return 0
        self._rebuild_list_indices(
            {fi: keep for fi, (_n, keep) in kept.items()})
        for fi, (count, _keep) in kept.items():
            self.changes.append(("empty",
                                 "%s (field %d)" % (list_label, fi),
                                 count, 0))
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
        # Header: field_data_count @36 grows; every section
        # physically at or after the insert point moves by
        # the appended size (canonical order or not), so its
        # header offset shifts too. Section offsets live at
        # 8/16/24/32/40/48; field-data itself (@32) keeps its
        # offset - the payload extends it. Byte counts of the
        # moved sections do not change.
        struct.pack_into("<I", self.data, 36,
                         g.field_data_count + shift)
        for hdr_off, sec_off in ((8, g.struct_off),
                                 (16, g.field_off),
                                 (24, g.label_off),
                                 (40, g.field_indices_off),
                                 (48, g.list_indices_off)):
            if sec_off >= insert_at:
                struct.pack_into("<I", self.data, hdr_off,
                                 sec_off + shift)
        # Repoint the Tag field at the appended string (its
        # offset within the field-data block is the old size).
        # The field record itself may have just moved.
        self.gff = GFF(bytes(self.data))
        struct.pack_into("<I", self.data, self._rec_off(fi),
                         g.field_data_count)
        self.gff = GFF(bytes(self.data))
        self.changes.append(("tag", "Tag", old, value))
        return old

    # ---------------------------------------------------------- --firstname

    def rename_firstname(self, new_name):
        if not isinstance(new_name, str):
            raise TypeError("new name must be a string, got %r"
                            % (new_name,))
        g = self.gff
        fields = self._fields(0)
        if "FirstName" not in fields:
            raise KeyError("no FirstName field")
        _fi, ftype, doo = fields["FirstName"]
        if ftype != 12:
            raise TypeError("FirstName is not a CExoLocString")
        # locstring_value bounds-checks the whole walk
        # against the field-data block and the declared
        # total; a malformed length refuses here instead of
        # extending the file via a short slice assignment.
        _strref, subs = g.locstring_value(doo)
        lang0 = [text for lang, text in subs if lang == 0]
        if not lang0:
            raise ValueError("FirstName has no language-0 entry")
        if len(lang0) > 1:
            raise ValueError("FirstName has %d language-0 "
                             "entries; refusing to rename "
                             "only the first" % len(lang0))
        old = lang0[0]
        raw = new_name.encode("utf-8")
        if len(raw) != len(old.encode("utf-8")):
            raise ValueError("new name must be %d bytes "
                             "(got %d)"
                             % (len(old.encode("utf-8")), len(raw)))
        # Re-walk to the language-0 payload; every offset was
        # just bounds-checked by locstring_value.
        pos = g.field_data_off + doo + 12
        for lang, text in subs:
            pos += 8
            length = len(text.encode("utf-8"))
            if lang == 0:
                break
            pos += length
        before = len(self.data)
        assert len(self.data[pos:pos + len(raw)]) == len(raw)
        self.data[pos:pos + len(raw)] = raw
        assert len(self.data) == before
        self.changes.append(("firstname", "FirstName", old,
                             new_name))
        return old

    # ---------------------------------------------------------- --replace

    def replace_bytes(self, old, new):
        if not isinstance(old, (bytes, bytearray)) or \
                not isinstance(new, (bytes, bytearray)):
            raise TypeError("replace patterns must be bytes")
        old = bytes(old)
        new = bytes(new)
        if not old or not new:
            raise ValueError("replacement patterns must not "
                             "be empty")
        if old == new:
            raise ValueError("replacement is identical to the "
                             "pattern; nothing would change")
        if len(old) != len(new):
            raise ValueError("replacement must keep the length")
        count = bytes(self.data).count(old)
        if count == 0:
            raise ValueError("pattern not found: %r" % old)
        self.data = bytearray(bytes(self.data).replace(old, new))
        if bytes(self.data).count(old):
            raise AssertionError("pattern remains after replace")
        self.changes.append(("replace", old, count, new))
        self.gff = GFF(bytes(self.data))
        return count

    # ---------------------------------------------------------- verify

    def _superseded(self, pos):
        """True when a later change invalidates the record at
        pos, so reading it back would check the wrong target
        (or a target that no longer exists)."""
        kind, what, _old, _new = self.changes[pos]
        for later_kind, later_what, _lo, later_new in \
                self.changes[pos + 1:]:
            # A replace rewrites bytes anywhere: scalar
            # payloads, Tag/FirstName strings, list counts,
            # and earlier replace patterns alike.
            if later_kind == "replace":
                return True
            # Repeated write to the same target: last wins.
            if kind in ("set", "tag", "firstname", "truncate") \
                    and later_kind == kind \
                    and later_what == what:
                return True
            if later_kind == "truncate":
                t_parts = parse_path(later_what)
                if kind in ("set", "truncate"):
                    parts = parse_path(what)
                    # Same list (labels match, indices match
                    # on every segment before the list itself)
                    # and the recorded path reaches into an
                    # element past the kept prefix: the index
                    # rides on the list segment in that path.
                    if len(parts) >= len(t_parts) and \
                            [p[0] for p in parts[:len(t_parts)]] == \
                            [p[0] for p in t_parts] and \
                            parts[:len(t_parts) - 1] == \
                            t_parts[:len(t_parts) - 1]:
                        index = parts[len(t_parts) - 1][1]
                        if index is not None and \
                                index >= later_new:
                            return True
                        if kind == "truncate" and \
                                len(parts) >= len(t_parts):
                            return True
                if kind in ("prune", "empty") and \
                        what.rsplit(" (field ", 1)[0] == \
                        t_parts[-1][0]:
                    return True
            if later_kind in ("prune", "empty"):
                label = later_what.rsplit(" (field ", 1)[0]
                if kind in ("prune", "empty") and \
                        what.rsplit(" (field ", 1)[0] == label:
                    return True
                if kind in ("set", "truncate") and any(
                        seg_label == label
                        for seg_label, _idx in parse_path(what)):
                    # Elements of that list may have shifted
                    # or vanished under the recorded path.
                    return True
        return False

    def verify(self):
        g2 = GFF(bytes(self.data))
        ed = Editor.__new__(Editor)
        ed.gff = g2
        ed.data = self.data
        ed.changes = []
        for pos, (kind, what, old, new) in enumerate(self.changes):
            if self._superseded(pos):
                continue
            if kind == "truncate":
                fi, ftype, doo = ed.resolve(parse_path(what))
                got = len(g2.list_struct_indices(doo))
                if got != new:
                    raise AssertionError("%s: kept %r, read %r"
                                         % (what, new, got))
            elif kind in ("prune", "empty"):
                fi = int(what.rsplit(" (field ", 1)[1].rstrip(")"))
                ftype, _li, doo = g2.fields[fi]
                if ftype != 15:
                    raise AssertionError("%s: field %d is not "
                                         "a list" % (what, fi))
                got = len(g2.list_struct_indices(doo))
                if got != new:
                    raise AssertionError("%s: kept %r, read %r"
                                         % (what, new, got))
            elif kind == "replace":
                pattern = what if isinstance(what, bytes) \
                    else what.encode()
                if bytes(self.data).count(pattern):
                    raise AssertionError("pattern %r remains "
                                         "after replace"
                                         % (pattern,))
            elif kind == "set":
                fi, ftype, doo = ed.resolve(parse_path(what))
                got = g2.scalar_value(ftype, doo)
                if ftype == 8:
                    # Compare at float32 precision (bit-exact,
                    # so NaN payloads and -0.0 count too).
                    if struct.pack("<f", got) != \
                            struct.pack("<f", new):
                        raise AssertionError(
                            "%s: wrote %r, read %r"
                            % (what, new, got))
                elif got != new:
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
            # Unknown kinds (e.g. bic_builder's "name") carry
            # their own read-back in the caller.
        return True


OPS = ("--set", "--prune", "--truncate", "--tag",
       "--firstname", "--replace")


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = argv[1], argv[2]
    ops = argv[3:]
    try:
        return _run(src, dst, ops)
    except (OSError, ValueError, KeyError, IndexError, TypeError,
            AssertionError, struct.error) as exc:
        print("gff_edit: %s" % exc, file=sys.stderr)
        return 1


def _parse_ops(ops):
    """Validate op arity/shape up front, so an unknown or
    truncated op refuses before any earlier op runs (and
    prints as applied). Returns [(op, arg)] or None."""
    parsed = []
    i = 0
    while i < len(ops):
        op = ops[i]
        if op not in OPS or i + 1 >= len(ops):
            return None
        arg = ops[i + 1]
        if op in ("--set", "--truncate", "--replace") \
                and "=" not in arg:
            return None
        if op == "--prune" and (":" not in arg or "=" not in arg):
            return None
        parsed.append((op, arg))
        i += 2
    return parsed


def _run(src, dst, ops):
    parsed = _parse_ops(ops)
    if not parsed:
        print("usage: gff_edit.py <in.bic> <out.bic> [ops...] "
              "(at least one op required)", file=sys.stderr)
        return 2
    same = os.path.realpath(dst) == os.path.realpath(src)
    if not same and os.path.exists(dst):
        try:
            same = os.path.samefile(dst, src)
        except OSError:
            same = False
    if same:
        print("gff_edit: output %s is the input file; "
              "refusing to clobber it" % dst, file=sys.stderr)
        return 1
    with open(src, "rb") as fh:
        data = fh.read()
    ed = Editor(data)
    for op, arg in parsed:
        if op == "--set":
            path, _, val = arg.partition("=")
            old = ed.set_scalar(path, int(val, 0))
            print("%s: %s -> %s" % (path, old, val))
        elif op == "--prune":
            label_field, _, vals = arg.partition("=")
            list_label, _, field_label = label_field.partition(":")
            values = {int(v, 0) for v in vals.split(",") if v}
            n = ed.prune_lists(list_label, field_label, values)
            print("pruned %d element(s) from %s lists (field %s in "
                  "%s)" % (n, list_label, field_label,
                           ",".join(str(v) for v in sorted(values))))
        elif op == "--truncate":
            path, _, val = arg.partition("=")
            n = ed.truncate_list(path, int(val, 0))
            print("truncated %s to %s element(s), removed %d"
                  % (path, val, n))
        elif op == "--tag":
            old = ed.set_tag(arg)
            print("Tag: %r -> %r" % (old, arg))
        elif op == "--firstname":
            old = ed.rename_firstname(arg)
            print("FirstName: %r -> %r" % (old, arg))
        elif op == "--replace":
            old_s, _, new_s = arg.partition("=")
            n = ed.replace_bytes(old_s.encode(), new_s.encode())
            print("replaced %d occurrence(s) of %r with %r"
                  % (n, old_s, new_s))
    ed.verify()
    # Atomic write: temp file in the destination directory,
    # then rename over dst, so a crash mid-write cannot
    # truncate an existing output.
    dst_dir = os.path.dirname(os.path.abspath(dst))
    fd, tmp = tempfile.mkstemp(dir=dst_dir, prefix=".gff_edit-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(ed.data)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    diff = sum(1 for a, b in zip(data, ed.data) if a != b)
    print("wrote %s (%d bytes, %d byte(s) differ from %s in the "
          "common prefix)" % (dst, len(ed.data), diff, src))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
