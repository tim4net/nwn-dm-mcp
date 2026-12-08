#!/usr/bin/env python3
"""Bridge MOVE verb live check (issue #27 companion to the jump
legs, 2026-12-08). Connects playbot1/Legal1 (RGX_PC1), enqueues a
bridge move within the Hall, then a bridge jump to the Square;
the jump row's module-side from: field reports the PC position
the consumer saw after the move. Writes /home/saskia/tapwork/
move_check.json. Runs on xps-1 against the SPIKE only.
"""
import json
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

hydrogen.load()
DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
TAG = "RGX_PC1"
MOVE_LOC = "dmfi_start_area:40:20:0"
JUMP_LOC = "RiverthrowVillageSquare:38:98:0"


def bridge(action, location, wait_s=60):
    q = BridgeQueue(DB)
    row_id = q.enqueue(action, actor_tag=TAG, location=location)
    row = None
    t0 = time.time()
    while time.time() - t0 < wait_s:
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    return {"id": row_id, "status": row and row["status"],
            "result": row and row.get("result")}


def main():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/bot1/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = PlayerSession()
    st = s.connect("127.0.0.1", 51220, "playbot1", "33G34LGF", "",
                   cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer1")
    print("connect:", st.get("phase"), flush=True)
    time.sleep(20)
    out = {"move": bridge("move", MOVE_LOC)}
    print("move:", out["move"], flush=True)
    time.sleep(3)
    out["jump"] = bridge("jump", JUMP_LOC)
    print("jump:", out["jump"], flush=True)
    s.disconnect()
    out["verdict"] = (
        "PASS-move-relocated"
        if out["jump"]["result"] and "40.00:20.00" in out["jump"]["result"]
        else "CHECK jump_from=%s" % (out["jump"]["result"],))
    with open("/home/saskia/tapwork/move_check.json", "w") as f:
        json.dump(out, f, indent=1, default=str)
    print("verdict:", out["verdict"], flush=True)


if __name__ == "__main__":
    main()
