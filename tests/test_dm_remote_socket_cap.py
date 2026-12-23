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

Audit #588 hardening: counted check() verdict that
survives -O; shipped caps, their ratio, the client
read timeout and the seat_feed 1 MiB cross-surface
equality pinned by value before any mutation, with
snapshot/restore asserted; cap boundary matrix both
sides of the cap on _read_line_capped, Daemon._client
and send_op (at-cap, cap+1 with and without newline,
exact-cap EOF, empty, CRLF, embedded/pipelined
newline, binary/NUL, over-cap valid JSON); counting
socket pinning recv size, call count, bytes pulled
and unread remainder (the recv overshoot bound);
deadline legs against a fake clock (exceeded before
recv, trickle, completes in time, zero/negative,
timeout=None never settimeout) and timeout-argument
spies on both callers; daemon surface full response
pins with dispatch spies, controlled state_dir,
heartbeat/last-rx ages, connection close, semaphore
release, post-refusal recovery and a concurrent
parked-client leg; send_op captured request bytes,
reply EOF/partial/at-cap matrix and close witness;
bounded harness reads, finally-close and joined
fake-daemon threads; module loaded under a unique
name so neighbour tests cannot share mutated globals.

Residuals pinned, not endorsed: _read_line_capped
checks the cap only after appending a whole
recv(65536) chunk, so one chunk can pull far past
the cap and a pipelined second line arriving in the
same chunk is returned whole (callers then refuse
it as malformed JSON, it is not served); a bare
socket.timeout from recv on deadline expiry
propagates unwrapped, not as DriverError; a partial
reply at EOF without a newline is accepted if it
parses; the cap counts the trailing newline.

Run: python3 tests/test_dm_remote_socket_cap.py
(plain and -O must report the identical check count)
"""
import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def expect_driver_error(fn, exact_msg, label):
    try:
        fn()
    except dm_remote.DriverError as e:
        check(str(e) == exact_msg,
              "%s: %r != %r" % (label, str(e), exact_msg))
    else:
        raise AssertionError(label + ": accepted")


def load(name, unique):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        unique, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[unique] = mod
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote", "dm_remote_socket_cap_ut")
seat_feed = load("seat_feed", "seat_feed_socket_cap_ut")

CAP = 64
EXCEEDS = "socket line exceeds 64 bytes"
DEADLINE = "socket line read deadline exceeded"


def test_shipped_constants():
    check(dm_remote.MAX_REQUEST_LINE_BYTES == 1024 * 1024,
          "request cap value")
    check(dm_remote.MAX_REPLY_LINE_BYTES
          == 16 * 1024 * 1024, "reply cap value")
    check(dm_remote.MAX_REPLY_LINE_BYTES
          == 16 * dm_remote.MAX_REQUEST_LINE_BYTES,
          "reply/request cap ratio")
    check(dm_remote.CLIENT_READ_TIMEOUT == 30.0,
          "client read timeout value")
    check(isinstance(dm_remote.CLIENT_READ_TIMEOUT, float),
          "client read timeout type")
    check(dm_remote.REQUEST_TIMEOUT == 180.0,
          "request timeout value")
    check(dm_remote.MAX_CLIENT_THREADS == 32,
          "client thread bound value")
    # The docstring cross-surface claim, witnessed.
    check(seat_feed.MAX_EVENT_LINE_BYTES
          == dm_remote.MAX_REQUEST_LINE_BYTES,
          "seat_feed event cap equals request cap")
    check(seat_feed.MAX_CALL_BODY_BYTES
          == dm_remote.MAX_REQUEST_LINE_BYTES,
          "seat_feed call body cap equals request cap")


class FakeSock:
    """Counting socket: scripted chunks, records every
    recv size, byte pulled and settimeout call."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.recv_sizes = []
        self.settimeout_calls = []
        self.pulled = 0

    def settimeout(self, value):
        self.settimeout_calls.append(value)

    def recv(self, size):
        self.recv_sizes.append(size)
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if isinstance(chunk, Exception):
            raise chunk
        self.pulled += len(chunk)
        return chunk


