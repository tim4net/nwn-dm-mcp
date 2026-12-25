#!/usr/bin/env python3
"""Regression tests for #370 (anomaly_pairing + discord_triage).

Audit-hardened (#637): every verdict goes through counted
check()/check_eq() helpers raising AssertionError, so the
verdict survives python3 -O (the old file had 46 bare asserts
and printed PASS with zero shapes evaluated under -O). An AST
self-check pins zero bare asserts, a negative control proves
check() can fail, and the runner pins the exact test count
and exact check count, identical plain and -O.

Matrix completion per #637 classes 2-9: full frames/report/
stats/stdout pins per leg, rest-consuming cap boundary matrix
947/948/949 x {0x0F, 0x08, masked 0x4F/0x48}, one leg per
census predecessor branch, per-branch schema/invalid/sanitize
matrices, exact rc/stderr pins, literal defaults pins.

Run: python3 tests/test_anomaly_discord_370_residual.py
"""
import ast
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "rig"))

import anomaly_pairing as ap  # noqa: E402
import discord_triage as dt  # noqa: E402

CHECKS = [0]
EXPECTED_TESTS = 17
EXPECTED_CHECKS = 179


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (label, got, want))


def expect_value_error(fn, want_msg, label):
    CHECKS[0] += 1
    try:
        fn()
    except ValueError as e:
        if str(e) != want_msg:
            raise AssertionError(
                "%s: got %r want %r" % (label, str(e), want_msg))
    else:
        raise AssertionError(label + ": no ValueError raised")


def frame(ftype, payload, fid=1, magic=0x4D, lenf=None):
    hdr = bytearray(12)
    hdr[0] = magic
    hdr[3:5] = fid.to_bytes(2, "big")
    hdr[7] = ftype
    hdr[10:12] = (len(payload) if lenf is None else lenf).to_bytes(
        2, "big")
    return bytes(hdr) + payload


def rep(dropped=0, reasons=None, rest=0, empty=False):
    return {"dropped_bytes": dropped, "reasons": reasons or {},
            "rest_consuming_frames": rest, "empty": empty}


