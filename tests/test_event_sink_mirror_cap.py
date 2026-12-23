#!/usr/bin/env python3
"""EventSink in-memory mirror cap (#107): emit() appended
every stamped event to sink.events forever, even for a
file-backed production sink - a long-lived seat retained a
second, ever-growing copy of its JSONL stream in RAM
(chat text included), unlike the capped session logs
(chat_log 200, message_events 1000). The mirror is now a
bounded recent tail; the file keeps the full stream and
seq/emitted still count every event. The bound is a
COUNT bound, not a byte bound: at the shipped values the
mirror can retain 1000 events of up to 65536 serialized
bytes each (65536000 bytes plus object overhead).

Audit #583 hardening: counted check() verdict that
survives -O (no bare assert carries a verdict); shipped
cap 1000 and payload cap 65536 pinned by value; exact
cap-1 / cap / cap+1 transition with full stats dict and
exact head/tail content at each step; file leg pins the
exact parsed event list, exact raw bytes with trailing
newline, full stats (evicted 25, dropped 0), and exact
return values; restart legs pin full stats before and
after, mirror content, file after restart, a second
restart, and tail-scan recovery (maximum stamped seq,
not line count: blank, garbage, foreign-seq, partial and
out-of-order lines); refused emits at an exactly-full
mirror (non-dict, caller seq/ts, non-serializable,
non-str key, NaN, Infinity) pin return None, dropped
count, and mirror/file/head/evicted/last_seq unchanged,
with the next good emit taking the next seq; oversize
truncation reaching the mirror pinned exact; return and
snapshot copy isolation pinned; threaded emit/snapshot
leg pins contiguous ordered mirror seqs in every captured
snapshot and the exact final tail/stats; retained
serialized mirror bytes measured for a known leg.

Residuals pinned, not endorsed: the cap bounds entry
count only, so worst-case retained bytes are the
arithmetic product above, not a measured RAM ceiling;
copy isolation is shallow - nested values stay shared
between caller, return value, snapshot and mirror;
durability is witnessed as exact flushed file bytes, not
an OS-crash fsync test; the oversize keep-length (65400
chars for the leg below) is the current truncation
formula outcome, pinned so a change is visible.

Run: python3 tests/test_event_sink_mirror_cap.py
(plain and -O must report the identical check count)
"""
import json
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.events import (  # noqa: E402
    MAX_EVENT_PAYLOAD_BYTES, MAX_MEMORY_EVENTS, EventSink)

CHECKS = [0]
TS = 1700000000.0
SHIPPED_CAP = 1000
SHIPPED_PAYLOAD_CAP = 65536


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check %d failed: %s" % (CHECKS[0], msg))


def expected(i):
    """Exact stamped event for zero-based emit index i."""
    return {"seat": "s", "kind": "chat", "text": "m%d" % i,
            "seq": i + 1, "ts": TS}


def emit_i(sink, i):
    return sink.emit(
        {"seat": "s", "kind": "chat", "text": "m%d" % i},
        ts=TS)


def stats(file, emitted, dropped, evicted, mirrored,
          last_seq, seq_out_of_order=0):
    return {"file": file, "emitted": emitted,
            "dropped": dropped, "evicted": evicted,
            "fsync_failures": 0, "partial_writes": 0,
            "seq_out_of_order": seq_out_of_order,
            "path_error": None, "mirrored": mirrored,
            "mirror_cap": SHIPPED_CAP,
            "last_seq": last_seq}


# Shipped values pinned by literal, before any leg runs.
check(MAX_MEMORY_EVENTS == SHIPPED_CAP,
      "shipped MAX_MEMORY_EVENTS %r" % MAX_MEMORY_EVENTS)
check(MAX_EVENT_PAYLOAD_BYTES == SHIPPED_PAYLOAD_CAP,
      "shipped MAX_EVENT_PAYLOAD_BYTES %r"
      % MAX_EVENT_PAYLOAD_BYTES)
check(SHIPPED_CAP * SHIPPED_PAYLOAD_CAP == 65536000,
      "worst-case retained serialized bytes arithmetic")


