#!/usr/bin/env python3
"""player_door_state (issue #12): ChangeDoorState tool.

Pins:
  - build_input_change_door_state is (6, 3), OBJECTID +
    WORD animation + trailing zero byte;
  - PlayerSession.change_door_state queues that frame;
  - the registry carries player_door_state and the tool
    refuses a non-WORD animation.

Run: python3 tests/test_player_door_state.py
"""
import os
import queue
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_change_door_state)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def main():
    oid = 0x1989
    frame = build_input_change_door_state(oid, 2)
    body = struct.pack("<I", oid) + struct.pack("<H", 2) + b"\x00"
    assert frame[:3] == bytes([0x70, 0x06, 0x03]), frame.hex()
    assert frame[7:] == body, frame.hex()

    s = PlayerSession.__new__(PlayerSession)
    s._raw_queue = queue.Queue()
    s._check_in_world = lambda what: None
    s.change_door_state(oid, 2)
    assert s._raw_queue.get_nowait() == frame

    names = [t["name"] for t in server.TOOLS]
    assert "player_door_state" in names, names
    try:
        server.tool_player_door_state(
            {"object_id": oid, "animation": 70000})
    except server.ToolError:
        pass
    else:
        raise AssertionError("WORD overflow not refused")
    print("test_player_door_state PASS")


if __name__ == "__main__":
    main()
