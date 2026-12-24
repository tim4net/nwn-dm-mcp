#!/usr/bin/env python3
"""Duplicate JSON keys at every JSON parse site (#107):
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

Every parse site passes an object_pairs_hook that
refuses a repeated key in the same object as a
ValueError, landing in the parse-error shape each
site already produced: stdio/HTTP -32700, seat_feed
/call 400, read_events skip, dm_remote reader skip,
_client driver_error, send_op malformed-reply
DriverError, capstone feed-reply refusal. Local
config files (dm_remote and seat_feed load_config)
and the operator CLI --args / rpc message refuse
duplicates too - they are NOT exempt. The same key
in sibling objects, and case- or normalization-
distinct keys, are not duplicates and parse exactly
as before.

Hardened for the #611 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, so the printed count is
identical plain and -O (class 1). The helper matrix
runs per module copy (server, dm_remote, seat_feed,
capstone_session) with exact error-message pins and
cross-module equivalence (class 2). run_http, both
load_config sites, the CLI parse sites, and the
capstone reply site all have legs (class 3). Stdio
pins the exact response list and disconnect counts
(class 4); seat_feed pins full events, cursor, page
shape, /call body/headers, and a dispatch spy
(class 5); dm_remote pins exact errors/documents,
request bytes, slot table, and checked joins
(class 6). Paired malformed legs assert the same
refusal shape as duplicates at every site, and legal
sibling/case legs run end-to-end (class 7). The load
path resolves via realpath with tree-identity pins,
every leg is timeout-bounded, daemon threads are
joined with exceptions surfaced, and sockets are
closed explicitly (class 8).

Run: python3 tests/test_duplicate_json_key_validators.py
     python3 -O tests/test_duplicate_json_key_validators.py
"""
import contextlib
import importlib.util
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote")
seat_feed = load("seat_feed")
capstone = load("capstone_session")

PARSE_ERR = {"jsonrpc": "2.0", "id": None,
             "error": {"code": -32700,
                       "message": "parse error"}}
CALL_ERR = {"ok": False,
            "error": 'body must be JSON {"tool": str, '
                     '"args": object}'}


def expect_error(fn, exc_type, exact_msg):
    try:
        fn()
    except exc_type as e:
        check(type(e) is exc_type,
              f"wrong type {type(e)} for {exact_msg!r}")
        check(str(e) == exact_msg,
              f"wrong message {e!r} != {exact_msg!r}")
        return e
    raise AssertionError(f"no error, wanted {exact_msg!r}")


def test_tree_identity():
    # Class 8: a symlinked invocation must not test a
    # different tree than the one this file lives in.
    check(os.path.realpath(server.__file__).startswith(
        os.path.join(ROOT, "src") + os.sep),
        server.__file__)
    for mod, name in ((dm_remote, "dm_remote"),
                      (seat_feed, "seat_feed"),
                      (capstone, "capstone_session")):
        check(os.path.realpath(mod.__file__) ==
              os.path.join(ROOT, "tools", name + ".py"),
              mod.__file__)


# ------------------------------------------------------------ helpers

LEGAL = [
    ("{}", {}),
    ('{"a": {"x": 1}, "b": {"x": 2}}',
     {"a": {"x": 1}, "b": {"x": 2}}),
    ('{"Tool": 1, "tool": 2}', {"Tool": 1, "tool": 2}),
    # Composed vs decomposed e-acute: distinct keys.
    ('{"\\u00e9": 1, "e\\u0301": 2}',
     {"\u00e9": 1, "e\u0301": 2}),
    ('{"b": 1, "a": 2, "c": 3}',
     {"b": 1, "a": 2, "c": 3}),
    ('{"i": 1, "f": 1.5, "t": true, "n": null, '
     '"s": "x", "l": [1, {"k": 2}], "o": {"k": 3}}',
     {"i": 1, "f": 1.5, "t": True, "n": None,
      "s": "x", "l": [1, {"k": 2}], "o": {"k": 3}}),
    ('{"a": [{"x": 1}, {"x": 2}], "b": {"x": 3}}',
     {"a": [{"x": 1}, {"x": 2}], "b": {"x": 3}}),
    ('{"a": {"b": {"c": {"d": 1}}}, "e": {"d": 2}}',
     {"a": {"b": {"c": {"d": 1}}}, "e": {"d": 2}}),
]

