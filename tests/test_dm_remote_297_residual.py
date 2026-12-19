"""dm_remote residual hardening (#297).

Unknown config keys silently dropped bridge pairing;
bridge injection keyed on an unvalidated port; racing
ensure_daemon spawned duplicate daemons and serve()
unlinked a live socket; socket timeouts were per-recv
trickle deadlines with unbounded client threads; the
request dead-check race and malformed replies stranded
callers for the full timeout; stop never escalated past
terminate and initialize failure orphaned the child;
heartbeat writes raced readers and future epochs read
fresh; serve() failures hung ensure_daemon undiagnosed.
"""
import importlib.util
import json
import os
import pathlib
import socket
import subprocess
import threading
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "dm_remote.py"
spec = importlib.util.spec_from_file_location("dm_remote", SCRIPT)
dm_remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dm_remote)

BASE = {"ssh_command": ["/bin/true"], "remote_launcher": "true"}


def write_cfg(tmp_path, obj):
    cfg = tmp_path / "driver.json"
    cfg.write_text(json.dumps(obj))
    return str(cfg)


def test_unknown_keys_and_bridge_port_keys(tmp_path):
    for extra in ({"bridge_db_by_prot": {}},
                  {"default_prot": 5121},
                  {"state_dri": "/tmp/x"}):
        with pytest.raises(dm_remote.DriverError) as e:
            dm_remote.load_config(write_cfg(
                tmp_path, {**BASE, **extra}))
        assert list(extra)[0] in str(e.value)
    for key in ("05122", "5122.0", "spike", "0", "65536",
                "-1", " 5122", ""):
        with pytest.raises(dm_remote.DriverError):
            dm_remote.load_config(write_cfg(tmp_path, {
                **BASE,
                "bridge_db_by_port": {key: "/tmp/x.db"}}))
    cfg = dm_remote.load_config(write_cfg(tmp_path, {
        **BASE, "bridge_db_by_port": {"5122": "/tmp/x.db"}}))
    assert cfg["bridge_db_by_port"] == {"5122": "/tmp/x.db"}


def make_daemon(tmp_path):
    d = dm_remote.Daemon({
        "state_dir": str(tmp_path),
        "default_port": 5122,
        "bridge_db_by_port": {"5122": "/tmp/spike.db",
                              "5121": "/tmp/live.db"}})
    sent = []
    d.request = lambda msg, wait=True: sent.append(msg) or {}
    return d, sent


def test_call_tool_port_validation(tmp_path):
    d, sent = make_daemon(tmp_path)
    for bad in (0, 5122.0, True, "05122", "spike", -1, 65536):
        with pytest.raises(dm_remote.DriverError):
            d.call_tool("dm_connect", {"port": bad})
    assert sent == []
    d.call_tool("dm_connect", {"port": 5121})
    assert sent[-1]["params"]["arguments"]["bridge_db"] \
        == "/tmp/live.db"
    # Canonical numeric-string port (legal server-side)
    # pairs the same way.
    d.call_tool("dm_connect", {"port": "5121"})
    assert sent[-1]["params"]["arguments"]["bridge_db"] \
        == "/tmp/live.db"
    # Absent / null port uses the default pairing.
    d.call_tool("dm_connect", {})
    assert sent[-1]["params"]["arguments"]["bridge_db"] \
        == "/tmp/spike.db"
    # Explicit null bridge_db is absent, not a suppressor.
    d.call_tool("dm_connect",
                {"port": 5121, "bridge_db": None})
    assert sent[-1]["params"]["arguments"]["bridge_db"] \
        == "/tmp/live.db"
    # Explicit bridge_db still wins.
    d.call_tool("dm_connect",
                {"port": 5121, "bridge_db": "/tmp/own.db"})
    assert sent[-1]["params"]["arguments"]["bridge_db"] \
        == "/tmp/own.db"


