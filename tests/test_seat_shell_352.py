#!/usr/bin/env python3
"""Seat supervisor/bootstrap shell layer (#352), audit-hardened (#693).

Every verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O
(the old file had 81 bare asserts and no denominator; under
-O it passed while subprocess side effects still ran). An AST
self-check pins zero bare asserts, a negative control proves
check() can fail, and the final line pins the exact check
count, identical plain and -O. Functions run under a main
guard; import is inert; paths anchor to this file, not cwd.

Stubs are faithful now: dm_remote stub refuses unknown verbs
and misplaced --config, writes the connected marker only on
connect success, and serves scripted status/stale sequences
(no mid-test scenario-file flip races); herdr stub keys
process-info per pane. Env is hermetic (no ambient SEAT_/
HERDR_ leakage). Negative legs are state-gated on the named
failure census reaching escalation, not fixed sleeps, and
stdout/stderr are captured separately.

Exact pins: per-seat bad-port and tuning matrices (zero,
huge-overflow, leading-zero, fractional shapes); identity
matrix (account/port/host/missing/duplicate/CRLF/kind/case);
full connect-args tables per wrapper; census counts,
escalation, reset after success, connect rc/timeout legs,
stale-check rc matrix; pid-kill foreign/spoof/malformed/
TERM-then-KILL with per-seat parity; bootstrap behavioural
legs for all three wrappers with rc/malformed matrix per
herdr call, exact call sequences, readiness poll count,
root-pane shapes; singleton lock release, TERM/INT/HUP
traps, exact log-rotation content, full systemd unit table.

Src fixes landed with this rewrite: zero/huge tuning values
and leading-zero/huge ports refused by name (zero timeout
disabled timeout(1); huge port overflowed the range test
and was accepted); status parse is kind-specific, CR-safe,
first-line-wins; stale-check unexpected rc is a named
failure instead of silently disabling the guard; heartbeat
pid 0 refused; SIGHUP trapped; singleton/bootstrap lock
fd no longer inherited by children (an orphaned nap sleep
held the flock after supervisor exit and refused restart); bootstrap fractional wait,
zero poll/call-timeout refused, is_root string "false" no
longer flags a root pane, workspace/pane ids with
whitespace refused.

Residuals pinned as-is, not endorsed: Target host is not
identity-checked; daemon identity accepts any */dm_remote.py
path with the config token and _daemon anywhere in argv
(spoof leg proves it); alternating failure classes reset
the escalation counter (flapping never escalates); herdr
readiness ignores the status rc when the text says running;
already-running tree search accepts an exact argv, or the
bare supervisor path string, nested anywhere in the
process-info JSON; pane-run success is not
verified after start; herdr.service has no StartLimit bound;
state-dir symlink is followed; log detail is not sanitized
for control bytes.

Run: python3 tests/test_seat_shell_352.py
"""
import ast
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEAT = ROOT / "seat"

CHECKS = [0]
EXPECTED_CHECKS = 593


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r, want %r" % (label, got, want))


DM_REMOTE_STUB = r'''
import json, os, signal, sys, time
log = os.environ.get("STUB_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
scen = {}
path = os.environ.get("STUB_SCENARIO")
if path and os.path.exists(path):
    with open(path) as f:
        scen = json.load(f)
args = sys.argv[1:]
if len(args) < 3 or args[0] != "--config":
    print("stub: --config must come first", file=sys.stderr)
    sys.exit(9)
rest = args[2:]
marker = os.environ.get("STUB_CONNECTED_MARKER", "")
state = os.environ.get("STUB_STATE", "")

def seq_value(key, count_key):
    seq = scen.get(key)
    if not seq:
        return None
    cf = state + "." + count_key
    n = 0
    if os.path.exists(cf):
        n = int(open(cf).read() or 0)
    with open(cf, "w") as f:
        f.write(str(n + 1))
    return seq[min(n, len(seq) - 1)]

if rest == ["_daemon"]:
    if scen.get("daemon_ignore_term"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(60)
    sys.exit(0)
if rest == ["stale-check"]:
    rc = seq_value("stale_rc_sequence", "stale-count")
    if rc is None:
        rc = scen.get("stale_rc", 4)
    print("heartbeat: stub")
    sys.exit(int(rc))
if rest == ["stop"]:
    print("daemon stopped")
    sys.exit(int(scen.get("stop_rc", 0)))
if len(rest) == 4 and rest[0] == "call" and \
        rest[1] in ("dm_connect", "player_connect") and \
        rest[2] == "--args":
    if scen.get("connect_sleep"):
        time.sleep(float(scen["connect_sleep"]))
    rc = int(scen.get("connect_rc", 0))
    if marker and rc == 0:
        with open(marker, "w") as f:
            f.write("1")
    print("connect stub")
    sys.exit(rc)
if rest == ["status"] or rest == ["call", "player_status"]:
    if scen.get("status_sleep"):
        time.sleep(float(scen["status_sleep"]))
    text = seq_value("status_text_sequence", "status-count")
    if text is None:
        text = scen.get("status_text", "")
    if marker and os.path.exists(marker) and \
            scen.get("status_after_connect_text"):
        text = scen["status_after_connect_text"]
    sys.stdout.write(text)
    if scen.get("status_stderr"):
        sys.stderr.write(scen["status_stderr"])
    sys.exit(int(scen.get("status_rc", 0)))
print("stub: unknown verb %r" % (rest,), file=sys.stderr)
sys.exit(9)
'''

HERDR_STUB = r'''
import json, os, sys, time
log = os.environ.get("HERDR_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
scen = {}
path = os.environ.get("HERDR_SCENARIO")
if path and os.path.exists(path):
    with open(path) as f:
        scen = json.load(f)
args = sys.argv[1:]
state = os.environ.get("HERDR_STATE", "")
if scen.get("call_sleep"):
    time.sleep(float(scen["call_sleep"]))
if args == ["status"]:
    count_file = state + ".status-count"
    n = 0
    if os.path.exists(count_file):
        n = int(open(count_file).read() or 0)
    n += 1
    with open(count_file, "w") as f:
        f.write(str(n))
    if n <= int(scen.get("status_fail_times", 0)):
        print("status: starting")
    else:
        print(scen.get("status_text", "status: running"))
    sys.exit(int(scen.get("status_rc", 0)))
if args == ["workspace", "list"]:
    sys.stdout.write(scen.get("workspace_list", ""))
    sys.exit(int(scen.get("workspace_list_rc", 0)))
if args[:2] == ["workspace", "create"]:
    sys.stdout.write(scen.get("workspace_create", ""))
    sys.exit(int(scen.get("workspace_create_rc", 0)))
if args == ["pane", "list"]:
    sys.stdout.write(scen.get("pane_list", ""))
    sys.exit(int(scen.get("pane_list_rc", 0)))
if args[:2] == ["pane", "process-info"]:
    pane = args[args.index("--pane") + 1] \
        if "--pane" in args else ""
    ran = state + ".ran." + pane.replace("/", "_")
    if state and os.path.exists(ran):
        sys.stdout.write(scen.get("process_info_after_run", ""))
    else:
        sys.stdout.write(scen.get("process_info", ""))
    sys.exit(int(scen.get("process_info_rc", 0)))
if args[:2] == ["pane", "run"]:
    if state and len(args) > 2:
        with open(state + ".ran." + args[2].replace("/", "_"),
                  "w") as f:
            f.write("1")
    print("ran")
    sys.exit(int(scen.get("pane_run_rc", 0)))
print("unknown herdr stub call", args, file=sys.stderr)
sys.exit(9)
'''

