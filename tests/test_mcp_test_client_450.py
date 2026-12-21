#!/usr/bin/env python3
"""mcp_test_client second-residual checks (#450).

Stub-driven, desk-side: type-blind/duplicate-key reply ids,
first-block-only tool results, initialize shape crashes,
transport decode masking, spawn/close orphans, bridge readback
printing instead of asserting, e2e seat leak on connect-verdict
failure, and stub PASS indistinguishable from a real run.

Run: python3 tests/test_mcp_test_client_450.py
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
import json, os, sqlite3, subprocess, sys
scenario = os.environ.get("STUB_SCENARIO", "ok")
tools = json.loads(os.environ["STUB_TOOLS"])
def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
def raw(b):
    sys.stdout.buffer.write(b); sys.stdout.buffer.flush()
if scenario == "grandchild":
    gc = subprocess.Popen(["sleep", "60"])
    open(os.environ["STUB_GCFILE"], "w").write(str(gc.pid))
if scenario == "envdump":
    open(os.environ["STUB_ENVFILE"], "w").write(json.dumps(
        {k: os.environ.get(k) for k in
         ("NWN_FOO", "PYTHONFOO", "PYTHONPATH")}))
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if "id" not in msg:
        continue
    rid = msg["id"]
    if method == "initialize":
        info = {"name": "nwn-dm-mcp", "version": "stub"}
        if scenario == "bad-serverinfo":
            info = "nwn-dm-mcp"
        if scenario == "no-version":
            info = {"name": "nwn-dm-mcp"}
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2025-03-26",
            "capabilities": {"tools": {}},
            "serverInfo": info}})
    elif method == "tools/list":
        if scenario == "id-true":
            raw(b'{"jsonrpc":"2.0","id":true,"result":'
                b'{"tools":[]}}\n'); continue
        if scenario == "id-float":
            raw(b'{"jsonrpc":"2.0","id":2.0,"result":'
                b'{"tools":[]}}\n'); continue
        if scenario == "dup-key":
            raw(b'{"jsonrpc":"2.0","id":99,"id":' +
                str(rid).encode() +
                b',"result":{"tools":[]}}\n'); continue
        if scenario == "nan":
            raw(b'{"jsonrpc":"2.0","id":' + str(rid).encode() +
                b',"result":{"tools":[],"x":NaN}}\n'); continue
        if scenario == "server-request":
            send({"jsonrpc": "2.0", "id": rid,
                  "method": "roots/list", "params": {}}); continue
        if scenario == "bad-utf8":
            raw(b'{"jsonrpc":"2.0","id":' + str(rid).encode() +
                b',"result":{"tools":[],"x":"\xff"}}\n'); continue
        if scenario == "blank-flood":
            raw(b"\n" * 200)
        entries = [{"name": t, "inputSchema": {"type": "object"}}
                   for t in tools]
        if scenario == "no-schema":
            entries[0] = {"name": entries[0]["name"]}
        if scenario == "split-multibyte":
            payload = json.dumps({"jsonrpc": "2.0", "id": rid,
                "result": {"tools": entries,
                           "note": "caf\u00e9"}}, ensure_ascii=False).encode()
            cut = payload.index(b"\xc3") + 1
            raw(payload[:cut]); raw(payload[cut:] + b"\n")
            continue
        send({"jsonrpc": "2.0", "id": rid,
              "result": {"tools": entries}})
    elif method == "tools/call":
        name = msg["params"]["name"]
        args = msg["params"].get("arguments") or {}
        text, err = "ok", False
        if name == "dm_status":
            text = "Session state: disconnected (phase: x)"
        elif name == "dm_inspect" and not os.environ.get(
                "NWN_BRIDGE_DB"):
            text, err = "No bridge DB configured: x", True
        elif name in ("dm_jump", "dm_spawn", "dm_freeze",
                      "dm_inspect"):
            db = os.environ["NWN_BRIDGE_DB"]
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE IF NOT EXISTS "
                "bridge_action_queue (id INTEGER PRIMARY KEY "
                "AUTOINCREMENT, action TEXT, target_tag TEXT, "
                "location TEXT, param TEXT, status TEXT)")
            action = name[3:]
            status = "pending"
            if scenario == "bridge-wrong-action" and \
                    name == "dm_jump":
                action = "spawn"
            if scenario == "bridge-done" and name == "dm_jump":
                status = "done"
            cur = conn.execute(
                "INSERT INTO bridge_action_queue (action, "
                "target_tag, location, param, status) "
                "VALUES (?, ?, ?, ?, ?)",
                (action, args.get("target_tag"),
                 args.get("location"), args.get("resref"), status))
            conn.commit(); row = cur.lastrowid; conn.close()
            text = (f"Queued bridge action {name[3:]!r} as row "
                    f"#{row} (status 'pending') in stub")
        elif name == "dm_connect":
            if scenario == "connect-verdict-fail":
                text, err = "Connected-ish, trust me", True
            else:
                text = "Connected and in-world as DM stub."
        elif name == "dm_disconnect":
            open(os.environ["STUB_CALLFILE"], "a").write(
                "disconnect\n")
            text = "Disconnected. stub"
        result = {"content": [{"type": "text", "text": text}],
                  "isError": err}
        if scenario == "missing-iserror" and name == "dm_status":
            del result["isError"]
        if scenario == "extra-block" and name == "dm_status":
            result["content"].append(
                {"type": "text", "text": "second block"})
        if scenario == "nontext-block" and name == "dm_status":
            result["content"] = [{"type": "image", "text": text}]
        send({"jsonrpc": "2.0", "id": rid, "result": result})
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
    return sorted(set(re.findall(r'"([a-z_]+)"', m.group(1))))


def run_client(tmp, args, scenario="ok", extra_env=None,
               cmd=None):
    stub = os.path.join(tmp, "stub.py")
    with open(stub, "w") as f:
        f.write(STUB)
    env = dict(os.environ)
    env.pop("NWN_BRIDGE_DB", None)
    env["NWN_MCP_TEST_SERVER_CMD"] = cmd or \
        f"{sys.executable} {stub}"
    env["STUB_SCENARIO"] = scenario
    env["STUB_TOOLS"] = json.dumps(expected_tools())
    env["STUB_GCFILE"] = os.path.join(tmp, "gc.pid")
    env["STUB_ENVFILE"] = os.path.join(tmp, "env.json")
    env["STUB_CALLFILE"] = os.path.join(tmp, "calls.txt")
    if extra_env:
        env.update(extra_env)
    return subprocess.run([sys.executable, CLIENT] + args,
                          capture_output=True, text=True,
                          env=env, timeout=60)


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def main():
    with tempfile.TemporaryDirectory() as tmp:
        p = run_client(tmp, ["smoke"])
        check("stub PASS is stamped",
              p.returncode == 0
              and "smoke mode: PASS (stub server)" in p.stdout,
              p.stdout + p.stderr)

        for scenario, needle in [
                ("id-true", "does not match request id"),
                ("id-float", "does not match request id"),
                ("dup-key", "duplicate key"),
                ("nan", "non-finite"),
                ("server-request", "server-initiated request"),
                ("bad-serverinfo", "unexpected serverInfo"),
                ("no-version", "unexpected serverInfo"),
                ("no-schema", "inputSchema"),
                ("missing-iserror", "isError missing"),
                ("nontext-block", "content malformed"),
                ("bad-utf8", "not valid UTF-8"),
                ("blank-flood", "blank-line flood")]:
            p = run_client(tmp, ["smoke", "--timeout", "5"],
                           scenario=scenario)
            check(f"{scenario} named FAIL, no traceback",
                  p.returncode != 0 and needle in p.stderr
                  and "Traceback" not in p.stderr, p.stderr)

        p = run_client(tmp, ["smoke"], scenario="extra-block")
        check("extra text block is read, not dropped",
              p.returncode == 0 and "second block" in p.stdout,
              p.stdout + p.stderr)
        p = run_client(tmp, ["smoke"],
                       scenario="split-multibyte")
        check("split multibyte char decodes clean",
              p.returncode == 0, p.stderr)

        p = run_client(tmp, ["smoke"], cmd="/nonexistent/nope x")
        check("spawn failure is a named FAIL",
              p.returncode != 0 and "cannot spawn" in p.stderr
              and "Traceback" not in p.stderr, p.stderr)
        p = run_client(tmp, ["smoke", "--timeout", "1e308"])
        check("unbounded timeout is a usage error",
              p.returncode != 0 and "--timeout" in p.stderr,
              p.stderr)

        p = run_client(tmp, ["smoke"], scenario="grandchild")
        gc = int(open(os.path.join(tmp, "gc.pid")).read())
        for _ in range(50):
            if not pid_alive(gc):
                break
            time.sleep(0.1)
        check("grandchild reaped with the group",
              p.returncode == 0 and not pid_alive(gc),
              f"gc {gc} alive={pid_alive(gc)}")

        p = run_client(tmp, ["smoke"], scenario="envdump",
                       extra_env={"NWN_FOO": "1",
                                  "PYTHONFOO": "1",
                                  "PYTHONPATH": "/evil"})
        seen = json.load(open(os.path.join(tmp, "env.json")))
        check("smoke scrubs inherited NWN_*/PYTHON*",
              p.returncode == 0 and seen["NWN_FOO"] is None
              and seen["PYTHONFOO"] is None
              and "/evil" not in (seen["PYTHONPATH"] or ""),
              f"{seen} {p.stderr}")

        for scenario, needle in [
                ("bridge-wrong-action", "action"),
                ("bridge-done", "not pending")]:
            db = os.path.join(tmp, scenario + ".db")
            p = run_client(tmp, ["bridge"], scenario=scenario,
                           extra_env={"NWN_BRIDGE_DB": db})
            check(f"{scenario} readback FAILs",
                  p.returncode != 0 and needle in p.stderr,
                  p.stderr)

        db = os.path.join(tmp, "weird?name#.db")
        p = run_client(tmp, ["bridge"],
                       extra_env={"NWN_BRIDGE_DB": db})
        check("question-mark DB path still read back ro",
              p.returncode == 0, p.stderr)
        p = run_client(tmp, ["bridge"],
                       extra_env={"NWN_BRIDGE_DB": tmp})
        check("scratch dir itself refused as DB path",
              p.returncode != 0 and "is a directory" in p.stderr,
              p.stderr)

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
        calls = os.path.join(tmp, "calls.txt")
        if os.path.exists(calls):
            os.remove(calls)
        p = run_client(tmp, ["e2e"],
                       scenario="connect-verdict-fail",
                       extra_env=e2e_env)
        seen = open(calls).read() if os.path.exists(calls) else ""
        check("connect-verdict failure still disconnects",
              p.returncode != 0 and "disconnect" in seen
              and "dm_connect" in p.stderr,
              f"calls={seen!r} {p.stderr}")
        bad = dict(e2e_env, NWN_TEST_PORT="5_122")
        p = run_client(tmp, ["e2e"], extra_env=bad)
        check("underscore port refused pre-spawn",
              p.returncode != 0 and "NWN_TEST_PORT" in p.stderr,
              p.stderr)
        bad = dict(e2e_env,
                   NWN_TEST_PASS_FILE=os.path.join(tmp, "nope"))
        p = run_client(tmp, ["e2e"], extra_env=bad)
        check("missing pass file refused pre-spawn",
              p.returncode != 0
              and "NWN_TEST_PASS_FILE" in p.stderr, p.stderr)

    print(f"\n{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
