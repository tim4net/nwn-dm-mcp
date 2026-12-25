#!/usr/bin/env python3
"""Walk-caveat census + probe hardening checks (#451), audit-
hardened (#703).

Every verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O (the
old file had 32 bare asserts and printed OK unconditionally).
An AST self-check pins zero bare asserts, a negative control
proves check() can fail, and the final line pins the exact
check count, identical plain and -O.

Exact pins: full leg dicts and exact verdict lines for the
ordinary, producing, no-overhang, empty and skipped corpora;
producing precedence over errors/truncation (code 1 wins) and
each inconclusive gap branch in isolation; frag_bytes reply
sweep across the n=3/n=4 overhang boundary plus short-body and
non-dialog shapes; is_20_2_row type/position matrix; declared
and physical walk full (msgs, end, trunc) tuples; leg-C
position matrix (mid n=3/n=4, last, only, short body);
lane2c_note batched list; missing-corpus-file raises; probe
pure helpers (dialog_20_2_overhang, physical_walk,
build_dialog_reply) executed via AST extraction with stubbed
dependencies (importing the probe loads hydrogen, desk-unsafe),
plus counted source gates for the live-only legs.

Residuals pinned as-is, not endorsed: leg_a/leg_c producing
counts evidence terms (mid_overhang + diverges), so one frame
can contribute 2; files_without_frame_kinds and leg-C
non-ftype-10/empty entries are silent skips outside the verdict
gaps (a corpus with both still exits 0); a last/only (20,2)
with overhang diverges in leg C because the declared walk
leaves the overhang byte trailing; census frag_bytes treats a
short (20,2) body as no overhang while the probe returns None
(inconclusive); lane2c_note raises KeyError on a batched entry
missing lenfield/plen keys; the probe seed-restore finally can
raise over an in-flight verdict (live-only, source-gated).

Run: python3 tests/test_walk_caveat_451.py
"""
import ast
import importlib.util
import json
import os
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

CHECKS = [0]
EXPECTED_CHECKS = 138
EXPECTED_TESTS = 10

VERDICT_OK = ("VERDICT: no producing flow in the corpus -- the "
              "physical-span fix stays parked; the lane2c datagrams "
              "batch FRAMES (walked separately), not messages "
              "mid-frame")
VERDICT_PRODUCING = ("VERDICT: PRODUCING FLOW FOUND -- mid-frame "
                     "(20,2) with overhang > 0 or walk divergence; "
                     "see counts above")


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError("%s: got %r want %r" % (label, got, want))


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


def write_corpus(d, leg_a_frames, frame_kinds, lane2d, lane2c=None):
    with open(os.path.join(d, "celie_walk_caveat_0735.json"), "w") as f:
        json.dump({"all_frames": leg_a_frames, "legs": leg_a_frames}, f)
    with open(os.path.join(d, "interact_x.json"), "w") as f:
        json.dump({"frame_kinds": frame_kinds}, f)
    with open(os.path.join(d, "lane2d_frames.json"), "w") as f:
        json.dump(lane2d, f)
    with open(os.path.join(d, "examine_lane2c.json"), "w") as f:
        json.dump({"frames": lane2c or []}, f)


def run_legs(d):
    return census.leg_a(d), census.leg_b(d), census.leg_c(d)


def leg_a_dict(**over):
    base = {"unique_frames": 1, "references": 2, "counted_frames": 1,
            "multi_message_frames": 1, "n_20_2": 0, "n_20_2_mid": 0,
            "n_20_2_mid_overhang": 0, "diverges": 0,
            "physical_differs": 0, "malformed": 0, "producing": 0}
    base.update(over)
    return base


def leg_b_dict(**over):
    base = {"files": 4, "frames": 3, "multi": 3,
            "mid_20_2_candidates": 0, "shapes": 1,
            "unreadable_files": 0, "unparseable_shapes": 0,
            "bad_counts": 0, "files_without_frame_kinds": 3,
            "producing": 0}
    base.update(over)
    return base


def leg_c_dict(**over):
    base = {"payloads": 1, "multi": 1, "n_20_2": 0, "mid": 0,
            "mid_overhang": 0, "diverge": 0, "unwalked": 0,
            "truncated": 0, "malformed": 0, "kinds": {(9, 12): 2},
            "producing": 0}
    base.update(over)
    return base


