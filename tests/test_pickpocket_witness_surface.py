#!/usr/bin/env python3
"""Pick-pocket transfer bracket (#105 desk pin).

pick pocket is PARTIAL (queue witness + feedback 150
detected, no transfer yet). use_skill_witnessed routed
skill 13 through the generic _effect_witnessed bracket,
which snapshots object stream / texts / chat / major-18
/ deletes only -- the one thing pick pocket flips on,
the transfer, was not carried: no own-inventory delta,
no feedback classification (observed 57/150 vs predicted
4/5/46/47/48), and no honesty guard in the tool text.

This pin: skill 13 gets a wrapper bracketing the R/I
repository union by oid (gained/lost with names and
tag before/after; an unseen baseline yields unknown,
never every post item as gained; an R->I equip move is
neither gain nor loss), each new feedback id classified
observed/predicted/other without promoting predicted
ids into FEEDBACK_NAMES, success always None (saved
.bic after logout stays the hard witness, gold
included), and the tool text naming the transfer bar.
Other skills keep byte-identical result keys.

Run: python3 tests/test_pickpocket_witness_surface.py
"""
import importlib.util
import os
import struct
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    FEEDBACK_NAMES, PICKPOCKET_PREDICTED_FEEDBACK,
    SKILL_PICKPOCKET, build_input_use_skill)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

TARGET = 0x6001
OWN_ITEM = 0x7001
STOLEN = 0x7002


