#!/usr/bin/env python3
"""Driver entry validators (#107): the falsy-args
envelope trap PR #172 closed in server.py lived on
one layer out, in the two driver entry surfaces
that feed it. seat_feed POST /call coerced falsy
non-dict args ([], False, 0, "") via `or {}` and
executed the tool with no args; a valid-JSON
non-object body crashed body["tool"] bare and
dropped the connection; a negative Content-Length
parked the handler in read(-1). dm_remote
call_tool did dict(args or {}) - same falsy
coercion, plus dict() turning a list of pairs
into an arguments object - and a valid-JSON
non-object line on the server stdout crashed the
reader into marking the server dead and exiting
the serving daemon. All refuse/skip pre-dispatch
now; omission/None args stay the empty form.
tool_text likewise reports a non-list result
content as malformed instead of crashing on a
scalar or reading a dict/str content back as an
empty success (Glimmer read pass, Dec 16).
The call --json exit guard read isError off
`resp.get("result") or {}`: a truthy non-dict
result crashed bare and a JSON-RPC error
envelope exited 0; status discarded is_error
and rpc always exited 0 the same way, and a
valid-JSON non-object daemon reply crashed
main()'s driver_error check. All report
failure cleanly now; legal envelopes unchanged.

Run: python3 tests/test_driver_entry_validators.py
"""
import contextlib
import http.client
import io
import importlib.util
import json
import os
import socket
import sys
import threading
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


seat_feed = load("seat_feed")
dm_remote = load("dm_remote")


def post_raw(port, raw):
    conn = http.client.HTTPConnection(
        "127.0.0.1", port, timeout=10)
    conn.request("POST", "/call", body=raw,
                 headers={"Content-Type":
                          "application/json"})
    resp = conn.getresponse()
    body = json.loads(resp.read().decode("utf-8"))
    conn.close()
    return resp.status, body


