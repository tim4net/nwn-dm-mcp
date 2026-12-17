#!/usr/bin/env python3
"""EventSink mirror eviction accounting (#107): the bounded
mirror from #195 evicted silently - stats()/dropped gave no
sign the tail had rolled, and sink.events was a live deque
(not json-serializable, mutable under the caller). Evictions
now count in stats()["evicted"] (separate from dropped,
which stays failed-file-writes only), stats reports the
mirror size/cap, and sink.events is a plain-list snapshot.

Run: python3 tests/test_event_sink_eviction_stats.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.events import (  # noqa: E402
    MAX_MEMORY_EVENTS, EventSink)


def test_eviction_counted_not_dropped():
    total = MAX_MEMORY_EVENTS + 25
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        sink = EventSink(path)
        for i in range(total):
            sink.emit({"seat": "s", "kind": "chat",
                       "text": f"m{i}"})
        st = sink.stats()
        assert st["evicted"] == 25, st
        assert st["dropped"] == 0, st
        assert st["mirrored"] == MAX_MEMORY_EVENTS, st
        assert st["mirror_cap"] == MAX_MEMORY_EVENTS, st
        assert st["emitted"] == total, st
        # File still holds every event: eviction lost nothing.
        with open(path) as f:
            assert sum(1 for _ in f) == total


def test_at_cap_no_eviction_then_one():
    sink = EventSink()
    for _ in range(MAX_MEMORY_EVENTS):
        sink.emit({"seat": "s"})
    assert sink.stats()["evicted"] == 0, sink.stats()
    sink.emit({"seat": "s"})
    st = sink.stats()
    assert st["evicted"] == 1, st
    assert st["mirrored"] == MAX_MEMORY_EVENTS, st
    assert sink.events[0]["seq"] == 2, sink.events[0]


def test_events_snapshot_is_json_list():
    sink = EventSink()
    sink.emit({"seat": "s", "kind": "join"})
    snap = sink.events
    assert isinstance(snap, list), type(snap)
    assert json.loads(json.dumps(snap))[0]["kind"] == "join"
    # Mutating the snapshot must not touch the sink, and a
    # later emit must not mutate an earlier snapshot.
    snap.append({"bogus": True})
    sink.emit({"seat": "s", "kind": "chat"})
    assert len(snap) == 2, snap
    assert [e["kind"] for e in sink.events] == ["join", "chat"]


def main():
    test_eviction_counted_not_dropped()
    test_at_cap_no_eviction_then_one()
    test_events_snapshot_is_json_list()
    print("test_event_sink_eviction_stats: ok")


if __name__ == "__main__":
    main()
