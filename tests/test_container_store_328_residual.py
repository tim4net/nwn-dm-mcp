#!/usr/bin/env python3
"""#328 residual: container/store/barter/inventory slice.

Run: python3 tests/test_container_store_328_residual.py
"""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    OBJECT_INVALID, build_barter_add_item, build_barter_move_item,
    build_barter_remove_item, build_barter_start,
    build_gui_container_open, build_gui_container_page,
    build_gui_inventory_open, build_input_use_item,
    build_inventory_drop, build_inventory_equip,
    build_inventory_itemuse, build_inventory_learn_scroll,
    build_inventory_pickup, build_inventory_repository_move,
    build_inventory_toggle, build_inventory_unequip,
    build_store_buy, build_store_identify, build_store_sell,
    fragment_byte, parse_barter_reply,
    parse_inventory_equip_reply, parse_oid_flag_reply,
    parse_store_confirm, parse_store_open)

ITEM = 0x52E9
OTHER = 0x1234


def refuses(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except ValueError:
        return
    except Exception as exc:  # bare TypeError/OverflowError = defect
        raise AssertionError(
            f"{fn.__name__}{args!r} raised {type(exc).__name__}, "
            "not ValueError")
    raise AssertionError(f"{fn.__name__}{args!r} did not refuse")


def main():
    # 1. Barter grid is 3x10, not BYTE-bounded.
    for builder in (build_barter_add_item,
                    build_barter_remove_item,
                    build_barter_move_item):
        assert builder(ITEM, 2, 9)
        refuses(builder, ITEM, 3, 0)
        refuses(builder, ITEM, 0, 10)
        refuses(builder, ITEM, 200, 200)
        refuses(builder, ITEM, True, 0)

    # 2. Reply parsers: exact length + fragment bitpos.
    good = struct.pack("<I", ITEM) + bytes([0x90])
    assert parse_oid_flag_reply(good)["flag"] is True
    assert parse_oid_flag_reply(good + b"\x00") is None
    assert parse_oid_flag_reply(
        struct.pack("<I", ITEM) + b"\x00") is None
    assert parse_oid_flag_reply(
        struct.pack("<I", ITEM) + b"\xff") is None
    # stale padding low bits still parse (dialog-entry shape)
    assert parse_oid_flag_reply(
        struct.pack("<I", ITEM) + bytes([0x83]))["flag"] is False
    assert parse_barter_reply(
        2, struct.pack("<II", ITEM, OTHER) + b"\x00") is None
    assert parse_barter_reply(4, bytes([0x90, 0x00])) is None
    assert parse_barter_reply(4, bytes([0x00])) is None
    assert parse_barter_reply(
        8, bytes([fragment_byte([True, False])]))["flags"] == \
        [True, False]
    assert parse_barter_reply(8, bytes([0x90])) is None
    assert parse_barter_reply(10, bytes([0xFF])) is None
    assert parse_barter_reply(
        11, bytes([5, 1]) + struct.pack("<I", OTHER)
        + b"\x00") is None
    assert parse_store_confirm(
        struct.pack("<Ii", ITEM, 5) + b"\x00") is None
    equip = struct.pack("<II", ITEM, 4) + bytes([0x90])
    assert parse_inventory_equip_reply(equip)["slot"] == 4
    assert parse_inventory_equip_reply(equip + b"\x00") is None
    assert parse_inventory_equip_reply(
        struct.pack("<II", ITEM, 4) + b"\x10") is None

    # 3. Store open: 17-byte header + fragment tail minimum,
    # gold below -1 refused, tail marked unparsed.
    header = (bytes([2]) + struct.pack("<h", 110)
              + bytes([90, 7])
              + struct.pack("<iii", 11, 22, 500))
    assert len(header) == 17
    assert parse_store_open(header) is None
    panel = parse_store_open(header + b"\xb0")
    assert panel["store_gold"] == 500
    assert panel["tail_unparsed"] is True
    bad_gold = (bytes([2]) + struct.pack("<h", 110)
                + bytes([90, 7])
                + struct.pack("<iii", 11, 22, -2) + b"\xb0")
    assert parse_store_open(bad_gold) is None
    assert parse_store_confirm(
        struct.pack("<Ii", ITEM, -2)) is None
    assert parse_store_confirm(
        struct.pack("<Ii", ITEM, -1))["store_gold"] == -1

    # 4. use_item position: three finite real numbers only.
    assert build_input_use_item(ITEM, 0, position=(1.0, 2, 3.5))
    for bad in (("1", 2, 3), (True, 2, 3),
                (math.nan, 2, 3), (math.inf, 2, 3),
                (1e40, 2, 3), "abc", {"x": 1, "y": 2, "z": 3},
                (1, 2), (1, 2, 3, 4), 5):
        refuses(build_input_use_item, ITEM, 0, position=bad)

    # 5. Bool sentinels do not satisfy is-not-None gates.
    refuses(build_inventory_toggle, ITEM, False)
    refuses(build_input_use_item, ITEM, 0, target_id=False)
    refuses(build_input_use_item, ITEM, 0, subproperty=False,
            position=(1.0, 2.0, 3.0))

    # 6. OBJECTID masking aliases refused across the slice;
    # legal forms (incl. OBJECT_INVALID, -1) byte-identical.
    assert build_gui_container_open(OBJECT_INVALID)
    assert build_store_buy(ITEM, 1, 2, -1)
    for fn, args in (
            (build_gui_container_open, (0x100000005,)),
            (build_gui_container_open, (True,)),
            (build_inventory_pickup, (ITEM, 0x100000005)),
            (build_store_buy, (0x100000005,)),
            (build_store_buy, (ITEM, 0, 0, 1.5)),
            (build_store_sell, ("5",)),
            (build_store_identify, (ITEM + 2 ** 32,)),
            (build_barter_add_item, (True, 0, 0)),
            (build_inventory_equip, (ITEM, 2 ** 32)),
            (build_inventory_equip, (ITEM, True)),
            (build_inventory_equip, (ITEM, 4, 0x100000005)),
            (build_inventory_drop, (True, 1.0, 2.0)),
            (build_inventory_unequip, (ITEM, 0, 0, "x")),
            (build_inventory_repository_move, (ITEM, 2 ** 32)),
            (build_inventory_toggle, (ITEM, 2 ** 32)),
            (build_inventory_itemuse, (-2,)),
            (build_inventory_learn_scroll, (1.5,)),
            (build_gui_inventory_open, (True, 2 ** 32)),
            (build_input_use_item, (2 ** 32, 0)),
            ):
        refuses(fn, *args)
    refuses(build_input_use_item, ITEM, 0, target_id=2 ** 32)

    # 7. Drop floats finite; container page takes a real bool.
    assert build_inventory_drop(ITEM, 1, 2.0, 3.5)
    for bad in (math.nan, math.inf, -math.inf, True, "1", 1e40):
        refuses(build_inventory_drop, ITEM, bad, 2.0)
        refuses(build_inventory_drop, ITEM, 1.0, 2.0, bad)
    refuses(build_gui_container_page, "false")
    refuses(build_gui_container_page, 1)
    assert build_gui_container_page(True) != \
        build_gui_container_page(False)

    # 8. Barter start refuses documented reject shapes.
    assert build_barter_start(OTHER, ITEM)
    assert build_barter_start(OTHER)  # initiator default kept
    refuses(build_barter_start, OBJECT_INVALID, ITEM)
    refuses(build_barter_start, -1, ITEM)
    refuses(build_barter_start, OTHER, OTHER)
    refuses(build_barter_start, True, ITEM)

    print("test_container_store_328_residual: PASS")


if __name__ == "__main__":
    main()
