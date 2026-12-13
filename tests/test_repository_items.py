#!/usr/bin/env python3
"""Repository GMA item decode test: the fixture is the
live 2026-12-10 store-open (5, 1) tail (type 0x47,
1366 bytes, Fixture Store on pack fd4068a8), captured
whole by the PR #49 capture build. Ground truth: the
buy fired from the hand-decoded oid 8512 (grid 2,0)
was witnessed twice in server text ("Glimmer
Beausoleil has bought Dwarven War Helm from Fixture
Store"), and the hand decode listed 20 items with oids
8484, 8506-8508, 8511-8513, 8519-8526, 8531-8535.

Run: python3 tests/test_repository_items.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_object_update, parse_repository_items)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

STORE_TAIL = bytes.fromhex(
    "474d500400474d410000412100801100000021002d2d170e2323000000000000"
    "0000fc760001030000000100000000000000000000000000ff00000000000000"
    "00474d4102004021008011000000170000000000230000000000000000001000"
    "00004477617276656e205761722048656c6d0300000001000000000000000000"
    "00000000ff0000000000000000474d410400572100801100000009000107130f"
    "0008000000000000000031320000110000000100000000000000000000000000"
    "ff0000000000000000474d410600562100801100000005000107171700080000"
    "00000000000032320000110000000100000000000000000000000000ff000000"
    "0000000000474d41080055210080110000000b0001070b0b1b1b000000000000"
    "000033320000110000000100000000000000000000000000ff00000000000000"
    "00474d4100025421008011000000020001073232000800000000000000003032"
    "0000110000000100000000000000000000000000ff0000000000000000474d41"
    "02025321008011000000010015071310020200000000000000002f3200001100"
    "00000100000000000000000000000000ff0000000000000000474d4104024921"
    "00800e00000039000000000000000000b3000000090000000100000000000000"
    "000000000000ff0000000000000000474d410602482100800e0000000b000000"
    "000000000000b3000000090000000100000000000000000000000000ff000000"
    "0000000000474d410802472100800e0000000d000000000000000000b3000000"
    "090000000100000000000000000000000000ff0000000000000000474d410004"
    "3c2100800e0000000d000000000000000000b300000009000000010000000000"
    "0000000000000000ff0000000000000000474d4102044e210080380000008d00"
    "00000000000000000c0000004c6172676520536869656c641400000001000000"
    "00000000000000000000ff0000000000000000474d4104044d21008038000000"
    "750000000000000000000c0000004c6172676520536869656c64140000000100"
    "000000000000000000000000ff0000000000000000474d4106044c2100803800"
    "0000710000000000000000000c0000004c6172676520536869656c6414000000"
    "0100000000000000000000000000ff0000000000000000474d4108044b210080"
    "38000000670000000000000000000c0000004c6172676520536869656c641400"
    "00000100000000000000000000000000ff0000000000000000474d4100064a21"
    "008038000000460000000000000000000e060000140000000100000000000000"
    "000000000000ff0000000000000000474d4102073b210080380000006f000000"
    "0000000000000e060000140000000100000000000000000000000000ff000000"
    "0000000000474d4104073a210080380000004c0000000000000000000e060000"
    "140000000100000000000000000000000000ff0000000000000000474d410607"
    "24210080380000000b0000000000000000000e06000014000000010000000000"
    "0000000000000000ff0000000000000000474d4108073f210080100000000400"
    "04000400040004000400100032000b007d000400040004000400000000000100"
    "010000000f0e03030000ffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffff00000000"
    "00000000000011000000416476656e7475726572277320476172620100000001"
    "00000000000000000000000000ff0000000000000000")


def msg(body):
    total = 6 + len(body) + 1  # mlen excludes dir byte
    return (bytes([0x50, 0x05, 0x01])
            + total.to_bytes(4, "little") + body + b"\x00")


def main():
    assert len(STORE_TAIL) == 1366
    items = parse_repository_items(STORE_TAIL)
    assert items is not None and len(items) == 20, items
    assert sorted(it["object_id"] for it in items) == [
        8484, 8506, 8507, 8508, 8511, 8512, 8513,
        8519, 8520, 8521, 8522, 8523, 8524, 8525,
        8526, 8531, 8532, 8533, 8534, 8535], items
    helm = next(it for it in items
                if it["object_id"] == 8512)
    assert helm["grid"] == [2, 0], helm
    assert helm["base_item"] == 17, helm
    assert helm["name"] == "Dwarven War Helm", helm
    assert helm["wire_oid"] == 8512 | 0x80000000, helm
    garb = next(it for it in items
                if it["object_id"] == 8511)
    assert garb["grid"] == [8, 7], garb
    assert garb["name"] == "Adventurer's Garb", garb
    shields = [it for it in items
               if it["name"] == "Large Shield"]
    assert sorted(it["object_id"] for it in shields) == [
        8523, 8524, 8525, 8526], shields

    # Through the (5, 1) walk: a repository_items record,
    # raw tail retained, no unparsed_tail census entry.
    recs = parse_object_update(msg(STORE_TAIL))
    assert len(recs) == 1, recs
    assert recs[0]["kind"] == "repository_items", recs
    assert recs[0]["tail_hex"] == STORE_TAIL.hex(), recs
    assert len(recs[0]["items"]) == 20, recs

    # Session snapshot surfaces the items for the verbs.
    s = PlayerSession()
    s._handle_data_payload(msg(STORE_TAIL))
    snap = s.perception_snapshot()
    repo = snap["stream"]["repository_items"]
    assert repo is not None and len(repo["items"]) == 20, snap
    assert snap["stream"]["unparsed_tails_5_1"] == {}, snap

    # Non-repository tails stay unparsed; a GMP header
    # with no sane GMA record decodes to None, not items.
    assert parse_repository_items(b"\x47" + b"\x00" * 50) \
        is None
    assert parse_repository_items(
        b"GMP\x04\x00GMA" + b"\x00" * 20) is None

    print("test_repository_items: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