IN_WORLD_DM = (
    "Session state: in-world (phase: in-world)\n"
    "Target: saskia2 @ 127.0.0.1:51220\n")
LOBBY_DM = (
    "Session state: lobby (phase: lobby)\n"
    "Target: saskia2 @ 127.0.0.1:51220\n")
IN_WORLD_DM1 = IN_WORLD_DM.replace("saskia2", "dm1account")
IN_WORLD_PLAYER = (
    "Player session state: in-world (phase: in-world)\n"
    "Target: playbot2 @ 127.0.0.1:51220\n")
LOBBY_PLAYER = (
    "Player session state: lobby (phase: lobby)\n"
    "Target: playbot2 @ 127.0.0.1:51220\n")

SUPERVISORS = {
    "dm": "seat_supervisor.sh",
    "player": "player_seat_supervisor.sh",
    "dm2": "seat_supervisor_dm2.sh",
}
BOOTSTRAPS = {
    "dm": ("herdr_bootstrap.sh", "dm-seat",
           "seat_supervisor.sh"),
    "player": ("player_herdr_bootstrap.sh", "player-seat",
               "player_seat_supervisor.sh"),
    "dm2": ("herdr_bootstrap_dm2.sh", "dm-seat2",
            "seat_supervisor_dm2.sh"),
}
LOG_NAMES = {
    "dm": "seat-supervisor.log",
    "player": "player-seat-supervisor.log",
    "dm2": "seat-supervisor.log",
}


class SeatHome:
    def __init__(self, tmp):
        self.home = tmp / "home"
        seat_dst = self.home / "nwn-dm-mcp" / "seat"
        seat_dst.mkdir(parents=True)
        for f in SEAT.iterdir():
            if f.is_file():
                shutil.copy2(f, seat_dst / f.name)
        tools = self.home / "nwn-dm-mcp" / "tools"
        tools.mkdir(parents=True)
        (tools / "dm_remote.py").write_text(DM_REMOTE_STUB)
        bindir = self.home / ".local" / "bin"
        bindir.mkdir(parents=True)
        herdr = bindir / "herdr"
        herdr.write_text("#!/usr/bin/env python3\n" + HERDR_STUB)
        herdr.chmod(0o755)
        self.tmp = tmp
        self.stub_log = tmp / "stub.log"
        self.scenario = tmp / "scenario.json"
        self.marker = tmp / "connected.marker"
        self.stub_state = tmp / "stub-state"
        self.herdr_log = tmp / "herdr.log"
        self.herdr_scenario = tmp / "herdr-scenario.json"
        self.herdr_state = tmp / "herdr-state"
        cfg_dir = self.home / ".config" / "nwn-dm-driver"
        cfg_dir.mkdir(parents=True)
        self.state_dirs = {}
        self.configs = {}
        for name, cfg in (("dm", "driver.json"),
                          ("player", "player-driver.json"),
                          ("dm2", "dm2-driver.json")):
            sd = self.home / ".cache" / ("nwn-%s-driver" % name)
            sd.mkdir(parents=True)
            self.state_dirs[name] = sd
            (cfg_dir / cfg).write_text(json.dumps(
                {"state_dir": str(sd)}))
            self.configs[name] = cfg_dir / cfg

    def env(self, extra=None):
        # Hermetic: PATH + HOME + stub/tuning vars only, so
        # ambient SEAT_/HERDR_/DM_SEAT_ cannot leak into legs.
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.home),
            "STUB_LOG": str(self.stub_log),
            "STUB_SCENARIO": str(self.scenario),
            "STUB_CONNECTED_MARKER": str(self.marker),
            "STUB_STATE": str(self.stub_state),
            "HERDR_LOG": str(self.herdr_log),
            "HERDR_SCENARIO": str(self.herdr_scenario),
            "HERDR_STATE": str(self.herdr_state),
            "SEAT_CHECK_EVERY": "0.1",
            "SEAT_RETRY_EVERY": "0.1",
            "SEAT_CONNECT_SETTLE": "0.05",
            "SEAT_STATUS_TIMEOUT": "1",
            "SEAT_CONNECT_TIMEOUT": "2",
            "SEAT_ESCALATE_AFTER": "3",
            "SEAT_HERDR_WAIT_S": "3",
            "SEAT_HERDR_POLL_S": "0.05",
            "SEAT_HERDR_CALL_TIMEOUT": "2",
            "XDG_RUNTIME_DIR": str(self.tmp / "runtime"),
        }
        if extra:
            env.update(extra)
        return env

    def set_scenario(self, **kw):
        self.scenario.write_text(json.dumps(kw))

    def set_herdr(self, **kw):
        self.herdr_scenario.write_text(json.dumps(kw))

    def script(self, name):
        return str(self.home / "nwn-dm-mcp" / "seat" / name)

    def calls(self):
        if not self.stub_log.exists():
            return []
        return [json.loads(l) for l in
                self.stub_log.read_text().splitlines() if l]

    def verbs(self):
        out = []
        for c in self.calls():
            rest = c[2:]
            out.append(rest[1] if rest[:1] == ["call"]
                       else rest[0] if rest else "?")
        return out

    def connect_calls(self):
        return [c for c in self.calls()
                if "dm_connect" in c or "player_connect" in c]

    def herdr_calls(self):
        if not self.herdr_log.exists():
            return []
        return [json.loads(l) for l in
                self.herdr_log.read_text().splitlines() if l]

    def pane_runs(self):
        return [c for c in self.herdr_calls()
                if c[:2] == ["pane", "run"]]

    def log_text(self, seat_name):
        log = self.state_dirs[seat_name] / LOG_NAMES[seat_name]
        return log.read_text() if log.exists() else ""

    def failures(self, seat_name):
        out = []
        for line in self.log_text(seat_name).splitlines():
            if "failure class=" in line and " count=" in line:
                tail = line.split("failure class=", 1)[1]
                cls, _, rest = tail.partition(" count=")
                out.append((cls, int(rest.split(":", 1)[0])))
        return out


def wait_for(pred, label, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            check(True, label)
            return
        time.sleep(0.03)
    check(pred(), label + " (timed out)")


class Running:
    def __init__(self, seat, script, extra=None):
        self.out_file = open(seat.tmp / "run.out", "w+")
        self.err_file = open(seat.tmp / "run.err", "w+")
        self.proc = subprocess.Popen(
            ["bash", seat.script(script)],
            env=seat.env(extra),
            stdout=self.out_file, stderr=self.err_file,
            text=True)

    def stop(self, sig=signal.SIGTERM):
        if self.proc.poll() is None:
            self.proc.send_signal(sig)
            try:
                self.proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=6)
        self.out_file.seek(0)
        self.err_file.seek(0)
        return (self.proc.returncode, self.out_file.read(),
                self.err_file.read())


def run_once(seat, script, extra=None, timeout=15):
    r = subprocess.run(
        ["bash", seat.script(script)], env=seat.env(extra),
        capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def fresh():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="seat352-"))
    return tmp, SeatHome(tmp)


