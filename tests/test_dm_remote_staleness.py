"""Staleness detection for the DM driver daemon (#23).

The daemon rewrites a heartbeat file (pid + epoch) every
HEARTBEAT_EVERY seconds from its own thread. stale-check
reads only that file -- no socket I/O, never starts a
daemon -- so a wedged daemon is detectable by the seat
supervisor instead of stalling its status call silently.

Exit contract: 0 fresh, 3 stale, 4 missing. Missing is
never stale: no daemon yet, or a daemon predating
heartbeat support, must not be killed on that evidence.
"""
import importlib.util
import json
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "dm_remote.py"

spec = importlib.util.spec_from_file_location("dm_remote", SCRIPT)
dm_remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dm_remote)


def write_heartbeat(state_dir, pid, epoch):
    (state_dir / "heartbeat").write_text("%d %.3f\n" % (pid, epoch))


def test_classify_fresh_stale_missing():
    now = 1_000_000.0
    assert dm_remote.classify_staleness(None, now) == ("missing", None)
    verdict, age = dm_remote.classify_staleness(
        {"pid": 7, "epoch": now - 10}, now)
    assert verdict == "fresh" and age == 10
    verdict, age = dm_remote.classify_staleness(
        {"pid": 7, "epoch": now - 181}, now)
    assert verdict == "stale" and age == 181
    # Boundary: exactly max-age is still fresh.
    verdict, _ = dm_remote.classify_staleness(
        {"pid": 7, "epoch": now - 180}, now)
    assert verdict == "fresh"


def test_read_heartbeat(tmp_path):
    assert dm_remote.read_heartbeat(str(tmp_path)) is None
    write_heartbeat(tmp_path, 4242, 1234.5)
    assert dm_remote.read_heartbeat(str(tmp_path)) == {
        "pid": 4242, "epoch": 1234.5}
    (tmp_path / "heartbeat").write_text("not a heartbeat\n")
    assert dm_remote.read_heartbeat(str(tmp_path)) is None


def stale_check(tmp_path):
    cfg = tmp_path / "driver.json"
    cfg.write_text(json.dumps({
        "ssh_command": ["/bin/true"],
        "remote_launcher": "true",
        "state_dir": str(tmp_path),
    }))
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--config", str(cfg),
         "stale-check"],
        capture_output=True, text=True)


def test_stale_check_exit_codes(tmp_path):
    # Missing heartbeat: rc 4, and no daemon gets started.
    out = stale_check(tmp_path)
    assert out.returncode == 4 and "missing" in out.stdout
    assert not (tmp_path / "driver.sock").exists()

    write_heartbeat(tmp_path, 4242, time.time())
    out = stale_check(tmp_path)
    assert out.returncode == 0 and "fresh" in out.stdout

    write_heartbeat(tmp_path, 4242, time.time() - 3600)
    out = stale_check(tmp_path)
    assert out.returncode == 3 and "stale" in out.stdout
