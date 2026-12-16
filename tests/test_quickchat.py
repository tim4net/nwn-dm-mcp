#!/usr/bin/env python3
"""QuickChat test: build_player_quickchat wire shape,
the 0..48 tool-layer resolver, and the session verb
queue behaviour on a bare session. No connection.

The frame pinned here is arithmetic from
docs/quickchat-builder-spec.md (#129), NOT a capture:
voice_id 34 (HELLO candidate) ->
70 16 00 09 00 00 00 22 00 00. Whether the server
accepts this body form, and whether WORD equals the
VOICE_CHAT_* index, is Leg B observer-witness work;
this test only locks the desk spec byte-for-byte so a
silent drift fails loudly.

Run: python3 tests/test_quickchat.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_player_quickchat, resolve_quickchat_voice_id)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError:
        return True
    return False


def main():
    # byte-assert: spec frame for HELLO (34)
    m = build_player_quickchat(34)
    assert m == bytes.fromhex("70160009000000220000"), m.hex()
    assert m[0:1] == b"p" and m[1] == 0x16 and m[2] == 0x00
    (length,) = struct.unpack_from("<I", m, 3)
    assert length == len(m) - 1 == 9, (length, len(m))
    (word,) = struct.unpack_from("<H", m, 7)
    assert word == 34 and m[9] == 0x00, m.hex()

    # boundary ids build; WORD guard raises, never masks
    assert build_player_quickchat(0)[7:9] == b"\x00\x00"
    assert build_player_quickchat(48)[7] == 48
    assert build_player_quickchat(65535)[7:9] == b"\xff\xff"
    assert raises(build_player_quickchat, -1)
    assert raises(build_player_quickchat, 65536)
    assert raises(build_player_quickchat, True)
    assert raises(build_player_quickchat, "34")

    # resolver: names, numeric, agreement, refusals
    assert resolve_quickchat_voice_id(name="hello") == 34
    assert resolve_quickchat_voice_id(name=" Laugh ") == 42
    assert resolve_quickchat_voice_id(voice_id=7) == 7
    assert resolve_quickchat_voice_id(35, "yes") == 35
    assert raises(resolve_quickchat_voice_id)
    assert raises(resolve_quickchat_voice_id, voice_id=49)
    assert raises(resolve_quickchat_voice_id, voice_id=-1)
    assert raises(resolve_quickchat_voice_id, voice_id=True)
    assert raises(resolve_quickchat_voice_id, name="sit")
    assert raises(resolve_quickchat_voice_id, 34, "yes")

    # session verb: refuses off-world, queues in-world
    s = PlayerSession()
    try:
        s.quickchat(34)
        raise AssertionError("quickchat off-world must refuse")
    except Exception:
        pass
    s.state = "in-world"
    s.quickchat(34)
    assert s._raw_queue.get_nowait() == m

    print("test_quickchat: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
