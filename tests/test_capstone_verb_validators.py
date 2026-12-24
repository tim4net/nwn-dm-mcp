#!/usr/bin/env python3
"""Capstone-feeding verb validators (#107, hardened
#622): attack / container / pickup / store / inventory
must refuse coerced args pre-send, the class #161/#162
closed on the staging/tail verbs. A bool/float oid,
grid, or timeout previously sent at a different
object/cell (or parked on nan/inf) and read back as
the silent refusal pattern the capstone legs track.

Hardened for the #622 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, with a negative control
and an AST zero-bare-assert self-check, so the count
is identical plain and -O (class 1). Each bad leg
pins its refusal-message substring naming tool and
field, so branches cannot pass interchangeably
(class 2), and pins the stub call count per leg, so
a dispatching leg is attributed (class 3). The Stub
is complete and records uniformly, and the full
action matrix is legged: container open/close/next/
previous, store buy/sell/close/identify/panel,
inventory read/equip/drop/unequip/repository_move/
learn_scroll/toggle/itemuse/use_item/gui_open/
gui_close/gui_panel, including action-scope refusals
(class 4). Oid/timeout/grid/position matrices cover
missing/None/garbage/list/dict/surrogate spellings,
the 2**32-1 and BYTE 255 legal boundaries, the
ground-only container refusal, the hi=60 timeout cap
and per-handler timeout defaults (class 5). Result
text is pinned per positive leg, with weak-witness
and no-witness Stub modes and the x/y-omitted
WARNING legs (class 6). INVALID is pinned against
the protocol OBJECT_INVALID and the tree root is
realpath-based (class 7).

Run: python3 tests/test_capstone_verb_validators.py
     python3 -O tests/test_capstone_verb_validators.py
"""
import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import OBJECT_INVALID  # noqa: E402

INVALID = OBJECT_INVALID
CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


class Stub:
    """Complete player-session stub, uniform recording.

    Modes: witnessed / weak_witnesses drive the reply
    branches, identify/read payloads are swappable,
    raise_session makes the next witnessed call raise
    SessionError (the handler wrap leg)."""

    def __init__(self):
        self.calls = []
        self.witnessed = True
        self.weak_witnesses = []
        self.direction = "buy"
        self.raise_session = False
        self.identify = {}
        self.read_seen = True

    def _rec(self, name, *a, **kw):
        self.calls.append((name, a, kw))
        if self.raise_session:
            self.raise_session = False
            raise server.SessionError("seat gone")
        return {"witnessed": self.witnessed,
                "weak_witnesses": self.weak_witnesses,
                "direction": self.direction,
                "elapsed_s": 0.1, "minor": 3,
                "verdict": "ok", "flag": True,
                "witness": {"mask": 1},
                "reply": {"object_id": 7, "flag": True,
                          "fragment": 0x90, "minor": 9,
                          "store_gold": -1}}

    def attack_witnessed(self, oid, timeout=6.0):
        return self._rec("attack", oid, timeout=timeout)

    def container_open_witnessed(self, oid, timeout=4.0):
        return self._rec("container", oid,
                         timeout=timeout)

    def container_page(self, forward):
        return self._rec("container_page", forward)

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
        return self._rec("store_close")

    def store_panel(self, minor, value):
        return self._rec("store_panel", minor, value)

    def store_identify_witnessed(self, item, timeout=4.0):
        self.calls.append(
            ("identify", (item,), {"timeout": timeout}))
        base = {"new_server_texts": [],
                "new_store_replies": [],
                "new_examine_replies": [],
                "item_present_before": False,
                "item_present_after": False,
                "ambient_traffic_seen": False,
                "traffic_seen": False}
        base.update(self.identify)
        return base

    def inventory_witnessed(self, action, item,
                            timeout=4.0, **kw):
        return self._rec("inventory", action, item,
                         timeout=timeout, **kw)

    def inventory_read(self, refresh=False, timeout=4.0):
        self.calls.append(("inventory_read", (),
                           {"refresh": refresh,
                            "timeout": timeout}))
        if not self.read_seen:
            return {"seen": False}
        return {"seen": True, "refreshed": True,
                "refreshed_tags": {"R": True, "I": True},
                "waited_s": 0.2,
                "tags": {
                    "R": {"items": [{
                        "object_id": 7, "name": "Sword",
                        "grid": [1, 2], "base_item": 5}],
                        "age_s": 3},
                    "I": None}}

    def inventory_toggle(self, item, swap):
        return self._rec("inventory_toggle", item, swap)

    def inventory_itemuse(self, item):
        return self._rec("inventory_itemuse", item)

    def gui_inventory(self, **kw):
        return self._rec("gui", **kw)

    def use_item(self, item, prop, sub, target, pos):
        self.calls.append(
            ("use_item", (item, prop, sub, target, pos),
             {}))
        if pos is not None:
            return {"position": pos,
                    "position_source": "explicit"}
        return {}


