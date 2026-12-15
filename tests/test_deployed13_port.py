#!/usr/bin/env python3
"""Deployed-13 port (#24): the 10 tools that lived only in the
xps-1 deployed tree are now on main with byte-identical wire
builders. Pins builder framing (trailing slack byte), session
queueing, registry presence, and follow_drive target-lost.

Run: python3 tests/test_deployed13_port.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import protocol as P  # noqa: E402
from nwn_dm_mcp.server import TOOLS  # noqa: E402
from nwn_dm_mcp.session import DMSession, PlayerSession  # noqa: E402

NAMES = ["dm_runscript", "dm_setvar", "dm_heal", "dm_kill",
         "dm_goto", "dm_select", "player_follow_drive",
         "player_party_transfer", "player_door_state",
         "player_area_loaded_reanswer"]


def main():
    names = [t["name"] for t in TOOLS]
    for n in NAMES:
        assert names.count(n) == 1, n

    # DM targeted verbs: (31, minor) OBJECTID + slack byte.
    for build, minor in [(P.build_dm_heal, 0x20),
                         (P.build_dm_kill, 0x21),
                         (P.build_dm_goto, 0x22),
                         (P.build_dm_select, 0x28)]:
        m = build(0x7FFFF001)
        assert m[:3] == bytes([0x70, 0x1F, minor]), m[:3]
        assert m[7:] == struct.pack("<I", 0x7FFFF001) + b"\x00"

    m = P.build_cheat_runscript("rgx_a1_clrarc", 0)
    assert m[:3] == b"p\x0f\x08"
    assert m[7:] == (struct.pack("<I", 13) + b"rgx_a1_clrarc"
                     + struct.pack("<I", 0) + b"\x00")

    m = P.build_dm_setvar_int(0, "RGX_X", -3)
    assert m[:3] == b"p\x1f\x86"
    assert m[7:] == (b"\x00" + struct.pack("<I", 0)
                     + struct.pack("<I", 5) + b"RGX_X"
                     + struct.pack("<i", -3) + b"\x00")

    assert P.PARTY_MINOR_TRANSFER == 8
    m = P.build_party_transfer(0x7FFFF002)
    assert m[:3] == b"p\x0e\x08"
    assert m[7:] == struct.pack("<I", 0x7FFFF002) + b"\x00"

    # Session methods queue exactly the builder bytes.
    dm = DMSession()
    dm.state = "in-world"
    dm.heal(5); dm.kill(6); dm.goto(7); dm.select(8)
    dm.run_script("s", 0); dm.set_var_int(0, "N", 1)
    q = [dm._raw_queue.get_nowait() for _ in range(6)]
    assert q == [P.build_dm_heal(5), P.build_dm_kill(6),
                 P.build_dm_goto(7), P.build_dm_select(8),
                 P.build_cheat_runscript("s", 0),
                 P.build_dm_setvar_int(0, "N", 1)], q

    pl = PlayerSession()
    pl.state = "in-world"
    pl.party_transfer(9)
    assert pl._raw_queue.get_nowait() == P.build_party_transfer(9)
    pl.area_loaded_reanswer()
    assert pl._raw_queue.get_nowait() == b"p\x04\x03"
    assert pl.area_loaded_answers == 1

    # follow_drive with nothing perceived: target-lost, no drive.
    res = pl.follow_drive(0x7FFFF003, timeout=5.0)
    assert res["outcome"] == "target-lost" and res["slices"] == 0, res

    print("test_deployed13_port: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
