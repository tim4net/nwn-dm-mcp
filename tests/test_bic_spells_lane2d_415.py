#!/usr/bin/env python3
"""Regression tests for #415 (second residual of
rig/bic_spells.py + rig/lane2d_batched_check.py): empty and
excluded captures gate, original buffer indices, ordered
cross-file binding, header/total/fid binding, masked data
type, per-field GFF type/range discipline, aliasing and
duplicate-spell refusal, empty ClassList, Ready absence,
corrupt-index and duplicate-key named refusals.

Run: python3 tests/test_bic_spells_lane2d_415.py
"""
import importlib.util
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
FT_FLOAT, FT_CHAR = 8, 1


def raises(fn, needle=""):
    try:
        fn()
    except ValueError as e:
        assert needle in str(e), (needle, e)
        return
    raise AssertionError("expected ValueError containing %r" % needle)


class FakeGFF:
    def __init__(self, structs):
        self.labels, self.fields, self._map = [], [], {}
        for sidx, fields in structs.items():
            idxs = []
            for label, ftype, val in fields:
                if label not in self.labels:
                    self.labels.append(label)
                idxs.append(len(self.fields))
                self.fields.append(
                    (ftype, self.labels.index(label), val))
            self._map[sidx] = idxs

    def struct_field_indices(self, sidx):
        return self._map[sidx]

    def list_struct_indices(self, doff):
        return list(doff)

    def scalar_value(self, ftype, doff):
        return doff


def make(entry_fields, kind="KnownList0", extra_class=()):
    structs = {0: [("HitPoints", FT_DWORD, 42),
                   ("ClassList", FT_LIST, [1])],
               1: [("Class", FT_BYTE, 10),
                   ("ClassLevel", FT_BYTE, 17),
                   (kind, FT_LIST, [2])] + list(extra_class),
               2: entry_fields}
    return structs


def test_wrong_scalar_types_refused():
    raises(lambda: bic.census_lines(FakeGFF(make(
        [("Spell", FT_FLOAT, 1.5)]))), "Spell")
    raises(lambda: bic.census_lines(FakeGFF(make(
        [("Spell", FT_WORD, 5), ("Ready", FT_CHAR, 1)],
        kind="MemorizedList0"))), "Ready")
    structs = make([("Spell", FT_WORD, 5)])
    structs[0][0] = ("HitPoints", FT_FLOAT, 1.5)
    raises(lambda: bic.census_lines(FakeGFF(structs)), "HitPoints")


def test_value_ranges_refused():
    raises(lambda: bic.census_lines(FakeGFF(make(
        [("Spell", FT_DWORD, 4000000000)]))), "Spell")
    raises(lambda: bic.census_lines(FakeGFF(make(
        [("Spell", FT_WORD, 5), ("Ready", FT_BYTE, 2)],
        kind="MemorizedList0"))), "Ready")
    raises(lambda: bic.census_lines(FakeGFF(make(
        [("Spell", FT_WORD, 5), ("Ready", FT_BYTE, 1),
         ("MetaMagic", FT_BYTE, 0x40)],
        kind="MemorizedList0"))), "MetaMagic")
    structs = make([("Spell", FT_WORD, 5)])
    structs[1][1] = ("ClassLevel", FT_BYTE, 0)
    raises(lambda: bic.census_lines(FakeGFF(structs)), "ClassLevel")


def test_aliasing_duplicate_empty_refused():
    structs = make([("Spell", FT_WORD, 5)],
                   extra_class=[("KnownList1", FT_LIST, [2])])
    raises(lambda: bic.census_lines(FakeGFF(structs)), "aliases")
    structs = make([("Spell", FT_WORD, 5)])
    structs[1][2] = ("KnownList0", FT_LIST, [2, 3])
    structs[3] = [("Spell", FT_WORD, 5)]
    raises(lambda: bic.census_lines(FakeGFF(structs)), "duplicates")
    structs = {0: [("HitPoints", FT_DWORD, 1),
                   ("ClassList", FT_LIST, [])]}
    raises(lambda: bic.census_lines(FakeGFF(structs)), "empty")
    structs = make([("Spell", FT_WORD, 5)],
                   extra_class=[("KnownList10", FT_LIST, [])])
    raises(lambda: bic.census_lines(FakeGFF(structs)), "KnownList10")
    structs = make([("Spell", FT_WORD, 5), ("Bogus", FT_BYTE, 1)])
    raises(lambda: bic.census_lines(FakeGFF(structs)), "Bogus")


def test_ready_absence_and_metamagic_absent_named():
    raises(lambda: bic.census_lines(FakeGFF(make(
        [("Spell", FT_WORD, 5)], kind="MemorizedList0"))), "Ready")
    text = "\n".join(bic.census_lines(FakeGFF(make(
        [("Spell", FT_WORD, 5), ("Ready", FT_BYTE, 0)],
        kind="MemorizedList0"))))
    assert "absent" in text and "Ready" in text


def test_bad_label_index_named():
    g = FakeGFF(make([("Spell", FT_WORD, 5)]))
    ftype, _li, val = g.fields[0]
    g.fields[0] = (ftype, 999, val)
    raises(lambda: bic.census_lines(g), "label index")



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

