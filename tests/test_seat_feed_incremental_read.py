#!/usr/bin/env python3
"""seat_feed incremental tail read (#107): read_events used
to re-read and re-parse the whole append-only JSONL file on
every call - the /events long-poll ticks every 100 ms, so a
long session paid O(file) JSON parses per tick even with the
cursor at the end, and /health built the full event list
only to discard it. Polls now parse only appended bytes,
the retained tail is bounded, a cursor older than the tail
falls back to one streaming scan, and /health reads the
last seq without building the list.

Audit-hardened (#565): every verdict goes through check() /
check_eq() with an explicit counter, so the verdict survives
python3 -O (bare asserts vanish there and the old PASS print
was unconditional); an AST self-check pins zero bare asserts
in this file. Event and page dicts are pinned whole (exact
keys, payload, last/reset/truncated both ways), returned
events are mutation-isolated, the shipped bounds
(1000 / 1000 / 1 MiB) are pinned as literals instead of read
back from the module, and both parse count and bytes read
are counted. The malformed-line matrix covers every
_parse_event_line branch plus duplicate/non-increasing/gap
seqs in cache and scan paths; replacement covers new inode
(same size and larger), truncation, missing/recreated,
directory, path aliases, and the 16-entry cache clear;
partial/oversized legs pin the exact cap boundary both
sides, the 65536 chunk-boundary newline in both drain
loops, and parse-once-per-distinct-tail; cursor legs pin
reset in both paths, the evicted_max boundary pair, exact
retained-tail edges, cache-path truncation via the
provisional tail, and cursor type shapes. Lock legs prove
_refresh_tail runs under the tail lock, the stale scan runs
outside it, an append landing during a scan is picked up,
and concurrent pollers observe only prefix streams. Each
test resets the module tail cache first, and every global
monkeypatch (json.loads, builtins.open, the line cap, the
scan/refresh spies) is checked restored. The HTTP handler
mapping of last/reset/truncated is owned by
tests/test_seat_feed.py (#549); this file pins the page
dict that handler serves.

Residuals pinned as-is so a change is a visible diff, not
endorsed as contract: a same-inode in-place rewrite at
equal or greater length is not detected - the stale tail
keeps serving and only bytes past the old offset parse; a
missing file answers last=since with reset false (no
stream to reset against); a symlinked path keys a second
cache entry via abspath (relative and absolute forms share
one); cursor types are not validated - negative, bool, and
float cursors compare numerically and a string cursor
raises TypeError; load() derives the tree from
abspath(__file__), so a symlinked invocation tests a
different tree.

Run: python3 tests/test_seat_feed_incremental_read.py
"""
import ast
import builtins
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


seat_feed = load("seat_feed")

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def event(seq, text=None):
    return {"seq": seq, "kind": "chat",
            "text": text if text is not None
            else "m%d" % seq}


def wrapped(seq, text=None):
    return {"idx": seq, "event": event(seq, text)}


def page(seqs, last, reset=False, truncated=False):
    return {"events": [wrapped(s) for s in seqs],
            "last": last, "reset": reset,
            "truncated": truncated}


def reset_cache(label):
    seat_feed._tail_cache.clear()
    check_eq(len(seat_feed._tail_cache), 0,
             label + " cache reset")


def write_events(path, seqs, mode="w"):
    with open(path, mode) as f:
        for seq in seqs:
            f.write(json.dumps(event(seq)) + "\n")


def write_raw(path, data, mode="wb"):
    with open(path, mode) as f:
        f.write(data)


class CountingFile:
    """File proxy counting bytes actually returned."""

    def __init__(self, raw, counter):
        self._raw = raw
        self._counter = counter

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self._raw.__exit__(*exc)

    def read(self, *args):
        data = self._raw.read(*args)
        self._counter[0] += len(data)
        return data

    def readline(self, *args):
        data = self._raw.readline(*args)
        self._counter[0] += len(data)
        return data

    def __getattr__(self, name):
        return getattr(self._raw, name)


def counted_io(fn):
    """Run fn counting json.loads calls and bytes read
    through builtins.open; (result, parses, bytes_read).
    Both globals are restored and checked, even on error.
    """
    orig_loads = json.loads
    orig_open = builtins.open
    parses = [0]
    nbytes = [0]

    def counting_loads(*args, **kwargs):
        parses[0] += 1
        return orig_loads(*args, **kwargs)

    def counting_open(*args, **kwargs):
        return CountingFile(orig_open(*args, **kwargs),
                            nbytes)

    json.loads = counting_loads
    builtins.open = counting_open
    try:
        result = fn()
    finally:
        json.loads = orig_loads
        builtins.open = orig_open
    check(json.loads is orig_loads,
          "counted_io restores json.loads")
    check(builtins.open is orig_open,
          "counted_io restores builtins.open")
    return result, parses[0], nbytes[0]


def state_of(path):
    return seat_feed._tail_cache[os.path.abspath(path)]


