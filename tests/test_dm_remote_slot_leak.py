#!/usr/bin/env python3
"""dm_remote response-slot leak (#107; audit #579):
Daemon.request popped its responses slot only on the
success path. The timeout raise and the stdin
write-failure raise both skipped the pop, leaking one
entry per failed call for the life of the long-lived
daemon (call_tool ids are monotonic, so nothing ever
reclaimed them), and the reader appended every
duplicate reply for an id into the slot buffer without
bound - each line up to the 16 MiB reply cap - in the
window before the caller popped it, and forever in a
leaked slot. Every exit path now releases the slot,
and the first reply for an id wins; duplicates are
dropped.

Audit #579 hardening: counted check() verdict that
survives -O (no bare assert carries a verdict);
shipped REQUEST_TIMEOUT / MAX_REPLY_LINE_BYTES /
MALFORMED_REPLY_GRACE defaults pinned by value before
any patching and restored after; timeout leg pins the
exact message, the queued-bytes golden, flush count
and bounded elapsed; id-reuse leg else-raises with
the exact timeout message; write-failure matrix
(write/flush x BrokenPipeError/OSError plus
partial-write-then-fail) with exact message and a
pre-existing foreign slot preserved identity- and
content-exact on every exit leg; success, malformed
fast-fail, dead re-check, early-dead, already-in-
flight, invalid-id, non-object and empty-buf
closed-session exit legs each pin slot release or
preservation; duplicate leg registers through
request() itself, interleaves other-id, notification,
server-request, bool-id and malformed lines between
1000 duplicates plus a just-under-cap duplicate,
first-wins across int/str/float/null id slots, and
pins reader thread completion and EOF dead state;
over-cap line between duplicates refused with resync
at a patched cap; deterministic pop-between-replies
leg; reader-driven late reply after a real timeout
lands nowhere.

Residuals pinned, not endorsed: a real started
daemon (SSH subprocess, serving flag, reader thread
ownership from start_server) is not driven - Daemon
is constructed directly with fakes; the duplicate
near the cap is just under 16 MiB, not exactly at
it; the pop race is sequenced deterministically
between replies, not truly simultaneous; after EOF
the dead reason refuses id reuse, so reuse is only
witnessed pre-EOF.

Run: python3 tests/test_dm_remote_slot_leak.py
(plain and -O must report the identical check count)
"""
import importlib.util
import io
import json
import os
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check %d failed: %s" % (CHECKS[0], msg))


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote")

# Shipped defaults pinned before any patching.
check(dm_remote.REQUEST_TIMEOUT == 180.0,
      "shipped REQUEST_TIMEOUT %r"
      % dm_remote.REQUEST_TIMEOUT)
check(dm_remote.MAX_REPLY_LINE_BYTES
      == 16 * 1024 * 1024,
      "shipped MAX_REPLY_LINE_BYTES %r"
      % dm_remote.MAX_REPLY_LINE_BYTES)
check(dm_remote.MALFORMED_REPLY_GRACE == 5.0,
      "shipped MALFORMED_REPLY_GRACE %r"
      % dm_remote.MALFORMED_REPLY_GRACE)
dm_remote.REQUEST_TIMEOUT = 0.05

TIMEOUT_MSG = "no response to tools/call within 0 s"
FOREIGN_ID = 999001


class RecordingStdin:
    """stdin fake recording every write/flush, with
    selectable failure shapes."""

    def __init__(self, mode=None, on_write=None):
        self.mode = mode
        self.on_write = on_write
        self.writes = []
        self.flushes = 0

    def write(self, data):
        if self.mode == "write-broken-pipe":
            raise BrokenPipeError("gone")
        if self.mode == "write-oserror":
            raise OSError("disk gone")
        if self.mode == "partial-then-fail":
            self.writes.append(data[:5])
            raise BrokenPipeError("gone mid-write")
        self.writes.append(data)
        if self.on_write is not None:
            self.on_write(data)
        return len(data)

    def flush(self):
        self.flushes += 1
        if self.mode == "flush-broken-pipe":
            raise BrokenPipeError("gone")
        if self.mode == "flush-oserror":
            raise OSError("disk gone")


