#!/usr/bin/env python3
"""Minimal JSON-RPC stdio client that drives the MCP server.

Modes:
  smoke   initialize + tools/list + dm_status + an unconfigured
          bridge call. NWN_BRIDGE_DB is scrubbed from the child
          environment, so smoke can never queue a bridge row.
  bridge  the four bridge tools. NWN_BRIDGE_DB must point at a
          scratch file under the system temp directory (or pass
          --allow-live-bridge to override deliberately); every
          queued row is read back from the DB and bound to the
          call that queued it.
  e2e     full wire flow against a test server: dm_connect
          (args from NWN_TEST_* env, validated before spawn),
          dm_status, dm_who, dm_say, hold NWN_TEST_HOLD seconds
          (default 30, bounded 0..3600), dm_disconnect (verified).

Verdicts are real checks, not asserts: any failure prints FAIL
with a named error class and exits nonzero, including under
``python -O``. Replies are bound to request ids (interleaved
notifications are skipped, not consumed as replies), reads time
out, and the child is always reaped (terminate, then kill); a
nonzero child exit fails the run.

The server is spawned as [python, -m, nwn_dm_mcp] with cwd pinned
to this repo root and src/ prepended to PYTHONPATH, so the harness
tests this checkout, not whatever resolves elsewhere. Set
NWN_MCP_TEST_SERVER_CMD (shell-split) to drive a stub server
instead -- the desk tests use it; HYDROGEN_LIB / NWN_* env is
otherwise inherited.
"""
import argparse
import json
import math
import os
import re
import select
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROTOCOL_VERSION = "2025-03-26"
MAX_LINE = 1 << 20          # cap one JSON-RPC line at 1 MiB
MAX_NOTIFICATIONS = 100     # interleaved notifications per reply
DEFAULT_TIMEOUT = 30.0
MAX_HOLD = 3600.0

# Exact-set policy: tools/list must match this set exactly. A tool
# added to or removed from server.py without updating this list is
# a named FAIL (missing/extra listed), never a silent pass. The
# desk test cross-checks this set against server.py statically.
EXPECTED_TOOLS = {
    "dm_chat", "dm_connect", "dm_disconnect", "dm_freeze",
    "dm_give", "dm_goto", "dm_heal", "dm_inspect", "dm_jump",
    "dm_kill", "dm_perception", "dm_roster", "dm_runscript",
    "dm_say", "dm_select", "dm_setvar", "dm_spawn", "dm_status",
    "dm_who",
    "player_accept", "player_area_loaded_reanswer",
    "player_attack", "player_cast", "player_cast_spell_like",
    "player_chat", "player_connect", "player_container",
    "player_create", "player_dialog", "player_dialog_reply",
    "player_disconnect", "player_door_state", "player_drive",
    "player_drive_abort", "player_examine", "player_follow",
    "player_follow_drive", "player_inventory", "player_invite",
    "player_level_up", "player_lock", "player_memorize",
    "player_move", "player_party_kick", "player_party_leave",
    "player_party_list", "player_party_say",
    "player_party_transfer", "player_perception", "player_pickup",
    "player_quickchat", "player_resolve_tag", "player_respawn",
    "player_rest", "player_say", "player_shout", "player_status",
    "player_store", "player_tell", "player_toggle_mode",
    "player_trade", "player_unlock", "player_unmemorize",
    "player_use", "player_use_feat", "player_use_skill",
}


class Fail(Exception):
    """A named verdict failure (transport/protocol/tool/usage)."""


def check(cond, message):
    if not cond:
        raise Fail(message)