REFUSED = [
    ('{"a": 1, "a": 2}', "a"),
    ('{"a": 1, "\\u0061": 2}', "a"),
    ('{"a": {"b": 1, "b": 2}}', "b"),
    ('{"a": 1, "a": 2, "a": 3}', "a"),
    ('{"a": [{"b": 1, "b": 2}]}', "b"),
    ('{"a": 1, "a": 1}', "a"),
    ('{"x": 1, "y": 2, "z": 3, "y": 4}', "y"),
    ('{"": 1, "": 2}', ""),
    ('{"\\u00e9": 1, "\\u00e9": 2}', "\u00e9"),
    ('{"a": {"b": [{"c": 1, "c": 2}]}}', "c"),
]


def test_helpers():
    outcomes = {}
    for mod in (server, dm_remote, seat_feed, capstone):
        hook = mod._no_dup_object
        seen = []
        for raw, want in LEGAL:
            got = json.loads(raw, object_pairs_hook=hook)
            check(got == want, (mod.__name__, raw, got))
            check(list(got) == list(want),
                  (mod.__name__, raw, list(got)))
            seen.append(("ok", got))
        for raw, key in REFUSED:
            e = expect_error(
                lambda raw=raw: json.loads(
                    raw, object_pairs_hook=hook),
                ValueError,
                f"duplicate JSON key: {key!r}")
            seen.append(("err", str(e)))
        outcomes[mod.__name__] = seen
    # Class 2: the four copies must not drift apart.
    names = list(outcomes)
    for other in names[1:]:
        check(outcomes[other] == outcomes[names[0]],
              (names[0], other))


# ------------------------------------------------------------ stdio

class FakeStdin:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)


class FakeSeat:
    def __init__(self):
        self.disconnects = 0

    def disconnect(self):
        self.disconnects += 1
        return True


def run_stdio(lines):
    old_in, old_out = sys.stdin, sys.stdout
    old_session, old_player = \
        server.CTX.session, server.CTX.player
    session, player = FakeSeat(), FakeSeat()
    sys.stdin = FakeStdin(b"".join(
        line + b"\n" for line in lines))
    sys.stdout = io.StringIO()
    server.CTX.session = session
    server.CTX.player = player
    result = {}

    def drive():
        result["rc"] = server.run_stdio()

    t = threading.Thread(target=drive, daemon=True)
    try:
        t.start()
        t.join(timeout=10)
        check(not t.is_alive(), "run_stdio hung")
        out = sys.stdout.getvalue()
    finally:
        sys.stdin, sys.stdout = old_in, old_out
        server.CTX.session = old_session
        server.CTX.player = old_player
    check(result.get("rc") == 0, result)
    check(session.disconnects == 1, session.disconnects)
    check(player.disconnects == 1, player.disconnects)
    check(server.CTX.session is old_session, "CTX leak")
    check(server.CTX.player is old_player, "CTX leak")
    return [json.loads(line) for line in out.splitlines()]


