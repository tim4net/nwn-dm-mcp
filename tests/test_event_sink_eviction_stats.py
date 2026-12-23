#!/usr/bin/env python3
"""EventSink mirror eviction accounting (#107): the bounded
mirror from #195 evicted silently - stats()/dropped gave no
sign the tail had rolled, and sink.events was a live deque
(not json-serializable, mutable under the caller). Evictions
now count in stats()["evicted"] (separate from dropped,
which stays failed-file-writes only), stats reports the
mirror size/cap, and sink.events is a plain-list snapshot.

Audit #576 hardening: counted check() verdict that survives
-O (no bare assert carries a verdict, AST leg pins that);
full 11-key stats dict pinned per leg with the shipped
literal cap 1000 (never the imported constant alone) and
exact int types; file leg parses the JSONL and pins the
full seq/text sequence including the evicted head; mirror
head/tail/full-window seq and text pins on the cap+25 and
cap+1 legs; evicted-versus-dropped separation witnessed
with failure legs in both orders (drop before eviction,
drop after eviction, seq not consumed by a drop); snapshot
element-mutation, distinct-object and full json round-trip
pins; empty / cap-1 / repeated-stats / stats-after-snapshot
-mutation boundaries and the exact emit return contract;
realpath path derivation.

Residuals pinned, not endorsed: nested event values stay
shared between caller, mirror and return (documented
shallow-copy contract in events.py) - only top-level dict
isolation is pinned here; no live seat or server is driven.

Run: python3 tests/test_event_sink_eviction_stats.py
(plain and -O must report the identical check count)
"""
import ast
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from nwn_dm_mcp.events import (  # noqa: E402
    MAX_MEMORY_EVENTS, EventSink)

CAP = 1000
TS = 1000.0

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check %d failed: %s" % (CHECKS[0], msg))


def check_eq(got, want, msg):
    check(got == want,
          "%s: got %r want %r" % (msg, got, want))


def want_stats(path, emitted, dropped, evicted, mirrored,
               last_seq):
    return {"file": path, "emitted": emitted,
            "dropped": dropped, "evicted": evicted,
            "fsync_failures": 0, "partial_writes": 0,
            "seq_out_of_order": 0, "path_error": None,
            "mirrored": mirrored, "mirror_cap": CAP,
            "last_seq": last_seq}


def check_stats(sink, want, msg):
    got = sink.stats()
    check_eq(got, want, msg + " full stats dict")
    check_eq(sorted(got), sorted(want),
             msg + " stats key set")
    for key in ("emitted", "dropped", "evicted",
                "fsync_failures", "partial_writes",
                "seq_out_of_order", "mirrored",
                "mirror_cap", "last_seq"):
        check(type(got[key]) is int,
              "%s stats %s exact int type, got %r"
              % (msg, key, type(got[key])))


def stamped(i, seat="s", kind="chat"):
    return {"seat": seat, "kind": kind, "text": "m%d" % i,
            "seq": i + 1, "ts": TS}


def test_no_bare_asserts_and_literal_cap():
    with open(os.path.realpath(__file__)) as f:
        tree = ast.parse(f.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0,
             "no bare assert carries a verdict (-O leg)")
    check_eq(MAX_MEMORY_EVENTS, CAP,
             "shipped mirror cap literal")
    check(type(MAX_MEMORY_EVENTS) is int,
          "mirror cap exact int type")


def test_eviction_counted_not_dropped():
    total = CAP + 25
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        sink = EventSink(path)
        for i in range(total):
            ret = sink.emit(
                {"seat": "s", "kind": "chat",
                 "text": "m%d" % i}, ts=TS)
            check_eq(ret, stamped(i),
                     "emit return leg %d" % i)
        check_stats(
            sink,
            want_stats(os.path.abspath(path), total, 0, 25,
                       CAP, total),
            "cap+25")
        # Mirror window: head is m25/seq26, tail m1024.
        mirror = sink.events
        check(type(mirror) is list, "mirror is plain list")
        check_eq(len(mirror), CAP, "mirror length cap+25")
        check_eq(mirror[0], stamped(25), "mirror head")
        check_eq(mirror[-1], stamped(total - 1),
                 "mirror tail")
        check_eq([e["seq"] for e in mirror],
                 list(range(26, total + 1)),
                 "mirror full seq window")
        check_eq([e["text"] for e in mirror],
                 ["m%d" % i for i in range(25, total)],
                 "mirror full text window")
        # File still holds every event, parsed in full:
        # eviction lost nothing, evicted head m0 included.
        with open(path) as f:
            lines = f.read().splitlines()
        check_eq(len(lines), total, "file line count")
        parsed = [json.loads(line) for line in lines]
        check_eq(parsed, [stamped(i) for i in range(total)],
                 "file full parsed sequence")
        check_eq(parsed[0]["text"], "m0",
                 "evicted head still in file")


def test_at_cap_no_eviction_then_one():
    sink = EventSink()
    for i in range(CAP):
        sink.emit({"seat": "s", "kind": "chat",
                   "text": "m%d" % i}, ts=TS)
    check_stats(sink, want_stats(None, CAP, 0, 0, CAP, CAP),
                "at cap")
    ret = sink.emit({"seat": "s", "kind": "chat",
                     "text": "m%d" % CAP}, ts=TS)
    check_eq(ret, stamped(CAP), "cap+1 emit return")
    check_stats(
        sink,
        want_stats(None, CAP + 1, 0, 1, CAP, CAP + 1),
        "cap+1")
    mirror = sink.events
    check_eq(len(mirror), CAP, "mirror length cap+1")
    check_eq(mirror[0], stamped(1), "cap+1 mirror head")
    check_eq(mirror[-1], stamped(CAP), "cap+1 mirror tail")
    check_eq([e["seq"] for e in mirror],
             list(range(2, CAP + 2)),
             "cap+1 mirror full seq window")


