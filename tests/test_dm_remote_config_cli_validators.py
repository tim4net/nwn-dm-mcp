"""dm_remote config / CLI / heartbeat / reader validators.

Defect classes (desk audit, Dec 18 2026):
- load_config crashed bare AttributeError/TypeError on a
  non-object config or non-string state_dir, accepted a
  string ssh_command (start_server list() split it into
  single-character argv), non-string argv/launcher, a
  non-object bridge_db_by_port (call_tool .get crash),
  duplicate keys (last wins) and NaN/Infinity values.
- main() parsed --args / rpc JSON only AFTER
  ensure_daemon, so bad input still started the daemon
  (an SSH session side effect), and duplicate keys /
  NaN in --args were silently collapsed before the
  daemon strict parser ever saw them -- the tool ran
  with the second spelling.
- read_heartbeat accepted nan/inf epochs and
  classify_staleness a nan max-age: age comparisons
  against nan are all False, so a wedged daemon read
  fresh forever, defeating stale-check (#23).
- Daemon._reader routed a server notification (no id
  key) into the null-id response slot via msg.get("id"),
  and the real id:null reply was then dropped as a
  duplicate: the caller collected the notification as
  its response.
"""
import importlib.util
import io
import json
import pathlib
import threading

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "dm_remote.py"

spec = importlib.util.spec_from_file_location("dm_remote", SCRIPT)
dm_remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dm_remote)


def write_cfg(tmp_path, body):
    cfg = tmp_path / "driver.json"
    cfg.write_text(body)
    return str(cfg)


def test_load_config_shape(tmp_path):
    good = {
        "ssh_command": ["/bin/true", "user@host"],
        "remote_launcher": "~/run.sh",
        "state_dir": str(tmp_path),
        "default_port": 5122,
        "bridge_db_by_port": {"5122": "/tmp/spike.db"},
    }
    cfg = dm_remote.load_config(
        write_cfg(tmp_path, json.dumps(good)))
    assert cfg["ssh_command"] == good["ssh_command"]
    # Minimal config still loads with defaults.
    cfg = dm_remote.load_config(write_cfg(tmp_path, json.dumps({
        "ssh_command": ["/bin/true"],
        "remote_launcher": "true"})))
    assert cfg["state_dir"].endswith(".cache/nwn-dm-driver")

    bad = [
        "[1, 2]", '"hi"', "42", "null", "true",
        # string ssh_command: list() in start_server
        # would split it into character argv
        '{"ssh_command": "ssh host",'
        ' "remote_launcher": "x"}',
        '{"ssh_command": [123], "remote_launcher": "x"}',
        '{"ssh_command": [], "remote_launcher": "x"}',
        '{"ssh_command": ["/bin/true"],'
        ' "remote_launcher": 42}',
        '{"ssh_command": ["/bin/true"],'
        ' "remote_launcher": ""}',
        '{"ssh_command": ["/bin/true"],'
        ' "remote_launcher": "x", "state_dir": 42}',
        '{"ssh_command": ["/bin/true"],'
        ' "remote_launcher": "x",'
        ' "bridge_db_by_port": [1]}',
        '{"ssh_command": ["/bin/true"],'
        ' "remote_launcher": "x",'
        ' "bridge_db_by_port": {"5122": 42}}',
        '{"ssh_command": ["/bin/true"],'
        ' "remote_launcher": "x",'
        ' "default_port": "5122"}',
        '{"ssh_command": ["/bin/true"],'
        ' "remote_launcher": "x",'
        ' "default_port": true}',
        # duplicate key: last spelling silently won
        '{"ssh_command": ["/bin/true"],'
        ' "ssh_command": ["/bin/false"],'
        ' "remote_launcher": "x"}',
        # non-finite numbers are not JSON
        '{"ssh_command": ["/bin/true"],'
        ' "remote_launcher": "x",'
        ' "default_port": NaN}',
    ]
    for body in bad:
        with pytest.raises(dm_remote.DriverError):
            dm_remote.load_config(write_cfg(tmp_path, body))


def test_main_bad_input_never_starts_daemon(monkeypatch):
    ensured = []
    monkeypatch.setattr(dm_remote, "load_config",
                        lambda path: {"state_dir": "/tmp"})
    monkeypatch.setattr(dm_remote, "ensure_daemon",
                        lambda cfg: ensured.append(cfg))
    monkeypatch.setattr(
        dm_remote, "send_op",
        lambda cfg, op: {"result": {"content": [],
                                    "isError": False}})
    for argv in (
            ["call", "dm_status", "--args", "not json"],
            ["call", "dm_status", "--args", "[1, 2]"],
            ["call", "dm_status", "--args",
             '{"port": 5121, "port": 5122}'],
            ["call", "dm_status", "--args",
             '{"port": NaN}'],
            ["rpc", "not json"],
            ["rpc", "[1, 2]"],
            ["rpc", '{"id": 1, "id": 2}'],
    ):
        ensured.clear()
        assert dm_remote.main(argv) == 2, argv
        assert ensured == [], argv
    # Legal input still reaches the daemon.
    ensured.clear()
    assert dm_remote.main(
        ["call", "dm_status", "--args", '{"port": 5122}']) == 0
    assert len(ensured) == 1


def test_heartbeat_and_max_age_validation(tmp_path):
    for body in ("123 nan\n", "123 inf\n", "123 -inf\n",
                 "-5 1000\n", "0 1000\n"):
        (tmp_path / "heartbeat").write_text(body)
        assert dm_remote.read_heartbeat(str(tmp_path)) is None, body
    (tmp_path / "heartbeat").write_text("123 1000.5\n")
    assert dm_remote.read_heartbeat(str(tmp_path)) == {
        "pid": 123, "epoch": 1000.5}
    # A nan/inf/negative max-age must not read fresh.
    hb = {"pid": 7, "epoch": 0.0}
    for max_age in (float("nan"), float("inf"), -1):
        with pytest.raises((ValueError, dm_remote.DriverError)):
            dm_remote.classify_staleness(hb, 100000.0, max_age)


def test_reader_notification_not_a_response():
    cfg = {"state_dir": "/tmp",
           "ssh_command": ["/bin/true"],
           "remote_launcher": "true"}
    daemon = dm_remote.Daemon(cfg)
    event, buf = threading.Event(), []
    daemon.responses[dm_remote._rpc_slot_key(None)] = (event, buf)
    lines = (
        b'{"jsonrpc":"2.0","method":'
        b'"notifications/progress","params":{}}\n'
        b'{"jsonrpc":"2.0","id":null,"result":{"ok":1}}\n')
    daemon.proc = type("P", (), {
        "stdout": io.BytesIO(lines)})()
    daemon._reader()
    assert buf == [{"jsonrpc": "2.0", "id": None,
                    "result": {"ok": 1}}]