def cleanup(tmp):
    shutil.rmtree(tmp, ignore_errors=True)


# ---- harness -------------------------------------------------

def test_harness():
    src = pathlib.Path(__file__).read_text()
    tree = ast.parse(src)
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check_eq(len(asserts), 0, "zero bare asserts")
    before = CHECKS[0]
    try:
        check(False, "negative control")
        check(False, "negative control must raise")
    except AssertionError as e:
        check_eq(str(e), "negative control",
                 "check failure label")
    check_eq(CHECKS[0], before + 2, "negative control counted")
    tmp, seat = fresh()
    try:
        env = seat.env()
        leaked = [k for k in env if k.startswith(
            ("SEAT_", "HERDR_", "DM_SEAT_", "DM2_SEAT_",
             "PLAYER_SEAT_"))
            and k not in (
                "SEAT_CHECK_EVERY", "SEAT_RETRY_EVERY",
                "SEAT_CONNECT_SETTLE", "SEAT_STATUS_TIMEOUT",
                "SEAT_CONNECT_TIMEOUT", "SEAT_ESCALATE_AFTER",
                "SEAT_HERDR_WAIT_S", "SEAT_HERDR_POLL_S",
                "SEAT_HERDR_CALL_TIMEOUT",
                "HERDR_LOG", "HERDR_SCENARIO", "HERDR_STATE")]
        check_eq(leaked, [], "hermetic env, no ambient leakage")
        for name in list(SUPERVISORS.values()) + [
                b[0] for b in BOOTSTRAPS.values()]:
            src_mode = (SEAT / name).stat().st_mode & 0o111
            dst_mode = (pathlib.Path(seat.script(name))
                        .stat().st_mode & 0o111)
            check_eq(dst_mode, src_mode,
                     "exec bits preserved for " + name)
            check(src_mode != 0, name + " executable in repo")
    finally:
        cleanup(tmp)


# ---- config / port / tuning matrices -------------------------

BAD_PORTS = ("abc", "70000", "65536", "0", "-1", "51220.0",
             " 51220", "51220 ", "051220", "", "+51220",
             "51220;evil", "99999999999999999999", "0x5122")


def test_bad_port_matrix_per_seat():
    for seat_name, var in (("dm", "DM_SEAT_PORT"),
                           ("player", "PLAYER_SEAT_PORT"),
                           ("dm2", "DM2_SEAT_PORT")):
        tmp, seat = fresh()
        try:
            seat.set_scenario(status_text=LOBBY_DM)
            for bad in BAD_PORTS:
                rc, out, err = run_once(
                    seat, SUPERVISORS[seat_name], {var: bad})
                check_eq(rc, 2,
                         "%s port %r rc" % (seat_name, bad))
                check(var in err,
                      "%s port %r named in stderr"
                      % (seat_name, bad))
                check_eq(out, "",
                         "%s port %r stdout empty"
                         % (seat_name, bad))
            check_eq(seat.calls(), [],
                     seat_name + " bad ports never call stub")
        finally:
            cleanup(tmp)


def test_port_boundaries_accepted():
    for port in ("1", "65535"):
        tmp, seat = fresh()
        try:
            text = IN_WORLD_DM.replace("51220", port)
            seat.set_scenario(status_text=text)
            run = Running(seat, SUPERVISORS["dm2"],
                          {"DM2_SEAT_PORT": port})
            wait_for(lambda: seat.calls(),
                     "boundary port " + port + " loops")
            rc, out, err = run.stop()
            check_eq(rc, 0, "boundary port rc")
            check("target port " + port in out,
                  "boundary port named in log")
            check_eq(seat.connect_calls(), [],
                     "boundary port in-world, no connect")
        finally:
            cleanup(tmp)


def test_tuning_matrix_refused():
    bad = [
        ("SEAT_CHECK_EVERY", "0"), ("SEAT_CHECK_EVERY", "0.0"),
        ("SEAT_CHECK_EVERY", "abc"),
        ("SEAT_CHECK_EVERY", "99999999999999999999"),
        ("SEAT_RETRY_EVERY", "0"), ("SEAT_RETRY_EVERY", "-5"),
        ("SEAT_CONNECT_SETTLE", "-1"),
        ("SEAT_CONNECT_SETTLE", "1.2.3"),
        ("SEAT_STATUS_TIMEOUT", "0"),
        ("SEAT_STATUS_TIMEOUT", "00"),
        ("SEAT_CONNECT_TIMEOUT", "0"),
        ("SEAT_ESCALATE_AFTER", "0"),
        ("SEAT_ESCALATE_AFTER", "00"),
        ("SEAT_ESCALATE_AFTER", "3.0"),
        ("SEAT_ESCALATE_AFTER", "99999999999999999999"),
        ("SEAT_LOG_MAX_BYTES", "0"),
        ("SEAT_LOG_MAX_BYTES", "-100"),
        ("SEAT_LOG_MAX_BYTES", "99999999999999999999"),
    ]
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=IN_WORLD_DM)
        for var, val in bad:
            rc, out, err = run_once(seat, SUPERVISORS["dm2"],
                                    {var: val})
            check_eq(rc, 2, "%s=%r rc" % (var, val))
            check(var in err, "%s=%r named" % (var, val))
        check_eq(seat.calls(), [], "bad tuning never calls")
    finally:
        cleanup(tmp)


def test_tuning_fractional_and_zero_settle_accepted():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=IN_WORLD_DM)
        run = Running(seat, SUPERVISORS["dm2"], {
            "SEAT_CHECK_EVERY": ".5",
            "SEAT_CONNECT_SETTLE": "0",
            "SEAT_STATUS_TIMEOUT": "1.5",
            # Empty tuning var falls back to the default
            # (shell :- expansion), unlike the port vars
            # which use - and refuse empty.
            "SEAT_CONNECT_TIMEOUT": "",
        })
        wait_for(lambda: seat.calls(), "fractional tuning loops")
        rc, out, err = run.stop()
        check_eq(rc, 0, "fractional tuning clean stop")
    finally:
        cleanup(tmp)


def test_dm2_port_independent_of_dm1():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=IN_WORLD_DM)
        run = Running(seat, SUPERVISORS["dm2"],
                      {"DM_SEAT_PORT": "1111",
                       "PLAYER_SEAT_PORT": "2222"})
        wait_for(lambda: seat.calls(), "dm2 loops")
        rc, out, err = run.stop()
        check("target port 51220" in out,
              "dm2 ignores dm1/player port vars")
        check_eq(seat.connect_calls(), [], "dm2 no connect")
    finally:
        cleanup(tmp)


# ---- identity matrix -----------------------------------------

def refusal_leg(seat_name, status_text, want_class, label,
                extra=None):
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=status_text)
        run = Running(seat, SUPERVISORS[seat_name], extra)
        wait_for(
            lambda: "ESCALATED" in seat.log_text(seat_name),
            label + " escalates")
        rc, out, err = run.stop()
        fails = seat.failures(seat_name)
        check_eq([c for c, n in fails[:3]],
                 [want_class] * 3, label + " census class")
        check_eq([n for c, n in fails[:3]], [1, 2, 3],
                 label + " census counts")
        check_eq(seat.connect_calls(), [],
                 label + " never connects")
        return out
    finally:
        cleanup(tmp)


