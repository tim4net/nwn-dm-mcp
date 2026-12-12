#!/usr/bin/env python3
"""Party test: the (14, minor) party-action builders against
the constructions read out of the client and server binaries
(2026-12-02, PLAYER.md party section), the party chat builder,
and the incoming-party recorder on a bare session (no
connection): a fabricated party-list message and a party chat
message in a DATA payload must land in party_snapshot().

Run: python3 tests/test_party.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_party_accept, build_party_action, build_party_chat,
    build_party_invite, build_party_transfer, parse_party_list)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OID = 0x7FFFFFFB


def msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def main():
    # Send side: 'p' + major 14 + minor + u32 total length
    # (build_message convention: everything after the dir
    # byte) + one OBJECTID (u32 LE) + one trailing zero
    # byte inside the counted body. The length field and
    # the trailing byte are both required - SetReadMessage
    # drops bare party messages at its overflow gate, and
    # without the trailing byte the handler's oid read
    # overflows its bounds and yields 0 (protocol.py).
    # Accept is minor 11; decline is 12 (live-pinned).
    assert build_party_invite(OID) == \
        b"p\x0e\x09" + struct.pack("<I", 11) + \
        struct.pack("<I", OID) + b"\x00"
    assert build_party_accept(OID) == \
        b"p\x0e\x0b" + struct.pack("<I", 11) + \
        struct.pack("<I", OID) + b"\x00"
    # Transfer leadership is minor 8 (desk-pinned 2026-12-11
    # jump table), same OBJECTID body form.
    assert build_party_transfer(OID) == \
        b"p\x0e\x08" + struct.pack("<I", 11) + \
        struct.pack("<I", OID) + b"\x00"
    assert build_party_action(2, 0) == \
        b"p\x0e\x02" + struct.pack("<I", 11) + \
        struct.pack("<I", 0) + b"\x00"
    assert build_party_chat("hi") == \
        b"p\x09\x06" + struct.pack("<I", 13) + \
        struct.pack("<I", 2) + b"hi" + b"\x00"

    # Receive side: the recorder picks party messages (14, *)
    # and party chat (9, 6) out of a bundled payload, and
    # ignores everything else.
    sess = PlayerSession()
    payload = (
        msg(0x01, 0x03, b"x" * 20)
        + msg(0x0E, 0x03, struct.pack("<II", 2, OID))
        + msg(0x09, 0x06, b"\xfb\xff\xff\x7f" + b"payload")
        + msg(0x12, 0x06, b"\xfb\xff\xff\x7f" + b"received")
        + msg(0x09, 0x01, b"talk is not party traffic"))
    sess._record_party(payload)
    snap = sess.party_snapshot()
    assert [ (m["major"], m["minor"]) for m in snap ] == \
        [(0x0E, 0x03), (0x09, 0x06), (0x12, 0x06)], snap
    assert snap[0]["body"] == struct.pack("<II", 2, OID).hex()

    sess._record_party(b"")
    assert len(sess.party_snapshot()) == 3

    # (14, 1) list reply parse (desk-pinned 2026-12-11,
    # SendServerToPlayerParty_List @0x5b7f60): INT count of
    # OTHER members, then that many OBJECTIDs with
    # LISTTYPE_MASK 0x80000000 ORed in; trailing padding
    # byte ignored. Live bodies from 2026-12-11: in-party
    # 01000000ffffffff61 (other member 0x7fffffff masked to
    # 0xffffffff), solo/after-leave 0000000061 (count 0,
    # trailing byte noise).
    assert parse_party_list(bytes.fromhex(
        "01000000ffffffff61")) == [0x7FFFFFFF]
    assert parse_party_list(bytes.fromhex(
        "0000000061")) == []
    assert parse_party_list(struct.pack(
        "<iII", 2, 0xFFFFFFE4, 0x7F000000)) == \
        [0x7FFFFFE4, 0x7F000000]
    assert parse_party_list(b"\x01\x00") is None
    assert parse_party_list(struct.pack("<i", 2) + b"\x00" * 4) \
        is None
    assert parse_party_list(struct.pack("<i", -1)) is None
    # Snapshot surfaces parsed members on (14, 1) only.
    sess2 = PlayerSession()
    sess2._record_party(msg(
        0x0E, 0x01, bytes.fromhex("01000000ffffffff61")))
    snap2 = sess2.party_snapshot()
    assert snap2[0]["members"] == [0x7FFFFFFF], snap2

    # Own-oid pinning under duplicate character names
    # (2026-12-11: rig taptest3 + Tharivol both
    # "Tharivol Ironhelm"; first-name-match advertised
    # Tharivol's 0x7ffffffa as the rig's own oid and the
    # accept died at the inviter gate). PC oids descend
    # in join order, so at entry the lowest same-name
    # oid is us, and a later same-name join (lower
    # still) must not steal it.
    dup = PlayerSession()
    dup.characters = [("Tharivol Ironhelm", "legalplayer3")]
    dup.selected_character = "legalplayer3"
    dup.roster = {
        0x7FFFFFFA: {"object_id": 0x7FFFFFFA,
                     "name": "Tharivol Ironhelm",
                     "seen_at": 0},
        0x7FFFFFE4: {"object_id": 0x7FFFFFE4,
                     "name": "Tharivol Ironhelm",
                     "seen_at": 0},
    }
    dup._pin_own_object_id()
    assert dup._own_object_id() == 0x7FFFFFE4, \
        hex(dup._own_object_id() or 0)
    # A later same-name join must not steal the pin once
    # the 60 s entry window has passed.
    import time as _time
    dup.in_world_at = _time.time() - 120
    dup.roster[0x7FFFFFD0] = {"object_id": 0x7FFFFFD0,
                              "name": "Tharivol Ironhelm",
                              "seen_at": 0}
    assert dup._own_object_id() == 0x7FFFFFE4
    # Live catch 17:44 CT: entry confirmed before our own
    # roster entry landed, first pin saw only the other
    # seat; within the entry window the pin moves down
    # when our (lower) entry arrives.
    early = PlayerSession()
    early.characters = [("Tharivol Ironhelm",
                         "legalplayer3")]
    early.selected_character = "legalplayer3"
    early.in_world_at = _time.time()
    early.roster = {
        0x7FFFFFFA: {"object_id": 0x7FFFFFFA,
                     "name": "Tharivol Ironhelm",
                     "seen_at": 0},
    }
    early._pin_own_object_id()
    assert early._own_object_id() == 0x7FFFFFFA
    early.roster[0x7FFFFFE4] = {
        "object_id": 0x7FFFFFE4,
        "name": "Tharivol Ironhelm", "seen_at": 0}
    assert early._own_object_id() == 0x7FFFFFE4
    assert dup.perception_snapshot()["own"]["object_id"] \
        == 0x7FFFFFE4
    # With a same-name duplicate in-world the pin is a
    # guess and must read ambiguous (2026-12-11 21:10
    # CT: rejoin reused top oid above a lower duplicate,
    # both seats claimed the lower oid).
    dup_own = dup.perception_snapshot()["own"]
    assert dup_own["object_id_ambiguous"] is True
    assert 0x7FFFFFFA in dup_own["same_name_object_ids"]
    assert 0x7FFFFFE4 in dup_own["same_name_object_ids"]
    solo = PlayerSession()
    solo.characters = [("Eltharion Moonwatcher",
                        "legalplayer2")]
    solo.selected_character = "legalplayer2"
    solo.roster = {
        0x7FFFFFFF: {"object_id": 0x7FFFFFFF,
                     "name": "Eltharion Moonwatcher",
                     "seen_at": 0},
    }
    solo_own = solo.perception_snapshot()["own"]
    assert solo_own["object_id_ambiguous"] is False
    assert solo_own["same_name_object_ids"] == [0x7FFFFFFF]

    print("test_party: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