def pair_read(payload, cap=CAP, close_sender=False):
    a, b = socket.socketpair()
    try:
        a.settimeout(10)
        b.settimeout(10)
        if payload:
            a.sendall(payload)
        if close_sender:
            a.shutdown(socket.SHUT_WR)
        return dm_remote._read_line_capped(b, cap)
    finally:
        a.close()
        b.close()


def test_read_line_boundary():
    cases = [
        (b"x" * 63 + b"\n", False, b"x" * 63 + b"\n",
         "at-cap with newline accepted whole"),
        (b"\n", False, b"\n", "empty line"),
        (b"hi\r\n", False, b"hi\r\n", "CRLF kept whole"),
        (b"a\x00b\xff\n", False, b"a\x00b\xff\n",
         "binary/NUL kept whole"),
        (b"partial", True, b"partial", "EOF partial"),
        (b"", True, b"", "EOF empty"),
        (b"x" * 64, True, b"x" * 64,
         "exactly cap bytes then EOF"),
        (b"one\ntwo\n", False, b"one\ntwo\n",
         "pipelined second line in one chunk returned "
         "whole (residual)"),
    ]
    for payload, close, want, label in cases:
        got = pair_read(payload, close_sender=close)
        check(got == want, "%s: %r != %r" % (label, got, want))
    refusals = [
        (b"x" * 64 + b"\n", "cap+1 with newline"),
        (b"x" * 65, "cap+1 no newline"),
        (b"x" * 200, "over-cap no newline"),
        (b"x" * 200 + b"\n", "over-cap with newline"),
        (json.dumps({"op": "ping", "pad": "x" * 100})
         .encode() + b"\n", "over-cap valid JSON"),
    ]
    for payload, label in refusals:
        expect_driver_error(
            lambda p=payload: pair_read(p), EXCEEDS, label)


def test_read_line_counting():
    # One big chunk: refused after a single recv, the
    # whole chunk already pulled past the cap (the
    # overshoot bound, pinned not endorsed).
    fake = FakeSock([b"x" * 200, b"unread"])
    expect_driver_error(
        lambda: dm_remote._read_line_capped(fake, CAP),
        EXCEEDS, "single-chunk overshoot")
    check(fake.recv_sizes == [65536], "recv size pinned")
    check(fake.pulled == 200, "bytes pulled counted")
    check(fake.chunks == [b"unread"],
          "unread remainder not pulled")
    check(fake.settimeout_calls == [],
          "timeout=None never settimeout")
    # Trickle chunks: refusal on the chunk crossing cap.
    fake = FakeSock([b"x" * 10] * 10)
    expect_driver_error(
        lambda: dm_remote._read_line_capped(fake, CAP),
        EXCEEDS, "trickle over cap")
    check(len(fake.recv_sizes) == 7,
          "trickle recv calls: %r" % fake.recv_sizes)
    check(fake.pulled == 70, "trickle bytes pulled")
    check(all(s == 65536 for s in fake.recv_sizes),
          "every recv size pinned")
    # Newline in a later chunk stops the read there;
    # chunks after it stay unread.
    fake = FakeSock([b"ab", b"cd\n", b"extra\n"])
    got = dm_remote._read_line_capped(fake, CAP)
    check(got == b"abcd\n", "split line assembled")
    check(fake.chunks == [b"extra\n"],
          "post-newline chunk unread")
    check(fake.pulled == 5, "split bytes pulled")
    # Exactly cap across chunks, then EOF.
    fake = FakeSock([b"x" * 32, b"x" * 32, b""])
    got = dm_remote._read_line_capped(fake, CAP)
    check(got == b"x" * 64, "exact cap across chunks")
    check(len(fake.recv_sizes) == 3, "EOF recv counted")


class FakeClock:
    def __init__(self, values):
        self.values = list(values)

    def monotonic(self):
        return self.values.pop(0)

    def time(self):
        return time.time()


def with_fake_clock(values, fn):
    real = dm_remote.time
    dm_remote.time = FakeClock(values)
    try:
        return fn()
    finally:
        dm_remote.time = real


