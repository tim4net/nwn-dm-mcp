#!/usr/bin/env python3
"""Minimal JSON-RPC stdio client that drives the MCP server.

Modes:
  smoke   initialize + tools/list + dm_status + an unconfigured
          bridge call (server must run WITHOUT NWN_BRIDGE_DB)
  bridge  the four bridge tools (server env must set
          NWN_BRIDGE_DB to a scratch file)
  e2e     full wire flow against a test server: dm_connect
          (args from NWN_TEST_* env), dm_status, dm_who, dm_say,
          hold NWN_TEST_HOLD seconds (default 30), dm_disconnect

The server is spawned as [python, -m, nwn_dm_mcp] inheriting this
process's environment (set PYTHONPATH, HYDROGEN_LIB, NWN_* first).
"""
import json
import os
import subprocess
import sys
import time

EXPECTED_TOOLS = {"dm_connect", "dm_disconnect", "dm_status",
                  "dm_who", "dm_roster", "dm_say", "dm_chat",
                  "dm_jump", "dm_spawn", "dm_freeze",
                  "dm_inspect", "player_connect",
                  "player_create", "player_disconnect",
                  "player_status", "player_say", "player_chat",
                  "player_shout", "player_tell",
                  "player_level_up", "player_perception",
                  "player_move", "player_use", "player_rest",
                  "player_invite", "player_accept"}


class Client:
    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "nwn_dm_mcp"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, bufsize=1)
        self._id = 0

    def send(self, method, params=None, notify=False):
        self._id += 1
        msg = {"jsonrpc": "2.0", "method": method}
        if not notify:
            msg["id"] = self._id
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        if notify:
            return None
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("server closed stdout")
        return json.loads(line)

    def call(self, tool, args=None):
        resp = self.send("tools/call", {"name": tool,
                                        "arguments": args or {}})
        result = resp["result"]
        text = result["content"][0]["text"]
        return text, result.get("isError", False)

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=10)


def show(label, text, is_error=False):
    flag = " [isError]" if is_error else ""
    print(f"--- {label}{flag}\n{text}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "smoke"
    c = Client()
    resp = c.send("initialize", {
        "protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "mcp-test-client", "version": "0"}})
    assert resp["result"]["serverInfo"]["name"] == "nwn-dm-mcp", resp
    c.send("notifications/initialized", notify=True)
    resp = c.send("tools/list")
    names = {t["name"] for t in resp["result"]["tools"]}
    assert names == EXPECTED_TOOLS, names
    print(f"initialize + tools/list: PASS ({len(names)} tools)")

    if mode == "smoke":
        text, err = c.call("dm_status")
        show("dm_status", text, err)
        assert "disconnected" in text
        text, err = c.call("dm_inspect", {"target_tag": "x"})
        show("dm_inspect (no bridge configured)", text, err)
        assert err and "No bridge DB configured" in text
        print("smoke mode: PASS")
    elif mode == "bridge":
        calls = [
            ("dm_jump", {"target_tag": "wp_entry"}),
            ("dm_spawn", {"resref": "nw_goblin",
                          "location": "area1:1:2:3"}),
            ("dm_freeze", {"target_tag": "boss_01"}),
            ("dm_inspect", {"target_tag": "door_01"}),
        ]
        for tool, args in calls:
            text, err = c.call(tool, args)
            show(tool, text, err)
            assert not err and "row #" in text, text
        print("bridge mode: PASS")
    elif mode == "e2e":
        connect_args = {
            "host": os.environ["NWN_TEST_HOST"],
            "port": int(os.environ.get("NWN_TEST_PORT", "5122")),
            "account": os.environ["NWN_TEST_ACCOUNT"],
            "public_id": os.environ["NWN_TEST_PUBLIC_ID"],
            "password_file": os.environ["NWN_TEST_PASS_FILE"],
            "cdkey_ini": os.environ["NWN_TEST_CDKEY_INI"],
            "flood_file": os.environ["NWN_TEST_FLOOD_FILE"],
        }
        text, err = c.call("dm_connect", connect_args)
        show("dm_connect", text, err)
        assert not err and "in-world" in text, text
        text, err = c.call("dm_status")
        show("dm_status", text, err)
        assert "in-world" in text
        text, err = c.call("dm_who")
        show("dm_who", text, err)
        text, err = c.call("dm_say", {
            "text": "mcp e2e test: DM presence online"})
        show("dm_say", text, err)
        assert not err
        hold = float(os.environ.get("NWN_TEST_HOLD", "30"))
        print(f"holding {hold:.0f}s...")
        time.sleep(hold)
        text, err = c.call("dm_status")
        show("dm_status (after hold)", text, err)
        assert "in-world" in text
        text, err = c.call("dm_disconnect")
        show("dm_disconnect", text, err)
        print("e2e mode: PASS")
    else:
        print(f"unknown mode {mode}", file=sys.stderr)
        return 2
    c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
