#!/usr/bin/env python3
"""#357: barter/loot/store/inventory witness hardening.

Session-level, fail-pre/pass-post: verdict-kind + identity
binding for barter, finite timeout before send, exact oid
+ buy/sell gold direction in _loot_witnessed, seq marks
reset-safe across reconnect, identify bracket bound to the
item, strict kwargs/bool/position, per-tag refresh.

Audit-hardened (#638 step (a)+(c)+(d) partial): every
verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O
(the old file had 53 bare asserts, 0 check helper, and
printed ok unconditionally). An AST self-check pins zero
bare asserts, a negative control proves check() can fail,
and the final line pins the exact check count, identical
plain and -O. The timeout-refusal matrix now covers all
ten witnessed entry points (barter_accept/barter_lock/
barter_close/store_buy/store_sell were absent) with the
refusal message pinned; strict-bool and argument-hygiene
refusals pin their messages; negative legs pin the
recorded other_replies identity so a dropped event cannot
false-green them.

Step (b) landed in section 7 below: exact result-envelope
pins (full key set plus every non-elapsed value) and exact
queued-frame byte pins for every witnessed entry point, in
both the timeout=0 unwitnessed shape and the witnessed
shape, plus exact other_replies / identify-surface entries
and the use_item sent surface. Note the loot envelope
gains a "minor" key only when witnessed; both shapes are
pinned exactly so that asymmetry cannot drift silently.

Residuals still open on #638, not endorsed here:
barter/loot/identify matrix completion incl. a real
identify success/failure bracket (e); exact ring cap +
eviction identity and the real reset path (f); equal-gold
confirm direction in the live client.

Run: python3 tests/test_barter_loot_store_357.py
"""
import ast
import math
import os
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import fragment_byte  # noqa: E402
from nwn_dm_mcp.session import PlayerSession, SessionError  # noqa: E402

ITEM = 0x11223344
OTHER = 0x55667788
OWN = 0x01020304

CHECKS = [0]
EXPECTED_CHECKS = 655


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (label, got, want))


BARTER_KEYS = ["elapsed_s", "other_replies", "reset",
               "verdict", "witness", "witnessed"]
LOOT_KEYS = ["direction", "elapsed_s", "flag",
             "other_replies", "reply", "reset", "verdict",
             "witnessed"]
# Witnessed loot legs gain "minor"; pinned, not smoothed.
LOOT_KEYS_W = ["direction", "elapsed_s", "flag", "minor",
               "other_replies", "reply", "reset", "verdict",
               "witnessed"]
IDENTIFY_KEYS = ["ambient_traffic_seen", "elapsed_s",
                 "item_present_after", "item_present_before",
                 "message_kinds", "new_examine_replies",
                 "new_other_loot_replies", "new_server_texts",
                 "new_store_replies",
                 "new_unbound_examine_replies",
                 "repository_after", "repository_before",
                 "repository_delta", "reset", "success",
                 "traffic_seen"]


def check_envelope(res, keys, want, label):
    """Exact envelope (#638 class 2): full key set, every
    non-elapsed value exact, elapsed bounded. want holds
    every key except elapsed_s."""
    check_eq(sorted(res.keys()), keys, label + " keys")
    got = {k: v for k, v in res.items() if k != "elapsed_s"}
    check_eq(got, want, label + " envelope")
    check(0 <= res["elapsed_s"] < 2.0,
          label + " elapsed bounded: %r" % res["elapsed_s"])


def check_queued(queued, want_hex, label):
    """Exact queued outbound frames, byte for byte (#638
    class 2: wire bytes were never read back)."""
    check_eq([bytes(x).hex() for x in queued], want_hex,
             label + " queued bytes")


def fresh():
    s = PlayerSession()
    s.state = "in-world"
    s._check_in_world = lambda what: None
    queued = []
    s._raw_queue.put = queued.append
    return s, queued


