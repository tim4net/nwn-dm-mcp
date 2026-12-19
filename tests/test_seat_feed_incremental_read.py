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

Run: python3 tests/test_seat_feed_incremental_read.py
"""
import importlib.util
import json
import os
import sys
import tempfile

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


def write_events(path, seqs, mode="w"):
    with open(path, mode) as f:
        for seq in seqs:
            f.write(json.dumps(
                {"seq": seq, "kind": "chat",
                 "text": f"m{seq}"}) + "\n")


def counted_parses(fn):
    """Run fn with json.loads counted; (result, parses)."""
    orig = json.loads
    calls = [0]

    def counting(*args, **kwargs):
        calls[0] += 1
        return orig(*args, **kwargs)

    json.loads = counting
    try:
        return fn(), calls[0]
    finally:
        json.loads = orig


def test_poll_at_cursor_parses_nothing():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, range(1, 501))
        events, last = seat_feed.read_events(path, 0)
        assert [e["idx"] for e in events] == list(
            range(1, 501)), last
        assert last == 500, last
        # The long-poll tick at the cursor: no append, so
        # no line is re-parsed (was: all 500, every tick).
        (events, last), parses = counted_parses(
            lambda: seat_feed.read_events(path, 500))
        assert events == [] and last == 500, (events, last)
        assert parses == 0, parses
        # /health: last seq only, still no re-parse and no
        # event list built to discard.
        last_seq, parses = counted_parses(
            lambda: seat_feed.read_last_seq(path))
        assert last_seq == 500, last_seq
        assert parses == 0, parses
        # An append parses just the appended lines.
        write_events(path, [501, 502], mode="a")
        (events, last), parses = counted_parses(
            lambda: seat_feed.read_events(path, 500))
        assert [e["idx"] for e in events] == [501, 502], \
            events
        assert last == 502, last
        assert parses == 2, parses


def test_partial_tail_served_once():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, [1])
        # Mid-write line: skipped, not a crash, not served.
        with open(path, "a") as f:
            f.write('{"seq": 2, "kind": "cha')
        events, last = seat_feed.read_events(path, 1)
        assert events == [] and last == 1, (events, last)
        # The write completes but the newline has not
        # landed: a valid tail line serves, as before.
        with open(path, "a") as f:
            f.write('t", "text": "hi"}')
        events, last = seat_feed.read_events(path, 1)
        assert [e["idx"] for e in events] == [2], events
        assert last == 2, last
        # Newline lands: recorded once, never duplicated.
        with open(path, "a") as f:
            f.write("\n")
        events, last = seat_feed.read_events(path, 0)
        assert [e["idx"] for e in events] == [1, 2], events
        assert last == 2, last
        assert seat_feed.read_last_seq(path) == 2


def test_malformed_and_truncation():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        with open(path, "w") as f:
            f.write("not json\n")
            f.write('{"seq": true, "kind": "chat"}\n')
            f.write("[1, 2]\n")
        write_events(path, [7], mode="a")
        events, last = seat_feed.read_events(path, 0)
        assert [e["idx"] for e in events] == [7], events
        assert last == 7, last
        # Truncated/replaced stream restarts from zero
        # instead of serving the stale tail forever.
        write_events(path, [1, 2])
        events, last = seat_feed.read_events(path, 0)
        assert [e["idx"] for e in events] == [1, 2], events
        assert last == 2, last
        # Missing file is still not an error.
        missing = os.path.join(d, "nope.jsonl")
        assert seat_feed.read_events(missing, 5) == ([], 5)
        assert seat_feed.read_last_seq(missing) == 0


def test_old_cursor_falls_back_to_scan():
    total = seat_feed.MAX_CACHED_EVENTS + 25
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, range(1, total + 1))
        # First read retains only the bounded tail...
        events, last = seat_feed.read_events(path, total)
        assert events == [] and last == total, last
        # ...but a cursor older than the tail still gets
        # every event, via the streaming scan, paged at
        # the reply cap with a continuation cursor (#291).
        page = seat_feed.read_events_page(path, 0)
        assert page["truncated"] is True, page
        assert [e["idx"] for e in page["events"]] == list(
            range(1, seat_feed.MAX_EVENTS_REPLY + 1))
        rest = seat_feed.read_events_page(path, page["last"])
        assert [e["idx"] for e in rest["events"]] == list(
            range(seat_feed.MAX_EVENTS_REPLY + 1,
                  total + 1)), rest
        assert rest["last"] == total, rest
        # A cursor inside the retained tail is served from
        # the cache with no re-parse.
        (events, last), parses = counted_parses(
            lambda: seat_feed.read_events(path, total - 3))
        assert [e["idx"] for e in events] == [
            total - 2, total - 1, total], events
        assert parses == 0, parses


def test_oversized_partial_bounded_and_skipped():
    old = seat_feed.MAX_EVENT_LINE_BYTES
    seat_feed.MAX_EVENT_LINE_BYTES = 64
    try:
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "events.jsonl")
            write_events(path, [1])
            # Giant newline-less partial: not served, not
            # held whole as the provisional tail.
            with open(path, "a") as f:
                f.write("x" * 100000)
            events, last = seat_feed.read_events(path, 1)
            assert events == [] and last == 1, (events, last)
            state = seat_feed._tail_cache[
                os.path.abspath(path)]
            assert state["tail_raw"] is None, state
            assert state["oversized_scanned"] == \
                os.path.getsize(path), state
            # A repeat poll re-reads none of it: the scan
            # point already sits at EOF.
            events, last = seat_feed.read_events(path, 1)
            assert events == [] and last == 1, (events, last)
            # More partial bytes, then the newline and a
            # real event: the over-cap line is skipped and
            # the stream resumes after it.
            with open(path, "a") as f:
                f.write("y" * 5000 + "\n")
            write_events(path, [2], mode="a")
            events, last = seat_feed.read_events(path, 1)
            assert [e["idx"] for e in events] == [2], events
            assert last == 2, last
            assert seat_feed.read_last_seq(path) == 2
            # An over-cap COMPLETE line mid-file (the
            # stale-cursor scan path) is skipped too.
            with open(path, "a") as f:
                f.write("z" * 100000 + "\n")
            write_events(path, [3], mode="a")
            events, last = seat_feed._scan_events(path, 0)
            assert [e["idx"] for e in events] == [1, 2, 3], \
                events
            assert last == 3, last
    finally:
        seat_feed.MAX_EVENT_LINE_BYTES = old


def test_stale_scan_does_not_hold_tail_lock():
    total = seat_feed.MAX_CACHED_EVENTS + 25
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, range(1, total + 1))
        seat_feed.read_events(path, total)
        orig = seat_feed._scan_events_page
        lock_free = []

        def spy(p, since):
            got = seat_feed._tail_lock.acquire(
                blocking=False)
            lock_free.append(got)
            if got:
                seat_feed._tail_lock.release()
            return orig(p, since)

        seat_feed._scan_events_page = spy
        try:
            page = seat_feed.read_events_page(path, 0)
        finally:
            seat_feed._scan_events_page = orig
        assert lock_free == [True], lock_free
        assert page["truncated"] is True, page
        assert [e["idx"] for e in page["events"]] == list(
            range(1, seat_feed.MAX_EVENTS_REPLY + 1))
        assert page["last"] == seat_feed.MAX_EVENTS_REPLY


def main():
    test_poll_at_cursor_parses_nothing()
    print("poll at cursor parses nothing: PASS")
    test_partial_tail_served_once()
    print("partial tail served once: PASS")
    test_malformed_and_truncation()
    print("malformed + truncation: PASS")
    test_old_cursor_falls_back_to_scan()
    print("old cursor scan fallback: PASS")
    test_oversized_partial_bounded_and_skipped()
    print("oversized partial bounded + skipped: PASS")
    test_stale_scan_does_not_hold_tail_lock()
    print("stale scan does not hold tail lock: PASS")
    print("test_seat_feed_incremental_read: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