def test_corpus_legs_exact():
    # Ordinary multi-message frame is NOT a producing flow.
    with tempfile.TemporaryDirectory() as d:
        payload = msg(9, 12, b"abcd") + msg(9, 12, b"efgh")
        write_corpus(
            d,
            [{"messages": [[0, 0, 9, 12, 11], [11, 0, 9, 12, 11]],
              "physical_messages": [[0, 0, 9, 12, 11],
                                    [11, 0, 9, 12, 11]],
              "diverges": False}],
            {"x ((9, 12), (9, 12))": 3},
            [[0, 10, 0, payload.hex()]])
        a, b, c = run_legs(d)
        check_eq(a, leg_a_dict(), "ordinary leg_a")
        check_eq(b, leg_b_dict(), "ordinary leg_b")
        check_eq(c, leg_c_dict(), "ordinary leg_c")
        check_eq(census.verdict(a, b, c, {}), (0, VERDICT_OK),
                 "ordinary verdict")
        # Errors alone on a clean corpus force inconclusive.
        check_eq(census.verdict(a, b, c, {"a": "boom"}),
                 (2, "VERDICT: INCONCLUSIVE -- leg errors: "
                     "{'a': 'boom'}; absence is not proven"),
                 "errors-only verdict")

    # Mid-frame (20,2) with overhang (5 replies) IS producing.
    # Residual: leg_a producing=2 (overhang term + diverges term
    # for the same frame); leg_c mid=0 because the declared walk
    # desyncs on the overhang byte, producing via diverge=1.
    with tempfile.TemporaryDirectory() as d:
        payload = msg(20, 2, dialog_body(5)) + b"\x00" \
            + msg(9, 12, b"abcd")
        write_corpus(
            d,
            [{"messages": [[0, 0, 20, 2, 30], [30, 0, 9, 12, 11]],
              "physical_messages": [[0, 0, 20, 2, 31],
                                    [31, 0, 9, 12, 11]],
              "diverges": True}],
            {"x ((20, 2), (9, 12))": 1},
            [[0, 10, 0, payload.hex()]])
        a, b, c = run_legs(d)
        check_eq(a, leg_a_dict(n_20_2=1, n_20_2_mid=1,
                               n_20_2_mid_overhang=1, diverges=1,
                               physical_differs=1, producing=2),
                 "producing leg_a")
        check_eq(b, leg_b_dict(frames=1, multi=1,
                               mid_20_2_candidates=1),
                 "producing leg_b")
        check_eq(c, leg_c_dict(multi=0, n_20_2=1, diverge=1,
                               unwalked=1, truncated=1,
                               kinds={(20, 2): 1}, producing=1),
                 "producing leg_c")
        check_eq(census.verdict(a, b, c, {}),
                 (1, VERDICT_PRODUCING), "producing verdict")
        # Precedence: producing wins over errors and truncation.
        check_eq(census.verdict(a, b, c, {"x": "boom"}),
                 (1, VERDICT_PRODUCING),
                 "producing+errors precedence")

    # Mid-frame (20,2) with no overhang (2 replies) is not.
    with tempfile.TemporaryDirectory() as d:
        payload = msg(20, 2, dialog_body(2)) + msg(9, 12, b"abcd")
        write_corpus(
            d,
            [{"messages": [[0, 0, 20, 2, 30], [30, 0, 9, 12, 11]],
              "physical_messages": [[0, 0, 20, 2, 30],
                                    [30, 0, 9, 12, 11]],
              "diverges": False}],
            {"x ((20, 2), (9, 12))": 1},
            [[0, 10, 0, payload.hex()]])
        a, b, c = run_legs(d)
        check_eq(a, leg_a_dict(n_20_2=1, n_20_2_mid=1),
                 "no-overhang leg_a")
        check_eq(b, leg_b_dict(frames=1, multi=1,
                               mid_20_2_candidates=1),
                 "no-overhang leg_b")
        check_eq(c, leg_c_dict(n_20_2=1, mid=1,
                               kinds={(20, 2): 1, (9, 12): 1}),
                 "no-overhang leg_c")
        check_eq(census.verdict(a, b, c, {}), (0, VERDICT_OK),
                 "no-overhang verdict")

    # Empty corpus is inconclusive, never absence.
    with tempfile.TemporaryDirectory() as d:
        write_corpus(d, [], {}, [])
        a, b, c = run_legs(d)
        check_eq(a, leg_a_dict(unique_frames=0, references=0,
                               counted_frames=0,
                               multi_message_frames=0),
                 "empty leg_a")
        check_eq(b, leg_b_dict(frames=0, multi=0, shapes=0),
                 "empty leg_b")
        check_eq(c, leg_c_dict(payloads=0, multi=0, kinds={}),
                 "empty leg_c")
        check_eq(census.verdict(a, b, c, {}),
                 (2, "VERDICT: INCONCLUSIVE -- leg A corpus empty; "
                     "leg B corpus empty; leg C corpus empty; "
                     "absence is not proven"),
                 "empty verdict")

    # Skipped/malformed/truncated evidence is inconclusive.
    with tempfile.TemporaryDirectory() as d:
        write_corpus(
            d,
            [{"messages": [[0, 0, 9, 12, 11]],
              "physical_messages": "bogus", "diverges": False}],
            {"x ((9, 12),)": 1, "y not-a-tuple": 2,
             "z ((9, 12),)": True},
            [[0, 10, 0, (msg(9, 12, b"ab") + b"\x01\x02").hex()],
             [0, 10, 0, "zz"], "junk"])
        with open(os.path.join(d, "broken.json"), "w") as f:
            f.write("{nope")
        a, b, c = run_legs(d)
        check_eq(a, leg_a_dict(multi_message_frames=0, malformed=1),
                 "skipped leg_a")
        check_eq(b, leg_b_dict(files=5, frames=1, multi=0,
                               unreadable_files=1,
                               unparseable_shapes=1, bad_counts=1),
                 "skipped leg_b")
        check_eq(c, leg_c_dict(multi=0, unwalked=1, truncated=1,
                               malformed=2, kinds={(9, 12): 1}),
                 "skipped leg_c")
        check_eq(census.verdict(a, b, c, {}),
                 (2, "VERDICT: INCONCLUSIVE -- malformed records "
                     "skipped (A=1 C=2); leg B skipped evidence "
                     "(unreadable=1 unparseable=1 bad_counts=1); "
                     "leg C walks incomplete (unwalked=1 "
                     "truncated=1); absence is not proven"),
                 "skipped verdict")