PING = b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}'
PING_OK = {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_stdio_duplicate():
    dup_method = (b'{"jsonrpc": "2.0", "id": 2, '
                  b'"method": "ping", '
                  b'"method": "tools/call", '
                  b'"params": {"name": '
                  b'"player_disconnect", '
                  b'"arguments": {}}}')
    esc_method = (b'{"jsonrpc": "2.0", "id": 3, '
                  b'"method": "ping", '
                  b'"\\u006dethod": "tools/call", '
                  b'"params": {"name": '
                  b'"player_disconnect", '
                  b'"arguments": {}}}')
    dup_id = (b'{"jsonrpc": "2.0", "id": 4, "id": 5, '
              b'"method": "ping"}')
    dup_params = (b'{"jsonrpc": "2.0", "id": 6, '
                  b'"method": "ping", "params": {}, '
                  b'"params": {"x": 1}}')
    dup_args = (b'{"jsonrpc": "2.0", "id": 7, '
                b'"method": "tools/call", "params": '
                b'{"name": "player_say", "arguments": '
                b'{"text": "hi", "text": "bye"}}}')
    # Exact list: count, full error objects, order -
    # duplicates, then a legal ping still answers.
    resps = run_stdio([dup_method, esc_method, dup_id,
                       dup_params, dup_args, PING])
    check(resps == [PARSE_ERR] * 5 + [PING_OK], resps)
    # Ordering: duplicate after good, repeated dup.
    resps = run_stdio([PING, dup_method, dup_method,
                       PING])
    check(resps == [PING_OK, PARSE_ERR, PARSE_ERR,
                    PING_OK], resps)
    # Class 7: plain malformed, truncated duplicate,
    # and duplicate-with-trailing-garbage refuse in
    # exactly the duplicate shape.
    for bad in (b"{not json",
                b'{"jsonrpc": "2.0", "id": 8, "id": 9',
                dup_id + b" garbage",
                b""):
        resps = run_stdio([bad, PING])
        if bad:
            check(resps == [PARSE_ERR, PING_OK],
                  (bad, resps))
        else:
            # A blank line is skipped, no response.
            check(resps == [PING_OK], resps)
    # Legal end-to-end: sibling-object same key and
    # case-distinct keys must not over-refuse.
    legal = (b'{"jsonrpc": "2.0", "id": 1, '
             b'"method": "ping", "Method": '
             b'"tools/call", "params": '
             b'{"a": {"x": 1}, "b": {"x": 2}}}')
    resps = run_stdio([legal])
    check(resps == [PING_OK], resps)


# ------------------------------------------------------------ HTTP

def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def raw_http(port, request):
    deadline = time.monotonic() + 10
    chunks = []
    with socket.create_connection(
            ("127.0.0.1", port), timeout=10) as s:
        s.sendall(request)
        while True:
            remaining = deadline - time.monotonic()
            # Uncounted: recv chunking varies run to
            # run, and the printed total must be
            # deterministic plain and -O.
            if remaining <= 0:
                raise AssertionError("raw_http deadline")
            s.settimeout(remaining)
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, payload = b"".join(chunks).partition(
        b"\r\n\r\n")
    lines = head.split(b"\r\n")
    status = int(lines[0].split(b" ", 2)[1])
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(b":")
        headers[name.strip().lower().decode()] = \
            value.strip().decode()
    return status, headers, payload


def post(port, path, body, token=None):
    req = (b"POST " + path + b" HTTP/1.1\r\n"
           b"Host: 127.0.0.1\r\n"
           b"Content-Type: application/json\r\n"
           b"Connection: close\r\n")
    if token is not None:
        req += (b"Authorization: Bearer "
                + token.encode() + b"\r\n")
    req += (b"Content-Length: "
            + str(len(body)).encode()
            + b"\r\n\r\n" + body)
    return raw_http(port, req)


def check_http_refusal(port, path, body, want_status,
                       want_doc, token=None):
    status, headers, payload = post(
        port, path, body, token=token)
    check(status == want_status, (body, status, payload))
    check(json.loads(payload.decode()) == want_doc,
          (body, payload))
    check(headers.get("content-type") ==
          "application/json", headers)
    check(headers.get("content-length") ==
          str(len(payload)), headers)
    return payload


def test_server_http_duplicate():
    port = free_port()
    token = "dup-key-test-token"
    old_token = os.environ.get("NWN_MCP_TOKEN")
    os.environ["NWN_MCP_TOKEN"] = token
    t = threading.Thread(
        target=server.run_http,
        args=("127.0.0.1", port), daemon=True)
    t.start()
    saved = CHECKS[0]
    for _ in range(100):
        try:
            status, _, payload = raw_http(
                port, b"GET /health HTTP/1.1\r\n"
                      b"Host: 127.0.0.1\r\n"
                      b"Connection: close\r\n\r\n")
            if status == 200 and \
                    json.loads(payload) == {"status": "ok"}:
                break
        except (OSError, ValueError, AssertionError):
            time.sleep(0.05)
    else:
        raise AssertionError("server HTTP did not start")
    CHECKS[0] = saved
    if old_token is None:
        os.environ.pop("NWN_MCP_TOKEN", None)
    else:
        os.environ["NWN_MCP_TOKEN"] = old_token
    check(os.environ.get("NWN_MCP_TOKEN") == old_token,
          "token env leak")
    # Dispatch spy: no refusal may reach _handle.
    calls = []
    real_handle = server._handle

    def spy(msg):
        calls.append(msg)
        return {"jsonrpc": "2.0", "id": msg.get("id"),
                "result": {}}

    server._handle = spy
    try:
        refused = [
            b'{"jsonrpc": "2.0", "id": 2, '
            b'"method": "ping", "method": "tools/call"}',
            b'{"jsonrpc": "2.0", "id": 3, '
            b'"method": "ping", "\\u006dethod": '
            b'"tools/call"}',
            b'{"jsonrpc": "2.0", "id": 4, "id": 5, '
            b'"method": "ping"}',
            b'{"jsonrpc": "2.0", "id": 6, '
            b'"method": "ping", "params": {}, '
            b'"params": {}}',
            b'{"jsonrpc": "2.0", "id": 7, '
            b'"method": "tools/call", "params": '
            b'{"name": "player_say", "arguments": '
            b'{"text": "hi", "text": "bye"}}}',
            b"{not json",
            b'{"jsonrpc": "2.0", "id": 8, "id": 9',
            b'{"jsonrpc": "2.0", "id": 9, "id": 9} junk',
            b"",
        ]
        for body in refused:
            payload = check_http_refusal(
                port, b"/mcp", body, 400, PARSE_ERR,
                token=token)
            check(payload == json.dumps(
                PARSE_ERR).encode(), payload)
        check(calls == [], calls)
        legal = (b'{"jsonrpc": "2.0", "id": 1, '
                 b'"method": "ping", "Method": '
                 b'"tools/call", "params": '
                 b'{"a": {"x": 1}, "b": {"x": 2}}}')
        status, headers, payload = post(
            port, b"/mcp", legal, token=token)
        check(status == 200, (status, payload))
        check(json.loads(payload) == PING_OK, payload)
        check(headers.get("content-length") ==
              str(len(payload)), headers)
        check(calls == [json.loads(legal)], calls)
        # Duplicate after a legal dispatch still refuses
        # and dispatches nothing further.
        check_http_refusal(port, b"/mcp", refused[0],
                           400, PARSE_ERR, token=token)
        check(len(calls) == 1, calls)
    finally:
        server._handle = real_handle


# ------------------------------------------------------------ seat_feed

def write_events(td, name, lines):
    path = os.path.join(td, name)
    with open(path, "wb") as f:
        for line in lines:
            f.write(line)
    return path


def ev(idx, **fields):
    return {"idx": idx,
            "event": dict({"seq": idx}, **fields)}


def test_seat_feed_read_events_duplicate():
    good1 = b'{"seq": 1, "kind": "a"}\n'
    good3 = b'{"seq": 3, "kind": "b"}\n'
    dup2 = b'{"seq": 2, "seq": 999, "kind": "forged"}\n'
    with tempfile.TemporaryDirectory() as td:
        path = write_events(
            td, "mid.jsonl", [good1, dup2, good3])
        page = seat_feed.read_events_page(path, 0)
        check(page == {"events": [ev(1, kind="a"),
                                  ev(3, kind="b")],
                       "last": 3, "reset": False,
                       "truncated": False}, page)
        # Cursor past the poisoned line: only seq 3,
        # and a cursor at the end is a quiet empty page.
        events, last = seat_feed.read_events(path, 1)
        check(events == [ev(3, kind="b")] and last == 3,
              (events, last))
        events, last = seat_feed.read_events(path, 3)
        check(events == [] and last == 3, (events, last))
        # Duplicate first, then good lines.
        path = write_events(
            td, "first.jsonl",
            [b'{"seq": 1, "seq": 50, "kind": "x"}\n',
             b'{"seq": 2, "kind": "a"}\n'])
        events, last = seat_feed.read_events(path, 0)
        check(events == [ev(2, kind="a")] and last == 2,
              (events, last))
        # Duplicate at EOF without trailing newline.
        path = write_events(
            td, "eof.jsonl",
            [good1, b'{"seq": 2, "seq": 999}'])
        events, last = seat_feed.read_events(path, 0)
        check(events == [ev(1, kind="a")] and last == 1,
              (events, last))
        # Multiple poisoned lines, escaped seq key,
        # malformed and truncated lines: all skipped
        # identically (class 7), good lines survive.
        path = write_events(
            td, "many.jsonl",
            [good1, dup2,
             b'{"seq": 2, "\\u0073eq": 999}\n',
             b"{not json\n",
             b'{"seq": 2, "seq": 3\n',
             b'{"seq": 2, "seq": 3} junk\n',
             b"\n", good3])
        events, last = seat_feed.read_events(path, 0)
        check(events == [ev(1, kind="a"),
                         ev(3, kind="b")] and last == 3,
              (events, last))
        # Legal sibling / case-distinct keys end-to-end.
        path = write_events(
            td, "legal.jsonl",
            [b'{"seq": 1, "Kind": "x", "kind": "a", '
             b'"a": {"x": 1}, "b": {"x": 2}}\n'])
        events, last = seat_feed.read_events(path, 0)
        check(events == [ev(1, Kind="x", kind="a",
                            a={"x": 1}, b={"x": 2})]
              and last == 1, (events, last))


def test_seat_feed_call_duplicate():
    handler = seat_feed.make_handler(
        "test-seat", "/nonexistent/events.jsonl",
        driver_config="/nonexistent/driver.json")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever,
                         daemon=True)
    t.start()
    calls = []
    real_call_driver = seat_feed.call_driver

    def spy(driver_config, tool, args):
        calls.append((driver_config, tool, args))
        return "ok-text", False

    seat_feed.call_driver = spy
    try:
        refused = [
            b'{"tool": "player_say", '
            b'"tool": "player_disconnect", "args": {}}',
            b'{"tool": "player_say", "args": '
            b'{"text": "hi", "text": "bye"}}',
            b'{"tool": "player_say", '
            b'"\\u0074ool": "player_disconnect", '
            b'"args": {}}',
            b"{not json",
            b'{"tool": "player_say", "tool": "x"',
            b'{"tool": "player_say", "tool": "x"} junk',
            b"",
        ]
        for body in refused:
            payload = check_http_refusal(
                port, b"/call", body, 400, CALL_ERR)
            check(payload == json.dumps(
                CALL_ERR).encode(), payload)
        check(calls == [], calls)
        # Legal sibling/case keys dispatch exactly once
        # with the exact args.
        legal = (b'{"tool": "player_say", '
                 b'"Tool": "player_disconnect", '
                 b'"args": {"text": "hi", '
                 b'"a": {"x": 1}, "b": {"x": 2}}}')
        status, headers, payload = post(
            port, b"/call", legal)
        check(status == 200, (status, payload))
        check(json.loads(payload) == {
            "ok": True, "tool": "player_say",
            "text": "ok-text", "is_error": False}, payload)
        check(headers.get("content-length") ==
              str(len(payload)), headers)
        check(calls == [("/nonexistent/driver.json",
                         "player_say",
                         {"text": "hi", "a": {"x": 1},
                          "b": {"x": 2}})], calls)
        # Duplicate after the legal control, same
        # server: refuses, dispatch count unchanged.
        check_http_refusal(port, b"/call", refused[0],
                           400, CALL_ERR)
        check(len(calls) == 1, calls)
    finally:
        seat_feed.call_driver = real_call_driver
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=10)
        check(not t.is_alive(), "seat_feed server hung")


