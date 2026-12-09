"""Density sweep v4: dialog-open verification for Lydia, Malcolm and
Ters -- the three NPCs v3 could not reach (Karl always wins the
RiverthrowVillager first-match, the Caretaker always wins Villager).

v4 uses the inspect-nth bridge verb (module-side, staged with the
457f72b5 combo pack at the next free-spike window): `inspect` takes
param = nth match and the result records the nth used. The rig scans
nth 0..max_n and takes the first row whose loc matches the NPC's
.git coords (area tag + within 2.5 m, the v3 gate) -- module order
is stable within a boot (v3 sample), but matching by coords makes
the scan order-independent. A refusal (nth past the last match)
ends the scan; a leg whose scan finds no match stops, never a
dialog to the wrong NPC.

Everything else is v3.1 verbatim: seed first, bridge-jump the seat
(actor RGX_IRONHELM) on a seed miss with a (4,3) re-send, gate on
the SERVER-side PC position (bridge inspect of RGX_IRONHELM), 20 s
settle, dialog open only -- no reply ever selected, no Use, no
quest writes. Quest rows must be unchanged across the run.
"""
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")
os.environ.setdefault("HYDROGEN_LIB", "/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    load_cdkey_token, parse_dialog_replies_frame,
    parse_dialog_entry_frame)
from nwn_dm_mcp.bridge import (  # noqa: E402
    BridgeQueue, inspect_loc_matches, parse_inspect_result)
