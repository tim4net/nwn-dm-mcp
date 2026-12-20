#!/usr/bin/env python3
"""#361: party/chat + attack/examine witness hardening.

Run: python3 tests/test_party_attack_examine_361.py
"""
import os
import queue
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_attack, build_input_examine,
    build_input_follow)
from nwn_dm_mcp.session import PlayerSession, SessionError  # noqa: E402

OID = 0x1234
OWN = 0x2222
NAN = float("nan")
INF = float("inf")


def fresh():
    s = PlayerSession()
    s.state = "in-world"
    s._pinned_own_oid = OWN
    return s


def queued(s):
    out = []
    while True:
        try:
            out.append(s._raw_queue.get_nowait())
        except queue.Empty:
            return out


def refused(fn):
    try:
        fn()
    except (SessionError, ValueError):
        return
    raise AssertionError("call accepted")


def creature_body(oid, strings):
    # Minimal item-kind body is easier: use parse shape via
    # creature fixture from test_player_examine and vary the
    # description/name strings.
    def exo(text):
        raw = text.encode()
        return struct.pack("<I", len(raw)) + raw
    desc, first, last = strings
    return (struct.pack("<I", oid) + exo(desc) + exo(first)
            + exo(last) + struct.pack("<H", 0xFFFE)
            + b"po_test\x00"
            + bytes.fromhex("01010000803f02002c002b00")
            + b"\x86")