def test_counted_checks_survive_dash_o():
    # negative control: check() itself must be able to fail
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError as e:
        check_eq(str(e), "negative control", "neg control msg")
    else:
        raise AssertionError("check(False) did not raise")
    check_eq(CHECKS[0], before + 2, "neg control counted")
    # AST self-check: zero bare asserts in this file
    with open(os.path.realpath(__file__), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    # literal defaults pins (#637 class 8 + cap/targets)
    check_eq(ap.REST_CAP, 948, "REST_CAP literal")
    check_eq(ap.TARGETS, {(80, 2, 5), (80, 2, 12), (80, 18, 3)},
             "TARGETS literal")
    check_eq(dt.NAMES,
             ["saskia", "glimmer", "tharivol", "eltharion"],
             "NAMES literal")
    check_eq(dt.DEFAULT_SINCE, "2026-12-07T06:58:00+00:00",
             "DEFAULT_SINCE literal")
    check_eq(dt.CONTENT_LIMIT, 500, "CONTENT_LIMIT literal")


def test_desynced_second_frame_not_minted():
    good = frame(10, bytes([80, 2, 12]), fid=1)
    bad = frame(10, bytes([80, 18, 3]), fid=2, magic=0x00)
    frames, report = ap.split_frames(good + bad)
    check_eq(frames, [{"fid": 1, "ftype": 10,
                       "payload": bytes([80, 2, 12])}],
             "desynced frames full pin")
    check_eq(report, rep(dropped=len(bad),
                         reasons={"bad_magic": 1}),
             "desynced report full pin")


def test_split_frames_branch_matrix():
    # empty
    frames, report = ap.split_frames(b"")
    check_eq(frames, [], "empty frames")
    check_eq(report, rep(empty=True), "empty report")
    # 3-byte remainder is dropped_tail, NOT bad_magic
    frames, report = ap.split_frames(b"\x01\x02\x03")
    check_eq(frames, [], "tail frames")
    check_eq(report, rep(dropped=3, reasons={"dropped_tail": 1}),
             "tail report names dropped_tail")
    # bad magic at first frame, full header length
    bad = frame(10, bytes([80, 2, 12]), fid=7, magic=0x00)
    frames, report = ap.split_frames(bad)
    check_eq(frames, [], "bad magic first frames")
    check_eq(report, rep(dropped=len(bad),
                         reasons={"bad_magic": 1}),
             "bad magic first report")
    # all-zero 7-byte magic alternative is accepted
    zero = bytearray(frame(10, bytes([80, 2, 5]), fid=3))
    zero[0:7] = b"\x00" * 7
    frames, report = ap.split_frames(bytes(zero))
    check_eq(frames, [{"fid": 0, "ftype": 10,
                       "payload": bytes([80, 2, 5])}],
             "zero magic frames (fid zeroed by magic bytes)")
    check_eq(report, rep(), "zero magic report")
    # non-bytes input refused by name, per type
    for value, tname in (("abc", "str"), (123, "int"),
                         (None, "NoneType"), ([1], "list")):
        expect_value_error(
            lambda v=value: ap.split_frames(v),
            "datagram must be bytes, got " + tname,
            "non-bytes " + tname)
    # bytearray accepted, identical result to bytes
    good = frame(10, bytes([80, 2, 12]), fid=5)
    check_eq(ap.split_frames(bytearray(good)),
             ap.split_frames(good), "bytearray equals bytes")
    # truncated: declared length beyond buffer
    trunc = frame(10, b"\x50\x02", lenf=99)
    frames, report = ap.split_frames(trunc)
    check_eq(frames, [], "truncated frames")
    check_eq(report, rep(dropped=len(trunc),
                         reasons={"truncated": 1}),
             "truncated report")
    # trailing partial header after a good frame
    frames, report = ap.split_frames(good + b"\x4d\x00\x01")
    check_eq(frames, [{"fid": 5, "ftype": 10,
                       "payload": bytes([80, 2, 12])}],
             "trailing frames")
    check_eq(report, rep(dropped=3, reasons={"dropped_tail": 1}),
             "trailing report")
    # header bytes 1,2,5,6,8,9 are not validated (pinned)
    varied = bytearray(frame(10, bytes([80, 2, 12]), fid=9))
    for i in (1, 2, 5, 6, 8, 9):
        varied[i] = 0xA0 + i
    frames, report = ap.split_frames(bytes(varied))
    check_eq(frames, [{"fid": 9, "ftype": 10,
                       "payload": bytes([80, 2, 12])}],
             "header variation frames")
    check_eq(report, rep(), "header variation report")
    # zero-length non-rest frame: plen 0, next frame parses
    frames, report = ap.split_frames(
        frame(10, b"", fid=1) + frame(10, bytes([80, 2, 5]),
                                      fid=2))
    check_eq(frames,
             [{"fid": 1, "ftype": 10, "payload": b""},
              {"fid": 2, "ftype": 10,
               "payload": bytes([80, 2, 5])}],
             "zero-len non-rest frames")
    check_eq(report, rep(), "zero-len non-rest report")
    # rest ftype with nonzero lenf is a normal frame
    frames, report = ap.split_frames(
        frame(0x0F, b"\x01\x02\x03", fid=4)
        + frame(10, bytes([80, 2, 5]), fid=6))
    check_eq([f["ftype"] for f in frames], [0x0F, 10],
             "rest ftype nonzero lenf ftypes")
    check_eq(report, rep(), "rest ftype nonzero lenf report")


def test_rest_consuming_cap_boundary_matrix():
    second = frame(10, bytes([80, 2, 12]), fid=9)
    for ftype in (0x0F, 0x08, 0x4F, 0x48):
        tag = "ftype %#04x" % ftype
        # 948 exactly: cap consumes payload, second frame clean
        payload = b"\xaa" * 948
        frames, report = ap.split_frames(
            frame(ftype, payload, fid=1, lenf=0) + second)
        check_eq(frames,
                 [{"fid": 1, "ftype": ftype, "payload": payload},
                  {"fid": 9, "ftype": 10,
                   "payload": bytes([80, 2, 12])}],
                 tag + " 948 frames")
        check_eq(report, rep(rest=1), tag + " 948 report")
        # 947: cap eats 1 byte of second header, rest desyncs
        payload = b"\xaa" * 947
        frames, report = ap.split_frames(
            frame(ftype, payload, fid=1, lenf=0) + second)
        check_eq(frames,
                 [{"fid": 1, "ftype": ftype,
                   "payload": payload + second[:1]}],
                 tag + " 947 frames")
        check_eq(report,
                 rep(dropped=len(second) - 1,
                     reasons={"bad_magic": 1}, rest=1),
                 tag + " 947 report")
        # 949: cap stops 1 byte short, remainder desyncs
        payload = b"\xaa" * 949
        frames, report = ap.split_frames(
            frame(ftype, payload, fid=1, lenf=0) + second)
        check_eq(frames,
                 [{"fid": 1, "ftype": ftype,
                   "payload": b"\xaa" * 948}],
                 tag + " 949 frames")
        check_eq(report,
                 rep(dropped=1 + len(second),
                     reasons={"bad_magic": 1}, rest=1),
                 tag + " 949 report")
    # under cap: following frame legitimately swallowed whole
    first = frame(0x0F, b"\xaa" * 5, fid=1, lenf=0)
    frames, report = ap.split_frames(first + second)
    check_eq(frames,
             [{"fid": 1, "ftype": 0x0F,
               "payload": b"\xaa" * 5 + second}],
             "under-cap swallow frames")
    check_eq(report, rep(rest=1), "under-cap swallow report")
    # rest frame alone at buffer end, no following frame
    frames, report = ap.split_frames(
        frame(0x08, b"\xbb" * 20, fid=2, lenf=0))
    check_eq(frames, [{"fid": 2, "ftype": 0x08,
                       "payload": b"\xbb" * 20}],
             "rest alone frames")
    check_eq(report, rep(rest=1), "rest alone report")


def test_census_denominators_and_predecessor_binding():
    non_game = frame(0x10, bytes([80, 2, 12]), fid=1)
    target = frame(10, bytes([80, 2, 12]), fid=2)
    start_target = frame(10, bytes([80, 18, 3]), fid=3)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        stats = ap.census_datagrams(
            [non_game + target, start_target, b"", b"\x01\x02"],
            "lane2d")
    check_eq(stats, {
        "datagrams": 4, "frames": 3, "ftype10_frames": 2,
        "empty_datagrams": 1, "dropped_bytes": 2,
        "dropped_reasons": {"dropped_tail": 1},
        "rest_consuming_frames": 0,
        "totals": {(80, 2, 12): 1, (80, 18, 3): 1},
        "pairings": {
            ((80, 2, 12), ("non-game", 0x10, (80, 2, 12))): 1,
            ((80, 18, 3), ("datagram-start",)): 1,
        }}, "census stats full pin")
    check_eq(out.getvalue(),
             "lane2d datagrams: 4 frames: 3 ftype10 frames: 2 "
             "empty datagrams: 1 dropped bytes: 2 "
             "dropped reasons: {'dropped_tail': 1} "
             "rest-consuming frames: 0\n"
             "lane2d totals: {(80, 2, 12): 1, (80, 18, 3): 1}\n"
             "lane2d pairings: {((80, 2, 12), ('non-game', 16, "
             "(80, 2, 12))): 1, ((80, 18, 3), "
             "('datagram-start',)): 1}\n",
             "census printed text full pin")


def test_census_ftype10_predecessor_and_totals_filter():
    # ftype10 predecessor branch; (80,2,5) target; non-target
    # ftype10 counted in frames but filtered from totals;
    # short payload kind; rest-consuming counted in census.
    dgram = (frame(10, bytes([80, 2, 12]), fid=1)
             + frame(10, bytes([80, 2, 5]), fid=2)
             + frame(10, bytes([1, 2, 3]), fid=3)
             + frame(10, b"\x50", fid=4))
    rest = frame(0x0F, b"\xaa" * 4, fid=5, lenf=0)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        stats = ap.census_datagrams([dgram, rest], "verify2f")
    check_eq(stats, {
        "datagrams": 2, "frames": 5, "ftype10_frames": 4,
        "empty_datagrams": 0, "dropped_bytes": 0,
        "dropped_reasons": {}, "rest_consuming_frames": 1,
        "totals": {(80, 2, 12): 1, (80, 2, 5): 1},
        "pairings": {
            ((80, 2, 12), ("datagram-start",)): 1,
            ((80, 2, 5), ("ftype10", (80, 2, 12))): 1,
        }}, "census ftype10-pred stats full pin")
    check("verify2f totals: {(80, 2, 12): 1, (80, 2, 5): 1}\n"
          in out.getvalue(), "census totals line")
    # kind() short payloads, each length
    check_eq(ap.kind(b""), ("short", 0), "kind empty")
    check_eq(ap.kind(b"\x50"), ("short", 1), "kind 1")
    check_eq(ap.kind(b"\x50\x02"), ("short", 2), "kind 2")
    check_eq(ap.kind(bytes([80, 2, 5, 99])), (80, 2, 5),
             "kind ignores tail")
    # empty census: denominators all zero, still printed
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        stats = ap.census_datagrams([], "none")
    check_eq(stats["datagrams"], 0, "empty census datagrams")
    check_eq(stats["totals"], {}, "empty census totals")
    check_eq(out.getvalue().splitlines()[0],
             "none datagrams: 0 frames: 0 ftype10 frames: 0 "
             "empty datagrams: 0 dropped bytes: 0 "
             "dropped reasons: {} rest-consuming frames: 0",
             "empty census line")


def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def test_load_datagrams_schema_matrix():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "x.json")
        # missing file: OSError branch, named
        try:
            ap.load_datagrams(p, "buffers", "hex")
        except ValueError as e:
            check(str(e).startswith("cannot read " + p + ": "),
                  "missing file msg prefix: " + str(e))
        else:
            raise AssertionError("missing file accepted")
        # non-UTF8 file
        with open(p, "wb") as f:
            f.write(b"\xff\xfe{}")
        try:
            ap.load_datagrams(p, "buffers", "hex")
        except ValueError as e:
            check(str(e).startswith("invalid JSON in " + p + ": "),
                  "non-utf8 msg prefix: " + str(e))
        else:
            raise AssertionError("non-utf8 accepted")
        # invalid JSON
        _write(p, "{not json")
        try:
            ap.load_datagrams(p, "buffers", "hex")
        except ValueError as e:
            check(str(e).startswith("invalid JSON in " + p + ": "),
                  "invalid json msg prefix: " + str(e))
        else:
            raise AssertionError("bad JSON accepted")
        # non-dict top level, exact message
        _write(p, "[1, 2]")
        expect_value_error(
            lambda: ap.load_datagrams(p, "buffers", "hex"),
            "%s top level must be an object, got list" % p,
            "non-dict top")
        # missing list_key and non-list list_key
        _write(p, "{}")
        expect_value_error(
            lambda: ap.load_datagrams(p, "buffers", "hex"),
            "%s buffers must be a list, got NoneType" % p,
            "missing list_key")
        _write(p, json.dumps({"buffers": {"hex": "00"}}))
        expect_value_error(
            lambda: ap.load_datagrams(p, "buffers", "hex"),
            "%s buffers must be a list, got dict" % p,
            "non-list list_key")
        # non-dict record at index 1
        _write(p, json.dumps({"buffers": [{"hex": "00"}, 5]}))
        expect_value_error(
            lambda: ap.load_datagrams(p, "buffers", "hex"),
            "%s buffers[1] must be an object, got int" % p,
            "non-dict record")
        # non-string hex value and missing hex key
        _write(p, json.dumps({"buffers": [{"hex": 12}]}))
        expect_value_error(
            lambda: ap.load_datagrams(p, "buffers", "hex"),
            "%s buffers[0].hex must be a hex string, got int" % p,
            "non-string hex")
        _write(p, json.dumps({"buffers": [{}]}))
        expect_value_error(
            lambda: ap.load_datagrams(p, "buffers", "hex"),
            "%s buffers[0].hex must be a hex string, "
            "got NoneType" % p, "missing hex key")
        # bad hex at index > 0, odd-length hex: named with index
        _write(p, json.dumps(
            {"buffers": [{"hex": "00"}, {"hex": "zz"}]}))
        try:
            ap.load_datagrams(p, "buffers", "hex")
        except ValueError as e:
            check(str(e).startswith(
                "%s buffers[1].hex is not valid hex: " % p),
                "bad hex idx1 msg: " + str(e))
        else:
            raise AssertionError("bad hex idx1 accepted")
        _write(p, json.dumps({"buffers": [{"hex": "abc"}]}))
        try:
            ap.load_datagrams(p, "buffers", "hex")
        except ValueError as e:
            check(str(e).startswith(
                "%s buffers[0].hex is not valid hex: " % p),
                "odd hex msg: " + str(e))
        else:
            raise AssertionError("odd hex accepted")
        # whitespace and uppercase hex accepted; empty list ok
        _write(p, json.dumps(
            {"buffers": [{"hex": "4D 00"}, {"hex": ""}]}))
        check_eq(ap.load_datagrams(p, "buffers", "hex"),
                 [b"\x4d\x00", b""], "ws/upper hex accepted")
        _write(p, json.dumps({"buffers": []}))
        check_eq(ap.load_datagrams(p, "buffers", "hex"), [],
                 "empty list accepted")