class Client:
    def __init__(self, env, timeout=DEFAULT_TIMEOUT):
        self.timeout = timeout
        cmd = os.environ.get("NWN_MCP_TEST_SERVER_CMD")
        if cmd:
            argv = shlex.split(cmd)
            check(bool(argv), "usage: NWN_MCP_TEST_SERVER_CMD empty")
        else:
            argv = [sys.executable, "-m", "nwn_dm_mcp"]
        self.argv = argv
        self._stderr = tempfile.TemporaryFile(mode="w+")
        self.proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self._stderr, text=True, bufsize=1,
            cwd=ROOT, env=env)
        self._id = 0
        self._buf = ""

    # -- transport -------------------------------------------------
    def _readline(self, deadline):
        while "\n" not in self._buf:
            if len(self._buf) > MAX_LINE:
                raise Fail("transport: server line exceeds "
                           f"{MAX_LINE} bytes without a newline")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise Fail(f"transport: no reply within "
                           f"{self.timeout:g} s (server hung?)")
            ready, _, _ = select.select(
                [self.proc.stdout], [], [], remaining)
            if not ready:
                raise Fail(f"transport: no reply within "
                           f"{self.timeout:g} s (server hung?)")
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                raise Fail("transport: server closed stdout "
                           f"(exit {self.proc.poll()})")
            self._buf += chunk.decode("utf-8", "replace")
        line, self._buf = self._buf.split("\n", 1)
        check(len(line) <= MAX_LINE,
              f"transport: reply line exceeds {MAX_LINE} bytes")
        return line

    def send(self, method, params=None, notify=False):
        self._id += 1
        msg = {"jsonrpc": "2.0", "method": method}
        if not notify:
            msg["id"] = self._id
        if params is not None:
            msg["params"] = params
        try:
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            raise Fail(f"transport: writing {method} failed: {e}")
        if notify:
            return None
        deadline = time.monotonic() + self.timeout
        skipped = 0
        while True:
            line = self._readline(deadline)
            if not line.strip():
                continue
            try:
                resp = json.loads(line)
            except ValueError:
                raise Fail(f"protocol: non-JSON reply to "
                           f"{method}: {line[:200]!r}")
            check(isinstance(resp, dict),
                  f"protocol: reply to {method} is not an object")
            if "method" in resp and "id" not in resp:
                # Server-initiated notification: skip it, never
                # consume it as the reply (that desyncs by one).
                skipped += 1
                check(skipped <= MAX_NOTIFICATIONS,
                      "protocol: notification flood before reply "
                      f"to {method}")
                continue
            check(resp.get("jsonrpc") == "2.0",
                  f"protocol: reply to {method} lacks "
                  f"jsonrpc 2.0: {line[:200]!r}")
            check(resp.get("id") == self._id,
                  f"protocol: reply id {resp.get('id')!r} does "
                  f"not match request id {self._id} ({method})")
            if "error" in resp:
                err = resp["error"]
                detail = (err.get("message", err)
                          if isinstance(err, dict) else err)
                raise Fail(f"protocol: {method} returned "
                           f"JSON-RPC error: {detail}")
            check("result" in resp,
                  f"protocol: reply to {method} has neither "
                  "result nor error")
            return resp["result"]

    def call(self, tool, args=None):
        result = self.send("tools/call", {"name": tool,
                                          "arguments": args or {}})
        check(isinstance(result, dict),
              f"protocol: {tool} result is not an object")
        content = result.get("content")
        check(isinstance(content, list) and bool(content)
              and isinstance(content[0], dict)
              and isinstance(content[0].get("text"), str),
              f"protocol: {tool} result content malformed: "
              f"{str(result)[:200]!r}")
        is_error = result.get("isError", False)
        check(isinstance(is_error, bool),
              f"protocol: {tool} isError is not a bool")
        return content[0]["text"], is_error

    def stderr_tail(self, limit=2000):
        try:
            self._stderr.seek(0, os.SEEK_END)
            size = self._stderr.tell()
            self._stderr.seek(max(0, size - limit))
            return self._stderr.read().strip()
        except (OSError, ValueError):
            return ""

    def close(self):
        """Reap the child; return its exit code. Never raises."""
        proc = self.proc
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            return proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        proc.terminate()
        try:
            return proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        proc.kill()
        try:
            return proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            return None


def show(label, text, is_error=False):
    flag = " [isError]" if is_error else ""
    print(f"--- {label}{flag}\n{text}")


def session_state(text):
    """Parse the dm_status state field; None if unparseable.

    Anchored to the first line's ``Session state:`` field so
    negated prose elsewhere (``not in-world``) cannot pass.
    """
    first = text.splitlines()[0] if text.splitlines() else ""
    m = re.match(r"Session state: ([A-Za-z][A-Za-z0-9_-]*)", first)
    return m.group(1) if m else None


def child_env(mode):
    env = dict(os.environ)
    src = os.path.join(ROOT, "src")
    if os.path.isdir(src):
        prior = env.get("PYTHONPATH")
        env["PYTHONPATH"] = src + (os.pathsep + prior if prior
                                   else "")
    if mode == "smoke":
        # Smoke must never queue a row into a configured bridge.
        env.pop("NWN_BRIDGE_DB", None)
    return env


