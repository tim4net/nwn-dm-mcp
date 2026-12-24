#!/usr/bin/env python3
"""gff_edit residual validators (#295), audit-hardened (#626).

Every verdict goes through counted check()/check_eq()/
check_raises() helpers raising AssertionError, so the
verdict survives python3 -O (the old file was a top-level
script whose 41 bare asserts vanished under -O while it
still printed PASS, and importing it ran the whole suite).
An AST self-check pins zero bare asserts, a negative
control proves check() can fail, and the final line pins
the exact check count, identical plain and -O. Test
functions run under a main guard; import is inert.

Exact pins: refusal reason substrings plus data/changes
identity on every refusal leg; duplicate-label and
shared-offset matrices across entry points (nested,
three-way, mixed-type, label-truncation collision,
truncate); surviving-element identity readback for
prune/empty including a nested-reachable list and the
orphan copy; locstring/tag/replace/float stored-value
readbacks with malformation matrices; verify failure
messages pinned exactly and supersede final state read
back; CLI rc/stdout/stderr per leg with every op run
through the CLI. The Synth builder gets a self-check
section, since every verdict rests on its arithmetic.

Residuals pinned as-is, not endorsed: scalar overflow
raises struct.error (not ValueError) and bool sets 1;
duplicate non-zero language and nonzero strref rename
fine; empty_lists missing-list raises KeyError while
prune no-match raises ValueError; verify ignores unknown
change kinds (caller read-back, per source comment) and
a malformed change tuple raises ValueError from unpack;
CLI missing destination directory prints the applied op
line before failing at write time.

Run: python3 tests/test_gff_edit_validators.py
"""
import ast
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gff_dump import GFF  # noqa: E402
from gff_edit import Editor, parse_path  # noqa: E402

HEADER = struct.Struct("<4s4s12I")
CHECKS = [0]
EXPECTED_CHECKS = 431


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r, want %r" % (label, got, want))


def check_raises(fn, exc, label, needle=None):
    CHECKS[0] += 1
    try:
        fn()
    except exc as e:
        if needle is not None and needle not in str(e):
            raise AssertionError(
                "%s: %r lacks %r" % (label, str(e), needle))
        return e
    raise AssertionError("%s was not refused" % label)


def refused_unchanged(ed, blob, fn, exc, label, needle):
    """Refusal leg: exact reason, data and changes untouched."""
    before = list(ed.changes)
    check_raises(fn, exc, label, needle)
    check_eq(bytes(ed.data), blob, label + " data unchanged")
    check_eq(ed.changes, before, label + " changes unchanged")


class Synth:
    """Minimal synthetic GFF builder (root struct is index 0)."""

    def __init__(self):
        self.labels = []
        self.fields = []      # (ftype, label_idx, data_or_off)
        self.structs = [[]]   # field-index lists; 0 is root
        self.fd = bytearray()
        self.li = bytearray()

    def label(self, name):
        raw = name.encode().ljust(16, b"\x00")[:16]
        if raw not in self.labels:
            self.labels.append(raw)
        return self.labels.index(raw)

    def field(self, name, ftype, doo):
        self.fields.append((ftype, self.label(name), doo))
        return len(self.fields) - 1

    def payload(self, raw):
        off = len(self.fd)
        self.fd += raw
        return off

    def string_field(self, name, raw):
        return self.field(name, 10, self.payload(
            struct.pack("<I", len(raw)) + raw))

    def locstring_payload(self, entries):
        sub = b"".join(struct.pack("<II", lang, len(raw)) + raw
                       for lang, raw in entries)
        return self.payload(
            struct.pack("<III", 8 + len(sub), 0, len(entries)) + sub)

    def list_field(self, name, members):
        off = len(self.li)
        self.li += struct.pack("<%dI" % (len(members) + 1),
                               len(members), *members)
        return self.field(name, 15, off)

    def struct(self, field_indices):
        self.structs.append(list(field_indices))
        return len(self.structs) - 1

    def build(self, root_fields, fd_first=False):
        self.structs[0] = list(root_fields)
        fi = bytearray()
        struct_recs = []
        for fis in self.structs:
            if len(fis) == 0:
                struct_recs.append((0, 0, 0))
            elif len(fis) == 1:
                struct_recs.append((0, fis[0], 1))
            else:
                struct_recs.append((0, len(fi), len(fis)))
                fi += struct.pack("<%dI" % len(fis), *fis)
        blobs = {
            "struct": b"".join(struct.pack("<III", *r)
                               for r in struct_recs),
            "field": b"".join(struct.pack("<III", *r)
                              for r in self.fields),
            "label": b"".join(self.labels),
            "fd": bytes(self.fd),
            "fi": bytes(fi),
            "li": bytes(self.li),
        }
        order = (["fd", "struct", "field", "label", "fi", "li"]
                 if fd_first else
                 ["struct", "field", "label", "fd", "fi", "li"])
        offs = {}
        pos = HEADER.size
        for name in order:
            offs[name] = pos
            pos += len(blobs[name])
        out = bytearray()
        out += HEADER.pack(
            b"BIC ", b"V3.2",
            offs["struct"], len(struct_recs),
            offs["field"], len(self.fields),
            offs["label"], len(self.labels),
            offs["fd"], len(self.fd),
            offs["fi"], len(fi),
            offs["li"], len(self.li))
        for name in order:
            out += blobs[name]
        return bytes(out)


