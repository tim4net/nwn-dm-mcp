#!/usr/bin/env python3
"""Unread-body keep-alive poisoning (#107), hardened
against the #593 audit classes: counted checks that
survive python3 -O with the same count (plus a
negative control), EOF-vs-timeout close witness on
every leg, parsed response framing (status line,
header set, Content-Length body, no leftover bytes)
instead of substring counting, a counting dispatch /
driver stub with an authorized smuggled request that
would execute if parsed, the full _declared_body
spelling matrix on both module copies with an
equivalence pin, a route x framing matrix including
the 501 send_error legs and configured seat_feed
/call refusals, sequential keep-alive reuse beside
the pipelined legs, and harness cleanup (readiness
wait, env save/restore, symmetric shutdown).

Routes that never read a request body answered and
kept the connection, so a declared body stayed in
the stream and parsed as the NEXT request. On
server.py the entry was the unauthenticated
GET /health (HTTP/1.1 keep-alive by default);
seat_feed had the same hole on GET and on its POST
early refusals (404 wrong path, 403 unconfigured),
which return before the body read the framing
refusals already close for (#178/#189). The smuggled
bytes ran as a request the pooled connection never
sent, and every later reply desynced by one.
Non-consuming routes now close whenever a body is
declared - any Transfer-Encoding header, or a
Content-Length that is not plain zero (malformed
and duplicate lengths count).

Residuals pinned, not endorsed: seat_feed never
sets protocol_version, so it answers HTTP/1.0 and
closes every connection regardless of a keep-alive
request - its conditional-close code is currently
belt-and-braces, and the bodyless seat legs below
pin one-response-then-EOF instead of the keep-alive
the pre-#593 test claimed (that leg failed at main
d46b127). JSON replies that close carry no
Connection: close header (only the stdlib 501 path
sends one), and an empty Content-Length classifies
as bodyless in both helper copies. The server
run_http thread is daemonized with no shutdown
handle, so its listener leaks for the process; the
free-port bind is still a TOCTOU race, narrowed by
the readiness wait.

Run: python3 tests/test_unread_body_keepalive_validators.py
Also under -O: same verdict, same check count.
"""
import email
import importlib.util
import os
import re
import socket
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


seat_feed = load("seat_feed")
TOKEN = "test-token-not-a-real-secret"

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def test_negative_control():
    before = CHECKS
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check(False) did not raise")
    check(CHECKS == before + 1,
          "negative control counted %d" % CHECKS)


def headers(*lines):
    return email.message_from_string(
        "\n".join(lines) + "\n\n")


# (header lines, declared?) - every spelling either
# copy could classify by accident, pinned on both.
HELPER_CASES = [
    ([], False),
    (["Content-Length: 0"], False),
    (["Content-Length: 000"], False),
    (["Content-Length:  0  "], False),
    (["Content-Length:\t0\t"], False),
    (["Content-Length: 00 "], False),
    # Residual: empty length is bodyless.
    (["Content-Length:"], False),
    (["Content-Length:  "], False),
    (["Content-Length: 0",
      "Content-Length: 0"], False),
    (["Content-Length: " + "0" * 60], False),
    (["CONTENT-LENGTH: 0"], False),
    (["Content-Length: 10"], True),
    (["Content-Length: 010"], True),
    (["Content-Length: banana"], True),
    (["Content-Length: 0",
      "Content-Length: 9"], True),
    (["Content-Length: 9",
      "Content-Length: 0"], True),
    (["Content-Length: +0"], True),
    (["Content-Length: -0"], True),
    (["Content-Length: 0,0"], True),
    (["Content-Length: 0x0"], True),
    (["Content-Length: 0.0"], True),
    (["content-length: 5"], True),
    (["Content-Length: " + "9" * 60], True),
    (["Transfer-Encoding: chunked"], True),
    (["Transfer-Encoding:"], True),
    (["Transfer-Encoding:  "], True),
    (["Transfer-Encoding: chunked",
      "Transfer-Encoding: identity"], True),
    (["transfer-encoding: chunked"], True),
    (["Content-Length: 0",
      "Transfer-Encoding: identity"], True),
]


def test_helper_shapes():
    for lines, want in HELPER_CASES:
        got = []
        for mod in (server, seat_feed):
            value = mod._declared_body(headers(*lines))
            check(value is want,
                  "%s %r -> %r want %r"
                  % (mod.__name__, lines, value, want))
            got.append(value)
        check(got[0] is got[1],
              "helper copies drift on %r" % (lines,))