def check_state(path, offset, last, evicted_max, tail_raw,
                tail_ev, oversized_scanned, events, label):
    state = state_of(path)
    check_eq(sorted(state.keys()),
             ["dev", "events", "evicted_max", "ino",
              "last", "offset", "oversized_scanned",
              "tail_ev", "tail_raw"],
             label + " state keys")
    st = os.stat(path)
    check_eq((state["dev"], state["ino"]),
             (st.st_dev, st.st_ino), label + " dev/ino")
    check_eq(state["offset"], offset, label + " offset")
    check_eq(state["last"], last, label + " last")
    check_eq(state["evicted_max"], evicted_max,
             label + " evicted_max")
    check_eq(state["tail_raw"], tail_raw,
             label + " tail_raw")
    check_eq(state["tail_ev"], tail_ev, label + " tail_ev")
    check_eq(state["oversized_scanned"], oversized_scanned,
             label + " oversized_scanned")
    check_eq(list(state["events"]), events,
             label + " retained events")
    check_eq(state["events"].maxlen, 1000,
             label + " retained bound")


def test_no_bare_asserts_and_shipped_bounds():
    with open(os.path.abspath(__file__)) as f:
        tree = ast.parse(f.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts in this file")
    # Shipped bounds pinned as literals, never read back
    # from the module under test (#565 class 3).
    check_eq(seat_feed.MAX_CACHED_EVENTS, 1000,
             "MAX_CACHED_EVENTS shipped value")
    check_eq(seat_feed.MAX_EVENTS_REPLY, 1000,
             "MAX_EVENTS_REPLY shipped value")
    check_eq(seat_feed.MAX_EVENT_LINE_BYTES, 1024 * 1024,
             "MAX_EVENT_LINE_BYTES shipped value")
    check_eq(seat_feed.POLL_TICK_S, 0.1,
             "POLL_TICK_S shipped value")


def test_poll_at_cursor_parses_nothing():
    reset_cache("poll")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, range(1, 501))
        size = os.path.getsize(path)
        # First full read: every line parsed once, every
        # byte read once, full page pinned whole.
        got, parses, nbytes = counted_io(
            lambda: seat_feed.read_events_page(path, 0))
        check_eq(got, page(range(1, 501), 500),
                 "first read page")
        check_eq(parses, 500, "first read parse count")
        check_eq(nbytes, size, "first read bytes read")
        # Copy isolation: mutating a returned event (and
        # the wrapper) must not poison the retained tail.
        got["events"][0]["event"]["text"] = "MUTATED"
        got["events"][0]["idx"] = 9999
        got["events"].clear()
        check_eq(seat_feed.read_events_page(path, 0),
                 page(range(1, 501), 500),
                 "mutation isolation re-read")
        # The long-poll tick at the cursor: no append, so
        # no line re-parsed and no bytes re-read (was: all
        # 500 parses, every 100 ms tick).
        got, parses, nbytes = counted_io(
            lambda: seat_feed.read_events_page(path, 500))
        check_eq(got, page([], 500), "poll at cursor page")
        check_eq(parses, 0, "poll at cursor parses")
        check_eq(nbytes, 0, "poll at cursor bytes")
        # /health: last seq only, still no re-parse, no
        # bytes, no event list built to discard.
        last_seq, parses, nbytes = counted_io(
            lambda: seat_feed.read_last_seq(path))
        check_eq(last_seq, 500, "health last seq")
        check_eq(parses, 0, "health parses")
        check_eq(nbytes, 0, "health bytes")
        # An append parses and reads just the appended
        # lines, byte for byte.
        appended = "".join(
            json.dumps(event(s)) + "\n" for s in (501, 502))
        write_raw(path, appended.encode(), mode="ab")
        got, parses, nbytes = counted_io(
            lambda: seat_feed.read_events_page(path, 500))
        check_eq(got, page([501, 502], 502), "append page")
        check_eq(parses, 2, "append parses")
        check_eq(nbytes, len(appended.encode()),
                 "append bytes read")
        # read_events tuple surface, whole.
        check_eq(seat_feed.read_events(path, 501),
                 ([wrapped(502)], 502),
                 "read_events tuple surface")


def test_partial_tail_served_once():
    reset_cache("partial")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, [1])
        # Mid-write line: skipped, not a crash, not served.
        with open(path, "a") as f:
            f.write('{"seq": 2, "kind": "cha')
        check_eq(seat_feed.read_events_page(path, 1),
                 page([], 1), "partial invalid page")
        check_eq(seat_feed.read_last_seq(path), 1,
                 "partial invalid last seq")
        # The write completes but the newline has not
        # landed: a valid tail line serves, as before, and
        # is parsed once per distinct tail content.
        with open(path, "a") as f:
            f.write('t", "text": "hi"}')
        got, parses, _ = counted_io(
            lambda: seat_feed.read_events_page(path, 1))
        check_eq(got, {"events": [{"idx": 2, "event": {
            "seq": 2, "kind": "chat", "text": "hi"}}],
            "last": 2, "reset": False, "truncated": False},
            "provisional valid page")
        check_eq(parses, 1, "provisional first parse")
        got, parses, _ = counted_io(
            lambda: seat_feed.read_events_page(path, 1))
        check_eq(got["last"], 2, "provisional repeat last")
        check_eq(parses, 0,
                 "provisional repeat parses nothing")
        last_seq, parses, _ = counted_io(
            lambda: seat_feed.read_last_seq(path))
        check_eq((last_seq, parses), (2, 0),
                 "provisional health parses nothing")
        # Newline lands: recorded once, never duplicated.
        with open(path, "a") as f:
            f.write("\n")
        check_eq(seat_feed.read_events_page(path, 0),
                 {"events": [wrapped(1), {"idx": 2,
                  "event": {"seq": 2, "kind": "chat",
                            "text": "hi"}}],
                  "last": 2, "reset": False,
                  "truncated": False},
                 "partial completed page")
        check_eq(seat_feed.read_last_seq(path), 2,
                 "partial completed last seq")
        state = state_of(path)
        check_eq((state["tail_raw"], state["tail_ev"]),
                 (None, None), "tail cleared after newline")
        check_eq(state["offset"], os.path.getsize(path),
                 "offset at EOF after newline")


