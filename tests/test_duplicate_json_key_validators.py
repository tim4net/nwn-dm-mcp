#!/usr/bin/env python3
"""Duplicate JSON keys at peer parse sites (#107):
plain json.loads keeps the LAST value silently, so
one payload carried two meanings - {"tool":
"player_say", "tool": "player_disconnect"} executed
the second tool, {"op": "ping", "op": "stop"}
stopped the driver daemon, a reply with two "id"
values landed in the second slot, and a duplicated
event "seq" moved the feed cursor - while anything
reading the first value (a logger, an auditor,
another parser) saw a different request. An escaped
spelling ("\\u0074ool") decodes to the same key, so
no text scan catches it; only the parser can.

Every peer parse site now passes an
object_pairs_hook that refuses a repeated key in
the same object as a ValueError, landing in the
parse-error shape each site already produced:
stdio/HTTP -32700, seat_feed /call 400, read_events
skip, dm_remote reader skip, _client driver_error,
send_op malformed-reply DriverError. The same key
in sibling objects is not a duplicate and parses
exactly as before. Local config files and the
operator's own CLI --args are not peer input and
are unchanged.

Run: python3 tests/test_duplicate_json_key_validators.py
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


class FakeStdin:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)


class FakeSeat:
    def disconnect(self):
        return True


def test_helpers():
    for mod in (server, dm_remote, seat_feed):
        hook = mod._no_dup_object
        assert json.loads(
            '{"a": {"x": 1}, "b": {"x": 2}}',
            object_pairs_hook=hook) == {
                "a": {"x": 1}, "b": {"x": 2}}
        for raw in ('{"a": 1, "a": 2}',
                    '{"a": 1, "\\u0061": 2}',
                    '{"a": {"b": 1, "b": 2}}'):
            try:
                json.loads(raw, object_pairs_hook=hook)
            except ValueError:
                pass
            else:
                raise AssertionError(
                    f"{mod.__name__} accepted {raw}")


def test_stdio_duplicate():
    ping = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    dup = ('{"jsonrpc": "2.0", "id": 2, '
           '"method": "ping", "method": "tools/call", '
           '"params": {"name": "player_disconnect", '
           '"arguments": {}}}')
    esc = ('{"jsonrpc": "2.0", "id": 3, '
           '"method": "ping", "\\u006dethod": '
           '"tools/call", "params": {'
           '"name": "player_disconnect", '
           '"arguments": {}}}')
    old_in, old_out = sys.stdin, sys.stdout
    old_session, old_player = \
        server.CTX.session, server.CTX.player
    sys.stdin = FakeStdin(
        dup.encode() + b"\n" + esc.encode() + b"\n"
        + ping.encode() + b"\n")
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


def test_seat_feed_read_events_duplicate():
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "events.jsonl")
        with open(path, "wb") as f:
            f.write(b'{"seq": 1, "kind": "a"}\n')
            f.write(b'{"seq": 2, "seq": 999, '
                    b'"kind": "forged"}\n')
            f.write(b'{"seq": 3, "kind": "b"}\n')
        events, last = seat_feed.read_events(path, 0)
    assert [e["idx"] for e in events] == [1, 3], events
    assert last == 3, last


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


def test_seat_feed_call_duplicate():
    handler = seat_feed.make_handler(
        "test-seat", "/nonexistent/events.jsonl",
        driver_config="/nonexistent/driver.json")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever,
                     daemon=True).start()
    try:
        body = (b'{"tool": "player_say", '
                b'"tool": "player_disconnect", '
                b'"args": {}}')
        code, doc = raw_call(port, body)
        assert code == 400 and doc["ok"] is False, \
            (code, doc)
        # Nested duplicate inside args refuses too.
        body = (b'{"tool": "player_say", "args": '
                b'{"text": "hi", "text": "bye"}}')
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


def test_send_op_duplicate_reply():
    with tempfile.TemporaryDirectory() as td:
        fake_daemon(
            td, b'{"driver": "ok", '
                b'"driver_error": "hidden", '
                b'"driver": "ok"}\n')
        try:
            dm_remote.send_op(
                {"state_dir": td}, {"op": "ping"},
                timeout=10)
        except dm_remote.DriverError as e:
            assert "malformed" in str(e), e
        else:
            raise AssertionError(
                "duplicate-key reply accepted")


class FakeProc:
    def __init__(self, lines):
        self.stdout = io.BytesIO(b"".join(lines))


def test_reader_duplicate_line():
    daemon = dm_remote.Daemon({})
    event = threading.Event()
    buf = []
    daemon.responses[
        dm_remote._rpc_slot_key(7)] = (event, buf)
    dup = (b'{"jsonrpc": "2.0", "id": 99, "id": 7, '
           b'"result": {"forged": true}}\n')
    good = json.dumps(
        {"jsonrpc": "2.0", "id": 7,
         "result": {}}).encode() + b"\n"
    daemon.proc = FakeProc([dup, good])
    daemon._reader()
    # The duplicate-id line is skipped; only the
    # genuine reply lands in slot 7.
    assert buf == [{"jsonrpc": "2.0", "id": 7,
                    "result": {}}], buf
    assert event.is_set()


def test_client_duplicate_op():
    # {"op": "ping", "op": "stop"} used to stop the
    # daemon (os._exit); now it is a driver_error and
    # the daemon stays up. Control ping answers ok.
    with tempfile.TemporaryDirectory() as td:
        daemon = dm_remote.Daemon({"state_dir": td})
        for raw, want in (
                (b'{"op": "ping", "op": "stop"}\n',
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
    test_stdio_duplicate()
    test_seat_feed_read_events_duplicate()
    test_seat_feed_call_duplicate()
    test_send_op_duplicate_reply()
    test_reader_duplicate_line()
    test_client_duplicate_op()
    print("duplicate json key validators OK")


if __name__ == "__main__":
    main()
