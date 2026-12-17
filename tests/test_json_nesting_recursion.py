#!/usr/bin/env python3
"""Deeply nested JSON raises RecursionError, not
ValueError (#107): the size caps (#177-#182) bound
bytes, not nesting depth - 100k open brackets is
200 KB, well inside every 1 MiB cap, and the C
scanner raises RecursionError on it. Every peer
parse site caught only the ValueError family, so one
nested payload killed the stdio server loop, dropped
the HTTP and seat_feed /call handler threads with no
JSON answer, poisoned seat_feed read_events (every
/events and /health crashed on the same line), killed
the dm_remote daemon via its reader outer except, and
escaped send_op as a bare RecursionError instead of
the DriverError contract. All now refuse/skip with
the same shapes malformed JSON already produced.

Run: python3 tests/test_json_nesting_recursion.py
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

NESTED = ("[" * 100000 + "]" * 100000).encode()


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


def test_stdio_nested():
    ping = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    old_in, old_out = sys.stdin, sys.stdout
    old_session, old_player = \
        server.CTX.session, server.CTX.player
    sys.stdin = FakeStdin(
        NESTED + b"\n" + ping.encode() + b"\n")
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
    assert resps[0]["id"] is None, resps
    assert resps[0]["error"]["code"] == -32700, resps
    assert resps[1] == {"jsonrpc": "2.0", "id": 1,
                        "result": {}}, resps


def test_seat_feed_read_events_nested():
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "events.jsonl")
        with open(path, "wb") as f:
            f.write(b'{"seq": 1, "kind": "a"}\n')
            f.write(NESTED + b"\n")
            f.write(b'{"seq": 2, "kind": "b"}\n')
        events, last = seat_feed.read_events(path, 0)
    assert [e["idx"] for e in events] == [1, 2], events
    assert last == 2, last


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


def test_seat_feed_call_nested():
    handler = seat_feed.make_handler(
        "test-seat", "/nonexistent/events.jsonl",
        driver_config="/nonexistent/driver.json")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever,
                     daemon=True).start()
    try:
        code, doc = raw_call(port, NESTED)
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


def test_send_op_nested_reply():
    with tempfile.TemporaryDirectory() as td:
        fake_daemon(td, NESTED + b"\n")
        try:
            dm_remote.send_op(
                {"state_dir": td}, {"op": "ping"},
                timeout=10)
        except dm_remote.DriverError as e:
            assert "malformed" in str(e), e
        except RecursionError as e:
            raise AssertionError(
                f"bare RecursionError escaped: {e}")
        else:
            raise AssertionError(
                "nested reply accepted")


class FakeProc:
    def __init__(self, lines):
        self.stdout = io.BytesIO(b"".join(lines))


def test_reader_nested_line():
    daemon = dm_remote.Daemon({})
    event = threading.Event()
    buf = []
    daemon.responses[
        dm_remote._rpc_slot_key(7)] = (event, buf)
    good = json.dumps(
        {"jsonrpc": "2.0", "id": 7,
         "result": {}}).encode() + b"\n"
    daemon.proc = FakeProc([NESTED + b"\n", good])
    daemon._reader()
    # The nested line is skipped and the valid reply
    # after it still lands in its slot; before the fix
    # the outer except abandoned the stream at the
    # nested line and buf stayed empty.
    assert buf == [{"jsonrpc": "2.0", "id": 7,
                    "result": {}}], buf
    assert event.is_set()


def main():
    test_stdio_nested()
    test_seat_feed_read_events_nested()
    test_seat_feed_call_nested()
    test_send_op_nested_reply()
    test_reader_nested_line()
    print("json nesting recursion OK")


if __name__ == "__main__":
    main()