class ScriptedStdout:
    """Blocking line source the test feeds explicitly,
    so reader/request ordering is deterministic.
    readline honours the size argument like a real
    buffered stream."""

    def __init__(self):
        self.cond = threading.Condition()
        self.lines = []
        self.leftover = b""
        self.eof = False

    def push(self, line):
        with self.cond:
            self.lines.append(line)
            self.cond.notify_all()

    def close(self):
        with self.cond:
            self.eof = True
            self.cond.notify_all()

    def readline(self, size=-1):
        with self.cond:
            while not self.leftover and not self.lines \
                    and not self.eof:
                self.cond.wait(5)
            if not self.leftover:
                if self.lines:
                    self.leftover = self.lines.pop(0)
                else:
                    return b""
            if size is None or size < 0 \
                    or len(self.leftover) <= size:
                out, self.leftover = self.leftover, b""
            else:
                out = self.leftover[:size]
                self.leftover = self.leftover[size:]
            return out


class FakeProc:
    def __init__(self, stdin=None, stdout=None):
        self.stdin = stdin or RecordingStdin()
        self.stdout = stdout


def make_daemon(stdin=None, stdout=None):
    d = dm_remote.Daemon({})
    d.proc = FakeProc(stdin, stdout)
    return d


def plant_foreign(d, fid=FOREIGN_ID):
    event = threading.Event()
    buf = [{"foreign": fid}]
    d.responses[dm_remote._rpc_slot_key(fid)] = \
        (event, buf)
    return event, buf


def check_foreign(d, event, buf, fid=FOREIGN_ID,
                  event_set=False):
    slot = d.responses.get(
        dm_remote._rpc_slot_key(fid))
    check(slot is not None,
          "foreign slot %r evicted" % fid)
    check(slot[0] is event,
          "foreign slot %r event replaced" % fid)
    check(slot[1] is buf,
          "foreign slot %r buf replaced" % fid)
    check(buf == [{"foreign": fid}],
          "foreign slot %r buf mutated: %r"
          % (fid, buf))
    check(event.is_set() == event_set,
          "foreign slot %r event_set=%r want %r"
          % (fid, event.is_set(), event_set))


def expect_driver_error(fn, exact_msg, label):
    try:
        fn()
    except dm_remote.DriverError as e:
        check(str(e) == exact_msg,
              "%s: message %r want %r"
              % (label, str(e), exact_msg))
        return e
    raise AssertionError(
        "%s: DriverError not raised" % label)


def golden(msg):
    return (json.dumps(msg) + "\n").encode()


def wait_registered(d, mid):
    key = dm_remote._rpc_slot_key(mid)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with d.lock:
            if key in d.responses:
                return d.responses[key]
        time.sleep(0.005)
    raise AssertionError(
        "slot for %r never registered" % mid)


def run_request_async(d, msg):
    box = {}

    def target():
        try:
            box["result"] = d.request(msg)
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=target, daemon=True)
    t.start()
    return t, box


def test_timeout_releases_slot():
    stdin = RecordingStdin()
    d = make_daemon(stdin=stdin)
    fevent, fbuf = plant_foreign(d)
    for i in range(3):
        msg = {"jsonrpc": "2.0", "id": 100 + i,
               "method": "tools/call"}
        start = time.monotonic()
        expect_driver_error(
            lambda m=msg: d.request(m),
            TIMEOUT_MSG, "timeout id %d" % (100 + i))
        elapsed = time.monotonic() - start
        check(0.04 <= elapsed < 2.0,
              "timeout elapsed %.3f" % elapsed)
        check(d.responses.keys()
              == {dm_remote._rpc_slot_key(FOREIGN_ID)},
              "timeout left slots %r"
              % list(d.responses))
        check_foreign(d, fevent, fbuf)
    check(stdin.writes == [
        golden({"jsonrpc": "2.0", "id": 100 + i,
                "method": "tools/call"})
        for i in range(3)],
        "queued bytes %r" % stdin.writes)
    check(stdin.flushes == 3,
          "flushes %d want 3" % stdin.flushes)
    # A timed-out id is free again: it times out
    # again with the exact timeout message, never
    # stranded as already-in-flight by a leaked slot.
    msg = {"jsonrpc": "2.0", "id": 100,
           "method": "tools/call"}
    expect_driver_error(
        lambda: d.request(msg), TIMEOUT_MSG,
        "timed-out id reuse")
    check(stdin.writes[-1] == golden(msg),
          "reuse queued bytes %r" % stdin.writes[-1])
    check(stdin.flushes == 4,
          "flushes %d want 4" % stdin.flushes)
    check_foreign(d, fevent, fbuf)


