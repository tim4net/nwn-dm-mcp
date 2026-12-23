#!/usr/bin/env python3
"""dm_remote malformed daemon replies + seat_feed
Transfer-Encoding refusal (#107, #567 audit): send_op
parsed the daemon reply with a bare
json.loads(data.decode()), so an invalid-JSON or
invalid-UTF-8 reply raised bare JSONDecodeError /
UnicodeDecodeError - caught in main() only as the
caller own bad JSON, and escaping the DriverError
contract seat_feed call_driver is written against.
It now refuses as DriverError, the same
malformed-reply family as the non-object refusal.
seat_feed /call likewise never refused
Transfer-Encoding the way server.py does (PR #178):
a chunked body failed as a parse error with the
chunk bytes left unread, or, with a Content-Length
also present, had its chunk framing read as the
body. It now refuses pre-read with the same 400
shape.

Audit-hardened (#567): every verdict goes through
check() / check_eq() with an explicit counter, so
the verdict survives python3 -O (five bare asserts
carried the message, legal-reply, and HTTP checks
before, and the OK print was unconditional); an AST
self-check pins zero bare asserts in this file.
Shipped constants are pinned by value (16 MiB reply
cap, 180 s request timeout, 210 s send_op default,
1 MiB call body cap, 5 s call-lock wait). The
malformed matrix covers empty/EOF, blank line,
truncated, trailing garbage, second line, BOM,
duplicate keys, non-finite constants and overflow /
underflow floats, deep nesting, and every
valid-JSON non-object type, each with the exact
DriverError message and exception context type, not
a substring. The fake daemon captures and pins the
exact request bytes on every leg, joins with a
timeout, and surfaces its own thread errors instead
of swallowing them; EOF-without-reply, partial-line
then close, slow-reply timeout, connect failure,
and the exact-cap / cap+1 reply boundary are
witnessed. The legal-reply matrix pins extra
fields, nesting, unicode, sibling duplicate keys,
finite extreme floats, error-shaped and empty
objects, whitespace/CRLF framing, and a large
payload by exact dict equality. Transfer-Encoding
is a header-variant matrix (case, identity/gzip,
empty, duplicate, empty-then-chunked, no
Content-Length, tab value, obs-fold, space before
colon) against a counting stub driver, so
pre-read / driver-never-invoked is witnessed by a
zero call count, not inferred from 400-vs-502; a
live fake-daemon positive control then proves the
same call executes end to end (ping + call request
bytes pinned, zero daemon requests during the
refused legs, a pipelined second request gets no
answer). Every HTTP leg pins the exact status line,
header name order, Content-Type, Content-Length
against the payload, and the exact payload bytes.

Residuals pinned as-is, not endorsed: a legal reply
with no trailing newline is accepted at EOF; a
lone-surrogate string value passes through send_op;
the DriverError chain has __cause__ None with the
decode error only as __context__; a slow reply
escapes as bare TimeoutError and a missing socket
as bare FileNotFoundError, neither wrapped in
DriverError; any Transfer-Encoding value at all
(identity/gzip/empty) refuses, as do obs-fold and
space-before-colon spellings; an unconfigured /call
answers 403 before the Transfer-Encoding check;
responses are HTTP/1.0 with no Connection header,
so every connection closes.

Run: python3 tests/test_dm_remote_malformed_reply.py
Also under -O: same verdict, same check count.
"""
import ast
import importlib.util
import inspect
import json
import math
import os
import socket
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote")
seat_feed = load("seat_feed")

CHECKS = [0]
PING_REQ = b'{"op": "ping"}\n'
TE_400_PAYLOAD = (
    b'{"ok": false, "error": "body must be JSON '
    b'{\\"tool\\": str, \\"args\\": object}"}')
TE_400_DOC = {
    "ok": False,
    "error": 'body must be JSON {"tool": str, '
             '"args": object}'}
