"""EventSink restart/serialize integrity (#258, #260).

#258: reopening a file whose last line lacks a trailing
newline must not fuse the next event onto that partial line.
#260: a non-serializable field must be counted as dropped,
never raise, and must not consume a seq or enter the mirror.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(__file__), "..", "src"))
from nwn_dm_mcp.events import EventSink  # noqa: E402


def test_partial_last_line_not_fused():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        with open(path, "w") as f:
            f.write(json.dumps({"seq": 1, "kind": "chat"}) + "\n")
            f.write('{"seq": 2, "kind": "cha')  # crash mid-write
        sink = EventSink(path)
        ev = sink.emit({"seat": "s", "kind": "join"})
        assert ev is not None and ev["seq"] == 3, ev
        with open(path) as f:
            raw = f.read()
        lines = raw.splitlines()
        assert len(lines) == 3, lines
        parsed = []
        for ln in lines:
            try:
                parsed.append(json.loads(ln))
            except ValueError:
                pass
        assert [e["seq"] for e in parsed] == [1, 3], parsed


def test_complete_unterminated_tail_preserved():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        with open(path, "w") as f:
            f.write(json.dumps({"seq": 1, "kind": "chat"}))
        sink = EventSink(path)
        ev = sink.emit({"seat": "s", "kind": "join"})
        assert ev is not None and ev["seq"] == 2, ev
        with open(path) as f:
            seqs = [json.loads(ln)["seq"]
                    for ln in f if ln.strip()]
        assert seqs == [1, 2], seqs


def test_nonserializable_counted_not_raised_no_seq_burn():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        sink = EventSink(path)
        ok = sink.emit({"seat": "s", "kind": "chat"})
        assert ok["seq"] == 1
        bad = sink.emit({"seat": "s", "kind": "party",
                         "body": b"\x01\x02"})
        assert bad is None, bad
        st = sink.stats()
        assert st["dropped"] == 1 and st["emitted"] == 1, st
        assert st["last_seq"] == 1, st
        assert [e["seq"] for e in sink.events] == [1]
        nxt = sink.emit({"seat": "s", "kind": "join"})
        assert nxt["seq"] == 2, nxt
        # Restart: no seq reuse.
        sink2 = EventSink(path)
        again = sink2.emit({"seat": "s", "kind": "chat"})
        assert again["seq"] == 3, again
        with open(path) as f:
            seqs = [json.loads(ln)["seq"]
                    for ln in f if ln.strip()]
        assert seqs == [1, 2, 3], seqs


def test_nonserializable_memory_mode():
    sink = EventSink()
    assert sink.emit({"kind": "party", "body": {1, 2}}) is None
    st = sink.stats()
    assert st["dropped"] == 1 and st["emitted"] == 0, st
    assert sink.events == []
    json.dumps(sink.events)


if __name__ == "__main__":
    test_partial_last_line_not_fused()
    test_complete_unterminated_tail_preserved()
    test_nonserializable_counted_not_raised_no_seq_burn()
    test_nonserializable_memory_mode()
    print("test_event_sink_restart_serialize: PASS")