STUB = Stub()


def expect_bad(fn, args, needle, label):
    before = len(STUB.calls)
    try:
        fn(args)
    except server.ToolError as e:
        check(needle in str(e),
              f"{label}: refusal {e!r} lacks {needle!r}")
    else:
        check(False, f"{label}: accepted {args!r}")
    check(len(STUB.calls) == before,
          f"{label}: dispatched pre-refusal "
          f"{STUB.calls[before:]!r}")


def expect_ok(fn, args, needles, label, absent=()):
    res = fn(args)
    check(isinstance(res, dict)
          and res.get("isError") is False,
          f"{label}: result shape {res!r}")
    content = res.get("content") or []
    check(len(content) == 1
          and content[0].get("type") == "text",
          f"{label}: content shape {content!r}")
    text = content[0]["text"]
    for needle in needles:
        check(needle in text,
              f"{label}: text lacks {needle!r}: {text!r}")
    for needle in absent:
        check(needle not in text,
              f"{label}: text has {needle!r}: {text!r}")
    return text


def last_call(expected, label):
    check(bool(STUB.calls)
          and STUB.calls[-1] == expected,
          f"{label}: last call {STUB.calls[-1:]!r} "
          f"!= {expected!r}")


def test_harness():
    check(INVALID == 0x7F000000,
          "OBJECT_INVALID pinned at 0x7f000000")
    with open(os.path.realpath(__file__),
              encoding="utf-8") as f:
        tree = ast.parse(f.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check(bare == [], "zero bare asserts in this file")
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError as e:
        check(str(e) == "negative control",
              "check() raises with its label")
    else:
        check(False, "check(False) must raise")
    check(CHECKS[0] == before + 2,
          "negative control counted both checks")


def test_bad_legs():
    atk = server.tool_player_attack
    con = server.tool_player_container
    pik = server.tool_player_pickup
    sto = server.tool_player_store
    inv = server.tool_player_inventory
    oid_type = "needs integer 'object_id'"
    oid_range = "'object_id' must be a positive 32-bit"
    bad = [
        # attack oid spellings / bounds (class 5)
        (atk, {"object_id": True}, oid_type),
        (atk, {"object_id": 1.9}, oid_type),
        (atk, {"object_id": 0}, oid_range),
        (atk, {"object_id": -5}, oid_range),
        (atk, {"object_id": 2 ** 32}, oid_range),
        (atk, {}, oid_type),
        (atk, {"object_id": None}, oid_type),
        (atk, {"object_id": "garbage"}, oid_type),
        (atk, {"object_id": [7]}, oid_type),
        (atk, {"object_id": {"x": 1}}, oid_type),
        (atk, {"object_id": "\ud800"}, oid_type),
        # attack timeout matrix incl. hi=60 cap
        (atk, {"object_id": 7, "timeout": float("nan")},
         "player_attack timeout must be a finite number"),
        (atk, {"object_id": 7, "timeout": float("inf")},
         "player_attack timeout"),
        (atk, {"object_id": 7,
               "timeout": float("-inf")},
         "player_attack timeout"),
        (atk, {"object_id": 7, "timeout": True},
         "player_attack timeout"),
        (atk, {"object_id": 7, "timeout": -1},
         "player_attack timeout"),
        (atk, {"object_id": 7, "timeout": 61},
         "player_attack timeout"),
        (atk, {"object_id": 7, "timeout": "soon"},
         "player_attack timeout"),
        (atk, {"object_id": 7, "timeout": [1]},
         "player_attack timeout"),
        # container: oid, action, scope, timeout
        (con, {"object_id": True, "action": "open"},
         "player_container needs integer 'object_id'"),
        (con, {"action": "open"},
         "player_container needs integer 'object_id'"),
        (con, {"object_id": 7, "action": "bogus"},
         "'action' must be open / close / next"),
        (con, {"object_id": 7, "action": 0},
         "'action' must be open"),
        (con, {"action": "close", "object_id": 7},
         "for action 'close' does not take"),
        (con, {"action": "next", "object_id": 7},
         "for action 'next' does not take"),
        (con, {"object_id": 7, "timeout": -1},
         "player_container timeout"),
        (con, {"object_id": 7, "timeout": 61},
         "player_container timeout"),
        # pickup: item/container/grid/timeout, and the
        # ground-only semantic refusal (class 5)
        (pik, {"item_id": 1.9},
         "player_pickup needs integer 'item_id'"),
        (pik, {}, "player_pickup needs integer 'item_id'"),
        (pik, {"item_id": 7, "container_id": True},
         "needs integer 'container_id'"),
        (pik, {"item_id": 7, "container_id": 8},
         "player_pickup is ground items only"),
        (pik, {"item_id": 7, "container_id": 0},
         "'container_id' must be a positive 32-bit"),
        (pik, {"item_id": 7, "x": True, "y": 2},
         "player_pickup 'x' must be an integer"),
        (pik, {"item_id": 7, "x": 1.9, "y": 2},
         "player_pickup 'x' must be an integer"),
        (pik, {"item_id": 7, "x": 256, "y": 2},
         "player_pickup 'x' must be an integer 0..255"),
        (pik, {"item_id": 7, "x": -1, "y": 2},
         "player_pickup 'x' must be an integer 0..255"),
        (pik, {"item_id": 7, "x": 1, "y": 256},
         "player_pickup 'y' must be an integer 0..255"),
        (pik, {"item_id": 7, "timeout": float("nan")},
         "player_pickup timeout"),
        (pik, {"item_id": 7, "timeout": 61},
         "player_pickup timeout"),
        # store: action, scope, buy/sell/identify/panel
        (sto, {"item_id": 7},
         "player_store needs explicit 'action'"),
        (sto, {"action": "bogus", "item_id": 7},
         "'action' must be buy / sell / close"),
        (sto, {"action": "buy", "item_id": True},
         "player_store needs integer 'item_id'"),
        (sto, {"action": "buy", "item_id": 7,
               "target_id": 0},
         "'target_id' must be a positive 32-bit"),
        (sto, {"action": "buy", "item_id": 7,
               "target_id": True},
         "needs integer 'target_id'"),
        (sto, {"action": "buy", "item_id": 7, "x": 256},
         "player_store 'x' must be an integer 0..255"),
        (sto, {"action": "buy", "item_id": 7, "y": -1},
         "player_store 'y' must be an integer 0..255"),
        (sto, {"action": "buy", "item_id": 7,
               "timeout": 61},
         "player_store timeout"),
        (sto, {"action": "sell", "item_id": 1.9},
         "player_store needs integer 'item_id'"),
        (sto, {"action": "sell", "item_id": 7, "x": 1},
         "for action 'sell' does not take"),
        (sto, {"action": "close", "item_id": 7},
         "for action 'close' does not take"),
        (sto, {"action": "identify", "item_id": True},
         "player_store needs integer 'item_id'"),
        (sto, {"action": "panel", "minor": True},
         "player_store 'minor' must be an integer"),
        (sto, {"action": "panel", "minor": 3},
         "player_store 'minor' must be an integer 4..5"),
        (sto, {"action": "panel", "minor": 6},
         "player_store 'minor' must be an integer 4..5"),
        (sto, {"action": "panel", "minor": 4,
               "value": 256},
         "player_store 'value' must be an integer 0..255"),
        (sto, {"action": "panel", "minor": 5,
               "value": -1},
         "player_store 'value' must be an integer 0..255"),
        (sto, {"action": "panel", "item_id": 7},
         "for action 'panel' does not take"),
        # inventory: action/scope/read/gui
        (inv, {"item_id": 7},
         "player_inventory needs explicit 'action'"),
        (inv, {"action": "bogus", "item_id": 7},
         "'action' must be read / equip / drop"),
        (inv, {"action": "equip", "item_id": 7,
               "repository_id": 7},
         "for action 'equip' does not take"),
        (inv, {"action": "read", "refresh": "yes"},
         "player_inventory 'refresh' must be a boolean"),
        (inv, {"action": "read", "refresh": 1},
         "'refresh' must be a boolean"),
        (inv, {"action": "gui_close", "owner_id": 1.9},
         "needs integer 'owner_id'"),
        (inv, {"action": "gui_open", "owner_id": 0},
         "'owner_id' must be a positive 32-bit"),
        (inv, {"action": "gui_panel", "panel": 256},
         "'panel' must be an integer 0..255"),
        (inv, {"action": "gui_panel", "panel": -1},
         "'panel' must be an integer 0..255"),
        (inv, {"action": "gui_panel", "panel": True},
         "'panel' must be an integer"),
        (inv, {"action": "gui_panel", "flag": 1},
         "'flag' must be a boolean"),
        (inv, {"action": "gui_panel", "owner_id": 7},
         "for action 'gui_panel' does not take"),
        # inventory: equip/unequip/drop/toggle/etc.
        (inv, {"action": "equip", "item_id": 7,
               "slot": -1},
         "'slot' must be an integer 0..4294967295"),
        (inv, {"action": "equip", "item_id": 7,
               "slot": 2 ** 32},
         "'slot' must be an integer 0..4294967295"),
        (inv, {"action": "equip", "item_id": 7,
               "slot": True},
         "'slot' must be an integer"),
        (inv, {"action": "equip", "item_id": 7,
               "creature_id": True},
         "needs integer 'creature_id'"),
        (inv, {"action": "unequip", "item_id": 7,
               "x": 256},
         "'x' must be an integer 0..255"),
        (inv, {"action": "unequip", "item_id": 7,
               "creature_id": 0},
         "'creature_id' must be a positive 32-bit"),
        (inv, {"action": "drop", "item_id": 1.9},
         "needs integer 'item_id'"),
        (inv, {"action": "drop", "item_id": 7,
               "x": float("inf"), "y": 0.0, "z": 0.0},
         "'x' must be a finite number"),
        (inv, {"action": "drop", "item_id": 7,
               "y": True},
         "'y' must be a finite number"),
        (inv, {"action": "drop", "item_id": 7,
               "z": float("nan")},
         "'z' must be a finite number"),
        (inv, {"action": "toggle", "item_id": 7,
               "swap_id": True},
         "needs integer 'swap_id'"),
        (inv, {"action": "toggle", "item_id": 7,
               "swap_id": 0},
         "'swap_id' must be a positive 32-bit"),
        (inv, {"action": "learn_scroll", "item_id": 1.9},
         "needs integer 'item_id'"),
        (inv, {"action": "itemuse", "item_id": True},
         "needs integer 'item_id'"),
        # inventory: repository_move
        (inv, {"action": "repository_move", "item_id": 7,
               "repository_id": True, "x": 1, "y": 2},
         "needs integer 'repository_id'"),
        (inv, {"action": "repository_move", "item_id": 7,
               "x": 1, "y": 2},
         "repository_move needs 'repository_id'"),
        (inv, {"action": "repository_move", "item_id": 7,
               "repository_id": INVALID, "x": 1.9,
               "y": 2},
         "'x' must be an integer"),
        (inv, {"action": "repository_move", "item_id": 7,
               "repository_id": INVALID, "x": 1,
               "y": 256},
         "'y' must be an integer 0..255"),
        (inv, {"action": "repository_move", "item_id": 7,
               "repository_id": INVALID, "x": 1, "y": 2,
               "timeout": float("nan")},
         "player_inventory timeout"),
        (inv, {"action": "repository_move", "item_id": 7,
               "repository_id": INVALID, "x": 1, "y": 2,
               "timeout": 61},
         "player_inventory timeout"),
        # inventory: use_item property/sub/target/position
        (inv, {"action": "use_item", "item_id": 7,
               "property_index": True},
         "'property_index' must be an integer"),
        (inv, {"action": "use_item", "item_id": 7,
               "property_index": -1},
         "'property_index' must be an integer 0..255"),
        (inv, {"action": "use_item", "item_id": 7,
               "property_index": 1.5},
         "'property_index' must be an integer"),
        # BYTE wire field: 256 passed the tool (lo=0
        # only) and died in the protocol builder;
        # refuse pre-send (2026-12-16).
        (inv, {"action": "use_item", "item_id": 7,
               "property_index": 256},
         "'property_index' must be an integer 0..255"),
        (inv, {"action": "use_item", "item_id": 7,
               "subproperty": 256},
         "'subproperty' must be an integer 0..255"),
        (inv, {"action": "use_item", "item_id": 7,
               "subproperty": True},
         "'subproperty' must be an integer"),
        (inv, {"action": "use_item", "item_id": 7,
               "target_id": True},
         "needs integer 'target_id'"),
        (inv, {"action": "use_item", "item_id": 7,
               "target_id": 0},
         "'target_id' must be a positive 32-bit"),
        (inv, {"action": "use_item", "item_id": 7,
               "position": [True, 0.0, 0.0]},
         "'position' must be [x, y, z] finite numbers"),
        (inv, {"action": "use_item", "item_id": 7,
               "position": "123"},
         "'position' must be [x, y, z] numbers"),
        (inv, {"action": "use_item", "item_id": 7,
               "position": [1.0, 2.0]},
         "'position' must be [x, y, z] numbers"),
        (inv, {"action": "use_item", "item_id": 7,
               "position": [float("nan"), 0.0, 0.0]},
         "'position' must be [x, y, z] finite numbers"),
        (inv, {"action": "use_item", "item_id": 7,
               "position": [None, 0.0, 0.0]},
         "'position' must be [x, y, z] finite numbers"),
        (inv, {"action": "use_item", "item_id": 7,
               "position": [float("inf"), 0.0, 0.0]},
         "'position' must be [x, y, z] finite numbers"),
    ]
    for i, (fn, args, needle) in enumerate(bad):
        expect_bad(fn, args, needle,
                   f"bad[{i}] {fn.__name__} {args!r}")
    check(STUB.calls == [],
          f"no bad leg dispatched: {STUB.calls!r}")


def test_positive_legs():
    atk = server.tool_player_attack
    con = server.tool_player_container
    pik = server.tool_player_pickup
    sto = server.tool_player_store
    inv = server.tool_player_inventory

    # attack: explicit, string oid + timeout=0 stays 0,
    # 2**32-1 boundary, default 6, cap 60 legal.
    expect_ok(atk, {"object_id": 7, "timeout": 10.0},
              ["Attack queued", "target object 0x00000007",
               "Queue witness", "mask 0x01",
               "arrived within 0.1 s"], "attack explicit")
    last_call(("attack", (7,), {"timeout": 10.0}),
              "attack explicit call")
    expect_ok(atk, {"object_id": "7", "timeout": 0},
              ["target object 0x00000007"],
              "attack string oid timeout 0")
    last_call(("attack", (7,), {"timeout": 0.0}),
              "timeout=0 stays 0, not the 6 s default")
    expect_ok(atk, {"object_id": 2 ** 32 - 1},
              ["target object 0xffffffff"],
              "attack oid ceiling")
    last_call(("attack", (2 ** 32 - 1,),
               {"timeout": 6.0}), "attack default timeout")
    expect_ok(atk, {"object_id": 7, "timeout": 60},
              ["Queue witness"], "attack timeout cap legal")
    last_call(("attack", (7,), {"timeout": 60.0}),
              "attack timeout 60 call")

    # container full action matrix, default open.
    expect_ok(con, {"object_id": 7},
              ["Container open sent (wire 25/1, object "
               "0x00000007)", "Status reply (25, 1)",
               "flag=True", "fragment 0x90"],
              "container default open")
    last_call(("container", (7,), {"timeout": 4.0}),
              "container default timeout")
    expect_ok(con, {"action": "close"},
              ["Container close sent",
               "object 0x7f000000", "Status reply"],
              "container close")
    last_call(("container", (INVALID,),
               {"timeout": 4.0}), "container close call")
    expect_ok(con, {"action": "next"},
              ["Container page next sent (wire 25/2)"],
              "container next")
    last_call(("container_page", (True,), {}),
              "container next call")
    expect_ok(con, {"action": "previous"},
              ["Container page previous sent (wire 25/3)"],
              "container previous")
    last_call(("container_page", (False,), {}),
              "container previous call")

    # pickup: explicit grid no warning, omitted grid
    # warns, explicit INVALID container, default 8.
    expect_ok(pik, {"item_id": 7, "x": 0, "y": 0},
              ["Pickup sent (wire 12/5, item 0x00000007, "
               "container 0x7f000000, grid 0,0)",
               "Pickup reply (12, 5)", "flag=True"],
              "pickup explicit", absent=["WARNING"])
    last_call(("pickup", (7, INVALID, 0, 0),
               {"timeout": 8.0}),
              "pickup defaults INVALID container, 8 s")
    expect_ok(pik, {"item_id": 7,
                    "container_id": INVALID},
              ["WARNING: x/y omitted",
               "defaulted to (0, 0)"],
              "pickup omitted grid warns")
    last_call(("pickup", (7, INVALID, 0, 0),
               {"timeout": 8.0}), "pickup omitted call")
    expect_ok(pik, {"item_id": "7", "x": 255, "y": 255,
                    "timeout": 60},
              ["grid 255,255"], "pickup BYTE ceiling")
    last_call(("pickup", (7, INVALID, 255, 255),
               {"timeout": 60.0}), "pickup ceiling call")

    # store full action matrix.
    expect_ok(sto, {"action": "buy", "item_id": 7,
                    "x": 1, "y": 2, "target_id": 9},
              ["Store buy sent (wire 7/1, grid 1,2, "
               "target 0x00000009", "Confirm reply (7, 3)",
               "store gold=-1", "direction=buy"],
              "store buy explicit", absent=["WARNING"])
    last_call(("buy", (7, 1, 2, 9), {"timeout": 4.0}),
              "store buy call, default timeout")
    expect_ok(sto, {"action": "buy", "item_id": 7},
              ["WARNING: x/y omitted",
               "target 0x7f000000"],
              "store buy omitted warns")
    last_call(("buy", (7, 0, 0, INVALID),
               {"timeout": 4.0}),
              "store buy INVALID target default")
    expect_ok(sto, {"action": "sell", "item_id": 7},
              ["Store sell sent (wire 7/2",
               "Confirm reply (7, 3)"],
              "store sell", absent=["WARNING"])
    last_call(("sell", (7,), {"timeout": 4.0}),
              "store sell call")
    expect_ok(sto, {"action": "close"},
              ["Store close sent (wire 7/6)."],
              "store close")
    last_call(("store_close", (), {}), "store close call")
    expect_ok(sto, {"action": "panel"},
              ["Store panel selector sent (wire 7/4, "
               "value 0"], "store panel defaults")
    last_call(("store_panel", (4, 0), {}),
              "store panel default call")
    expect_ok(sto, {"action": "panel", "minor": 5,
                    "value": 255},
              ["wire 7/5, value 255"],
              "store panel ceiling")
    last_call(("store_panel", (5, 255), {}),
              "store panel ceiling call")
    expect_ok(sto, {"action": "identify", "item_id": 7},
              ["Store identify sent (wire 7/7",
               "watched the full 4 s window",
               "before=False after=False",
               "No item-bound traffic"],
              "store identify quiet")
    last_call(("identify", (7,), {"timeout": 4.0}),
              "store identify call")
    STUB.identify = {
        "new_server_texts": [
            {"feedback_id": 55, "feedback_name": "heal",
             "text": "done"}],
        "new_store_replies": [
            {"major": 7, "minor": 3, "parsed": "ok"}],
        "item_present_before": True,
        "item_present_after": True,
        "ambient_traffic_seen": True,
        "traffic_seen": True}
    expect_ok(sto, {"action": "identify", "item_id": 7},
              ["Server text feedback 55 heal: done",
               "Store reply (7, 3): 'ok'",
               "before=True after=True",
               "Ambient traffic",
               "Item-bound traffic in the window",
               "NOT a success witness"],
              "store identify traffic")
    STUB.identify = {}

    # inventory full action matrix.
    expect_ok(inv, {"action": "read"},
              ["[R inventory] (1 items, streamed 3 s ago):",
               "- item 7 'Sword' grid (1, 2) base_item 5",
               "[I equipped slots] not streamed yet."],
              "inventory read", absent=["Refresh"])
    last_call(("inventory_read", (),
               {"refresh": False, "timeout": 4.0}),
              "inventory read call, default timeout")
    expect_ok(inv, {"action": "read", "refresh": True},
              ["Refresh gui_close -> gui_open: full R/I "
               "re-send landed in 0.2 s."],
              "inventory read refresh")
    last_call(("inventory_read", (),
               {"refresh": True, "timeout": 4.0}),
              "inventory read refresh call")
    STUB.read_seen = False
    expect_ok(inv, {"action": "read"},
              ["Inventory not streamed yet",
               "not an empty inventory"],
              "inventory read unseen")
    STUB.read_seen = True
    expect_ok(inv, {"action": "equip", "item_id": 7,
                    "slot": 4, "creature_id": 9},
              ["Inventory equip sent (item 0x00000007",
               "Reply (12, 3)", "verdict=ok", "flag=True"],
              "inventory equip", absent=["WARNING"])
    last_call(("inventory", ("equip", 7),
               {"timeout": 4.0, "slot": 4,
                "creature_id": 9}), "equip call")
    expect_ok(inv, {"action": "equip", "item_id": 7},
              ["WARNING: slot omitted",
               "defaulted to slot 0"],
              "inventory equip omitted slot warns")
    last_call(("inventory", ("equip", 7),
               {"timeout": 4.0}), "equip omitted call")
    expect_ok(inv, {"action": "drop", "item_id": 7,
                    "x": 1.5, "y": 2.5, "z": 0.0},
              ["Inventory drop sent", "Reply (12, 3)"],
              "inventory drop")
    last_call(("inventory", ("drop", 7),
               {"timeout": 4.0, "x": 1.5, "y": 2.5,
                "z": 0.0}), "drop call")
    expect_ok(inv, {"action": "unequip", "item_id": 7,
                    "x": 1, "y": 2, "creature_id": 9},
              ["Inventory unequip sent"],
              "inventory unequip", absent=["WARNING"])
    last_call(("inventory", ("unequip", 7),
               {"timeout": 4.0, "x": 1, "y": 2,
                "creature_id": 9}), "unequip call")
    expect_ok(inv, {"action": "unequip", "item_id": 7},
              ["WARNING: x/y omitted"],
              "inventory unequip omitted grid warns")
    expect_ok(inv, {"action": "repository_move",
                    "item_id": 7,
                    "repository_id": INVALID,
                    "x": 1, "y": 2, "timeout": 10.0},
              ["Inventory repository_move sent",
               "Reply (12, 3)"],
              "repository_move", absent=["WARNING"])
    last_call(("inventory", ("repository_move", 7),
               {"timeout": 10.0,
                "repository_id": INVALID,
                "x": 1, "y": 2}), "repository_move call")
    expect_ok(inv, {"action": "repository_move",
                    "item_id": 7,
                    "repository_id": INVALID},
              ["WARNING: x/y omitted",
               "destination grid defaulted to (0, 0)"],
              "repository_move omitted grid warns")
    expect_ok(inv, {"action": "learn_scroll",
                    "item_id": 7},
              ["Inventory learn_scroll sent"],
              "learn_scroll")
    last_call(("inventory", ("learn_scroll", 7),
               {"timeout": 4.0}), "learn_scroll call")
    expect_ok(inv, {"action": "toggle", "item_id": 7,
                    "swap_id": 9},
              ["Equip/unequip toggle sent (wire 12/11"],
              "toggle with swap")
    last_call(("inventory_toggle", (7, 9), {}),
              "toggle swap call")
    expect_ok(inv, {"action": "toggle", "item_id": 7},
              ["Equip/unequip toggle sent"],
              "toggle no swap")
    last_call(("inventory_toggle", (7, None), {}),
              "toggle no-swap call")
    expect_ok(inv, {"action": "itemuse", "item_id": 7},
              ["Itemuse script sent (wire 12/12"],
              "itemuse")
    last_call(("inventory_itemuse", (7,), {}),
              "itemuse call")
    # property_index 0 (trap-kit form) and the BYTE
    # ceiling 255 stay legal; target preserved.
    expect_ok(inv, {"action": "use_item", "item_id": 7,
                    "property_index": 0,
                    "position": [1.0, 2.0, 0.0]},
              ["UseItem sent (wire 6/9, item 0x00000007, "
               "property 0", "Position (1.0, 2.0, 0.0) "
               "(explicit)"],
              "use_item property 0")
    last_call(("use_item",
               (7, 0, None, None, (1.0, 2.0, 0.0)), {}),
              "use_item 0 call")
    expect_ok(inv, {"action": "use_item", "item_id": 7,
                    "property_index": 255,
                    "subproperty": 3, "target_id": 9,
                    "position": [1.0, 2.0, 0.0]},
              ["property 255", "Target preserved"],
              "use_item property 255 target")
    last_call(("use_item",
               (7, 255, 3, 9, (1.0, 2.0, 0.0)), {}),
              "use_item 255 call")
    expect_ok(inv, {"action": "gui_open", "owner_id": 9},
              ["GuiInventory open sent (wire 13/1, owner "
               "0x00000009"], "gui_open")
    last_call(("gui", (), {"open_": True, "owner_id": 9}),
              "gui_open call")
    expect_ok(inv, {"action": "gui_close"},
              ["GuiInventory close sent",
               "owner 0x7f000000"], "gui_close default")
    last_call(("gui", (),
               {"open_": False, "owner_id": INVALID}),
              "gui_close call")
    expect_ok(inv, {"action": "gui_panel", "panel": 255,
                    "flag": True},
              ["GuiInventory panel sent (wire 13/2, "
               "panel 255"], "gui_panel ceiling")
    last_call(("gui", (), {"panel": 255, "flag": True}),
              "gui_panel call")
    expect_ok(inv, {"action": "gui_panel"},
              ["panel 0"], "gui_panel defaults")
    last_call(("gui", (), {"panel": 0, "flag": False}),
              "gui_panel default call")


def test_witness_modes():
    atk = server.tool_player_attack
    con = server.tool_player_container
    pik = server.tool_player_pickup
    sto = server.tool_player_store
    inv = server.tool_player_inventory
    STUB.witnessed = False
    STUB.weak_witnesses = [{
        "mask": 2, "actor_oid": 9,
        "evidence": "action-state only"}]
    expect_ok(atk, {"object_id": 7},
              ["Weak evidence only (not a queue witness)",
               "mask 0x02", "actor 0x00000009",
               "action-state only"],
              "attack weak witness",
              absent=["Queue witness:"])
    STUB.weak_witnesses = []
    expect_ok(atk, {"object_id": 7, "timeout": 2.5},
              ["No queue witness within 2.5 s",
               "not proof of failure"],
              "attack no witness")
    expect_ok(con, {"object_id": 7},
              ["No (25, 1) status reply within 4 s",
               "not proof of failure"],
              "container no witness")
    expect_ok(pik, {"item_id": 7, "x": 0, "y": 0},
              ["No (12, 5) reply within 8 s",
               "Not proof of failure"],
              "pickup no witness")
    expect_ok(sto, {"action": "buy", "item_id": 7,
                    "x": 0, "y": 0},
              ["No (7, 3) confirm within 4 s"],
              "store buy no witness")
    expect_ok(inv, {"action": "repository_move",
                    "item_id": 7,
                    "repository_id": INVALID,
                    "x": 1, "y": 2},
              ["No mirrored reply within 4 s",
               "not proof of failure"],
              "inventory no witness")
    STUB.witnessed = True
    # SessionError from the seat wraps as ToolError
    # with the seat message, after exactly one call.
    STUB.raise_session = True
    before = len(STUB.calls)
    try:
        atk({"object_id": 7})
    except server.ToolError as e:
        check(str(e) == "seat gone",
              f"session wrap message {e!r}")
    else:
        check(False, "SessionError must wrap")
    check(len(STUB.calls) == before + 1,
          "session leg dispatched exactly once")


def main():
    test_harness()
    orig = server.CTX.player
    server.CTX.player = STUB
    try:
        test_bad_legs()
        test_positive_legs()
        test_witness_modes()
    finally:
        server.CTX.player = orig
    check(server.CTX.player is orig,
          "CTX.player restored")
    print("test_capstone_verb_validators: ok "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
