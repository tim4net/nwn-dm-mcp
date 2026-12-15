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
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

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
        return {"position": list(position) if position
                else [54.0, 34.0, 0.0],
                "position_source": "explicit" if position
                else "area_landing",
                "target_id": target,
                "target_discarded": False}

    def gui_inventory(self, open_=True,
                      owner_id=OBJECT_INVALID,
                      panel=None, flag=False):
        self.calls.append(
            ("gui", open_, owner_id, panel, flag))

    def inventory_read(self, refresh=False, timeout=4.0):
        self.calls.append(("read", refresh, timeout))
        return {"seen": True, "refreshed": refresh,
                "waited_s": 0.1,
                "tags": {
                    "R": {"age_s": 1.0, "items": [
                        {"object_id": 9001,
                         "name": "Inventory Helm",
                         "grid": [1, 2],
                         "base_item": 17}]},
                    "I": {"age_s": 1.0, "items": [
                        {"object_id": 9003,
                         "name": None,
                         "slot_mask": 1,
                         "base_item": None}]}}}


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
    # use_item position REQUIRED (2026-12-11 root cause:
    # omitted = Vector (0,0,0), cast queued behind a walk
    # to the origin). Own-feet form pinned exact:
    assert build_input_use_item(
        ITEM, 1, position=(54.0, 34.0, 0.0)).hex() == \
        "70060918000000e952000001000058420000084200000000c4"
    for bad in (lambda: build_input_use_item(ITEM, 1),
                lambda: build_input_use_item(
                    ITEM, 1, position=(1.0, 2.0)),
                lambda: build_inventory_drop(ITEM)):
        try:
            bad()
        except (ValueError, TypeError):
            pass
        else:
            raise AssertionError("origin-Vector guard")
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
    # use_item: no perceived position -> refuse, no send
    n = len(queued)
    try:
        sess.use_item(ITEM, 1)
    except SessionError:
        pass
    else:
        raise AssertionError("use_item no-position guard")
    assert len(queued) == n
    # explicit position + preserved-target report (#42:
    # the handler stores target_id, never discards it)
    sent = sess.use_item(ITEM, 1, target_id=0x1234,
                         position=(54.0, 34.0, 0.0))
    assert queued[-1] == build_input_use_item(
        ITEM, 1, target_id=0x1234,
        position=(54.0, 34.0, 0.0))
    assert sent == {"position": [54.0, 34.0, 0.0],
                    "position_source": "explicit",
                    "target_id": 0x1234,
                    "target_discarded": False}, sent
    # target-only form: no position field on the wire
    assert build_input_use_item(
        ITEM, 0, target_id=0x1234) != build_input_use_item(
        ITEM, 0, target_id=0x1234,
        position=(54.0, 34.0, 0.0))
    sent = sess.use_item(ITEM, 0, target_id=0x1234)
    assert queued[-1] == build_input_use_item(
        ITEM, 0, target_id=0x1234)
    assert sent["position"] is None, sent
    assert sent["position_source"] == "target_only", sent
    # default: (4,1) area landing position = own feet
    sess.current_area = {"position": [54.0, 34.0, 0.0]}
    sent = sess.use_item(ITEM, 0)
    assert queued[-1] == build_input_use_item(
        ITEM, 0, position=(54.0, 34.0, 0.0))
    assert sent["position_source"] == "area_landing"
    assert sent["target_discarded"] is False
    # object-stream own position wins over landing
    sess.characters = [("Lueur", "lueur")]
    sess.selected_character = "lueur"
    sess.roster = {7: {"name": "Lueur", "object_id": 7}}
    sess.object_stream = {7: {"position": [10.0, 20.0]}}
    sent = sess.use_item(ITEM, 0)
    assert sent["position"] == [10.0, 20.0, 0.0]
    assert sent["position_source"] == "object_stream"
    # drop defaults to own perceived, never origin
    deliver(reply_frame(
        0x03, struct.pack("<I", ITEM) + bytes([0x80])))
    res = sess.inventory_witnessed(
        "drop", ITEM, timeout=2.0)
    assert res["witnessed"] and res["minor"] == 3, res
    assert queued[-1] == build_inventory_drop(
        ITEM, 10.0, 20.0, 0.0)
    sess.current_area = None
    sess.object_stream = {}
    try:
        sess.inventory_witnessed("drop", ITEM, timeout=0.1)
    except SessionError:
        pass
    else:
        raise AssertionError("drop no-position guard")
    sess.gui_inventory()
    assert queued[-1] == build_gui_inventory_open()

    # ---- inventory read: unseen != empty; refresh
    # queues close -> open and reports stale honestly
    sess.repository_items_by_tag = {}
    res = sess.inventory_read()
    assert res["seen"] is False and res["tags"] == {}
    sess.repository_items_by_tag = {
        "R": {"received_at": time.time() - 5,
              "items": {9001: {"object_id": 9001,
                               "name": "Helm",
                               "grid": [1, 2],
                               "base_item": 17}}},
        "C": {"received_at": time.time(),
              "items": {9002: {"object_id": 9002}}}}
    res = sess.inventory_read()
    assert res["seen"] and "C" not in res["tags"], res
    assert res["tags"]["R"]["items"][0][
        "object_id"] == 9001
    n = len(queued)
    res = sess.inventory_read(refresh=True, timeout=0.2)
    assert queued[n:] == [build_gui_inventory_open(False),
                          build_gui_inventory_open(True)]
    assert res["refreshed"] is False, res
    # a newer R tag landing mid-wait flips refreshed
    def land():
        time.sleep(0.05)
        sess.repository_items_by_tag["R"][
            "received_at"] = time.time()
    threading.Thread(target=land, daemon=True).start()
    res = sess.inventory_read(refresh=True, timeout=2.0)
    assert res["refreshed"] is True, res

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
        out = server.tool_player_inventory(
            {"action": "use_item", "item_id": ITEM,
             "property_index": 1,
             "position": [54, 34, 0]})
        assert stub.calls[-1] == (
            "use_item", ITEM, 1, None, None,
            (54.0, 34.0, 0.0))
        assert "explicit" in out["content"][0]["text"]
        out = server.tool_player_inventory(
            {"action": "use_item", "item_id": ITEM,
             "target_id": 0x1234})
        assert stub.calls[-1][5] is None
        text = out["content"][0]["text"]
        assert "area_landing" in text, text
        assert "Target preserved" in text, text
        assert "DISCARDED" not in text, text
        server.tool_player_inventory({"action": "gui_open"})
        assert stub.calls[-1] == (
            "gui", True, OBJECT_INVALID, None, False)
        # read needs no item_id and lists R + I tags
        out = server.tool_player_inventory(
            {"action": "read", "refresh": True})
        assert stub.calls[-1] == ("read", True, 4.0)
        text = out["content"][0]["text"]
        assert "9001" in text and "Inventory Helm" in text
        assert "9003" in text and "slot_mask 1" in text
        assert "full R/I re-send landed" in text
    with_stub(t_inventory)

    def t_guards(stub):
        for args in ({"action": "bogus"},
                     {"action": "equip"},
                     {"action": "repository_move",
                      "item_id": ITEM},
                     {"action": "use_item",
                      "item_id": ITEM,
                      "position": [1, 2]}):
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