def frame(fid, ftype, payload, lenfield=None, total=1, ack=0):
    lf = len(payload) if lenfield is None else lenfield
    hdr = bytearray(12)
    hdr[0] = 0x4D
    hdr[3:5] = fid.to_bytes(2, "big")
    hdr[5:7] = ack.to_bytes(2, "big")
    hdr[7] = ftype
    hdr[8:10] = total.to_bytes(2, "big")
    hdr[10:12] = lf.to_bytes(2, "big")
    return stamp(bytes(hdr) + payload)


def msg(major, minor, body=b"", direction=0x50):
    return (bytes([direction, major, minor])
            + (6 + len(body)).to_bytes(4, "little") + body)


def test_empty_and_excluded_gate():
    _l, clean, _w = lane.analyze([], [])
    assert not clean
    bufs = [b"", frame(1, 10, msg(4, 1))]
    lines, clean, _w = lane.analyze(bufs, [[1, 10, 7]])
    assert not clean and "buffer 0 excluded" in "\n".join(lines)


def test_original_buffer_indices():
    bufs = [b"\x01", frame(1, 10, msg(4, 1)) + frame(2, 10, msg(5, 1))]
    lines, _c, _w = lane.analyze(
        bufs, [[1, 10, 7], [2, 10, 7]])
    text = "\n".join(lines)
    assert "buffer 1" in text and "batched data buffer 1" in text


def test_crossfile_order_and_payload_bound():
    # #459: batched datagram so the clean case is not vacuous,
    # and only payload-bound records can mint CLEAN.
    bufs = [frame(1, 10, msg(4, 1)) + frame(2, 10, msg(5, 1))]
    _l, clean, _w = lane.analyze(bufs, [[2, 10, 7], [1, 10, 7]])
    assert not clean
    _l, clean, _w = lane.analyze(
        bufs, [[1, 10, 7, msg(9, 9).hex()], [2, 10, 7]])
    assert not clean
    _l, clean, _w = lane.analyze(
        bufs, [[1, 10, 7, msg(4, 1).hex()],
               [2, 10, 7, msg(5, 1).hex()]])
    assert clean


def test_header_binding():
    _f, _l, probs = lane.split_frames(frame(1, 10, msg(4, 1), total=0))
    assert any("total-frames 0" in p for p in probs)
    _f, _l, probs = lane.split_frames(frame(1, 0x11, msg(4, 1)))
    assert any("unknown masked" in p for p in probs)
    _f, _l, probs = lane.split_frames(frame(1, 10, b""))
    assert any("zero-length" in p for p in probs)
    # Zeroed later header accepted like the session layer.
    second = bytearray(frame(0, 10, msg(5, 1)))
    second[0:7] = b"\x00" * 7
    frames, left, probs = lane.split_frames(
        frame(1, 10, msg(4, 1)) + bytes(second))
    assert len(frames) == 2 and left == 0 and not probs
    # Fid reordering gates.
    bufs = [frame(5, 10, msg(4, 1)), frame(3, 10, msg(5, 1))]
    _l, clean, _w = lane.analyze(bufs, [[5, 10, 7], [3, 10, 7]])
    assert not clean


def test_flag_variant_data_walks():
    # #459: a single-frame capture is INCOMPLETE for the
    # batched question (worst stays 0, single-frame max is
    # reported beside it); batched 0x4A walks and can be clean
    # with payload-bound records.
    bufs = [frame(1, 0x4A, msg(4, 1) + msg(5, 1))]
    lines, clean, worst = lane.analyze(
        bufs, [[1, 0x4A, 14, (msg(4, 1) + msg(5, 1)).hex()]])
    assert not clean and worst == 0
    assert "single-frame data payloads max messages: 2" \
        in "\n".join(lines)
    bufs = [frame(1, 10, msg(4, 1)) + frame(2, 0x4A, msg(5, 1))]
    _l, clean, worst = lane.analyze(
        bufs, [[1, 10, 7, msg(4, 1).hex()],
               [2, 0x4A, 7, msg(5, 1).hex()]])
    assert clean and worst == 1


def test_walk_direction_pinned():
    msgs, _end, reason = lane.walk_declared(msg(4, 1, direction=0x70))
    assert msgs == [] and reason and "direction" in reason


def test_load_inputs_hardening():
    with tempfile.TemporaryDirectory() as td:
        def write(name, text):
            with open(os.path.join(td, name), "w") as f:
                f.write(text)
        good = frame(1, 10, msg(4, 1)).hex()
        write("examine_lane2d.json",
              '{"buffers": [{"hex": "%s"}], "buffers": []}' % good)
        write("lane2d_frames.json", "[[1, 10, 7]]")
        raises(lambda: lane.load_inputs(td), "duplicate")
        write("examine_lane2d.json", json.dumps(
            {"buffers": [{"hex": good, "bogus": 1}]}))
        raises(lambda: lane.load_inputs(td), "bogus")
        write("examine_lane2d.json", json.dumps(
            {"buffers": [{"hex": good, "t": 1.0}]}))
        write("lane2d_frames.json", "[[1, 300, 7]]")
        raises(lambda: lane.load_inputs(td), "ftype")
        write("lane2d_frames.json", "[[1, 10]]")
        raises(lambda: lane.load_inputs(td), "entry 0")
        write("lane2d_frames.json",
              json.dumps([[1, 10, 7, msg(4, 1).hex()]]))
        bufs, lf = lane.load_inputs(td)
        assert len(bufs) == 1 and lf[0][0] == 1
        # Deeply nested JSON is a named refusal, not a traceback.
        write("lane2d_frames.json", "[" * 5000 + "]" * 5000)
        raises(lambda: lane.load_inputs(td))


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
