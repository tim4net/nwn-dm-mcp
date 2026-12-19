#!/usr/bin/env python3
"""Rest witnesses: the (18, 0x0B) feedback pair and the
(51, 0x04) cutscene fade, pinned against the 2026-12-06
ctrl2 probe census (data/probe-20261206/interact_ctrl2.json,
seat taptest3 / legalplayer3 on the spike).

What the census proved:
- Rest begins draw (18, 0x0B) feedback 18
  (REST_BEGINNING_REST) plus a floaty-text 94 carrying
  the literal "You have begun to rest".
- Rest finishes draw (18, 0x0B) feedback 19
  (REST_FINISHED_REST), 11.57 s after the begin, twice
  in the probe - 19 IS the wire rest-completion signal.
- The (51, 4) frame is CutsceneFadeFromBlack, speed
  0.01 (the compiled-in default fade speed), arriving
  25.0 s after the second rest began - NOT a completion
  signal (the binary's only sender is the script VM
  command; see protocol.py).

Bodies below are verbatim from the census (message body
only, without the 7-byte frame header). No connection
is made.

Run: python3 tests/test_rest_feedback.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    FEEDBACK_NAMES, parse_cutscene_fade_from_black,
    parse_feedback_message)


def main():
    # Feedback 18: REST_BEGINNING_REST, empty payload.
    f = parse_feedback_message(bytes.fromhex("120062"))
    assert f["id"] == 18 and f["name"] == "REST_BEGINNING_REST", f
    assert f["bit_region"] == 0x62 and "text" not in f, f

    # Feedback 19: REST_FINISHED_REST, empty payload.
    f = parse_feedback_message(bytes.fromhex("130061"))
    assert f["id"] == 19 and f["name"] == "REST_FINISHED_REST", f
    assert f["bit_region"] == 0x61 and "text" not in f, f

    # Floaty text 94: object id 0xFFFFFFFD (unsigned since
    # #333; the wire word is the -3 form) + rest text.
    f = parse_feedback_message(bytes.fromhex(
        "5e00fdffffff16000000"
        "596f75206861766520626567756e20746f2072657374" "92"))
    assert f["id"] == 94 and f["name"] == "FLOATY_TEXT_STRING", f
    assert f["object_id"] == 0xFFFFFFFD, f
    assert f["text"] == "You have begun to rest", f
    assert f["bit_region"] == 0x92, f

    # Feedback 121: EQUIP_ONE_HANDED_WEAPON (login), empty.
    f = parse_feedback_message(bytes.fromhex("790071"))
    assert f["id"] == 121 and f["name"] == "EQUIP_ONE_HANDED_WEAPON", f

    # Feedback 15: OBJECT_SPECIAL_KEY (lock attempt, #108),
    # bare id + bit-region byte, empty payload.
    f = parse_feedback_message(bytes.fromhex("0f0061"))
    assert f["id"] == 15 and f["name"] == "OBJECT_SPECIAL_KEY", f
    assert f["bit_region"] == 0x61 and "text" not in f, f

    # Feedback 204: SEND_MESSAGE_TO_PC, string-carrying.
    # Body verbatim from the census.
    f = parse_feedback_message(bytes.fromhex(
        "cc00370000003c63b46a9f3e52756e6e696e67206d6f646966696564"
        "207072635f6f6e656e74657220776974682050572043442063686563"
        "6b3c2f633e71"))
    assert f["id"] == 204 and f["name"] == "SEND_MESSAGE_TO_PC", f
    # The <c...> colour tag holds raw non-UTF-8 bytes, so
    # the parse replaces them; the readable core is exact.
    assert "Running modified prc_onenter with PW CD check" in f["text"], f
    assert f["text"].endswith("check</c>"), f

    # Feedback 22: the (6, 0x12) cast-refusal id (binary
    # case block @0x6656a0, SendFeedbackMessage @0x6658e3
    # on the meta / uses-left failure path) - bare id, no
    # payload, no printable string. Not named: 22 is not
    # in the observed-ids table and its niv FeedbackType
    # name is not pinned from a capture, so the name stays
    # None rather than guessed.
    f = parse_feedback_message(bytes.fromhex("160061"))
    assert f["id"] == 22 and f["name"] is None, f
    assert f["bit_region"] == 0x61, f

    # Pickpocket feedback 57/150: observed on the wire
    # 2026-12-16 (#105 comment 7776815837, detected
    # attempts, no transfer), so both are pinned in
    # FEEDBACK_NAMES. Raw payloads were not recorded in
    # that comment, so this asserts the name table only,
    # not a fabricated body fixture. The unobserved
    # predicted ids stay out (observed-ids-only rule).
    assert FEEDBACK_NAMES[150] == \
        "SKILL_PICKPOCKET_ATTEMPT_DETECTED"
    assert FEEDBACK_NAMES[57] == \
        "SKILL_PICKPOCKET_TARGET_BROKE"
    for fid in (4, 5, 46, 47, 48):
        assert fid not in FEEDBACK_NAMES, fid

    # (51, 4) CutsceneFadeFromBlack: speed 0.01 + bit byte.
    c = parse_cutscene_fade_from_black(
        bytes.fromhex("0ad7233c61"))
    assert abs(c["speed"] - 0.01) < 1e-6, c
    assert c["bit_region"] == 0x61, c

    # Too-short bodies are rejected, not misparsed.
    assert parse_feedback_message(b"\x12\x00") is None
    assert parse_cutscene_fade_from_black(b"\x0a\xd7\x23\x3c") is None

    print("test_rest_feedback: PASS")


if __name__ == "__main__":
    main()
