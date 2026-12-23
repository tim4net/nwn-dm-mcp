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

Audit #592 hardening: counted check() verdict that
survives -O with the identical count plain and -O;
array/object/mixed/envelope-embedded nested forms
plus a legal-depth success leg and an empirically
located array-depth boundary (deepest parsing depth
and the next depth, which must raise RecursionError)
at the stdio, main-HTTP, seat_feed read_events,
seat_feed /events + /health + /call, dm_remote
send_op and dm_remote reader sites; exact response,
event, cursor, error-body, header, request-byte,
slot-table and malformed-stamp pins; paired plain-
malformed legs proving refusal-shape equivalence,
plus truncated-nesting, trailing-garbage, empty and
valid-scalar/array neighbours; ordering variants
(nested first/middle/last, repeated, nested-then-EOF,
control-after-refusal on the same server); disconnect
counts, joined fake-daemon threads with their request
bytes bound to the reply, total-deadline raw calls,
and per-leg thread timeouts for the in-process legs.

Residuals pinned, not endorsed: the exact recursion
boundary is interpreter/stack dependent, so it is
located per run and only its existence, adjacency and
site behaviour either side are pinned, never a number;
run_http exposes no shutdown handle, so the main-HTTP
leg runs it on a daemon thread on a free loopback port
and the process exit reaps it; the dm_remote reader
marks the daemon dead at EOF even after clean replies
and sets every slot event, pinned as-is; send_op
embeds the interpreter error text in its DriverError,
so the prefix and the chained context type are pinned
rather than the full platform wording.

