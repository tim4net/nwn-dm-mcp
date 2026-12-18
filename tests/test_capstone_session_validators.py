"""capstone_session desk audit (#107): malformed perception
must not crash the witness, substring witnesses must not
false-PASS, a FAILED leg must not hide behind INCOMPLETE,
and CLI/feed inputs are validated before any leg runs."""
import http.server
import importlib.util
import json
import pathlib
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "capstone_session.py"


def _load():
    spec = importlib.util.spec_from_file_location(
        "capstone_session", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_malformed_floats_do_not_crash_parse():
    cap = _load()
    for txt in ("landing (.., 34.0,",
                "landing (1.2.3, 4,",
                "- Goblin object 0x1234 (creature) @ (.., 5)"):
        snap = cap.parse_perception(txt)
        assert snap["landing"] is None
    snap = cap.parse_perception("landing (54.49, 34.0, 0.0),")
    assert snap["landing"] == (54.49, 34.0)


def test_giant_ids_and_grid_bounded():
    cap = _load()
    snap = cap.parse_perception(
        "Repository items [R inventory] (1, x):\n"
        "- item " + "9" * 5000 + " grid (1, 1)\n"
        "- item 5 grid (200000, 200000) base_item 1\n")
    # giant decimal id line is not staging evidence;
    # the sane item still parses
    assert snap["repo"]["R"] == [5]
    start = time.time()
    cells = cap.free_inventory_grids({(200000, 200000)})
    assert time.time() - start < 5
    assert cells and cells[0] == (0, 0)


def test_enter_and_death_witnesses_anchored():
    cap = _load()
    assert cap._ENTER_RE.search(
        "Player session state: in-world (phase: in-world)")
    assert not cap._ENTER_RE.search(
        "Player session state: not in-world (phase: limbo)")
    assert cap._DEATH_RE.search("You are dead.")
    assert cap._DEATH_RE.search("Hero died")
    assert not cap._DEATH_RE.search("the undead stir")


def _fake_feed(handler):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            text, is_error = handler(req["tool"])
            body = json.dumps(
                {"ok": True, "tool": req["tool"],
                 "text": text, "is_error": is_error}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever,
                     daemon=True).start()
    return srv


def _run(srv, *extra):
    try:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--feed",
             f"http://127.0.0.1:{srv.server_address[1]}",
             *extra],
            capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()


def test_not_in_world_status_does_not_pass_enter():
    calls = []

    def handler(tool):
        calls.append(tool)
        if tool == "player_status":
            return ("Player session state: not in-world "
                    "(phase: limbo)", False)
        return ("connect refused", True)

    out = _run(_fake_feed(handler))
    assert "player_connect" in calls
    assert "[FAIL] enter" in out.stdout
    assert out.returncode == 1


def test_failed_leg_not_masked_by_incomplete():
    def handler(tool):
        if tool == "player_status":
            return "Player session state: in-world", False
        if tool == "player_drive":
            return "Drive outcome: stuck", False
        return "ok", False

    out = _run(_fake_feed(handler), "--walk-to", "1", "2")
    assert "[FAIL] walk" in out.stdout
    assert "INCOMPLETE" in out.stdout
    assert out.returncode == 1, out.stdout


def test_cli_inputs_validated():
    for extra in (["--poll-interval", "-1"],
                  ["--poll-interval", "0"],
                  ["--spawn-wait", "nan"],
                  ["--stage-wait", "inf"],
                  ["--walk-to", "nan", "2"],
                  ["--attack-target-id", "0"],
                  ["--loot-item-id", "-5"],
                  ["--store-item-id", "4294967296"],
                  ["--spawn-name", "  "]):
        out = subprocess.run(
            [sys.executable, str(SCRIPT), *extra],
            capture_output=True, text=True, timeout=30)
        assert out.returncode == 2, (extra, out.stdout,
                                     out.stderr)
        assert "Traceback" not in out.stderr


def test_feed_scheme_and_dead_feed_refused_cleanly():
    out = subprocess.run(
        [sys.executable, str(SCRIPT), "--feed",
         "file:///etc/passwd"],
        capture_output=True, text=True, timeout=30)
    assert out.returncode != 0
    assert "REFUSED" in out.stdout + out.stderr
    assert "Traceback" not in out.stderr
    # dead feed: bind then close a port
    srv = http.server.HTTPServer(("127.0.0.1", 0),
                                 http.server.BaseHTTPRequestHandler)
    port = srv.server_address[1]
    srv.server_close()
    out = subprocess.run(
        [sys.executable, str(SCRIPT), "--feed",
         f"http://127.0.0.1:{port}"],
        capture_output=True, text=True, timeout=30)
    assert out.returncode != 0
    assert "REFUSED: feed call" in out.stdout + out.stderr
    assert "Traceback" not in out.stderr