def test_provisional_edges():
    reset_cache("provisional edges")
    with tempfile.TemporaryDirectory() as d:
        # Provisional seq duplicating or trailing the
        # recorded last is never served.
        for label, tail_seq in (("duplicate", 2),
                                ("trailing", 1)):
            reset_cache("provisional " + label)
            path = os.path.join(d, label + ".jsonl")
            write_events(path, [1, 2])
            with open(path, "a") as f:
                f.write(json.dumps(event(tail_seq, "dup")))
            check_eq(seat_feed.read_events_page(path, 0),
                     page([1, 2], 2),
                     "provisional %s page" % label)
            check_eq(seat_feed.read_last_seq(path), 2,
                     "provisional %s last" % label)
        # Partial replaced by different same-length content
        # re-parses and serves the new tail.
        reset_cache("provisional replaced")
        path = os.path.join(d, "replaced.jsonl")
        write_events(path, [1])
        partial = json.dumps(event(2, "aa"))
        with open(path, "a") as f:
            f.write(partial)
        check_eq(seat_feed.read_events_page(path, 1),
                 {"events": [wrapped(2, "aa")], "last": 2,
                  "reset": False, "truncated": False},
                 "provisional before replace")
        with open(path, "r+") as f:
            f.seek(os.path.getsize(path) - len(partial))
            f.write(json.dumps(event(3, "aa")))
        got, parses, _ = counted_io(
            lambda: seat_feed.read_events_page(path, 1))
        check_eq(got, {"events": [wrapped(3, "aa")],
                       "last": 3, "reset": False,
                       "truncated": False},
                 "provisional replaced same length")
        check_eq(parses, 1, "provisional replaced re-parse")
        # Partial completed into a malformed line: the
        # provisional event evaporates, the stream resumes
        # at the next valid line.
        reset_cache("provisional malformed")
        path = os.path.join(d, "malformed.jsonl")
        write_events(path, [1])
        with open(path, "a") as f:
            f.write(json.dumps(event(2)))
        check_eq(seat_feed.read_events_page(path, 1),
                 page([2], 2), "provisional pre-malformed")
        with open(path, "a") as f:
            f.write("junk\n")
        check_eq(seat_feed.read_events_page(path, 1),
                 page([], 1), "partial completed malformed")
        write_events(path, [3], mode="a")
        check_eq(seat_feed.read_events_page(path, 0),
                 page([1, 3], 3),
                 "stream resumes after malformed completion")


def test_malformed_matrix():
    reset_cache("malformed")
    junk = [
        "", "   ", "not json",
        '{"seq": 900, "seq": 901, "kind": "chat"}',
        '{"seq": 902, "v": NaN}',
        '{"seq": 903, "v": Infinity}',
        '{"seq": 904, "v": -Infinity}',
        '{"seq": 905, "v": 1e999}',
        '{"seq": 906, "v": 1e-999}',
        "[" * 10000 + "]" * 10000,
        '{"seq": 0, "kind": "chat"}',
        '{"seq": -1, "kind": "chat"}',
        '{"seq": 1.5, "kind": "chat"}',
        '{"seq": "907", "kind": "chat"}',
        '{"kind": "chat", "text": "no seq"}',
        '{"seq": true, "kind": "chat"}',
        '{"seq": null, "kind": "chat"}',
        "123", '"x"', "null", "true", "[1, 2]",
    ]
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        with open(path, "wb") as f:
            for line in junk:
                f.write(line.encode() + b"\n")
            f.write(b'{"seq": 908, "text": "\xff"}\n')
            # Valid legs the junk must not shadow: sibling
            # duplicate keys are legal, finite extremes
            # parse, then duplicate / non-increasing seqs
            # are skipped and a gap is served as-is.
            f.write((json.dumps(event(3)) + "\n").encode())
            f.write(b'{"seq": 4, "kind": "chat",'
                    b' "a": {"x": 1}, "b": {"x": 2}}\n')
            f.write(b'{"seq": 5, "kind": "chat",'
                    b' "v": 1e308}\n')
            f.write(b'{"seq": 6, "kind": "chat",'
                    b' "v": 5e-324}\n')
            for seq in (6, 4, 9):
                f.write((json.dumps(event(seq))
                         + "\n").encode())
        want = {"events": [
            wrapped(3),
            {"idx": 4, "event": {"seq": 4, "kind": "chat",
                                 "a": {"x": 1},
                                 "b": {"x": 2}}},
            {"idx": 5, "event": {"seq": 5, "kind": "chat",
                                 "v": 1e308}},
            {"idx": 6, "event": {"seq": 6, "kind": "chat",
                                 "v": 5e-324}},
            wrapped(9)],
            "last": 9, "reset": False, "truncated": False}
        check_eq(seat_feed.read_events_page(path, 0), want,
                 "malformed matrix cache page")
        check_eq(seat_feed.read_last_seq(path), 9,
                 "malformed matrix last seq")
        # The scan path skips exactly the same lines.
        check_eq(seat_feed._scan_events_page(path, 0), want,
                 "malformed matrix scan page")
        check_eq(seat_feed._scan_events(path, 6),
                 ([wrapped(9)], 9),
                 "malformed matrix scan tuple")


