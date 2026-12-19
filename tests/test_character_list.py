"""Character-list (P 11 02) parse regression tests.

Both payloads are live captures from the test server
(2026-12-02). The first holds two characters with EMPTY
last names - the only shape the original parser handled,
because it mistook the empty last name's length field for
a "four zero bytes" field. The second holds a character
WITH a last name; the original parser returned [] for it,
which stalled player entry (no list entry -> no select ->
no load) and, masked by a lobby in-world false positive,
sent the 2026-12-02 party test down a dead end.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                "src"))

from nwn_dm_mcp.protocol import parse_character_list

# playbot1's vault: kitteh + Legal1, both last-name-less.
CAPTURE_NO_LASTNAME = bytes.fromhex(
    "501102770000000200060000006b6974746568000000006b69747465"
    "680000000000000000000011ffff706f5f73686b697473756e653974"
    "5f00010300000001060000004c6567616c31000000006c6567616c70"
    "6c61796572310000000011ffff706f5f73686b697473756e6539745f"
    "00010300000001e1")

# playbot2's vault: Eltharion Moonwatcher (legalplayer2).
CAPTURE_WITH_LASTNAME = bytes.fromhex(
    "5011024e000000010009000000456c74686172696f6e0b0000004d6f"
    "6f6e776174636865726c6567616c706c61796572320000000011ffff"
    "706f5f73686b697473756e6539745f00010300000001a1")


def test_list_without_last_names():
    assert parse_character_list(CAPTURE_NO_LASTNAME) == [
        ("kitteh", "kitteh"), ("Legal1", "legalplayer1")]


def test_list_with_last_name():
    assert parse_character_list(CAPTURE_WITH_LASTNAME) == [
        ("Eltharion Moonwatcher", "legalplayer2")]


def test_garbage_returns_none():
    # Malformed is None, distinct from a well-formed empty
    # list [] (#319): a partial/garbage list must never
    # select or fire the empty-list direct load.
    assert parse_character_list(b"") is None
    assert parse_character_list(b"P\x11\x03") is None
    assert parse_character_list(b"P\x11\x02\x01\x00") is None


if __name__ == "__main__":
    test_list_without_last_names()
    test_list_with_last_name()
    test_garbage_returns_none()
    print("test_character_list: PASS")