def test_identity_matrix():
    refusal_leg("dm2", IN_WORLD_DM.replace("saskia2", "dm1x"),
                "wrong-identity", "dm2 wrong account")
    refusal_leg("dm2", IN_WORLD_DM.replace("saskia2", "Saskia2"),
                "wrong-identity", "dm2 account case drift")
    refusal_leg("player",
                IN_WORLD_PLAYER.replace("51220", "5121"),
                "wrong-identity", "player wrong port")
    refusal_leg("dm2",
                "Session state: in-world (phase: in-world)\n",
                "wrong-identity", "dm2 missing Target line")
    refusal_leg("player", IN_WORLD_DM,
                "status-unparseable",
                "player rejects dm-shaped status")
    refusal_leg("dm2", IN_WORLD_PLAYER,
                "status-unparseable",
                "dm2 rejects player-shaped status")
    refusal_leg("dm2",
                " Session state: in-world (phase: in-world)\n"
                "Target: saskia2 @ 127.0.0.1:51220\n",
                "status-unparseable", "leading-space state line")
    refusal_leg("dm2", "Last error: phase: in-world (echo)\n",
                "status-unparseable", "substring phase mention")
    # Duplicate lines: first wins (src fix, was last-wins).
    refusal_leg("dm2",
                "Session state: in-world (phase: in-world)\n"
                "Target: wrongacct @ 127.0.0.1:51220\n"
                "Target: saskia2 @ 127.0.0.1:51220\n",
                "wrong-identity", "duplicate Target first wins")
    # Residual: Target host is not identity-checked.
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=IN_WORLD_DM.replace(
            "127.0.0.1", "10.9.9.9"))
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: seat.calls(), "wrong host loops")
        time.sleep(0.35)
        rc, out, err = run.stop()
        check_eq(seat.connect_calls(), [],
                 "residual: wrong host accepted in-world")
        check_eq(seat.failures("dm2"), [],
                 "residual: wrong host no failure census")
    finally:
        cleanup(tmp)
    # CRLF status parses (src fix: tport carried the CR).
    tmp, seat = fresh()
    try:
        seat.set_scenario(
            status_text=IN_WORLD_DM.replace("\n", "\r\n"))
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: seat.calls(), "CRLF status loops")
        time.sleep(0.35)
        rc, out, err = run.stop()
        check_eq(seat.connect_calls(), [], "CRLF in-world")
        check_eq(seat.failures("dm2"), [], "CRLF no failures")
    finally:
        cleanup(tmp)


def test_dm1_expected_account_env():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=IN_WORLD_DM1)
        run = Running(seat, SUPERVISORS["dm"],
                      {"DM_SEAT_ACCOUNT": "dm1account"})
        wait_for(lambda: seat.calls(), "dm1 loops")
        time.sleep(0.3)
        rc, out, err = run.stop()
        check_eq(seat.connect_calls(), [],
                 "dm1 matching account in-world")
        check("expected account dm1account" in out,
              "dm1 account named at start")
    finally:
        cleanup(tmp)
    refusal_leg("dm", IN_WORLD_DM1, "wrong-identity",
                "dm1 wrong expected account",
                {"DM_SEAT_ACCOUNT": "someoneelse"})


# ---- connect args --------------------------------------------

def test_connect_args_tables():
    # dm / dm2: exact single-field table.
    for seat_name, lobby, world in (
            ("dm", LOBBY_DM.replace("saskia2", "dm1account"),
             IN_WORLD_DM1),
            ("dm2", LOBBY_DM, IN_WORLD_DM)):
        tmp, seat = fresh()
        try:
            seat.set_scenario(
                status_text=lobby,
                status_after_connect_text=world)
            run = Running(seat, SUPERVISORS[seat_name])
            wait_for(lambda: seat.connect_calls(),
                     seat_name + " connects")
            wait_for(
                lambda: "seat is in-world"
                in seat.log_text(seat_name),
                seat_name + " settles in-world")
            rc, out, err = run.stop()
            calls = seat.connect_calls()
            check_eq(len(calls), 1, seat_name + " one connect")
            call = calls[0]
            check_eq(call[0], "--config",
                     seat_name + " config first")
            check_eq(call[1], str(seat.configs[seat_name]),
                     seat_name + " own config")
            check_eq(call[2:4], ["call", "dm_connect"],
                     seat_name + " connect verb")
            check_eq(json.loads(call[5]), {"port": 51220},
                     seat_name + " exact args table")
        finally:
            cleanup(tmp)
    # player: full table with every env override, JSON-safe.
    tmp, seat = fresh()
    try:
        seat.set_scenario(
            status_text=LOBBY_PLAYER,
            status_after_connect_text=IN_WORLD_PLAYER)
        weird = '/tmp/we"ird\\path/cdkey.ini'
        run = Running(seat, SUPERVISORS["player"], {
            "PLAYER_SEAT_CDKEY_INI": weird,
            "PLAYER_SEAT_HOST": "192.0.2.7",
            "PLAYER_SEAT_CHARACTER": "char x",
            "PLAYER_SEAT_BRIDGE_TAG": "RGX_PC9",
            "PLAYER_SEAT_IN_WORLD_TIMEOUT": "9",
        })
        wait_for(lambda: seat.connect_calls(), "player connects")
        rc, out, err = run.stop()
        call = seat.connect_calls()[0]
        check_eq(call[2:4], ["call", "player_connect"],
                 "player connect verb")
        args = json.loads(call[5])
        check_eq(args["cdkey_ini"], weird, "player cdkey JSON")
        check_eq(args["host"], "192.0.2.7", "player host")
        check_eq(args["port"], 51220, "player port")
        check_eq(args["account"], "playbot2", "player account")
        check_eq(args["character"], "char x", "player char")
        check_eq(args["bridge_tag"], "RGX_PC9", "player tag")
        check_eq(args["in_world_timeout"], 9, "player timeout")
        check_eq(sorted(args), sorted([
            "host", "port", "account", "public_id",
            "character", "cdkey_ini", "flood_file", "world_db",
            "bridge_tag", "events_file", "seat_name",
            "own_names", "mention_names", "in_world_timeout"]),
            "player args key set exact")
    finally:
        cleanup(tmp)


# ---- census / bounded calls ----------------------------------

def test_wedged_status_times_out_and_loop_continues():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=IN_WORLD_DM,
                          status_sleep=5)
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(
            lambda: seat.verbs().count("status") >= 2,
            "wedged status retried", timeout=10)
        rc, out, err = run.stop()
        check("status-timeout" in out, "timeout class named")
        check_eq(seat.connect_calls(), [],
                 "wedged status never connects")
    finally:
        cleanup(tmp)


def test_status_error_census_exact():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text="",
                          status_stderr="dm_remote: bad config\n",
                          status_rc=2)
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: "ESCALATED" in seat.log_text("dm2"),
                 "status-error escalates")
        rc, out, err = run.stop()
        check_eq(seat.failures("dm2")[:3],
                 [("status-error", 1), ("status-error", 2),
                  ("status-error", 3)],
                 "status-error exact census")
        check("bad config" in out, "status detail in log")
        check("ESCALATED" in out, "escalation in stdout")
        check_eq(seat.connect_calls(), [],
                 "status-error never connects")
        check_eq(err, "", "census stays on stdout")
    finally:
        cleanup(tmp)


