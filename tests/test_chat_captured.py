#!/usr/bin/env python3
"""Captured-frame chat test: parse_chat_message against two
frames captured live on the spike (2026-12-03) - a GUI
player's tell and a protocol seat's shout, both delivered
to a protocol player seat. The tell's speaker position is
independently confirmed by the server's own location
record for that player at that minute (35.366, 41.372).

The full-form tail on the wire is: Vector position, the
speaker's two name forms as plain CExoStrings, one
trailing byte (0xd1 here; a seat's own shout echo carries
0xd0). This is the layout _parse_chat_tail now accepts
first; the Dec 1 decompile layout stays as fallback and is
covered by test_chat_parse.py.

Run: python3 tests/test_chat_captured.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import parse_chat_message  # noqa: E402

# (9, 4) tell, GUI player -> protocol seat, spike
# 2026-12-03 15:14 CST. Speaker Tharivol Ironhelm.
TELL = bytes.fromhex(
    "5009044e000000feffffff1b000000"
    "5454322d54454c4c2d475549206775692074656c6c2070726f6265"
    "c8760d42337d254200000000"
    "080000005468617269766f6c"
    "0800000049726f6e68656c6d"
    "d1")

# (9, 2) shout, protocol seat -> protocol seat, spike
# 2026-12-03 15:04 CST. Speaker Eltharion Moonwatcher
# (fixture); position (0, 0, 0) - a direct-loaded creature
# stands at the area origin until something moves it.
SHOUT = bytes.fromhex(
    "50090255000000e7ffffff1e000000"
    "5454312d53484f55542070726f746f636f6c2073686f75742070726f6265"
    "000000000000000000000000"
    "09000000456c74686172696f6e"
    "0b0000004d6f6f6e77617463686572"
    "d1")


def main():
    e = parse_chat_message(TELL)
    assert e is not None, "tell did not parse"
    assert e["channel"] == "tell", e
    assert e["text"] == "TT2-TELL-GUI gui tell probe", e
    assert e["speaker_name"] == "Tharivol", e
    assert e["speaker_name2"] == "Ironhelm", e
    assert e["tail_ok"] is True, e
    x, y, z = e["position"]
    assert abs(x - 35.366) < 0.01 and abs(y - 41.372) < 0.01, e
    assert z == 0.0, e

    e = parse_chat_message(SHOUT)
    assert e is not None, "shout did not parse"
    assert e["channel"] == "shout", e
    assert e["text"] == "TT1-SHOUT protocol shout probe", e
    assert e["speaker_name"] == "Eltharion", e
    assert e["speaker_name2"] == "Moonwatcher", e
    assert e["tail_ok"] is True, e
    assert e["position"] == (0.0, 0.0, 0.0), e

    print("test_chat_captured: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
