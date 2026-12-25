#!/usr/bin/env python3
"""Entry-point pins (#704).

All three entry routes (python -m nwn_dm_mcp,
python -m nwn_dm_mcp.server, and the nwn-dm-mcp console
script target) are pinned end to end via subprocess:
--help, bad flag, --bind without --http, --http without
token, and stdio EOF, with exact rc and stdout/stderr
split (stdout carries only JSON-RPC on stdio). Package
import stays light (no session core), __version__ equals
the pyproject version and the initialize serverInfo
version, entry docstrings name both transports, and the
stdio exit contract is clean-0 on EOF, SIGTERM, SIGINT,
and broken stdout pipe, with both session disconnects
attempted even when one raises and teardown failure not
changing the exit code.

Every verdict goes through counted check()/check_eq()
helpers raising AssertionError, so the verdict survives
python3 -O. An AST self-check pins zero bare asserts, a
negative control proves check() can fail, and the final
line pins the exact check count, identical plain and -O.

Run: python3 tests/test_entry_points_704.py
"""
import ast
import io
import json
import os
import re
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

import nwn_dm_mcp  # noqa: E402
from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]
EXPECTED_CHECKS = 64
ROUTES = (["-m", "nwn_dm_mcp"],
          ["-m", "nwn_dm_mcp.server"])
INIT = json.dumps({
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-03-26",
               "capabilities": {},
               "clientInfo": {"name": "t",
                              "version": "0"}}}) + "\n"


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (label, got, want))


def env():
    e = dict(os.environ)
    e["PYTHONPATH"] = SRC
    e.pop("NWN_MCP_TOKEN", None)
    return e


def run_route(route, args, inp=""):
    return subprocess.run(
        [sys.executable] + route + args, input=inp,
        capture_output=True, text=True, env=env(),
        timeout=30)


def test_routes():
    for route in ROUTES:
        tag = " ".join(route)
        r = run_route(route, ["--help"])
        check_eq(r.returncode, 0, tag + " help rc")
        check("--http" in r.stdout, tag + " help http")
        check("NWN_MCP_TOKEN" in r.stdout,
              tag + " help token")
        check_eq(r.stderr, "", tag + " help stderr")
        r = run_route(route, ["--no-such-flag"])
        check_eq(r.returncode, 2, tag + " badflag rc")
        check("usage:" in r.stderr, tag + " badflag usage")
        check_eq(r.stdout, "", tag + " badflag stdout")
        r = run_route(route, ["--bind", "127.0.0.1"])
        check_eq(r.returncode, 2, tag + " bind rc")
        check("--bind/--http-port require --http"
              in r.stderr, tag + " bind msg")
        check_eq(r.stdout, "", tag + " bind stdout")
        r = run_route(route, ["--http"])
        check_eq(r.returncode, 2, tag + " notoken rc")
        check("NWN_MCP_TOKEN is not set" in r.stderr,
              tag + " notoken msg")
        check_eq(r.stdout, "", tag + " notoken stdout")
        r = run_route(route, [], inp="")
        check_eq(r.returncode, 0, tag + " eof rc")
        check_eq(r.stdout, "", tag + " eof stdout")
        check_eq(r.stderr.strip(),
                 "nwn-dm-mcp server ready (stdio)",
                 tag + " eof stderr")


def test_console_script_and_version():
    with open(os.path.join(ROOT, "pyproject.toml")) as f:
        pyproject = f.read()
    check('nwn-dm-mcp = "nwn_dm_mcp.server:main"'
          in pyproject, "console script target pinned")
    check(callable(server.main), "console target callable")
    m = re.search(r'(?m)^version = "([^"]+)"$', pyproject)
    check(m is not None, "pyproject version present")
    check_eq(m.group(1), nwn_dm_mcp.__version__,
             "pyproject version equals __version__")
    check("--http" in pyproject.split("description =")[1]
          .split("\n")[0], "pyproject names http")


