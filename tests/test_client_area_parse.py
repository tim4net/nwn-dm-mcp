#!/usr/bin/env python3
"""(4, 1) ClientArea parse + perception test (#482).

Bodies are built to the pass-30 layout (INTERACT.md
thirtieth pass, 2026-12-08, run #94 T3 probe): header
DWORD, landing floats, facing, oid-ish DWORD, resref in
a 16-byte field at +24, display name as a CExoString at
+40. The three areas are the probe areas: Hall, Square,
South, with its header/oid values. The Hall body is also
pinned as golden raw bytes so the builder cannot drift
together with the parser.

The session behaviour pinned here: the latest (4, 1)
wins (entry can announce the pre-restore area, then the
restore area - the T3 re-run census), a rejected body
never blanks a known area, dispatch negatives never
count, and perception/status/render surface the area
instead of unknown.

Run: python3 tests/test_client_area_parse.py
Verdict is an explicit counter + sys.exit, so it
survives python3 -O (bare asserts would vanish).
"""
import math
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

import nwn_dm_mcp.protocol as protocol  # noqa: E402
import nwn_dm_mcp.server as server  # noqa: E402
import nwn_dm_mcp.session as session_mod  # noqa: E402
from nwn_dm_mcp.protocol import parse_client_area  # noqa: E402
from nwn_dm_mcp.server import _area_line  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

CHECKS = 0
FAILURES = []