def test_replacement_and_identity():
    reset_cache("replacement")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_raw(path, b"not json\n"
                  b'{"seq": true, "kind": "chat"}\n'
                  b"[1, 2]\n")
        write_events(path, [7], mode="a")
        check_eq(seat_feed.read_events_page(path, 0),
                 page([7], 7), "replacement seed page")
        # Truncated/replaced stream restarts from zero
        # instead of serving the stale tail forever.
        write_events(path, [1, 2])
        check_eq(seat_feed.read_events_page(path, 0),
                 page([1, 2], 2), "truncation restart page")
        # Replacement by a new inode, same size: identity
        # change restarts even though size did not shrink.
        tmp = os.path.join(d, "new.tmp")
        write_raw(tmp, (json.dumps(event(8, "aa"))
                        + "\n").encode())
        # Same byte length as the two-line file is not
        # required; pin the equal-size form explicitly.
        reset_cache("replacement equal inode")
        write_raw(path, (json.dumps(event(1, "aa"))
                         + "\n").encode())
        check_eq(seat_feed.read_events_page(path, 0),
                 {"events": [wrapped(1, "aa")], "last": 1,
                  "reset": False, "truncated": False},
                 "equal-size seed page")
        write_raw(tmp, (json.dumps(event(8, "aa"))
                        + "\n").encode())
        check_eq(os.path.getsize(tmp), os.path.getsize(path),
                 "equal-size replacement fixture")
        os.replace(tmp, path)
        check_eq(seat_feed.read_events_page(path, 0),
                 {"events": [wrapped(8, "aa")], "last": 8,
                  "reset": False, "truncated": False},
                 "new inode same size page")
        # Replacement by a new inode, larger.
        write_events(tmp, [9, 10])
        os.replace(tmp, path)
        check_eq(seat_feed.read_events_page(path, 0),
                 page([9, 10], 10),
                 "new inode larger page")
        # Residual, pinned not endorsed: same-inode
        # in-place rewrite at equal length is invisible;
        # the stale tail keeps serving.
        reset_cache("replacement same inode equal")
        write_raw(path, (json.dumps(event(1, "aa")) + "\n"
                         + json.dumps(event(2, "bb"))
                         + "\n").encode())
        check_eq(seat_feed.read_events_page(path, 0),
                 {"events": [wrapped(1, "aa"),
                             wrapped(2, "bb")],
                  "last": 2, "reset": False,
                  "truncated": False},
                 "same-inode seed page")
        with open(path, "r+") as f:
            f.seek(0)
            f.write(json.dumps(event(8, "aa")) + "\n"
                    + json.dumps(event(9, "bb")) + "\n")
        check_eq(seat_feed.read_events_page(path, 0),
                 {"events": [wrapped(1, "aa"),
                             wrapped(2, "bb")],
                  "last": 2, "reset": False,
                  "truncated": False},
                 "same-inode equal rewrite residual")
        # Greater length: only bytes past the old offset
        # parse; stale events remain, the new suffix joins.
        with open(path, "a") as f:
            f.write(json.dumps(event(10)) + "\n")
        check_eq(seat_feed.read_events_page(path, 0),
                 {"events": [wrapped(1, "aa"),
                             wrapped(2, "bb"), wrapped(10)],
                  "last": 10, "reset": False,
                  "truncated": False},
                 "same-inode greater rewrite residual")
        # Missing file is not an error; the cache entry is
        # dropped and recreation starts fresh. Residual:
        # last=since, reset false, however far ahead.
        os.remove(path)
        check_eq(seat_feed.read_events_page(path, 99),
                 page([], 99), "missing page residual")
        check(os.path.abspath(path)
              not in seat_feed._tail_cache,
              "missing drops cache entry")
        check_eq(seat_feed.read_last_seq(path), 0,
                 "missing last seq")
        write_events(path, [1])
        check_eq(seat_feed.read_events_page(path, 0),
                 page([1], 1), "recreated page")
        # A directory path is the same OSError shape.
        check_eq(seat_feed.read_events_page(d, 5),
                 page([], 5), "directory page")
        check_eq(seat_feed.read_last_seq(d), 0,
                 "directory last seq")
        check(os.path.abspath(d)
              not in seat_feed._tail_cache,
              "directory leaves no cache entry")


