#!/usr/bin/env python3
"""Residual warts from the #188-#192 read pass (#107):

1. Unimplemented-method 501 unread body: the stdlib
   send_error path sends Connection: close but never
   sets close_connection, so a PUT/DELETE with a body
   on a kept-alive connection left the body to parse
   as the next request (#191 one route over).
2. Duplicate Transfer-Encoding, empty first: the POST
   refusal read headers.get(), which returns the
   FIRST header, so an empty first TE hid a second
   "chunked" and chunk framing was read as the body.
3. Exception/tool echoes: _text (ToolError and
   internal-error text) and seat_feed /call replies
   quoted strings verbatim, so a lone surrogate put
   an undecodable escape on the wire (#190 residual).
4. Bundle cap vs u16 emit mask: MAX_Z_BUNDLE_BYTES
   was 1 MiB while _emit_bundle masked the bundle
   length into the u16 hdr[10:12] field, so a
   64 KiB-1 MiB bundle emitted with a wrapped length
   and the dispatch walk truncated it. The cap is
   now 0xFFFF, and a standalone stream truncated
   after producing exactly the announced bytes
   (adler/end marker missing) is refused instead of
   emitted as whole.

Run: python3 tests/test_residual_warts_validators.py
"""
import importlib.util
import json
import os
import socket
import struct
import sys
import threading
import zlib

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import frame_checksum  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    MAX_Z_BUNDLE_BYTES, NWNSession)


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


seat_feed = load("seat_feed")
TOKEN = "test-token-not-a-real-secret"
SMUGGLED = (b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n")


def raw_all(port, request):
    # The server thread may not be listening yet.
    for _ in range(50):
        try:
            sock = socket.create_connection(
                ("127.0.0.1", port), timeout=10)
            break
        except ConnectionRefusedError:
            threading.Event().wait(0.1)
    else:
        raise ConnectionRefusedError(port)
    with sock as s:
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


def test_echo_sanitized():
    bad = "boom \ud800 tail"
    out = server._text(bad, is_error=True)
    text = out["content"][0]["text"]
    assert "\ud800" not in text and "\ufffd" in text
    json.dumps(out).encode("utf-8")
    # Legal text, astral planes included, unchanged.
    assert server._text("ok \U0001f525")[
        "content"][0]["text"] == "ok \U0001f525"
    reply = seat_feed._safe_echo(
        {"tool": bad, "error": [bad], "n": 1})
    assert "\ud800" not in json.dumps(reply)
    assert reply["n"] == 1
    # Sanitized-key collision: a lone-surrogate key
    # and a literal U+FFFD key both sanitize to
    # U+FFFD; neither entry may be dropped.
    reply = seat_feed._safe_echo(
        {"\ud800": 1, "\ufffd": 2,
         "\ufffd (2)": 3, "nested": {"\udc00": 4,
                                      "\ufffd": 5}})
    assert reply["\ufffd"] == 1, reply
    assert reply["\ufffd (2)"] == 2, reply
    assert reply["\ufffd (2) (2)"] == 3, reply
    assert reply["nested"] == {
        "\ufffd": 4, "\ufffd (2)": 5}, reply
    json.dumps(reply).encode("utf-8")
    print("exception/tool echoes sanitized: PASS")


def test_server_501_and_te():
    port = free_port()
    os.environ["NWN_MCP_TOKEN"] = TOKEN
    t = threading.Thread(
        target=server.run_http,
        args=("127.0.0.1", port), daemon=True)
    t.start()
    # PUT with a declared body that is a second
    # request: only the 501 may come back.
    req = (b"PUT /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           b"Content-Length: %d\r\n\r\n" % len(SMUGGLED)
           + SMUGGLED)
    raw = raw_all(port, req)
    assert responses(raw) == 1, raw
    assert b" 501 " in raw.split(b"\r\n", 1)[0], raw
    # Empty first Transfer-Encoding hiding chunked:
    # refused 400, not framed by Content-Length.
    req = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           b"Authorization: Bearer " + TOKEN.encode()
           + b"\r\nTransfer-Encoding:\r\n"
           b"Transfer-Encoding: chunked\r\n"
           b"Content-Length: 2\r\n\r\n{}")
    raw = raw_all(port, req)
    assert responses(raw) == 1, raw
    assert b" 400 " in raw.split(b"\r\n", 1)[0], raw
    print("server 501 close + duplicate TE: PASS")


