#!/usr/bin/env python3
"""#336 object-stream parser slice residual tests.

Pins the hardening of protocol.py repository /
PlayerUpdate / bundled Add-Delete / parse_object_update
against the audit defect classes: signature-scan records
labelled as such, undefined tag 'm' and multi-bit slot
masks refused, duplicate/conflicting repository oids
flagged, truncated final repository record marked,
PlayerUpdate split refused on garbage remainder and
unknown 0x0100 item type, bundled Add subtype/oid/
position gates, bundled Delete sentinel/duplicate/
truncated-head handling, declared-length and identity
checks in parse_object_update, repository scan confined
to the pinned bundled remainder, record-after-bundled
surfaced as tail, unknown UpdateObject mask bits not
consuming optional groups, NaN scale position group
not ok, ff-group pinned tail, and consistent non-bytes
handling across the slice.

Run: python3 tests/test_object_stream_336_residual.py
"""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    _bundled_add_records, _bundled_delete_records,
    parse_object_update, parse_repository_items,
    playerupdate_body_len)


def msg(body):
    total = 6 + len(body) + 1
    return (bytes([0x50, 0x05, 0x01])
            + total.to_bytes(4, "little") + body + b"\x00")


def add(tag, x, y, oid, base=17, name=b""):
    return (b"G" + tag + b"A" + bytes([x, y])
            + (oid | 0x80000000).to_bytes(4, "little")
            + bytes([base]) + b"\x00\x00" + name
            + b"\x00" * 8)