def parse_responses(raw):
    """Parse every response by framing: status line,
    headers, Content-Length body. Leftover bytes or
    a body that merely contains b"HTTP/1." cannot
    inflate or hide a response."""
    out = []
    rest = raw
    while rest:
        head, sep, body = rest.partition(b"\r\n\r\n")
        check(bool(sep), "unterminated head %r" % rest)
        lines = head.split(b"\r\n")
        m = re.match(rb"HTTP/1\.([01]) (\d{3}) ",
                     lines[0])
        check(m is not None,
              "status line %r" % lines[0])
        hdrs = []
        for line in lines[1:]:
            name, colon, value = line.partition(b":")
            check(bool(colon), "header line %r" % line)
            hdrs.append((name.strip().lower(),
                         value.strip()))
        lengths = [v for n, v in hdrs
                   if n == b"content-length"]
        check(len(lengths) == 1,
              "content-length set %r" % (hdrs,))
        length = int(lengths[0])
        check(len(body) >= length,
              "short body %d < %d" % (len(body), length))
        out.append({
            "version": m.group(1).decode(),
            "status": int(m.group(2)),
            "headers": hdrs,
            "body": body[:length],
        })
        rest = body[length:]
    return out


def conn_header(resp):
    values = [v for n, v in resp["headers"]
              if n == b"connection"]
    return values


def raw_exchange(port, request, expect_eof,
                 timeout=2.0):
    """Send one pipelined byte string; return parsed
    responses. EOF-before-timeout and
    timeout-without-EOF are distinguished, so a
    parked kept-alive connection cannot pass as a
    close (or the reverse)."""
    start = time.time()
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=5) as s:
        s.sendall(request)
        s.settimeout(timeout)
        chunks = []
        eof = False
        try:
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    eof = True
                    break
                chunks.append(chunk)
        except socket.timeout:
            pass
    elapsed = time.time() - start
    check(eof is expect_eof,
          "eof %r want %r after %.2fs"
          % (eof, expect_eof, elapsed))
    if expect_eof:
        check(elapsed < timeout,
              "close only at timeout %.2fs" % elapsed)
    return parse_responses(b"".join(chunks))


def expect_leg(port, request, want, expect_eof=True,
               timeout=2.0):
    """want: list of (status, exact body or None).
    JSON legs pin no Connection header (residual);
    a None body is the 501 HTML shape, pinned by
    status, Connection: close, and framing."""
    resps = raw_exchange(port, request, expect_eof,
                         timeout)
    check(len(resps) == len(want),
          "responses %d want %d: %r"
          % (len(resps), len(want), resps))
    for resp, (status, body) in zip(resps, want):
        check(resp["status"] == status,
              "status %d want %d"
              % (resp["status"], status))
        names = [n for n, _ in resp["headers"]]
        check(names[0] == b"server"
              and names[1] == b"date",
              "header order %r" % (names,))
        if body is None:
            check(conn_header(resp) == [b"close"],
                  "501 connection %r"
                  % (conn_header(resp),))
            check(b"Error code: 501" in resp["body"],
                  "501 body %r" % resp["body"])
            check(names[2:] == [b"connection",
                                b"content-type",
                                b"content-length"],
                  "501 headers %r" % (names,))
        else:
            check(resp["body"] == body,
                  "body %r want %r"
                  % (resp["body"], body))
            check(conn_header(resp) == [],
                  "json connection header %r (residual)"
                  % (conn_header(resp),))
            check(names[2:] == [b"content-type",
                                b"content-length"],
                  "json headers %r" % (names,))
            ctype = [v for n, v in resp["headers"]
                     if n == b"content-type"]
            check(ctype == [b"application/json"],
                  "content-type %r" % (ctype,))
    return resps


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_ready(port):
    # Readiness probes are not verdict checks; their
    # count varies with startup timing, so restore
    # the counter to keep plain/-O counts identical.
    global CHECKS
    saved = CHECKS
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            resps = raw_exchange(
                port,
                b"GET /health HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Connection: close\r\n\r\n",
                expect_eof=True, timeout=1.0)
            if resps and resps[0]["status"] == 200:
                CHECKS = saved
                return
        except (OSError, AssertionError):
            time.sleep(0.02)
    CHECKS = saved
    raise AssertionError("server never ready")


