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

Audit #586 hardening: counted check() verdict that
survives -O (no bare assert carries a verdict);
shipped 16 MiB cap pinned by value before any
patching, driven at full size direct, and restore
asserted after every patched reader leg; explicit
drain_cap legs (smaller, zero, negative, larger,
past the 65536 chunk) with exact consumption;
cap-1/cap/cap+1 boundary matrix across LF, CRLF,
EOF-partial and bare-CR endings plus empty and
lone-CRLF lines; exact drain consumption, refusal
counts, intermediate resync segments, and the
size argument and returned length of every
readline call; full-state reader legs (event, buf,
dead, clock-bound last_rx, _malformed_at) for
over-cap, malformed, non-object, blank-line,
duplicate, unknown-id, notification, server-
request, invalid-id, error-reply and id-type
routing; chunked-delivery assembly leg; OSError
immediate / mid-drain / after-reply and None-
stdout / None-proc failure legs pinning dead and
slot release.

Residuals pinned, not endorsed: a stream whose
readline returns short fragments (violating the
buffered-reader contract proc.stdout honours) has
each fragment accepted as a partial line, so the
cap never sees the whole line; drain_cap=0 still
consumes one drain byte and a negative drain_cap
drains nothing; cap=0 refuses any content byte,
cap=-1 refuses even an empty line, cap=-2 reads
as clean EOF with bytes unread (readline(0)), and
cap below -2 passes a negative size that reads
the whole line before refusing; OSError and None
stdout/proc mark dead and release slots but stamp
neither last_rx nor _malformed_at; Daemon is
constructed directly with fakes and a fake clock
(no real subprocess, SSH, pipe chunking, or
serving os._exit path driven).

