#!/usr/bin/env python3
"""Unread-body keep-alive poisoning (#107): routes that
never read a request body answered and kept the
connection, so a declared body stayed in the stream and
parsed as the NEXT request. On server.py the entry was
the unauthenticated GET /health (HTTP/1.1 keep-alive by
default); seat_feed had the same hole on GET and on its
POST early refusals (404 wrong path, 403 unconfigured),
which return before the body read the framing refusals
already close for (#178/#189). The smuggled bytes ran
as a request the pooled connection never sent, and
every later reply on that connection desynced by one.

Non-consuming routes now close the connection whenever
a body is declared - any Transfer-Encoding header, or
a Content-Length that is not plain zero (malformed and
duplicate lengths count). Bodyless requests keep
keep-alive exactly as before, on both surfaces.

Run: python3 tests/test_unread_body_keepalive_validators.py
"""
import email
import importlib.util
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


seat_feed = load("seat_feed")
TOKEN = "test-token-not-a-real-secret"


def headers(*lines):
    return email.message_from_string(
        "\n".join(lines) + "\n\n")


def test_helper_shapes():
    for mod in (server, seat_feed):
        f = mod._declared_body
        assert f(headers()) is False
        assert f(headers("Content-Length: 0")) is False
        assert f(headers("Content-Length: 000")) is False
        assert f(headers("Content-Length: 10")) is True
        assert f(headers("Content-Length: 010")) is True
        # Framing nobody here will consume still
        # counts as a declared body.
        assert f(headers("Content-Length: banana")) is True
        assert f(headers("Content-Length: 0",
                         "Content-Length: 9")) is True
        assert f(headers(
            "Transfer-Encoding: chunked")) is True
        assert f(headers("Transfer-Encoding:")) is True
    print("declared-body helper shapes: PASS")


def raw_all(port, request):
    """Send one pipelined byte string; return every
    response byte until the server closes (or a short
    timeout for a kept-alive connection)."""
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.sendall(request)
        s.settimeout(2)
        chunks = []
        try:
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        except socket.timeout:
            pass
    return b"".join(chunks)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def responses(raw):
    return raw.count(b"HTTP/1.")


SMUGGLED = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 2\r\n\r\n{}")


def test_server_get_body():
    port = free_port()
    os.environ["NWN_MCP_TOKEN"] = TOKEN
    t = threading.Thread(
        target=server.run_http,
        args=("127.0.0.1", port), daemon=True)
    t.start()
    # GET /health declaring a body whose bytes are a
    # second request: only the health answer may come
    # back, then the connection closes.
    req = (b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           b"Content-Length: %d\r\n\r\n" % len(SMUGGLED)
           + SMUGGLED)
    raw = raw_all(port, req)
    assert responses(raw) == 1, raw
    assert b" 200 " in raw.split(b"\r\n", 1)[0], raw
    # Same on the GET 404 route, chunked spelling.
    req = (b"GET /nope HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           b"Transfer-Encoding: chunked\r\n\r\n"
           b"2\r\n{}\r\n0\r\n\r\n")
    raw = raw_all(port, req)
    assert responses(raw) == 1, raw
    assert b" 404 " in raw.split(b"\r\n", 1)[0], raw
    # Bodyless GETs keep keep-alive: two pipelined
    # health checks, both answered.
    req = (b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
           b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           b"Connection: close\r\n\r\n")
    raw = raw_all(port, req)
    assert responses(raw) == 2, raw
    print("server GET unread body: PASS")


def test_seat_feed_routes():
    from http.server import ThreadingHTTPServer
    httpd = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        seat_feed.make_handler(
            "test-seat", "/nonexistent/events.jsonl",
            driver_config=None))
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever,
                         daemon=True)
    t.start()
    try:
        keep = b"Connection: keep-alive\r\n"
        # GET /health with a declared body.
        req = (b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
               + keep
               + b"Content-Length: %d\r\n\r\n"
               % len(SMUGGLED) + SMUGGLED)
        raw = raw_all(port, req)
        assert responses(raw) == 1, raw
        assert b" 200 " in raw.split(b"\r\n", 1)[0], raw
        # POST wrong path (404) with a declared body.
        req = (b"POST /nope HTTP/1.1\r\nHost: 127.0.0.1\r\n"
               + keep
               + b"Content-Length: %d\r\n\r\n"
               % len(SMUGGLED) + SMUGGLED)
        raw = raw_all(port, req)
        assert responses(raw) == 1, raw
        assert b" 404 " in raw.split(b"\r\n", 1)[0], raw
        # POST /call unconfigured (403) with a body.
        req = (b"POST /call HTTP/1.1\r\nHost: 127.0.0.1\r\n"
               + keep
               + b"Content-Length: %d\r\n\r\n"
               % len(SMUGGLED) + SMUGGLED)
        raw = raw_all(port, req)
        assert responses(raw) == 1, raw
        assert b" 403 " in raw.split(b"\r\n", 1)[0], raw
        # Bodyless GETs keep keep-alive.
        req = (b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
               + keep + b"\r\n"
               b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
               b"Connection: close\r\n\r\n")
        raw = raw_all(port, req)
        assert responses(raw) == 2, raw
    finally:
        httpd.shutdown()
    print("seat_feed unread body: PASS")


if __name__ == "__main__":
    test_helper_shapes()
    test_server_get_body()
    test_seat_feed_routes()
    print("unread-body keep-alive validators: PASS")