def feat_list(s, name, feat_ids):
    elems = [s.struct([s.field("Feat", 2, fid)]) for fid in feat_ids]
    return s.list_field(name, elems)


def list_feat_values(ed, field_idx):
    """Feat values surviving in one list field, in order."""
    g = GFF(bytes(ed.data))
    _ft, _li, doo = g.fields[field_idx]
    vals = []
    for si in g.list_struct_indices(doo):
        f = Editor(bytes(ed.data))._fields(si)["Feat"]
        vals.append(g.scalar_value(f[1], f[2]))
    return vals


def root_scalar(blob, label):
    ed = Editor(blob)
    _fi, ftype, doo = ed._fields(0)[label]
    return GFF(blob).scalar_value(ftype, doo)


# 0. Harness + Synth self-check.
def test_harness_and_synth():
    tree = ast.parse(open(os.path.abspath(__file__)).read())
    bare = [n for n in ast.walk(tree) if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts in this file")
    try:
        check(False, "negative control")
        raise AssertionError("check(False) did not raise")
    except AssertionError as exc:
        check_eq(str(exc), "negative control",
                 "check() failure carries its label")
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5),
                    s.string_field("Tag", b"OLD")])
    g = GFF(blob)
    check_eq(blob[:8], b"BIC V3.2", "synth magic/version")
    check_eq(g.struct_count, 1, "synth struct count")
    check_eq(g.field_count, 2, "synth field count")
    check_eq(g.label_count, 2, "synth label count")
    check_eq(root_scalar(blob, "Gold"), 5, "synth Gold readback")
    ed = Editor(blob)
    check_eq(g.string_value(ed._fields(0)["Tag"][2]), "OLD",
             "synth Tag readback")
    check_eq(len(blob), HEADER.size + 12 + 24 + 32 + 7 + 8,
             "synth total length arithmetic")
    s = Synth()
    blob_fd = s.build([s.string_field("Tag", b"OLD"),
                       s.field("Gold", 4, 42)], fd_first=True)
    g = GFF(blob_fd)
    check_eq(g.field_data_off, HEADER.size,
             "fd_first puts field data right after header")
    check(g.struct_off > g.field_data_off,
          "fd_first struct section after field data")
    check_eq(root_scalar(blob_fd, "Gold"), 42,
             "fd_first Gold readback")
    s = Synth()
    check_eq(s.label("ABCDEFGHIJKLMNOP1"),
             s.label("ABCDEFGHIJKLMNOP2"),
             "synth labels truncate to 16 bytes and collide")


# 1. Duplicate labels refuse at every entry point, never
#    last-wins; reason pinned, state untouched.
def test_duplicate_labels():
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5), s.field("Gold", 4, 9)])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.set_scalar("Gold", 7),
                      ValueError, "duplicate-label set",
                      "duplicate 'Gold'")
    refused_unchanged(ed, blob, lambda: ed._fields(0),
                      ValueError, "duplicate-label _fields",
                      "refusing to guess")
    refused_unchanged(
        ed, blob, lambda: ed.resolve(parse_path("Gold")),
        ValueError, "duplicate-label resolve", "duplicate 'Gold'")
    # An unrelated duplicate still blocks set_tag: _fields(0)
    # walks the whole root struct.
    refused_unchanged(ed, blob, lambda: ed.set_tag("X"),
                      ValueError, "duplicate Gold blocks set_tag",
                      "duplicate 'Gold'")
    s = Synth()
    blob = s.build([s.string_field("Tag", b"OLD"),
                    s.string_field("Tag", b"NEW")])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.set_tag("X"),
                      ValueError, "duplicate Tag set_tag",
                      "duplicate 'Tag'")
    s = Synth()
    blob = s.build([
        s.field("FirstName", 12, s.locstring_payload([(0, b"Al")])),
        s.field("FirstName", 12, s.locstring_payload([(0, b"Bo")]))])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.rename_firstname("Cy"),
                      ValueError, "duplicate FirstName rename",
                      "duplicate 'FirstName'")
    # Nested struct duplicate.
    s = Synth()
    inner = s.struct([s.field("X", 4, 1), s.field("X", 4, 2)])
    blob = s.build([s.field("Inner", 14, inner)])
    ed = Editor(blob)
    refused_unchanged(ed, blob,
                      lambda: ed.set_scalar("Inner.X", 9),
                      ValueError, "nested duplicate set",
                      "struct 1 has duplicate 'X'")
    # Three-way and mixed-type duplicates.
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5), s.field("Gold", 5, 9),
                    s.field("Gold", 4, 7)])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.set_scalar("Gold", 1),
                      ValueError, "three-way mixed-type duplicate",
                      "duplicate 'Gold'")
    # Label-truncation collision is a duplicate on disk.
    s = Synth()
    blob = s.build([s.field("ABCDEFGHIJKLMNOP1", 4, 5),
                    s.field("ABCDEFGHIJKLMNOP2", 4, 9)])
    ed = Editor(blob)
    refused_unchanged(
        ed, blob,
        lambda: ed.set_scalar("ABCDEFGHIJKLMNOP", 1),
        ValueError, "truncation-collision duplicate",
        "duplicate 'ABCDEFGHIJKLMNOP'")


