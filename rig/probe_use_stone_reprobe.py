#!/usr/bin/env python3
"""Stone dialog re-probe -- TAP-FREE (2026-12-07 17:05 open-loops run).

Lane 3 Run 4 (ninth pass) traced an in-range Use on the Heroes
Stone completing via the +0x60b timed branch with no dialog on
the wire. Two confounds have since landed:

  (1) Desk read (this run, AIActionUseObject @0x582130): the
      in-range classification sends a PLACEABLE to +0x938, which
      posts a CScriptEvent id 25 via CServerAIMaster and only THEN
      falls into the +0x60b DELAYSET (jmp 0x582734). Lane 3s
      DELAYSET breakpoint cannot tell the generic +0x60b path
      from the +0x938 placeable path -- both converge there.
      So Run 4 does NOT prove the stone skipped its placeable
      branch.
  (2) Lane 2 (tenth pass): the seat was silently dropping every
      COMPRESSED frame (0x0F/0x08/0x0E) pre-logging, and the
      (0x1B) reply itself rode that path. Any dialog frame that
      rode the compressed path was dropped too -- Run 4 ran on
      the pre-fix seat.

This probe re-runs the in-range stone Use on the FIXED seat
(Lane 2 compression + ack fix deployed to the rig tree) with no
tap attach: connect taptest3 seeded at the stone standoff,
settle 20 s, Use the stone (bit 0x40, the plain GUI left-click),
watch 60 s. Verdict is the census: any dialog-family kind or
server text in the window, or a clean baseline-only delta.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import os
import re
import sqlite3
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/use_stone_reprobe_1705.json"
LOG = "/tmp/probe-use-stone-reprobe-1705.log"
STONE_TAG = "x3_plc_gg001"
ENTRY = (40.7, 17.0)
STANDOFF = (35.41, 46.39)


class CensusSession(PlayerSession):
    def __init__(self):
        super().__init__()
        self.census = []
        self.kind_counts = {}

    def _handle_data_payload(self, payload):
        now = time.time()
        for off, d, maj, mino, total in _walk_messages(payload):
            key = (maj, mino)
            self.kind_counts[key] = self.kind_counts.get(key, 0) + 1
            if key in ((0x36, 0x02),):
                continue
            self.census.append({
                "at": now, "dir": d, "major": maj, "minor": mino,
                "body": payload[off + 7:off + total].hex()})
        super()._handle_data_payload(payload)


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def seed_location(x, y):
    con = sqlite3.connect(DB)
    con.execute("UPDATE arc1_player_location SET x = %s, y = %s,"
                " z = 0.0 WHERE account = 'taptest3'" % (x, y))
    con.commit()
    con.close()


def db_location():
    con = sqlite3.connect(DB)
    row = con.execute(
        "SELECT x, y FROM arc1_player_location"
        " WHERE account = 'taptest3'").fetchone()
    con.close()
    return row


def connect_a():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    for attempt in range(6):
        s = CensusSession()
        try:
            st = s.connect("127.0.0.1", 51220, "taptest3", "N6DCP6YA",
                           "", cdkey, flood, in_world_timeout=45.0,
                           character="legalplayer3")
        except SessionError as e:
            log("connect A attempt %d refused: %s"
                % (attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect A attempt %d: %s %s"
            % (attempt + 1, st.get("phase"), st.get("state")))
        if st.get("phase") == "in-world":
            return s
        try:
            s.disconnect()
        except Exception:
            pass
        time.sleep(25)
    raise RuntimeError("could not seat A after retries")


def wait_stream(s, timeout=40.0):
    t0 = time.time()
    last, stable = -1, 0
    while time.time() - t0 < timeout:
        n = len(s.object_stream_snapshot())
        if n == last and n > 0:
            stable += 1
            if stable >= 3:
                break
        else:
            stable, last = 0, n
        time.sleep(1.0)
    log("stream objects: %s" % last)
    return last


def main():
    result = {"phase": "use_stone_reprobe_1705", "steps": []}
    q = BridgeQueue(DB)
    insp_id = q.enqueue("inspect", target_tag=STONE_TAG)
    q.close()
    seed_location(*STANDOFF)
    log("seeded taptest3 saved location -> stone standoff %s" % (STANDOFF,))
    a = connect_a()
    t_inworld = time.time()
    wait_stream(a)
    time.sleep(3)
    log("A own oid: 0x%08x"
        % a.perception_snapshot()["own"]["object_id"])
    q = BridgeQueue(DB)
    row = q.row(insp_id)
    q.close()
    log("inspect row: %s" % row)
    mm = re.search(r"oid:([0-9a-fA-F]+)", (row or {}).get("result") or "")
    stone_oid = int(mm.group(1), 16)
    log("stone oid: 0x%08x" % stone_oid)
    result["steps"].append({"inspect": row, "stone_oid": stone_oid})

    age = time.time() - t_inworld
    if age < 20:
        time.sleep(20 - age)
    log("A settled (age %.0f s), at the stone standoff"
        % (time.time() - t_inworld))

    mark_kinds = dict(a.kind_counts)
    mark_census = len(a.census)
    mark_texts = len(list(a.server_messages))
    w = a.use_object_witnessed(stone_oid, bit_byte=0x40, timeout=4.0)
    log("use_object_witnessed (bits 0x40) on stone: %s" % w)
    result["steps"].append({"use_witness": w})

    log("watching 60 s for dialog frames / server text ...")
    try:
        time.sleep(60)
        kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
                 for k, v in a.kind_counts.items()
                 if v - mark_kinds.get(k, 0)}
        texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
        new_events = a.census[mark_census:]
        loc = db_location()
        log("kinds delta: %s" % kinds)
        log("server texts: %s" % texts)
        log("new census events: %d" % len(new_events))
        for ev in new_events:
            if (ev["major"], ev["minor"]) not in ((5, 1), (54, 2), (3, 3)):
                log("  NON-BASELINE kind (%d,%d) body %s"
                    % (ev["major"], ev["minor"], ev["body"][:200]))
        log("DB location after watch: %s" % (loc,))
        result["steps"].append({"kinds_delta": kinds, "texts": texts,
                                "new_events": new_events,
                                "db_location": loc})
        with open(OUT, "w") as f:
            json.dump(result, f, indent=1, default=str)
    finally:
        try:
            a.disconnect()
        except Exception as e:
            log("disconnect failed: %s" % e)
        time.sleep(2)
        seed_location(*ENTRY)
        log("taptest3 saved location restored -> entry cluster %s"
            % (ENTRY,))
    log("DONE")


if __name__ == "__main__":
    main()