def refused_matrix(sink, file, emitted, evicted, mirrored,
                   last_seq, head):
    """Every refused shape at a full mirror: counted drop,
    no eviction, no seq consumed, head unchanged."""
    bad = [
        ["not-a-dict"],
        {"seat": "s", "kind": "chat", "seq": 1},
        {"seat": "s", "kind": "chat", "ts": TS},
        {"seat": "s", "kind": "chat", "v": object()},
        {1: "non-str key"},
        {"seat": "s", "kind": "chat", "v": float("nan")},
        {"seat": "s", "kind": "chat", "v": float("inf")},
    ]
    for n, event in enumerate(bad, 1):
        out = sink.emit(event, ts=TS)
        check(out is None,
              "refused %d return %r" % (n, out))
        check(sink.stats() == stats(
            file, emitted, n, evicted, mirrored, last_seq),
            "refused %d stats %r" % (n, sink.stats()))
        check(sink.events[0] == head,
              "refused %d head %r" % (n, sink.events[0]))
    return len(bad)


def test_boundary_and_refusals():
    sink = EventSink()
    check(sink.events == [], "empty mirror %r" % sink.events)
    check(sink.stats() == stats(None, 0, 0, 0, 0, 0),
          "empty stats %r" % sink.stats())
    for i in range(SHIPPED_CAP - 1):
        out = emit_i(sink, i)
        if i in (0, SHIPPED_CAP - 2):
            check(out == expected(i),
                  "return at %d %r" % (i, out))
    # cap-1: nothing evicted yet.
    check(sink.events == [expected(i)
                          for i in range(SHIPPED_CAP - 1)],
          "cap-1 mirror content")
    check(sink.stats() == stats(
        None, SHIPPED_CAP - 1, 0, 0, SHIPPED_CAP - 1,
        SHIPPED_CAP - 1),
        "cap-1 stats %r" % sink.stats())
    # cap: exactly full, still nothing evicted.
    check(emit_i(sink, SHIPPED_CAP - 1)
          == expected(SHIPPED_CAP - 1), "cap return")
    check(sink.events[0] == expected(0),
          "cap head %r" % sink.events[0])
    check(sink.events[-1] == expected(SHIPPED_CAP - 1),
          "cap tail %r" % sink.events[-1])
    check(sink.stats() == stats(
        None, SHIPPED_CAP, 0, 0, SHIPPED_CAP, SHIPPED_CAP),
        "cap stats %r" % sink.stats())
    # Refusals at exactly-full must not evict a good entry
    # or consume seq.
    dropped = refused_matrix(
        sink, None, SHIPPED_CAP, 0, SHIPPED_CAP,
        SHIPPED_CAP, expected(0))
    # cap+1: first eviction, exactly one, oldest gone.
    check(emit_i(sink, SHIPPED_CAP) == expected(SHIPPED_CAP),
          "cap+1 return")
    check(sink.events == [expected(i) for i in
                          range(1, SHIPPED_CAP + 1)],
          "cap+1 mirror content")
    check(sink.stats() == stats(
        None, SHIPPED_CAP + 1, dropped, 1, SHIPPED_CAP,
        SHIPPED_CAP + 1),
        "cap+1 stats %r" % sink.stats())


