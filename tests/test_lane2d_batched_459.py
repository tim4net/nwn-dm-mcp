#!/usr/bin/env python3
"""Regression tests for #459 (rig/lane2d_batched_check.py):
payload/session/time binding across both files, wrap-aware
fid plus ack rules with bounded exact retransmits, pinned
header checksum bytes and enumerated full ftype values,
total-frames reconciliation, compressed-payload INCOMPLETE,
non-vacuous batched maximum, type validation inside analyze,
and bounded input/output.

Checks raise explicitly (no bare assert verdicts), so the
suite means the same under python3 -O.

Run: python3 tests/test_lane2d_batched_459.py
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


lane = load("lane2d_batched_check")

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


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


def msg(major, minor, body=b""):
    return (bytes([0x50, major, minor])
            + (6 + len(body)).to_bytes(4, "little") + body)


def entry(fid, ftype, payload):
    return [fid, ftype, len(payload), payload.hex()]


def batched_pair(fid1=1, fid2=2, ack=0):
    p1, p2 = msg(4, 1), msg(5, 1)
    bufs = [frame(fid1, 10, p1, ack=ack)
            + frame(fid2, 10, p2, ack=ack)]
    lf = [entry(fid1, 10, p1), entry(fid2, 10, p2)]
    return bufs, lf


def raises(fn, needle=""):
    try:
        fn()
    except ValueError as e:
        check(needle in str(e), "needle %r in %r" % (needle, e))
        return
    raise AssertionError("expected ValueError containing %r"
                         % needle)


def test_payload_binding():
    bufs, lf = batched_pair()
    _l, clean, worst = lane.analyze(bufs, lf)
    check(clean and worst == 1, "payload-bound batched clean")
    # Tuple-only records with identical tuples refuse CLEAN.
    _l, clean, _w = lane.analyze(bufs, [[1, 10, 7], [2, 10, 7]])
    check(not clean, "tuple-only refuses")
    # Tuple-equal, payload-different refuses.
    bad = [entry(1, 10, msg(9, 9)), entry(2, 10, msg(5, 1))]
    _l, clean, _w = lane.analyze(bufs, bad)
    check(not clean, "payload-different refuses")


def test_time_and_capture_binding():
    bufs, lf = batched_pair()
    with tempfile.TemporaryDirectory() as td:
        def write(name, text):
            with open(os.path.join(td, name), "w") as f:
                f.write(text)
        good = bufs[0].hex()
        write("lane2d_frames.json", json.dumps(lf))
        # Backwards t refuses.
        write("examine_lane2d.json", json.dumps({"buffers": [
            {"hex": good, "t": 2.0}, {"hex": good, "t": 1.0}]}))
        raises(lambda: lane.load_inputs(td), "backwards")
        # Partial t refuses.
        write("examine_lane2d.json", json.dumps({"buffers": [
            {"hex": good, "t": 1.0}, {"hex": good}]}))
        raises(lambda: lane.load_inputs(td), "partially")
        # Non-numeric / bool t refuses.
        write("examine_lane2d.json", json.dumps({"buffers": [
            {"hex": good, "t": True}]}))
        raises(lambda: lane.load_inputs(td), "finite")
        # NaN constant refuses at parse time.
        write("examine_lane2d.json",
              '{"buffers": [{"hex": "%s", "t": NaN}]}' % good)
        raises(lambda: lane.load_inputs(td), "NaN")
        # capture_id one-sided refuses, mismatched refuses,
        # matching wrapper form loads.
        write("examine_lane2d.json", json.dumps(
            {"buffers": [{"hex": good}], "capture_id": "cap-a"}))
        raises(lambda: lane.load_inputs(td), "only one")
        write("lane2d_frames.json", json.dumps(
            {"capture_id": "cap-b", "frames": lf}))
        raises(lambda: lane.load_inputs(td), "mismatch")
        write("lane2d_frames.json", json.dumps(
            {"capture_id": "cap-a", "frames": lf}))
        got_bufs, got_lf = lane.load_inputs(td)
        check(got_bufs == bufs and got_lf == lf,
              "matching capture_id loads")
        # Unknown top-level key refuses.
        write("examine_lane2d.json", json.dumps(
            {"buffers": [{"hex": good}], "bogus": 1}))
        raises(lambda: lane.load_inputs(td), "bogus")


def test_fid_wrap_replay_ack():
    # Wrap 65535 -> 0 -> 1 passes.
    p1, p2, p3 = msg(4, 1), msg(5, 1), msg(6, 1)
    bufs = [frame(65535, 10, p1) + frame(0, 10, p2),
            frame(1, 10, p3)]
    lf = [entry(65535, 10, p1), entry(0, 10, p2),
          entry(1, 10, p3)]
    lines, clean, _w = lane.analyze(bufs, lf)
    check(clean, "fid wrap clean: %s" % "\n".join(lines))
    # Backward step still refuses.
    bufs, lf = batched_pair(5, 3)
    _l, clean, _w = lane.analyze(bufs, lf)
    check(not clean, "fid backward refuses")
    # Equal fid with fresh payload is a replay, refuses.
    p1, p2 = msg(4, 1), msg(9, 9)
    bufs = [frame(1, 10, p1) + frame(1, 10, p2)]
    _l, clean, _w = lane.analyze(
        bufs, [entry(1, 10, p1), entry(1, 10, p2)])
    check(not clean, "replay fresh payload refuses")
    # Exact retransmits bounded: repeats past the bound refuse
    # (ack varies so buffers are not byte-identical).
    p1, p2 = msg(4, 1), msg(5, 1)
    bufs = [frame(1, 10, p1, ack=0) + frame(2, 10, p2, ack=0)]
    lf = [entry(1, 10, p1), entry(2, 10, p2)]
    for ack in range(1, lane.MAX_EQUAL_FID_REPEATS + 2):
        bufs.append(frame(2, 10, p2, ack=ack))
        lf.append(entry(2, 10, p2))
    lines, clean, _w = lane.analyze(bufs, lf)
    check(not clean and "retransmit bound" in "\n".join(lines),
          "unbounded exact repeats refuse")
    # One exact retransmit inside the bound stays clean.
    bufs = [frame(1, 10, p1, ack=0) + frame(2, 10, p2, ack=0),
            frame(2, 10, p2, ack=1)]
    lf = [entry(1, 10, p1), entry(2, 10, p2), entry(2, 10, p2)]
    _l, clean, _w = lane.analyze(bufs, lf)
    check(clean, "bounded exact retransmit clean")
    # Ack regression refuses; ack wrap passes.
    bufs = [frame(1, 10, p1, ack=10) + frame(2, 10, p2, ack=9)]
    _l, clean, _w = lane.analyze(
        bufs, [entry(1, 10, p1), entry(2, 10, p2)])
    check(not clean, "ack regression refuses")
    bufs = [frame(1, 10, p1, ack=65535)
            + frame(2, 10, p2, ack=0)]
    _l, clean, _w = lane.analyze(
        bufs, [entry(1, 10, p1), entry(2, 10, p2)])
    check(clean, "ack wrap clean")


def test_header_bytes_and_ftype():
    p1, p2 = msg(4, 1), msg(5, 1)
    # Foreign header bytes: corrupt the checksum field.
    bad = bytearray(frame(1, 10, p1))
    bad[1] ^= 0xFF
    bufs = [bytes(bad) + frame(2, 10, p2)]
    lines, clean, _w = lane.analyze(
        bufs, [entry(1, 10, p1), entry(2, 10, p2)])
    check(not clean and "checksum" in "\n".join(lines),
          "foreign header bytes refuse")
    # High-bit ftype forms are not data.
    for ftype in (0x8A, 0xCA, 0x0B):
        _f, _l, probs = lane.split_frames(frame(1, ftype, p1))
        check(any("unknown masked" in p for p in probs),
              "ftype 0x%02x refused" % ftype)
    # Enumerated forms pass split with no problems.
    for ftype in (0x0A, 0x4A):
        _f, _l, probs = lane.split_frames(frame(1, ftype, p1))
        check(not probs, "ftype 0x%02x clean split" % ftype)
    _f, _l, probs = lane.split_frames(frame(1, 0x50, b"",
                                            total=0))
    check(not probs, "control 0x50 clean split")


def test_total_reconciliation():
    p1, p2 = msg(4, 1), msg(5, 1)
    # Declared total 5 arriving as one frame refuses.
    bufs = [frame(1, 10, p1, total=5) + frame(2, 10, p2)]
    lines, clean, _w = lane.analyze(
        bufs, [entry(1, 10, p1), entry(2, 10, p2)])
    check(not clean and "total 5" in "\n".join(lines),
          "total mismatch refuses")
    # Batched frames whose totals disagree refuse.
    bufs = [frame(1, 10, p1, total=2) + frame(2, 10, p2, total=3)]
    _l, clean, _w = lane.analyze(
        bufs, [entry(1, 10, p1), entry(2, 10, p2)])
    check(not clean, "disagreeing totals refuse")
    # A complete total-2 run reconciles (no total problem).
    bufs = [frame(1, 10, p1, total=2) + frame(2, 10, p2, total=2)]
    lines, clean, _w = lane.analyze(
        bufs, [entry(1, 10, p1), entry(2, 10, p2)])
    check(clean, "complete multi-frame message clean: %s"
          % "\n".join(lines))
    # Capture ending mid-message refuses.
    bufs = [frame(1, 10, p1, total=2)]
    lines, clean, _w = lane.analyze(bufs, [entry(1, 10, p1)])
    check(not clean and "truncated message" in "\n".join(lines),
          "truncated message refuses")


def test_compressed_incomplete():
    p1, p2 = msg(4, 1), b"compressed-bytes"
    bufs = [frame(1, 10, p1) + frame(2, 0x0E, p2)]
    lines, clean, _w = lane.analyze(
        bufs, [entry(1, 10, p1), entry(2, 0x0E, p2)])
    check(not clean and "INCOMPLETE" in "\n".join(lines),
          "batched compressed is INCOMPLETE")


def test_vacuous_maximum():
    p1 = msg(4, 1) + msg(5, 1) + msg(6, 1)
    bufs = [frame(1, 10, p1)]
    lines, clean, worst = lane.analyze(bufs, [entry(1, 10, p1)])
    text = "\n".join(lines)
    check(not clean and worst == 0, "zero batched INCOMPLETE")
    check("single-frame data payloads max messages: 3" in text,
          "single-frame maximum reported")


def test_analyze_type_validation():
    bufs, lf = batched_pair()
    for bad_entry in ([True, 10, 7, msg(4, 1).hex()],
                      [1.0, 10, 7, msg(4, 1).hex()],
                      [1, True, 7, msg(4, 1).hex()],
                      [1, 10, 7.0, msg(4, 1).hex()],
                      [1, 10, 7, 12345],
                      [1, 10, 7, "zz"]):
        _l, clean, _w = lane.analyze(
            bufs, [bad_entry, lf[1]])
        check(not clean, "bad entry %r refuses" % (bad_entry,))
    # Payload entry past the walked length refuses.
    _l, clean, _w = lane.analyze(bufs, lf + [entry(3, 10,
                                                   msg(6, 1))])
    check(not clean, "unbound payload entry refuses")
    # Non-bytes buffer and non-list inputs refuse, not crash.
    _l, clean, _w = lane.analyze(["nope"], [])
    check(not clean, "str buffer refuses")
    _l, clean, _w = lane.analyze("nope", [])
    check(not clean, "str buffers refuses")


def test_input_output_bounds():
    bufs, lf = batched_pair()
    with tempfile.TemporaryDirectory() as td:
        def write(name, text):
            with open(os.path.join(td, name), "w") as f:
                f.write(text)
        write("examine_lane2d.json", json.dumps(
            {"buffers": [{"hex": bufs[0].hex()}]}))
        write("lane2d_frames.json", json.dumps(lf))
        # Symlink input refuses.
        os.symlink(os.path.join(td, "lane2d_frames.json"),
                   os.path.join(td, "link.json"))
        os.rename(os.path.join(td, "examine_lane2d.json"),
                  os.path.join(td, "real.json"))
        os.symlink(os.path.join(td, "real.json"),
                   os.path.join(td, "examine_lane2d.json"))
        raises(lambda: lane.load_inputs(td))
        os.unlink(os.path.join(td, "examine_lane2d.json"))
        os.rename(os.path.join(td, "real.json"),
                  os.path.join(td, "examine_lane2d.json"))
        # FIFO input refuses instead of blocking.
        os.unlink(os.path.join(td, "lane2d_frames.json"))
        os.mkfifo(os.path.join(td, "lane2d_frames.json"))
        raises(lambda: lane.load_inputs(td), "regular file")
    # Buffer-count cap in analyze (monkeypatched small).
    old = lane.MAX_BUFFERS
    lane.MAX_BUFFERS = 1
    try:
        _l, clean, _w = lane.analyze(bufs + bufs, lf)
        check(not clean, "buffer cap refuses")
    finally:
        lane.MAX_BUFFERS = old
    # Anomaly hex is truncated, not megabytes per line.
    big = msg(4, 1, body=b"x" * 5000) + b"\x00" * 10
    bufs2 = [frame(1, 10, big)]
    lines, clean, _w = lane.analyze(bufs2, [entry(1, 10, big)])
    check(not clean, "anomaly capture not clean")
    check(all(len(line) < 400 for line in lines),
          "anomaly lines bounded")
    # Broken pipe is a clean nonzero exit, not a traceback.
    class Broken(io.StringIO):
        def write(self, _s):
            raise BrokenPipeError("closed")
    with tempfile.TemporaryDirectory() as td:
        with open(os.path.join(td, "examine_lane2d.json"),
                  "w") as f:
            json.dump({"buffers": [{"hex": bufs[0].hex()}]}, f)
        with open(os.path.join(td, "lane2d_frames.json"),
                  "w") as f:
            json.dump(lf, f)
        with contextlib.redirect_stdout(Broken()):
            rc = lane.main([], tap=td)
        check(rc == 1, "broken pipe exits 1")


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
    print("%d/%d passed, %d checks"
          % (len(tests) - failed, len(tests), CHECKS[0]))
    sys.exit(1 if failed else 0)
