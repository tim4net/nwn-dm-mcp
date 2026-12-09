#!/usr/bin/env python3
"""PR #34 leg 4 only -- relog area read (2026-12-08 18:05 open-loops run).

The full rig died twice (17:05, 18:05) between leg-4 connect try 2
and try 3, log frozen, no core, no scope left -- both times with the
probe's stdout attached to an SSH session that broke mid-run. This
leg-4-only rerun changes two things: (1) stdout is redirected to a
file by the launcher (no BrokenPipeError / SIGHUP path possible);
(2) it sleeps 90 s before the first relog attempt, clearing the
BNCS too-fast-reconnect window entirely (last disconnect 18:09:38
CT; tries at +3 s / +33 s refused, try 3 at +63 s never logged).

Drive (playbot1/Legal1, RGX_PC1; Eltharion holds in the Hall):
  1. Read Legal1 DB row (expect South from the 18:05 legs 1-3 run).
  2. Sleep 90 s.
  3. Connect; area must read sheninfarmsnorth (the restore area),
     NOT unknown; DB row must still say South.
Verdict PASS only if the area read matches. area_loaded_answers
(PR #33 counter) is recorded alongside.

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
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/pr34_leg4.json"
LOG = "/tmp/probe-pr34-leg4.log"
ACCOUNT = "playbot1"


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
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    row = con.execute(
        "SELECT area_tag, area_resref, x, y, updated_at"
        " FROM arc1_player_location WHERE account = ?"
        " AND charname = 'Legal1'",
        (ACCOUNT,)).fetchone()
    con.close()
    return list(row) if row else None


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
    result = {"phase": "pr34_leg4", "legs": {}}
    result["db_before"] = db_row()
    log("DB row before: %s" % result["db_before"])
    log("sleeping 90 s to clear the BNCS reconnect window")
    time.sleep(90)
    s = connect_a()
    try:
        got = wait_area(s, "sheninfarmsnorth", timeout=30.0)
        leg4 = {"area": got, "db_row": db_row(),
                "answers": s.status().get("area_loaded_answers"),
                "area_messages": s.status().get("client_area_messages"),
                "want": "sheninfarmsnorth",
                "match": isinstance(got, dict)
                         and got.get("resref") == "sheninfarmsnorth"}
        result["legs"]["relog"] = leg4
        log("leg4 relog: match=%s" % leg4["match"])
    finally:
        try:
            s.disconnect()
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
