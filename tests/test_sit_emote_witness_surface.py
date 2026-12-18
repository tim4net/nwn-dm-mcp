#!/usr/bin/env python3
"""Sit/emotes witness surface (#278, Batch 0 desk pin).

Desk verdict: emotes ride QuickChat (22, 0) plus text
chat; sit has no voice entry and no dedicated input
verb, so sit is the player_use (6, 0x0B) seat-placeable
leg. The owed witness is a second seat perceiving the
seated state, which must ride the (5, 1) UpdateObject
stream. That capture was not diffable from the tool
surface: parse_object_update dropped the position
group opaque bytes and the mask-0x40 ff group, and the
session retained raw witness events only for mask
0x40 records, so a seated-state record on any other
mask vanished. These pins keep every candidate byte.

Fixtures are the live captures already pinned in
tests/test_object_stream.py (2026-12-04 mover walk,
2026-12-06 use action state); the unknown-mask record
is synthetic head-only and claims no wire semantics.

Run: python3 tests/test_sit_emote_witness_surface.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import parse_object_update  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

MOVER = 0x7FFFFFDB
MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")
MOVE_END = bytes.fromhex(
    "500501270000005505dbffffff47000000e2139b0e0f0f36"
    "0000803f0000000000ffff0000000182")
MOVE_FLAG = bytes.fromhex(
    "500501170000005505dbffffff40000000ffff010000018f")


def msg(body):
    total = 6 + len(body) + 1
    return (bytes([0x50, 0x05, 0x01])
            + total.to_bytes(4, "little") + body + b"\x00")


def main():
    # Position-only record (mask 0x07): the 3 opaque
    # bytes after x/y are retained, not dropped, and
    # the exact consumed record bytes ride along.
    recs = parse_object_update(MOVE_MID)
    assert recs[0]["position_opaque_hex"] == "0f0f36", recs
    assert recs[0]["ff_group_hex"] is None, recs
    assert recs[0]["record_hex"] == MOVE_MID[7:-1].hex(), recs

    # Position + ff group (mask 0x47, the shape the
    # Leg C sit capture saw): both candidate groups
    # retained verbatim for a seated/standing diff.
    recs = parse_object_update(MOVE_END)
    assert recs[0]["position_opaque_hex"] == "0f0f36", recs
    assert recs[0]["ff_group_hex"] == "ffff00000001", recs
    assert recs[0]["record_hex"] == MOVE_END[7:-1].hex(), recs

    # ff group alone (mask 0x40): no position group,
    # opaque stays None, ff bytes retained.
    recs = parse_object_update(MOVE_FLAG)
    assert recs[0]["position_opaque_hex"] is None, recs
    assert recs[0]["ff_group_hex"] == "ffff01000001", recs
    assert recs[0]["record_hex"] == MOVE_FLAG[7:-1].hex(), recs

    # Observer entry carries the last mask and opaque
    # bytes, so a seated/standing diff survives even
    # if the witness-event deque evicts under movement.
    s = PlayerSession()
    s._handle_data_payload(MOVE_END)
    objs = {o["object_id"]: o for o in
            s.perception_snapshot()["objects"]}
    assert objs[MOVER]["last_mask"] == 0x47, objs
    assert objs[MOVER]["position_opaque_hex"] == "0f0f36", objs
    assert objs[MOVER]["ff_group_hex"] == "ffff00000001", objs

    # Unknown-mask record (synthetic head, mask 0x80):
    # no 0x40 bit, so the old retention dropped it.
    # It must land in object_update_events raw, since
    # an undecoded mask bit is exactly where a seated
    # state could ride.
    head = (bytes([0x55, 0x05])
            + struct.pack("<I", 0xFFFFFFDB)
            + struct.pack("<I", 0x80))
    s2 = PlayerSession()
    s2._handle_data_payload(msg(head))
    assert len(s2.object_update_events) == 1, \
        list(s2.object_update_events)
    ev = s2.object_update_events[-1]
    assert ev["mask"] == 0x80, ev
    assert ev["record_hex"] == head.hex(), ev
    assert ev["raw_hex"] == msg(head).hex(), ev

    # Known position-only movement (mask 0x07) does
    # not flood the witness deque; only 0x40 and
    # unknown-mask records are retained as events.
    s3 = PlayerSession()
    s3._handle_data_payload(MOVE_MID)
    assert len(s3.object_update_events) == 0, \
        list(s3.object_update_events)
    s3._handle_data_payload(MOVE_FLAG)
    assert len(s3.object_update_events) == 1
    assert s3.object_update_events[-1]["ff_group_hex"] == \
        "ffff01000001"

    print("test_sit_emote_witness_surface: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
