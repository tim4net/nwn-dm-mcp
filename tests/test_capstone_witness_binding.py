#!/usr/bin/env python3
"""#290 witness binding: legs must not PASS on unbound
substring / not-error / pre-existing-state evidence.

Run: python3 tests/test_capstone_witness_binding.py
     python3 -O tests/test_capstone_witness_binding.py

Audit-hardened (#569): every verdict goes through check() /
check_eq() with an explicit counter, so the verdict survives
python3 -O (the old bare asserts vanished there, and a plain
run executed nothing at all: no standalone runner); an AST
self-check pins zero bare asserts in this file. Every FAIL
leg is paired with a bound positive control in the same
fixture shape, stdout is pinned as exact line lists with
stderr and exit code per scenario (no substring verdicts, no
opposite-verdict coexistence), and the recording FakeFeed
from test_capstone_session pins the exact collapsed call
sequence and full args per scenario, so spawn name, attack
target, loot item and store item are verified as sent and
the zero-spawn-wait reads-once claim is counted. Handler
exceptions are captured by FakeFeed and asserted on the test
thread instead of dying on the server thread. Per-leg
identity matrices cover enter phases, perceive label shapes,
attack witness binding, loot pre-existing / wrong-oid /
cancel / silent-gain, store confirm binding and gain
identity, and die baseline counting; parse_perception gets
exact snapshot dicts for repository attribution.

Accepted quirks pinned as-is so a change is a visible diff:
spawn-name matching is a case-insensitive substring of the
creature label (Goblinoid matches Goblin) and ignores the
streamed age; the attack witness does not verify the mask
value, only the bound oid plus the anchored witness line;
a silent loot attempt that nevertheless gains the item
passes loot-inventory while loot-take FAILs; any newly
gained [R] item passes store-buy (the bought item surfaces
under a fresh oid), while a duplicate of a baseline item
does not count as a gain; duplicate CLI wait flags are
last-wins (argparse), pinned by the reads-once count.
"""
import ast
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "capstone_session.py"
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_capstone_session import FakeFeed, _load_capstone  # noqa: E402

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


IN_WORLD = "Player session state: in-world"
ENTER_PASS = ("[PASS] enter: seat already in-world "
              "(no reconnect)  "
              "(entry / limbo (fixed 2026-12-12/13))")
ENTER_FAIL = ("[FAIL] enter: connect did not reach "
              "session state: in-world  "
              "(entry / limbo (fixed 2026-12-12/13))")
STATUS_PASS = ("[PASS] status: "
               "['Player session state: in-world']  "
               "(seat state)")
PERCEIVE_ROW = ("(perceive spawned creatures "
                "(issue #39, closed live 2026-12-15))")
ATTACK_ROW = "(attack melee/ranged (issue #38, closed))"
LOOT_ROW = "(loot container/corpse (issue #41))"
STORE_ROW = "(inventory + store (issues #42/#40))"
DIE_ROW = "(death + respawn (issue #43, closed))"


def incomplete(legs):
    return ("INCOMPLETE: unstaged legs: " + legs
            + ". Not a PASS.")


INC_ALL = incomplete(
    "walk, perceive-spawn, attack, loot, "
    "inventory-store, die-respawn")
INC_ATTACK = incomplete(
    "walk, perceive-spawn, loot, inventory-store, "
    "die-respawn")
INC_PERCEIVE = incomplete(
    "walk, loot, inventory-store, die-respawn")
INC_LOOT = incomplete(
    "walk, perceive-spawn, attack, inventory-store, "
    "die-respawn")
INC_STORE = incomplete(
    "walk, perceive-spawn, attack, loot, die-respawn")
INC_DIE = incomplete(
    "walk, perceive-spawn, attack, loot, inventory-store")


def run_case(label, handler, extra, want_rc, want_lines,
             want_calls, want_args, stage="0", spawn="0",
             death="0", perc_count=None, perc_min=None,
             want_errors=()):
    feed = FakeFeed(handler)
    try:
        start = time.time()
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--feed", feed.url,
             "--stage-wait", stage, "--spawn-wait", spawn,
             "--death-wait", death, "--poll-interval", "0.05",
             *extra],
            capture_output=True, text=True, timeout=60)
        elapsed = time.time() - start
    finally:
        feed.close()
    check(elapsed < 25.0,
          "%s elapsed %.2fs over bound" % (label, elapsed))
    check_eq(out.returncode, want_rc, label + " rc")
    check_eq(out.stderr, "", label + " stderr")
    check_eq(out.stdout.splitlines(), want_lines,
             label + " exact stdout")
    check_eq(feed.collapsed_tools(), want_calls,
             label + " collapsed call sequence")
    check_eq([(c[2], c[3]) for c in feed.calls
              if c[2] != "player_perception"],
             want_args, label + " non-perception args")
    check_eq({(c[0], c[1], c[4]) for c in feed.calls},
             {("POST", "/call", "application/json")},
             label + " request shapes")
    check_eq(feed.errors, list(want_errors),
             label + " feed errors captured on test thread")
    perc = len(feed.args_for("player_perception"))
    if perc_count is not None:
        check_eq(perc, perc_count,
                 label + " perception read count")
    if perc_min is not None:
        check(perc >= perc_min,
              "%s perception reads %d under %d"
              % (label, perc, perc_min))
    return feed