def test_read_line_deadline():
    # Deadline already passed: refuse before any recv.
    fake = FakeSock([b"hi\n"])
    expect_driver_error(
        lambda: with_fake_clock(
            [100.0, 106.0],
            lambda: dm_remote._read_line_capped(
                fake, CAP, timeout=5.0)),
        DEADLINE, "deadline exceeded before recv")
    check(fake.recv_sizes == [], "no recv past deadline")
    check(fake.settimeout_calls == [],
          "no settimeout past deadline")
    # Zero and negative timeouts refuse the same way.
    for timeout in (0.0, -1.0):
        fake = FakeSock([b"hi\n"])
        expect_driver_error(
            lambda t=timeout, f=fake: with_fake_clock(
                [100.0, 100.0],
                lambda: dm_remote._read_line_capped(
                    f, CAP, timeout=t)),
            DEADLINE, "timeout %r" % timeout)
        check(fake.recv_sizes == [],
              "no recv on timeout %r" % timeout)
    # Trickle: per-recv settimeout carries the remaining
    # absolute budget, then the deadline refuses.
    fake = FakeSock([b"x", b"y", b"z\n"])
    expect_driver_error(
        lambda: with_fake_clock(
            [100.0, 100.0, 102.0, 106.0],
            lambda: dm_remote._read_line_capped(
                fake, CAP, timeout=5.0)),
        DEADLINE, "trickle deadline")
    check(fake.settimeout_calls == [5.0, 3.0],
          "remaining budget per recv: %r"
          % fake.settimeout_calls)
    check(len(fake.recv_sizes) == 2, "trickle recv count")
    # Completes inside the deadline.
    fake = FakeSock([b"hi\n"])
    got = with_fake_clock(
        [100.0, 101.0],
        lambda: dm_remote._read_line_capped(
            fake, CAP, timeout=5.0))
    check(got == b"hi\n", "in-deadline line")
    check(fake.settimeout_calls == [4.0],
          "in-deadline remaining budget")
    # Bare socket.timeout from recv propagates unwrapped
    # (residual, pinned not endorsed).
    fake = FakeSock([socket.timeout("timed out")])
    try:
        with_fake_clock(
            [100.0, 100.0],
            lambda: dm_remote._read_line_capped(
                fake, CAP, timeout=5.0))
    except dm_remote.DriverError:
        raise AssertionError(
            "bare timeout wrapped as DriverError")
    except socket.timeout:
        check(True, "bare socket.timeout propagates")
    else:
        raise AssertionError("bare timeout swallowed")


def read_bounded(sock, limit=65536):
    data = b""
    while not data.endswith(b"\n"):
        chunk = sock.recv(65536)
        if not chunk:
            break
        data += chunk
        check(len(data) <= limit,
              "harness read bound exceeded")
    return data


def client_roundtrip(d, payload, acquired=False):
    a, b = socket.socketpair()
    try:
        a.settimeout(10)
        a.sendall(payload)
        d._client(b, acquired=acquired)
        data = read_bounded(a)
        # Daemon closes its end after one request: the
        # next read is EOF, a second request on the same
        # connection is never served.
        check(a.recv(65536) == b"",
              "daemon connection closed after reply")
        return json.loads(data.decode("utf-8"))
    finally:
        a.close()
        b.close()


def padded_json(obj, total_with_newline):
    base = json.dumps(dict(obj, pad="")).encode()
    pad_len = total_with_newline - 1 - len(base)
    check(pad_len >= 0, "padded_json target too small")
    return json.dumps(
        dict(obj, pad="x" * pad_len)).encode() + b"\n"


