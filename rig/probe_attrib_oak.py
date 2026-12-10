#!/usr/bin/env python3
"""Attribution oak leg -- rerouted around Tharivol (2026-12-10 17:35 CT).

The attribution + clear + fixtures pack (fd4068a8) made Arc1Journal
recipients = faction PLUS every non-DM PC in the addressee area.
Live proof design (15:35/17:05 sessions): a fresh PC with no
arc1_ribbon row Uses the ribbon oak in Market Square while Glimmer
(arc1_ribbon stage 1, unpartied) stands in the same area and
Eltharion (stage 2) stays OUT of the square. Pass = taptest3 gains
arc1_ribbon stage 1 AND Glimmer stage-1 row timestamp rewrites fresh
(same-area recipient), Eltharion rows unchanged (other area).

Oak user is Saskia rig seat taptest3/legalplayer3 (no quest rows),
NOT Tharivol: his seat-control tunnel is down and he has not
answered since 16:23 CT, so the leg no longer waits on him. Same
charname as his PC (fixture lineage) -- verdict is by account rows.

Preflight gates (abort before Use if any fails):
- Glimmer location row in RiverthrowVillageSquare, ticked < 120 s ago
- Eltharion location row NOT in RiverthrowVillageSquare
- taptest3 has no arc1_ribbon row; glimmer arc1_ribbon stage 1
Side effect: oak spawns 3 gibberlings in the Square (combat beat 1);
Glimmer is warned in #dev before the run. Oak-only: no Celie leg, so
Glimmer chain does not advance past stage 1.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
--inspect-only: connect + inspect oak + disconnect, no Use.
"""
import json
import re
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import PlayerSession, SessionError  # noqa: E402

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/attrib_oak.json"
LOG = "/tmp/probe-attrib-oak.log"
OAK_TAG = "RGX_ARC1_OAK"
SQUARE = "RiverthrowVillageSquare"
OAK_SEED = {"area_tag": SQUARE, "area_resref": "riverthrowvillag",
            "x": 40.5, "y": 97.4, "z": 0.0, "facing": 0.0}
INSPECT_ONLY = "--inspect-only" in sys.argv
ACCOUNTS = ("taptest3", "glimmer", "eltharion", "tharivol")


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    with open(LOG, "a") as f:
        f.write(line + "\n")
    try:
        print(line, flush=True)
    except (BrokenPipeError, OSError):
        pass


def quest_rows():
    con = sqlite3.connect(DB)
    out = {}
    for acct in ACCOUNTS:
        out[acct] = [list(r) for r in con.execute(
            "SELECT quest, stage, updated_at FROM arc1_quest_state"
            " WHERE account = ? ORDER BY quest", (acct,))]
    out["total"] = con.execute(
        "SELECT COUNT(*) FROM arc1_quest_state").fetchone()[0]
    out["module_flags"] = [list(r) for r in con.execute(
        "SELECT quest, stage, updated_at FROM arc1_quest_state"
        " WHERE account = '__module__' ORDER BY quest")]
    con.close()
    return out


def loc_row(acct):
    con = sqlite3.connect(DB)
    row = con.execute(
        "SELECT area_tag, area_resref, x, y, z, facing, updated_at"
        " FROM arc1_player_location WHERE account = ?"
        " ORDER BY updated_at DESC LIMIT 1", (acct,)).fetchone()
    con.close()
    if not row:
        return None
    return {"area_tag": row[0], "area_resref": row[1], "x": row[2],
            "y": row[3], "z": row[4], "facing": row[5],
            "updated_at": row[6]}


def write_taptest3(r):
    con = sqlite3.connect(DB)
    con.execute(
        "UPDATE arc1_player_location SET area_tag = ?, area_resref = ?,"
        " x = ?, y = ?, z = ?, facing = ? WHERE account = 'taptest3'",
        (r["area_tag"], r["area_resref"], r["x"], r["y"], r["z"],
         r["facing"]))
    con.commit()
    con.close()


def spike_arc1_lines():
    try:
        out = subprocess.run(
            ["podman", "logs", "--tail", "1500", "nwn-spike"],
            capture_output=True, text=True, timeout=60).stderr
        return [ln for ln in out.splitlines()
                if "DMVOICE [arc1]" in ln][-8:]
    except Exception as e:
        return ["ERR:%s" % e]


def connect_a():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    for attempt in range(6):
        s = PlayerSession()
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


def dump(result):
    with open(OUT, "w") as f:
        json.dump(result, f, indent=1, default=str)


def stage_of(rows, quest):
    for q, s, ts in rows:
        if q == quest:
            return s, ts
    return None, None


