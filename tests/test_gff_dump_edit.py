#!/usr/bin/env python3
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

Audit-hardened (#541): every verdict goes through check() /
check_eq() / expect_raises() with an explicit counter, so the
verdict survives python3 -O (bare asserts vanish there and the
old PASS print was unconditional); an AST self-check pins zero
bare asserts in this file. The fixture sweep pins the exact
fixture name set with size/hash and exact dump length/hash per
fixture, the exact ResRef list, and refusal messages (not just
exception type) with no skippable leg. Bounds, path-grammar,
set-type, CLI (timed, exact rc/stdout/stderr, success legs and
pre-existing-output legs for both tools), section-aliasing and
rendering legs pin exact values/lines instead of truthiness or
inequality; the synth builder is anchored by a golden byte
vector. Accepted path quirks (int() whitespace/sign/leading
zeros) are pinned as-is so a grammar change is a visible diff.
"""
import ast
import glob
import hashlib
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gff_dump import GFF, Dumper  # noqa: E402
from gff_edit import Editor, parse_path  # noqa: E402

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def expect_raises(exc_type, message, fn, label):
    CHECKS[0] += 1
    try:
        fn()
    except exc_type as exc:
        if message not in str(exc):
            raise AssertionError(
                "check failed: %s\nmessage %r does not "
                "contain %r" % (label, str(exc), message))
        return
    except Exception as exc:
        raise AssertionError(
            "check failed: %s\nraised %s: %s, want %s"
            % (label, type(exc).__name__, exc,
               exc_type.__name__))
    raise AssertionError(
        "check failed: %s\nwas not refused" % label)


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


def run_cli(argv):
    proc = subprocess.run(argv, capture_output=True, text=True,
                          timeout=30)
    return proc.returncode, proc.stdout, proc.stderr


# name -> (size, sha256[:16], dump chars, dump sha256[:16],
#          dump lines)
FIXTURES = {
    "glimmer-20261204.bic":
        (49799, "c1097d005b488609", 30426,
         "2b550b96049d16aa", 301),
    "glimmer-20261206-1750.bic":
        (49834, "dc21dadef5087b97", 30505,
         "d63a948f303b2c73", 303),
    "glimmer-20261207-0011.bic":
        (49831, "640cb04bad09321a", 30505,
         "d05a66bffebb7b7d", 303),
    "kitteh.bic":
        (43057, "a840189b7e9b929d", 29850,
         "0f1bdf7348221019", 298),
    "legalplayer1.bic":
        (43020, "84a605d7dc2fcd24", 29541,
         "5ce002267239831b", 292),
    "legalplayer2.bic":
        (28905, "560b4ae845d3b412", 20080,
         "b6c281c4769d0cc4", 295),
    "merrickdupelade.bic":
        (14413, "8748c72f607988d2", 13436,
         "540f7d4058a5452e", 220),
    "rgxrogue1.bic":
        (42970, "56a6beeecfa9f83c", 9651,
         "4b3b12d66d320f3d", 269),
    "rgxtrap1.bic":
        (42971, "e08b8685b2a0b89d", 9652,
         "d5e395fe88d561a0", 269),
    "rgxwiz1.bic":
        (49804, "fd3e007dab500b76", 10879,
         "0043d9477e110f3c", 287),
    "tediagine.bic":
        (51027, "49f08c5b66aecf88", 33637,
         "618e6483d15c16c7", 357),
}

RESREFS = ["", "po_shkitsune9t_", "", "default", "default",
           "default", "default", "default", "default",
           "default", "default", "default", "default",
           "default", "default", "default", "tgwvol01_315",
           "largeshield020", "x3_it_pchide", "wblms003",
           "nw_arhe001", "dmfi_playerbook",
           "bloodstainednote", "subdualmodetog",
           "plns_toggle0", "habd_bandages", "dmfi_pc_follow",
           "dmfi_pc_dicebag", "dmfi_pc_emote",
           "nw_it_torch001", "nw_it_mpotion001", "hlslang_8",
           "tgwvol01_211", "tgwvol01_141"]


def main():
    # No bare asserts anywhere in this file: the verdict must
    # survive python3 -O.
    with open(os.path.realpath(__file__)) as fh:
        tree = ast.parse(fh.read())
    check_eq([n.lineno for n in ast.walk(tree)
              if isinstance(n, ast.Assert)], [],
             "no bare assert nodes in this file")

    fixture = os.path.join(ROOT, "fixtures/bic/legalplayer1.bic")
    with open(fixture, "rb") as fh:
        data = fh.read()
    g = GFF(data)
    check_eq((g.file_type, g.file_version, g.struct_count,
              g.field_count, g.label_count,
              g.field_data_count, g.field_indices_count,
              g.list_indices_count, len(data)),
             (b"BIC ", b"V3.2", 230, 1549, 288, 10248, 5744,
              1016, 43020),
             "legalplayer1 header tuple")

    # Every shipped fixture parses and dumps to its exact
    # pinned dump; the sweep itself cannot pass vacuously.
    paths = sorted(glob.glob(
        os.path.join(ROOT, "fixtures/bic/*.bic")))
    check_eq([os.path.basename(p) for p in paths],
             sorted(FIXTURES), "exact fixture name set")
    for path in paths:
        with open(path, "rb") as fh:
            blob = fh.read()
        text = Dumper(GFF(blob)).dump()
        check_eq((len(blob),
                  hashlib.sha256(blob).hexdigest()[:16],
                  len(text),
                  hashlib.sha256(
                      text.encode()).hexdigest()[:16],
                  text.count("\n")),
                 FIXTURES[os.path.basename(path)],
                 "fixture pin " + os.path.basename(path))

    # 16-char ResRefs read back whole, exact full list in
    # field order (order and duplicates pinned).
    resrefs = [g.resref_value(doo)
               for ft, _li, doo in g.fields if ft == 11]
    check_eq(resrefs, RESREFS, "exact ResRef list")
    check_eq([r for r in resrefs if len(r) == 16],
             ["bloodstainednote", "nw_it_mpotion001"],
             "16-char ResRefs whole")
    check_eq(Dumper(GFF(data)).dump().splitlines()[:6],
             ["DataMigration [INT] = 1",
              "FirstName [CExoLocString] strref=4294967295 "
              "(lang0='Legal1')",
              "LastName [CExoLocString] strref=4294967295 "
              "(lang0='')",
              "Description [CExoLocString] strref=4294967295 "
              "(lang0='The wild, empty savannah is not enough "
              "to satisfy your natural curiosity about the "
              "world for any length of time. Forsaking your "
              "own pride, at least for the time being, your "
              "wanderings have brought you' len=281 truncated "
              "sha256=d8834903afa05d95)",
              "DescriptionOverr [CExoString] = ''",
              "IsPC [BYTE] = 1"],
             "dump head lines exact")

    # Truncation at each edge refuses with its exact reason.
    for n, msg in [(0, "truncated GFF header: 0 bytes, need 56"),
                   (20, "truncated GFF header: 20 bytes, "
                        "need 56"),
                   (55, "truncated GFF header: 55 bytes, "
                        "need 56"),
                   (56, "truncated GFF: struct section at "
                        "56+2760 runs past end of file "
                        "(56 bytes)"),
                   (len(data) // 2,
                    "truncated GFF: label section at "
                    "21404+4608 runs past end of file "
                    "(21510 bytes)")]:
        expect_raises(ValueError, msg,
                      lambda n=n: GFF(data[:n]),
                      "truncated at %d" % n)
    mut = bytearray(data)
    struct.pack_into("<I", mut, 44, g.field_indices_count - 2)
    expect_raises(ValueError,
                  "indices byte counts must be multiples of 4 "
                  "(field 5742, list 1016)",
                  lambda: GFF(bytes(mut)),
                  "odd field-indices byte count")
    for ver in (b"V9.9", b"V3.1", b"v3.2"):
        mut = bytearray(data)
        mut[4:8] = ver
        expect_raises(ValueError,
                      "unsupported GFF version %r, expected V3.2"
                      % ver,
                      lambda mut=mut: GFF(bytes(mut)),
                      "version %r" % ver)
    mut = bytearray(data)
    struct.pack_into("<I", mut, g.field_off,
                     0x1000000 | mut[g.field_off])
    expect_raises(ValueError, "field 0 has unknown type 16777221",
                  lambda: GFF(bytes(mut)),
                  "field type garbage in upper bytes")
    for ftype in (b"B\x00C ", b"BIC\x7f", b"\x1fIC "):
        mut = bytearray(data)
        mut[0:4] = ftype
        expect_raises(ValueError, "is not printable ASCII",
                      lambda mut=mut: GFF(bytes(mut)),
                      "file_type %r" % ftype)
    mut = bytearray(data)
    mut[0:4] = b" BIC"
    check_eq(GFF(bytes(mut)).file_type, b" BIC",
             "leading-space file_type is printable, accepted")

    # Inflated declared lengths refuse instead of borrowing
    # bytes. (The fixture has no VOID field; void_value shares
    # the same length-prefixed layout, so drive it at a string
    # payload.)
    string_doos = [doo for ft, _li, doo in g.fields if ft == 10]
    check_eq(string_doos[:3], [347, 10237, 356],
             "first CExoString offsets")
    doo = string_doos[0]
    for inflated in (10 ** 7, g.field_data_count):
        mut = bytearray(data)
        struct.pack_into("<I", mut, g.field_data_off + doo,
                         inflated)
        gg = GFF(bytes(mut))
        expect_raises(
            ValueError,
            "CExoString at field-data offset %d+%d runs past "
            "the field-data block (10248 bytes)"
            % (doo + 4, inflated),
            lambda gg=gg: gg.string_value(doo),
            "inflated CExoString %d" % inflated)
        expect_raises(
            ValueError,
            "VOID at field-data offset %d+%d runs past the "
            "field-data block (10248 bytes)"
            % (doo + 4, inflated),
            lambda gg=gg: gg.void_value(doo),
            "inflated VOID %d" % inflated)

    # Per-accessor exact-boundary matrix against the
    # 10248-byte field-data / 1016-byte list-indices blocks.
    c = g.field_data_count
    check_eq(g.scalar_value(6, c - 8), 3549769301731267072,
             "DWORD64 at exact last slot")
    check_eq(g.list_struct_indices(0), [1],
             "list at offset 0 exact members")
    check_eq(len(g.struct_field_indices(0)), 156,
             "root struct field count")
    for label, fn, msg in [
            ("string header straddling end",
             lambda: g.string_value(c - 3),
             "CExoString at field-data offset 10245+4 runs "
             "past the field-data block (10248 bytes)"),
            ("string at end",
             lambda: g.string_value(c),
             "CExoString at field-data offset 10248+4"),
            ("string negative offset",
             lambda: g.string_value(-1),
             "CExoString at field-data offset -1+4"),
            ("string length at last slot overruns",
             lambda: g.string_value(c - 4),
             "CExoString at field-data offset "
             "10248+826495071"),
            ("void length at last slot overruns",
             lambda: g.void_value(c - 4),
             "VOID at field-data offset 10248+826495071"),
            ("resref length byte past 16",
             lambda: g.resref_value(c - 1),
             "ResRef length 49 exceeds 16"),
            ("resref at end",
             lambda: g.resref_value(c),
             "ResRef at field-data offset 10248+1"),
            ("DWORD64 straddling end",
             lambda: g.scalar_value(6, c - 7),
             "scalar field at field-data offset 10241+8"),
            ("DWORD64 past end",
             lambda: g.scalar_value(6, c + 5000),
             "scalar field at field-data offset 15248+8"),
            ("locstring header straddling end",
             lambda: g.locstring_value(c - 11),
             "CExoLocString at field-data offset 10237+12"),
            ("locstring total overruns",
             lambda: g.locstring_value(c - 12),
             "CExoLocString at field-data offset 10236+1796"),
            ("list count word straddling end",
             lambda: g.list_struct_indices(
                 g.list_indices_count - 3),
             "list at list-indices offset 1013 runs past "
             "the list-indices block (1016 bytes)"),
            ("list at end",
             lambda: g.list_struct_indices(
                 g.list_indices_count),
             "list at list-indices offset 1016 runs past"),
            ("list claims past block",
             lambda: g.list_struct_indices(
                 g.list_indices_count - 4),
             "list at list-indices offset 1012 claims 228 "
             "elements, past the 1016-byte block"),
            ("struct index negative",
             lambda: g.struct_field_indices(-1),
             "struct index -1 out of range (230 structs)"),
            ("struct index at count",
             lambda: g.struct_field_indices(g.struct_count),
             "struct index 230 out of range (230 structs)")]:
        expect_raises(ValueError, msg, fn, label)

    # LocString substring count past its declared size refuses;
    # the search leg cannot silently skip.
    loc_doos = [doo for ft, _li, doo in g.fields if ft == 12]
    check_eq(loc_doos[:3], [0, 26, 46],
             "first CExoLocString offsets")
    doo = loc_doos[0]
    total, _sr, cnt = struct.unpack_from(
        "<III", data, g.field_data_off + doo)
    check_eq((total, cnt), (22, 1), "FirstName locstring shape")
    mut = bytearray(data)
    struct.pack_into("<I", mut, g.field_data_off + doo + 8,
                     cnt + 50)
    gg = GFF(bytes(mut))
    expect_raises(ValueError,
                  "CExoLocString substring header runs past "
                  "its declared size",
                  lambda: gg.locstring_value(doo),
                  "locstring count past declared size")

    # Label index past the label table refuses in the dump.
    mut = bytearray(data)
    struct.pack_into("<I", mut, g.field_off + 4,
                     g.label_count + 99)
    expect_raises(ValueError,
                  "field 0 references label 387, past the 288 "
                  "labels present",
                  lambda: Dumper(GFF(bytes(mut))).dump(),
                  "label index oob")

    # Path grammar matrix: refusals pin their reason, accepted
    # int() quirks pin their exact parse.
    for path, msg in [
            ("", "empty component in path ''"),
            (".", "empty component"),
            ("Gold.", "empty component"),
            (".Gold", "empty component"),
            ("Gold..Rank", "empty component"),
            ("SkillList[0].", "empty component"),
            ("SkillList[-1].Rank", "negative list index"),
            ("SkillList[x].Rank", "is not an integer"),
            ("SkillList[].Rank", "is not an integer"),
            ("SkillList[0.Rank", "malformed list index"),
            ("SkillList[0]Rank", "malformed list index"),
            ("SkillList[0][1].Rank", "malformed list index"),
            ("Gold]", "malformed list index"),
            ("Gold[", "malformed list index"),
            ("[0].Rank", "missing label")]:
        expect_raises(ValueError, msg,
                      lambda path=path: parse_path(path),
                      "parse_path %r" % path)
    for path, want in [
            ("Gold", [("Gold", None)]),
            ("SkillList[0].Rank",
             [("SkillList", 0), ("Rank", None)]),
            ("SkillList[+0].Rank",
             [("SkillList", 0), ("Rank", None)]),
            ("SkillList[00].Rank",
             [("SkillList", 0), ("Rank", None)]),
            ("SkillList[ 0].Rank",
             [("SkillList", 0), ("Rank", None)]),
            ("SkillList[-0].Rank",
             [("SkillList", 0), ("Rank", None)]),
            ("SkillList[999999999999].Rank",
             [("SkillList", 999999999999), ("Rank", None)]),
            (" SkillList[0].Rank",
             [(" SkillList", 0), ("Rank", None)])]:
        check_eq(parse_path(path), want,
                 "parse_path accepted %r" % path)
    expect_raises(ValueError, "negative list index",
                  lambda: Editor(data).set_scalar(
                      "SkillList[-1].Rank", 7),
                  "negative-index set")

    # Repeated --set on one path: last write wins, verifies,
    # type/offset pinned, and the byte diff is exactly the
    # edited slot.
    ed = Editor(data)
    check_eq(ed.set_scalar("SkillList[0].Rank", 3), 4,
             "Rank old value")
    check_eq(ed.set_scalar("SkillList[0].Rank", 5), 4,
             "Rank old value on repeated set")
    check_eq(ed.verify(), True, "repeated set verifies")
    ed2 = Editor(bytes(ed.data))
    check_eq(ed2.resolve(parse_path("SkillList[0].Rank")),
             (153, 0, 5), "Rank resolve after edit")
    check_eq(GFF(bytes(ed.data)).scalar_value(0, 5), 5,
             "Rank readback")
    check_eq([i for i, (a, b) in enumerate(zip(data, ed.data))
              if a != b], [4660],
             "Rank edit byte diff is the one slot byte")

    # set_scalar type matrix with exact readback / refusals.
    for path, value, want in [("Gold", 7, 7), ("Age", -3, -3),
                              ("IsPC", 255, 255),
                              ("ArmorClass", -5, -5),
                              ("SoundSetFile", 65535, 65535),
                              ("Gold", True, 1),
                              ("XPosition", 2.5, 2.5)]:
        ed = Editor(data)
        ed.set_scalar(path, value)
        check_eq(ed.verify(), True, "set %s verifies" % path)
        fi, ft, doo = Editor(bytes(ed.data)).resolve(
            parse_path(path))
        check_eq(GFF(bytes(ed.data)).scalar_value(ft, doo),
                 want, "set %s=%r readback" % (path, value))
    ed = Editor(data)
    ed.set_scalar("Gold", 7)
    check_eq([i for i, (a, b) in enumerate(zip(data, ed.data))
              if a != b], [3076, 3077],
             "Gold edit byte diff is the record slot")
    for path, value, exc, msg in [
            ("IsPC", 256, struct.error,
             "requires 0 <= number <= 255"),
            ("IsPC", -1, struct.error,
             "requires 0 <= number <= 255"),
            ("Gold", 2 ** 32, struct.error,
             "requires 0 <= number <= 4294967295"),
            ("Gold", 1.5, struct.error,
             "required argument is not an integer"),
            ("Tag", 1, TypeError,
             "Tag: field type 10 is not an inline scalar"),
            ("Nope", 1, KeyError, "no field 'Nope' in struct 0"),
            ("SkillList[0].Nope", 1, KeyError,
             "no field 'Nope'"),
            ("SkillList[28].Rank", 1, IndexError,
             "SkillList has 28 elements, no [28]"),
            ("SkillList.Rank", 1, TypeError,
             "SkillList is not a struct field"),
            ("Gold.Rank", 1, TypeError,
             "Gold is not a struct field")]:
        expect_raises(exc, msg,
                      lambda path=path, value=value:
                      Editor(data).set_scalar(path, value),
                      "set %s=%r refused" % (path, value))

    dump_tool = os.path.join(ROOT, "tools/gff_dump.py")
    edit_tool = os.path.join(ROOT, "tools/gff_edit.py")
    # CLI failure legs: timed, exact rc/message, and a
    # pre-existing output file survives every failure intact.
    with tempfile.TemporaryDirectory() as tmp:
        bad = os.path.join(tmp, "bad.bic")
        out = os.path.join(tmp, "out.bic")
        with open(bad, "wb") as fh:
            fh.write(data[:len(data) // 2])
        trunc_msg = ("truncated GFF: label section at "
                     "21404+4608 runs past end of file "
                     "(21510 bytes)\n")
        for argv, want_err in [
                ([sys.executable, dump_tool, bad],
                 "gff_dump: " + trunc_msg),
                ([sys.executable, edit_tool, bad, out,
                  "--set", "Gold=1"],
                 "gff_edit: " + trunc_msg),
                ([sys.executable, edit_tool, fixture, out,
                  "--set", "SkillList[-1].Rank=7"],
                 "gff_edit: negative list index in path "
                 "'SkillList[-1].Rank'\n")]:
            with open(out, "wb") as fh:
                fh.write(b"SENTINEL")
            rc, stdout, stderr = run_cli(argv)
            check_eq((rc, stdout, stderr), (1, "", want_err),
                     "CLI failure %s" % argv[1:])
            with open(out, "rb") as fh:
                check_eq(fh.read(), b"SENTINEL",
                         "pre-existing output intact %s"
                         % argv[1:])
        os.unlink(out)
        rc, stdout, stderr = run_cli(
            [sys.executable, edit_tool, bad, out,
             "--set", "Gold=1"])
        check_eq(rc, 1, "CLI edit bad rc, no pre-existing out")
        check_eq(os.path.exists(out), False,
                 "failed edit creates no output")

    # CLI success legs with exact output content, both tools.
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "out.bic")
        rc, stdout, stderr = run_cli(
            [sys.executable, dump_tool, fixture])
        check_eq((rc, stderr), (0, ""), "CLI dump success rc")
        check_eq(stdout.splitlines()[:4],
                 ["GFF dump: legalplayer1.bic",
                  "File type: 'BIC ' version: 'V3.2' size: "
                  "43020 bytes",
                  "Structs: 230  Fields: 1549  Labels: 288  "
                  "FieldData: 10248 bytes  FieldIndices: 5744"
                  "  ListIndices: 1016",
                  "DataMigration [INT] = 1"],
                 "CLI dump header lines")
        check_eq((len(stdout),
                  hashlib.sha256(
                      stdout.encode()).hexdigest()[:16]),
                 (29723, "6e6c47f0cc44e837"),
                 "CLI dump exact length/hash")
        dump_txt = os.path.join(tmp, "dump.txt")
        rc, stdout2, stderr = run_cli(
            [sys.executable, dump_tool, fixture, dump_txt])
        check_eq((rc, stdout2, stderr), (0, "", ""),
                 "CLI dump to outfile rc/stdout/stderr")
        with open(dump_txt) as fh:
            check_eq(fh.read(), stdout,
                     "CLI dump outfile equals stdout dump")
        rc, stdout, stderr = run_cli(
            [sys.executable, edit_tool, fixture, out,
             "--set", "Gold=7"])
        check_eq((rc, stderr), (0, ""), "CLI edit success rc")
        check_eq(stdout,
                 "Gold: 1190 -> 7\n"
                 "wrote %s (43020 bytes, 2 byte(s) differ "
                 "from %s in the common prefix)\n"
                 % (out, fixture),
                 "CLI edit success stdout exact")
        with open(out, "rb") as fh:
            edited = fh.read()
        check_eq([i for i, (a, b) in enumerate(
            zip(data, edited)) if a != b], [3076, 3077],
            "CLI edit byte diff")

    # Synth builder anchored by a golden byte vector, so a
    # shared layout misunderstanding cannot pass both sides.
    s = Synth()
    good = s.build([s.field("Gold", 4, 5)])
    check_eq(good.hex(),
             "4249432056332e3238000000010000004400000001000000"
             "500000000100000060000000000000006000000000000000"
             "600000000000000000000000000000000100000004000000"
             "0000000005000000476f6c64000000000000000000000000",
             "synth golden bytes")
    check_eq(dump_of(good), "Gold [DWORD] = 5\n",
             "synth golden dump")

    # VarTable renders count only at 0/1/2, owner stamp hidden;
    # a non-VarTable list renders element values exactly.
    s = Synth()
    check_eq(dump_of(s.build([s.list_field("VarTable", [])])),
             "VarTable [List] count=0\n", "VarTable count 0")
    s = Synth()
    elem = s.struct([s.string_field("Name", b"ownerstamp"),
                     s.field("Value", 5, 7)])
    text = dump_of(s.build([s.list_field("VarTable", [elem])]))
    check_eq(text, "VarTable [List] count=1\n",
             "VarTable count 1 exact, stamp hidden")
    s = Synth()
    e1 = s.struct([s.field("Value", 5, 1)])
    e2 = s.struct([s.field("Value", 5, 2)])
    check_eq(dump_of(s.build(
        [s.list_field("VarTable", [e1, e2])])),
        "VarTable [List] count=2\n", "VarTable count 2")
    s = Synth()
    e1 = s.struct([s.field("Rank", 0, 3),
                   s.string_field("Tag", b"x")])
    check_eq(dump_of(s.build([s.list_field("SkillList", [e1])])),
             "SkillList [List] count=1\n"
             "  [0] Struct #1 type=0 fields=2 Rank=3 "
             "Tag='x'\n",
             "non-VarTable list exact rendering")

    # Long string/locstring: exact rendered line incl. the
    # 200/201 boundary and an independently computed digest.
    def long_line(raw, label, kind):
        s = Synth()
        if kind == "string":
            blob = s.build([s.string_field(label, raw)])
        else:
            blob = s.build([s.locstring_field(label, raw)])
        return dump_of(blob)

    check_eq(long_line(b"a" * 200, "Note", "string"),
             "Note [CExoString] = '%s'\n" % ("a" * 200),
             "string at exactly 200 untruncated")
    for raw, label, kind, prefix in [
            (b"a" * 201, "Note", "string",
             "Note [CExoString] = '"),
            (b"a" * 250 + b"X", "Note", "string",
             "Note [CExoString] = '"),
            (b"a" * 250 + b"Y", "Note", "string",
             "Note [CExoString] = '"),
            (b"b" * 250 + b"X", "Name", "loc",
             "Name [CExoLocString] strref=0 (lang0='")]:
        digest = hashlib.sha256(raw).hexdigest()[:16]
        suffix = ("' len=%d truncated sha256=%s%s\n"
                  % (len(raw), digest,
                     ")" if kind == "loc" else ""))
        check_eq(long_line(raw, label, kind),
                 prefix + raw[:200].decode() + suffix,
                 "long %s exact line len=%d" % (kind, len(raw)))

    # Float/double exact lines incl. NaN/Inf/subnormal/-0.0.
    for value, want in [
            (1.0, "Pos [DOUBLE] = 1.0 "
                  "bits=0x3ff0000000000000\n"),
            (1.0 + 1e-9, None),
            (-0.0, "Pos [DOUBLE] = -0.0 "
                   "bits=0x8000000000000000\n"),
            (float("inf"), "Pos [DOUBLE] = inf "
                           "bits=0x7ff0000000000000\n"),
            (float("-inf"), "Pos [DOUBLE] = -inf "
                            "bits=0xfff0000000000000\n"),
            (float("nan"), "Pos [DOUBLE] = nan "
                           "bits=0x7ff8000000000000\n"),
            (5e-324, "Pos [DOUBLE] = 5e-324 "
                     "bits=0x0000000000000001\n"),
            (-2.5, "Pos [DOUBLE] = -2.5 "
                   "bits=0xc004000000000000\n")]:
        s = Synth()
        text = dump_of(s.build([s.double_field("Pos", value)]))
        if want is None:
            check(text.startswith("Pos [DOUBLE] = "
                                  "1.000000001"),
                  "double 1+1e-9 unrounded: %r" % text)
            check(text != "Pos [DOUBLE] = 1.0 "
                          "bits=0x3ff0000000000000\n",
                  "double 1+1e-9 bits differ")
        else:
            check_eq(text, want, "double %r exact" % value)
    for value, want in [
            (0.0, "Pos [FLOAT] = 0.0 bits=0x00000000\n"),
            (-0.0, "Pos [FLOAT] = -0.0 bits=0x80000000\n"),
            (1.0, "Pos [FLOAT] = 1.0 bits=0x3f800000\n"),
            (float("inf"),
             "Pos [FLOAT] = inf bits=0x7f800000\n"),
            (float("nan"),
             "Pos [FLOAT] = nan bits=0x7fc00000\n"),
            (-2.5, "Pos [FLOAT] = -2.5 bits=0xc0200000\n")]:
        s = Synth()
        check_eq(dump_of(s.build([s.float_field("Pos", value)])),
                 want, "float %r exact" % value)

    # Zero-struct file refuses, clean exact CLI exit.
    zero = HEADER.pack(b"BIC ", b"V3.2", *([HEADER.size, 0] * 6))
    expect_raises(ValueError,
                  "GFF has no root struct (struct_count=0)",
                  lambda: GFF(zero), "zero-struct GFF")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "zero.bic")
        with open(path, "wb") as fh:
            fh.write(zero)
        check_eq(run_cli([sys.executable, dump_tool, path]),
                 (1, "", "gff_dump: GFF has no root struct "
                         "(struct_count=0)\n"),
                 "zero-struct CLI exact")

    # Section aliasing matrix: live sections may not overlap
    # header/each other; zero-size sections alias freely
    # (pinned as-is).
    for label, off, val, msg in [
            ("field := struct", 16, HEADER.size,
             "GFF struct section [56, 68) overlaps field "
             "section [56, 68)"),
            ("label := field", 24, 68,
             "GFF field section [68, 80) overlaps label "
             "section [68, 84)"),
            ("struct in header", 8, 0,
             "GFF header section [0, 56) overlaps struct "
             "section [0, 12)"),
            ("field in header", 16, 10,
             "GFF header section [0, 56) overlaps field "
             "section [10, 22)")]:
        mut = bytearray(good)
        struct.pack_into("<I", mut, off, val)
        expect_raises(ValueError, msg,
                      lambda mut=mut: GFF(bytes(mut)),
                      "aliasing %s" % label)
    for label, off, val in [("empty field-data := label", 32, 80),
                            ("empty field-indices := fd",
                             40, 96),
                            ("empty list-indices := fi",
                             48, 96)]:
        mut = bytearray(good)
        struct.pack_into("<I", mut, off, val)
        check_eq(dump_of(bytes(mut)), "Gold [DWORD] = 5\n",
                 "zero-size alias accepted: %s" % label)

    # Non-decodable / control bytes render escaped, exact
    # lines; label trailing bytes flagged exactly.
    for raw, want in [
            (b"\xff", "Note [CExoString] = '\\\\xff'\n"),
            (b"\xfe", "Note [CExoString] = '\\\\xfe'\n"),
            (b"a\nb", "Note [CExoString] = 'a\\nb'\n"),
            (b'a"b', "Note [CExoString] = 'a\"b'\n"),
            (b"a\\b", "Note [CExoString] = 'a\\\\b'\n"),
            (b"a\x01b", "Note [CExoString] = 'a\\x01b'\n"),
            (b"a\x1b[31mb",
             "Note [CExoString] = 'a\\x1b[31mb'\n"),
            (b"", "Note [CExoString] = ''\n")]:
        s = Synth()
        text = dump_of(s.build([s.string_field("Note", raw)]))
        check_eq(text, want, "string %r exact" % raw)
        check("\ufffd" not in text,
              "no replacement char for %r" % raw)
    for raw, want in [
            (b"Gold\x00JUNK",
             "Gold<trailing:4a554e4b00000000000000> "
             "[DWORD] = 5\n"),
            (b"Gold", "Gold [DWORD] = 5\n"),
            (b"Gold\x00\x00\x00", "Gold [DWORD] = 5\n"),
            (b"G\xffld", "G\\xffld [DWORD] = 5\n"),
            (b"G\xfeld", "G\\xfeld [DWORD] = 5\n"),
            (b"1234567890123456",
             "1234567890123456 [DWORD] = 5\n"),
            (b"", " [DWORD] = 5\n")]:
        s = Synth()
        text = dump_of(s.build([s.field(raw, 4, 5)]))
        check_eq(text, want, "label %r exact" % raw)
        check("\ufffd" not in text,
              "no replacement char label %r" % raw)

    # CLI argument surface, both tools, exact rc/messages;
    # outfile == infile refuses intact for both.
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "char.bic")
        with open(path, "wb") as fh:
            fh.write(good)
        check_eq(run_cli([sys.executable, dump_tool, path,
                          path]),
                 (1, "", "gff_dump: outfile %s is the input "
                         "file; refusing to clobber it\n"
                         % path),
                 "dump outfile==infile exact")
        check_eq(run_cli([sys.executable, edit_tool, path,
                          path, "--set", "Gold=1"]),
                 (1, "", "gff_edit: output %s is the input "
                         "file; refusing to clobber it\n"
                         % path),
                 "edit outfile==infile exact")
        with open(path, "rb") as fh:
            check_eq(fh.read(), good,
                     "input intact after same-file refusals")
        check_eq(run_cli([sys.executable, dump_tool, path,
                          os.path.join(tmp, "o.txt"), "extra"]),
                 (2, "", "usage: gff_dump.py <file.bic> "
                         "[outfile.txt]\n"),
                 "dump extra argv exact")
        check_eq(run_cli([sys.executable, dump_tool]),
                 (2, "", "usage: gff_dump.py <file.bic> "
                         "[outfile.txt]\n"),
                 "dump no argv exact")
        check_eq(run_cli([sys.executable, dump_tool, "--help"]),
                 (0, "usage: gff_dump.py <file.bic> "
                     "[outfile.txt]\n", ""),
                 "dump --help exact")
        missing = os.path.join(tmp, "nope.bic")
        check_eq(run_cli([sys.executable, dump_tool, missing]),
                 (1, "", "gff_dump: [Errno 2] No such file or "
                         "directory: '%s'\n" % missing),
                 "dump missing file exact")
        usage_edit = ("usage: gff_edit.py <in.bic> <out.bic> "
                      "[ops...] (at least one op required)\n")
        check_eq(run_cli([sys.executable, edit_tool, path,
                          os.path.join(tmp, "o.bic")]),
                 (2, "", usage_edit), "edit no ops exact")
        check_eq(run_cli([sys.executable, edit_tool, path,
                          os.path.join(tmp, "o.bic"), "extra"]),
                 (2, "", usage_edit), "edit extra argv exact")
        rc, stdout, stderr = run_cli(
            [sys.executable, edit_tool, "--help"])
        check_eq((rc, stdout), (2, ""), "edit --help rc/stdout")
        check(stderr.startswith(
            "Surgical GFF editor for NWN .bic fixtures.\n"),
            "edit --help stderr is the module doc")
        check("python3 gff_edit.py <in.bic> <out.bic> "
              "[ops...]" in stderr,
              "edit --help carries usage line")

    print("test_gff_dump_edit: PASS (%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
