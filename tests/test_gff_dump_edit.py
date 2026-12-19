"""gff_dump/gff_edit: bounds, 16-char ResRef, negative index.

Run: python3 tests/test_gff_dump_edit.py

Defects pinned (reproduced on fixtures/bic/legalplayer1.bic at
a51ba11 before the fix):
- A 16-char ResRef dumped with a leading control char and its
  last character cut (fixed 16-byte slot assumption); the real
  fixture carries bloodstainednote / nw_it_mpotion001.
- Declared string/void/locstring/scalar/list sizes and offsets
  were trusted: an inflated length silently borrowed bytes from
  neighbouring sections, a truncated file tracebacked.
- SkillList[-1].Rank silently edited the LAST skill; a repeated
  --set on one path failed verify() against its own first write.
"""
import glob
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gff_dump import GFF, Dumper  # noqa: E402
from gff_edit import Editor, parse_path  # noqa: E402

FIXTURE = os.path.join(ROOT, "fixtures/bic/legalplayer1.bic")
data = open(FIXTURE, "rb").read()
g = GFF(data)


def refused(fn, what):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("%s was not refused" % what)


# Every shipped fixture still parses and dumps clean.
for path in sorted(glob.glob(os.path.join(ROOT, "fixtures/bic/*.bic"))):
    blob = open(path, "rb").read()
    assert Dumper(GFF(blob)).dump(), path

# 16-char ResRefs read back whole, no control-char prefix.
resrefs = [g.resref_value(doo) for ft, _li, doo in g.fields if ft == 11]
assert "bloodstainednote" in resrefs, resrefs
assert "nw_it_mpotion001" in resrefs, resrefs
assert all(len(r) <= 16 and r.isprintable() for r in resrefs), resrefs