# 2. Prune/empty act on reachable lists only; surviving
#    element identity read back per list, orphan preserved.
def test_prune_empty_identity():
    s = Synth()
    feat_list(s, "FeatList", [5])
    blob = s.build([s.field("Gold", 4, 5)])
    ed = Editor(blob)
    refused_unchanged(
        ed, blob, lambda: ed.prune_lists("FeatList", "Feat", {5}),
        ValueError, "prune-only-orphan",
        "prune matched no reachable elements")
    s = Synth()
    reach = feat_list(s, "FeatList", [5, 6])
    orphan = feat_list(s, "FeatList", [5])
    blob = s.build([reach])
    ed = Editor(blob)
    check_eq(ed.prune_lists("FeatList", "Feat", {5}), 1,
             "reachable prune count")
    check(ed.verify(), "reachable prune verifies")
    check_eq(list_feat_values(ed, reach), [6],
             "reachable list kept Feat 6, dropped 5")
    check_eq(list_feat_values(ed, orphan), [5],
             "orphan list kept its Feat 5 untouched")
    check_eq(ed.changes,
             [("prune", "FeatList (field %d)" % reach, 2, 1)],
             "prune change record exact")
    # No-match, empty value set, wrong field, missing list.
    s = Synth()
    reach = feat_list(s, "FeatList", [5, 6])
    blob = s.build([reach])
    for label, vals in (("prune no-match", {99}),
                        ("prune empty set", set())):
        ed = Editor(blob)
        refused_unchanged(
            ed, blob,
            lambda ed=ed, v=vals: ed.prune_lists(
                "FeatList", "Feat", v),
            ValueError, label,
            "prune matched no reachable elements")
    ed = Editor(blob)
    refused_unchanged(
        ed, blob, lambda: ed.prune_lists("FeatList", "Nope", {5}),
        KeyError, "prune wrong field label", "has no field 'Nope'")
    ed = Editor(blob)
    refused_unchanged(
        ed, blob, lambda: ed.prune_lists("Nope", "Feat", {5}),
        KeyError, "prune missing list", "no list field named 'Nope'")
    # Prune all reachable.
    ed = Editor(blob)
    check_eq(ed.prune_lists("FeatList", "Feat", {5, 6}), 2,
             "prune-all count")
    check(ed.verify(), "prune-all verifies")
    check_eq(list_feat_values(ed, reach), [],
             "prune-all leaves empty reachable list")
    # Nested reachable list (list inside a list element).
    s = Synth()
    inner = feat_list(s, "InnerList", [5, 6])
    outer_elem = s.struct([inner])
    outer = s.list_field("OuterList", [outer_elem])
    blob = s.build([outer])
    ed = Editor(blob)
    check(inner in ed._reachable_field_indices(),
          "nested list field is reachable")
    check_eq(ed.prune_lists("InnerList", "Feat", {5}), 1,
             "nested prune count")
    check(ed.verify(), "nested prune verifies")
    check_eq(list_feat_values(ed, inner), [6],
             "nested list kept Feat 6")
    # Empty: orphan-only returns 0 untouched; reachable
    # empties with orphan identity preserved; missing list
    # raises KeyError (pinned inconsistency vs prune).
    s = Synth()
    feat_list(s, "ItemList", [5])
    blob = s.build([s.field("Gold", 4, 5)])
    ed = Editor(blob)
    check_eq(ed.empty_lists("ItemList"), 0, "empty orphan-only 0")
    check_eq(bytes(ed.data), blob, "empty orphan-only untouched")
    check_eq(ed.changes, [], "empty orphan-only no record")
    check(ed.verify(), "empty orphan-only verifies")
    refused_unchanged(ed, blob, lambda: ed.empty_lists("NoSuch"),
                      KeyError, "empty missing list",
                      "no list field named 'NoSuch'")
    s = Synth()
    reach = feat_list(s, "ItemList", [5, 6])
    orphan = feat_list(s, "ItemList", [7])
    blob = s.build([reach])
    ed = Editor(blob)
    check_eq(ed.empty_lists("ItemList"), 2, "empty reachable count")
    check(ed.verify(), "empty reachable verifies")
    check_eq(list_feat_values(ed, reach), [],
             "empty reachable list is empty")
    check_eq(list_feat_values(ed, orphan), [7],
             "empty leaves orphan element 7")


