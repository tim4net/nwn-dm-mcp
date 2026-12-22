#!/usr/bin/env python3
"""Capstone session witness: tools/capstone_session.py legs.

Run: python3 tests/test_capstone_session.py
     python3 -O tests/test_capstone_session.py

Audit-hardened (#544): every verdict goes through check() /
check_eq() with an explicit counter, so the verdict survives
python3 -O (the old bare asserts vanished there, and a plain
run executed nothing at all: no standalone runner); an AST
self-check pins zero bare asserts in this file. The allowlist
is driven at runtime per refused shape (no source greps), the
fake feed records every request (method, path, tool, args)
and handler errors are asserted in the test thread after the
run instead of dying on the server thread, stdout is pinned
as exact line lists with stderr and exit code, the recorded
call sequence and full args are pinned per scenario, and the
parse / spawn / grid / walk / preflight helpers get boundary
matrices with exact values. Feed failure legs (malformed
JSON, non-200, missing text, tool-echo mismatch, is_error
recovery, connection refused) pin exact refusal behaviour.
Two accepted quirks are pinned as-is so a change is a visible
diff: a feed reply with ok=false but is_error=false is
accepted (is_error is the error channel; the reply validators
pin the same contract), and free_inventory_grids(limit=-1)
slices all-but-last instead of refusing.
"""
import ast
import http.server
import json
import pathlib
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "capstone_session.py"

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def expect_system_exit(message, fn, label):
    CHECKS[0] += 1
    try:
        fn()
    except SystemExit as exc:
        if str(exc) != message:
            raise AssertionError(
                "check failed: %s\nmessage %r, want %r"
                % (label, str(exc), message))
        return
    raise AssertionError(
        "check failed: %s\nwas not refused" % label)


def _load_capstone():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "capstone_session", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_script(args, label):
    start = time.time()
    out = subprocess.run(
        [sys.executable, str(SCRIPT)] + list(args),
        capture_output=True, text=True, timeout=30)
    elapsed = time.time() - start
    check(elapsed < 25.0,
          "%s elapsed %.2fs over bound" % (label, elapsed))
    return out