# Truncation and section lies refuse with ValueError, no traceback
# types leaking out of the parser.
refused(lambda: GFF(data[:20]), "truncated header")
refused(lambda: GFF(data[:len(data) // 2]), "truncated tail")
mut = bytearray(data)
struct.pack_into("<I", mut, 44, g.field_indices_count - 2)
refused(lambda: GFF(bytes(mut)), "odd field-indices byte count")
mut = bytearray(data)
mut[4:8] = b"V9.9"
refused(lambda: GFF(bytes(mut)), "non-V3.2 version")
mut = bytearray(data)
struct.pack_into("<I", mut, g.field_off, 0x1000000 | mut[g.field_off])
refused(lambda: GFF(bytes(mut)), "field type garbage in upper bytes")

# Inflated declared lengths refuse instead of borrowing bytes.
# (The fixture has no VOID field; void_value shares the same
# length-prefixed layout, so drive it at a string payload.)
for ft, _li, doo in g.fields:
    if ft == 10:
        mut = bytearray(data)
        struct.pack_into("<I", mut, g.field_data_off + doo, 10 ** 7)
        gg = GFF(bytes(mut))
        refused(lambda: gg.string_value(doo), "inflated CExoString")
        refused(lambda: gg.void_value(doo), "inflated VOID")
        break
else:
    raise AssertionError("fixture has no CExoString field")
refused(lambda: g.string_value(g.field_data_count + 5000),
        "string offset past field-data")
refused(lambda: g.scalar_value(6, g.field_data_count + 5000),
        "DWORD64 offset past field-data")
refused(lambda: g.list_struct_indices(g.list_indices_count + 5000),
        "list offset past list-indices")
refused(lambda: g.resref_value(g.field_data_count - 1),
        "resref running past field-data")

# LocString substring count past its declared size refuses.
for ft, _li, doo in g.fields:
    if ft == 12:
        mut = bytearray(data)
        total, _sr, cnt = struct.unpack_from(
            "<III", data, g.field_data_off + doo)
        struct.pack_into("<I", mut, g.field_data_off + doo + 8, cnt + 50)
        gg = GFF(bytes(mut))
        refused(lambda: gg.locstring_value(doo),
                "locstring count past declared size")
        break

# Label index past the label table refuses in the dump.
mut = bytearray(data)
struct.pack_into("<I", mut, g.field_off + 4, g.label_count + 99)
refused(lambda: Dumper(GFF(bytes(mut))).dump(), "label index oob")

# Negative / malformed path indices refuse; the last element is
# never edited by accident.
refused(lambda: parse_path("SkillList[-1].Rank"), "negative index")
refused(lambda: parse_path("SkillList[x].Rank"), "non-integer index")
refused(lambda: parse_path("SkillList[0.Rank"), "malformed bracket")
refused(lambda: Editor(data).set_scalar("SkillList[-1].Rank", 7),
        "negative-index set")

# Repeated --set on one path: last write wins and verifies.
ed = Editor(data)
ed.set_scalar("SkillList[0].Rank", 3)
ed.set_scalar("SkillList[0].Rank", 5)
assert ed.verify()
fi, ft, doo = ed.resolve(parse_path("SkillList[0].Rank"))
# resolve reads the pre-edit parse; check the written bytes via a
# fresh parse of the edited data instead.
g2 = GFF(bytes(ed.data))
ed2 = Editor(bytes(ed.data))
fi, ft, doo = ed2.resolve(parse_path("SkillList[0].Rank"))
assert g2.scalar_value(ft, doo) == 5

# CLI: corrupt input exits nonzero with a clean message and does
# not write the output file.
with tempfile.TemporaryDirectory() as tmp:
    bad = os.path.join(tmp, "bad.bic")
    out = os.path.join(tmp, "out.bic")
    with open(bad, "wb") as fh:
        fh.write(data[:len(data) // 2])
    for argv in ([sys.executable, os.path.join(ROOT, "tools/gff_dump.py"),
                  bad],
                 [sys.executable, os.path.join(ROOT, "tools/gff_edit.py"),
                  bad, out, "--set", "Gold=1"],
                 [sys.executable, os.path.join(ROOT, "tools/gff_edit.py"),
                  FIXTURE, out, "--set", "SkillList[-1].Rank=7"]):
        proc = subprocess.run(argv, capture_output=True, text=True)
        assert proc.returncode != 0, argv
        assert "Traceback" not in proc.stderr, proc.stderr
        assert not os.path.exists(out), argv

# --- #293 residual audit: rendering injectivity + parser/CLI ---
HEADER = struct.Struct("<4s4s12I")


class Synth:
    """Minimal synthetic GFF builder (root struct is index 0)."""

    def __init__(self):
        self.labels = []      # raw 16-byte label slots
        self.fields = []      # (ftype, label_idx, data_or_off)
        self.structs = [[]]   # field-index lists; 0 is root
        self.fd = bytearray()
        self.li = bytearray()

    def label(self, name):
        raw = name if isinstance(name, bytes) else name.encode()
        raw = raw.ljust(16, b"\x00")[:16]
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

    def locstring_field(self, name, raw):
        sub = struct.pack("<II", 0, len(raw)) + raw
        return self.field(name, 12, self.payload(
            struct.pack("<III", 8 + len(sub), 0, 1) + sub))

    def double_field(self, name, value):
        return self.field(name, 9, self.payload(
            struct.pack("<d", value)))

    def float_field(self, name, value):
        return self.field(name, 8, struct.unpack(
            "<I", struct.pack("<f", value))[0])

    def list_field(self, name, members):
        off = len(self.li)
        self.li += struct.pack("<%dI" % (len(members) + 1),
                               len(members), *members)
        return self.field(name, 15, off)

    def struct(self, field_indices):
        self.structs.append(list(field_indices))
        return len(self.structs) - 1

    def build(self, root_fields):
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
        struct_off = HEADER.size
        field_off = struct_off + len(struct_recs) * 12
        label_off = field_off + len(self.fields) * 12
        fd_off = label_off + len(self.labels) * 16
        fi_off = fd_off + len(self.fd)
        li_off = fi_off + len(fi)
        out = bytearray()
        out += HEADER.pack(
            b"BIC ", b"V3.2",
            struct_off, len(struct_recs),
            field_off, len(self.fields),
            label_off, len(self.labels),
            fd_off, len(self.fd),
            fi_off, len(fi),
            li_off, len(self.li))
        for rec in struct_recs:
            out += struct.pack("<III", *rec)
        for rec in self.fields:
            out += struct.pack("<III", *rec)
        for raw in self.labels:
            out += raw
        out += self.fd + fi + self.li
        return bytes(out)


def dump_of(blob):
    return Dumper(GFF(blob)).dump()


# 1. Root-level VarTable renders count only, owner stamp hidden.
s = Synth()
elem = s.struct([s.string_field("Name", b"ownerstamp"),
                 s.field("Value", 5, 7)])
blob = s.build([s.list_field("VarTable", [elem])])
text = dump_of(blob)
assert "ownerstamp" not in text, text
assert "VarTable" in text and "count=1" in text, text

# 2. Strings differing only past char 200 dump differently,
# with the full length and a truncation marker named.
def long_string_dump(tail):
    s = Synth()
    return dump_of(s.build([s.string_field(
        "Note", b"a" * 250 + tail)]))
assert long_string_dump(b"X") != long_string_dump(b"Y")
assert "len=251" in long_string_dump(b"X")
assert "truncated" in long_string_dump(b"X")
def long_loc_dump(tail):
    s = Synth()
    return dump_of(s.build([s.locstring_field(
        "Name", b"b" * 250 + tail)]))
assert long_loc_dump(b"X") != long_loc_dump(b"Y")

# 3. Float/double rounding must not hide mutations.
def double_dump(v):
    s = Synth()
    return dump_of(s.build([s.double_field("Pos", v)]))
assert double_dump(1.0) != double_dump(1.0 + 1e-9)
def float_dump(v):
    s = Synth()
    return dump_of(s.build([s.float_field("Pos", v)]))
assert float_dump(0.0) != float_dump(-0.0)
assert float_dump(1.0) != float_dump(1.0 + 1e-7)

# 4. Zero-struct file refuses with ValueError, clean CLI exit.
zero = HEADER.pack(b"BIC ", b"V3.2", *([HEADER.size, 0] * 6))
refused(lambda: GFF(zero), "zero-struct GFF")
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "zero.bic")
    with open(path, "wb") as fh:
        fh.write(zero)
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools/gff_dump.py"),
         path], capture_output=True, text=True)
    assert proc.returncode != 0, proc.stdout
    assert "Traceback" not in proc.stderr, proc.stderr

# 5. Aliased sections / header aliasing / bad file_type refuse.
s = Synth()
good = s.build([s.field("Gold", 4, 5)])
assert dump_of(good)
mut = bytearray(good)
struct.pack_into("<I", mut, 16, HEADER.size)  # field_off := struct_off
refused(lambda: GFF(bytes(mut)), "field section aliasing struct")
mut = bytearray(good)
struct.pack_into("<I", mut, 8, 0)  # struct_off into header
refused(lambda: GFF(bytes(mut)), "struct section in header")
mut = bytearray(good)
mut[0:4] = b"B\x00C "
refused(lambda: GFF(bytes(mut)), "non-printable file_type")

# 6. Non-decodable bytes render escaped and distinctly; label
# bytes after the first NUL are flagged, not ignored.
def string_dump(raw):
    s = Synth()
    return dump_of(s.build([s.string_field("Note", raw)]))
assert string_dump(b"\xff") != string_dump(b"\xfe")
assert "\ufffd" not in string_dump(b"\xff")
def label_dump(raw_label):
    s = Synth()
    return dump_of(s.build([s.field(raw_label, 4, 5)]))
assert label_dump(b"Gold\x00JUNK") != label_dump(b"Gold")
assert label_dump(b"G\xffld") != label_dump(b"G\xfeld")
assert "\ufffd" not in label_dump(b"G\xffld")

# 7. CLI: outfile == infile refuses intact, extra argv exits 2,
# --help exits 0 with usage.
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "char.bic")
    with open(path, "wb") as fh:
        fh.write(good)
    tool = os.path.join(ROOT, "tools/gff_dump.py")
    proc = subprocess.run([sys.executable, tool, path, path],
                          capture_output=True, text=True)
    assert proc.returncode != 0, proc.stdout
    assert "Traceback" not in proc.stderr, proc.stderr
    with open(path, "rb") as fh:
        assert fh.read() == good
    proc = subprocess.run(
        [sys.executable, tool, path, os.path.join(tmp, "o.txt"),
         "extra"], capture_output=True, text=True)
    assert proc.returncode == 2, (proc.returncode, proc.stdout)
    proc = subprocess.run([sys.executable, tool, "--help"],
                          capture_output=True, text=True)
    assert proc.returncode == 0, (proc.returncode, proc.stderr)
    assert "usage" in (proc.stdout + proc.stderr).lower()

print("test_gff_dump_edit: PASS")
