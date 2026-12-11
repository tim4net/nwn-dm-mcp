#!/usr/bin/env python3
"""player_respawn (issue #43): DeathRespawn wire form.

Pins:
  - build_death_respawn is (0x25, 0x01), empty body,
    length-fielded with the trailing zero byte (niv
    nwn-message.py messages/death.py: MAJOR 0x25,
    MINOR 0x01, C2S, no fields);
  - PlayerSession.respawn queues exactly that frame;
  - the registry carries player_respawn.

Run: python3 tests/test_player_respawn.py
"""
import os
import queue
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import build_death_respawn  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def main():
    frame = build_death_respawn()
    # 'p' 0x25 0x01, u32 LE length 7 (2 hdr + 4 len + 1 body),
    # body = trailing zero byte.
    assert frame == bytes.fromhex("7025010700000000"), frame.hex()

    s = PlayerSession.__new__(PlayerSession)
    s._raw_queue = queue.Queue()
    s._check_in_world = lambda what: None
    s.respawn()
    assert s._raw_queue.get_nowait() == frame

    names = [t["name"] for t in server.TOOLS]
    assert "player_respawn" in names, names
    print("test_player_respawn PASS")


if __name__ == "__main__":
    main()
