#!/usr/bin/env python3
"""Content-Length framing validators (#107): both
HTTP surfaces (server.py transport, seat_feed /call)
read the declared length with
int(headers.get("Content-Length") or 0).
headers.get returns the FIRST of duplicate
headers, so a request carrying two lengths was
framed by whichever came first here while any
other reader of the same bytes could frame it by
the other - the request-smuggling split, with the
leftover bytes parsing as the next request on a
kept-alive connection. int() also accepts
spellings no HTTP peer sends: "1_0", "+10", and
non-ASCII digits all parse as 10, so the framing
this server used was one no strict peer or
intermediary would reproduce.

Refuse duplicate Content-Length headers and any
value that is not plain ASCII digits, in the
parse-error shape each surface already produces
(server 400/-32700, seat_feed 400). A missing
header stays 0, leading zeros stay legal, the
1 MiB caps are unchanged, and seat_feed now closes
the connection on a refusal so an unread body
cannot poison keep-alive (server.py already did).

Hardened for the #607 audit: every verdict goes
through the counted check() helper, which raises
AssertionError explicitly, so no pin is a bare
assert that python3 -O strips and the printed
check count is identical plain and -O (class 1).
Helper refusals pin the exact branch message --
duplicate vs shape -- over a case/whitespace/
fold/non-ASCII-digit matrix (class 2). Both
1 MiB cap constants are pinned and equal, with
at-cap accepted and cap+1 / 18-digit refused on
the wire (class 3). The same framing matrix runs
over BOTH surfaces, since the helper exists as
two hand-copied implementations (class 4).
Refusal and legal legs pin the full response
dict and the response head (class 5); a dispatch
spy proves the server never executes on a
refusal (class 6); pipelined-smuggle and
Transfer-Encoding pairing legs run per surface,
legal keep-alive reuse on the server (HTTP/1.1),
and seat_feed pinned HTTP/1.0 closing every
connection, legal legs included (class 7).
Reads are
bounded in total bytes and overall deadline,
the token env var and call_driver are restored,
and seat_feed shuts down with server_close plus
join (class 8). Neither surface sends a
Connection response header; close is pinned by
EOF after exactly one response, not by header.
The server thread stays daemonized: run_http
exposes no shutdown handle.

Run: python3 tests/test_content_length_framing_validators.py
     python3 -O tests/test_content_length_framing_validators.py
"""
import email
import importlib.util
import json
import os
import socket
import sys
import threading
import time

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


seat_feed = load("seat_feed")
TOKEN = "test-token-not-a-real-secret"
CAP = 1024 * 1024
SERVER_REFUSAL = {
    "jsonrpc": "2.0", "id": None,
    "error": {"code": -32700, "message": "parse error"}}
SEAT_REFUSAL = {
    "ok": False,
    "error": 'body must be JSON '
             '{"tool": str, "args": object}'}


def headers(*lines):
    return email.message_from_string(
        "\n".join(lines) + "\n\n")


