import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "capstone_session.py"


def test_dry_run_lists_all_legs_and_no_dm_verbs():
    out = subprocess.run([sys.executable, str(SCRIPT), "--dry-run"],
                         capture_output=True, text=True)
    assert out.returncode == 0
    for leg in ("enter", "walk", "perceive-spawn", "attack",
                "loot", "inventory-store", "die-respawn"):
        assert leg in out.stdout
    assert "dm_" not in out.stdout.split("allowlist")[1]


def test_allowlist_refuses_dm_tools():
    src = SCRIPT.read_text()
    assert "REFUSED" in src and "not a player tool" in src
    assert '"dm_spawn"' not in src and '"dm_jump"' not in src


def test_unstaged_legs_report_incomplete_not_pass():
    import http.server
    import json
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            assert req["tool"].startswith("player_"), req
            body = json.dumps({
                "ok": True, "tool": req["tool"],
                "text": "Player session state: in-world",
                "is_error": False}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}"],
            capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    assert out.returncode == 2, out.stdout
    assert "[PASS] enter" in out.stdout
    assert "INCOMPLETE" in out.stdout
    for leg in ("walk", "perceive-spawn", "attack", "loot",
                "inventory-store", "die-respawn"):
        assert leg in out.stdout.split("INCOMPLETE")[1]
    assert "CAPSTONE PASS" not in out.stdout


def test_attack_and_loot_legs_use_proven_verbs():
    src = SCRIPT.read_text()
    assert '"player_attack"' in src
    assert "repository_move" in src
    assert "0x7F000000" in src


def _load_capstone():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "capstone_session", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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


def test_parse_perception_and_discover_spawn():
    cap = _load_capstone()
    snap = cap.parse_perception(PERCEPTION_BASE)
    assert snap["own_name"] == "Hero"
    assert snap["own_oid"] == 0x7FFFFFFF
    assert snap["landing"] == (54.49, 34.0)
    assert snap["repo"] == {"C": [8512], "M": [9001]}
    base = {c["oid"] for c in snap["creatures"]}
    assert cap.discover_spawn(base, snap) is None
    later = cap.parse_perception(
        PERCEPTION_BASE
        + "- Goblin object 0x00007bd6 (creature) @ (57.0, 35.0)"
          " - updated 1 s ago\n"
        + "- Other PC object 0x7ffffffe (creature) @ (55.0, 34.0)"
          " - updated 1 s ago\n")
    spawn = cap.discover_spawn(base, later)
    assert spawn["oid"] == 0x7BD6 and spawn["label"] == "Goblin"


def _fake_feed(handler):
    import http.server
    import json
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            assert req["tool"].startswith("player_"), req
            text = handler(req["tool"], req.get("args") or {})
            body = json.dumps(
                {"ok": True, "tool": req["tool"],
                 "text": text, "is_error": False}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_auto_stage_single_run_all_legs_pass():
    state = {"walked": False, "looted": False,
             "bought": False, "chats": 0}

    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world (phase: in-world)"
        if tool == "player_drive":
            assert (args["x"], args["y"]) == (57.49, 34.0), args
            state["walked"] = True
            return "Drive outcome: arrived at target"
        if tool == "player_perception":
            text = PERCEPTION_BASE
            if state["walked"]:
                text += ("- Goblin object 0x00007bd6 (creature)"
                         " @ (57.0, 35.0) - updated 1 s ago\n")
            if state["looted"]:
                text += ("Repository items [R inventory]"
                         " (1, 1 s ago):\n"
                         "- item 8512 'Helm' grid (0, 0)"
                         " base_item 10\n")
                if state["bought"]:
                    text += ("- item 9002 'Torch' grid (1, 0)"
                             " base_item 11\n")
            return text
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_attack":
            assert args["object_id"] == 0x7BD6, args
            assert args["timeout"] == 10.0, args
            return ("Attack queued on the player session "
                    "(target object 0x00007bd6)\n"
                    "Queue witness: a (5, 1) UpdateObject "
                    "mask 0x42 for this creature naming "
                    "the target arrived")
        if tool == "player_inventory":
            if args["action"] == "repository_move":
                assert args["item_id"] == 8512, args
                assert args["repository_id"] == 0x7F000000
                # Explicit destination grid, never the
                # tool-default (0, 0) by omission (#107).
                assert "x" in args and "y" in args, args
                assert args["timeout"] == 10.0, args
                state["looted"] = True
                return ("Inventory repository_move sent "
                        "(item 0x00002140)\n"
                        "Reply (12, 9) naming the item "
                        "arrived")
            return "GuiInventory sent"
        if tool == "player_store":
            assert args["item_id"] == 9001, args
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

    srv = _fake_feed(handler)
    try:
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}",
             "--auto-stage", "--allow-death",
             "--spawn-wait", "2", "--stage-wait", "2",
             "--death-wait", "2", "--poll-interval", "0.05"],
            capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    assert out.returncode == 0, out.stdout + out.stderr
    for leg in ("enter", "walk", "perceive-spawn", "attack",
                "loot-open", "loot-take", "loot-inventory",
                "store-buy", "die", "respawn"):
        assert f"[PASS] {leg}" in out.stdout, out.stdout
    assert "CAPSTONE PASS" in out.stdout