def feedback_frame(fid):
    body = struct.pack("<H", fid) + b"\x00"
    return (b"P" + bytes([0x12, 0x0B])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def fresh_session():
    sess = PlayerSession()
    sess._check_in_world = lambda what: None
    queued = []
    sess._raw_queue.put = queued.append
    return sess, queued


def set_repo(sess, tag, items):
    sess.repository_items_by_tag[tag] = {
        "received_at": time.time(),
        "items": {it["object_id"]: it for it in items}}


def item(oid, name, tag="R"):
    return {"tag": tag, "op": "A", "object_id": oid,
            "name": name}


def main():
    # Predicted table: canonical home in protocol.py,
    # staging_specs literal must agree, never promoted.
    spec = importlib.util.spec_from_file_location(
        "staging_specs",
        os.path.join(ROOT, "tools", "staging_specs.py"))
    staging = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(staging)
    assert staging.PICKPOCKET_PREDICTED_FEEDBACK == \
        PICKPOCKET_PREDICTED_FEEDBACK, \
        PICKPOCKET_PREDICTED_FEEDBACK
    assert set(PICKPOCKET_PREDICTED_FEEDBACK) == \
        {4, 5, 46, 47, 48}
    assert not (set(PICKPOCKET_PREDICTED_FEEDBACK)
                & set(FEEDBACK_NAMES)), FEEDBACK_NAMES
    assert FEEDBACK_NAMES[57] == \
        "SKILL_PICKPOCKET_TARGET_BROKE"
    assert FEEDBACK_NAMES[150] == \
        "SKILL_PICKPOCKET_ATTEMPT_DETECTED"

    # ---- gained item + feedback classification
    sess, queued = fresh_session()
    set_repo(sess, "R", [item(OWN_ITEM, "Own Dagger")])
    sess._record_server_messages(feedback_frame(150))

    def deliver():
        time.sleep(0.05)
        set_repo(sess, "R", [item(OWN_ITEM, "Own Dagger"),
                             item(STOLEN, "Stolen Gem")])
        for fid in (46, 4, 150, 999):
            sess._record_server_messages(
                feedback_frame(fid))
    threading.Thread(target=deliver, daemon=True).start()
    res = sess.use_skill_witnessed(
        SKILL_PICKPOCKET, TARGET, 0, (1.0, 2.0, 3.0),
        timeout=0.4)
    assert queued[-1] == build_input_use_skill(
        SKILL_PICKPOCKET, TARGET, 0, (1.0, 2.0, 3.0)), queued
    assert res["success"] is None, res
    gained = res["inventory_gained"]
    assert [g["object_id"] for g in gained] == [STOLEN], res
    assert gained[0]["name"] == "Stolen Gem", res
    assert gained[0]["tag_before"] is None, res
    assert gained[0]["tag_after"] == "R", res
    assert res["inventory_lost"] == [], res
    assert res["inventory_before"]["seen"] is True, res
    assert res["inventory_after"]["seen"] is True, res
    classes = {t["feedback_id"]: t for t in
               res["server_texts_new"]}
    assert classes[46]["feedback_class"] == "predicted", res
    assert classes[46]["predicted_name"] == \
        "SKILL_PICKPOCKET_ATTEMPTING_TO_STEAL", res
    assert classes[46]["feedback_name"] is None, res
    assert classes[4]["feedback_class"] == "predicted", res
    assert classes[150]["feedback_class"] == "observed", res
    assert classes[150]["feedback_name"] == \
        "SKILL_PICKPOCKET_ATTEMPT_DETECTED", res
    assert classes[999]["feedback_class"] == "other", res

    # ---- unseen baseline: unknown, not all-gained
    sess, queued = fresh_session()

    def deliver_unseen():
        time.sleep(0.05)
        set_repo(sess, "R", [item(STOLEN, "Stolen Gem")])
    threading.Thread(target=deliver_unseen,
                     daemon=True).start()
    res = sess.use_skill_witnessed(
        SKILL_PICKPOCKET, TARGET, timeout=0.3)
    assert res["inventory_gained"] is None, res
    assert res["inventory_lost"] is None, res
    assert "unseen" in (res["witness_limit"] or ""), res
    assert res["success"] is None, res

    # ---- R->I equip move is neither gain nor loss;
    # a vanished item is lost with tag_before.
    sess, queued = fresh_session()
    set_repo(sess, "R", [item(OWN_ITEM, "Own Dagger"),
                         item(STOLEN, "Stolen Gem")])

    def deliver_move():
        time.sleep(0.05)
        set_repo(sess, "R", [])
        set_repo(sess, "I", [item(OWN_ITEM, "Own Dagger",
                                  tag="I")])
    threading.Thread(target=deliver_move,
                     daemon=True).start()
    res = sess.use_skill_witnessed(
        SKILL_PICKPOCKET, TARGET, timeout=0.3)
    assert res["inventory_gained"] == [], res
    assert [g["object_id"] for g in
            res["inventory_lost"]] == [STOLEN], res
    assert res["inventory_lost"][0]["tag_before"] == "R", res
    assert res["inventory_lost"][0]["tag_after"] is None, res

    # ---- other skills: no pickpocket keys added
    sess, queued = fresh_session()
    res = sess.use_skill_witnessed(18, TARGET, timeout=0.1)
    assert "inventory_gained" not in res, res
    assert "success" not in res, res

    # ---- tool text names the transfer bar + bracket
    class Stub:
        def use_skill_witnessed(self, skill, oid, sub,
                                pos, timeout=6.0):
            return {
                "witnessed": True,
                "witness": {"mask": 0x01},
                "elapsed_s": 0.4, "effect_window_s": 6.0,
                "target_entry_before": None,
                "target_entry_after": None,
                "target_entry_records": [],
                "appeared_object_ids": [],
                "disappeared_object_ids": [],
                "server_texts_new": [{
                    "feedback_id": 4, "feedback_name": None,
                    "feedback_class": "predicted",
                    "predicted_name":
                        "SKILL_PICKPOCKET_STOLE_ITEM",
                    "text": ""}],
                "major18_before": 0, "major18_after": 0,
                "major18_by_minor_new": {},
                "witness_limit": None,
                "success": None,
                "inventory_gained": [{
                    "object_id": STOLEN, "name": "Stolen Gem",
                    "tag_before": None, "tag_after": "R"}],
                "inventory_lost": [],
                "inventory_before": {"seen": True,
                                     "tags": {}},
                "inventory_after": {"seen": True,
                                    "tags": {}},
            }
    orig = server.CTX.player
    server.CTX.player = Stub()
    try:
        out = server.tool_player_use_skill(
            {"skill": "pickpocket", "object_id": TARGET})
    finally:
        server.CTX.player = orig
    text = out["content"][0]["text"]
    assert "Stolen Gem" in text, text
    assert "predicted" in text, text
    assert "SKILL_PICKPOCKET_STOLE_ITEM" in text, text
    assert "not a transfer" in text, text
    assert ".bic" in text, text

    print("test_pickpocket_witness_surface: PASS")


if __name__ == "__main__":
    main()