def test_verdict_gap_branches():
    clean_a = leg_a_dict()
    clean_b = leg_b_dict()
    clean_c = leg_c_dict()
    cases = [
        (leg_a_dict(counted_frames=0), clean_b, clean_c, {},
         "leg A corpus empty"),
        (clean_a, leg_b_dict(frames=0), clean_c, {},
         "leg B corpus empty"),
        (clean_a, clean_b, leg_c_dict(payloads=0), {},
         "leg C corpus empty"),
        (leg_a_dict(malformed=2), clean_b, clean_c, {},
         "malformed records skipped (A=2 C=0)"),
        (clean_a, clean_b, leg_c_dict(malformed=3), {},
         "malformed records skipped (A=0 C=3)"),
        (clean_a, leg_b_dict(unreadable_files=1), clean_c, {},
         "leg B skipped evidence (unreadable=1 unparseable=0 "
         "bad_counts=0)"),
        (clean_a, leg_b_dict(unparseable_shapes=2), clean_c, {},
         "leg B skipped evidence (unreadable=0 unparseable=2 "
         "bad_counts=0)"),
        (clean_a, leg_b_dict(bad_counts=1), clean_c, {},
         "leg B skipped evidence (unreadable=0 unparseable=0 "
         "bad_counts=1)"),
        (clean_a, clean_b, leg_c_dict(unwalked=1), {},
         "leg C walks incomplete (unwalked=1 truncated=0)"),
        (clean_a, clean_b, leg_c_dict(truncated=2), {},
         "leg C walks incomplete (unwalked=0 truncated=2)"),
    ]
    for a, b, c, errors, gap in cases:
        check_eq(census.verdict(a, b, c, errors),
                 (2, "VERDICT: INCONCLUSIVE -- " + gap
                     + "; absence is not proven"),
                 "gap branch " + gap)