def test_daemon_client():
    old_cap = dm_remote.MAX_REQUEST_LINE_BYTES
    old_timeout = dm_remote.CLIENT_READ_TIMEOUT
    dm_remote.MAX_REQUEST_LINE_BYTES = CAP
    try:
        with tempfile.TemporaryDirectory() as td:
            d = dm_remote.Daemon({"state_dir": td})
            dispatched = []
            d.call_tool = lambda name, args: (
                dispatched.append(("call", name, args)),
                {"result": "called"})[1]
            d.request = lambda msg, wait=True: (
                dispatched.append(("rpc", msg, wait)),
                {"result": "rpc"})[1]
            # Timeout/cap wiring spy around the real read.
            seen = []
            real_read = dm_remote._read_line_capped

            def spy_read(sock, cap, timeout=None):
                seen.append((cap, timeout))
                return real_read(sock, cap, timeout=timeout)

            dm_remote._read_line_capped = spy_read
            try:
                # Over-cap, both shapes: exact refusal,
                # nothing dispatched.
                for payload, label in [
                        (b"x" * 200, "no newline"),
                        (b"x" * 200 + b"\n", "with newline"),
                        (padded_json({"op": "ping"}, CAP + 1),
                         "cap+1 valid JSON")]:
                    resp = client_roundtrip(d, payload)
                    check(resp == {"driver_error": EXCEEDS},
                          "daemon over-cap %s: %r"
                          % (label, resp))
                check(dispatched == [],
                      "over-cap dispatched nothing")
                check(seen == [(CAP, old_timeout)] * 3,
                      "daemon read cap/timeout wiring: %r"
                      % seen)
                # Recovery: a fresh legal request after
                # refusals still answers, full ping pin
                # against a controlled state_dir.
                resp = client_roundtrip(
                    d, json.dumps({"op": "ping"}).encode()
                    + b"\n")
                check(set(resp) == {
                    "driver", "server_dead",
                    "daemon_uptime_s", "heartbeat_age_s",
                    "server_last_rx_age_s"},
                    "ping keys: %r" % resp)
                check(resp["driver"] == "ok", "ping driver")
                check(resp["server_dead"] is None,
                      "ping server_dead")
                check(isinstance(resp["daemon_uptime_s"],
                                 float)
                      and 0.0 <= resp["daemon_uptime_s"] < 60,
                      "ping uptime: %r" % resp)
                check(resp["heartbeat_age_s"] is None,
                      "ping heartbeat absent")
                check(resp["server_last_rx_age_s"] is None,
                      "ping last_rx absent")
                # Heartbeat + last_rx ages witnessed.
                with open(os.path.join(td, "heartbeat"),
                          "w") as f:
                    f.write("%d %r" % (os.getpid(),
                                        time.time()))
                d.started = time.time() - 5.0
                d.last_rx = time.time() - 10.0
                resp = client_roundtrip(
                    d, padded_json({"op": "ping"}, CAP))
                check(resp["driver"] == "ok",
                      "at-cap ping accepted")
                check(0.0 <= resp["heartbeat_age_s"] < 5,
                      "heartbeat age: %r" % resp)
                check(9.0 < resp["server_last_rx_age_s"]
                      < 11.0, "last_rx age: %r" % resp)
                check(4.0 < resp["daemon_uptime_s"] < 6.0,
                      "uptime age: %r" % resp)
                # CRLF legal line, dispatch legs exact.
                resp = client_roundtrip(
                    d, json.dumps(
                        {"op": "call", "name": "t",
                         "args": {"a": 1}}).encode()
                    + b"\r\n")
                check(resp == {"result": "called"},
                      "call dispatch resp")
                check(dispatched == [("call", "t",
                                       {"a": 1})],
                      "call dispatch args")
                resp = client_roundtrip(
                    d, json.dumps(
                        {"op": "rpc",
                         "message": {"id": 7}}).encode()
                    + b"\n")
                check(resp == {"result": "rpc"},
                      "rpc dispatch resp")
                check(dispatched[-1] == (
                    "rpc", {"id": 7}, True),
                    "rpc dispatch args")
                # Refusal shapes exact, no dispatch added.
                before = len(dispatched)
                resp = client_roundtrip(d, b"\n")
                check(resp == {"driver_error":
                               "Expecting value: line 2 "
                               "column 1 (char 1)"},
                      "empty line refusal: %r" % resp)
                resp = client_roundtrip(d, b"[1]\n")
                check(resp == {"driver_error":
                               "request must be a JSON "
                               "object"},
                      "non-object refusal: %r" % resp)
                resp = client_roundtrip(
                    d, b'{"op": "bogus"}\n')
                check(resp == {"driver_error":
                               "unknown op: bogus"},
                      "unknown op refusal: %r" % resp)
                check(len(dispatched) == before,
                      "refusals dispatched nothing")
            finally:
                dm_remote._read_line_capped = real_read
            # Semaphore release: exhaust the bound, one
            # acquired client must hand its slot back.
            held = 0
            try:
                while d._client_sem.acquire(blocking=False):
                    held += 1
                check(held == dm_remote.MAX_CLIENT_THREADS,
                      "semaphore bound: %d" % held)
                resp = client_roundtrip(
                    d, json.dumps({"op": "ping"}).encode()
                    + b"\n", acquired=True)
                check(resp["driver"] == "ok",
                      "acquired ping answers")
                check(d._client_sem.acquire(timeout=2),
                      "acquired slot released")
                # The slot just re-acquired is the one
                # _client released, so the release count
                # owed stays at the original bound.
            finally:
                for _ in range(held):
                    d._client_sem.release()
            # Concurrency: a parked partial-line client
            # does not block a second legal client, and
            # its over-cap completion then refuses.
            a1, b1 = socket.socketpair()
            try:
                a1.settimeout(10)
                a1.sendall(b"x" * 10)
                worker = threading.Thread(
                    target=d._client, args=(b1,),
                    daemon=True)
                worker.start()
                time.sleep(0.2)
                check(worker.is_alive(),
                      "parked client thread waiting")
                resp = client_roundtrip(
                    d, json.dumps({"op": "ping"}).encode()
                    + b"\n")
                check(resp["driver"] == "ok",
                      "second client served while first "
                      "parked")
                a1.sendall(b"x" * 200)
                data = read_bounded(a1)
                check(json.loads(data.decode()) == {
                    "driver_error": EXCEEDS},
                    "parked client over-cap refusal")
                worker.join(timeout=10)
                check(not worker.is_alive(),
                      "parked client thread finished")
            finally:
                a1.close()
                b1.close()
    finally:
        dm_remote.MAX_REQUEST_LINE_BYTES = old_cap
    check(dm_remote.MAX_REQUEST_LINE_BYTES == old_cap,
          "request cap restored")
    check(dm_remote.CLIENT_READ_TIMEOUT == old_timeout,
          "client timeout untouched")


