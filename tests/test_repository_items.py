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

Also pins the 2026-12-10 tag-scan leg: inventory
(GRA), container (GCA) and equipped-slot (GIA)
records decode with the store (GMA) layout, records
bundled after a PlayerUpdate in the same (5, 1)
surface, and the session keeps contents per tag
with delete/move ops applied. Synthetic records
follow the writer layouts desk-read from the spike
binary (WriteGameObjUpdate_MajorGUIPanels_Inventory
@0x5a7410, WriteRepositoryUpdate @0x5a5560).

Audit-fix #542: counted check() verdict (identical
plain and python3 -O), full ordered fixture golden,
exact walk/snapshot/tag-scan pins, truncation and
malformed matrix, slot_mask and name variants, move
plus delete-semantics legs, framing negatives.
Residuals are pinned as-is, not endorsed: trailing
garbage after a valid record is ignored, a 100-char
heuristic name is accepted, duplicate add overwrites
in session, and a GID slot delete does not remove
the equipped item (counted as a conflict instead).

Run: python3 tests/test_repository_items.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_object_update, parse_repository_items)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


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


def item(tag, op, oid, grid=None, base=None, slot=None,
         name=None, **extra):
    d = {"tag": tag, "op": op, "object_id": oid,
         "wire_oid": (oid | 0x80000000) if oid else None,
         "grid": grid, "base_item": base,
         "slot_mask": slot, "name": name,
         "signature_scan": True}
    if name is not None:
        d["name_heuristic"] = True
    d.update(extra)
    return d


# Full ordered golden: (oid, grid, base_item, name).
GOLDEN_ROWS = [
    (8513, [0, 0], 17, None),
    (8512, [2, 0], 17, "Dwarven War Helm"),
    (8535, [4, 0], 17, None),
    (8534, [6, 0], 17, None),
    (8533, [8, 0], 17, None),
    (8532, [0, 2], 17, None),
    (8531, [2, 2], 17, None),
    (8521, [4, 2], 14, None),
    (8520, [6, 2], 14, None),
    (8519, [8, 2], 14, None),
    (8508, [0, 4], 14, None),
    (8526, [2, 4], 56, "Large Shield"),
    (8525, [4, 4], 56, "Large Shield"),
    (8524, [6, 4], 56, "Large Shield"),
    (8523, [8, 4], 56, "Large Shield"),
    (8522, [0, 6], 56, None),
    (8507, [2, 7], 56, None),
    (8506, [4, 7], 56, None),
    (8484, [6, 7], 56, None),
    (8511, [8, 7], 16, "Adventurer's Garb"),
]
GOLDEN = [item("M", "A", oid, grid, base, name=name)
          for oid, grid, base, name in GOLDEN_ROWS]


def add(tag, x, y, oid, base, name=b""):
    return (b"G" + tag + b"A" + bytes([x, y])
            + (oid | 0x80000000).to_bytes(4, "little")
            + bytes([base]) + b"\x00\x00" + name
            + b"\x00" * 8)


INV = add(b"R", 1, 2, 9001, 17, b"Inventory Helm")
CHEST = add(b"C", 0, 0, 9002, 49, b"Chest Potion")
SLOT = (b"GIA" + (1 << 0).to_bytes(4, "little")
        + (9003 | 0x80000000).to_bytes(4, "little")
        + b"\x00" * 8)
INV_ITEM = item("R", "A", 9001, [1, 2], 17,
                name="Inventory Helm")
CHEST_ITEM = item("C", "A", 9002, [0, 0], 49,
                  name="Chest Potion")
SLOT_ITEM = item("I", "A", 9003, slot=1)


def session_tags(payloads):
    s = PlayerSession()
    for p in payloads:
        s._handle_data_payload(msg(p))
    snap = s.perception_snapshot()
    return snap["stream"]


def tag_items(stream, tag):
    return stream["repository_items_by_tag"][tag]["items"]