def test_status_rc_nonzero_with_in_world_text():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=IN_WORLD_DM, status_rc=1)
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: "ESCALATED" in seat.log_text("dm2"),
                 "rc-nonzero escalates")
        rc, out, err = run.stop()
        check_eq([c for c, n in seat.failures("dm2")[:3]],
                 ["status-error"] * 3,
                 "rc beats in-world text")
        check_eq(seat.connect_calls(), [], "no connect on rc")
    finally:
        cleanup(tmp)


def test_census_reset_after_success():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text_sequence=[
            "garbage\n", "garbage\n", IN_WORLD_DM,
            "garbage\n", "garbage\n", "garbage\n"])
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: "ESCALATED" in seat.log_text("dm2"),
                 "post-reset escalation")
        rc, out, err = run.stop()
        check_eq(seat.failures("dm2")[:5],
                 [("status-unparseable", 1),
                  ("status-unparseable", 2),
                  ("status-unparseable", 1),
                  ("status-unparseable", 2),
                  ("status-unparseable", 3)],
                 "counter resets after in-world success")
    finally:
        cleanup(tmp)


def test_flapping_classes_never_escalate_residual():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text_sequence=[
            "garbage\n",
            IN_WORLD_DM.replace("saskia2", "wrongx"),
            "garbage\n",
            IN_WORLD_DM.replace("saskia2", "wrongx"),
            "garbage\n",
            IN_WORLD_DM.replace("saskia2", "wrongx"),
        ])
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: len(seat.failures("dm2")) >= 6,
                 "flapping census grows")
        rc, out, err = run.stop()
        check("ESCALATED" not in out,
              "residual: flapping never escalates")
        check_eq([n for c, n in seat.failures("dm2")[:6]],
                 [1, 1, 1, 1, 1, 1],
                 "residual: class change resets count")
    finally:
        cleanup(tmp)


def test_connect_failure_and_retry():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=LOBBY_DM, connect_rc=7)
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: "ESCALATED" in seat.log_text("dm2"),
                 "connect-failed escalates")
        rc, out, err = run.stop()
        check_eq([c for c, n in seat.failures("dm2")[:3]],
                 ["connect-failed"] * 3, "connect census")
        check("connect rc=7" in out, "connect rc in detail")
        check(len(seat.connect_calls()) >= 3,
              "connect retried per pass")
        check(not seat.marker.exists(),
              "failed connect writes no marker (stub fidelity)")
    finally:
        cleanup(tmp)


def test_connect_timeout_bounded():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=LOBBY_DM, connect_sleep=5)
        run = Running(seat, SUPERVISORS["dm2"],
                      {"SEAT_CONNECT_TIMEOUT": "1"})
        wait_for(
            lambda: any(c == "connect-failed"
                        for c, n in seat.failures("dm2")),
            "connect timeout censused", timeout=10)
        rc, out, err = run.stop()
        check("connect rc=124" in out,
              "connect timeout rc named")
    finally:
        cleanup(tmp)


def test_phase_connecting_attempts_connect():
    tmp, seat = fresh()
    try:
        seat.set_scenario(
            status_text=(
                "Session state: connecting "
                "(phase: connecting)\n"
                "Target: saskia2 @ 127.0.0.1:51220\n"),
            status_after_connect_text=IN_WORLD_DM)
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: seat.connect_calls(),
                 "connecting phase connects")
        rc, out, err = run.stop()
        check_eq(len(seat.connect_calls()), 1,
                 "one connect from connecting")
    finally:
        cleanup(tmp)


def test_stale_check_rc_matrix():
    for stale_rc in (0, 4):
        tmp, seat = fresh()
        try:
            seat.set_scenario(status_text=IN_WORLD_DM,
                              stale_rc=stale_rc)
            run = Running(seat, SUPERVISORS["dm2"])
            wait_for(lambda: "status" in seat.verbs(),
                     "stale rc %d proceeds" % stale_rc)
            rc, out, err = run.stop()
            check_eq(seat.failures("dm2"), [],
                     "stale rc %d healthy" % stale_rc)
        finally:
            cleanup(tmp)
    for stale_rc in (1, 2, 5, 127):
        tmp, seat = fresh()
        try:
            seat.set_scenario(status_text=IN_WORLD_DM,
                              stale_rc=stale_rc)
            run = Running(seat, SUPERVISORS["dm2"])
            wait_for(
                lambda: "ESCALATED" in seat.log_text("dm2"),
                "stale rc %d escalates" % stale_rc)
            rc, out, err = run.stop()
            check_eq([c for c, n in seat.failures("dm2")[:3]],
                     ["stale-check-error"] * 3,
                     "stale rc %d named failure" % stale_rc)
            check_eq(seat.verbs().count("status"), 0,
                     "stale rc %d blocks status" % stale_rc)
            check_eq(seat.connect_calls(), [],
                     "stale rc %d no connect" % stale_rc)
        finally:
            cleanup(tmp)


# ---- stale guard / pid kill ----------------------------------

def stale_leg(seat_name, heartbeat_text, label,
              want_refusal=True):
    tmp, seat = fresh()
    foreign = subprocess.Popen(["sleep", "30"])
    try:
        hb = seat.state_dirs[seat_name] / "heartbeat"
        hb.write_text(heartbeat_text.replace(
            "{PID}", str(foreign.pid)))
        world = (IN_WORLD_PLAYER if seat_name == "player"
                 else IN_WORLD_DM)
        seat.set_scenario(status_text=world, stale_rc=3)
        run = Running(seat, SUPERVISORS[seat_name])
        wait_for(
            lambda: "stale-check" in seat.verbs(),
            label + " stale-check runs")
        if want_refusal:
            wait_for(
                lambda: "refusing to kill"
                in seat.log_text(seat_name)
                or "no usable pid" in seat.log_text(seat_name),
                label + " refusal logged")
        else:
            time.sleep(0.4)
        rc, out, err = run.stop()
        check(foreign.poll() is None,
              label + " foreign pid untouched")
        check_eq(seat.connect_calls(), [],
                 label + " no connect while stale")
        return out
    finally:
        foreign.kill()
        foreign.wait()
        cleanup(tmp)


def test_pid_kill_foreign_and_malformed():
    stale_leg("player", "{PID} 1.0\n", "player foreign pid")
    stale_leg("dm2", "{PID} 1.0\n", "dm2 foreign pid")
    stale_leg("dm", "{PID} 1.0\n", "dm foreign pid")
    for text, label in (("", "empty heartbeat"),
                        ("notapid 1.0\n", "alpha heartbeat"),
                        ("-5 1.0\n", "negative heartbeat"),
                        ("0 1.0\n", "pid zero heartbeat"),
                        ("99999999999999999999 1.0\n",
                         "huge heartbeat")):
        out = stale_leg("dm2", text, label)
        check("no usable pid" in out,
              label + " refused as unusable, not probed")
    # pid 1 and own pid: identity mismatch, never signalled.
    stale_leg("dm2", "1 1.0\n", "pid 1 heartbeat")
    stale_leg("dm2", "%d 1.0\n" % os.getpid(),
              "test-process pid heartbeat")