def test_helper_shapes():
    # Class 3: shipped caps pinned, and equal.
    check(server.MAX_HTTP_BODY_BYTES == CAP,
          server.MAX_HTTP_BODY_BYTES)
    check(seat_feed.MAX_CALL_BODY_BYTES == CAP,
          seat_feed.MAX_CALL_BODY_BYTES)
    check(server.MAX_HTTP_BODY_BYTES
          == seat_feed.MAX_CALL_BODY_BYTES, "caps differ")
    legal = (
        ((), 0),
        (("Content-Length: 0",), 0),
        (("Content-Length: 10",), 10),
        (("content-length: 10",), 10),
        (("CoNtEnT-LeNgTh: 10",), 10),
        (("Content-Length: 00010",), 10),
        # Padding strip() accepts stays legal, pinned.
        (("Content-Length:   10  ",), 10),
        (("Content-Length:\t10\t",), 10),
        (("Content-Length: 1048576",), CAP),
        # >4300-digit spellings: int() raised past
        # Python conversion limit even for a legal
        # length in leading zeros, and a huge length
        # refused only by that interpreter limit.
        # Leading zeros of any count stay legal.
        (("Content-Length: " + "0" * 5000,), 0),
        (("Content-Length: " + "0" * 5000 + "10",), 10),
        (("Content-Length: " + "9" * 18,),
         999999999999999999),
    )
    dup = "duplicate content-length"
    shape = "content-length shape"
    refused = (
        (("Content-Length: 2",
          "Content-Length: 999"), dup),
        (("Content-Length: 10",
          "Content-Length: 10"), dup),
        (("content-length: 10",
          "Content-Length: 10"), dup),
        (("Content-Length: 10",
          "Content-Length: 10",
          "Content-Length: 10"), dup),
        (("Content-Length:",
          "Content-Length: 10"), dup),
        (("Content-Length: 1_0",), shape),
        (("Content-Length: +10",), shape),
        (("Content-Length: -1",), shape),
        (("Content-Length: 10.0",), shape),
        (("Content-Length: 1 0",), shape),
        (("Content-Length: 1\t0",), shape),
        (("Content-Length: 10, 10",), shape),
        (("Content-Length:",), shape),
        (("Content-Length:    ",), shape),
        (("Content-Length: banana",), shape),
        # Obs-fold continuation: value folds to an
        # internal-whitespace spelling, refused.
        (("Content-Length: 1", " 0"), shape),
        # Non-ASCII digits: int() parses Arabic-Indic
        # and fullwidth as 10, isdigit() is True for
        # superscript two; only the isascii() guard
        # refuses them.
        (("Content-Length: \u0661\u0660",), shape),
        (("Content-Length: \uff11\uff10",), shape),
        (("Content-Length: \u00b2",), shape),
        (("Content-Length: 1\u0660",), shape),
        # >18 significant digits refuse by length,
        # not value: 19 digits starting with 1 too.
        (("Content-Length: " + "9" * 19,), shape),
        (("Content-Length: 1" + "0" * 18,), shape),
        (("Content-Length: " + "9" * 5000,), shape),
        (("Content-Length: " + "0" * 5000
          + "9" * 19,), shape),
    )
    for mod in (server, seat_feed):
        f = mod._content_length
        for lines, want in legal:
            got = f(headers(*lines))
            check(got == want and type(got) is int,
                  (mod.__name__, lines, got))
        for lines, message in refused:
            try:
                f(headers(*lines))
            except ValueError as e:
                check(str(e) == message,
                      (mod.__name__, lines, str(e)))
                continue
            raise AssertionError((mod.__name__, lines))
    print("content-length helper shapes: PASS "
          "(%d checks)" % CHECKS[0])


def parse_head(head, version=b"HTTP/1.1"):
    lines = head.split(b"\r\n")
    parts = lines[0].split(b" ", 2)
    check(len(parts) == 3 and parts[0] == version
          and parts[1].isdigit(),
          ("status line", lines[0]))
    pairs = []
    for line in lines[1:]:
        name, sep, value = line.partition(b":")
        check(bool(sep), ("head line", line))
        pairs.append((name.strip().lower(),
                      value.strip()))
    return int(parts[1]), pairs


