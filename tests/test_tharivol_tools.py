#!/usr/bin/env python3
"""Tharivol-tools test: the verbs his seat reported unknown
2026-12-10 (player_party_list / leave / kick, follow,
unmemorize) plus player_respawn (live-proven 2026-12-10,
bc8da06 on the deployed tree, ported here).

Pins the wire frames, the session queue behaviour on a
bare session, and the tool registry names Tharivol tried.

Run: python3 tests/test_tharivol_tools.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_death_respawn, build_input_follow,
    build_input_unmemorize_spell, build_party_list,
    build_party_remove)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OID = 0x7FFFFFFB


def main():
    # Party list (14, 2), oid field 0, length + trailing 0.
    assert build_party_list() == \
        b"p\x0e\x02" + struct.pack("<I", 11) + \
        struct.pack("<I", 0) + b"\x00"
    # Remove attempt (14, 7) carries the target oid.
    assert build_party_remove(OID) == \
        b"p\x0e\x07" + struct.pack("<I", 11) + \
        struct.pack("<I", OID) + b"\x00"
    # FollowMe (6, 27): oid + constant INT -5 + trailing 0.
    assert build_input_follow(OID) == \
        b"p\x06\x1b" + struct.pack("<I", 15) + \
        struct.pack("<I", OID) + struct.pack("<i", -5) + \
        b"\x00"
    # UnMemorizeSpell (6, 0x11): class, level, slot bytes.
    assert build_input_unmemorize_spell(0, 1, 2) == \
        b"p\x06\x11" + struct.pack("<I", 10) + \
        bytes([0, 1, 2]) + b"\x00"
    # DeathRespawn (0x25, 0x01): the live-proven frame.
    assert build_death_respawn().hex() == \
        "7025010700000000"

    # Session methods queue exactly those frames.
    sess = PlayerSession()
    sess.state = "in-world"
    sess.party_list()
    sess.party_remove(OID)
    sess.follow(OID)
    sess.unmemorize_spell(1, 2)
    sess.respawn()
    queued = [sess._raw_queue.get() for _ in range(5)]
    assert queued == [build_party_list(),
                      build_party_remove(OID),
                      build_input_follow(OID),
                      build_input_unmemorize_spell(0, 1, 2),
                      build_death_respawn()], queued

    # Respawn refuses a disconnected session.
    sess.state = "disconnected"
    try:
        sess.respawn()
        raise AssertionError("respawn queued while "
                             "disconnected")
    except Exception as e:
        assert "disconnected" in str(e), e

    # Registry carries the names Tharivol tried.
    names = {t["name"] for t in server.TOOLS}
    for name in ("player_party_list", "player_party_leave",
                 "player_party_kick", "player_follow",
                 "player_unmemorize", "player_respawn"):
        assert name in names, name

    print("test_tharivol_tools: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
