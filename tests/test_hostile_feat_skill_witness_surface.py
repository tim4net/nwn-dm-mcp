#!/usr/bin/env python3
"""Hostile feat/skill witness surface (#282 desk pin).

Rows: knockdown/disarm (refusal-path only) and taunt
(refusal feedback only). Wire forms are pinned
(UseFeat 6/06, UseSkill 6/07; INTERACT.md lane-4) and
the queue witness exists, but it returned on the FIRST
(5, 1) action record naming the target -- before the
combat round resolves -- so the effect traffic the flip
needs (feedback, (18, x) combat minors, target prone /
weapon-drop entry change, a disarmed weapon appearing)
landed after the result and was unattributable, and a
taunt refusal feedback id 0 read the same as silence.
Major-18 minors other than 0x0B were not recorded at all.

This pin: use_feat_witnessed / use_skill_witnessed wait
the full effect window and bracket it (target entry
before/records/after, appeared/disappeared oids, new
server texts with feedback ids, new chat, major-18
census delta + samples, Delete totals), and the session
retains a bounded major-18 census on perception.

Run: python3 tests/test_hostile_feat_skill_witness_surface.py
"""
import os
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OWN = 0x7FFFFFDB
TARGET = 0x7A6D
# Mask-0x07 position record for OWN (live fixture shape,
# tests/test_mode_toggle_witness_surface.py).
MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")


def frame(maj, mino, body):
    return (bytes([0x50, maj, mino])
            + struct.pack("<I", 6 + len(body)) + body)


def main():
    # Major-18 census: a non-0x0B minor (combat-traffic
    # candidate) is counted + sampled, not dropped; the
    # 0x0B feedback leg still records as a server text.
    s = PlayerSession()
    s._handle_data_payload(frame(0x12, 0x02, b"\x01\x02\x03\x00"))
    s._handle_data_payload(frame(0x12, 0x0B, b"\x00\x00\x00"))
    stream = s.perception_snapshot()["stream"]
    assert stream["major18_messages_total"] == 2, stream
    assert stream["major18_by_minor"] == {"0x02": 1, "0x0b": 1}, stream
    samples = stream["major18_samples"]
    assert [x["minor"] for x in samples] == [2, 11], samples
    assert samples[0]["body_hex"] == "01020300", samples
    assert s.server_messages_total == 1, s.server_messages_total

    # Effect window: queue record arrives early, effect
    # traffic later in the window; the result must carry
    # both, not return at the queue record.
    s2 = PlayerSession()
    s2.state = "in-world"
    s2._pinned_own_oid = OWN
    s2._handle_data_payload(MOVE_MID)
    s2.object_stream[TARGET] = {
        "object_id": TARGET, "kind": "creature",
        "position": [1.0, 2.0], "target": None,
        "updates": 1, "seen_at": 0.0,
        "last_mask": 0x07, "position_opaque_hex": "aabbcc",
        "ff_group_hex": None, "last_record_hex": "aa"}

    def effect():
        time.sleep(0.05)
        # Queue witness: own action event naming target.
        with s2._state_lock:
            s2.object_update_events.append({
                "received_at": time.time(),
                "object_id": OWN, "mask": 0x42,
                "action_target_id": TARGET,
                "oids": (TARGET,)})
            s2.object_update_events_total += 1
        time.sleep(0.15)
        # Effect leg: target entry changes (prone-shape
        # record), a weapon item appears (disarm-shape),
        # feedback id 0 + a combat minor arrive.
        entry = s2.object_stream[TARGET]
        entry["updates"] = 2
        entry["position_opaque_hex"] = "aabbcd"
        entry["last_record_hex"] = "ab"
        s2.object_stream[0x7A6E] = {
            "object_id": 0x7A6E, "kind": "item",
            "position": [1.0, 2.0], "target": None,
            "updates": 1, "seen_at": time.time()}
        s2._handle_data_payload(
            frame(0x12, 0x0B, b"\x00\x00\x00"))
        s2._handle_data_payload(
            frame(0x12, 0x02, b"\x09\x00"))

    threading.Thread(target=effect).start()
    t0 = time.time()
    res = s2.use_feat_witnessed(23, TARGET, timeout=0.6)
    elapsed = time.time() - t0
    assert elapsed >= 0.55, elapsed  # full effect window
    assert res["witnessed"] is True, res
    assert res["effect_window_s"] == 0.6, res
    assert res["target_entry_before"]["position_opaque_hex"] \
        == "aabbcc", res
    assert res["target_entry_after"]["position_opaque_hex"] \
        == "aabbcd", res
    assert len(res["target_entry_records"]) == 1, res
    assert res["appeared_object_ids"] == [0x7A6E], res
    assert res["disappeared_object_ids"] == [], res
    texts = res["server_texts_new"]
    assert len(texts) == 1 and texts[0]["feedback_id"] == 0, res
    assert res["major18_before"] == 0, res
    assert res["major18_after"] == 2, res
    assert res["major18_by_minor_new"] == {"0x02": 1, "0x0b": 1}, res
    assert res["witness_limit"] is None, res
    s2._raw_queue.get_nowait()

    # Flat refusal: no queue record, but the refusal
    # feedback is in the result -- distinguishable from
    # pure silence (the taunt id-0 pattern).
    def refuse():
        time.sleep(0.05)
        s2._handle_data_payload(
            frame(0x12, 0x0B, b"\x00\x00\x00"))

    threading.Thread(target=refuse).start()
    res = s2.use_skill_witnessed(18, TARGET, timeout=0.3)
    assert res["witnessed"] is False, res
    assert [t["feedback_id"] for t in res["server_texts_new"]] \
        == [0], res
    assert res["target_entry_records"] == [], res
    s2._raw_queue.get_nowait()

    # Absent target entry at baseline: named limit, not a
    # silent flat read.
    res = s2.use_feat_witnessed(9, 0x1234, timeout=0.05)
    assert res["target_entry_known"] is False, res
    assert "absent" in res["witness_limit"], res
    s2._raw_queue.get_nowait()

    print("test_hostile_feat_skill_witness_surface: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