def test_aliases_and_cache_clear():
    reset_cache("aliases")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, [1, 2])
        check_eq(seat_feed.read_events_page(path, 0),
                 page([1, 2], 2), "alias absolute page")
        # Relative form keys the same abspath entry.
        cwd = os.getcwd()
        os.chdir(d)
        try:
            check_eq(
                seat_feed.read_events_page("events.jsonl",
                                           0),
                page([1, 2], 2), "alias relative page")
        finally:
            os.chdir(cwd)
        check_eq(len(seat_feed._tail_cache), 1,
                 "relative and absolute share one entry")
        # Residual, pinned not endorsed: a symlink keys a
        # second entry via abspath; both serve the stream
        # and refresh independently after an append.
        link = os.path.join(d, "link.jsonl")
        os.symlink(path, link)
        check_eq(seat_feed.read_events_page(link, 0),
                 page([1, 2], 2), "alias symlink page")
        check_eq(len(seat_feed._tail_cache), 2,
                 "symlink keys a second entry")
        write_events(path, [3], mode="a")
        check_eq(seat_feed.read_events_page(link, 2),
                 page([3], 3), "symlink entry refreshes")
        check_eq(seat_feed.read_events_page(path, 2),
                 page([3], 3), "absolute entry refreshes")
        # The 16-entry cache clear: the 17th distinct file
        # evicts every prior entry.
        reset_cache("cache clear")
        paths = []
        for i in range(16):
            p = os.path.join(d, "f%02d.jsonl" % i)
            write_events(p, [1])
            seat_feed.read_events(p, 0)
            paths.append(p)
        check_eq(len(seat_feed._tail_cache), 16,
                 "cache holds 16 entries")
        # Re-reading a known file does not clear.
        seat_feed.read_events(paths[0], 0)
        check_eq(len(seat_feed._tail_cache), 16,
                 "known file does not clear cache")
        p17 = os.path.join(d, "f16.jsonl")
        write_events(p17, [1])
        seat_feed.read_events(p17, 0)
        check_eq(sorted(seat_feed._tail_cache.keys()),
                 [os.path.abspath(p17)],
                 "17th file clears the cache")


def test_old_cursor_scan_and_boundaries():
    # Exact retained-tail edges and the evicted_max
    # boundary pair, against pinned literal bounds.
    for total, evicted in ((1000, None), (1001, 1),
                           (1025, 25)):
        reset_cache("retained %d" % total)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "events.jsonl")
            write_events(path, range(1, total + 1))
            check_eq(seat_feed.read_events_page(path, total),
                     page([], total),
                     "retained %d seed page" % total)
            state = state_of(path)
            check_eq(state["evicted_max"], evicted,
                     "retained %d evicted_max" % total)
            check_eq(len(state["events"]),
                     min(total, 1000),
                     "retained %d tail length" % total)
            check_eq(state["events"][0]["idx"],
                     total - min(total, 1000) + 1,
                     "retained %d tail head" % total)
            check_eq(state["events"][-1]["idx"], total,
                     "retained %d tail end" % total)
    reset_cache("old cursor")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        total = 1025
        write_events(path, range(1, total + 1))
        size = os.path.getsize(path)
        check_eq(seat_feed.read_events_page(path, total),
                 page([], total), "old cursor seed page")
        # since == evicted_max (25) is cache-served: zero
        # parses, zero bytes, exactly one full reply.
        got, parses, nbytes = counted_io(
            lambda: seat_feed.read_events_page(path, 25))
        check_eq(got, page(range(26, 1026), 1025),
                 "evicted_max boundary cache page")
        check_eq((parses, nbytes), (0, 0),
                 "evicted_max boundary cache io")
        # since == evicted_max - 1 scans: every line
        # parsed, every byte read, paged at the reply cap
        # with a continuation cursor (#291).
        got, parses, nbytes = counted_io(
            lambda: seat_feed.read_events_page(path, 24))
        check_eq(got, page(range(25, 1025), 1024,
                           truncated=True),
                 "stale scan first page")
        check_eq(parses, total, "stale scan parse count")
        check_eq(nbytes, size, "stale scan bytes read")
        check_eq(seat_feed.read_events_page(path, 1024),
                 page([1025], 1025),
                 "stale scan continuation page")
        # From zero the scan pages 1..1000, then the rest.
        check_eq(seat_feed.read_events_page(path, 0),
                 page(range(1, 1001), 1000, truncated=True),
                 "scan from zero first page")
        check_eq(seat_feed.read_events_page(path, 1000),
                 page(range(1001, 1026), 1025),
                 "scan from zero continuation")
        # A cursor inside the retained tail is served from
        # the cache with no re-parse.
        got, parses, nbytes = counted_io(
            lambda: seat_feed.read_events(path, total - 3))
        check_eq(got, ([wrapped(total - 2),
                        wrapped(total - 1),
                        wrapped(total)], total),
                 "inside-tail tuple")
        check_eq((parses, nbytes), (0, 0), "inside-tail io")
        # Copy isolation on the scan path too.
        scanned = seat_feed.read_events_page(path, 0)
        scanned["events"][0]["event"]["text"] = "MUTATED"
        check_eq(seat_feed.read_events_page(path, 0),
                 page(range(1, 1001), 1000, truncated=True),
                 "scan mutation isolation")


