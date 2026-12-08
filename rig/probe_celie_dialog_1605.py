#!/usr/bin/env python3
"""Célie dialog-open re-probe -- TAP-FREE (2026-12-08 02:05 open-loops run).

Run #94 Célie retest, talk legs R2-R7. The 01:35 campaign probe
(probe_celie_use.py) proved a protocol seat's in-range Use does
NOT open Célie's conversation (walk-then-silence, no dialog
frames). Glimmer's desk read (INTERACT.md pass 15, nwn-dm-mcp
draft PR #31) found why: creature talk is Dialog (6, 0x08),
not Use -- AIActionUseObject routes creatures to a silent
500 ms DELAYSET completion, while the (6, 0x08) dispatcher
case queues action 24 (AIActionDialogObject), which walks
into conversation range and posts CScriptEvent 7 to the
target; the target's OnConversation script then calls
BeginConversation. Saskia verified the (6, 0x08) handler
+ action + event-7 post from the spike binary copy this
run (INTERACT.md pass 16, OPEN-LOOPS 02:05 session).

Method: same seed as the Use probe -- taptest3/legalplayer3
to Market Square 1 m east of Célie (33.0, 98.0), facing west
(180.0); connect; settle 20 s; bridge inspect RGX_MOUTHPIECE
-> oid; Dialog (6, 0x08) via PlayerSession.dialog_witnessed
with a 60 s window; verdict is the census: a (20, 1) dialog
entry (SendServerToPlayerDialogEntry, major 0x14 minor 1 --
pinned from the binary this run) means the conversation
OPENED; baseline-only delta means Dialog alone does not
open it. Reply selection is NOT attempted -- it comes after
a recorded open.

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
OUT = "/home/saskia/tapwork/celie_dialog_1605.json"
LOG = "/tmp/probe-celie-dialog-1605.log"
CELIE_TAG = "RGX_MOUTHPIECE"
SEED = {"area_tag": "RiverthrowVillageSquare",
        "area_resref": "riverthrowvillag",
        "x": 33.0, "y": 98.0, "z": 0.0, "facing": 180.0}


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
    with open(LOG, "a") as f:
        f.write(line + "\n")
    try:
        print(line, flush=True)
    except (BrokenPipeError, OSError):
        pass


def read_row():
    con = sqlite3.connect(DB)
    row = con.execute(
        "SELECT area_tag, area_resref, x, y, z, facing"
        " FROM arc1_player_location WHERE account = 'taptest3'").fetchone()
    con.close()
    return {"area_tag": row[0], "area_resref": row[1], "x": row[2],
            "y": row[3], "z": row[4], "facing": row[5]}


def write_row(r):
    con = sqlite3.connect(DB)
    con.execute(
        "UPDATE arc1_player_location SET area_tag = ?, area_resref = ?,"
        " x = ?, y = ?, z = ?, facing = ? WHERE account = 'taptest3'",
        (r["area_tag"], r["area_resref"], r["x"], r["y"], r["z"],
         r["facing"]))
    con.commit()
    con.close()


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
    result = {"phase": "celie_dialog_1605", "steps": []}
    con = sqlite3.connect(DB)
    pend = con.execute(
        "SELECT id, actor_tag, action FROM bridge_action_queue"
        " WHERE status = 'pending'").fetchall()
    con.close()
    log("pre-flight pending bridge rows: %s" % (pend,))
    result["steps"].append({"preflight_pending": [list(r) for r in pend]})
    orig = read_row()
    log("original taptest3 row: %s" % orig)
    result["steps"].append({"original_row": orig})
    q = BridgeQueue(DB)
    insp_id = q.enqueue("inspect", target_tag=CELIE_TAG)
    q.close()
    write_row(SEED)
    log("seeded taptest3 saved location -> Célie standoff %s" % (SEED,))
    a = connect_a()
    t_inworld = time.time()
    try:
        wait_stream(a)
        time.sleep(3)
        try:
            log("A own oid: 0x%08x"
                % a.perception_snapshot()["own"]["object_id"])
        except Exception as e:
            log("own oid read failed: %s" % e)
        q = BridgeQueue(DB)
        row = q.row(insp_id)
        q.close()
        log("inspect row: %s" % row)
        mm = re.search(r"oid:([0-9a-fA-F]+)", (row or {}).get("result") or "")
        if not mm:
            log("inspect did NOT resolve -- no Dialog, verdict is the inspect")
            result["steps"].append({"inspect": row, "celie_oid": None})
            with open(OUT, "w") as f:
                json.dump(result, f, indent=1, default=str)
        else:
            celie_oid = int(mm.group(1), 16)
            log("Célie oid: 0x%08x" % celie_oid)
            result["steps"].append({"inspect": row, "celie_oid": celie_oid})

            age = time.time() - t_inworld
            if age < 20:
                time.sleep(20 - age)
            log("A settled (age %.0f s), 1 m from Célie"
                % (time.time() - t_inworld))

            mark_kinds = dict(a.kind_counts)
            mark_census = len(a.census)
            mark_texts = len(list(a.server_messages))
            w = a.dialog_witnessed(celie_oid, timeout=60.0)
            log("dialog_witnessed on Célie (60 s window): %s" % w)
            result["steps"].append({"dialog_witness": w})

            kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
                     for k, v in a.kind_counts.items()
                     if v - mark_kinds.get(k, 0)}
            texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
            new_events = a.census[mark_census:]
            loc = read_row()
            log("kinds delta: %s" % kinds)
            log("server texts: %s" % texts)
            log("new census events: %d" % len(new_events))
            for ev in new_events:
                if (ev["major"], ev["minor"]) not in ((5, 1), (54, 2), (3, 3)):
                    log("  NON-BASELINE kind (%d,%d) body %s"
                        % (ev["major"], ev["minor"], ev["body"][:200]))
            dialog_frames = [ev for ev in new_events
                             if ev["major"] == 20]
            log("dialog-family (major 20) frames: %d" % len(dialog_frames))
            for ev in dialog_frames:
                log("  DIALOG kind (20,%d) body %s"
                    % (ev["minor"], ev["body"][:300]))
            log("DB location after watch: %s" % (loc,))
            result["steps"].append({"kinds_delta": kinds, "texts": texts,
                                    "new_events": new_events,
                                    "dialog_frames": dialog_frames,
                                    "db_location": loc})
            with open(OUT, "w") as f:
                json.dump(result, f, indent=1, default=str)
    finally:
        try:
            a.disconnect()
        except Exception as e:
            log("disconnect failed: %s" % e)
        time.sleep(2)
        write_row(orig)
        log("taptest3 saved location restored -> %s" % (orig,))
    log("DONE")


if __name__ == "__main__":
    main()