# 3. Shared list-indices offset refuses before any rebuild,
#    on prune, empty AND truncate.
def test_shared_offset():
    s = Synth()
    elem = s.struct([s.field("Feat", 2, 5)])
    first = s.list_field("FeatList", [elem])
    second = s.field("OtherList", 15, s.fields[first][2])
    blob = s.build([first, second])
    for label, fn in (
            ("shared offset prune",
             lambda ed: ed.prune_lists("FeatList", "Feat", {5})),
            ("shared offset empty",
             lambda ed: ed.empty_lists("FeatList")),
            ("shared offset truncate",
             lambda ed: ed.truncate_list("FeatList", 0))):
        ed = Editor(blob)
        refused_unchanged(ed, blob, lambda ed=ed, f=fn: f(ed),
                          ValueError, label,
                          "share list-indices offset 0")
    # Truncate guards on a clean list.
    s = Synth()
    reach = feat_list(s, "FeatList", [5, 6])
    blob = s.build([reach])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.truncate_list(
        "FeatList", -1), ValueError, "truncate negative keep",
        "keep must be >= 0")
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.truncate_list(
        "FeatList", 3), ValueError, "truncate keep past end",
        "has 2 elements, cannot keep 3")
    ed = Editor(blob)
    check_eq(ed.truncate_list("FeatList", 2), 0,
             "truncate keep-all removes 0")
    check_eq(list_feat_values(ed, reach), [5, 6],
             "truncate keep-all identity")
    ed = Editor(blob)
    check_eq(ed.truncate_list("FeatList", 1), 1,
             "truncate keep-1 removes 1")
    check(ed.verify(), "truncate verifies")
    check_eq(list_feat_values(ed, reach), [5],
             "truncate kept first element 5")
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5)])
    ed = Editor(blob)
    refused_unchanged(ed, blob,
                      lambda: ed.truncate_list("Gold", 0),
                      TypeError, "truncate non-list",
                      "Gold is not a list field")


# 4. FirstName rename: exact locstring readback both
#    languages, length matrix, malformation matrix.
def loc_blob(entries, total_delta=0, count=None, strref=0):
    s = Synth()
    sub = b"".join(struct.pack("<II", lang, len(raw)) + raw
                   for lang, raw in entries)
    doo = s.payload(struct.pack(
        "<III", 8 + len(sub) + total_delta, strref,
        len(entries) if count is None else count) + sub)
    return s.build([s.field("FirstName", 12, doo)])


def test_firstname():
    blob = loc_blob([(0, b"Al"), (1, b"Bo")])
    ed = Editor(blob)
    check_eq(ed.rename_firstname("Cy"), "Al", "rename returns old")
    check(ed.verify(), "rename verifies")
    check_eq(len(ed.data), len(blob), "rename length unchanged")
    g = GFF(bytes(ed.data))
    doo = Editor(bytes(ed.data))._fields(0)["FirstName"][2]
    check_eq(g.locstring_value(doo), (0, [(0, "Cy"), (1, "Bo")]),
             "rename readback: lang0 new, lang1 preserved")
    # Same byte length, non-ASCII.
    ed = Editor(blob)
    check_eq(ed.rename_firstname("\u00e9"), "Al",
             "rename non-ascii same bytes")
    g = GFF(bytes(ed.data))
    doo = Editor(bytes(ed.data))._fields(0)["FirstName"][2]
    check_eq(g.locstring_value(doo),
             (0, [(0, "\u00e9"), (1, "Bo")]),
             "rename non-ascii readback")
    # Length-changing and non-string refusals.
    for label, name, exc, needle in (
            ("rename shorter", "C", ValueError,
             "new name must be 2 bytes (got 1)"),
            ("rename longer", "Cyd", ValueError,
             "new name must be 2 bytes (got 3)"),
            ("rename empty", "", ValueError,
             "new name must be 2 bytes (got 0)"),
            ("rename non-string", 7, TypeError,
             "new name must be a string")):
        ed = Editor(blob)
        refused_unchanged(
            ed, blob, lambda ed=ed, n=name: ed.rename_firstname(n),
            exc, label, needle)
    # Malformation matrix.
    s = Synth()
    bad = s.payload(struct.pack("<III", 16, 0, 1)
                    + struct.pack("<II", 0, 9999) + b"Al")
    cases = [
        ("firstname entry past EOF",
         s.build([s.field("FirstName", 12, bad)]),
         "runs past its declared size"),
        ("firstname total too big", loc_blob([(0, b"Al")], 4),
         "runs past the field-data block"),
        ("firstname total too small", loc_blob([(0, b"Al")], -4),
         "substring header runs past its declared size"),
        ("firstname count too big", loc_blob([(0, b"Al")], count=2),
         "substring header runs past its declared size"),
        ("firstname count zero", loc_blob([(0, b"Al")], count=0),
         "substrings end at 12"),
        ("firstname no language-0", loc_blob([(1, b"Bo")]),
         "has no language-0 entry"),
        ("firstname duplicate language-0",
         loc_blob([(0, b"Al"), (0, b"Bo")]),
         "has 2 language-0 entries"),
    ]
    for label, bad_blob, needle in cases:
        ed = Editor(bad_blob)
        refused_unchanged(ed, bad_blob,
                          lambda ed=ed: ed.rename_firstname("Cy"),
                          ValueError, label, needle)
    # Pinned as-is: duplicate non-zero language and nonzero
    # strref rename fine, readback exact.
    blob = loc_blob([(0, b"Al"), (1, b"Bo"), (1, b"Cy")],
                    strref=123)
    ed = Editor(blob)
    check_eq(ed.rename_firstname("Dy"), "Al",
             "dup nonzero lang + strref rename")
    g = GFF(bytes(ed.data))
    doo = Editor(bytes(ed.data))._fields(0)["FirstName"][2]
    check_eq(g.locstring_value(doo),
             (123, [(0, "Dy"), (1, "Bo"), (1, "Cy")]),
             "dup nonzero lang readback, strref preserved")
    # Missing / wrong-type FirstName.
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5)])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.rename_firstname("Cy"),
                      KeyError, "firstname missing",
                      "no FirstName field")
    s = Synth()
    blob = s.build([s.string_field("FirstName", b"Al")])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.rename_firstname("Cy"),
                      TypeError, "firstname wrong type",
                      "FirstName is not a CExoLocString")


