#!/usr/bin/env python3
"""Flee witness surface (#279, Batch 0 desk pin).

Desk verdict: flee is not a distinct wire verb. The
only flee-named send is QuickChat (22, 0) voice_id 7,
a voice line. Locomotion flee is the DriveControl
(6, 0x1D) composition: its handler ClearAllActions
then queues action 51, so one drive-away both breaks
the queued attack and moves the creature server-side.

The owed live witness is break-combat: position moves
away from the attacker, actor attack action-state
records stop, and no re-engage record naming the
attacker appears after arrival. That was not readable
from the tool surface: object_update_events (the
mask-0x40 / unknown-mask action-state records) were
retained internally but exposed in neither
perception_snapshot nor player_perception text, and
drive_to returned no before/after witness markers, so
an operator could not tell a record seen during the
drive from one that predated it. These pins keep the
witness readable in one drive result plus perception.

Fixtures are the live captures already pinned in
tests/test_object_stream.py / test_sit_emote_witness_
surface.py (2026-12-04 mover, mask-0x40 ff group).

Run: python3 tests/test_flee_witness_surface.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.session import PlayerSession  # noqa: E402

MOVER = 0x7FFFFFDB
MOVE_FLAG = bytes.fromhex(
    "500501170000005505dbffffff40000000ffff010000018f")
MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")


def main():
    # Action-state witness events surface in the
    # perception snapshot with a total counter, so
    # deque eviction is gap-detectable and a flee
    # operator can read actor/mask/target after the
    # drive without internal access.
    s = PlayerSession()
    s._handle_data_payload(MOVE_FLAG)
    snap = s.perception_snapshot()
    stream = snap["stream"]
    assert stream["object_update_events_total"] == 1, stream
    events = stream["object_update_events"]
    assert len(events) == 1, events
    ev = events[0]
    assert ev["object_id"] == MOVER, ev
    assert ev["mask"] == 0x40, ev
    assert "action_target_id" in ev, ev
    assert ev["ff_group_hex"] == "ffff01000001", ev
    assert ev["record_hex"], ev
    assert ev["age_s"] >= 0, ev
    # Position-only movement still does not flood the
    # witness deque or its total.
    s._handle_data_payload(MOVE_MID)
    stream = s.perception_snapshot()["stream"]
    assert stream["object_update_events_total"] == 1, stream
    assert len(stream["object_update_events"]) == 1, stream

    # drive_to carries before/after witness markers:
    # server-text total and action-event total at send
    # and at return, plus the action events that
    # arrived during the drive. A flee leg reads
    # break-combat from this one result: arrived away
    # plus no during-drive event naming the attacker
    # is the pass shape; a during-drive event is the
    # re-engage / still-queued discriminator.
    s2 = PlayerSession()
    s2.state = "in-world"
    s2._handle_data_payload(MOVE_FLAG)
    path = iter([(50.0, 30.0, 0.0), (52.0, 30.0, 0.0),
                 (53.9, 30.0, 0.0)])

    def provider():
        pos = next(path, None)
        if pos == (52.0, 30.0, 0.0):
            # Action-state record landing mid-drive.
            s2._handle_data_payload(MOVE_FLAG)
        return pos

    res = s2.drive_to(54.0, 30.0, area_oid=0x1987,
                      timeout=10.0, poll_s=0.02,
                      stuck_after=5.0, resend_s=0.01,
                      position_provider=provider)
    assert res["outcome"] == "arrived", res
    assert res["witness"]["action_events_before"] == 1, res
    assert res["witness"]["action_events_after"] == 2, res
    during = res["witness"]["action_events_during"]
    assert len(during) == 1, res
    assert during[0]["object_id"] == MOVER, during
    assert during[0]["mask"] == 0x40, during
    assert res["witness"]["server_texts_before"] == \
        res["witness"]["server_texts_after"], res

    print("test_flee_witness_surface: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