def test_drop_before_and_after_eviction():
    # Drop first, then evict: counters stay separate and
    # the drop consumes no seq.
    sink = EventSink()
    for i in range(CAP):
        sink.emit({"seat": "s", "kind": "chat",
                   "text": "m%d" % i}, ts=TS)
    bad = sink.emit({"seat": "s", "kind": "chat",
                     "text": "bad", "blob": object()}, ts=TS)
    check_eq(bad, None, "non-serializable emit returns None")
    check_stats(sink, want_stats(None, CAP, 1, 0, CAP, CAP),
                "drop at cap, no eviction yet")
    check_eq(sink.events[-1], stamped(CAP - 1),
             "drop left mirror tail untouched")
    ret = sink.emit({"seat": "s", "kind": "chat",
                     "text": "m%d" % CAP}, ts=TS)
    check_eq(ret["seq"], CAP + 1,
             "drop consumed no seq, next emit continues")
    check_stats(
        sink,
        want_stats(None, CAP + 1, 1, 1, CAP, CAP + 1),
        "eviction after drop")
    # Evict first, then drop: evicted stays put.
    bad2 = sink.emit({"seat": "s", "seq": 7}, ts=TS)
    check_eq(bad2, None, "caller seq key refused as drop")
    check_stats(
        sink,
        want_stats(None, CAP + 1, 2, 1, CAP, CAP + 1),
        "drop after eviction, evicted unmoved")
    check_eq(sink.events[0], stamped(1),
             "drop after eviction left mirror head untouched")


def test_events_snapshot_is_json_list():
    sink = EventSink()
    ret = sink.emit({"seat": "s", "kind": "join"}, ts=TS)
    want_join = {"seat": "s", "kind": "join", "seq": 1,
                 "ts": TS}
    check_eq(ret, want_join, "join emit return exact")
    snap = sink.events
    check(type(snap) is list, "snapshot plain list type")
    check_eq(snap, [want_join], "snapshot contents exact")
    check_eq(json.loads(json.dumps(snap)), [want_join],
             "snapshot json round-trip full dict")
    check(snap[0] is not sink.events[0],
          "snapshot element is a distinct object")
    check(snap is not sink.events,
          "each snapshot is a distinct list")
    # Mutating a snapshot element must not rewrite sink
    # history; appending must not touch the sink; a later
    # emit must not mutate an earlier snapshot.
    snap[0]["kind"] = "forged"
    snap[0]["seq"] = 999
    snap.append({"bogus": True})
    ret2 = sink.emit({"seat": "s", "kind": "chat"}, ts=TS)
    want_chat = {"seat": "s", "kind": "chat", "seq": 2,
                 "ts": TS}
    check_eq(ret2, want_chat, "chat emit return exact")
    check_eq(len(snap), 2, "earlier snapshot length frozen")
    check_eq(sink.events, [want_join, want_chat],
             "sink history immune to snapshot mutation")
    # Mutating an emit return must not touch the mirror.
    ret2["kind"] = "forged"
    check_eq(sink.events, [want_join, want_chat],
             "sink history immune to return mutation")
    check_stats(sink, want_stats(None, 2, 0, 0, 2, 2),
                "stats after snapshot mutation")


def test_boundaries_and_repeat_stats():
    sink = EventSink()
    check_stats(sink, want_stats(None, 0, 0, 0, 0, 0),
                "empty sink")
    check_eq(sink.events, [], "empty mirror")
    for i in range(CAP - 1):
        sink.emit({"seat": "s", "kind": "chat",
                   "text": "m%d" % i}, ts=TS)
    check_stats(
        sink,
        want_stats(None, CAP - 1, 0, 0, CAP - 1, CAP - 1),
        "cap-1")
    first = sink.stats()
    second = sink.stats()
    check_eq(first, second, "repeated stats idempotent")
    check(first is not second,
          "repeated stats distinct dicts")
    first["evicted"] = 999
    check_eq(sink.stats()["evicted"], 0,
             "mutating a stats dict does not move the sink")


LEGS = [
    ("no_bare_asserts_and_literal_cap",
     test_no_bare_asserts_and_literal_cap),
    ("eviction_counted_not_dropped",
     test_eviction_counted_not_dropped),
    ("at_cap_no_eviction_then_one",
     test_at_cap_no_eviction_then_one),
    ("drop_before_and_after_eviction",
     test_drop_before_and_after_eviction),
    ("events_snapshot_is_json_list",
     test_events_snapshot_is_json_list),
    ("boundaries_and_repeat_stats",
     test_boundaries_and_repeat_stats),
]


def main():
    check(len(LEGS) >= 6,
          "leg registry floor %d" % len(LEGS))
    names = [name for name, _fn in LEGS]
    check_eq(len(set(names)), len(names),
             "leg names distinct")
    for name, fn in LEGS:
        try:
            fn()
        except AssertionError as exc:
            raise AssertionError(
                "leg %s: %s" % (name, exc))
    check(CHECKS[0] >= 1100,
          "check count floor %d" % CHECKS[0])
    print("test_event_sink_eviction_stats: ok (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