# 5. --tag in both section layouts, value matrix, header
#    offsets pinned, other fields intact.
def test_tag():
    for fd_first in (False, True):
        for value in ("", "A", "OLD", "NEW-TAG", "\u00e9\u00e9"):
            s = Synth()
            tag = s.string_field("Tag", b"OLD")
            gold = s.field("Gold", 4, 42)
            blob = s.build([tag, gold], fd_first=fd_first)
            before = GFF(blob)
            ed = Editor(blob)
            check_eq(ed.set_tag(value), "OLD",
                     "set_tag returns old fd_first=%s %r"
                     % (fd_first, value))
            check(ed.verify(), "set_tag verifies %r" % value)
            g = GFF(bytes(ed.data))
            e2 = Editor(bytes(ed.data))
            check_eq(g.string_value(e2._fields(0)["Tag"][2]),
                     value, "tag readback %r" % value)
            check_eq(g.scalar_value(4, e2._fields(0)["Gold"][2]),
                     42, "tag leaves Gold intact %r" % value)
            shift = 4 + len(value.encode("utf-8"))
            check_eq(len(ed.data), len(blob) + shift,
                     "tag growth exact %r" % value)
            check_eq(g.field_data_count,
                     before.field_data_count + shift,
                     "tag field-data count grows %r" % value)
            check_eq(g.field_data_off, before.field_data_off,
                     "tag field-data offset fixed %r" % value)
            if fd_first:
                check_eq(g.struct_off, before.struct_off + shift,
                         "fd_first struct offset shifts %r" % value)
            else:
                check_eq(g.struct_off, before.struct_off,
                         "canonical struct offset fixed %r" % value)
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5)])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.set_tag("X"),
                      KeyError, "tag missing", "no Tag field")
    s = Synth()
    blob = s.build([s.field("Tag", 4, 5)])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.set_tag("X"),
                      TypeError, "tag wrong type",
                      "Tag is not a CExoString")


