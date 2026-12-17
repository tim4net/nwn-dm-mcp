#!/usr/bin/env python3
"""dm_remote server-stdout reader cap (#107): the
daemon reader iterated proc.stdout unbounded, so a
server (or SSH wrapper) streaming bytes without a
newline grew the daemon buffer without limit and
parked the reader behind a line that never ends -
every reply queued after it unread, the caller
timing out on a call that executed. The socket caps
(#180) and the server stdio cap (#181) did not
cover this read. Lines now cap at the 16 MiB reply
cap; an over-cap line is drained in bounded
chunks, skipped like a malformed line, and the
next reply still lands in its slot. Legal lines,
CRLF, and a partial final line at EOF are
unchanged. The drain is itself byte-bounded
(Glimmer wart on #194: the unbounded drain parked
the reader in one call on a newline-less stream),
and only a parsed protocol reply stamps last_rx -
garbage no longer reads as freshly heard from.

Run: python3 tests/test_dm_remote_reader_cap.py
"""
import importlib.util
import io
import json
import os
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


class CountingStream(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.read_bytes = 0

    def readline(self, size=-1):
        chunk = super().readline(size)
        self.read_bytes += len(chunk)
        return chunk


def test_read_server_line():
    read = dm_remote._read_server_line
    # At-cap content, LF and CRLF, is accepted whole.
    assert read(io.BytesIO(b"x" * 64 + b"\n"), 64) == \
        b"x" * 64 + b"\n"
    assert read(io.BytesIO(b"x" * 64 + b"\r\n"), 64) == \
        b"x" * 64 + b"\r\n"
    # EOF on a partial line returns what arrived; a
    # clean EOF returns None.
    assert read(io.BytesIO(b"partial"), 64) == b"partial"
    assert read(io.BytesIO(b""), 64) is None
    # Over-cap whose newline falls inside the drain
    # bound (cap further bytes) refuses in one call
    # and the stream stays in sync for the next line.
    stream = io.BytesIO(b"x" * 100 + b"\nnext\n")
    try:
        read(stream, 64)
    except ValueError as e:
        assert "exceeds 64" in str(e), e
    else:
        raise AssertionError("over-cap line accepted")
    assert read(stream, 64) == b"next\n"
    # Past the drain bound the line is abandoned
    # mid-stream: one call consumes at most the first
    # cap + 2 read plus cap + 1 drained bytes, however
    # long the newline-less garbage runs. The
    # remainder is re-read as further refusals or
    # malformed segments until the newline, then the
    # next line resyncs whole.
    stream = CountingStream(b"x" * 500 + b"\nnext\n")
    try:
        read(stream, 64)
    except ValueError as e:
        assert "exceeds 64" in str(e), e
    else:
        raise AssertionError("over-cap line accepted")
    assert stream.read_bytes <= 66 + 65, \
        stream.read_bytes
    seen = []
    for _ in range(20):
        try:
            line = read(stream, 64)
        except ValueError:
            continue
        if line is None:
            break
        seen.append(line)
        if line == b"next\n":
            break
    assert seen[-1:] == [b"next\n"], seen
    # A newline-less stream is refused in bounded
    # calls, never drained whole in one: each call
    # consumes at most cap + 2 + cap + 1 bytes, and
    # EOF still reads clean at the end.
    stream = CountingStream(b"x" * 200000)
    calls = 0
    while True:
        before = stream.read_bytes
        try:
            line = read(stream, 64)
        except ValueError:
            calls += 1
            assert stream.read_bytes - before <= 131, \
                stream.read_bytes - before
            continue
        assert line is None, line
        break
    assert calls > 100, calls


class FakeProc:
    def __init__(self, data):
        self.stdout = io.BytesIO(data)


def run_reader(data):
    d = dm_remote.Daemon({"state_dir": "/tmp"})
    d.proc = FakeProc(data)
    event = threading.Event()
    buf = []
    key = dm_remote._rpc_slot_key(7)
    d.responses[key] = (event, buf)
    old = dm_remote.MAX_REPLY_LINE_BYTES
    dm_remote.MAX_REPLY_LINE_BYTES = 64
    try:
        d._reader()
    finally:
        dm_remote.MAX_REPLY_LINE_BYTES = old
    return d, event, buf


def test_reader_skips_overcap():
    reply = json.dumps(
        {"jsonrpc": "2.0", "id": 7, "result": {}})
    assert len(reply) <= 64
    # Over-cap line first: skipped, not fatal, and
    # the legal reply after it lands in its slot.
    d, event, buf = run_reader(
        b"x" * 200 + b"\n" + reply.encode() + b"\n")
    assert event.is_set(), buf
    assert buf == [{"jsonrpc": "2.0", "id": 7,
                    "result": {}}], buf
    # EOF after the reply still marks the server
    # ended, the pre-cap shape.
    assert d.dead == "server process ended", d.dead
    # A legal final reply with no trailing newline
    # at EOF still lands.
    d, event, buf = run_reader(reply.encode())
    assert event.is_set() and len(buf) == 1, buf
    # Garbage far past the drain bound is abandoned
    # and re-read in bounded pieces; the reply after
    # its newline still resyncs and lands.
    d, event, buf = run_reader(
        b"x" * 5000 + b"\n" + reply.encode() + b"\n")
    assert event.is_set(), buf
    assert buf == [{"jsonrpc": "2.0", "id": 7,
                    "result": {}}], buf
    # last_rx stamps only on a parsed protocol
    # reply: over-cap and malformed garbage alone
    # leave it unset, so server_last_rx_age_s cannot
    # read fresh on a spewing peer.
    d, event, buf = run_reader(b"x" * 5000 + b"\n")
    assert d.last_rx is None, d.last_rx
    d, event, buf = run_reader(b"not json\n[1, 2]\n")
    assert d.last_rx is None, d.last_rx
    d, event, buf = run_reader(
        b"not json\n" + reply.encode() + b"\n")
    assert d.last_rx is not None
    print("dm_remote reader cap OK")


def main():
    test_read_server_line()
    test_reader_skips_overcap()


if __name__ == "__main__":
    main()
