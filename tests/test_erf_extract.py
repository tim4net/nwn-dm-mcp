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


def run_paths(blob, resref="alpha", outfile_name="out.bin",
              archive_is_dir=False):
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "test.mod")
        outfile = os.path.join(tmp, outfile_name)
        if archive_is_dir:
            os.mkdir(archive)
        else:
            with open(archive, "wb") as f:
                f.write(blob)
        if outfile_name == "test.mod":
            outfile = archive
        proc = subprocess.run(
            [sys.executable, TOOL, archive, resref, outfile],
            capture_output=True, text=True)
        after = None
        if not archive_is_dir and os.path.isfile(archive):
            with open(archive, "rb") as f:
                after = f.read()
        exists = os.path.exists(outfile)
        return proc, after, exists


def assert_clean_refusal(proc, data=None):
    assert proc.returncode != 0, proc.stdout
    assert data is None, data
    assert "Traceback" not in proc.stderr, proc.stderr


def test_duplicate_key_refused():
    blob = build([("alpha", 0, 2014, b"AAAA"),
                  ("alpha", 1, 2014, b"BBBB")])
    proc, data = run(blob)
    assert_clean_refusal(proc, data)
    assert "duplicate" in proc.stderr, proc.stderr


def test_payload_aliasing_header_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(0, 4)
    proc, data = run(build(GOOD, mutate))
    assert_clean_refusal(proc, data)


def test_payload_aliasing_key_list_refused():
    def mutate(blob, offkey, offres, data_off):
        blob[offres:offres + RES.size] = RES.pack(offkey, 4)
    proc, data = run(build(GOOD, mutate))
    assert_clean_refusal(proc, data)


def test_overlapping_key_resource_lists_refused():
    def mutate(blob, offkey, offres, data_off):
        fields = list(HEADER.unpack(bytes(blob[0:HEADER.size])))
        fields[6] = offkey  # offres := offkey
        blob[0:HEADER.size] = HEADER.pack(*fields)
    proc, data = run(build(GOOD, mutate))
    assert_clean_refusal(proc, data)
    assert "overlap" in proc.stderr, proc.stderr


def test_locstr_overlapping_key_list_refused():
    def mutate(blob, offkey, offres, data_off):
        fields = list(HEADER.unpack(bytes(blob[0:HEADER.size])))
        fields[2] = 10       # locstrsize
        fields[4] = offkey   # offloc
        blob[0:HEADER.size] = HEADER.pack(*fields)
    proc, data = run(build(GOOD, mutate))
    assert_clean_refusal(proc, data)


def test_outfile_same_as_archive_refused_intact():
    blob = build(GOOD)
    proc, after, _exists = run_paths(blob, outfile_name="test.mod")
    assert proc.returncode != 0, proc.stdout
    assert "Traceback" not in proc.stderr, proc.stderr
    assert after == blob


def test_outfile_missing_directory_clean_no_partial():
    proc, _after, exists = run_paths(
        build(GOOD), outfile_name=os.path.join("nope", "out.bin"))
    assert proc.returncode != 0, proc.stdout
    assert "Traceback" not in proc.stderr, proc.stderr
    assert not exists


def test_archive_is_directory_clean_error():
    proc, _after, exists = run_paths(
        b"", archive_is_dir=True)
    assert proc.returncode != 0, proc.stdout
    assert "Traceback" not in proc.stderr, proc.stderr
    assert not exists


def test_bad_resref_clean_error():
    for bad in ("", "a" * 17, "alph\xe9", "al pha", "al-pha"):
        proc, data = run(build(GOOD), resref=bad)
        assert_clean_refusal(proc, data)
        assert "resref" in proc.stderr, proc.stderr


def test_bad_restype_forms_clean_error():
    for bad in ("2_014", "+2014", " 2014", "2014 ", "-1"):
        proc, data = run(build(GOOD), restype=bad)
        assert_clean_refusal(proc, data)


def test_non_ascii_key_bytes_never_match():
    def mutate(blob, offkey, offres, data_off):
        blob[offkey:offkey + 16] = b"\xfflpha".ljust(16, b"\x00")
    proc, data = run(build(GOOD, mutate))
    assert_clean_refusal(proc, data)
    assert "non-ASCII" in proc.stderr, proc.stderr


def test_large_payload_streams_byte_identical():
    payload = bytes(range(256)) * 2000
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
