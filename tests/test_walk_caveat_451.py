#!/usr/bin/env python3
"""Walk-caveat census + probe hardening checks (#451).

Census behavior on synthetic corpora: producing verdict bound to
mid-frame (20,2) overhang/divergence, empty/skipped/truncated
corpus inconclusive, leg-A dedupe, fixed-index pair matching.
Probe: source gates (no credential literal, exit codes, seed
restore coverage, identity-bound oid, index range refusal).

Run: python3 tests/test_walk_caveat_451.py
"""
import importlib.util
import json
import os
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


census = load("census_walk_caveat",
              os.path.join(ROOT, "rig", "census_walk_caveat.py"))


def msg(major, minor, body=b""):
    mlen = 6 + len(body)
    return bytes([0, major, minor]) + struct.pack("<I", mlen) + body


def dialog_body(n_replies):
    # frag_bytes reads the DWORD at body offset 12.
    return b"\x00" * 12 + struct.pack("<I", n_replies) + b"\x00" * 8


def write_corpus(d, leg_a_frames, frame_kinds, lane2d):
    with open(os.path.join(d, "celie_walk_caveat_0735.json"), "w") as f:
        json.dump({"all_frames": leg_a_frames, "legs": leg_a_frames}, f)
    with open(os.path.join(d, "interact_x.json"), "w") as f:
        json.dump({"frame_kinds": frame_kinds}, f)
    with open(os.path.join(d, "lane2d_frames.json"), "w") as f:
        json.dump(lane2d, f)
    with open(os.path.join(d, "examine_lane2c.json"), "w") as f:
        json.dump({"frames": []}, f)


def run_legs(d):
    return census.leg_a(d), census.leg_b(d), census.leg_c(d)


def main():
    # Ordinary multi-message frame is NOT a producing flow.
    with tempfile.TemporaryDirectory() as d:
        payload = msg(9, 12, b"abcd") + msg(9, 12, b"efgh")
        write_corpus(
            d,
            [{"messages": [[0, 0, 9, 12, 11], [11, 0, 9, 12, 11]],
              "physical_messages": [[0, 0, 9, 12, 11], [11, 0, 9, 12, 11]],
              "diverges": False}],
            {"x ((9, 12), (9, 12))": 3},
            [[0, 10, 0, payload.hex()]])
        a, b, c = run_legs(d)
        assert a["references"] == 2 and a["counted_frames"] == 1, a
        assert a["producing"] == 0 and c["producing"] == 0, (a, c)
        code, line = census.verdict(a, b, c, {})
        assert code == 0, line

    # Mid-frame (20,2) with overhang (5 replies -> B=10) IS producing,
    # in leg C raw payloads and via leg A physical span.
    with tempfile.TemporaryDirectory() as d:
        body = dialog_body(5)
        payload = msg(20, 2, body) + b"\x00" + msg(9, 12, b"abcd")
        write_corpus(
            d,
            [{"messages": [[0, 0, 20, 2, 30], [30, 0, 9, 12, 11]],
              "physical_messages": [[0, 0, 20, 2, 31], [31, 0, 9, 12, 11]],
              "diverges": True}],
            {"x ((20, 2), (9, 12))": 1},
            [[0, 10, 0, payload.hex()]])
        a, b, c = run_legs(d)
        assert a["n_20_2_mid_overhang"] == 1, a
        # Declared walk desyncs on the overhang byte, so the trailing
        # message is invisible to it; producing fires via divergence.
        assert c["diverge"] == 1 and c["producing"] >= 1, c
        assert b["mid_20_2_candidates"] == 1 and b["producing"] == 0, b
        code, line = census.verdict(a, b, c, {})
        assert code == 1, line

    # Mid-frame (20,2) with no overhang (2 replies -> B=7) is not.
    with tempfile.TemporaryDirectory() as d:
        payload = msg(20, 2, dialog_body(2)) + msg(9, 12, b"abcd")
        write_corpus(
            d,
            [{"messages": [[0, 0, 20, 2, 30], [30, 0, 9, 12, 11]],
              "physical_messages": [[0, 0, 20, 2, 30], [30, 0, 9, 12, 11]],
              "diverges": False}],
            {"x ((20, 2), (9, 12))": 1},
            [[0, 10, 0, payload.hex()]])
        a, b, c = run_legs(d)
        assert c["mid"] == 1 and c["mid_overhang"] == 0, c
        code, line = census.verdict(a, b, c, {})
        assert code == 0, line

    # Empty corpus is inconclusive, never absence.
    with tempfile.TemporaryDirectory() as d:
        write_corpus(d, [], {}, [])
        a, b, c = run_legs(d)
        code, line = census.verdict(a, b, c, {})
        assert code == 2 and "INCONCLUSIVE" in line, line

    # Skipped/malformed/truncated evidence is inconclusive.
    with tempfile.TemporaryDirectory() as d:
        write_corpus(
            d,
            [{"messages": [[0, 0, 9, 12, 11]],
              "physical_messages": "bogus", "diverges": False}],
            {"x ((9, 12),)": 1, "y not-a-tuple": 2, "z ((9, 12),)": True},
            [[0, 10, 0, (msg(9, 12, b"ab") + b"\x01\x02").hex()],
             [0, 10, 0, "zz"], "junk"])
        with open(os.path.join(d, "broken.json"), "w") as f:
            f.write("{nope")
        a, b, c = run_legs(d)
        assert a["malformed"] == 1, a
        assert b["unparseable_shapes"] >= 1 and b["bad_counts"] == 1, b
        assert b["unreadable_files"] == 1, b
        assert c["malformed"] == 2 and c["truncated"] == 1, c
        code, line = census.verdict(a, b, c, {})
        assert code == 2, line

    # Fixed-index pair matching: offset 20 / dir 2 is not a (20,2).
    assert not census.is_20_2_row([20, 2, 9, 12, 11])
    assert not census.is_20_2_row([0, 20, 2, 12, 11])
    assert census.is_20_2_row([0, 0, 20, 2, 11])
    assert not census.is_20_2_row([0, 0, True, 2, 11])

    # Walks name truncation and bounds-check the physical span.
    msgs, end, trunc = census.walk_declared(msg(9, 12, b"ab") + b"\x01")
    assert trunc and len(msgs) == 1
    over = msg(20, 2, dialog_body(5))  # physical span past payload end
    msgs, end, trunc = census.walk_physical(over)
    assert trunc and "physical span" in trunc and not msgs

    # Probe source gates.
    src = open(os.path.join(ROOT, "rig", "probe_walk_caveat.py")).read()
    assert "NWN_PROBE_PASSWORD" in src
    assert 'connect("127.0.0.1", 51220, "taptest3", "' not in src
    assert "sys.exit(main())" in src
    assert "return 2" in src and "code = 1" in src and "code = 0" in src
    assert "seed restore unverified" in src
    assert "done: inspect" in src and "CELIE_TAG" in src
    assert "out of range" in src
    assert "json.dump(result, f, indent=1)" in src
    assert "os.replace(tmp, path)" in src
    # Seed finally covers connect: write_row(SEED) inside the try
    # whose finally restores, before connect_a().
    assert src.index("write_row(SEED)") < src.index("a = connect_a()")
    assert src.index("try:", src.index("seeded = False")) \
        < src.index("write_row(SEED)")

    print("test_walk_caveat_451: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
