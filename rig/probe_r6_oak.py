#!/usr/bin/env python3
"""R6 quest-advance probe -- TAP-FREE (2026-12-08 17:05 open-loops run).

Run #94 Célie retest, leg R6: the oak examine path. Chain (CAMPAIGN.md,
rgx_arc1_oak.nss + rgx_a1_celie.nss, repo module-scripts/):
  1. First Use on the ribbon oak (placeable RGX_ARC1_OAK, plc_tree at
     (42.2, 97.4) in Market Square, OnUsed=rgx_arc1_oak) by a PC with no
     arc1_ribbon stage gives arc1_ribbon stage 1 (party-wide journal +
     per-member DB row) and fires combat beat 1: 3 gibberlings
     (zep_gibber_001) out of the root hollow at RGX_ARC1_OAK_WP.
  2. Célie dialog, root reply full index 1 ("I looked at the bag on
     the oak...", gated rgx_a1_celcnd on ribbon stage 1) -> entry 5,
     whose hook script rgx_a1_celie completes arc1_ribbon (stage 2),
     grants 150 XP, and gives arc1_dogs stage 1.
Verdict is the DB: arc1_quest_state rows for taptest3 (ribbon 1 after
leg 1; ribbon 2 + dogs 1 after leg 2), plus the DMVOICE lines in the
spike log and the seat's floating-text/server-text witness.

SCOPE NOTES (read before running the full mode):
- The quest give is per-PC/faction: taptest3 is solo, so no tester
  journal moves. ARC1_F_OAK is a MODULE flag (Arc1SetFlag) read only
  by rgx_a1_clrarc.nss (the DM arc-reset script) -- setting it does
  not gate any live content; the real party's first oak Use still
  fires its own spawn (the oak script gates on the PC's own stage).
- The 3 probe-spawned gibberlings PERSIST in the Square after the
  probe seat disconnects. They are the arc's combat beat 1, but
  fired for a probe PC: the window lane decides whether the DM seat
  clears them (dm_runscript area sweep) or leaves them for the
  regroup to walk into. Do NOT run the full mode while a tester
  holds in-world (CAMPAIGN.md constraint); --inspect-only is the
  safe pre-check (connect, bridge inspect the oak, disconnect --
  no Use, no spawn).
- Positioning is by SEED, not bridge jump: leg 1 seeds taptest3 at
  (40.5, 97.4), 1.7 m from the oak; leg 2 re-seeds at the Célie
  standoff (33.0, 98.0) and reconnects (quest state persists in the
  DB across the relog).

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import re
import sqlite3
import struct
import subprocess
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    load_cdkey_token, build_message, parse_dialog_replies_frame,
    parse_dialog_entry_frame)
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/r6_oak.json"
LOG = "/tmp/probe-r6-oak.log"
OAK_TAG = "RGX_ARC1_OAK"
CELIE_TAG = "RGX_MOUTHPIECE"
OAK_SEED = {"area_tag": "RiverthrowVillageSquare",
            "area_resref": "riverthrowvillag",
            "x": 40.5, "y": 97.4, "z": 0.0, "facing": 0.0}
CELIE_SEED = {"area_tag": "RiverthrowVillageSquare",
              "area_resref": "riverthrowvillag",
              "x": 33.0, "y": 98.0, "z": 0.0, "facing": 180.0}
ENTRY5_HEAD = "Go look at that dead calf by the Cypress Edge"
INSPECT_ONLY = "--inspect-only" in sys.argv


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


def quest_rows():
    con = sqlite3.connect(DB)
    rows = con.execute(
        "SELECT quest, stage, updated_at FROM arc1_quest_state"
        " WHERE account = 'taptest3' ORDER BY quest").fetchall()
    total = con.execute(
        "SELECT COUNT(*) FROM arc1_quest_state").fetchone()[0]
    con.close()
    return {"total": total,
            "taptest3": [list(r) for r in rows]}


def spike_arc1_lines():
    """Best-effort DMVOICE [arc1] lines from the spike log."""
    try:
        out = subprocess.run(
            ["podman", "logs", "--tail", "1500", "nwn-spike"],
            capture_output=True, text=True, timeout=60).stderr
        return [ln for ln in out.splitlines() if "DMVOICE [arc1]" in ln][-8:]
    except Exception as e:
        return ["ERR:%s" % e]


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
            log("connect attempt %d refused: %s"
                % (attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect attempt %d: %s %s"
            % (attempt + 1, st.get("phase"), st.get("state")))
        if st.get("phase") == "in-world":
            return s
        try:
            s.disconnect()
        except Exception:
            pass
        time.sleep(25)
    raise RuntimeError("could not seat after retries")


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


def bridge_inspect(tag):
    q = BridgeQueue(DB)
    row_id = q.enqueue("inspect", target_tag=tag)
    row = None
    t0 = time.time()
    while time.time() - t0 < 90:
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    return row


def oid_of(row):
    mm = re.search(r"oid:([0-9a-fA-F]+)", (row or {}).get("result") or "")
    return int(mm.group(1), 16) if mm else None


def stream_names(s):
    try:
        return sorted(e.get("name") for e in
                      s.object_stream_snapshot() if e.get("name"))
    except Exception as e:
        return ["ERR:%s" % e]


def build_dialog_reply(object_id, reply_index, entry_index, flag=0):
    return build_message(0x14, 0x03,
                         struct.pack("<I", object_id & 0xFFFFFFFF)
                         + struct.pack("<I", reply_index & 0xFFFFFFFF)
                         + bytes([flag & 0xFF])
                         + struct.pack("<I", entry_index & 0xFFFFFFFF)
                         + b"\x00")


def parse_dialog_pair(frames20):
    entry_fr = next((fr for fr in frames20 if fr["minor"] == 1), None)
    replies_fr = next((fr for fr in frames20 if fr["minor"] == 2), None)
    if not entry_fr and not replies_fr:
        return None
    out = {}
    if entry_fr:
        out["entry_text"] = parse_dialog_entry_frame(
            entry_fr.get("body") or entry_fr.get("body_hex"))
    if replies_fr:
        ei, replies, gated, tail_byte = parse_dialog_replies_frame(
            replies_fr.get("body") or replies_fr.get("body_hex"))
        out["entry_index"] = ei
        out["replies"] = replies
        out["replies_gated"] = gated
        out["replies_tail_byte"] = "0x%02x" % tail_byte
    return out


def select_reply(a, celie_oid, position, entry_index, watch=10.0):
    mark_census = len(a.census)
    mark_kinds = dict(a.kind_counts)
    mark_texts = len(list(a.server_messages))
    msg = build_dialog_reply(celie_oid, position, entry_index, flag=0)
    a._raw_queue.put(msg)
    log("reply sent: full index %d entry %d" % (position, entry_index))
    deadline = time.time() + watch
    frames20 = []
    while time.time() < deadline:
        frames20 = [ev for ev in a.census[mark_census:]
                    if ev["major"] == 20]
        if len(frames20) >= 2:
            break
        time.sleep(0.2)
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
    node = parse_dialog_pair(frames20)
    step = {"reply_index": position, "entry_index_sent": entry_index,
            "kinds_delta": kinds, "texts": texts, "frames": frames20,
            "node": node, "advanced": bool(node),
            "nine_twelve": kinds.get("9,12", 0)}
    if node and node.get("entry_text"):
        log("  -> entry %s: %r"
            % (node.get("entry_index"), node["entry_text"][:120]))
    if node and node.get("replies") is not None:
        for pos, (idx, txt) in enumerate(node["replies"]):
            log("     reply pos %d (slot=%d): %r" % (pos, idx, txt))
    log("  kinds delta: %s texts: %s" % (kinds, texts))
    return step


def dump(result):
    with open(OUT, "w") as f:
        json.dump(result, f, indent=1, default=str)


def main():
    result = {"phase": "r6_oak", "inspect_only": INSPECT_ONLY,
              "legs": {}}
    con = sqlite3.connect(DB)
    pend = con.execute(
        "SELECT id, actor_tag, action FROM bridge_action_queue"
        " WHERE status = 'pending'").fetchall()
    con.close()
    log("pre-flight pending bridge rows: %s" % (pend,))
    result["preflight_pending"] = [list(r) for r in pend]
    orig = read_row()
    log("original taptest3 row: %s" % orig)
    result["original_row"] = orig
    q0 = quest_rows()
    log("quest before: %s" % q0)
    result["quest_before"] = q0

    # --- leg 0: inspect the oak (both modes) ---
    write_row(OAK_SEED)
    log("seeded taptest3 -> oak standoff %s" % (OAK_SEED,))
    a = connect_a()
    t_inworld = time.time()
    try:
        wait_stream(a)
        time.sleep(3)
        names_before = stream_names(a)
        row = bridge_inspect(OAK_TAG)
        log("oak inspect row: %s" % row)
        oak_oid = oid_of(row)
        log("oak oid: %s" % (hex(oak_oid) if oak_oid else None))
        result["legs"]["oak_inspect"] = {"row": row, "oak_oid": oak_oid}
        dump(result)
        if not oak_oid:
            log("OAK DID NOT RESOLVE -- verdict is the inspect")
            return
        if INSPECT_ONLY:
            log("INSPECT-ONLY: no Use, no spawn -- done")
            return

        age = time.time() - t_inworld
        if age < 20:
            time.sleep(20 - age)
        log("settled (age %.0f s), 1.7 m from the oak"
            % (time.time() - t_inworld))

        # --- leg 1: Use the oak ---
        mark_kinds = dict(a.kind_counts)
        mark_texts = len(list(a.server_messages))
        mark_census = len(a.census)
        w = a.use_object_witnessed(oak_oid, bit_byte=0x40, timeout=4.0)
        log("use_object_witnessed (bits 0x40) on oak: %s" % w)
        time.sleep(60)
        kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
                 for k, v in a.kind_counts.items()
                 if v - mark_kinds.get(k, 0)}
        texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
        names_after = stream_names(a)
        new_names = [n for n in names_after if n not in names_before]
        q1 = quest_rows()
        arc1 = spike_arc1_lines()
        log("kinds delta (60 s watch): %s" % kinds)
        log("server texts: %s" % texts)
        log("new stream names: %s" % new_names)
        log("quest after oak: %s" % q1)
        log("spike DMVOICE [arc1]: %s" % arc1)
        log("DB location after oak: %s" % read_row())
        ribbon = [r for r in q1["taptest3"] if r[0] == "arc1_ribbon"]
        leg1 = {"use": w, "kinds_delta": kinds, "texts": texts,
                "new_names": new_names, "quest": q1,
                "dmvoice": arc1, "ribbon_stage": ribbon,
                "ribbon_given": bool(ribbon and ribbon[0][1] == 1)}
        result["legs"]["oak_use"] = leg1
        dump(result)
        if not leg1["ribbon_given"]:
            log("RIBBON NOT GIVEN -- stopping before the Célie leg")
            return
    finally:
        try:
            a.disconnect()
        except Exception as e:
            log("disconnect leg1 failed: %s" % e)
        time.sleep(2)
        # Restore the saved row here too: inspect-only returns out of
        # this try, and the leg-2 restore below never runs for it.
        write_row(orig)
        log("taptest3 saved location restored -> %s" % (orig,))

    # --- leg 2: Célie dialog, hook reply full index 1 ---
    write_row(CELIE_SEED)
    log("re-seeded taptest3 -> Célie standoff %s" % (CELIE_SEED,))
    b = connect_a()
    t_inworld2 = time.time()
    try:
        wait_stream(b)
        time.sleep(3)
        row = bridge_inspect(CELIE_TAG)
        celie_oid = oid_of(row)
        log("Célie inspect row: %s oid %s"
            % (row, hex(celie_oid) if celie_oid else None))
        result["legs"]["celie_inspect"] = {"row": row,
                                           "celie_oid": celie_oid}
        dump(result)
        if not celie_oid:
            log("CÉLIE DID NOT RESOLVE -- verdict is the inspect")
            return
        age2 = time.time() - t_inworld2
        if age2 < 20:
            time.sleep(20 - age2)
        log("settled (age %.0f s), 1 m from Célie"
            % (time.time() - t_inworld2))
        w = b.dialog_witnessed(celie_oid, timeout=60.0)
        log("dialog_witnessed on Célie: opened=%s frames=%d"
            % (w["opened"], len(w["frames"])))
        result["legs"]["dialog_open"] = w
        dump(result)
        if not w["opened"]:
            log("DIALOG DID NOT OPEN -- R6 leg cannot run")
            return
        root = parse_dialog_pair(
            [fr for fr in w["frames"] if fr["major"] == 20])
        log("root entry: %r" % (root.get("entry_text") if root else None))
        if root and root.get("replies") is not None:
            for pos, (idx, txt) in enumerate(root["replies"]):
                log("  root reply pos %d (slot=%d): %r" % (pos, idx, txt))
        result["legs"]["root_parsed"] = root
        dump(result)
        slots = [idx for idx, _ in (root.get("replies") or [])]
        hook_visible = 1 in slots
        log("hook reply (slot 1) visible: %s (slots %s)"
            % (hook_visible, slots))
        result["legs"]["hook_visible"] = hook_visible
        if not hook_visible:
            log("HOOK NOT VISIBLE -- ribbon stage did not gate it in")
            return
        step = select_reply(b, celie_oid, 1, root["entry_index"],
                            watch=10.0)
        node = step.get("node") or {}
        step["leg"] = "R6-hook"
        step["expected_entry"] = 5
        step["expected_text_head"] = ENTRY5_HEAD
        step["text_match"] = (node.get("entry_text") or "").startswith(
            ENTRY5_HEAD)
        step["entry_match"] = (node.get("entry_index") == 5)
        log("R6-hook: entry_match=%s text_match=%s"
            % (step["entry_match"], step["text_match"]))
        result["legs"]["R6-hook"] = step
        dump(result)
        q2 = quest_rows()
        arc1b = spike_arc1_lines()
        log("quest after hook: %s" % q2)
        log("spike DMVOICE [arc1]: %s" % arc1b)
        ribbon2 = [r for r in q2["taptest3"] if r[0] == "arc1_ribbon"]
        dogs = [r for r in q2["taptest3"] if r[0] == "arc1_dogs"]
        result["legs"]["quest_after_hook"] = {
            "quest": q2, "dmvoice": arc1b,
            "ribbon_stage": ribbon2, "dogs_stage": dogs,
            "ribbon_complete": bool(ribbon2 and ribbon2[0][1] == 2),
            "dogs_given": bool(dogs and dogs[0][1] == 1)}
        dump(result)
        # exit: full index 6 at entry 5
        exit_step = select_reply(b, celie_oid, 6, 5, watch=10.0)
        exit_step["leg"] = "exit"
        exit_step["exit_accepted"] = exit_step.get("nine_twelve", 0) >= 1
        log("exit: (9,12) frames=%d accepted=%s"
            % (exit_step.get("nine_twelve", 0),
               exit_step["exit_accepted"]))
        result["legs"]["exit"] = exit_step
        dump(result)
    finally:
        try:
            b.disconnect()
        except Exception as e:
            log("disconnect leg2 failed: %s" % e)
        time.sleep(2)
        write_row(orig)
        log("taptest3 saved location restored -> %s" % (orig,))
    log("DONE")


if __name__ == "__main__":
    main()
