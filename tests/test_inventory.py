#!/usr/bin/env python3
"""Inventory lane test (census #42, audit #486): equip/
drop/unequip/repository-move/toggle/itemuse/learn-scroll/
gui/use-item builders pinned from the server binary
(INTERACT.md inventory pass), reply parsers and their
malformed matrices, the session witness machinery driven
by synthetic reply frames (confirmed and cancelled
verdicts, stale and wrong-oid replies), inventory read,
and the tool against a stub session (confirmed,
cancelled, unwitnessed, error, and guard rendering).

Run: python3 tests/test_inventory.py
Verdict is an explicit counter + sys.exit, so it
survives python3 -O (bare asserts would vanish, #486).
Session sends are pinned to golden hex and exact queue
lengths, not compared against the builders that made
them, so a builder regression cannot pass both legs.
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
CHECKS = 0
FAILURES = []


def check(cond, label, detail=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILURES.append(label)
        print("FAIL %s %r" % (label, detail))


def check_eq(got, want, label):
    check(got == want, label, (got, want))


def expect_raises(fn, exc, substr, label):
    try:
        fn()
    except exc as e:
        check(substr in str(e), label + " message",
              (substr, str(e)))
    except Exception as e:  # noqa: BLE001
        check(False, label + " exc type",
              (type(e).__name__, str(e)))
    else:
        check(False, label + " raised", "no exception")


def reply_frame(minor, body, major=0x0C, declared=None,
                direction=b"P"):
    if declared is None:
        declared = 2 + 4 + len(body)
    return (direction + bytes([major, minor])
            + struct.pack("<I", declared) + body)


EQUIP_BODY = struct.pack("<II", ITEM, 4) + bytes([0x90])
OID_BODY = struct.pack("<I", ITEM) + bytes([0x90])
OID_CANCEL = struct.pack("<I", ITEM) + bytes([0x80])

# Golden wire bytes, independent of the builders.
G_EQUIP = "700c0113000000e95200000000007f0400000000"
G_DROP = "700c0317000000e95200000000803f000000400000404000"
G_DROP_OWN = "700c0317000000e9520000000020410000a0410000000000"
G_UNEQUIP = "700c0711000000e95200000000007f010200"
G_REPO = "700c0911000000e952000034120000010200"
G_TOGGLE = "700c0b0b000000e952000080"
G_TOGGLE_SWAP = "700c0b0f000000e95200003412000090"
G_ITEMUSE = "700c0c0b000000e952000000"
G_LEARN = "700c0d0b000000e952000000"
G_GUI_OPEN = "700d010b0000000000007f90"
G_GUI_CLOSE = "700d010b0000000000007f80"
G_GUI_OWNER = "700d010b0000003412000090"
G_PANEL = "700d02080000000290"
G_USE_POS = "70060918000000e952000001000058420000084200000000c4"
G_USE_FULL = ("7006091d000000e9520000010234120000"
              "0000803f0000004000004040dc")
G_USE_TARGET = "70060910000000e95200000034120000c8"


class StubPlayer:
    """Tool stub with selectable witnessed/read outcomes."""

    def __init__(self, mode="ok"):
        self.calls = []
        self.mode = mode

    def inventory_witnessed(self, action, item,
                            timeout=4.0, **kw):
        self.calls.append((action, item, timeout, kw))
        if self.mode == "unwit":
            return {"witnessed": False, "minor": None,
                    "reply": None, "verdict": None,
                    "flag": None, "elapsed_s": 4.0}
        if self.mode == "cancel":
            return {"witnessed": True, "minor": 2,
                    "reply": {"object_id": item, "slot": 9},
                    "verdict": "cancelled", "flag": False,
                    "elapsed_s": 0.25}
        if self.mode == "err":
            raise SessionError(
                "cannot loot while session is disconnected")
        return {"witnessed": True, "minor": 1,
                "reply": {"object_id": item, "slot": 4},
                "verdict": "confirmed", "flag": True,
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
                else None,
                "position_source": "explicit" if position
                else "target_only",
                "target_id": target,
                "target_discarded": False}

    def gui_inventory(self, open_=True,
                      owner_id=OBJECT_INVALID,
                      panel=None, flag=False):
        self.calls.append(
            ("gui", open_, owner_id, panel, flag))

    def inventory_read(self, refresh=False, timeout=4.0):
        self.calls.append(("read", refresh, timeout))
        if self.mode == "unseen":
            return {"seen": False, "refreshed": False,
                    "waited_s": 0.0, "tags": {}}
        if self.mode == "partial":
            return {"seen": True, "refreshed": False,
                    "refreshed_tags": {"R": True, "I": False},
                    "waited_s": 4.0,
                    "tags": {"R": {"age_s": 0.5, "items": [
                        {"object_id": 9001, "name": "Helm",
                         "grid": [1, 2], "base_item": 17}]}}}
        return {"seen": True, "refreshed": refresh,
                "refreshed_tags": {"R": True, "I": True},
                "waited_s": 0.1,
                "tags": {
                    "R": {"age_s": 1.0, "items": [
                        {"object_id": 9001,
                         "name": "Inventory Helm",
                         "grid": [1, 2],
                         "base_item": 17}]},
                    "I": {"age_s": 2.0, "items": [
                        {"object_id": 9003,
                         "name": None,
                         "slot_mask": 1,
                         "base_item": None}]}}}


def with_stub(fn, mode="ok"):
    stub = StubPlayer(mode)
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        fn(stub)
    finally:
        server.CTX.player = orig


def make_sess():
    """Fresh in-world-stubbed session per leg group, so
    no leg inherits another leg state (#486 class 5)."""
    sess = PlayerSession()
    sess._check_in_world = lambda what: None
    queued = []
    sess._raw_queue.put = queued.append
    return sess, queued


def deliver(sess, frame, delay=0.05):
    def run():
        time.sleep(delay)
        sess._record_loot(frame)
    threading.Thread(target=run, daemon=True).start()


def check_elapsed(res, lo, hi, label):
    check(lo <= res["elapsed_s"] < hi, label + " elapsed",
          res["elapsed_s"])


def builders():
    check_eq(build_inventory_equip(ITEM, 4).hex(), G_EQUIP,
             "equip golden")
    check_eq(build_inventory_drop(ITEM, 1.0, 2.0, 3.0).hex(),
             G_DROP, "drop golden")
    check_eq(build_inventory_unequip(ITEM, 1, 2).hex(),
             G_UNEQUIP, "unequip golden")
    check_eq(build_inventory_repository_move(
        ITEM, 0x1234, 1, 2).hex(), G_REPO, "repo golden")
    check_eq(build_inventory_toggle(ITEM).hex(), G_TOGGLE,
             "toggle golden")
    check_eq(build_inventory_toggle(ITEM, 0x1234).hex(),
             G_TOGGLE_SWAP, "toggle swap golden")
    check_eq(build_inventory_itemuse(ITEM).hex(), G_ITEMUSE,
             "itemuse golden")
    check_eq(build_inventory_learn_scroll(ITEM).hex(),
             G_LEARN, "learn golden")
    check_eq(build_gui_inventory_open().hex(), G_GUI_OPEN,
             "gui open golden")
    check_eq(build_gui_inventory_open(False).hex(),
             G_GUI_CLOSE, "gui close golden")
    check_eq(build_gui_inventory_open(True, 0x1234).hex(),
             G_GUI_OWNER, "gui owner golden")
    check_eq(build_gui_inventory_panel(2, True).hex(),
             G_PANEL, "panel golden")
    check_eq(build_gui_inventory_panel(0, False).hex(),
             "700d02080000000080", "panel low golden")
    check_eq(build_gui_inventory_panel(255, True).hex(),
             "700d0208000000ff90", "panel high golden")
    # use_item position REQUIRED (2026-12-11 root cause:
    # omitted = Vector (0,0,0), cast queued behind a walk
    # to the origin). Own-feet form pinned exact:
    check_eq(build_input_use_item(
        ITEM, 1, position=(54.0, 34.0, 0.0)).hex(),
        G_USE_POS, "use_item own-feet golden")
    check_eq(build_input_use_item(
        ITEM, 1, 2, 0x1234, (1.0, 2.0, 3.0)).hex(),
        G_USE_FULL, "use_item full golden")
    check_eq(build_input_use_item(
        ITEM, 0, target_id=0x1234).hex(),
        G_USE_TARGET, "use_item target-only golden")
    # Builder oid contract: 0 and -1 pack (the tool layer
    # refuses them for item_id, pinned in tool_guards).
    check_eq(build_inventory_equip(0, 4).hex(),
             "700c0113000000000000000000007f0400000000",
             "equip item 0 builder packs")
    check_eq(build_inventory_equip(-1, 4).hex(),
             "700c0113000000ffffffff0000007f0400000000",
             "equip item -1 builder packs")

    # fragment byte: top 3 bits are the bit count 3+n,
    # BOOLs from mask 0x10. The old 0x80 gui_open read
    # as BOOL false = close.
    for bools, want in (([True], 0x90), ([False], 0x80),
                        ([False, True], 0xA8),
                        ([True, True, True], 0xDC),
                        ([], 0x60), ([True] * 5, 0x1F)):
        check_eq(fragment_byte(bools), want,
                 "fragment %r" % (bools,))

    # Refusal matrix: exception type and message pinned,
    # so a guard raising for the wrong reason fails.
    nan, inf = float("nan"), float("inf")
    cases = [
        (lambda: build_input_use_item(ITEM, 1),
         "position is required for targetless"),
        (lambda: build_input_use_item(
            ITEM, 1, position=(1.0, 2.0)),
         "position must be [x, y, z]"),
        (lambda: build_inventory_drop(ITEM),
         "missing"),  # TypeError, checked below by type
        (lambda: build_inventory_equip(ITEM, -1),
         "slot must be 0..4294967295, got -1"),
        (lambda: build_inventory_equip(ITEM, 2 ** 32),
         "slot must be 0..4294967295"),
        (lambda: build_inventory_equip(ITEM, True),
         "slot must be 0..4294967295, got True"),
        (lambda: build_inventory_equip(-2, 4),
         "item_id must be an object id -1..4294967295"),
        (lambda: build_inventory_equip(2 ** 32, 4),
         "item_id must be an object id"),
        (lambda: build_inventory_equip(True, 4),
         "item_id must be an object id"),
        (lambda: build_inventory_equip("x", 4),
         "item_id must be an object id"),
        (lambda: build_inventory_drop(ITEM, nan, 2, 3),
         "x must be a finite number"),
        (lambda: build_inventory_drop(ITEM, 1, inf, 3),
         "y must be a finite number"),
        (lambda: build_inventory_drop(ITEM, "1", 2, 3),
         "x must be a finite number"),
        (lambda: build_inventory_drop(ITEM, True, 2, 3),
         "x must be a finite number, got True"),
        (lambda: build_inventory_drop(ITEM, 1e300, 2, 3),
         "x is outside FLOAT range"),
        (lambda: build_inventory_unequip(ITEM, 256, 2),
         "x must be a byte 0..255, got 256"),
        (lambda: build_inventory_unequip(ITEM, 1, -1),
         "y must be a byte 0..255, got -1"),
        (lambda: build_inventory_repository_move(
            ITEM, 0x1234, 256, 2),
         "x must be a byte 0..255"),
        (lambda: build_inventory_toggle(ITEM, False),
         "swap_id must be an object id"),
        (lambda: build_inventory_toggle(ITEM, -2),
         "swap_id must be an object id"),
        (lambda: build_inventory_itemuse(-2),
         "item_id must be an object id"),
        (lambda: build_inventory_learn_scroll("x"),
         "item_id must be an object id"),
        (lambda: build_gui_inventory_open(1),
         "fragment_byte entries must be bools"),
        (lambda: build_gui_inventory_open("yes"),
         "fragment_byte entries must be bools"),
        (lambda: build_gui_inventory_open(True, -2),
         "owner_id must be an object id"),
        (lambda: build_gui_inventory_panel(256, True),
         "panel must be a byte 0..255, got 256"),
        (lambda: build_gui_inventory_panel(-1, True),
         "panel must be a byte 0..255, got -1"),
        (lambda: build_gui_inventory_panel(2, 1),
         "fragment_byte entries must be bools"),
        (lambda: build_input_use_item(
            ITEM, 256, position=(1, 2, 3)),
         "property_index must be a byte 0..255"),
        (lambda: build_input_use_item(
            ITEM, 1, 256, None, (1, 2, 3)),
         "subproperty must be a byte 0..255"),
        (lambda: build_input_use_item(ITEM, 1, None, False),
         "target_id must be an object id"),
        (lambda: build_input_use_item(
            ITEM, 1, position=(nan, 2, 3)),
         "position[0] must be a finite number"),
        (lambda: build_input_use_item(
            ITEM, 1, position="123"),
         "position must be [x, y, z]"),
        (lambda: build_input_use_item(
            ITEM, 1, position=(True, 2, 3)),
         "position[0] must be a finite number"),
        (lambda: fragment_byte([True] * 6),
         "fragment_byte holds <= 5 BOOLs"),
        (lambda: fragment_byte([1]),
         "fragment_byte entries must be bools"),
        (lambda: fragment_byte(["x"]),
         "fragment_byte entries must be bools"),
        (lambda: fragment_byte("ab"),
         "fragment_byte takes an iterable of bools"),
        (lambda: fragment_byte(None),
         "fragment_byte takes an iterable of bools"),
        (lambda: fragment_byte(b"\x01"),
         "fragment_byte takes an iterable of bools"),
    ]
    for i, (fn, substr) in enumerate(cases):
        exc = TypeError if substr == "missing" else ValueError
        expect_raises(fn, exc, substr, "builder refusal %d" % i)


def parsers():
    parsed = parse_inventory_equip_reply(EQUIP_BODY)
    check_eq(parsed, {"object_id": ITEM, "flag": True,
                      "fragment": 0x90, "slot": 4,
                      "raw": EQUIP_BODY.hex()},
             "equip reply exact")
    check_eq(parse_inventory_equip_reply(
        EQUIP_BODY[:8] + b"\x80")["flag"], False,
        "equip reply flag false")
    check_eq(parse_inventory_equip_reply(
        struct.pack("<II", ITEM, 0) + b"\x90")["slot"], 0,
        "equip reply slot 0")
    check_eq(parse_inventory_equip_reply(
        struct.pack("<II", ITEM, 0xFFFFFFFF)
        + b"\x90")["slot"], 0xFFFFFFFF,
        "equip reply slot max")
    check_eq(parse_inventory_equip_reply(
        bytearray(EQUIP_BODY)), parsed,
        "equip reply bytearray")
    for label, bad in (
            ("empty", b""), ("trunc8", EQUIP_BODY[:8]),
            ("trunc4", EQUIP_BODY[:4]),
            ("trailing", EQUIP_BODY + b"\x00"),
            ("frag00", EQUIP_BODY[:8] + b"\x00"),
            ("fragff", EQUIP_BODY[:8] + b"\xff"),
            ("frag2bool", EQUIP_BODY[:8] + b"\xa8"),
            ("str", "x"), ("none", None), ("int", 5)):
        check_eq(parse_inventory_equip_reply(bad), None,
                 "equip reply none " + label)
    flag = parse_oid_flag_reply(OID_BODY)
    check_eq(flag, {"object_id": ITEM, "flag": True,
                    "fragment": 0x90, "raw": OID_BODY.hex()},
             "oid flag exact")
    check_eq(parse_oid_flag_reply(OID_CANCEL)["flag"], False,
             "oid flag false")
    check_eq(parse_oid_flag_reply(bytearray(OID_BODY)), flag,
             "oid flag bytearray")
    for label, bad in (
            ("empty", b""), ("trunc4", OID_BODY[:4]),
            ("trailing", OID_BODY + b"\x00"),
            ("frag00", OID_BODY[:4] + b"\x00"),
            ("fragff", OID_BODY[:4] + b"\xff"),
            ("str", "x"), ("none", None)):
        check_eq(parse_oid_flag_reply(bad), None,
                 "oid flag none " + label)


def dispatch():
    # Malformed-frame dispatch through _record_loot.
    sess, _q = make_sess()
    legs = [
        ("good", reply_frame(0x01, EQUIP_BODY), 1, ITEM),
        ("lenlie-short",
         reply_frame(0x01, EQUIP_BODY, declared=6), 1, None),
        ("lenlie-long",
         reply_frame(0x01, EQUIP_BODY, declared=999), 0, None),
        ("wrong-major",
         reply_frame(0x01, EQUIP_BODY, major=0x0D), 0, None),
        ("unknown-minor", reply_frame(0x63, EQUIP_BODY),
         0, None),
        ("client-dir",
         reply_frame(0x01, EQUIP_BODY, direction=b"p"),
         0, None),
        ("trunc-body", reply_frame(0x01, EQUIP_BODY[:8]),
         1, None),
        ("trailing-garbage",
         reply_frame(0x01, EQUIP_BODY) + b"\x00\x00", 1, ITEM),
    ]
    for label, frame, want_new, want_oid in legs:
        before = len(sess.loot_events)
        sess._record_loot(frame)
        check_eq(len(sess.loot_events) - before, want_new,
                 "dispatch " + label + " count")
        if want_new:
            parsed = sess.loot_events[-1]["parsed"]
            got = parsed["object_id"] if parsed else None
            check_eq(got, want_oid,
                     "dispatch " + label + " oid")
    # A malformed reply never witnesses.
    sess, queued = make_sess()
    deliver(sess, reply_frame(0x01, EQUIP_BODY[:8]))
    res = sess.inventory_witnessed(
        "equip", ITEM, timeout=0.3, slot=4)
    check_eq(res["witnessed"], False,
             "malformed reply unwitnessed")
    check_eq(len(res["other_replies"]), 1,
             "malformed reply in other_replies")
    check_eq(res["other_replies"][0]["parsed"], None,
             "malformed reply parsed none")
    check_eq([f.hex() for f in queued], [G_EQUIP],
             "malformed leg exact queue")
    check_elapsed(res, 0.25, 1.3, "malformed leg")


def witness():
    # Equip confirmed: exact queue, verdict, flag, elapsed.
    sess, queued = make_sess()
    deliver(sess, reply_frame(0x01, EQUIP_BODY))
    res = sess.inventory_witnessed(
        "equip", ITEM, timeout=2.0, slot=4)
    check_eq(res["witnessed"], True, "equip witnessed")
    check_eq(res["minor"], 1, "equip minor")
    check_eq(res["verdict"], "confirmed", "equip verdict")
    check_eq(res["flag"], True, "equip flag")
    check_eq(res["reply"]["slot"], 4, "equip reply slot")
    check_eq(res["other_replies"], [], "equip no others")
    check_eq([f.hex() for f in queued], [G_EQUIP],
             "equip exact queue golden")
    check_elapsed(res, 0.0, 2.0, "equip")

    # Equip cancel minor 2: witnessed refusal, named.
    sess, queued = make_sess()
    deliver(sess, reply_frame(0x02, EQUIP_BODY))
    res = sess.inventory_witnessed(
        "equip", ITEM, timeout=2.0, slot=4)
    check_eq((res["witnessed"], res["minor"],
              res["verdict"]), (True, 2, "cancelled"),
             "equip cancel verdict")
    check_eq([f.hex() for f in queued], [G_EQUIP],
             "equip cancel exact queue")

    # Unequip cancel minor 8, flag false.
    sess, queued = make_sess()
    deliver(sess, reply_frame(0x08, OID_CANCEL))
    res = sess.inventory_witnessed(
        "unequip", ITEM, timeout=2.0, x=1, y=2)
    check_eq((res["witnessed"], res["minor"],
              res["verdict"], res["flag"]),
             (True, 8, "cancelled", False),
             "unequip cancel verdict")
    check_eq([f.hex() for f in queued], [G_UNEQUIP],
             "unequip exact queue golden")
    check_elapsed(res, 0.0, 2.0, "unequip")

    # Repository move confirmed minor 9 / cancelled 10.
    for minor, verdict in ((0x09, "confirmed"),
                           (0x0A, "cancelled")):
        sess, queued = make_sess()
        deliver(sess, reply_frame(minor, OID_BODY))
        res = sess.inventory_witnessed(
            "repository_move", ITEM, timeout=2.0,
            repository_id=0x1234, x=1, y=2)
        check_eq((res["witnessed"], res["minor"],
                  res["verdict"]), (True, minor, verdict),
                 "repo move minor %d" % minor)
        check_eq([f.hex() for f in queued], [G_REPO],
                 "repo move exact queue golden")

    # Stale pre-send reply never witnesses; a later
    # correct reply in a fresh call still does.
    sess, queued = make_sess()
    sess._record_loot(reply_frame(0x01, EQUIP_BODY))
    t0 = time.time()
    res = sess.inventory_witnessed(
        "equip", ITEM, timeout=0.3, slot=4)
    wall = time.time() - t0
    check_eq(res["witnessed"], False, "stale reply ignored")
    check_eq(res["verdict"], None, "stale verdict none")
    check(0.25 <= wall < 1.3, "stale wall bound", wall)
    check_elapsed(res, 0.25, 1.3, "stale")
    deliver(sess, reply_frame(0x01, EQUIP_BODY))
    res = sess.inventory_witnessed(
        "equip", ITEM, timeout=2.0, slot=4)
    check_eq(res["witnessed"], True,
             "fresh reply after stale witnesses")
    check_eq([f.hex() for f in queued], [G_EQUIP, G_EQUIP],
             "stale legs exact queue")

    # Wrong oid first: named in other_replies, correct
    # oid later in the same window witnesses.
    sess, queued = make_sess()
    deliver(sess, reply_frame(
        0x0E, struct.pack("<I", 0x9999) + b"\x80"), 0.03)
    deliver(sess, reply_frame(0x0E, OID_BODY), 0.10)
    res = sess.inventory_witnessed(
        "learn_scroll", ITEM, timeout=2.0)
    check_eq((res["witnessed"], res["minor"],
              res["verdict"]), (True, 14, "confirmed"),
             "learn wrong-then-right")
    check_eq(len(res["other_replies"]), 1,
             "learn other count")
    check_eq(res["other_replies"][0]["parsed"]["object_id"],
             0x9999, "learn other oid")
    check_eq([f.hex() for f in queued], [G_LEARN],
             "learn exact queue golden")
    check_elapsed(res, 0.05, 2.0, "learn")

    # Wrong oid alone: timeout, elapsed bounded.
    sess, queued = make_sess()
    deliver(sess, reply_frame(
        0x0E, struct.pack("<I", 0x9999) + b"\x80"))
    res = sess.inventory_witnessed(
        "learn_scroll", ITEM, timeout=0.3)
    check_eq(res["witnessed"], False, "wrong oid unwitnessed")
    check_elapsed(res, 0.25, 1.3, "wrong oid")

    # Session guards: nothing queues on any refusal.
    sess, queued = make_sess()
    guards = [
        (lambda: sess.inventory_witnessed("bogus", ITEM),
         ValueError, "unknown inventory action"),
        (lambda: sess.inventory_witnessed(["equip"], ITEM),
         ValueError, "unknown inventory action"),
        (lambda: sess.inventory_witnessed(
            "equip", ITEM, timeout=0.2, bogus=1),
         SessionError, "unknown argument"),
        (lambda: sess.inventory_witnessed(
            "repository_move", ITEM, timeout=0.2),
         SessionError, "repository_move needs repository_id"),
        (lambda: sess.inventory_witnessed(
            "drop", ITEM, timeout=0.2, x=1.0),
         SessionError, "all-explicit"),
        (lambda: sess.inventory_witnessed(
            "equip", ITEM, timeout=-1, slot=4),
         SessionError, "timeout must be a finite number"),
        (lambda: sess.inventory_witnessed(
            "equip", ITEM, timeout=float("nan"), slot=4),
         SessionError, "timeout must be a finite number"),
    ]
    for i, (fn, exc, substr) in enumerate(guards):
        expect_raises(fn, exc, substr, "session guard %d" % i)
    check_eq(queued, [], "session guards queue nothing")


def session_verbs():
    sess, queued = make_sess()
    sess.inventory_toggle(ITEM)
    sess.inventory_toggle(ITEM, 0x1234)
    sess.inventory_itemuse(ITEM)
    sess.gui_inventory()
    sess.gui_inventory(open_=False)
    sess.gui_inventory(panel=2, flag=True)
    check_eq([f.hex() for f in queued],
             [G_TOGGLE, G_TOGGLE_SWAP, G_ITEMUSE,
              G_GUI_OPEN, G_GUI_CLOSE, G_PANEL],
             "toggle/itemuse/gui exact queue goldens")

    # use_item: no perceived position -> refuse, no send.
    sess, queued = make_sess()
    expect_raises(lambda: sess.use_item(ITEM, 1),
                  SessionError, "use_item needs position",
                  "use_item no-position guard")
    check_eq(queued, [], "use_item refusal queues nothing")
    for bad_pos in ("123", (True, 2, 3),
                    (float("nan"), 2, 3), [1, 2]):
        expect_raises(
            lambda p=bad_pos: sess.use_item(
                ITEM, 1, position=p),
            SessionError, "use_item position must be",
            "use_item bad position %r" % (bad_pos,))
    check_eq(queued, [], "use_item bad pos queues nothing")
    # Explicit position + preserved-target report (#42).
    sent = sess.use_item(ITEM, 1, target_id=0x1234,
                         position=(54.0, 34.0, 0.0))
    check_eq(sent, {"position": [54.0, 34.0, 0.0],
                    "position_source": "explicit",
                    "target_id": 0x1234,
                    "target_discarded": False},
             "use_item explicit report")
    check_eq(len(queued), 1, "use_item explicit queue len")
    # Target-only form: golden has-position BOOL 0.
    sess, queued = make_sess()
    sent = sess.use_item(ITEM, 0, target_id=0x1234)
    check_eq([f.hex() for f in queued], [G_USE_TARGET],
             "use_item target-only golden queue")
    check_eq(sent["position"], None, "target-only position")
    check_eq(sent["position_source"], "target_only",
             "target-only source")
    # Area landing default = own feet.
    sess, queued = make_sess()
    sess.current_area = {"position": [54.0, 34.0, 0.0]}
    sent = sess.use_item(ITEM, 0)
    check_eq(sent["position_source"], "area_landing",
             "area landing source")
    check_eq(sent["target_discarded"], False,
             "area landing not discarded")
    check_eq(len(queued), 1, "area landing queue len")
    # Object-stream own position wins over landing, and
    # drop defaults to it, never the origin.
    sess.characters = [("Lueur", "lueur")]
    sess.selected_character = "lueur"
    sess.roster = {7: {"name": "Lueur", "object_id": 7}}
    sess.object_stream = {7: {"position": [10.0, 20.0]}}
    sent = sess.use_item(ITEM, 0)
    check_eq(sent["position"], [10.0, 20.0, 0.0],
             "object stream position")
    check_eq(sent["position_source"], "object_stream",
             "object stream source")
    deliver(sess, reply_frame(0x03, OID_CANCEL))
    res = sess.inventory_witnessed("drop", ITEM, timeout=2.0)
    check_eq((res["witnessed"], res["minor"],
              res["verdict"]), (True, 3, "confirmed"),
             "drop witnessed")
    check_eq(queued[-1].hex(), G_DROP_OWN,
             "drop own-feet golden")
    check_eq(len(queued), 3, "drop leg exact queue len")
    # Drop with nothing perceived refuses, queues nothing.
    sess, queued = make_sess()
    expect_raises(
        lambda: sess.inventory_witnessed(
            "drop", ITEM, timeout=0.1),
        SessionError, "drop needs x/y/z",
        "drop no-position guard")
    check_eq(queued, [], "drop refusal queues nothing")


def off_world():
    # Real _check_in_world: every verb refuses while
    # disconnected, nothing queues (#486 class 5).
    sess = PlayerSession()
    queued = []
    sess._raw_queue.put = queued.append
    check_eq(sess.state, "disconnected", "fresh state")
    legs = [
        ("equip", lambda: sess.inventory_witnessed(
            "equip", ITEM, timeout=0.2, slot=4),
         "cannot loot while session is disconnected"),
        ("toggle", lambda: sess.inventory_toggle(ITEM),
         "cannot toggle equip"),
        ("itemuse", lambda: sess.inventory_itemuse(ITEM),
         "cannot use an item script"),
        ("use", lambda: sess.use_item(
            ITEM, 0, position=(1, 2, 3)),
         "cannot use an item"),
        ("gui", lambda: sess.gui_inventory(),
         "cannot open the inventory GUI"),
        ("read", lambda: sess.inventory_read(),
         "cannot read the inventory"),
    ]
    for label, fn, substr in legs:
        expect_raises(fn, SessionError, substr,
                      "off-world " + label)
    check_eq(queued, [], "off-world queues nothing")


def inventory_read():
    # Unseen is not empty.
    sess, queued = make_sess()
    sess.repository_items_by_tag = {}
    res = sess.inventory_read()
    check_eq(res["seen"], False, "read unseen")
    check_eq(res["tags"], {}, "read unseen tags")
    check_eq(res["refreshed"], False, "read unseen refreshed")
    check_eq(res["refreshed_tags"], {"R": False, "I": False},
             "read unseen refreshed_tags")
    check_eq(queued, [], "cached read queues nothing")
    # R + I surface with age and insertion order; C never.
    now = time.time()
    sess.repository_items_by_tag = {
        "R": {"received_at": now - 5.04, "items": {
            9002: {"object_id": 9002, "name": "B"},
            9001: {"object_id": 9001, "name": "A",
                   "grid": [1, 2], "base_item": 17}}},
        "I": {"received_at": now - 0.04, "items": {
            9003: {"object_id": 9003, "name": None,
                   "slot_mask": 1, "base_item": None}}},
        "C": {"received_at": now, "items": {
            9004: {"object_id": 9004}}}}
    res = sess.inventory_read()
    check_eq(res["seen"], True, "read seen")
    check_eq(sorted(res["tags"]), ["I", "R"],
             "read tags R/I only")
    check_eq(res["tags"]["R"]["age_s"], 5.0, "read R age")
    check_eq(res["tags"]["I"]["age_s"], 0.0, "read I age")
    check_eq([it["object_id"]
              for it in res["tags"]["R"]["items"]],
             [9002, 9001], "read R insertion order")
    check_eq(res["tags"]["I"]["items"][0]["name"], None,
             "read I name none")
    check_eq(res["waited_s"], 0.0, "cached read waited")
    # Refresh queues close -> open goldens, times out
    # honestly with waited bound.
    sess, queued = make_sess()
    sess.repository_items_by_tag = {
        "R": {"received_at": time.time() - 5,
              "items": {9001: {"object_id": 9001}}}}
    res = sess.inventory_read(refresh=True, timeout=0.2)
    check_eq([f.hex() for f in queued],
             [G_GUI_CLOSE, G_GUI_OPEN],
             "refresh exact queue goldens")
    check_eq(res["refreshed"], False, "refresh timeout")
    check_eq(res["refreshed_tags"], {"R": False, "I": False},
             "refresh timeout tags")
    check(0.15 <= res["waited_s"] < 1.2,
          "refresh waited bound", res["waited_s"])
    # A newer R tag landing mid-wait flips refreshed.
    def land():
        time.sleep(0.05)
        sess.repository_items_by_tag["R"][
            "received_at"] = time.time()
    threading.Thread(target=land, daemon=True).start()
    res = sess.inventory_read(refresh=True, timeout=2.0)
    check_eq(res["refreshed"], True, "refresh landed")
    check_eq(res["refreshed_tags"], {"R": True, "I": False},
             "refresh landed tags")
    check(res["waited_s"] < 2.0, "refresh landed waited",
          res["waited_s"])
    check_eq(len(queued), 4, "refresh legs exact queue len")


def tool_legs():
    def text(out):
        return out["content"][0]["text"]

    def ok(stub):
        out = server.tool_player_inventory(
            {"action": "equip", "item_id": ITEM, "slot": 4})
        check_eq(stub.calls[-1],
                 ("equip", ITEM, 4.0, {"slot": 4}),
                 "tool equip call")
        check("Reply (12, 1)" in text(out)
              and "verdict=confirmed" in text(out)
              and "flag=True" in text(out)
              and "0.1 s" in text(out),
              "tool equip confirmed text", text(out))
        server.tool_player_inventory(
            {"action": "drop", "item_id": ITEM,
             "x": 1, "y": 2, "z": 3})
        check_eq(stub.calls[-1][3],
                 {"x": 1.0, "y": 2.0, "z": 3.0},
                 "tool drop call")
        server.tool_player_inventory(
            {"action": "toggle", "item_id": ITEM})
        check_eq(stub.calls[-1], ("toggle", ITEM, None),
                 "tool toggle call")
        out = server.tool_player_inventory(
            {"action": "toggle", "item_id": ITEM,
             "swap_id": 0x1234})
        check_eq(stub.calls[-1], ("toggle", ITEM, 0x1234),
                 "tool toggle swap call")
        check("wire 12/11" in text(out),
              "tool toggle text", text(out))
        out = server.tool_player_inventory(
            {"action": "itemuse", "item_id": ITEM})
        check_eq(stub.calls[-1], ("itemuse", ITEM),
                 "tool itemuse call")
        check("wire 12/12" in text(out),
              "tool itemuse text", text(out))
        out = server.tool_player_inventory(
            {"action": "use_item", "item_id": ITEM,
             "property_index": 1, "position": [54, 34, 0]})
        check_eq(stub.calls[-1],
                 ("use_item", ITEM, 1, None, None,
                  (54.0, 34.0, 0.0)),
                 "tool use_item call")
        check("explicit" in text(out),
              "tool use_item text", text(out))
        out = server.tool_player_inventory(
            {"action": "use_item", "item_id": ITEM,
             "target_id": 0x1234})
        check_eq(stub.calls[-1][5], None,
                 "tool use_item target-only pos")
        check("Target preserved" in text(out)
              and "DISCARDED" not in text(out),
              "tool use_item target text", text(out))
        server.tool_player_inventory({"action": "gui_open"})
        check_eq(stub.calls[-1],
                 ("gui", True, OBJECT_INVALID, None, False),
                 "tool gui_open call")
        out = server.tool_player_inventory(
            {"action": "gui_close"})
        check_eq(stub.calls[-1][1], False, "tool gui_close")
        check("GuiInventory close sent" in text(out),
              "tool gui_close text", text(out))
        out = server.tool_player_inventory(
            {"action": "gui_panel", "panel": 2, "flag": True})
        check_eq(stub.calls[-1],
                 ("gui", True, OBJECT_INVALID, 2, True),
                 "tool gui_panel call")
        check("wire 13/2" in text(out),
              "tool gui_panel text", text(out))
        out = server.tool_player_inventory(
            {"action": "gui_open", "owner_id": 0x1234})
        check_eq(stub.calls[-1][2], 0x1234,
                 "tool gui owner call")
        check("owner 0x00001234" in text(out),
              "tool gui owner text", text(out))
        # Omitted-slot / grid warnings are named.
        out = server.tool_player_inventory(
            {"action": "equip", "item_id": ITEM})
        check("WARNING: slot omitted" in text(out),
              "tool equip slot warning", text(out))
        out = server.tool_player_inventory(
            {"action": "unequip", "item_id": ITEM})
        check("WARNING: x/y omitted" in text(out),
              "tool unequip warning", text(out))
        out = server.tool_player_inventory(
            {"action": "repository_move", "item_id": ITEM,
             "repository_id": OBJECT_INVALID})
        check("WARNING: x/y omitted" in text(out),
              "tool repo warning", text(out))
        # Read lists R + I with ages; name-None renders
        # without a name, slot_mask shown.
        out = server.tool_player_inventory(
            {"action": "read", "refresh": True})
        check_eq(stub.calls[-1], ("read", True, 4.0),
                 "tool read call")
        t = text(out)
        check("full R/I re-send landed" in t
              and "[R inventory] (1 items, streamed "
              "1.0 s ago)" in t
              and "9001" in t and "Inventory Helm" in t
              and "[I equipped slots] (1 items, streamed "
              "2.0 s ago)" in t
              and "9003" in t and "slot_mask 1" in t,
              "tool read text", t)
    with_stub(ok)

    def unwit(stub):
        out = server.tool_player_inventory(
            {"action": "equip", "item_id": ITEM, "slot": 4})
        check("No mirrored reply within 4 s" in text(out)
              and "not proof of failure" in text(out),
              "tool unwitnessed text", text(out))
    with_stub(unwit, "unwit")

    def cancel(stub):
        out = server.tool_player_inventory(
            {"action": "equip", "item_id": ITEM, "slot": 4})
        check("Reply (12, 2)" in text(out)
              and "verdict=cancelled" in text(out)
              and "flag=False" in text(out)
              and "0.25 s" in text(out)
              and "witnessed refusal" in text(out),
              "tool cancelled text", text(out))
    with_stub(cancel, "cancel")

    def err(stub):
        expect_raises(
            lambda: server.tool_player_inventory(
                {"action": "equip", "item_id": ITEM,
                 "slot": 4}),
            server.ToolError,
            "cannot loot while session is disconnected",
            "tool session error surfaces")
    with_stub(err, "err")

    def unseen(stub):
        out = server.tool_player_inventory({"action": "read"})
        check("not streamed yet" in text(out)
              and "not an empty inventory" in text(out),
              "tool read unseen text", text(out))
    with_stub(unseen, "unseen")

    def partial(stub):
        out = server.tool_player_inventory(
            {"action": "read", "refresh": True})
        check("PARTIALLY CACHED" in text(out)
              and "[I equipped slots] not streamed yet"
              in text(out),
              "tool read partial text", text(out))
    with_stub(partial, "partial")


def tool_guards():
    def guards(stub):
        cases = [
            ({"action": "bogus"}, "must be read / equip"),
            ({"item_id": ITEM}, "needs explicit"),
            ({}, "needs explicit"),
            ({"action": "equip"}, "needs integer"),
            ({"action": "equip", "item_id": 0, "slot": 4},
             "positive 32-bit object id"),
            ({"action": "equip", "item_id": -1, "slot": 4},
             "positive 32-bit object id"),
            ({"action": "equip", "item_id": True, "slot": 4},
             "needs integer"),
            ({"action": "equip", "item_id": ITEM, "slot": -1},
             "must be an integer 0..4294967295"),
            ({"action": "equip", "item_id": ITEM,
              "slot": 2 ** 32},
             "must be an integer 0..4294967295"),
            ({"action": "repository_move", "item_id": ITEM},
             "needs"),
            ({"action": "use_item", "item_id": ITEM,
              "position": [1, 2]},
             "must be [x, y, z] numbers"),
            ({"action": "use_item", "item_id": ITEM,
              "position": "123"},
             "must be [x, y, z] numbers"),
            ({"action": "read", "item_id": ITEM},
             "does not take argument"),
            ({"action": "read", "bogus": 1},
             "does not take argument"),
            ({"action": "equip", "item_id": ITEM, "slot": 4,
              "bogus": 1}, "does not take argument"),
            ({"action": "gui_panel", "panel": 256},
             "must be an integer 0..255"),
            ({"action": "gui_panel", "flag": 1},
             "must be a boolean"),
            ({"action": "equip", "item_id": ITEM, "slot": 4,
              "timeout": -1}, "timeout must be"),
            ({"action": "equip", "item_id": ITEM, "slot": 4,
              "timeout": "x"}, "timeout must be"),
        ]
        for args, substr in cases:
            expect_raises(
                lambda a=args: server.tool_player_inventory(a),
                server.ToolError, substr,
                "tool guard %r" % (args,))
        check_eq(stub.calls, [], "tool guards call nothing")
    with_stub(guards)

    # Registry: name, handler binding, schema shape.
    entry = [t for t in server.TOOLS
             if t["name"] == "player_inventory"]
    check_eq(len(entry), 1, "registry one entry")
    if entry:
        entry = entry[0]
        check(entry["handler"] is server.tool_player_inventory,
              "registry handler binding")
        schema = entry["inputSchema"]
        check_eq(schema["required"], ["action"],
                 "registry required")
        check_eq(schema["additionalProperties"], False,
                 "registry additionalProperties")
        check_eq(sorted(schema["properties"]),
                 sorted(["action", "item_id", "creature_id",
                         "repository_id", "swap_id",
                         "owner_id", "target_id", "slot",
                         "panel", "property_index",
                         "subproperty", "x", "y", "z",
                         "position", "flag", "refresh",
                         "timeout"]),
                 "registry property set")
        check_eq(schema["properties"]["item_id"]["type"],
                 "integer", "registry item_id type")
        check_eq(schema["properties"]["refresh"]["type"],
                 "boolean", "registry refresh type")
        check_eq(schema["properties"]["position"]["type"],
                 "array", "registry position type")


def main():
    builders()
    parsers()
    dispatch()
    witness()
    session_verbs()
    off_world()
    inventory_read()
    tool_legs()
    tool_guards()
    if FAILURES:
        print("test_inventory: %d/%d checks FAILED: %s"
              % (len(FAILURES), CHECKS, FAILURES))
        sys.exit(1)
    print("test_inventory: all %d checks pass" % CHECKS)


if __name__ == "__main__":
    main()