from nwn_dm_mcp.session import (  # noqa: E402
    AREA_LOADED, PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/density_sweep4.json"
LOG = "/tmp/probe-density-sweep4.log"

# Coords pinned from the running module 457f72b5 (combo tree,
# 2026-12-08 19:35 CT session): .git XPosition/YPosition/ZPosition,
# area tags from the .are files. Seeds sit 1.5 m west of each NPC.
TARGETS = [
    {"name": "Lydia", "display": "Lydia",
     "area_tag": "SerpendocHousehold", "area_resref": "serpendochouseho",
     "x": 33.35, "y": 31.53, "z": 0.0, "facing": 0.0,
     "npc_x": 34.85, "npc_y": 31.53, "tag": "RiverthrowVillager",
     "conv": "rgx_lydia"},
    {"name": "Malcolm", "display": "Malcolm",
     "area_tag": "SerpendocHousehold", "area_resref": "serpendochouseho",
     "x": 23.24, "y": 33.16, "z": 0.37, "facing": 0.0,
     "npc_x": 24.74, "npc_y": 33.16, "tag": "RiverthrowVillager",
     "conv": "rgx_malcolm"},
    {"name": "Ters", "display": "Ters",
     "area_tag": "Temple", "area_resref": "temple001",
     "x": 61.89, "y": 26.56, "z": 0.0, "facing": 0.0,
     "npc_x": 63.39, "npc_y": 26.56, "tag": "Villager",
     "conv": "rgx_ters"},
]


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


def bridge_wait(row_id, timeout=120.0):
    q = BridgeQueue(DB)
    row = None
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    return row


def bridge_inspect(tag, nth=0):
    """Bridge inspect of a tag's nth match (param = nth, default 0 =
    first match, the historical behavior). Returns the finished queue
    row (or None on timeout)."""
    q = BridgeQueue(DB)
    row_id = q.enqueue("inspect", target_tag=tag, param=str(nth))
    q.close()
    return bridge_wait(row_id)


def inspect_scan(target, max_n=20):
    """Walk nth 0..max_n and return (row, parsed) for the first match
    whose loc is the target NPC (area tag + within 2.5 m of the .git
    coords), or (None, None) when no match is found. A refused row
    (nth past the last match) ends the scan -- there is nothing
    further to find. Every scanned row is returned in the scan list
    for the witness."""
    scanned = []
    for nth in range(max_n + 1):
        row = bridge_inspect(target["tag"], nth)
        parsed = parse_inspect_result((row or {}).get("result") or "")
        scanned.append({"nth": nth, "row": row, "parsed": parsed})
        log("%s scan nth=%d: %s" % (target["name"], nth, row))
        if not row or row.get("status") != "done" or not parsed["oid"]:
            break
        if inspect_loc_matches(parsed["loc"], target["area_tag"],
                               target["npc_x"], target["npc_y"]):
            return row, parsed, scanned
    return None, None, scanned


def bridge_jump(location):
    """Jump the taptest3 seat (actor RGX_IRONHELM) to an area_tag:x:y:z
    location. Returns the finished queue row (or None on timeout)."""
    q = BridgeQueue(DB)
    row_id = q.enqueue("jump", actor_tag="RGX_IRONHELM",
                       location=location)
    q.close()
    return bridge_wait(row_id)


def oid_of(row):
    return parse_inspect_result((row or {}).get("result") or "")["oid"]


def loc_of(row):
    return parse_inspect_result((row or {}).get("result") or "")["loc"]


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


def dump(result):
    with open(OUT, "w") as f:
        json.dump(result, f, indent=1, default=str)


def pc_loc():
    """Server-side location of the taptest3 seat (actor RGX_IRONHELM)
    via bridge inspect. Returns (area_tag, x, y, z) or None. A PC in
    limbo (no area) inspects as its own tag at 0,0,0 (BridgeLocation
    String falls back to GetTag(oTarget) when GetArea is invalid)."""
    row = bridge_inspect("RGX_IRONHELM")
    return loc_of(row), row


def pc_at_target(target, seed):
    loc, row = pc_loc()
    if not loc:
        return False, None, row
    area, x, y, z = loc
    if area != target["area_tag"]:
        return False, loc, row
    d = ((x - seed["x"]) ** 2 + (y - seed["y"]) ** 2) ** 0.5
    return (d < 2.5), loc, row


def seat_area_ok(a, target, seed):
    """True when the seat's own (4,1) perception names the target
    area and a position near the seed. Catches LOCPERSIST seed-miss
    logins (the entry-restore jump fires after the session's scheduled
    (4,3) answer, so the client never commits the transition)."""
    cur = getattr(a, "current_area", None)
    if not cur:
        return False, None
    resref = cur.get("resref")
    pos = cur.get("position") or [None, None, None]
    if resref != target["area_resref"]:
        return False, cur
    if pos[0] is None:
        return False, cur
    d = ((pos[0] - seed["x"]) ** 2 + (pos[1] - seed["y"]) ** 2) ** 0.5
    return (d < 5.0), cur


def run_leg(target, orig, result):
    name = target["name"]
    leg = {"target": target}
    result["legs"][name] = leg
    dump(result)
    seed = {"area_tag": target["area_tag"],
            "area_resref": target["area_resref"],
            "x": target["x"], "y": target["y"], "z": target["z"],
            "facing": target["facing"]}
    write_row(seed)
    log("== %s: seeded taptest3 -> %s" % (name, seed))
    a = connect_a()
    t_inworld = time.time()
    try:
        wait_stream(a)
        time.sleep(3)
        # Gate on the SERVER-side PC position (bridge inspect of
        # RGX_IRONHELM), not the client's (4,1): the dialog is gated
        # server-side (PC position vs NPC position), and the client's
        # area perception is racy after a limbo jump -- v3's Karl and
        # Luther legs were false negatives (server-side PC at the
        # target, client area stale). current_area is diagnostic only.
        ok, cur = seat_area_ok(a, target, seed)
        leg["seat_area_before"] = cur
        log("%s client area: %s ok=%s (diagnostic only)"
            % (name, cur, ok))
        ok, ploc, prow = pc_at_target(target, seed)
        leg["pc_loc_before"] = ploc
        leg["pc_inspect_before"] = prow
        log("%s server-side PC loc: %s at-target=%s" % (name, ploc, ok))
        if not ok:
            # Bridge-jump correction (T3-proven): jump the seat to the
            # seed spot, re-send (4,3) to commit the transition, then
            # re-check the SERVER-side PC. One retry.
            for j in range(2):
                loc = "%s:%.1f:%.1f:%.1f" % (
                    target["area_tag"], target["x"], target["y"],
                    target["z"])
                jrow = bridge_jump(loc)
                log("%s bridge jump %d -> %s: %s"
                    % (name, j + 1, loc, jrow))
                leg["jump_%d" % (j + 1)] = jrow
                if not jrow or jrow.get("status") != "done":
                    log("%s jump row did not land done" % name)
                    break
                try:
                    a._raw_queue.put(AREA_LOADED)
                    log("%s re-sent (4,3) AreaLoaded" % name)
                except Exception as e:
                    log("%s (4,3) re-send failed: %s" % (name, e))
                time.sleep(12)
                ok, ploc, prow = pc_at_target(target, seed)
                leg["pc_loc_after_jump_%d" % (j + 1)] = ploc
                leg["pc_inspect_after_jump_%d" % (j + 1)] = prow
                ok2, cur = seat_area_ok(a, target, seed)
                leg["seat_area_after_jump_%d" % (j + 1)] = cur
                log("%s server-side PC after jump %d: %s at-target=%s"
                    " (client area %s ok=%s)"
                    % (name, j + 1, ploc, ok, cur, ok2))
                if ok:
                    break
            if not ok:
                log("%s SEED MISS -- server-side PC never reached the"
                    " target" % name)
                leg["verdict"] = "seed-miss"
                return
        # Oid from the inspect-nth scan; the loc must match the NPC's
        # .git coords or the leg stops (never dialog the wrong NPC).
        row, parsed, scanned = inspect_scan(target)
        leg["inspect_scan"] = scanned
        if not row or not parsed:
            log("%s scan found no match for %s"
                % (name, target["display"]))
            leg["verdict"] = "oid-unresolved"
            return
        oid = parsed["oid"]
        iloc = parsed["loc"]
        leg["inspect_row"] = row
        leg["inspect_oid"] = oid
        leg["inspect_loc"] = iloc
        leg["inspect_nth"] = parsed["nth"]
        log("%s scan match: nth=%s oid=0x%x loc=%s"
            % (name, parsed["nth"], oid, iloc))
        d_npc = ((iloc[1] - target["npc_x"]) ** 2
                 + (iloc[2] - target["npc_y"]) ** 2) ** 0.5
        leg["inspect_distance_to_npc"] = round(d_npc, 2)
        leg["oid_used"] = oid
        leg["oid_source"] = "bridge-inspect"
        age = time.time() - t_inworld
        if age < 20:
            time.sleep(20 - age)
        log("%s settled (age %.0f s), dialog open next"
            % (name, time.time() - t_inworld))
        w = a.dialog_witnessed(oid, timeout=60.0)
        log("%s dialog_witnessed: opened=%s frames=%d elapsed=%.1f"
            % (name, w["opened"], len(w["frames"]), w["elapsed_s"]))
        leg["dialog_open"] = w
        if not w["opened"]:
            leg["verdict"] = "no-dialog"
            return
        root = parse_dialog_pair(
            [fr for fr in w["frames"] if fr["major"] == 20])
        leg["root"] = root
        if root and root.get("entry_text"):
            log("%s root entry: %r" % (name, root["entry_text"][:200]))
        if root and root.get("replies") is not None:
            for pos, (idx, txt) in enumerate(root["replies"]):
                log("%s   reply pos %d (slot=%d): %r"
                    % (name, pos, idx, (txt or "")[:120]))
        leg["verdict"] = "dialog-open"
        return
    finally:
        try:
            a.disconnect()
        except Exception as e:
            log("disconnect %s failed: %s" % (name, e))
        time.sleep(2)
        write_row(orig)
        log("%s: taptest3 saved location restored" % name)
        dump(result)
        # Let the server process the disconnect before the next
        # seed write: a late heartbeat save from the still-
        # connected seat would overwrite the seed (v1 lesson).
        time.sleep(15)


def main():
    wanted = sys.argv[1].split(",") if len(sys.argv) > 1 else None
    result = {"phase": "density_sweep4", "legs": {}}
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
    dump(result)
    for target in TARGETS:
        if wanted and target["name"] not in wanted:
            continue
        try:
            run_leg(target, orig, result)
        except Exception as e:
            log("LEG %s FAILED: %r" % (target["name"], e))
            result["legs"][target["name"]]["verdict"] = "leg-error"
            result["legs"][target["name"]]["error"] = repr(e)
            dump(result)
            try:
                write_row(orig)
            except Exception:
                pass
        time.sleep(60)
    q1 = quest_rows()
    log("quest after: %s" % q1)
    result["quest_after"] = q1
    result["quest_unchanged"] = (q0 == q1)
    # The server can take ~60 s to process a disconnect (v1: the
    # Left logged 57 s after the rig's disconnect call) and its
    # heartbeat keeps overwriting the row while the seat is still
    # connected -- so restore only after a long settle, then verify.
    log("settling 75 s for the last disconnect to land")
    time.sleep(75)
    write_row(orig)
    time.sleep(10)
    final_row = read_row()
    log("final taptest3 row: %s" % final_row)
    if final_row != orig:
        log("row NOT restored -- rewriting once more")
        write_row(orig)
        time.sleep(10)
        final_row = read_row()
        log("final taptest3 row (2nd write): %s" % final_row)
    result["final_row"] = final_row
    result["row_restored"] = (final_row == orig)
    dump(result)
    log("DONE")


if __name__ == "__main__":
    main()
