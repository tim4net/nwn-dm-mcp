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
import signal
from urllib.request import pathname2url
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
MAX_TIMEOUT = 3600.0

# Exact-set policy: tools/list must match this set exactly. A tool
# added to or removed from server.py without updating this list is
# a named FAIL (missing/extra listed), never a silent pass. The
# desk test cross-checks this set against server.py statically.
EXPECTED_TOOLS = {
    "dm_area_objects", "dm_chat", "dm_connect", "dm_disconnect",
    "dm_freeze",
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


def _strict_object(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"duplicate key {k!r}")
        obj[k] = v
    return obj


def _reject_constant(name):
    raise ValueError(f"non-finite constant {name}")


def loads_strict(line):
    return json.loads(line, object_pairs_hook=_strict_object,
                      parse_constant=_reject_constant)


class Client:
    def __init__(self, env, timeout=DEFAULT_TIMEOUT):
        self.timeout = timeout
        cmd = os.environ.get("NWN_MCP_TEST_SERVER_CMD")
        self.stub = bool(cmd)
        if cmd:
            try:
                argv = shlex.split(cmd)
            except ValueError as e:
                raise Fail("usage: NWN_MCP_TEST_SERVER_CMD "
                           f"unparseable: {e}")
            check(bool(argv), "usage: NWN_MCP_TEST_SERVER_CMD empty")
        else:
            argv = [sys.executable, "-m", "nwn_dm_mcp"]
        self.argv = argv
        self._stderr = tempfile.TemporaryFile(mode="w+")
        try:
            self.proc = subprocess.Popen(
                argv, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr, text=True, bufsize=1,
                cwd=ROOT, env=env, start_new_session=True)
        except OSError as e:
            self._stderr.close()
            raise Fail(f"transport: cannot spawn server "
                       f"{argv!r}: {e}")
        # start_new_session: pgid == pid; capture it now,
        # getpgid on a reaped child raises and would spare
        # any grandchild still holding the group.
        self._pgid = self.proc.pid
        self._id = 0
        self._buf = b""

    # -- transport -------------------------------------------------
    def _readline(self, deadline):
        while b"\n" not in self._buf:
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
            self._buf += chunk
            if len(self._buf) > MAX_LINE and \
                    b"\n" not in self._buf:
                raise Fail("transport: server line exceeds "
                           f"{MAX_LINE} bytes without a newline")
        raw, self._buf = self._buf.split(b"\n", 1)
        check(len(raw) <= MAX_LINE,
              f"transport: reply line exceeds {MAX_LINE} bytes")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as e:
            raise Fail(f"transport: reply is not valid "
                       f"UTF-8: {e}")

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
                skipped += 1
                check(skipped <= MAX_NOTIFICATIONS,
                      "protocol: blank-line flood before reply "
                      f"to {method}")
                continue
            try:
                resp = loads_strict(line)
            except ValueError as e:
                raise Fail(f"protocol: non-JSON reply to "
                           f"{method} ({e}): {line[:200]!r}")
            check(isinstance(resp, dict),
                  f"protocol: reply to {method} is not an object")
            if "method" in resp and "id" in resp:
                raise Fail("protocol: server-initiated request "
                           f"{resp.get('method')!r} while awaiting "
                           f"reply to {method}; not consumed "
                           "as the reply")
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
            check(type(resp.get("id")) is int
                  and resp.get("id") == self._id,
                  f"protocol: reply id {resp.get('id')!r} does "
                  f"not match request id {self._id} ({method})")
            check(not ("error" in resp and "result" in resp),
                  f"protocol: reply to {method} carries both "
                  "result and error")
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
              and all(isinstance(b, dict)
                      and b.get("type") == "text"
                      and isinstance(b.get("text"), str)
                      for b in content),
              f"protocol: {tool} result content malformed: "
              f"{str(result)[:200]!r}")
        check("isError" in result
              and isinstance(result["isError"], bool),
              f"protocol: {tool} isError missing or not a bool")
        return "\n".join(b["text"] for b in content), \
            result["isError"]

    def stderr_tail(self, limit=2000):
        try:
            self._stderr.seek(0, os.SEEK_END)
            size = self._stderr.tell()
            self._stderr.seek(max(0, size - limit))
            return self._stderr.read().strip()
        except (OSError, ValueError):
            return ""

    def _signal_group(self, sig):
        try:
            os.killpg(self._pgid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    def close(self):
        """Reap child and its group; return exit code.

        Never raises. Helpers the server spawned die with it:
        a clean child exit still SIGTERMs the group so no
        grandchild is orphaned behind a passing verdict.
        """
        proc = self.proc
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        rc = None
        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._signal_group(signal.SIGTERM)
            try:
                rc = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._signal_group(signal.SIGKILL)
                try:
                    rc = proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    rc = None
        if rc is not None:
            self._signal_group(signal.SIGTERM)
        return rc

    def dispose(self):
        try:
            self._stderr.close()
        except (OSError, ValueError):
            pass

    @property
    def pass_label(self):
        return "PASS (stub server)" if self.stub else "PASS"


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
    if mode == "smoke":
        # Smoke is hermetic: no inherited NWN_*/PYTHON* config
        # steers the child, and it can never queue a bridge row.
        # The stub override itself is read by this process, not
        # the child, so scrubbing it here is safe.
        for k in [k for k in env if k.startswith("NWN_")
                  or k.startswith("PYTHON")]:
            env.pop(k, None)
        if os.path.isdir(src):
            env["PYTHONPATH"] = src
        return env
    if os.path.isdir(src):
        prior = env.get("PYTHONPATH")
        env["PYTHONPATH"] = src + (os.pathsep + prior if prior
                                   else "")
    return env


def validate_bridge_db(allow_live):
    db = os.environ.get("NWN_BRIDGE_DB", "").strip()
    check(bool(db), "usage: bridge mode requires NWN_BRIDGE_DB "
                    "set to a scratch file")
    if not allow_live:
        scratch = os.path.realpath(tempfile.gettempdir())
        real = os.path.realpath(db)
        check(real != scratch and not os.path.isdir(real),
              f"usage: NWN_BRIDGE_DB {db!r} is a directory, "
              "not a DB file path")
        check(real.startswith(scratch + os.sep),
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
    for k in ("NWN_TEST_PASS_FILE", "NWN_TEST_CDKEY_INI",
              "NWN_TEST_FLOOD_FILE"):
        check(os.path.isfile(os.environ[k].strip()),
              f"usage: {k} {os.environ[k]!r} is not an "
              "existing file")
    for k in ("NWN_TEST_HOST", "NWN_TEST_ACCOUNT",
              "NWN_TEST_PUBLIC_ID"):
        v = os.environ[k].strip()
        check(not any(ch.isspace() or ord(ch) < 32 for ch in v),
              f"usage: {k} {v!r} contains whitespace/control")
    raw_port = os.environ.get("NWN_TEST_PORT", "5122").strip()
    check(re.fullmatch(r"[0-9]+", raw_port) is not None,
          f"usage: NWN_TEST_PORT {raw_port!r} is not "
          "a plain integer")
    port = int(raw_port)
    check(1 <= port <= 65535,
          f"usage: NWN_TEST_PORT {port} out of range 1..65535")
    raw_hold = os.environ.get("NWN_TEST_HOLD", "30").strip()
    check(re.fullmatch(r"[0-9]+(\.[0-9]+)?", raw_hold)
          is not None,
          f"usage: NWN_TEST_HOLD {raw_hold!r} is not "
          "a plain number")
    hold = float(raw_hold)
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


def readback_row(db, row_id, tool, expected):
    """Bind a queued row id to the call that queued it.

    expected maps column -> exact value (None means NULL or
    empty, the two spellings of an omitted field).
    """
    uri = "file:" + pathname2url(os.path.abspath(db)) \
        + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            row = conn.execute(
                "SELECT action, target_tag, location, param, "
                "status FROM bridge_action_queue WHERE id = ?",
                (row_id,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise Fail(f"bridge: cannot read back row #{row_id} "
                   f"from {db}: {e}")
    check(row is not None,
          f"bridge: {tool} reported row #{row_id} but no such "
          "row exists in the DB")
    got = dict(zip(("action", "target_tag", "location",
                    "param", "status"), row))
    check(got["status"] == "pending",
          f"bridge: row #{row_id} status {got['status']!r} "
          "is not pending; a consumer already claimed it")
    for col, want in expected.items():
        have = got[col]
        ok = have in (None, "") if want is None else have == want
        check(ok, f"bridge: row #{row_id} {col} {have!r} "
                  f"does not match {tool} {want!r}")
    print(f"    readback row #{row_id}: {got}")


def run_mode(c, mode, bridge_db=None, e2e=None):
    result = c.send("initialize", {
        "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
        "clientInfo": {"name": "mcp-test-client", "version": "0"}})
    check(isinstance(result, dict),
          "protocol: initialize result is not an object")
    info = result.get("serverInfo")
    check(isinstance(info, dict)
          and info.get("name") == "nwn-dm-mcp"
          and isinstance(info.get("version"), str)
          and bool(info["version"]),
          f"protocol: unexpected serverInfo {info!r}")
    check(result.get("protocolVersion") == PROTOCOL_VERSION,
          "protocol: negotiated protocolVersion "
          f"{result.get('protocolVersion')!r} != "
          f"{PROTOCOL_VERSION!r}")
    caps = result.get("capabilities")
    check(isinstance(caps, dict),
          f"protocol: initialize capabilities malformed: "
          f"{caps!r}")
    check(isinstance(caps.get("tools"), dict),
          "protocol: initialize capabilities lack tools")
    print(f"server: {info.get('name')} {info.get('version')} "
          f"protocol {result['protocolVersion']} "
          f"via {c.argv!r} (cwd {ROOT})"
          + (" [stub override]" if c.stub else ""))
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
    check(all(isinstance(t.get("inputSchema"), dict)
              and t["inputSchema"].get("type") == "object"
              for t in tools),
          "protocol: tools/list entry lacks an object "
          "inputSchema")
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
        print(f"smoke mode: {c.pass_label}")
    elif mode == "bridge":
        calls = [
            ("dm_jump", {"target_tag": "wp_entry"},
             {"action": "jump", "target_tag": "wp_entry",
              "location": None, "param": None}),
            ("dm_spawn", {"resref": "nw_goblin",
                          "location": "area1:1:2:3"},
             {"action": "spawn", "target_tag": None,
              "location": "area1:1:2:3", "param": "nw_goblin"}),
            ("dm_freeze", {"target_tag": "boss_01"},
             {"action": "freeze", "target_tag": "boss_01",
              "location": None, "param": None}),
            ("dm_inspect", {"target_tag": "door_01"},
             {"action": "inspect", "target_tag": "door_01",
              "location": None, "param": None}),
        ]
        for tool, args, expected in calls:
            text, err = c.call(tool, args)
            show(tool, text, err)
            check(not err, f"tool: {tool} returned isError")
            m = re.match(
                r"Queued bridge action '([a-z_]+)' as row "
                r"#(\d+) \(status 'pending'\)", text)
            check(m is not None
                  and m.group(1) == expected["action"],
                  f"tool: {tool} reply does not anchor a "
                  f"pending {expected['action']} row: "
                  f"{text[:200]!r}")
            readback_row(bridge_db, int(m.group(2)), tool,
                         expected)
        print(f"bridge mode: {c.pass_label}")
    elif mode == "e2e":
        connect_args, hold = e2e
        connect_sent = False
        primary = None
        try:
            connect_sent = True
            text, err = c.call("dm_connect", connect_args)
            show("dm_connect", text, err)
            check(not err and text.startswith(
                "Connected and in-world"),
                "tool: dm_connect did not report in-world")
            text, err = c.call("dm_status")
            show("dm_status", text, err)
            check(not err and session_state(text) == "in-world",
                  "tool: dm_status state is not 'in-world'")
            text, err = c.call("dm_who")
            show("dm_who", text, err)
            check(not err and "Present as DM:" in text,
                  "tool: dm_who does not witness the DM seat "
                  f"present: {text[:200]!r}")
            text, err = c.call("dm_say", {
                "text": "mcp e2e test: DM presence online"})
            show("dm_say", text, err)
            check(not err and text.startswith(
                "DM chat queued"),
                "tool: dm_say did not witness queueing: "
                f"{text[:200]!r}")
            print(f"holding {hold:g}s...")
            time.sleep(hold)
            text, err = c.call("dm_status")
            show("dm_status (after hold)", text, err)
            check(not err and session_state(text) == "in-world",
                  "tool: dm_status after hold is not 'in-world'")
        except BaseException as e:
            primary = e
        if connect_sent:
            # Disconnect is attempted whenever dm_connect was
            # sent, even if its verdict failed: the seat may
            # be in-world behind a malformed reply.
            try:
                text, err = c.call("dm_disconnect")
                show("dm_disconnect", text, err)
                check(not err and text.startswith("Disconnected."),
                      "tool: dm_disconnect did not confirm "
                      "disconnect; seat may still be connected")
            except BaseException as cleanup:
                if primary is None:
                    raise
                raise Fail(f"{primary}; cleanup also failed: "
                           f"{cleanup}") from primary
        if primary is not None:
            raise primary
        print(f"e2e mode: {c.pass_label}")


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
    if not (math.isfinite(ns.timeout)
            and 0 < ns.timeout <= MAX_TIMEOUT):
        parser.error("--timeout must be finite and within "
                     f"0..{MAX_TIMEOUT:g} s")
    # Validate mode preconditions BEFORE spawning anything.
    try:
        bridge_db = (validate_bridge_db(ns.allow_live_bridge)
                     if ns.mode == "bridge" else None)
        e2e = validate_e2e_env() if ns.mode == "e2e" else None
    except Fail as e:
        print(f"FAIL {e}", file=sys.stderr)
        return 2
    try:
        c = Client(child_env(ns.mode), timeout=ns.timeout)
    except Fail as e:
        print(f"FAIL {e}", file=sys.stderr)
        return 1
    failure = None
    try:
        run_mode(c, ns.mode, bridge_db=bridge_db, e2e=e2e)
    except Fail as e:
        failure = e
    except Exception as e:
        failure = Fail(f"internal: unexpected "
                       f"{type(e).__name__}: {e}")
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
        c.dispose()
        return 1
    c.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
