#!/usr/bin/env python3
"""Célie talk-legs drive, CORRECTED indices -- TAP-FREE (2026-12-08
03:50 campaign session, second run of the hour).

Run #94 Célie retest, talk legs R2-R7. The FIRST run this hour
(probe_celie_talk_legs.py) drove the dialog end to end but sent
VISIBLE positions -- and proved, by the exact one-slot shift in
every leg, that the (20,3) DWORD is the reply's index in the
entry's FULL RepliesList, not the visible position (pass 17's
"position-based" rule was right only where no gated reply
precedes: index 0 is the bag either way, and topic entries have
no hidden replies). The first run's nodes already hold every
flavor-topic text (bag 1, livestock 2, charms 3, silver 4) plus
the hook entry 5 -- reached by full index 1 with no quest effect
(entry 5's rgx_a1_celie re-checks the stage; taptest3 holds none).
This run re-drives R3/R4/R5/R7 under their own labels with the
CORRECTED full indices, then closes with the true exit (full
index 6, "That's all for now.", leads to []).

Leg map (from rgx_celie.dlg, repo module-scripts/rgx_celie.dlg.json):
  R2 bag topic      (full index 0 -> entry 1) -- PASS in run 1
  R3 livestock topic (full index 2 -> entry 2)
  R4 charms topic   (full index 3 -> entry 3)
  R5 silver freight (full index 4 -> entry 4; PR #23 acceptance
      leg for pc_talk_to)
  R6 hook reply     (full index 1 -> entry 5; entry text verified
      in run 1, quest advance still needs a PC holding
      arc1_ribbon stage 1 -- the oak examine, a dedicated run)
  R7 calf-direction (full index 5 -> entry 6)
Exit: full index 6 at the hub; a close draws no new (20,1)/(20,2)
and one (9,12) corollary frame.

Method: same seed as passes 16/17 -- taptest3/legalplayer3 to
Market Square 1 m east of Célie (33.0, 98.0), facing west (180.0);
connect; settle 20 s; bridge inspect RGX_MOUTHPIECE -> oid;
Dialog (6, 0x08) via PlayerSession.dialog_witnessed; then for
each full index in the plan: select it, parse the next (20,1)
entry + (20,2) replies, verify the entry text against the .dlg,
then select index 0 ("Let me ask about something else.") at the
topic entry to return to the hub (entry 7). Flavor topics carry
no action scripts (entry 6's Script is empty; reply 5's Script
is empty), so arc1_quest_state must stay 34 and no rows for
taptest3 must appear.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import os
import sqlite3
import struct
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token, build_message  # noqa: E402
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/celie_talk_legs2_0350.json"
LOG = "/tmp/probe-celie-talk-legs2-0350.log"
CELIE_TAG = "RGX_MOUTHPIECE"
SEED = {"area_tag": "RiverthrowVillageSquare",
        "area_resref": "riverthrowvillag",
        "x": 33.0, "y": 98.0, "z": 0.0, "facing": 180.0}

# Expected entry-text heads from rgx_celie.dlg (verbatim, .dlg.json).
EXPECTED = {
    1: "If I'd tied it, I'd have charged you two silver a knot",
    2: "A calf got ripped clean open near the Cypress Edge last night",
    3: "Half the parish has been at my table since Lent started",
    4: "Only that Captain Thibodeaux's got his ledger tucked under",
    7: "What else? My stall's open and my patience ain't endless",
    6: "The calf's out past the Cypress Edge fence line",
}
ROOT_REPLIES = [
    "Did you tie that new gris-gris bag on the oak?",
    "What have people been saying about the dead livestock?",
    "Are folks buying charms against the rougarou?",
    "Do you know anything about silver freight coming through town?",
    "That's all for now.",
]
TOPIC_REPLIES = ["Let me ask about something else.", "That's all for now."]


def build_dialog_reply(object_id, reply_index, entry_index, flag=0):
    """(20,3): OBJECTID + DWORD reply_index + BYTE flag + DWORD
    entry_index + trailing zero byte (pass 17: the trailing byte
    is structural; the 13-byte form is silently dropped)."""
    return build_message(0x14, 0x03,
                         struct.pack("<I", object_id & 0xFFFFFFFF)
                         + struct.pack("<I", reply_index & 0xFFFFFFFF)
                         + bytes([flag & 0xFF])
                         + struct.pack("<I", entry_index & 0xFFFFFFFF)
                         + b"\x00")


def parse_replies_frame(body_hex):
    b = bytes.fromhex(body_hex)
    entry_index = struct.unpack_from("<I", b, 0)[0]
    count = struct.unpack_from("<I", b, 8)[0]
    off = 12
    replies = []
    for _ in range(count):
        idx = struct.unpack_from("<I", b, off)[0]
        ln = struct.unpack_from("<I", b, off + 4)[0]
        txt = b[off + 8:off + 8 + ln].decode("utf-8", "replace")
        replies.append((idx, txt))
        off += 8 + ln
    return entry_index, replies, b[off:].hex()


def parse_entry_frame(body_hex):
    b = bytes.fromhex(body_hex)
    ln = struct.unpack_from("<I", b, 12)[0]
    raw = b[16:16 + ln]
    if raw and raw[-1] == 0x83:
        raw = raw[:-1]
    return raw.decode("utf-8", "replace")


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


def quest_counts():
    con = sqlite3.connect(DB)
    total = con.execute(
        "SELECT COUNT(*) FROM arc1_quest_state").fetchone()[0]
    mine = con.execute(
        "SELECT COUNT(*) FROM arc1_quest_state"
        " WHERE account = 'taptest3'").fetchone()[0]
    con.close()
    return total, mine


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


def dialog_frames_since(a, mark_census):
    return [ev for ev in a.census[mark_census:] if ev["major"] == 20]


def parse_dialog_pair(frames20):
    """From a list of (20,x) frames, pull the (20,1) entry text and
    the (20,2) replies. Accepts both census events ("body") and
    dialog_witnessed frames ("body_hex"). Returns dict or None."""
    entry_fr = next((fr for fr in frames20 if fr["minor"] == 1), None)
    replies_fr = next((fr for fr in frames20 if fr["minor"] == 2), None)
    if not entry_fr and not replies_fr:
        return None
    out = {}
    if entry_fr:
        out["entry_text"] = parse_entry_frame(
            entry_fr.get("body") or entry_fr.get("body_hex"))
    if replies_fr:
        ei, replies, tail = parse_replies_frame(
            replies_fr.get("body") or replies_fr.get("body_hex"))
        out["entry_index"] = ei
        out["replies"] = replies
        out["replies_tail_hex"] = tail
    return out


def select_reply(a, celie_oid, position, entry_index, watch=10.0):
    """Send one (20,3) reply (POSITION in the replies list, not the
    frame x) and watch for the next dialog node. Returns a step
    dict with the parsed node (or None if nothing arrived)."""
    mark_census = len(a.census)
    mark_kinds = dict(a.kind_counts)
    mark_texts = len(list(a.server_messages))
    t_send = time.time()
    msg = build_dialog_reply(celie_oid, position, entry_index, flag=0)
    a._raw_queue.put(msg)
    log("reply sent: position %d entry %d bytes %s"
        % (position, entry_index, msg.hex()))
    deadline = time.time() + watch
    frames20 = []
    while time.time() < deadline:
        frames20 = dialog_frames_since(a, mark_census)
        if len(frames20) >= 2:
            break
        time.sleep(0.2)
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
    node = parse_dialog_pair(frames20)
    step = {"reply_position": position, "entry_index_sent": entry_index,
            "kinds_delta": kinds, "texts": texts, "frames": frames20,
            "node": node, "advanced": bool(node),
            "nine_twelve": kinds.get("9,12", 0)}
    if node and node.get("entry_text"):
        log("  -> entry %s: %r"
            % (node.get("entry_index"), node["entry_text"][:120]))
    if node and node.get("replies") is not None:
        for pos, (idx, txt) in enumerate(node["replies"]):
            log("     reply pos %d (frame x=%d): %r" % (pos, idx, txt))
    log("  kinds delta: %s texts: %s" % (kinds, texts))
    return step


def dump(result):
    with open(OUT, "w") as f:
        json.dump(result, f, indent=1, default=str)


def main():
    result = {"phase": "celie_talk_legs2_0350", "legs": {}}
    orig = read_row()
    log("original taptest3 row: %s" % orig)
    result["original_row"] = orig
    q_before = quest_counts()
    log("arc1_quest_state before: total=%d taptest3=%d" % q_before)
    result["quest_before"] = q_before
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
        q = BridgeQueue(DB)
        row = q.row(insp_id)
        q.close()
        log("inspect row: %s" % row)
        import re
        mm = re.search(r"oid:([0-9a-fA-F]+)", (row or {}).get("result") or "")
        if not mm:
            log("inspect did NOT resolve -- no Dialog, verdict is the inspect")
            result["legs"]["inspect"] = {"row": row, "celie_oid": None}
            dump(result)
            return
        celie_oid = int(mm.group(1), 16)
        log("Célie oid: 0x%08x" % celie_oid)
        result["celie_oid"] = celie_oid

        age = time.time() - t_inworld
        if age < 20:
            time.sleep(20 - age)
        log("A settled (age %.0f s), 1 m from Célie"
            % (time.time() - t_inworld))

        # --- open the dialog
        w = a.dialog_witnessed(celie_oid, timeout=60.0)
        log("dialog_witnessed on Célie (60 s window): opened=%s frames=%d"
            % (w["opened"], len(w["frames"])))
        result["legs"]["open"] = w
        dump(result)
        if not w["opened"]:
            log("DIALOG DID NOT OPEN -- talk legs cannot run")
            return
        root = parse_dialog_pair(
            [fr for fr in w["frames"] if fr["major"] == 20])
        log("root entry: %r" % (root.get("entry_text") if root else None))
        if root and root.get("replies") is not None:
            for pos, (idx, txt) in enumerate(root["replies"]):
                log("  root reply pos %d (frame x=%d): %r" % (pos, idx, txt))
        root_texts = [t for _, t in (root.get("replies") or [])]
        result["legs"]["open_parsed"] = root
        result["legs"]["root_replies_match"] = (root_texts == ROOT_REPLIES)
        log("root replies match .dlg order: %s"
            % (root_texts == ROOT_REPLIES))
        dump(result)
        if root is None or root.get("entry_index") is None:
            log("no (20,2) at open -- cannot drive replies")
            return
        cur_entry = root["entry_index"]

        # --- R2-R5: each flavor topic, then back to the hub
        # CORRECTED rule (pass 18): the (20,3) DWORD is the reply's
        # index in the entry's FULL RepliesList, not the visible
        # position -- the first run sent visible positions and landed
        # one reply early wherever a gated reply precedes (1->hook,
        # 2->livestock, 3->charms, 4->silver). Full indices here:
        # livestock 2, charms 3, silver 4, calf-direction 5.
        topic_plan = [(2, 2, "R3-livestock"), (3, 3, "R4-charms"),
                      (4, 4, "R5-silver"), (5, 6, "R7-calfdir")]
        for pos, expect_entry, leg in topic_plan:
            step = select_reply(a, celie_oid, pos, cur_entry, watch=10.0)
            node = step.get("node") or {}
            got_entry = node.get("entry_index")
            got_text = node.get("entry_text") or ""
            step["leg"] = leg
            step["expected_entry"] = expect_entry
            step["expected_text_head"] = EXPECTED[expect_entry]
            step["text_match"] = got_text.startswith(
                EXPECTED[expect_entry])
            step["entry_match"] = (got_entry == expect_entry)
            step["replies_match"] = (
                [t for _, t in (node.get("replies") or [])]
                == TOPIC_REPLIES)
            log("%s: entry_match=%s text_match=%s replies_match=%s"
                % (leg, step["entry_match"], step["text_match"],
                   step["replies_match"]))
            result["legs"][leg] = step
            dump(result)
            if not step["advanced"]:
                log("%s did NOT advance -- stopping the drive" % leg)
                return
            # back to the hub: position 0 at the topic entry
            hub = select_reply(a, celie_oid, 0, got_entry, watch=10.0)
            hub_node = hub.get("node") or {}
            hub["leg"] = leg + "-hub-return"
            hub["expected_entry"] = 7
            hub["expected_text_head"] = EXPECTED[7]
            hub["text_match"] = (hub_node.get("entry_text") or "").startswith(
                EXPECTED[7])
            hub["entry_match"] = (hub_node.get("entry_index") == 7)
            hub["replies_match"] = (
                [t for _, t in (hub_node.get("replies") or [])]
                == ROOT_REPLIES)
            log("%s hub-return: entry_match=%s text_match=%s replies_match=%s"
                % (leg, hub["entry_match"], hub["text_match"],
                   hub["replies_match"]))
            result["legs"][leg + "-hub-return"] = hub
            dump(result)
            if not hub["advanced"]:
                log("hub return did NOT advance -- stopping the drive")
                return
            cur_entry = hub_node.get("entry_index")

        # --- exit: full index 6 ("That's all for now.") at the hub.
        # Reply 6 leads to [] (no next entry) -- a close draws NO new
        # (20,1)/(20,2); the (9,12) corollary frame is the acceptance
        # signal (a silently-dropped reply draws nothing at all).
        exit_step = select_reply(a, celie_oid, 6, cur_entry, watch=10.0)
        exit_step["leg"] = "exit"
        exit_step["exit_accepted"] = (
            exit_step.get("nine_twelve", 0) >= 1
            and not exit_step.get("advanced"))
        log("exit: (9,12) frames=%d closed=%s dialog frames=%d"
            % (exit_step.get("nine_twelve", 0),
               exit_step["exit_accepted"], len(exit_step["frames"])))
        result["legs"]["exit"] = exit_step
        dump(result)

        q_after = quest_counts()
        log("arc1_quest_state after: total=%d taptest3=%d" % q_after)
        result["quest_after"] = q_after
        result["quest_unchanged"] = (q_after == q_before)
        loc = read_row()
        log("DB location after probe: %s" % (loc,))
        result["db_location"] = loc
        dump(result)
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