def test_write_failure_matrix():
    shapes = [
        ("write-broken-pipe", 0, 0),
        ("write-oserror", 0, 0),
        ("partial-then-fail", 1, 0),
        ("flush-broken-pipe", 1, 1),
        ("flush-oserror", 1, 1),
    ]
    for mode, want_writes, want_flushes in shapes:
        stdin = RecordingStdin(mode=mode)
        d = make_daemon(stdin=stdin)
        fevent, fbuf = plant_foreign(d)
        msg = {"jsonrpc": "2.0", "id": 7,
               "method": "tools/call"}
        expect_driver_error(
            lambda: d.request(msg),
            "server stdin closed", mode)
        check(len(stdin.writes) == want_writes,
              "%s writes %r" % (mode, stdin.writes))
        if mode == "partial-then-fail":
            check(stdin.writes == [golden(msg)[:5]],
                  "partial bytes %r" % stdin.writes)
        elif want_writes:
            check(stdin.writes == [golden(msg)],
                  "%s queued bytes %r"
                  % (mode, stdin.writes))
        check(stdin.flushes == want_flushes,
              "%s flushes %d want %d"
              % (mode, stdin.flushes, want_flushes))
        check(dm_remote._rpc_slot_key(7)
              not in d.responses,
              "%s slot leaked" % mode)
        check_foreign(d, fevent, fbuf)


def test_success_and_late_duplicate():
    stdout = ScriptedStdout()
    stdin = RecordingStdin()
    d = make_daemon(stdin=stdin, stdout=stdout)
    fevent, fbuf = plant_foreign(d)
    msg = {"jsonrpc": "2.0", "id": 11,
           "method": "tools/call"}
    reader = threading.Thread(
        target=d._reader, daemon=True)
    reader.start()
    t, box = run_request_async(d, msg)
    wait_registered(d, 11)
    reply = {"jsonrpc": "2.0", "id": 11,
             "result": {"ok": True}}
    stdout.push(json.dumps(reply).encode() + b"\n")
    t.join(5)
    check(not t.is_alive(), "success request wedged")
    check(box.get("result") == reply,
          "success result %r" % box)
    check(stdin.writes == [golden(msg)],
          "success queued bytes %r" % stdin.writes)
    check(stdin.flushes == 1,
          "success flushes %d" % stdin.flushes)
    check(dm_remote._rpc_slot_key(11)
          not in d.responses,
          "success slot not popped")
    # Late duplicate after the pop lands nowhere.
    stdout.push(json.dumps(
        {"jsonrpc": "2.0", "id": 11,
         "result": {"ok": False}}).encode() + b"\n")
    stdout.close()
    reader.join(5)
    check(not reader.is_alive(), "reader wedged")
    check(d.dead == "server process ended",
          "EOF dead %r" % d.dead)
    check(list(d.responses)
          == [dm_remote._rpc_slot_key(FOREIGN_ID)],
          "late duplicate buffered: %r"
          % list(d.responses))
    check_foreign(d, fevent, fbuf, event_set=True)
    check(d.last_rx is not None, "last_rx not stamped")