def test_reset_and_cursor_shapes():
    reset_cache("reset")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, [1, 2, 3])
        # Reset, cache path: cursor ahead of the true last
        # answers the true last with reset true.
        check_eq(seat_feed.read_events_page(path, 99),
                 page([], 3, reset=True), "cache reset page")
        check_eq(seat_feed.read_events_page(path, 3),
                 page([], 3), "cursor at last page")
        # Reset, scan path (direct and empty/malformed).
        check_eq(seat_feed._scan_events_page(path, 99),
                 page([], 3, reset=True), "scan reset page")
        empty = os.path.join(d, "empty.jsonl")
        write_raw(empty, b"")
        check_eq(seat_feed.read_events_page(empty, 5),
                 page([], 0, reset=True),
                 "empty cache reset page")
        check_eq(seat_feed.read_events_page(empty, 0),
                 page([], 0), "empty cache page")
        check_eq(seat_feed._scan_events_page(empty, 5),
                 page([], 0, reset=True),
                 "empty scan reset page")
        check_eq(seat_feed.read_last_seq(empty), 0,
                 "empty last seq")
        bad = os.path.join(d, "bad.jsonl")
        write_raw(bad, b"junk\n{\"seq\": true}\n")
        check_eq(seat_feed.read_events_page(bad, 5),
                 page([], 0, reset=True),
                 "malformed-only cache reset page")
        check_eq(seat_feed._scan_events_page(bad, 5),
                 page([], 0, reset=True),
                 "malformed-only scan reset page")
        check_eq(seat_feed.read_last_seq(bad), 0,
                 "malformed-only last seq")
        # Cache-path truncation via the provisional tail:
        # 1000 recorded + 1 provisional overflows the
        # reply cap from zero, fits exactly from one.
        reset_cache("cache truncation")
        full = os.path.join(d, "full.jsonl")
        write_events(full, range(1, 1001))
        with open(full, "a") as f:
            f.write(json.dumps(event(1001)))
        check_eq(seat_feed.read_events_page(full, 0),
                 page(range(1, 1001), 1000, truncated=True),
                 "cache-path truncated page")
        check_eq(seat_feed.read_events_page(full, 1),
                 page(range(2, 1002), 1001),
                 "cache-path exact-fit page")
        # Cursor type shapes, residuals pinned: negative,
        # bool, and float compare numerically; huge resets;
        # a string cursor raises TypeError and the lock is
        # released for the next poll.
        reset_cache("cursor shapes")
        check_eq(seat_feed.read_events_page(path, -1),
                 page([1, 2, 3], 3), "negative cursor page")
        check_eq(seat_feed.read_events_page(path, True),
                 page([2, 3], 3), "bool cursor page")
        check_eq(seat_feed.read_events_page(path, 1.5),
                 page([2, 3], 3), "float cursor page")
        check_eq(seat_feed.read_events_page(path, 10 ** 30),
                 page([], 3, reset=True), "huge cursor page")
        check_eq(seat_feed._scan_events_page(path, -1),
                 page([1, 2, 3], 3), "scan negative cursor")
        raised = None
        try:
            seat_feed.read_events_page(path, "1")
        except TypeError as exc:
            raised = exc
        check(raised is not None,
              "string cursor raises TypeError")
        check_eq(seat_feed.read_events_page(path, 0),
                 page([1, 2, 3], 3),
                 "poll after string cursor error")


def line_of_len(seq, total):
    base = json.dumps({"seq": seq, "kind": "chat",
                       "text": ""})
    return json.dumps({"seq": seq, "kind": "chat",
                       "text": "x" * (total - len(base))})


def test_oversized_boundaries():
    old = seat_feed.MAX_EVENT_LINE_BYTES
    seat_feed.MAX_EVENT_LINE_BYTES = 64
    try:
        with tempfile.TemporaryDirectory() as d:
            # Exact-cap complete line serves; cap+1 complete
            # line (valid JSON) is skipped like malformed.
            reset_cache("exact cap complete")
            path = os.path.join(d, "exact.jsonl")
            write_raw(path, (line_of_len(1, 64)
                             + "\n").encode())
            check_eq(len(line_of_len(1, 64)), 64,
                     "exact-cap fixture length")
            got = seat_feed.read_events_page(path, 0)
            check_eq([e["idx"] for e in got["events"]], [1],
                     "exact-cap complete served")
            check_eq((got["last"], got["reset"],
                      got["truncated"]), (1, False, False),
                     "exact-cap complete surface")
            check_state(path, 65, 1, None, None, None, None,
                        got["events"], "exact-cap complete")
            reset_cache("over cap complete")
            path = os.path.join(d, "over.jsonl")
            write_raw(path, (line_of_len(1, 65) + "\n"
                             + json.dumps(event(2))
                             + "\n").encode())
            check_eq(seat_feed.read_events_page(path, 0),
                     page([2], 2),
                     "cap+1 valid JSON complete skipped")
            check_eq(seat_feed._scan_events_page(path, 0),
                     page([2], 2),
                     "cap+1 valid JSON scan skipped")
            # Exact-cap partial serves provisionally;
            # cap+1 partial is never held or served.
            reset_cache("exact cap partial")
            path = os.path.join(d, "exactp.jsonl")
            write_raw(path, line_of_len(1, 64).encode())
            got = seat_feed.read_events_page(path, 0)
            check_eq([e["idx"] for e in got["events"]], [1],
                     "exact-cap partial served")
            check_eq(got["last"], 1, "exact-cap partial last")
            state = state_of(path)
            check_eq(state["offset"], 0,
                     "exact-cap partial offset")
            check_eq(state["tail_raw"],
                     line_of_len(1, 64).encode(),
                     "exact-cap partial tail_raw")
            check_eq(state["oversized_scanned"], None,
                     "exact-cap partial not oversized")
            reset_cache("over cap partial")
            path = os.path.join(d, "overp.jsonl")
            write_raw(path, line_of_len(1, 65).encode())
            check_eq(seat_feed.read_events_page(path, 0),
                     page([], 0), "cap+1 partial not served")
            check_state(path, 0, None, None, None, None, 65,
                        [], "cap+1 partial")
    finally:
        seat_feed.MAX_EVENT_LINE_BYTES = old
    check_eq(seat_feed.MAX_EVENT_LINE_BYTES, 1024 * 1024,
             "line cap restored after boundary legs")