CALL_BODY = (b'{"tool": "player_say", '
             b'"args": {"text": "hi"}}')


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def check_constants():
    check_eq(dm_remote.MAX_REPLY_LINE_BYTES,
             16 * 1024 * 1024, "shipped reply cap 16 MiB")
    check_eq(dm_remote.REQUEST_TIMEOUT, 180.0,
             "shipped request timeout")
    sig = inspect.signature(dm_remote.send_op)
    check_eq(sig.parameters["timeout"].default, 210.0,
             "send_op default timeout is REQUEST+30")
    check_eq(seat_feed.MAX_CALL_BODY_BYTES,
             1024 * 1024, "shipped call body cap 1 MiB")
    check_eq(seat_feed.CALL_LOCK_WAIT_S, 5.0,
             "shipped call lock wait")
    check(issubclass(dm_remote.DriverError, Exception),
          "DriverError is an Exception")
    check(not issubclass(dm_remote.DriverError,
                         ValueError),
          "DriverError is not a ValueError")


class FakeDaemon:
    """One-connection unix-socket daemon that records
    the exact request bytes and its own errors."""

    def __init__(self, state_dir, reply, delay=0.0):
        self.reply = reply
        self.delay = delay
        self.request = None
        self.error = None
        self.send_error = None
        self.srv = socket.socket(socket.AF_UNIX,
                                 socket.SOCK_STREAM)
        self.srv.bind(os.path.join(state_dir,
                                   "driver.sock"))
        self.srv.listen(1)
        self.srv.settimeout(15)
        self.thread = threading.Thread(
            target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        try:
            conn, _ = self.srv.accept()
            conn.settimeout(15)
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            self.request = data
            if self.delay:
                time.sleep(self.delay)
            if self.reply is not None:
                try:
                    conn.sendall(self.reply)
                except OSError as e:
                    self.send_error = e
            conn.close()
        except Exception as e:
            self.error = e
        finally:
            self.srv.close()

    def finish(self, label, want_request=PING_REQ,
               allow_send_error=False):
        self.thread.join(20)
        check(not self.thread.is_alive(),
              label + " daemon thread joined")
        check_eq(self.error, None,
                 label + " daemon thread error")
        if not allow_send_error:
            check_eq(self.send_error, None,
                     label + " daemon send error")
        check_eq(self.request, want_request,
                 label + " exact request bytes")


def send_op_case(reply, label, op=None, timeout=10,
                 delay=0.0):
    """Run send_op against a fake daemon; return
    (result, exception, elapsed). Daemon lifecycle
    and request bytes are pinned on every leg."""
    op = {"op": "ping"} if op is None else op
    want_req = (json.dumps(op) + "\n").encode()
    with tempfile.TemporaryDirectory() as td:
        daemon = FakeDaemon(td, reply, delay=delay)
        start = time.monotonic()
        result = None
        exc = None
        try:
            result = dm_remote.send_op(
                {"state_dir": td}, op, timeout=timeout)
        except BaseException as e:
            exc = e
        elapsed = time.monotonic() - start
        daemon.finish(
            label, want_request=want_req,
            allow_send_error=delay > 0
            or (reply is not None
                and len(reply)
                > dm_remote.MAX_REPLY_LINE_BYTES))
    return result, exc, elapsed


def expect_driver_error(reply, label, want_message,
                        want_context):
    result, exc, _ = send_op_case(reply, label)
    check_eq(result, None, label + " no result")
    check(type(exc) is dm_remote.DriverError,
          label + " exact DriverError type, got %r"
          % (exc,))
    check(not isinstance(exc, ValueError),
          label + " not a bare ValueError escape")
    check_eq(str(exc), want_message,
             label + " exact message")
    check_eq(exc.__cause__, None,
             label + " residual: cause is None")
    ctx = exc.__context__
    check_eq(type(ctx).__name__ if ctx else None,
             want_context, label + " context type")


def test_malformed_matrix():
    malformed = "malformed driver response: "
    cases = [
        ("not-json", b"not json\n",
         malformed + "Expecting value: line 1 "
         "column 1 (char 0)", "JSONDecodeError"),
        ("bad-object", b'{"driver": }\n',
         malformed + "Expecting value: line 1 "
         "column 12 (char 11)", "JSONDecodeError"),
        ("invalid-utf8", b'{"driver": "\xff\xfe"}\n',
         malformed + "'utf-8' codec can't decode "
         "byte 0xff in position 12: invalid start "
         "byte", "UnicodeDecodeError"),
        ("blank-line", b"\n",
         malformed + "Expecting value: line 2 "
         "column 1 (char 1)", "JSONDecodeError"),
        ("truncated-partial", b'{"driver":',
         malformed + "Expecting value: line 1 "
         "column 11 (char 10)", "JSONDecodeError"),
        ("trailing-garbage",
         b'{"driver":"ok"} garbage\n',
         malformed + "Extra data: line 1 column 17 "
         "(char 16)", "JSONDecodeError"),
        ("second-line", b'{"driver":"ok"}\n{"x":1}\n',
         malformed + "Extra data: line 2 column 1 "
         "(char 16)", "JSONDecodeError"),
        ("bom", b'\xef\xbb\xbf{"driver":"ok"}\n',
         malformed + "Unexpected UTF-8 BOM (decode "
         "using utf-8-sig): line 1 column 1 "
         "(char 0)", "JSONDecodeError"),
        ("duplicate-key",
         b'{"driver":"ok","driver":"no"}\n',
         malformed + "duplicate JSON key: 'driver'",
         "ValueError"),
        ("nan-constant", b'{"x": NaN}\n',
         malformed + "non-finite JSON constant: "
         "'NaN'", "ValueError"),
        ("infinity-constant", b'{"x": Infinity}\n',
         malformed + "non-finite JSON constant: "
         "'Infinity'", "ValueError"),
        ("neg-infinity-constant",
         b'{"x": -Infinity}\n',
         malformed + "non-finite JSON constant: "
         "'-Infinity'", "ValueError"),
        ("float-overflow", b'{"x": 1e999}\n',
         malformed + "non-finite JSON number: "
         "'1e999'", "ValueError"),
        ("float-underflow", b'{"x": 1e-999}\n',
         malformed + "JSON number underflows to "
         "zero: '1e-999'", "ValueError"),
        ("deep-nesting",
         b'{"x":' + b"[" * 20000 + b"]" * 20000
         + b"}\n",
         malformed + "maximum recursion depth "
         "exceeded while decoding a JSON array from "
         "a unicode string", "RecursionError"),
        # Valid JSON, non-object: the refusal family
        # the docstring claims kinship with.
        ("non-object-list", b'["x"]\n',
         malformed + "['x']", None),
        ("non-object-string", b'"hi"\n',
         malformed + "'hi'", None),
        ("non-object-int", b"42\n",
         malformed + "42", None),
        ("non-object-float", b"1.5\n",
         malformed + "1.5", None),
        ("non-object-null", b"null\n",
         malformed + "None", None),
        ("non-object-true", b"true\n",
         malformed + "True", None),
    ]
    for label, reply, message, context in cases:
        expect_driver_error(reply, label, message,
                            context)
    # EOF with no bytes at all, and close-without-
    # reply: the distinct no-reply refusal.
    expect_driver_error(b"", "empty-eof",
                        "daemon sent no reply", None)
    expect_driver_error(None, "close-no-reply",
                        "daemon sent no reply", None)


def test_legal_matrix():
    cases = [
        ("legal-basic", b'{"driver": "ok"}\n',
         {"driver": "ok"}),
        ("legal-extra-fields",
         b'{"driver": "ok", "pid": 7, "extra": [1, 2]}'
         b"\n",
         {"driver": "ok", "pid": 7, "extra": [1, 2]}),
        ("legal-nested",
         b'{"result": {"content": [{"type": "text",'
         b' "text": "hi"}], "isError": false}}\n',
         {"result": {"content": [
             {"type": "text", "text": "hi"}],
             "isError": False}}),
        ("legal-unicode",
         '{"driver": "café"}\n'.encode("utf-8"),
         {"driver": "café"}),
        ("legal-escaped-unicode",
         b'{"driver": "caf\\u00e9"}\n',
         {"driver": "café"}),
        ("legal-sibling-dup-keys",
         b'{"a": {"k": 1}, "b": {"k": 2}}\n',
         {"a": {"k": 1}, "b": {"k": 2}}),
        ("legal-empty-object", b"{}\n", {}),
        ("legal-error-shaped",
         b'{"driver_error": "boom"}\n',
         {"driver_error": "boom"}),
        ("legal-whitespace",
         b'  {"driver": "ok"}  \n',
         {"driver": "ok"}),
        ("legal-crlf", b'{"driver": "ok"}\r\n',
         {"driver": "ok"}),
        ("legal-no-newline-eof",
         b'{"driver": "ok"}', {"driver": "ok"}),
        ("legal-big-float", b'{"x": 1e308}\n',
         {"x": 1e308}),
        ("legal-tiny-float", b'{"x": 5e-324}\n',
         {"x": 5e-324}),
        ("legal-true-zero-float", b'{"x": 0e-999}\n',
         {"x": 0.0}),
        ("legal-lone-surrogate",
         b'{"x": "\\ud800"}\n', {"x": "\ud800"}),
    ]
    for label, reply, want in cases:
        result, exc, _ = send_op_case(reply, label)
        check_eq(exc, None, label + " no exception")
        check_eq(result, want, label + " exact reply")
    # -0.0 keeps its sign through the parse.
    result, exc, _ = send_op_case(b'{"x": -0.0}\n',
                                  "legal-neg-zero")
    check_eq(exc, None, "legal-neg-zero no exception")
    check_eq(math.copysign(1.0, result["x"]), -1.0,
             "legal-neg-zero sign preserved")
    # Large legal payload, exact content.
    pad = "y" * 100000
    reply = json.dumps(
        {"driver": "ok", "pad": pad}).encode() + b"\n"
    result, exc, _ = send_op_case(reply, "legal-large")
    check_eq(exc, None, "legal-large no exception")
    check_eq(result, {"driver": "ok", "pad": pad},
             "legal-large exact reply")
    # A call op pins its exact request bytes,
    # unicode args ascii-escaped by json.dumps.
    result, exc, _ = send_op_case(
        b'{"driver": "ok"}\n', "call-op-request",
        op={"op": "call", "name": "player_say",
            "args": {"text": "café"}})
    check_eq(exc, None, "call-op-request no exception")
    check_eq(result, {"driver": "ok"},
             "call-op-request exact reply")


def test_reply_cap_boundary():
    cap = dm_remote.MAX_REPLY_LINE_BYTES
    pad_len = cap - len(b'{"pad":""}\n')
    exact = b'{"pad":"' + b"x" * pad_len + b'"}\n'
    check_eq(len(exact), cap, "exact-cap reply length")
    result, exc, _ = send_op_case(exact, "exact-cap")
    check_eq(exc, None, "exact-cap no exception")
    check_eq(sorted(result.keys()), ["pad"],
             "exact-cap reply keys")
    check_eq(result["pad"], "x" * pad_len,
             "exact-cap pad content")
    over = b'{"pad":"' + b"x" * (pad_len + 1) + b'"}\n'
    check_eq(len(over), cap + 1, "cap+1 reply length")
    expect_driver_error(
        over, "cap-plus-one",
        "socket line exceeds 16777216 bytes", None)


def test_timeout_and_connect_failure():
    # Slow reply: residual, bare TimeoutError escapes
    # instead of DriverError, at the deadline.
    result, exc, elapsed = send_op_case(
        b'{"driver": "ok"}\n', "slow-reply",
        timeout=0.3, delay=0.8)
    check_eq(result, None, "slow-reply no result")
    check(type(exc) is TimeoutError,
          "slow-reply residual bare TimeoutError, "
          "got %r" % (exc,))
    check_eq(str(exc), "timed out",
             "slow-reply exact message")
    check(0.25 <= elapsed < 5.0,
          "slow-reply elapsed near deadline: %r"
          % (elapsed,))
    # No daemon socket: residual, bare
    # FileNotFoundError escapes unwrapped.
    with tempfile.TemporaryDirectory() as td:
        exc = None
        try:
            dm_remote.send_op({"state_dir": td},
                              {"op": "ping"}, timeout=2)
        except BaseException as e:
            exc = e
        check(type(exc) is FileNotFoundError,
              "connect-failure residual bare "
              "FileNotFoundError, got %r" % (exc,))
        check_eq(exc.errno, 2, "connect-failure errno")
        check_eq(str(exc),
                 "[Errno 2] No such file or directory",
                 "connect-failure exact message")


def raw_http(port, headers, body=CALL_BODY,
             content_length=True, extra=b""):
    req = (b"POST /call HTTP/1.1\r\n"
           b"Host: 127.0.0.1\r\n"
           b"Content-Type: application/json\r\n"
           + headers)
    if content_length:
        req += (b"Content-Length: "
                + str(len(body)).encode() + b"\r\n")
    req += b"\r\n" + body + extra
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.sendall(req)
        chunks = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, sep, payload = b"".join(chunks).partition(
        b"\r\n\r\n")
    check_eq(sep, b"\r\n\r\n",
             "response head/payload separator")
    lines = head.split(b"\r\n")
    status_line = lines[0].decode("ascii")
    resp_headers = []
    for line in lines[1:]:
        name, _, value = line.partition(b": ")
        resp_headers.append((name.decode("ascii"),
                             value.decode("ascii")))
    return status_line, resp_headers, payload


def check_response(label, got, want_status,
                   want_payload, want_doc):
    status_line, headers, payload = got
    check_eq(status_line, want_status,
             label + " exact status line")
    check_eq([name for name, _ in headers],
             ["Server", "Date", "Content-Type",
              "Content-Length"],
             label + " header name order")
    values = dict(headers)
    check(values["Server"].startswith("BaseHTTP/"),
          label + " Server header shape: %r"
          % (values["Server"],))
    check(values["Date"].endswith(" GMT"),
          label + " Date header shape: %r"
          % (values["Date"],))
    check_eq(values["Content-Type"],
             "application/json",
             label + " Content-Type")
    check_eq(values["Content-Length"],
             str(len(payload)),
             label + " Content-Length matches payload")
    check_eq(payload, want_payload,
             label + " exact payload bytes")
    check_eq(json.loads(payload.decode("utf-8")),
             want_doc, label + " exact doc")


class SeatServer:
    def __init__(self, driver_config):
        handler = seat_feed.make_handler(
            "test-seat", "/nonexistent/events.jsonl",
            driver_config=driver_config)
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True)
        self.thread.start()

    def close(self, label):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(10)
        check(not self.thread.is_alive(),
              label + " serve thread joined")


