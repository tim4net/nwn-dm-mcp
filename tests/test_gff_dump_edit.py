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

print("test_gff_dump_edit: PASS")