def validate_bridge_db(allow_live):
    db = os.environ.get("NWN_BRIDGE_DB", "").strip()
    check(bool(db), "usage: bridge mode requires NWN_BRIDGE_DB "
                    "set to a scratch file")
    if not allow_live:
        scratch = os.path.realpath(tempfile.gettempdir())
        real = os.path.realpath(db)
        check(real == scratch or real.startswith(scratch + os.sep),
              f"usage: NWN_BRIDGE_DB {db!r} is not under the "
              f"scratch dir {scratch!r}; refusing to queue rows "
              "into a possibly-live bridge DB "
              "(--allow-live-bridge overrides deliberately)")
    return db


def validate_e2e_env():
    required = ["NWN_TEST_HOST", "NWN_TEST_ACCOUNT",
                "NWN_TEST_PUBLIC_ID", "NWN_TEST_PASS_FILE",
                "NWN_TEST_CDKEY_INI", "NWN_TEST_FLOOD_FILE"]
    missing = [k for k in required
               if not os.environ.get(k, "").strip()]
    check(not missing,
          "usage: e2e mode missing env: " + ", ".join(missing))
    raw_port = os.environ.get("NWN_TEST_PORT", "5122")
    try:
        port = int(raw_port)
    except ValueError:
        raise Fail(f"usage: NWN_TEST_PORT {raw_port!r} is not "
                   "an integer")
    check(1 <= port <= 65535,
          f"usage: NWN_TEST_PORT {port} out of range 1..65535")
    raw_hold = os.environ.get("NWN_TEST_HOLD", "30")
    try:
        hold = float(raw_hold)
    except ValueError:
        raise Fail(f"usage: NWN_TEST_HOLD {raw_hold!r} is not "
                   "a number")
    check(math.isfinite(hold) and 0 <= hold <= MAX_HOLD,
          f"usage: NWN_TEST_HOLD {raw_hold!r} must be finite "
          f"and within 0..{MAX_HOLD:g} s")
    args = {
        "host": os.environ["NWN_TEST_HOST"],
        "port": port,
        "account": os.environ["NWN_TEST_ACCOUNT"],
        "public_id": os.environ["NWN_TEST_PUBLIC_ID"],
        "password_file": os.environ["NWN_TEST_PASS_FILE"],
        "cdkey_ini": os.environ["NWN_TEST_CDKEY_INI"],
        "flood_file": os.environ["NWN_TEST_FLOOD_FILE"],
    }
    return args, hold