def test_transfer_encoding_matrix():
    calls = []

    def stub(driver_config, tool, args):
        calls.append((driver_config, tool, args))
        if tool == "boom_tool":
            raise RuntimeError("stub exploded")
        if tool == "err_tool":
            return ("stub error text", True)
        return ("stub ok text", False)

    real_call_driver = seat_feed.call_driver
    seat_feed.call_driver = stub
    seat = SeatServer("stub-driver.json")
    try:
        variants = [
            ("te-chunked",
             b"Transfer-Encoding: chunked\r\n", True),
            ("te-lower-name",
             b"transfer-encoding: chunked\r\n", True),
            ("te-mixed-name",
             b"TrAnSfEr-EnCoDiNg: chunked\r\n", True),
            ("te-identity",
             b"Transfer-Encoding: identity\r\n", True),
            ("te-gzip",
             b"Transfer-Encoding: gzip\r\n", True),
            ("te-empty",
             b"Transfer-Encoding:\r\n", True),
            ("te-empty-space",
             b"Transfer-Encoding: \r\n", True),
            ("te-duplicate",
             b"Transfer-Encoding: chunked\r\n"
             b"Transfer-Encoding: identity\r\n", True),
            ("te-empty-then-chunked",
             b"Transfer-Encoding:\r\n"
             b"Transfer-Encoding: chunked\r\n", True),
            ("te-no-content-length",
             b"Transfer-Encoding: chunked\r\n", False),
            ("te-tab-value",
             b"Transfer-Encoding:\tchunked\r\n", True),
            ("te-obs-fold",
             b"Transfer-Encoding:\r\n chunked\r\n",
             True),
            ("te-space-before-colon",
             b"Transfer-Encoding : chunked\r\n", True),
        ]
        for label, headers, with_cl in variants:
            before = len(calls)
            got = raw_http(seat.port, headers,
                           content_length=with_cl)
            check_response(label, got,
                           "HTTP/1.0 400 Bad Request",
                           TE_400_PAYLOAD, TE_400_DOC)
            check_eq(len(calls), before,
                     label + " driver never invoked")
        # Positive controls through the counting stub:
        # the same call without the header executes.
        got = raw_http(seat.port, b"")
        check_response(
            "stub-ok", got, "HTTP/1.0 200 OK",
            b'{"ok": true, "tool": "player_say", '
            b'"text": "stub ok text", '
            b'"is_error": false}',
            {"ok": True, "tool": "player_say",
             "text": "stub ok text",
             "is_error": False})
        check_eq(calls[-1],
                 ("stub-driver.json", "player_say",
                  {"text": "hi"}),
                 "stub-ok driver args exact")
        got = raw_http(
            seat.port, b"",
            body=b'{"tool": "player_say"}')
        check_response(
            "stub-args-omitted", got,
            "HTTP/1.0 200 OK",
            b'{"ok": true, "tool": "player_say", '
            b'"text": "stub ok text", '
            b'"is_error": false}',
            {"ok": True, "tool": "player_say",
             "text": "stub ok text",
             "is_error": False})
        check_eq(calls[-1],
                 ("stub-driver.json", "player_say", {}),
                 "stub-args-omitted driver args exact")
        got = raw_http(
            seat.port, b"",
            body=b'{"tool": "err_tool", "args": {}}')
        check_response(
            "stub-is-error", got, "HTTP/1.0 200 OK",
            b'{"ok": false, "tool": "err_tool", '
            b'"text": "stub error text", '
            b'"is_error": true}',
            {"ok": False, "tool": "err_tool",
             "text": "stub error text",
             "is_error": True})
        got = raw_http(
            seat.port, b"",
            body=b'{"tool": "boom_tool", '
                 b'"args": {"x": 1}}')
        check_response(
            "stub-raises", got,
            "HTTP/1.0 502 Bad Gateway",
            b'{"ok": false, "tool": "boom_tool", '
            b'"error": "RuntimeError: stub exploded"}',
            {"ok": False, "tool": "boom_tool",
             "error": "RuntimeError: stub exploded"})
        check_eq(len(calls), 4,
                 "stub driver call count exact")
    finally:
        seat.close("te-matrix")
        seat_feed.call_driver = real_call_driver