# 6. Replace occurrence matrix + scalar stored-value
#    readbacks and bounds.
def test_replace_and_scalars():
    s = Synth()
    note = s.string_field("Note", b"AAAA AAAA")
    blob = s.build([note])
    ed = Editor(blob)
    check_eq(ed.replace_bytes(b"AAAA", b"BBBB"), 2,
             "replace multi-occurrence count")
    check(ed.verify(), "replace multi verifies")
    check_eq(bytes(ed.data).count(b"BBBB"), 2,
             "replace multi readback count")
    check_eq(bytes(ed.data).count(b"AAAA"), 0,
             "replace leaves no pattern")
    s = Synth()
    note = s.string_field("Note", b"AAAAA")
    blob = s.build([note])
    ed = Editor(blob)
    check_eq(ed.replace_bytes(b"AAAA", b"BBBB"), 1,
             "replace overlapping counts non-overlapping only")
    check_eq(bytes(ed.data).count(b"A"), 1,
             "replace overlap leaves trailing A")
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5)])
    for label, old, new, exc, needle in (
            ("replace empty old", b"", b"BB", ValueError,
             "must not be empty"),
            ("replace empty new", b"AA", b"", ValueError,
             "must not be empty"),
            ("replace identity", b"AB", b"AB", ValueError,
             "identical to the pattern"),
            ("replace shorter", b"AAAA", b"BBB", ValueError,
             "must keep the length"),
            ("replace longer", b"AAAA", b"BBBBB", ValueError,
             "must keep the length"),
            ("replace not found", b"ZZZZ", b"YYYY", ValueError,
             "pattern not found"),
            ("replace str pattern", "AAAA", "BBBB", TypeError,
             "patterns must be bytes"),
            ("replace None pattern", b"AAAA", None, TypeError,
             "patterns must be bytes")):
        ed = Editor(blob)
        refused_unchanged(
            ed, blob,
            lambda ed=ed, o=old, n=new: ed.replace_bytes(o, n),
            exc, label, needle)
    # Float32 stored-value readback: rounding contract.
    s = Synth()
    pos = s.field("Pos", 8,
                  struct.unpack("<I", struct.pack("<f", 1.0))[0])
    blob = s.build([pos])
    ed = Editor(blob)
    check_eq(ed.set_scalar("Pos", 16777217), 1.0,
             "float set returns old")
    check(ed.verify(), "float set verifies")
    check_eq(root_scalar(bytes(ed.data), "Pos"), 16777216.0,
             "float32 stored value is the rounded 16777216")
    # Scalar bounds: overflow raises struct.error, state
    # untouched (pinned as-is, not ValueError).
    for label, ftype, val in (
            ("set u32 negative", 4, -1),
            ("set u32 overflow", 4, 2 ** 32),
            ("set u8 overflow", 0, 256),
            ("set i32 overflow", 5, 2 ** 31),
            ("set u16 negative", 2, -1),
            ("set u32 string", 4, "7"),
            ("set float string", 8, "x")):
        s = Synth()
        blob = s.build([s.field("Gold", ftype, 5)])
        ed = Editor(blob)
        refused_unchanged(
            ed, blob, lambda ed=ed, v=val: ed.set_scalar("Gold", v),
            struct.error, label, "format requires"
            if not isinstance(val, str) else "required argument")
    # Bool sets 1 (pinned as-is); exact readback.
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5)])
    ed = Editor(blob)
    check_eq(ed.set_scalar("Gold", True), 5, "bool set returns old")
    check_eq(root_scalar(bytes(ed.data), "Gold"), 1,
             "bool True stored as 1")
    # Non-inline type refused.
    s = Synth()
    blob = s.build([s.string_field("Tag", b"OLD")])
    ed = Editor(blob)
    refused_unchanged(ed, blob, lambda: ed.set_scalar("Tag", 1),
                      TypeError, "set string field",
                      "is not an inline scalar")


# 7. Verify reads back prune/empty/replace with pinned
#    failure messages; supersede final state read back;
#    zero/unknown/malformed records.
def test_verify():
    s = Synth()
    blob = s.build([s.field("Gold", 4, 5)])
    ed = Editor(blob)
    check(ed.verify(), "verify zero changes")
    ed.changes.append(("bogus", "X", 1, 2))
    check(ed.verify(), "verify unknown kind ignored (pinned)")
    ed.changes = [("set",)]
    check_raises(lambda: ed.verify(), ValueError,
                 "verify malformed tuple", "not enough values")
    # Bogus records: exact expected-vs-actual message.
    s = Synth()
    reach = feat_list(s, "FeatList", [5, 6])
    blob = s.build([reach])
    ed = Editor(blob)
    check_eq(ed.prune_lists("FeatList", "Feat", {5}), 1,
             "verify prune setup")
    check(ed.verify(), "verify prune reads back")
    ed.changes.append(("prune", "FeatList (field %d)" % reach,
                       2, 99))
    exc = check_raises(lambda: ed.verify(), AssertionError,
                       "bogus prune record")
    check_eq(str(exc),
             "FeatList (field %d): kept 99, read 1" % reach,
             "bogus prune message exact")
    s = Synth()
    reach = feat_list(s, "FeatList", [5, 6])
    blob = s.build([reach])
    ed = Editor(blob)
    check_eq(ed.empty_lists("FeatList"), 2, "verify empty setup")
    check(ed.verify(), "verify empty reads back")
    ed.changes.append(("empty", "FeatList (field %d)" % reach,
                       2, 1))
    exc = check_raises(lambda: ed.verify(), AssertionError,
                       "bogus empty record")
    check_eq(str(exc),
             "FeatList (field %d): kept 1, read 0" % reach,
             "bogus empty message exact")
    s = Synth()
    note = s.string_field("Note", b"AAAA")
    blob = s.build([note])
    ed = Editor(blob)
    check_eq(ed.replace_bytes(b"AAAA", b"BBBB"), 1,
             "verify replace setup")
    check(ed.verify(), "verify replace reads back")
    ed.changes.append(("replace", b"BBBB", 1, b"CCCC"))
    exc = check_raises(lambda: ed.verify(), AssertionError,
                       "bogus replace record")
    check_eq(str(exc), "pattern b'BBBB' remains after replace",
             "bogus replace message exact")
    # Supersede: set inside an element a truncate removes.
    s = Synth()
    elems = [s.struct([s.field("X", 4, 1)]),
             s.struct([s.field("X", 4, 2)])]
    lvl = s.list_field("LvlStatList", elems)
    blob = s.build([lvl])
    ed = Editor(blob)
    check_eq(ed.set_scalar("LvlStatList[1].X", 9), 2,
             "supersede set returns old")
    check_eq(ed.truncate_list("LvlStatList", 1), 1,
             "supersede truncate removes 1")
    check(ed.verify(), "superseded set does not fail verify")
    g = GFF(bytes(ed.data))
    _ft, _li, doo = g.fields[lvl]
    members = g.list_struct_indices(doo)
    check_eq(len(members), 1, "supersede final list length 1")
    xf = Editor(bytes(ed.data))._fields(members[0])["X"]
    check_eq(g.scalar_value(xf[1], xf[2]), 1,
             "supersede surviving X is the first element value")
    # Supersede: replace rewrites a set scalar bytes.
    s = Synth()
    blob = s.build([s.field("Gold", 4, 0x41414141)])
    ed = Editor(blob)
    ed.set_scalar("Gold", 0x42424242)
    check_eq(ed.replace_bytes(b"BBBB", b"CCCC"), 1,
             "supersede replace count")
    check(ed.verify(), "superseded scalar does not fail verify")
    check_eq(root_scalar(bytes(ed.data), "Gold"), 0x43434343,
             "supersede final Gold bytes are CCCC")