def test_malformed_fast_fail():
    stdout = ScriptedStdout()
    d = make_daemon(stdout=stdout)
    fevent, fbuf = plant_foreign(d)
    dm_remote.REQUEST_TIMEOUT = 5.0
    dm_remote.MALFORMED_REPLY_GRACE = 0.05
    try:
        reader = threading.Thread(
            target=d._reader, daemon=True)
        reader.start()
        msg = {"jsonrpc": "2.0", "id": 21,
               "method": "tools/call"}
        start = time.monotonic()
        t, box = run_request_async(d, msg)
        wait_registered(d, 21)
        stdout.push(b"this is not json\n")
        t.join(5)
        elapsed = time.monotonic() - start
        check(not t.is_alive(), "malformed wedged")
        err = box.get("error")
        check(isinstance(err, dm_remote.DriverError),
              "malformed error %r" % box)
        check(str(err) == "malformed reply from "
              "server to tools/call",
              "malformed message %r" % str(err))
        check(elapsed < 3.0,
              "malformed elapsed %.3f" % elapsed)
        check(dm_remote._rpc_slot_key(21)
              not in d.responses,
              "malformed slot leaked")
        check_foreign(d, fevent, fbuf)
        stdout.close()
        reader.join(5)
        check(not reader.is_alive(), "reader wedged")
        check(d.dead == "server process ended",
              "EOF dead %r" % d.dead)
    finally:
        dm_remote.REQUEST_TIMEOUT = 0.05
        dm_remote.MALFORMED_REPLY_GRACE = 5.0


def test_dead_and_refusal_exits():
    # Early dead: refused before registration/write.
    stdin = RecordingStdin()
    d = make_daemon(stdin=stdin)
    fevent, fbuf = plant_foreign(d)
    d.dead = "server process ended"
    expect_driver_error(
        lambda: d.request(
            {"jsonrpc": "2.0", "id": 31,
             "method": "tools/call"}),
        "server process ended", "early dead")
    check(stdin.writes == [] and stdin.flushes == 0,
          "early dead wrote %r" % stdin.writes)
    check_foreign(d, fevent, fbuf)

    # Dead re-check: dead lands between the early
    # check and registration (patched slot key sets
    # it deterministically); slot removed, no write.
    stdin = RecordingStdin()
    d = make_daemon(stdin=stdin)
    fevent, fbuf = plant_foreign(d)
    real_key = dm_remote._rpc_slot_key

    def dying_key(mid):
        d.dead = "server process ended"
        return real_key(mid)

    dm_remote._rpc_slot_key = dying_key
    try:
        expect_driver_error(
            lambda: d.request(
                {"jsonrpc": "2.0", "id": 32,
                 "method": "tools/call"}),
            "server process ended", "dead re-check")
    finally:
        dm_remote._rpc_slot_key = real_key
    check(real_key(32) not in d.responses,
          "dead re-check slot leaked")
    check(stdin.writes == [] and stdin.flushes == 0,
          "dead re-check wrote %r" % stdin.writes)
    check_foreign(d, fevent, fbuf)

    # Invalid id and non-object message: refused
    # before registration/write, foreign preserved.
    for bad, exact in [
            ({"jsonrpc": "2.0", "id": True,
              "method": "tools/call"},
             "rpc id must be a string, number, "
             "or null"),
            ({"jsonrpc": "2.0", "id": [1],
              "method": "tools/call"},
             "rpc id must be a string, number, "
             "or null"),
            (["not", "a", "dict"],
             "rpc message must be a JSON object")]:
        stdin = RecordingStdin()
        d = make_daemon(stdin=stdin)
        fevent, fbuf = plant_foreign(d)
        expect_driver_error(
            lambda b=bad: d.request(b), exact,
            "refusal %r" % (bad,))
        check(stdin.writes == []
              and stdin.flushes == 0,
              "refusal wrote %r" % stdin.writes)
        check_foreign(d, fevent, fbuf)


