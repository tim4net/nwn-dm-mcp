#!/usr/bin/env python3
"""Regression tests for #370 (anomaly_pairing + discord_triage).

Run: python3 tests/test_anomaly_discord_370_residual.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "rig"))

import anomaly_pairing as ap  # noqa: E402
import discord_triage as dt  # noqa: E402


def frame(ftype, payload, fid=1, magic=0x4D, lenf=None):
    hdr = bytearray(12)
    hdr[0] = magic
    hdr[3:5] = fid.to_bytes(2, "big")
    hdr[7] = ftype
    hdr[10:12] = (len(payload) if lenf is None else lenf).to_bytes(2, "big")
    return bytes(hdr) + payload


def test_desynced_second_frame_not_minted():
    good = frame(10, bytes([80, 2, 12]), fid=1)
    bad = frame(10, bytes([80, 18, 3]), fid=2, magic=0x00)
    frames, report = ap.split_frames(good + bad)
    assert len(frames) == 1, frames
    assert report["dropped_bytes"] == len(bad), report
    assert report["reasons"].get("bad_magic") == 1, report


def test_non_magic_and_empty_are_named_not_silent():
    frames, report = ap.split_frames(b"\x01\x02\x03")
    assert frames == []
    assert report["dropped_bytes"] == 3, report
    frames, report = ap.split_frames(b"")
    assert frames == [] and report["empty"] is True, report


def test_truncated_and_trailing_counted():
    trunc = frame(10, b"\x50\x02", lenf=99)
    frames, report = ap.split_frames(trunc)
    assert frames == [], frames
    assert report["reasons"].get("truncated") == 1, report
    assert report["dropped_bytes"] == len(trunc), report
    good = frame(10, bytes([80, 2, 5]))
    frames, report = ap.split_frames(good + b"\x4d\x00\x01")
    assert len(frames) == 1
    assert report["reasons"].get("dropped_tail") == 1, report
    assert report["dropped_bytes"] == 3, report


def test_rest_consuming_capped_and_noted():
    # lenf=0 control/compressed frame runs to end, capped at 948
    # like session.py, so a following frame is not swallowed.
    payload = b"\xaa" * 948
    first = frame(0x0F, payload, lenf=0)
    second = frame(10, bytes([80, 2, 12]), fid=9)
    frames, report = ap.split_frames(first + second)
    assert len(frames) == 2, [f["ftype"] for f in frames]
    assert report["rest_consuming_frames"] == 1, report


def test_census_denominators_and_predecessor_binding():
    non_game = frame(0x10, bytes([80, 2, 12]), fid=1)
    target = frame(10, bytes([80, 2, 12]), fid=2)
    start_target = frame(10, bytes([80, 18, 3]), fid=3)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        stats = ap.census_datagrams(
            [non_game + target, start_target, b"", b"\x01\x02"],
            "lane2d")
    text = out.getvalue()
    assert stats["datagrams"] == 4, stats
    assert stats["frames"] == 3, stats
    assert stats["ftype10_frames"] == 2, stats
    assert stats["empty_datagrams"] == 1, stats
    assert stats["dropped_bytes"] == 2, stats
    assert "datagrams: 4" in text and "frames: 3" in text, text
    pairs = stats["pairings"]
    assert pairs[((80, 2, 12), ("non-game", 0x10, (80, 2, 12)))] == 1, pairs
    assert pairs[((80, 18, 3), ("datagram-start",))] == 1, pairs


def test_schema_refusals_named():
    with tempfile.TemporaryDirectory() as td:
        bad = os.path.join(td, "x.json")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump({"buffers": [{"hex": "zz"}]}, f)
        try:
            ap.load_datagrams(bad, "buffers", "hex")
        except ValueError as e:
            assert "buffers[0].hex" in str(e), e
        else:
            raise AssertionError("bad hex accepted")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump([1, 2], f)
        try:
            ap.load_datagrams(bad, "buffers", "hex")
        except ValueError as e:
            assert "top level" in str(e), e
        else:
            raise AssertionError("non-dict top level accepted")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("{not json")
        try:
            ap.load_datagrams(bad, "buffers", "hex")
        except ValueError as e:
            assert "invalid JSON" in str(e), e
        else:
            raise AssertionError("bad JSON accepted")
    try:
        ap.validate_tapwork("  ")
    except ValueError as e:
        assert "TAPWORK" in str(e), e
    else:
        raise AssertionError("blank TAPWORK accepted")


def test_main_comparable_and_nonzero_when_nothing_parsed():
    with tempfile.TemporaryDirectory() as td:
        good = frame(10, bytes([80, 2, 12])).hex()
        with open(os.path.join(td, "examine_lane2d.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"buffers": [{"hex": good}, {"hex": ""},
                                   {"hex": "0102"}]}, f)
        with open(os.path.join(td, "verify2f.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"recs": [{"in": good}, {"in": ""},
                                {"in": "0102"}]}, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ap.main(tapwork=td)
        assert rc == 0, out.getvalue()
        assert out.getvalue().count("datagrams: 3") == 2, out.getvalue()
        # nothing parsed at all -> nonzero
        with open(os.path.join(td, "examine_lane2d.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"buffers": [{"hex": ""}]}, f)
        with open(os.path.join(td, "verify2f.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"recs": [{"in": "0102"}]}, f)
        with contextlib.redirect_stdout(io.StringIO()):
            assert ap.main(tapwork=td) != 0


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(r if isinstance(r, str) else json.dumps(r))
            f.write("\n")


def ev(mid, ts, content="hi", user="alice"):
    return {"id": mid, "timestamp": ts, "channel_id": "42",
            "author": {"username": user}, "content": content}


def run_triage(td, argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = dt.main(argv, base_dir=td, names=["a", "b"])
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
        assert rc == 0, (rc, out, err)
        lines = [ln for ln in out.splitlines() if " :: " in ln]
        assert [ln.split("id=")[1].split(" ")[0]
                for ln in lines] == ["1", "2", "3"], lines
        assert "\x1b" not in out and "\r" not in out, repr(out)
        assert "rewritten" in out and "next" in out, out
        assert "[truncated" in out, out
        assert "skipped_malformed=1" in out, out
        assert "skipped_invalid=2" in out, out
        assert "duplicates=1" in out, out
        assert "files_failed=0" in out, out


def test_triage_bad_since_extra_argv_missing_file():
    with tempfile.TemporaryDirectory() as td:
        write_jsonl(os.path.join(td, "a.jsonl"),
                    [ev("1", "2026-12-07T05:00:00+00:00")])
        rc, out, err = run_triage(td, ["not-a-time"])
        assert rc == 2 and "since" in err, (rc, err)
        rc, out, err = run_triage(
            td, ["2026-12-07T04:00:00+00:00", "extra"])
        assert rc == 2 and "extra" in err, (rc, err)
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00"])
        assert rc == 2 and "timezone" in err, (rc, err)
        # b.jsonl missing -> partial sweep exits nonzero, a still read
        rc, out, err = run_triage(td, ["2026-12-07T04:00:00+00:00"])
        assert rc == 1, (rc, out, err)
        assert "id=1" in out, out
        assert "files_failed=1" in out, out


def test_triage_since_compares_instants_not_spelling():
    with tempfile.TemporaryDirectory() as td:
        write_jsonl(os.path.join(td, "a.jsonl"), [
            ev("1", "2026-12-07T08:00:00+02:00"),  # 06:00Z
            ev("2", "2026-12-07T05:30:00+00:00"),
        ])
        write_jsonl(os.path.join(td, "b.jsonl"), [])
        rc, out, err = run_triage(td, ["2026-12-07T05:45:00+00:00"])
        assert rc == 0, (rc, out, err)
        assert "id=1" in out and "id=2" not in out, out


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_")]
    for name, fn in tests:
        fn()
        print("PASS", name)
    print(len(tests), "tests passed")