PING_BODY = b'{"jsonrpc":"2.0","id":9,"method":"ping"}'
# A smuggled request that WOULD execute if parsed:
# authorized, valid ping, counting dispatch stub.
SMUGGLED = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Authorization: Bearer "
            + TOKEN.encode() + b"\r\n"
            b"Content-Length: %d\r\n\r\n" % len(PING_BODY)
            + PING_BODY)
HEALTH = b'{"status": "ok"}'
NOT_FOUND = b'{"error": "not found"}'
UNAUTHORIZED = b'{"error": "unauthorized"}'


def declared(req_head, body=SMUGGLED):
    return (req_head
            + b"Content-Length: %d\r\n\r\n" % len(body)
            + body)


def test_server_routes():
    calls = []
    orig_handle = server._handle

    def counting_handle(msg):
        calls.append(msg)
        return {"jsonrpc": "2.0", "id": msg.get("id"),
                "result": {}}

    server._handle = counting_handle
    old_token = os.environ.get("NWN_MCP_TOKEN")
    os.environ["NWN_MCP_TOKEN"] = TOKEN
    port = free_port()
    t = threading.Thread(
        target=server.run_http,
        args=("127.0.0.1", port), daemon=True)
    t.start()
    try:
        wait_ready(port)
        host = b"Host: 127.0.0.1\r\n"
        # Declared-body legs: one response, EOF, and
        # the authorized smuggled ping never runs.
        legs = [
            (declared(b"GET /health HTTP/1.1\r\n" + host),
             [(200, HEALTH)]),
            (b"GET /nope HTTP/1.1\r\n" + host
             + b"Transfer-Encoding: chunked\r\n\r\n"
             b"2\r\n{}\r\n0\r\n\r\n",
             [(404, NOT_FOUND)]),
            (b"GET /health HTTP/1.1\r\n" + host
             + b"Content-Length: banana\r\n\r\n"
             + SMUGGLED,
             [(200, HEALTH)]),
            (b"GET /health HTTP/1.1\r\n" + host
             + b"Content-Length: 0\r\n"
             b"Content-Length: 9\r\n\r\n" + SMUGGLED,
             [(200, HEALTH)]),
            (b"GET /health HTTP/1.1\r\n" + host
             + b"Transfer-Encoding:\r\n"
             b"Transfer-Encoding: chunked\r\n\r\n"
             + SMUGGLED,
             [(200, HEALTH)]),
            (declared(b"POST /nope HTTP/1.1\r\n" + host),
             [(404, NOT_FOUND)]),
            # Bodyless POST refusals close
            # unconditionally on this surface.
            (b"POST /nope HTTP/1.1\r\n" + host
             + b"Content-Length: 0\r\n\r\n"
             b"GET /health HTTP/1.1\r\n" + host + b"\r\n",
             [(404, NOT_FOUND)]),
            (declared(b"POST /mcp HTTP/1.1\r\n" + host),
             [(401, UNAUTHORIZED)]),
            (b"POST /mcp HTTP/1.1\r\n" + host
             + b"Content-Length: 0\r\n\r\n"
             b"GET /health HTTP/1.1\r\n" + host + b"\r\n",
             [(401, UNAUTHORIZED)]),
            (declared(b"PUT /health HTTP/1.1\r\n" + host),
             [(501, None)]),
            (b"DELETE /health HTTP/1.1\r\n" + host
             + b"Transfer-Encoding: chunked\r\n\r\n"
             b"0\r\n\r\n",
             [(501, None)]),
            (b"DELETE /health HTTP/1.1\r\n" + host
             + b"\r\n",
             [(501, None)]),
        ]
        for req, want in legs:
            expect_leg(port, req, want)
            check(calls == [],
                  "smuggled dispatch ran %r" % (calls,))
        # Bodyless keep-alive, pipelined: two answers,
        # then timeout WITHOUT eof (still open).
        expect_leg(
            port,
            b"GET /health HTTP/1.1\r\n" + host
            + b"Content-Length: 0\r\n\r\n"
            b"GET /health HTTP/1.1\r\n" + host + b"\r\n",
            [(200, HEALTH), (200, HEALTH)],
            expect_eof=False, timeout=0.6)
        # Duplicate 0+0 stays bodyless over the wire.
        expect_leg(
            port,
            b"GET /health HTTP/1.1\r\n" + host
            + b"Content-Length: 0\r\n"
            b"Content-Length: 0\r\n\r\n"
            b"GET /health HTTP/1.1\r\n" + host
            + b"Connection: close\r\n\r\n",
            [(200, HEALTH), (200, HEALTH)])
        # Explicit keep-alive and HTTP/1.0 shapes.
        expect_leg(
            port,
            b"GET /health HTTP/1.1\r\n" + host
            + b"Connection: keep-alive\r\n\r\n"
            b"GET /health HTTP/1.1\r\n" + host
            + b"Connection: close\r\n\r\n",
            [(200, HEALTH), (200, HEALTH)])
        expect_leg(
            port,
            b"GET /health HTTP/1.0\r\n" + host + b"\r\n",
            [(200, HEALTH)])
        expect_leg(
            port,
            b"GET /health HTTP/1.0\r\n" + host
            + b"Connection: keep-alive\r\n\r\n"
            b"GET /health HTTP/1.0\r\n" + host + b"\r\n",
            [(200, HEALTH), (200, HEALTH)])
        # Sequential reuse: request, response, request
        # on one pooled connection, then close.
        with socket.create_connection(
                ("127.0.0.1", port), timeout=5) as s:
            s.settimeout(2)
            buf = b""
            for tail in (b"Content-Length: 0\r\n\r\n",
                         b"\r\n",
                         b"Connection: close\r\n\r\n"):
                s.sendall(b"GET /health HTTP/1.1\r\n"
                          + host + tail)
                while b"\r\n\r\n" not in buf:
                    chunk = s.recv(65536)
                    if not chunk:
                        raise AssertionError("early eof")
                    buf += chunk
                head, _, buf = buf.partition(
                    b"\r\n\r\n")
                length = int(re.search(
                    rb"Content-Length: (\d+)", head)
                    .group(1))
                while len(buf) < length:
                    chunk = s.recv(65536)
                    if not chunk:
                        raise AssertionError(
                            "early eof body")
                    buf += chunk
                body, buf = buf[:length], buf[length:]
                check(body == HEALTH,
                      "sequential body %r" % body)
            check(s.recv(65536) == b"",
                  "no eof after Connection: close")
        # Legal control: the same authorized ping on
        # a fresh connection DOES dispatch, once.
        expect_leg(
            port,
            SMUGGLED.replace(
                b"Content-Length:",
                b"Connection: close\r\nContent-Length:"),
            [(200, b'{"jsonrpc": "2.0", "id": 9, '
                   b'"result": {}}')])
        check(calls == [{"jsonrpc": "2.0", "id": 9,
                         "method": "ping"}],
              "legal dispatch %r" % (calls,))
    finally:
        server._handle = orig_handle
        if old_token is None:
            os.environ.pop("NWN_MCP_TOKEN", None)
        else:
            os.environ["NWN_MCP_TOKEN"] = old_token
    check(os.environ.get("NWN_MCP_TOKEN") == old_token,
          "token env not restored")
    check(server._handle is orig_handle,
          "dispatch stub not restored")