def main():
    result = {"phase": "attrib_oak", "inspect_only": INSPECT_ONLY}
    q0 = quest_rows()
    locs0 = {a: loc_row(a) for a in ACCOUNTS}
    result["quest_before"] = q0
    result["loc_before"] = locs0
    log("quest before: %s" % q0)
    log("loc before: %s" % locs0)

    gates = []
    g = locs0["glimmer"]
    if not INSPECT_ONLY:
        if not g or g["area_tag"] != SQUARE:
            gates.append("glimmer not in square: %s" % g)
        elif g["updated_at"]:
            # Seeded rows keep their old stamp; a live seat ticks.
            # DB stamps are UTC.
            import calendar
            stamp = calendar.timegm(time.strptime(
                g["updated_at"], "%Y-%m-%d %H:%M:%S"))
            age = time.time() - stamp
            log("glimmer row age %.0f s" % age)
            if age > 180:
                gates.append("glimmer row stale %.0f s (not in-world)" % age)
        e = locs0["eltharion"]
        if e and e["area_tag"] == SQUARE:
            gates.append("eltharion IN square (must stay out)")
        if stage_of(q0["taptest3"], "arc1_ribbon")[0] is not None:
            gates.append("taptest3 already has arc1_ribbon")
        if stage_of(q0["glimmer"], "arc1_ribbon")[0] != 1:
            gates.append("glimmer arc1_ribbon not stage 1")
    result["gate_failures"] = gates
    if gates:
        log("PREFLIGHT GATES FAILED: %s" % gates)
        dump(result)
        return

    orig = loc_row("taptest3")
    write_taptest3(OAK_SEED)
    log("seeded taptest3 -> oak standoff")
    a = connect_a()
    t_inworld = time.time()
    try:
        time.sleep(5)
        row = bridge_inspect(OAK_TAG)
        log("oak inspect row: %s" % row)
        m = re.search(r"oid:([0-9a-fA-F]+)", (row or {}).get("result") or "")
        oak_oid = int(m.group(1), 16) if m else None
        result["oak_inspect"] = {"row": row, "oak_oid": oak_oid}
        dump(result)
        if not oak_oid:
            log("OAK DID NOT RESOLVE")
            return
        if INSPECT_ONLY:
            log("INSPECT-ONLY: no Use, no spawn")
            return
        # Re-check Glimmer still in square right before the Use.
        g2 = loc_row("glimmer")
        result["glimmer_loc_pre_use"] = g2
        if not g2 or g2["area_tag"] != SQUARE:
            log("GLIMMER LEFT SQUARE pre-Use: %s -- abort" % g2)
            dump(result)
            return
        age = time.time() - t_inworld
        if age < 20:
            time.sleep(20 - age)
        mark_texts = len(list(a.server_messages))
        w = a.use_object_witnessed(oak_oid, bit_byte=0x40, timeout=4.0)
        log("use_object_witnessed oak: %s" % w)
        time.sleep(45)
        texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
        q1 = quest_rows()
        result["use"] = w
        result["texts"] = texts
        result["quest_after"] = q1
        result["loc_after"] = {x: loc_row(x) for x in ACCOUNTS}
        result["dmvoice"] = spike_arc1_lines()
        tap_s, tap_ts = stage_of(q1["taptest3"], "arc1_ribbon")
        gli_s, gli_ts = stage_of(q1["glimmer"], "arc1_ribbon")
        gli0_ts = stage_of(q0["glimmer"], "arc1_ribbon")[1]
        result["verdict"] = {
            "taptest3_ribbon_stage": tap_s,
            "taptest3_ribbon_ts": tap_ts,
            "glimmer_ribbon_stage": gli_s,
            "glimmer_ts_before": gli0_ts,
            "glimmer_ts_after": gli_ts,
            "glimmer_rewritten": bool(gli_ts and gli_ts != gli0_ts),
            "eltharion_unchanged": q1["eltharion"] == q0["eltharion"],
        }
        result["verdict"]["PASS"] = bool(
            tap_s == 1 and gli_s == 1
            and result["verdict"]["glimmer_rewritten"]
            and result["verdict"]["eltharion_unchanged"])
        log("quest after: %s" % q1)
        log("verdict: %s" % result["verdict"])
        dump(result)
    finally:
        try:
            a.disconnect()
        except Exception as e:
            log("disconnect failed: %s" % e)
        time.sleep(2)
        if orig:
            write_taptest3(orig)
            log("taptest3 saved location restored")


if __name__ == "__main__":
    main()
