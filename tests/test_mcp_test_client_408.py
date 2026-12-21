#!/usr/bin/env python3
"""mcp_test_client verdict-integrity checks (#408).

Drives tests/mcp_test_client.py against a stub stdio server
(NWN_MCP_TEST_SERVER_CMD) so every defect class is exercised
desk-side: stale EXPECTED_TOOLS, assert verdicts vanishing under
-O, replies unbound to request id, interleaved notifications,
error-shaped replies, hung server / leaked child, unknown mode
spawning a server, smoke queueing into a configured bridge,
bridge mode trusting a non-scratch DB, e2e env/hold validation,
unverified disconnect, and negated status prose passing.

Run: python3 tests/test_mcp_test_client_408.py
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIENT = os.path.join(ROOT, "tests", "mcp_test_client.py")

STUB = r'''
import json, os, sqlite3, sys, time
scenario = os.environ.get("STUB_SCENARIO", "ok")
pidfile = os.environ.get("STUB_PIDFILE")
if pidfile:
    open(pidfile, "w").write(str(os.getpid()))
envfile = os.environ.get("STUB_ENVFILE")
if envfile:
    open(envfile, "w").write(os.environ.get("NWN_BRIDGE_DB", "<unset>"))
tools = json.loads(os.environ["STUB_TOOLS"])
def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if "id" not in msg:
        continue
    rid = msg["id"]
    if scenario == "hang":
        time.sleep(60); continue
    if scenario == "notify" and method == "tools/list":
        send({"jsonrpc": "2.0", "method": "notifications/progress",
              "params": {"note": "interleaved"}})
    if scenario == "wrong-id" and method == "tools/list":
        send({"jsonrpc": "2.0", "id": rid + 99,
              "result": {"tools": []}}); continue
    if scenario == "rpc-error" and method == "tools/list":
        send({"jsonrpc": "2.0", "id": rid,
              "error": {"code": -32603, "message": "boom"}}); continue
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2025-03-26",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "nwn-dm-mcp",
                           "version": "stub"}}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "tools": [{"name": t, "inputSchema":
                           {"type": "object"}}
                          for t in tools]}})
    elif method == "tools/call":
        name = msg["params"]["name"]
        args = msg["params"].get("arguments") or {}
        text, err = "ok", False
        if name == "dm_status":
            state = "in-world" if scenario in (
                "e2e-ok", "e2e-bad-disconnect") else "disconnected"
            if scenario == "e2e-negated":
                text = "Session state: disconnected\nnot in-world"
            else:
                text = f"Session state: {state} (phase: {state})"
        elif name == "dm_inspect" and not os.environ.get(
                "NWN_BRIDGE_DB"):
            text = "No bridge DB configured: nothing queued"
            err = True
        elif name in ("dm_jump", "dm_spawn", "dm_freeze",
                      "dm_inspect"):
            db = os.environ["NWN_BRIDGE_DB"]
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE IF NOT EXISTS "
                         "bridge_action_queue (id INTEGER PRIMARY "
                         "KEY AUTOINCREMENT, action TEXT, "
                         "target_tag TEXT, location TEXT, "
                         "param TEXT, status TEXT)")
            cur = conn.execute(
                "INSERT INTO bridge_action_queue "
                "(action, target_tag, location, param, status) "
                "VALUES (?, ?, ?, ?, ?)",
                (name[3:], args.get("target_tag"),
                 args.get("location"), args.get("resref"),
                 "pending"))
            conn.commit(); row = cur.lastrowid; conn.close()
            text = (f"Queued bridge action {name[3:]!r} as row "
                    f"#{row} (status 'pending') in stub")
        elif name == "dm_who":
            text = "Present as DM: stub (in-world for 1 s)"
        elif name == "dm_say":
            text = "DM chat queued on the session (stub)"
        elif name == "dm_connect":
            text = "Connected and in-world as DM stub."
        elif name == "dm_disconnect":
            if scenario == "e2e-bad-disconnect":
                text, err = "disconnect refused", True
            else:
                text = "Disconnected. stub"
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "content": [{"type": "text", "text": text}],
            "isError": err}})
'''

FAILURES = []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label
          + (f" -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(label)


def expected_tools():
    src = open(CLIENT).read()
    m = re.search(r"EXPECTED_TOOLS = \{([^}]*)\}", src)
    return set(re.findall(r'"([a-z_]+)"', m.group(1)))


def run_client(tmp, args, scenario="ok", tools=None, extra_env=None,
               optimize=False):
    stub = os.path.join(tmp, "stub.py")
    with open(stub, "w") as f:
        f.write(STUB)
    env = dict(os.environ)
    env.pop("NWN_BRIDGE_DB", None)
    env["NWN_MCP_TEST_SERVER_CMD"] = f"{sys.executable} {stub}"
    env["STUB_SCENARIO"] = scenario
    env["STUB_TOOLS"] = json.dumps(
        sorted(tools if tools is not None else expected_tools()))
    env["STUB_PIDFILE"] = os.path.join(tmp, "stub.pid")
    env["STUB_ENVFILE"] = os.path.join(tmp, "stub.env")
    if extra_env:
        env.update(extra_env)
    argv = [sys.executable] + (["-O"] if optimize else []) \
        + [CLIENT] + args
    proc = subprocess.run(argv, capture_output=True, text=True,
                          env=env, timeout=60)
    return proc


def stub_pid(tmp):
    path = os.path.join(tmp, "stub.pid")
    return int(open(path).read()) if os.path.exists(path) else None


def pid_alive(pid):
    if pid is None:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def main():
    # Static guard: EXPECTED_TOOLS must equal server.py tool names.
    server = open(os.path.join(
        ROOT, "src", "nwn_dm_mcp", "server.py")).read()
    server_tools = set(re.findall(
        r'"name": "((?:dm|player)_[a-z_]+)"', server))
    check("EXPECTED_TOOLS matches server.py exactly",
          expected_tools() == server_tools,
          f"missing={sorted(server_tools - expected_tools())} "
          f"extra={sorted(expected_tools() - server_tools)}")

    with tempfile.TemporaryDirectory() as tmp:
        p = run_client(tmp, ["smoke"])
        check("smoke stub passes", p.returncode == 0
              and "smoke mode: PASS" in p.stdout, p.stderr)

        tools = expected_tools() | {"dm_bogus_new"}
        p = run_client(tmp, ["smoke"], tools=tools)
        check("extra tool is a named FAIL",
              p.returncode != 0 and "extra=['dm_bogus_new']"
              in p.stderr, p.stderr)
        p = run_client(tmp, ["smoke"], tools=tools, optimize=True)
        check("extra tool still FAILs under -O",
              p.returncode != 0 and "FAIL" in p.stderr, p.stderr)

        tools = expected_tools() - {"dm_status"}
        p = run_client(tmp, ["smoke"], tools=tools)
        check("missing tool is a named FAIL",
              p.returncode != 0 and "missing=['dm_status']"
              in p.stderr, p.stderr)

        p = run_client(tmp, ["smoke"], scenario="notify")
        check("interleaved notification does not desync",
              p.returncode == 0, p.stderr)

        p = run_client(tmp, ["smoke"], scenario="wrong-id")
        check("reply with wrong id FAILs",
              p.returncode != 0 and "does not match request id"
              in p.stderr, p.stderr)

        p = run_client(tmp, ["smoke"], scenario="rpc-error")
        check("error-shaped reply is a named FAIL, child reaped",
              p.returncode != 0 and "JSON-RPC error" in p.stderr
              and not pid_alive(stub_pid(tmp)), p.stderr)

        start = time.monotonic()
        p = run_client(tmp, ["smoke", "--timeout", "1"],
                       scenario="hang")
        check("hung server times out nonzero, child killed",
              p.returncode != 0 and "no reply within" in p.stderr
              and time.monotonic() - start < 30
              and not pid_alive(stub_pid(tmp)), p.stderr)

        for args in (["bogus-mode"], ["--help"]):
            pid_path = os.path.join(tmp, "stub.pid")
            if os.path.exists(pid_path):
                os.remove(pid_path)
            p = run_client(tmp, args)
            check(f"{args} spawns no server",
                  stub_pid(tmp) is None)

        # Smoke scrubs a configured bridge DB from the child.
        p = run_client(tmp, ["smoke"], extra_env={
            "NWN_BRIDGE_DB": os.path.join(tmp, "live.db")})
        env_path = os.path.join(tmp, "stub.env")
        seen = open(env_path).read() if os.path.exists(env_path) \
            else "<no stub ran>"
        check("smoke scrubs NWN_BRIDGE_DB for the child",
              p.returncode == 0 and seen == "<unset>",
              f"child saw {seen!r}; {p.stderr}")

        # Bridge refuses a non-scratch DB before spawning.
        pid_path = os.path.join(tmp, "stub.pid")
        if os.path.exists(pid_path):
            os.remove(pid_path)
        p = run_client(tmp, ["bridge"], extra_env={
            "NWN_BRIDGE_DB": "/live-bridge.db"})
        check("bridge refuses non-scratch DB pre-spawn",
              p.returncode != 0 and "not under the scratch dir"
              in p.stderr and stub_pid(tmp) is None, p.stderr)

        db = os.path.join(tmp, "bridge.db")
        p = run_client(tmp, ["bridge"],
                       extra_env={"NWN_BRIDGE_DB": db})
        rows = sqlite3.connect(db).execute(
            "SELECT action, target_tag FROM bridge_action_queue "
            "ORDER BY id").fetchall()
        check("bridge scratch run queues + readback-verifies",
              p.returncode == 0 and len(rows) == 4
              and rows[0] == ("jump", "wp_entry"), p.stderr)

        e2e_file = os.path.join(tmp, "e2e-input")
        open(e2e_file, "w").write("stub")
        e2e_env = {
            "NWN_TEST_HOST": "stub-host", "NWN_TEST_ACCOUNT": "a",
            "NWN_TEST_PUBLIC_ID": "p",
            "NWN_TEST_PASS_FILE": e2e_file,
            "NWN_TEST_CDKEY_INI": e2e_file,
            "NWN_TEST_FLOOD_FILE": e2e_file,
            "NWN_TEST_HOLD": "0",
        }
        p = run_client(tmp, ["e2e"], scenario="e2e-ok",
                       extra_env=e2e_env)
        check("e2e stub passes with verified disconnect",
              p.returncode == 0 and "e2e mode: PASS" in p.stdout,
              p.stderr)
        p = run_client(tmp, ["e2e"], scenario="e2e-bad-disconnect",
                       extra_env=e2e_env)
        check("e2e disconnect isError FAILs the run",
              p.returncode != 0 and "dm_disconnect" in p.stderr,
              p.stderr)
        p = run_client(tmp, ["e2e"], scenario="e2e-negated",
                       extra_env=e2e_env)
        check("negated status prose does not pass in-world",
              p.returncode != 0 and "not 'in-world'" in p.stderr,
              p.stderr)

        pid_path = os.path.join(tmp, "stub.pid")
        if os.path.exists(pid_path):
            os.remove(pid_path)
        bad = dict(e2e_env, NWN_TEST_HOLD="inf")
        p = run_client(tmp, ["e2e"], scenario="e2e-ok",
                       extra_env=bad)
        check("unbounded hold refused pre-spawn",
              p.returncode != 0 and "NWN_TEST_HOLD" in p.stderr
              and stub_pid(tmp) is None, p.stderr)
        p = run_client(tmp, ["e2e"], scenario="e2e-ok",
                       extra_env={"NWN_TEST_HOLD": "0"})
        check("missing e2e env refused pre-spawn",
              p.returncode != 0 and "missing env" in p.stderr
              and stub_pid(tmp) is None, p.stderr)

    print(f"\n{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
