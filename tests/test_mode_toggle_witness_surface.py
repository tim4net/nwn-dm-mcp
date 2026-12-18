#!/usr/bin/env python3
"""Mode-toggle witness surface (#281, Batch 0 desk pin).

Desk verdict: combat modes / stealth / search-detect
are one distinct verb, ToggleMode (6, 0x0A) BYTE mode
(0 detect, 1 stealth, 2 parry, 3/4 power attack,
8/9 expertise); UseSkill search (6, 0x07, skill 14)
is a separate verb that stayed silent live, so the
search row contract is detect mode with the skill leg
as negative control. Acceptance witnessing already
exists (toggle_mode_witnessed); mode STATE is
unparsed.

The gap this pin closes: the accepted-toggle refresh
live was the own position record, and position-only
(mask 0x07) records are excluded from
object_update_events (anti-flood), the stream entry
retained no record_hex, and toggle_mode_witnessed
returned counts only. So the on/off record diff that
could pin a mode-state byte was lost to the next
movement update, a detectable appearing during a
detect toggle (search effect) or an entry vanishing
(stealth perceiver lose) left no attributable marker,
and a PlayerUpdate riding the toggle could not be
told from one that predated it.

Fixtures are the live captures already pinned in
tests/test_flee_witness_surface.py (2026-12-04 mover)
and tests/test_object_stream.py (standalone Deletes).

Run: python3 tests/test_mode_toggle_witness_surface.py
"""
import os
import sys
import threading

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.session import PlayerSession  # noqa: E402

MOVER = 0x7FFFFFDB
# Mask-0x07 position record, opaque bytes 0f0f36.
MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")
# Same record with the last opaque byte flipped: the
# shape a mode-state byte riding the position group
# would take in an on/off diff.
MOVE_MID_MODE = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f37"
    "0000803f0200000100e2139b0e82")
# Standalone Deletes for oids 0x7a6d / 0x7a6c.
DELETES = bytes.fromhex(
    "5005011300000044056d7a008044056c7a0080b9")


def main():
    # Entry retains the exact last record bytes, so a
    # position-only refresh is diffable after the fact
    # instead of only in the evictable witness deque
    # (which excludes mask 0x07 by design).
    s = PlayerSession()
    s._handle_data_payload(MOVE_MID)
    entry = s.object_stream[MOVER]
    assert entry["last_mask"] == 0x07, entry
    assert entry["position_opaque_hex"] == "0f0f36", entry
    assert entry["last_record_hex"].startswith(
        "5505dbffffff07000000"), entry
    assert "0f0f36" in entry["last_record_hex"], entry
    stream = s.perception_snapshot()["stream"]
    assert stream["object_update_events_total"] == 0, stream

    # Delete tombstones: a perceiver seat reading
    # stealth lose/reacquire (or a detectable vanishing)
    # needs the disappearance itself retained, with a
    # connection total, not just a silently popped entry.
    s.object_stream[0x7A6D] = {
        "object_id": 0x7A6D, "kind": "creature",
        "position": [1.0, 2.0], "target": None,
        "updates": 1, "seen_at": 0.0}
    s._handle_data_payload(DELETES)
    assert 0x7A6D not in s.object_stream
    stream = s.perception_snapshot()["stream"]
    assert stream["object_stream_deletes_total"] == 2, stream
    deletes = stream["object_stream_deletes"]
    assert [d["object_id"] for d in deletes] == \
        [0x7A6D, 0x7A6C], deletes
    assert deletes[0]["was_present"] is True, deletes
    assert deletes[1]["was_present"] is False, deletes
    assert deletes[0]["age_s"] >= 0, deletes

    # Toggle result carries the mode-state diff surface:
    # baseline entry, each watched-entry record observed
    # in the window, entry after, oids that appeared /
    # disappeared in the window (search detectable /
    # stealth lose on the toggling seat), and
    # PlayerUpdate sample markers bracketing the send.
    s2 = PlayerSession()
    s2.state = "in-world"
    s2._pinned_own_oid = MOVER
    s2._handle_data_payload(MOVE_MID)

    def accept():
        # Accepted toggle refresh + a detectable appears.
        s2._handle_data_payload(MOVE_MID_MODE)
        s2.object_stream[0x7A6D] = {
            "object_id": 0x7A6D, "kind": "area",
            "position": None, "target": None,
            "updates": 1, "seen_at": 0.0}

    threading.Timer(0.05, accept).start()
    res = s2.toggle_mode_witnessed(0, timeout=2.0)
    assert res["witnessed"] is True, res
    assert res["basis"] == "own_entry", res
    before = res["entry_before"]
    after = res["entry_after"]
    assert before["position_opaque_hex"] == "0f0f36", res
    assert after["position_opaque_hex"] == "0f0f37", res
    assert "0f0f36" in before["last_record_hex"], res
    assert "0f0f37" in after["last_record_hex"], res
    records = res["entry_records"]
    assert len(records) == 1, res
    assert records[0]["last_mask"] == 0x07, res
    assert res["entry_records_truncated"] is False, res
    assert res["appeared_object_ids"] == [0x7A6D], res
    assert res["disappeared_object_ids"] == [], res
    assert res["player_update_samples_before"] == \
        res["player_update_samples_after"], res
    assert res["deletes_before"] == res["deletes_after"], res
    s2._raw_queue.get_nowait()

    # Flat refusal read still carries the baseline, so a
    # feat-gated no-op is distinguishable from a record
    # that changed without an updates-count refresh.
    res = s2.toggle_mode_witnessed(3, timeout=0.2)
    assert res["witnessed"] is False, res
    assert res["entry_before"]["position_opaque_hex"] == \
        "0f0f37", res
    assert res["entry_records"] == [], res
    assert res["appeared_object_ids"] == [], res
    s2._raw_queue.get_nowait()

    print("test_mode_toggle_witness_surface: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
