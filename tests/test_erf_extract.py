#!/usr/bin/env python3
"""erf_extract archive-integrity checks.

The tool paired key entries with resource entries positionally
without ever checking the key ResID (redundant per the BioWare
ERF spec: it must equal the key position), trusted the declared
resource size without verifying the payload bytes exist, and
crashed with a struct.error traceback on a short header or
truncated key/resource lists. A corrupt or repacked archive
could therefore yield the wrong resource, or a short file
reported as a full-size extraction, with exit 0.

Audit-hardened (#546): every verdict goes through check() /
check_eq() / check_match() with an explicit counter, so the
verdict survives python3 -O (bare asserts vanish there and the
old PASS print was unconditional); an AST self-check pins zero
bare asserts in this file and the runner pins the test count,
captures any per-test exception, and every subprocess leg has a
timeout. Refusals pin the exact exit code (1), empty stdout,
and the exact stderr line, so a refusal firing for the wrong
reason fails; successes pin the exact stdout line and empty
stderr. The builder is pinned against a golden archive literal,
and the identity / filetype / overlap / duplicate / key-field /
outfile / argv matrices the audit found unwitnessed are covered,
including hardlink clobber, pre-existing outfile preservation,
and no leftover .erf_extract- temp file in any leg.

Residuals pinned as-is so a change is a visible diff, not
endorsed as contract: a ResID mismatch or duplicate on a
non-matching entry does not refuse extraction of the target,
garbage after the resref NUL and a nonzero unused key field are
ignored, and an embedded NUL truncates the key resref.

Run: python3 tests/test_erf_extract.py
"""
import ast
import os
import re
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "erf_extract.py")
HEADER = struct.Struct("<8s9I")
KEY = struct.Struct("<16sIHH")
RES = struct.Struct("<II")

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


def check_match(text, pattern, label):
    CHECKS[0] += 1
    if re.fullmatch(pattern, text) is None:
        raise AssertionError(
            "check failed: %s\n got: %r\npattern: %r"
            % (label, text, pattern))


def build(entries, mutate=None, filetype=b"MOD V1.0", loc=b""):
    """entries: list of (resref, resid, restype, payload)."""
    offkey = 160 + len(loc)
    offres = offkey + len(entries) * KEY.size
    data_off = offres + len(entries) * RES.size
    blob = bytearray(data_off)
    blob[0:HEADER.size] = HEADER.pack(
        filetype, 0, len(loc), len(entries),
        160 if loc else 0, offkey, offres, 0, 0, 0)
    blob[160:160 + len(loc)] = loc
    offset = data_off
    for i, (resref, resid, restype, payload) in enumerate(entries):
        blob[offkey + i * KEY.size:offkey + (i + 1) * KEY.size] = \
            KEY.pack(resref.encode(), resid, restype, 0)
        blob[offres + i * RES.size:offres + (i + 1) * RES.size] = \
            RES.pack(offset, len(payload))
        blob += payload
        offset += len(payload)
    if mutate:
        mutate(blob, offkey, offres, data_off)
    return bytes(blob)


def run(blob, resref="alpha", restype=None, preexisting=None):
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        outfile = os.path.join(tmp, "out.bin")
        with open(archive, "wb") as f:
            f.write(blob)
        if preexisting is not None:
            with open(outfile, "wb") as f:
                f.write(preexisting)
        proc = run_paths(archive, resref, outfile, restype)
        data = None
        if os.path.exists(outfile):
            with open(outfile, "rb") as f:
                data = f.read()
        info = {
            "archive": archive,
            "outfile": outfile,
            "leftovers": [n for n in os.listdir(tmp)
                          if n.startswith(".erf_extract-")],
        }
        return proc, data, info


def run_paths(archive, resref, outfile, restype=None):
    argv = [sys.executable, TOOL, archive, resref, outfile]
    if restype is not None:
        argv.append(restype)
    return subprocess.run(argv, capture_output=True, text=True,
                          timeout=30)


def expect_ok(result, payload, resref, restype, label):
    proc, data, info = result
    check_eq(proc.returncode, 0, label + " rc")
    check_eq(proc.stderr, "", label + " stderr empty")
    check_eq(proc.stdout,
             "extracted %s type %d: %d bytes -> %s\n"
             % (resref, restype, len(payload), info["outfile"]),
             label + " exact stdout")
    check_eq(data, payload, label + " payload bytes")
    check_eq(info["leftovers"], [], label + " no temp leftover")