def test_oversized_partial_bounded_and_skipped():
    old = seat_feed.MAX_EVENT_LINE_BYTES
    seat_feed.MAX_EVENT_LINE_BYTES = 64
    try:
        reset_cache("oversized partial")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "events.jsonl")
            write_events(path, [1])
            first_len = os.path.getsize(path)
            # Giant newline-less partial: not served, not
            # held whole as the provisional tail; full
            # state pinned.
            with open(path, "a") as f:
                f.write("x" * 100000)
            check_eq(seat_feed.read_events_page(path, 1),
                     page([], 1), "oversized partial page")
            check_state(path, first_len, 1, None, None,
                        None, os.path.getsize(path),
                        [wrapped(1)], "oversized partial")
            # A repeat poll re-reads none of it: the scan
            # point already sits at EOF.
            got, parses, nbytes = counted_io(
                lambda: seat_feed.read_events_page(path, 1))
            check_eq(got, page([], 1),
                     "oversized repeat poll page")
            check_eq((parses, nbytes), (0, 0),
                     "oversized repeat poll io")
            # More partial bytes, then the newline and a
            # real event: the over-cap line is skipped and
            # the stream resumes after it.
            with open(path, "a") as f:
                f.write("y" * 5000 + "\n")
            write_events(path, [2], mode="a")
            check_eq(seat_feed.read_events_page(path, 0),
                     page([1, 2], 2),
                     "oversized resume page")
            check_eq(seat_feed.read_last_seq(path), 2,
                     "oversized resume last seq")
            # An over-cap COMPLETE line mid-file (the
            # stale-cursor scan path) is skipped too.
            with open(path, "a") as f:
                f.write("z" * 100000 + "\n")
            write_events(path, [3], mode="a")
            check_eq(seat_feed._scan_events_page(path, 0),
                     page([1, 2, 3], 3),
                     "oversized complete scan page")
            check_eq(seat_feed._scan_events(path, 0),
                     ([wrapped(1), wrapped(2), wrapped(3)],
                      3),
                     "oversized complete scan tuple")
            # Shrink under oversized_scanned (in-place
            # rewrite): the scan restarts from the consumed
            # offset and the stream still resumes.
            reset_cache("oversized shrink")
            path = os.path.join(d, "shrink.jsonl")
            write_events(path, [1])
            offset = os.path.getsize(path)
            with open(path, "a") as f:
                f.write("x" * 100000)
            check_eq(seat_feed.read_events_page(path, 0),
                     page([1], 1), "shrink seed page")
            with open(path, "r+") as f:
                f.truncate(200)
            check_eq(seat_feed.read_events_page(path, 0),
                     page([1], 1), "shrink under scan page")
            check_state(path, offset, 1, None, None, None,
                        200, [wrapped(1)], "shrink state")
            with open(path, "a") as f:
                f.write("\n")
            write_events(path, [2], mode="a")
            check_eq(seat_feed.read_events_page(path, 0),
                     page([1, 2], 2), "shrink resume page")
            # Chunk-boundary newline in the cache drain
            # loop: newline as the last byte of the 65536
            # chunk, and as the first byte of the next.
            for extra in (65535, 65536):
                reset_cache("cache chunk %d" % extra)
                path = os.path.join(
                    d, "chunk%d.jsonl" % extra)
                write_events(path, [1])
                with open(path, "a") as f:
                    f.write("x" * 1000)
                check_eq(seat_feed.read_events_page(path, 1),
                         page([], 1),
                         "cache chunk %d seed" % extra)
                with open(path, "a") as f:
                    f.write("y" * extra + "\n")
                write_events(path, [2], mode="a")
                check_eq(seat_feed.read_events_page(path, 0),
                         page([1, 2], 2),
                         "cache chunk %d resume" % extra)
            # Chunk-boundary newline in the scan drain
            # loop: readline(cap+2) consumes 66 bytes, then
            # the 65536 drain chunk ends on / starts after
            # the newline.
            for total_x in (66 + 65535, 66 + 65536):
                path = os.path.join(
                    d, "scan%d.jsonl" % total_x)
                write_raw(path, ("z" * total_x + "\n"
                                 + json.dumps(event(7))
                                 + "\n").encode())
                check_eq(
                    seat_feed._scan_events_page(path, 0),
                    page([7], 7),
                    "scan chunk %d page" % total_x)
    finally:
        seat_feed.MAX_EVENT_LINE_BYTES = old
    check_eq(seat_feed.MAX_EVENT_LINE_BYTES, 1024 * 1024,
             "line cap restored after oversized legs")