def test_validate_tapwork_matrix():
    check_eq(ap.validate_tapwork("/some/dir"), "/some/dir",
             "valid tapwork identity")
    for value in ("", "  ", None, 42, ["/x"]):
        expect_value_error(
            lambda v=value: ap.validate_tapwork(v),
            "TAPWORK must be a non-empty directory path, "
            "got %r" % (value,),
            "tapwork refuse %r" % (value,))


def _capture_files(td, lane_rows, verify_rows):
    with open(os.path.join(td, "examine_lane2d.json"), "w",
              encoding="utf-8") as f:
        json.dump({"buffers": [{"hex": h} for h in lane_rows]}, f)
    with open(os.path.join(td, "verify2f.json"), "w",
              encoding="utf-8") as f:
        json.dump({"recs": [{"in": h} for h in verify_rows]}, f)


def test_main_comparable_and_nonzero_when_nothing_parsed():
    good = frame(10, bytes([80, 2, 12])).hex()
    with tempfile.TemporaryDirectory() as td:
        _capture_files(td, [good, "", "0102"],
                       [good, "", "0102"])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = ap.main(tapwork=td)
        check_eq(rc, 0, "main comparable rc")
        check_eq(err.getvalue(), "", "main comparable stderr")
        # per-capture stats equality, not just equal counts
        with contextlib.redirect_stdout(io.StringIO()):
            s1 = ap.census_datagrams(
                ap.load_datagrams(
                    os.path.join(td, "examine_lane2d.json"),
                    "buffers", "hex"), "lane2d")
            s2 = ap.census_datagrams(
                ap.load_datagrams(
                    os.path.join(td, "verify2f.json"),
                    "recs", "in"), "verify2f")
        check_eq(s1, s2, "per-capture stats identical")
        check_eq(out.getvalue().count("datagrams: 3"), 2,
                 "both denominators printed")
        # one capture zero frames, other nonzero: rc 0
        _capture_files(td, [""], [good])
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            check_eq(ap.main(tapwork=td), 0,
                     "one-zero one-nonzero rc")
        # nothing parsed: rc exactly 1, stderr pinned
        _capture_files(td, [""], ["0102"])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = ap.main(tapwork=td)
        check_eq(rc, 1, "nothing parsed rc exactly 1")
        check_eq(err.getvalue(),
                 "NO FRAMES PARSED in either capture\n",
                 "nothing parsed stderr")