def test_auto_stage_undiscovered_legs_incomplete():
    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_drive":
            return "Drive outcome: arrived"
        if tool == "player_perception":
            # No spawn, no container, no store ever surfaces.
            return PERCEPTION_BASE.split("Repository items")[0]
        raise AssertionError(tool)

    srv = _fake_feed(handler)
    try:
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}",
             "--auto-stage", "--spawn-wait", "0.2",
             "--stage-wait", "0.2", "--poll-interval", "0.05"],
            capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    assert out.returncode == 2, out.stdout + out.stderr
    assert "INCOMPLETE" in out.stdout
    for leg in ("perceive-spawn", "attack", "loot",
                "inventory-store", "die-respawn"):
        assert leg in out.stdout.split("INCOMPLETE")[1]
    assert "CAPSTONE PASS" not in out.stdout


def test_parse_repo_grids_and_free_inventory_grids():
    # #107 manual run shape: container item + inventory with
    # (0, 0) already occupied. The take must not default to
    # the occupied anchor.
    cap = _load_capstone()
    snap = cap.parse_perception(
        PERCEPTION_BASE
        + "Repository items [R inventory] (2, 1 s ago):\n"
        + "- item 7001 'Boots' grid (0, 0) base_item 20\n"
        + "- item 7002 'Rope' grid (1, 0) base_item 21\n")
    assert snap["repo"]["R"] == [7001, 7002]
    assert snap["repo_grids"]["R"] == {
        7001: (0, 0), 7002: (1, 0)}
    assert snap["repo_grids"]["C"] == {8512: (0, 1)}
    cells = cap.free_inventory_grids({(0, 0), (1, 0)})
    assert (0, 0) not in cells and (1, 0) not in cells
    # Footprint shadow (2026-12-16 wart): perception
    # shows anchors only, so (2, 0) -- the old first
    # pick -- may be covered by a 2-wide item anchored
    # at (1, 0). First pick clears every possible 2x3
    # shadow; shadowed cells rank after unshadowed.
    assert cells[0] == (3, 0), cells
    assert (2, 0) not in cells, cells
    one = cap.free_inventory_grids({(0, 0)}, limit=60)
    assert one[0] == (2, 0), one
    assert one.index((2, 0)) < one.index((1, 0)), one
    assert one.index((2, 0)) < one.index((0, 1)), one
    # Dense fallback: every free anchor shadowed still
    # returns free anchors (attempt + retry beats no
    # attempt), never an occupied anchor.
    dense = {(x, y) for x in range(0, 10, 2)
             for y in range(0, 6, 3)}
    cells = cap.free_inventory_grids(dense, limit=10)
    assert cells and not (set(cells) & dense), cells
    assert cap.free_inventory_grids(set())[0] == (0, 0)
    full = {(x, y) for x in range(10) for y in range(6)}
    assert cap.free_inventory_grids(full) == []


def test_loot_take_retries_after_cancel_at_free_grid():
    # First repository_move cancels (12, 10); the leg must
    # retry at another free cell and record both attempts,
    # never sending the occupied (0, 0) default.
    moves = []
    state = {"walked": False, "looted": False,
             "bought": False, "chats": 0}

    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world (phase: in-world)"
        if tool == "player_drive":
            state["walked"] = True
            return "Drive outcome: arrived at target"
        if tool == "player_perception":
            text = PERCEPTION_BASE
            text += ("Repository items [R inventory]"
                     " (1, 1 s ago):\n"
                     "- item 7001 'Boots' grid (0, 0)"
                     " base_item 20\n")
            if state["walked"]:
                text += ("- Goblin object 0x00007bd6 (creature)"
                         " @ (57.0, 35.0) - updated 1 s ago\n")
            if state["looted"]:
                text += ("Repository items [R inventory]"
                         " (2, 1 s ago):\n"
                         "- item 7001 'Boots' grid (0, 0)"
                         " base_item 20\n"
                         "- item 8512 'Helm' grid (2, 0)"
                         " base_item 10\n")
            if state["bought"]:
                text += ("- item 9002 'Torch' grid (3, 0)"
                         " base_item 11\n")
            return text
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_attack":
            return ("Attack queued (target object "
                    "0x00007bd6)\nQueue witness: mask 0x42 "
                    "naming the target arrived")
        if tool == "player_inventory":
            if args["action"] == "repository_move":
                moves.append((args["item_id"],
                              args["x"], args["y"]))
                assert (args["x"], args["y"]) != (0, 0), args
                if len(moves) == 1:
                    return ("Inventory repository_move sent "
                            "(item 0x00002140)\n"
                            "Reply (12, 10) naming the item: "
                            "cancel minor, witnessed refusal")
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

    srv = _fake_feed(handler)
    try:
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}",
             "--auto-stage", "--allow-death",
             "--spawn-wait", "2", "--stage-wait", "2",
             "--death-wait", "2", "--poll-interval", "0.05"],
            capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    assert out.returncode == 0, out.stdout + out.stderr
    assert "[PASS] loot-take" in out.stdout, out.stdout
    assert "cancel-12-10" in out.stdout, out.stdout
    assert "reply-12-9" in out.stdout, out.stdout
    assert len(moves) == 2 and moves[0][1:] != moves[1][1:]


