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

Run: python3 tests/test_content_length_framing_validators.py
"""
import email
import importlib.util
import json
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
        f = mod._content_length
        assert f(headers()) == 0
        assert f(headers("Content-Length: 0")) == 0
        assert f(headers("Content-Length: 10")) == 10
        assert f(headers("Content-Length: 00010")) == 10
        assert f(headers(
            "Content-Length: 1048576")) == 1048576
        # >4300-digit spellings: int() raised past
        # Python conversion limit even for a legal
        # length in leading zeros, and a huge length
        # refused only by that interpreter limit.
        # Leading zeros of any count stay legal;
        # >18 significant digits refuse in the same
        # shape, pinned by message, not the limit.
        assert f(headers(
            "Content-Length: " + "0" * 5000)) == 0
        assert f(headers(
            "Content-Length: "
            + "0" * 5000 + "10")) == 10
        assert f(headers(
            "Content-Length: "
            + "9" * 18)) == 999999999999999999
        for huge in ("9" * 19, "9" * 5000,
                     "0" * 5000 + "9" * 19):
            try:
                f(headers("Content-Length: " + huge))
            except ValueError as e:
                assert str(e) == \
                    "content-length shape", e
                continue
            raise AssertionError(
                (mod.__name__, len(huge)))
        for bad in (
                ("Content-Length: 2",
                 "Content-Length: 999"),
                ("Content-Length: 10",
                 "Content-Length: 10"),
                ("Content-Length: 1_0",),
                ("Content-Length: +10",),
                ("Content-Length: -1",),
                ("Content-Length: 10.0",),
                ("Content-Length: 1 0",),
                ("Content-Length: 10, 10",),
                ("Content-Length:",),
                ("Content-Length: banana",),
                # Arabic-Indic digits: int() parses
                # them as 10, isdigit() is True; only
                # the isascii() guard refuses them.
                ("Content-Length: \u0661\u0660",),
        ):
            try:
                f(headers(*bad))
            except ValueError:
                continue
            raise AssertionError((mod.__name__, bad))
    print("content-length helper shapes: PASS")


def raw(port, request):
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.sendall(request)
        chunks = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, payload = b"".join(chunks).partition(
        b"\r\n\r\n")
    return int(head.split(b" ", 2)[1]), json.loads(
        payload.decode("utf-8"))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_server_http_framing():
    port = free_port()
    os.environ["NWN_MCP_TOKEN"] = TOKEN
    t = threading.Thread(
        target=server.run_http,
        args=("127.0.0.1", port), daemon=True)
    t.start()
    # Wait for the listener: connecting at once raced
    # the bind and refused on a loaded box.
    import time
    for _ in range(100):
        try:
            code, _doc = raw(
                port, b"GET /health HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Connection: close\r\n\r\n")
            if code == 200:
                break
        except OSError:
            time.sleep(0.05)
    else:
        raise AssertionError("server did not start")
    body = json.dumps(
        {"jsonrpc": "2.0", "id": 7,
         "method": "ping"}).encode("utf-8")
    base = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\n"
            b"Authorization: Bearer "
            + TOKEN.encode("utf-8") + b"\r\n")
    # Duplicate lengths, first one correct: the old
    # code framed by the first and executed ping.
    for framing in (
            b"Content-Length: %d\r\n"
            b"Content-Length: 999\r\n" % len(body),
            b"Content-Length: %d\r\n"
            b"Content-Length: %d\r\n"
            % (len(body), len(body)),
            b"Content-Length: +%d\r\n" % len(body),
            # 5000 significant digits: refused 400,
            # not by the int conversion limit.
            b"Content-Length: " + b"9" * 5000
            + b"\r\n",
    ):
        code, resp = raw(
            port, base + framing + b"\r\n" + body)
        assert code == 400, (framing, code, resp)
        assert resp["error"]["code"] == -32700, resp
    # Underscore spelling of the true length: int()
    # accepted it before, ping executed.
    spelled = str(len(body))
    spelled = spelled[0] + "_" + spelled[1:]
    code, resp = raw(
        port, base
        + b"Content-Length: " + spelled.encode("utf-8")
        + b"\r\n\r\n" + body)
    assert code == 400, (spelled, code, resp)
    # One plain length still executes, leading zeros
    # included.
    code, resp = raw(
        port, base
        + b"Content-Length: 000%d\r\n"
          b"Connection: close\r\n\r\n" % len(body)
        + body)
    assert code == 200 and resp["id"] == 7, resp
    print("server http content-length framing: PASS")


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
            for framing in (
                    b"Content-Length: %d\r\n"
                    b"Content-Length: 999\r\n" % len(body),
                    b"Content-Length: +%d\r\n" % len(body),
                    b"Content-Length: " + b"9" * 5000
                    + b"\r\n",
            ):
                code, doc = raw(
                    port, base + framing + b"\r\n" + body)
                assert code == 400, (framing, code, doc)
                assert doc["ok"] is False, doc
            assert calls == [], calls
            code, doc = raw(
                port, base
                + b"Content-Length: %d\r\n"
                  b"Connection: close\r\n\r\n" % len(body)
                + body)
            assert code == 200 and doc["ok"] is True, doc
            assert calls == [("player_say",
                              {"text": "hi"})], calls
        finally:
            httpd.shutdown()
    finally:
        seat_feed.call_driver = orig
    print("seat_feed content-length framing: PASS")


def main():
    test_helper_shapes()
    test_server_http_framing()
    test_seat_feed_framing()
    print("test_content_length_framing_validators: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