def daemon_leg(seat_name, label, ignore_term=False,
               spoof_dir=False):
    tmp, seat = fresh()
    cfg = str(seat.configs[seat_name])
    if spoof_dir:
        evil = tmp / "evil"
        evil.mkdir()
        script = evil / "dm_remote.py"
        script.write_text(
            "import time\ntime.sleep(60)\n")
    else:
        script = (seat.home / "nwn-dm-mcp" / "tools"
                  / "dm_remote.py")
    env = seat.env()
    if ignore_term:
        seat.set_scenario(daemon_ignore_term=True)
    daemon = subprocess.Popen(
        ["python3", str(script), "--config", cfg, "_daemon"],
        env=env)
    try:
        hb = seat.state_dirs[seat_name] / "heartbeat"
        hb.write_text("%d 1.0\n" % daemon.pid)
        world = (IN_WORLD_PLAYER if seat_name == "player"
                 else IN_WORLD_DM)
        seat.set_scenario(
            status_text=world,
            stale_rc_sequence=[3, 4, 4, 4, 4, 4],
            daemon_ignore_term=ignore_term)
        run = Running(seat, SUPERVISORS[seat_name])
        wait_for(lambda: daemon.poll() is not None,
                 label + " daemon killed", timeout=12)
        rc, out, err = run.stop()
        check("terminating it" in out,
              label + " termination logged")
        if ignore_term:
            check("ignored TERM" in out,
                  label + " KILL escalation logged")
        return out
    finally:
        if daemon.poll() is None:
            daemon.kill()
            daemon.wait()
        cleanup(tmp)


def test_pid_kill_verified_parity_and_escalation():
    daemon_leg("dm2", "dm2 verified daemon")
    daemon_leg("player", "player verified daemon")
    daemon_leg("dm", "dm verified daemon")
    daemon_leg("dm2", "TERM-ignoring daemon", ignore_term=True)
    # Residual: any */dm_remote.py path spoofs identity.
    daemon_leg("dm2", "residual spoof-dir daemon",
               spoof_dir=True)


# ---- singleton / log / trap / state --------------------------

def test_singleton_and_lock_release():
    tmp, seat = fresh()
    try:
        seat.set_scenario(status_text=IN_WORLD_DM)
        run = Running(seat, SUPERVISORS["dm2"])
        wait_for(lambda: seat.calls(), "first supervisor loops")
        rc, out, err = run_once(seat, SUPERVISORS["dm2"])
        check_eq(rc, 3, "second supervisor rc")
        check("already holds" in err, "singleton named stderr")
        before = len(seat.calls())
        wait_for(lambda: len(seat.calls()) > before,
                 "first supervisor still loops after refusal")
        rc, out, err = run.stop()
        check_eq(rc, 0, "first supervisor clean stop")
        settled = len(seat.calls())
        run2 = Running(seat, SUPERVISORS["dm2"])
        wait_for(
            lambda: seat.log_text("dm2").count("starting") >= 2
            and len(seat.calls()) > settled,
            "lock released after TERM, restart loops")
        rc, out, err = run2.stop()
        check_eq(rc, 0, "restarted supervisor clean stop")
        check_eq(seat.connect_calls(), [], "singleton no connect")
    finally:
        cleanup(tmp)


def test_traps_term_int_hup():
    for sig, name in ((signal.SIGTERM, "TERM"),
                      (signal.SIGINT, "INT"),
                      (signal.SIGHUP, "HUP")):
        tmp, seat = fresh()
        try:
            seat.set_scenario(status_text=IN_WORLD_DM)
            run = Running(seat, SUPERVISORS["dm2"])
            wait_for(lambda: seat.calls(), name + " leg loops")
            rc, out, err = run.stop(sig=sig)
            check_eq(rc, 0, name + " clean exit")
            check("clean daemon stop" in out,
                  name + " clean stop logged")
            check("stop" in seat.verbs(),
                  name + " daemon stop called")
        finally:
            cleanup(tmp)


def test_log_rotation_exact_content():
    tmp, seat = fresh()
    try:
        log = seat.state_dirs["dm2"] / "seat-supervisor.log"
        original = "seed-line\n" + "x" * 5000 + "\n"
        log.write_text(original)
        seat.set_scenario(status_text=IN_WORLD_DM)
        run = Running(seat, SUPERVISORS["dm2"],
                      {"SEAT_LOG_MAX_BYTES": "500"})
        rotated = pathlib.Path(str(log) + ".1")
        wait_for(
            lambda: rotated.exists() and log.exists()
            and "starting" in log.read_text(),
            "log rotates and fresh log starts")
        rc, out, err = run.stop()
        check_eq(rotated.read_text(), original,
                 "rotated content preserved exactly")
        check(log.stat().st_size < 5000,
              "fresh log bounded after rotation")
        check("starting" in log.read_text(),
              "fresh log carries new lines")
    finally:
        cleanup(tmp)


def test_state_dir_failure_named():
    tmp, seat = fresh()
    try:
        blocker = tmp / "blocker"
        blocker.write_text("file")
        seat.set_scenario(status_text=IN_WORLD_DM)
        for seat_name, var in (("dm2", "DM2_SEAT_STATE_DIR"),
                               ("player",
                                "PLAYER_SEAT_STATE_DIR"),
                               ("dm", "DM_SEAT_STATE_DIR")):
            rc, out, err = run_once(
                seat, SUPERVISORS[seat_name],
                {var: str(blocker / "sub")})
            check_eq(rc, 2, seat_name + " state dir rc")
            check("state dir" in err,
                  seat_name + " state dir named")
        check_eq(seat.calls(), [], "state failure no calls")
    finally:
        cleanup(tmp)


# ---- bootstrap -----------------------------------------------

def ws_list(*workspaces):
    return json.dumps({"result": {"workspaces": list(workspaces)}})


def pane_list(*panes):
    return json.dumps({"result": {"panes": list(panes)}})


CREATE_OK = json.dumps({"result": {
    "root_pane": {"pane_id": "w1:p1"}}})


def boot_leg(seat_name, scenario, label, extra=None):
    tmp, seat = fresh()
    try:
        seat.set_herdr(**scenario)
        script, ws_label, supervisor = BOOTSTRAPS[seat_name]
        rc, out, err = run_once(seat, script, extra)
        return seat, tmp, rc, out, err
    except Exception:
        cleanup(tmp)
        raise


def test_bootstrap_create_flow_all_wrappers():
    for seat_name in ("dm", "player", "dm2"):
        script, ws_label, supervisor = BOOTSTRAPS[seat_name]
        seat, tmp, rc, out, err = boot_leg(seat_name, dict(
            status_fail_times=3,
            workspace_list=ws_list(),
            workspace_create=CREATE_OK,
            process_info="bash\n"), seat_name + " create")
        try:
            check_eq(rc, 0, seat_name + " bootstrap rc: " + err)
            calls = seat.herdr_calls()
            check_eq([c[0] for c in calls],
                     ["status"] * 4 + ["workspace", "workspace",
                                       "pane", "pane"],
                     seat_name + " exact call sequence")
            check_eq(calls[4], ["workspace", "list"],
                     seat_name + " ws list call")
            check_eq(calls[5][:2], ["workspace", "create"],
                     seat_name + " ws create call")
            check_eq(calls[5][calls[5].index("--label") + 1],
                     ws_label, seat_name + " workspace label")
            runs = seat.pane_runs()
            check_eq(len(runs), 1, seat_name + " one pane run")
            check_eq(runs[0][2], "w1:p1",
                     seat_name + " root pane")
            check(supervisor in runs[0][3],
                  seat_name + " runs own supervisor")
            check("started" in out, seat_name + " started named")
        finally:
            cleanup(tmp)


