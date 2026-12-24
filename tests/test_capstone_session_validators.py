#!/usr/bin/env python3
"""capstone_session desk audit (#107, hardened #620):
malformed perception must not crash the witness,
substring witnesses must not false-PASS, a FAILED leg
must not hide behind INCOMPLETE, and CLI/feed inputs
are validated before any leg runs.

Hardened for the #620 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, with a negative control
and an AST zero-bare-assert self-check, so the count
is identical plain and -O (class 1). Malformed legs
pin the exact full snapshot, float/oid spellings and
oid bounds included (class 2). Giant-id/grid bounds
pin repo_grids, digit boundaries and exact
free_inventory_grids ranking/limit/dense results with
no wall-clock witness (class 3). Enter/death spelling,
case and embedding matrices plus bound_witness
wrong-oid legs are pinned (class 4). The fake feed
records method/path/tool/args, malformed replies are
refused over the wire and direct, and exact call
sequences prove no dispatch after a failed enter
(class 5). The verdict matrix covers enter-fail,
walk-fail-behind-INCOMPLETE, unstaged-only rc 2,
pre-existing death text, and a full staged PASS rc 0
with exact final lines (class 6). CLI validators get
a per-argument bad/legal boundary matrix with reason
pins (class 7). Harness shutdown is symmetric
(shutdown + server_close + join, thread-liveness
pinned), ROOT is realpath-based and the module is
loaded once (class 8).

Run: python3 tests/test_capstone_session_validators.py
     python3 -O tests/test_capstone_session_validators.py
"""
import ast
import http.server
import importlib.util
import json
import os
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "capstone_session.py")
spec = importlib.util.spec_from_file_location(
    "capstone_session", SCRIPT)
cap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cap)

CHECKS = [0]
EMPTY = {"own_name": None, "own_oid": None,
         "landing": None, "character_oids": set(),
         "creatures": [], "repo": {}, "repo_grids": {}}


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def snap_eq(text, expected, label):
    got = cap.parse_perception(text)
    check(got == expected, f"{label}: {got!r}")


