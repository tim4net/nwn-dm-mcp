#!/usr/bin/env python3
"""Examine panel-body parser test: parse_examine_reply's
creature (0x03) panel against the Lane 2 golden fixture
(INTERACT.md passes 10 and 13).

The fixture (tests/fixtures/examine_lane2d_buffers.hex)
holds a full captured connection with three byte-identical
self-examine replies of Eltharion Moonwatcher (348-byte
bodies). The parser must name every field the fixture pins
- target oid, description, first/last name, the 0xFFFE
marker, the portrait resref, the 12-byte tail as positional
primitives, and the trailing bit-region byte - and stay
quiet (no panel key, no crash) on short or non-creature
bodies. The tail semantics are open; the test pins the
exact bytes so a future non-self body or .bic ground truth
can settle them.

Run: python3 tests/test_examine_panel.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_examine_creature_panel, parse_examine_reply)
from nwn_dm_mcp.session import NWNSession  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "fixtures", "examine_lane2d_buffers.hex")

DESCRIPTION = (
    "The wild, empty savannah is not enough to satisfy your "
    "natural curiosity about the world for any length of "
    "time. Forsaking your own pride, at least for the time "
    "being, your wanderings have brought you in contact with "
    "the puny Two-Legs who leap so boldly into the face of "
    "adventure.")


def walk_frames(buf):
    """Yield (type, payload) per frame in a buffer, using
    the expander's walk rules (test_compressed_frames)."""
    pos, n = 0, len(buf)
    while pos + 12 <= n:
        ftype = buf[pos + 7]
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        if ftype in (0x0F, 0x08) and lenf == 0:
            plen = n - (pos + 12)
        else:
            plen = lenf
        if plen < 0 or pos + 12 + plen > n:
            return
        yield ftype, buf[pos + 12:pos + 12 + plen]
        pos += 12 + plen


def examine_payloads(buffers):
    """Full P-message payloads for every (0x1B) reply in
    the expanded buffers."""
    for buf in buffers:
        if not buf or buf[0] != 0x4D:
            continue
        for ftype, payload in walk_frames(buf):
            if ftype in (0x0A, 0x4A) and payload[:1] == b"P":
                pos = 0
                while pos + 7 <= len(payload):
                    mlen = int.from_bytes(
                        payload[pos + 3:pos + 7], "little")
                    if mlen < 6 or pos + 1 + mlen > len(payload):
                        break
                    msg = payload[pos:pos + 1 + mlen]
                    if len(msg) >= 3 and msg[1] == 0x1B:
                        yield msg
                    pos += 1 + mlen


def test_golden():
    with open(FIXTURE) as f:
        buffers = [bytes.fromhex(ln.strip()) for ln in f
                   if ln.strip() and not ln.startswith("#")]
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = [sess._expand_compressed(b) for b in buffers]
    finally:
        sess.close()
    replies = list(examine_payloads(out))
    assert len(replies) == 3, len(replies)
    assert len(set(replies)) == 1, "replies must be identical"
    parsed = [parse_examine_reply(p) for p in replies]
    panels = [p["panel"] for p in parsed]
    assert len(set(p["tail_hex"] for p in panels)) == 1
    panel = panels[0]
    assert panel["target_oid"] == 0xFFFFFFB2, panel
    assert panel["description"] == DESCRIPTION, panel
    assert panel["first_name"] == "Eltharion", panel
    assert panel["last_name"] == "Moonwatcher", panel
    assert panel["name"] == "Eltharion Moonwatcher", panel
    assert panel["marker"] == 0xFFFE, panel
    assert panel["portrait"] == "po_shkitsune9t_", panel
    assert panel["tail_hex"] == "01010000803f02002c002b00", panel
    assert panel["tail_fields"] == {
        "u8_0": 1, "u8_1": 1, "f32": 1.0,
        "u16_0": 2, "u16_1": 44, "u16_2": 43}, panel
    assert panel["trailing"] == 0x86, panel
    # The pre-existing fields are untouched by the panel.
    for p in parsed:
        assert p["minor"] == 0x03 and p["kind"] == "creature", p
        assert p["target_oid"] == 0xFFFFFFB2, p
        assert (289, "Eltharion") in p["strings"], p
        assert (302, "Moonwatcher") in p["strings"], p
    print("test_examine_panel golden: PASS "
          "(3 identical self-examine panels)")


def test_robustness():
    # Non-examine and wrong-minor payloads are refused.
    assert parse_examine_reply(b"P\x09\x01xxxxxxx") is None
    assert parse_examine_reply(b"P\x1B\x09xxxxxxx") is None
    # A truncated creature body parses no panel but keeps
    # the fallback fields (oid + strings); the refusal is
    # explicit since #333 (panel None + panel_refused).
    name = b"Eltharion"
    body = (struct.pack("<I", 0xFFFFFFB2)
            + struct.pack("<I", 4) + b"desc"
            + struct.pack("<I", len(name)) + name)
    payload = (b"P" + bytes([0x1B, 0x03])
               + struct.pack("<I", 6 + len(body)) + body)
    r = parse_examine_reply(payload)
    assert r is not None and r["panel"] is None, r
    assert r["panel_refused"], r
    assert r["target_oid"] == 0xFFFFFFB2, r
    # A body ending right after the portrait: tail empty,
    # no tail fields, no trailing byte, no crash.
    full = (struct.pack("<I", 0xFFFFFFB2)
            + struct.pack("<I", 4) + b"desc"
            + struct.pack("<I", 9) + b"Eltharion"
            + struct.pack("<I", 11) + b"Moonwatcher"
            + struct.pack("<H", 0xFFFE)
            + b"po_shkitsune9t_\x00")
    panel = parse_examine_creature_panel(full)
    assert panel is not None, panel
    assert panel["tail_hex"] == "", panel
    assert "tail_fields" not in panel, panel
    assert "trailing" not in panel, panel
    assert parse_examine_creature_panel(b"\x01\x02") is None
    assert parse_examine_creature_panel(b"") is None
    # Other minors get no panel key (placeable form keeps
    # its old oid + strings behaviour).
    pname = b"The Real Heroes' Stone"
    pbody = (struct.pack("<I", 0x11223344) + b"\x01"
             + struct.pack("<I", len(pname)) + pname)
    ppayload = (b"P" + bytes([0x1B, 0x04])
                + struct.pack("<I", 6 + len(pbody)) + pbody)
    pr = parse_examine_reply(ppayload)
    assert pr is not None and "panel" not in pr, pr
    assert pr["kind"] == "placeable", pr
    print("test_examine_panel robustness: PASS")


def main():
    test_golden()
    test_robustness()
    print("test_examine_panel: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
