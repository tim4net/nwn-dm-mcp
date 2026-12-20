#!/usr/bin/env python3
"""#365 residual: player use/container/pickup/store/
inventory/examine tool layer. Omitted action bought/
equipped, omitted grid/slot defaulted silently, drop
x/y sent z=0, irrelevant/typo args vanished, pickup
schema invited contained loot the handler says fails,
examine/identify rendering interpolated raw panel text
and trusted result shape, integer spellings aliased.

Run: python3 tests/test_loot_store_tool_365_residual.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_inventory_drop)

INVALID = 0x7F000000
ITEM = 0x1234


class Stub:
    def __init__(self):
        self.calls = []
        self.examine_res = None
        self.identify_res = None

    def _rec(self, name, *a, **kw):
        self.calls.append((name, a, kw))
        return {"witnessed": True, "elapsed_s": 0.1,
                "reply": {"flag": True, "fragment": 0x90,
                          "minor": 9, "store_gold": -1},
                "direction": "buy"}

    def container_open_witnessed(self, oid, timeout=4.0):
        return self._rec("container", oid, timeout=timeout)

    def container_page(self, next_page):
        self.calls.append(("page", (next_page,), {}))

    def pickup_witnessed(self, item, container, x, y,
                         timeout=8.0):
        return self._rec("pickup", item, container, x, y,
                         timeout=timeout)

    def store_buy_witnessed(self, item, x, y, target,
                            timeout=4.0):
        return self._rec("buy", item, x, y, target,
                         timeout=timeout)

    def store_sell_witnessed(self, item, timeout=4.0):
        return self._rec("sell", item, timeout=timeout)

    def store_close(self):
        self.calls.append(("close", (), {}))

    def store_panel(self, minor, value):
        self.calls.append(("panel", (minor, value), {}))

    def store_identify_witnessed(self, item, timeout=4.0):
        self.calls.append(("identify", (item,), {}))
        return self.identify_res

    def inventory_witnessed(self, action, item,
                            timeout=4.0, **kw):
        return self._rec("inventory", action, item,
                         timeout=timeout, **kw)

    def inventory_read(self, refresh=False, timeout=4.0):
        self.calls.append(("read", (refresh,), {}))
        return {"seen": False}

    def gui_inventory(self, **kw):
        self.calls.append(("gui", (), kw))

    def examine_witnessed(self, oid, timeout=4.0):
        self.calls.append(("examine", (oid,), {}))
        return self.examine_res


def text(out):
    return out["content"][0]["text"]


def refuses(fn, args, stub):
    before = list(stub.calls)
    try:
        fn(args)
    except server.ToolError:
        assert stub.calls == before, (args, stub.calls)
        return
    raise AssertionError(f"{fn.__name__} accepted {args!r}")


def main():
    stub = Stub()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        # 1. Omitted action refuses on store/inventory
        # (no silent buy/equip); container next/close
        # need no object_id, open still does.
        refuses(server.tool_player_store,
                {"item_id": ITEM}, stub)
        refuses(server.tool_player_inventory,
                {"item_id": ITEM}, stub)
        server.tool_player_container({"action": "next"})
        server.tool_player_container({"action": "close"})
        refuses(server.tool_player_container,
                {"action": "open"}, stub)
        refuses(server.tool_player_container, {}, stub)

        # 4. Per-action irrelevant / typo keys refuse.
        for fn, args in [
                (server.tool_player_container,
                 {"action": "next", "object_id": 7}),
                (server.tool_player_container,
                 {"action": "close", "object_id": 7}),
                (server.tool_player_store,
                 {"action": "close", "item_id": ITEM}),
                (server.tool_player_store,
                 {"action": "panel", "item_id": ITEM}),
                (server.tool_player_store,
                 {"action": "sell", "item_id": ITEM,
                  "x": 1}),
                (server.tool_player_store,
                 {"action": "identify", "item_id": ITEM,
                  "target_id": 7}),
                (server.tool_player_store,
                 {"action": "buy", "item_id": ITEM,
                  "minor": 4}),
                (server.tool_player_inventory,
                 {"action": "equip", "item_id": ITEM,
                  "repository_id": INVALID}),
                (server.tool_player_inventory,
                 {"action": "learn_scroll",
                  "item_id": ITEM, "slot": 1}),
                (server.tool_player_inventory,
                 {"action": "read", "item_id": ITEM}),
                (server.tool_player_inventory,
                 {"action": "gui_panel", "panel": 1,
                  "owner_id": 7}),
                (server.tool_player_inventory,
                 {"action": "gui_open", "panel": 1}),
                (server.tool_player_inventory,
                 {"action": "equip", "itemid": ITEM}),
                (server.tool_player_store,
                 {"action": "buy", "item_id": ITEM,
                  "timout": 1}),
                (server.tool_player_pickup,
                 {"item_id": ITEM, "grid_x": 1}),
                (server.tool_player_examine,
                 {"object_id": ITEM, "action": "x"}),
        ]:
            refuses(fn, args, stub)

        # 5. Pickup contained loot refuses pre-send;
        # explicit OBJECT_INVALID stays legal.
        refuses(server.tool_player_pickup,
                {"item_id": ITEM, "container_id": 0x99},
                stub)
        server.tool_player_pickup(
            {"item_id": ITEM, "container_id": INVALID,
             "x": 1, "y": 2})

        # 2. Omitted grid/slot warns / names default.
        out = text(server.tool_player_store(
            {"action": "buy", "item_id": ITEM}))
        assert "WARNING" in out and "(0, 0)" in out, out
        out = text(server.tool_player_store(
            {"action": "buy", "item_id": ITEM,
             "x": 1, "y": 2}))
        assert "WARNING" not in out, out
        out = text(server.tool_player_inventory(
            {"action": "unequip", "item_id": ITEM}))
        assert "WARNING" in out and "(0, 0)" in out, out
        out = text(server.tool_player_inventory(
            {"action": "equip", "item_id": ITEM}))
        assert "slot 0" in out and "WARNING" in out, out
        out = text(server.tool_player_inventory(
            {"action": "equip", "item_id": ITEM,
             "slot": 4}))
        assert "WARNING" not in out, out

        # 8. Strict string-int spelling.
        for bad in ("1_0", " 10", "+10", "010", "-0",
                    "١٠", "10\n"):
            refuses(server.tool_player_pickup,
                    {"item_id": bad}, stub)
            refuses(server.tool_player_examine,
                    {"object_id": bad}, stub)
            refuses(server.tool_player_store,
                    {"action": "buy", "item_id": ITEM,
                     "x": bad}, stub)
        server.tool_player_pickup(
            {"item_id": str(ITEM), "x": "1", "y": "2"})
        # bit_byte error names the raw refused value,
        # not the masked legal-looking byte.
        try:
            server.tool_player_use(
                {"object_id": ITEM, "bit_byte": -88})
        except server.ToolError as e:
            assert "-88" in str(e), e
            assert "0xa8 is refused" not in str(e), e
        else:
            raise AssertionError("bit_byte -88 accepted")

        # 6/7. Examine rendering escapes + defensive.
        stub.examine_res = {
            "replied": True, "elapsed_s": 0.1, "seen": 1,
            "strings_changed": True,
            "strings_added": ["new\nforged: yes"],
            "strings_removed": ["old\rline"],
            "reply": {
                "kind": "item", "minor": 0x15,
                "target_oid": ITEM,
                "panel": {"name": "Blade\nForged: 1",
                          "description": "desc\ttab",
                          "portrait": "po_x"},
                "strings": [(0, "panel\ntext"),
                            "malformed", (1, 5)],
                "raw": "abc"}}
        out = text(server.tool_player_examine(
            {"object_id": ITEM}))
        assert "Blade\\nForged: 1" in out, out
        assert "\nForged:" not in out, out
        assert "marker" in out and "missing" in out, out
        assert "new\\nforged: yes" in out, out
        # Odd-length raw hex named invalid, not floored.
        stub.examine_res["reply"] = {
            "kind": "item", "minor": 0x15,
            "target_oid": ITEM, "panel": {},
            "strings": [(0, "panel\ntext"),
                        "malformed", (1, 5)],
            "raw": "abc"}
        out = text(server.tool_player_examine(
            {"object_id": ITEM}))
        assert "invalid" in out.lower(), out
        assert "panel\\ntext" in out, out
        assert "malformed" in out, out
        # Shape drift: no kind/minor/raw/panel keys.
        stub.examine_res = {
            "replied": True, "elapsed_s": 0.1, "seen": 1,
            "strings_changed": None, "reply": {}}
        out = text(server.tool_player_examine(
            {"object_id": ITEM}))
        assert "missing" in out, out

        # 6. Store identify rendering escapes.
        stub.identify_res = {
            "new_server_texts": [{
                "feedback_id": 3,
                "feedback_name": "name\nforged",
                "text": "hello\nForged: 1"}],
            "new_store_replies": [{
                "major": 7, "minor": 3,
                "parsed": {"note": "x\nforged"}}],
            "new_examine_replies": [{
                "kind": "item", "target_oid": ITEM,
                "strings": [(0, "panel\ntext"),
                            "malformed"]}],
            "item_present_before": True,
            "item_present_after": True,
            "ambient_traffic_seen": False,
            "traffic_seen": True}
        out = text(server.tool_player_store(
            {"action": "identify", "item_id": ITEM}))
        assert "hello\\nForged: 1" in out, out
        assert "\nForged:" not in out, out
        assert "panel\\ntext" in out, out

        # Schemas: action required store/inventory,
        # container object_id not required, pickup
        # ground-only story, additionalProperties off.
        tools = {t["name"]: t for t in server.TOOLS}
        for name in ("player_store", "player_inventory"):
            schema = tools[name]["inputSchema"]
            assert schema.get("required") == ["action"], \
                (name, schema)
        assert "object_id" not in tools[
            "player_container"]["inputSchema"].get(
                "required", [])
        for name in ("player_container", "player_pickup",
                     "player_store", "player_inventory",
                     "player_examine"):
            assert tools[name]["inputSchema"].get(
                "additionalProperties") is False, name
        pickup_desc = tools["player_pickup"]["description"]
        assert "contained" in pickup_desc.lower(), \
            pickup_desc
        assert "repository_move" in pickup_desc, pickup_desc
    finally:
        server.CTX.player = orig

    # 3. Drop x/y without z fills perceived z, never
    # sends hybrid z=0; with no perceived position it
    # refuses instead of sending z=0.
    sess = PlayerSession.__new__(PlayerSession)
    queued = []

    class Q:
        def put(self, item):
            queued.append(item)
    sess._raw_queue = Q()
    sess._loot_witnessed = (
        lambda major, minors, item, send, timeout:
        (send(), {"witnessed": False})[1])
    sess._own_perceived_position = (
        lambda: ((9.0, 9.0, 7.5), "test"))
    sess.inventory_witnessed(
        "drop", ITEM, x=1.0, y=2.0, timeout=0.1)
    assert queued[-1] == build_inventory_drop(
        ITEM, 1.0, 2.0, 7.5), queued[-1].hex()
    sess._own_perceived_position = lambda: None
    try:
        sess.inventory_witnessed(
            "drop", ITEM, x=1.0, y=2.0, timeout=0.1)
    except Exception:
        pass
    else:
        raise AssertionError(
            "drop x/y without z/perceived sent z=0")
    print("test_loot_store_tool_365_residual: ok")


if __name__ == "__main__":
    main()