def test_harness_negative_control():
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError as e:
        check(str(e) == "negative control",
              "check() raises with its label")
    else:
        check(False, "check(False) must raise")
    check(CHECKS[0] == before + 2,
          "negative control counted both checks")
    tree = ast.parse(open(os.path.realpath(__file__),
                          encoding="utf-8").read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check(bare == [], f"zero bare asserts: {bare!r}")
    check(os.path.isfile(SCRIPT), "script under realpath ROOT")


def test_malformed_floats_exact_snapshots():
    for txt in ("", None, "landing (.., 34.0,",
                "landing (1.2.3, 4,", "landing (+5, 4,",
                "landing (1e3, 4,", "landing (.5, 4,",
                "landing (5., 4,", "landing (nan, 4,",
                "landing (inf, 4,"):
        snap_eq(txt, EMPTY, f"malformed landing {txt!r}")
    snap_eq("landing (54.49, 34.0, 0.0),",
            {**EMPTY, "landing": (54.49, 34.0)},
            "legal landing exact")
    snap_eq("landing (-5.5, -4,",
            {**EMPTY, "landing": (-5.5, -4.0)},
            "negative landing exact")
    goblin = [{"label": "Goblin", "oid": 4660, "pos": None}]
    for txt in ("- Goblin object 0x1234 (creature) @ (.., 5)",
                "- Goblin object 0x1234 (creature) @ (1e3, 2)",
                "- Goblin object 0x1234 (creature) @ (+1, 2)"):
        snap_eq(txt, {**EMPTY, "creatures": goblin},
                f"malformed creature pos kept, pos None {txt!r}")
    snap_eq("- Goblin object 0x1234 (creature) @ (-1.5, 2)",
            {**EMPTY, "creatures": [
                {"label": "Goblin", "oid": 4660,
                 "pos": (-1.5, 2.0)}]},
            "negative creature pos exact")
    snap_eq("- Rock object 0x1234 (placeable) @ (1, 2)",
            EMPTY, "non-creature object not a creature")


def test_oid_bounds_exact():
    big = 1311768467294899695  # 0x1234567890abcdef, 16 hex
    snap_eq("- Goblin object 0x1234567890abcdef (creature)",
            {**EMPTY, "creatures": [
                {"label": "Goblin", "oid": big, "pos": None}]},
            "16-hex creature oid legal")
    snap_eq("- Goblin object 0x1234567890abcdef0 (creature)",
            EMPTY, "17-hex creature oid refused")
    snap_eq("Own character: Hero (resref h, object ?)",
            {**EMPTY, "own_name": "Hero"},
            "own ? oid: name kept, oid None")
    snap_eq("Own character: Hero (resref h, "
            "object 0x1234567890abcdef)",
            {**EMPTY, "own_name": "Hero", "own_oid": big},
            "own 16-hex oid legal")
    snap_eq("Own character: Hero (resref h, "
            "object 0x1234567890abcdef0)",
            EMPTY, "own 17-hex oid: whole line refused")
    snap_eq("- Bob (object 0x10, class Fighter)",
            {**EMPTY, "character_oids": {16}},
            "roster oid exact")
    snap_eq("- Bob (object 0x1234567890abcdef0, class Fighter)",
            EMPTY, "roster 17-hex oid refused")


def test_giant_ids_and_grid_bounded():
    snap_eq("Repository items [R inventory] (1, x):\n"
            "- item " + "9" * 5000 + " grid (1, 1)\n"
            "- item 5 grid (200000, 200000) base_item 1\n",
            {**EMPTY, "repo": {"R": [5]},
             "repo_grids": {"R": {5: (200000, 200000)}}},
            "giant decimal id excluded, sane item+grid exact")
    snap_eq("Repository items [R inventory] (3, x):\n"
            "- item " + "9" * 19 + " grid (999999, 1)\n"
            "- item " + "9" * 20 + "\n"
            "- item 7 grid (1234567, 1)\n",
            {**EMPTY,
             "repo": {"R": [9999999999999999999, 7]},
             "repo_grids": {
                 "R": {9999999999999999999: (999999, 1)}}},
            "19-digit id + 6-digit grid legal; 20-digit id "
            "excluded; 7-digit grid drops grid, keeps item")
    # Quirk pinned as shipped: a 17-hex repo item fails the
    # hex branch and the decimal branch matches its leading
    # 0, so it surfaces as item 0 with no grid (#620).
    snap_eq("Repository items [R inventory] (2, x):\n"
            "- item 0x1234567890abcdef grid (1, 2)\n"
            "- item 0x1234567890abcdef0\n",
            {**EMPTY, "repo": {"R": [1311768467294899695, 0]},
             "repo_grids": {
                 "R": {1311768467294899695: (1, 2)}}},
            "16-hex repo item exact; 17-hex quirk pinned")
    snap_eq("Repository items [C container] (1, x):\n"
            "- item 5\nOther:\n- item 6\n",
            {**EMPTY, "repo": {"C": [5]}},
            "section end stops item attribution")
    grids = cap.free_inventory_grids
    check(grids(set()) == [(0, 0), (1, 0), (2, 0)],
          "empty inventory exact cells")
    check(grids(None) == [(0, 0), (1, 0), (2, 0)],
          "None occupied exact cells")
    check(grids(set(), limit=1) == [(0, 0)], "limit 1 exact")
    check(grids(set(), limit=5) ==
          [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)],
          "limit 5 exact ranking")
    check(grids({(0, 0)}) == [(2, 0), (3, 0), (4, 0)],
          "shadow ranking exact")
    check(grids({(1, 0)}, limit=5) ==
          [(3, 0), (4, 0), (5, 0), (6, 0), (7, 0)],
          "footprint shadow exact")
    check(grids({(200000, 200000)}) ==
          [(0, 0), (1, 0), (2, 0)],
          "giant grid extent capped, exact cells")
    full = {(x, y) for x in range(10) for y in range(6)}
    check(grids(full) == [], "full inventory no cells")
    check(grids(full - {(9, 5)}) == [(9, 5)],
          "dense inventory last cell exact")