def test_seat_feed():
    handler = seat_feed.make_handler(
        "test-seat", "/nonexistent/events.jsonl",
        driver_config="/nonexistent/driver.json")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever,
                         daemon=True)
    t.start()
    try:
        # Non-object bodies refuse with a JSON 400,
        # never a dropped connection.
        for raw in (b"[]", b'"x"', b"42", b"null",
                    b"true"):
            code, doc = post_raw(port, raw)
            assert code == 400, (raw, code, doc)
            assert doc["ok"] is False, doc
        # Falsy / non-dict args refuse pre-dispatch:
        # 400, not the 502 a dispatched call to the
        # bogus driver config would draw.
        for bad in ([], False, 0, "", "x", 1, ["a"]):
            raw = json.dumps(
                {"tool": "player_respawn",
                 "args": bad}).encode("utf-8")
            code, doc = post_raw(port, raw)
            assert code == 400, (bad, code, doc)
        # Non-string tool refuses the same way.
        for bad in ([], {}, 0, None, True):
            raw = json.dumps(
                {"tool": bad, "args": {}}).encode("utf-8")
            code, doc = post_raw(port, raw)
            assert code == 400, (bad, code, doc)
        # Omitted / None / {} args pass validation
        # and reach the (bogus) driver: 502, not 400.
        for ok in ({}, {"args": None}, {"args": {}}):
            raw = json.dumps(
                {"tool": "player_respawn",
                 **ok}).encode("utf-8")
            code, doc = post_raw(port, raw)
            assert code == 502, (ok, code, doc)
        # Negative Content-Length refuses at once
        # instead of parking in read(-1) to EOF.
        with socket.create_connection(
                ("127.0.0.1", port), timeout=10) as s:
            s.sendall(b"POST /call HTTP/1.1\r\n"
                      b"Host: x\r\n"
                      b"Content-Length: -1\r\n\r\n")
            data = s.recv(65536)
            assert b" 400 " in data, data
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_dm_remote():
    d = dm_remote.Daemon({"state_dir": "/tmp"})
    d.dead = "stub-dead"
    # Bad shapes refuse with the shape error, before
    # the dead check / any send.
    for name, args in (
            ("player_respawn", []),
            ("player_respawn", False),
            ("player_respawn", 0),
            ("player_respawn", ""),
            ("player_respawn", [["action", "read"]]),
            ("player_respawn", "x"),
            ([], {}), (None, {}), (0, {})):
        try:
            d.call_tool(name, args)
        except dm_remote.DriverError as e:
            assert "args object" in str(e), (name, args, e)
        else:
            raise AssertionError(
                f"accepted {name!r} {args!r}")
    # Legal shapes reach the dead check unchanged.
    for args in (None, {}):
        try:
            d.call_tool("player_respawn", args)
        except dm_remote.DriverError as e:
            assert str(e) == "stub-dead", e
        else:
            raise AssertionError("legal shape refused")
    # Non-object rpc messages refuse the same way.
    for bad in ([], "x", 42, None):
        try:
            d.request(bad)
        except dm_remote.DriverError as e:
            assert "JSON object" in str(e), e
        else:
            raise AssertionError(f"accepted {bad!r}")
    # _client: non-object request / rpc message /
    # falsy-args call answer driver_error, no crash.
    for req in ([], "x", 42,
                {"op": "rpc", "message": []},
                {"op": "call", "name": "player_respawn",
                 "args": []}):
        a, b = socket.socketpair()
        a.sendall(json.dumps(req).encode("utf-8")
                  + b"\n")
        d._client(b)
        data = b""
        while not data.endswith(b"\n"):
            chunk = a.recv(65536)
            if not chunk:
                break
            data += chunk
        a.close()
        resp = json.loads(data.decode("utf-8"))
        assert "driver_error" in resp, (req, resp)
    # tool_text survives malformed responses.
    for bad in ([], "x", None, {"result": []},
                {"result": {"content": ["x", 1]}}):
        text, is_error = dm_remote.tool_text(bad)
        assert isinstance(text, str), bad
    # A non-list content is malformed, never a
    # bare TypeError iterating a scalar (42, None,
    # True) and never the empty success a dict/str
    # content filtered down to (Glimmer read
    # pass, Dec 16).
    for bad_content in (42, None, True, 1.5,
                        {"type": "text",
                         "text": "hi"}, "hi"):
        text, is_error = dm_remote.tool_text(
            {"result": {"content": bad_content}})
        assert is_error is True, bad_content
        assert "malformed" in text, \
            (bad_content, text)
    # A non-string text value is skipped like a
    # non-dict entry, not a join TypeError; the
    # legal text parts around it still land.
    text, is_error = dm_remote.tool_text(
        {"result": {"content": [
            {"type": "text", "text": 42},
            {"type": "text", "text": None},
            {"type": "text", "text": "hi"}],
            "isError": False}})
    assert text == "hi" and is_error is False
    # Missing content stays the empty form.
    text, is_error = dm_remote.tool_text(
        {"result": {}})
    assert text == "" and is_error is False
    text, is_error = dm_remote.tool_text(
        {"result": {"content": [
            {"type": "text", "text": "hi"}],
            "isError": False}})
    assert text == "hi" and is_error is False
    # response_is_error / call --json exit guard:
    # a JSON-RPC error envelope read back as exit
    # 0 (false success) and a truthy non-dict
    # result crashed result.get bare.
    for resp, expected in (
            ({"result": {"isError": False}}, False),
            ({"result": {"isError": True}}, True),
            ({"result": {}}, False),
            ({}, False),
            ({"result": None}, False),
            ({"error": {"code": -32602}}, True),
            ({"result": "oops"}, True),
            ({"result": 42}, True),
            ({"result": ["x"]}, True),
            ([], True), ("x", True), (None, True)):
        assert dm_remote.response_is_error(resp) \
            is expected, resp
    # main() exit codes over a stubbed daemon:
    # call --json, status and rpc all report
    # failure instead of exit 0 / a bare crash.
    real = (dm_remote.load_config,
            dm_remote.ensure_daemon,
            dm_remote.send_op)
    dm_remote.load_config = lambda path: {}
    dm_remote.ensure_daemon = lambda cfg: None
    try:
        cases = (
            (["call", "dm_status", "--json"],
             {"result": {"isError": True}}, 1),
            (["call", "dm_status", "--json"],
             {"error": {"code": -32602}}, 1),
            (["call", "dm_status", "--json"],
             {"result": "oops"}, 1),
            (["call", "dm_status", "--json"],
             {"result": {"isError": False}}, 0),
            (["status"],
             {"result": {"content": [
                 {"type": "text", "text": "down"}],
                 "isError": True}}, 1),
            (["status"],
             {"result": {"content": [
                 {"type": "text", "text": "up"}],
                 "isError": False}}, 0),
            (["rpc", "{}"],
             {"error": {"code": -32600}}, 1),
            (["rpc", "{}"], {"result": {}}, 0),
        )
        for argv, resp, expected in cases:
            dm_remote.send_op = (
                lambda cfg, op, resp=resp: resp)
            with contextlib.redirect_stdout(io.StringIO()):
                code = dm_remote.main(argv)
            assert code == expected, (argv, resp, code)
    finally:
        (dm_remote.load_config,
         dm_remote.ensure_daemon,
         dm_remote.send_op) = real
    # send_op refuses a valid-JSON non-object
    # daemon reply as DriverError, not a crash
    # in main()'s "driver_error" in resp check.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        srv = socket.socket(socket.AF_UNIX,
                            socket.SOCK_STREAM)
        srv.bind(os.path.join(td, "driver.sock"))
        srv.listen(1)

        def serve_once():
            conn, _ = srv.accept()
            conn.recv(65536)
            conn.sendall(b"[1, 2]\n")
            conn.close()

        threading.Thread(target=serve_once,
                         daemon=True).start()
        try:
            dm_remote.send_op({"state_dir": td},
                              {"op": "ping"}, timeout=5)
        except dm_remote.DriverError as e:
            assert "malformed" in str(e), e
        else:
            raise AssertionError(
                "non-object reply accepted")
        finally:
            srv.close()
    # _reader: a valid-JSON non-object line is
    # skipped, the following real reply still lands.
    d2 = dm_remote.Daemon({"state_dir": "/tmp"})
    event = threading.Event()
    buf = []
    d2.responses[
        dm_remote._rpc_slot_key(7)] = (event, buf)

    class FakeProc:
        stdout = io.BytesIO(
            b"[1, 2]\n" b'"x"\n'
            b'{"id": 7, "result": {}}\n')

    d2.proc = FakeProc()
    d2._reader()
    assert buf and buf[0]["id"] == 7, buf
    assert event.is_set()


def main():
    test_seat_feed()
    test_dm_remote()
    print("driver entry validators OK")


if __name__ == "__main__":
    main()