def test_already_in_flight_and_id_types():
    stdin = RecordingStdin()
    d = make_daemon(stdin=stdin)
    fevent, fbuf = plant_foreign(d)
    orig_event, orig_buf = plant_foreign(d, fid=42)
    expect_driver_error(
        lambda: d.request(
            {"jsonrpc": "2.0", "id": 42,
             "method": "tools/call"}),
        "rpc id 42 already in flight",
        "already in flight")
    check(stdin.writes == [] and stdin.flushes == 0,
          "already-in-flight wrote %r" % stdin.writes)
    check_foreign(d, orig_event, orig_buf, fid=42)
    check_foreign(d, fevent, fbuf)
    # Type-tagged keys: 42.0, "42" and null are
    # distinct slots from int 42; each times out
    # cleanly and releases only its own slot.
    for mid in (42.0, "42", None):
        expect_driver_error(
            lambda m=mid: d.request(
                {"jsonrpc": "2.0", "id": m,
                 "method": "tools/call"}),
            TIMEOUT_MSG, "id type %r" % (mid,))
        check(dm_remote._rpc_slot_key(mid)
              not in d.responses,
              "id type %r slot leaked" % (mid,))
        check_foreign(d, orig_event, orig_buf, fid=42)
        check_foreign(d, fevent, fbuf)


def test_empty_buf_closed_session():
    # Event woken with empty buf and no dead reason:
    # the write side-effect wakes our own slot.
    holder = {}

    def wake(data):
        d = holder["d"]
        for event, _buf in list(d.responses.values()):
            event.set()

    stdin = RecordingStdin(on_write=wake)
    d = make_daemon(stdin=stdin)
    holder["d"] = d
    fevent, fbuf = plant_foreign(d)
    # Foreign event would be woken by the fake too;
    # re-plant after is impossible mid-request, so
    # pin buf/identity and accept its event set.
    expect_driver_error(
        lambda: d.request(
            {"jsonrpc": "2.0", "id": 51,
             "method": "tools/call"}),
        "server closed the session", "empty buf")
    check(dm_remote._rpc_slot_key(51)
          not in d.responses,
          "empty-buf slot leaked")
    check_foreign(d, fevent, fbuf, event_set=True)
    check(d.dead is None, "dead set %r" % d.dead)

    # Same wake with a dead reason: dead wins.
    def wake_dead(data):
        d2.dead = "server process ended"
        for event, _buf in list(
                d2.responses.values()):
            event.set()

    stdin = RecordingStdin(on_write=wake_dead)
    d2 = make_daemon(stdin=stdin)
    fevent, fbuf = plant_foreign(d2)
    expect_driver_error(
        lambda: d2.request(
            {"jsonrpc": "2.0", "id": 52,
             "method": "tools/call"}),
        "server process ended", "empty buf dead")
    check(dm_remote._rpc_slot_key(52)
          not in d2.responses,
          "empty-buf-dead slot leaked")
    check_foreign(d2, fevent, fbuf, event_set=True)