def test_ensure_daemon_race_spawns_one(tmp_path, monkeypatch):
    cfg = {"state_dir": str(tmp_path),
           "_path": str(tmp_path / "driver.json")}
    spawned = []
    monkeypatch.setattr(
        dm_remote, "daemon_alive", lambda c: bool(spawned))

    def fake_popen(*a, **k):
        time.sleep(0.2)
        spawned.append(1)
        return object()
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    threads = [threading.Thread(
        target=dm_remote.ensure_daemon, args=(cfg,))
        for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert spawned == [1]


def test_serve_refuses_live_socket(tmp_path):
    path = str(tmp_path / "driver.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)
    try:
        d = dm_remote.Daemon({"state_dir": str(tmp_path)})
        with pytest.raises(dm_remote.DriverError):
            d.serve()
        assert os.path.exists(path)
    finally:
        srv.close()


def test_read_line_absolute_deadline():
    a, b = socket.socketpair()
    stop = threading.Event()

    def trickle():
        while not stop.is_set():
            try:
                b.sendall(b"x")
            except OSError:
                return
            time.sleep(0.05)
    t = threading.Thread(target=trickle, daemon=True)
    t.start()
    start = time.monotonic()
    try:
        with pytest.raises((dm_remote.DriverError,
                            socket.timeout)):
            dm_remote._read_line_capped(a, 1024, timeout=0.25)
        assert time.monotonic() - start < 2
    finally:
        stop.set()
        a.close()
        b.close()


def test_client_threads_bounded(tmp_path):
    d = dm_remote.Daemon({"state_dir": str(tmp_path)})
    sem = d._client_sem
    got = [sem.acquire(blocking=False)
           for _ in range(dm_remote.MAX_CLIENT_THREADS)]
    assert all(got)
    assert not sem.acquire(blocking=False)
    for _ in got:
        sem.release()


class FakeStdin:
    def write(self, data):
        pass

    def flush(self):
        pass

    def close(self):
        pass


def test_request_dead_recheck_after_registration(
        tmp_path, monkeypatch):
    d = dm_remote.Daemon({"state_dir": str(tmp_path)})
    d.proc = type("P", (), {"stdin": FakeStdin()})()
    monkeypatch.setattr(dm_remote, "REQUEST_TIMEOUT", 0.3)
    real = dm_remote._valid_rpc_id

    def dying(mid):
        d.dead = "server process ended"
        return real(mid)
    monkeypatch.setattr(dm_remote, "_valid_rpc_id", dying)
    with pytest.raises(dm_remote.DriverError) as e:
        d.request({"jsonrpc": "2.0", "id": 9,
                   "method": "ping"})
    assert "ended" in str(e.value)
    assert d.responses == {}


def test_malformed_reply_fails_fast(tmp_path, monkeypatch):
    d = dm_remote.Daemon({"state_dir": str(tmp_path)})
    rfd, wfd = os.pipe()
    d.proc = type("P", (), {
        "stdin": FakeStdin(),
        "stdout": os.fdopen(rfd, "rb")})()
    monkeypatch.setattr(dm_remote, "REQUEST_TIMEOUT", 10)
    monkeypatch.setattr(
        dm_remote, "MALFORMED_REPLY_GRACE", 0.2)
    reader = threading.Thread(target=d._reader, daemon=True)
    reader.start()
    errors = []

    def call():
        try:
            d.request({"jsonrpc": "2.0", "id": 9,
                       "method": "ping"})
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    t = threading.Thread(target=call, daemon=True)
    t.start()
    time.sleep(0.1)
    os.write(wfd, b"not json\n")
    t.join(3)
    try:
        assert not t.is_alive(), "caller stranded"
        assert errors and "malformed" in str(errors[0])
    finally:
        os.close(wfd)


class StubbornProc:
    def __init__(self):
        self.stdin = FakeStdin()
        self.killed = False
        self.waits = 0

    def poll(self):
        return 0 if self.killed else None

    def wait(self, timeout=None):
        self.waits += 1
        if not self.killed:
            raise subprocess.TimeoutExpired("x", timeout)
        return 0

    def terminate(self):
        pass

    def kill(self):
        self.killed = True


def test_stop_escalates_to_kill(tmp_path):
    d = dm_remote.Daemon({"state_dir": str(tmp_path)})
    d.proc = StubbornProc()
    d.stop_server()
    assert d.proc.killed


def test_initialize_failure_reaps_child(tmp_path, monkeypatch):
    cfg = {"state_dir": str(tmp_path),
           "ssh_command": ["/bin/true"],
           "remote_launcher": "true"}
    d = dm_remote.Daemon(cfg)
    proc = StubbornProc()
    monkeypatch.setattr(subprocess, "Popen",
                        lambda *a, **k: proc)
    monkeypatch.setattr(
        dm_remote.Daemon, "_reader", lambda self: None)
    d.request = lambda msg, wait=True: (_ for _ in ()).throw(
        dm_remote.DriverError("initialize failed"))
    with pytest.raises(dm_remote.DriverError):
        d.start_server()
    assert proc.killed


def test_heartbeat_atomic_exact_future(tmp_path):
    d = dm_remote.Daemon({"state_dir": str(tmp_path)})
    d._write_heartbeat()
    hb = dm_remote.read_heartbeat(str(tmp_path))
    assert hb["pid"] == os.getpid()
    assert not list(tmp_path.glob("heartbeat.tmp*"))
    # Extra fields / oversize are not a heartbeat.
    (tmp_path / "heartbeat").write_text("123 1000 extra\n")
    assert dm_remote.read_heartbeat(str(tmp_path)) is None
    (tmp_path / "heartbeat").write_text("123 " + "1" * 500)
    assert dm_remote.read_heartbeat(str(tmp_path)) is None
    # Pid must match the ready file when one exists.
    (tmp_path / "heartbeat").write_text("123 1000\n")
    (tmp_path / "ready").write_text("456")
    assert dm_remote.read_heartbeat(str(tmp_path)) is None
    (tmp_path / "ready").write_text("123")
    assert dm_remote.read_heartbeat(str(tmp_path)) is not None
    # A far-future epoch is not fresh.
    verdict, _ = dm_remote.classify_staleness(
        {"pid": 7, "epoch": 2000.0}, 1000.0)
    assert verdict != "fresh"
    verdict, _ = dm_remote.classify_staleness(
        {"pid": 7, "epoch": 1005.0}, 1000.0)
    assert verdict == "fresh"


def test_serve_failure_writes_start_error(tmp_path, monkeypatch):
    cfg = {"state_dir": str(tmp_path)}

    class FakeDaemon:
        def __init__(self, c):
            pass

        def start_server(self):
            pass

        def serve(self):
            raise OSError("bind failed")
    monkeypatch.setattr(dm_remote, "Daemon", FakeDaemon)
    with pytest.raises(OSError):
        dm_remote.run_daemon(cfg)
    assert "bind failed" in (
        tmp_path / "start-error").read_text()


def test_ensure_daemon_state_dir_error_named(
        tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    cfg = {"state_dir": str(blocker / "state"),
           "_path": str(tmp_path / "driver.json")}
    monkeypatch.setattr(
        dm_remote, "daemon_alive", lambda c: False)
    with pytest.raises(dm_remote.DriverError) as e:
        dm_remote.ensure_daemon(cfg)
    assert "state" in str(e.value)
