#!/usr/bin/env python3
"""#333 residual: examine/feedback/client-area slice audit.

Each defect class from the issue gets a refusal/flag pin;
golden-shaped bodies (creature panel, feedback 18/19/94/204,
three ClientArea bodies, fade 0.01) keep parsing with the
same field values as before. Neighbour suites
(test_examine_panel, test_rest_feedback,
test_client_area_parse, test_identify_witness_surface,
test_interaction) pin the golden bodies themselves.

Run: python3 tests/test_examine_feedback_333_residual.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_client_area, parse_cutscene_fade_from_black,
    parse_examine_creature_panel, parse_examine_item_panel,
    parse_examine_reply, parse_feedback_message)


def exo(raw):
    if isinstance(raw, str):
        raw = raw.encode()
    return struct.pack("<I", len(raw)) + raw


def frame(minor, body, direction=b"P", declared=None):
    if declared is None:
        declared = 6 + len(body)
    return (direction + bytes([0x1B, minor])
            + struct.pack("<I", declared) + body)


def creature_body(marker=0xFFFE, portrait=b"po_test_1",
                  tail=None, desc="desc", first="First",
                  last="Last"):
    if tail is None:
        tail = struct.pack("<BBfHHH", 1, 1, 1.0, 2, 44, 43)
    return (struct.pack("<I", 0xFFFFFFB2) + exo(desc)
            + exo(first) + exo(last)
            + struct.pack("<H", marker)
            + portrait.ljust(16, b"\x00")[:16] + tail
            + b"\x86")


def area_body(resref=b"dmfi_start_area", name="Hall",
              pos=(54.0, 34.0, 0.0), facing=0.0, tail=b""):
    body = struct.pack("<I", 0x56)
    body += struct.pack("<ffff", pos[0], pos[1], pos[2],
                        facing)
    body += struct.pack("<I", 0x80001987)
    body += resref.ljust(16, b"\x00")[:16]
    if name is not None:
        body += exo(name)
    return body + tail


def main():
    # ---- class 8: type contract (all entries) ----
    for bad in ("text", 123, None, ["x"], {"a": 1}):
        assert parse_examine_reply(bad) is None, bad
        assert parse_examine_creature_panel(bad) is None, bad
        assert parse_examine_item_panel(bad) is None, bad
        assert parse_feedback_message(bad) is None, bad
        assert parse_client_area(bad) is None, bad
        assert parse_cutscene_fade_from_black(bad) is None, bad
    # bytes-like variants parse identically.
    good = frame(0x04, struct.pack("<I", 7) + b"\x01"
                 + exo("Stone"))
    assert parse_examine_reply(bytearray(good)) == \
        parse_examine_reply(good)
    assert parse_examine_reply(memoryview(good)) == \
        parse_examine_reply(good)
    assert parse_feedback_message(
        memoryview(bytes.fromhex("130061")))["id"] == 19

    # ---- class 1: examine reply header ----
    body = struct.pack("<I", 7) + b"\x01" + exo("Stone")
    assert parse_examine_reply(frame(0x04, body)) is not None
    # Client direction byte refused.
    assert parse_examine_reply(
        frame(0x04, body, direction=b"p")) is None
    assert parse_examine_reply(
        frame(0x04, body, direction=b"X")) is None
    # Header length field must match the payload.
    assert parse_examine_reply(
        frame(0x04, body, declared=0)) is None
    assert parse_examine_reply(
        frame(0x04, body, declared=6 + len(body) + 1)) is None
    # Body shorter than the target oid refused, not a
    # witness-shaped dict without target_oid.
    assert parse_examine_reply(frame(0x04, b"\x01\x02")) is None
    assert parse_examine_reply(frame(0x04, b"")) is None
    # Panel refusal is explicit for panel kinds.
    r = parse_examine_reply(frame(0x03, struct.pack("<I", 7)
                                  + exo("only desc")))
    assert r is not None and r["panel"] is None, r
    assert r["panel_refused"], r
    r = parse_examine_reply(frame(0x02, struct.pack("<I", 7)))
    assert r is not None and r["panel"] is None, r
    assert r["panel_refused"], r
    # Non-panel kinds carry no panel key at all.
    r = parse_examine_reply(frame(0x04, body))
    assert "panel" not in r and "panel_refused" not in r, r
    # Scan results are marked heuristic; raw hex is capped.
    assert r["strings_heuristic"] is True, r
    big = frame(0x04, struct.pack("<I", 7) + b"\x01"
                + exo("Stone") + b"\x00" * 5000)
    r = parse_examine_reply(big)
    assert r["raw_truncated"] is True, r.keys()
    assert r["raw_len"] == len(big) - 7, r
    assert len(r["raw"]) <= 2048, len(r["raw"])

    # ---- class 2: scan cap / offset / empty strings ----
    # A description over the old 512 cap is visible to the
    # scan (unified with the 4096 panel cap).
    long_desc = "x" * 600
    r = parse_examine_reply(frame(
        0x02, struct.pack("<I", 7) + exo("Amulet")
        + exo(long_desc) + b"\x00"))
    assert long_desc in [t for _o, t in r["strings"]], r
    assert long_desc in [s["text"]
                         for s in r["panel"]["strings"]], r
    # The target oid bytes cannot mint the first string:
    # oid 0x00000004 followed by "abcd" is not a string at 0.
    r = parse_examine_reply(frame(
        0x02, struct.pack("<I", 4) + b"abcd" + exo("Real")
        + b"\x00"))
    assert (0, "abcd") not in r["strings"], r
    assert all(o >= 4 for o, _t in r["strings"]), r
    # Empty strings are omitted from the heuristic scan by
    # explicit decision; the creature panel still carries
    # an empty name field faithfully.
    panel = parse_examine_creature_panel(
        creature_body(first="", last=""))
    assert panel["first_name"] == "" and panel["name"] == ""

    # ---- class 3: creature panel ----
    panel = parse_examine_creature_panel(creature_body())
    assert panel["marker"] == 0xFFFE, panel
    assert panel["portrait"] == "po_test_1", panel
    assert panel["tail_fields"]["f32"] == 1.0, panel
    assert panel["trailing"] == 0x86, panel
    # Roster-form marker 0xFFFF is the other known value.
    assert parse_examine_creature_panel(
        creature_body(marker=0xFFFF)) is not None
    assert parse_examine_creature_panel(
        creature_body(marker=0x1234)) is None
    # Portrait resref charset + post-NUL garbage refused.
    for bad_portrait in (b"PO_UPPER", b"has space",
                         b"bad-dash", b"ctrl\x01x",
                         b"ok\x00garbage"):
        assert parse_examine_creature_panel(
            creature_body(portrait=bad_portrait)) is None, \
            bad_portrait
    # Short tail is flagged, not silent success.
    short = creature_body(tail=b"\x01\x02\x03")[:-1]
    panel = parse_examine_creature_panel(short)
    assert panel is not None and panel["tail_incomplete"], panel
    assert "tail_fields" not in panel, panel
    # Non-finite tail f32 refused.
    for f32 in (float("nan"), float("inf"), float("-inf")):
        tail = struct.pack("<BBfHHH", 1, 1, f32, 2, 44, 43)
        assert parse_examine_creature_panel(
            creature_body(tail=tail)) is None, f32
    # Leftover beyond one trailing byte: capped hex.
    panel = parse_examine_creature_panel(
        creature_body()[:-1] + b"\xaa" * 500)
    assert panel["extra_truncated"] is True, panel.keys()
    assert panel["extra_len"] == 500, panel
    assert len(panel["extra_hex"]) <= 128, panel
    # Control bytes in a panel string refuse the panel.
    assert parse_examine_creature_panel(
        creature_body(desc=b"bad\x01desc")) is None

    # ---- class 4: item panel ----
    assert parse_examine_item_panel(struct.pack("<I", 7)) \
        is None
    assert parse_examine_item_panel(
        struct.pack("<I", 7) + b"\x00" * 20) is None
    panel = parse_examine_item_panel(
        struct.pack("<I", 7) + exo("Amulet") + b"\x00")
    assert panel["strings"][0]["text"] == "Amulet", panel
    assert panel["strings_heuristic"] is True, panel
    assert panel["identified_state"] == "undecoded", panel

    # ---- class 5: feedback per-id shapes ----
    f = parse_feedback_message(bytes.fromhex("130061"))
    assert f["id"] == 19 and f["name"] == \
        "REST_FINISHED_REST", f
    # Empty ids refuse a non-empty rest: a malformed 19 must
    # not read as rest completion.
    for fid in (15, 18, 19, 121):
        assert parse_feedback_message(
            struct.pack("<H", fid) + b"garbage\x61") is None, fid
        assert parse_feedback_message(
            struct.pack("<H", fid) + b"\x61") is not None, fid
    # 94: unsigned oid, exact consumption, empty text ok.
    f = parse_feedback_message(bytes.fromhex(
        "5e00fdffffff16000000"
        "596f75206861766520626567756e20746f2072657374" "92"))
    assert f["object_id"] == 0xFFFFFFFD, f
    assert f["text"] == "You have begun to rest", f
    assert parse_feedback_message(
        struct.pack("<H", 94) + struct.pack("<I", 3)
        + exo("hi") + b"junk\x61") is None
    assert parse_feedback_message(
        struct.pack("<H", 94) + struct.pack("<I", 3)
        + struct.pack("<I", 99) + b"hi\x61") is None
    f = parse_feedback_message(
        struct.pack("<H", 94) + struct.pack("<I", 3)
        + exo("") + b"\x61")
    assert f["text"] == "", f
    # 204: exact string consumption, empty text consistent.
    f = parse_feedback_message(
        struct.pack("<H", 204) + exo("hello") + b"\x71")
    assert f["text"] == "hello", f
    f = parse_feedback_message(
        struct.pack("<H", 204) + exo("") + b"\x71")
    assert f["text"] == "", f
    assert parse_feedback_message(
        struct.pack("<H", 204) + exo("hello") + b"junk\x71") \
        is None
    # Lossy decode is flagged, readable core kept (204
    # colour-tag fixture shape).
    f = parse_feedback_message(bytes.fromhex(
        "cc00370000003c63b46a9f3e52756e6e696e67206d6f646966696564"
        "207072635f6f6e656e74657220776974682050572043442063686563"
        "6b3c2f633e71"))
    assert "Running modified" in f["text"], f
    assert f["text_lossy"] is True, f
    # Unknown / non-string ids mint no text from a
    # string-shaped payload; payload stays as capped hex.
    for fid in (22, 57, 150, 999):
        f = parse_feedback_message(
            struct.pack("<H", fid) + exo("minted") + b"\x61")
        assert f is not None and f["id"] == fid, f
        assert "text" not in f, f
        assert f["shape"] == "unknown", f
    # Raw hex capped on a huge unknown body.
    f = parse_feedback_message(
        struct.pack("<H", 999) + b"\x00" * 5000 + b"\x61")
    assert f["raw_truncated"] is True and f["raw_len"] == 5003
    assert len(f["raw"]) <= 2048

    # ---- class 6: client area ----
    a = parse_client_area(area_body())
    assert a["resref"] == "dmfi_start_area", a
    assert a["name"] == "Hall" and a["name_state"] == \
        "present", a
    for bad_resref in (b"UPPER", b"has space", b"bad-dash",
                       b"ok\x00garbage", b""):
        assert parse_client_area(
            area_body(resref=bad_resref)) is None, bad_resref
    for pos in ((float("nan"), 0.0, 0.0),
                (0.0, float("inf"), 0.0),
                (0.0, 0.0, float("-inf"))):
        assert parse_client_area(
            area_body(pos=pos)) is None, pos
    assert parse_client_area(
        area_body(facing=float("nan"))) is None
    # Absent name (exactly 40 bytes) vs refused name.
    a = parse_client_area(area_body(name=None))
    assert a["name"] is None and a["name_state"] == \
        "absent", a
    a = parse_client_area(area_body(name=None) + b"\x05\x00")
    assert a["name"] is None and a["name_state"] == \
        "refused", a
    overrun = bytearray(area_body())
    overrun[40:44] = struct.pack("<I", 9999)
    a = parse_client_area(bytes(overrun))
    assert a["resref"] == "dmfi_start_area", a
    assert a["name"] is None and a["name_state"] == \
        "refused", a
    # Empty name is present-and-empty, distinct from absent.
    a = parse_client_area(area_body(name=""))
    assert a["name"] == "" and a["name_state"] == "present", a
    # Trailing bytes after the name are flagged, not eaten.
    a = parse_client_area(area_body(tail=b"\x61\x62"))
    assert a["name"] == "Hall" and a["trailing_len"] == 2, a
    # Control characters refuse the name, not the resref.
    a = parse_client_area(area_body(name=b"bad\x01name"))
    assert a["name"] is None and a["name_state"] == \
        "refused", a
    assert a["resref"] == "dmfi_start_area", a

    # ---- class 7: cutscene fade ----
    c = parse_cutscene_fade_from_black(
        bytes.fromhex("0ad7233c61"))
    assert abs(c["speed"] - 0.01) < 1e-6, c
    assert c["bit_region"] == 0x61, c
    assert parse_cutscene_fade_from_black(
        bytes.fromhex("0ad7233c61") + b"junk") is None
    for speed in (float("nan"), float("inf"), -1.0, 1e30):
        assert parse_cutscene_fade_from_black(
            struct.pack("<f", speed) + b"\x61") is None, speed
    assert parse_cutscene_fade_from_black(
        struct.pack("<f", 0.0) + b"\x61") is not None

    print("test_examine_feedback_333_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
