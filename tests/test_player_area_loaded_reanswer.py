#!/usr/bin/env python3
"""player_area_loaded_reanswer: manual (4, 3) discriminator.

Pins:
  - PlayerSession.area_loaded_reanswer queues the bare
    AREA_LOADED frame and counts the answer when the
    deployed counter exists;
  - the registry carries player_area_loaded_reanswer.

Run: python3 tests/test_player_area_loaded_reanswer.py
"""
import os
import queue
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.session import AREA_LOADED, PlayerSession  # noqa: E402


def main():
    assert AREA_LOADED == b"p\x04\x03", AREA_LOADED
    s = PlayerSession.__new__(PlayerSession)
    s._raw_queue = queue.Queue()
    s._check_in_world = lambda what: None
    s._area_loaded_sent = False
    s.area_loaded_answers = 19
    s.area_loaded_reanswer()
    assert s._raw_queue.get_nowait() == AREA_LOADED
    assert s._area_loaded_sent is True
    assert s.area_loaded_answers == 20
    # Repo tree without the deployed counter still works.
    del s.area_loaded_answers
    s.area_loaded_reanswer()
    assert s._raw_queue.get_nowait() == AREA_LOADED

    names = [t["name"] for t in server.TOOLS]
    assert "player_area_loaded_reanswer" in names, names
    print("test_player_area_loaded_reanswer PASS")


if __name__ == "__main__":
    main()