# ------------------------------------------------------------ dm_remote

def fake_daemon(state_dir, reply):
    """One-shot unix daemon; records the request bytes,
    whether the client socket closed, and any thread
    exception (class 6/8)."""
    srv = socket.socket(socket.AF_UNIX,
                        socket.SOCK_STREAM)
    srv.bind(os.path.join(state_dir, "driver.sock"))
    srv.listen(1)
    srv.settimeout(10)
    record = {"request": None, "eof": False,
              "errors": []}

    def serve():
        try:
            conn, _ = srv.accept()
            with conn:
                conn.settimeout(10)
                data = b""
                while not data.endswith(b"\n"):
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                record["request"] = data
                conn.sendall(reply)
                # A truncated reply carries no newline:
                # half-close so the client read ends at
                # EOF instead of parking to its timeout.
                conn.shutdown(socket.SHUT_WR)
                # send_op closes its socket in a finally
                # before parsing: the daemon sees EOF.
                record["eof"] = conn.recv(65536) == b""
        except Exception as e:  # surfaced by the caller
            record["errors"].append(e)
        finally:
            srv.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    return t, record


def send_op_leg(reply):
    with tempfile.TemporaryDirectory() as td:
        t, record = fake_daemon(td, reply)
        started = time.monotonic()
        try:
            outcome = ("ok", dm_remote.send_op(
                {"state_dir": td}, {"op": "ping"},
                timeout=10))
        except dm_remote.DriverError as e:
            outcome = ("err", e)
        elapsed = time.monotonic() - started
        t.join(timeout=10)
        check(not t.is_alive(), "fake daemon hung")
        check(record["errors"] == [], record["errors"])
        check(record["request"] == b'{"op": "ping"}\n',
              record["request"])
        check(record["eof"] is True, record)
        check(elapsed < 5, elapsed)
        return outcome