def test_mirror_bounded_file_complete():
    total = SHIPPED_CAP + 25
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        sink = EventSink(path)
        check(sink.stats() == stats(path, 0, 0, 0, 0, 0),
              "fresh file stats %r" % sink.stats())
        for i in range(total):
            out = emit_i(sink, i)
            if i in (0, SHIPPED_CAP - 1, SHIPPED_CAP,
                     total - 1):
                check(out == expected(i),
                      "file return at %d %r" % (i, out))
        check(sink.events == [expected(i) for i in
                              range(25, total)],
              "file mirror exact tail")
        check(sink.stats() == stats(
            path, total, 0, 25, SHIPPED_CAP, total),
            "file stats %r" % sink.stats())
        with open(path, "rb") as f:
            raw = f.read()
        want_raw = b"".join(
            (json.dumps(expected(i)) + "\n").encode()
            for i in range(total))
        check(raw == want_raw, "file raw bytes exact")
        check(raw.endswith(b"\n") and b"\n\n" not in raw,
              "file newline termination")
        check([json.loads(ln) for ln in raw.splitlines()]
              == [expected(i) for i in range(total)],
              "file parsed events exact")
        # Refusals at a full file-backed mirror leave the
        # file bytes, mirror and evicted count untouched.
        dropped = refused_matrix(
            sink, path, total, 25, SHIPPED_CAP, total,
            expected(25))
        with open(path, "rb") as f:
            check(f.read() == want_raw,
                  "file bytes after refusals")
        # Restart: seq resumes from the maximum stamped seq
        # in the tail scan (not the line count), mirror
        # starts empty, counters restart at zero.
        sink2 = EventSink(path)
        check(sink2.events == [],
              "restart mirror %r" % sink2.events)
        check(sink2.stats() == stats(
            path, 0, 0, 0, 0, total),
            "restart stats %r" % sink2.stats())
        check(emit_i(sink2, total) == expected(total),
              "restart return")
        check(sink2.events == [expected(total)],
              "restart mirror content %r" % sink2.events)
        check(sink2.stats() == stats(
            path, 1, 0, 0, 1, total + 1),
            "restart stats after emit %r" % sink2.stats())
        with open(path, "rb") as f:
            raw2 = f.read()
        check(raw2 == want_raw + (
            json.dumps(expected(total)) + "\n").encode(),
            "file bytes after restart emit")
        # Second restart continues the same way.
        sink3 = EventSink(path)
        check(sink3.stats() == stats(
            path, 0, 0, 0, 0, total + 1),
            "second restart stats %r" % sink3.stats())
        check(emit_i(sink3, total + 1) == expected(total + 1),
              "second restart return")
        check(sink3.events == [expected(total + 1)],
              "second restart mirror %r" % sink3.events)
        check(dropped == 7, "refused count %r" % dropped)


def test_restart_tail_scan_recovery():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        partial = b'{"seq": 50, "kind": "cha'
        lines = [
            json.dumps({"seq": 5, "kind": "chat"}).encode(),
            b"",
            b"garbage not json",
            json.dumps({"seq": 999}).encode(),
            json.dumps({"seq": 9, "kind": "chat"}).encode(),
        ]
        seed = b"\n".join(lines) + b"\n" + partial
        with open(path, "wb") as f:
            f.write(seed)
        sink = EventSink(path)
        # Maximum stamped seq with a kind wins: not the
        # line count, not the foreign 999, not the partial.
        check(sink.stats() == stats(path, 0, 0, 0, 0, 9),
              "tail-scan stats %r" % sink.stats())
        check(emit_i(sink, 9) == expected(9),
              "tail-scan next return")
        with open(path, "rb") as f:
            raw = f.read()
        check(raw == seed + b"\n" + (
            json.dumps(expected(9)) + "\n").encode(),
            "partial tail isolated by separator")
        # Out-of-order tail recovers to the maximum and
        # counts the disorder.
        path2 = os.path.join(d, "ooo.jsonl")
        with open(path2, "wb") as f:
            f.write((json.dumps({"seq": 9, "kind": "chat"})
                     + "\n").encode())
            f.write((json.dumps({"seq": 7, "kind": "chat"})
                     + "\n").encode())
        sink2 = EventSink(path2)
        check(sink2.stats() == stats(
            path2, 0, 0, 0, 0, 9, seq_out_of_order=1),
            "out-of-order stats %r" % sink2.stats())
        check(emit_i(sink2, 9) == expected(9),
              "out-of-order next return")


def test_memory_only_sink_bounded():
    sink = EventSink()
    for i in range(SHIPPED_CAP + 3):
        out = sink.emit({"seat": "s", "kind": "join"}, ts=TS)
        if i == SHIPPED_CAP + 2:
            check(out == {"seat": "s", "kind": "join",
                          "seq": SHIPPED_CAP + 3, "ts": TS},
                  "memory-only last return %r" % out)
    check(sink.events == [
        {"seat": "s", "kind": "join", "seq": seq, "ts": TS}
        for seq in range(4, SHIPPED_CAP + 4)],
        "memory-only mirror exact")
    check(sink.stats() == stats(
        None, SHIPPED_CAP + 3, 0, 3, SHIPPED_CAP,
        SHIPPED_CAP + 3),
        "memory-only stats %r" % sink.stats())


