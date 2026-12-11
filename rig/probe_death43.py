#!/usr/bin/env python3
"""#43 death + respawn measurement (2026-12-10 21:05 CT run).

Sacrificial taptest3/legalplayer3 seated on the Hall dais (Eltharion
second witness in-area), killed from the live DM seat via dm_kill
(31, 0x21, proven 06:05 CT). Measures what a protocol seat sees on
death: server texts, chat, object stream, status, location row,
server log lines. Then disconnect + reconnect the dead character to
measure the login-side state (GUI would offer respawn). No respawn
wire verb is known yet -- this probe is the census leg, it does not
invent one. Spike only (127.0.0.1:51220), runs on xps-1.
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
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
from nwn_dm_mcp.session import PlayerSession, SessionError  # noqa: E402

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/death43.json"
SEED = {"area_tag": "dmfi_start_area", "area_resref": "dmfi_start_area",
        "x": 50.0, "y": 34.0, "z": 0.0, "facing": 0.0}
result = {"phase": "death43", "events": []}


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    result["events"].append(line)
    print(line, flush=True)
    with open(OUT, "w") as f:
        json.dump(result, f, indent=1, default=str)


def loc(acct):
    con = sqlite3.connect(DB)
    row = con.execute(
        "SELECT area_tag, round(x,1), round(y,1), updated_at"
        " FROM arc1_player_location WHERE account = ?"
        " ORDER BY updated_at DESC LIMIT 1", (acct,)).fetchone()
    con.close()
    return row


def seed():
    con = sqlite3.connect(DB)
    con.execute(
        "UPDATE arc1_player_location SET area_tag = ?, area_resref = ?,"
        " x = ?, y = ?, z = ?, facing = ? WHERE account = 'taptest3'",
        (SEED["area_tag"], SEED["area_resref"], SEED["x"], SEED["y"],
         SEED["z"], SEED["facing"]))
    con.commit()
    con.close()


def dm_call(tool, args=None):
    cmd = ["python3", "/home/saskia/nwn-dm-mcp/tools/dm_remote.py",
           "call", tool]
    if args:
        cmd += ["--args", json.dumps(args)]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return (out.stdout + out.stderr).strip()


def roster_oids():
    txt = dm_call("dm_roster")
    log("roster: %s" % txt.replace("\n", " | ")[:600])
    return set(int(x, 16) for x in re.findall(r"object 0x([0-9a-fA-F]+)", txt))


def snap(s, label):
    st = s.status()
    data = {
        "label": label,
        "status": {k: st.get(k) for k in
                   ("phase", "state", "frames_in", "frames_out")},
        "server_messages": [e.get("text") for e in list(s.server_messages)],
        "chat": [str(c)[:200] for c in list(s.chat_log)][-10:],
        "object_stream_keys": sorted(hex(k) for k in s.object_stream),
        "loc_taptest3": loc("taptest3"),
        "loc_eltharion": loc("eltharion"),
    }
    result.setdefault("snaps", []).append(data)
    log("snap %s: status=%s texts=%s loc=%s" % (
        label, data["status"], data["server_messages"][-4:],
        data["loc_taptest3"]))
    return data


def connect():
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
            log("connect attempt %d refused: %s" % (attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect attempt %d: %s %s" % (attempt + 1, st.get("phase"),
                                           st.get("state")))
        if st.get("phase") == "in-world":
            return s
        try:
            s.disconnect()
        except Exception:
            pass
        time.sleep(25)
    raise RuntimeError("could not seat after retries")


def main():
    log("loc before: taptest3=%s eltharion=%s tharivol=%s"
        % (loc("taptest3"), loc("eltharion"), loc("tharivol")))
    pre_oids = roster_oids()
    seed()
    log("seeded taptest3 -> dais (50,34)")
    s = connect()
    time.sleep(12)
    snap(s, "seated-pre-kill")
    post_oids = roster_oids()
    log("dm roster oids pre=%s post=%s (join push may not reach DM)"
        % ([hex(x) for x in pre_oids], [hex(x) for x in post_oids]))
    own_roster = s.roster_snapshot()
    log("seat roster: %s" % json.dumps(own_roster, default=str)[:800])
    result["seat_roster"] = own_roster
    # PC oids persist per character across rejoins (taptest3 kept
    # 0x7ffffff9 from the oak join; real Tharivol is 0x7ffffffb).
    # The sacrifice seat's own roster carries exactly one
    # Tharivol-named entry -- itself -- while the DM pre-set holds
    # a second, distinct Tharivol oid (the real tester). Require
    # both facts before killing anything.
    cands = [e["object_id"] for e in own_roster
             if e["name"] == "Tharivol Ironhelm"]
    dm_tharivol = pre_oids - set(cands)
    log("sacrifice cands=%s dm-other-oids=%s"
        % ([hex(c) for c in cands], [hex(c) for c in dm_tharivol]))
    if len(cands) == 1 and not dm_tharivol:
        cands = []
    if len(cands) != 1:
        log("ABORT: sacrifice oid candidates %s" % [hex(c) for c in cands])
        s.disconnect()
        return
    oid = cands[0]
    result["taptest3_oid"] = hex(oid)
    log("dm_kill target 0x%x: %s" % (oid, dm_call("dm_kill",
                                                  {"target": oid})[:300]))
    for i in range(9):
        time.sleep(10)
        snap(s, "post-kill-%ds" % ((i + 1) * 10))
    log("disconnecting dead seat")
    s.disconnect()
    time.sleep(15)
    log("loc after disconnect: %s" % (loc("taptest3"),))
    s2 = connect()
    time.sleep(12)
    snap(s2, "reconnected-dead")
    time.sleep(20)
    snap(s2, "reconnected-dead+32s")
    log("dm_heal on reconnected: %s"
        % dm_call("dm_heal", {"target": oid})[:300])
    time.sleep(15)
    snap(s2, "post-heal")
    s2.disconnect()
    log("done; loc final %s" % (loc("taptest3"),))


if __name__ == "__main__":
    main()
