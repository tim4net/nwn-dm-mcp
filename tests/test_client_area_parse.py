#!/usr/bin/env python3
"""(4, 1) ClientArea parse + perception test.

Bodies are built to the pass-30 layout (INTERACT.md
thirtieth pass, 2026-12-08, run #94 T3 probe): header
DWORD, landing floats, facing, oid-ish DWORD, resref in
a 16-byte field at +24, display name as a CExoString at
+40. The three areas are the probe's own: Hall, Square,
South, with its header/oid values.

The session behaviour pinned here: the latest (4, 1)
wins (entry can announce the pre-restore area, then the
restore area - the T3 re-run census), a truncated body
never blanks a known area, and perception/status/render
surface the area instead of 'unknown'.

Run: python3 tests/test_client_area_parse.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import parse_client_area  # noqa: E402
from nwn_dm_mcp.server import _area_line  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def client_area_body(header, pos, facing, oid, resref, name):
    body = struct.pack("<I", header)
    body += struct.pack("<ffff", pos[0], pos[1], pos[2],
                        facing)
    body += struct.pack("<I", oid)
    body += resref.encode().ljust(16, b"\x00")[:16]
    body += struct.pack("<I", len(name)) + name.encode()
    return body


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


HALL = client_area_body(
    0x56, (54.0, 34.0, 0.0), 0.0, 0x80001987,
    "dmfi_start_area",
    "The Heroes' Stone - Hall of Heroes")
SQUARE = client_area_body(
    0x40, (38.0, 98.0, 0.0), 1.5, 0x80004C97,
    "riverthrowvillag", "Port Chene - Market Square")
SOUTH = client_area_body(
    0x40, (114.0, 75.0, 0.0), -0.5, 0x800050EB,
    "sheninfarmsnorth", "Port Chene - South")


def main():
    hall = parse_client_area(HALL)
    assert hall["resref"] == "dmfi_start_area", hall
    assert hall["name"] == \
        "The Heroes' Stone - Hall of Heroes", hall
    assert hall["position"] == [54.0, 34.0, 0.0], hall
    assert hall["area_oid"] == 0x80001987, hall
    assert hall["header_dword"] == 0x56, hall
    square = parse_client_area(SQUARE)
    assert square["resref"] == "riverthrowvillag", square
    assert square["name"] == \
        "Port Chene - Market Square", square
    south = parse_client_area(SOUTH)
    assert south["resref"] == "sheninfarmsnorth", south
    assert south["name"] == "Port Chene - South", south

    # Rejections: too short for the resref field, and a
    # non-printable resref, invent no area.
    assert parse_client_area(b"\x00" * 8) is None
    assert parse_client_area(HALL[:39]) is None
    bad = bytearray(HALL)
    bad[24] = 0x01
    assert parse_client_area(bytes(bad)) is None

    # A name length running past the body drops the name,
    # never the resref.
    overrun = bytearray(SOUTH)
    overrun[40:44] = struct.pack("<I", 9999)
    parsed = parse_client_area(bytes(overrun))
    assert parsed["resref"] == "sheninfarmsnorth", parsed
    assert parsed["name"] is None, parsed

    # Session: unknown before any announce; the entry
    # census (Square at 1.92 s, South at 14.85 s) ends on
    # the LATEST announce, not the first.
    s = PlayerSession()
    snap = s.perception_snapshot()
    assert snap["area"] is None, snap
    assert "unknown" in _area_line(snap), _area_line(snap)
    s._handle_data_payload(server_msg(0x04, 0x01, SQUARE))
    assert s.current_area["resref"] == \
        "riverthrowvillag", s.current_area
    s._handle_data_payload(server_msg(0x04, 0x01, SOUTH))
    assert s.current_area["resref"] == \
        "sheninfarmsnorth", s.current_area
    assert s.client_area_messages == 2

    # A truncated announce is counted but does not blank
    # the known area.
    s._handle_data_payload(
        server_msg(0x04, 0x01, b"\x00" * 8))
    assert s.current_area["resref"] == \
        "sheninfarmsnorth", s.current_area
    assert s.client_area_messages == 3

    # Perception, status and the render line all carry it.
    snap = s.perception_snapshot()
    assert snap["area"]["resref"] == "sheninfarmsnorth", snap
    assert snap["area"]["name"] == "Port Chene - South", snap
    assert snap["area"]["position"] == [114.0, 75.0, 0.0], snap
    assert snap["stream"]["client_area_messages_4_1"] == 3
    assert s.status()["area"] == {
        "resref": "sheninfarmsnorth",
        "name": "Port Chene - South"}, s.status()
    line = _area_line(snap)
    assert "Port Chene - South (sheninfarmsnorth)" in line, line
    print("client area parse: ok")


if __name__ == "__main__":
    main()