def test_copy_isolation_and_retained_bytes():
    sink = EventSink()
    nested = [1, 2]
    event = {"seat": "s", "kind": "chat", "text": "hi",
             "nested": nested}
    out = sink.emit(event, ts=TS)
    want = {"seat": "s", "kind": "chat", "text": "hi",
            "nested": [1, 2], "seq": 1, "ts": TS}
    check(out == want, "isolation return %r" % out)
    out["text"] = "mutated"
    out["seq"] = 999
    snap = sink.events
    snap[0]["text"] = "snapshot mutated"
    snap.append({"seq": 1000})
    check(sink.events == [want],
          "mirror after return/snapshot mutation %r"
          % sink.events)
    # Residual: nested values stay shared (shallow copies).
    out["nested"].append(3)
    check(sink.events[0]["nested"] == [1, 2, 3],
          "nested shared residual %r" % sink.events)
    check(nested == [1, 2, 3],
          "caller nested shared residual %r" % nested)
    # Retained serialized bytes measured for a known leg.
    sink2 = EventSink()
    for i in range(3):
        emit_i(sink2, i)
    retained = sum(len((json.dumps(e) + "\n").encode())
                   for e in sink2.events)
    want_retained = sum(
        len((json.dumps(expected(i)) + "\n").encode())
        for i in range(3))
    check(retained == want_retained,
          "retained bytes %r want %r"
          % (retained, want_retained))
    check(sink2.stats() == stats(None, 3, 0, 0, 3, 3),
          "retained leg stats %r" % sink2.stats())


def test_oversize_truncation_reaches_mirror():
    sink = EventSink()
    out = sink.emit(
        {"seat": "s", "kind": "chat", "text": "x" * 100000},
        ts=TS)
    check(out["seq"] == 1 and out["ts"] == TS,
          "oversize stamp %r" % {k: out[k]
                                 for k in ("seq", "ts")})
    check(out.get("_truncated") is True,
          "oversize marker %r" % out.get("_truncated"))
    check(len(out["text"]) == 65400,
          "oversize keep length %r" % len(out["text"]))
    check(out["text"] == "x" * 65400, "oversize text prefix")
    line = (json.dumps(out) + "\n").encode()
    check(len(line) == 65492,
          "oversize line bytes %r" % len(line))
    check(len(line) <= SHIPPED_PAYLOAD_CAP,
          "oversize line within payload cap")
    check(sink.events == [out],
          "oversize mirror carries truncated verdict")
    check(sink.stats() == stats(None, 1, 0, 0, 1, 1),
          "oversize stats %r" % sink.stats())


def test_threaded_emit_snapshot_order():
    sink = EventSink()
    per_worker = 300
    workers = 4
    total = per_worker * workers
    returns = []
    snapshots = []
    done = threading.Event()
    lock = threading.Lock()

    def snapshotter():
        while not done.is_set():
            snap = sink.events
            if snap:
                snapshots.append([e["seq"] for e in snap])
            time.sleep(0.001)

    def worker(w):
        for i in range(per_worker):
            out = sink.emit(
                {"seat": "s", "kind": "chat",
                 "text": "w%d-%d" % (w, i)}, ts=TS)
            with lock:
                returns.append(out)
            time.sleep(0.0002)

    snap_thread = threading.Thread(target=snapshotter)
    snap_thread.start()
    threads = [threading.Thread(target=worker, args=(w,))
               for w in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    done.set()
    snap_thread.join()
    check(len(snapshots) >= 5,
          "snapshots captured %r" % len(snapshots))
    check(all(s == list(range(s[0], s[0] + len(s)))
              for s in snapshots),
          "every snapshot contiguous ordered")
    check(all(len(s) <= SHIPPED_CAP for s in snapshots),
          "every snapshot within cap")
    check(sorted(o["seq"] for o in returns)
          == list(range(1, total + 1)),
          "threaded return seqs unique complete")
    check([e["seq"] for e in sink.events]
          == list(range(total - SHIPPED_CAP + 1, total + 1)),
          "threaded final mirror tail")
    check(sink.stats() == stats(
        None, total, 0, total - SHIPPED_CAP, SHIPPED_CAP,
        total),
        "threaded stats %r" % sink.stats())


def main():
    test_boundary_and_refusals()
    test_mirror_bounded_file_complete()
    test_restart_tail_scan_recovery()
    test_memory_only_sink_bounded()
    test_copy_isolation_and_retained_bytes()
    test_oversize_truncation_reaches_mirror()
    test_threaded_emit_snapshot_order()
    print("test_event_sink_mirror_cap: ok (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
