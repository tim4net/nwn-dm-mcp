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

Run: python3 tests/test_erf_extract.py
"""
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "erf_extract.py")
HEADER = struct.Struct("<8s9I")
KEY = struct.Struct("<16sIHH")
RES = struct.Struct("<II")


def build(entries, mutate=None):
    """entries: list of (resref, resid, restype, payload)."""
    offkey = 160
    offres = offkey + len(entries) * KEY.size
    data_off = offres + len(entries) * RES.size
    blob = bytearray(data_off)
    blob[0:HEADER.size] = HEADER.pack(
        b"MOD V1.0", 0, 0, len(entries), 0, offkey, offres, 0, 0, 0)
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


def run(blob, resref="alpha", restype=None):
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        outfile = os.path.join(tmp, "out.bin")
        with open(archive, "wb") as f:
            f.write(blob)
        argv = [sys.executable, TOOL, archive, resref, outfile]
        if restype is not None:
            argv.append(restype)
        proc = subprocess.run(argv, capture_output=True, text=True)
        data = None
        if os.path.exists(outfile):
            with open(outfile, "rb") as f:
                data = f.read()
        return proc, data


GOOD = [("alpha", 0, 2014, b"AAAA"), ("beta", 1, 2014, b"BBBB")]


def test_good_extract():
    proc, data = run(build(GOOD))
    assert proc.returncode == 0, proc.stderr
    assert data == b"AAAA", data


def test_resid_mismatch_refused():
    # Key order alpha(resid=1), beta(resid=0): positional pairing
    # would silently hand alpha the beta payload.
    blob = build([("alpha", 1, 2014, b"BBBB"),
                  ("beta", 0, 2014, b"AAAA")])
    proc, data = run(blob)
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "Traceback" not in proc.stderr, proc.stderr


def test_truncated_payload_refused_no_outfile():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(data_off, 100)
    proc, data = run(build(GOOD, mutate))
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "Traceback" not in proc.stderr, proc.stderr


def test_offset_beyond_eof_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(data_off + 9999, 4)
    proc, data = run(build(GOOD, mutate))
    assert proc.returncode != 0, proc.stdout
    assert data is None, data


def test_short_header_clean_error():
    proc, data = run(b"MOD V1.0")
    assert proc.returncode != 0
    assert data is None
    assert "Traceback" not in proc.stderr, proc.stderr


def test_truncated_key_list_clean_error():
    blob = build(GOOD)[:170]  # header + partial first key
    proc, data = run(blob)
    assert proc.returncode != 0
    assert data is None
    assert "Traceback" not in proc.stderr, proc.stderr


def test_bad_restype_clean_error():
    proc, data = run(build(GOOD), restype="notanint")
    assert proc.returncode != 0
    assert "Traceback" not in proc.stderr, proc.stderr


def test_not_found_still_clean():
    proc, data = run(build(GOOD), resref="gamma")
    assert proc.returncode != 0
    assert data is None
    assert "not found" in (proc.stdout + proc.stderr)


def run_paths(archive, resref, outfile, restype=None):
    argv = [sys.executable, TOOL, archive, resref, outfile]
    if restype is not None:
        argv.append(restype)
    return subprocess.run(argv, capture_output=True, text=True)


def test_duplicate_key_refused():
    blob = build([("alpha", 0, 2014, b"AAAA"),
                  ("alpha", 1, 2014, b"BBBB")])
    proc, data = run(blob)
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "duplicate" in (proc.stdout + proc.stderr).lower()
    assert "Traceback" not in proc.stderr, proc.stderr


def test_payload_aliasing_header_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(0, 4)
    proc, data = run(build(GOOD, mutate))
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "Traceback" not in proc.stderr, proc.stderr


def test_payload_aliasing_key_list_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(offkey, 4)
    proc, data = run(build(GOOD, mutate))
    assert proc.returncode != 0, proc.stdout
    assert data is None, data


def test_overlapping_key_resource_lists_refused():
    def mutate(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 28, offkey)  # offres := offkey
    proc, data = run(build(GOOD, mutate))
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "overlap" in proc.stderr.lower(), proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


def test_localized_block_overlapping_key_list_refused():
    def mutate(blob, offkey, offres, data_off):
        struct.pack_into("<I", blob, 12, 32)   # locstrsize
        struct.pack_into("<I", blob, 20, offkey)  # offloc := offkey
    proc, data = run(build(GOOD, mutate))
    assert proc.returncode != 0, proc.stdout
    assert data is None, data


def test_outfile_same_as_archive_refused_intact():
    blob = build(GOOD)
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        with open(archive, "wb") as f:
            f.write(blob)
        proc = run_paths(archive, "alpha", archive)
        assert proc.returncode != 0, proc.stdout
        with open(archive, "rb") as f:
            assert f.read() == blob
        assert "Traceback" not in proc.stderr, proc.stderr


def test_outfile_symlink_to_archive_refused_intact():
    blob = build(GOOD)
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        link = os.path.join(tmp, "link.bin")
        with open(archive, "wb") as f:
            f.write(blob)
        os.symlink(archive, link)
        proc = run_paths(archive, "alpha", link)
        assert proc.returncode != 0, proc.stdout
        with open(archive, "rb") as f:
            assert f.read() == blob


def test_outfile_missing_dir_clean_no_partial():
    blob = build(GOOD)
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        outfile = os.path.join(tmp, "nope", "out.bin")
        with open(archive, "wb") as f:
            f.write(blob)
        proc = run_paths(archive, "alpha", outfile)
        assert proc.returncode != 0, proc.stdout
        assert not os.path.exists(outfile)
        assert "Traceback" not in proc.stderr, proc.stderr


def test_archive_is_directory_clean():
    with tempfile.TemporaryDirectory() as tmp:
        outfile = os.path.join(tmp, "out.bin")
        proc = run_paths(tmp, "alpha", outfile)
        assert proc.returncode != 0, proc.stdout
        assert not os.path.exists(outfile)
        assert "Traceback" not in proc.stderr, proc.stderr


def test_bad_resref_argv_clean():
    # Embedded NUL cannot reach the tool through exec argv at all.
    for resref in ("", "a" * 17, "alphé", "al-pha"):
        proc, data = run(build(GOOD), resref=resref)
        assert proc.returncode != 0, (resref, proc.stdout)
        assert data is None, (resref, data)
        assert "resref" in proc.stderr.lower(), proc.stderr
        assert "not found" not in proc.stderr.lower(), proc.stderr
        assert "Traceback" not in proc.stderr, proc.stderr


def test_bad_restype_forms_clean():
    for restype in ("2_014", "+2014", " 2014", "2014 ", "٢٠١٤"):
        proc, data = run(build(GOOD), restype=restype)
        assert proc.returncode != 0, (restype, proc.stdout)
        assert data is None, (restype, data)
        assert "Traceback" not in proc.stderr, proc.stderr


def test_huge_restype_digits_clean_no_traceback():
    # Thousands of digits trip the interpreter int-string limit
    # if passed straight to int(); must fail cleanly instead.
    proc, data = run(build(GOOD), restype="9" * 5000)
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "restype" in proc.stderr.lower(), proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


def test_zero_padded_huge_restype_still_extracts():
    proc, data = run(build(GOOD), restype="0" * 5000 + "2014")
    assert proc.returncode == 0, proc.stderr
    assert data == b"AAAA", data


def test_non_ascii_key_never_matches():
    def mutate(blob, offkey, offres, data_off):
        blob[offkey:offkey + 16] = b"\xff" + b"\x00" * 15
    proc, data = run(build(GOOD, mutate), resref="�")
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "Traceback" not in proc.stderr, proc.stderr


def test_non_ascii_key_corrupt_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offkey + KEY.size] = 0xFF  # corrupt beta key
    proc, data = run(build(GOOD, mutate), resref="alpha")
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "Traceback" not in proc.stderr, proc.stderr


def test_large_payload_chunked_extract():
    payload = bytes(range(256)) * 1000
    proc, data = run(build([("alpha", 0, 2014, payload)]))
    assert proc.returncode == 0, proc.stderr
    assert data == payload


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except AssertionError as exc:
            failed += 1
            print("FAIL", name, exc)
    print("%d/%d passed" % (len(tests) - failed, len(tests)))
    sys.exit(1 if failed else 0)
