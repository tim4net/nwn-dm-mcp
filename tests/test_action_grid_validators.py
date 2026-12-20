#!/usr/bin/env python3
"""Action/grid validators (#107): the three
action-defaulting verbs (container/store/inventory)
silently defaulted on a falsy non-omitted action via
`or` (action=0/False/""/[] opened / BOUGHT /
equipped - the player_use form trap, #166), and the
BYTE grid/panel fields plus DWORD slot/player_id
were unbounded at the tool layer: grid 256/-1 died
as a bare builder ValueError (only SessionError is
wrapped), while slot=-1 and player_id=2**32 masked
in the builder to a different slot/connection.

Run: python3 tests/test_action_grid_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

INVALID = 0x7F000000


class Stub:
    def __init__(self):
        self.calls = []

    def _rec(self, name, *a, **kw):
        self.calls.append((name, a, kw))
        return {"witnessed": True, "elapsed_s": 0.1,
                "witness": {"mask": 1},
                "reply": {"object_id": 7, "flag": True,
                          "fragment": 0x90, "minor": 9,
                          "store_gold": -1}}

    def tell(self, player_id, text):
        self.calls.append(("tell", (player_id, text), {}))

    def container_open_witnessed(self, oid, timeout=4.0):
        return self._rec("container", oid,
                         timeout=timeout)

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

    def store_panel(self, minor, value):
        self.calls.append(("panel", (minor, value), {}))

    def inventory_witnessed(self, action, item,
                            timeout=4.0, **kw):
        return self._rec("inventory", action, item,
                         timeout=timeout, **kw)

    def gui_inventory(self, **kw):
        self.calls.append(("gui", (), kw))


def main():
    stub = Stub()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        bad = []
        # Falsy non-omitted action must not default.
        for falsy in (0, False, "", []):
            bad += [
                (server.tool_player_container,
                 {"object_id": 7, "action": falsy}),
                (server.tool_player_store,
                 {"item_id": 7, "action": falsy}),
                (server.tool_player_inventory,
                 {"item_id": 7, "action": falsy}),
            ]
        bad += [
            # BYTE grid cells, pickup + store buy.
            (server.tool_player_pickup,
             {"item_id": 7, "x": 256, "y": 0}),
            (server.tool_player_pickup,
             {"item_id": 7, "x": 0, "y": -1}),
            (server.tool_player_store,
             {"action": "buy", "item_id": 7,
              "x": 300, "y": 0}),
            (server.tool_player_store,
             {"action": "buy", "item_id": 7,
              "x": 0, "y": -1}),
            # Store panel: minor 4/5 only, BYTE value.
            (server.tool_player_store,
             {"action": "panel", "minor": 3}),
            (server.tool_player_store,
             {"action": "panel", "minor": 6}),
            (server.tool_player_store,
             {"action": "panel", "minor": 4,
              "value": 256}),
            (server.tool_player_store,
             {"action": "panel", "minor": 5,
              "value": -1}),
            # Inventory BYTE grid + gui panel.
            (server.tool_player_inventory,
             {"action": "repository_move", "item_id": 7,
              "repository_id": INVALID, "x": 256,
              "y": 0}),
            (server.tool_player_inventory,
             {"action": "unequip", "item_id": 7,
              "x": 0, "y": -1}),
            (server.tool_player_inventory,
             {"action": "gui_panel", "panel": 256}),
            # DWORD slot masks in the builder.
            (server.tool_player_inventory,
             {"action": "equip", "item_id": 7,
              "slot": -1}),
            (server.tool_player_inventory,
             {"action": "equip", "item_id": 7,
              "slot": 2 ** 32}),
            # DWORD player_id masks to another seat.
            (server.tool_player_tell,
             {"text": "psst", "player_id": 2 ** 32}),
            (server.tool_player_tell,
             {"text": "psst",
              "player_id": 2 ** 32 + 5}),
        ]
        for fn, args in bad:
            try:
                fn(args)
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"{fn.__name__} accepted {args!r}")
        assert stub.calls == [], stub.calls

        # Omitted action: container still defaults to
        # open; store/inventory refuse (#365, omission
        # bought/equipped). Ceilings stay legal
        # (grid/panel 255, slot/player_id DWORD max,
        # panel minors 4 and 5).
        server.tool_player_container({"object_id": 7})
        for fn in (server.tool_player_store,
                   server.tool_player_inventory):
            try:
                fn({"item_id": 7})
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"{fn.__name__} defaulted action")
        server.tool_player_store(
            {"action": "buy", "item_id": 7,
             "x": 1, "y": 1})
        server.tool_player_inventory(
            {"action": "equip", "item_id": 7,
             "slot": 1})
        server.tool_player_pickup(
            {"item_id": 7, "x": 255, "y": 0})
        server.tool_player_store(
            {"action": "buy", "item_id": 7,
             "x": 0, "y": 255})
        server.tool_player_store(
            {"action": "panel", "minor": 4,
             "value": 255})
        server.tool_player_store(
            {"action": "panel", "minor": 5, "value": 0})
        server.tool_player_inventory(
            {"action": "repository_move", "item_id": 7,
             "repository_id": INVALID, "x": 255,
             "y": 255})
        server.tool_player_inventory(
            {"action": "equip", "item_id": 7,
             "slot": 0xFFFFFFFF})
        server.tool_player_inventory(
            {"action": "gui_panel", "panel": 255})
        server.tool_player_tell(
            {"text": "psst", "player_id": 0})
        server.tool_player_tell(
            {"text": "psst",
             "player_id": 0xFFFFFFFF})
        names = [c[0] for c in stub.calls]
        assert names == ["container", "buy",
                         "inventory", "pickup", "buy",
                         "panel", "panel", "inventory",
                         "inventory", "gui", "tell",
                         "tell"], stub.calls
        # Defaults landed as open/buy/equip.
        assert stub.calls[2][1][0] == "equip"
        assert stub.calls[8][2]["slot"] == 0xFFFFFFFF
        assert stub.calls[11][1][0] == 0xFFFFFFFF
    finally:
        server.CTX.player = orig
    print("test_action_grid_validators: ok")


if __name__ == "__main__":
    main()
