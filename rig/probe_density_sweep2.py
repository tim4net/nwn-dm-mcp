#!/usr/bin/env python3
"""Density + stub-voices walk-check sweep v2 -- TAP-FREE (2026-12-08
17:35 campaign session). Same targets as probe_density_sweep.py, but
the dialog oid comes from the OBJECT STREAM BY POSITION (nearest
creature entry to the target NPC coords), not the bridge inspect:
v1 showed the inspect resolves shared tags module-wide (Riverthrow-
Villager -> Karl in BlakeHousehold for the Lydia/Malcolm legs, so
their dialogs could not open cross-area). Inspect still runs as a
cross-check only. Inter-leg backoff 60 s (v1's 30 s drew BNCS
too-fast-reconnect refusals on attempt 1 of every leg).
Usage: probe_density_sweep2.py [Name1,Name2,...] (default: all)."""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time

os.environ.setdefault(
    "HYDROGEN_LIB",
    "/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so")

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    load_cdkey_token, parse_dialog_replies_frame,
    parse_dialog_entry_frame)
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/density_sweep2.json"
LOG = "/tmp/probe-density-sweep2.log"

TARGETS = [
    {"name": "Edwin", "display": "Edwin",
     "area_tag": "RiverthrowVillageSquare", "area_resref": "riverthrowvillag",
     "x": 110.0, "y": 64.0, "z": 0.0, "facing": 0.0,
     "npc_x": 112.0, "npc_y": 64.0, "tag": "rgx_edwin", "conv": "rgx_edwin"},
    {"name": "Lydia", "display": "Lydia Serpendoc",
     "area_tag": "SerpendocHousehold", "area_resref": "serpendochouseho",
     "x": 33.4, "y": 31.5, "z": 0.0, "facing": 0.0,
     "npc_x": 34.85, "npc_y": 31.53, "tag": "RiverthrowVillager",
     "conv": "rgx_lydia"},
    {"name": "Malcolm", "display": "Malcolm Serpendoc",
     "area_tag": "SerpendocHousehold", "area_resref": "serpendochouseho",
     "x": 23.3, "y": 33.2, "z": 0.37, "facing": 0.0,
     "npc_x": 24.74, "npc_y": 33.16, "tag": "RiverthrowVillager",
     "conv": "rgx_malcolm"},
    {"name": "Ters", "display": "Ters Jorina",
     "area_tag": "Temple", "area_resref": "temple001",
     "x": 62.0, "y": 26.6, "z": 0.0, "facing": 0.0,
     "npc_x": 63.39, "npc_y": 26.56, "tag": "Villager", "conv": "rgx_ters"},
    {"name": "Caretaker", "display": "Caretaker",
     "area_tag": "Temple", "area_resref": "temple001",
     "x": 66.0, "y": 30.7, "z": 0.0, "facing": 0.0,
     "npc_x": 67.45, "npc_y": 30.72, "tag": "Villager",
     "conv": "rgx_caretaker"},
    {"name": "Karl", "display": "Karl Blake",
     "area_tag": "BlakeHousehold", "area_resref": "v2_area_2",
     "x": 14.6, "y": 21.1, "z": 0.0, "facing": 0.0,
     "npc_x": 16.04, "npc_y": 21.10, "tag": "RiverthrowVillager",
     "conv": "rgx_karl"},
    {"name": "Luther", "display": "Luther Desandenbach",
     "area_tag": "DesandenbachHousehold", "area_resref": "desandenbachhous",
     "x": 14.2, "y": 19.7, "z": 0.0, "facing": 0.0,
     "npc_x": 15.58, "npc_y": 19.69, "tag": "ZEP_MALEKID3",
     "conv": "rgx_lutherkid"},
    {"name": "Misha", "display": "Misha Crainte",
     "area_tag": "sedricksinn", "area_resref": "v2_area_18",
     "x": 24.7, "y": 23.4, "z": 0.01, "facing": 0.0,
     "npc_x": 26.09, "npc_y": 23.44, "tag": "NW_COMFEMALE",
     "conv": "rgx_misha"},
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


def norm_name(s):
    return " ".join((s or "").split()).lower()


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


def seat_area_ok(a, target, seed):
    """True when the seat's own (4,1) perception names the target
    area and a position near the seed. Catches LOCPERSIST seed-miss
    logins (load FAILED: database is locked -> .bic fallback spot,
    South (82.1, 46.4) in the v1 sweep)."""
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
    for attempt in range(2):
        leg["attempt"] = attempt + 1
        write_row(seed)
        log("== %s: seeded taptest3 -> %s (attempt %d)"
            % (name, seed, attempt + 1))
        a = connect_a()
        t_inworld = time.time()
        try:
            wait_stream(a)
            time.sleep(3)
            snap = a.object_stream_snapshot()
            leg["stream_entries"] = [
                {"oid": e.get("object_id"),
                 "oid_hex": hex(e["object_id"])
                 if e.get("object_id") is not None else None,
                 "kind": e.get("kind"), "name": e.get("name"),
                 "position": e.get("position")}
                for e in snap]
            for e in leg["stream_entries"]:
                log("%s   stream: oid %s kind %s pos %s name %r"
                    % (name, e["oid_hex"], e["kind"], e["position"],
                       e["name"]))
            # Position match: nearest creature entry to the NPC coords,
            # excluding the seat itself (position == seed point).
            best = None
            best_d = 3.0
            for e in snap:
                pos = e.get("position")
                if not pos or len(pos) < 2:
                    continue
                d_seed = ((pos[0] - seed["x"]) ** 2
                          + (pos[1] - seed["y"]) ** 2) ** 0.5
                if d_seed < 0.5:
                    continue
                d_npc = ((pos[0] - target["npc_x"]) ** 2
                         + (pos[1] - target["npc_y"]) ** 2) ** 0.5
                if d_npc < best_d:
                    best_d = d_npc
                    best = e
            if best is not None:
                leg["stream_match"] = {
                    "oid": best.get("object_id"),
                    "oid_hex": hex(best.get("object_id")),
                    "position": best.get("position"),
                    "distance_to_npc": round(best_d, 2)}
                log("%s position match: oid %s at %s (%.2f m from NPC)"
                    % (name, leg["stream_match"]["oid_hex"],
                       best.get("position"), best_d))
            else:
                log("%s NO position match in stream" % name)
            row = bridge_inspect(target["tag"])
            leg["inspect_row"] = row
            leg["inspect_oid"] = oid_of(row)
            log("%s inspect row: %s" % (name, row))
            oid = None
            if best is not None and best.get("object_id") is not None:
                oid = best["object_id"]
            leg["oid_used"] = oid
            leg["oid_source"] = "stream-position"
            if not oid:
                log("%s: NO OID in stream -- leg verdict is the inspect"
                    % name)
                leg["verdict"] = "no-oid"
                return
            age = time.time() - t_inworld
            if age < 20:
                time.sleep(20 - age)
            ok, cur = seat_area_ok(a, target, seed)
            leg["seat_area"] = cur
            log("%s seat area: %s ok=%s"
                % (name, cur, ok))
            if not ok:
                log("%s SEED MISS -- seat is not at the target"
                    % name)
                leg["verdict"] = "seed-miss"
                if attempt == 0:
                    log("%s retrying leg once" % name)
                    continue
                return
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
    result = {"phase": "density_sweep2", "legs": {}}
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