def test_duplicate_replies_not_buffered():
    stdout = ScriptedStdout()
    d = make_daemon(stdout=stdout)
    fevent, fbuf = plant_foreign(d)
    # Planted slots for interleaved / id-type legs.
    planted = {}
    for fid in (6, "5", 5.0, None):
        event = threading.Event()
        buf = []
        d.responses[dm_remote._rpc_slot_key(fid)] = \
            (event, buf)
        planted[fid] = (event, buf)
    reader = threading.Thread(
        target=d._reader, daemon=True)
    reader.start()
    msg = {"jsonrpc": "2.0", "id": 5,
           "method": "tools/call"}
    t, box = run_request_async(d, msg)
    wait_registered(d, 5)

    def line(obj):
        return json.dumps(obj).encode() + b"\n"

    first = {"jsonrpc": "2.0", "id": 5,
             "result": {"n": 0}}
    stdout.push(line(first))
    stdout.push(b"garbage between duplicates\n")
    stdout.push(line(
        {"jsonrpc": "2.0",
         "method": "notifications/progress",
         "params": {"id": 5}}))
    stdout.push(line(
        {"jsonrpc": "2.0", "id": 5,
         "method": "sampling/createMessage",
         "params": {}}))
    stdout.push(line(
        {"jsonrpc": "2.0", "id": True,
         "result": "bool must not land"}))
    stdout.push(line(
        {"jsonrpc": "2.0", "id": 6,
         "result": "six"}))
    for fid, first_result in (("5", "str-first"),
                              (5.0, "float-first"),
                              (None, "null-first")):
        stdout.push(line(
            {"jsonrpc": "2.0", "id": fid,
             "result": first_result}))
        stdout.push(line(
            {"jsonrpc": "2.0", "id": fid,
             "result": "second must drop"}))
    for i in range(1, 1000):
        stdout.push(line(
            {"jsonrpc": "2.0", "id": 5,
             "result": i}))
    # Just-under-cap duplicate: dropped whole.
    big = "x" * (16 * 1024 * 1024 - 4096)
    stdout.push(line(
        {"jsonrpc": "2.0", "id": 5, "result": big}))
    stdout.close()
    t.join(10)
    reader.join(10)
    check(not t.is_alive(), "duplicate request wedged")
    check(not reader.is_alive(),
          "reader did not finish duplicates")
    check(box.get("result") == first,
          "first reply wins: %r" % box)
    check(d.dead == "server process ended",
          "EOF dead %r" % d.dead)
    check(d._malformed_at is not None,
          "malformed stamp missing")
    check(d.last_rx is not None, "last_rx not stamped")
    check(dm_remote._rpc_slot_key(5)
          not in d.responses,
          "duplicate slot not popped by caller")
    want = {6: "six", "5": "str-first",
            5.0: "float-first", None: "null-first"}
    for fid, result in want.items():
        event, buf = planted[fid]
        check(buf == [{"jsonrpc": "2.0", "id": fid,
                       "result": result}],
              "slot %r buf %r" % (fid, buf))
        check(event.is_set(),
              "slot %r event not set" % (fid,))
    check_foreign(d, fevent, fbuf, event_set=True)


def test_over_cap_between_duplicates():
    stdout = ScriptedStdout()
    d = make_daemon(stdout=stdout)
    fevent, fbuf = plant_foreign(d)
    event = threading.Event()
    buf = []
    d.responses[dm_remote._rpc_slot_key(5)] = \
        (event, buf)
    dm_remote.MAX_REPLY_LINE_BYTES = 128
    try:
        reader = threading.Thread(
            target=d._reader, daemon=True)
        reader.start()
        stdout.push(b"y" * 300 + b"\n")
        stdout.push(json.dumps(
            {"jsonrpc": "2.0", "id": 5,
             "result": 1}).encode() + b"\n")
        stdout.push(json.dumps(
            {"jsonrpc": "2.0", "id": 5,
             "result": 2}).encode() + b"\n")
        stdout.close()
        reader.join(5)
    finally:
        dm_remote.MAX_REPLY_LINE_BYTES = \
            16 * 1024 * 1024
    check(not reader.is_alive(), "reader wedged")
    check(buf == [{"jsonrpc": "2.0", "id": 5,
                   "result": 1}],
          "over-cap resync buf %r" % buf)
    check(event.is_set(), "event not set")
    check(d._malformed_at is not None,
          "over-cap malformed stamp missing")
    check(d.dead == "server process ended",
          "EOF dead %r" % d.dead)
    check_foreign(d, fevent, fbuf, event_set=True)


