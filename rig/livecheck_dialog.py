#!/usr/bin/env python3
"""Live retest of player_examine / player_dialog /
player_dialog_reply through the glimmer-player feed (8800),
on the fresh post-restart module (Celie state reset by the
restart). Seeds the glimmer seat to the Market Square standoff
(33, 98), connects, settles 20 s, examines Celie, opens her
dialog, selects the first reply by its full-RepliesList slot
index, disconnects, restores the seat's saved location row.
Prints a JSON verdict. Runs on xps-1.
"""
import json
import sqlite3
import sys
import time
import urllib.request

FEED = "http://127.0.0.1:8800/call"
DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
ACCOUNT = "glimmer"
SEED = ("RiverthrowVillageSquare", "riverthrowvillag",
        33.0, 98.0, 0.0, 180.0)
CELIE_OID = 0x4DD3

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")
from nwn_dm_mcp.protocol import parse_dialog_replies_frame  # noqa: E402

out = {"steps": []}


def call(tool, args=None, timeout=120):
    req = urllib.request.Request(
        FEED,
        data=json.dumps({"tool": tool, "args": args or {}}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        res = json.loads(r.read().decode())
    out["steps"].append({"tool": tool, "ok": res.get("ok"),
                         "text": (res.get("text") or "")[:1500]})
    return res


def read_row():
    con = sqlite3.connect(DB)
    row = con.execute(
        "SELECT area_tag, area_resref, x, y, z, facing"
        " FROM arc1_player_location WHERE account = ?",
        (ACCOUNT,)).fetchone()
    con.close()
    return row


def write_row(r):
    con = sqlite3.connect(DB)
    con.execute(
        "UPDATE arc1_player_location SET area_tag = ?,"
        " area_resref = ?, x = ?, y = ?, z = ?, facing = ?"
        " WHERE account = ?",
        (r[0], r[1], r[2], r[3], r[4], r[5], ACCOUNT))
    con.commit()
    con.close()


orig = read_row()
out["orig_row"] = orig
try:
    write_row(SEED)
    call("player_connect", {}, timeout=180)
    time.sleep(20)  # settle: early sends die at TGTNULL
    call("player_status")
    ex = call("player_examine", {"object_id": CELIE_OID,
                                 "timeout": 10})
    out["examine_replied"] = "Reply:" in (ex.get("text") or "")
    dg = call("player_dialog", {"object_id": CELIE_OID,
                                "timeout": 12})
    text = dg.get("text") or ""
    out["dialog_opened"] = "Conversation traffic arrived" in text
    entry_index, slot, rtext = None, None, None
    for line in text.splitlines():
        if "(20, 2)" in line and "bytes:" in line:
            body_hex = line.rsplit("bytes:", 1)[1].strip()
            entry_index, replies, gated, _tail = \
                parse_dialog_replies_frame(bytes.fromhex(body_hex))
            if replies:
                slot, rtext = replies[0]
    out["entry_index"] = entry_index
    out["first_reply"] = [slot, rtext]
    if slot is not None:
        rp = call("player_dialog_reply",
                  {"object_id": CELIE_OID, "reply_index": slot,
                   "entry_index": entry_index, "timeout": 12})
        rt = rp.get("text") or ""
        out["reply_advanced"] = ("advanced within" in rt
                                 or "accepted within" in rt)
        out["reply_text_tail"] = rt[-400:]
    call("player_disconnect", {})
finally:
    if orig:
        write_row(orig)
    out["row_restored"] = read_row() == orig

print(json.dumps(out, indent=1, default=str))