def readback_row(db, row_id, tool, target_tag=None):
    """Bind a queued row id to the call that queued it."""
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT action, target_tag, status FROM "
                "bridge_action_queue WHERE id = ?",
                (row_id,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise Fail(f"bridge: cannot read back row #{row_id} "
                   f"from {db}: {e}")
    check(row is not None,
          f"bridge: {tool} reported row #{row_id} but no such "
          "row exists in the DB")
    action, row_target, status = row
    if target_tag is not None:
        check(row_target == target_tag,
              f"bridge: row #{row_id} target {row_target!r} "
              f"does not match {tool} target {target_tag!r}")
    print(f"    readback row #{row_id}: action={action} "
          f"target={row_target} status={status}")


def run_mode(c, mode, bridge_db=None, e2e=None):
    result = c.send("initialize", {
        "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
        "clientInfo": {"name": "mcp-test-client", "version": "0"}})
    check(isinstance(result, dict),
          "protocol: initialize result is not an object")
    info = result.get("serverInfo") or {}
    check(info.get("name") == "nwn-dm-mcp",
          f"protocol: unexpected serverInfo {info!r}")
    check(result.get("protocolVersion") == PROTOCOL_VERSION,
          "protocol: negotiated protocolVersion "
          f"{result.get('protocolVersion')!r} != "
          f"{PROTOCOL_VERSION!r}")
    caps = result.get("capabilities") or {}
    check(isinstance(caps.get("tools"), dict),
          "protocol: initialize capabilities lack tools")
    print(f"server: {info.get('name')} {info.get('version')} "
          f"protocol {result['protocolVersion']} "
          f"via {' '.join(c.argv)} (cwd {ROOT})")
    c.send("notifications/initialized", notify=True)
    result = c.send("tools/list")
    tools = result.get("tools") if isinstance(result, dict) \
        else None
    check(isinstance(tools, list),
          "protocol: tools/list result has no tools list")
    names = [t.get("name") if isinstance(t, dict) else None
             for t in tools]
    check(all(isinstance(n, str) for n in names),
          "protocol: tools/list entry without a string name")
    check(len(names) == len(set(names)),
          "protocol: tools/list contains duplicate names")
    missing = sorted(EXPECTED_TOOLS - set(names))
    extra = sorted(set(names) - EXPECTED_TOOLS)
    check(not missing and not extra,
          f"tools/list mismatch: missing={missing} extra={extra} "
          "(update EXPECTED_TOOLS with the server change)")
    print(f"initialize + tools/list: PASS ({len(names)} tools)")

    if mode == "smoke":
        text, err = c.call("dm_status")
        show("dm_status", text, err)
        check(not err, "tool: dm_status returned isError")
        check(session_state(text) == "disconnected",
              "tool: dm_status state is not 'disconnected': "
              f"{text.splitlines()[:1]}")
        text, err = c.call("dm_inspect", {"target_tag": "x"})
        show("dm_inspect (no bridge configured)", text, err)
        check(err and "No bridge DB configured" in text,
              "tool: unconfigured dm_inspect did not refuse "
              "with the no-bridge error")
        print("smoke mode: PASS")
    elif mode == "bridge":
        calls = [
            ("dm_jump", {"target_tag": "wp_entry"}, "wp_entry"),
            ("dm_spawn", {"resref": "nw_goblin",
                          "location": "area1:1:2:3"}, None),
            ("dm_freeze", {"target_tag": "boss_01"}, "boss_01"),
            ("dm_inspect", {"target_tag": "door_01"}, "door_01"),
        ]
        for tool, args, target in calls:
            text, err = c.call(tool, args)
            show(tool, text, err)
            check(not err, f"tool: {tool} returned isError")
            m = re.search(r"row #(\d+)", text)
            check(m is not None,
                  f"tool: {tool} reply names no bridge row: "
                  f"{text[:200]!r}")
            readback_row(bridge_db, int(m.group(1)), tool, target)
        print("bridge mode: PASS")
    elif mode == "e2e":
        connect_args, hold = e2e
        connected = False
        try:
            text, err = c.call("dm_connect", connect_args)
            show("dm_connect", text, err)
            check(not err and text.startswith(
                "Connected and in-world"),
                "tool: dm_connect did not report in-world")
            connected = True
            text, err = c.call("dm_status")
            show("dm_status", text, err)
            check(not err and session_state(text) == "in-world",
                  "tool: dm_status state is not 'in-world'")
            text, err = c.call("dm_who")
            show("dm_who", text, err)
            check(not err, "tool: dm_who returned isError")
            text, err = c.call("dm_say", {
                "text": "mcp e2e test: DM presence online"})
            show("dm_say", text, err)
            check(not err, "tool: dm_say returned isError")
            print(f"holding {hold:g}s...")
            time.sleep(hold)
            text, err = c.call("dm_status")
            show("dm_status (after hold)", text, err)
            check(not err and session_state(text) == "in-world",
                  "tool: dm_status after hold is not 'in-world'")
        finally:
            if connected:
                text, err = c.call("dm_disconnect")
                show("dm_disconnect", text, err)
                check(not err and text.startswith("Disconnected."),
                      "tool: dm_disconnect did not confirm "
                      "disconnect; seat may still be connected")
        print("e2e mode: PASS")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Drive the nwn-dm-mcp server over stdio.")
    parser.add_argument("mode", nargs="?", default="smoke",
                        choices=["smoke", "bridge", "e2e"])
    parser.add_argument("--timeout", type=float,
                        default=DEFAULT_TIMEOUT,
                        help="per-reply timeout seconds")
    parser.add_argument("--allow-live-bridge", action="store_true",
                        help="bridge mode: allow NWN_BRIDGE_DB "
                             "outside the scratch dir")
    ns = parser.parse_args(argv)
    if not (math.isfinite(ns.timeout) and ns.timeout > 0):
        parser.error("--timeout must be a positive finite number")
    # Validate mode preconditions BEFORE spawning anything.
    try:
        bridge_db = (validate_bridge_db(ns.allow_live_bridge)
                     if ns.mode == "bridge" else None)
        e2e = validate_e2e_env() if ns.mode == "e2e" else None
    except Fail as e:
        print(f"FAIL {e}", file=sys.stderr)
        return 2
    c = Client(child_env(ns.mode), timeout=ns.timeout)
    failure = None
    try:
        run_mode(c, ns.mode, bridge_db=bridge_db, e2e=e2e)
    except Fail as e:
        failure = e
    finally:
        rc = c.close()
    if failure is None and rc != 0:
        failure = Fail(f"transport: server exited {rc} after a "
                       "passing run; verdict withheld")
    if failure is not None:
        print(f"FAIL {failure}", file=sys.stderr)
        tail = c.stderr_tail()
        if tail:
            print(f"--- server stderr tail\n{tail}",
                  file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