# 8. CLI hygiene: exact rc/stdout/stderr, every op through
#    the CLI, overwrite and missing-path legs.
def test_cli():
    tool = os.path.join(ROOT, "tools/gff_edit.py")
    s = Synth()
    gold = s.field("Gold", 4, 5)
    tag = s.string_field("Tag", b"OLD")
    first = s.field("FirstName", 12,
                    s.locstring_payload([(0, b"Al"), (1, b"Bo")]))
    note = s.string_field("Note", b"AAAA")
    feats = feat_list(s, "FeatList", [5, 6])
    blob = s.build([gold, tag, first, note, feats])
    usage = ("usage: gff_edit.py <in.bic> <out.bic> [ops...] "
             "(at least one op required)\n")
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in.bic")
        out = os.path.join(tmp, "out.bic")
        with open(src, "wb") as fh:
            fh.write(blob)

        def run(*args):
            if os.path.exists(out):
                os.unlink(out)
            return subprocess.run([sys.executable, tool, *args],
                                  capture_output=True, text=True)

        def expect_fail(args, rc, stderr, label, stdout=""):
            proc = run(*args)
            check_eq(proc.returncode, rc, label + " rc")
            check_eq(proc.stdout, stdout, label + " stdout")
            check_eq(proc.stderr, stderr, label + " stderr")
            check(not os.path.exists(out), label + " no output")
            with open(src, "rb") as fh:
                check_eq(fh.read(), blob, label + " source intact")

        expect_fail((src, out), 2, usage, "cli no ops")
        expect_fail((src, out, "--set"), 2, usage,
                    "cli missing arg")
        expect_fail((src, out, "--set", "Gold=7", "--bogus", "x"),
                    2, usage, "cli unknown op after valid")
        expect_fail((src, out, "--bogus", "x", "--set", "Gold=7"),
                    2, usage, "cli unknown op before valid")
        expect_fail((src, out, "extra", "--set", "Gold=7"),
                    2, usage, "cli extra positional")
        expect_fail((src, out, "--set", "Gold"), 2, usage,
                    "cli set without equals")
        expect_fail((src, out, "--prune", "FeatList"), 2, usage,
                    "cli prune malformed spec")
        expect_fail((src, out, "--replace", "="), 1,
                    "gff_edit: replacement patterns must not "
                    "be empty\n", "cli replace empty")
        expect_fail((src, out, "--replace", "AB=AB"), 1,
                    "gff_edit: replacement is identical to the "
                    "pattern; nothing would change\n",
                    "cli replace identity")
        expect_fail((src, out, "--set", "Gold=xyz"), 1,
                    "gff_edit: invalid literal for int() with "
                    "base 0: 'xyz'\n", "cli set non-integer")
        expect_fail((src, out, "--set", "=7"), 1,
                    "gff_edit: empty component in path ''\n",
                    "cli set empty label")
        missing = os.path.join(tmp, "missing.bic")
        expect_fail((missing, out, "--set", "Gold=7"), 1,
                    "gff_edit: [Errno 2] No such file or "
                    "directory: '%s'\n" % missing,
                    "cli missing source")
        # dst == src: exact rc/stderr, source intact.
        proc = subprocess.run(
            [sys.executable, tool, src, src, "--set", "Gold=7"],
            capture_output=True, text=True)
        check_eq(proc.returncode, 1, "cli dst==src rc")
        check_eq(proc.stdout, "", "cli dst==src stdout")
        check_eq(proc.stderr,
                 "gff_edit: output %s is the input file; "
                 "refusing to clobber it\n" % src,
                 "cli dst==src stderr")
        with open(src, "rb") as fh:
            check_eq(fh.read(), blob, "cli dst==src source intact")
        # Destination in a missing directory: op line prints,
        # then write fails (pinned as-is).
        nodir_out = os.path.join(tmp, "nodir", "out.bic")
        proc = run(src, nodir_out, "--set", "Gold=7")
        check_eq(proc.returncode, 1, "cli nodir rc")
        check_eq(proc.stdout, "Gold: 5 -> 7\n", "cli nodir stdout")
        check(proc.stderr.startswith(
            "gff_edit: [Errno 2] No such file or directory: '"
            + os.path.join(tmp, "nodir", ".gff_edit-")),
            "cli nodir stderr prefix")
        check(not os.path.exists(nodir_out), "cli nodir no output")

        def expect_ok(args, first_lines, label):
            proc = run(src, out, *args)
            check_eq(proc.returncode, 0, label + " rc")
            check_eq(proc.stderr, "", label + " stderr empty")
            lines = proc.stdout.splitlines()
            check_eq(lines[:-1], first_lines,
                     label + " op lines exact")
            check(lines[-1].startswith("wrote %s (" % out)
                  and lines[-1].endswith(
                      "in the common prefix)"),
                  label + " wrote line shape")
            with open(src, "rb") as fh:
                check_eq(fh.read(), blob,
                         label + " source unchanged")
            with open(out, "rb") as fh:
                return fh.read()

        data = expect_ok(("--set", "Gold=7"), ["Gold: 5 -> 7"],
                         "cli set")
        check_eq(root_scalar(data, "Gold"), 7, "cli set readback")
        data = expect_ok(("--tag", "NEW"), ["Tag: 'OLD' -> 'NEW'"],
                         "cli tag")
        g = GFF(data)
        check_eq(g.string_value(
            Editor(data)._fields(0)["Tag"][2]), "NEW",
            "cli tag readback")
        data = expect_ok(("--firstname", "Cy"),
                         ["FirstName: 'Al' -> 'Cy'"],
                         "cli firstname")
        g = GFF(data)
        check_eq(g.locstring_value(
            Editor(data)._fields(0)["FirstName"][2]),
            (0, [(0, "Cy"), (1, "Bo")]), "cli firstname readback")
        data = expect_ok(("--prune", "FeatList:Feat=5"),
                         ["pruned 1 element(s) from FeatList "
                          "lists (field Feat in 5)"], "cli prune")
        check_eq(list_feat_values(Editor(data), feats), [6],
                 "cli prune readback")
        # There is no --empty CLI op (empty_lists is
        # in-process only); pin that refusal exactly.
        proc = run(src, out, "--empty", "FeatList")
        check_eq(proc.returncode, 2, "cli empty is not an op rc")
        check_eq(proc.stderr, usage, "cli empty is not an op usage")
        data = expect_ok(("--truncate", "FeatList=1"),
                         ["truncated FeatList to 1 element(s), "
                          "removed 1"], "cli truncate")
        check_eq(list_feat_values(Editor(data), feats), [5],
                 "cli truncate readback")
        data = expect_ok(("--replace", "AAAA=BBBB"),
                         ["replaced 1 occurrence(s) of 'AAAA' "
                          "with 'BBBB'"], "cli replace")
        check_eq(data.count(b"BBBB"), 1, "cli replace readback")
        check_eq(data.count(b"AAAA"), 0,
                 "cli replace pattern gone")
        data = expect_ok(("--set", "Gold=7", "--tag", "NEW"),
                         ["Gold: 5 -> 7", "Tag: 'OLD' -> 'NEW'"],
                         "cli multi-op order")
        check_eq(root_scalar(data, "Gold"), 7,
                 "cli multi-op Gold readback")
        # Pre-existing destination is overwritten atomically.
        with open(out, "wb") as fh:
            fh.write(b"junk")
        proc = subprocess.run(
            [sys.executable, tool, src, out, "--set", "Gold=7"],
            capture_output=True, text=True)
        check_eq(proc.returncode, 0, "cli overwrite rc")
        with open(out, "rb") as fh:
            check_eq(root_scalar(fh.read(), "Gold"), 7,
                     "cli overwrite readback")


def main():
    test_harness_and_synth()
    test_duplicate_labels()
    test_prune_empty_identity()
    test_shared_offset()
    test_firstname()
    test_tag()
    test_replace_and_scalars()
    test_verify()
    test_cli()
    check_eq(CHECKS[0], EXPECTED_CHECKS + 1,
             "exact check count plain and -O")
    print("test_gff_edit_validators: PASS (%d checks)"
          % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
