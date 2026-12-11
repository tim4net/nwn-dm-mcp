#!/usr/bin/env python3
"""#43 respawn verb live proof (2026-12-10 21:35 CT campaign run).

Death leg measured 21:05 CT: protocol seat gets death text, no
respawn prompt it can act on, reconnect restores dead. The verb
is DeathRespawn (0x25, 0x01), empty body (niv nwn-message.py
messages/death.py; builder build_death_respawn, test-pinned
frame 7025010700000000). This probe sends those exact bytes raw
(the xps-1 deployed tree is hand-ported; the shipped builder
produces identical bytes) from the dead taptest3 seat and
witnesses: (0x24,1)/(0x24,2) death-panel frames in the census,
server texts, location row movement, reconnect state.
Spike only, runs on xps-1.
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
OUT = "/home/saskia/tapwork/respawn43.json"
RESPAWN_FRAME = bytes.fromhex("7025010700000000")
result = {"phase": "respawn43", "events": []}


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


def dm_call(tool, args=None):
    cmd = ["python3", "/home/saskia/nwn-dm-mcp/tools/dm_remote.py",
           "call", tool]
    if args:
        cmd += ["--args", json.dumps(args)]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return (out.stdout + out.stderr).strip()


def panel_frames(s):
    return [(e["major"], e["minor"], e["body"].hex()[:80])
            for e in list(getattr(s, "message_events", []))
            if e["major"] in (0x24, 0x25)]


def snap(s, label):
    data = {
        "label": label,
        "server_messages": [e.get("text")
                            for e in list(s.server_messages)],
        "panel_frames": panel_frames(s),
        "loc_taptest3": loc("taptest3"),
    }
    result.setdefault("snaps", []).append(data)
    log("snap %s: texts=%s panel=%s loc=%s" % (
        label, data["server_messages"][-4:],
        data["panel_frames"], data["loc_taptest3"]))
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
            log("connect attempt %d refused: %s"
                % (attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect attempt %d: %s %s" % (attempt + 1,
                                           st.get("phase"),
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
    log("loc before: taptest3=%s" % (loc("taptest3"),))
    s = connect()
    time.sleep(12)
    snap(s, "seated-pre-kill")
    own = s.roster_snapshot()
    cands = [e["object_id"] for e in own
             if e["name"] == "Tharivol Ironhelm"]
    log("sacrifice cands=%s" % [hex(c) for c in cands])
    if len(cands) != 1:
        log("ABORT: candidates %s" % [hex(c) for c in cands])
        s.disconnect()
        return
    oid = cands[0]
    log("dm_kill 0x%x: %s" % (oid, dm_call(
        "dm_kill", {"target": oid})[:200]))
    time.sleep(15)
    snap(s, "post-kill-15s")
    log("sending DeathRespawn frame %s" % RESPAWN_FRAME.hex())
    s._raw_queue.put(RESPAWN_FRAME)
    for wait in (10, 20, 30):
        time.sleep(wait)
        snap(s, "post-respawn+%ds" % wait)
    s.disconnect()
    time.sleep(15)
    log("loc after disconnect: %s" % (loc("taptest3"),))
    s2 = connect()
    time.sleep(12)
    snap(s2, "reconnected")
    s2.disconnect()
    log("done; loc final %s" % (loc("taptest3"),))


if __name__ == "__main__":
    main()