def test_enter_and_death_witnesses_anchored():
    for txt, want in (
            ("Player session state: in-world (phase: in-world)",
             True),
            ("session state: in-world", True),
            ("x session state: in-world ok", True),
            ("session state: in-worldly", False),
            ("session state: IN-WORLD", False),
            ("Player session state: not in-world (phase: limbo)",
             False),
            ("session state:in-world", False),
            ("in-world", False)):
        check(bool(cap._ENTER_RE.search(txt)) is want,
              f"enter witness {txt!r} -> {want}")
    for txt, want in (
            ("You are dead.", True), ("Hero died", True),
            ("died.", True), ("DIED", True),
            ("a dead, b", True), ("the undead stir", False),
            ("deadly", False), ("diedx", False),
            ("death", False)):
        check(bool(cap._DEATH_RE.search(txt)) is want,
              f"death witness {txt!r} -> {want}")
    atk = cap._ATTACK_WITNESS_RE
    check(cap.bound_witness(
        "target 0x00001234\nQueue witness: x naming the target",
        0x1234, atk) is True, "bound witness exact oid")
    check(cap.bound_witness(
        "target 0X00001234\nQueue witness: x naming the target",
        0x1234, atk) is True, "bound witness oid case-folded")
    check(cap.bound_witness(
        "target 0x00009999\nQueue witness: x naming the target",
        0x1234, atk) is False, "bound witness wrong oid refused")
    check(cap.bound_witness(
        "target 0x00001234\nno witness line", 0x1234, atk)
        is False, "bound witness phrase required")
    check(cap.bound_witness(
        "0x00001234 Queue witness: x naming the target",
        0x1234, atk) is False,
        "attack witness anchored to line start")
    check(cap.bound_witness(None, 0x1234, atk) is False,
          "bound witness None text")
    check(cap.bound_witness(
        "item 0x0000004d\nReply (12, 9) naming the item",
        77, cap._LOOT_WITNESS_RE) is True, "loot bound witness")
    check(cap.bound_witness(
        "item 0x00000058\nConfirm reply (7, 3) naming the item",
        88, cap._STORE_WITNESS_RE) is True,
        "store bound witness")
    check(cap.bound_witness(
        "item 0x00000058\nReply (12, 9) naming the item",
        88, cap._STORE_WITNESS_RE) is False,
        "loot phrase does not witness store leg")


def test_parse_feed_reply_refusals_direct():
    check(cap.parse_feed_reply(
        b'{"tool":"player_status","text":"hi",'
        b'"is_error":false}', "player_status") == ("hi", False),
        "legal reply exact")
    for raw, reason in (
            (b"[]", "REFUSED: feed reply is not a JSON object"),
            (b'{"tool":"x","text":"hi","is_error":false}',
             "REFUSED: feed reply tool 'x' does not echo "
             "requested tool 'player_status'"),
            (b'{"tool":"player_status","text":1,'
             b'"is_error":false}',
             "REFUSED: feed reply text is not a "
             "surrogate-free string"),
            (b'{"tool":"player_status","text":"\\ud800",'
             b'"is_error":false}',
             "REFUSED: feed reply text is not a "
             "surrogate-free string"),
            (b'{"tool":"player_status","text":"hi",'
             b'"is_error":"false"}',
             "REFUSED: feed reply is_error is not a bool"),
            (b'{"tool":"player_status","tool":"player_status",'
             b'"text":"hi","is_error":false}',
             "REFUSED: malformed feed reply: duplicate "
             "JSON key: 'tool'"),
            (b'{"tool":"player_status","text":"hi",'
             b'"is_error":false,"n":NaN}',
             "REFUSED: malformed feed reply: non-finite "
             "JSON constant: 'NaN'"),
            (b'{"tool":"player_status","text":"hi",'
             b'"is_error":false,"n":1e999}',
             "REFUSED: malformed feed reply: non-finite "
             "JSON number: '1e999'")):
        try:
            cap.parse_feed_reply(raw, "player_status")
        except SystemExit as e:
            check(str(e) == reason, f"refusal reason {raw!r}")
        else:
            check(False, f"reply must refuse {raw!r}")