Run: python3 tests/test_json_nesting_recursion.py
(plain and -O must report the identical check count)
"""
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
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def nested_array(depth):
    return ("[" * depth + "]" * depth).encode()


def nested_object(depth):
    return ('{"a":' * depth + "1"
            + "}" * depth).encode()


def nested_mixed(depth):
    return ('[{"a":' * depth + "1"
            + "}]" * depth).encode()


NESTED = nested_array(100000)
NESTED_OBJ = nested_object(50000)
NESTED_MIXED = nested_mixed(25000)
NESTED_ENVELOPE = (
    b'{"jsonrpc":"2.0","id":9,"method":"ping",'
    b'"params":{"x":' + nested_array(50000) + b"}}")
LEGAL = nested_array(100)
PARSE_ERROR = {"jsonrpc": "2.0", "id": None,
               "error": {"code": -32700,
                         "message": "parse error"}}
INVALID_REQUEST = {
    "jsonrpc": "2.0", "id": None,
    "error": {"code": -32600,
              "message": "invalid request: "
                         "message must be an object"}}
PING = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
PING_OK = {"jsonrpc": "2.0", "id": 1, "result": {}}
CALL_REFUSAL = {
    "ok": False,
    "error": 'body must be JSON '
             '{"tool": str, "args": object}'}


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote")
seat_feed = load("seat_feed")


def run_timed(fn, label, timeout=20):
    box = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as e:  # surfaced below
            box["error"] = e

    t = threading.Thread(target=target, daemon=True)
    started = time.monotonic()
    t.start()
    t.join(timeout)
    check(not t.is_alive(), label + ": leg timed out")
    check(time.monotonic() - started < timeout,
          label + ": leg exceeded its deadline")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def parse_error_type(payload):
    try:
        json.loads(payload)
    except BaseException as e:
        return type(e)
    return None


def array_boundary():
    lo, hi = 100, 100000
    check(parse_error_type(nested_array(lo)) is None,
          "boundary low seed parses")
    check(parse_error_type(nested_array(hi))
          is RecursionError,
          "boundary high seed raises RecursionError")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if parse_error_type(nested_array(mid)) is None:
            lo = mid
        else:
            hi = mid
    return lo, hi


BOUNDARY = None


def test_payload_shapes_and_caps():
    global BOUNDARY
    check(os.path.isfile(os.path.join(
        ROOT, "tools", "seat_feed.py")),
        "tree identity: seat_feed beside tests")
    check(os.path.isfile(os.path.join(
        ROOT, "tools", "dm_remote.py")),
        "tree identity: dm_remote beside tests")
    check(server.MAX_STDIO_LINE_BYTES == 1048576,
          "stdio cap pinned")
    check(server.MAX_HTTP_BODY_BYTES == 1048576,
          "http cap pinned")
    check(seat_feed.MAX_EVENT_LINE_BYTES == 1048576,
          "event line cap pinned")
    check(seat_feed.MAX_CALL_BODY_BYTES == 1048576,
          "call body cap pinned")
    check(dm_remote.MAX_REQUEST_LINE_BYTES == 1048576,
          "request line cap pinned")
    check(dm_remote.MAX_REPLY_LINE_BYTES == 16777216,
          "reply line cap pinned")
    for label, payload in (
            ("array", NESTED), ("object", NESTED_OBJ),
            ("mixed", NESTED_MIXED),
            ("envelope", NESTED_ENVELOPE)):
        check(len(payload) < 1048576,
              label + " payload inside every 1 MiB cap")
        check(parse_error_type(payload) is RecursionError,
              label + " raises RecursionError")
        check(not issubclass(RecursionError, ValueError),
              label + " RecursionError is not ValueError")
    check(len(NESTED) == 200000, "array payload size")
    # Legal depth parses and is not over-refused.
    value = json.loads(LEGAL)
    depth = 0
    while isinstance(value, list) and value:
        depth += 1
        value = value[0]
    check(depth == 99, "legal array depth walked")
    check(value == [], "legal array innermost empty")
    check(isinstance(json.loads(nested_object(100)), dict),
          "legal object depth parses")
    check(isinstance(json.loads(nested_mixed(100)), list),
          "legal mixed depth parses")
    # Malformed family: shallow truncated nesting is
    # ValueError, but deep truncated nesting recurses
    # before EOF is reached; trailing garbage after
    # nesting still recurses first, empty is ValueError,
    # scalar/array are valid JSON.
    check(parse_error_type(b"[" * 100)
          is json.JSONDecodeError,
          "shallow truncated nesting is JSONDecodeError")
    check(parse_error_type(b"[" * 100000)
          is RecursionError,
          "deep truncated nesting is RecursionError")
    check(parse_error_type(NESTED + b"x")
          is RecursionError,
          "nested plus trailing garbage recurses")
    check(parse_error_type(b"") is json.JSONDecodeError,
          "empty body is JSONDecodeError")
    check(json.loads(b"42") == 42, "valid scalar parses")
    check(json.loads(b"[]") == [], "valid array parses")
    lo, hi = array_boundary()
    BOUNDARY = (lo, hi)
    check(hi == lo + 1, "boundary depths adjacent")
    check(100 < lo < 100000, "boundary inside seeds")
    check(parse_error_type(nested_array(lo)) is None,
          "deepest legal array parses")
    check(parse_error_type(nested_array(hi))
          is RecursionError,
          "next array depth raises RecursionError")


class FakeStdin:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)


class FakeSeat:
    def __init__(self):
        self.disconnects = 0

    def disconnect(self):
        self.disconnects += 1
        return True


def run_stdio_lines(lines, label):
    old_in, old_out = sys.stdin, sys.stdout
    old_session, old_player = \
        server.CTX.session, server.CTX.player
    session, player = FakeSeat(), FakeSeat()
    sys.stdin = FakeStdin(b"".join(
        line + b"\n" for line in lines))
    sys.stdout = io.StringIO()
    server.CTX.session = session
    server.CTX.player = player
    try:
        rc = run_timed(server.run_stdio, label)
        out = sys.stdout.getvalue()
    finally:
        sys.stdin, sys.stdout = old_in, old_out
        server.CTX.session = old_session
        server.CTX.player = old_player
    check(rc == 0, label + ": stdio rc")
    check(session.disconnects == 1,
          label + ": session disconnect once")
    check(player.disconnects == 1,
          label + ": player disconnect once")
    resps = [json.loads(line)
             for line in out.splitlines()]
    return resps


def test_stdio_nested():
    lo, hi = BOUNDARY
    legal_ping = (
        b'{"jsonrpc":"2.0","id":5,"method":"ping",'
        b'"params":{"x":' + LEGAL + b"}}")
    cases = [
        ("array then ping", [NESTED, PING],
         [PARSE_ERROR, PING_OK]),
        ("object then ping", [NESTED_OBJ, PING],
         [PARSE_ERROR, PING_OK]),
        ("mixed then ping", [NESTED_MIXED, PING],
         [PARSE_ERROR, PING_OK]),
        ("envelope then ping", [NESTED_ENVELOPE, PING],
         [PARSE_ERROR, PING_OK]),
        ("malformed then ping", [b"{bad", PING],
         [PARSE_ERROR, PING_OK]),
        ("truncated then ping", [b"[" * 100000, PING],
         [PARSE_ERROR, PING_OK]),
        ("trailing garbage then ping", [NESTED + b"x", PING],
         [PARSE_ERROR, PING_OK]),
        ("ping nested ping", [PING, NESTED, PING],
         [PING_OK, PARSE_ERROR, PING_OK]),
        ("repeated nested", [NESTED, NESTED_OBJ, PING],
         [PARSE_ERROR, PARSE_ERROR, PING_OK]),
        ("nested then EOF", [NESTED], [PARSE_ERROR]),
        ("empty line skipped", [b"", PING], [PING_OK]),
        ("scalar", [b"42"], [INVALID_REQUEST]),
        ("valid array", [b"[]"], [INVALID_REQUEST]),
        ("legal deep ping", [legal_ping],
         [{"jsonrpc": "2.0", "id": 5, "result": {}}]),
        ("boundary legal array", [nested_array(lo)],
         [INVALID_REQUEST]),
        ("boundary nested array", [nested_array(hi), PING],
         [PARSE_ERROR, PING_OK]),
    ]
    for label, lines, expected in cases:
        resps = run_stdio_lines(lines, "stdio " + label)
        check(resps == expected,
              "stdio %s exact responses: %r" % (label, resps))
        check(len(resps) == len(expected),
              "stdio " + label + " response count")
    # Malformed equivalence, stated directly.
    nested = run_stdio_lines([NESTED], "stdio equiv nested")
    malformed = run_stdio_lines([b"{bad"],
                                "stdio equiv malformed")
    check(nested == malformed == [PARSE_ERROR],
          "stdio nested shape equals malformed shape")


def raw_http(port, method, path, body=b"", headers=()):
    req = (method + b" " + path + b" HTTP/1.1\r\n"
           b"Host: 127.0.0.1\r\n"
           b"Connection: close\r\n")
    for name, value in headers:
        req += name + b": " + value + b"\r\n"
    if method == b"POST":
        req += (b"Content-Type: application/json\r\n"
                b"Content-Length: "
                + str(len(body)).encode() + b"\r\n")
    req += b"\r\n" + body
    started = time.monotonic()
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.settimeout(10)
        s.sendall(req)
        chunks = []
        while True:
            if time.monotonic() - started >= 10:
                raise AssertionError(
                    "raw call total deadline")
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, payload = b"".join(chunks).partition(
        b"\r\n\r\n")
    lines = head.split(b"\r\n")
    status = int(lines[0].split(b" ", 2)[1])
    hdrs = {}
    for line in lines[1:]:
        name, _, value = line.partition(b":")
        hdrs[name.strip().lower().decode()] = \
            value.strip().decode()
    check(hdrs.get("content-type") == "application/json",
          "raw call content type: %r" % hdrs)
    check(hdrs.get("content-length") == str(len(payload)),
          "raw call content length: %r" % hdrs)
    return status, hdrs, json.loads(payload.decode())


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_main_http_nested():
    port = free_port()
    old = os.environ.get("NWN_MCP_TOKEN")
    os.environ["NWN_MCP_TOKEN"] = "nesting-test-token"
    thread = threading.Thread(
        target=server.run_http,
        args=("127.0.0.1", port), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while True:
            try:
                code, _, doc = raw_http(
                    port, b"GET", b"/health")
                if code == 200:
                    break
            except OSError:
                check(time.monotonic() < deadline,
                      "main http did not start")
                time.sleep(0.05)
        check(doc == {"status": "ok"},
              "main http health exact: %r" % doc)
        auth = [(b"Authorization",
                 b"Bearer nesting-test-token")]
        for label, body in (
                ("array", NESTED), ("object", NESTED_OBJ),
                ("mixed", NESTED_MIXED),
                ("envelope", NESTED_ENVELOPE),
                ("malformed", b"{bad"),
                ("truncated", b"[" * 100000),
                ("empty", b"")):
            code, _, doc = raw_http(
                port, b"POST", b"/mcp", body, auth)
            check(code == 400,
                  "main http %s status %r" % (label, code))
            check(doc == PARSE_ERROR,
                  "main http %s exact doc %r" % (label, doc))
        # Server survived every refusal; legal ping answers.
        code, _, doc = raw_http(
            port, b"POST", b"/mcp", PING, auth)
        check(code == 200, "main http ping after nested")
        check(doc == PING_OK,
              "main http ping exact: %r" % doc)
        legal_ping = (
            b'{"jsonrpc":"2.0","id":5,"method":"ping",'
            b'"params":{"x":' + LEGAL + b"}}")
        code, _, doc = raw_http(
            port, b"POST", b"/mcp", legal_ping, auth)
        check(code == 200, "main http legal deep status")
        check(doc == {"jsonrpc": "2.0", "id": 5,
                      "result": {}},
              "main http legal deep exact: %r" % doc)
    finally:
        if old is None:
            os.environ.pop("NWN_MCP_TOKEN", None)
        else:
            os.environ["NWN_MCP_TOKEN"] = old


EV1 = {"seq": 1, "kind": "a"}
EV2 = {"seq": 2, "kind": "b"}
EVENTS = [{"idx": 1, "event": EV1},
          {"idx": 2, "event": EV2}]


def read_events_case(lines, label, trailing_newline=True):
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "events.jsonl")
        data = b"\n".join(lines)
        if trailing_newline and lines:
            data += b"\n"
        with open(path, "wb") as f:
            f.write(data)
        seat_feed._tail_cache.clear()
        return run_timed(
            lambda: seat_feed.read_events_page(path, 0),
            label)


def test_seat_feed_read_events_nested():
    ev1 = json.dumps(EV1).encode()
    ev2 = json.dumps(EV2).encode()
    cases = [
        ("nested middle", [ev1, NESTED, ev2], True),
        ("object middle", [ev1, NESTED_OBJ, ev2], True),
        ("mixed middle", [ev1, NESTED_MIXED, ev2], True),
        ("nested first", [NESTED, ev1, ev2], True),
        ("multiple poisoned",
         [ev1, NESTED, NESTED_OBJ, ev2], True),
        ("malformed middle", [ev1, b"{bad", ev2], True),
        ("truncated middle",
         [ev1, b"[" * 100000, ev2], True),
        ("scalar middle", [ev1, b"42", ev2], True),
        ("nested at EOF no newline",
         [ev1, ev2, NESTED], False),
    ]
    for label, lines, trailing in cases:
        page = read_events_case(lines, "read_events " + label,
                                trailing)
        check(page == {"events": EVENTS, "last": 2,
                       "reset": False, "truncated": False},
              "read_events %s exact page: %r"
              % (label, page))
    # Cursor positions past the poisoned line.
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "events.jsonl")
        with open(path, "wb") as f:
            f.write(ev1 + b"\n" + NESTED + b"\n"
                    + ev2 + b"\n")
        seat_feed._tail_cache.clear()
        page = seat_feed.read_events_page(path, 1)
        check(page == {"events": [EVENTS[1]], "last": 2,
                       "reset": False, "truncated": False},
              "read_events cursor 1 exact: %r" % page)
        page = seat_feed.read_events_page(path, 2)
        check(page == {"events": [], "last": 2,
                       "reset": False, "truncated": False},
              "read_events cursor 2 exact: %r" % page)
        page = seat_feed.read_events_page(path, 99)
        check(page == {"events": [], "last": 2,
                       "reset": True, "truncated": False},
              "read_events cursor 99 exact: %r" % page)
        check(seat_feed.read_last_seq(path) == 2,
              "read_last_seq past poisoned line")
        # Legal deep event field is served, not skipped.
        deep = (b'{"seq":3,"kind":"deep","x":'
                + LEGAL + b"}")
        with open(path, "ab") as f:
            f.write(deep + b"\n")
        page = seat_feed.read_events_page(path, 2)
        check(page["last"] == 3, "legal deep event last")
        check(len(page["events"]) == 1,
              "legal deep event count")
        check(page["events"][0]["idx"] == 3,
              "legal deep event idx")
        check(page["events"][0]["event"]["kind"] == "deep",
              "legal deep event kind")
        check(page["reset"] is False
              and page["truncated"] is False,
              "legal deep event flags")


def test_seat_feed_endpoints_nested():
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "events.jsonl")
        with open(path, "wb") as f:
            f.write(json.dumps(EV1).encode() + b"\n")
            f.write(NESTED + b"\n")
            f.write(json.dumps(EV2).encode() + b"\n")
        seat_feed._tail_cache.clear()
        handler = seat_feed.make_handler(
            "test-seat", path,
            driver_config="/nonexistent/driver.json")
        httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), handler)
        httpd.daemon_threads = True
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever,
                         daemon=True).start()
        try:
            code, _, doc = raw_http(port, b"GET", b"/health")
            check(code == 200, "seat_feed health status")
            check(doc == {"ok": True, "seat": "test-seat",
                          "last_seq": 2,
                          "events_file": path},
                  "seat_feed health exact: %r" % doc)
            code, _, doc = raw_http(
                port, b"GET", b"/events?since=0&wait=0")
            check(code == 200, "seat_feed events status")
            check(doc == {"seat": "test-seat",
                          "events": EVENTS, "last": 2,
                          "reset": False,
                          "truncated": False},
                  "seat_feed events exact: %r" % doc)
            control = json.dumps(
                {"tool": "player_say",
                 "args": {"text": "hi"}}).encode()
            legal = (b'{"tool":"player_say","args":'
                     b'{"text":"hi","x":' + LEGAL + b"}}")
            envelope = (b'{"tool":"player_say","args":'
                        b'{"x":' + nested_array(50000)
                        + b"}}")
            # Control first, refusals, control again: the
            # same server keeps answering throughout.
            code, _, doc = raw_http(
                port, b"POST", b"/call", control)
            check(code == 502, "call control status")
            check(doc["ok"] is False
                  and doc["tool"] == "player_say",
                  "call control doc: %r" % doc)
            check("cannot read driver config" in doc["error"],
                  "call control error: %r" % doc)
            for label, body in (
                    ("array", NESTED),
                    ("object", NESTED_OBJ),
                    ("mixed", NESTED_MIXED),
                    ("envelope args", envelope),
                    ("malformed", b"{bad"),
                    ("truncated", b"[" * 100000),
                    ("empty", b""),
                    ("scalar", b"42")):
                code, _, doc = raw_http(
                    port, b"POST", b"/call", body)
                check(code == 400,
                      "call %s status %r" % (label, code))
                check(doc == CALL_REFUSAL,
                      "call %s exact doc %r" % (label, doc))
            code, _, doc = raw_http(
                port, b"POST", b"/call", legal)
            check(code == 502,
                  "call legal deep reaches driver")
            check(doc["ok"] is False
                  and doc["tool"] == "player_say",
                  "call legal deep doc: %r" % doc)
            code, _, doc = raw_http(
                port, b"POST", b"/call", control)
            check(code == 502, "call control after refusals")
        finally:
            httpd.shutdown()
            httpd.server_close()


def fake_daemon(state_dir, reply):
    srv = socket.socket(socket.AF_UNIX,
                        socket.SOCK_STREAM)
    srv.bind(os.path.join(state_dir, "driver.sock"))
    srv.listen(1)
    captured = {}

    def serve():
        try:
            conn, _ = srv.accept()
            with conn:
                data = b""
                while not data.endswith(b"\n"):
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                captured["request"] = data
                if reply:
                    conn.sendall(reply)
        except BaseException as e:
            captured["error"] = e
        finally:
            srv.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return thread, captured


def send_op_case(reply, label):
    with tempfile.TemporaryDirectory() as td:
        thread, captured = fake_daemon(td, reply)
        started = time.monotonic()
        try:
            result = dm_remote.send_op(
                {"state_dir": td}, {"op": "ping"},
                timeout=10)
            error = None
        except BaseException as e:
            result, error = None, e
        elapsed = time.monotonic() - started
        thread.join(10)
        check(not thread.is_alive(),
              label + ": fake daemon joined")
        check("error" not in captured,
              label + ": fake daemon error %r"
              % captured.get("error"))
        check(captured.get("request") == b'{"op": "ping"}\n',
              label + ": request bytes %r"
              % captured.get("request"))
        check(elapsed < 5, label + ": elapsed bound")
        return result, error


def test_send_op_nested_reply():
    for label, reply, context in (
            ("array", NESTED + b"\n", RecursionError),
            ("object", NESTED_OBJ + b"\n", RecursionError),
            ("mixed", NESTED_MIXED + b"\n", RecursionError),
            ("malformed", b"{bad\n",
             json.JSONDecodeError),
            ("truncated deep", b"[" * 100000 + b"\n",
             RecursionError),
            ("truncated shallow", b"[" * 100 + b"\n",
             json.JSONDecodeError)):
        result, error = send_op_case(reply, "send_op " + label)
        check(result is None, "send_op " + label + " no result")
        check(type(error) is dm_remote.DriverError,
              "send_op %s DriverError, got %r"
              % (label, error))
        check(str(error).startswith(
            "malformed driver response: "),
            "send_op %s message prefix: %r" % (label, error))
        check(type(error.__context__) is context,
              "send_op %s context %r"
              % (label, error.__context__))
    result, error = send_op_case(b"42\n", "send_op scalar")
    check(type(error) is dm_remote.DriverError,
          "send_op scalar DriverError")
    check(str(error) == "malformed driver response: 42",
          "send_op scalar exact: %r" % error)
    result, error = send_op_case(b"", "send_op empty")
    check(type(error) is dm_remote.DriverError,
          "send_op empty DriverError")
    check(str(error) == "daemon sent no reply",
          "send_op empty exact: %r" % error)
    legal = (b'{"driver":"ok","x":' + LEGAL + b"}\n")
    result, error = send_op_case(legal, "send_op legal")
    check(error is None, "send_op legal no error")
    check(result["driver"] == "ok", "send_op legal driver")
    value = result["x"]
    depth = 0
    while isinstance(value, list) and value:
        depth += 1
        value = value[0]
    check(depth == 99, "send_op legal depth walked")


class FakeProc:
    def __init__(self, lines):
        self.stdout = io.BytesIO(b"".join(lines))


def reader_case(lines, label):
    daemon = dm_remote.Daemon({})
    event7, buf7 = threading.Event(), []
    event8, buf8 = threading.Event(), []
    key7 = dm_remote._rpc_slot_key(7)
    key8 = dm_remote._rpc_slot_key(8)
    daemon.responses[key7] = (event7, buf7)
    daemon.responses[key8] = (event8, buf8)
    daemon.proc = FakeProc(lines)
    run_timed(daemon._reader, "reader " + label)
    check(set(daemon.responses) == {key7, key8},
          "reader " + label + " slot table unchanged")
    check(buf8 == [], "reader " + label + " slot 8 untouched")
    check(daemon.dead == "server process ended",
          "reader " + label + " dead at EOF")
    check(event7.is_set() and event8.is_set(),
          "reader " + label + " EOF sets slot events")
    return daemon, buf7


GOOD7 = b'{"jsonrpc":"2.0","id":7,"result":{}}\n'
GOOD7_DOC = {"jsonrpc": "2.0", "id": 7, "result": {}}


def test_reader_nested_line():
    for label, poison in (
            ("array", NESTED), ("object", NESTED_OBJ),
            ("mixed", NESTED_MIXED),
            ("malformed", b"{bad"),
            ("truncated", b"[" * 100000),
            ("scalar", b"42")):
        daemon, buf = reader_case(
            [poison + b"\n", GOOD7], label)
        check(buf == [GOOD7_DOC],
              "reader %s good reply lands: %r" % (label, buf))
        check(daemon._malformed_at is not None,
              "reader " + label + " malformed stamped")
        check(daemon.last_rx is not None,
              "reader " + label + " last_rx stamped")
    daemon, buf = reader_case([NESTED + b"\n"],
                              "nested then EOF")
    check(buf == [], "reader nested EOF buf empty")
    check(daemon._malformed_at is not None,
          "reader nested EOF malformed stamped")
    check(daemon.last_rx is None,
          "reader nested EOF no last_rx")
    legal = (b'{"jsonrpc":"2.0","id":7,"result":{"x":'
             + LEGAL + b"}}\n")
    daemon, buf = reader_case([legal], "legal deep")
    check(len(buf) == 1, "reader legal reply count")
    check(buf[0]["id"] == 7, "reader legal reply id")
    check(daemon._malformed_at is None,
          "reader legal no malformed stamp")
    check(daemon.last_rx is not None,
          "reader legal last_rx stamped")


def main():
    test_payload_shapes_and_caps()
    test_stdio_nested()
    test_main_http_nested()
    test_seat_feed_read_events_nested()
    test_seat_feed_endpoints_nested()
    test_send_op_nested_reply()
    test_reader_nested_line()
    print("json nesting recursion OK (%d checks)" % CHECKS)


if __name__ == "__main__":
    main()
