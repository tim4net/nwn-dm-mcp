#!/usr/bin/env python3
"""Capstone-feeding verb validators (#107): attack /
container / pickup / store / inventory must refuse
coerced args pre-send, the class #161/#162 closed on
the staging/tail verbs. A bool/float oid, grid, or
timeout previously sent at a different object/cell
(or parked on nan/inf) and read back as the silent
refusal pattern the capstone legs track.

Run: python3 tests/test_capstone_verb_validators.py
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

    def attack_witnessed(self, oid, timeout=6.0):
        return self._rec("attack", oid, timeout=timeout)

    def container_open_witnessed(self, oid, timeout=4.0):
        return self._rec("container", oid,
                         timeout=timeout)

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

    def inventory_witnessed(self, action, item,
                            timeout=4.0, **kw):
        return self._rec("inventory", action, item,
                         timeout=timeout, **kw)

    def gui_inventory(self, **kw):
        self.calls.append(("gui", (), kw))

    def use_item(self, *a):
        self.calls.append(("use_item", a, {}))
        return {}


def main():
    stub = Stub()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        bad = [
            (server.tool_player_attack,
             {"object_id": True}),
            (server.tool_player_attack,
             {"object_id": 1.9}),
            (server.tool_player_attack,
             {"object_id": 0}),
            (server.tool_player_attack,
             {"object_id": -5}),
            (server.tool_player_attack,
             {"object_id": 2 ** 32}),
            (server.tool_player_attack,
             {"object_id": 7, "timeout": float("nan")}),
            (server.tool_player_attack,
             {"object_id": 7, "timeout": float("inf")}),
            (server.tool_player_attack,
             {"object_id": 7, "timeout": True}),
            (server.tool_player_container,
             {"object_id": True, "action": "open"}),
            (server.tool_player_container,
             {"object_id": 7, "timeout": -1}),
            (server.tool_player_pickup,
             {"item_id": 1.9}),
            (server.tool_player_pickup,
             {"item_id": 7, "container_id": True}),
            (server.tool_player_pickup,
             {"item_id": 7, "x": True, "y": 2}),
            (server.tool_player_pickup,
             {"item_id": 7, "x": 1.9, "y": 2}),
            (server.tool_player_store,
             {"action": "buy", "item_id": True}),
            (server.tool_player_store,
             {"action": "buy", "item_id": 7,
              "target_id": 0}),
            (server.tool_player_store,
             {"action": "panel", "minor": True}),
            (server.tool_player_inventory,
             {"action": "repository_move", "item_id": 7,
              "repository_id": True, "x": 1, "y": 2}),
            (server.tool_player_inventory,
             {"action": "repository_move", "item_id": 7,
              "repository_id": INVALID, "x": 1.9,
              "y": 2}),
            (server.tool_player_inventory,
             {"action": "repository_move", "item_id": 7,
              "repository_id": INVALID, "x": 1, "y": 2,
              "timeout": float("nan")}),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "property_index": True}),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "property_index": -1}),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "property_index": 1.5}),
            # BYTE wire field: 256 passed the tool
            # (lo=0 only) and died in the protocol
            # builder; refuse pre-send (2026-12-16).
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "property_index": 256}),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "position": [True, 0.0, 0.0]}),
            (server.tool_player_inventory,
             {"action": "drop", "item_id": 7,
              "x": float("inf"), "y": 0.0, "z": 0.0}),
            (server.tool_player_inventory,
             {"action": "gui_close", "owner_id": 1.9}),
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

        # Valid capstone shapes pass exact (#107 script:
        # attack/container/repository_move/store-buy).
        server.tool_player_attack(
            {"object_id": 7, "timeout": 10.0})
        server.tool_player_attack(
            {"object_id": "7", "timeout": 0})
        server.tool_player_container(
            {"object_id": 7, "action": "open"})
        server.tool_player_pickup(
            {"item_id": 7, "x": 0, "y": 0})
        server.tool_player_store(
            {"action": "buy", "item_id": 7})
        server.tool_player_inventory(
            {"action": "repository_move", "item_id": 7,
             "repository_id": INVALID, "x": 1, "y": 2,
             "timeout": 10.0})
        server.tool_player_inventory(
            {"action": "gui_close"})
        # property_index 0 (trap-kit form) and the
        # BYTE ceiling 255 stay legal.
        server.tool_player_inventory(
            {"action": "use_item", "item_id": 7,
             "property_index": 0,
             "position": [1.0, 2.0, 0.0]})
        server.tool_player_inventory(
            {"action": "use_item", "item_id": 7,
             "property_index": 255,
             "position": [1.0, 2.0, 0.0]})
        names = [c[0] for c in stub.calls]
        assert names == ["attack", "attack", "container",
                         "pickup", "buy", "inventory",
                         "gui", "use_item",
                         "use_item"], stub.calls
        assert stub.calls[7][1][1] == 0
        assert stub.calls[8][1][1] == 255
        # timeout=0 stays 0, not the 6 s default.
        assert stub.calls[1][2]["timeout"] == 0
        # pickup/store defaults: INVALID container/target.
        assert stub.calls[3][1][1] == INVALID
        assert stub.calls[4][1][3] == INVALID
        inv = stub.calls[5]
        assert inv[2]["repository_id"] == INVALID
        assert inv[2]["x"] == 1 and inv[2]["y"] == 2
    finally:
        server.CTX.player = orig
    print("test_capstone_verb_validators: ok")


if __name__ == "__main__":
    main()