def fake_daemon(state_dir, reply, close_after_send=False):
    srv = socket.socket(socket.AF_UNIX,
                        socket.SOCK_STREAM)
    srv.bind(os.path.join(state_dir, "driver.sock"))
    srv.listen(1)
    captured = {"request": None, "errors": [],
                "client_closed": None}

    def serve():
        try:
            conn, _ = srv.accept()
            try:
                conn.settimeout(10)
                data = b""
                while not data.endswith(b"\n"):
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                    if len(data) > 65536:
                        raise AssertionError(
                            "fake daemon read bound")
                captured["request"] = data
                if reply:
                    conn.sendall(reply)
                if close_after_send:
                    conn.shutdown(socket.SHUT_WR)
                else:
                    # Close witness: caller closes its
                    # socket on every path, so this read
                    # sees EOF.
                    captured["client_closed"] = (
                        conn.recv(65536) == b"")
            finally:
                conn.close()
                srv.close()
        except Exception as e:  # surfaced by finish()
            captured["errors"].append(
                "%s: %s" % (type(e).__name__, e))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    captured["thread"] = thread
    return captured


def finish_fake(captured, want_request):
    captured["thread"].join(timeout=10)
    check(not captured["thread"].is_alive(),
          "fake daemon thread joined")
    check(captured["errors"] == [],
          "fake daemon errors: %r" % captured["errors"])
    check(captured["request"] == want_request,
          "captured request bytes: %r != %r"
          % (captured["request"], want_request))