def test_import_lightness():
    code = (
        "import sys, nwn_dm_mcp\n"
        "heavy = [m for m in sys.modules if m.startswith("
        "'nwn_dm_mcp.')]\n"
        "print(nwn_dm_mcp.__version__)\n"
        "print(repr(sorted(heavy)))\n")
    r = subprocess.run([sys.executable, "-c", code],
                       capture_output=True, text=True,
                       env=env(), timeout=30)
    check_eq(r.returncode, 0, "light import rc")
    check_eq(r.stdout,
             nwn_dm_mcp.__version__ + "\n[]\n",
             "light import loads no submodule")


def test_initialize_serverinfo():
    r = run_route(ROUTES[0], [], inp=INIT)
    check_eq(r.returncode, 0, "init rc")
    lines = r.stdout.strip().split("\n")
    check_eq(len(lines), 1, "init one stdout line")
    resp = json.loads(lines[0])
    check_eq(resp["result"]["serverInfo"],
             {"name": "nwn-dm-mcp",
              "version": nwn_dm_mcp.__version__},
             "serverInfo pinned to __version__")
    check_eq(resp["result"]["protocolVersion"],
             "2025-03-26", "protocolVersion echoed")


def spawn_stdio():
    return subprocess.Popen(
        [sys.executable, "-m", "nwn_dm_mcp"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env=env())


def test_signal_close(sig, tag):
    p = spawn_stdio()
    time.sleep(0.7)
    p.send_signal(sig)
    out, err = p.communicate(timeout=30)
    check_eq(p.returncode, 0, tag + " rc clean 0")
    check_eq(out, "", tag + " stdout empty")
    check("ready (stdio)" in err, tag + " ready line")
    check("Traceback" not in err, tag + " no traceback")


def test_broken_pipe_close():
    p = spawn_stdio()
    p.stdout.close()
    p.stdin.write(INIT)
    p.stdin.flush()
    time.sleep(0.7)
    try:
        p.stdin.close()
    except BrokenPipeError:
        pass
    err = p.stderr.read()
    p.wait(timeout=30)
    check_eq(p.returncode, 0, "broken pipe rc clean 0")
    check("Traceback" not in err,
          "broken pipe no traceback")
    check("BrokenPipeError" not in err,
          "broken pipe not named on stderr")


def test_docstrings():
    import nwn_dm_mcp.__main__ as main_mod
    for tag, doc in (("__main__", main_mod.__doc__),
                     ("__init__", nwn_dm_mcp.__doc__)):
        check("--http" in doc, tag + " doc names http")
        check("NWN_MCP_TOKEN" in doc,
              tag + " doc names token gate")


def test_teardown_contract():
    calls = []

    class Stub:
        def __init__(self, name, boom):
            self.name, self.boom = name, boom

        def disconnect(self):
            calls.append(self.name)
            if self.boom:
                raise RuntimeError("teardown boom")

    saved = (server.CTX.session, server.CTX.player,
             sys.stdin, sys.stdout)
    handler_before = signal.getsignal(signal.SIGTERM)
    try:
        server.CTX.session = Stub("session", True)
        server.CTX.player = Stub("player", False)
        sys.stdin = io.TextIOWrapper(io.BytesIO(b""))
        sys.stdout = io.StringIO()
        rc = server.run_stdio()
    finally:
        (server.CTX.session, server.CTX.player,
         sys.stdin, sys.stdout) = saved
    check_eq(rc, 0, "teardown failure keeps rc 0")
    check_eq(calls, ["session", "player"],
             "both disconnects attempted")
    check_eq(signal.getsignal(signal.SIGTERM),
             handler_before, "SIGTERM handler restored")


def test_self():
    with open(os.path.abspath(__file__)) as f:
        tree = ast.parse(f.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    try:
        check(False, "negative control")
    except AssertionError:
        CHECKS[0] -= 1
        check(True, "negative control can fail")
    else:
        check(False, "negative control did not fail")


def main():
    test_self()
    test_routes()
    test_console_script_and_version()
    test_import_lightness()
    test_initialize_serverinfo()
    test_signal_close(signal.SIGTERM, "SIGTERM")
    test_signal_close(signal.SIGINT, "SIGINT")
    test_broken_pipe_close()
    test_docstrings()
    test_teardown_contract()
    check_eq(CHECKS[0] + 1, EXPECTED_CHECKS, "check count")
    print("PASS test_entry_points_704 checks=%d"
          % CHECKS[0])


if __name__ == "__main__":
    main()
