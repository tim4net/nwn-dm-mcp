#!/usr/bin/env python3
"""Stdio line cap (#107; audit #568): the stdio
transport iterated sys.stdin unbounded, so a peer
streaming bytes without a newline grew the line
buffer without limit and parked the server -- the
one JSON-RPC ingress the HTTP (#178), seat_feed
(#177), and dm_remote socket (#180) caps did not
cover. Lines now cap at the same 1 MiB; an over-cap
line is drained in bounded chunks, refused with the
-32700 parse-error shape malformed JSON already
produced, and the next request still answers.
Invalid UTF-8 on a line refuses the same way instead
of killing the loop.

Audit #568 hardening: counted check() verdict that
survives -O (no bare assert carries a verdict);
shipped 1 MiB default pinned by value and end to
end (at-cap padded request dispatched, cap+1
refused with zero dispatch); cap-1/cap/cap+1 matrix
across LF/CRLF/EOF/CR endings with exact refusal
messages and resync; instrumented stream recording
every readline size argument and bytes consumed, so
drain work per call is exact (131 bytes per refusal
at cap 64), with explicit drain_cap legs and the
min(65536, ...) chunk cap exercised at a large cap;
exact full response dicts and exact response counts;
counting dispatch stub proving over-cap and garbage
segments never reach the handler while a legal
control does; parse-refusal matrix (invalid and
truncated UTF-8, duplicate keys, NaN/Infinity
constants, deep nesting) plus BOM, valid non-ASCII,
surrogate-id, whitespace-padded and blank-line
variants; EOF matrix (empty, blank-only, final
over-cap, final invalid UTF-8, over-cap then EOF)
with counting disconnect stubs, a raising session
disconnect, and the stderr ready line pinned.

Residuals pinned, not endorsed: a short-read stream
whose readline returns fewer bytes than requested
without a newline is handed back as a partial line
(the real buffered stdin does not do this); a stdin
without .buffer raises AttributeError after the
ready line; a BOM-prefixed request is accepted
(json.loads encoding detection), not refused.
(#704 superseded two former residuals: a stdout
BrokenPipe is now a clean rc-0 close with both
disconnects attempted, and a raising session
disconnect no longer skips the player disconnect.)

Run: python3 tests/test_stdio_line_cap.py
(plain and -O must report the identical check count)
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]

PARSE_ERROR = {"jsonrpc": "2.0", "id": None,
               "error": {"code": -32700,
                         "message": "parse error"}}
PING = json.dumps(
    {"jsonrpc": "2.0", "id": 1, "method": "ping"})
PING_RESP = {"jsonrpc": "2.0", "id": 1, "result": {}}
READY_LINE = "nwn-dm-mcp server ready (stdio)\n"


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check %d failed: %s" % (CHECKS[0], msg))


class RecordingStream(io.BytesIO):
    """BytesIO recording every readline size argument
    and the byte count each call returned."""

    def __init__(self, data):
        super().__init__(data)
        self.sizes = []
        self.lens = []

    def readline(self, size=-1):
        self.sizes.append(size)
        out = super().readline(size)
        self.lens.append(len(out))
        return out


class ShortReadStream(io.BytesIO):
    """readline returns at most 10 bytes per call,
    newline or not."""

    def readline(self, size=-1):
        return super().readline(
            min(size, 10) if size > 0 else 10)


def expect_refusal(stream, cap, drain_cap=None):
    try:
        if drain_cap is None:
            line = server._read_stdio_line(stream, cap)
        else:
            line = server._read_stdio_line(
                stream, cap, drain_cap)
    except ValueError as e:
        check(str(e) == "stdio line exceeds %d bytes"
              % cap, "refusal message %r" % (e,))
        return
    raise AssertionError(
        "over-cap line accepted: %r" % (line,))


def test_shipped_default():
    check(server.MAX_STDIO_LINE_BYTES == 1024 * 1024,
          "shipped default is 1 MiB")
    check(server.MAX_STDIO_LINE_BYTES == 1048576,
          "shipped default literal")
    check(type(server.MAX_STDIO_LINE_BYTES) is int,
          "shipped default type")


def test_boundary_matrix():
    read = server._read_stdio_line
    # cap-1 / cap accepted whole across endings; the
    # returned line keeps its terminator bytes.
    for n in (63, 64):
        for ending in (b"\n", b"\r\n", b"", b"\r"):
            data = b"x" * n + ending
            stream = RecordingStream(data)
            check(read(stream, 64) == data,
                  "accept n=%d ending=%r" % (n, ending))
            check(stream.sizes == [66],
                  "one readline(66) n=%d" % n)
            check(stream.lens == [len(data)],
                  "consumed whole n=%d ending=%r"
                  % (n, ending))
    # Empty line, lone CR, CRLF blank, clean EOF.
    for data in (b"\n", b"\r\n", b"\r"):
        check(read(io.BytesIO(data), 64) == data,
              "blank-ish %r" % (data,))
    check(read(io.BytesIO(b""), 64) is None,
          "clean EOF is None")
    check(read(io.BytesIO(b"partial"), 64) == b"partial",
          "EOF partial line")
    # cap+1 refused across endings, exact drain shape
    # and resync to the next line where one exists.
    stream = RecordingStream(b"x" * 65 + b"\nnext\n")
    expect_refusal(stream, 64)
    check(stream.sizes == [66],
          "cap+1 LF refused without drain %r"
          % (stream.sizes,))
    check(stream.lens == [66], "cap+1 LF consumed")
    check(read(stream, 64) == b"next\n",
          "cap+1 LF resync")
    stream = RecordingStream(b"x" * 65 + b"\r\nnext\n")
    expect_refusal(stream, 64)
    check(stream.sizes == [66, 65],
          "cap+1 CRLF drain sizes %r" % (stream.sizes,))
    check(stream.lens == [66, 1],
          "cap+1 CRLF drain consumed %r" % (stream.lens,))
    check(read(stream, 64) == b"next\n",
          "cap+1 CRLF resync")
    # cap+1 at EOF, with and without trailing CR: the
    # drain reads to EOF and the next read is clean.
    for ending in (b"", b"\r"):
        stream = RecordingStream(b"x" * 65 + ending)
        expect_refusal(stream, 64)
        check(stream.sizes == [66, 65],
              "cap+1 EOF ending=%r sizes" % (ending,))
        check(read(stream, 64) is None,
              "cap+1 EOF ending=%r then clean" % (ending,))
    # Over-cap whose newline falls inside the drain
    # bound refuses in one call, exact bytes consumed.
    stream = RecordingStream(b"x" * 100 + b"\nnext\n")
    expect_refusal(stream, 64)
    check(stream.sizes == [66, 65],
          "100-byte drain sizes %r" % (stream.sizes,))
    check(stream.lens == [66, 35],
          "100-byte drain consumed %r" % (stream.lens,))
    check(stream.tell() == 101, "100-byte drain pos")
    check(read(stream, 64) == b"next\n",
          "100-byte drain resync")


def drain_until(stream, cap, drain_cap=None):
    """Read until next\\n or EOF; return (refusals,
    segments)."""
    refusals = 0
    segments = []
    for _ in range(100000):
        try:
            if drain_cap is None:
                line = server._read_stdio_line(
                    stream, cap)
            else:
                line = server._read_stdio_line(
                    stream, cap, drain_cap)
        except ValueError as e:
            check(str(e)
                  == "stdio line exceeds %d bytes" % cap,
                  "drain refusal message %r" % (e,))
            refusals += 1
            continue
        if line is None:
            break
        segments.append(line)
        if line == b"next\n":
            break
    return refusals, segments


def test_drain_work_bound():
    # Past the drain bound the line is abandoned
    # mid-stream: exactly 131 bytes consumed per
    # refusal at cap 64 (66 first read + 65 drain),
    # 38 refusals for 5000 bytes, then the 22-byte
    # remainder segment, then resync.
    stream = RecordingStream(b"x" * 5000 + b"\nnext\n")
    refusals, segments = drain_until(stream, 64)
    check(refusals == 38, "5000 refusals %d" % refusals)
    check(segments == [b"x" * 22 + b"\n", b"next\n"],
          "5000 segments %r" % (segments,))
    check(stream.tell() == 5006, "5000 final pos")
    check(len(stream.sizes) == 78,
          "5000 readline calls %d" % len(stream.sizes))
    check(set(stream.sizes) == {66, 65},
          "5000 readline sizes %r"
          % (sorted(set(stream.sizes)),))
    check(max(stream.lens) == 66,
          "5000 max bytes per readline")
    # A newline-less stream refuses in exact bounded
    # calls and EOF still reads clean at the end:
    # 1527 refusals for 200000 bytes, never one
    # unbounded drain.
    stream = RecordingStream(b"x" * 200000)
    refusals, segments = drain_until(stream, 64)
    check(refusals == 1527,
          "200000 refusals %d" % refusals)
    check(segments == [], "200000 no segments")
    check(stream.tell() == 200000, "200000 final pos")
    check(len(stream.sizes) == 3056,
          "200000 readline calls %d" % len(stream.sizes))
    check(max(stream.lens) == 66,
          "200000 max bytes per readline")
    # Explicit drain_cap values bound the drain leg:
    # drain_cap=10 consumes 77 bytes per refusal,
    # drain_cap=0 still reads one drain byte.
    stream = RecordingStream(b"x" * 500 + b"\nnext\n")
    refusals, segments = drain_until(stream, 64, 10)
    check(refusals == 6, "drain10 refusals %d" % refusals)
    check(segments == [b"x" * 38 + b"\n", b"next\n"],
          "drain10 segments %r" % (segments,))
    check(stream.sizes[:2] == [66, 11],
          "drain10 sizes %r" % (stream.sizes[:2],))
    stream = RecordingStream(b"x" * 500 + b"\nnext\n")
    refusals, segments = drain_until(stream, 64, 0)
    check(refusals == 7, "drain0 refusals %d" % refusals)
    check(segments == [b"x" * 31 + b"\n", b"next\n"],
          "drain0 segments %r" % (segments,))
    check(stream.sizes[:2] == [66, 1],
          "drain0 sizes %r" % (stream.sizes[:2],))
    # Large cap: the drain chunk is capped at 65536
    # by min(65536, ...) even when drain_cap is huge.
    stream = RecordingStream(
        b"x" * 300000 + b"\nnext\n")
    expect_refusal(stream, 200000)
    check(stream.sizes == [200002, 65536, 65536],
          "large-cap drain sizes %r" % (stream.sizes,))
    check(stream.lens == [200002, 65536, 34463],
          "large-cap drain consumed %r" % (stream.lens,))
    check(server._read_stdio_line(stream, 200000)
          == b"next\n", "large-cap resync")
    # Residual pinned, not endorsed: a short-read
    # stream hands back a partial line as if whole.
    stream = ShortReadStream(b"x" * 64 + b"\nnext\n")
    check(server._read_stdio_line(stream, 64)
          == b"x" * 10, "short-read partial line")
    check(stream.tell() == 10, "short-read pos")


class FakeStdin:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)


class FakeSeat:
    def __init__(self, raises=False):
        self.calls = 0
        self.raises = raises

    def disconnect(self):
        self.calls += 1
        if self.raises:
            raise RuntimeError("disconnect boom")
        return True


def run_stdio_on(data, cap=64, stub=False, session=None,
                 player=None, stdin_obj=None,
                 stdout_obj=None):
    """Run run_stdio over data; return a dict with rc,
    parsed responses, raw stdout, stderr, dispatch
    records and the seat stubs. cap=None leaves the
    shipped default in place."""
    old = (sys.stdin, sys.stdout, sys.stderr,
           server.MAX_STDIO_LINE_BYTES,
           server.CTX.session, server.CTX.player,
           server._handle)
    session = session if session is not None else FakeSeat()
    player = player if player is not None else FakeSeat()
    sys.stdin = (stdin_obj if stdin_obj is not None
                 else FakeStdin(data))
    sys.stdout = (stdout_obj if stdout_obj is not None
                  else io.StringIO())
    sys.stderr = io.StringIO()
    if cap is not None:
        server.MAX_STDIO_LINE_BYTES = cap
    server.CTX.session = session
    server.CTX.player = player
    dispatch = []
    if stub:
        def counting_handle(msg):
            dispatch.append(msg)
            return {"jsonrpc": "2.0",
                    "id": msg.get("id")
                    if isinstance(msg, dict) else None,
                    "result": {"stub": True}}
        server._handle = counting_handle
    try:
        rc = server.run_stdio()
        raw = (sys.stdout.getvalue()
               if hasattr(sys.stdout, "getvalue") else None)
        err = sys.stderr.getvalue()
    finally:
        (sys.stdin, sys.stdout, sys.stderr,
         server.MAX_STDIO_LINE_BYTES,
         server.CTX.session, server.CTX.player,
         server._handle) = old
    resps = ([json.loads(line)
              for line in raw.splitlines()]
             if raw is not None else None)
    return {"rc": rc, "resps": resps, "raw": raw,
            "stderr": err, "dispatch": dispatch,
            "session": session, "player": player}


def check_clean_run(result, resps, label):
    check(result["rc"] == 0, label + " rc")
    check(result["resps"] == resps,
          label + " responses %r" % (result["resps"],))
    check(result["stderr"] == READY_LINE,
          label + " ready line %r" % (result["stderr"],))
    check(result["session"].calls == 1,
          label + " session disconnect count")
    check(result["player"].calls == 1,
          label + " player disconnect count")


def test_run_stdio_cap():
    # Over-cap line: exact parse-error dict, exact
    # count, next legal request still answers.
    result = run_stdio_on(
        b"x" * 100 + b"\n" + PING.encode() + b"\n")
    check_clean_run(result, [PARSE_ERROR, PING_RESP],
                    "over-cap then ping")
    # Garbage far past the drain bound: 38 refusals
    # plus the 22-byte remainder segment refused as
    # malformed, then the ping resyncs: 40 responses
    # exactly, every refusal the exact dict.
    result = run_stdio_on(
        b"x" * 5000 + b"\n" + PING.encode() + b"\n")
    check_clean_run(
        result, [PARSE_ERROR] * 39 + [PING_RESP],
        "garbage 5000 then ping")
    # Invalid UTF-8 refuses as a parse error instead
    # of killing the loop; blank lines still skip.
    result = run_stdio_on(
        b"\n\x80abc\n" + PING.encode() + b"\n")
    check_clean_run(result, [PARSE_ERROR, PING_RESP],
                    "invalid utf8 then ping")
    # A final legal line with no trailing newline at
    # EOF still answers; CRLF-terminated ping too.
    result = run_stdio_on(PING.encode())
    check_clean_run(result, [PING_RESP], "final ping EOF")
    result = run_stdio_on(PING.encode() + b"\r\n")
    check_clean_run(result, [PING_RESP], "CRLF ping")


def test_no_dispatch_witness():
    ping_msg = {"jsonrpc": "2.0", "id": 1,
                "method": "ping"}
    stub_resp = {"jsonrpc": "2.0", "id": 1,
                 "result": {"stub": True}}
    # An over-cap line that is itself a valid padded
    # JSON-RPC request is refused (twice: the first
    # bounded piece and the remainder segment) with
    # zero dispatch; the legal control after it
    # dispatches exactly once with the exact message.
    padded = PING.encode() + b" " * (200 - len(PING))
    result = run_stdio_on(
        padded + b"\n" + PING.encode() + b"\n",
        stub=True)
    check_clean_run(
        result, [PARSE_ERROR, PARSE_ERROR, stub_resp],
        "over-cap valid request")
    check(result["dispatch"] == [ping_msg],
          "over-cap valid dispatch %r"
          % (result["dispatch"],))
    # Garbage segments never dispatch either.
    result = run_stdio_on(
        b"x" * 5000 + b"\n" + PING.encode() + b"\n",
        stub=True)
    check(result["dispatch"] == [ping_msg],
          "garbage dispatch %r" % (result["dispatch"],))
    check(len(result["resps"]) == 40,
          "garbage stub response count")
    # Shipped default end to end: a request padded to
    # exactly 1 MiB dispatches; cap+1 refuses with
    # zero dispatch. cap=None keeps the real default.
    at_cap = PING.encode() + b" " * (
        1048576 - len(PING))
    result = run_stdio_on(at_cap + b"\n", cap=None,
                          stub=True)
    check_clean_run(result, [stub_resp],
                    "default at-cap request")
    check(result["dispatch"] == [ping_msg],
          "default at-cap dispatch")
    over_cap = PING.encode() + b" " * (
        1048577 - len(PING))
    result = run_stdio_on(over_cap + b"\n", cap=None,
                          stub=True)
    check_clean_run(result, [PARSE_ERROR],
                    "default cap+1 request")
    check(result["dispatch"] == [],
          "default cap+1 zero dispatch")


def test_parse_refusal_matrix():
    # Every class below shares the -32700 branch and
    # must refuse with the exact dict, zero dispatch,
    # and the loop alive for the ping after it.
    refusals = [
        ("invalid utf8 prefix", b"\x80abc"),
        ("truncated multibyte",
         b'{"id":1,"method":"ping","x":"\xc3"}'),
        ("duplicate keys",
         b'{"id":1,"id":2,"method":"ping"}'),
        ("NaN constant", b'{"id":NaN,"method":"ping"}'),
        ("Infinity constant",
         b'{"id":Infinity,"method":"ping"}'),
        ("-Infinity constant",
         b'{"id":-Infinity,"method":"ping"}'),
        ("plain garbage", b"not json at all"),
    ]
    for label, line in refusals:
        result = run_stdio_on(
            line + b"\n" + PING.encode() + b"\n",
            stub=True)
        check(result["resps"][0] == PARSE_ERROR,
              label + " exact dict %r"
              % (result["resps"],))
        check(len(result["resps"]) == 2,
              label + " response count")
        check(result["dispatch"] == [
            {"jsonrpc": "2.0", "id": 1,
             "method": "ping"}],
            label + " zero dispatch before ping")
    # Deeply nested JSON refuses via the RecursionError
    # leg instead of killing the loop (raised cap so
    # the line itself is legal-sized).
    nested = b"[" * 20000 + b"]" * 20000
    result = run_stdio_on(
        nested + b"\n" + PING.encode() + b"\n",
        cap=100000, stub=True)
    check(result["resps"] == [
        PARSE_ERROR,
        {"jsonrpc": "2.0", "id": 1,
         "result": {"stub": True}}],
        "deep nesting responses %r" % (result["resps"],))
    check(len(result["dispatch"]) == 1,
          "deep nesting zero dispatch")
    # Accepted variants, exact responses: BOM prefix
    # (residual pinned, not endorsed), valid non-ASCII
    # content, whitespace padding, blank-line flavours.
    result = run_stdio_on(
        b"\xef\xbb\xbf" + PING.encode() + b"\n")
    check_clean_run(result, [PING_RESP], "BOM ping")
    result = run_stdio_on(
        '{"id":7,"method":"ping","p":"caf\u00e9 \u2603"}\n'
        .encode("utf-8"))
    check_clean_run(
        result,
        [{"jsonrpc": "2.0", "id": 7, "result": {}}],
        "non-ascii ping")
    for label, data in (
            ("space padded", b"  " + PING.encode()
             + b"  \n"),
            ("tab padded CRLF", b"\t" + PING.encode()
             + b"\t\r\n"),
            ("blank flavours", b"\n\r\n   \n\t\n"
             + PING.encode() + b"\n")):
        result = run_stdio_on(data)
        check_clean_run(result, [PING_RESP], label)
    # Surrogate escape in the id parses, then the real
    # handler refuses it with the exact -32600 dict;
    # the loop stays alive.
    result = run_stdio_on(
        b'{"jsonrpc":"2.0","id":"\\ud800",'
        b'"method":"ping"}\n' + PING.encode() + b"\n")
    check_clean_run(
        result,
        [{"jsonrpc": "2.0", "id": None,
          "error": {"code": -32600,
                    "message": "invalid request: id "
                    "must be a string, number, or null"}},
         PING_RESP],
        "surrogate id")
    # A shallow nested array parses and the handler
    # refuses the non-object message exactly.
    result = run_stdio_on(b"[" * 30 + b"]" * 30 + b"\n")
    check_clean_run(
        result,
        [{"jsonrpc": "2.0", "id": None,
          "error": {"code": -32600,
                    "message": "invalid request: "
                    "message must be an object"}}],
        "nested array message")


def test_eof_matrix():
    # Empty input and blank-only input: no responses,
    # clean rc, both disconnects exactly once.
    result = run_stdio_on(b"")
    check_clean_run(result, [], "empty input")
    check(result["raw"] == "", "empty input raw stdout")
    result = run_stdio_on(b"\n\r\n   \n\t\n")
    check_clean_run(result, [], "blank-only input")
    # Final over-cap line with no newline, final
    # invalid UTF-8 with no newline, and over-cap
    # then EOF: one exact parse error each.
    for label, data in (
            ("final over-cap no newline", b"x" * 100),
            ("final invalid utf8 no newline",
             b"\x80abc"),
            ("over-cap then EOF", b"x" * 100 + b"\n")):
        result = run_stdio_on(data)
        check_clean_run(result, [PARSE_ERROR], label)
    # Raising session disconnect is swallowed, rc 0,
    # and the player disconnect still runs (#704:
    # each disconnect attempted independently).
    session = FakeSeat(raises=True)
    player = FakeSeat()
    result = run_stdio_on(PING.encode() + b"\n",
                          session=session, player=player)
    check(result["rc"] == 0, "raising session rc")
    check(result["resps"] == [PING_RESP],
          "raising session responses")
    check(session.calls == 1, "raising session calls")
    check(player.calls == 1,
          "raising session still disconnects player")
    # Raising player disconnect is swallowed after
    # the session disconnect ran.
    session = FakeSeat()
    player = FakeSeat(raises=True)
    result = run_stdio_on(PING.encode() + b"\n",
                          session=session, player=player)
    check(result["rc"] == 0, "raising player rc")
    check(session.calls == 1, "raising player session")
    check(player.calls == 1, "raising player calls")


def test_stream_residuals():
    # Residual pinned, not endorsed: stdin without
    # .buffer raises AttributeError after the ready
    # line has already been printed.
    old = (sys.stdin, sys.stdout, sys.stderr,
           server.CTX.session, server.CTX.player)
    sys.stdin = io.StringIO("")
    sys.stdout = io.StringIO()
    sys.stderr = io.StringIO()
    server.CTX.session = FakeSeat()
    server.CTX.player = FakeSeat()
    raised = None
    try:
        server.run_stdio()
    except AttributeError as e:
        raised = e
    err = sys.stderr.getvalue()
    (sys.stdin, sys.stdout, sys.stderr,
     server.CTX.session, server.CTX.player) = old
    check(raised is not None
          and "buffer" in str(raised),
          "missing buffer raises %r" % (raised,))
    check(err == READY_LINE, "missing buffer ready line")
    # #704: a stdout BrokenPipe is a clean rc-0 close
    # and both disconnects are attempted.
    class BadOut:
        def write(self, text):
            raise BrokenPipeError("gone")

        def flush(self):
            pass

    session = FakeSeat()
    player = FakeSeat()
    old = (sys.stdin, sys.stdout, sys.stderr,
           server.MAX_STDIO_LINE_BYTES,
           server.CTX.session, server.CTX.player)
    sys.stdin = FakeStdin(PING.encode() + b"\n")
    sys.stdout = BadOut()
    sys.stderr = io.StringIO()
    server.MAX_STDIO_LINE_BYTES = 64
    server.CTX.session = session
    server.CTX.player = player
    raised = None
    rc = None
    try:
        rc = server.run_stdio()
    except BrokenPipeError as e:
        raised = e
    err = sys.stderr.getvalue()
    (sys.stdin, sys.stdout, sys.stderr,
     server.MAX_STDIO_LINE_BYTES,
     server.CTX.session, server.CTX.player) = old
    check(raised is None, "broken pipe does not propagate")
    check(rc == 0, "broken pipe clean rc 0")
    check(err == READY_LINE, "broken pipe ready line")
    check(session.calls == 1,
          "broken pipe disconnects session")
    check(player.calls == 1,
          "broken pipe disconnects player")


def main():
    test_shipped_default()
    test_boundary_matrix()
    test_drain_work_bound()
    test_run_stdio_cap()
    test_no_dispatch_witness()
    test_parse_refusal_matrix()
    test_eof_matrix()
    test_stream_residuals()
    print("stdio line cap OK (%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