def main():
    # 1. Witness timeouts validated before any send, both
    # witnessed forms (examine already had this via #357;
    # attack did not).
    for bad in (NAN, INF, -INF, "soon", None, True, -1, 61):
        s = fresh()
        refused(lambda: s.attack_witnessed(OID, timeout=bad))
        assert queued(s) == [], bad
        s = fresh()
        refused(lambda: s.examine_witnessed(OID, timeout=bad))
        assert queued(s) == [], bad

    # 5. Targeted verbs refuse module/invalid/bool/float/str
    # oids with nothing queued, builders included.
    for bad in (0, -1, 0xFFFFFFFF, True, False, 1.5, "7", None):
        for fn in (build_input_attack, build_input_examine,
                   build_input_follow):
            refused(lambda fn=fn, bad=bad: fn(bad))
        s = fresh()
        refused(lambda: s.attack(bad))
        refused(lambda: s.examine(bad))
        refused(lambda: s.follow(bad))
        refused(lambda: s.attack_witnessed(bad, timeout=0))
        refused(lambda: s.examine_witnessed(bad, timeout=0))
        assert queued(s) == [], bad
    # High-bit wire form still packs and witnesses by mask.
    assert build_input_attack(OID | 0x80000000)

    # 2a. Pre-queue event naming the target does not witness:
    # seq baseline, not wall clock. The event is future-dated
    # so the old received_at >= t0 test would have taken it.
    s = fresh()
    s.object_update_events.append({
        "received_at": time.time() + 60, "object_id": OWN,
        "mask": 0x42, "action_target_id": OID, "oids": [OID]})
    res = s.attack_witnessed(OID, timeout=0.2)
    assert res["witnessed"] is False, res
    assert res["evidence_strength"] == "none", res
    assert len(queued(s)) == 1

    # 2b. Unknown-mask-bit census-only event: weak, named,
    # not witnessed. Census fallback under 0x40 likewise.
    for mask, decoded in ((0x80, None), (0x42, None)):
        s = fresh()
        threading.Timer(0.05, lambda s=s, mask=mask: (
            s.object_update_events.append({
                "received_at": time.time(),
                "object_id": OWN, "mask": mask,
                "action_target_id": decoded,
                "oids": [OID]}))).start()
        res = s.attack_witnessed(OID, timeout=0.4)
        assert res["witnessed"] is False, res
        assert res["evidence_strength"] == "weak", res
        assert res["weak_witnesses"], res
        assert res["weak_witnesses"][0]["evidence"], res

    # 2c. Decoded action target + known own actor: strong.
    s = fresh()
    threading.Timer(0.05, lambda: s.object_update_events.append({
        "received_at": time.time(), "object_id": OWN,
        "mask": 0x42, "action_target_id": OID,
        "oids": [OID]})).start()
    res = s.attack_witnessed(OID, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["evidence_strength"] == "decoded", res
    assert res["witness"]["actor_oid"] == OWN, res

    # 2d. Own unknown: decoded match is weak and named, and
    # a different known actor never witnesses.
    s = fresh()
    s._pinned_own_oid = None
    threading.Timer(0.05, lambda: s.object_update_events.append({
        "received_at": time.time(), "object_id": 0x3333,
        "mask": 0x42, "action_target_id": OID,
        "oids": [OID]})).start()
    res = s.attack_witnessed(OID, timeout=0.4)
    assert res["witnessed"] is False, res
    assert "own" in res["weak_witnesses"][0]["evidence"], res
    s = fresh()
    threading.Timer(0.05, lambda: s.object_update_events.append({
        "received_at": time.time(), "object_id": 0x3333,
        "mask": 0x42, "action_target_id": OID,
        "oids": [OID]})).start()
    res = s.attack_witnessed(OID, timeout=0.3)
    assert res["witnessed"] is False, res
    assert res["evidence_strength"] == "none", res

    # 3/4. Examine: duplicate-string panel change flips the
    # diff (multiset), previous age/seq reported, explicit
    # baseline bindable, seen counts only up to the match.
    s = fresh()
    old = creature_body(OID | 0x80000000,
                        ("Same", "Same", "Tail"))
    s.examine_replies.append({
        "minor": 0x03, "body": old, "at": time.time() - 30})
    new = creature_body(OID | 0x80000000,
                        ("Same", "Same", "Same"))
    def deliver_examine():
        time.sleep(0.05)
        s.examine_replies.append({
            "minor": 0x03, "body": new, "at": time.time()})
        s.examine_replies.append({
            "minor": 0x03,
            "body": creature_body(0x9999 | 0x80000000,
                                  ("X", "Y", "Z")),
            "at": time.time()})
    threading.Thread(target=deliver_examine).start()
    res = s.examine_witnessed(OID, timeout=1.0)
    assert res["replied"] is True, res
    assert res["strings_changed"] is True, res
    assert res["strings_added"].count("Same") == 1, res
    assert res["strings_removed"] == ["Tail"], res
    assert res["seen"] == 1, res
    assert res["previous_age_s"] >= 29, res
    assert res["previous_seq"] is not None, res

    # Explicit baseline: caller-bound previous with identical
    # strings reads unchanged even though history differs,
    # and explicit None means no baseline.
    s = fresh()
    threading.Timer(0.05, lambda: s.examine_replies.append({
        "minor": 0x03, "body": new, "at": time.time()})).start()
    baseline = {"strings": [(0, "Same"), (1, "Same"),
                            (2, "Same")]}
    res = s.examine_witnessed(
        OID, timeout=1.0, previous_reply=baseline)
    assert res["strings_changed"] is False, res
    s = fresh()
    threading.Timer(0.05, lambda: s.examine_replies.append({
        "minor": 0x03, "body": new, "at": time.time()})).start()
    res = s.examine_witnessed(
        OID, timeout=1.0, previous_reply=None)
    assert res["strings_changed"] is None, res

    # Reorder alone is a panel change.
    s = fresh()
    s.examine_replies.append({
        "minor": 0x03,
        "body": creature_body(OID | 0x80000000,
                              ("A", "B", "C")),
        "at": time.time()})
    threading.Timer(0.05, lambda: s.examine_replies.append({
        "minor": 0x03,
        "body": creature_body(OID | 0x80000000,
                              ("B", "A", "C")),
        "at": time.time()})).start()
    res = s.examine_witnessed(OID, timeout=1.0)
    assert res["strings_changed"] is True, res
    assert res["strings_reordered"] is True, res

    # Reconnect during examine wait: reset named, not a
    # silent replied=False on the new list (seq/generation
    # from #357, pinned here).
    s = fresh()
    def reconnect():
        time.sleep(0.05)
        s.examine_replies = []
        s._witness_generation += 1
        s.examine_replies.append({
            "minor": 0x03, "body": new, "at": time.time()})
    threading.Thread(target=reconnect).start()
    res = s.examine_witnessed(OID, timeout=1.0)
    assert res["replied"] is False and res["reset"], res

    # Examine ring bounded with seq (recorder path).
    s = fresh()
    payload = (b"P\x1b\x03"
               + struct.pack("<I", 6 + len(new)) + new)
    for _ in range(s.WITNESS_RING_CAP + 5):
        s._record_examine_replies(payload)
    assert len(s.examine_replies) == s.WITNESS_RING_CAP
    seqs = [r["seq"] for r in s.examine_replies]
    assert seqs == sorted(seqs) and seqs[-1] - seqs[0] == \
        s.WITNESS_RING_CAP - 1, seqs[:3]

    # 6. Respawn refused outside in-world; plain verbs
    # return a queued receipt; state flip between check and
    # queue cannot queue (atomic check-plus-queue: a verb
    # built while in-world but queued after a flip refuses).
    for state in ("disconnected", "connecting", "connected",
                  "character-select"):
        s = fresh()
        s.state = state
        refused(s.respawn)
        assert queued(s) == [], state
    s = fresh()
    receipt = s.respawn()
    assert receipt["queued"] is True, receipt
    assert len(queued(s)) == 1
    s = fresh()
    receipt = s.party_invite(OID)
    assert receipt["queued"] is True, receipt
    assert receipt["state"] == "in-world", receipt
    s = fresh()
    s.state = "connected"
    refused(lambda: s.party_say("hi"))
    assert queued(s) == []

    # Minor: party chat in the window does not witness
    # party_list; only the (14, 3) list reply does.
    s = fresh()
    saved = server.CTX.player
    server.CTX.player = s
    try:
        def party_chat():
            time.sleep(0.05)
            s._record_party(
                b"P\x12\x06" + struct.pack("<I", 11)
                + struct.pack("<I", OID) + b"hi\x00")
        threading.Thread(target=party_chat).start()
        out = server.tool_player_party_list({"timeout": 0.4})
        text = out["content"][0]["text"]
        assert "No party-list reply" in text, text
        assert "Unrelated" in text, text
        def party_list_reply():
            time.sleep(0.05)
            s._record_party(
                b"P\x0e\x03" + struct.pack("<I", 14)
                + struct.pack("<II", 1, OID))
        threading.Thread(target=party_list_reply).start()
        out = server.tool_player_party_list({"timeout": 1.0})
        text = out["content"][0]["text"]
        assert "Party-list reply" in text, text
    finally:
        server.CTX.player = saved

    print("test_party_attack_examine_361: PASS")


if __name__ == "__main__":
    main()
