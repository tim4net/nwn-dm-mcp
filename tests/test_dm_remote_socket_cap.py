#!/usr/bin/env python3
"""dm_remote socket line caps (#107): the daemon socket
is newline-framed JSON both ways, but both read loops
buffered until a newline with no cap -- and the daemon
side with no timeout. A client streaming bytes without
a newline grew the daemon buffer without bound and
parked its thread (the seat session lives in that
daemon); a reply doing the same grew the caller.
Requests cap at the 1 MiB the HTTP and seat_feed
surfaces already enforce, replies at 16 MiB; over-cap
refuses with driver_error / DriverError instead of
buffering, and legal lines are unchanged.

Run: python3 tests/test_dm_remote_socket_cap.py
"""
import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote")


def test_read_line_capped():
    # At-cap line is accepted whole.
    a, b = socket.socketpair()
    a.sendall(b"x" * 63 + b"\n")
    assert dm_remote._read_line_capped(b, 64) == \
        b"x" * 63 + b"\n"
    a.close()
    b.close()
    # Over-cap with no newline refuses instead of
    # buffering the stream.
    a, b = socket.socketpair()
    a.sendall(b"x" * 200)
    try:
        dm_remote._read_line_capped(b, 64)
    except dm_remote.DriverError as e:
        assert "exceeds 64" in str(e), e
    else:
        raise AssertionError("over-cap line accepted")
    a.close()
    b.close()
    # EOF on a partial line still returns what arrived,
    # the pre-cap shape callers parse-or-refuse on.
    a, b = socket.socketpair()
    a.sendall(b"partial")
    a.close()
    assert dm_remote._read_line_capped(b, 64) == b"partial"
    b.close()


def client_roundtrip(d, payload):
    a, b = socket.socketpair()
    a.settimeout(10)
    a.sendall(payload)
    d._client(b)
    data = b""
    while not data.endswith(b"\n"):
        chunk = a.recv(65536)
        if not chunk:
            break
        data += chunk
    a.close()
    return json.loads(data.decode("utf-8"))


def test_daemon_client_cap():
    d = dm_remote.Daemon({"state_dir": "/tmp"})
    old = dm_remote.MAX_REQUEST_LINE_BYTES
    dm_remote.MAX_REQUEST_LINE_BYTES = 64
    try:
        # Over-cap request: driver_error, no dispatch,
        # no unbounded buffer.
        resp = client_roundtrip(d, b"x" * 200)
        assert "exceeds 64" in resp["driver_error"], resp
        # Legal request under the cap still answers.
        resp = client_roundtrip(
            d, json.dumps({"op": "ping"}).encode() + b"\n")
        assert resp["driver"] == "ok", resp
    finally:
        dm_remote.MAX_REQUEST_LINE_BYTES = old


def fake_daemon(state_dir, reply):
    srv = socket.socket(socket.AF_UNIX,
                        socket.SOCK_STREAM)
    srv.bind(os.path.join(state_dir, "driver.sock"))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
        conn.sendall(reply)
        conn.close()
        srv.close()

    threading.Thread(target=serve, daemon=True).start()


def test_send_op_cap():
    old = dm_remote.MAX_REPLY_LINE_BYTES
    dm_remote.MAX_REPLY_LINE_BYTES = 64
    try:
        with tempfile.TemporaryDirectory() as td:
            fake_daemon(td, b"x" * 200 + b"\n")
            try:
                dm_remote.send_op(
                    {"state_dir": td}, {"op": "ping"},
                    timeout=10)
            except dm_remote.DriverError as e:
                assert "exceeds 64" in str(e), e
            else:
                raise AssertionError(
                    "over-cap reply accepted")
        with tempfile.TemporaryDirectory() as td:
            fake_daemon(
                td, json.dumps({"driver": "ok"}).encode()
                + b"\n")
            resp = dm_remote.send_op(
                {"state_dir": td}, {"op": "ping"},
                timeout=10)
            assert resp == {"driver": "ok"}, resp
    finally:
        dm_remote.MAX_REPLY_LINE_BYTES = old


def main():
    test_read_line_capped()
    test_daemon_client_cap()
    test_send_op_cap()
    print("dm_remote socket cap OK")


if __name__ == "__main__":
    main()