def read_all(sock):
    # Bounded total bytes and overall deadline: a
    # trickling peer cannot hang the leg (class 8).
    chunks = []
    total = 0
    deadline = time.monotonic() + 15
    while True:
        if time.monotonic() >= deadline:
            raise AssertionError("read deadline")
        chunk = sock.recv(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > 8 * 1024 * 1024:
            raise AssertionError(("too large", total))
        chunks.append(chunk)
    return b"".join(chunks)


def raw(port, request, version=b"HTTP/1.1"):
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.sendall(request)
        data = read_all(s)
    head, sep, payload = data.partition(b"\r\n\r\n")
    check(bool(sep), ("no head/body split", data[:200]))
    code, pairs = parse_head(head, version)
    # Class 5: response head pinned. No Connection
    # header is sent by either surface; close is
    # proven by EOF in read_all returning.
    head_map = dict(pairs)
    check(head_map.get(b"content-type")
          == b"application/json", pairs)
    check(head_map.get(b"content-length")
          == str(len(payload)).encode("ascii"), pairs)
    check(b"connection" not in head_map, pairs)
    return code, json.loads(payload.decode("utf-8"))


def read_one(sock, buf, version=b"HTTP/1.1"):
    # One response off a kept-alive connection,
    # framed by its Content-Length; returns the
    # parsed response and any buffered remainder.
    deadline = time.monotonic() + 15
    while b"\r\n\r\n" not in buf:
        check(time.monotonic() < deadline,
              "head deadline exceeded")
        chunk = sock.recv(65536)
        check(bool(chunk), "EOF before response head")
        buf += chunk
    head, _, buf = buf.partition(b"\r\n\r\n")
    code, pairs = parse_head(head, version)
    length = int(dict(pairs)[b"content-length"])
    while len(buf) < length:
        if time.monotonic() >= deadline:
            raise AssertionError("body deadline")
        chunk = sock.recv(65536)
        if not chunk:
            raise AssertionError("EOF before body")
        buf += chunk
    payload, buf = buf[:length], buf[length:]
    return code, json.loads(payload.decode("utf-8")), buf


def framing_matrix(body):
    # Class 4: one matrix, both surfaces. Each leg
    # is a framing header block; the body follows.
    n = len(body)
    spelled = str(n)
    spelled = spelled[0] + "_" + spelled[1:]
    return (
        # Duplicate, first correct: old code framed
        # by the first and executed.
        b"Content-Length: %d\r\n"
        b"Content-Length: 999\r\n" % n,
        b"Content-Length: %d\r\n"
        b"Content-Length: %d\r\n" % (n, n),
        b"content-length: %d\r\n"
        b"Content-Length: %d\r\n" % (n, n),
        b"Content-Length: +%d\r\n" % n,
        b"Content-Length: " + spelled.encode("ascii")
        + b"\r\n",
        b"Content-Length:\r\n",
        b"Content-Length: %d, %d\r\n" % (n, n),
        b"Content-Length: %d.0\r\n" % n,
        b"Content-Length: -1\r\n",
        b"Content-Length: banana\r\n",
        "Content-Length: \u0661\u0660\r\n".encode(
            "utf-8"),
        # 5000 significant digits: refused, not by
        # the int conversion limit.
        b"Content-Length: " + b"9" * 5000 + b"\r\n",
        # Cap+1 and an 18-digit length that passes
        # the helper must refuse at the cap check,
        # before any body read (class 3).
        b"Content-Length: %d\r\n" % (CAP + 1),
        b"Content-Length: 999999999999999999\r\n",
        # Transfer-Encoding pairings (class 7): TE
        # with a correct length, and an empty TE
        # hiding a second chunked TE.
        b"Transfer-Encoding: chunked\r\n"
        b"Content-Length: %d\r\n" % n,
        b"Transfer-Encoding:\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"Content-Length: %d\r\n" % n,
        b"Transfer-Encoding: chunked\r\n",
        # Missing header and zero length, body
        # pipelined behind both: framing nobody
        # consumes, refusal closes (class 7).
        b"",
        b"Content-Length: 0\r\n",
    )


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_server_http_framing():
    port = free_port()
    old_token = os.environ.get("NWN_MCP_TOKEN")
    os.environ["NWN_MCP_TOKEN"] = TOKEN
    t = threading.Thread(
        target=server.run_http,
        args=("127.0.0.1", port), daemon=True)
    t.start()
    # Wait for the listener: connecting at once raced
    # the bind and refused on a loaded box. The
    # health body pins identity, so a foreign
    # process winning the free_port race cannot
    # false-start the leg (class 8). Probe checks
    # are uncounted so the printed total is
    # deterministic plain and -O.
    saved_checks = CHECKS[0]
    for _ in range(100):
        try:
            code, doc = raw(
                port, b"GET /health HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Connection: close\r\n\r\n")
            if code == 200 and doc == {"status": "ok"}:
                break
        except (OSError, AssertionError, ValueError):
            time.sleep(0.05)
    else:
        raise AssertionError("server did not start")
    CHECKS[0] = saved_checks
    # Token is captured by run_http at start; restore
    # the env so nothing leaks to later tests.
    if old_token is None:
        os.environ.pop("NWN_MCP_TOKEN", None)
    else:
        os.environ["NWN_MCP_TOKEN"] = old_token
    body = json.dumps(
        {"jsonrpc": "2.0", "id": 7,
         "method": "ping"}).encode("utf-8")
    base = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\n"
            b"Authorization: Bearer "
            + TOKEN.encode("utf-8") + b"\r\n")
    # Class 6: dispatch spy. No refusal may execute.
    dispatched = []
    orig_handle = server._handle

    def spy(msg):
        dispatched.append(msg)
        return orig_handle(msg)

    server._handle = spy
    try:
        for framing in framing_matrix(body):
            code, resp = raw(
                port, base + framing + b"\r\n" + body)
            check(code == 400, (framing, code, resp))
            check(resp == SERVER_REFUSAL, resp)
            check(dispatched == [], dispatched)
        # Pipelined smuggle: refused framing, body,
        # then a full legal second request on the
        # same connection. Exactly one response may
        # come back; the smuggled request must not
        # execute (class 7).
        legal = (base + b"Content-Length: %d\r\n"
                 b"Connection: close\r\n\r\n" % len(body)
                 + body)
        with socket.create_connection(
                ("127.0.0.1", port), timeout=10) as s:
            s.sendall(base
                      + b"Content-Length: %d\r\n"
                        b"Content-Length: 999\r\n"
                        b"\r\n" % len(body)
                      + body + legal)
            data = read_all(s)
        check(data.count(b"HTTP/1.1 ") == 1, data[:400])
        check(dispatched == [], dispatched)
        # One plain length still executes, leading
        # zeros included; full result pinned.
        code, resp = raw(port, legal.replace(
            b"Content-Length: ", b"Content-Length: 000"))
        check(code == 200, resp)
        check(resp == {"jsonrpc": "2.0", "id": 7,
                       "result": {}}, resp)
        check(len(dispatched) == 1, dispatched)
        # At-cap body accepted (class 3): ping JSON
        # padded with trailing whitespace to 1 MiB.
        padded = body + b" " * (CAP - len(body))
        code, resp = raw(
            port, base + b"Content-Length: %d\r\n"
            b"Connection: close\r\n\r\n" % CAP + padded)
        check(code == 200 and resp["id"] == 7, resp)
        check(len(dispatched) == 2, dispatched)
        # Legal keep-alive reuse: two requests, one
        # connection, no Connection: close (class 7).
        with socket.create_connection(
                ("127.0.0.1", port), timeout=10) as s:
            s.sendall(base + b"Content-Length: %d\r\n"
                      b"\r\n" % len(body) + body)
            code, resp, buf = read_one(s, b"")
            check(code == 200 and resp["id"] == 7, resp)
            body2 = json.dumps(
                {"jsonrpc": "2.0", "id": 8,
                 "method": "ping"}).encode("utf-8")
            s.sendall(base + b"Content-Length: %d\r\n"
                      b"Connection: close\r\n\r\n"
                      % len(body2) + body2)
            code, resp, buf = read_one(s, buf)
            check(code == 200 and resp["id"] == 8, resp)
        check(len(dispatched) == 4, dispatched)
    finally:
        server._handle = orig_handle
    print("server http content-length framing: PASS "
          "(%d checks)" % CHECKS[0])