def test_absent_and_unconfigured_driver():
    # Configured but absent driver: the original
    # control, now exact; TE still refuses 400 first.
    seat = SeatServer("/nonexistent/driver.json")
    try:
        got = raw_http(
            seat.port, b"Transfer-Encoding: chunked\r\n")
        check_response("absent-driver-te", got,
                       "HTTP/1.0 400 Bad Request",
                       TE_400_PAYLOAD, TE_400_DOC)
        got = raw_http(seat.port, b"")
        check_response(
            "absent-driver", got,
            "HTTP/1.0 502 Bad Gateway",
            b'{"ok": false, "tool": "player_say", '
            b'"error": "DriverError: cannot read '
            b'driver config /nonexistent/driver.json: '
            b'[Errno 2] No such file or directory: '
            b"\'/nonexistent/driver.json\'\"}",
            {"ok": False, "tool": "player_say",
             "error": "DriverError: cannot read "
                      "driver config "
                      "/nonexistent/driver.json: "
                      "[Errno 2] No such file or "
                      "directory: "
                      "'/nonexistent/driver.json'"})
    finally:
        seat.close("absent-driver")
    # Unconfigured /call: residual, 403 precedes the
    # Transfer-Encoding refusal.
    seat = SeatServer(None)
    try:
        for label, headers in [
                ("unconfigured", b""),
                ("unconfigured-te",
                 b"Transfer-Encoding: chunked\r\n")]:
            got = raw_http(seat.port, headers)
            check_response(
                label, got, "HTTP/1.0 403 Forbidden",
                b'{"ok": false, "error": "call '
                b'endpoint not configured for this '
                b'seat"}',
                {"ok": False,
                 "error": "call endpoint not "
                          "configured for this seat"})
    finally:
        seat.close("unconfigured")