def _fake_feed(handler):
    calls = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            calls.append((self.command, self.path,
                          req.get("tool"), req.get("args")))
            out = handler(req["tool"], req.get("args") or {})
            if out[0] == "RAW":
                body = out[1]
            else:
                text, is_error = out
                body = json.dumps(
                    {"ok": True, "tool": req["tool"],
                     "text": text,
                     "is_error": is_error}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    thread = threading.Thread(target=srv.serve_forever,
                              daemon=True)
    thread.start()
    return srv, thread, calls


def _run(handler, *extra):
    srv, thread, calls = _fake_feed(handler)
    try:
        out = subprocess.run(
            [sys.executable, SCRIPT, "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}",
             "--stage-wait", "0", "--poll-interval", "0.01",
             *extra],
            capture_output=True, text=True, timeout=30)
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)
    check(not thread.is_alive(), "fake feed thread joined")
    check("Traceback" not in out.stderr,
          f"no traceback: {out.stderr!r}")
    return out, calls


def _tools(calls):
    return [c[2] for c in calls]


def test_enter_fail_exact_calls_no_dispatch_after():
    def handler(tool, args):
        if tool == "player_status":
            return ("Player session state: not in-world "
                    "(phase: limbo)", False)
        return ("connect refused", True)

    out, calls = _run(handler)
    check(_tools(calls) == ["player_status", "player_connect"],
          f"enter-fail exact call sequence {calls!r}")
    check(all(c[0] == "POST" and c[1] == "/call"
              and c[3] == {} for c in calls),
          "enter-fail method/path/args exact")
    check("[FAIL] enter:" in out.stdout, "enter FAIL line")
    check(out.stdout.strip().splitlines()[-1] ==
          "CAPSTONE FAIL at enter; no leg can stage.",
          "enter-fail final line exact")
    check(out.returncode == 1, "enter-fail rc 1")

    def limbo(tool, args):
        if tool == "player_status":
            return ("Player session state: not in-world",
                    False)
        return ("connected", False)

    out, calls = _run(limbo)
    check(_tools(calls) == ["player_status", "player_connect",
                            "player_status"],
          "connect-ok-but-limbo re-polls status once at "
          "stage-wait 0")
    check(out.returncode == 1, "limbo enter rc 1")


def test_failed_leg_not_masked_by_incomplete():
    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world", False
        if tool == "player_drive":
            return "Drive outcome: stuck", False
        return "ok", False

    out, calls = _run(handler, "--walk-to", "1", "2")
    check(calls[1] == ("POST", "/call", "player_drive",
                       {"x": 1.0, "y": 2.0}),
          f"walk args exact {calls!r}")
    check("[FAIL] walk:" in out.stdout, "walk FAIL line")
    check("INCOMPLETE: unstaged legs: perceive-spawn, "
          "attack, loot, inventory-store, die-respawn. "
          "Not a PASS." in out.stdout,
          "INCOMPLETE line exact legs")
    check(out.returncode == 1,
          "failed leg rc 1, not masked as rc 2")


def test_unstaged_only_rc2_and_preexisting_death():
    def handler(tool, args):
        return "Player session state: in-world", False

    out, calls = _run(handler)
    check(_tools(calls) == ["player_status", "player_status"],
          "unstaged-only exact calls")
    check("[PASS] enter:" in out.stdout
          and "[PASS] status:" in out.stdout,
          "unstaged-only passes enter+status")
    check("INCOMPLETE: unstaged legs: walk, perceive-spawn, "
          "attack, loot, inventory-store, die-respawn. "
          "Not a PASS." in out.stdout,
          "unstaged-only INCOMPLETE exact")
    check(out.returncode == 2, "unstaged-only rc 2")

    def dead_chat(tool, args):
        if tool == "player_chat":
            return "You are dead.", False
        return "Player session state: in-world", False

    out, calls = _run(dead_chat, "--allow-death",
                      "--death-wait", "0")
    check(_tools(calls) == ["player_status", "player_status",
                            "player_chat", "player_chat"],
          "pre-existing death exact calls, no respawn")
    check("[FAIL] die:" in out.stdout
          and "baseline 1" in out.stdout,
          "pre-existing death text does not PASS die")
    check(out.returncode == 1, "die fail rc 1 behind INCOMPLETE")


