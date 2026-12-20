"""Seat supervisor/bootstrap shell layer (#352).

Stub dm_remote/herdr binaries in a fake HOME; the seat
scripts are copied there exactly as deployed on xps-1.
Each defect class from #352 gets a behavioural test:
boot-race readiness, bounded calls + stale parity, named
failure census with anchored status parse, verified pid
kill, bootstrap idempotence/root-pane/lock, checked error
paths, per-seat port + JSON-encoded identity args, and
bounded log / TERM trap / checked state dir.
"""
import json
import os
import pathlib
import shutil
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEAT = ROOT / "seat"

DM_REMOTE_STUB = r'''
import json, os, sys, time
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
# strip --config X
rest = []
i = 0
while i < len(args):
    if args[i] == "--config":
        i += 2
    else:
        rest.append(args[i])
        i += 1
if rest and rest[0] == "_daemon":
    time.sleep(60)
    sys.exit(0)
marker = os.environ.get("STUB_CONNECTED_MARKER", "")
if rest and rest[0] == "stale-check":
    print("heartbeat: stub")
    sys.exit(int(scen.get("stale_rc", 4)))
if rest and rest[0] == "stop":
    print("daemon stopped")
    sys.exit(0)
if rest and rest[0] == "call" and len(rest) > 1 and \
        rest[1] in ("dm_connect", "player_connect"):
    if marker:
        pathlib_marker = marker
        with open(pathlib_marker, "w") as f:
            f.write("1")
    print("connect stub")
    sys.exit(int(scen.get("connect_rc", 0)))
# status / player_status
if scen.get("status_sleep"):
    time.sleep(float(scen["status_sleep"]))
text = scen.get("status_text", "")
if marker and os.path.exists(marker) and \
        scen.get("status_after_connect_text"):
    text = scen["status_after_connect_text"]
sys.stdout.write(text)
if scen.get("status_stderr"):
    sys.stderr.write(scen["status_stderr"])
sys.exit(int(scen.get("status_rc", 0)))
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
    if state and os.path.exists(state + ".ran"):
        sys.stdout.write(scen.get("process_info_after_run", ""))
    else:
        sys.stdout.write(scen.get("process_info", ""))
    sys.exit(int(scen.get("process_info_rc", 0)))
if args[:2] == ["pane", "run"]:
    if state:
        with open(state + ".ran", "w") as f:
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
IN_WORLD_PLAYER = (
    "Player session state: in-world (phase: in-world)\n"
    "Target: playbot2 @ 127.0.0.1:51220\n")
LOBBY_PLAYER = (
    "Player session state: lobby (phase: lobby)\n"
    "Target: playbot2 @ 127.0.0.1:51220\n")


class SeatHome:
    def __init__(self, tmp):
        self.home = tmp / "home"
        seat_dst = self.home / "nwn-dm-mcp" / "seat"
        seat_dst.mkdir(parents=True)
        for f in SEAT.iterdir():
            if f.is_file():
                shutil.copy(f, seat_dst / f.name)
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
        self.herdr_log = tmp / "herdr.log"
        self.herdr_scenario = tmp / "herdr-scenario.json"
        self.herdr_state = tmp / "herdr-state"
        # driver configs with per-seat state dirs
        cfg_dir = self.home / ".config" / "nwn-dm-driver"
        cfg_dir.mkdir(parents=True)
        self.state_dirs = {}
        for name, cfg in (("dm", "driver.json"),
                          ("player", "player-driver.json"),
                          ("dm2", "dm2-driver.json")):
            sd = self.home / ".cache" / ("nwn-%s-driver" % name)
            sd.mkdir(parents=True)
            self.state_dirs[name] = sd
            (cfg_dir / cfg).write_text(json.dumps(
                {"state_dir": str(sd)}))
        self.configs = {
            "dm": cfg_dir / "driver.json",
            "player": cfg_dir / "player-driver.json",
            "dm2": cfg_dir / "dm2-driver.json",
        }

    def env(self, extra=None):
        env = dict(os.environ)
        env.update({
            "HOME": str(self.home),
            "STUB_LOG": str(self.stub_log),
            "STUB_SCENARIO": str(self.scenario),
            "STUB_CONNECTED_MARKER": str(self.marker),
            "HERDR_LOG": str(self.herdr_log),
            "HERDR_SCENARIO": str(self.herdr_scenario),
            "HERDR_STATE": str(self.herdr_state),
            "SEAT_CHECK_EVERY": "0.2",
            "SEAT_RETRY_EVERY": "0.2",
            "SEAT_CONNECT_SETTLE": "0.1",
            "SEAT_STATUS_TIMEOUT": "1",
            "SEAT_CONNECT_TIMEOUT": "3",
            "SEAT_ESCALATE_AFTER": "3",
            "SEAT_HERDR_WAIT_S": "3",
            "SEAT_HERDR_POLL_S": "0.1",
            "XDG_RUNTIME_DIR": str(self.tmp / "runtime"),
        })
        for k in list(env):
            if k.startswith(("DM_SEAT_", "DM2_SEAT_",
                             "PLAYER_SEAT_")):
                del env[k]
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


def wait_for(pred, timeout=6.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


class Running:
    def __init__(self, seat, script, extra=None):
        self.proc = subprocess.Popen(
            ["bash", seat.script(script)],
            env=seat.env(extra),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True)
        self.out = ""

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.out, _ = self.proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.out, _ = self.proc.communicate(timeout=5)
        else:
            self.out, _ = self.proc.communicate(timeout=5)
        return self.proc.returncode, self.out


def run_once(seat, script, extra=None, timeout=10):
    r = subprocess.run(
        ["bash", seat.script(script)], env=seat.env(extra),
        capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


# ---- supervisor: config / identity / port (classes 3, 7)

def test_bad_port_refused_by_name(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text=LOBBY_DM)
    for bad in ("abc", "70000", "51220;evil", ""):
        rc, out = run_once(seat, "seat_supervisor.sh",
                           {"DM_SEAT_PORT": bad})
        assert rc == 2, (bad, out)
        assert "DM_SEAT_PORT" in out
    assert seat.connect_calls() == []


def test_dm2_port_independent_of_dm1(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text=IN_WORLD_DM)
    run = Running(seat, "seat_supervisor_dm2.sh",
                  {"DM_SEAT_PORT": "1111"})
    assert wait_for(lambda: seat.calls())
    rc, out = run.stop()
    assert "target port 51220" in out
    assert seat.connect_calls() == []


def test_wrong_identity_daemon_not_accepted(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text=IN_WORLD_DM.replace(
        "saskia2", "dm1account"))
    run = Running(seat, "seat_supervisor_dm2.sh")
    assert wait_for(lambda: len(seat.calls()) >= 3)
    rc, out = run.stop()
    assert "wrong-identity" in out
    assert seat.connect_calls() == []


def test_wrong_target_port_not_accepted(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text=IN_WORLD_PLAYER.replace(
        "51220", "5121"))
    run = Running(seat, "player_seat_supervisor.sh")
    assert wait_for(lambda: len(seat.calls()) >= 3)
    rc, out = run.stop()
    assert "wrong-identity" in out
    assert seat.connect_calls() == []


def test_player_connect_args_json_encoded(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(
        status_text=LOBBY_PLAYER,
        status_after_connect_text=IN_WORLD_PLAYER)
    weird = '/tmp/we"ird\\path/cdkey.ini'
    run = Running(seat, "player_seat_supervisor.sh",
                  {"PLAYER_SEAT_CDKEY_INI": weird})
    assert wait_for(lambda: seat.connect_calls())
    rc, out = run.stop()
    call = seat.connect_calls()[0]
    args = json.loads(call[call.index("--args") + 1])
    assert args["cdkey_ini"] == weird
    assert args["account"] == "playbot2"
    assert args["port"] == 51220


# ---- supervisor: bounded calls + census (classes 2, 3)

def test_wedged_status_times_out_and_loop_continues(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text=IN_WORLD_DM, status_sleep=5)
    run = Running(seat, "seat_supervisor_dm2.sh")
    # status timeout is 1s; two attempts prove the loop
    # did not stall inside the first wedged call.
    assert wait_for(
        lambda: len([c for c in seat.calls()
                     if c[-1] == "status"]) >= 2, timeout=8)
    rc, out = run.stop()
    assert "status-timeout" in out
    assert seat.connect_calls() == []


def test_status_error_census_escalates_no_connect(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text="",
                      status_stderr="dm_remote: bad config\n",
                      status_rc=2)
    run = Running(seat, "seat_supervisor_dm2.sh")
    log = seat.state_dirs["dm2"] / "seat-supervisor.log"
    assert wait_for(
        lambda: log.exists() and "ESCALATED" in log.read_text())
    rc, out = run.stop()
    assert "status-error" in out
    assert "bad config" in out
    assert "ESCALATED" in out
    assert seat.connect_calls() == []


def test_substring_phase_mention_is_not_in_world(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(
        status_text="Last error: phase: in-world (echo)\n")
    run = Running(seat, "seat_supervisor_dm2.sh")
    assert wait_for(lambda: len(seat.calls()) >= 3)
    rc, out = run.stop()
    assert "status-unparseable" in out
    assert seat.connect_calls() == []


def test_not_in_world_connects_then_in_world(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text=LOBBY_DM,
                      status_after_connect_text=IN_WORLD_DM)
    run = Running(seat, "seat_supervisor_dm2.sh")
    assert wait_for(lambda: seat.connect_calls())
    time.sleep(0.5)
    rc, out = run.stop()
    assert len(seat.connect_calls()) == 1
    call = seat.connect_calls()[0]
    assert json.loads(call[call.index("--args") + 1]) == \
        {"port": 51220}
    assert "seat is in-world" in out


# ---- supervisor: stale guard parity + pid kill (2, 4)

def test_player_stale_check_parity_foreign_pid_not_killed(tmp_path):
    seat = SeatHome(tmp_path)
    foreign = subprocess.Popen(["sleep", "30"])
    try:
        hb = seat.state_dirs["player"] / "heartbeat"
        hb.write_text("%d 1.0\n" % foreign.pid)
        seat.set_scenario(status_text=IN_WORLD_PLAYER,
                          stale_rc=3)
        run = Running(seat, "player_seat_supervisor.sh")
        assert wait_for(
            lambda: any(c[-1] == "stale-check"
                        for c in seat.calls()))
        time.sleep(0.5)
        rc, out = run.stop()
        assert foreign.poll() is None
        assert "refusing to kill" in out
        assert seat.connect_calls() == []
    finally:
        foreign.kill()


def test_stale_verified_daemon_is_killed(tmp_path):
    seat = SeatHome(tmp_path)
    cfg = str(seat.configs["dm2"])
    daemon = subprocess.Popen(
        ["python3",
         str(seat.home / "nwn-dm-mcp" / "tools" / "dm_remote.py"),
         "--config", cfg, "_daemon"],
        env=seat.env())
    try:
        hb = seat.state_dirs["dm2"] / "heartbeat"
        hb.write_text("%d 1.0\n" % daemon.pid)
        seat.set_scenario(status_text=IN_WORLD_DM, stale_rc=3)
        # stale only on the first pass: flip scenario once
        # the daemon is dead so the loop settles in-world.
        run = Running(seat, "seat_supervisor_dm2.sh")
        assert wait_for(lambda: daemon.poll() is not None)
        seat.set_scenario(status_text=IN_WORLD_DM, stale_rc=4)
        time.sleep(0.5)
        rc, out = run.stop()
        assert "terminating it" in out
    finally:
        if daemon.poll() is None:
            daemon.kill()


# ---- supervisor: singleton / log / trap / state (5, 8)

def test_supervisor_singleton(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text=IN_WORLD_DM)
    run = Running(seat, "seat_supervisor_dm2.sh")
    assert wait_for(lambda: seat.calls())
    rc, out = run_once(seat, "seat_supervisor_dm2.sh")
    assert rc == 3
    assert "already holds" in out
    rc2, out2 = run.stop()
    assert seat.connect_calls() == []


def test_term_trap_clean_stop(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_scenario(status_text=IN_WORLD_DM)
    run = Running(seat, "seat_supervisor_dm2.sh")
    assert wait_for(lambda: seat.calls())
    rc, out = run.stop()
    assert rc == 0
    assert "clean daemon stop" in out
    assert any(c[-1] == "stop" for c in seat.calls())


def test_log_rotation_bounded(tmp_path):
    seat = SeatHome(tmp_path)
    log = seat.state_dirs["dm2"] / "seat-supervisor.log"
    log.write_text("x" * 5000 + "\n")
    seat.set_scenario(status_text=IN_WORLD_DM)
    run = Running(seat, "seat_supervisor_dm2.sh",
                  {"SEAT_LOG_MAX_BYTES": "500"})
    assert wait_for(lambda: (pathlib.Path(str(log) + ".1")
                             .exists()))
    rc, out = run.stop()
    assert log.stat().st_size < 5000


def test_state_dir_failure_named(tmp_path):
    seat = SeatHome(tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("file")
    seat.set_scenario(status_text=IN_WORLD_DM)
    rc, out = run_once(
        seat, "seat_supervisor_dm2.sh",
        {"DM2_SEAT_STATE_DIR": str(blocker / "sub")})
    assert rc == 2
    assert "state dir" in out


# ---- bootstrap (classes 1, 5, 6)

def ws_list(*workspaces):
    return json.dumps({"result": {"workspaces": list(workspaces)}})


def pane_list(*panes):
    return json.dumps({"result": {"panes": list(panes)}})


def test_bootstrap_waits_for_herdr_readiness(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_herdr(
        status_fail_times=3,
        workspace_list=ws_list(),
        workspace_create=json.dumps({"result": {
            "root_pane": {"pane_id": "w1:p1"}}}),
        process_info="bash\n")
    rc, out = run_once(seat, "herdr_bootstrap.sh")
    assert rc == 0, out
    runs = seat.pane_runs()
    assert len(runs) == 1
    assert runs[0][2] == "w1:p1"
    assert "seat_supervisor.sh" in runs[0][3]


def test_bootstrap_herdr_never_ready_fails_named(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_herdr(status_fail_times=999)
    rc, out = run_once(seat, "herdr_bootstrap.sh",
                       {"SEAT_HERDR_WAIT_S": "1"})
    assert rc == 1
    assert "not ready" in out
    assert seat.pane_runs() == []


def test_bootstrap_editor_mention_is_not_running(tmp_path):
    seat = SeatHome(tmp_path)
    sup = seat.script("seat_supervisor.sh")
    seat.set_herdr(
        workspace_list=ws_list(
            {"label": "dm-seat", "workspace_id": "w1"}),
        pane_list=pane_list(
            {"workspace_id": "w1", "pane_id": "w1:p1"}),
        process_info="vim %s\n" % sup)
    rc, out = run_once(seat, "herdr_bootstrap.sh")
    assert rc == 0, out
    assert len(seat.pane_runs()) == 1


def test_bootstrap_exact_argv_is_running(tmp_path):
    seat = SeatHome(tmp_path)
    sup = seat.script("seat_supervisor.sh")
    seat.set_herdr(
        workspace_list=ws_list(
            {"label": "dm-seat", "workspace_id": "w1"}),
        pane_list=pane_list(
            {"workspace_id": "w1", "pane_id": "w1:p1"}),
        process_info=json.dumps(
            {"foreground": {"argv": ["bash", sup]}}))
    rc, out = run_once(seat, "herdr_bootstrap.sh")
    assert rc == 0, out
    assert "already running" in out
    assert seat.pane_runs() == []


def test_bootstrap_duplicate_workspace_fails(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_herdr(workspace_list=ws_list(
        {"label": "dm-seat", "workspace_id": "w1"},
        {"label": "dm-seat", "workspace_id": "w2"}))
    rc, out = run_once(seat, "herdr_bootstrap.sh")
    assert rc == 1
    assert "duplicate" in out
    assert seat.pane_runs() == []


def test_bootstrap_malformed_create_never_runs_empty_pane(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_herdr(workspace_list=ws_list(),
                   workspace_create="not json")
    rc, out = run_once(seat, "herdr_bootstrap.sh")
    assert rc == 1
    assert seat.pane_runs() == []


def test_bootstrap_root_pane_not_first_extra(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_herdr(
        workspace_list=ws_list(
            {"label": "dm-seat", "workspace_id": "w1"}),
        pane_list=pane_list(
            {"workspace_id": "w1", "pane_id": "w1:p2"},
            {"workspace_id": "w1", "pane_id": "w1:p1"}),
        process_info="bash\n")
    rc, out = run_once(seat, "herdr_bootstrap.sh")
    assert rc == 0, out
    assert seat.pane_runs()[0][2] == "w1:p1"


def test_bootstrap_ambiguous_panes_fail_named(tmp_path):
    seat = SeatHome(tmp_path)
    seat.set_herdr(
        workspace_list=ws_list(
            {"label": "dm-seat", "workspace_id": "w1"}),
        pane_list=pane_list(
            {"workspace_id": "w1", "pane_id": "w1:p2"},
            {"workspace_id": "w1", "pane_id": "w1:p3"}),
        process_info="bash\n")
    rc, out = run_once(seat, "herdr_bootstrap.sh")
    assert rc == 1
    assert "root pane" in out
    assert seat.pane_runs() == []


def test_bootstrap_concurrent_single_start(tmp_path):
    seat = SeatHome(tmp_path)
    sup = seat.script("seat_supervisor.sh")
    seat.set_herdr(
        call_sleep=0.3,
        workspace_list=ws_list(
            {"label": "dm-seat", "workspace_id": "w1"}),
        pane_list=pane_list(
            {"workspace_id": "w1", "pane_id": "w1:p1"}),
        process_info="bash\n",
        process_info_after_run="bash %s\n" % sup)
    procs = [subprocess.Popen(
        ["bash", seat.script("herdr_bootstrap.sh")],
        env=seat.env(), stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
        for _ in range(2)]
    outs = [p.communicate(timeout=20)[0] for p in procs]
    assert [p.returncode for p in procs] == [0, 0], outs
    assert len(seat.pane_runs()) == 1


# ---- units (classes 1, 8)

def test_units_bounded_restart_and_home_specifier():
    for name in ("herdr-dm-seat.service",
                 "herdr-player-seat.service",
                 "herdr-dm-seat2.service"):
        text = (SEAT / name).read_text()
        assert "Restart=on-failure" in text, name
        assert "StartLimitBurst=" in text, name
        assert "Type=oneshot" not in text, name
        assert "/home/saskia" not in text, name
        assert "%h/nwn-dm-mcp/seat/" in text, name
    assert "/home/saskia" not in \
        (SEAT / "herdr.service").read_text()


def test_all_wrappers_share_common_loop():
    for name in ("seat_supervisor.sh",
                 "player_seat_supervisor.sh",
                 "seat_supervisor_dm2.sh"):
        assert "seat_supervisor_common.sh" in \
            (SEAT / name).read_text(), name
    for name in ("herdr_bootstrap.sh",
                 "player_herdr_bootstrap.sh",
                 "herdr_bootstrap_dm2.sh"):
        assert "herdr_bootstrap_common.sh" in \
            (SEAT / name).read_text(), name
