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
