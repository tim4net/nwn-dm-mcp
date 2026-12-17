#!/usr/bin/env python3
"""Stdio line cap (#107): the stdio transport iterated
sys.stdin unbounded, so a peer streaming bytes without
a newline grew the line buffer without limit and
parked the server -- the one JSON-RPC ingress the
HTTP (#178), seat_feed (#177), and dm_remote socket
(#180) caps did not cover. Lines now cap at the same
1 MiB; an over-cap line is drained in bounded chunks,
refused with the -32700 parse-error shape malformed
JSON already produced, and the next request still
answers. Invalid UTF-8 on a line refuses the same way
instead of killing the loop.

Run: python3 tests/test_stdio_line_cap.py
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402


def test_read_stdio_line():
    read = server._read_stdio_line
    # At-cap content, LF and CRLF, is accepted whole.
    assert read(io.BytesIO(b"x" * 64 + b"\n"), 64) == \
        b"x" * 64 + b"\n"
    assert read(io.BytesIO(b"x" * 64 + b"\r\n"), 64) == \
        b"x" * 64 + b"\r\n"
    # EOF on a partial line returns what arrived; a
    # clean EOF returns None.
    assert read(io.BytesIO(b"partial"), 64) == b"partial"
    assert read(io.BytesIO(b""), 64) is None
    # Over-cap with a newline refuses, and the stream
    # stays in sync for the next line.
    stream = io.BytesIO(b"x" * 200 + b"\nnext\n")
    try:
        read(stream, 64)
    except ValueError as e:
        assert "exceeds 64" in str(e), e
    else:
        raise AssertionError("over-cap line accepted")
    assert read(stream, 64) == b"next\n"
    # Over-cap with no newline at all refuses instead
    # of buffering the stream, then EOF reads clean.
    stream = io.BytesIO(b"x" * 200000)
    try:
        read(stream, 64)
    except ValueError as e:
        assert "exceeds 64" in str(e), e
    else:
        raise AssertionError("newline-less line accepted")
    assert read(stream, 64) is None


class FakeStdin:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)


class FakeSeat:
    def disconnect(self):
        return True


def run_stdio_on(data):
    old_in, old_out = sys.stdin, sys.stdout
    old_cap = server.MAX_STDIO_LINE_BYTES
    old_session, old_player = \
        server.CTX.session, server.CTX.player
    sys.stdin = FakeStdin(data)
    sys.stdout = io.StringIO()
    server.MAX_STDIO_LINE_BYTES = 64
    server.CTX.session = FakeSeat()
    server.CTX.player = FakeSeat()
    try:
        assert server.run_stdio() == 0
        out = sys.stdout.getvalue()
    finally:
        sys.stdin, sys.stdout = old_in, old_out
        server.MAX_STDIO_LINE_BYTES = old_cap
        server.CTX.session = old_session
        server.CTX.player = old_player
    return [json.loads(line) for line in out.splitlines()]


def test_run_stdio_cap():
    ping = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    # Over-cap line: -32700, no dispatch, next legal
    # request still answers.
    resps = run_stdio_on(
        b"x" * 200 + b"\n" + ping.encode() + b"\n")
    assert resps[0]["id"] is None, resps
    assert resps[0]["error"]["code"] == -32700, resps
    assert resps[1] == {"jsonrpc": "2.0", "id": 1,
                        "result": {}}, resps
    # Invalid UTF-8 refuses as a parse error instead of
    # killing the loop; blank lines still skip.
    resps = run_stdio_on(
        b"\n\x80abc\n" + ping.encode() + b"\n")
    assert resps[0]["error"]["code"] == -32700, resps
    assert resps[1]["result"] == {}, resps
    # A final legal line with no trailing newline at
    # EOF still answers.
    resps = run_stdio_on(ping.encode())
    assert resps == [{"jsonrpc": "2.0", "id": 1,
                      "result": {}}], resps


def main():
    test_read_stdio_line()
    test_run_stdio_cap()
    print("stdio line cap OK")


if __name__ == "__main__":
    main()
