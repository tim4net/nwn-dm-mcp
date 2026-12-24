#!/usr/bin/env python3
"""dm_remote config / CLI / heartbeat / reader validators,
audit-hardened (#624).

Every verdict goes through counted check()/check_eq()/
check_raises() helpers raising AssertionError, so the
verdict survives python3 -O (the old file was pytest-only
with 9 bare asserts and no standalone runner: as a script
it evaluated zero shapes and exited 0). An AST self-check
pins zero bare asserts and the final line pins the exact
check count, identical plain and -O.

Exact pins: full load_config dicts (defaults, expansion,
injected _path), one refusal leg per load_config branch
with message substring, main no-side-effect surface
(ensure_daemon AND send_op counted, stderr pinned) for
every bad-input shape, op dicts / stdout / exit codes for
call/rpc/status/start/stop/stale-check, heartbeat parse
matrix (bounded read, exact two fields, ready-pid
cross-check), classify_staleness verdict tuples including
boundary and future-skew, and reader routing (notification,
server request, duplicate first-wins, unknown/bool/
unhashable ids, malformed lines, over-cap resync, EOF
dead-marking and slot wake, last_rx/_malformed_at stamps).

Src fix found by the new legs (#624): a bridge_db_by_port
key with thousands of digits crashed load_config with a
bare ValueError from int() (the 4300-digit conversion
limit) instead of the DriverError every other malformed
config raises; canonical port keys are at most 5 digits,
so the length is now refused before int() runs.

Residuals pinned as-is, not endorsed: explicit null
default_port / bridge_db_by_port load and stay in the
dict (absent and null are conflated by cfg.get); a
garbage ready file is ignored rather than refusing the
heartbeat; classify_staleness age == max_age is fresh
and future skew of exactly HEARTBEAT_MAX_SKEW is fresh.

Run: python3 tests/test_dm_remote_config_cli_validators.py
"""
import ast
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "dm_remote.py"

CHECKS = [0]
EXPECTED_CHECKS = 244


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            f"{label}: got {got!r}, want {want!r}")


def check_raises(fn, exc, label, needle=None):
    CHECKS[0] += 1
    try:
        fn()
    except exc as e:
        if needle is not None and needle not in str(e):
            raise AssertionError(
                f"{label}: {needle!r} not in {e!r}")
        return
    raise AssertionError(f"{label}: no {exc.__name__} raised")