SEAT_HEALTH = (b'{"ok": true, "seat": "test-seat", '
               b'"last_seq": 0, "events_file": '
               b'"/nonexistent/events.jsonl"}')
SEAT_EVENTS = (b'{"seat": "test-seat", "events": [], '
               b'"last": 0, "reset": false, '
               b'"truncated": false}')
SEAT_403 = (b'{"ok": false, "error": "call endpoint '
            b'not configured for this seat"}')
SEAT_400 = (b'{"ok": false, "error": "body must be '
            b'JSON {\\"tool\\": str, \\"args\\": '
            b'object}"}')
CALL_BODY = b'{"tool":"ping","args":{}}'
CALL = (b"POST /call HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Connection: keep-alive\r\n"
        b"Content-Length: %d\r\n\r\n" % len(CALL_BODY)
        + CALL_BODY)


def seat_server(driver_config):
    from http.server import ThreadingHTTPServer
    httpd = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        seat_feed.make_handler(
            "test-seat", "/nonexistent/events.jsonl",
            driver_config=driver_config))
    httpd.daemon_threads = True
    t = threading.Thread(target=httpd.serve_forever,
                         daemon=True)
    t.start()
    return httpd, httpd.server_address[1]


def test_seat_feed_routes():
    dcalls = []
    orig_driver = seat_feed.call_driver

    def counting_driver(cfg, tool, args):
        dcalls.append((cfg, tool, args))
        return "driver-ok", False

    seat_feed.call_driver = counting_driver
    host = b"Host: 127.0.0.1\r\n"
    keep = b"Connection: keep-alive\r\n"
    try:
        httpd, port = seat_server(None)
        try:
            legs = [
                (declared(b"GET /health HTTP/1.1\r\n"
                          + host + keep, CALL),
                 [(200, SEAT_HEALTH)]),
                (declared(
                    b"GET /events?since=0&wait=0 "
                    b"HTTP/1.1\r\n" + host + keep, CALL),
                 [(200, SEAT_EVENTS)]),
                (b"GET /nope HTTP/1.1\r\n" + host + keep
                 + b"Transfer-Encoding: chunked\r\n\r\n"
                 b"2\r\n{}\r\n0\r\n\r\n",
                 [(404, NOT_FOUND)]),
                (b"GET /health HTTP/1.1\r\n" + host + keep
                 + b"Content-Length: banana\r\n\r\n"
                 + CALL,
                 [(200, SEAT_HEALTH)]),
                (b"GET /health HTTP/1.1\r\n" + host + keep
                 + b"Content-Length: 0\r\n"
                 b"Content-Length: 9\r\n\r\n" + CALL,
                 [(200, SEAT_HEALTH)]),
                (declared(b"POST /nope HTTP/1.1\r\n"
                          + host + keep, CALL),
                 [(404, NOT_FOUND)]),
                (declared(b"POST /call HTTP/1.1\r\n"
                          + host + keep, CALL),
                 [(403, SEAT_403)]),
                (declared(b"PUT /health HTTP/1.1\r\n"
                          + host + keep, CALL),
                 [(501, None)]),
                (b"DELETE /health HTTP/1.1\r\n" + host
                 + keep + b"\r\n",
                 [(501, None)]),
                # Residual: HTTP/1.0 closes every
                # connection, so bodyless legs that
                # would keep alive on server.py end
                # after one response here.
                (b"POST /nope HTTP/1.1\r\n" + host + keep
                 + b"Content-Length: 0\r\n\r\n"
                 b"GET /health HTTP/1.1\r\n" + host
                 + keep + b"\r\n",
                 [(404, NOT_FOUND)]),
                (b"GET /health HTTP/1.1\r\n" + host + keep
                 + b"Content-Length: 0\r\n\r\n"
                 b"GET /health HTTP/1.1\r\n" + host
                 + b"Connection: close\r\n\r\n",
                 [(200, SEAT_HEALTH)]),
            ]
            for req, want in legs:
                resps = expect_leg(port, req, want)
                check(resps[0]["version"] == "0",
                      "seat version %r (residual)"
                      % resps[0]["version"])
                check(dcalls == [],
                      "smuggled driver ran %r"
                      % (dcalls,))
        finally:
            httpd.shutdown()
            httpd.server_close()
        # Configured /call: framing refusals close,
        # smuggled call never runs, legal call does.
        httpd, port = seat_server(
            "/nonexistent/driver.json")
        try:
            legs = [
                (b"POST /call HTTP/1.1\r\n" + host + keep
                 + b"Transfer-Encoding: chunked\r\n\r\n"
                 b"0\r\n\r\n",
                 [(400, SEAT_400)]),
                (b"POST /call HTTP/1.1\r\n" + host + keep
                 + b"Content-Length: banana\r\n\r\n"
                 + CALL,
                 [(400, SEAT_400)]),
                (b"POST /call HTTP/1.1\r\n" + host + keep
                 + b"Content-Length: %d\r\n"
                 % len(CALL_BODY)
                 + b"Content-Length: %d\r\n\r\n"
                 % len(CALL_BODY) + CALL_BODY,
                 [(400, SEAT_400)]),
                (declared(b"GET /health HTTP/1.1\r\n"
                          + host + keep, CALL),
                 [(200, SEAT_HEALTH)]),
            ]
            for req, want in legs:
                expect_leg(port, req, want)
                check(dcalls == [],
                      "refused/smuggled driver ran %r"
                      % (dcalls,))
            expect_leg(
                port, CALL,
                [(200, b'{"ok": true, "tool": "ping", '
                       b'"text": "driver-ok", '
                       b'"is_error": false}')])
            check(dcalls == [("/nonexistent/driver.json",
                              "ping", {})],
                  "legal driver call %r" % (dcalls,))
        finally:
            httpd.shutdown()
            httpd.server_close()
    finally:
        seat_feed.call_driver = orig_driver
    check(seat_feed.call_driver is orig_driver,
          "driver stub not restored")


def main():
    test_negative_control()
    test_helper_shapes()
    test_server_routes()
    test_seat_feed_routes()
    print("test_unread_body_keepalive_validators: "
          "PASS (%d checks)" % CHECKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