def test_frag_and_row_matrix():
    # Overhang boundary: frag_bytes first exceeds 1 at n=4.
    want = [1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2,
            3, 3, 3, 3, 3, 3, 3, 3]
    for n, w in enumerate(want):
        check_eq(census.frag_bytes(20, 2, dialog_body(n)), w,
                 "frag_bytes n=%d" % n)
    check_eq(census.frag_bytes(20, 2, b"\x00" * 15), 1,
             "frag short body residual")
    check_eq(census.frag_bytes(20, 2, b""), 1, "frag empty body")
    check_eq(census.frag_bytes(9, 12, dialog_body(9)), 1,
             "frag non-dialog")
    check_eq(census.frag_bytes(20, 3, dialog_body(9)), 1,
             "frag wrong minor")
    rows = [
        ([20, 2, 9, 12, 11], False), ([0, 20, 2, 12, 11], False),
        ([0, 0, 20, 2, 11], True), ([0, 0, True, 2, 11], False),
        ([0, 0, 20, True, 11], False), ([0, 0, 20.0, 2, 11], False),
        ([0, 0, "20", 2, 11], False), ([0, 0, 20, 2], False),
        ("nope", False), (None, False), ([0, 0, 20, 2, 11, 99], True),
        ((0, 0, 20, 2, 11), False),
    ]
    for row, w in rows:
        check_eq(census.is_20_2_row(row), w, "is_20_2_row %r" % (row,))


def test_walk_tuples():
    cases = [
        ("empty", b"", ([], 0, None), ([], 0, None)),
        ("trailing", msg(9, 12, b"ab") + b"\x01",
         ([(0, 0, 9, 12, 9)], 9,
          "trailing 1 byte(s) short of a header"),
         ([(0, 0, 9, 12, 9)], 9,
          "trailing 1 byte(s) short of a header")),
        ("exact", msg(9, 12, b"ab"),
         ([(0, 0, 9, 12, 9)], 9, None),
         ([(0, 0, 9, 12, 9)], 9, None)),
        ("mlen5", bytes([0, 9, 12]) + struct.pack("<I", 5) + b"ab",
         ([], 0, "mlen 5 < 6 at 0"), ([], 0, "mlen 5 < 6 at 0")),
        ("overrun",
         bytes([0, 9, 12]) + struct.pack("<I", 100) + b"ab",
         ([], 0, "declared span overruns payload at 0"),
         ([], 0, "declared span overruns payload at 0")),
        ("phys exact fit", msg(20, 2, dialog_body(5)) + b"\x00",
         ([(0, 0, 20, 2, 31)], 31,
          "trailing 1 byte(s) short of a header"),
         ([(0, 0, 20, 2, 32)], 32, None)),
        ("phys overrun", msg(20, 2, dialog_body(5)),
         ([(0, 0, 20, 2, 31)], 31, None),
         ([], 0, "physical span overruns payload at 0 "
                 "(overhang 1)")),
        ("mid n3", msg(20, 2, dialog_body(3)) + msg(9, 12, b"ab"),
         ([(0, 0, 20, 2, 31), (31, 0, 9, 12, 9)], 40, None),
         ([(0, 0, 20, 2, 31), (31, 0, 9, 12, 9)], 40, None)),
        ("mid n4",
         msg(20, 2, dialog_body(4)) + b"\x00" + msg(9, 12, b"ab"),
         ([(0, 0, 20, 2, 31)], 31,
          "declared span overruns payload at 31"),
         ([(0, 0, 20, 2, 32), (32, 0, 9, 12, 9)], 41, None)),
    ]
    for label, payload, decl, phys in cases:
        check_eq(census.walk_declared(payload), decl,
                 "walk_declared " + label)
        check_eq(census.walk_physical(payload), phys,
                 "walk_physical " + label)


def test_leg_c_position_matrix():
    cases = [
        ("mid n3", msg(20, 2, dialog_body(3)) + msg(9, 12, b"ab"),
         leg_c_dict(n_20_2=1, mid=1,
                    kinds={(20, 2): 1, (9, 12): 1})),
        ("mid n4",
         msg(20, 2, dialog_body(4)) + b"\x00" + msg(9, 12, b"ab"),
         leg_c_dict(multi=0, n_20_2=1, diverge=1, unwalked=1,
                    truncated=1, kinds={(20, 2): 1}, producing=1)),
        # Residual: last/only overhang still diverges (declared
        # walk leaves the overhang byte trailing).
        ("last", msg(9, 12, b"ab") + msg(20, 2, dialog_body(5))
         + b"\x00",
         leg_c_dict(n_20_2=1, diverge=1, unwalked=1, truncated=1,
                    kinds={(9, 12): 1, (20, 2): 1}, producing=1)),
        ("only", msg(20, 2, dialog_body(5)) + b"\x00",
         leg_c_dict(multi=0, n_20_2=1, diverge=1, unwalked=1,
                    truncated=1, kinds={(20, 2): 1}, producing=1)),
        # Residual: short (20,2) body reads as no overhang.
        ("short body", msg(20, 2, b"\x00" * 8) + msg(9, 12, b"ab"),
         leg_c_dict(n_20_2=1, mid=1,
                    kinds={(20, 2): 1, (9, 12): 1})),
    ]
    for label, payload, want in cases:
        with tempfile.TemporaryDirectory() as d:
            write_corpus(d, [], {}, [[0, 10, 0, payload.hex()]])
            check_eq(census.leg_c(d), want, "leg_c " + label)