def test_full_staged_pass_rc0():
    state = {"perc": 0, "chat": 0}
    perc = [
        "- Goblin object 0x1234 (creature) @ (1, 2)",
        "Repository items [R inventory] (1, x):\n"
        "- item 5 grid (0, 0)\n",
        "Repository items [R inventory] (2, x):\n"
        "- item 5 grid (0, 0)\n- item 77 grid (2, 0)\n",
        "Repository items [R inventory] (2, x):\n"
        "- item 5 grid (0, 0)\n- item 77 grid (2, 0)\n",
        "Repository items [R inventory] (3, x):\n"
        "- item 5 grid (0, 0)\n- item 77 grid (2, 0)\n"
        "- item 88 grid (3, 0)\n",
    ]

    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world", False
        if tool == "player_drive":
            return "Drive outcome: arrived", False
        if tool == "player_perception":
            text = perc[state["perc"]]
            state["perc"] += 1
            return text, False
        if tool == "player_attack":
            return ("target 0x00001234\nQueue witness: queued "
                    "naming the target", False)
        if tool == "player_inventory":
            if args.get("action") == "repository_move":
                return ("item 0x0000004d\nReply (12, 9) "
                        "naming the item", False)
            return "ok", False
        if tool == "player_store":
            return ("item 0x00000058\nConfirm reply (7, 3) "
                    "naming the item", False)
        if tool == "player_chat":
            state["chat"] += 1
            return ("quiet" if state["chat"] == 1
                    else "You are dead."), False
        return "ok", False

    out, calls = _run(
        handler, "--stage-wait", "2", "--walk-to", "1", "2",
        "--spawn-name", "Goblin", "--spawn-wait", "2",
        "--attack-target-id", "0x1234",
        "--loot-item-id", "77", "--store-item-id", "88",
        "--allow-death", "--death-wait", "2")
    check("[FAIL]" not in out.stdout,
          f"full pass no FAIL: {out.stdout!r}")
    check(out.stdout.strip().splitlines()[-1] ==
          "CAPSTONE PASS (10/10 checks)",
          f"full pass final line: {out.stdout!r}")
    check(out.returncode == 0, "full pass rc 0")
    check(_tools(calls) == [
        "player_status", "player_drive", "player_perception",
        "player_drive_abort", "player_attack", "player_status",
        "player_inventory", "player_perception",
        "player_inventory", "player_inventory",
        "player_inventory", "player_perception",
        "player_perception", "player_store",
        "player_inventory", "player_inventory",
        "player_perception", "player_chat", "player_chat",
        "player_respawn", "player_connect", "player_status"],
        f"full pass exact call sequence {_tools(calls)!r}")
    move = [c for c in calls
            if c[3].get("action") == "repository_move"]
    check(len(move) == 1 and move[0][3]["item_id"] == 77
          and (move[0][3]["x"], move[0][3]["y"]) == (2, 0),
          f"loot move at first free grid {move!r}")


def test_malformed_reply_refused_over_wire():
    for raw, reason in (
            (b'{"tool":"player_status","tool":"player_status",'
             b'"text":"session state: in-world",'
             b'"is_error":false}',
             "duplicate JSON key"),
            (b'{"tool":"player_connect",'
             b'"text":"session state: in-world",'
             b'"is_error":false}', "does not echo"),
            (b'{"tool":"player_status",'
             b'"text":"session state: in-world",'
             b'"is_error":"false"}', "is_error is not a bool"),
            (b'{"tool":"player_status","text":"\\ud800",'
             b'"is_error":false}', "surrogate-free")):
        out, calls = _run(lambda tool, args, r=raw: ("RAW", r))
        check(_tools(calls) == ["player_status"],
              "malformed wire reply: one call, no dispatch on")
        check(reason in out.stderr,
              f"wire refusal reason {reason!r}: {out.stderr!r}")
        check("[PASS] enter" not in out.stdout,
              "malformed reply cannot PASS enter")
        check(out.returncode == 1, "malformed wire reply rc 1")