Run: python3 tests/test_dm_remote_reader_cap.py
(plain and -O must report the identical check count)
"""
import importlib.util
import io
import json
import os
import threading

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))

CHECKS = [0]
SHIPPED_CAP = 16 * 1024 * 1024
WALL = 1700000000.0
MONO = 12345.5
DEAD = "server process ended"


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

# Shipped cap pinned before any patching.
check(dm_remote.MAX_REPLY_LINE_BYTES == SHIPPED_CAP,
      "shipped MAX_REPLY_LINE_BYTES %r"
      % dm_remote.MAX_REPLY_LINE_BYTES)


class CountingStream(io.BytesIO):
    """BytesIO recording every readline size argument
    and returned length, not just bytes consumed."""

    def __init__(self, data):
        super().__init__(data)
        self.sizes = []
        self.lens = []
        self.read_bytes = 0

    def readline(self, size=-1):
        self.sizes.append(size)
        chunk = super().readline(size)
        self.lens.append(len(chunk))
        self.read_bytes += len(chunk)
        return chunk


def trial(data, cap=64, drain_cap="default"):
    stream = CountingStream(data)
    try:
        if drain_cap == "default":
            result = dm_remote._read_server_line(
                stream, cap)
        else:
            result = dm_remote._read_server_line(
                stream, cap, drain_cap)
        outcome = ("ok", result)
    except ValueError as e:
        outcome = ("raise", str(e))
    return outcome, stream


def check_trial(label, data, expected, sizes, lens,
                remaining, cap=64,
                drain_cap="default"):
    outcome, stream = trial(data, cap, drain_cap)
    check(outcome == expected,
          "%s outcome %r != %r"
          % (label, outcome, expected))
    check(stream.sizes == sizes,
          "%s sizes %r != %r"
          % (label, stream.sizes, sizes))
    check(stream.lens == lens,
          "%s lens %r != %r"
          % (label, stream.lens, lens))
    check(stream.read_bytes == sum(lens),
          "%s consumed %d" % (label, stream.read_bytes))
    check(len(stream.read()) == remaining,
          "%s remaining" % label)


def refused(cap=64):
    return ("raise",
            "server line exceeds %d bytes" % cap)


def test_boundary_matrix():
    # cap-1 / cap / cap+1 across LF, CRLF, EOF and
    # bare-CR endings, empty and lone-CRLF lines.
    # Every leg pins outcome, readline size args,
    # returned lengths and bytes left unread (the
    # trailing next line must stay in sync).
    nxt = b"next\n"
    cases = [
        ("empty LF", b"\n" + nxt,
         ("ok", b"\n"), [66], [1], 5),
        ("lone CRLF", b"\r\n" + nxt,
         ("ok", b"\r\n"), [66], [2], 5),
        ("clean EOF", b"",
         ("ok", None), [66], [0], 0),
        ("bare CR EOF", b"\r",
         ("ok", b"\r"), [66], [1], 0),
        ("cap-1 LF", b"x" * 63 + b"\n" + nxt,
         ("ok", b"x" * 63 + b"\n"), [66], [64], 5),
        ("cap LF", b"x" * 64 + b"\n" + nxt,
         ("ok", b"x" * 64 + b"\n"), [66], [65], 5),
        ("cap+1 LF", b"x" * 65 + b"\n" + nxt,
         refused(), [66], [66], 5),
        ("cap+2 LF", b"x" * 66 + b"\n" + nxt,
         refused(), [66, 65], [66, 1], 5),
        ("cap-1 CRLF", b"x" * 63 + b"\r\n" + nxt,
         ("ok", b"x" * 63 + b"\r\n"), [66], [65], 5),
        ("cap CRLF", b"x" * 64 + b"\r\n" + nxt,
         ("ok", b"x" * 64 + b"\r\n"), [66], [66], 5),
        ("cap+1 CRLF", b"x" * 65 + b"\r\n" + nxt,
         refused(), [66, 65], [66, 1], 5),
        ("cap+2 CRLF", b"x" * 66 + b"\r\n" + nxt,
         refused(), [66, 65], [66, 2], 5),
        ("cap-1 EOF", b"x" * 63,
         ("ok", b"x" * 63), [66], [63], 0),
        ("cap EOF", b"x" * 64,
         ("ok", b"x" * 64), [66], [64], 0),
        ("cap+1 EOF", b"x" * 65,
         refused(), [66, 65], [65, 0], 0),
        ("cap+2 EOF", b"x" * 66,
         refused(), [66, 65], [66, 0], 0),
        ("cap-1 CR EOF", b"x" * 63 + b"\r",
         ("ok", b"x" * 63 + b"\r"), [66], [64], 0),
        ("cap CR EOF", b"x" * 64 + b"\r",
         ("ok", b"x" * 64 + b"\r"), [66], [65], 0),
        ("cap+1 CR EOF", b"x" * 65 + b"\r",
         refused(), [66, 65], [66, 0], 0),
        # Drain loop re-enters after a short chunk:
        # CR alone, then EOF on the resized read.
        ("cap+2 CR EOF", b"x" * 66 + b"\r",
         refused(), [66, 65, 64], [66, 1, 0], 0),
        ("partial EOF", b"partial",
         ("ok", b"partial"), [66], [7], 0),
    ]
    for label, data, expected, sizes, lens, rem \
            in cases:
        check_trial(label, data, expected, sizes,
                    lens, rem)
    # After a cap+1 refusal the next line resyncs.
    for ending in (b"\n", b"\r\n"):
        stream = CountingStream(
            b"x" * 65 + ending + nxt)
        try:
            dm_remote._read_server_line(stream, 64)
            check(False, "cap+1 accepted %r" % ending)
        except ValueError as e:
            check(str(e) == refused()[1],
                  "cap+1 message %r" % e)
        check(dm_remote._read_server_line(stream, 64)
              == nxt, "resync after cap+1 %r" % ending)


def test_drain_exactness():
    # Newline inside the default drain bound: exact
    # consumption, stream left at the next line.
    check_trial("100 LF drain", b"x" * 100 + b"\nnext\n",
                refused(), [66, 65], [66, 35], 5)
    # Past the bound: abandoned mid-stream after
    # exactly 131 bytes; the remainder re-reads as
    # exact further refusals, then resyncs whole.
    stream = CountingStream(b"x" * 500 + b"\nnext\n")
    outcomes = []
    consumed = []
    for _ in range(10):
        before = stream.read_bytes
        try:
            line = dm_remote._read_server_line(
                stream, 64)
            outcomes.append(("ok", line))
        except ValueError as e:
            outcomes.append(("raise", str(e)))
        consumed.append(stream.read_bytes - before)
        if outcomes[-1] == ("ok", b"next\n"):
            break
    check(outcomes == [refused(), refused(), refused(),
                       refused(), ("ok", b"next\n")],
          "500 resync outcomes %r" % (outcomes,))
    check(consumed == [131, 131, 131, 108, 5],
          "500 resync consumed %r" % consumed)
    check(stream.sizes == [66, 65] * 4 + [66],
          "500 resync sizes %r" % stream.sizes)
    check(stream.lens == [66, 65] * 3 + [66, 42, 5],
          "500 resync lens %r" % stream.lens)
    # Newline-less 200000 bytes: exact refusal count
    # and per-call shape, including the short final
    # drain chunk resizing the last drain read, then
    # a clean EOF.
    stream = CountingStream(b"x" * 200000)
    calls = 0
    consumed = []
    while True:
        before = stream.read_bytes
        try:
            line = dm_remote._read_server_line(
                stream, 64)
        except ValueError as e:
            check(str(e) == refused()[1],
                  "200k message %r" % e)
            calls += 1
            consumed.append(stream.read_bytes - before)
            continue
        check(line is None, "200k final %r" % line)
        break
    check(calls == 1527, "200k calls %d" % calls)
    check(consumed == [131] * 1526 + [94],
          "200k consumed tail %r" % consumed[-3:])
    check(stream.sizes
          == [66, 65] * 1526 + [66, 65, 37, 66],
          "200k sizes tail %r" % stream.sizes[-5:])
    check(stream.lens
          == [66, 65] * 1526 + [66, 28, 0, 0],
          "200k lens tail %r" % stream.lens[-5:])
    check(stream.read_bytes == 200000,
          "200k total %d" % stream.read_bytes)


def test_drain_cap_legs():
    data = b"x" * 500 + b"\nnext\n"
    # Explicit drain_cap: smaller, zero (still one
    # byte), negative (no drain read at all), the
    # default value spelled out, and larger.
    legs = [
        (0, [66, 1], [66, 1], 439),
        (1, [66, 2], [66, 2], 438),
        (10, [66, 11], [66, 11], 429),
        (64, [66, 65], [66, 65], 375),
        (65, [66, 66], [66, 66], 374),
        (200, [66, 201], [66, 201], 239),
        (-1, [66], [66], 440),
        (-100, [66], [66], 440),
    ]
    for drain_cap, sizes, lens, rem in legs:
        check_trial("drain_cap %d" % drain_cap, data,
                    refused(), sizes, lens, rem,
                    drain_cap=drain_cap)
    # Larger drain_cap reaches the newline in one
    # drain read and leaves the next line in sync.
    check_trial("drain_cap 200 reaches LF",
                b"x" * 100 + b"\nnext\n", refused(),
                [66, 201], [66, 35], 5, drain_cap=200)
    # drain_cap past the 65536 chunk: first drain
    # read capped at 65536, second resized to the
    # remaining bound plus one.
    check_trial("drain_cap 70000 chunking",
                b"x" * 100000 + b"\nnext\n", refused(),
                [66, 65536, 4465], [66, 65536, 4465],
                100000 + 6 - 70067, drain_cap=70000)
    # drain_cap=None is the default shape exactly.
    check_trial("drain_cap None", data, refused(),
                [66, 65], [66, 65], 375, drain_cap=None)


def test_degenerate_caps():
    # Residuals pinned, not endorsed (see docstring).
    legs = [
        (0, b"", ("ok", None), [2], [0], 0),
        (0, b"\n", ("ok", b"\n"), [2], [1], 0),
        (0, b"\r\n", ("ok", b"\r\n"), [2], [2], 0),
        (0, b"x\n", refused(0), [2], [2], 0),
        (0, b"x", refused(0), [2, 1], [1, 0], 0),
        (0, b"xy\nnext\n", refused(0),
         [2, 1], [2, 1], 5),
        (-1, b"", ("ok", None), [1], [0], 0),
        (-1, b"\n", refused(-1), [1], [1], 0),
        (-1, b"\r\n", refused(-1), [1], [1], 1),
        (-1, b"x\n", refused(-1), [1], [1], 1),
        (-2, b"\n", ("ok", None), [0], [0], 1),
        (-2, b"x\n", ("ok", None), [0], [0], 2),
        (-5, b"\n", refused(-5), [-3], [1], 0),
        (-5, b"xy\nnext\n", refused(-5),
         [-3], [3], 5),
    ]
    for cap, data, expected, sizes, lens, rem in legs:
        check_trial("cap %d %r" % (cap, data), data,
                    expected, sizes, lens, rem, cap=cap)


def test_shipped_cap_direct():
    # The shipped 16 MiB value driven at full size:
    # at-cap LF/CRLF accepted whole, cap+1 refused
    # with exact size arguments.
    cap = SHIPPED_CAP
    outcome, stream = trial(b"x" * cap + b"\n", cap)
    check(outcome == ("ok", b"x" * cap + b"\n"),
          "shipped at-cap LF")
    check(stream.sizes == [cap + 2],
          "shipped at-cap sizes %r" % stream.sizes)
    outcome, stream = trial(b"x" * cap + b"\r\n", cap)
    check(outcome == ("ok", b"x" * cap + b"\r\n"),
          "shipped at-cap CRLF")
    check(stream.lens == [cap + 2],
          "shipped CRLF lens %r" % stream.lens)
    outcome, stream = trial(
        b"x" * (cap + 1) + b"\nnext\n", cap)
    check(outcome == refused(cap),
          "shipped cap+1 LF %r" % (outcome[0],))
    check(stream.sizes == [cap + 2],
          "shipped cap+1 sizes %r" % stream.sizes)
    check(stream.read() == b"next\n",
          "shipped cap+1 resync")
    outcome, stream = trial(
        b"x" * (cap + 1) + b"\r\nnext\n", cap)
    check(outcome == refused(cap),
          "shipped cap+1 CRLF")
    check(stream.sizes == [cap + 2, 65536],
          "shipped cap+1 CRLF sizes %r" % stream.sizes)
    check(stream.lens == [cap + 2, 1],
          "shipped cap+1 CRLF lens %r" % stream.lens)
    check(stream.read() == b"next\n",
          "shipped cap+1 CRLF resync")


class ChunkedLineStream:
    """readline assembling a line from 1-byte pulls,
    the buffered-reader contract over chunked
    delivery; records sizes and pull count."""

    def __init__(self, data):
        self.raw = io.BytesIO(data)
        self.sizes = []
        self.pulls = 0

    def readline(self, size=-1):
        self.sizes.append(size)
        out = b""
        while size < 0 or len(out) < size:
            byte = self.raw.read(1)
            self.pulls += 1
            if not byte:
                break
            out += byte
            if byte == b"\n":
                break
        return out


class ShortReadStream:
    """readline returning at most 7 bytes however
    large the size argument (contract violation)."""

    def __init__(self, data):
        self.raw = io.BytesIO(data)
        self.sizes = []

    def readline(self, size=-1):
        self.sizes.append(size)
        return self.raw.readline(
            min(size, 7) if size > 0 else 7)


class ScriptedStream:
    """readline replaying scripted chunks/exceptions."""

    def __init__(self, script):
        self.script = list(script)
        self.sizes = []

    def readline(self, size=-1):
        self.sizes.append(size)
        if not self.script:
            return b""
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def test_chunked_and_short_read():
    # Chunked assembly: over-cap line refused after
    # exact pulls, next line whole.
    stream = ChunkedLineStream(b"x" * 100 + b"\nnext\n")
    try:
        dm_remote._read_server_line(stream, 64)
        check(False, "chunked over-cap accepted")
    except ValueError as e:
        check(str(e) == refused()[1],
              "chunked message %r" % e)
    check(stream.sizes == [66, 65],
          "chunked sizes %r" % stream.sizes)
    check(stream.pulls == 101,
          "chunked pulls %d" % stream.pulls)
    check(dm_remote._read_server_line(stream, 64)
          == b"next\n", "chunked resync")
    check(stream.pulls == 106,
          "chunked pulls after resync %d" % stream.pulls)
    # Short-read residual: fragments accepted as
    # partial lines, cap never sees the whole line.
    stream = ShortReadStream(b"x" * 100 + b"\nnext\n")
    check(dm_remote._read_server_line(stream, 64)
          == b"x" * 7, "short-read fragment 1")
    check(dm_remote._read_server_line(stream, 64)
          == b"x" * 7, "short-read fragment 2")
    check(stream.sizes == [66, 66],
          "short-read sizes %r" % stream.sizes)


class FakeTime:
    def time(self):
        return WALL

    def monotonic(self):
        return MONO

    def sleep(self, seconds):
        raise AssertionError("sleep must not run")


class FakeProc:
    def __init__(self, stdout):
        self.stdout = stdout


def run_reader(source, slot_ids=(7,)):
    """Drive _reader to EOF/failure at patched cap 64
    under a fake clock. Returns (daemon, slots,
    stream) with slots a list of (id, event, buf).
    Shipped cap and real clock restore is asserted
    on every leg."""
    if isinstance(source, bytes):
        stream = CountingStream(source)
        proc = FakeProc(stream)
    elif source == "proc-none":
        stream = None
        proc = None
    elif source == "stdout-none":
        stream = None
        proc = FakeProc(None)
    else:
        stream = source
        proc = FakeProc(stream)
    real_time = dm_remote.time
    check(dm_remote.MAX_REPLY_LINE_BYTES == SHIPPED_CAP,
          "cap not shipped before patch")
    dm_remote.time = FakeTime()
    dm_remote.MAX_REPLY_LINE_BYTES = 64
    try:
        d = dm_remote.Daemon({"state_dir": "/tmp"})
        check(d.started == WALL,
              "daemon started %r" % d.started)
        check(d.last_rx is None and d._malformed_at
              is None and d.dead is None,
              "daemon initial state")
        d.proc = proc
        slots = []
        for slot_id in slot_ids:
            event = threading.Event()
            buf = []
            d.responses[dm_remote._rpc_slot_key(
                slot_id)] = (event, buf)
            slots.append((slot_id, event, buf))
        d._reader()
    finally:
        dm_remote.MAX_REPLY_LINE_BYTES = SHIPPED_CAP
        dm_remote.time = real_time
    check(dm_remote.MAX_REPLY_LINE_BYTES == SHIPPED_CAP,
          "cap not restored after reader leg")
    check(dm_remote.time is real_time,
          "clock not restored after reader leg")
    return d, slots, stream


def check_state(label, d, slots, expected_bufs,
                last_rx, malformed):
    check(len(slots) == len(expected_bufs),
          "%s slot count" % label)
    for (slot_id, event, buf), expected in zip(
            slots, expected_bufs):
        check(event.is_set(),
              "%s slot %r event not released"
              % (label, slot_id))
        check(buf == expected,
              "%s slot %r buf %r != %r"
              % (label, slot_id, buf, expected))
    check(d.dead == DEAD, "%s dead %r" % (label, d.dead))
    check(d.last_rx == last_rx,
          "%s last_rx %r != %r"
          % (label, d.last_rx, last_rx))
    check(d._malformed_at == malformed,
          "%s malformed_at %r != %r"
          % (label, d._malformed_at, malformed))


def line(obj):
    return json.dumps(obj, separators=(",", ":")).encode() \
        + b"\n"


REPLY7 = {"jsonrpc": "2.0", "id": 7, "result": {}}
REPLY7_LINE = line(REPLY7)


def test_reader_overcap_and_garbage():
    check(len(REPLY7_LINE) == 37,
          "reply line len %d" % len(REPLY7_LINE))
    # Over-cap first: refused, reply lands, exact
    # readline shape across both refusals and EOF.
    d, slots, stream = run_reader(
        b"x" * 200 + b"\n" + REPLY7_LINE)
    check_state("overcap200+reply", d, slots,
                [[REPLY7]], WALL, MONO)
    check(stream.sizes == [66, 65, 66, 65, 66, 66],
          "overcap200 sizes %r" % stream.sizes)
    check(stream.lens == [66, 65, 66, 4, 37, 0],
          "overcap200 lens %r" % stream.lens)
    # Legal final reply with no trailing newline.
    d, slots, stream = run_reader(REPLY7_LINE.rstrip(b"\n"))
    check_state("reply EOF no LF", d, slots,
                [[REPLY7]], WALL, None)
    check(stream.sizes == [66, 66],
          "reply EOF sizes %r" % stream.sizes)
    # CRLF reply lands identically.
    d, slots, _ = run_reader(
        REPLY7_LINE.rstrip(b"\n") + b"\r\n")
    check_state("reply CRLF", d, slots,
                [[REPLY7]], WALL, None)
    # Garbage far past the drain bound: 38 exact
    # refusals, a 23-byte malformed segment, then
    # the reply resyncs and lands.
    d, slots, stream = run_reader(
        b"x" * 5000 + b"\n" + REPLY7_LINE)
    check_state("garbage5000+reply", d, slots,
                [[REPLY7]], WALL, MONO)
    check(stream.sizes == [66, 65] * 38 + [66, 66, 66],
          "garbage5000 sizes tail %r" % stream.sizes[-4:])
    check(stream.lens == [66, 65] * 38 + [23, 37, 0],
          "garbage5000 lens tail %r" % stream.lens[-4:])
    # Garbage alone stamps malformed, never last_rx,
    # slot released empty at EOF.
    d, slots, stream = run_reader(b"x" * 5000 + b"\n")
    check_state("garbage5000 alone", d, slots,
                [[]], None, MONO)
    check(stream.sizes == [66, 65] * 38 + [66, 66],
          "garbage alone sizes tail %r"
          % stream.sizes[-4:])
    check(stream.lens == [66, 65] * 38 + [23, 0],
          "garbage alone lens tail %r" % stream.lens[-4:])
    # Malformed and non-object garbage alone.
    for label, data in [
            ("malformed alone", b"not json\n"),
            ("non-object list", b"[1,2]\n"),
            ("non-object string", b'"hi"\n'),
            ("non-object number", b"123\n"),
            ("non-object null", b"null\n"),
            ("duplicate keys",
             b'{"jsonrpc":"2.0","id":7,"id":7,'
             b'"result":{}}\n'),
            ("non-finite id",
             b'{"jsonrpc":"2.0","id":1e999,'
             b'"result":{}}\n'),
            ("NaN constant",
             b'{"jsonrpc":"2.0","id":NaN,'
             b'"result":{}}\n')]:
        d, slots, _ = run_reader(data)
        check_state(label, d, slots, [[]], None, MONO)
    # Blank lines only: neither stamp moves.
    d, slots, _ = run_reader(b"\n\r\n   \n\t\n")
    check_state("blank only", d, slots, [[]], None, None)
    # Empty stream: clean EOF state.
    d, slots, stream = run_reader(b"")
    check_state("empty", d, slots, [[]], None, None)
    check(stream.sizes == [66] and stream.lens == [0],
          "empty stream shape")
    # Blank lines between garbage and reply.
    d, slots, _ = run_reader(
        b"not json\n\n\r\n" + REPLY7_LINE + b"\n")
    check_state("garbage blanks reply", d, slots,
                [[REPLY7]], WALL, MONO)
    # Reply content exactly at the patched cap lands;
    # one byte over is refused and the resync reply
    # after it lands, malformed stamped.
    base = {"jsonrpc": "2.0", "id": 7, "result": ""}
    pad = 64 - len(line(base)) + 1
    at_cap = {"jsonrpc": "2.0", "id": 7,
              "result": "y" * pad}
    check(len(line(at_cap)) == 65,
          "at-cap reply len %d" % len(line(at_cap)))
    d, slots, _ = run_reader(line(at_cap))
    check_state("reply at cap", d, slots,
                [[at_cap]], WALL, None)
    over = {"jsonrpc": "2.0", "id": 7,
            "result": "y" * (pad + 1)}
    check(len(line(over)) == 66,
          "over-cap reply len %d" % len(line(over)))
    d, slots, _ = run_reader(line(over) + REPLY7_LINE)
    check_state("reply over cap then resync", d, slots,
                [[REPLY7]], WALL, MONO)


def test_reader_routing():
    # Duplicate reply: first wins, second dropped,
    # no malformed stamp.
    dup = {"jsonrpc": "2.0", "id": 7,
           "result": {"second": True}}
    d, slots, _ = run_reader(REPLY7_LINE + line(dup))
    check_state("duplicate", d, slots,
                [[REPLY7]], WALL, None)
    # Unknown id: valid reply stamps last_rx, routes
    # nowhere, slot stays empty.
    unknown = {"jsonrpc": "2.0", "id": 8, "result": {}}
    d, slots, _ = run_reader(line(unknown))
    check_state("unknown id", d, slots, [[]], WALL, None)
    # Notification (no id) and server request
    # (method + id) stamp last_rx, route nowhere.
    note = {"jsonrpc": "2.0", "method": "ping"}
    d, slots, _ = run_reader(line(note))
    check_state("notification", d, slots,
                [[]], WALL, None)
    request = {"jsonrpc": "2.0", "id": 7,
               "method": "ping"}
    d, slots, _ = run_reader(line(request))
    check_state("server request", d, slots,
                [[]], WALL, None)
    # Invalid ids: malformed stamp, no last_rx, the
    # int slot never collects bool/list/dict ids.
    for label, raw in [
            ("bool id",
             b'{"jsonrpc":"2.0","id":true,'
             b'"result":{}}\n'),
            ("list id",
             b'{"jsonrpc":"2.0","id":[7],'
             b'"result":{}}\n'),
            ("dict id",
             b'{"jsonrpc":"2.0","id":{"a":7},'
             b'"result":{}}\n')]:
        d, slots, _ = run_reader(raw)
        check_state(label, d, slots, [[]], None, MONO)
    # Error reply lands in its slot like a result.
    error = {"jsonrpc": "2.0", "id": 7,
             "error": {"code": -1}}
    d, slots, _ = run_reader(line(error))
    check_state("error reply", d, slots,
                [[error]], WALL, None)
    # Id types route to distinct slots: int, string,
    # float and null replies each land only in their
    # own slot, interleaved with an unknown id.
    ids = [7, "7", 7.0, None]
    replies = [{"jsonrpc": "2.0", "id": i,
                "result": {"n": n}}
               for n, i in enumerate(ids)]
    data = b"".join(line(r) for r in replies)
    data += line({"jsonrpc": "2.0", "id": 99,
                  "result": {}})
    d, slots, _ = run_reader(data, slot_ids=ids)
    check_state("id types", d, slots,
                [[r] for r in replies], WALL, None)
    # String/float id replies do not land in the int
    # slot when it is the only one registered.
    for label, obj in [
            ("string id vs int slot",
             {"jsonrpc": "2.0", "id": "7",
              "result": {}}),
            ("float id vs int slot",
             {"jsonrpc": "2.0", "id": 7.0,
              "result": {}}),
            ("null id vs int slot",
             {"jsonrpc": "2.0", "id": None,
              "result": {}})]:
        d, slots, _ = run_reader(line(obj))
        check_state(label, d, slots, [[]], WALL, None)


def test_reader_failures():
    # Chunked delivery through the reader: over-cap
    # refused, reply assembled byte by byte lands.
    stream = ChunkedLineStream(
        b"x" * 200 + b"\n" + REPLY7_LINE)
    d, slots, _ = run_reader(stream)
    check_state("chunked reader", d, slots,
                [[REPLY7]], WALL, MONO)
    check(stream.sizes == [66, 65, 66, 65, 66, 66],
          "chunked reader sizes %r" % stream.sizes)
    # 238 bytes delivered plus the EOF pull.
    check(stream.pulls == 239,
          "chunked reader pulls %d" % stream.pulls)
    # OSError immediately: dead, slot released empty,
    # neither stamp set (residual).
    stream = ScriptedStream([OSError("boom")])
    d, slots, _ = run_reader(stream)
    check_state("oserror immediate", d, slots,
                [[]], None, None)
    check(stream.sizes == [66],
          "oserror immediate sizes %r" % stream.sizes)
    # OSError mid-drain: the refusal never completes,
    # reader dies, slot released empty.
    stream = ScriptedStream(
        [b"x" * 66, OSError("boom mid-drain")])
    d, slots, _ = run_reader(stream)
    check_state("oserror mid-drain", d, slots,
                [[]], None, None)
    check(stream.sizes == [66, 65],
          "oserror mid-drain sizes %r" % stream.sizes)
    # OSError after a short drain chunk: drain read
    # resized to the remaining bound before failing.
    stream = ScriptedStream(
        [b"x" * 66, b"x" * 10, OSError("boom late")])
    d, slots, _ = run_reader(stream)
    check_state("oserror late drain", d, slots,
                [[]], None, None)
    check(stream.sizes == [66, 65, 55],
          "oserror late drain sizes %r" % stream.sizes)
    # OSError after a landed reply: buf and last_rx
    # keep the reply, dead still set, slot released.
    stream = ScriptedStream(
        [REPLY7_LINE, OSError("boom after reply")])
    d, slots, _ = run_reader(stream)
    check_state("oserror after reply", d, slots,
                [[REPLY7]], WALL, None)
    check(stream.sizes == [66, 66],
          "oserror after reply sizes %r" % stream.sizes)
    # None stdout and None proc: dead and slot
    # release, neither stamp set (residual).
    d, slots, _ = run_reader("stdout-none")
    check_state("stdout none", d, slots, [[]], None, None)
    d, slots, _ = run_reader("proc-none")
    check_state("proc none", d, slots, [[]], None, None)


def main():
    try:
        test_boundary_matrix()
        test_drain_exactness()
        test_drain_cap_legs()
        test_degenerate_caps()
        test_shipped_cap_direct()
        test_chunked_and_short_read()
        test_reader_overcap_and_garbage()
        test_reader_routing()
        test_reader_failures()
    finally:
        dm_remote.MAX_REPLY_LINE_BYTES = SHIPPED_CAP
    check(dm_remote.MAX_REPLY_LINE_BYTES == SHIPPED_CAP,
          "cap not restored at end")
    print("dm_remote reader cap OK (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
