#!/usr/bin/env python3
"""Lane-4 missing-verbs live probe (INTERACT.md lane-4 pass).

Runs on xps-1 against the SPIKE only (127.0.0.1:51220) as
bot4 / legalplayer4 - the unassigned rig fixture, never a
tester seat, the DM seat, or playbot2. Imports the tree
named by NWN_LANE4_SRC (default: the deployed tree), so
the lane branch can be live-fired before it deploys.

Usage: probe_lane4_verbs.py [door_oid_hex]
  Without a door oid: toggle detect/stealth/parry,
  search skill, taunt/knockdown/disarm against the
  seat's own oid (refusal-path sends - acceptance is
  judged from census/feedback deltas, and a silent
  refusal is recorded as such, never as proof).
  With a door oid: unlock, then lock, then unlock again
  on that door (bridge inspect locked: is the external
  witness, read by the operator around the run).

Evidence JSON under /home/saskia/tapwork/; disconnects
cleanly.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.environ.get(
    "NWN_LANE4_SRC", "/home/saskia/nwn-dm-mcp/src"))

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    FEAT_DISARM, FEAT_KNOCKDOWN, MODE_DETECT, MODE_PARRY,
    MODE_STEALTH, OBJECT_INVALID, SKILL_SEARCH, SKILL_TAUNT,
    load_cdkey_token, parse_feedback_message)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, _walk_messages)

hydrogen.load()
OUT = "/home/saskia/tapwork"


class CensusSession(PlayerSession):
    def __init__(self):
        super().__init__()
        self.census = []
        self.kind_counts = {}

    def _handle_data_payload(self, payload):
        now = time.time()
        for off, d, maj, mino, total in _walk_messages(payload):
            key = (maj, mino)
            self.kind_counts[key] = \
                self.kind_counts.get(key, 0) + 1
            if key == (0x36, 0x02):
                continue
            self.census.append({
                "at": now, "dir": d, "major": maj,
                "minor": mino,
                "body": payload[off + 7:off + total].hex()})
        super()._handle_data_payload(payload)


def connect():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/bot4/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/"
              "flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip())
                 for ln in f if ln.strip()]
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, "bot4", "ADTMLW9U",
                   "", cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer4")
    print("connect:", st.get("phase"), st.get("state"),
          flush=True)
    return s


def feedback_since(s, t0):
    out = []
    for e in s.census:
        if e["at"] < t0:
            continue
        if (e["major"], e["minor"]) == (18, 0x0B):
            try:
                fb = parse_feedback_message(
                    bytes.fromhex(e["body"]))
            except Exception:
                fb = None
            out.append({"at": round(e["at"] - t0, 2),
                        "feedback": fb,
                        "body": e["body"][:80]})
    return out


def step(s, log, label, fn, wait=6.0):
    mark = dict(s.kind_counts)
    t0 = time.time()
    result = None
    try:
        result = fn()
    except Exception as e:
        result = {"error": str(e)}
    time.sleep(wait)
    delta = {"%d,%d" % k: v - mark.get(k, 0)
             for k, v in s.kind_counts.items()
             if v - mark.get(k, 0)}
    entry = {"label": label, "result": result,
             "kinds_delta": delta,
             "feedback": feedback_since(s, t0),
             "server_texts": [
                 {"text": e["text"],
                  "age_s": round(time.time()
                                 - e["received_at"], 1)}
                 for e in list(s.server_messages)
                 if e["received_at"] >= t0]}
    log["steps"].append(entry)
    print(label, json.dumps(entry, default=str)[:600],
          flush=True)
    return entry


def main():
    door_oid = int(sys.argv[1], 16) if len(sys.argv) > 1 \
        else None
    log = {"probe": "lane4_verbs", "door_oid": door_oid,
           "steps": []}
    s = connect()
    try:
        time.sleep(20)  # post-login settle (cast lesson)
        own = s._own_object_id()
        pos = s._own_perceived_position()
        log["own_oid"] = own
        log["own_pos"] = pos
        log["roster"] = s.roster_snapshot()
        log["stream"] = s.object_stream_snapshot()
        print("own", hex(own) if own else None, pos,
              "stream", len(log["stream"]),
              "roster", len(log["roster"]), flush=True)
        xyz = tuple(pos[0]) if pos else (0.0, 0.0, 0.0)

        if door_oid is not None:
            # Locking an OPEN door no-ops (2026-12-15 run:
            # merchants door open:1 locked:0 after a lock
            # send in range). Close first (ChangeDoorState
            # WORD 0, live-proven Dec 11), then lock, then
            # unlock, then reopen (WORD 21) to restore.
            # Bridge inspect rows bracket each leg; the
            # operator reads locked:/open: from the queue.
            from nwn_dm_mcp.bridge import BridgeQueue
            db = ("/home/saskia/nwn-spike/database/"
                  "rougaroux_spike.sqlite3nwnxee")

            def inspect(tag):
                q = BridgeQueue(db)
                rid = q.enqueue("inspect", target_tag=tag)
                q.close()
                return {"inspect_row": rid}

            tag = os.environ.get(
                "NWN_LANE4_DOOR_TAG",
                "dmfi_start_door_merchants")
            step(s, log, "inspect before",
                 lambda: inspect(tag), wait=8)
            step(s, log, "close door (WORD 0)",
                 lambda: s.change_door_state(door_oid, 0),
                 wait=8)
            step(s, log, "inspect closed",
                 lambda: inspect(tag), wait=8)
            step(s, log, "lock door",
                 lambda: s.lock_object_witnessed(
                     door_oid, timeout=6.0), wait=10)
            step(s, log, "inspect locked?",
                 lambda: inspect(tag), wait=8)
            step(s, log, "unlock door",
                 lambda: s.unlock_object_witnessed(
                     door_oid, timeout=6.0), wait=10)
            step(s, log, "inspect unlocked?",
                 lambda: inspect(tag), wait=8)
            step(s, log, "reopen door (WORD 21)",
                 lambda: s.change_door_state(door_oid, 21),
                 wait=8)
            step(s, log, "inspect restored",
                 lambda: inspect(tag), wait=8)

        step(s, log, "toggle detect on",
             lambda: s.toggle_mode(MODE_DETECT))
        step(s, log, "toggle detect off",
             lambda: s.toggle_mode(MODE_DETECT))
        step(s, log, "toggle stealth on",
             lambda: s.toggle_mode(MODE_STEALTH))
        step(s, log, "toggle stealth off",
             lambda: s.toggle_mode(MODE_STEALTH))
        step(s, log, "toggle parry on",
             lambda: s.toggle_mode(MODE_PARRY))
        step(s, log, "toggle parry off",
             lambda: s.toggle_mode(MODE_PARRY))
        step(s, log, "search skill ground",
             lambda: s.use_skill_witnessed(
                 SKILL_SEARCH, OBJECT_INVALID,
                 position=xyz, timeout=6.0), wait=8)
        if own:
            step(s, log, "taunt self (refusal path)",
                 lambda: s.use_skill_witnessed(
                     SKILL_TAUNT, own, position=xyz,
                     timeout=4.0))
            step(s, log, "knockdown self (refusal path)",
                 lambda: s.use_feat_witnessed(
                     FEAT_KNOCKDOWN, own, timeout=4.0))
            step(s, log, "disarm self (refusal path)",
                 lambda: s.use_feat_witnessed(
                     FEAT_DISARM, own, timeout=4.0))
        log["final_stream"] = s.object_stream_snapshot()
    finally:
        try:
            s.disconnect()
        except Exception as e:
            print("disconnect:", e, flush=True)
        path = OUT + "/lane4_verbs_%d.json" % int(time.time())
        with open(path, "w") as f:
            json.dump(log, f, indent=1, default=str)
        print("evidence:", path, flush=True)


if __name__ == "__main__":
    main()