def test_cli_inputs_validated():
    bad = (
        (["--poll-interval", "-1"], "poll interval must be > 0"),
        (["--poll-interval", "0"], "poll interval must be > 0"),
        (["--poll-interval", "nan"], "not finite"),
        (["--poll-interval", "inf"], "not finite"),
        (["--poll-interval", "abc"], "not a number"),
        (["--spawn-wait", "-1"], "wait must be >= 0"),
        (["--spawn-wait", "nan"], "not finite"),
        (["--spawn-wait=-inf"], "not finite"),
        (["--stage-wait", "-1"], "wait must be >= 0"),
        (["--stage-wait", "inf"], "not finite"),
        (["--death-wait", "-1"], "wait must be >= 0"),
        (["--death-wait", "nan"], "not finite"),
        (["--walk-to", "nan", "2"], "not finite"),
        (["--walk-to", "1", "inf"], "not finite"),
        (["--walk-offset", "nan", "0"], "not finite"),
        (["--attack-target-id", "0"], "object id out of range"),
        (["--attack-target-id", "-5"], "object id out of range"),
        (["--attack-target-id", "4294967296"],
         "object id out of range"),
        (["--attack-target-id", "abc"], "not an object id"),
        (["--loot-container-id", "0"], "object id out of range"),
        (["--loot-item-id", "-5"], "object id out of range"),
        (["--store-item-id", "4294967296"],
         "object id out of range"),
        (["--spawn-name", "  "], "must not be empty"),
        (["--spawn-name", ""], "must not be empty"),
        (["--bogus-flag"], "unrecognized arguments"),
    )
    for extra, reason in bad:
        out = subprocess.run(
            [sys.executable, SCRIPT, *extra],
            capture_output=True, text=True, timeout=30)
        check(out.returncode == 2,
              f"cli {extra} rc 2, got {out.returncode}")
        check(reason in out.stderr,
              f"cli {extra} reason {reason!r}: {out.stderr!r}")
        check("Traceback" not in out.stderr,
              f"cli {extra} no traceback")
    # Legal boundary control: max oid, hex oid, tiny poll,
    # zero waits all parse and reach the dry-run plan.
    out = subprocess.run(
        [sys.executable, SCRIPT, "--dry-run",
         "--attack-target-id", "4294967295",
         "--loot-container-id", "0x10",
         "--loot-item-id", "1", "--store-item-id", "0xffffffff",
         "--poll-interval", "0.001", "--spawn-wait", "0",
         "--stage-wait", "0", "--death-wait", "0",
         "--walk-to", "-1.5", "2", "--spawn-name", "Goblin"],
        capture_output=True, text=True, timeout=30)
    check(out.returncode == 0,
          f"legal boundary CLI rc 0: {out.stderr!r}")
    check("step enter:" in out.stdout
          and "allowlist" in out.stdout,
          "dry-run plan printed for legal CLI")
    check("Traceback" not in out.stderr, "legal CLI no traceback")


def test_feed_scheme_and_dead_feed_refused_cleanly():
    for feed, reason in (
            ("file:///etc/passwd",
             "REFUSED: --feed scheme 'file' is not http/https"),
            ("ftp://127.0.0.1:9",
             "REFUSED: --feed scheme 'ftp' is not http/https")):
        out = subprocess.run(
            [sys.executable, SCRIPT, "--feed", feed],
            capture_output=True, text=True, timeout=30)
        check(out.returncode == 1, f"scheme {feed} rc 1")
        check(reason in out.stderr,
              f"scheme reason exact: {out.stderr!r}")
        check("Traceback" not in out.stderr, "scheme no traceback")
    srv = http.server.HTTPServer(
        ("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    port = srv.server_address[1]
    srv.server_close()
    out = subprocess.run(
        [sys.executable, SCRIPT, "--feed",
         f"http://127.0.0.1:{port}"],
        capture_output=True, text=True, timeout=30)
    check(out.returncode == 1, "dead feed rc 1")
    check("REFUSED: feed call player_status failed:"
          in out.stderr,
          f"dead feed reason: {out.stderr!r}")
    check("Traceback" not in out.stderr, "dead feed no traceback")


TESTS = [
    test_harness_negative_control,
    test_malformed_floats_exact_snapshots,
    test_oid_bounds_exact,
    test_giant_ids_and_grid_bounded,
    test_enter_and_death_witnesses_anchored,
    test_parse_feed_reply_refusals_direct,
    test_enter_fail_exact_calls_no_dispatch_after,
    test_failed_leg_not_masked_by_incomplete,
    test_unstaged_only_rc2_and_preexisting_death,
    test_full_staged_pass_rc0,
    test_malformed_reply_refused_over_wire,
    test_cli_inputs_validated,
    test_feed_scheme_and_dead_feed_refused_cleanly,
]


def main():
    for fn in TESTS:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"test_capstone_session_validators: ok "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
