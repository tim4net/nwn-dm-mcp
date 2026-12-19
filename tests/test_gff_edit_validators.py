"""gff_edit residual validators (#295).

Run: python3 tests/test_gff_edit_validators.py

Pins: duplicate labels refused (not last-wins), verify covers
prune/empty/replace and supersedes records a later op
invalidates, prune/empty act on reachable lists only, shared
list offsets refused, firstname locstring bounds + duplicate
language-0 refused with file length unchanged, section-order
safe --tag, empty/identity --replace and float32 --set clean,
CLI no-ops / dst==src / missing-arg / unknown-op hygiene.
"""
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gff_dump import GFF  # noqa: E402
from gff_edit import Editor  # noqa: E402

HEADER = struct.Struct("<4s4s12I")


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


def refused(fn, what):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("%s was not refused" % what)


def feat_list(s, name, feat_ids):
    elems = [s.struct([s.field("Feat", 2, fid)]) for fid in feat_ids]
    return s.list_field(name, elems)


# 1. Duplicate labels in a struct refuse, never last-wins.
s = Synth()
blob = s.build([s.field("Gold", 4, 5), s.field("Gold", 4, 9)])
refused(lambda: Editor(blob).set_scalar("Gold", 7),
        "duplicate-label set")
refused(lambda: Editor(blob)._fields(0), "duplicate-label _fields")

# 2. Prune matching only an orphan list does not report success;
#    a reachable prune counts reachable removals only and the
#    orphan copy is preserved untouched.
s = Synth()
orphan = feat_list(s, "FeatList", [5])
blob = s.build([s.field("Gold", 4, 5)])
ed = Editor(blob)
refused(lambda: ed.prune_lists("FeatList", "Feat", {5}),
        "prune-only-orphan")
assert bytes(ed.data) == blob

s = Synth()
reach = feat_list(s, "FeatList", [5, 6])
orphan = feat_list(s, "FeatList", [5])
blob = s.build([reach])
ed = Editor(blob)
assert ed.prune_lists("FeatList", "Feat", {5}) == 1
assert ed.verify()
counts = sorted(len(m) for _fi, _l, _d, m in ed._all_list_fields())
assert counts == [1, 1], counts  # reachable [6], orphan [5] kept
# Empty likewise: orphan-only returns 0, reachable empties.
s = Synth()
orphan = feat_list(s, "ItemList", [5])
blob = s.build([s.field("Gold", 4, 5)])
assert Editor(blob).empty_lists("ItemList") == 0
try:
    Editor(blob).empty_lists("NoSuchList")
    raise AssertionError("empty missing list was not refused")
except KeyError:
    pass

# 3. Shared list-indices offset refuses before any rebuild.
s = Synth()
elem = s.struct([s.field("Feat", 2, 5)])
first = s.list_field("FeatList", [elem])
shared_doo = s.fields[first][2]
second = s.field("OtherList", 15, shared_doo)
blob = s.build([first, second])
ed = Editor(blob)
refused(lambda: ed.prune_lists("FeatList", "Feat", {5}),
        "shared list offset prune")
assert bytes(ed.data) == blob
refused(lambda: Editor(blob).empty_lists("FeatList"),
        "shared list offset empty")

# 4. Malformed / duplicate-language FirstName refuses, length
#    unchanged; a well-formed rename still works.
s = Synth()
bad = s.payload(struct.pack("<III", 8 + 8, 0, 1)
                + struct.pack("<II", 0, 9999) + b"Al")
blob = s.build([s.field("FirstName", 12, bad)])
ed = Editor(blob)
refused(lambda: ed.rename_firstname("Bo"), "firstname past EOF")
assert len(ed.data) == len(blob)

s = Synth()
doo = s.locstring_payload([(0, b"Al"), (0, b"Bo")])
blob = s.build([s.field("FirstName", 12, doo)])
refused(lambda: Editor(blob).rename_firstname("Cy"),
        "duplicate language-0 firstname")

s = Synth()
doo = s.locstring_payload([(0, b"Al"), (1, b"Bo")])
blob = s.build([s.field("FirstName", 12, doo)])
ed = Editor(blob)
assert ed.rename_firstname("Cy") == "Al"
assert ed.verify() and len(ed.data) == len(blob)

# 5. --tag in a non-canonical section layout (field-data first):
#    every later section offset shifts, other fields intact.
s = Synth()
tag = s.string_field("Tag", b"OLD")
gold = s.field("Gold", 4, 42)
blob = s.build([tag, gold], fd_first=True)
ed = Editor(blob)
assert ed.set_tag("NEW-TAG") == "OLD"
assert ed.verify()
g2 = GFF(bytes(ed.data))
ed2 = Editor(bytes(ed.data))
assert g2.string_value(ed2._fields(0)["Tag"][2]) == "NEW-TAG"
assert g2.scalar_value(4, ed2._fields(0)["Gold"][2]) == 42