def check(cond, label, detail=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILURES.append(label)
        print("FAIL %s %r" % (label, detail))


def client_area_body(header, pos, facing, oid, resref, name):
    raw_resref = resref.encode("ascii")
    if len(raw_resref) > 16:
        raise ValueError("resref longer than 16 bytes")
    raw_name = name.encode("utf-8")
    body = struct.pack("<I", header)
    body += struct.pack("<ffff", pos[0], pos[1], pos[2],
                        facing)
    body += struct.pack("<I", oid)
    body += raw_resref.ljust(16, b"\x00")
    body += struct.pack("<I", len(raw_name)) + raw_name
    return body


def server_msg(major, minor, body, declared=None):
    if declared is None:
        declared = 2 + 4 + len(body)
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", declared) + body)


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

# Golden raw Hall body (78 bytes), pinned byte for byte.
HALL_GOLDEN = bytes.fromhex(
    "560000000000584200000842000000000000000087190080"
    "646d66695f73746172745f61726561002200000054686520"
    "4865726f6573272053746f6e65202d2048616c6c206f6620"
    "4865726f6573")


def expect_area(body, want, label):
    got = parse_client_area(body)
    check(got == want, label, got)


def main():
    # Identity: the imported tree is this checkout, not a
    # stale sibling src that happens to pass.
    for mod in (protocol, server, session_mod):
        check(os.path.dirname(os.path.dirname(
            os.path.abspath(mod.__file__))) == SRC,
            "module tree identity " + mod.__name__,
            mod.__file__)

    # Builder cannot silently truncate a resref, and the
    # name length counts encoded bytes, not characters.
    try:
        client_area_body(0, (0.0, 0.0, 0.0), 0.0, 0,
                         "x" * 17, "n")
        check(False, "builder rejects 17-byte resref")
    except ValueError:
        check(True, "builder rejects 17-byte resref")
    uni = client_area_body(0x40, (1.0, 2.0, 3.5), 0.25, 0,
                           "uni_area", "Cafe\u0301")
    check(parse_client_area(uni)["name"] == "Cafe\u0301",
          "non-ascii name byte length",
          parse_client_area(uni))

    # Golden bytes + full exact shape for all three areas,
    # facing and name_state included, no extra keys.
    check(HALL == HALL_GOLDEN, "hall golden bytes",
          HALL.hex())
    expect_area(HALL_GOLDEN, {
        "resref": "dmfi_start_area",
        "name": "The Heroes' Stone - Hall of Heroes",
        "name_state": "present",
        "position": [54.0, 34.0, 0.0], "facing": 0.0,
        "area_oid": 0x80001987, "header_dword": 0x56},
        "hall full shape")
    expect_area(SQUARE, {
        "resref": "riverthrowvillag",
        "name": "Port Chene - Market Square",
        "name_state": "present",
        "position": [38.0, 98.0, 0.0], "facing": 1.5,
        "area_oid": 0x80004C97, "header_dword": 0x40},
        "square full shape")
    expect_area(SOUTH, {
        "resref": "sheninfarmsnorth",
        "name": "Port Chene - South",
        "name_state": "present",
        "position": [114.0, 75.0, 0.0], "facing": -0.5,
        "area_oid": 0x800050EB, "header_dword": 0x40},
        "south full shape")

    # Nonzero z, oid extremes, negative-zero z.
    deep = parse_client_area(client_area_body(
        0x40, (-1.5, 2.5, -7.25), 3.0, 0xFFFFFFFF,
        "deep_area", "Deep"))
    check(deep["position"] == [-1.5, 2.5, -7.25]
          and deep["area_oid"] == 0xFFFFFFFF
          and deep["facing"] == 3.0,
          "nonzero z and oid max", deep)
    zero_oid = parse_client_area(client_area_body(
        0x40, (0.0, 0.0, -0.0), -0.0, 0, "zero_area", "Z"))
    check(zero_oid["area_oid"] == 0
          and math.copysign(1.0, zero_oid["position"][2])
          == -1.0
          and math.copysign(1.0, zero_oid["facing"]) == -1.0,
          "oid zero and negative zero floats", zero_oid)

    # Non-finite position/facing invents no area.
    for label, pos, facing in (
            ("nan x", (float("nan"), 0.0, 0.0), 0.0),
            ("inf y", (0.0, float("inf"), 0.0), 0.0),
            ("-inf z", (0.0, 0.0, float("-inf")), 0.0),
            ("nan facing", (0.0, 0.0, 0.0), float("nan"))):
        check(parse_client_area(client_area_body(
            0x40, pos, facing, 1, "bad_float", "B")) is None,
            "non-finite rejected " + label)

    # Length boundary matrix: under 40 rejects, exactly 40
    # is resref-complete with name absent, 41-43 is a
    # partial name length and refuses the name only.
    for n in (0, 8, 23, 24, 39):
        check(parse_client_area(HALL[:n]) is None,
              "short body %d rejected" % n)
    at40 = parse_client_area(HALL[:40])
    check(at40["resref"] == "dmfi_start_area"
          and at40["name"] is None
          and at40["name_state"] == "absent",
          "exactly 40 name absent", at40)
    for n in (41, 42, 43):
        got = parse_client_area(HALL[:n])
        check(got["name"] is None
              and got["name_state"] == "refused",
              "partial name length %d refused" % n, got)

    # Resref charset matrix: control at a later byte, DEL,
    # high-bit, space, uppercase, all-NUL, embedded NUL
    # then printable, and garbage after the terminator.
    def with_resref(raw16):
        b = bytearray(HALL)
        b[24:40] = raw16
        return parse_client_area(bytes(b))

    for label, raw in (
            ("later control", b"hall\x01area".ljust(16, b"\0")),
            ("del", b"hall\x7farea".ljust(16, b"\0")),
            ("high bit", b"hall\x80area".ljust(16, b"\0")),
            ("space", b"hall area".ljust(16, b"\0")),
            ("uppercase", b"HallArea".ljust(16, b"\0")),
            ("all nul", b"\0" * 16),
            ("embedded nul", b"hall\0area".ljust(16, b"\0")),
            ("post nul garbage",
             b"hall\0" + b"x" * 11)):
        check(with_resref(raw) is None,
              "resref rejected " + label)
    check(with_resref(b"a1_".ljust(16, b"\0"))["resref"]
          == "a1_", "resref digits underscore accepted")
    check(with_resref(b"0123456789abcdef")["resref"]
          == "0123456789abcdef",
          "full 16-byte resref accepted")

    # Name-length edges.
    def with_name_field(declared, payload):
        return HALL[:40] + struct.pack("<I", declared) \
            + payload

    for label, declared, payload in (
            ("remaining plus one", 6, b"12345"),
            ("max u32", 0xFFFFFFFF, b"12345"),
            ("9999", 9999, b"12345")):
        got = parse_client_area(
            with_name_field(declared, payload))
        check(got["resref"] == "dmfi_start_area"
              and got["name"] is None
              and got["name_state"] == "refused",
              "name overrun " + label, got)
    got = parse_client_area(with_name_field(0, b""))
    check(got["name"] == "" and got["name_state"]
          == "present", "zero-length name present", got)
    got = parse_client_area(with_name_field(3, b"abcXYZ"))
    check(got["name"] == "abc"
          and got.get("trailing_len") == 3,
          "declared shorter flags trailing", got)
    got = parse_client_area(
        with_name_field(4, b"caf\xe9"))
    check(got["name"] == "caf\ufffd"
          and got.get("name_lossy") is True
          and got["name_state"] == "present",
          "invalid utf8 name lossy", got)
    for label, payload in (
            ("newline", b"Bad\nName"),
            ("escape", b"Bad\x1b[31mName"),
            ("tab", b"Bad\tName")):
        got = parse_client_area(with_name_field(
            len(payload), payload))
        check(got["name"] is None
              and got["name_state"] == "refused",
              "control name refused " + label, got)

    # Session: counter from 0, unknown before announce,
    # exact unknown render line.
    s = PlayerSession()
    check(s.client_area_messages == 0
          and s.current_area is None,
          "session starts empty")
    snap = s.perception_snapshot()
    check(snap["area"] is None, "snapshot area none", snap)
    check(_area_line(snap) == "Current area: unknown "
          "(no (4, 1) ClientArea announce heard yet).",
          "exact unknown line", _area_line(snap))
    check(s.status()["area"] is None
          and s.status()["client_area_messages"] == 0,
          "status empty area", s.status()["area"])

    # Dispatch negatives before any known area: wrong
    # major/minor and an over-long declared length never
    # count and never invent an area.
    s._handle_data_payload(server_msg(0x05, 0x01, SQUARE))
    s._handle_data_payload(server_msg(0x04, 0x02, SQUARE))
    s._handle_data_payload(server_msg(
        0x04, 0x01, SQUARE, declared=2 + 4 + len(SQUARE) + 50))
    check(s.client_area_messages == 0
          and s.current_area is None,
          "dispatch negatives do not count",
          s.client_area_messages)

    # Rejected bodies before any known area are counted
    # but leave the area unknown.
    bad = bytearray(HALL)
    bad[24] = 0x01
    s._handle_data_payload(server_msg(0x04, 0x01, b"\0" * 8))
    s._handle_data_payload(server_msg(0x04, 0x01, bytes(bad)))
    check(s.client_area_messages == 2
          and s.current_area is None,
          "pre-announce rejections counted, area unknown",
          s.client_area_messages)

    # Entry census: Square then South, latest wins,
    # counter at each step, two-session isolation.
    other = PlayerSession()
    s._handle_data_payload(server_msg(0x04, 0x01, SQUARE))
    check(s.current_area["resref"] == "riverthrowvillag"
          and s.client_area_messages == 3,
          "square announce", s.current_area)
    s._handle_data_payload(server_msg(0x04, 0x01, SOUTH))
    check(s.current_area["resref"] == "sheninfarmsnorth"
          and s.client_area_messages == 4,
          "south latest wins", s.current_area)
    check(other.client_area_messages == 0
          and other.current_area is None,
          "second session isolated")

    # Rejected announces after a known area never blank it:
    # truncated, bad resref, and a short declared length
    # that truncates the body inside the frame.
    s._handle_data_payload(server_msg(0x04, 0x01, b"\0" * 8))
    s._handle_data_payload(server_msg(0x04, 0x01, bytes(bad)))
    s._handle_data_payload(server_msg(
        0x04, 0x01, HALL, declared=2 + 4 + 20))
    check(s.current_area["resref"] == "sheninfarmsnorth"
          and s.client_area_messages == 7,
          "rejections keep known area",
          s.client_area_messages)

    # Trailing garbage after a framed announce: the frame
    # counts once, the tail invents nothing.
    s._handle_data_payload(
        server_msg(0x04, 0x01, SOUTH) + b"\x99\x88\x77")
    check(s.current_area["resref"] == "sheninfarmsnorth"
          and s.client_area_messages == 8,
          "trailing bytes after frame",
          s.client_area_messages)

    # Perception exact area shape (age aside), status
    # shape, snapshot mutation cannot reach session state.
    snap = s.perception_snapshot()
    area = dict(snap["area"])
    age = area.pop("age_s")
    check(area == {"resref": "sheninfarmsnorth",
                   "name": "Port Chene - South",
                   "position": [114.0, 75.0, 0.0],
                   "facing": -0.5,
                   "area_oid": 0x800050EB}
          and isinstance(age, float) and age >= 0.0,
          "snapshot area exact shape", snap["area"])
    check(snap["stream"]["client_area_messages_4_1"] == 8,
          "snapshot counter", snap["stream"])
    check(s.status()["area"] == {
        "resref": "sheninfarmsnorth",
        "name": "Port Chene - South"}, s.status()["area"])
    snap["area"]["resref"] = "mutated"
    snap["area"]["position"][0] = -999.0
    check(s.current_area["resref"] == "sheninfarmsnorth"
          and s.current_area["position"][0] == 114.0,
          "snapshot mutation isolated")

    # Exact render lines: named, name-absent (resref only
    # through session and render), and hostile text that
    # the parser would refuse is rendered verbatim by the
    # line builder, so refusal upstream is load-bearing.
    check(_area_line({"area": {
        "resref": "sheninfarmsnorth",
        "name": "Port Chene - South",
        "position": [114.0, 75.0, 0.0], "age_s": 2.5}})
        == "Current area: Port Chene - South "
           "(sheninfarmsnorth), landing (114.0, 75.0, 0.0), "
           "announced 2.5 s ago.",
        "exact named line")
    s._handle_data_payload(server_msg(0x04, 0x01, HALL[:40]))
    snap = s.perception_snapshot()
    check(snap["area"]["name"] is None
          and s.status()["area"] == {
              "resref": "dmfi_start_area", "name": None},
          "name absent through session", snap["area"])
    check(_area_line({"area": {
        "resref": "dmfi_start_area", "name": None,
        "position": [54.0, 34.0, 0.0], "age_s": 0.0}})
        == "Current area: dmfi_start_area, landing "
           "(54.0, 34.0, 0.0), announced 0.0 s ago.",
        "exact resref-only line")
    check(_area_line({"area": {
        "resref": "x_area", "name": "Odd (Name) Here",
        "position": [1.0, 2.0, 3.0], "age_s": 1.0}})
        == "Current area: Odd (Name) Here (x_area), "
           "landing (1.0, 2.0, 3.0), announced 1.0 s ago.",
        "parenthesised name line")

    if FAILURES:
        print("client area parse: %d/%d checks FAILED: %s"
              % (len(FAILURES), CHECKS,
                 ", ".join(FAILURES)))
        return 1
    print("client area parse: ok (%d checks)" % CHECKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