def test_walk_targets_rotate_offset():
    cap = _load_capstone()
    assert cap.walk_targets((52.0, 33.0), (3.0, 0.0)) == [
        (55.0, 33.0), (52.0, 36.0), (49.0, 33.0), (52.0, 30.0)]


def test_stuck_walk_aborts_retries_then_attack_retries():
    # 14:10 rig shape: first drive stuck, first attack no
    # (5,1) witness. Script must abort the Drive node,
    # retry a rotated walk target, abort before attack,
    # and retry the attack once.
    calls = []
    state = {"drives": 0, "attacks": 0}

    def handler(tool, args):
        calls.append(tool)
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_drive":
            state["drives"] += 1
            if state["drives"] == 1:
                assert (args["x"], args["y"]) == (57.49, 34.0)
                return "Drive outcome: stuck (end (52.07, 32.89))"
            assert (args["x"], args["y"]) == (54.49, 37.0), args
            return "Drive outcome: arrived"
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_perception":
            text = PERCEPTION_BASE.split("Repository items")[0]
            if state["drives"]:
                text += ("- Wolf object 0x00007bd6 (creature)"
                         " @ (57.0, 35.0) - updated 1 s ago\n")
            return text
        if tool == "player_attack":
            state["attacks"] += 1
            if state["attacks"] == 1:
                return "No queue witness within 10 s"
            return ("Attack queued (target object "
                    "0x00007bd6)\nQueue witness: mask 0x42 "
                    "naming the target arrived")
        raise AssertionError(tool)

    srv = _fake_feed(handler)
    try:
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}",
             "--auto-stage", "--spawn-wait", "2",
             "--stage-wait", "0.2", "--poll-interval", "0.05"],
            capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    assert "[PASS] walk" in out.stdout, out.stdout
    assert "[PASS] perceive-spawn" in out.stdout, out.stdout
    assert "[PASS] attack" in out.stdout, out.stdout
    assert state == {"drives": 2, "attacks": 2}
    # Abort after stuck drive AND before attack.
    assert calls.count("player_drive_abort") == 2, calls
    assert out.returncode == 2  # loot/store/death unstaged


def test_auto_stage_preflight_dead_own_surface_exits_2():
    # #107: own=(unknown) oid=None baseline must exit 2
    # before any walk/perceive staging is consumed
    calls = []

    def handler(tool, args):
        calls.append(tool)
        if tool == "player_status":
            return "Player session state: in-world (phase: in-world)"
        if tool == "player_perception":
            return ("Own character: (unknown) (resref ?, "
                    "object ?).\n"
                    "Current area: Hall (hall), landing "
                    "(54.49, 34.0, 0.0), announced 9 s ago.\n")
        raise AssertionError(tool)

    srv = _fake_feed(handler)
    try:
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}",
             "--auto-stage", "--allow-death",
             "--stage-wait", "0.2", "--poll-interval", "0.05"],
            capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    assert out.returncode == 2, out.stdout + out.stderr
    assert "[INCOMPLETE] own-surface" in out.stdout, out.stdout
    assert "auto-stage baseline" in out.stdout, out.stdout
    assert "player_drive" not in calls, calls
    cap = _load_capstone()
    assert cap.own_surface_ready(
        cap.parse_perception(PERCEPTION_BASE)) is True
    assert cap.own_surface_ready(
        {"own_oid": None, "landing": (1.0, 2.0)}) is False
    assert cap.own_surface_ready(
        {"own_oid": 0x7FFFFFFF, "landing": None}) is False
