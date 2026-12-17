#!/usr/bin/env python3
"""EventSink in-memory mirror cap (#107): emit() appended
every stamped event to sink.events forever, even for a
file-backed production sink - a long-lived seat retained a
second, ever-growing copy of its JSONL stream in RAM
(chat text included), unlike the capped session logs
(chat_log 200, message_events 1000). The mirror is now a
bounded recent tail; the file keeps the full stream and
seq/emitted still count every event.

Run: python3 tests/test_event_sink_mirror_cap.py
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


def test_mirror_bounded_file_complete():
    total = MAX_MEMORY_EVENTS + 25
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        sink = EventSink(path)
        for i in range(total):
            out = sink.emit({"seat": "s", "kind": "chat",
                             "text": f"m{i}"})
            assert out["seq"] == i + 1, out
        # Mirror: bounded recent tail, newest last.
        assert len(sink.events) == MAX_MEMORY_EVENTS, \
            len(sink.events)
        assert sink.events[0]["seq"] == 26, sink.events[0]
        assert sink.events[-1]["seq"] == total, sink.events[-1]
        # Counters and file: every event, none evicted.
        st = sink.stats()
        assert st["emitted"] == total, st
        assert st["last_seq"] == total, st
        assert st["dropped"] == 0, st
        with open(path) as f:
            seqs = [json.loads(ln)["seq"] for ln in f]
        assert seqs == list(range(1, total + 1)), seqs[:5]
        # Restart continuity unchanged: seq resumes from
        # the file line count, mirror starts empty.
        sink2 = EventSink(path)
        assert len(sink2.events) == 0
        assert sink2.emit({"seat": "s"})["seq"] == total + 1


def test_memory_only_sink_bounded():
    sink = EventSink()
    for i in range(MAX_MEMORY_EVENTS + 3):
        sink.emit({"seat": "s", "kind": "join"})
    assert len(sink.events) == MAX_MEMORY_EVENTS
    assert [e["seq"] for e in sink.events] == \
        list(range(4, MAX_MEMORY_EVENTS + 4))
    assert sink.stats()["emitted"] == MAX_MEMORY_EVENTS + 3


def main():
    test_mirror_bounded_file_complete()
    test_memory_only_sink_bounded()
    print("test_event_sink_mirror_cap: ok")


if __name__ == "__main__":
    main()