def test_main_refusal_and_env_default():
    with tempfile.TemporaryDirectory() as td:
        # missing capture files: rc 2, REFUSED stderr named
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = ap.main(tapwork=td)
        check_eq(rc, 2, "main refusal rc")
        check_eq(out.getvalue(), "", "main refusal stdout empty")
        check(err.getvalue().startswith(
            "REFUSED: cannot read "
            + os.path.join(td, "examine_lane2d.json") + ": "),
            "main refusal stderr: " + err.getvalue())
        # blank tapwork refused before any file read
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = ap.main(tapwork="  ")
        check_eq(rc, 2, "blank tapwork rc")
        check_eq(err.getvalue(),
                 "REFUSED: TAPWORK must be a non-empty "
                 "directory path, got '  '\n",
                 "blank tapwork stderr")
        # TAPWORK env default leg
        good = frame(10, bytes([80, 2, 12])).hex()
        _capture_files(td, [good], [good])
        old = os.environ.get("TAPWORK")
        os.environ["TAPWORK"] = td
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                check_eq(ap.main(), 0, "TAPWORK env default rc")
        finally:
            if old is None:
                del os.environ["TAPWORK"]
            else:
                os.environ["TAPWORK"] = old


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(r if isinstance(r, str) else json.dumps(r))
            f.write("\n")


