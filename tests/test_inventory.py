#!/usr/bin/env python3
"""Inventory lane test (census #42): equip/drop/unequip/
repository-move/toggle/itemuse/learn-scroll/gui/use-item
builders pinned from the server binary (INTERACT.md
inventory pass), the equip-reply parser, the session
witness machinery driven by synthetic reply frames
(success and cancel minors), and the tool against a
stub session.

Run: python3 tests/test_inventory.py
"""
import os
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    OBJECT_INVALID, build_gui_inventory_open,
    build_gui_inventory_panel, build_input_use_item,
    build_inventory_drop, build_inventory_equip,
    build_inventory_itemuse, build_inventory_learn_scroll,
    build_inventory_repository_move, build_inventory_toggle,
    build_inventory_unequip, fragment_byte,
    parse_inventory_equip_reply,
    parse_oid_flag_reply)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

ITEM = 0x52E9


def reply_frame(minor, body):
    return (b"P" + bytes([0x0C, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


class StubPlayer:
    def __init__(self):
        self.calls = []

    def inventory_witnessed(self, action, item,
                            timeout=4.0, **kw):
        self.calls.append((action, item, timeout, kw))
        return {"witnessed": True, "minor": 1,
                "reply": {"object_id": item, "slot": 4},
                "elapsed_s": 0.1}

    def inventory_toggle(self, item, swap=None):
        self.calls.append(("toggle", item, swap))

    def inventory_itemuse(self, item):
        self.calls.append(("itemuse", item))

    def use_item(self, item, prop=0, sub=None,
                 target=None, position=None):
        self.calls.append(
            ("use_item", item, prop, sub, target, position))

    def gui_inventory(self, open_=True,
                      owner_id=OBJECT_INVALID,
                      panel=None, flag=False):
        self.calls.append(
            ("gui", open_, owner_id, panel, flag))


def with_stub(fn):
    stub = StubPlayer()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        fn(stub)
    finally:
        server.CTX.player = orig


def main():
    # ---- builders: exact wire bytes
    assert build_inventory_equip(ITEM, 4).hex() == \
        "700c0113000000e95200000000007f0400000000"
    assert build_inventory_drop(ITEM, 1.0, 2.0, 3.0).hex() == \
        "700c0317000000e95200000000803f000000400000404000"
    assert build_inventory_unequip(ITEM, 1, 2).hex() == \
        "700c0711000000e95200000000007f010200"
    assert build_inventory_repository_move(
        ITEM, 0x1234, 1, 2).hex() == \
        "700c0911000000e952000034120000010200"
    assert build_inventory_toggle(ITEM).hex() == \
        "700c0b0b000000e952000080"
    assert build_inventory_toggle(ITEM, 0x1234).hex() == \
        "700c0b0f000000e95200003412000090"
    assert build_inventory_itemuse(ITEM).hex() == \
        "700c0c0b000000e952000000"
    assert build_inventory_learn_scroll(ITEM).hex() == \
        "700c0d0b000000e952000000"
    assert build_gui_inventory_open().hex() == \
        "700d010b0000000000007f90"
    assert build_gui_inventory_open(False).hex() == \
        "700d010b0000000000007f80"
    assert build_gui_inventory_panel(2, True).hex() == \
        "700d02080000000290"
    assert build_input_use_item(ITEM, 1).hex() == \
        "7006090c000000e952000001c0"
    assert build_input_use_item(
        ITEM, 1, 2, 0x1234, (1.0, 2.0, 3.0)).hex() == \
        ("7006091d000000e9520000010234120000"
         "0000803f0000004000004040dc")

    # ---- fragment byte (gui-open pass): top 3 bits are
    # the bit count 3+n, BOOLs from mask 0x10. The old
    # 0x80 gui_open read as BOOL false = close.
    assert fragment_byte([True]) == 0x90
    assert fragment_byte([False]) == 0x80
    assert fragment_byte([False, True]) == 0xA8
    assert fragment_byte([True, True, True]) == 0xDC
    assert fragment_byte([]) == 0x60

    # ---- reply parsers
    body = struct.pack("<II", ITEM, 4) + bytes([0x90])
    parsed = parse_inventory_equip_reply(body)
    assert parsed["object_id"] == ITEM
    assert parsed["slot"] == 4
    assert parsed["flag"] is True
    assert parsed["fragment"] == 0x90
    assert parse_inventory_equip_reply(b"\x01" * 8) is None
    flag = parse_oid_flag_reply(
        struct.pack("<I", ITEM) + bytes([0x90]))
    assert flag["object_id"] == ITEM and flag["flag"]

    # ---- session witness: equip success, then cancel
    sess = PlayerSession()
    sess._check_in_world = lambda what: None
    queued = []
    sess._raw_queue.put = queued.append

    def deliver(frame, delay=0.05):
        def run():
            time.sleep(delay)
            sess._record_loot(frame)
        threading.Thread(target=run, daemon=True).start()

    deliver(reply_frame(0x01, body))
    res = sess.inventory_witnessed(
        "equip", ITEM, timeout=2.0, slot=4)
    assert res["witnessed"] and res["minor"] == 1, res
    assert res["reply"]["slot"] == 4
    assert queued[-1] == build_inventory_equip(ITEM, 4)

    deliver(reply_frame(
        0x08, struct.pack("<I", ITEM) + bytes([0x80])))
    res = sess.inventory_witnessed(
        "unequip", ITEM, timeout=2.0, x=1, y=2)
    assert res["witnessed"] and res["minor"] == 8, res
    assert queued[-1] == build_inventory_unequip(ITEM, 1, 2)

    deliver(reply_frame(
        0x0E, struct.pack("<I", 0x9999) + bytes([0x80])))
    res = sess.inventory_witnessed(
        "learn_scroll", ITEM, timeout=0.3)
    assert not res["witnessed"], res

    try:
        sess.inventory_witnessed("bogus", ITEM)
    except ValueError:
        pass
    else:
        raise AssertionError("unknown action guard")

    sess.inventory_toggle(ITEM)
    assert queued[-1] == build_inventory_toggle(ITEM)
    sess.use_item(ITEM, 1)
    assert queued[-1] == build_input_use_item(ITEM, 1)
    sess.gui_inventory()
    assert queued[-1] == build_gui_inventory_open()

    # ---- tool (stub session)
    def t_inventory(stub):
        out = server.tool_player_inventory(
            {"action": "equip", "item_id": ITEM, "slot": 4})
        assert stub.calls[-1] == (
            "equip", ITEM, 4.0, {"slot": 4})
        assert "Reply (12, 1)" in out["content"][0]["text"]
        server.tool_player_inventory(
            {"action": "drop", "item_id": ITEM,
             "x": 1, "y": 2, "z": 3})
        assert stub.calls[-1][3] == {
            "x": 1.0, "y": 2.0, "z": 3.0}
        server.tool_player_inventory(
            {"action": "toggle", "item_id": ITEM})
        assert stub.calls[-1] == ("toggle", ITEM, None)
        server.tool_player_inventory(
            {"action": "use_item", "item_id": ITEM,
             "property_index": 1})
        assert stub.calls[-1] == (
            "use_item", ITEM, 1, None, None, None)
        server.tool_player_inventory({"action": "gui_open"})
        assert stub.calls[-1] == (
            "gui", True, OBJECT_INVALID, None, False)
    with_stub(t_inventory)

    def t_guards(stub):
        for args in ({"action": "bogus"},
                     {"action": "equip"},
                     {"action": "repository_move",
                      "item_id": ITEM}):
            try:
                server.tool_player_inventory(args)
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"expected ToolError {args}")
        assert stub.calls == []
    with_stub(t_guards)

    names = {t["name"] for t in server.TOOLS}
    assert "player_inventory" in names

    print("test_inventory: all pass")


if __name__ == "__main__":
    main()