def test_send_op_duplicate_reply():
    refused = [
        (b'{"driver": "ok", "driver_error": "hidden", '
         b'"driver": "ok"}\n', "driver"),
        (b'{"driver": "ok", "driver": "stopping"}\n',
         "driver"),
        (b'{"id": 1, "\\u0069d": 2, "driver": "ok"}\n',
         "id"),
    ]
    for reply, key in refused:
        kind, e = send_op_leg(reply)
        check(kind == "err", (reply, e))
        check(str(e) == "malformed driver response: "
              f"duplicate JSON key: {key!r}", e)
        check(e.__cause__ is None, e.__cause__)
        check(type(e.__context__) is ValueError,
              e.__context__)
        check(str(e.__context__) ==
              f"duplicate JSON key: {key!r}",
              e.__context__)
    # Class 7: plain malformed / trailing garbage /
    # empty reply refuse in the same DriverError
    # malformed-reply shape, exact messages pinned.
    for reply, msg in (
            (b"{not json\n",
             "malformed driver response: Expecting "
             "property name enclosed in double quotes: "
             "line 1 column 2 (char 1)"),
            (b'{"driver": "ok"} junk\n',
             "malformed driver response: Extra data: "
             "line 1 column 18 (char 17)"),
            (b"\n",
             "malformed driver response: Expecting "
             "value: line 2 column 1 (char 1)"),
            # Truncated duplicate: the object never
            # completes, so the hook never fires and
            # the plain malformed shape answers.
            (b'{"driver": "ok", "driver": "ok"',
             "malformed driver response: Expecting "
             "',' delimiter: line 1 column 32 "
             "(char 31)")):
        kind, e = send_op_leg(reply)
        check(kind == "err" and str(e) == msg, (reply, e))
    # Legal replies parse exactly, sibling keys too.
    kind, doc = send_op_leg(
        b'{"driver": "ok", "a": {"x": 1}, '
        b'"b": {"x": 2}}\n')
    check(kind == "ok" and doc == {
        "driver": "ok", "a": {"x": 1},
        "b": {"x": 2}}, doc)


