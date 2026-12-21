#!/usr/bin/env python3
"""Regression tests for #376 (rig/bic_spells.py +
rig/lane2d_batched_check.py): spell census levels 0..9 with
absent-vs-empty, type/duplicate/missing-Spell refusals, frame
magic per frame, leftover/anomaly/mismatch-gated verdict,
schema-validated inputs.

Run: python3 tests/test_bic_spells_lane2d_376.py
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name):
    path = os.path.join(ROOT, "rig", name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


bic = load("bic_spells")
lane = load("lane2d_batched_check")

FT_LIST, FT_DWORD, FT_BYTE, FT_WORD = 15, 4, 0, 2


def raises(fn, needle=""):
    try:
        fn()
    except ValueError as e:
        assert needle in str(e), (needle, e)
        return
    raise AssertionError("expected ValueError containing %r" % needle)


class FakeGFF:
    """structs: {sidx: [(label, ftype, value_or_list_of_sidx)]}"""

    def __init__(self, structs):
        self.labels, self.fields, self._map = [], [], {}
        for sidx, fields in structs.items():
            idxs = []
            for label, ftype, val in fields:
                if label not in self.labels:
                    self.labels.append(label)
                idxs.append(len(self.fields))
                self.fields.append((ftype, self.labels.index(label), val))
            self._map[sidx] = idxs

    def struct_field_indices(self, sidx):
        return self._map[sidx]

    def list_struct_indices(self, doff):
        return list(doff)

    def scalar_value(self, ftype, doff):
        return doff


def make_gff(class_fields):
    return {0: [("HitPoints", FT_DWORD, 42),
                ("ClassList", FT_LIST, [1])],
            1: class_fields}


def base_class(extra):
    return [("Class", FT_BYTE, 10), ("ClassLevel", FT_BYTE, 17)] + extra


def test_level9_and_absent_vs_empty():
    structs = make_gff(base_class([
        ("KnownList0", FT_LIST, []),
        ("MemorizedList9", FT_LIST, [2])]))
    structs[2] = [("Spell", FT_WORD, 123), ("Ready", FT_BYTE, 1)]
    text = "\n".join(bic.census_lines(FakeGFF(structs)))
    assert "MemorizedList9 count=1" in text and "123" in text
    assert "KnownList0 count=0" in text
    assert "KnownList1 absent" in text
    assert "MemorizedList0 absent" in text
    assert "Class entry 0:" in text


def test_scalar_classlist_refused():
    structs = {0: [("HitPoints", FT_DWORD, 1),
                   ("ClassList", FT_DWORD, 7)]}
    raises(lambda: bic.census_lines(FakeGFF(structs)), "ClassList")


def test_list_typed_and_missing_spell_refused():
    structs = make_gff(base_class([("KnownList0", FT_LIST, [2])]))
    structs[2] = [("Spell", FT_LIST, [3])]
    raises(lambda: bic.census_lines(FakeGFF(structs)), "Spell")
    structs[2] = [("Ready", FT_BYTE, 1)]
    raises(lambda: bic.census_lines(FakeGFF(structs)), "Spell")


def test_duplicate_label_refused():
    structs = make_gff(base_class([
        ("KnownList0", FT_LIST, []), ("KnownList0", FT_LIST, [])]))
    raises(lambda: bic.census_lines(FakeGFF(structs)), "duplicate")


def test_bad_file_no_partial_census_and_argv():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "x.bic")
        with open(p, "wb") as f:
            f.write(b"not a gff")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = bic.main([p])
        assert rc != 0 and "HitPoints" not in out.getvalue()
    assert bic.main([]) == 2
    assert bic.main(["a", "b"]) == 2



_CRC_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC_TABLE.append(_c)


def stamp(frame_bytes):
    crc = 0
    for b in frame_bytes[3:]:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    out = bytearray(frame_bytes)
    out[1] = (crc >> 8) & 0xFF
    out[2] = crc & 0xFF
    return bytes(out)

def frame(fid, ftype, payload, lenfield=None, ack=0, total=1):
    lf = len(payload) if lenfield is None else lenfield
    hdr = bytearray(12)
    hdr[0] = 0x4D
    hdr[3:5] = fid.to_bytes(2, "big")
    hdr[5:7] = ack.to_bytes(2, "big")
    hdr[7] = ftype
    hdr[8:10] = total.to_bytes(2, "big")
    hdr[10:12] = lf.to_bytes(2, "big")
    return stamp(bytes(hdr) + payload)


def msg(major, minor, body=b""):
    return (bytes([0x50, major, minor])
            + (6 + len(body)).to_bytes(4, "little") + body)


def test_second_frame_bad_magic_not_minted():
    good = frame(1, 10, msg(4, 1))
    bad = bytearray(frame(2, 10, msg(4, 1)))
    bad[0] = 0x00
    frames, leftover, problems = lane.split_frames(good + bytes(bad))
    assert len(frames) == 1 and leftover == len(bad) and problems


def test_truncated_second_frame_problem():
    buf = frame(1, 10, msg(4, 1)) + frame(2, 10, b"ab", lenfield=99)
    frames, _left, problems = lane.split_frames(buf)
    assert len(frames) == 1 and problems and "truncat" in problems[0]


def test_consume_rest_marked():
    frames, _left, problems = lane.split_frames(
        frame(1, 0x0F, b"payload-bytes", lenfield=0))
    assert len(frames) == 1 and frames[0]["consume_rest"] and problems


def test_walk_corrupt_length_and_bad_header():
    payload = msg(4, 1) + bytes([0x50, 4, 1]) + (2).to_bytes(4, "little")
    msgs, end, reason = lane.walk_declared(payload)
    assert len(msgs) == 1 and end < len(payload) and reason
    msgs, _end, reason = lane.walk_declared(msg(0, 1))
    assert msgs == [] and reason


def test_analyze_gates_verdict():
    bufs = [frame(1, 10, msg(4, 1)) + b"junkjunkjunk"]
    lines, clean, _worst = lane.analyze(bufs, [[1, 10, 7]])
    text = "\n".join(lines)
    assert not clean and "NOT-CLEAN" in text
    assert text.index("PROBLEMS") < text.index("VERDICT")


def test_analyze_clean_and_crosscheck():
    # #459: CLEAN needs a batched data frame and payload-bound
    # (4-entry) cross-file records; tuple-only records and a
    # capture with nothing batched are NOT-CLEAN.
    bufs = [frame(1, 10, msg(4, 1)) + frame(2, 10, msg(5, 1))]
    _lines, clean, _w = lane.analyze(
        bufs, [[1, 10, 7, msg(4, 1).hex()],
               [2, 10, 7, msg(5, 1).hex()]])
    assert clean
    _lines, clean, _w = lane.analyze(bufs, [[1, 10, 7], [2, 10, 7]])
    assert not clean
    _lines, clean, _w = lane.analyze(bufs, [[1, 10, 7]])
    assert not clean


def test_analyze_excluded_and_duplicate():
    bufs = [b"\x01\x02", frame(1, 10, msg(4, 1)),
            frame(1, 10, msg(4, 1))]
    lines, clean, _w = lane.analyze(bufs, [[1, 10, 7], [1, 10, 7]])
    assert "excluded non-framed: 1" in "\n".join(lines)
    assert not clean


def test_schema_validation():
    with tempfile.TemporaryDirectory() as td:
        with open(os.path.join(td, "examine_lane2d.json"), "w") as f:
            json.dump({"buffers": [{"hex": "4d 00"}]}, f)
        with open(os.path.join(td, "lane2d_frames.json"), "w") as f:
            f.write("[]")
        raises(lambda: lane.load_inputs(td))
        with open(os.path.join(td, "examine_lane2d.json"), "w") as f:
            json.dump({"buffers": [{"nope": 1}]}, f)
        raises(lambda: lane.load_inputs(td))
        raises(lambda: lane.load_inputs(os.path.join(td, "missing")))


def test_main_exit_nonzero_on_not_clean():
    with tempfile.TemporaryDirectory() as td:
        buf = frame(1, 10, msg(4, 1)) + b"junkjunkjunk"
        with open(os.path.join(td, "examine_lane2d.json"), "w") as f:
            json.dump({"buffers": [{"hex": buf.hex()}]}, f)
        with open(os.path.join(td, "lane2d_frames.json"), "w") as f:
            json.dump([[1, 10, 7]], f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = lane.main([], tap=td)
        assert rc == 1 and "NOT-CLEAN" in out.getvalue()


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as e:
            failed += 1
            print("FAIL", name, repr(e))
    print("%d/%d passed" % (len(tests) - failed, len(tests)))
    sys.exit(1 if failed else 0)