def main():
    # --- repository slice ---
    # Undefined lowercase tag 'm' mints nothing.
    assert parse_repository_items(add(b"m", 1, 2, 9001)) is None
    # Signature-found records and heuristic names labelled.
    items = parse_repository_items(
        add(b"R", 1, 2, 9001, name=b"Inventory Helm"))
    assert items[0]["signature_scan"] is True, items
    assert items[0]["name_heuristic"] is True, items
    # Multi-bit slot mask refused (layout is 1 << slot).
    slot = (b"GIA" + (0b101).to_bytes(4, "little")
            + (9003 | 0x80000000).to_bytes(4, "little")
            + b"\x00" * 8)
    assert parse_repository_items(slot) is None
    # Duplicate adds of one oid flagged, not silent.
    items = parse_repository_items(
        add(b"R", 1, 2, 9001) + add(b"R", 3, 4, 9001))
    assert len(items) == 2, items
    assert all(it.get("duplicate_oid") for it in items), items
    # Add + delete of one oid in one decode flagged.
    delete = b"GRD" + (9001 | 0x80000000).to_bytes(4, "little")
    items = parse_repository_items(add(b"R", 1, 2, 9001) + delete)
    assert all(it.get("conflicting_ops") for it in items), items
    # Truncated final record marked, remainder not complete.
    items = parse_repository_items(
        add(b"R", 1, 2, 9001) + b"GRA\x01")
    assert items[-1].get("truncated") is True, items
    assert items[-1]["object_id"] is None, items
    # Non-bytes input: None, never TypeError/str-parse.
    assert parse_repository_items("GRA....") is None
    assert parse_repository_items(None) is None
    assert parse_repository_items([0x47, 0x52, 0x41]) is None

    # --- playerupdate_body_len ---
    # Zero mask with garbage remainder: no pinned split.
    assert playerupdate_body_len(b"\x00\x00\x01\x02\x03") is None
    # Zero mask alone / before a known record: pinned.
    assert playerupdate_body_len(b"\x00\x00") == 2
    assert playerupdate_body_len(b"\x00\x00\x47GRP") == 2
    # Mask 0x0100 with garbage remainder refused.
    assert playerupdate_body_len(
        bytes.fromhex("0001014424000000") + b"\x01\x02") is None
    # Unknown 0x0100 item type refused, not log-only eaten.
    assert playerupdate_body_len(
        bytes.fromhex("00010199") + bytes(8)) is None
    assert playerupdate_body_len("0001") is None
    assert playerupdate_body_len(None) is None

    # --- bundled Add ---
    def bundled_add(subtype, wire, x=37.0, y=33.6, extra=b""):
        return (bytes([0x41, subtype])
                + wire.to_bytes(4, "little")
                + struct.pack("<ff", x, y) + extra)
    # Only subtype 5 is pinned.
    assert _bundled_add_records(
        bundled_add(9, 0x80007C2C)) == []
    # Sentinel / invalid oids mint nothing.
    for wire in (0xFFFFFFFF, 0xFF000000, 0x80000000):
        assert _bundled_add_records(
            bundled_add(5, wire)) == [], hex(wire)
    # NaN / negative spawn position refuses the record.
    assert _bundled_add_records(
        bundled_add(5, 0x80007C2C, x=math.nan)) == []
    assert _bundled_add_records(
        bundled_add(5, 0x80007C2C, x=-5.0)) == []
    assert _bundled_add_records("4105") == []
    assert _bundled_add_records(None) == []

    # --- bundled Delete ---
    def bundled_delete(wire, subtype=5):
        return (bytes([0x44, subtype])
                + wire.to_bytes(4, "little"))
    assert _bundled_delete_records(
        bundled_delete(0xFFFFFFFF)) == []
    assert _bundled_delete_records(
        bundled_delete(0xFF000000)) == []
    recs = _bundled_delete_records(
        bundled_delete(0x80005554)
        + bundled_delete(0x80005554))
    assert len(recs) == 2, recs
    assert recs[1].get("duplicate_oid") is True, recs
    # Truncated trailing head marked as a tail, not vanished.
    recs = _bundled_delete_records(
        bundled_delete(0x80005554) + b"\x44\x05\x01")
    assert recs[0]["kind"] == "bundled_delete", recs
    assert recs[-1]["kind"] == "unparsed_tail", recs
    assert recs[-1].get("truncated_delete_head") is True, recs
    assert _bundled_delete_records(None) == []

    # --- parse_object_update framing / identity ---
    assert parse_object_update("P\x05\x01....") is None
    assert parse_object_update(None) is None
    good = msg(b"\x44\x05" + (0x80005554).to_bytes(4, "little"))
    assert parse_object_update(good)[0]["kind"] \
        == "bundled_delete"
    # Declared length mismatch refused both ways.
    bad = bytearray(good)
    bad[3:7] = (len(good) + 5).to_bytes(4, "little")
    assert parse_object_update(bytes(bad)) is None
    assert parse_object_update(good + b"\x00") is None
    # Area-object pair in the invalid oid range: no mint.
    pair = (0x7F000001).to_bytes(4, "little") \
        + (0x8000).to_bytes(2, "little")
    recs = parse_object_update(msg(pair))
    assert all(r["kind"] != "area_object" for r in recs), recs
    # PlayerUpdate sentinel subject: tail, no player_update.
    recs = parse_object_update(msg(
        b"\x49" + (0x80000000).to_bytes(4, "little")
        + b"\x00\x00"))
    assert all(r["kind"] != "player_update" for r in recs), recs
    # UpdateObject unpinned subtype / sentinel wire: tail.
    recs = parse_object_update(msg(
        b"\x55\x09" + (0x80005554).to_bytes(4, "little")
        + (0).to_bytes(4, "little")))
    assert all(r["kind"] != "update_object" for r in recs), recs
    recs = parse_object_update(msg(
        b"\x55\x05" + (0xFFFFFFFF).to_bytes(4, "little")
        + (0).to_bytes(4, "little")))
    assert all(r["kind"] != "update_object" for r in recs), recs

    # Repository scan confined to pinned bundled remainder:
    # a G-signature inside the PlayerUpdate body (0x2000
    # oid list carrying GRA-shaped bytes) mints no items.
    gra_oid = int.from_bytes(b"GRA\x01", "little")
    rest = (bytes.fromhex("0020")
            + (1).to_bytes(4, "little")
            + gra_oid.to_bytes(4, "little")
            + (0).to_bytes(4, "little"))
    recs = parse_object_update(msg(
        b"\x49" + (0xFFFFFFCF).to_bytes(4, "little") + rest))
    assert [r["kind"] for r in recs] == ["player_update"], recs

    # Record after the bundled Delete run surfaces as tail.
    rest = (bytes.fromhex("0020")
            + (0).to_bytes(4, "little")
            + (0).to_bytes(4, "little")
            + bundled_delete(0x80005554)
            + b"\x55\x05" + (0xFFFFFFDB).to_bytes(4, "little")
            + (0).to_bytes(4, "little"))
    recs = parse_object_update(msg(
        b"\x49" + (0xFFFFFFCF).to_bytes(4, "little") + rest))
    kinds = [r["kind"] for r in recs]
    assert kinds == ["player_update", "bundled_delete",
                     "unparsed_tail"], recs

    # Unknown UpdateObject mask bit: optional groups not
    # consumed from its payload; remainder tails.
    body = (b"\x55\x05" + (0xFFFFFFDB).to_bytes(4, "little")
            + (0x47 | 0x80).to_bytes(4, "little")
            + struct.pack("<HH", 5000, 3700)
            + b"\x00\x00\x00" + struct.pack("<f", 1.0)
            + b"\xff\xff\x01\x00\x00\x01")
    recs = parse_object_update(msg(body))
    assert recs[0]["kind"] == "update_object", recs
    assert recs[0].get("unknown_mask_bits") == 0x80, recs
    assert recs[0]["ff_group_hex"] is None, recs
    assert recs[-1]["kind"] == "unparsed_tail", recs

    # NaN scale position group: not ok, flagged + tail.
    body = (b"\x55\x05" + (0xFFFFFFDB).to_bytes(4, "little")
            + (0x07).to_bytes(4, "little")
            + struct.pack("<HH", 5000, 3700)
            + b"\x00\x00\x00" + struct.pack("<f", math.nan))
    recs = parse_object_update(msg(body))
    assert recs[0]["position"] is None, recs
    assert recs[0].get("position_group_invalid") is True, recs

    # ff group without its pinned tail is not consumed.
    body = (b"\x55\x05" + (0xFFFFFFDB).to_bytes(4, "little")
            + (0x40).to_bytes(4, "little")
            + b"\xff\xff\x09\x09\x09\x09")
    recs = parse_object_update(msg(body))
    assert recs[0]["ff_group_hex"] is None, recs
    assert recs[-1]["kind"] == "unparsed_tail", recs

    # Tail strings labelled heuristic.
    recs = parse_object_update(msg(b"\x99SomeItemName\x00"))
    assert recs[0]["kind"] == "unparsed_tail", recs
    assert recs[0]["strings"][0].get("heuristic") is True, recs

    print("test_object_stream_336_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
