#!/usr/bin/env python3
"""dm_remote response-slot leak (#107): Daemon.request
popped its responses slot only on the success path.
The timeout raise and the stdin write-failure raise
both skipped the pop, leaking one entry per failed
call for the life of the long-lived daemon (call_tool
ids are monotonic, so nothing ever reclaimed them),
and the reader appended every duplicate reply for an
id into the slot buffer without bound - each line up
to the 16 MiB reply cap - in the window before the
caller popped it, and forever in a leaked slot. Every
exit path now releases the slot, and the first reply
for an id wins; duplicates are dropped.

Run: python3 tests/test_dm_remote_slot_leak.py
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
dm_remote.REQUEST_TIMEOUT = 0.05


class FakeProc:
    def __init__(self, fail=False):
        self.stdin = io.BytesIO()
        if fail:
            def boom(data):
                raise BrokenPipeError("gone")
            self.stdin.write = boom


def test_timeout_releases_slot():
    d = dm_remote.Daemon({})
    d.proc = FakeProc()
    for i in range(3):
        try:
            d.request({"jsonrpc": "2.0", "id": 100 + i,
                       "method": "tools/call"})
        except dm_remote.DriverError:
            pass
        else:
            raise AssertionError("timeout not raised")
    assert d.responses == {}, d.responses
    # A timed-out id is free again, not stranded as
    # "already in flight" by its own leaked slot.
    try:
        d.request({"jsonrpc": "2.0", "id": 100,
                   "method": "tools/call"})
    except dm_remote.DriverError as e:
        assert "already in flight" not in str(e), e
    assert d.responses == {}, d.responses


def test_write_failure_releases_slot():
    d = dm_remote.Daemon({})
    d.proc = FakeProc(fail=True)
    try:
        d.request({"jsonrpc": "2.0", "id": 7,
                   "method": "tools/call"})
    except dm_remote.DriverError as e:
        assert "stdin closed" in str(e), e
    else:
        raise AssertionError("write failure not raised")
    assert d.responses == {}, d.responses


def test_duplicate_replies_not_buffered():
    d = dm_remote.Daemon({})
    proc = FakeProc()
    proc.stdout = io.BytesIO(b"".join(
        json.dumps({"jsonrpc": "2.0", "id": 5,
                    "result": i}).encode() + b"\n"
        for i in range(1000)))
    d.proc = proc
    event = threading.Event()
    buf = []
    d.responses[dm_remote._rpc_slot_key(5)] = (event, buf)
    t = threading.Thread(target=d._reader, daemon=True)
    t.start()
    t.join(5)
    assert event.is_set()
    # First reply wins; the other 999 are dropped.
    assert buf == [{"jsonrpc": "2.0", "id": 5,
                    "result": 0}], len(buf)


def main():
    test_timeout_releases_slot()
    test_write_failure_releases_slot()
    test_duplicate_replies_not_buffered()
    print("dm_remote slot leak OK")


if __name__ == "__main__":
    main()
