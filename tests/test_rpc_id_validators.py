#!/usr/bin/env python3
"""JSON-RPC id type validators (#107): the id was
the one envelope field nobody checked. An
unhashable id ([], {}) in a server reply crashed
dm_remote Daemon._reader at responses.get(mid)
with TypeError, which fell into the outer except:
the daemon marked itself dead and, while serving,
exited - one stray line killed the seat driver,
the fate the non-object / nested / duplicate /
non-finite refusals already prevent. A bool id
(True) hashed equal to slot 1 (the initialize
request) and could land in the wrong response
slot. On the server, any id type echoed back and
tools/call executed regardless, so a malformed
peer request ran a verb under an id no strict
MCP client can correlate. A second in-flight
request reusing an id overwrote the first
response slot, stranding the first caller until
its 180 s timeout even though its reply arrived.

Valid ids are the JSON-RPC shapes: string,
finite number (bool is not a number), or null /
omitted. The server refuses the rest pre-dispatch
with -32600 and id null; the reader skips such a
reply line; Daemon.request refuses such an id
(and an in-flight duplicate) pre-send.

Run: python3 tests/test_rpc_id_validators.py
"""
import importlib.util
import io
import json
import os
import socket
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote")

BAD_IDS = ([], {}, ["x"], {"a": 1}, True, False)


def test_server_bad_id_refused():
    calls = []
    orig = server._TOOL_MAP["player_respawn"]["handler"]
    server._TOOL_MAP["player_respawn"]["handler"] = \
        lambda args: calls.append(args) or \
        server._text("respawned")
    try:
        for bad in BAD_IDS:
            resp = server._handle(
                {"jsonrpc": "2.0", "id": bad,
                 "method": "tools/call",
                 "params": {"name": "player_respawn",
                            "arguments": {}}})
            assert resp["id"] is None, (bad, resp)
            assert resp["error"]["code"] == -32600, \
                (bad, resp)
            resp = server._handle(
                {"jsonrpc": "2.0", "id": bad,
                 "method": "ping"})
            assert resp["id"] is None, (bad, resp)
            assert resp["error"]["code"] == -32600, \
                (bad, resp)
        assert calls == [], calls
        # Legal ids echo exactly and still execute:
        # 0, empty string, string, finite float.
        for ok in (0, 7, -3, "", "abc", 1.5):
            resp = server._handle(
                {"jsonrpc": "2.0", "id": ok,
                 "method": "ping"})
            assert resp == {"jsonrpc": "2.0", "id": ok,
                            "result": {}}, (ok, resp)
        resp = server._handle(
            {"jsonrpc": "2.0", "id": "r1",
             "method": "tools/call",
             "params": {"name": "player_respawn",
                        "arguments": {}}})
        assert resp["id"] == "r1", resp
        assert calls == [{}], calls
        # Null / omitted id keeps the old shapes.
        resp = server._handle(
            {"jsonrpc": "2.0", "id": None,
             "method": "ping"})
        assert resp == {"jsonrpc": "2.0", "id": None,
                        "result": {}}, resp
        assert server._handle(
            {"jsonrpc": "2.0",
             "method": "notifications/initialized"}
        ) is None
    finally:
        server._TOOL_MAP["player_respawn"]["handler"] = \
            orig


class FakeProc:
    def __init__(self, lines):
        self.stdout = io.BytesIO(b"".join(lines))


def test_reader_bad_id_line_skipped():
    daemon = dm_remote.Daemon({})
    event = threading.Event()
    buf = []
    daemon.responses[
        dm_remote._rpc_slot_key(7)] = (event, buf)
    lines = [
        b'{"jsonrpc": "2.0", "id": [],'
        b' "result": {"forged": true}}\n',
        b'{"jsonrpc": "2.0", "id": {},'
        b' "result": {"forged": true}}\n',
        b'{"jsonrpc": "2.0", "id": true,'
        b' "result": {"forged": true}}\n',
        json.dumps({"jsonrpc": "2.0", "id": 7,
                    "result": {}}).encode() + b"\n",
    ]
    daemon.proc = FakeProc(lines)
    daemon._reader()
    assert buf == [{"jsonrpc": "2.0", "id": 7,
                    "result": {}}], buf
    assert event.is_set()


def test_request_bad_and_duplicate_id():
    daemon = dm_remote.Daemon({})
    for bad in BAD_IDS:
        try:
            daemon.request({"jsonrpc": "2.0", "id": bad,
                            "method": "ping"})
        except dm_remote.DriverError:
            pass
        else:
            raise AssertionError(
                f"request accepted id {bad!r}")
    assert daemon.responses == {}, daemon.responses
    # An in-flight id cannot be reused: the second
    # request refuses instead of overwriting the
    # first caller response slot.
    event = threading.Event()
    buf = []
    daemon.responses[
        dm_remote._rpc_slot_key(9)] = (event, buf)
    try:
        daemon.request({"jsonrpc": "2.0", "id": 9,
                        "method": "ping"})
    except dm_remote.DriverError:
        pass
    else:
        raise AssertionError("duplicate id accepted")
    assert daemon.responses[
        dm_remote._rpc_slot_key(9)] == (event, buf)


def test_client_bad_id_op():
    # ping reads cfg["state_dir"] for the heartbeat.
    daemon = dm_remote.Daemon({"state_dir": "/tmp"})
    for raw, want in (
            (b'{"op": "rpc", "message":'
             b' {"jsonrpc": "2.0", "id": [],'
             b' "method": "ping"}}\n',
             "driver_error"),
            (b'{"op": "ping"}\n', "driver")):
        a, b = socket.socketpair()
        a.settimeout(10)
        b.sendall(raw)
        t = threading.Thread(
            target=daemon._client, args=(a,),
            daemon=True)
        t.start()
        data = b""
        while not data.endswith(b"\n"):
            chunk = b.recv(65536)
            if not chunk:
                break
            data += chunk
        b.close()
        t.join(timeout=10)
        doc = json.loads(data.decode())
        assert want in doc, (raw, doc)


def main():
    test_server_bad_id_refused()
    test_reader_bad_id_line_skipped()
    test_request_bad_and_duplicate_id()
    test_client_bad_id_op()
    print("rpc id validators OK")


if __name__ == "__main__":
    main()