def test_pop_between_replies():
    stdout = ScriptedStdout()
    d = make_daemon(stdout=stdout)
    event = threading.Event()
    buf = []
    key = dm_remote._rpc_slot_key(5)
    d.responses[key] = (event, buf)
    reader = threading.Thread(
        target=d._reader, daemon=True)
    reader.start()
    stdout.push(json.dumps(
        {"jsonrpc": "2.0", "id": 5,
         "result": 0}).encode() + b"\n")
    check(event.wait(5), "first reply never landed")
    # Caller pops between first and second reply.
    with d.lock:
        del d.responses[key]
    stdout.push(json.dumps(
        {"jsonrpc": "2.0", "id": 5,
         "result": 1}).encode() + b"\n")
    stdout.close()
    reader.join(5)
    check(not reader.is_alive(), "reader wedged")
    check(buf == [{"jsonrpc": "2.0", "id": 5,
                   "result": 0}],
          "pop-race buf %r" % buf)
    check(d.responses == {},
          "pop-race responses %r" % d.responses)
    check(d.dead == "server process ended",
          "EOF dead %r" % d.dead)


def test_late_reply_after_timeout():
    stdin = RecordingStdin()
    stdout = ScriptedStdout()
    d = make_daemon(stdin=stdin, stdout=stdout)
    fevent, fbuf = plant_foreign(d)
    expect_driver_error(
        lambda: d.request(
            {"jsonrpc": "2.0", "id": 61,
             "method": "tools/call"}),
        TIMEOUT_MSG, "pre-late-reply timeout")
    check_foreign(d, fevent, fbuf)
    # The motivating hazard end to end: the late
    # reply arrives into no slot and buffers nowhere.
    reader = threading.Thread(
        target=d._reader, daemon=True)
    reader.start()
    stdout.push(json.dumps(
        {"jsonrpc": "2.0", "id": 61,
         "result": "too late"}).encode() + b"\n")
    stdout.push(json.dumps(
        {"jsonrpc": "2.0", "id": 61,
         "result": "later still"}).encode() + b"\n")
    stdout.close()
    reader.join(5)
    check(not reader.is_alive(), "reader wedged")
    check(list(d.responses)
          == [dm_remote._rpc_slot_key(FOREIGN_ID)],
          "late reply buffered: %r"
          % list(d.responses))
    check(d.dead == "server process ended",
          "EOF dead %r" % d.dead)
    check_foreign(d, fevent, fbuf, event_set=True)
    # Residual pinned: post-EOF reuse is refused by
    # the dead reason, not witnessed as a fresh call.
    expect_driver_error(
        lambda: d.request(
            {"jsonrpc": "2.0", "id": 61,
             "method": "tools/call"}),
        "server process ended", "post-EOF reuse")


def test_wait_false_registers_no_slot():
    stdin = RecordingStdin()
    d = make_daemon(stdin=stdin)
    fevent, fbuf = plant_foreign(d)
    msg = {"jsonrpc": "2.0",
           "method": "notifications/initialized"}
    check(d.request(msg, wait=False) is None,
          "wait=False return not None")
    check(stdin.writes == [golden(msg)],
          "wait=False bytes %r" % stdin.writes)
    check(stdin.flushes == 1,
          "wait=False flushes %d" % stdin.flushes)
    check_foreign(d, fevent, fbuf)


def main():
    try:
        test_timeout_releases_slot()
        test_write_failure_matrix()
        test_success_and_late_duplicate()
        test_malformed_fast_fail()
        test_dead_and_refusal_exits()
        test_already_in_flight_and_id_types()
        test_empty_buf_closed_session()
        test_duplicate_replies_not_buffered()
        test_over_cap_between_duplicates()
        test_pop_between_replies()
        test_late_reply_after_timeout()
        test_wait_false_registers_no_slot()
    finally:
        dm_remote.REQUEST_TIMEOUT = 180.0
        dm_remote.MAX_REPLY_LINE_BYTES = \
            16 * 1024 * 1024
        dm_remote.MALFORMED_REPLY_GRACE = 5.0
    check(dm_remote.REQUEST_TIMEOUT == 180.0,
          "REQUEST_TIMEOUT not restored")
    check(dm_remote.MAX_REPLY_LINE_BYTES
          == 16 * 1024 * 1024,
          "MAX_REPLY_LINE_BYTES not restored")
    check(dm_remote.MALFORMED_REPLY_GRACE == 5.0,
          "MALFORMED_REPLY_GRACE not restored")
    print("dm_remote slot leak OK (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