def test_send_op():
    old_cap = dm_remote.MAX_REPLY_LINE_BYTES
    dm_remote.MAX_REPLY_LINE_BYTES = CAP
    op = {"op": "ping"}
    want_req = (json.dumps(op) + "\n").encode()
    try:
        # Timeout wiring spy around the real read.
        seen = []
        real_read = dm_remote._read_line_capped

        def spy_read(sock, cap, timeout=None):
            seen.append((cap, timeout))
            return real_read(sock, cap, timeout=timeout)

        dm_remote._read_line_capped = spy_read
        try:
            legs = [
                (b"x" * 200 + b"\n", False, EXCEEDS,
                 "over-cap with newline"),
                (b"x" * 200, True, EXCEEDS,
                 "over-cap EOF no newline"),
                (padded_json({"driver": "ok"}, CAP + 1),
                 False, EXCEEDS, "cap+1 reply"),
                (b"", True, "daemon sent no reply",
                 "EOF no reply"),
            ]
            for reply, close, msg, label in legs:
                with tempfile.TemporaryDirectory() as td:
                    captured = fake_daemon(
                        td, reply, close_after_send=close)
                    expect_driver_error(
                        lambda td=td: dm_remote.send_op(
                            {"state_dir": td}, op,
                            timeout=10),
                        msg, "send_op " + label)
                    finish_fake(captured, want_req)
                    if not close:
                        check(captured["client_closed"]
                              is True,
                              "send_op close witness "
                              + label)
            check(seen == [(CAP, 10)] * len(legs),
                  "send_op read cap/timeout wiring: %r"
                  % seen)
            # Legal exact reply, at-cap reply, and the
            # partial-at-EOF residual.
            with tempfile.TemporaryDirectory() as td:
                captured = fake_daemon(
                    td, json.dumps(
                        {"driver": "ok"}).encode() + b"\n")
                resp = dm_remote.send_op(
                    {"state_dir": td}, op, timeout=10)
                check(resp == {"driver": "ok"},
                      "legal reply exact")
                finish_fake(captured, want_req)
                check(captured["client_closed"] is True,
                      "legal close witness")
            with tempfile.TemporaryDirectory() as td:
                reply = padded_json({"driver": "ok"}, CAP)
                captured = fake_daemon(td, reply)
                resp = dm_remote.send_op(
                    {"state_dir": td}, op, timeout=10)
                check(resp == json.loads(reply),
                      "at-cap reply accepted whole")
                finish_fake(captured, want_req)
            with tempfile.TemporaryDirectory() as td:
                captured = fake_daemon(
                    td, b'{"driver": "ok"}',
                    close_after_send=True)
                resp = dm_remote.send_op(
                    {"state_dir": td}, op, timeout=10)
                check(resp == {"driver": "ok"},
                      "partial reply at EOF accepted "
                      "(residual)")
                finish_fake(captured, want_req)
            # Malformed partial reply refuses as
            # DriverError, exact message.
            with tempfile.TemporaryDirectory() as td:
                captured = fake_daemon(
                    td, b'{"driver": ',
                    close_after_send=True)
                expect_driver_error(
                    lambda: dm_remote.send_op(
                        {"state_dir": td}, op, timeout=10),
                    "malformed driver response: Expecting "
                    "value: line 1 column 12 (char 11)",
                    "malformed partial reply")
                finish_fake(captured, want_req)
            # Request bytes for a non-trivial op pinned
            # byte for byte.
            op2 = {"op": "call", "name": "t",
                   "args": {"s": "caf\u00e9"}}
            with tempfile.TemporaryDirectory() as td:
                captured = fake_daemon(
                    td, json.dumps(
                        {"driver": "ok"}).encode() + b"\n")
                dm_remote.send_op(
                    {"state_dir": td}, op2, timeout=10)
                finish_fake(
                    captured,
                    (json.dumps(op2) + "\n").encode())
        finally:
            dm_remote._read_line_capped = real_read
    finally:
        dm_remote.MAX_REPLY_LINE_BYTES = old_cap
    check(dm_remote.MAX_REPLY_LINE_BYTES == old_cap,
          "reply cap restored")


def main():
    test_shipped_constants()
    test_read_line_boundary()
    test_read_line_counting()
    test_read_line_deadline()
    test_daemon_client()
    test_send_op()
    print("dm_remote socket cap OK (%d checks)" % CHECKS)


if __name__ == "__main__":
    main()
