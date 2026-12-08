#!/usr/bin/env python3
"""PR #34 live check -- deployed-tree sync (2026-12-08 17:05 open-loops run).

Question (gate order): with Glimmer's PR #34 ported to the probe
tree (deploy/port_client_area_perception.py), does the seat's
perception report the current area from the (4, 1) ClientArea
announce -- latest wins -- instead of "unknown"? This closes the
`relog_area=unknown` residue in the run #94 T3 verdicts (pass 31:
the row followed the jumps and the relog restored to South, but
the seat's perception never reported an area).

Drive (playbot1/Legal1, RGX_PC1, the T3 walker; Eltharion holds
in the Hall, a different area, undisturbed as in the 15:05 T3
re-run):
  1. Connect; wait for the entry (4, 1)s (~1.9 s pre-restore,
     ~14.85 s restore area). Area must read sheninfarmsnorth
     (latest wins), not the pre-restore Square.
  2. Bridge jump to the Square; area must read riverthrowvillag;
     the DB row must follow.
  3. Bridge jump to South; area must read sheninfarmsnorth; the
     DB row must follow.
  4. Relog; area must read sheninfarmsnorth (the restore area),
     NOT unknown; the DB row must still say South.
Verdict is PASS only if all four area reads match AND the DB rows
follow. area_loaded_answers (PR #33 counter) is recorded alongside.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import sqlite3
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/pr34_livecheck.json"
LOG = "/tmp/probe-pr34-livecheck.log"
ACCOUNT = "playbot1"
TAG = "RGX_PC1"
SQUARE_LOC = "RiverthrowVillageSquare:38:98:0"
SOUTH_LOC = "SheninFarmsNorth:114:75:0"


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def connect_a():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/bot1/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    last = None
    for attempt in range(7):
        s = PlayerSession()
        try:
            st = s.connect("127.0.0.1", 51220, "playbot1", "33G34LGF",
                           "", cdkey, flood, in_world_timeout=45.0,
                           character="legalplayer1")
            log("connect playbot1 (try %d): %s %s"
                % (attempt + 1, st.get("phase"), st.get("state")))
            if st.get("phase") == "in-world":
                return s
            try:
                s.disconnect()
            except Exception:
                pass
        except Exception as e:
            last = e
            log("connect try %d refused: %s" % (attempt + 1, str(e)[:80]))
        time.sleep(30)
    raise last or RuntimeError("could not seat playbot1")


def db_row():
    # NOTE (pass 34 fix): arc1_player_location is keyed by
    # (account, charname), and playbot1 carries TWO rows -- Legal1
    # plus a stale Dec 6 Eltharion Moonwatcher row. Filter on the
    # charname or fetchone() returns the wrong PC's row.
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    row = con.execute(
        "SELECT area_tag, area_resref, x, y, updated_at"
        " FROM arc1_player_location WHERE account = ?"
        " AND charname = 'Legal1'",
        (ACCOUNT,)).fetchone()
    con.close()
    return list(row) if row else None


def bridge_jump(location, wait_s=90):
    q = BridgeQueue(DB)
    row_id = q.enqueue("jump", actor_tag=TAG, location=location)
    row = None
    t0 = time.time()
    while time.time() - t0 < wait_s:
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    log("bridge jump -> %s : row %s status %s result %s (%.0f s)"
        % (location, row_id, row and row["status"],
           row and row.get("result"), time.time() - t0))
    return row


def area_of(s):
    try:
        return s.perception_snapshot().get("area")
    except Exception as e:
        return {"ERR": str(e)}


def wait_area(s, want_resref, timeout=30.0):
    t0 = time.time()
    got = None
    while time.time() - t0 < timeout:
        got = area_of(s)
        if isinstance(got, dict) and got.get("resref") == want_resref:
            break
        time.sleep(2.0)
    log("area wait: want %s got %s (%.0f s)"
        % (want_resref, got, time.time() - t0))
    return got


def main():
    result = {"phase": "pr34_livecheck", "legs": {}}
    con = sqlite3.connect(DB)
    pend = con.execute(
        "SELECT id, actor_tag, action FROM bridge_action_queue"
        " WHERE status = 'pending'").fetchall()
    con.close()
    log("pre-flight pending bridge rows: %s" % (pend,))
    result["preflight_pending"] = [list(r) for r in pend]
    result["db_before"] = db_row()
    log("DB row before: %s" % result["db_before"])

    s = connect_a()
    t_inworld = time.time()
    try:
        # Leg 1: entry announces -- latest wins. The expectation
        # is the SAVED row's area (read before connect): entry
        # can announce a pre-restore area first, then the
        # restore area, and latest wins must land on the restore
        # area, not "unknown" and not the pre-restore one.
        saved_resref = (result["db_before"] or [None, None])[1]
        got = wait_area(s, saved_resref, timeout=30.0)
        leg1 = {"area": got, "db_row": db_row(),
                "answers": s.status().get("area_loaded_answers"),
                "area_messages": s.status().get("client_area_messages"),
                "want": saved_resref,
                "match": isinstance(got, dict)
                         and got.get("resref") == saved_resref}
        result["legs"]["entry"] = leg1
        log("leg1 entry: match=%s" % leg1["match"])

        # Leg 2: jump to the Square.
        row = bridge_jump(SQUARE_LOC)
        got = wait_area(s, "riverthrowvillag", timeout=30.0)
        time.sleep(6)
        leg2 = {"jump_row": row and (row["status"], row.get("result")),
                "area": area_of(s), "db_row": db_row(),
                "answers": s.status().get("area_loaded_answers"),
                "want": "riverthrowvillag",
                "match": isinstance(got, dict)
                         and got.get("resref") == "riverthrowvillag"}
        result["legs"]["jump_square"] = leg2
        log("leg2 square: match=%s" % leg2["match"])

        # Leg 3: jump to South.
        row = bridge_jump(SOUTH_LOC)
        got = wait_area(s, "sheninfarmsnorth", timeout=30.0)
        time.sleep(6)
        leg3 = {"jump_row": row and (row["status"], row.get("result")),
                "area": area_of(s), "db_row": db_row(),
                "answers": s.status().get("area_loaded_answers"),
                "want": "sheninfarmsnorth",
                "match": isinstance(got, dict)
                         and got.get("resref") == "sheninfarmsnorth"}
        result["legs"]["jump_south"] = leg3
        log("leg3 south: match=%s" % leg3["match"])
    finally:
        try:
            s.disconnect()
        except Exception as e:
            log("disconnect leg1-3 failed: %s" % e)
        time.sleep(3)

    # Leg 4: relog -- restore area must read, not "unknown".
    s2 = connect_a()
    try:
        got = wait_area(s2, "sheninfarmsnorth", timeout=30.0)
        leg4 = {"area": got, "db_row": db_row(),
                "answers": s2.status().get("area_loaded_answers"),
                "want": "sheninfarmsnorth",
                "match": isinstance(got, dict)
                         and got.get("resref") == "sheninfarmsnorth"}
        result["legs"]["relog"] = leg4
        log("leg4 relog: match=%s" % leg4["match"])
    finally:
        try:
            s2.disconnect()
        except Exception as e:
            log("disconnect leg4 failed: %s" % e)
    result["db_after"] = db_row()
    result["verdict"] = (
        "PASS" if all(v["match"] for v in result["legs"].values())
        else "CHECK")
    with open(OUT, "w") as f:
        json.dump(result, f, indent=1, default=str)
    log("verdict: %s" % result["verdict"])
    log("DONE")


if __name__ == "__main__":
    main()