def test_lane2c_and_missing_files():
    with tempfile.TemporaryDirectory() as d:
        write_corpus(d, [], {}, [], lane2c=[
            {"fid": 1, "ftype": 10, "lenfield": 10, "plen": 20},
            {"fid": 2, "ftype": 10, "lenfield": 10, "plen": 10},
            {"fid": 3, "ftype": 9, "lenfield": 1, "plen": 2},
            {"fid": 5, "ftype": 10, "lenfield": None, "plen": 7}])
        check_eq(census.lane2c_note(d), [(1, 10, 20), (5, None, 7)],
                 "lane2c batched")
    with tempfile.TemporaryDirectory() as d:
        write_corpus(d, [], {}, [], lane2c=[
            {"fid": 4, "ftype": 10, "plen": 7}])
        try:
            census.lane2c_note(d)
            check(False, "lane2c missing lenfield must raise")
        except KeyError:
            check(True, "lane2c missing lenfield KeyError residual")
    with tempfile.TemporaryDirectory() as d:
        for fn, label in ((census.leg_a, "leg_a missing file"),
                          (census.leg_c, "leg_c missing file"),
                          (census.lane2c_note, "lane2c missing file")):
            try:
                fn(d)
                check(False, label + " must raise")
            except FileNotFoundError:
                check(True, label + " FileNotFoundError")


def test_silent_skip_residual():
    # Residual: files_without_frame_kinds=4 and leg-C non-ftype /
    # empty entries are silent skips; verdict still exits 0.
    with tempfile.TemporaryDirectory() as d:
        write_corpus(
            d,
            [{"messages": [[0, 0, 9, 12, 11]],
              "physical_messages": [[0, 0, 9, 12, 11]],
              "diverges": False}],
            {"x ((9, 12),)": 1},
            [[0, 10, 0, msg(9, 12, b"ab").hex()],
             [0, 9, 0, msg(9, 12, b"ab").hex()], [0, 10, 0, ""]])
        with open(os.path.join(d, "extra.json"), "w") as f:
            json.dump({"nope": 1}, f)
        a, b, c = run_legs(d)
        check_eq(b, leg_b_dict(files=5, frames=1, multi=0,
                               files_without_frame_kinds=4),
                 "silent-skip leg_b")
        check_eq(c, leg_c_dict(multi=0, kinds={(9, 12): 1}),
                 "silent-skip leg_c")
        check_eq(census.verdict(a, b, c, {}), (0, VERDICT_OK),
                 "silent-skip verdict residual")


def extract_probe_helpers():
    src = open(os.path.join(ROOT, "rig",
                            "probe_walk_caveat.py")).read()
    tree = ast.parse(src)
    wanted = {"dialog_20_2_overhang", "physical_walk",
              "build_dialog_reply"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in wanted]
    check_eq(sorted(n.name for n in nodes), sorted(wanted),
             "probe helper functions present")
    return src, nodes


