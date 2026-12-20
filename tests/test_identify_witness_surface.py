#!/usr/bin/env python3
"""Identify witness surface (#105 desk pin).

Rows: identify PARTIAL (lore route live PASS, store
control owed). Both verbs exist -- lore examine
(6, 5) -> ItemData (0x1B, 0x02), store identify
(7, 7) PayToIdentifyItem -- but the witness surface
did not: store identify was fire-and-forget, so any
reply / feedback / repository delta landed after the
tool returned and was unattributable, and the tool
told the caller to witness gold/item state that no
surface bracketed (own gold is still unreadable).
The lore panel carried only an unstructured string
scan, so a baseline vs post-roll strings flip had
to be eyeballed across two tool results.

This pin: store_identify_witnessed waits the full
window and brackets it (new server texts with
feedback ids, new loot/store replies, new examine
panels, message-kind delta, repository item
presence before/after per tag); parse_examine_reply
gives item panels a structured panel dict with
identified_state explicitly undecoded (no fixture
pins a flag offset -- strings are the witness);
examine_witnessed diffs panel strings against the
previous reply for the same target.

Run: python3 tests/test_identify_witness_surface.py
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
    build_store_identify, parse_examine_reply)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

ITEM = 0x52E9


def exo(text):
    raw = text.encode()
    return struct.pack("<I", len(raw)) + raw


def item_panel_frame(item, name, desc):
    body = struct.pack("<I", item) + exo(name) + exo(desc) \
        + b"\x00"
    return (b"P" + bytes([0x1B, 0x02])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def feedback_frame(fid, text=None):
    body = struct.pack("<H", fid)
    if text is not None:
        body += exo(text)
    body += b"\x00"
    return (b"P" + bytes([0x12, 0x0B])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def store_confirm_frame(item, gold):
    body = struct.pack("<Ii", item, gold)
    return (b"P" + bytes([0x07, 0x03])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def fresh_session():
    sess = PlayerSession()
    # In-world for real (#361): queueing rechecks state
    # atomically, so stubbing the check no longer bypasses.
    sess.state = "in-world"
    queued = []
    sess._raw_queue.put = queued.append
    return sess, queued


def main():
    # ---- item panel: structured, flag honestly undecoded
    frame = item_panel_frame(ITEM, "Magic Amulet",
                             "A humming amulet.")
    parsed = parse_examine_reply(frame)
    assert parsed["kind"] == "item", parsed
    panel = parsed["panel"]
    assert panel["target_oid"] == ITEM, panel
    texts = [s["text"] for s in panel["strings"]]
    assert texts == ["Magic Amulet", "A humming amulet."], panel
    assert all(isinstance(s["offset"], int)
               for s in panel["strings"]), panel
    assert panel["identified_state"] == "undecoded", panel

    # ---- lore diff: baseline vs post-roll strings flip
    sess, queued = fresh_session()
    sess._record_examine_replies(
        item_panel_frame(ITEM, "Unidentified Amulet",
                         "An amulet."))
    sess._record_examine_replies(
        item_panel_frame(0x9999, "Other", "Other desc."))

    def deliver_examine():
        time.sleep(0.05)
        sess._record_examine_replies(frame)
    threading.Thread(target=deliver_examine,
                     daemon=True).start()
    res = sess.examine_witnessed(ITEM, timeout=2.0)
    assert res["replied"], res
    assert res["strings_changed"] is True, res
    assert "Magic Amulet" in res["strings_added"], res
    assert "Unidentified Amulet" in res["strings_removed"], res
    assert res["previous_reply"]["panel"]["strings"], res

    # Same strings again: no change, previous still named.
    threading.Thread(target=deliver_examine,
                     daemon=True).start()
    res = sess.examine_witnessed(ITEM, timeout=2.0)
    assert res["replied"], res
    assert res["strings_changed"] is False, res
    assert res["strings_added"] == [], res
    assert res["strings_removed"] == [], res

    # ---- store identify: full-window bracket
    sess, queued = fresh_session()
    sess.repository_items_by_tag["R"] = {
        "received_at": time.time(),
        "items": {ITEM: {"tag": "R", "op": "A",
                         "object_id": ITEM,
                         "name": "Unidentified Amulet"}}}
    # Pre-window traffic must not be attributed.
    sess._record_server_messages(feedback_frame(204, "before"))
    sess._record_loot(store_confirm_frame(ITEM, 1))

    def deliver_store():
        time.sleep(0.05)
        sess._record_server_messages(
            feedback_frame(204, "identified"))
        sess._record_loot(store_confirm_frame(ITEM, 500))
        sess._record_examine_replies(frame)
        sess._record_message_census(
            store_confirm_frame(ITEM, 500))
    threading.Thread(target=deliver_store,
                     daemon=True).start()
    t0 = time.time()
    res = sess.store_identify_witnessed(ITEM, timeout=0.4)
    # Waits the full window: effect traffic lands after
    # any first reply, so an early return loses it.
    assert time.time() - t0 >= 0.35, res
    assert queued[-1] == build_store_identify(ITEM), queued
    assert res["traffic_seen"] is True, res
    assert res["success"] is None, res  # never claimed
    texts = [e["text"] for e in res["new_server_texts"]]
    assert any("identified" in t for t in texts), res
    assert not any("before" in t for t in texts), res
    fids = [e.get("feedback_id")
            for e in res["new_server_texts"]]
    assert 204 in fids, res
    assert res["new_store_replies"], res
    assert res["new_store_replies"][0]["parsed"][
        "store_gold"] == 500, res
    assert res["new_examine_replies"], res
    assert res["repository_before"]["R"]["object_id"] == ITEM, res
    assert res["repository_after"]["R"]["object_id"] == ITEM, res
    assert res["item_present_before"] is True, res
    assert res["item_present_after"] is True, res

    # Silence: traffic_seen False, still no success claim,
    # and the bracket says what was checked.
    sess, queued = fresh_session()
    res = sess.store_identify_witnessed(ITEM, timeout=0.2)
    assert res["traffic_seen"] is False, res
    assert res["success"] is None, res
    assert res["new_server_texts"] == [], res
    assert res["item_present_before"] is False, res
    assert queued[-1] == build_store_identify(ITEM), queued

    # ---- tool: identify goes through the witnessed twin
    class Stub:
        def __init__(self):
            self.calls = []

        def store_identify_witnessed(self, item, timeout=4.0):
            self.calls.append(("identify_w", item, timeout))
            return {
                "traffic_seen": True, "success": None,
                "elapsed_s": 0.4,
                "new_server_texts": [{
                    "text": "identified", "seq": 7,
                    "feedback_id": 204,
                    "feedback_name": "SEND_MESSAGE_TO_PC"}],
                "new_store_replies": [],
                "new_examine_replies": [],
                "item_present_before": True,
                "item_present_after": True,
            }
    stub = Stub()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        out = server.tool_player_store(
            {"action": "identify", "item_id": ITEM})
    finally:
        server.CTX.player = orig
    assert stub.calls == [("identify_w", ITEM, 4.0)], stub.calls
    text = out["content"][0]["text"]
    assert "204" in text, text
    assert "not" in text.lower() and "success" in text.lower(), text

    print("test_identify_witness_surface: PASS")


if __name__ == "__main__":
    main()