def ev(mid, ts, content="hi", user="alice", channel="42"):
    return {"id": mid, "timestamp": ts, "channel_id": channel,
            "author": {"username": user}, "content": content}


def run_triage(td, argv, names=("a", "b")):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = dt.main(argv, base_dir=td, names=list(names))
    return rc, out.getvalue(), err.getvalue()


def test_triage_counts_dedup_sort_sanitize():
    with tempfile.TemporaryDirectory() as td:
        write_jsonl(os.path.join(td, "a.jsonl"), [
            ev("2", "2026-12-07T08:00:00+02:00",
               "later\x1b[2K\rrewritten\nnext"),
            "{malformed",
            ev("1", "2026-12-07T05:00:00+00:00", "early"),
            {"id": "x", "timestamp": 5, "author": "nope",
             "content": 7},
            "[1,2]",
        ])
        write_jsonl(os.path.join(td, "b.jsonl"), [
            ev("1", "2026-12-07T05:00:00+00:00", "early dup"),
            ev("3", "2026-12-07T07:00:00Z", "x" * 600),
        ])
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check_eq(rc, 0, "triage rc")
        check_eq(err, "", "triage stderr empty")
        check_eq(out,
                 "2026-12-07T05:00:00+00:00 alice ch=42 id=1 "
                 ":: early\n"
                 "2026-12-07T06:00:00+00:00 alice ch=42 id=2 "
                 ":: later | rewritten | next\n"
                 "2026-12-07T07:00:00+00:00 alice ch=42 id=3 "
                 ":: " + "x" * 500
                 + "...[truncated 100 chars]\n"
                 "summary: printed=3 skipped_malformed=1 "
                 "skipped_invalid=2 duplicates=1 "
                 "files_failed=0\n",
                 "triage stdout full pin (dedup first-wins: "
                 "early, not early dup)")


