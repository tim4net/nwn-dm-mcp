#!/usr/bin/env python3
"""Non-finite JSON numbers at peer parse sites
(#107): Python json.loads accepts the non-standard
constants NaN / Infinity / -Infinity, and an
overflowing exponent (1e999) silently becomes inf.
Neither is legal JSON. A NaN request id echoed
through json.dumps as bare NaN, which a strict
MCP client cannot parse - the tool already ran
but its reply read as lost, inviting a retry of a
destructive verb. In dm_remote a NaN reply id
never matched its response slot (nan != nan), so
the caller timed out on a call that executed. A
NaN event field or daemon reply re-dumped as
invalid JSON for every strict reader.

Every peer parse site now passes parse_float /
parse_constant hooks that refuse non-finite values
as ValueError, landing in the parse-error shape
each site already produced: stdio/HTTP -32700,
seat_feed /call 400, read_events skip, dm_remote
reader skip, _client driver_error, send_op
malformed-reply DriverError. Finite floats,
however large (1e308), parse exactly as before.
Local config files and the operator CLI --args
are not peer input and are unchanged.

Run: python3 tests/test_nonfinite_json_validators.py
"""
import importlib.util
import io
import json
import os
import socket
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer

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
seat_feed = load("seat_feed")

BAD = ("NaN", "Infinity", "-Infinity",
       "1e999", "-1e999", "1E999")


class FakeStdin:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)


class FakeSeat:
    def disconnect(self):
        return True


def parse(mod, raw):
    return json.loads(
        raw,
        object_pairs_hook=mod._no_dup_object,
        parse_float=mod._finite_json_float,
        parse_constant=mod._refuse_json_constant)


def test_helpers():
    for mod in (server, dm_remote, seat_feed):
        assert parse(mod, '{"a": 1.5, "b": 1e308,'
                          ' "c": -0.0, "d": 7}') == {
            "a": 1.5, "b": 1e308, "c": -0.0, "d": 7}
        for bad in BAD:
            for raw in ('{"a": %s}' % bad,
                        '[%s]' % bad,
                        '{"a": {"b": %s}}' % bad):
                try:
                    parse(mod, raw)
                except ValueError:
                    pass
                else:
                    raise AssertionError(
                        f"{mod.__name__} accepted {raw}")


def test_stdio_nonfinite():
    ping = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    lines = [
        '{"jsonrpc": "2.0", "id": NaN,'
        ' "method": "ping"}',
        '{"jsonrpc": "2.0", "id": 2,'
        ' "method": "tools/call", "params":'
        ' {"name": "player_disconnect",'
        ' "arguments": {"x": 1e999}}}',
        ping,
    ]
    old_in, old_out = sys.stdin, sys.stdout
    old_session, old_player = \
        server.CTX.session, server.CTX.player
    sys.stdin = FakeStdin(
        ("\n".join(lines) + "\n").encode())
    sys.stdout = io.StringIO()
    server.CTX.session = FakeSeat()
    server.CTX.player = FakeSeat()
    try:
        assert server.run_stdio() == 0
        out = sys.stdout.getvalue()
    finally:
        sys.stdin, sys.stdout = old_in, old_out
        server.CTX.session = old_session
        server.CTX.player = old_player
    resps = [json.loads(line)
             for line in out.splitlines()]
    assert resps[0]["error"]["code"] == -32700, resps
    assert resps[1]["error"]["code"] == -32700, resps
    assert resps[2] == {"jsonrpc": "2.0", "id": 1,
                        "result": {}}, resps


def test_seat_feed_read_events_nonfinite():
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "events.jsonl")
        with open(path, "wb") as f:
            f.write(b'{"seq": 1, "kind": "a"}\n')
            f.write(b'{"seq": 2, "hp": NaN}\n')
            f.write(b'{"seq": 3, "hp": 1e999}\n')
            f.write(b'{"seq": 4, "kind": "b"}\n')
        events, last = seat_feed.read_events(path, 0)
    assert [e["idx"] for e in events] == [1, 4], events
    assert last == 4, last


def raw_call(port, body):
    req = (b"POST /call HTTP/1.1\r\n"
           b"Host: 127.0.0.1\r\n"
           b"Content-Type: application/json\r\n"
           b"Content-Length: "
           + str(len(body)).encode() + b"\r\n\r\n" + body)
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.sendall(req)
        chunks = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, payload = b"".join(chunks).partition(
        b"\r\n\r\n")
    status = int(head.split(b" ", 2)[1])
    return status, json.loads(payload.decode("utf-8"))


def test_seat_feed_call_nonfinite():
    handler = seat_feed.make_handler(
        "test-seat", "/nonexistent/events.jsonl",
        driver_config="/nonexistent/driver.json")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever,
                     daemon=True).start()
    try:
        for body in (
                b'{"tool": "player_say", "args":'
                b' {"text": "hi", "x": NaN}}',
                b'{"tool": "player_say", "args":'
                b' {"text": "hi", "x": -Infinity}}'):
            code, doc = raw_call(port, body)
            assert code == 400 and doc["ok"] is False, \
                (code, doc)
        # Control: a legal body passes the refusal and
        # reaches the (absent) driver, answering 502.
        body = json.dumps(
            {"tool": "player_say",
             "args": {"text": "hi"}}).encode("utf-8")
        code, doc = raw_call(port, body)
        assert code == 502 and doc["ok"] is False, \
            (code, doc)
    finally:
        httpd.shutdown()
        httpd.server_close()


def fake_daemon(state_dir, reply):
    srv = socket.socket(socket.AF_UNIX,
                        socket.SOCK_STREAM)
    srv.bind(os.path.join(state_dir, "driver.sock"))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
        conn.sendall(reply)
        conn.close()
        srv.close()

    threading.Thread(target=serve, daemon=True).start()


def test_send_op_nonfinite_reply():
    with tempfile.TemporaryDirectory() as td:
        fake_daemon(
            td, b'{"driver": "ok", "age": Infinity}\n')
        try:
            dm_remote.send_op(
                {"state_dir": td}, {"op": "ping"},
                timeout=10)
        except dm_remote.DriverError as e:
            assert "malformed" in str(e), e
        else:
            raise AssertionError(
                "non-finite reply accepted")


class FakeProc:
    def __init__(self, lines):
        self.stdout = io.BytesIO(b"".join(lines))


def test_reader_nonfinite_line():
    daemon = dm_remote.Daemon({})
    event = threading.Event()
    buf = []
    daemon.responses[
        dm_remote._rpc_slot_key(7)] = (event, buf)
    bad = (b'{"jsonrpc": "2.0", "id": NaN,'
           b' "result": {"forged": true}}\n')
    good = json.dumps(
        {"jsonrpc": "2.0", "id": 7,
         "result": {}}).encode() + b"\n"
    daemon.proc = FakeProc([bad, good])
    daemon._reader()
    assert buf == [{"jsonrpc": "2.0", "id": 7,
                    "result": {}}], buf
    assert event.is_set()


def test_client_nonfinite_op():
    with tempfile.TemporaryDirectory() as td:
        daemon = dm_remote.Daemon({"state_dir": td})
        for raw, want in (
                (b'{"op": "call", "name": "x",'
                 b' "args": {"x": 1e999}}\n',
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
    test_helpers()
    test_stdio_nonfinite()
    test_seat_feed_read_events_nonfinite()
    test_seat_feed_call_nonfinite()
    test_send_op_nonfinite_reply()
    test_reader_nonfinite_line()
    test_client_nonfinite_op()
    print("nonfinite json validators OK")


if __name__ == "__main__":
    main()
