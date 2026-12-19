#!/usr/bin/env python3
"""#347 recorder/snapshot residual: bounded sequenced party
ring, area-generation stale marking, atomic roster joins,
qualification inside the emit guard + attach validation,
per-recorder containment census, framing-anchored tail
ticks + truncation-marked server text, last-record kind
wins + repository conflict counts, deep-copied snapshots,
pin revalidation, chat_snapshot argument validation.

Run: python3 tests/test_recorder_snapshot_347_residual.py
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import session as sess_mod  # noqa: E402
from nwn_dm_mcp.events import EventSink, SeatEventConfig  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    b = text.encode()
    return struct.pack("<I", len(b)) + b


def p3103(oid, first, last=""):
    body = struct.pack("<I", oid) + exo(first) + exo(last)
    body += struct.pack("<H", 0xFFFF)
    body += b"po_hu_m_01".ljust(16, b"\x00")
    body += bytes([0x01, 0x04, 0x01, 0xD1])
    return msg(0x31, 0x03, body)


def expect_value_error(fn, label):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError(label)


def main():
    # 1. Party ring bounded, sequenced, gap-detectable.
    s = PlayerSession()
    for i in range(250):
        s._record_party(msg(0x0E, 0x03, struct.pack("<I", i)))
    snap = s.party_snapshot()
    assert len(snap) == 200, len(snap)
    assert s.party_messages_total == 250
    assert snap[0]["seq"] == 51 and snap[-1]["seq"] == 250, snap[:1]
    assert [m["seq"] for m in s.party_snapshot(since_seq=248)] == \
        [249, 250]
    assert [m["seq"] for m in s.party_snapshot(limit=2)] == [249, 250]
    expect_value_error(lambda: s.party_snapshot(limit=0),
                       "party limit=0 accepted")
    expect_value_error(lambda: s.party_snapshot(limit=-1),
                       "party limit=-1 accepted")
    expect_value_error(lambda: s.party_snapshot(limit=True),
                       "party limit=True accepted")
    expect_value_error(lambda: s.party_snapshot(since_seq=-1),
                       "party since_seq=-1 accepted")
    expect_value_error(lambda: s.party_snapshot(since_seq=1.5),
                       "party since_seq float accepted")

    # 7b. chat_snapshot argument validation.
    expect_value_error(lambda: s.chat_snapshot(limit=0),
                       "chat limit=0 accepted")
    expect_value_error(lambda: s.chat_snapshot(limit=-1),
                       "chat limit=-1 accepted")
    expect_value_error(lambda: s.chat_snapshot(limit="5"),
                       "chat limit str accepted")
    expect_value_error(lambda: s.chat_snapshot(limit=2.0),
                       "chat limit float accepted")
    expect_value_error(lambda: s.chat_snapshot(since_seq=-2),
                       "chat since_seq=-2 accepted")
    expect_value_error(lambda: s.chat_snapshot(since_seq=True),
                       "chat since_seq bool accepted")
    assert s.chat_snapshot(limit=5, since_seq=0) == []

    # 3. Duplicate roster push in one payload: one join event.
    s = PlayerSession()
    sink = EventSink(None)
    s.configure_events(
        SeatEventConfig(seat="t", own_names=("Hero",)), sink)
    s._record_roster(p3103(0x7FFFFFFB, "Hero")
                     + p3103(0x7FFFFFFB, "Hero"))
    joins = [e for e in sink.events if e["kind"] == "join"]
    assert len(joins) == 1, joins
    # Refresh is not a second join either.
    s._record_roster(p3103(0x7FFFFFFB, "Hero"))
    joins = [e for e in sink.events if e["kind"] == "join"]
    assert len(joins) == 1, joins

    # 4a. Attach-time pair validation.
    cfg = SeatEventConfig(seat="t")
    expect_value_error(lambda: s.configure_events(cfg, None),
                       "half-None pair accepted")
    expect_value_error(lambda: s.configure_events(None, sink),
                       "half-None pair accepted")
    expect_value_error(lambda: s.configure_events(sink, cfg),
                       "swapped pair accepted")
    expect_value_error(lambda: s.configure_events(cfg, object()),
                       "non-sink accepted")
    s.configure_events(None, None)  # detach is legitimate
    assert s.event_config is None and s.event_sink is None

    # 4b. Qualification bug inside the guard: a raising
    # qualify_chat loses no recorder state and raises nothing.
    s = PlayerSession()
    s.configure_events(cfg, EventSink(None))
    orig = sess_mod.qualify_chat

    def boom(config, entry):
        raise RuntimeError("qualify bug")

    sess_mod.qualify_chat = boom
    try:
        talk = msg(0x09, 0x01,
                   struct.pack("<I", 0x7FFFFFFB) + exo("hello")
                   + b"\x00")
        s._record_chat(talk)
    finally:
        sess_mod.qualify_chat = orig
    assert [e["text"] for e in s.chat_snapshot()] == ["hello"]

    # 4c. Per-recorder containment: roster raising must not
    # skip party/chat/server recorders, and is censused.
    s = PlayerSession()

    def bad_roster(payload):
        raise RuntimeError("roster bug")

    s._record_roster = bad_roster
    payload = (msg(0x0E, 0x03, b"\x01\x00\x00\x00")
               + msg(0x12, 0x0B, b"\xcc\x00\x37\x00\x00\x00"
                     b"server notice\x71"))
    s._handle_data_payload(payload)
    assert len(s.party_snapshot()) == 1, s.party_snapshot()
    assert len(s.server_messages) == 1, s.server_messages
    assert s.recorder_errors.get("roster") == 1, s.recorder_errors
    perc = s.perception_snapshot()
    assert perc["stream"]["recorder_errors"] == {"roster": 1}, perc

    # 5a. Tail tick signature inside unwalked bytes with no
    # framing mints nothing; a framed tick in the tail counts.
    s = PlayerSession()
    # Schema-less first message (length overruns) then raw
    # signature bytes inside what would be text.
    junk = b"P\x09\x01" + struct.pack("<I", 9999) \
        + b"chat text P\x36\x02 more text here"
    s._record_server_messages(junk)
    assert s.stream_ticks == 0, s.stream_ticks
    tick = bytes.fromhex("5036020b0000000000000074")
    s._record_server_messages(junk[:10] + tick)
    assert s.stream_ticks == 1, s.stream_ticks

    # 5b. Server text split by a newline is marked truncated,
    # not silently reduced to its longest fragment.
    s = PlayerSession()
    body = b"\xcc\x00\x37\x00\x00\x00" \
        b"first half here\nsecond half operative\x71"
    s._record_server_messages(msg(0x12, 0x0B, body))
    entry = s.server_messages[0]
    assert entry["text_truncated"] is True, entry
    perc = s.perception_snapshot()
    assert perc["server_texts"][0]["text_truncated"] is True, perc
    s2 = PlayerSession()
    s2._record_server_messages(msg(
        0x12, 0x0B,
        b"\xcc\x00\x37\x00\x00\x00plain notice text\x71"))
    assert s2.server_messages[0]["text_truncated"] is False

    # 6 + 2 + 7a. Object-stream kind flips with last record,
    # player_update mints nothing, repository conflicts count,
    # cross-area entries marked stale, snapshots deep-copied.
    s = PlayerSession()
    orig_parse = sess_mod.parse_object_update
    batches = [
        [{"kind": "area_object", "object_id": 100}],
        [{"kind": "update_object", "object_id": 100,
          "wire_oid": 100 | 0x80000000, "position": [1.0, 2.0, 0.0],
          "target": [3.0, 4.0, 0.0], "mask": 0x07}],
        [{"kind": "area_object", "object_id": 100}],
        [{"kind": "player_update", "object_id": 200,
          "rest_len": 0, "rest_hex": "", "mask": None,
          "body_len": 0, "bundled_hex": None}],
        [{"kind": "bundled_add", "object_id": 100, "subtype": 5,
          "wire_oid": 100 | 0x80000000, "position": [5.0, 6.0, 0.0],
          "name": "Spawned"}],
        [{"kind": "repository_items", "items": [
            {"tag": "R", "op": "A", "object_id": 0, "grid": [0, 0]},
            {"tag": "R", "op": "D", "object_id": 999, "grid": [0, 0]},
            {"tag": "R", "op": "M", "object_id": 998, "grid": [1, 1]},
            {"tag": "R", "op": "A", "object_id": 900,
             "grid": [2, 2], "name": "Helm"}]}],
    ]
    try:
        for batch in batches:
            sess_mod.parse_object_update = \
                lambda raw, b=batch: [dict(r) for r in b]
            s._record_object_stream(msg(0x05, 0x01, b"\x00" * 8))
            if batch[0]["kind"] == "area_object" \
                    and s.object_stream[100]["updates"] == 1:
                assert s.object_stream[100]["kind"] == "area"
            if batch[0]["kind"] == "update_object":
                e = s.object_stream[100]
                assert e["kind"] == "creature", e
                assert e["position"] == [1.0, 2.0, 0.0], e
    finally:
        sess_mod.parse_object_update = orig_parse
    e = s.object_stream[100]
    assert e["kind"] == "creature", e  # bundled_add subtype 5 last
    assert 200 not in s.object_stream, s.object_stream
    assert s.repository_conflicts == 3, s.repository_conflicts
    perc = s.perception_snapshot()
    assert perc["stream"]["repository_conflicts"] == 3, perc

    # Deep copy: mutating snapshot position/items must not
    # reach seat state.
    snap_objs = s.object_stream_snapshot()
    snap_objs[0]["position"][0] = 999.0
    assert s.object_stream[100]["position"][0] == 5.0
    perc = s.perception_snapshot()
    perc["stream"]["repository_items"]["items"][0]["grid"][0] = 77
    perc["stream"]["repository_items_by_tag"]["R"]["items"][0][
        "grid"][0] = 78
    assert s.repository_items["items"][-1]["grid"] == [2, 2]
    assert s.repository_items_by_tag["R"]["items"][900]["grid"] == \
        [2, 2]

    # Cross-area: entries from the prior area generation are
    # marked stale_area in snapshots, refreshed ones are not.
    gen_before = s._area_generation
    parsed = {"resref": "area_a", "name": "A",
              "position": [0.0, 0.0, 0.0], "facing": 0.0,
              "area_oid": 1, "received_at": time.time()}
    # Simulate a transition through the recorder path helper:
    s._note_area_transition(parsed)
    s.current_area = parsed
    assert s._area_generation == gen_before + 1
    objs = {o["object_id"]: o for o in s.object_stream_snapshot()}
    assert objs[100]["stale_area"] is True, objs
    perc = s.perception_snapshot()
    repo = perc["stream"]["repository_items"]
    assert repo["stale_area"] is True, repo
    tags = perc["stream"]["repository_items_by_tag"]
    assert tags["R"]["stale_area"] is True, tags

    # Roster stale flag past the reap bound.
    s.roster[0x7FFFFFFB] = {
        "object_id": 0x7FFFFFFB, "name": "Old",
        "seen_at": time.time() - 1000}
    s.roster[0x7FFFFFFA] = {
        "object_id": 0x7FFFFFFA, "name": "Fresh",
        "seen_at": time.time()}
    roster = {r["object_id"]: r for r in s.roster_snapshot()}
    assert roster[0x7FFFFFFB]["stale"] is True, roster
    assert roster[0x7FFFFFFA]["stale"] is False, roster

    # 7c. Pin revalidation: pinned oid departs (no longer in
    # roster), pin must not stick to the departed oid.
    s = PlayerSession()
    s._selected_name = "Hero"
    s.in_world_at = time.time()
    s.roster[0x7FFFFFF0] = {"object_id": 0x7FFFFFF0, "name": "Hero",
                            "seen_at": time.time()}
    s.roster[0x7FFFFFF5] = {"object_id": 0x7FFFFFF5, "name": "Hero",
                            "seen_at": time.time()}
    assert s._own_object_id() == 0x7FFFFFF0
    del s.roster[0x7FFFFFF0]
    assert s._own_object_id() == 0x7FFFFFF5, s._pinned_own_oid

    print("test_recorder_snapshot_347_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