def test_bootstrap_readiness():
    seat, tmp, rc, out, err = boot_leg("dm", dict(
        status_fail_times=999), "never ready",
        {"SEAT_HERDR_WAIT_S": "1"})
    try:
        check_eq(rc, 1, "never-ready rc")
        check("not ready" in err, "never-ready named stderr")
        check_eq(seat.pane_runs(), [], "never-ready no run")
        check(len(seat.herdr_calls()) >= 2,
              "readiness polled repeatedly")
    finally:
        cleanup(tmp)
    # Fractional wait accepted (was arithmetic error).
    seat, tmp, rc, out, err = boot_leg("dm", dict(
        workspace_list=ws_list(), workspace_create=CREATE_OK,
        process_info="bash\n"), "fractional wait",
        {"SEAT_HERDR_WAIT_S": ".5"})
    try:
        check_eq(rc, 0, "fractional WAIT_S rc: " + err)
        check_eq(err, "", "fractional WAIT_S no arithmetic error")
        check_eq(len(seat.pane_runs()), 1, "fractional wait runs")
    finally:
        cleanup(tmp)
    # Residual: status rc ignored when text says running.
    seat, tmp, rc, out, err = boot_leg("dm", dict(
        status_rc=1, workspace_list=ws_list(),
        workspace_create=CREATE_OK,
        process_info="bash\n"), "status rc residual")
    try:
        check_eq(rc, 0, "residual: running text beats status rc")
    finally:
        cleanup(tmp)
    for var, val in (("SEAT_HERDR_WAIT_S", "0"),
                     ("SEAT_HERDR_POLL_S", "0"),
                     ("SEAT_HERDR_CALL_TIMEOUT", "0"),
                     ("SEAT_HERDR_WAIT_S", "abc"),
                     ("SEAT_HERDR_POLL_S", "99999999999999999999")):
        seat, tmp, rc, out, err = boot_leg(
            "dm", dict(), "bad tuning", {var: val})
        try:
            check_eq(rc, 1, "%s=%r rc" % (var, val))
            check(var in err, "%s=%r named" % (var, val))
            check_eq(seat.herdr_calls(), [],
                     "%s=%r no herdr calls" % (var, val))
        finally:
            cleanup(tmp)


def test_bootstrap_existing_workspace_shapes():
    sup_label = "dm-seat"
    # Editor mention is not running; exact argv is.
    tmp0, seat0 = fresh()
    sup = seat0.script("seat_supervisor.sh")
    cleanup(tmp0)
    cases = [
        ("editor mention", "vim " + sup + "\n", 1),
        ("plain bash argv", "bash " + sup + "\n", 0),
        ("exec argv", "exec " + sup + "\n", 0),
        ("extra args", "bash " + sup + " --flag\n", 1),
        ("relative path", "bash seat_supervisor.sh\n", 1),
        ("sh argv", "sh " + sup + "\n", 1),
    ]
    for label, proc_info, want_runs in cases:
        # sup path differs per SeatHome; rebuild inside leg.
        tmp, seat = fresh()
        try:
            real_sup = seat.script("seat_supervisor.sh")
            seat.set_herdr(
                workspace_list=ws_list(
                    {"label": sup_label, "workspace_id": "w1"}),
                pane_list=pane_list(
                    {"workspace_id": "w1", "pane_id": "w1:p1"}),
                process_info=proc_info.replace(sup, real_sup))
            rc, out, err = run_once(seat, "herdr_bootstrap.sh")
            check_eq(rc, 0, label + " rc: " + err)
            check_eq(len(seat.pane_runs()), want_runs,
                     label + " pane runs")
            if want_runs == 0:
                check("already running" in out,
                      label + " already-running named")
        finally:
            cleanup(tmp)
    # JSON argv shapes.
    for label, proc_doc, want_runs in (
            ("json foreground argv",
             {"foreground": {"argv": ["bash", "{SUP}"]}}, 0),
            ("json bare argv", {"argv": ["{SUP}"]}, 0),
            # Residual: tree search also accepts the bare
            # supervisor path string nested in a longer argv.
            ("residual json argv extra",
             {"foreground": {"argv": ["bash", "{SUP}", "x"]}}, 0),
            ("residual nested history argv",
             {"history": [{"argv": ["bash", "{SUP}"]}]}, 0)):
        tmp, seat = fresh()
        try:
            real_sup = seat.script("seat_supervisor.sh")
            text = json.dumps(proc_doc).replace("{SUP}", real_sup)
            seat.set_herdr(
                workspace_list=ws_list(
                    {"label": sup_label, "workspace_id": "w1"}),
                pane_list=pane_list(
                    {"workspace_id": "w1", "pane_id": "w1:p1"}),
                process_info=text)
            rc, out, err = run_once(seat, "herdr_bootstrap.sh")
            check_eq(rc, 0, label + " rc: " + err)
            check_eq(len(seat.pane_runs()), want_runs,
                     label + " pane runs")
        finally:
            cleanup(tmp)


def test_bootstrap_root_pane_selection():
    def leg(label, ws, panes, want_rc, want_pane=None):
        seat, tmp, rc, out, err = boot_leg("dm", dict(
            workspace_list=ws_list(ws),
            pane_list=pane_list(*panes),
            process_info="bash\n"), label)
        try:
            check_eq(rc, want_rc, label + " rc: " + err)
            if want_pane:
                check_eq(seat.pane_runs()[0][2], want_pane,
                         label + " pane")
            if want_rc != 0:
                check_eq(seat.pane_runs(), [],
                         label + " no run on failure")
        finally:
            cleanup(tmp)
    leg("declared root",
        {"label": "dm-seat", "workspace_id": "w1",
         "root_pane_id": "w1:p9"},
        [{"workspace_id": "w1", "pane_id": "w1:p1"},
         {"workspace_id": "w1", "pane_id": "w1:p9"}],
        0, "w1:p9")
    leg("declared root missing",
        {"label": "dm-seat", "workspace_id": "w1",
         "root_pane_id": "w1:p9"},
        [{"workspace_id": "w1", "pane_id": "w1:p1"}],
        1)
    leg("flagged root true",
        {"label": "dm-seat", "workspace_id": "w1"},
        [{"workspace_id": "w1", "pane_id": "w1:p2",
          "is_root": True},
         {"workspace_id": "w1", "pane_id": "w1:p3"}],
        0, "w1:p2")
    leg("is_root string false not root",
        {"label": "dm-seat", "workspace_id": "w1"},
        [{"workspace_id": "w1", "pane_id": "w1:p2",
          "is_root": "false"},
         {"workspace_id": "w1", "pane_id": "w1:p1"}],
        0, "w1:p1")
    leg("unique p1",
        {"label": "dm-seat", "workspace_id": "w1"},
        [{"workspace_id": "w1", "pane_id": "w1:p2"},
         {"workspace_id": "w1", "pane_id": "w1:p1"}],
        0, "w1:p1")
    leg("ambiguous panes",
        {"label": "dm-seat", "workspace_id": "w1"},
        [{"workspace_id": "w1", "pane_id": "w1:p2"},
         {"workspace_id": "w1", "pane_id": "w1:p3"}],
        1)
    leg("no panes",
        {"label": "dm-seat", "workspace_id": "w1"}, [], 1)
    leg("other workspace panes ignored",
        {"label": "dm-seat", "workspace_id": "w1"},
        [{"workspace_id": "w2", "pane_id": "w2:p1"},
         {"workspace_id": "w1", "pane_id": "w1:p7"}],
        0, "w1:p7")