def test_triage_dedup_filter_order_and_tie_break():
    with tempfile.TemporaryDirectory() as td:
        # since filter runs BEFORE dedup: first copy before
        # since, second after -> printed, not a duplicate.
        write_jsonl(os.path.join(td, "a.jsonl"), [
            ev("1", "2026-12-07T03:00:00+00:00", "before"),
            ev("1", "2026-12-07T05:00:00+00:00", "after"),
        ])
        write_jsonl(os.path.join(td, "b.jsonl"), [])
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check_eq(rc, 0, "filter-order rc")
        check_eq(out,
                 "2026-12-07T05:00:00+00:00 alice ch=42 id=1 "
                 ":: after\n"
                 "summary: printed=1 skipped_malformed=0 "
                 "skipped_invalid=0 duplicates=0 "
                 "files_failed=0\n",
                 "since-before-dedup stdout")
        # equal instants: lexicographic string-id tie-break,
        # so "10" sorts before "2" (pinned current behavior)
        write_jsonl(os.path.join(td, "a.jsonl"), [
            ev("2", "2026-12-07T05:00:00+00:00", "two"),
            ev("10", "2026-12-07T05:00:00+00:00", "ten"),
        ])
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check_eq([ln.split("id=")[1].split(" ")[0]
                  for ln in out.splitlines() if " :: " in ln],
                 ["10", "2"], "equal-instant tie lexicographic")
        # blank lines skipped uncounted
        write_jsonl(os.path.join(td, "a.jsonl"),
                    ["", "   ",
                     ev("1", "2026-12-07T05:00:00+00:00")])
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check("summary: printed=1 skipped_malformed=0 "
              "skipped_invalid=0 duplicates=0 files_failed=0\n"
              in out, "blank lines uncounted: " + out)


def test_sanitize_and_truncate_matrix():
    s = dt.sanitize
    check_eq(s("a\x1b[2Kb"), "ab", "sanitize CSI")
    check_eq(s("a\x1b[1;31mred\x1b[0mb"), "aredb",
             "sanitize SGR pair")
    check_eq(s("a\x1b]8;;http://x\x07link\x1b]8;;\x07b"),
             "alinkb", "sanitize OSC hyperlink BEL")
    check_eq(s("a\x1b]0;title\x1b\\b"), "ab",
             "sanitize OSC ST")
    check_eq(s("a\x1bMb"), "ab", "sanitize single-char ESC")
    check_eq(s("a" + "".join(chr(c) for c in range(0x00, 0x09))
               + "b"), "ab", "sanitize C0 low range")
    check_eq(s("a\x0b\x0c\x0e\x1fb"), "ab",
             "sanitize VT FF SO US")
    check_eq(s("a\x7f\x80\x9fb"), "ab", "sanitize DEL C1")
    check_eq(s("a\tb"), "a b", "sanitize tab to space")
    check_eq(s("a\r\nb\nc\rd"), "a | b | c | d",
             "sanitize newlines")
    check_eq(s("plain text 123"), "plain text 123",
             "sanitize passthrough")
    # truncate boundary 500/501, exact marker, multibyte
    check_eq(dt.truncate("x" * 500), "x" * 500,
             "truncate at limit unchanged")
    check_eq(dt.truncate("x" * 501),
             "x" * 500 + "...[truncated 1 chars]",
             "truncate 501 exact marker")
    check_eq(dt.truncate("é" * 501),
             "é" * 500 + "...[truncated 1 chars]",
             "truncate multibyte by chars")
    check_eq(dt.truncate("short", limit=3),
             "sho...[truncated 2 chars]", "truncate custom")
    # sanitize applies to author and channel too (untrusted)
    with tempfile.TemporaryDirectory() as td:
        write_jsonl(os.path.join(td, "a.jsonl"), [
            ev("1", "2026-12-07T05:00:00+00:00", "hi",
               user="al\x1b[2Kice\rx", channel="4\x072"),
        ])
        write_jsonl(os.path.join(td, "b.jsonl"), [])
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check_eq(rc, 0, "author/channel sanitize rc")
        check_eq(out.splitlines()[0],
                 "2026-12-07T05:00:00+00:00 alice | x ch=42 "
                 "id=1 :: hi",
                 "author/channel sanitized line")