def main():
    # 1. Live fixture: exact ordered golden, key sets.
    check(len(STORE_TAIL) == 1366, len(STORE_TAIL))
    items = parse_repository_items(STORE_TAIL)
    check(items == GOLDEN, items)
    check([it["object_id"] for it in items]
          == [r[0] for r in GOLDEN_ROWS], items)
    for it, row in zip(items, GOLDEN):
        check(sorted(it) == sorted(row), it)
        check(it["wire_oid"] == row["object_id"] | 0x80000000,
              it)

    # 2. Walk: exact record shape; store-only leg has no
    # after_player_update key at all.
    recs = parse_object_update(msg(STORE_TAIL))
    check(len(recs) == 1, recs)
    check(sorted(recs[0]) == ["items", "kind", "record_type",
                              "strings", "tail_hex",
                              "tail_len"], recs)
    check("after_player_update" not in recs[0], recs)
    check(recs[0]["kind"] == "repository_items", recs)
    check(recs[0]["record_type"] == 0x47, recs)
    check(recs[0]["tail_len"] == 1366, recs)
    check(recs[0]["tail_hex"] == STORE_TAIL.hex(), recs)
    check(recs[0]["strings"] == [
        {"offset": 98, "text": "Dwarven War Helm",
         "heuristic": True},
        {"offset": 684, "text": "Large Shield",
         "heuristic": True},
        {"offset": 750, "text": "Large Shield",
         "heuristic": True},
        {"offset": 816, "text": "Large Shield",
         "heuristic": True},
        {"offset": 882, "text": "Large Shield",
         "heuristic": True},
        {"offset": 1322, "text": "Adventurer's Garb",
         "heuristic": True}], recs[0]["strings"])
    check(recs[0]["items"] == GOLDEN, recs)

    # 3. Session snapshot: exact repo/by-tag contents,
    # metadata keys, no unparsed census, no conflicts,
    # and snapshot mutation does not leak back.
    s = PlayerSession()
    s._handle_data_payload(msg(STORE_TAIL))
    snap = s.perception_snapshot()
    stream = snap["stream"]
    repo = stream["repository_items"]
    check(sorted(repo) == ["age_s", "items", "stale_area"],
          repo)
    check(repo["items"] == GOLDEN, repo)
    check(repo["stale_area"] is False, repo)
    check(isinstance(repo["age_s"], float)
          and 0.0 <= repo["age_s"] < 5.0, repo)
    check(sorted(stream["repository_items_by_tag"]) == ["M"],
          stream)
    mslot = stream["repository_items_by_tag"]["M"]
    check(sorted(mslot) == ["age_s", "items", "stale_area"],
          mslot)
    check(mslot["items"] == GOLDEN, mslot)
    check(mslot["stale_area"] is False, mslot)
    check(stream["unparsed_tails_5_1"] == {}, stream)
    check(stream["repository_conflicts"] == 0, stream)
    repo["items"][0]["name"] = "MUTATED"
    mslot["items"][0]["grid"] = [9, 9]
    snap2 = s.perception_snapshot()["stream"]
    check(snap2["repository_items"]["items"] == GOLDEN, snap2)
    check(tag_items(snap2, "M") == GOLDEN, snap2)

    # 4. Negative / malformed matrix: exact None.
    for label, raw in [
            ("empty", b""), ("none", None), ("str", "GRA"),
            ("int", 123),
            ("zero_tail", b"\x47" + b"\x00" * 50),
            ("gmp_no_gma", b"GMP\x04\x00GMA" + b"\x00" * 20),
            ("insane_oid", b"GRA\x01\x02"
             + (9001).to_bytes(4, "little") + b"\x11"
             + b"\x00" * 8),
            ("grid_x_33", add(b"R", 33, 0, 9001, 17, b"Xyzz")),
            ("grid_y_33", add(b"R", 0, 33, 9001, 17, b"Xyzz")),
            ("oid_zero", b"GRA\x01\x02"
             + (0x80000000).to_bytes(4, "little") + b"\x11"
             + b"\x00" * 8),
            ("oid_pc_range", b"GRA\x01\x02"
             + (0xFF000000).to_bytes(4, "little") + b"\x11"
             + b"\x00" * 8)]:
        check(parse_repository_items(raw) is None, label)
    # Boundaries that DO parse, pinned exactly.
    check(parse_repository_items(
        add(b"R", 32, 32, 9001, 17, b"Xyzz"))
        == [item("R", "A", 9001, [32, 32], 17, name="Xyzz")],
        "grid 32")
    check(parse_repository_items(add(b"R", 0, 0, 9001, 0))
          == [item("R", "A", 9001, [0, 0], 0)], "base 0")
    check(parse_repository_items(add(b"R", 0, 0, 9001, 255))
          == [item("R", "A", 9001, [0, 0], 255)], "base 255")
    check(parse_repository_items(bytearray(INV)) == [INV_ITEM],
          "bytearray")
    # Residual, pinned not endorsed: trailing garbage
    # after a valid record is silently ignored.
    check(parse_repository_items(INV + b"\xff\xfe\xfd")
          == [INV_ITEM], "trailing garbage residual")
    # Duplicate oid in one decode is flagged, ordered.
    dup = parse_repository_items(INV + INV)
    check(dup == [dict(INV_ITEM, duplicate_oid=True),
                  dict(INV_ITEM, duplicate_oid=True)], dup)
    # Add+delete in one decode: conflicting_ops flagged.
    delete = b"GRD" + (9001 | 0x80000000).to_bytes(4, "little")
    conf = parse_repository_items(INV + delete)
    check(conf == [dict(INV_ITEM, duplicate_oid=True,
                        conflicting_ops=True),
                   item("R", "D", 9001, duplicate_oid=True,
                        conflicting_ops=True)], conf)

    # Truncation sweep on a synthetic add.
    trunc_marker = item("R", "A", None, truncated=True)
    trunc_marker["wire_oid"] = None
    for n in range(0, 3):
        check(parse_repository_items(INV[:n]) is None, n)
    for n in range(3, 10):
        check(parse_repository_items(INV[:n])
              == [trunc_marker], n)
    for n, name in [(10, None), (15, None), (16, "Inve"),
                    (21, "Inventory"), (len(INV),
                                          "Inventory Helm")]:
        check(parse_repository_items(INV[:n])
              == [item("R", "A", 9001, [1, 2], 17, name=name)],
              (n, name))
    # Truncation points on the live fixture.
    for n in (0, 1, 2, 3, 5):
        check(parse_repository_items(STORE_TAIL[:n]) is None, n)
    got = parse_repository_items(STORE_TAIL[:10])
    check(got == [dict(item("M", "A", None, truncated=True),
                       wire_oid=None)], got)
    check(parse_repository_items(STORE_TAIL[:50]) == GOLDEN[:1],
          "store trunc 50")
    got = parse_repository_items(STORE_TAIL[:500])
    check(len(got) == 9 and got[:8] == GOLDEN[:8]
          and got[8]["truncated"] is True
          and got[8]["object_id"] is None, got)
    # Residual: losing the final byte is invisible.
    check(parse_repository_items(STORE_TAIL[:1365]) == GOLDEN,
          "store trunc 1365 residual")

    # 5. Tag scan after PlayerUpdate: ordered exact items
    # (no by-tag dict collapse), exact record metadata.
    player_update = (b"\x49"
                     + (0x7FFFFFF0).to_bytes(4, "little")
                     + b"\x00" * 12)
    bundled = player_update + b"GRP\x00" + INV + CHEST + SLOT
    recs = parse_object_update(msg(bundled))
    check([r["kind"] for r in recs]
          == ["player_update", "repository_items"], recs)
    pu = recs[0]
    check(sorted(pu) == ["body_len", "bundled_hex", "kind",
                         "mask", "object_id", "rest_hex",
                         "rest_len", "wire_oid"], pu)
    check(pu["object_id"] == 0x7FFFFFF0
          and pu["wire_oid"] == 0x7FFFFFF0, pu)
    check(pu["mask"] == 0 and pu["body_len"] is None
          and pu["bundled_hex"] is None, pu)
    check(pu["rest_len"] == 101, pu)
    check(pu["rest_hex"] == bundled[5:].hex(), pu)
    rrec = recs[1]
    check(sorted(rrec) == ["after_player_update", "items",
                           "kind", "record_type",
                           "scan_unbound", "strings",
                           "tail_hex", "tail_len"], rrec)
    check(rrec["after_player_update"] is True, rrec)
    check(rrec["scan_unbound"] is True, rrec)
    check(rrec["record_type"] == 0x47
          and rrec["tail_len"] == 101
          and rrec["tail_hex"] == bundled[5:].hex()
          and rrec["strings"] == [], rrec)
    check(rrec["items"] == [INV_ITEM, CHEST_ITEM, SLOT_ITEM],
          rrec)
    # Duplicate-tag records stay ordered and visible.
    inv2 = add(b"R", 3, 4, 9004, 18, b"Second Helm")
    check(parse_repository_items(INV + inv2)
          == [INV_ITEM,
              item("R", "A", 9004, [3, 4], 18,
                   name="Second Helm")], "dup tag ordered")
    # slot_mask matrix: 0 / multi-bit / too-high refused,
    # highest single bit accepted exactly.
    def slot_rec(mask):
        return (b"GIA" + mask.to_bytes(4, "little")
                + (9003 | 0x80000000).to_bytes(4, "little")
                + b"\x00" * 8)
    for mask in (0, 3, 1 << 18, 0xFFFFFFFF):
        check(parse_repository_items(slot_rec(mask)) is None,
              mask)
    check(parse_repository_items(slot_rec(1 << 17))
          == [item("I", "A", 9003, slot=1 << 17)], "slot high")
    # Name variants.
    for label, raw_name, want in [
            ("nonutf8", b"\xff\xfe\x80\x81", None),
            ("short", b"Ab", None),
            ("empty", b"", None),
            ("long_residual", b"A" * 100, "A" * 100)]:
        check(parse_repository_items(
            add(b"R", 1, 2, 9001, 17, raw_name))
            == [item("R", "A", 9001, [1, 2], 17, name=want)],
            label)

    # 6. Session ops: move actually sent, exact
    # before/after per tag, store tag survives exactly.
    move = (b"GRM" + bytes([5, 6])
            + (9001 | 0x80000000).to_bytes(4, "little"))
    check(parse_repository_items(move)
          == [item("R", "M", 9001, [5, 6])], "move parse")
    stream = session_tags([STORE_TAIL,
                           player_update + INV + CHEST])
    check(tag_items(stream, "R") == [INV_ITEM], stream)
    check(tag_items(stream, "C") == [CHEST_ITEM], stream)
    check(tag_items(stream, "M") == GOLDEN, stream)
    stream = session_tags([STORE_TAIL, INV + CHEST, move])
    check(tag_items(stream, "R")
          == [dict(INV_ITEM, grid=[5, 6])], stream)
    check(tag_items(stream, "C") == [CHEST_ITEM], stream)
    check(tag_items(stream, "M") == GOLDEN, stream)
    check(stream["repository_conflicts"] == 0, stream)
    # Delete, then exact per-tag contents.
    stream = session_tags([STORE_TAIL, INV + CHEST, delete])
    check(tag_items(stream, "R") == [], stream)
    check(tag_items(stream, "C") == [CHEST_ITEM], stream)
    check(tag_items(stream, "M") == GOLDEN, stream)
    # Unknown-oid delete: unchanged, conflict counted.
    del_unknown = (b"GRD"
                   + (9999 | 0x80000000).to_bytes(4, "little"))
    stream = session_tags([INV, del_unknown])
    check(tag_items(stream, "R") == [INV_ITEM], stream)
    check(stream["repository_conflicts"] == 1, stream)
    # Wrong-tag delete: unchanged, conflict counted.
    del_wrong = (b"GCD"
                 + (9001 | 0x80000000).to_bytes(4, "little"))
    stream = session_tags([INV, CHEST, del_wrong])
    check(tag_items(stream, "R") == [INV_ITEM], stream)
    check(tag_items(stream, "C") == [CHEST_ITEM], stream)
    check(stream["repository_conflicts"] == 1, stream)
    # Re-add after delete lands with the new fields.
    stream = session_tags(
        [INV, delete, add(b"R", 3, 4, 9001, 18, b"Back Again")])
    check(tag_items(stream, "R")
          == [item("R", "A", 9001, [3, 4], 18,
                   name="Back Again")], stream)
    check(stream["repository_conflicts"] == 0, stream)
    # Residual: duplicate add overwrites silently.
    stream = session_tags(
        [INV, add(b"R", 9, 9, 9001, 18, b"Second Helm")])
    check(tag_items(stream, "R")
          == [item("R", "A", 9001, [9, 9], 18,
                   name="Second Helm")], stream)
    check(stream["repository_conflicts"] == 0, stream)
    # Container delete; unknown move counted, unchanged.
    stream = session_tags(
        [INV, CHEST,
         b"GCD" + (9002 | 0x80000000).to_bytes(4, "little")])
    check(tag_items(stream, "C") == [], stream)
    check(tag_items(stream, "R") == [INV_ITEM], stream)
    move_unknown = (b"GRM" + bytes([5, 6])
                    + (9999 | 0x80000000).to_bytes(4, "little"))
    stream = session_tags([INV, move_unknown])
    check(tag_items(stream, "R") == [INV_ITEM], stream)
    check(stream["repository_conflicts"] == 1, stream)
    # Residual: GID slot delete parses (mask, no oid) but
    # does not remove the equipped item; conflict counted.
    slot_delete = b"GID" + (1).to_bytes(4, "little")
    check(parse_repository_items(slot_delete)
          == [item("I", "D", None, slot=1)], "slot del parse")
    stream = session_tags([SLOT, slot_delete])
    check(tag_items(stream, "I") == [SLOT_ITEM], stream)
    check(stream["repository_conflicts"] == 1, stream)
    # Update op parses exactly; session counts it conflict.
    update = (b"GRU" + (9001 | 0x80000000).to_bytes(4, "little")
              + b"\x00" * 8)
    check(parse_repository_items(update)
          == [item("R", "U", 9001)], "update parse")
    stream = session_tags([INV, update])
    check(tag_items(stream, "R") == [INV_ITEM], stream)
    check(stream["repository_conflicts"] == 1, stream)
    # Op ordering in one payload applies in wire order.
    stream = session_tags([INV + delete])
    check(tag_items(stream, "R") == [], stream)
    stream = session_tags([delete + INV])
    check(tag_items(stream, "R")
          == [dict(INV_ITEM, duplicate_oid=True,
                   conflicting_ops=True)], stream)

    # 7. Framing negatives: exact None / empty.
    good = msg(INV)
    check(parse_object_update(good)[0]["items"] == [INV_ITEM],
          "frame good")
    for label, payload in [
            ("wrong_dir", b"\x51" + good[1:]),
            ("wrong_major", good[:1] + b"\x06" + good[2:]),
            ("wrong_minor", good[:2] + b"\x02" + good[3:]),
            ("truncated", good[:-3]),
            ("extra_byte", good + b"\x00"),
            ("bad_length", good[:3]
             + (999).to_bytes(4, "little") + good[7:]),
            ("none", None), ("str", "x")]:
        check(parse_object_update(payload) is None, label)
    check(parse_object_update(msg(b"")) == [], "empty body")

    print("test_repository_items: PASS (%d checks)" % CHECKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