def frame(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def barter_frame(minor, body):
    return frame(0x23, minor, body)


def confirm_frame(item, gold):
    return frame(0x07, 0x03, struct.pack("<Ii", item, gold))


def oid_flag_frame(major, minor, oid, flag=True):
    return frame(major, minor, struct.pack("<I", oid)
                 + bytes([fragment_byte([flag])]))


def later(fn, delay=0.05):
    threading.Timer(delay, fn).start()


def refused(fn, queued, n=None, msg=None):
    """fn raises SessionError/ValueError, nothing queued.
    Runs in a thread so a pre-fix hang fails fast. msg, when
    given, pins a substring of the refusal reason (#638
    class 3: any-error acceptance conflated branches)."""
    box = {}

    def run():
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            box["err"] = e
        else:
            box["err"] = None
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(2.0)
    check(not t.is_alive(),
          "call parked (timeout not validated)")
    check(isinstance(box.get("err"), (SessionError, ValueError)),
          "refusal type: %r" % (box,))
    if n is not None:
        check_eq(len(queued), n, "refusal queued nothing")
    if msg is not None:
        check(msg in str(box["err"]),
              "refusal message %r lacks %r" % (box["err"], msg))
    return box["err"]


def self_check():
    # AST pin: zero bare asserts in this file (#638 class 1).
    with open(os.path.abspath(__file__)) as fh:
        tree = ast.parse(fh.read())
    n_assert = sum(1 for node in ast.walk(tree)
                   if isinstance(node, ast.Assert))
    check_eq(n_assert, 0, "bare assert count")
    # Negative control: check() really can fail, and counts.
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check(False) did not raise")
    check_eq(CHECKS[0], before + 1, "negative control counted")


def main():
    self_check()
    # ---- 1. barter identity binding + verdict kinds
    s, q = fresh()
    # Foreign-partner start does not witness our start.
    later(lambda: s._record_barter(barter_frame(
        2, struct.pack("<II", 0x11111111, 0x22222222))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=0.3)
    check(res["witnessed"] is False, "foreign start unwitnessed")
    check(res["verdict"] is None, "foreign start no verdict")
    # Recorded-event identity: the foreign start WAS seen
    # and rejected on identity, not dropped (#638 class 4).
    check_eq(len(res["other_replies"]), 1,
             "foreign start recorded")
    check_eq(res["other_replies"][0]["parsed"]["object_id"],
             0x11111111, "foreign start object_id")
    check_eq(res["other_replies"][0]["parsed"]["other_id"],
             0x22222222, "foreign start other_id")
    # Bound start witnesses, verdict named started.
    later(lambda: s._record_barter(barter_frame(
        2, struct.pack("<II", OTHER, OWN))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=1.0)
    check(res["witnessed"] is True, "bound start witnessed")
    check_eq(res["verdict"], "started", "bound start verdict")
    # Reject naming another recipient does not witness;
    # reject naming ours verdicts refused.
    later(lambda: s._record_barter(barter_frame(
        11, bytes([2, 1]) + struct.pack("<I", 0x99999999))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=0.3)
    check(res["witnessed"] is False, "wrong-recipient reject")
    check_eq(len(res["other_replies"]), 1,
             "wrong-recipient reject recorded")
    check_eq(res["other_replies"][0]["parsed"]["object_id"],
             0x99999999, "wrong-recipient reject object_id")
    later(lambda: s._record_barter(barter_frame(
        11, bytes([2, 1]) + struct.pack("<I", OTHER))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=1.0)
    check(res["witnessed"] is True, "our reject witnessed")
    check_eq(res["verdict"], "refused", "our reject verdict")
    # Close in window does not witness accept; named closed.
    later(lambda: s._record_barter(barter_frame(
        4, bytes([fragment_byte([True])]))))
    res = s.barter_accept_witnessed(True, timeout=1.0)
    check(res["witnessed"] is False, "close not accept")
    check_eq(res["verdict"], "closed", "close verdict")
    # Real accept verdicts accepted.
    later(lambda: s._record_barter(barter_frame(
        10, bytes([fragment_byte([True, True])]))))
    res = s.barter_accept_witnessed(True, timeout=1.0)
    check(res["witnessed"] is True, "accept witnessed")
    check_eq(res["verdict"], "accepted", "accept verdict")
    # Lock reply BOOL mismatch named, not witnessed.
    later(lambda: s._record_barter(barter_frame(
        8, bytes([fragment_byte([False, False])]))))
    res = s.barter_lock_witnessed(True, timeout=1.0)
    check(res["witnessed"] is False, "lock mismatch unwitnessed")
    check_eq(res["verdict"], "lock_mismatch", "lock mismatch")
    later(lambda: s._record_barter(barter_frame(
        8, bytes([fragment_byte([True, False])]))))
    res = s.barter_lock_witnessed(True, timeout=1.0)
    check(res["witnessed"] is True, "lock witnessed")
    check_eq(res["verdict"], "locked", "lock verdict")
    # Strict bools: non-bool never locks/accepts/opens,
    # across value shapes, message pinned (#638 class 3).
    n = len(q)
    bool_fns = (lambda v: s.barter_lock_list(v),
                lambda v: s.barter_accept(v),
                lambda v: s.barter_window(v),
                lambda v: s.container_page(v),
                lambda v: s.gui_inventory(open_=v))
    for fn in bool_fns:
        for bad in ("false", 1, 0, None):
            refused(lambda f=fn, b=bad: f(b), q, n,
                    msg="must be a bool")

    # ---- 2. timeout validated before send, ALL witnessed
    # entry points (#638: accept/lock/close/buy/sell absent)
    s, q = fresh()
    entry_points = (
        lambda b: s.barter_start_witnessed(OTHER, OWN, timeout=b),
        lambda b: s.barter_accept_witnessed(True, timeout=b),
        lambda b: s.barter_lock_witnessed(True, timeout=b),
        lambda b: s.barter_close_witnessed(timeout=b),
        lambda b: s.pickup_witnessed(ITEM, timeout=b),
        lambda b: s.store_buy_witnessed(ITEM, timeout=b),
        lambda b: s.store_sell_witnessed(ITEM, timeout=b),
        lambda b: s.store_identify_witnessed(ITEM, timeout=b),
        lambda b: s.inventory_read(refresh=True, timeout=b),
        lambda b: s.inventory_witnessed("equip", ITEM, timeout=b),
    )
    for bad in (math.nan, math.inf, -math.inf, "1", True,
                -1, -0.001, 61, 3600):
        for fn in entry_points:
            n = len(q)
            refused(lambda f=fn, b=bad: f(b), q, n,
                    msg="timeout must be a finite number")
    # Boundary: timeout=0 is valid (checks once, no wait),
    # queues exactly one frame, witnesses nothing.
    n = len(q)
    res = s.barter_accept_witnessed(True, timeout=0)
    check(res["witnessed"] is False, "timeout 0 unwitnessed")
    check_eq(len(q), n + 1, "timeout 0 queued one")

    # ---- 3. loot exact oid, direction, flag, pre-send
    s, q = fresh()
    # Top-bit-aliased oid reply does not witness.
    later(lambda: s._record_loot(oid_flag_frame(
        0x0C, 0x05, ITEM | 0x80000000)))
    res = s.pickup_witnessed(ITEM, timeout=0.3)
    check(res["witnessed"] is False, "aliased oid unwitnessed")
    check_eq(len(res["other_replies"]), 1, "aliased recorded")
    check_eq(res["other_replies"][0]["parsed"]["object_id"],
             ITEM | 0x80000000, "aliased oid identity")
    # Exact oid witnesses; flag named in verdict surface.
    later(lambda: s._record_loot(oid_flag_frame(
        0x0C, 0x05, ITEM, flag=False)))
    res = s.pickup_witnessed(ITEM, timeout=1.0)
    check(res["witnessed"] is True, "exact oid witnessed")
    check(res["flag"] is False, "pickup flag False")
    # Pre-send reply (recorded before the call) never
    # witnesses, even landing after a wall-clock t0.
    s._record_loot(oid_flag_frame(0x0C, 0x05, ITEM))
    res = s.pickup_witnessed(ITEM, timeout=0.3)
    check(res["witnessed"] is False, "pre-send unwitnessed")
    # Buy/sell direction via store-gold baseline: baseline
    # gold 500 (panel), a confirm at 750 is sell-direction
    # and does not witness a buy; 400 does.
    panel = (bytes([0]) + struct.pack("<h", 100)
             + bytes([90, 0]) + struct.pack("<iii", 0, 0, 500)
             + b"\x80\x90")
    s._record_loot(frame(0x07, 0x04, panel))
    later(lambda: s._record_loot(confirm_frame(ITEM, 750)))
    res = s.store_buy_witnessed(ITEM, timeout=0.3)
    check(res["witnessed"] is False, "sell-direction not buy")
    check_eq(len(res["other_replies"]), 1,
             "wrong-direction buy recorded")
    later(lambda: s._record_loot(confirm_frame(ITEM, 400)))
    res = s.store_buy_witnessed(ITEM, timeout=1.0)
    check(res["witnessed"] is True, "buy witnessed")
    check_eq(res["direction"], "buy", "buy direction")
    # And a buy-direction confirm does not witness a sell
    # (baseline now 400 from the last confirm).
    later(lambda: s._record_loot(confirm_frame(ITEM, 300)))
    res = s.store_sell_witnessed(ITEM, timeout=0.3)
    check(res["witnessed"] is False, "buy-direction not sell")
    check_eq(len(res["other_replies"]), 1,
             "wrong-direction sell recorded")
    later(lambda: s._record_loot(confirm_frame(ITEM, 650)))
    res = s.store_sell_witnessed(ITEM, timeout=1.0)
    check(res["witnessed"] is True, "sell witnessed")
    check_eq(res["direction"], "sell", "sell direction")
    # No baseline: witnessed but direction honestly unknown.
    s2, _q2 = fresh()
    later(lambda: s2._record_loot(confirm_frame(ITEM, 500)))
    res = s2.store_buy_witnessed(ITEM, timeout=1.0)
    check(res["witnessed"] is True, "no-baseline witnessed")
    check_eq(res["direction"], "unknown", "unknown direction")
    # Cancel minor verdicts cancelled, still witnessed.
    later(lambda: s._record_loot(frame(
        0x0C, 0x02, struct.pack("<II", ITEM, 4)
        + bytes([fragment_byte([False])]))))
    res = s.inventory_witnessed("equip", ITEM, timeout=1.0,
                                slot=4)
    check(res["witnessed"] is True, "cancel witnessed")
    check_eq(res["verdict"], "cancelled", "cancel verdict")

    # ---- 4. seq marks: reset mid-witness, bounded rings,
    # census eviction does not shift identify kinds
    s, q = fresh()
    # Fill loot ring past cap; recorder trims bounded.
    for i in range(1100):
        s._record_loot(oid_flag_frame(0x0C, 0x05, 0x9000 + i))
    check(len(s.loot_events) <= 1000,
          "loot ring bounded: %d" % len(s.loot_events))
    seqs = [e["seq"] for e in s.loot_events]
    check(seqs == sorted(seqs), "loot seqs sorted")
    check_eq(len(set(seqs)), len(seqs), "loot seqs unique")
    # Witness spanning a list reset reports reset.
    def reset_lists():
        s.loot_events = []
        s.barter_events = []
        s._witness_generation = getattr(
            s, "_witness_generation", 0) + 1
    later(reset_lists)
    res = s.pickup_witnessed(ITEM, timeout=2.0)
    check(res["witnessed"] is False, "reset unwitnessed")
    check_eq(res["verdict"], "reset", "reset verdict")
    check(res["reset"] is True, "reset flag")
    # Census eviction: fill message census past cap, then
    # identify kinds count only post-mark kinds.
    s, q = fresh()
    for _ in range(1100):
        s._record_message_census(confirm_frame(ITEM, 1))
    later(lambda: s._record_message_census(
        frame(0x07, 0x03, struct.pack("<Ii", ITEM, 5))))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    check_eq(res["message_kinds"].get("7,3"), 1,
             "census post-mark kind count")

    # ---- 5. identify bracket binding + honest traffic_seen
    s, q = fresh()
    # Ambient server text alone is not identify traffic.
    def ambient():
        s._record_server_messages(
            frame(0x12, 0x0B, b"\x00ambient chatter\x00"))
    later(ambient)
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    check(res["traffic_seen"] is False, "ambient not traffic")
    check(res["ambient_traffic_seen"] is True, "ambient seen")
    check(res["success"] is None, "identify success None")
    # Kinds-only window is not silence.
    s, q = fresh()
    later(lambda: s._record_message_census(
        frame(0x07, 0x03, struct.pack("<Ii", ITEM, 5))))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    check(res["traffic_seen"] is True, "kinds-only traffic")
    # Container-major loot reply is labelled other, not
    # store traffic.
    s, q = fresh()
    later(lambda: s._record_loot(oid_flag_frame(
        0x19, 0x01, ITEM)))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    check_eq(res["new_store_replies"], [], "no store replies")
    check_eq(len(res["new_other_loot_replies"]), 1,
             "other loot reply recorded")
    check_eq(res["new_other_loot_replies"][0]["major"], 0x19,
             "other loot major")
    check(res["traffic_seen"] is False, "other not traffic")

    # ---- 6. session argument handling
    s, q = fresh()
    n = len(q)
    refused(lambda: s.inventory_witnessed(
        "equip", ITEM, slots=4), q, n, msg="unknown argument")
    err = refused(lambda: s.inventory_witnessed(
        "repository_move", ITEM), q, n, msg="repository_id")
    check("repository_id" in str(err), "repository_id named")
    refused(lambda: s.inventory_witnessed(["equip"], ITEM),
            q, n, msg="unknown inventory action")
    # Drop with only x: hybrid position refused.
    s.current_area = {"position": [10.0, 20.0, 0.0]}
    refused(lambda: s.inventory_witnessed(
        "drop", ITEM, x=1.0), q, n, msg="all-explicit")
    # use_item position strictness.
    for bad in ("123", (math.nan, 0, 0), (math.inf, 0, 0),
                (True, 0, 0), {"x": 1, "y": 2, "z": 3},
                (1.0, 2.0), (1, 2, 3, 4), ("1", 2, 3)):
        refused(lambda b=bad: s.use_item(
            ITEM, position=b), q, n,
            msg="use_item position must be")
    sent = s.use_item(ITEM, position=(1, 2, 3))
    check_eq(sent["position"], [1.0, 2.0, 3.0],
             "use_item position coerced")
    # Per-tag refresh: R fresh + I stale is not refreshed.
    s, q = fresh()
    now = time.time()
    s.repository_items_by_tag = {
        "R": {"received_at": now - 5, "items": {}},
        "I": {"received_at": now - 5, "items": {}}}

    def land_r():
        time.sleep(0.05)
        s.repository_items_by_tag["R"]["received_at"] = \
            time.time()
    threading.Thread(target=land_r, daemon=True).start()
    res = s.inventory_read(refresh=True, timeout=0.4)
    check(res["refreshed"] is False, "partial refresh False")
    check_eq(res["refreshed_tags"], {"R": True, "I": False},
             "refreshed tags")

    # elapsed_s sub-50ms witness does not round to 0.0
    s, q = fresh()
    later(lambda: s._record_loot(oid_flag_frame(
        0x0C, 0x05, ITEM)), delay=0.01)
    res = s.pickup_witnessed(ITEM, timeout=1.0)
    check(res["witnessed"] is True, "fast pickup witnessed")
    check(res["elapsed_s"] > 0, "elapsed_s positive")
    check(res["elapsed_s"] < 1.0, "elapsed_s bounded")

    # ---- 7. exact result envelopes + queued-frame bytes
    # (#638 step (b), class 2). Every witnessed entry point,
    # timeout=0 unwitnessed shape first: full key set, every
    # non-elapsed value, and the exact bytes queued. A call
    # sending wrong major/minor/oid bytes while still
    # matching an injected reply now fails here.
    barter_idle = {"witnessed": False, "verdict": None,
                   "witness": None, "reset": False,
                   "other_replies": []}
    t0_legs = (
        ("barter_start t0",
         lambda s: s.barter_start_witnessed(OTHER, OWN,
                                            timeout=0),
         BARTER_KEYS, barter_idle,
         ["7023010f000000887766550403020100"]),
        ("barter_accept t0",
         lambda s: s.barter_accept_witnessed(True, timeout=0),
         BARTER_KEYS, barter_idle, ["7023090700000090"]),
        ("barter_accept False t0",
         lambda s: s.barter_accept_witnessed(False, timeout=0),
         BARTER_KEYS, barter_idle, ["7023090700000080"]),
        ("barter_lock t0",
         lambda s: s.barter_lock_witnessed(True, timeout=0),
         BARTER_KEYS, barter_idle, ["7023070700000090"]),
        ("barter_close t0",
         lambda s: s.barter_close_witnessed(timeout=0),
         BARTER_KEYS, barter_idle, ["7023030700000090"]),
        ("pickup t0",
         lambda s: s.pickup_witnessed(ITEM, timeout=0),
         LOOT_KEYS,
         {"witnessed": False, "verdict": None, "reply": None,
          "direction": None, "flag": None, "reset": False,
          "other_replies": []},
         ["700c0511000000443322110000007f000000"]),
        ("store_buy t0",
         lambda s: s.store_buy_witnessed(ITEM, timeout=0),
         LOOT_KEYS,
         {"witnessed": False, "verdict": None, "reply": None,
          "direction": "buy", "flag": None, "reset": False,
          "other_replies": []},
         ["700701110000004433221100000000007f00"]),
        ("store_sell t0",
         lambda s: s.store_sell_witnessed(ITEM, timeout=0),
         LOOT_KEYS,
         {"witnessed": False, "verdict": None, "reply": None,
          "direction": "sell", "flag": None, "reset": False,
          "other_replies": []},
         ["7007020b0000004433221100"]),
        ("inventory equip t0",
         lambda s: s.inventory_witnessed("equip", ITEM,
                                         timeout=0, slot=4),
         LOOT_KEYS,
         {"witnessed": False, "verdict": None, "reply": None,
          "direction": None, "flag": None, "reset": False,
          "other_replies": []},
         ["700c0113000000443322110000007f0400000000"]),
        ("store_identify t0",
         lambda s: s.store_identify_witnessed(ITEM, timeout=0),
         IDENTIFY_KEYS,
         {"ambient_traffic_seen": False,
          "item_present_after": False,
          "item_present_before": False, "message_kinds": {},
          "new_examine_replies": [],
          "new_other_loot_replies": [], "new_server_texts": [],
          "new_store_replies": [],
          "new_unbound_examine_replies": [],
          "repository_after": {}, "repository_before": {},
          "repository_delta": False, "reset": False,
          "success": None, "traffic_seen": False},
         ["7007070b0000004433221100"]),
    )
    for label, fn, keys, want, want_q in t0_legs:
        s, q = fresh()
        res = fn(s)
        check_envelope(res, keys, want, label)
        check_queued(q, want_q, label)
    # inventory_read envelope + both refresh frames exact.
    s, q = fresh()
    res = s.inventory_read(refresh=True, timeout=0)
    check_eq(sorted(res.keys()),
             ["refreshed", "refreshed_tags", "seen", "tags",
              "waited_s"], "inventory_read t0 keys")
    check_eq({k: v for k, v in res.items()
              if k != "waited_s"},
             {"refreshed": False,
              "refreshed_tags": {"R": False, "I": False},
              "seen": False, "tags": {}},
             "inventory_read t0 envelope")
    check(0 <= res["waited_s"] < 2.0,
          "inventory_read waited bounded")
    check_queued(q, ["700d010b0000000000007f80",
                     "700d010b0000000000007f90"],
                 "inventory_read t0")

    # Witnessed barter shapes: witness entry exact apart
    # from its wall-clock stamp, queued bytes exact.
    def barter_witnessed(label, inject, call, want, want_q):
        s, q = fresh()
        later(lambda: s._record_barter(inject))
        res = call(s)
        w = dict(res["witness"])
        at = w.pop("at")
        check(isinstance(at, float) and at > 0,
              label + " witness stamp")
        check_envelope(dict(res, witness=w), BARTER_KEYS,
                       want, label)
        check_queued(q, want_q, label)

    barter_witnessed(
        "barter_start witnessed",
        barter_frame(2, struct.pack("<II", OTHER, OWN)),
        lambda s: s.barter_start_witnessed(OTHER, OWN,
                                           timeout=1.0),
        {"witnessed": True, "verdict": "started",
         "reset": False, "other_replies": [],
         "witness": {"major": 0x23, "minor": 2, "seq": 1,
                     "body": struct.pack("<II", OTHER, OWN),
                     "parsed": {"kind": "start",
                                "object_id": OTHER,
                                "other_id": OWN,
                                "raw": "8877665504030201"}}},
        ["7023010f000000887766550403020100"])
    barter_witnessed(
        "barter_accept witnessed",
        barter_frame(10, bytes([fragment_byte([True, True])])),
        lambda s: s.barter_accept_witnessed(True, timeout=1.0),
        {"witnessed": True, "verdict": "accepted",
         "reset": False, "other_replies": [],
         "witness": {"major": 0x23, "minor": 10, "seq": 1,
                     "body": b"\xb8",
                     "parsed": {"kind": "accept",
                                "flags": [True, True],
                                "fragment": 0xB8,
                                "raw": "b8"}}},
        ["7023090700000090"])
    barter_witnessed(
        "barter_lock witnessed",
        barter_frame(8, bytes([fragment_byte([True, False])])),
        lambda s: s.barter_lock_witnessed(True, timeout=1.0),
        {"witnessed": True, "verdict": "locked",
         "reset": False, "other_replies": [],
         "witness": {"major": 0x23, "minor": 8, "seq": 1,
                     "body": b"\xb0",
                     "parsed": {"kind": "lock_list",
                                "flags": [True, False],
                                "fragment": 0xB0,
                                "raw": "b0"}}},
        ["7023070700000090"])
    barter_witnessed(
        "barter_close witnessed",
        barter_frame(4, bytes([fragment_byte([True])])),
        lambda s: s.barter_close_witnessed(timeout=1.0),
        {"witnessed": True, "verdict": "closed",
         "reset": False, "other_replies": [],
         "witness": {"major": 0x23, "minor": 4, "seq": 1,
                     "body": b"\x90",
                     "parsed": {"kind": "close", "flag": True,
                                "fragment": 0x90,
                                "raw": "90"}}},
        ["7023030700000090"])

    # Witnessed loot shapes (envelope gains "minor").
    s, q = fresh()
    later(lambda: s._record_loot(oid_flag_frame(
        0x0C, 0x05, ITEM, flag=False)))
    res = s.pickup_witnessed(ITEM, timeout=1.0)
    check_envelope(res, LOOT_KEYS_W,
                   {"witnessed": True, "verdict": "confirmed",
                    "direction": None, "flag": False,
                    "minor": 5, "reset": False,
                    "other_replies": [],
                    "reply": {"object_id": ITEM, "flag": False,
                              "fragment": 0x80,
                              "raw": "4433221180"}},
                   "pickup witnessed")
    check_queued(q, ["700c0511000000443322110000007f000000"],
                 "pickup witnessed")
    s, q = fresh()
    later(lambda: s._record_loot(confirm_frame(ITEM, 400)))
    res = s.store_buy_witnessed(ITEM, timeout=1.0)
    check_envelope(res, LOOT_KEYS_W,
                   {"witnessed": True, "verdict": "confirmed",
                    "direction": "unknown", "flag": None,
                    "minor": 3, "reset": False,
                    "other_replies": [],
                    "reply": {"object_id": ITEM,
                              "store_gold": 400,
                              "raw": "4433221190010000"}},
                   "store_buy witnessed")
    check_queued(q, ["700701110000004433221100000000007f00"],
                 "store_buy witnessed")
    s, q = fresh()
    panel = (bytes([0]) + struct.pack("<h", 100)
             + bytes([90, 0]) + struct.pack("<iii", 0, 0, 500)
             + b"\x80\x90")
    s._record_loot(frame(0x07, 0x04, panel))
    later(lambda: s._record_loot(confirm_frame(ITEM, 650)))
    res = s.store_sell_witnessed(ITEM, timeout=1.0)
    check_envelope(res, LOOT_KEYS_W,
                   {"witnessed": True, "verdict": "confirmed",
                    "direction": "sell", "flag": None,
                    "minor": 3, "reset": False,
                    "other_replies": [],
                    "reply": {"object_id": ITEM,
                              "store_gold": 650,
                              "raw": "443322118a020000"}},
                   "store_sell witnessed")
    check_queued(q, ["7007020b0000004433221100"],
                 "store_sell witnessed")
    s, q = fresh()
    later(lambda: s._record_loot(frame(
        0x0C, 0x02, struct.pack("<II", ITEM, 4)
        + bytes([fragment_byte([False])]))))
    res = s.inventory_witnessed("equip", ITEM, timeout=1.0,
                                slot=4)
    check_envelope(res, LOOT_KEYS_W,
                   {"witnessed": True, "verdict": "cancelled",
                    "direction": None, "flag": False,
                    "minor": 2, "reset": False,
                    "other_replies": [],
                    "reply": {"object_id": ITEM, "flag": False,
                              "fragment": 0x80, "slot": 4,
                              "raw": "443322110400000080"}},
                   "inventory cancel witnessed")
    check_queued(q,
                 ["700c0113000000443322110000007f0400000000"],
                 "inventory cancel witnessed")

    # Negative-leg other_replies entries exact, not just
    # identity fields (extends class 4 pins to full entry).
    s, q = fresh()
    later(lambda: s._record_barter(barter_frame(
        2, struct.pack("<II", 0x11111111, 0x22222222))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=0.3)
    check_envelope(
        res, BARTER_KEYS,
        {"witnessed": False, "verdict": None, "witness": None,
         "reset": False,
         "other_replies": [
             {"major": 0x23, "minor": 2,
              "parsed": {"kind": "start",
                         "object_id": 0x11111111,
                         "other_id": 0x22222222,
                         "raw": "1111111122222222"}}]},
        "barter foreign exact")
    check_queued(q, ["7023010f000000887766550403020100"],
                 "barter foreign exact")
    s, q = fresh()
    later(lambda: s._record_loot(oid_flag_frame(
        0x0C, 0x05, ITEM | 0x80000000)))
    res = s.pickup_witnessed(ITEM, timeout=0.3)
    check_envelope(
        res, LOOT_KEYS,
        {"witnessed": False, "verdict": None, "reply": None,
         "direction": None, "flag": None, "reset": False,
         "other_replies": [
             {"major": 0x0C, "minor": 5,
              "parsed": {"object_id": ITEM | 0x80000000,
                         "flag": True, "fragment": 0x90,
                         "raw": "4433229190"}}]},
        "pickup aliased exact")
    check_queued(q, ["700c0511000000443322110000007f000000"],
                 "pickup aliased exact")

    # Identify surfaces exact: ambient text entry, other
    # loot entry, kinds-only dict, queued identify frame.
    identify_idle = {
        "ambient_traffic_seen": False,
        "item_present_after": False,
        "item_present_before": False, "message_kinds": {},
        "new_examine_replies": [], "new_other_loot_replies": [],
        "new_server_texts": [], "new_store_replies": [],
        "new_unbound_examine_replies": [],
        "repository_after": {}, "repository_before": {},
        "repository_delta": False, "reset": False,
        "success": None, "traffic_seen": False}
    s, q = fresh()
    later(lambda: s._record_server_messages(
        frame(0x12, 0x0B, b"\x00ambient chatter\x00")))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    check_envelope(
        res, IDENTIFY_KEYS,
        dict(identify_idle, ambient_traffic_seen=True,
             new_server_texts=[
                 {"text": "ambient chatter", "seq": 1,
                  "feedback_id": 24832,
                  "feedback_name": None}]),
        "identify ambient exact")
    check_queued(q, ["7007070b0000004433221100"],
                 "identify ambient exact")
    s, q = fresh()
    later(lambda: s._record_loot(oid_flag_frame(
        0x19, 0x01, ITEM)))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    check_envelope(
        res, IDENTIFY_KEYS,
        dict(identify_idle, ambient_traffic_seen=True,
             new_other_loot_replies=[
                 {"major": 0x19, "minor": 1,
                  "parsed": {"object_id": ITEM, "flag": True,
                             "fragment": 0x90,
                             "raw": "4433221190"}}]),
        "identify other-loot exact")
    check_queued(q, ["7007070b0000004433221100"],
                 "identify other-loot exact")
    s, q = fresh()
    later(lambda: s._record_message_census(
        frame(0x07, 0x03, struct.pack("<Ii", ITEM, 5))))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    check_envelope(
        res, IDENTIFY_KEYS,
        dict(identify_idle, traffic_seen=True,
             message_kinds={"7,3": 1}),
        "identify kinds exact")
    check_queued(q, ["7007070b0000004433221100"],
                 "identify kinds exact")

    # use_item sent surface + queued bytes exact.
    s, q = fresh()
    sent = s.use_item(ITEM, position=(1, 2, 3))
    check_eq(sent, {"position": [1.0, 2.0, 3.0],
                    "position_source": "explicit",
                    "target_discarded": False,
                    "target_id": None},
             "use_item sent exact")
    check_queued(
        q, ["7006091800000044332211000000803f0000004000004040c4"],
        "use_item")

    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        raise AssertionError(
            "check count %d != %d" % (CHECKS[0], EXPECTED_CHECKS))
    print("test_barter_loot_store_357: ok (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