def test_valid_event_branch_matrix():
    base = ev("1", "2026-12-07T05:00:00+00:00")
    ok_cases = [
        ("int id/channel", dict(base, id=7, channel_id=42)),
        ("empty username/content",
         ev("1", "2026-12-07T05:00:00+00:00", "", user="")),
        ("lowercase z", ev("1", "2026-12-07T05:00:00z")),
    ]
    for label, event in ok_cases:
        check(dt._valid_event(event) is not None,
              "valid accepted: " + label)
    instant, record = dt._valid_event(
        dict(base, id=7, channel_id=42))
    check_eq(record, {"id": "7", "channel": "42",
                      "author": "alice", "content": "hi"},
             "int id/channel record pin")
    bad_cases = [
        ("non-dict", [1, 2]),
        ("bool id", dict(base, id=True)),
        ("bool channel", dict(base, channel_id=False)),
        ("missing channel",
         {k: v for k, v in base.items() if k != "channel_id"}),
        ("missing id",
         {k: v for k, v in base.items() if k != "id"}),
        ("float id", dict(base, id=1.5)),
        ("naive timestamp",
         ev("1", "2026-12-07T05:00:00")),
        ("timestamp int", dict(base, timestamp=5)),
        ("timestamp garbage", ev("1", "not-a-time")),
        ("author string", dict(base, author="nope")),
        ("author missing username", dict(base, author={})),
        ("username int", dict(base, author={"username": 3})),
        ("content int", dict(base, content=7)),
        ("content missing",
         {k: v for k, v in base.items() if k != "content"}),
    ]
    for label, event in bad_cases:
        check_eq(dt._valid_event(event), None,
                 "invalid refused: " + label)
    # each invalid branch counted separately through main
    with tempfile.TemporaryDirectory() as td:
        write_jsonl(os.path.join(td, "a.jsonl"),
                    [c for _, c in bad_cases if isinstance(c, dict)]
                    + ["[1,2]"])
        write_jsonl(os.path.join(td, "b.jsonl"), [])
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check_eq(rc, 0, "invalid matrix rc")
        check_eq(out,
                 "summary: printed=0 skipped_malformed=0 "
                 "skipped_invalid=%d duplicates=0 "
                 "files_failed=0\n" % len(bad_cases),
                 "invalid matrix summary")