def test_live_driver_control():
    # Live positive control: a real driver_config and
    # fake daemon. Refused legs must produce zero
    # daemon requests; the control then executes with
    # exact ping + call request bytes.
    with tempfile.TemporaryDirectory() as td:
        state = os.path.join(td, "state")
        os.mkdir(state)
        cfg_path = os.path.join(td, "driver.json")
        with open(cfg_path, "w") as f:
            json.dump(
                {"ssh_command": ["unused"],
                 "remote_launcher": "unused",
                 "state_dir": state}, f)
        requests = []
        errors = []
        srv = socket.socket(socket.AF_UNIX,
                            socket.SOCK_STREAM)
        srv.bind(os.path.join(state, "driver.sock"))
        srv.listen(5)
        srv.settimeout(15)
        replies = [
            b'{"driver": "ok"}\n',
            b'{"result": {"content": [{"type": '
            b'"text", "text": "live hello"}], '
            b'"isError": false}}\n']

        def serve():
            try:
                for reply in replies:
                    conn, _ = srv.accept()
                    conn.settimeout(15)
                    data = b""
                    while not data.endswith(b"\n"):
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                    requests.append(data)
                    conn.sendall(reply)
                    conn.close()
            except Exception as e:
                errors.append(e)
            finally:
                srv.close()

        daemon_thread = threading.Thread(
            target=serve, daemon=True)
        daemon_thread.start()
        seat = SeatServer(cfg_path)
        try:
            got = raw_http(
                seat.port,
                b"Transfer-Encoding: chunked\r\n")
            check_response("live-te", got,
                           "HTTP/1.0 400 Bad Request",
                           TE_400_PAYLOAD, TE_400_DOC)
            check_eq(requests, [],
                     "live-te zero daemon requests")
            # Pipelined second request on the refused
            # connection gets no answer: the unread
            # body cannot parse as the next request.
            got = raw_http(
                seat.port,
                b"Transfer-Encoding: chunked\r\n",
                extra=b"GET /health HTTP/1.1\r\n"
                      b"Host: 127.0.0.1\r\n\r\n")
            check_response("live-te-pipelined", got,
                           "HTTP/1.0 400 Bad Request",
                           TE_400_PAYLOAD, TE_400_DOC)
            check_eq(requests, [],
                     "live-te-pipelined zero daemon "
                     "requests")
            got = raw_http(seat.port, b"")
            check_response(
                "live-control", got, "HTTP/1.0 200 OK",
                b'{"ok": true, "tool": "player_say", '
                b'"text": "live hello", '
                b'"is_error": false}',
                {"ok": True, "tool": "player_say",
                 "text": "live hello",
                 "is_error": False})
        finally:
            seat.close("live-driver")
        daemon_thread.join(20)
        check(not daemon_thread.is_alive(),
              "live daemon thread joined")
        check_eq(errors, [], "live daemon errors")
        check_eq(requests,
                 [PING_REQ,
                  b'{"op": "call", "name": '
                  b'"player_say", "args": '
                  b'{"text": "hi"}}\n'],
                 "live daemon exact request bytes")


def test_no_bare_asserts():
    with open(os.path.realpath(__file__)) as f:
        tree = ast.parse(f.read())
    asserts = [node for node in ast.walk(tree)
               if isinstance(node, ast.Assert)]
    check_eq(len(asserts), 0,
             "zero bare asserts in this file")


def main():
    test_no_bare_asserts()
    check_constants()
    test_malformed_matrix()
    test_legal_matrix()
    test_reply_cap_boundary()
    test_timeout_and_connect_failure()
    test_transfer_encoding_matrix()
    test_absent_and_unconfigured_driver()
    test_live_driver_control()
    print("dm_remote malformed reply + seat_feed "
          "transfer-encoding OK (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