def test_probe_helpers_behavioral():
    _src, nodes = extract_probe_helpers()
    replies = [0]

    def fake_parse(body):
        if body == b"bad":
            raise ValueError("unparseable")
        return (0, [object()] * replies[0], [], b"")

    ns = {"parse_dialog_replies_frame": fake_parse,
          "build_message": lambda maj, mino, body: (maj, mino, body),
          "struct": struct}
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 "probe_helpers", "exec"), ns)
    overhang = ns["dialog_20_2_overhang"]
    for n, want in ((0, 0), (2, 0), (3, 0), (4, 1), (5, 1),
                    (11, 1), (12, 2)):
        replies[0] = n
        check_eq(overhang(b"ok"), want,
                 "probe overhang replies=%d" % n)
    check_eq(overhang(b"bad"), None,
             "probe overhang unparseable is None")
    walk = ns["physical_walk"]
    replies[0] = 5
    payload = msg(20, 2, dialog_body(5)) + b"\x00" + msg(9, 12, b"ab")
    check_eq(walk(payload),
             ([(0, 0, 20, 2, 32), (32, 0, 9, 12, 9)], 41, 0),
             "probe physical_walk overhang")
    replies[0] = 2
    payload = msg(20, 2, dialog_body(2)) + msg(9, 12, b"ab")
    check_eq(walk(payload),
             ([(0, 0, 20, 2, 31), (31, 0, 9, 12, 9)], 40, 0),
             "probe physical_walk no overhang")
    # Unparseable (20,2): appends at declared span, inconclusive+1
    # (diverges from census walk_physical, which truncates).
    ns2 = dict(ns)
    ns2["dialog_20_2_overhang"] = lambda body: None
    exec(compile(ast.Module(
        body=[n for n in nodes if n.name == "physical_walk"],
        type_ignores=[]), "probe_walk", "exec"), ns2)
    check_eq(ns2["physical_walk"](payload),
             ([(0, 0, 20, 2, 31), (31, 0, 9, 12, 9)], 40, 1),
             "probe physical_walk inconclusive residual")
    check_eq(walk(b"\x01\x02"), ([], 0, 1),
             "probe physical_walk trailing")
    build = ns["build_dialog_reply"]
    check_eq(build(7, 1, 2),
             (0x14, 0x03, struct.pack("<I", 7) + struct.pack("<I", 1)
              + b"\x00" + struct.pack("<I", 2) + b"\x00"),
             "build_dialog_reply shape")
    for args in ((-1, 0, 0), (0, -1, 0), (0, 0, -1),
                 (True, 0, 0), (0, 0, 0, 256), (0, 0, 0, True),
                 (2 ** 32, 0, 0)):
        try:
            build(*args)
            check(False, "build_dialog_reply %r must raise" % (args,))
        except ValueError:
            check(True, "build_dialog_reply %r ValueError" % (args,))


def test_probe_source_gates():
    src = open(os.path.join(ROOT, "rig",
                            "probe_walk_caveat.py")).read()
    for needle in ("NWN_PROBE_PASSWORD", "sys.exit(main())",
                   "return 2", "code = 1", "code = 0",
                   "seed restore unverified", "done: inspect",
                   "CELIE_TAG", "out of range",
                   "json.dump(result, f, indent=1)",
                   "os.replace(tmp, path)"):
        check(needle in src, "probe gate " + needle)
    check('connect("127.0.0.1", 51220, "taptest3", "' not in src,
          "probe no credential literal")
    check(src.index("write_row(SEED)") < src.index("a = connect_a()"),
          "probe seed before connect")
    check(src.index("try:", src.index("seeded = False"))
          < src.index("write_row(SEED)"),
          "probe seed inside try")
    check(src.index("finally:") < src.index("seed restore unverified"),
          "probe restore in finally")


def test_self_check():
    src = open(os.path.realpath(__file__)).read()
    tree = ast.parse(src)
    bare = [n for n in ast.walk(tree) if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    before = CHECKS[0]
    try:
        check(False, "negative control")
        raise RuntimeError("check(False) did not raise")
    except AssertionError:
        pass
    check_eq(CHECKS[0], before + 1, "negative control counted")


TESTS = [
    test_corpus_legs_exact,
    test_verdict_gap_branches,
    test_frag_and_row_matrix,
    test_walk_tuples,
    test_leg_c_position_matrix,
    test_lane2c_and_missing_files,
    test_silent_skip_residual,
    test_probe_helpers_behavioral,
    test_probe_source_gates,
    test_self_check,
]


if __name__ == "__main__":
    if len(TESTS) != EXPECTED_TESTS:
        print("FAIL test count %d != %d" % (len(TESTS), EXPECTED_TESTS))
        sys.exit(1)
    failed = 0
    for fn in TESTS:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, repr(e))
    print("%d/%d passed, %d checks"
          % (len(TESTS) - failed, len(TESTS), CHECKS[0]))
    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        print("FAIL check count %d != %d"
              % (CHECKS[0], EXPECTED_CHECKS))
        sys.exit(1)
    sys.exit(1 if failed else 0)