def test_lock_discipline():
    reset_cache("lock")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        total = 1025
        write_events(path, range(1, total + 1))
        check_eq(seat_feed.read_events_page(path, total),
                 page([], total), "lock seed page")
        # _refresh_tail runs under the tail lock on both
        # the page and health paths.
        orig_refresh = seat_feed._refresh_tail
        held = []

        def refresh_spy(p):
            got = seat_feed._tail_lock.acquire(
                blocking=False)
            held.append(not got)
            if got:
                seat_feed._tail_lock.release()
            return orig_refresh(p)

        seat_feed._refresh_tail = refresh_spy
        try:
            check_eq(seat_feed.read_events_page(path, total),
                     page([], total), "lock page under spy")
            check_eq(seat_feed.read_last_seq(path), total,
                     "lock health under spy")
        finally:
            seat_feed._refresh_tail = orig_refresh
        check(seat_feed._refresh_tail is orig_refresh,
              "refresh spy restored")
        check_eq(held, [True, True],
                 "refresh holds the tail lock both paths")
        # The stale scan runs outside the tail lock, and
        # an append landing while the scan starts is not
        # lost: the scan sees it, and the next poll
        # records it exactly once.
        orig_scan = seat_feed._scan_events_page
        lock_free = []

        def scan_spy(p, since):
            got = seat_feed._tail_lock.acquire(
                blocking=False)
            lock_free.append(got)
            if got:
                seat_feed._tail_lock.release()
            write_events(p, [total + 1], mode="a")
            return orig_scan(p, since)

        seat_feed._scan_events_page = scan_spy
        try:
            got = seat_feed.read_events_page(path, 0)
        finally:
            seat_feed._scan_events_page = orig_scan
        check(seat_feed._scan_events_page is orig_scan,
              "scan spy restored")
        check_eq(lock_free, [True],
                 "stale scan does not hold tail lock")
        check_eq(got, page(range(1, 1001), 1000,
                           truncated=True),
                 "append-during-scan first page")
        check_eq(seat_feed.read_events_page(path, total),
                 page([total + 1], total + 1),
                 "append during scan recorded once")
        check_eq(seat_feed.read_last_seq(path), total + 1,
                 "append during scan last seq")


def test_concurrent_pollers_see_prefixes():
    reset_cache("concurrent")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, [1])
        final = 101
        errors = []
        deadline = time.time() + 20

        def poller():
            try:
                while time.time() < deadline:
                    got = seat_feed.read_events_page(path, 0)
                    idxs = [e["idx"]
                            for e in got["events"]]
                    if idxs != list(range(1, got["last"] + 1)):
                        errors.append(
                            ("non-prefix", idxs, got["last"]))
                        return
                    if got["reset"] or got["truncated"]:
                        errors.append(("flags", got))
                        return
                    if got["last"] == final:
                        return
                errors.append(("timeout",))
            except Exception as exc:  # noqa: BLE001
                errors.append(("raised", repr(exc)))

        threads = [threading.Thread(target=poller)
                   for _ in range(4)]
        for t in threads:
            t.start()
        for seq in range(2, final + 1):
            write_events(path, [seq], mode="a")
        for t in threads:
            t.join(timeout=25)
        check_eq([t.is_alive() for t in threads],
                 [False] * 4, "concurrent pollers finish")
        check_eq(errors, [], "concurrent poller errors")
        check_eq(seat_feed.read_events_page(path, 0),
                 page(range(1, final + 1), final),
                 "concurrent final page")


TESTS = [
    ("no bare asserts + shipped bounds",
     test_no_bare_asserts_and_shipped_bounds),
    ("poll at cursor parses nothing",
     test_poll_at_cursor_parses_nothing),
    ("partial tail served once",
     test_partial_tail_served_once),
    ("provisional edges", test_provisional_edges),
    ("malformed matrix", test_malformed_matrix),
    ("replacement and identity",
     test_replacement_and_identity),
    ("aliases and cache clear",
     test_aliases_and_cache_clear),
    ("old cursor scan and boundaries",
     test_old_cursor_scan_and_boundaries),
    ("reset and cursor shapes",
     test_reset_and_cursor_shapes),
    ("oversized boundaries", test_oversized_boundaries),
    ("oversized partial bounded and skipped",
     test_oversized_partial_bounded_and_skipped),
    ("lock discipline", test_lock_discipline),
    ("concurrent pollers see prefixes",
     test_concurrent_pollers_see_prefixes),
]


def main():
    for label, fn in TESTS:
        fn()
        print("%s: PASS (%d checks so far)"
              % (label, CHECKS[0]))
    print("test_seat_feed_incremental_read: PASS "
          "(%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