def load_module():
    # Realpath load inside the run (not import time), so a
    # collection error cannot masquerade as a test verdict
    # and a symlinked invocation tests this tree.
    spec = importlib.util.spec_from_file_location(
        "dm_remote", os.path.realpath(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dm = load_module()
CFG_COUNTER = [0]


def write_cfg(tmp, body):
    # Unique name per leg: no leftover-body overwrite.
    CFG_COUNTER[0] += 1
    cfg = pathlib.Path(tmp) / f"driver-{CFG_COUNTER[0]}.json"
    cfg.write_text(body)
    return str(cfg)


BASE = {"ssh_command": ["inert-ssh-sentinel"],
        "remote_launcher": "inert-launcher-sentinel"}


def cfg_body(**over):
    body = dict(BASE)
    body.update(over)
    return json.dumps(body)


def test_load_config(tmp):
    # Full-config leg: whole returned dict pinned.
    good = {"ssh_command": ["inert-ssh-sentinel", "inert-target"],
            "remote_launcher": "inert-launcher-sentinel",
            "state_dir": str(pathlib.Path(tmp) / "state"),
            "default_port": 5122,
            "bridge_db_by_port": {"5122": "inert-bridge.db",
                                  "1": "inert-low.db",
                                  "65535": "inert-high.db"}}
    path = write_cfg(tmp, json.dumps(good))
    want = dict(good)
    want["_path"] = path
    check_eq(dm.load_config(path), want, "full config dict")

    # Minimal leg: defaults pinned whole, no port/bridge
    # keys invented.
    path = write_cfg(tmp, cfg_body())
    check_eq(dm.load_config(path),
             {"ssh_command": ["inert-ssh-sentinel"],
              "remote_launcher": "inert-launcher-sentinel",
              "state_dir": os.path.expanduser(
                  "~/.cache/nwn-dm-driver"),
              "_path": path},
             "minimal config defaults")

    # state_dir ~ expansion and boundary ports.
    path = write_cfg(tmp, cfg_body(
        state_dir="~/inert-state", default_port=1))
    got = dm.load_config(path)
    check_eq(got["state_dir"],
             os.path.expanduser("~/inert-state"),
             "state_dir expanduser")
    check_eq(got["default_port"], 1, "port 1 legal")
    path = write_cfg(tmp, cfg_body(default_port=65535))
    check_eq(dm.load_config(path)["default_port"], 65535,
             "port 65535 legal")

    # Explicit nulls load and stay (residual, pinned).
    path = write_cfg(tmp, cfg_body(
        default_port=None, bridge_db_by_port=None))
    got = dm.load_config(path)
    check_eq((got["default_port"], got["bridge_db_by_port"]),
             (None, None), "explicit nulls pinned as-is")

    # Config path itself is expanduser-ed.
    home = pathlib.Path(tmp) / "home"
    home.mkdir()
    (home / "cfg.json").write_text(cfg_body())
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = str(home)
    try:
        got = dm.load_config("~/cfg.json")
    finally:
        if old_home is None:
            del os.environ["HOME"]
        else:
            os.environ["HOME"] = old_home
    check_eq(got["_path"], str(home / "cfg.json"),
             "config path expanduser")

    # Refusal matrix: one leg per branch, message pinned.
    bad = [
        ("[1, 2]", "must be a JSON object"),
        ('"hi"', "must be a JSON object"),
        ("42", "must be a JSON object"),
        ("null", "must be a JSON object"),
        ("true", "must be a JSON object"),
        ("not json {", "is not JSON"),
        ("", "is not JSON"),
        ("[" * 10000 + "]" * 10000, "is not JSON"),
        (cfg_body(typo_key=1), "unknown key(s): typo_key"),
        (cfg_body(zzz=1, aaa=2), "unknown key(s): aaa, zzz"),
        (json.dumps({"remote_launcher": "x"}),
         "ssh_command must be a non-empty list of strings"),
        (json.dumps({"ssh_command": ["x"]}),
         "must set ssh_command and remote_launcher"),
        (cfg_body(ssh_command="ssh host"),
         "ssh_command must be"),
        (cfg_body(ssh_command=[123]), "ssh_command must be"),
        (cfg_body(ssh_command=[True]), "ssh_command must be"),
        (cfg_body(ssh_command=[]), "ssh_command must be"),
        (cfg_body(ssh_command=[""]), "ssh_command must be"),
        (cfg_body(ssh_command=None), "ssh_command must be"),
        (cfg_body(remote_launcher=42), "must set ssh_command"),
        (cfg_body(remote_launcher=""), "must set ssh_command"),
        (cfg_body(remote_launcher=None), "must set ssh_command"),
        (cfg_body(state_dir=42), "state_dir must be"),
        (cfg_body(state_dir=""), "state_dir must be"),
        (cfg_body(state_dir=None), "state_dir must be"),
        (cfg_body(default_port="5122"), "default_port must be"),
        (cfg_body(default_port=True), "default_port must be"),
        (cfg_body(default_port=0), "default_port must be"),
        (cfg_body(default_port=-1), "default_port must be"),
        (cfg_body(default_port=65536), "default_port must be"),
        (cfg_body(default_port=5122.0), "default_port must be"),
        (cfg_body(bridge_db_by_port=[1]),
         "bridge_db_by_port must map"),
        (cfg_body(bridge_db_by_port={"5122": 42}),
         "bridge_db_by_port must map"),
        (cfg_body(bridge_db_by_port={"5122": ""}),
         "bridge_db_by_port must map"),
        (cfg_body(bridge_db_by_port={"05122": "x.db"}),
         "bridge_db_by_port must map"),
        (cfg_body(bridge_db_by_port={"5122.0": "x.db"}),
         "bridge_db_by_port must map"),
        (cfg_body(bridge_db_by_port={"spike": "x.db"}),
         "bridge_db_by_port must map"),
        (cfg_body(bridge_db_by_port={"0": "x.db"}),
         "bridge_db_by_port must map"),
        (cfg_body(bridge_db_by_port={"65536": "x.db"}),
         "bridge_db_by_port must map"),
        (cfg_body(bridge_db_by_port={"": "x.db"}),
         "bridge_db_by_port must map"),
        # Thousands-of-digits key: bare ValueError from
        # int() before the #624 length guard.
        (cfg_body(bridge_db_by_port={"9" * 5000: "x.db"}),
         "bridge_db_by_port must map"),
        ('{"ssh_command": ["a"], "ssh_command": ["b"],'
         ' "remote_launcher": "x"}', "is not JSON"),
        ('{"ssh_command": ["a"], "remote_launcher": "x",'
         ' "bridge_db_by_port": {"5122": "a.db",'
         ' "5122": "b.db"}}', "is not JSON"),
        (cfg_body(default_port=float("nan")).replace(
            "NaN", "NaN"), "is not JSON"),
        ('{"ssh_command": ["a"], "remote_launcher": "x",'
         ' "default_port": Infinity}', "is not JSON"),
        ('{"ssh_command": ["a"], "remote_launcher": "x",'
         ' "default_port": -Infinity}', "is not JSON"),
        ('{"ssh_command": ["a"], "remote_launcher": "x",'
         ' "default_port": 1e999}', "is not JSON"),
    ]
    for body, needle in bad:
        p = write_cfg(tmp, body)
        check_raises(lambda p=p: dm.load_config(p),
                     dm.DriverError,
                     f"load_config refusal {body[:40]!r}",
                     needle)

    # Missing file and directory path refuse as DriverError.
    check_raises(
        lambda: dm.load_config(str(pathlib.Path(tmp) / "nope")),
        dm.DriverError, "missing config", "cannot read")
    check_raises(lambda: dm.load_config(tmp),
                 dm.DriverError, "directory config",
                 "cannot read")


class MainStub:
    """Manual monkeypatch with restore; counts every
    side-effect surface (ensure_daemon and send_op)."""

    def __init__(self, responses=(), alive=False,
                 heartbeat=None):
        self.cfg = {"state_dir": "inert-state-dir"}
        self.ensured = []
        self.sent = []
        self.responses = list(responses)
        self.alive = alive
        self.heartbeat = heartbeat
        self.saved = {}

    def __enter__(self):
        stub = self

        def send_op(cfg, op, timeout=None):
            stub.sent.append((cfg, op, timeout))
            resp = stub.responses.pop(0) if stub.responses \
                else {"result": {"content": [
                    {"type": "text", "text": "ok-text"}],
                    "isError": False}}
            if isinstance(resp, Exception):
                raise resp
            return resp

        for name, fn in (
                ("load_config", lambda path: stub.cfg),
                ("ensure_daemon",
                 lambda cfg: stub.ensured.append(cfg)),
                ("send_op", send_op),
                ("daemon_alive", lambda cfg: stub.alive),
                ("read_heartbeat",
                 lambda state_dir: stub.heartbeat)):
            self.saved[name] = getattr(dm, name)
            setattr(dm, name, fn)
        return self

    def __exit__(self, *exc):
        for name, fn in self.saved.items():
            setattr(dm, name, fn)
        return False

    def run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = dm.main(argv)
        return code, out.getvalue(), err.getvalue()


def test_main_bad_input():
    bad = [
        (["call", "dm_status", "--args", "not json"],
         "bad JSON"),
        (["call", "dm_status", "--args", "[1, 2]"],
         "--args must be a JSON object"),
        (["call", "dm_status", "--args", "42"],
         "--args must be a JSON object"),
        (["call", "dm_status", "--args", "null"],
         "--args must be a JSON object"),
        (["call", "dm_status", "--args",
          '{"port": 5121, "port": 5122}'], "bad JSON"),
        (["call", "dm_status", "--args",
          '{"nested": {"a": 1, "a": 2}}'], "bad JSON"),
        (["call", "dm_status", "--args", '{"port": NaN}'],
         "bad JSON"),
        (["call", "dm_status", "--args",
          '{"port": Infinity}'], "bad JSON"),
        (["call", "dm_status", "--args",
          "[" * 10000 + "]" * 10000], "bad JSON"),
        (["rpc", "not json"], "bad JSON"),
        (["rpc", "[1, 2]"], "rpc message must be"),
        (["rpc", "null"], "rpc message must be"),
        (["rpc", '{"id": 1, "id": 2}'], "bad JSON"),
        (["rpc", '{"id": NaN}'], "bad JSON"),
        (["rpc", "[" * 10000 + "]" * 10000], "bad JSON"),
    ]
    for argv, needle in bad:
        with MainStub() as stub:
            code, out, err = stub.run(argv)
            check_eq(code, 2, f"bad input exit {argv[0]}")
            check_eq(stub.ensured, [],
                     f"bad input never ensures {argv[0]}")
            check_eq(stub.sent, [],
                     f"bad input never sends {argv[0]}")
            check_eq(out, "", "bad input stdout empty")
            check(err.startswith("dm_remote: ")
                  and needle in err,
                  f"bad input stderr {err!r}")


def test_main_legal_and_exits():
    # Legal call: op dict, stdout, exit pinned.
    with MainStub() as stub:
        code, out, err = stub.run(
            ["call", "dm_status", "--args", '{"port": 5122}'])
        check_eq((code, out, err), (0, "ok-text\n", ""),
                 "legal call surface")
        check_eq(stub.ensured, [stub.cfg], "legal call ensures")
        check_eq(stub.sent,
                 [(stub.cfg,
                   {"op": "call", "name": "dm_status",
                    "args": {"port": 5122}}, None)],
                 "legal call op")

    # isError tool result exits 1, text still printed.
    resp = {"result": {"content": [
        {"type": "text", "text": "tool failed"}],
        "isError": True}}
    with MainStub([resp]) as stub:
        code, out, err = stub.run(["call", "dm_status"])
        check_eq((code, out), (1, "tool failed\n"),
                 "isError exit")

    # JSON-RPC error envelope, non-json and --json forms.
    resp = {"jsonrpc": "2.0", "id": 7,
            "error": {"code": -1, "message": "nope"}}
    with MainStub([dict(resp)]) as stub:
        code, out, err = stub.run(["call", "dm_status"])
        check_eq(code, 1, "error envelope exit")
        check("JSON-RPC error" in err and "nope" in err,
              "error envelope stderr")
    with MainStub([dict(resp)]) as stub:
        code, out, err = stub.run(
            ["call", "dm_status", "--json"])
        check_eq(code, 1, "--json error exit")
        check_eq(json.loads(out), resp, "--json error body")

    # --json success and isError.
    resp = {"result": {"content": [], "isError": False}}
    with MainStub([dict(resp)]) as stub:
        code, out, err = stub.run(
            ["call", "dm_status", "--json"])
        check_eq((code, json.loads(out)), (0, resp),
                 "--json success")
    resp = {"result": {"content": [], "isError": True}}
    with MainStub([dict(resp)]) as stub:
        code, out, err = stub.run(
            ["call", "dm_status", "--json"])
        check_eq(code, 1, "--json isError exit")

    # driver_error refuses (exit 2) on call, rpc, status.
    for argv in (["call", "dm_status"],
                 ["rpc", '{"id": 1, "method": "ping"}'],
                 ["status"]):
        with MainStub([{"driver_error": "daemon gone"}]) \
                as stub:
            code, out, err = stub.run(argv)
            check_eq(code, 2, f"driver_error exit {argv[0]}")
            check("daemon gone" in err,
                  "driver_error stderr")

    # rpc legal + error envelope.
    resp = {"jsonrpc": "2.0", "id": 1, "result": {"ok": 1}}
    with MainStub([dict(resp)]) as stub:
        code, out, err = stub.run(
            ["rpc", '{"id": 1, "method": "ping"}'])
        check_eq((code, json.loads(out)), (0, resp),
                 "rpc legal")
        check_eq(stub.sent[0][1],
                 {"op": "rpc",
                  "message": {"id": 1, "method": "ping"}},
                 "rpc op")
    with MainStub([{"error": {"message": "bad"}}]) as stub:
        code, out, err = stub.run(
            ["rpc", '{"id": 1, "method": "ping"}'])
        check_eq(code, 1, "rpc error exit")

    # status success / isError.
    with MainStub() as stub:
        code, out, err = stub.run(["status"])
        check_eq((code, out), (0, "ok-text\n"), "status ok")
        check_eq(stub.sent[0][1],
                 {"op": "call", "name": "dm_status",
                  "args": {}}, "status op")
    resp = {"result": {"content": [
        {"type": "text", "text": "sick"}], "isError": True}}
    with MainStub([resp]) as stub:
        code, out, err = stub.run(["status"])
        check_eq(code, 1, "status isError exit")

    # start / stop surfaces; stop never ensures.
    with MainStub() as stub:
        code, out, err = stub.run(["start"])
        check_eq((code, out), (0, "daemon running\n"),
                 "start surface")
        check_eq((len(stub.ensured), stub.sent), (1, []),
                 "start ensures only")
    with MainStub(alive=True) as stub:
        code, out, err = stub.run(["stop"])
        check_eq((code, out), (0, "daemon stopped\n"),
                 "stop alive surface")
        check_eq(stub.ensured, [], "stop never ensures")
        check_eq(stub.sent,
                 [(stub.cfg, {"op": "stop"}, 5)], "stop op")
    with MainStub(alive=False) as stub:
        code, out, err = stub.run(["stop"])
        check_eq((code, out), (0, "daemon not running\n"),
                 "stop dead surface")
        check_eq(stub.sent, [], "stop dead sends nothing")
    with MainStub([RuntimeError("boom")], alive=True) as stub:
        code, out, err = stub.run(["stop"])
        check_eq((code, out), (0, "daemon stopped\n"),
                 "stop send failure swallowed")

    # stale-check: fresh / stale / missing / bad max-age,
    # never ensures or sends.
    now = time.time()
    cases = [
        ({"pid": 7, "epoch": now}, [], 0, "heartbeat: fresh"),
        ({"pid": 7, "epoch": now - 10000}, [], 3,
         "heartbeat: stale"),
        (None, [], 4, "heartbeat: missing"),
        ({"pid": 7, "epoch": now},
         ["--max-age", "nan"], 2, None),
        ({"pid": 7, "epoch": now},
         ["--max-age", "-1"], 2, None),
    ]
    for hb, extra, want_code, needle in cases:
        with MainStub(heartbeat=hb) as stub:
            code, out, err = stub.run(
                ["stale-check"] + extra)
            check_eq(code, want_code,
                     f"stale-check exit {want_code}")
            check_eq((stub.ensured, stub.sent), ([], []),
                     "stale-check no side effects")
            if needle:
                check(out.startswith(needle),
                      f"stale-check stdout {out!r}")

    # argparse-level bad argv: SystemExit, usage on stderr.
    for argv in ([], ["bogus"], ["call"],
                 ["stale-check", "--max-age", "abc"]):
        with MainStub() as stub:
            out, err = io.StringIO(), io.StringIO()
            try:
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    dm.main(argv)
                raised = None
            except SystemExit as e:
                raised = e.code
            check_eq(raised, 2, f"argparse exit {argv}")
            check("usage:" in err.getvalue(),
                  "argparse usage stderr")
            check_eq((stub.ensured, stub.sent), ([], []),
                     "argparse no side effects")


def test_heartbeat(tmp):
    def hb_dir(name, body=None, ready=None):
        d = pathlib.Path(tmp) / name
        d.mkdir()
        if body is not None:
            (d / "heartbeat").write_text(body)
        if ready is not None:
            (d / "ready").write_text(ready)
        return str(d)

    check_eq(dm.read_heartbeat(hb_dir("missing")), None,
             "heartbeat missing")
    for i, body in enumerate((
            "", "123\n", "123 1000 extra\n", "abc 1000\n",
            "12.5 1000\n", "123 abc\n", "123 nan\n",
            "123 inf\n", "123 -inf\n", "123 1e999\n",
            "-5 1000\n", "0 1000\n",
            "9" * 5000 + " 1000\n")):
        check_eq(dm.read_heartbeat(hb_dir(f"bad{i}", body)),
                 None, f"heartbeat bad {body[:20]!r}")
    # Bounded read: exactly at cap parses, one over refuses.
    body = "123 1000.5" + " " * (128 - len("123 1000.5"))
    check_eq(len(body), 128, "heartbeat cap fixture")
    check_eq(dm.read_heartbeat(hb_dir("atcap", body)),
             {"pid": 123, "epoch": 1000.5}, "heartbeat at cap")
    check_eq(dm.read_heartbeat(hb_dir("overcap", body + " ")),
             None, "heartbeat over cap")
    check_eq(dm.read_heartbeat(
        hb_dir("good", "123 1000.5\n")),
        {"pid": 123, "epoch": 1000.5}, "heartbeat good")
    # Ready-pid cross-check: match ok, mismatch refuses,
    # garbage ready ignored (residual, pinned).
    check_eq(dm.read_heartbeat(
        hb_dir("readyok", "123 1000.5\n", ready="123\n")),
        {"pid": 123, "epoch": 1000.5}, "ready match")
    check_eq(dm.read_heartbeat(
        hb_dir("readybad", "123 1000.5\n", ready="999\n")),
        None, "ready mismatch")
    check_eq(dm.read_heartbeat(
        hb_dir("readygarbage", "123 1000.5\n", ready="junk")),
        {"pid": 123, "epoch": 1000.5},
        "ready garbage ignored pinned")

    # classify_staleness verdict tuples, all branches.
    hb = {"pid": 7, "epoch": 1000.0}
    check_eq(dm.classify_staleness(None, 2000.0, 60.0),
             ("missing", None), "classify missing")
    check_eq(dm.classify_staleness(hb, 1030.0, 60.0),
             ("fresh", 30.0), "classify fresh")
    check_eq(dm.classify_staleness(hb, 1060.0, 60.0),
             ("fresh", 60.0), "classify boundary fresh")
    check_eq(dm.classify_staleness(hb, 1060.5, 60.0),
             ("stale", 60.5), "classify stale")
    check_eq(dm.classify_staleness(hb, 940.0, 60.0),
             ("fresh", -60.0), "classify skew boundary")
    check_eq(dm.classify_staleness(hb, 939.5, 60.0),
             ("stale", -60.5), "classify future skew stale")
    check_eq(dm.classify_staleness(hb, 1000.0, 0),
             ("fresh", 0.0), "classify zero max-age")
    for bad_age in (float("nan"), float("inf"),
                    float("-inf"), -1, True, "60", None):
        check_raises(
            lambda a=bad_age: dm.classify_staleness(
                hb, 2000.0, a),
            dm.DriverError, f"classify bad max_age {bad_age!r}",
            "max heartbeat age must be finite")


def make_daemon(lines, slot_ids=()):
    cfg = {"state_dir": "inert-state-dir",
           "ssh_command": ["inert-ssh-sentinel"],
           "remote_launcher": "inert-launcher-sentinel"}
    daemon = dm.Daemon(cfg)
    daemon.last_rx = 111.0  # sentinel: stamps must move it
    slots = {}
    for mid in slot_ids:
        event, buf = threading.Event(), []
        daemon.responses[dm._rpc_slot_key(mid)] = (event, buf)
        slots[mid] = (event, buf)
    daemon.proc = type("P", (), {
        "stdout": io.BytesIO(lines)})()
    return daemon, slots


def test_reader():
    # Notification then real id:null reply (original leg,
    # full surface pinned now).
    daemon, slots = make_daemon(
        b'{"jsonrpc":"2.0","method":'
        b'"notifications/progress","params":{}}\n'
        b'{"jsonrpc":"2.0","id":null,"result":{"ok":1}}\n',
        slot_ids=[None])
    daemon._reader()
    event, buf = slots[None]
    check_eq(buf, [{"jsonrpc": "2.0", "id": None,
                    "result": {"ok": 1}}],
             "notification not a response")
    check(event.is_set(), "null slot woken")
    check(daemon.last_rx > 111.0, "reader stamps last_rx")
    check_eq(daemon._malformed_at, None, "no malformed stamp")
    check_eq(daemon.dead, "server process ended",
             "EOF marks dead")

    # Server-initiated request (method + id) routes nowhere.
    daemon, slots = make_daemon(
        b'{"jsonrpc":"2.0","id":5,"method":"ping"}\n'
        b'{"jsonrpc":"2.0","id":5,"result":1}\n',
        slot_ids=[5])
    daemon._reader()
    check_eq(slots[5][1],
             [{"jsonrpc": "2.0", "id": 5, "result": 1}],
             "server request not a response")

    # Duplicate reply: first wins, event set once surface.
    daemon, slots = make_daemon(
        b'{"id":5,"result":"first"}\n'
        b'{"id":5,"result":"second"}\n', slot_ids=[5])
    daemon._reader()
    check_eq(slots[5][1], [{"id": 5, "result": "first"}],
             "duplicate reply first wins")

    # Unknown id: routes nowhere, still stamps last_rx,
    # known slot buf untouched but woken at EOF.
    daemon, slots = make_daemon(
        b'{"id":99,"result":1}\n', slot_ids=[5])
    daemon._reader()
    check_eq(slots[5][1], [], "unknown id buf empty")
    check(slots[5][0].is_set(), "EOF wakes all slots")
    check(daemon.last_rx > 111.0, "unknown id stamps last_rx")

    # Garbage matrix: malformed, non-object, duplicate key,
    # non-finite, bool id, unhashable id, blank lines --
    # none stamps last_rx, malformed stamp set, reader
    # survives to route the next real reply.
    daemon, slots = make_daemon(
        b"\n"
        b"not json\n"
        b"[1, 2]\n"
        b'"just a string"\n'
        b'{"id":5,"id":6,"result":1}\n'
        b'{"id":NaN,"result":1}\n'
        b'{"id":true,"result":1}\n'
        b'{"id":[5],"result":1}\n'
        b'{"id":{"x":1},"result":1}\n'
        b'{"id":5,"result":"landed"}\n',
        slot_ids=[5])
    daemon._reader()
    check_eq(slots[5][1], [{"id": 5, "result": "landed"}],
             "reader survives garbage to next reply")
    check(daemon._malformed_at is not None,
          "garbage sets malformed stamp")
    check_eq(daemon.dead, "server process ended",
             "garbage does not kill reader early")

    # Garbage only: last_rx sentinel untouched.
    daemon, slots = make_daemon(b"garbage\n[1]\n",
                                slot_ids=[5])
    daemon._reader()
    check_eq(daemon.last_rx, 111.0,
             "garbage never stamps last_rx")
    check_eq(slots[5][1], [], "garbage routes nowhere")

    # Notification only: stamps last_rx, no malformed.
    daemon, slots = make_daemon(
        b'{"method":"notifications/x","params":{}}\n',
        slot_ids=[None])
    daemon._reader()
    check(daemon.last_rx > 111.0,
          "notification stamps last_rx")
    check_eq((slots[None][1], daemon._malformed_at),
             ([], None), "notification clean surface")

    # EOF without trailing newline still routes the reply.
    daemon, slots = make_daemon(b'{"id":5,"result":1}',
                                slot_ids=[5])
    daemon._reader()
    check_eq(slots[5][1], [{"id": 5, "result": 1}],
             "EOF no-newline reply lands")

    # Empty stream: dead, slots woken, nothing stamped.
    daemon, slots = make_daemon(b"", slot_ids=[5, None])
    daemon._reader()
    check_eq(daemon.dead, "server process ended",
             "empty stream dead")
    check(all(e.is_set() for e, _ in slots.values()),
          "empty stream wakes slots")
    check_eq(daemon.last_rx, 111.0, "empty stream no stamp")

    # Over-cap line (cap patched small): drained, refused
    # as malformed, next reply resyncs and lands.
    saved_cap = dm.MAX_REPLY_LINE_BYTES
    dm.MAX_REPLY_LINE_BYTES = 32
    try:
        daemon, slots = make_daemon(
            b"x" * 200 + b"\n"
            b'{"id":5,"result":1}\n', slot_ids=[5])
        daemon._reader()
    finally:
        dm.MAX_REPLY_LINE_BYTES = saved_cap
    check_eq(slots[5][1], [{"id": 5, "result": 1}],
             "over-cap line resyncs")
    check(daemon._malformed_at is not None,
          "over-cap sets malformed stamp")


def main():
    # AST self-check: zero bare asserts in this file.
    tree = ast.parse(pathlib.Path(__file__).read_text())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    with tempfile.TemporaryDirectory() as tmp:
        test_load_config(tmp)
        test_heartbeat(tmp)
    test_main_bad_input()
    test_main_legal_and_exits()
    test_reader()
    check_eq(CHECKS[0], EXPECTED_CHECKS, "exact check count")
    print(f"PASS test_dm_remote_config_cli_validators "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