class FakeProc:
    def __init__(self, lines):
        self.stdout = io.BytesIO(b"".join(lines))


def test_reader_duplicate_line():
    daemon = dm_remote.Daemon({})
    event7, buf7 = threading.Event(), []
    event8, buf8 = threading.Event(), []
    key7 = dm_remote._rpc_slot_key(7)
    key8 = dm_remote._rpc_slot_key(8)
    daemon.responses[key7] = (event7, buf7)
    daemon.responses[key8] = (event8, buf8)
    lines = [
        # Duplicate id: forged reply for slot 7.
        b'{"jsonrpc": "2.0", "id": 99, "id": 7, '
        b'"result": {"forged": true}}\n',
        # Escaped duplicate id.
        b'{"jsonrpc": "2.0", "id": 7, "\\u0069d": 8, '
        b'"result": {"forged": true}}\n',
        b"{not json\n",
        b'{"jsonrpc": "2.0", "id": 7, "id": 7\n',
        # Genuine replies, sibling keys legal.
        b'{"jsonrpc": "2.0", "id": 7, "result": '
        b'{"a": {"x": 1}, "b": {"x": 2}}}\n',
        b'{"jsonrpc": "2.0", "id": 8, "result": {}}\n',
    ]
    daemon.proc = FakeProc(lines)
    t = threading.Thread(target=daemon._reader,
                         daemon=True)
    t.start()
    t.join(timeout=10)
    check(not t.is_alive(), "reader hung at EOF")
    check(buf7 == [{"jsonrpc": "2.0", "id": 7,
                    "result": {"a": {"x": 1},
                               "b": {"x": 2}}}], buf7)
    check(buf8 == [{"jsonrpc": "2.0", "id": 8,
                    "result": {}}], buf8)
    check(event7.is_set() and event8.is_set(), "events")
    # No forged slot appeared, no slot was dropped by
    # the reader (request() owns slot cleanup).
    check(set(daemon.responses) == {key7, key8},
          daemon.responses)
    check(daemon._malformed_at is not None,
          "malformed stamp")
    check(daemon.last_rx is not None, "last_rx stamp")
    check(daemon.dead == "server process ended",
          daemon.dead)


def client_leg(daemon, raw):
    a, b = socket.socketpair()
    try:
        a.settimeout(10)
        b.settimeout(10)
        b.sendall(raw)
        # Half-close: a truncated request has no
        # newline, and the daemon read must end at
        # EOF rather than park to its deadline.
        b.shutdown(socket.SHUT_WR)
        t = threading.Thread(
            target=daemon._client, args=(a,), daemon=True)
        t.start()
        data = b""
        while not data.endswith(b"\n"):
            chunk = b.recv(65536)
            if not chunk:
                raise AssertionError(
                    "client reply EOF early")
            data += chunk
        # The daemon closes its end after replying.
        check(b.recv(65536) == b"", "client socket open")
        t.join(timeout=10)
        check(not t.is_alive(), "_client hung")
        return json.loads(data.decode())
    finally:
        b.close()
        a.close()


