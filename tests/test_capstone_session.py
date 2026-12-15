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
