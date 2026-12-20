#!/usr/bin/env python3
"""#357: barter/loot/store/inventory witness hardening.

Session-level, fail-pre/pass-post: verdict-kind + identity
binding for barter, finite timeout before send, exact oid
+ buy/sell gold direction in _loot_witnessed, seq marks
reset-safe across reconnect, identify bracket bound to the
item, strict kwargs/bool/position, per-tag refresh.

Run: python3 tests/test_barter_loot_store_357.py
"""
import math
import os
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    OBJECT_INVALID, fragment_byte, parse_barter_reply)
from nwn_dm_mcp.session import PlayerSession, SessionError  # noqa: E402

ITEM = 0x11223344
OTHER = 0x55667788
OWN = 0x01020304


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


def refused(fn, queued, n=None):
    """fn raises SessionError/ValueError, nothing queued.
    Runs in a thread so a pre-fix hang fails fast."""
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
    assert not t.is_alive(), "call parked (timeout not validated)"
    assert isinstance(box.get("err"), (SessionError, ValueError)), box
    if n is not None:
        assert len(queued) == n, queued
    return box["err"]


def main():
    # ---- 1. barter identity binding + verdict kinds
    s, q = fresh()
    # Foreign-partner start does not witness our start.
    later(lambda: s._record_barter(barter_frame(
        2, struct.pack("<II", 0x11111111, 0x22222222))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=0.3)
    assert res["witnessed"] is False, res
    assert res["verdict"] is None, res
    # Bound start witnesses, verdict named started.
    later(lambda: s._record_barter(barter_frame(
        2, struct.pack("<II", OTHER, OWN))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["verdict"] == "started", res
    # Reject naming another recipient does not witness;
    # reject naming ours verdicts refused.
    later(lambda: s._record_barter(barter_frame(
        11, bytes([2, 1]) + struct.pack("<I", 0x99999999))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=0.3)
    assert res["witnessed"] is False, res
    later(lambda: s._record_barter(barter_frame(
        11, bytes([2, 1]) + struct.pack("<I", OTHER))))
    res = s.barter_start_witnessed(OTHER, OWN, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["verdict"] == "refused", res
    # Close in window does not witness accept; named closed.
    later(lambda: s._record_barter(barter_frame(
        4, bytes([fragment_byte([True])]))))
    res = s.barter_accept_witnessed(True, timeout=1.0)
    assert res["witnessed"] is False, res
    assert res["verdict"] == "closed", res
    # Real accept verdicts accepted.
    later(lambda: s._record_barter(barter_frame(
        10, bytes([fragment_byte([True, True])]))))
    res = s.barter_accept_witnessed(True, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["verdict"] == "accepted", res
    # Lock reply BOOL mismatch named, not witnessed.
    later(lambda: s._record_barter(barter_frame(
        8, bytes([fragment_byte([False, False])]))))
    res = s.barter_lock_witnessed(True, timeout=1.0)
    assert res["witnessed"] is False, res
    assert res["verdict"] == "lock_mismatch", res
    later(lambda: s._record_barter(barter_frame(
        8, bytes([fragment_byte([True, False])]))))
    res = s.barter_lock_witnessed(True, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["verdict"] == "locked", res
    # Strict bools: "false" never locks/accepts/opens.
    n = len(q)
    for fn in (lambda: s.barter_lock_list("false"),
               lambda: s.barter_accept("false"),
               lambda: s.barter_window("false"),
               lambda: s.container_page("false"),
               lambda: s.gui_inventory(open_="false")):
        refused(fn, q, n)

    # ---- 2. timeout validated before send, all entry points
    s, q = fresh()
    for bad in (math.nan, math.inf, "1", True, -1, 3600):
        n = len(q)
        refused(lambda b=bad: s.barter_start_witnessed(
            OTHER, OWN, timeout=b), q, n)
        refused(lambda b=bad: s.pickup_witnessed(
            ITEM, timeout=b), q, n)
        refused(lambda b=bad: s.store_identify_witnessed(
            ITEM, timeout=b), q, n)
        refused(lambda b=bad: s.inventory_read(
            refresh=True, timeout=b), q, n)
        refused(lambda b=bad: s.inventory_witnessed(
            "equip", ITEM, timeout=b), q, n)

    # ---- 3. loot exact oid, direction, flag, pre-send
    s, q = fresh()
    # Top-bit-aliased oid reply does not witness.
    later(lambda: s._record_loot(oid_flag_frame(
        0x0C, 0x05, ITEM | 0x80000000)))
    res = s.pickup_witnessed(ITEM, timeout=0.3)
    assert res["witnessed"] is False, res
    assert res["other_replies"], res
    # Exact oid witnesses; flag named in verdict surface.
    later(lambda: s._record_loot(oid_flag_frame(
        0x0C, 0x05, ITEM, flag=False)))
    res = s.pickup_witnessed(ITEM, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["flag"] is False, res
    # Pre-send reply (recorded before the call) never
    # witnesses, even landing after a wall-clock t0.
    s._record_loot(oid_flag_frame(0x0C, 0x05, ITEM))
    res = s.pickup_witnessed(ITEM, timeout=0.3)
    assert res["witnessed"] is False, res
    # Buy/sell direction via store-gold baseline: baseline
    # gold 500 (panel), a confirm at 750 is sell-direction
    # and does not witness a buy; 400 does.
    panel = (bytes([0]) + struct.pack("<h", 100)
             + bytes([90, 0]) + struct.pack("<iii", 0, 0, 500)
             + b"\x80\x90")
    s._record_loot(frame(0x07, 0x04, panel))
    later(lambda: s._record_loot(confirm_frame(ITEM, 750)))
    res = s.store_buy_witnessed(ITEM, timeout=0.3)
    assert res["witnessed"] is False, res
    later(lambda: s._record_loot(confirm_frame(ITEM, 400)))
    res = s.store_buy_witnessed(ITEM, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["direction"] == "buy", res
    # And a buy-direction confirm does not witness a sell
    # (baseline now 400 from the last confirm).
    later(lambda: s._record_loot(confirm_frame(ITEM, 300)))
    res = s.store_sell_witnessed(ITEM, timeout=0.3)
    assert res["witnessed"] is False, res
    later(lambda: s._record_loot(confirm_frame(ITEM, 650)))
    res = s.store_sell_witnessed(ITEM, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["direction"] == "sell", res
    # No baseline: witnessed but direction honestly unknown.
    s2, _q2 = fresh()
    later(lambda: s2._record_loot(confirm_frame(ITEM, 500)))
    res = s2.store_buy_witnessed(ITEM, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["direction"] == "unknown", res
    # Cancel minor verdicts cancelled, still witnessed.
    later(lambda: s._record_loot(frame(
        0x0C, 0x02, struct.pack("<II", ITEM, 4)
        + bytes([fragment_byte([False])]))))
    res = s.inventory_witnessed("equip", ITEM, timeout=1.0,
                                slot=4)
    assert res["witnessed"] is True, res
    assert res["verdict"] == "cancelled", res

    # ---- 4. seq marks: reset mid-witness, bounded rings,
    # census eviction does not shift identify kinds
    s, q = fresh()
    # Fill loot ring past cap; recorder trims bounded.
    for i in range(1100):
        s._record_loot(oid_flag_frame(0x0C, 0x05, 0x9000 + i))
    assert len(s.loot_events) <= 1000, len(s.loot_events)
    seqs = [e["seq"] for e in s.loot_events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    # Witness spanning a list reset reports reset.
    def reset_lists():
        s.loot_events = []
        s.barter_events = []
        s._witness_generation = getattr(
            s, "_witness_generation", 0) + 1
    later(reset_lists)
    res = s.pickup_witnessed(ITEM, timeout=2.0)
    assert res["witnessed"] is False, res
    assert res["verdict"] == "reset", res
    assert res["reset"] is True, res
    # Census eviction: fill message census past cap, then
    # identify kinds count only post-mark kinds.
    s, q = fresh()
    for _ in range(1100):
        s._record_message_census(confirm_frame(ITEM, 1))
    later(lambda: s._record_message_census(
        frame(0x07, 0x03, struct.pack("<Ii", ITEM, 5))))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    assert res["message_kinds"].get("7,3") == 1, res

    # ---- 5. identify bracket binding + honest traffic_seen
    s, q = fresh()
    # Ambient server text alone is not identify traffic.
    def ambient():
        s._record_server_messages(
            frame(0x12, 0x0B, b"\x00ambient chatter\x00"))
    later(ambient)
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    assert res["traffic_seen"] is False, res
    assert res["ambient_traffic_seen"] is True, res
    assert res["success"] is None, res
    # Kinds-only window is not silence.
    s, q = fresh()
    later(lambda: s._record_message_census(
        frame(0x07, 0x03, struct.pack("<Ii", ITEM, 5))))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    assert res["traffic_seen"] is True, res
    # Container-major loot reply is labelled other, not
    # store traffic.
    s, q = fresh()
    later(lambda: s._record_loot(oid_flag_frame(
        0x19, 0x01, ITEM)))
    res = s.store_identify_witnessed(ITEM, timeout=0.3)
    assert res["new_store_replies"] == [], res
    assert res["new_other_loot_replies"], res
    assert res["new_other_loot_replies"][0]["major"] == 0x19, res
    assert res["traffic_seen"] is False, res

    # ---- 6. session argument handling
    s, q = fresh()
    n = len(q)
    refused(lambda: s.inventory_witnessed(
        "equip", ITEM, slots=4), q, n)
    err = refused(lambda: s.inventory_witnessed(
        "repository_move", ITEM), q, n)
    assert "repository_id" in str(err), err
    refused(lambda: s.inventory_witnessed(["equip"], ITEM), q, n)
    # Drop with only x: hybrid position refused.
    s.current_area = {"position": [10.0, 20.0, 0.0]}
    refused(lambda: s.inventory_witnessed(
        "drop", ITEM, x=1.0), q, n)
    # use_item position strictness.
    for bad in ("123", (math.nan, 0, 0), (True, 0, 0),
                {"x": 1, "y": 2, "z": 3}, (1.0, 2.0)):
        refused(lambda b=bad: s.use_item(
            ITEM, position=b), q, n)
    sent = s.use_item(ITEM, position=(1, 2, 3))
    assert sent["position"] == [1.0, 2.0, 3.0], sent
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
    assert res["refreshed"] is False, res
    assert res["refreshed_tags"] == {"R": True, "I": False}, res

    # elapsed_s sub-50ms witness does not round to 0.0
    s, q = fresh()
    later(lambda: s._record_loot(oid_flag_frame(
        0x0C, 0x05, ITEM)), delay=0.01)
    res = s.pickup_witnessed(ITEM, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["elapsed_s"] > 0, res

    print("test_barter_loot_store_357: ok")


if __name__ == "__main__":
    main()