def test_seat_feed_501_and_te():
    from http.server import ThreadingHTTPServer
    httpd = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        seat_feed.make_handler(
            "test-seat", "/nonexistent/events.jsonl",
            driver_config="/nonexistent/driver.json"))
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever,
                         daemon=True)
    t.start()
    try:
        keep = b"Connection: keep-alive\r\n"
        req = (b"PUT /call HTTP/1.1\r\n"
               b"Host: 127.0.0.1\r\n" + keep
               + b"Content-Length: %d\r\n\r\n"
               % len(SMUGGLED) + SMUGGLED)
        raw = raw_all(port, req)
        assert responses(raw) == 1, raw
        assert b" 501 " in raw.split(b"\r\n", 1)[0], raw
        req = (b"POST /call HTTP/1.1\r\n"
               b"Host: 127.0.0.1\r\n" + keep
               + b"Transfer-Encoding:\r\n"
               b"Transfer-Encoding: chunked\r\n"
               b"Content-Length: 2\r\n\r\n{}")
        raw = raw_all(port, req)
        assert responses(raw) == 1, raw
        assert b" 400 " in raw.split(b"\r\n", 1)[0], raw
    finally:
        httpd.shutdown()
    print("seat_feed 501 close + duplicate TE: PASS")


def standalone_frame(fid, announced, seg):
    hdr = bytearray(b"\x4d\x00\x00")
    hdr += struct.pack(">H", fid)
    hdr += struct.pack(">H", 0)
    hdr += bytes([0x0E])
    hdr += struct.pack(">H", 1)
    payload = struct.pack("<I", announced) + seg
    hdr += struct.pack(">H", len(payload))
    frame = bytes(hdr) + payload
    csum = frame_checksum(frame)
    return frame[:1] + csum.to_bytes(2, "big") + frame[3:]


def finished_seg(bundle):
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    return comp.compress(bundle) + comp.flush(
        zlib.Z_FINISH)


def expand(announced, seg):
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = sess._expand_compressed(
            standalone_frame(10, announced, seg))
        return sess, out
    finally:
        sess.close()


def test_bundle_cap_and_truncation():
    assert MAX_Z_BUNDLE_BYTES == 0xFFFF
    # Past the u16 field: refused, nothing emitted,
    # even though the bundle inflates exactly.
    bundle = b"P" + bytes([5, 1]) + b"x" * 70000
    sess, out = expand(len(bundle), finished_seg(bundle))
    assert sess.z_messages == 0 and sess.z_errors == 1
    assert bundle not in out
    # Exactly at the field limit: emits whole, header
    # length exact.
    bundle = b"P" + bytes([5, 1]) + b"x" * (
        MAX_Z_BUNDLE_BYTES - 3)
    sess, out = expand(len(bundle), finished_seg(bundle))
    assert sess.z_messages == 1 and sess.z_errors == 0
    # Header bytes pinned, not just payload presence:
    # the u16 length field carries 0xFFFF exactly and
    # the bundle follows the 12-byte header whole.
    assert out[10:12] == b"\xff\xff", out[:12].hex()
    assert out[12:] == bundle
    # Truncated standalone stream: adler cut, output
    # still exactly the announcement - refused.
    bundle = b"P" + bytes([5, 1]) + b"x" * 300
    seg = finished_seg(bundle)
    sess, out = expand(len(bundle), seg[:-4])
    assert sess.z_messages == 0 and sess.z_errors == 1
    assert bundle not in out
    # Whole stream still emits.
    sess, out = expand(len(bundle), seg)
    assert sess.z_messages == 1 and sess.z_errors == 0
    assert bundle in out
    print("bundle u16 cap + truncated stream: PASS")


if __name__ == "__main__":
    test_echo_sanitized()
    test_server_501_and_te()
    test_seat_feed_501_and_te()
    test_bundle_cap_and_truncation()
    print("residual warts validators: PASS")