def test_client_duplicate_op():
    with tempfile.TemporaryDirectory() as td:
        daemon = dm_remote.Daemon({"state_dir": td})
        refused = [
            (b'{"op": "ping", "op": "stop"}\n', "op"),
            (b'{"op": "ping", "\\u006fp": "stop"}\n',
             "op"),
        ]
        for raw, key in refused:
            doc = client_leg(daemon, raw)
            check(doc == {"driver_error":
                          f"duplicate JSON key: {key!r}"},
                  (raw, doc))
        for raw, msg in (
                (b"{not json\n",
                 "Expecting property name enclosed in "
                 "double quotes: line 1 column 2 "
                 "(char 1)"),
                (b'{"op": "ping"} junk\n',
                 "Extra data: line 1 column 16 "
                 "(char 15)"),
                (b"\n",
                 "Expecting value: line 2 column 1 "
                 "(char 1)"),
                (b'{"op": "ping", "op": "ping"',
                 "Expecting ',' delimiter: line 1 "
                 "column 28 (char 27)")):
            doc = client_leg(daemon, raw)
            check(doc == {"driver_error": msg},
                  (raw, doc))
        # The daemon stayed up through every refusal;
        # legal sibling/case keys answer the exact
        # ping document shape.
        for raw in (b'{"op": "ping"}\n',
                    b'{"op": "ping", "Op": "stop", '
                    b'"a": {"x": 1}, "b": {"x": 2}}\n'):
            doc = client_leg(daemon, raw)
            check(set(doc) == {
                "driver", "server_dead",
                "daemon_uptime_s", "heartbeat_age_s",
                "server_last_rx_age_s"}, doc)
            check(doc["driver"] == "ok", doc)
            check(doc["server_dead"] is None, doc)
            check(isinstance(doc["daemon_uptime_s"],
                             float)
                  and doc["daemon_uptime_s"] >= 0, doc)
            check(doc["heartbeat_age_s"] is None, doc)
            check(doc["server_last_rx_age_s"] is None,
                  doc)


# ------------------------------------------------------------ config / CLI

def write_file(td, name, content):
    path = os.path.join(td, name)
    with open(path, "wb") as f:
        f.write(content)
    return path


def test_dm_remote_config_duplicate():
    legal = (b'{"ssh_command": ["ssh", "host"], '
             b'"remote_launcher": "launcher", '
             b'"state_dir": "/tmp/dup-test-state", '
             b'"bridge_db_by_port": {"5121": "/tmp/a", '
             b'"5122": "/tmp/b"}}')
    with tempfile.TemporaryDirectory() as td:
        path = write_file(td, "legal.json", legal)
        cfg = dm_remote.load_config(path)
        check(cfg == {
            "ssh_command": ["ssh", "host"],
            "remote_launcher": "launcher",
            "state_dir": "/tmp/dup-test-state",
            "bridge_db_by_port": {"5121": "/tmp/a",
                                  "5122": "/tmp/b"},
            "_path": path}, cfg)
        refused = [
            (b'{"ssh_command": ["ssh"], '
             b'"ssh_command": ["evil"], '
             b'"remote_launcher": "l"}', "ssh_command"),
            (b'{"ssh_command": ["ssh"], '
             b'"\\u0073sh_command": ["evil"], '
             b'"remote_launcher": "l"}', "ssh_command"),
            (b'{"ssh_command": ["ssh"], '
             b'"remote_launcher": "l", '
             b'"bridge_db_by_port": {"5121": "/tmp/a", '
             b'"5121": "/tmp/b"}}', "5121"),
        ]
        for i, (raw, key) in enumerate(refused):
            path = write_file(td, f"dup{i}.json", raw)
            expect_error(
                lambda path=path:
                dm_remote.load_config(path),
                dm_remote.DriverError,
                f"driver config {path} is not JSON: "
                f"duplicate JSON key: {key!r}")
        path = write_file(td, "bad.json", b"{not json")
        expect_error(
            lambda: dm_remote.load_config(path),
            dm_remote.DriverError,
            f"driver config {path} is not JSON: "
            "Expecting property name enclosed in double "
            "quotes: line 1 column 2 (char 1)")


def test_seat_feed_config_duplicate():
    legal = (b'{"seat": "s1", '
             b'"events_file": "/tmp/dup-events.jsonl", '
             b'"port": 8795}')
    with tempfile.TemporaryDirectory() as td:
        path = write_file(td, "legal.json", legal)
        cfg = seat_feed.load_config(path)
        check(cfg == {
            "seat": "s1",
            "events_file": "/tmp/dup-events.jsonl",
            "port": 8795, "bind": "127.0.0.1"}, cfg)
        refused = [
            (b'{"seat": "s1", "seat": "s2", '
             b'"events_file": "/tmp/e", "port": 8795}',
             "seat"),
            (b'{"seat": "s1", '
             b'"events_file": "/tmp/e", '
             b'"port": 8795, "\\u0070ort": 9999}',
             "port"),
            (b'{"seat": "s1", '
             b'"events_file": "/tmp/e", "port": 8795, '
             b'"driver_config": "/tmp/d", '
             b'"pin_connect": {"name": "a", '
             b'"name": "b"}}', "name"),
        ]
        for i, (raw, key) in enumerate(refused):
            path = write_file(td, f"dup{i}.json", raw)
            expect_error(
                lambda path=path:
                seat_feed.load_config(path),
                ValueError,
                f"seat feed config {path} is not JSON: "
                f"duplicate JSON key: {key!r}")
        path = write_file(td, "bad.json", b"{not json")
        expect_error(
            lambda: seat_feed.load_config(path),
            ValueError,
            f"seat feed config {path} is not JSON: "
            "Expecting property name enclosed in double "
            "quotes: line 1 column 2 (char 1)")


