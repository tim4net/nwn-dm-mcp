#!/usr/bin/env python3
"""HTTP transport tests for the MCP server.

Covers:
  - the HTTP transport refuses to start without NWN_MCP_TOKEN
  - /health answers without auth; everything else needs the
    bearer token (401 without it, 401 with a wrong one)
  - initialize / tools/list / dm_status over HTTP POST
  - dm_connect treats port 5121 like any other port: against a
    dead target it fails with a network error, never a refusal

Run: python3 tests/test_http.py
(HYDROGEN_LIB must point at a pre-overhaul build for the
dm_connect leg; without it that leg is skipped.)
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "test-token-not-a-real-secret"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def post(port, obj, token=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/mcp",
        data=json.dumps(obj).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    if token is not None:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, {}


def raw_post(port, declared_length, body=b"", extra=b""):
    """POST /mcp over HTTP/1.1 with a caller-chosen
    Content-Length, which urllib will not fake. Reads to
    EOF, so a refusal that leaves the kept-alive
    connection open (unread body still on it) times out
    instead of answering. Returns (status, doc)."""
    req = (f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           f"Content-Type: application/json\r\n"
           f"Authorization: Bearer {TOKEN}\r\n"
           ).encode("utf-8") + extra + (
           f"Content-Length: {declared_length}\r\n\r\n"
           ).encode("utf-8") + body
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.sendall(req)
        chunks = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, payload = b"".join(chunks).partition(b"\r\n\r\n")
    status = int(head.split(b" ", 2)[1])
    return status, json.loads(payload.decode("utf-8"))


def wait_health(port, proc, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early: {proc.returncode}")
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/health",
                    timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("server did not come up")


def spawn(port, env_extra):
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.join(ROOT, "src")
    env.update(env_extra)
    return subprocess.Popen(
        [sys.executable, "-m", "nwn_dm_mcp", "--http",
         "--bind", "127.0.0.1", "--http-port", str(port)],
        env=env, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)


def main():
    # 1. No token configured: the transport refuses to start.
    port = free_port()
    proc = spawn(port, {"NWN_MCP_TOKEN": ""})
    rc = proc.wait(timeout=15)
    assert rc == 2, f"expected exit 2 without token, got {rc}"
    print("no-token startup refusal: PASS")

    # 2. With a token: auth gate + JSON-RPC surface.
    port = free_port()
    proc = spawn(port, {"NWN_MCP_TOKEN": TOKEN})
    try:
        wait_health(port, proc)
        code, _ = post(port, {"jsonrpc": "2.0", "id": 1,
                              "method": "ping"})
        assert code == 401, code
        code, _ = post(port, {"jsonrpc": "2.0", "id": 1,
                              "method": "ping"}, token="wrong")
        assert code == 401, code
        print("bearer auth gate: PASS")

        code, resp = post(port, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26",
                       "capabilities": {},
                       "clientInfo": {"name": "test",
                                      "version": "0"}}}, TOKEN)
        assert code == 200 and \
            resp["result"]["serverInfo"]["name"] == "nwn-dm-mcp", resp
        code, resp = post(port, {"jsonrpc": "2.0", "id": 2,
                                 "method": "tools/list"}, TOKEN)
        names = {t["name"] for t in resp["result"]["tools"]}
        assert names == {
            "dm_connect", "dm_disconnect", "dm_status", "dm_who",
            "dm_roster", "dm_say", "dm_chat", "dm_jump", "dm_spawn",
            "dm_give",
            "dm_freeze", "dm_inspect", "dm_perception",
            "player_connect", "player_disconnect", "player_status",
            "player_say", "player_chat", "player_invite",
            "player_accept", "player_shout", "player_tell", "player_perception",
            "player_move", "player_level_up", "player_create",
            "player_use", "player_examine", "player_dialog",
            "player_dialog_reply", "player_attack", "player_rest",
            "player_cast", "player_cast_spell_like",
            "player_resolve_tag",
            "player_memorize", "player_container",
            "player_pickup",
            "player_store", "player_inventory",
            "player_party_list", "player_party_leave",
            "player_party_kick", "player_party_say",
            "player_follow",
            "player_unmemorize", "player_respawn",
            "player_lock", "player_unlock",
            "player_toggle_mode", "player_use_skill",
            "player_use_feat", "player_trade",
            "player_drive", "player_drive_abort",
            # deployed-13 port (#24)
            "dm_runscript", "dm_setvar", "dm_heal", "dm_kill",
            "dm_goto", "dm_select", "player_follow_drive",
            "player_party_transfer", "player_door_state",
            "player_area_loaded_reanswer",
            # QuickChat builder (PR #156); this list was
            # not updated then, so test_http failed on
            # main d657ea2 until 2026-12-16.
            "player_quickchat",
        }, names
        code, resp = post(port, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "dm_status", "arguments": {}}}, TOKEN)
        text = resp["result"]["content"][0]["text"]
        assert "disconnected" in text, text
        print("http initialize/tools/status: PASS")

        # 2b. Declared body length is refused pre-read
        # (#107, seat_feed /call cap one layer in): over
        # the 1 MiB cap with no body ever sent - a handler
        # that tried to read it would park instead of
        # answering - plus negative, non-numeric, and
        # chunked shapes. All keep the existing
        # 400/-32700 parse-error shape, and raw_post
        # reading to EOF proves the connection closes so
        # the unread body cannot poison keep-alive.
        for declared, extra in (
                (1024 * 1024 + 1, b""),
                (10 ** 12, b""),
                (-1, b""),
                ("banana", b""),
                (0, b"Transfer-Encoding: chunked\r\n")):
            code, resp = raw_post(port, declared, extra=extra)
            assert code == 400, (declared, code, resp)
            assert resp["error"]["code"] == -32700, resp
        # A body exactly at the cap is still a legal
        # request (JSON plus trailing whitespace padding);
        # it answers 200, and the server is unharmed after
        # the refusals above.
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 9,
             "method": "ping"}).encode("utf-8")
        body += b" " * (1024 * 1024 - len(body))
        # raw_post reads to EOF; ask for close so the
        # legal 200 does not sit on keep-alive.
        code, resp = raw_post(
            port, len(body), body,
            extra=b"Connection: close\r\n")
        assert code == 200 and resp["id"] == 9, resp
        code, resp = post(port, {"jsonrpc": "2.0", "id": 10,
                                 "method": "ping"}, TOKEN)
        assert code == 200 and resp["id"] == 10, resp
        print("http content-length cap: PASS")

        # 3. Port 5121 is a normal port: a connect attempt to a
        # dead target fails on the network, not on a refusal.
        if os.environ.get("HYDROGEN_LIB"):
            with tempfile.TemporaryDirectory() as td:
                pw = os.path.join(td, "pw")
                with open(pw, "w") as f:
                    f.write("dummy-password\n")
                ini = os.path.join(td, "cdkey.ini")
                with open(ini, "w") as f:
                    # Synthetic 41-char stored-key shape (#339).
                    f.write("[CDKEY]\nKey1=ABCDE-12345-FGHIJ-"
                            "67890-KLMNP-QRSTU-VWXYZ\n")
                flood = os.path.join(td, "flood.txt")
                with open(flood, "w") as f:
                    f.write("4d00000000ffff0a00010003700100\n")
                code, resp = post(port, {
                    "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                    "params": {"name": "dm_connect", "arguments": {
                        "host": "127.0.0.1", "port": 5121,
                        "account": "dm", "public_id": "DUMMYID0",
                        "password_file": pw, "cdkey_ini": ini,
                        "flood_file": flood}}}, TOKEN)
                result = resp["result"]
                text = result["content"][0]["text"]
                assert result.get("isError"), text
                assert "refus" not in text.lower(), text
                print("port 5121 normal connect path: PASS "
                      f"(network failure as expected: {text[:60]}...)")
        else:
            print("port 5121 connect leg: SKIPPED (no HYDROGEN_LIB)")
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    print("test_http: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