def test_bootstrap_error_matrix():
    existing = dict(
        workspace_list=ws_list(
            {"label": "dm-seat", "workspace_id": "w1"}),
        pane_list=pane_list(
            {"workspace_id": "w1", "pane_id": "w1:p1"}),
        process_info="bash\n")
    cases = [
        ("ws list rc", dict(workspace_list_rc=1)),
        ("ws list malformed", dict(workspace_list="not json")),
        ("ws list missing field",
         dict(workspace_list=json.dumps({"result": {}}))),
        ("ws list not list",
         dict(workspace_list=json.dumps(
             {"result": {"workspaces": {}}}))),
        ("duplicate ws", dict(workspace_list=ws_list(
            {"label": "dm-seat", "workspace_id": "w1"},
            {"label": "dm-seat", "workspace_id": "w2"}))),
        ("ws id missing", dict(workspace_list=ws_list(
            {"label": "dm-seat"}))),
        ("ws id with space", dict(workspace_list=ws_list(
            {"label": "dm-seat", "workspace_id": "w 1"}))),
        ("create rc", dict(workspace_list=ws_list(),
                           workspace_create_rc=1)),
        ("create malformed", dict(workspace_list=ws_list(),
                                  workspace_create="not json")),
        ("create pane empty", dict(
            workspace_list=ws_list(),
            workspace_create=json.dumps({"result": {
                "root_pane": {"pane_id": ""}}}))),
        ("create pane space", dict(
            workspace_list=ws_list(),
            workspace_create=json.dumps({"result": {
                "root_pane": {"pane_id": "w1 p1"}}}))),
        ("pane list rc", dict(existing, pane_list_rc=1)),
        ("pane list malformed",
         dict(existing, pane_list="not json")),
        ("process-info rc", dict(existing, process_info_rc=1)),
        ("pane run rc", dict(existing, pane_run_rc=1)),
    ]
    for label, scenario in cases:
        seat, tmp, rc, out, err = boot_leg("dm", scenario, label)
        try:
            check_eq(rc, 1, label + " rc")
            check(err.strip() != "", label + " failure named")
            if label != "pane run rc":
                check_eq(seat.pane_runs(), [],
                         label + " never runs pane")
        finally:
            cleanup(tmp)


def test_bootstrap_concurrent_single_start():
    tmp, seat = fresh()
    try:
        sup = seat.script("seat_supervisor.sh")
        seat.set_herdr(
            call_sleep=0.25,
            workspace_list=ws_list(
                {"label": "dm-seat", "workspace_id": "w1"}),
            pane_list=pane_list(
                {"workspace_id": "w1", "pane_id": "w1:p1"}),
            process_info="bash\n",
            process_info_after_run="bash %s\n" % sup)
        procs = [subprocess.Popen(
            ["bash", seat.script("herdr_bootstrap.sh")],
            env=seat.env(), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
            for _ in range(2)]
        results = [p.communicate(timeout=25) for p in procs]
        check_eq([p.returncode for p in procs], [0, 0],
                 "concurrent bootstrap both rc 0: %r"
                 % (results,))
        check_eq(len(seat.pane_runs()), 1,
                 "concurrent bootstrap single start")
    finally:
        cleanup(tmp)


# ---- units / wrappers ----------------------------------------

def test_units_full_table():
    expected = {
        "herdr-dm-seat.service": "herdr_bootstrap.sh",
        "herdr-player-seat.service": "player_herdr_bootstrap.sh",
        "herdr-dm-seat2.service": "herdr_bootstrap_dm2.sh",
    }
    for name, script in expected.items():
        text = (SEAT / name).read_text()
        lines = [l for l in text.splitlines() if l.strip()]
        for want in (
                "After=herdr.service",
                "Requires=herdr.service",
                "StartLimitIntervalSec=300",
                "StartLimitBurst=10",
                "Type=simple",
                "RemainAfterExit=yes",
                "Restart=on-failure",
                "RestartSec=10",
                "ExecStart=%h/nwn-dm-mcp/seat/" + script,
                "WantedBy=default.target"):
            check(want in lines, "%s has exact %s" % (name, want))
        check("Type=oneshot" not in text, name + " not oneshot")
        check("/home/" not in text, name + " no baked home")
    herdr = (SEAT / "herdr.service").read_text()
    for want in ("ExecStart=%h/.local/bin/herdr server",
                 "Restart=on-failure", "RestartSec=5",
                 "WantedBy=default.target"):
        check(want in herdr, "herdr.service has " + want)
    check("/home/" not in herdr, "herdr.service no baked home")
    check("StartLimitBurst" not in herdr,
          "residual: herdr.service unbounded burst")


def test_wrappers_share_common_loop():
    for seat_name, script in SUPERVISORS.items():
        text = (SEAT / script).read_text()
        check('. "$SEAT_DIR/seat_supervisor_common.sh"' in text,
              script + " sources common loop")
        check('SEAT_LABEL="%s"' % seat_name in text,
              script + " names own label")
    for seat_name, (script, label, supervisor) in \
            BOOTSTRAPS.items():
        text = (SEAT / script).read_text()
        check('. "$SEAT_DIR/herdr_bootstrap_common.sh"' in text,
              script + " sources common bootstrap")
        check('LABEL="%s"' % label in text,
              script + " names own label")
        check(supervisor in text,
              script + " names own supervisor")


def main():
    tests = [
        test_harness,
        test_bad_port_matrix_per_seat,
        test_port_boundaries_accepted,
        test_tuning_matrix_refused,
        test_tuning_fractional_and_zero_settle_accepted,
        test_dm2_port_independent_of_dm1,
        test_identity_matrix,
        test_dm1_expected_account_env,
        test_connect_args_tables,
        test_wedged_status_times_out_and_loop_continues,
        test_status_error_census_exact,
        test_status_rc_nonzero_with_in_world_text,
        test_census_reset_after_success,
        test_flapping_classes_never_escalate_residual,
        test_connect_failure_and_retry,
        test_connect_timeout_bounded,
        test_phase_connecting_attempts_connect,
        test_stale_check_rc_matrix,
        test_pid_kill_foreign_and_malformed,
        test_pid_kill_verified_parity_and_escalation,
        test_singleton_and_lock_release,
        test_traps_term_int_hup,
        test_log_rotation_exact_content,
        test_state_dir_failure_named,
        test_bootstrap_create_flow_all_wrappers,
        test_bootstrap_readiness,
        test_bootstrap_existing_workspace_shapes,
        test_bootstrap_root_pane_selection,
        test_bootstrap_error_matrix,
        test_bootstrap_concurrent_single_start,
        test_units_full_table,
        test_wrappers_share_common_loop,
    ]
    for fn in tests:
        fn()
        print("ok %s (%d checks)" % (fn.__name__, CHECKS[0]))
    check_eq(CHECKS[0], EXPECTED_CHECKS, "exact check count")
    print("PASS test_seat_shell_352 %d checks" % CHECKS[0])


if __name__ == "__main__":
    main()