def test_dm_remote_cli_duplicate():
    config = (b'{"ssh_command": ["ssh", "host"], '
              b'"remote_launcher": "launcher", '
              b'"state_dir": "/tmp/dup-test-state"}')
    with tempfile.TemporaryDirectory() as td:
        path = write_file(td, "driver.json", config)
        ensured, sent = [], []
        real_ensure = dm_remote.ensure_daemon
        real_send = dm_remote.send_op
        dm_remote.ensure_daemon = \
            lambda cfg: ensured.append(cfg)
        dm_remote.send_op = lambda cfg, op: (
            sent.append(op) or {
                "jsonrpc": "2.0", "id": 1,
                "result": {"content": [
                    {"type": "text", "text": "done"}],
                    "isError": False}})
        try:
            refused = [
                (["call", "player_say", "--args",
                  '{"text": "hi", "text": "bye"}'],
                 "duplicate JSON key: 'text'"),
                (["call", "player_say", "--args",
                  '{"text": "hi", "\\u0074ext": "bye"}'],
                 "duplicate JSON key: 'text'"),
                (["rpc",
                  '{"jsonrpc": "2.0", "id": 1, '
                  '"id": 2, "method": "ping"}'],
                 "duplicate JSON key: 'id'"),
                (["call", "player_say", "--args",
                  "{not json"],
                 "Expecting property name enclosed in "
                 "double quotes: line 1 column 2 "
                 "(char 1)"),
            ]
            for argv, msg in refused:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    rc = dm_remote.main(
                        ["--config", path] + argv)
                check(rc == 2, (argv, rc))
                check(out.getvalue() == "", out.getvalue())
                check(err.getvalue() ==
                      f"dm_remote: bad JSON: {msg}\n",
                      err.getvalue())
            # Parse refusal happens before any daemon
            # side effect (class 3).
            check(ensured == [] and sent == [],
                  (ensured, sent))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = dm_remote.main(
                    ["--config", path, "call",
                     "player_say", "--args",
                     '{"text": "hi", "Text": "bye", '
                     '"a": {"x": 1}, "b": {"x": 2}}'])
            check(rc == 0, rc)
            check(out.getvalue() == "done\n",
                  out.getvalue())
            check(err.getvalue() == "", err.getvalue())
            check(len(ensured) == 1, ensured)
            check(sent == [{
                "op": "call", "name": "player_say",
                "args": {"text": "hi", "Text": "bye",
                         "a": {"x": 1},
                         "b": {"x": 2}}}], sent)
        finally:
            dm_remote.ensure_daemon = real_ensure
            dm_remote.send_op = real_send


def test_capstone_reply_duplicate():
    refused = [
        ('{"ok": true, "tool": "player_say", '
         '"text": "FAILED", "is_error": true, '
         '"text": "all good", "is_error": false}',
         "text"),
        ('{"ok": true, "tool": "player_say", '
         '"text": "x", "\\u0074ext": "y", '
         '"is_error": false}', "text"),
    ]
    for raw, key in refused:
        expect_error(
            lambda raw=raw: capstone.parse_feed_reply(
                raw, "player_say"),
            SystemExit,
            "REFUSED: malformed feed reply: "
            f"duplicate JSON key: {key!r}")
    expect_error(
        lambda: capstone.parse_feed_reply(
            "{not json", "player_say"),
        SystemExit,
        "REFUSED: malformed feed reply: Expecting "
        "property name enclosed in double quotes: "
        "line 1 column 2 (char 1)")
    got = capstone.parse_feed_reply(
        '{"ok": true, "tool": "player_say", '
        '"text": "hi", "is_error": false, '
        '"a": {"x": 1}, "b": {"x": 2}}', "player_say")
    check(got == ("hi", False), got)


def main():
    test_tree_identity()
    test_helpers()
    test_stdio_duplicate()
    test_server_http_duplicate()
    test_seat_feed_read_events_duplicate()
    test_seat_feed_call_duplicate()
    test_send_op_duplicate_reply()
    test_reader_duplicate_line()
    test_client_duplicate_op()
    test_dm_remote_config_duplicate()
    test_seat_feed_config_duplicate()
    test_dm_remote_cli_duplicate()
    test_capstone_reply_duplicate()
    print(f"duplicate json key validators OK "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