def status_only(tool, args):
    if tool == "player_status":
        return IN_WORLD
    raise AssertionError(tool)


def test_no_bare_asserts_and_script_pinned():
    tree = ast.parse(pathlib.Path(__file__).read_text())
    bare = [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(bare, [], "zero bare asserts in this file")
    check(SCRIPT.is_file(), "capstone script exists %s"
          % SCRIPT)
    check_eq(SCRIPT.name, "capstone_session.py",
             "script name pinned")
    check(callable(FakeFeed), "recording FakeFeed imported")
    check(callable(_load_capstone), "capstone loader imported")


def test_enter_matrix():
    # Already in-world: no connect, status leg, all unstaged.
    run_case(
        "enter already in-world", status_only, [], 2,
        [ENTER_PASS, STATUS_PASS, INC_ALL],
        ["player_status", "player_status"],
        [("player_status", {}), ("player_status", {})],
        perc_count=0)
    # Limbo / connecting / not-in-world all FAIL enter after
    # a not-error connect; stage-wait 0 means exactly one
    # post-connect status poll.
    for phase in ("limbo", "connecting", "not in-world",
                  "character-select"):
        def handler(tool, args, phase=phase):
            if tool == "player_status":
                return "Player session state: " + phase
            if tool == "player_connect":
                return "Connect sent, no error"
            raise AssertionError(tool)
        run_case(
            "enter " + phase, handler, [], 1,
            [ENTER_FAIL,
             "CAPSTONE FAIL at enter; no leg can stage."],
            ["player_status", "player_connect",
             "player_status"],
            [("player_status", {}), ("player_connect", {}),
             ("player_status", {})],
            perc_count=0)
    # Connect is_error: no status poll at all.
    def connect_error(tool, args):
        if tool == "player_status":
            return "Player session state: limbo"
        if tool == "player_connect":
            return ("connect refused", True)
        raise AssertionError(tool)
    run_case(
        "enter connect error", connect_error, [], 1,
        [ENTER_FAIL,
         "CAPSTONE FAIL at enter; no leg can stage."],
        ["player_status", "player_connect"],
        [("player_status", {}), ("player_connect", {})],
        perc_count=0)
    # Positive control: limbo, connect, then in-world passes
    # enter on the connect evidence line.
    state = {"status": 0}

    def recovering(tool, args):
        if tool == "player_status":
            state["status"] += 1
            if state["status"] == 1:
                return "Player session state: limbo"
            return IN_WORLD
        if tool == "player_connect":
            return "Connect sent, no error"
        raise AssertionError(tool)
    run_case(
        "enter via connect", recovering, [], 2,
        ["[PASS] enter: ['Connect sent, no error']  "
         "(entry / limbo (fixed 2026-12-12/13))",
         STATUS_PASS, INC_ALL],
        ["player_status", "player_connect",
         "player_status", "player_status"],
        [("player_status", {}), ("player_connect", {}),
         ("player_status", {}), ("player_status", {})],
        perc_count=0)


GOBLIN_LINE = ("- Goblin object 0x00007bd6 (creature) "
               "@ (57.0, 35.0) - updated 1 s ago\n")
ATTACK_BOUND = ("Attack queued (target object "
                "0x00007bd6)\nQueue witness: mask 0x42 "
                "naming the target arrived")
ATTACK_PASS_LINE = ("[PASS] attack: ['Queue witness: "
                    "mask 0x42 naming the target "
                    "arrived']  " + ATTACK_ROW)


def perceive_handler(perc_text, attack_reply=ATTACK_BOUND):
    def handler(tool, args):
        if tool == "player_status":
            return IN_WORLD
        if tool == "player_perception":
            return perc_text
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_attack":
            return attack_reply
        raise AssertionError(tool)
    return handler


def test_perceive_matrix():
    fail_lines = [
        ENTER_PASS,
        "[FAIL] perceive-spawn: spawn never streamed to "
        "seat (issue #39)  " + PERCEIVE_ROW,
        "CAPSTONE FAIL at perceive-spawn; attack/loot "
        "legs would need a bought oid = rescue."]
    # Chat-only, wrong-name creature, and item-name shapes
    # never stream a creature label: FAIL, early return, no
    # status/attack calls.
    for label, perc in (
            ("chat only", "Chat: a Goblin died over there\n"),
            ("wrong name",
             "- Wolf object 0x00007bd6 (creature) "
             "@ (57.0, 35.0) - updated 1 s ago\n"),
            ("item name",
             "Repository items [C container] "
             "(1, 1 s ago):\n"
             "- item 8512 'Goblin' grid (0, 0) "
             "base_item 10\n"),
            ("empty", "")):
        run_case(
            "perceive " + label, perceive_handler(perc),
            ["--spawn-name", "Goblin"], 1, fail_lines,
            ["player_status", "player_perception"],
            [("player_status", {})], perc_count=1)
    # Bound positives: exact label, lowercase label, and
    # the pinned substring quirk (Goblinoid), plus a stale
    # streamed age which the parse ignores. Each positive
    # stages the attack leg on the spawn oid 31702.
    for label, perc, shown in (
            ("exact", GOBLIN_LINE, "Goblin"),
            ("lowercase",
             "- goblin object 0x00007bd6 (creature) "
             "@ (57.0, 35.0) - updated 1 s ago\n", "goblin"),
            ("substring quirk",
             "- Goblinoid object 0x00007bd6 (creature) "
             "@ (57.0, 35.0) - updated 1 s ago\n",
             "Goblinoid"),
            ("stale age quirk",
             "- Goblin object 0x00007bd6 (creature) "
             "@ (57.0, 35.0) - updated 999 s ago\n",
             "Goblin")):
        run_case(
            "perceive " + label, perceive_handler(perc),
            ["--spawn-name", "Goblin"], 2,
            [ENTER_PASS,
             "[PASS] perceive-spawn: creature '%s' oid "
             "0x7bd6 in perception  " % shown
             + PERCEIVE_ROW,
             ATTACK_PASS_LINE, STATUS_PASS, INC_PERCEIVE],
            ["player_status", "player_perception",
             "player_drive_abort", "player_attack",
             "player_status"],
            [("player_status", {}),
             ("player_drive_abort", {}),
             ("player_attack",
              {"object_id": 31702, "timeout": 10.0}),
             ("player_status", {})],
            perc_count=1)
    # Zero spawn-wait reads exactly once (counted), and a
    # duplicate --spawn-wait is last-wins: the harness
    # passes 5 first, the extra 0 must win or the read
    # count and elapsed bound blow up.
    run_case(
        "zero spawn wait reads once, duplicate last-wins",
        perceive_handler(GOBLIN_LINE),
        ["--spawn-name", "Goblin", "--spawn-wait", "0"],
        2,
        [ENTER_PASS,
         "[PASS] perceive-spawn: creature 'Goblin' oid "
         "0x7bd6 in perception  " + PERCEIVE_ROW,
         ATTACK_PASS_LINE, STATUS_PASS, INC_PERCEIVE],
        ["player_status", "player_perception",
         "player_drive_abort", "player_attack",
         "player_status"],
        [("player_status", {}),
         ("player_drive_abort", {}),
         ("player_attack",
          {"object_id": 31702, "timeout": 10.0}),
         ("player_status", {})],
        spawn="5", perc_count=1)


def attack_handler(replies):
    state = {"attacks": 0}

    def handler(tool, args):
        if tool == "player_status":
            return IN_WORLD
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_attack":
            reply = replies[min(state["attacks"],
                                len(replies) - 1)]
            state["attacks"] += 1
            return reply
        raise AssertionError(tool)
    return handler


def test_attack_matrix():
    bound = ("Attack queued (target object 0x00007b76)\n"
             "Queue witness: mask 0x42 naming the target "
             "arrived")
    witness_line = ("Queue witness: mask 0x42 naming the "
                    "target arrived")
    cases = [
        # label, replies, rc, verdict line, attack count
        ("bound positive", [bound], 2,
         "[PASS] attack: ['%s']  " % witness_line
         + ATTACK_ROW, 1),
        ("wrong target oid",
         ["Attack queued (target object 0x00009999)\n"
          + witness_line], 1,
         "[FAIL] attack: ['%s']  " % witness_line
         + ATTACK_ROW, 2),
        ("oid without witness",
         ["Attack queued (target object 0x00007b76)\n"
          "No queue witness within 10 s"], 1,
         "[FAIL] attack: ['No queue witness within "
         "10 s']  " + ATTACK_ROW, 2),
        ("witness without oid", [witness_line], 1,
         "[FAIL] attack: ['%s']  " % witness_line
         + ATTACK_ROW, 2),
        ("mask value unverified quirk",
         ["Attack queued (target object 0x00007b76)\n"
          "Queue witness: mask 0x00 naming the target "
          "arrived"], 2,
         "[PASS] attack: ['Queue witness: mask 0x00 "
         "naming the target arrived']  " + ATTACK_ROW, 1),
        ("is_error bound text",
         [(bound, True)], 1,
         "[FAIL] attack: ['%s']  " % witness_line
         + ATTACK_ROW, 2),
        ("retry then bound",
         ["No queue witness within 10 s", bound], 2,
         "[PASS] attack: ['%s']  " % witness_line
         + ATTACK_ROW, 2),
        ("empty reply", [""], 1,
         "[FAIL] attack: no reply  " + ATTACK_ROW, 2),
    ]
    for label, replies, rc, line, count in cases:
        run_case(
            "attack " + label, attack_handler(replies),
            ["--attack-target-id", "31606"], rc,
            [ENTER_PASS, line, STATUS_PASS, INC_ATTACK],
            ["player_status", "player_drive_abort"]
            + ["player_attack"] * count
            + ["player_status"],
            [("player_status", {}),
             ("player_drive_abort", {})]
            + [("player_attack",
                {"object_id": 31606, "timeout": 10.0})]
            * count
            + [("player_status", {})],
            perc_count=0)


def repo_r(items):
    lines = ["Repository items [R inventory] "
             "(%d, 1 s ago):" % len(items)]
    for oid, name, grid in items:
        lines.append("- item %d '%s' grid (%d, %d) "
                     "base_item 10"
                     % (oid, name, grid[0], grid[1]))
    return "\n".join(lines) + "\n"


LOOT_BOUND = ("Inventory repository_move sent "
              "(item 0x00002140)\n"
              "Reply (12, 9) naming the item arrived")
MOVE = {"action": "repository_move", "item_id": 8512,
        "repository_id": 0x7F000000, "timeout": 10.0}


def loot_handler(baseline, after, move_reply):
    state = {"moved": False}

    def handler(tool, args):
        if tool == "player_status":
            return IN_WORLD
        if tool == "player_perception":
            return after if state["moved"] else baseline
        if tool == "player_inventory":
            if args["action"] == "repository_move":
                state["moved"] = True
                return move_reply
            return "GuiInventory sent"
        raise AssertionError(tool)
    return handler


def loot_case(label, handler, rc, take_line, inv_line,
              move_cells, perc_count=None, perc_min=None):
    moves = [dict(MOVE, x=x, y=y) for x, y in move_cells]
    run_case(
        label, handler, ["--loot-item-id", "8512"], rc,
        [ENTER_PASS, STATUS_PASS, take_line, inv_line,
         INC_LOOT],
        ["player_status", "player_status",
         "player_inventory", "player_perception"]
        + ["player_inventory"] * (len(moves) + 2)
        + ["player_perception"],
        [("player_status", {}), ("player_status", {}),
         ("player_inventory", {"action": "gui_open"})]
        + [("player_inventory", m) for m in moves]
        + [("player_inventory", {"action": "gui_close"}),
           ("player_inventory", {"action": "gui_open"})],
        stage="0.2", perc_count=perc_count,
        perc_min=perc_min)


def test_loot_matrix():
    boots = [(7001, "Boots", (0, 0))]
    helm = (8512, "Helm", (2, 0))
    # Bound positive: gain after the move passes both legs.
    loot_case(
        "loot bound positive",
        loot_handler(repo_r(boots), repo_r(boots + [helm]),
                     LOOT_BOUND),
        2,
        "[PASS] loot-take: item 8512 grid (2, 0): "
        "reply-12-9 (grid_known=True, "
        "occupied=[(0, 0)])  " + LOOT_ROW,
        "[PASS] loot-inventory: item 8512 gained in [R] "
        "inventory repository (baseline [7001])  "
        + LOOT_ROW,
        [(2, 0)], perc_count=2)
    # Pre-existing item: take reply is bound, but the item
    # was already held, so loot-inventory FAILs.
    loot_case(
        "loot pre-existing",
        loot_handler(repo_r([(8512, "Helm", (0, 0))]),
                     repo_r([(8512, "Helm", (0, 0))]),
                     LOOT_BOUND),
        1,
        "[PASS] loot-take: item 8512 grid (2, 0): "
        "reply-12-9 (grid_known=True, "
        "occupied=[(0, 0)])  " + LOOT_ROW,
        "[FAIL] loot-inventory: no attempted item [8512] "
        "gained in [R] inventory (baseline [8512])  "
        + LOOT_ROW,
        [(2, 0)], perc_min=3)
    # Wrong-oid witness: silent attempts across all three
    # cells, and no gain, both legs FAIL.
    loot_case(
        "loot wrong oid silent",
        loot_handler(repo_r(boots), repo_r(boots),
                     "Inventory repository_move sent "
                     "(item 0x00009999)\n"
                     "Reply (12, 9) naming the item "
                     "arrived"),
        1,
        "[FAIL] loot-take: item 8512 grid (2, 0): "
        "silent; item 8512 grid (3, 0): silent; "
        "item 8512 grid (4, 0): silent "
        "(grid_known=True, occupied=[(0, 0)])  "
        + LOOT_ROW,
        "[FAIL] loot-inventory: no attempted item [8512] "
        "gained in [R] inventory (baseline [7001])  "
        + LOOT_ROW,
        [(2, 0), (3, 0), (4, 0)], perc_min=3)
    # Silent attempt that nevertheless gains: take FAILs,
    # inventory PASSes (pinned quirk).
    loot_case(
        "loot silent but gained quirk",
        loot_handler(repo_r(boots), repo_r(boots + [helm]),
                     "Inventory repository_move sent "
                     "(item 0x00009999)\n"
                     "Reply (12, 9) naming the item "
                     "arrived"),
        1,
        "[FAIL] loot-take: item 8512 grid (2, 0): "
        "silent; item 8512 grid (3, 0): silent; "
        "item 8512 grid (4, 0): silent "
        "(grid_known=True, occupied=[(0, 0)])  "
        + LOOT_ROW,
        "[PASS] loot-inventory: item 8512 gained in [R] "
        "inventory repository (baseline [7001])  "
        + LOOT_ROW,
        [(2, 0), (3, 0), (4, 0)], perc_count=2)
    # Cancel replies exhaust the three cells.
    loot_case(
        "loot cancel exhaustion",
        loot_handler(repo_r(boots), repo_r(boots),
                     "Inventory repository_move sent "
                     "(item 0x00002140)\n"
                     "Reply (12, 10) naming the item: "
                     "cancel minor, witnessed refusal"),
        1,
        "[FAIL] loot-take: item 8512 grid (2, 0): "
        "cancel-12-10; item 8512 grid (3, 0): "
        "cancel-12-10; item 8512 grid (4, 0): "
        "cancel-12-10 (grid_known=True, "
        "occupied=[(0, 0)])  " + LOOT_ROW,
        "[FAIL] loot-inventory: no attempted item [8512] "
        "gained in [R] inventory (baseline [7001])  "
        + LOOT_ROW,
        [(2, 0), (3, 0), (4, 0)], perc_min=3)
    # Gain of a different oid is not the attempted item.
    loot_case(
        "loot different oid gain",
        loot_handler(repo_r(boots),
                     repo_r(boots + [(9999, "Ghost",
                                      (2, 0))]),
                     LOOT_BOUND),
        1,
        "[PASS] loot-take: item 8512 grid (2, 0): "
        "reply-12-9 (grid_known=True, "
        "occupied=[(0, 0)])  " + LOOT_ROW,
        "[FAIL] loot-inventory: no attempted item [8512] "
        "gained in [R] inventory (baseline [7001])  "
        + LOOT_ROW,
        [(2, 0)], perc_min=3)
    # [R] never surfaces: grid unknown, corner cells, take
    # bound on the first, inventory never witnessed.
    loot_case(
        "loot repo never surfaces",
        loot_handler("Object stream (LIVE):\n",
                     "Object stream (LIVE):\n", LOOT_BOUND),
        1,
        "[PASS] loot-take: item 8512 grid (0, 0): "
        "reply-12-9 (grid_known=False, occupied=[])  "
        + LOOT_ROW,
        "[FAIL] loot-inventory: no attempted item [8512] "
        "gained in [R] inventory (baseline [])  "
        + LOOT_ROW,
        [(0, 0)], perc_min=3)


STORE_BOUND = ("Store buy sent (item 0x00002329)\n"
               "Confirm reply (7, 3) naming the item "
               "arrived: store gold=9")
CONFIRM_LINE = ("Confirm reply (7, 3) naming the item "
                "arrived: store gold=9")


def store_handler(baseline, after, buy_reply):
    state = {"bought": False}

    def handler(tool, args):
        if tool == "player_status":
            return IN_WORLD
        if tool == "player_perception":
            return after if state["bought"] else baseline
        if tool == "player_store":
            state["bought"] = True
            return buy_reply
        if tool == "player_inventory":
            return "GuiInventory sent"
        raise AssertionError(tool)
    return handler


def store_case(label, handler, rc, line, confirmed,
               perc_count=None, perc_min=None):
    calls = ["player_status", "player_status",
             "player_perception", "player_store"]
    args = [("player_status", {}), ("player_status", {}),
            ("player_store",
             {"action": "buy", "item_id": 9001})]
    if confirmed:
        calls += ["player_inventory", "player_inventory",
                  "player_perception"]
        args += [("player_inventory",
                  {"action": "gui_close"}),
                 ("player_inventory",
                  {"action": "gui_open"})]
    run_case(
        label, handler, ["--store-item-id", "9001"], rc,
        [ENTER_PASS, STATUS_PASS, line, INC_STORE],
        calls, args, stage="0.2", perc_count=perc_count,
        perc_min=perc_min)


def test_store_matrix():
    boots = [(7001, "Boots", (0, 0))]
    # Bound positive: confirm plus a gained item (fresh
    # oid 9002) passes.
    store_case(
        "store bound positive",
        store_handler(repo_r(boots),
                      repo_r(boots + [(9002, "Torch",
                                       (3, 0))]),
                      STORE_BOUND),
        2,
        "[PASS] store-buy: ['%s', 'gained [R] item 9002 "
        "(baseline [7001])']  " % CONFIRM_LINE
        + STORE_ROW,
        True, perc_count=2)
    # Confirm without gain FAILs.
    store_case(
        "store confirm no gain",
        store_handler(repo_r(boots), repo_r(boots),
                      STORE_BOUND),
        1,
        "[FAIL] store-buy: ['%s', 'gained [R] item None "
        "(baseline [7001])']  " % CONFIRM_LINE
        + STORE_ROW,
        True, perc_min=3)
    # Any newly gained item counts, even an unrelated oid
    # (pinned quirk: the bought item surfaces fresh).
    store_case(
        "store any new item quirk",
        store_handler(repo_r(boots),
                      repo_r(boots + [(1234, "Other",
                                       (3, 0))]),
                      STORE_BOUND),
        2,
        "[PASS] store-buy: ['%s', 'gained [R] item 1234 "
        "(baseline [7001])']  " % CONFIRM_LINE
        + STORE_ROW,
        True, perc_count=2)
    # A duplicate of a baseline item is not a gain (set
    # difference), even with a bound confirm.
    store_case(
        "store duplicate baseline no gain",
        store_handler(repo_r(boots),
                      repo_r(boots + [(7001, "Boots",
                                       (3, 0))]),
                      STORE_BOUND),
        1,
        "[FAIL] store-buy: ['%s', 'gained [R] item None "
        "(baseline [7001])']  " % CONFIRM_LINE
        + STORE_ROW,
        True, perc_min=3)
    # Wrong-oid confirm: not confirmed, no inventory
    # refresh calls at all.
    store_case(
        "store wrong oid confirm",
        store_handler(repo_r(boots),
                      repo_r(boots + [(9002, "Torch",
                                       (3, 0))]),
                      "Store buy sent (item 0x00009999)\n"
                      + CONFIRM_LINE),
        1,
        "[FAIL] store-buy: ['%s']  " % CONFIRM_LINE
        + STORE_ROW,
        False, perc_count=1)
    # Oid without the confirm witness line.
    store_case(
        "store oid no confirm",
        store_handler(repo_r(boots), repo_r(boots),
                      "Store buy sent (item 0x00002329)\n"
                      "Store gold changed"),
        1,
        "[FAIL] store-buy: ['Store gold changed']  "
        + STORE_ROW,
        False, perc_count=1)
    # is_error bound confirm is not confirmed.
    store_case(
        "store is_error confirm",
        store_handler(repo_r(boots), repo_r(boots),
                      (STORE_BOUND, True)),
        1,
        "[FAIL] store-buy: ['%s']  " % CONFIRM_LINE
        + STORE_ROW,
        False, perc_count=1)


def die_handler(baseline_chat, poll_chat,
                respawn_reply="Respawn sent",
                connect_reply="Connect sent, no error",
                status_after=IN_WORLD):
    state = {"chats": 0, "respawned": False}

    def handler(tool, args):
        if tool == "player_status":
            return status_after if state["respawned"] \
                else IN_WORLD
        if tool == "player_chat":
            state["chats"] += 1
            return baseline_chat if state["chats"] == 1 \
                else poll_chat
        if tool == "player_respawn":
            state["respawned"] = True
            return respawn_reply
        if tool == "player_connect":
            return connect_reply
        raise AssertionError(tool)
    return handler


def test_die_respawn_matrix():
    # Historical death text: baseline already carries it,
    # no new text, die FAILs and respawn never stages.
    for label, baseline, poll, base_count in (
            ("historical", "Hero has died.",
             "Hero has died.", 1),
            ("duplicate historical",
             "Hero died. Hero died.",
             "Hero died. Hero died.", 2),
            ("undead word boundary", "",
             "An undead rises in the crypt.", 0),
            ("ordinary chat", "hello", "still alive here",
             0)):
        run_case(
            "die " + label, die_handler(baseline, poll),
            ["--allow-death"], 1,
            [ENTER_PASS, STATUS_PASS,
             "[FAIL] die: no new death text in chat "
             "(baseline %d)  " % base_count + DIE_ROW,
             INC_DIE],
            ["player_status", "player_status",
             "player_chat", "player_chat"],
            [("player_status", {}), ("player_status", {}),
             ("player_chat", {}), ("player_chat", {})],
            perc_count=0)
    # Bound positives: new death text over baseline 0 and
    # over a duplicate-death baseline 2, respawn back
    # in-world.
    for label, baseline, poll, base_count in (
            ("new death", "", "Hero has died.", 0),
            ("third death", "Hero died. Hero died.",
             "Hero died. Hero died. Hero DIED.", 2)):
        run_case(
            "die " + label, die_handler(baseline, poll),
            ["--allow-death"], 2,
            [ENTER_PASS, STATUS_PASS,
             "[PASS] die: new death text in chat "
             "(baseline %d)  " % base_count + DIE_ROW,
             "[PASS] respawn: ['Connect sent, no "
             "error']  " + DIE_ROW,
             INC_DIE],
            ["player_status", "player_status",
             "player_chat", "player_chat",
             "player_respawn", "player_connect",
             "player_status"],
            [("player_status", {}), ("player_status", {}),
             ("player_chat", {}), ("player_chat", {}),
             ("player_respawn", {}),
             ("player_connect", {}),
             ("player_status", {})],
            perc_count=0)
    # Respawn without in-world FAILs; stage-wait 0 means
    # exactly one post-respawn status poll.
    run_case(
        "respawn limbo",
        die_handler("", "Hero has died.",
                    status_after="Player session state: "
                                 "limbo"),
        ["--allow-death"], 1,
        [ENTER_PASS, STATUS_PASS,
         "[PASS] die: new death text in chat "
         "(baseline 0)  " + DIE_ROW,
         "[FAIL] respawn: respawn/connect did not reach "
         "session state: in-world  " + DIE_ROW,
         INC_DIE],
        ["player_status", "player_status", "player_chat",
         "player_chat", "player_respawn",
         "player_connect", "player_status"],
        [("player_status", {}), ("player_status", {}),
         ("player_chat", {}), ("player_chat", {}),
         ("player_respawn", {}), ("player_connect", {}),
         ("player_status", {})],
        perc_count=0)
    # Respawn / connect is_error: no status poll, FAIL.
    for label, kwargs in (
            ("respawn error",
             {"respawn_reply": ("respawn refused", True)}),
            ("connect error",
             {"connect_reply": ("connect refused", True)})):
        run_case(
            label,
            die_handler("", "Hero has died.", **kwargs),
            ["--allow-death"], 1,
            [ENTER_PASS, STATUS_PASS,
             "[PASS] die: new death text in chat "
             "(baseline 0)  " + DIE_ROW,
             "[FAIL] respawn: respawn/connect did not "
             "reach session state: in-world  " + DIE_ROW,
             INC_DIE],
            ["player_status", "player_status",
             "player_chat", "player_chat",
             "player_respawn", "player_connect"],
            [("player_status", {}), ("player_status", {}),
             ("player_chat", {}), ("player_chat", {}),
             ("player_respawn", {}),
             ("player_connect", {})],
            perc_count=0)


def test_handler_errors_captured():
    # An unexpected tool no longer dies on the server
    # thread: FakeFeed records it, the script sees an
    # is_error reply, and this test asserts the exact
    # captured errors. Spawn positive stages attack; the
    # handler raises on abort and both attack attempts.
    def handler(tool, args):
        if tool == "player_status":
            return IN_WORLD
        if tool == "player_perception":
            return GOBLIN_LINE
        raise AssertionError(tool)
    run_case(
        "handler error captured", handler,
        ["--spawn-name", "Goblin"], 1,
        [ENTER_PASS,
         "[PASS] perceive-spawn: creature 'Goblin' oid "
         "0x7bd6 in perception  " + PERCEIVE_ROW,
         "[FAIL] attack: ['handler error']  "
         + ATTACK_ROW,
         STATUS_PASS, INC_PERCEIVE],
        ["player_status", "player_perception",
         "player_drive_abort", "player_attack",
         "player_attack", "player_status"],
        [("player_status", {}),
         ("player_drive_abort", {}),
         ("player_attack",
          {"object_id": 31702, "timeout": 10.0}),
         ("player_attack",
          {"object_id": 31702, "timeout": 10.0}),
         ("player_status", {})],
        perc_count=1,
        want_errors=[
            "handler player_drive_abort: "
            "AssertionError: player_drive_abort",
            "handler player_attack: "
            "AssertionError: player_attack",
            "handler player_attack: "
            "AssertionError: player_attack"])


def test_bound_witness_unit():
    cap = _load_capstone()
    bound = cap.bound_witness
    atk = cap._ATTACK_WITNESS_RE
    check_eq(bound("target 0x00007b76\nQueue witness: "
                   "naming the target", 31606, atk), True,
             "bound witness exact")
    check_eq(bound("target 0X00007B76\nQueue witness: "
                   "naming the target", 31606, atk), True,
             "bound witness oid case-insensitive")
    check_eq(bound("target 0x00007b76 Queue witness: "
                   "naming the target", 31606, atk), False,
             "witness line must anchor at line start")
    check_eq(bound("target 0x7b76\nQueue witness: "
                   "naming the target", 31606, atk), False,
             "short oid hex does not bind")
    check_eq(bound(None, 31606, atk), False,
             "None text does not bind")
    check_eq(bound("", 31606, atk), False,
             "empty text does not bind")
    check_eq(bound("item 0x00002140\nReply (12, 9) "
                   "naming the item", 8512,
                   cap._LOOT_WITNESS_RE), True,
             "loot witness exact")
    check_eq(bound("item 0x00002140\nReply (12, 10) "
                   "naming the item", 8512,
                   cap._LOOT_WITNESS_RE), False,
             "loot cancel reply is not the witness")
    check_eq(bound("item 0x00002329\nConfirm reply "
                   "(7, 3) naming the item", 9001,
                   cap._STORE_WITNESS_RE), True,
             "store witness exact")
    check_eq(bound("item 0x00002329\nConfirm reply "
                   "(7, 4) naming the item", 9001,
                   cap._STORE_WITNESS_RE), False,
             "store wrong confirm pair does not bind")


def test_parse_perception_attribution():
    cap = _load_capstone()
    snap = cap.parse_perception(
        "Repository items [C container] (1, 2 s ago):\n"
        "- item 8512 'Helm' grid (0, 1) base_item 10\n"
        "Object stream (LIVE):\n"
        "- item 9999 'Ghost' grid (0, 0) base_item 10\n")
    check_eq(snap, {
        "own_name": None, "own_oid": None,
        "landing": None, "character_oids": set(),
        "creatures": [], "repo": {"C": [8512]},
        "repo_grids": {"C": {8512: (0, 1)}}},
        "item after non-repo section not attributed, "
        "exact snapshot")
    # Full attribution matrix: pre-section item dropped,
    # R/I/M tags, duplicate oids kept, section re-entry
    # appends, untagged section drops its items, CRLF and
    # malformed lines tolerated.
    text = (
        "- item 1111 'Early' grid (0, 0) base_item 1\r\n"
        "Repository items [R inventory] (2, 1 s ago):\r\n"
        "- item 7001 'Boots' grid (0, 0) base_item 20\r\n"
        "- item 7001 'Boots' grid (1, 0) base_item 20\r\n"
        "garbage line without colon\r\n"
        "- item 7002 'AfterGarbage' grid (2, 0) "
        "base_item 20\r\n"
        "Repository items [I inspected] (1, 1 s ago):\n"
        "- item 8001 'Seen' grid (0, 0) base_item 5\n"
        "Repository items [M store] (1, 1 s ago):\n"
        "- item 9001 'Torch' grid (1, 0) base_item 11\n"
        "Repository items (1, 1 s ago):\n"
        "- item 8888 'Untagged' grid (0, 0) base_item 1\n"
        "Repository items [R inventory] (1, 1 s ago):\n"
        "- item 8512 'Helm' grid (3, 0) base_item 10\n"
        "- not an item line\n"
        "- item 9999 'Ghost' grid (4, 0) base_item 10\n")
    snap = cap.parse_perception(text)
    check_eq(snap["repo"],
             {"R": [7001, 7001, 7002, 8512],
              "I": [8001], "M": [9001]},
             "repo attribution matrix exact")
    check_eq(snap["repo_grids"],
             {"R": {7001: (1, 0), 7002: (2, 0),
                    8512: (3, 0)},
              "I": {8001: (0, 0)}, "M": {9001: (1, 0)}},
             "repo grids matrix exact, duplicate last "
             "grid wins, ghost after list line dropped")
    check_eq(snap["creatures"], [],
             "no creatures in repo-only text")
    check_eq(cap.parse_perception(""), {
        "own_name": None, "own_oid": None,
        "landing": None, "character_oids": set(),
        "creatures": [], "repo": {}, "repo_grids": {}},
        "empty perception exact snapshot")


TESTS = [
    test_no_bare_asserts_and_script_pinned,
    test_enter_matrix,
    test_perceive_matrix,
    test_attack_matrix,
    test_loot_matrix,
    test_store_matrix,
    test_die_respawn_matrix,
    test_handler_errors_captured,
    test_bound_witness_unit,
    test_parse_perception_attribution,
]


def main():
    for fn in TESTS:
        fn()
    print("test_capstone_witness_binding: PASS "
          "(%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