def test_triage_bad_since_extra_argv_missing_file():
    with tempfile.TemporaryDirectory() as td:
        write_jsonl(os.path.join(td, "a.jsonl"),
                    [ev("1", "2026-12-07T05:00:00+00:00")])
        rc, out, err = run_triage(td, ["not-a-time"])
        check_eq(rc, 2, "bad since rc")
        check_eq(err, "REFUSED: since is not a valid ISO "
                      "timestamp: 'not-a-time'\n",
                 "bad since stderr exact")
        rc, out, err = run_triage(td, [""])
        check_eq(rc, 2, "empty since rc")
        check_eq(err, "REFUSED: since must be an ISO timestamp "
                      "string, got ''\n", "empty since stderr")
        rc, out, err = run_triage(td, ["2026-12-07"])
        check_eq(rc, 2, "date-only since rc")
        check_eq(err, "REFUSED: since must carry a timezone "
                      "offset: '2026-12-07'\n",
                 "date-only stderr")
        rc, out, err = run_triage(
            td, ["2026-12-07T04:00:00+00:00", "extra"])
        check_eq(rc, 2, "extra argv rc")
        check_eq(err, "REFUSED: unexpected extra argument "
                      "'extra'; usage: discord_triage.py "
                      "[since-iso-timestamp]\n",
                 "extra argv stderr exact")
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00"])
        check_eq(rc, 2, "naive since rc")
        check("timezone" in err, "naive since stderr")
        # lowercase z since accepted
        write_jsonl(os.path.join(td, "b.jsonl"), [])
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00z"])
        check_eq(rc, 0, "lowercase z since rc")
        # b.jsonl missing -> partial sweep rc 1, a still read,
        # ERR stderr named
        os.remove(os.path.join(td, "b.jsonl"))
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check_eq(rc, 1, "missing file rc")
        check("id=1" in out, "missing file still prints a")
        check("files_failed=1" in out, "missing file counted")
        check(err.startswith("b ERR "), "missing ERR: " + err)
        # directory-as-file and non-UTF8 content both fail file
        os.mkdir(os.path.join(td, "b.jsonl"))
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check_eq(rc, 1, "directory-as-file rc")
        check("files_failed=1" in out, "directory counted")
        check(err.startswith("b ERR "), "directory ERR: " + err)
        os.rmdir(os.path.join(td, "b.jsonl"))
        with open(os.path.join(td, "b.jsonl"), "wb") as f:
            f.write(b"\xff\xfe\n")
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        check_eq(rc, 1, "non-utf8 file rc")
        check("files_failed=1" in out, "non-utf8 counted")
        check(err.startswith("b ERR "), "non-utf8 ERR: " + err)


def test_triage_defaults_and_env():
    with tempfile.TemporaryDirectory() as td:
        # default since + default names via env base dir
        for name in dt.NAMES:
            write_jsonl(os.path.join(td, name + ".jsonl"), [
                ev(name + "-early", "2026-12-07T06:57:59+00:00"),
                ev(name + "-at", "2026-12-07T06:58:00+00:00"),
            ])
        old = os.environ.get("DISCORD_GATEWAY_EVENTS")
        os.environ["DISCORD_GATEWAY_EVENTS"] = td
        try:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = dt.main([])
        finally:
            if old is None:
                del os.environ["DISCORD_GATEWAY_EVENTS"]
            else:
                os.environ["DISCORD_GATEWAY_EVENTS"] = old
        check_eq(rc, 0, "defaults rc")
        check_eq(out.getvalue().count(" :: "), 4,
                 "default since is inclusive boundary, "
                 "all 4 default names read")
        check("summary: printed=4 " in out.getvalue(),
              "defaults summary")
        # blank base_dir refused
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = dt.main([], base_dir="  ", names=["a"])
        check_eq(rc, 2, "blank base_dir rc")
        check_eq(err.getvalue(),
                 "REFUSED: DISCORD_GATEWAY_EVENTS must be a "
                 "non-empty directory path\n",
                 "blank base_dir stderr")


def test_triage_since_compares_instants_not_spelling():
    with tempfile.TemporaryDirectory() as td:
        write_jsonl(os.path.join(td, "a.jsonl"), [
            ev("1", "2026-12-07T08:00:00+02:00"),  # 06:00Z
            ev("2", "2026-12-07T05:30:00+00:00"),
        ])
        write_jsonl(os.path.join(td, "b.jsonl"), [])
        rc, out, err = run_triage(td, ["2026-12-07T05:45:00+00:00"])
        check_eq(rc, 0, "instant compare rc")
        check_eq(out,
                 "2026-12-07T06:00:00+00:00 alice ch=42 id=1 "
                 ":: hi\n"
                 "summary: printed=1 skipped_malformed=0 "
                 "skipped_invalid=0 duplicates=0 "
                 "files_failed=0\n",
                 "instant compare stdout full pin")
        # parse_timestamp direct pins
        expect_value_error(
            lambda: dt.parse_timestamp(None, "since"),
            "since must be an ISO timestamp string, got None",
            "parse None")
        expect_value_error(
            lambda: dt.parse_timestamp("  ", "since"),
            "since must be an ISO timestamp string, got '  '",
            "parse blank")


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    if len(tests) != EXPECTED_TESTS:
        raise AssertionError(
            "test count %d != %d" % (len(tests), EXPECTED_TESTS))
    for name, fn in tests:
        fn()
        print("PASS", name)
    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        raise AssertionError(
            "check count %d != %d"
            % (CHECKS[0], EXPECTED_CHECKS))
    print("%d tests passed (%d checks)"
          % (len(tests), CHECKS[0]))