class FakeFeed:
    """Recording fake seat feed. handler(tool, args) returns
    reply text, (text, is_error), ("json", status, dict) or
    ("raw", status, body). Requests and handler errors are
    recorded and asserted by the test thread; nothing asserts
    on the server thread."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.errors = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) or b"{}"
                try:
                    req = json.loads(raw)
                    tool = req["tool"]
                    args = req.get("args") or {}
                except Exception as exc:
                    outer.errors.append(
                        "bad request %r: %s" % (raw, exc))
                    tool, args = None, {}
                outer.calls.append((
                    "POST", self.path, tool, args,
                    self.headers.get("Content-Type")))
                if tool is not None and not (
                        isinstance(tool, str)
                        and tool.startswith("player_")):
                    outer.errors.append(
                        "non-player tool reached feed: %r"
                        % (tool,))
                try:
                    reply = outer.handler(tool, args)
                except Exception as exc:
                    outer.errors.append(
                        "handler %s: %s: %s"
                        % (tool, type(exc).__name__, exc))
                    reply = ("handler error", True)
                if isinstance(reply, tuple) and len(reply) == 3 \
                        and reply[0] in ("json", "raw"):
                    status = reply[1]
                    body = reply[2]
                    if reply[0] == "json":
                        body = json.dumps(body)
                    if isinstance(body, str):
                        body = body.encode()
                elif isinstance(reply, tuple):
                    status = 200
                    body = json.dumps({
                        "ok": not reply[1], "tool": tool,
                        "text": reply[0],
                        "is_error": reply[1]}).encode()
                else:
                    status = 200
                    body = json.dumps({
                        "ok": True, "tool": tool,
                        "text": reply,
                        "is_error": False}).encode()
                self.send_response(status)
                self.send_header("Content-Type",
                                 "application/json")
                self.send_header("Content-Length",
                                 str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.thread = threading.Thread(
            target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%d" % (
            self.srv.server_address[1],)

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(timeout=5)
        check(not self.thread.is_alive(), "feed thread joined")

    def tools(self):
        return [c[2] for c in self.calls]

    def collapsed_tools(self):
        # Polling loops repeat player_perception a
        # timing-dependent number of times; collapse only
        # those consecutive repeats, keep everything else
        # (including repeated inventory/chat) exact.
        out = []
        for tool in self.tools():
            if tool == "player_perception" and out \
                    and out[-1] == tool:
                continue
            out.append(tool)
        return out

    def args_for(self, tool):
        return [c[3] for c in self.calls if c[2] == tool]

    def check_clean(self, label):
        check_eq(self.errors, [], label + " feed errors")
        for method, path, _tool, _args, ctype in self.calls:
            check_eq((method, path, ctype),
                     ("POST", "/call", "application/json"),
                     label + " request shape")


def _fake_feed(handler):
    """Compatibility shim for test_capstone_witness_binding,
    which imports this name and drives srv.server_address /
    srv.shutdown(). Backed by the recording FakeFeed."""
    feed = FakeFeed(handler)

    class _Srv:
        server_address = feed.srv.server_address

        @staticmethod
        def shutdown():
            feed.srv.shutdown()
            feed.srv.server_close()
            feed.thread.join(timeout=5)

    return _Srv()


ENTER_LINE = ("[PASS] enter: seat already in-world "
              "(no reconnect)  "
              "(entry / limbo (fixed 2026-12-12/13))")
BASELINE_LINE = (
    "auto-stage baseline: own=Hero oid=0x7fffffff "
    "landing=(54.49, 34.0) creatures=['0x7fffffff'] "
    "repo={'C': 1, 'M': 1}")
WALK_TARGETS_LINE = (
    "auto-stage walk targets [(57.49, 34.0), (54.49, 37.0), "
    "(51.49, 34.0), (54.49, 31.0)] (from own position "
    "(54.49, 34.0) + offset (3.0, 0.0), then rotations "
    "on stuck)")


def test_no_bare_asserts():
    tree = ast.parse(pathlib.Path(__file__).read_text())
    bare = [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(bare, [], "zero bare asserts in this file")


def test_dry_run_exact_plan():
    out = run_script(["--dry-run"], "dry-run")
    check_eq(out.returncode, 0, "dry-run rc")
    check_eq(out.stderr, "", "dry-run stderr")
    check_eq(out.stdout.splitlines(), [
        "step enter: player_connect placed in-world  "
        "[entry / limbo (fixed 2026-12-12/13)]",
        "step walk: player_drive arrival witnessed "
        "(native DriveControl)  [native walking "
        "(DriveControl; bridge-backed move = FAIL)]",
        "step perceive-spawn: post-arrival spawn visible "
        "in perception  [perceive spawned creatures "
        "(issue #39, closed live 2026-12-15)]",
        "step attack: player_attack queue/combat witness  "
        "[attack melee/ranged (issue #38, closed)]",
        "step loot: container open + take, item in "
        "inventory read  [loot container/corpse "
        "(issue #41)]",
        "step inventory-store: inventory read + store "
        "buy/sell witness  [inventory + store "
        "(issues #42/#40)]",
        "step die-respawn: death text, player_respawn, "
        "alive re-entry  [death + respawn "
        "(issue #43, closed)]",
        "allowlist (no DM/bridge verbs): player_attack, "
        "player_chat, player_connect, player_container, "
        "player_disconnect, player_drive, "
        "player_drive_abort, player_inventory, "
        "player_move, player_perception, player_pickup, "
        "player_respawn, player_say, player_status, "
        "player_store, player_use",
        "single-run staging: --auto-stage discovers walk "
        "target, post-arrival spawn, attack/loot/store "
        "oids from player_perception; --allow-death "
        "stages die/respawn. Unstaged/undiscovered legs "
        "= INCOMPLETE (exit 2), never PASS.",
    ], "dry-run exact stdout")
    check("dm_" not in out.stdout, "dry-run names no dm verb")


def test_allowlist_refuses_at_runtime():
    cap = _load_capstone()
    check_eq(cap.ALLOWED, {
        "player_connect", "player_disconnect",
        "player_status", "player_perception",
        "player_move", "player_drive",
        "player_drive_abort", "player_attack",
        "player_use", "player_container",
        "player_pickup", "player_inventory",
        "player_store", "player_chat", "player_respawn",
        "player_say"}, "exact allowlist set")
    check_eq([s[0] for s in cap.STEPS],
             ["enter", "walk", "perceive-spawn", "attack",
              "loot", "inventory-store", "die-respawn"],
             "exact step names in order")
    feed = FakeFeed(lambda tool, args: "status text")
    try:
        client = cap.Feed(feed.url + "/")
        check_eq(client.base, feed.url,
                 "feed base trailing slash stripped")
        check_eq(client.call("player_status"),
                 ("status text", False),
                 "allowed call returns text/is_error")
        check_eq(client.call("player_drive",
                             {"x": 1.5, "y": 2.5}),
                 ("status text", False),
                 "allowed call with args")
        check_eq(feed.calls, [
            ("POST", "/call", "player_status", {},
             "application/json"),
            ("POST", "/call", "player_drive",
             {"x": 1.5, "y": 2.5}, "application/json"),
        ], "exact recorded requests")
        for tool in ("dm_spawn", "dm_jump", "dm_",
                     "dm_player_status", "player_evil",
                     "PLAYER_STATUS", " player_status",
                     "player_status ", "", "bridge_move",
                     "repository_move"):
            expect_system_exit(
                "REFUSED: %s is not a player tool; "
                "capstone is unaided by construction" % tool,
                lambda t=tool: client.call(t),
                "refuse %r" % tool)
        check_eq(len(feed.calls), 2,
                 "refused tools never reached the feed")
        feed.check_clean("allowlist")
    finally:
        feed.close()
    for base, scheme in (("file:///etc/passwd", "file"),
                         ("ftp://127.0.0.1", "ftp"),
                         ("127.0.0.1:8800", "")):
        expect_system_exit(
            "REFUSED: --feed scheme %r is not http/https; "
            "not a seat feed" % scheme,
            lambda b=base: cap.Feed(b),
            "refuse feed scheme %r" % base)


def test_unstaged_legs_incomplete_exact():
    feed = FakeFeed(
        lambda tool, args: "Player session state: in-world")
    try:
        out = run_script(["--feed", feed.url], "unstaged")
        check_eq(out.returncode, 2, "unstaged rc")
        check_eq(out.stderr, "", "unstaged stderr")
        check_eq(out.stdout.splitlines(), [
            ENTER_LINE,
            "[PASS] status: "
            "['Player session state: in-world']  "
            "(seat state)",
            "INCOMPLETE: unstaged legs: walk, "
            "perceive-spawn, attack, loot, "
            "inventory-store, die-respawn. Not a PASS.",
        ], "unstaged exact stdout")
        check_eq(feed.tools(),
                 ["player_status", "player_status"],
                 "unstaged exact calls")
        feed.check_clean("unstaged")
    finally:
        feed.close()


def test_feed_failure_matrix():
    cases = [
        ("malformed json", ("raw", 200, "not json"),
         "REFUSED: malformed feed reply: "),
        ("non-200", ("raw", 500, "boom"),
         "REFUSED: feed call player_status failed: "
         "HTTP Error 500"),
        ("missing text",
         ("json", 200, {"ok": True,
                        "tool": "player_status",
                        "is_error": False}),
         "REFUSED: feed reply text is not a "
         "surrogate-free string\n"),
        ("tool echo mismatch",
         ("json", 200, {"ok": True, "tool": "player_drive",
                        "text": "in-world",
                        "is_error": False}),
         "REFUSED: feed reply tool 'player_drive' does "
         "not echo requested tool 'player_status'\n"),
        ("is_error not bool",
         ("json", 200, {"ok": True,
                        "tool": "player_status",
                        "text": "in-world",
                        "is_error": "false"}),
         "REFUSED: feed reply is_error is not a bool\n"),
    ]
    for label, reply, want_stderr in cases:
        feed = FakeFeed(lambda tool, args, r=reply: r)
        try:
            out = run_script(["--feed", feed.url], label)
            check_eq(out.returncode, 1, label + " rc")
            check_eq(out.stdout, "", label + " stdout empty")
            if want_stderr.endswith("\n"):
                check_eq(out.stderr, want_stderr,
                         label + " exact stderr")
            else:
                check(out.stderr.startswith(want_stderr),
                      "%s stderr %r" % (label, out.stderr))
            check("Traceback" not in out.stderr,
                  label + " no traceback")
            check_eq(feed.tools(), ["player_status"],
                     label + " one call then refusal")
            feed.check_clean(label)
        finally:
            feed.close()

    # is_error on the first status drives the connect path;
    # a later in-world status passes enter on connect text.
    state = {"status": 0}

    def recovering(tool, args):
        if tool == "player_status":
            state["status"] += 1
            if state["status"] == 1:
                return ("not in-world yet", True)
            return "Player session state: in-world"
        if tool == "player_connect":
            return "connected now"
        raise AssertionError(tool)

    feed = FakeFeed(recovering)
    try:
        out = run_script(["--feed", feed.url], "is_error")
        check_eq(out.returncode, 2, "is_error recovery rc")
        check_eq(out.stdout.splitlines(), [
            "[PASS] enter: ['connected now']  "
            "(entry / limbo (fixed 2026-12-12/13))",
            "[PASS] status: "
            "['Player session state: in-world']  "
            "(seat state)",
            "INCOMPLETE: unstaged legs: walk, "
            "perceive-spawn, attack, loot, "
            "inventory-store, die-respawn. Not a PASS.",
        ], "is_error recovery exact stdout")
        check_eq(feed.tools(),
                 ["player_status", "player_connect",
                  "player_status", "player_status"],
                 "is_error recovery exact calls")
        feed.check_clean("is_error recovery")
    finally:
        feed.close()

    # Quirk pinned as-is: ok=false with is_error=false is
    # accepted; is_error is the error channel.
    feed = FakeFeed(lambda tool, args: (
        "json", 200, {"ok": False, "tool": tool,
                      "text": "Player session state: "
                              "in-world",
                      "is_error": False}))
    try:
        out = run_script(["--feed", feed.url], "ok false")
        check_eq(out.returncode, 2, "ok=false quirk rc")
        check_eq(out.stdout.splitlines()[0], ENTER_LINE,
                 "ok=false quirk enter passes")
        feed.check_clean("ok=false quirk")
    finally:
        feed.close()

    # Connection refused: bind then close to get a dead port.
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    out = run_script(
        ["--feed", "http://127.0.0.1:%d" % port],
        "connection refused")
    check_eq(out.returncode, 1, "connection refused rc")
    check_eq(out.stdout, "", "connection refused stdout")
    check(out.stderr.startswith(
        "REFUSED: feed call player_status failed: "),
        "connection refused stderr %r" % out.stderr)
    check("Connection refused" in out.stderr,
          "connection refused names cause %r" % out.stderr)
    check("Traceback" not in out.stderr,
          "connection refused no traceback")


PERCEPTION_BASE = """Perception for the player session (srv, module: m), state in-world.
Own character: Hero (resref hero, object 0x7fffffff). Own position is not streamed.
Current area: Hall (hall), landing (54.49, 34.0, 0.0), announced 9 s ago.
Characters in-world (2):
- Hero (object 0x7fffffff, class 3, reported 9 s ago)
- Other PC (object 0x7ffffffe, class 3, reported 9 s ago)
Object stream (LIVE):
- Hero object 0x7fffffff (creature) @ (54.49, 34.0) - updated 1 s ago
- object 0x7bd60555 (area) (no position reported) - updated 1 s ago
Repository items [C container] (1, 2 s ago):
- item 8512 'Helm' grid (0, 1) base_item 10
Repository items [M store] (1, 2 s ago):
- item 9001 'Torch' grid (1, 0) base_item 11
"""


def test_parse_perception_full_snapshot():
    cap = _load_capstone()
    snap = cap.parse_perception(PERCEPTION_BASE)
    check_eq(snap, {
        "own_name": "Hero",
        "own_oid": 0x7FFFFFFF,
        "landing": (54.49, 34.0),
        "character_oids": {0x7FFFFFFF, 0x7FFFFFFE},
        "creatures": [{
            "label": "Hero", "oid": 0x7FFFFFFF,
            "pos": (54.49, 34.0)}],
        "repo": {"C": [8512], "M": [9001]},
        "repo_grids": {"C": {8512: (0, 1)},
                       "M": {9001: (1, 0)}},
    }, "full snapshot pin (area object excluded, "
       "landing z dropped)")
    check_eq(cap.parse_perception(""), {
        "own_name": None, "own_oid": None,
        "landing": None, "character_oids": set(),
        "creatures": [], "repo": {}, "repo_grids": {}},
        "empty perception")
    check_eq(cap.parse_perception(None),
             cap.parse_perception(""), "None perception")

    dead = cap.parse_perception(
        "Own character: (unknown) (resref ?, object ?).\n"
        "Current area: Hall (hall), landing "
        "(.., 1.2.3, 0.0), announced 9 s ago.\n")
    check_eq((dead["own_name"], dead["own_oid"],
              dead["landing"]),
             ("(unknown)", None, None),
             "unknown own + malformed landing")

    odd = cap.parse_perception(
        "- item 1111 'Early' grid (0, 0) base_item 1\n"
        "- object 0x00000123 (creature) @ (-1.5, -2) "
        "- updated 1 s ago\n"
        "- Wolf object 0x00000124 (creature) "
        "- updated 1 s ago\n"
        "- Wolf object 0x00000124 (creature) @ (3, 4) "
        "- updated 1 s ago\n"
        "- Thing object 0x00000125 (item) @ (3, 4) "
        "- updated 1 s ago\n"
        "Repository items [R inventory] (3, 1 s ago):\n"
        "- item 0x00002140 'Hex' grid (2, 3) "
        "base_item 10\n"
        "- item 7002 'NoGrid' base_item 11\n"
        "- item 7003 'BigGrid' grid (1234567, 0) "
        "base_item 12\n"
        "- item 0x00002140 'HexAgain' grid (4, 3) "
        "base_item 10\n"
        "Object stream (LIVE):\n"
        "- item 9999 'Ghost' grid (0, 0) base_item 1\n"
        "Repository items (2, 1 s ago):\n"
        "- item 8888 'Untagged' grid (0, 0) "
        "base_item 1\n")
    check_eq(odd["creatures"], [
        {"label": None, "oid": 0x123,
         "pos": (-1.5, -2.0)},
        {"label": "Wolf", "oid": 0x124, "pos": None},
        {"label": "Wolf", "oid": 0x124,
         "pos": (3.0, 4.0)},
    ], "creature matrix: unlabelled, no-pos, duplicate "
       "kept, item kind excluded, negative coords")
    check_eq(odd["repo"], {"R": [0x2140, 7002, 7003,
                                  0x2140]},
             "repo matrix: pre-header, ghost and untagged "
             "items excluded, duplicates kept")
    check_eq(odd["repo_grids"],
             {"R": {0x2140: (4, 3)}},
             "grid matrix: hex id, no-grid and 7-digit "
             "grid record no cell, duplicate last wins")


def test_discover_spawn_matrix():
    cap = _load_capstone()
    snap = cap.parse_perception(PERCEPTION_BASE)
    base = {c["oid"] for c in snap["creatures"]}
    check_eq(cap.discover_spawn(base, snap), None,
             "no new creature")
    later = cap.parse_perception(
        PERCEPTION_BASE
        + "- Goblin object 0x00007bd6 (creature) "
          "@ (57.0, 35.0) - updated 1 s ago\n"
        + "- Other PC object 0x7ffffffe (creature) "
          "@ (55.0, 34.0) - updated 1 s ago\n")
    check_eq(cap.discover_spawn(base, later),
             {"label": "Goblin", "oid": 0x7BD6,
              "pos": (57.0, 35.0)},
             "spawn exact dict, roster PC skipped")

    def snap_of(creatures, own=10, chars=()):
        return {"own_oid": own,
                "character_oids": set(chars),
                "creatures": creatures}

    def crit(oid, label="X", pos=(1.0, 2.0)):
        return {"label": label, "oid": oid, "pos": pos}

    check_eq(cap.discover_spawn(
        {1}, snap_of([crit(2, "First"), crit(3, "Second")])),
        crit(2, "First"), "first new creature wins")
    check_eq(cap.discover_spawn(
        set(), snap_of([crit(10, "Own"), crit(11, "PC")],
                       own=10, chars={11})),
        None, "own and roster PC never spawn")
    check_eq(cap.discover_spawn(
        {5}, snap_of([crit(5, "Old"), crit(6, None, None)])),
        crit(6, None, None),
        "baseline skipped, unlabelled no-pos spawn kept")
    check_eq(cap.discover_spawn(set(), snap_of([])), None,
             "empty stream no spawn")


def _auto_handler(state, moves=None, cancel_first=False,
                  always_cancel=False):
    def handler(tool, args):
        if tool == "player_status":
            return ("Player session state: in-world "
                    "(phase: in-world)")
        if tool == "player_drive":
            state["walked"] = True
            return "Drive outcome: arrived at target"
        if tool == "player_perception":
            text = PERCEPTION_BASE
            if moves is not None:
                text += ("Repository items [R inventory]"
                         " (1, 1 s ago):\n"
                         "- item 7001 'Boots' grid (0, 0)"
                         " base_item 20\n")
            if state["walked"]:
                text += ("- Goblin object 0x00007bd6 "
                         "(creature) @ (57.0, 35.0)"
                         " - updated 1 s ago\n")
            if state["looted"]:
                if moves is None:
                    text += ("Repository items "
                             "[R inventory]"
                             " (1, 1 s ago):\n"
                             "- item 8512 'Helm' "
                             "grid (0, 0)"
                             " base_item 10\n")
                else:
                    text += ("Repository items "
                             "[R inventory]"
                             " (2, 1 s ago):\n"
                             "- item 7001 'Boots' "
                             "grid (0, 0)"
                             " base_item 20\n"
                             "- item 8512 'Helm' "
                             "grid (2, 0)"
                             " base_item 10\n")
                if state["bought"]:
                    text += ("- item 9002 'Torch' "
                             "grid (3, 0)"
                             " base_item 11\n")
            return text
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_attack":
            return ("Attack queued on the player session "
                    "(target object 0x00007bd6)\n"
                    "Queue witness: a (5, 1) UpdateObject "
                    "mask 0x42 for this creature naming "
                    "the target arrived")
        if tool == "player_inventory":
            if args["action"] == "repository_move":
                if moves is not None:
                    moves.append((args["item_id"],
                                  args["x"], args["y"]))
                if always_cancel or (
                        cancel_first and len(moves) == 1):
                    return ("Inventory repository_move "
                            "sent (item 0x00002140)\n"
                            "Reply (12, 10) naming the "
                            "item: cancel minor, "
                            "witnessed refusal")
                state["looted"] = True
                return ("Inventory repository_move sent "
                        "(item 0x00002140)\n"
                        "Reply (12, 9) naming the item "
                        "arrived")
            return "GuiInventory sent"
        if tool == "player_store":
            state["bought"] = True
            return ("Store buy sent (item 0x00002329)\n"
                    "Confirm reply (7, 3) naming the item "
                    "arrived: store gold=9")
        if tool == "player_chat":
            state["chats"] += 1
            return "" if state["chats"] == 1 else \
                "Hero has died."
        if tool in ("player_respawn", "player_connect"):
            return "respawned in-world"
        raise AssertionError(tool)
    return handler


AUTO_ARGS = ["--auto-stage", "--allow-death",
             "--spawn-wait", "2", "--stage-wait", "2",
             "--death-wait", "2", "--poll-interval", "0.05"]


def test_auto_stage_all_legs_pass_exact():
    state = {"walked": False, "looted": False,
             "bought": False, "chats": 0}
    feed = FakeFeed(_auto_handler(state))
    try:
        out = run_script(["--feed", feed.url] + AUTO_ARGS,
                         "auto-stage")
        check_eq(out.returncode, 0, "auto-stage rc")
        check_eq(out.stderr, "", "auto-stage stderr")
        check_eq(out.stdout.splitlines(), [
            ENTER_LINE,
            BASELINE_LINE,
            WALK_TARGETS_LINE,
            "[PASS] walk: "
            "['Drive outcome: arrived at target']  "
            "(native walking (DriveControl; "
            "bridge-backed move = FAIL))",
            "[PASS] perceive-spawn: new creature "
            "'Goblin' oid 0x7bd6 pos (57.0, 35.0) "
            "(absent from pre-walk baseline)  "
            "(perceive spawned creatures "
            "(issue #39, closed live 2026-12-15))",
            "[PASS] attack: ['Queue witness: a (5, 1) "
            "UpdateObject mask 0x42 for this creature "
            "naming the target arrived']  "
            "(attack melee/ranged (issue #38, closed))",
            "[PASS] status: ['Player session state: "
            "in-world (phase: in-world)']  (seat state)",
            "[PASS] loot-open: container already open: "
            "[C] repository surfaced 1 item(s)  "
            "(loot container/corpse (issue #41))",
            "[PASS] loot-take: item 8512 grid (0, 0): "
            "reply-12-9 (grid_known=False, occupied=[])  "
            "(loot container/corpse (issue #41))",
            "[PASS] loot-inventory: item 8512 gained in "
            "[R] inventory repository (baseline [])  "
            "(loot container/corpse (issue #41))",
            "[PASS] store-buy: ['Confirm reply (7, 3) "
            "naming the item arrived: store gold=9', "
            "'gained [R] item 9002 (baseline [8512])']  "
            "(inventory + store (issues #42/#40))",
            "[PASS] die: new death text in chat "
            "(baseline 0)  "
            "(death + respawn (issue #43, closed))",
            "[PASS] respawn: ['respawned in-world']  "
            "(death + respawn (issue #43, closed))",
            "CAPSTONE PASS (11/11 checks)",
        ], "auto-stage exact stdout")
        check_eq(feed.collapsed_tools(), [
            "player_status", "player_perception",
            "player_drive", "player_perception",
            "player_drive_abort", "player_attack",
            "player_status", "player_perception",
            "player_inventory", "player_perception",
            "player_inventory", "player_inventory",
            "player_inventory", "player_perception",
            "player_store", "player_inventory",
            "player_inventory", "player_perception",
            "player_chat", "player_chat",
            "player_respawn", "player_connect",
            "player_status",
        ], "auto-stage call sequence "
           "(perception polls collapsed)")
        check_eq(feed.args_for("player_drive"),
                 [{"x": 57.49, "y": 34.0}], "drive args")
        check_eq(feed.args_for("player_attack"),
                 [{"object_id": 0x7BD6, "timeout": 10.0}],
                 "attack args: proven verb, spawn oid")
        check_eq(feed.args_for("player_inventory"), [
            {"action": "gui_open"},
            {"action": "repository_move", "item_id": 8512,
             "repository_id": 0x7F000000, "x": 0, "y": 0,
             "timeout": 10.0},
            {"action": "gui_close"},
            {"action": "gui_open"},
            {"action": "gui_close"},
            {"action": "gui_open"},
        ], "inventory args: repository_move to "
           "OBJECT_INVALID at explicit grid")
        check_eq(feed.args_for("player_store"),
                 [{"action": "buy", "item_id": 9001}],
                 "store args")
        check_eq(feed.args_for("player_chat"), [{}, {}],
                 "chat baseline + death poll args")
        check_eq(feed.args_for("player_respawn"), [{}],
                 "respawn args")
        check_eq(feed.args_for("player_connect"), [{}],
                 "connect args")
        check_eq(state, {"walked": True, "looted": True,
                         "bought": True, "chats": 2},
                 "state transitions all fired")
        feed.check_clean("auto-stage")
    finally:
        feed.close()


def test_auto_stage_undiscovered_incomplete_exact():
    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_drive":
            return "Drive outcome: arrived"
        if tool == "player_perception":
            return PERCEPTION_BASE.split(
                "Repository items")[0]
        raise AssertionError(tool)

    feed = FakeFeed(handler)
    try:
        out = run_script(
            ["--feed", feed.url, "--auto-stage",
             "--spawn-wait", "0.2", "--stage-wait", "0.2",
             "--poll-interval", "0.05"], "undiscovered")
        check_eq(out.returncode, 2, "undiscovered rc")
        check_eq(out.stderr, "", "undiscovered stderr")
        check_eq(out.stdout.splitlines(), [
            ENTER_LINE,
            "auto-stage baseline: own=Hero "
            "oid=0x7fffffff landing=(54.49, 34.0) "
            "creatures=['0x7fffffff'] repo={}",
            WALK_TARGETS_LINE,
            "[PASS] walk: ['Drive outcome: arrived']  "
            "(native walking (DriveControl; "
            "bridge-backed move = FAIL))",
            "[PASS] status: "
            "['Player session state: in-world']  "
            "(seat state)",
            "INCOMPLETE: unstaged legs: perceive-spawn "
            "(no new creature streamed within "
            "spawn-wait), attack, loot, inventory-store "
            "(no [M] store repository surfaced; store "
            "must be open server-side), die-respawn. "
            "Not a PASS.",
        ], "undiscovered exact stdout")
        check_eq(feed.collapsed_tools(),
                 ["player_status", "player_perception",
                  "player_drive", "player_perception",
                  "player_status", "player_perception"],
                 "undiscovered call sequence")
        check_eq(feed.args_for("player_attack"), [],
                 "no attack without a spawn")
        feed.check_clean("undiscovered")
    finally:
        feed.close()


def test_free_inventory_grids_exact():
    cap = _load_capstone()
    grids = cap.free_inventory_grids
    check_eq(grids({(0, 0), (1, 0)}),
             [(3, 0), (4, 0), (5, 0)],
             "shadow-clear first picks exact")
    check_eq(grids({(0, 0)}, limit=60), [
        (2, 0), (3, 0), (4, 0), (5, 0), (6, 0), (7, 0),
        (8, 0), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1),
        (7, 1), (8, 1), (2, 2), (3, 2), (4, 2), (5, 2),
        (6, 2), (7, 2), (8, 2), (0, 3), (1, 3), (2, 3),
        (3, 3), (4, 3), (5, 3), (6, 3), (7, 3), (8, 3),
        (9, 0), (9, 1), (9, 2), (9, 3), (0, 4), (1, 4),
        (2, 4), (3, 4), (4, 4), (5, 4), (6, 4), (7, 4),
        (8, 4), (9, 4), (0, 5), (1, 5), (2, 5), (3, 5),
        (4, 5), (5, 5), (6, 5), (7, 5), (8, 5), (9, 5),
        (1, 0), (0, 1), (1, 1), (0, 2), (1, 2),
    ], "full ordering exact, shadowed cells last")
    check_eq(grids(set()), [(0, 0), (1, 0), (2, 0)],
             "empty inventory exact")
    check_eq(grids(set(), limit=0), [], "limit 0")
    neg = grids(set(), limit=-1)
    check_eq((len(neg), neg[0], neg[-1]),
             (59, (0, 0), (8, 5)),
             "limit -1 quirk: all-but-last slice")
    dense = {(x, y) for x in range(0, 10, 2)
             for y in range(0, 6, 3)}
    check_eq(grids(dense, limit=10), [
        (1, 0), (3, 0), (5, 0), (7, 0), (9, 0),
        (0, 1), (1, 1), (2, 1), (3, 1), (4, 1)],
        "dense fallback exact, never an occupied anchor")
    full = {(x, y) for x in range(10) for y in range(6)}
    check_eq(grids(full), [], "full page no cells")
    check_eq(grids({(20, 20)}), [(0, 0), (1, 0), (2, 0)],
             "out-of-page anchor does not shadow page")
    check_eq(grids({(1000, 1000)}),
             [(0, 0), (1, 0), (2, 0)],
             "far anchor extent capped, no hang")
    check_eq(grids(None), [(0, 0), (1, 0), (2, 0)],
             "None occupied treated empty")


def test_loot_retry_exact_moves():
    moves = []
    state = {"walked": False, "looted": False,
             "bought": False, "chats": 0}
    feed = FakeFeed(_auto_handler(
        state, moves=moves, cancel_first=True))
    try:
        out = run_script(["--feed", feed.url] + AUTO_ARGS,
                         "loot retry")
        check_eq(out.returncode, 0, "loot retry rc")
        check_eq(out.stderr, "", "loot retry stderr")
        lines = out.stdout.splitlines()
        check_eq(lines[-1], "CAPSTONE PASS (11/11 checks)",
                 "loot retry verdict line")
        check("[PASS] loot-take: item 8512 grid (2, 0): "
              "cancel-12-10; item 8512 grid (3, 0): "
              "reply-12-9 (grid_known=True, "
              "occupied=[(0, 0)])  "
              "(loot container/corpse (issue #41))"
              in lines, "loot retry exact take line %r"
              % (lines,))
        check("[PASS] loot-inventory: item 8512 gained "
              "in [R] inventory repository "
              "(baseline [7001])  "
              "(loot container/corpse (issue #41))"
              in lines, "loot retry inventory line")
        check("[PASS] store-buy: ['Confirm reply "
              "(7, 3) naming the item arrived: "
              "store gold=9', 'gained [R] item 9002 "
              "(baseline [7001, 8512])']  "
              "(inventory + store (issues #42/#40))"
              in lines, "loot retry store line")
        check_eq(moves, [(8512, 2, 0), (8512, 3, 0)],
                 "exact retry cells, occupied (0,0) "
                 "never sent")
        check_eq(feed.args_for("player_inventory"), [
            {"action": "repository_move", "item_id": 8512,
             "repository_id": 0x7F000000, "x": 2, "y": 0,
             "timeout": 10.0},
            {"action": "repository_move", "item_id": 8512,
             "repository_id": 0x7F000000, "x": 3, "y": 0,
             "timeout": 10.0},
            {"action": "gui_close"},
            {"action": "gui_open"},
            {"action": "gui_close"},
            {"action": "gui_open"},
        ], "loot retry inventory args exact, no gui_open "
           "wait when [R] known")
        feed.check_clean("loot retry")
    finally:
        feed.close()


def test_loot_retry_exhaustion_fails():
    moves = []
    state = {"walked": False, "looted": False,
             "bought": False, "chats": 0}
    feed = FakeFeed(_auto_handler(
        state, moves=moves, always_cancel=True))
    try:
        out = run_script(
            ["--feed", feed.url, "--auto-stage",
             "--spawn-wait", "2", "--stage-wait", "0.2",
             "--poll-interval", "0.05"],
            "loot exhaustion")
        check_eq(out.returncode, 1,
                 "loot exhaustion rc: FAIL beats "
                 "INCOMPLETE")
        lines = out.stdout.splitlines()
        check("[FAIL] loot-take: item 8512 grid (2, 0): "
              "cancel-12-10; item 8512 grid (3, 0): "
              "cancel-12-10; item 8512 grid (4, 0): "
              "cancel-12-10 (grid_known=True, "
              "occupied=[(0, 0)])  "
              "(loot container/corpse (issue #41))"
              in lines, "exhaustion take line %r"
              % (lines,))
        check("[FAIL] loot-inventory: no attempted item "
              "[8512] gained in [R] inventory "
              "(baseline [7001])  "
              "(loot container/corpse (issue #41))"
              in lines, "exhaustion inventory line")
        check_eq(lines[-1],
                 "INCOMPLETE: unstaged legs: die-respawn. "
                 "Not a PASS.",
                 "exhaustion final line")
        check_eq(moves,
                 [(8512, 2, 0), (8512, 3, 0),
                  (8512, 4, 0)],
                 "exhaustion exact attempt cells")
        feed.check_clean("loot exhaustion")
    finally:
        feed.close()


def test_walk_targets_matrix():
    cap = _load_capstone()
    check_eq(cap.walk_targets((52.0, 33.0), (3.0, 0.0)),
             [(55.0, 33.0), (52.0, 36.0),
              (49.0, 33.0), (52.0, 30.0)],
             "east offset rotations")
    check_eq(cap.walk_targets((0.0, 0.0), (0.0, 0.0)),
             [(0.0, 0.0)] * 4, "zero offset stays put")
    check_eq(cap.walk_targets((1, 2), (-3, 4)),
             [(-2, 6), (-3, -1), (4, -2), (5, 5)],
             "negative/non-axis offset rotations")
    check_eq(cap.walk_targets((-5.0, -5.0), (0.0, -2.0)),
             [(-5.0, -7.0), (-3.0, -5.0),
              (-5.0, -3.0), (-7.0, -5.0)],
             "negative base and offset")


def test_stuck_walk_and_attack_retry_exact():
    calls = []
    state = {"drives": 0, "attacks": 0}

    def handler(tool, args):
        calls.append(tool)
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_drive":
            state["drives"] += 1
            if state["drives"] == 1:
                return ("Drive outcome: stuck "
                        "(end (52.07, 32.89))")
            return "Drive outcome: arrived"
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_perception":
            text = PERCEPTION_BASE.split(
                "Repository items")[0]
            if state["drives"]:
                text += ("- Wolf object 0x00007bd6 "
                         "(creature) @ (57.0, 35.0)"
                         " - updated 1 s ago\n")
            return text
        if tool == "player_attack":
            state["attacks"] += 1
            if state["attacks"] == 1:
                return "No queue witness within 10 s"
            return ("Attack queued (target object "
                    "0x00007bd6)\nQueue witness: mask "
                    "0x42 naming the target arrived")
        raise AssertionError(tool)

    feed = FakeFeed(handler)
    try:
        out = run_script(
            ["--feed", feed.url, "--auto-stage",
             "--spawn-wait", "2", "--stage-wait", "0.2",
             "--poll-interval", "0.05"], "stuck walk")
        check_eq(out.returncode, 2, "stuck walk rc")
        check_eq(out.stdout.splitlines(), [
            ENTER_LINE,
            "auto-stage baseline: own=Hero "
            "oid=0x7fffffff landing=(54.49, 34.0) "
            "creatures=['0x7fffffff'] repo={}",
            WALK_TARGETS_LINE,
            "walk attempt (57.49, 34.0) did not arrive; "
            "DriveControl aborted before any retry / "
            "next leg",
            "[PASS] walk: ['Drive outcome: arrived']  "
            "(native walking (DriveControl; "
            "bridge-backed move = FAIL))",
            "[PASS] perceive-spawn: new creature "
            "'Wolf' oid 0x7bd6 pos (57.0, 35.0) "
            "(absent from pre-walk baseline)  "
            "(perceive spawned creatures "
            "(issue #39, closed live 2026-12-15))",
            "[PASS] attack: ['Queue witness: mask 0x42 "
            "naming the target arrived']  "
            "(attack melee/ranged (issue #38, closed))",
            "[PASS] status: "
            "['Player session state: in-world']  "
            "(seat state)",
            "INCOMPLETE: unstaged legs: loot, "
            "inventory-store (no [M] store repository "
            "surfaced; store must be open server-side), "
            "die-respawn. Not a PASS.",
        ], "stuck walk exact stdout")
        check_eq(feed.args_for("player_drive"),
                 [{"x": 57.49, "y": 34.0},
                  {"x": 54.49, "y": 37.0}],
                 "stuck then rotated drive args")
        non_perception = [t for t in feed.tools()
                          if t != "player_perception"]
        check_eq(non_perception, [
            "player_status", "player_drive",
            "player_drive_abort", "player_drive",
            "player_drive_abort", "player_attack",
            "player_attack", "player_status",
        ], "abort after stuck drive AND before attack, "
           "attack retried once")
        check_eq(state, {"drives": 2, "attacks": 2},
                 "stuck state counts")
        feed.check_clean("stuck walk")
    finally:
        feed.close()


def test_attack_retry_exhaustion_fails():
    state = {"attacks": 0, "drives": 0}

    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_drive":
            state["drives"] += 1
            return "Drive outcome: arrived"
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_perception":
            text = PERCEPTION_BASE.split(
                "Repository items")[0]
            if state["drives"]:
                text += ("- Wolf object 0x00007bd6 "
                         "(creature) @ (57.0, 35.0)"
                         " - updated 1 s ago\n")
            return text
        if tool == "player_attack":
            state["attacks"] += 1
            return "No queue witness within 10 s"
        raise AssertionError(tool)

    feed = FakeFeed(handler)
    try:
        out = run_script(
            ["--feed", feed.url, "--auto-stage",
             "--spawn-wait", "2", "--stage-wait", "0.2",
             "--poll-interval", "0.05"],
            "attack exhaustion")
        check_eq(out.returncode, 1,
                 "attack exhaustion rc: FAIL beats "
                 "INCOMPLETE")
        lines = out.stdout.splitlines()
        check("[FAIL] attack: "
              "['No queue witness within 10 s']  "
              "(attack melee/ranged (issue #38, closed))"
              in lines, "attack FAIL line %r" % (lines,))
        check_eq(state["attacks"], 2,
                 "exactly two attack attempts")
        check_eq(feed.args_for("player_attack"),
                 [{"object_id": 0x7BD6, "timeout": 10.0},
                  {"object_id": 0x7BD6, "timeout": 10.0}],
                 "attack exhaustion args")
        feed.check_clean("attack exhaustion")
    finally:
        feed.close()


def test_preflight_dead_own_surface_exact():
    def handler(tool, args):
        if tool == "player_status":
            return ("Player session state: in-world "
                    "(phase: in-world)")
        if tool == "player_perception":
            return ("Own character: (unknown) "
                    "(resref ?, object ?).\n"
                    "Current area: Hall (hall), landing "
                    "(54.49, 34.0, 0.0), announced "
                    "9 s ago.\n")
        raise AssertionError(tool)

    feed = FakeFeed(handler)
    try:
        out = run_script(
            ["--feed", feed.url, "--auto-stage",
             "--allow-death", "--stage-wait", "0.2",
             "--poll-interval", "0.05"], "preflight")
        check_eq(out.returncode, 2, "preflight rc")
        check_eq(out.stderr, "", "preflight stderr")
        check_eq(out.stdout.splitlines(), [
            ENTER_LINE,
            "auto-stage baseline: own=(unknown) oid=None "
            "landing=(54.49, 34.0) creatures=[] repo={}",
            "[INCOMPLETE] own-surface: own oid / "
            "landing never surfaced within "
            "--stage-wait; no walk/perceive staging "
            "consumed (#107). Reconnect until baseline "
            "own name/oid + landing verify, then "
            "re-fire.",
        ], "preflight exact stdout")
        check_eq(feed.collapsed_tools(),
                 ["player_status", "player_perception"],
                 "preflight consumed no staging calls")
        check_eq(feed.args_for("player_drive"), [],
                 "preflight never drives")
        feed.check_clean("preflight")
    finally:
        feed.close()

    cap = _load_capstone()
    ready = cap.own_surface_ready
    check_eq(ready(cap.parse_perception(PERCEPTION_BASE)),
             True, "ready on real snapshot")
    cases = [
        (None, False), ({}, False),
        ({"own_oid": None, "landing": (1.0, 2.0)}, False),
        ({"own_oid": 0x7FFFFFFF, "landing": None}, False),
        ({"own_oid": 0, "landing": (1.0, 2.0)}, False),
        ({"own_oid": 1, "landing": (0.0, 0.0)}, True),
        ({"landing": (1.0, 2.0)}, False),
        ({"own_oid": 1}, False),
        # Quirk pinned as-is: a NaN landing tuple is
        # truthy, so the gate passes it.
        ({"own_oid": 1,
          "landing": (float("nan"), 0.0)}, True),
    ]
    for snap, want in cases:
        check_eq(ready(snap), want,
                 "own_surface_ready %r" % (snap,))


TESTS = [
    test_no_bare_asserts,
    test_dry_run_exact_plan,
    test_allowlist_refuses_at_runtime,
    test_unstaged_legs_incomplete_exact,
    test_feed_failure_matrix,
    test_parse_perception_full_snapshot,
    test_discover_spawn_matrix,
    test_auto_stage_all_legs_pass_exact,
    test_auto_stage_undiscovered_incomplete_exact,
    test_free_inventory_grids_exact,
    test_loot_retry_exact_moves,
    test_loot_retry_exhaustion_fails,
    test_walk_targets_matrix,
    test_stuck_walk_and_attack_retry_exact,
    test_attack_retry_exhaustion_fails,
    test_preflight_dead_own_surface_exact,
]


def main():
    for fn in TESTS:
        fn()
    print("test_capstone_session: PASS (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
