#!/usr/bin/env python3
"""Perception test: on a bare (unconnected) player session,
feed _handle_data_payload a bundled payload carrying the
three non-chat things the wire delivers to a protocol seat
- a server text message (18, 0x0b), a post-AreaLoaded tick
(54, 2) - plus a full-form chat delivery, and check the
recorders and perception_snapshot pick each one up.

Frames are the live spike captures of 2026-12-03.

Run: python3 tests/test_perception.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.session import PlayerSession  # noqa: E402

SERVER_TEXT = bytes.fromhex(
    "50120b44000000cc0037000000"
    "3c63b46a9f3e52756e6e696e67206d6f646966696564207072635f"
    "6f6e656e746572207769746820505720434420636865636b3c2f633e"
    "71")
TICK_54_2 = bytes.fromhex("5036020b0000000000000074")
# Bare feedback 22 frame: (18, 0x0B), body is the WORD id
# 22 + the trailing bit-region byte. The (6, 0x12)
# refusal path sends exactly this shape - no payload, no
# printable string.
FEEDBACK_22 = bytes.fromhex("50120b09000000160061")
TELL = bytes.fromhex(
    "5009044e000000feffffff1b000000"
    "5454322d54454c4c2d475549206775692074656c6c2070726f6265"
    "c8760d42337d254200000000"
    "080000005468617269766f6c"
    "0800000049726f6e68656c6d"
    "d1")


def main():
    s = PlayerSession()
    s._handle_data_payload(SERVER_TEXT + TICK_54_2 + TELL)

    assert s.stream_ticks == 1, s.stream_ticks
    assert len(s.server_messages) == 1, s.server_messages
    text = s.server_messages[0]["text"]
    assert "prc_onenter" in text, text

    snap = s.perception_snapshot()
    assert snap["stream"]["ticks_54_2"] == 1, snap
    assert len(snap["server_texts"]) == 1, snap
    assert "prc_onenter" in snap["server_texts"][0]["text"], snap
    assert snap["server_texts"][0]["feedback_id"] == 204, snap
    assert snap["server_texts"][0]["feedback_name"] == \
        "SEND_MESSAGE_TO_PC", snap

    # A bare feedback id (no printable string) still
    # surfaces its id in the snapshot - this is the cast
    # #8 witness: feedback 22 must be visible even though
    # the entry has no text.
    s._handle_data_payload(FEEDBACK_22)
    snap = s.perception_snapshot()
    assert len(snap["server_texts"]) == 2, snap
    fb22 = snap["server_texts"][1]
    assert fb22["feedback_id"] == 22, snap
    assert "feedback_name" not in fb22, snap
    # The only printable byte in the body is the trailing
    # bit-region byte 0x61 ("a") - the id, not a string,
    # is the signal. (This is also why the probes saw
    # one-character "garbage" fragments: bare feedback
    # ids render as their bit byte.)
    assert fb22["text"] == "a", snap
    # Server-texts ring eviction is witnessed, not silent
    # (#259): seq on every entry, total/dropped/truncated
    # on the snapshot. Two texts so far: exact, no eviction.
    assert snap["server_texts_total"] == 2, snap
    assert snap["server_texts_dropped"] == 0, snap
    assert snap["server_texts_truncated"] is False, snap
    assert [t["seq"] for t in snap["server_texts"]] == [1, 2], snap
    # Push past the 50-entry ring: 49 more = 51 total, the
    # oldest evicted, and the snapshot must say so.
    for _ in range(49):
        s._handle_data_payload(FEEDBACK_22)
    snap = s.perception_snapshot()
    assert len(snap["server_texts"]) == 50, snap
    assert snap["server_texts_total"] == 51, snap
    assert snap["server_texts_dropped"] == 1, snap
    assert snap["server_texts_truncated"] is True, snap
    assert snap["server_texts"][0]["seq"] == 2, snap
    assert snap["server_texts"][-1]["seq"] == 51, snap
    heard = snap["heard_positions"]
    assert len(heard) == 1, snap
    assert heard[0]["speaker_name"] == "Tharivol", heard
    assert heard[0]["channel"] == "tell", heard
    x, y, _z = heard[0]["position"]
    assert abs(x - 35.37) < 0.05 and abs(y - 41.37) < 0.05, heard

    print("test_perception: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