# 6. Replace validation + float32 set verification.
s = Synth()
blob = s.build([s.field("Gold", 4, 5)])
refused(lambda: Editor(blob).replace_bytes(b"", b""),
        "empty replace")
refused(lambda: Editor(blob).replace_bytes(b"AB", b"AB"),
        "identity replace")

s = Synth()
pos = s.field("Pos", 8, struct.unpack("<I", struct.pack("<f", 1.0))[0])
blob = s.build([pos])
ed = Editor(blob)
ed.set_scalar("Pos", 16777217)
assert ed.verify()

# 7. Verify actually reads back prune/empty/replace, and a later
#    invalidating op supersedes the earlier record.
s = Synth()
reach = feat_list(s, "FeatList", [5, 6])
blob = s.build([reach])
ed = Editor(blob)
assert ed.prune_lists("FeatList", "Feat", {5}) == 1
assert ed.verify()
ed.changes.append(("prune", "FeatList (field %d)" % reach, 2, 99))
try:
    ed.verify()
    raise AssertionError("bogus prune record verified")
except AssertionError as exc:
    assert "bogus" not in str(exc)

s = Synth()
reach = feat_list(s, "FeatList", [5, 6])
blob = s.build([reach])
ed = Editor(blob)
assert ed.empty_lists("FeatList") == 2
assert ed.verify()
ed.changes.append(("empty", "FeatList (field %d)" % reach, 2, 1))
try:
    ed.verify()
    raise AssertionError("bogus empty record verified")
except AssertionError as exc:
    assert "bogus" not in str(exc)

s = Synth()
note = s.string_field("Note", b"AAAA")
blob = s.build([note])
ed = Editor(blob)
assert ed.replace_bytes(b"AAAA", b"BBBB") == 1
assert ed.verify()
ed.changes.append(("replace", b"BBBB", 1, b"CCCC"))
try:
    ed.verify()
    raise AssertionError("bogus replace record verified")
except AssertionError as exc:
    assert "bogus" not in str(exc)

# Set inside an element a later truncate removes: superseded,
# not a spurious verify failure.
s = Synth()
elems = [s.struct([s.field("X", 4, 1)]),
         s.struct([s.field("X", 4, 2)])]
lvl = s.list_field("LvlStatList", elems)
blob = s.build([lvl])
ed = Editor(blob)
ed.set_scalar("LvlStatList[1].X", 9)
ed.truncate_list("LvlStatList", 1)
assert ed.verify()

# Set a scalar a later replace rewrites: superseded.
s = Synth()
blob = s.build([s.field("Gold", 4, 0x41414141)])
ed = Editor(blob)
ed.set_scalar("Gold", 0x42424242)
ed.replace_bytes(b"BBBB", b"CCCC")
assert ed.verify()

# 8. CLI hygiene: no ops, dst==src, missing arg, unknown op
#    after a valid op, empty/identity replace.
tool = os.path.join(ROOT, "tools/gff_edit.py")
s = Synth()
blob = s.build([s.field("Gold", 4, 5),
                s.string_field("Tag", b"OLD")])
with tempfile.TemporaryDirectory() as tmp:
    src = os.path.join(tmp, "in.bic")
    out = os.path.join(tmp, "out.bic")
    with open(src, "wb") as fh:
        fh.write(blob)

    def run(*args):
        return subprocess.run([sys.executable, tool, *args],
                              capture_output=True, text=True)

    proc = run(src, out)
    assert proc.returncode == 2, (proc.returncode, proc.stdout)
    assert not os.path.exists(out)

    proc = run(src, src, "--set", "Gold=7")
    assert proc.returncode != 0, proc.stdout
    assert "Traceback" not in proc.stderr
    with open(src, "rb") as fh:
        assert fh.read() == blob

    proc = run(src, out, "--set")
    assert proc.returncode == 2, (proc.returncode, proc.stderr)
    assert "Traceback" not in proc.stderr
    assert not os.path.exists(out)

    proc = run(src, out, "--set", "Gold=7", "--bogus", "x")
    assert proc.returncode == 2, (proc.returncode, proc.stdout)
    assert "->" not in proc.stdout, proc.stdout
    assert not os.path.exists(out)

    for spec in ("=", "AB=AB"):
        proc = run(src, out, "--replace", spec)
        assert proc.returncode == 1, (spec, proc.returncode,
                                      proc.stdout, proc.stderr)
        assert "Traceback" not in proc.stderr
        assert not os.path.exists(out)

    proc = run(src, out, "--set", "Gold=7")
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    g2 = GFF(open(out, "rb").read())
    assert g2.scalar_value(4, Editor(open(out, "rb").read())
                           ._fields(0)["Gold"][2]) == 7

print("test_gff_edit_validators: PASS")
