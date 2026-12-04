#!/usr/bin/env python3
"""Player entry-order test: the vault character list must
produce select (11, 03) + direct load (02, 11) immediately,
and the entry request (02, 0f) only after IFO_DELAY_S, from
the hold-loop tick. The order is the placement fix
(2026-12-03, PLAYER.md "Placement"): IFO before the load
leaves the creature un-placed; IFO after it lets the
module entry chain place the creature (restore jump,
location saves).

Run: python3 tests/test_player_entry_order.py
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (build_character_select,  # noqa: E402
                                 build_login_ifo,
                                 build_login_load_character)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def char_list(entries):
    body = struct.pack("<H", len(entries))
    for name, resref in entries:
        body += struct.pack("<I", len(name)) + name.encode()
        body += b"\x00" * 4
        body += resref.encode().ljust(16, b"\x00")[:16]
        body += b"\x00" * 25
    return server_msg(0x11, 0x02, body)


class FakePlayer(PlayerSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    def _send_data(self, ftype, payload):
        self.sent.append((ftype, payload))
        return 0.0


def main():
    s = FakePlayer()
    s._want_character = "legalplayer2"
    s._handle_data_payload(char_list(
        [("Legal Two", "legalplayer2")]))
    kinds = [(p[1], p[2]) for _f, p in s.sent]
    assert kinds == [(0x11, 0x03), (0x02, 0x11)], kinds
    assert s.sent[0][1] == build_character_select(
        0, "legalplayer2")
    assert s.sent[1][1] == build_login_load_character(
        "legalplayer2")
    assert not s._ifo_sent, "IFO must wait for the delay"
    assert s._load_sent_at is not None

    # Too early for the IFO - but the (3, 2) ModuleLoaded
    # elicitation (due at load + MODULE_LOADED_DELAY_S,
    # test_module_loaded.py) has already gone out by then.
    from nwn_dm_mcp.session import MODULE_LOADED
    load_at = s._load_sent_at
    s._tick(load_at + s.IFO_DELAY_S - 1.0)
    assert not s._ifo_sent and len(s.sent) == 3
    assert s.sent[2][1] == MODULE_LOADED

    # At the delay: the IFO goes out, exactly once.
    s._tick(load_at + s.IFO_DELAY_S + 0.1)
    assert s._ifo_sent, "IFO not sent after the delay"
    assert len(s.sent) == 4
    assert s.sent[3][1] == build_login_ifo()
    s._tick(load_at + s.IFO_DELAY_S + 0.2)
    assert len(s.sent) == 4, "IFO sent twice"

    # The (4, 3) AreaLoaded answer is scheduled for after
    # the module restore jump (load + AREA_LOADED_DELAY_S):
    # not before, and exactly once, on the raw queue.
    assert not s._area_loaded_sent
    s._tick(load_at + s.AREA_LOADED_DELAY_S - 1.0)
    assert not s._area_loaded_sent, "AreaLoaded answered early"
    s._tick(load_at + s.AREA_LOADED_DELAY_S + 0.1)
    assert s._area_loaded_sent, "AreaLoaded never answered"
    queued = []
    while not s._raw_queue.empty():
        queued.append(s._raw_queue.get_nowait())
    from nwn_dm_mcp.session import AREA_LOADED
    assert queued == [AREA_LOADED], queued
    s._tick(load_at + s.AREA_LOADED_DELAY_S + 10.0)
    assert s._raw_queue.empty(), "AreaLoaded answered twice"

    # A fresh session that never loaded sends no IFO.
    s2 = FakePlayer()
    s2._tick(time.time() + 1000)
    assert s2.sent == []
    print("player entry order: ok")


if __name__ == "__main__":
    main()
