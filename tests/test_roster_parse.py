#!/usr/bin/env python3
"""Roster parse test: parse_play_module_character against two
(31, 03) messages captured live on the test server
(2026-12-02) - the DM character and the ELC-legal player
fixture - plus the request constant and garbage rejection.

Run: python3 tests/test_roster_parse.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    PLAY_MODULE_LIST_REQUEST, parse_play_module_character)

# Captured on the spike, byte for byte (headers included).
MERRICK = bytes.fromhex(
    "50310339000000"
    "fcffff7f070000004d65727269636b0a00000064752050656c61646573"
    "ffff706f5f68755f6d5f31345f0000000000010701d1")
LEGAL1 = bytes.fromhex(
    "5031032e000000"
    "fbffff7f060000004c6567616c3100000000"
    "ffff706f5f73686b697473756e6539745f00010301d1")


def main():
    assert PLAY_MODULE_LIST_REQUEST == b"p\x31\x01"

    e = parse_play_module_character(MERRICK)
    assert e is not None, "Merrick sample must parse"
    assert e["object_id"] == 0x7FFFFFFC, e
    assert e["first_name"] == "Merrick", e
    assert e["last_name"] == "du Pelades", e
    assert e["name"] == "Merrick du Pelades", e
    assert e["portrait"] == "po_hu_m_14_", e
    assert e["class_id"] == 7, e  # Ranger in the .bic

    e = parse_play_module_character(LEGAL1)
    assert e is not None, "Legal1 sample must parse"
    assert e["object_id"] == 0x7FFFFFFB, e
    assert e["first_name"] == "Legal1", e
    assert e["last_name"] == "", e
    assert e["name"] == "Legal1", e
    assert e["portrait"] == "po_shkitsune9t_", e
    assert e["class_id"] == 3, e  # Druid in the .bic

    # Not roster messages / truncated / junk: all rejected.
    assert parse_play_module_character(b"") is None
    assert parse_play_module_character(b"P\x31\x03") is None
    assert parse_play_module_character(MERRICK[:20]) is None
    assert parse_play_module_character(
        b"P\x11\x02" + MERRICK[3:]) is None
    assert parse_play_module_character(
        b"P\x31\x02" + MERRICK[3:]) is None

    print("test_roster_parse: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