def test_seat_feed_framing():
    calls = []
    orig = seat_feed.call_driver
    seat_feed.call_driver = lambda cfg, tool, args: (
        calls.append((tool, args)) or ("ok", False))
    try:
        from http.server import ThreadingHTTPServer
        httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            seat_feed.make_handler(
                "test-seat", "/nonexistent/events.jsonl",
                driver_config="unused"))
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever,
                             daemon=True)
        t.start()
        try:
            body = json.dumps(
                {"tool": "player_say",
                 "args": {"text": "hi"}}).encode("utf-8")
            base = (b"POST /call HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Content-Type: application/json\r\n")
            for framing in framing_matrix(body):
                code, doc = raw(
                    port, base + framing + b"\r\n" + body,
                    version=b"HTTP/1.0")
                check(code == 400, (framing, code, doc))
                check(doc == SEAT_REFUSAL, doc)
                check(calls == [], calls)
            legal = (base + b"Content-Length: %d\r\n"
                     b"Connection: close\r\n\r\n"
                     % len(body) + body)
            # Pipelined smuggle behind a refusal:
            # exactly one response, no execution.
            with socket.create_connection(
                    ("127.0.0.1", port), timeout=10) as s:
                s.sendall(base
                          + b"Content-Length: %d\r\n"
                            b"Content-Length: 999\r\n"
                            b"\r\n" % len(body)
                          + body + legal)
                data = read_all(s)
            check(data.count(b"HTTP/1.0 ") == 1,
                  data[:400])
            check(calls == [], calls)
            code, doc = raw(port, legal,
                            version=b"HTTP/1.0")
            check(code == 200, doc)
            check(doc == {"ok": True,
                          "tool": "player_say",
                          "text": "ok",
                          "is_error": False}, doc)
            check(calls == [("player_say",
                             {"text": "hi"})], calls)
            # At-cap body accepted (class 3).
            padded = body + b" " * (CAP - len(body))
            code, doc = raw(
                port, base + b"Content-Length: %d\r\n"
                b"Connection: close\r\n\r\n" % CAP
                + padded, version=b"HTTP/1.0")
            check(code == 200 and doc["ok"] is True, doc)
            check(len(calls) == 2, calls)
            # seat_feed sets no protocol_version, so
            # it answers HTTP/1.0 and closes every
            # connection, legal legs included: a
            # second request on the same socket gets
            # EOF, never a second execution (class 7).
            with socket.create_connection(
                    ("127.0.0.1", port), timeout=10) as s:
                s.sendall(base + b"Content-Length: %d\r\n"
                          b"\r\n" % len(body) + body
                          + legal)
                data = read_all(s)
            check(data.count(b"HTTP/1.0 ") == 1,
                  data[:400])
            check(len(calls) == 3, calls)
        finally:
            httpd.shutdown()
            httpd.server_close()
            t.join(timeout=10)
            check(not t.is_alive(), "seat_feed thread")
    finally:
        seat_feed.call_driver = orig
    print("seat_feed content-length framing: PASS "
          "(%d checks)" % CHECKS[0])


def main():
    test_helper_shapes()
    test_server_http_framing()
    test_seat_feed_framing()
    print("test_content_length_framing_validators: "
          "PASS (%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
