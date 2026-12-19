"""#290 witness binding: legs must not PASS on unbound
substring / not-error / pre-existing-state evidence."""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "capstone_session.py"
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_capstone_session import _fake_feed, _load_capstone  # noqa: E402


def _run(handler, *extra):
    srv = _fake_feed(handler)
    try:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}",
             "--stage-wait", "0.2", "--spawn-wait", "0.2",
             "--death-wait", "0.2", "--poll-interval", "0.05",
             *extra],
            capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()


def test_connect_not_in_world_fails_enter():
    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: limbo"
        if tool == "player_connect":
            return "Connect sent, no error"
        raise AssertionError(tool)
    out = _run(handler)
    assert out.returncode == 1, out.stdout
    assert "[FAIL] enter" in out.stdout


def test_spawn_name_in_chat_only_fails_perceive():
    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_perception":
            return "Chat: a Goblin died over there\n"
        raise AssertionError(tool)
    out = _run(handler, "--spawn-name", "Goblin")
    assert out.returncode == 1, out.stdout
    assert "[FAIL] perceive-spawn" in out.stdout


def test_zero_spawn_wait_reads_once():
    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_perception":
            return ("- Goblin object 0x00007bd6 (creature)"
                    " @ (57.0, 35.0) - updated 1 s ago\n")
        raise AssertionError(tool)
    out = _run(handler, "--spawn-name", "Goblin",
               "--spawn-wait", "0")
    assert "[PASS] perceive-spawn" in out.stdout, out.stdout


def test_unbound_attack_witness_fails():
    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_drive_abort":
            return "AbortDriveControl sent"
        if tool == "player_attack":
            # Witness phrase, but for a different target.
            return ("Attack queued (target object "
                    "0x00009999)\nQueue witness: mask 0x42 "
                    "naming the target arrived")
        raise AssertionError(tool)
    out = _run(handler, "--attack-target-id", "31606")
    assert "[FAIL] attack" in out.stdout, out.stdout


def test_preexisting_inventory_item_fails_loot_inventory():
    perc = ("Repository items [R inventory] (1, 1 s ago):\n"
            "- item 8512 'Helm' grid (0, 0) base_item 10\n")

    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_perception":
            return perc
        if tool == "player_inventory":
            if args["action"] == "repository_move":
                return ("Inventory repository_move sent "
                        "(item 0x00002140)\n"
                        "Reply (12, 9) naming the item "
                        "arrived")
            return "GuiInventory sent"
        raise AssertionError(tool)
    out = _run(handler, "--loot-item-id", "8512")
    assert "[FAIL] loot-inventory" in out.stdout, out.stdout


def test_store_confirm_without_inventory_gain_fails():
    perc = ("Repository items [R inventory] (1, 1 s ago):\n"
            "- item 7001 'Boots' grid (0, 0) base_item 20\n")

    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_perception":
            return perc
        if tool == "player_store":
            return ("Store buy sent (item 0x00002329)\n"
                    "Confirm reply (7, 3) naming the item "
                    "arrived: store gold=9")
        if tool == "player_inventory":
            return "GuiInventory sent"
        raise AssertionError(tool)
    out = _run(handler, "--store-item-id", "9001")
    assert "[FAIL] store-buy" in out.stdout, out.stdout


def test_historical_death_text_fails_die():
    def handler(tool, args):
        if tool == "player_status":
            return "Player session state: in-world"
        if tool == "player_chat":
            return "Hero has died."
        raise AssertionError(tool)
    out = _run(handler, "--allow-death")
    assert "[FAIL] die" in out.stdout, out.stdout
    assert "[PASS] respawn" not in out.stdout


def test_respawn_without_in_world_fails():
    state = {"chats": 0, "respawned": False}

    def handler(tool, args):
        if tool == "player_status":
            return ("Player session state: limbo"
                    if state["respawned"] else
                    "Player session state: in-world")
        if tool == "player_chat":
            state["chats"] += 1
            return "" if state["chats"] == 1 else \
                "Hero has died."
        if tool == "player_respawn":
            state["respawned"] = True
            return "Respawn sent"
        if tool == "player_connect":
            return "Connect sent, no error"
        raise AssertionError(tool)
    out = _run(handler, "--allow-death")
    assert "[PASS] die" in out.stdout, out.stdout
    assert "[FAIL] respawn" in out.stdout, out.stdout


def test_item_line_after_nonrepo_section_not_attributed():
    cap = _load_capstone()
    snap = cap.parse_perception(
        "Repository items [C container] (1, 2 s ago):\n"
        "- item 8512 'Helm' grid (0, 1) base_item 10\n"
        "Object stream (LIVE):\n"
        "- item 9999 'Ghost' grid (0, 0) base_item 10\n")
    assert snap["repo"] == {"C": [8512]}, snap["repo"]