def expect_refuse(result, message, label, data_want=None):
    proc, data, info = result
    check_eq(proc.returncode, 1, label + " rc")
    check_eq(proc.stdout, "", label + " stdout empty")
    check_eq(proc.stderr, "erf_extract: " + message + "\n",
             label + " exact stderr")
    check_eq(data, data_want, label + " outfile state")
    check_eq(info["leftovers"], [], label + " no temp leftover")


def expect_refuse_re(result, pattern, label):
    proc, data, info = result
    check_eq(proc.returncode, 1, label + " rc")
    check_eq(proc.stdout, "", label + " stdout empty")
    check_match(proc.stderr, pattern, label + " stderr shape")
    check_eq(data, None, label + " no outfile")
    check_eq(info["leftovers"], [], label + " no temp leftover")


GOOD = [("alpha", 0, 2014, b"AAAA"), ("beta", 1, 2014, b"BBBB")]
# GOOD layout: header 160, keys [160,208), resources [208,224),
# alpha payload [224,228), beta payload [228,232); 232 bytes.


def test_no_bare_asserts_ast():
    with open(os.path.abspath(__file__), "rb") as f:
        tree = ast.parse(f.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check_eq(len(asserts), 0, "zero bare asserts survive -O")
    check(CHECKS[0] > 0, "check counter is live")


def test_golden_archive_bytes():
    golden = bytes.fromhex(
        "4d4f442056312e3000000000000000000200000000000000"
        "a0000000d000000000000000000000000000000000000000"
        "000000000000000000000000000000000000000000000000"
        "000000000000000000000000000000000000000000000000"
        "000000000000000000000000000000000000000000000000"
        "000000000000000000000000000000000000000000000000"
        "00000000000000000000000000000000616c706861000000"
        "000000000000000000000000de0700006265746100000000"
        "000000000000000001000000de070000e000000004000000"
        "e4000000040000004141414142424242")
    check_eq(len(golden), 232, "golden length")
    check_eq(build(GOOD), golden,
             "builder matches golden archive literal")
    expect_ok(run(golden), b"AAAA", "alpha", 2014, "golden")


def test_good_extract():
    expect_ok(run(build(GOOD)), b"AAAA", "alpha", 2014, "good")


def test_second_entry_and_case_insensitive():
    expect_ok(run(build(GOOD), resref="beta"),
              b"BBBB", "beta", 2014, "second entry")
    expect_ok(run(build(GOOD), resref="ALPHA"),
              b"AAAA", "alpha", 2014, "argv case-insensitive")
    blob = build([("Alpha", 0, 2014, b"AAAA"),
                  ("beta", 1, 2014, b"BBBB")])
    expect_ok(run(blob), b"AAAA", "alpha", 2014,
              "key case-insensitive")


def test_explicit_restype_same_resref():
    blob = build([("alpha", 0, 2014, b"AAAA"),
                  ("alpha", 1, 2022, b"CCCC")])
    expect_ok(run(blob), b"AAAA", "alpha", 2014, "default type")
    expect_ok(run(blob, restype="2022"),
              b"CCCC", "alpha", 2022, "explicit type selects")
    expect_refuse(
        run(blob, restype="999"),
        "resource alpha type 999 not found (2 entries)",
        "absent type")


def test_zero_size_and_chunk_boundaries():
    for size in (0, 65535, 65536, 65537):
        payload = bytes((i * 7) % 256 for i in range(size))
        expect_ok(run(build([("alpha", 0, 2014, payload)])),
                  payload, "alpha", 2014,
                  "payload size %d" % size)


def test_large_payload_chunked_extract():
    payload = bytes(range(256)) * 1000
    expect_ok(run(build([("alpha", 0, 2014, payload)])),
              payload, "alpha", 2014, "large payload")


def test_resref_shape_boundaries_ok():
    for resref in ("a", "a" * 16, "a_1", "9lives_2"):
        blob = build([(resref, 0, 2014, b"DATA")])
        expect_ok(run(blob, resref=resref),
                  b"DATA", resref, 2014, "resref %r" % resref)


def test_accepted_filetypes_and_localized_block():
    for filetype in (b"ERF V1.0", b"HAK V1.0", b"NWM V1.0",
                     b"MOD V1.0\x00\x00\x00\x00\x00"):
        # Last form is 13 bytes; HEADER packs 8s, truncating to
        # the NUL-padded "MOD V1.0" the tool rstrips.
        expect_ok(run(build(GOOD, filetype=filetype[:8])),
                  b"AAAA", "alpha", 2014,
                  "filetype %r" % filetype)
    expect_ok(run(build(GOOD, loc=b"LOCSTR!!")),
              b"AAAA", "alpha", 2014,
              "valid localized block adjacent to key list")


def test_bad_filetype_refused():
    expect_refuse(
        run(build(GOOD, filetype=b"XYZ V1.0")),
        "not an ERF/MOD V1.0 archive: b'XYZ V1.0'",
        "bad filetype")


def test_resid_mismatch_refused():
    # Key order alpha(resid=1), beta(resid=0): positional pairing
    # would silently hand alpha the beta payload.
    blob = build([("alpha", 1, 2014, b"BBBB"),
                  ("beta", 0, 2014, b"AAAA")])
    expect_refuse(
        run(blob),
        "key 0 (alpha) carries resid 1; key and resource lists "
        "disagree, refusing to guess which resource is alpha",
        "resid mismatch")


def test_non_target_anomalies_pinned_ok():
    # Pinned residual: only the matched key is ResID-checked and
    # only matching keys count toward duplicates.
    blob = build([("alpha", 0, 2014, b"AAAA"),
                  ("beta", 99, 2014, b"BBBB"),
                  ("beta", 2, 2014, b"CCCC")])
    expect_ok(run(blob), b"AAAA", "alpha", 2014,
              "non-target resid/duplicate ignored")


def test_truncated_payload_refused_no_outfile():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(data_off, 100)
    expect_refuse(
        run(build(GOOD, mutate)),
        "resource alpha declares 100 bytes at offset 224, "
        "overrunning the 232-byte archive",
        "truncated payload")


def test_offset_beyond_eof_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(data_off + 9999, 4)
    expect_refuse(
        run(build(GOOD, mutate)),
        "resource alpha declares 4 bytes at offset 10223, "
        "overrunning the 232-byte archive",
        "offset beyond EOF")


def test_short_header_clean_error():
    expect_refuse(
        run(b"MOD V1.0"),
        "truncated header: wanted 160 bytes, archive is 8 bytes",
        "8-byte header")
    expect_refuse(
        run(build(GOOD)[:159]),
        "truncated header: wanted 160 bytes, archive is 159 bytes",
        "159-byte header")


def test_truncated_key_list_clean_error():
    expect_refuse(
        run(build(GOOD)[:170]),
        "key list (48 bytes at offset 160) overruns the "
        "170-byte archive",
        "truncated key list")


def test_truncated_resource_list_and_huge_entrycount():
    expect_refuse(
        run(build(GOOD)[:212]),
        "resource list (16 bytes at offset 208) overruns the "
        "212-byte archive",
        "truncated resource list")

    def mutate(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 16, 1000000)  # entrycount
    expect_refuse(
        run(build(GOOD, mutate)),
        "key list (24000000 bytes at offset 160) overruns the "
        "232-byte archive",
        "huge entrycount")


def test_entrycount_zero_not_found():
    expect_refuse(
        run(build([])),
        "resource alpha type 2014 not found (0 entries)",
        "entrycount zero")


def test_offsets_beyond_eof_refused():
    def bad_offkey(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 24, 1000)
    expect_refuse(
        run(build(GOOD, bad_offkey)),
        "key list (48 bytes at offset 1000) overruns the "
        "232-byte archive",
        "offkey beyond EOF")

    def bad_offres(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 28, 1000)
    expect_refuse(
        run(build(GOOD, bad_offres)),
        "resource list (16 bytes at offset 1000) overruns the "
        "232-byte archive",
        "offres beyond EOF")


def test_bad_restype_clean_error():
    expect_refuse(
        run(build(GOOD), restype="notanint"),
        "restype 'notanint' is not a plain decimal integer",
        "bad restype")


def test_not_found_still_clean():
    expect_refuse(
        run(build(GOOD), resref="gamma"),
        "resource gamma type 2014 not found (2 entries)",
        "not found")


def test_duplicate_key_refused():
    message = ("duplicate keys for alpha type 2014 at indices "
               "0, 1; refusing to guess which payload is the "
               "resource")
    blob = build([("alpha", 0, 2014, b"AAAA"),
                  ("alpha", 1, 2014, b"BBBB")])
    expect_refuse(run(blob), message, "exact duplicate")
    blob = build([("Alpha", 0, 2014, b"AAAA"),
                  ("alpha", 1, 2014, b"BBBB")])
    expect_refuse(run(blob), message, "case-variant duplicate")


def test_payload_aliasing_header_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(0, 4)
    expect_refuse(
        run(build(GOOD, mutate)),
        "resource alpha payload [0, 4) overlaps the header "
        "[0, 160); refusing to extract structural bytes as "
        "the resource",
        "alias header")


def test_payload_aliasing_key_list_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(offkey, 4)
    expect_refuse(
        run(build(GOOD, mutate)),
        "resource alpha payload [160, 164) overlaps the key "
        "list [160, 208); refusing to extract structural bytes "
        "as the resource",
        "alias key list")


def test_payload_aliasing_resource_and_localized_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(offres, 4)
    expect_refuse(
        run(build(GOOD, mutate)),
        "resource alpha payload [208, 212) overlaps the "
        "resource list [208, 224); refusing to extract "
        "structural bytes as the resource",
        "alias resource list")

    def mutate_loc(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(160, 4)
    expect_refuse(
        run(build(GOOD, mutate_loc, loc=b"LOCSTR!!")),
        "resource alpha payload [160, 164) overlaps the "
        "localized strings [160, 168); refusing to extract "
        "structural bytes as the resource",
        "alias localized strings")


def test_overlapping_key_resource_lists_refused():
    def mutate(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 28, offkey)  # offres := offkey
    expect_refuse(
        run(build(GOOD, mutate)),
        "structural regions overlap: resource list [160, 176) "
        "and key list starting at 160; refusing to guess "
        "the layout",
        "key/resource identical start")


def test_localized_block_overlapping_key_list_refused():
    def mutate(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 12, 32)   # locstrsize
        struct.pack_into("<I", blob, 20, offkey)  # offloc := offkey
    expect_refuse(
        run(build(GOOD, mutate)),
        "structural regions overlap: localized strings "
        "[160, 192) and key list starting at 160; refusing "
        "to guess the layout",
        "localized over key list")


def test_structural_overlap_matrix():
    def header_key(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 24, 100)  # offkey in header
    expect_refuse(
        run(build(GOOD, header_key)),
        "structural regions overlap: header [0, 160) and key "
        "list starting at 100; refusing to guess the layout",
        "header vs key")

    def loc_resource(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 12, 8)
        struct.pack_into("<I", blob, 20, offres)
    expect_refuse(
        run(build(GOOD, loc_resource)),
        "structural regions overlap: localized strings "
        "[208, 216) and resource list starting at 208; "
        "refusing to guess the layout",
        "localized vs resource")

    def partial(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 28, 200)  # offres inside keys
    expect_refuse(
        run(build(GOOD, partial)),
        "structural regions overlap: key list [160, 208) and "
        "resource list starting at 200; refusing to guess "
        "the layout",
        "partial key/resource overlap")


def test_adjacent_and_zero_size_regions_ok():
    # GOOD itself is exactly-adjacent regions; a zero-size
    # localized block at EOF and a zero-size payload at EOF
    # must not be treated as overlaps.
    def mutate(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 20, 232)  # offloc := EOF
    expect_ok(run(build(GOOD, mutate)),
              b"AAAA", "alpha", 2014, "zero-size region at EOF")

    def zero_at_eof(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(232, 0)
    expect_ok(run(build(GOOD, zero_at_eof)),
              b"", "alpha", 2014, "zero-size payload at EOF")


def _clobber_leg(link_kind, label):
    blob = build(GOOD)
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        outfile = archive
        with open(archive, "wb") as f:
            f.write(blob)
        if link_kind == "symlink":
            outfile = os.path.join(tmp, "link.bin")
            os.symlink(archive, outfile)
        elif link_kind == "hardlink":
            outfile = os.path.join(tmp, "hard.bin")
            os.link(archive, outfile)
        proc = run_paths(archive, "alpha", outfile)
        check_eq(proc.returncode, 1, label + " rc")
        check_eq(proc.stdout, "", label + " stdout empty")
        if link_kind == "hardlink":
            want = ("outfile %s is the archive %s; refusing to "
                    "clobber it" % (outfile, archive))
        else:
            want = ("outfile %s resolves to the archive %s; "
                    "refusing to clobber it" % (outfile, archive))
        check_eq(proc.stderr, "erf_extract: " + want + "\n",
                 label + " exact stderr")
        with open(archive, "rb") as f:
            check_eq(f.read(), blob, label + " archive intact")
        check_eq([n for n in os.listdir(tmp)
                  if n.startswith(".erf_extract-")], [],
                 label + " no temp leftover")


def test_outfile_same_as_archive_refused_intact():
    _clobber_leg("same", "same path")


def test_outfile_symlink_to_archive_refused_intact():
    _clobber_leg("symlink", "symlink")


def test_outfile_hardlink_to_archive_refused_intact():
    _clobber_leg("hardlink", "hardlink")


def test_outfile_missing_dir_clean_no_partial():
    blob = build(GOOD)
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        outfile = os.path.join(tmp, "nope", "out.bin")
        with open(archive, "wb") as f:
            f.write(blob)
        proc = run_paths(archive, "alpha", outfile)
        check_eq(proc.returncode, 1, "missing dir rc")
        check_eq(proc.stdout, "", "missing dir stdout empty")
        check_match(
            proc.stderr,
            re.escape("erf_extract: cannot create outfile "
                      + outfile + ": [Errno 2] No such file or "
                      "directory: '" + os.path.join(tmp, "nope")
                      + "/.erf_extract-")
            + r"[^']+'\n",
            "missing dir stderr shape")
        check(not os.path.exists(outfile), "missing dir no outfile")
        check_eq(sorted(os.listdir(tmp)), ["test.mod"],
                 "missing dir no temp leftover")


def test_outfile_is_directory_clean():
    blob = build(GOOD)
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        outfile = os.path.join(tmp, "outdir")
        os.mkdir(outfile)
        with open(archive, "wb") as f:
            f.write(blob)
        proc = run_paths(archive, "alpha", outfile)
        check_eq(proc.returncode, 1, "outfile dir rc")
        check_eq(proc.stdout, "", "outfile dir stdout empty")
        check_match(
            proc.stderr,
            re.escape("erf_extract: cannot write outfile "
                      + outfile + ": [Errno 21] Is a directory: '"
                      + tmp + "/.erf_extract-")
            + r"[^']+' -> '" + re.escape(outfile) + r"'\n",
            "outfile dir stderr shape")
        check(os.path.isdir(outfile), "outfile dir still a dir")
        check_eq(sorted(os.listdir(tmp)), ["outdir", "test.mod"],
                 "outfile dir no temp leftover")


def test_archive_is_directory_clean():
    with tempfile.TemporaryDirectory() as tmp:
        outfile = os.path.join(tmp, "out.bin")
        proc = run_paths(tmp, "alpha", outfile)
        check_eq(proc.returncode, 1, "archive dir rc")
        check_eq(proc.stdout, "", "archive dir stdout empty")
        check_eq(proc.stderr,
                 "erf_extract: cannot open %s: [Errno 21] Is a "
                 "directory: '%s'\n" % (tmp, tmp),
                 "archive dir exact stderr")
        check(not os.path.exists(outfile), "archive dir no outfile")
        check_eq(os.listdir(tmp), [], "archive dir no leftover")


def test_archive_missing_clean():
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "missing.mod")
        outfile = os.path.join(tmp, "out.bin")
        proc = run_paths(archive, "alpha", outfile)
        check_eq(proc.returncode, 1, "archive missing rc")
        check_eq(proc.stdout, "", "archive missing stdout empty")
        check_eq(proc.stderr,
                 "erf_extract: cannot stat %s: [Errno 2] No such "
                 "file or directory: '%s'\n" % (archive, archive),
                 "archive missing exact stderr")
        check(not os.path.exists(outfile),
              "archive missing no outfile")
        check_eq(os.listdir(tmp), [], "archive missing no leftover")


def test_preexisting_outfile_preserved_and_overwritten():
    expect_refuse(
        run(build(GOOD), resref="gamma", preexisting=b"OLD!"),
        "resource gamma type 2014 not found (2 entries)",
        "refusal preserves pre-existing outfile",
        data_want=b"OLD!")
    expect_ok(run(build(GOOD), preexisting=b"OLD-CONTENT-LONGER"),
              b"AAAA", "alpha", 2014,
              "success overwrites pre-existing outfile")


def test_bad_resref_argv_clean():
    # Embedded NUL cannot reach the tool through exec argv at all.
    for resref in ("", "a" * 17, "alphé", "al-pha"):
        expect_refuse(
            run(build(GOOD), resref=resref),
            "resref %r is not 1-16 ASCII letters, digits, or "
            "underscores" % resref,
            "bad resref %r" % resref)


def test_bad_restype_forms_clean():
    for restype in ("2_014", "+2014", " 2014", "2014 ", "٢٠١٤",
                    "-1", ""):
        expect_refuse(
            run(build(GOOD), restype=restype),
            "restype %r is not a plain decimal integer" % restype,
            "bad restype form %r" % restype)


def test_huge_restype_digits_clean_no_traceback():
    # Thousands of digits trip the interpreter int-string limit
    # if passed straight to int(); must fail cleanly instead.
    expect_refuse(
        run(build(GOOD), restype="9" * 5000),
        "restype outside 0..65535",
        "huge restype digits")


def test_zero_padded_huge_restype_still_extracts():
    expect_ok(run(build(GOOD), restype="0" * 5000 + "2014"),
              b"AAAA", "alpha", 2014, "zero-padded restype")


def test_restype_boundaries():
    for restype in (0, 65535):
        blob = build([("alpha", 0, restype, b"DATA")])
        expect_ok(run(blob, restype=str(restype)),
                  b"DATA", "alpha", restype,
                  "restype boundary %d" % restype)
    expect_refuse(
        run(build(GOOD), restype="65536"),
        "restype 65536 outside 0..65535", "restype 65536")
    expect_refuse(
        run(build(GOOD), restype="99999"),
        "restype 99999 outside 0..65535", "restype 99999")
    expect_refuse(
        run(build(GOOD), restype="100000"),
        "restype outside 0..65535", "restype six digits")


def test_non_ascii_key_never_matches():
    def mutate(blob, offkey, offres, data_off):
        blob[offkey:offkey + 16] = b"\xff" + b"\x00" * 15
    # The replacement-char argv resref is refused by argv
    # validation before the archive is even read.
    expect_refuse(
        run(build(GOOD, mutate), resref="�"),
        "resref '�' is not 1-16 ASCII letters, digits, or "
        "underscores",
        "non-ascii argv resref")


def test_non_ascii_key_corrupt_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offkey + KEY.size] = 0xFF  # corrupt beta key
    expect_refuse(
        run(build(GOOD, mutate), resref="alpha"),
        "key 1 carries non-ASCII resref bytes b'\\xffeta'; "
        "corrupt archive, refusing to guess",
        "non-ascii non-target key")


def test_key_field_edges_pinned():
    def unused(blob, offkey, offres, data_off):
        struct.pack_into("<H", blob, offkey + 22, 0xBEEF)
    expect_ok(run(build(GOOD, unused)),
              b"AAAA", "alpha", 2014, "nonzero unused field")

    def garbage_after_nul(blob, offkey, offres, data_off):
        blob[offkey:offkey + 16] = b"alpha\x00JUNKJUNKJU"
    expect_ok(run(build(GOOD, garbage_after_nul)),
              b"AAAA", "alpha", 2014, "garbage after resref NUL")

    def embedded_nul(blob, offkey, offres, data_off):
        blob[offkey:offkey + 16] = b"al\x00pha" + b"\x00" * 10
    expect_ok(run(build(GOOD, embedded_nul), resref="al"),
              b"AAAA", "al", 2014, "embedded NUL truncates resref")

    blob = build([("", 0, 2014, b"ZZZZ"),
                  ("alpha", 1, 2014, b"AAAA")])
    expect_ok(run(blob), b"AAAA", "alpha", 2014,
              "empty resref key beside target")


def test_argv_arity_clean():
    usage = ("erf_extract: usage: erf_extract.py <archive> "
             "<resref> <outfile> [restype]\n")
    for argv in ([], ["only"], ["a", "alpha"],
                 ["a", "alpha", "out", "2014", "extra"]):
        proc = subprocess.run([sys.executable, TOOL] + argv,
                              capture_output=True, text=True,
                              timeout=30)
        check_eq(proc.returncode, 1, "arity %r rc" % (argv,))
        check_eq(proc.stdout, "", "arity stdout empty")
        check_eq(proc.stderr, usage, "arity exact usage")


EXPECTED_TESTS = 46


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    if len(tests) != EXPECTED_TESTS:
        failed += 1
        print("FAIL test count %d != pinned %d"
              % (len(tests), EXPECTED_TESTS))
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as exc:  # noqa: BLE001 - report, continue
            failed += 1
            print("FAIL", name, repr(exc))
    print("%d/%d passed, %d checks"
          % (len(tests) - failed if len(tests) == EXPECTED_TESTS
             else len(tests), len(tests), CHECKS[0]))
    sys.exit(1 if failed else 0)
