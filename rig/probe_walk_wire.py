#!/usr/bin/env python3
"""Wire WalkTo live-fire driver (2026-12-11 campaign).

Runs on xps-1, drives the taptest3 rig seat through its
dm_remote driver: connect (legalplayer3), player_move with
wire=true (forces the (6,1) WalkTo past the bridge), status,
disconnect. Usage: probe_walk_wire.py connect|status|move X Y|disconnect
"""
import json
import subprocess
import sys
import time

CFG = "/home/saskia/.config/nwn-dm-driver/taptest-driver.json"
DM = "/home/saskia/nwn-dm-mcp/tools/dm_remote.py"


def call(tool, args=None, timeout=240):
    cmd = ["python3", DM, "--config", CFG, "call", tool]
    if args is not None:
        cmd += ["--args", json.dumps(args)]
    r = subprocess.run(cmd, capture_output=True, text=True,
                       timeout=timeout)
    print(tool, "rc=%d" % r.returncode, flush=True)
    print(((r.stdout or "") + (r.stderr or ""))[-2500:],
          flush=True)
    return r


def main():
    action = sys.argv[1]
    if action == "connect":
        call("player_disconnect", timeout=60)
        time.sleep(3)
        call("player_connect", {
            "host": "127.0.0.1", "port": 51220,
            "account": "taptest3", "public_id": "N6DCP6YA",
            "character": "legalplayer3",
            "cdkey_ini": "/home/saskia/nwn-dm-mcp-runtime/"
                         "botwork/playbot3/cdkey.ini",
            "flood_file": "/home/saskia/nwn-dm-mcp-runtime/"
                          "flood_frames.txt",
            "world_db": "/home/saskia/nwn-spike/database/"
                        "rougaroux_spike.sqlite3nwnxee",
            "bridge_tag": "RGX_PC1",
            "in_world_timeout": 45}, timeout=300)
    elif action == "status":
        call("player_status", timeout=60)
    elif action == "move":
        call("player_move",
             {"x": float(sys.argv[2]),
              "y": float(sys.argv[3]),
              "wire": True, "timeout": 40}, timeout=120)
    elif action == "disconnect":
        call("player_disconnect", timeout=60)


if __name__ == "__main__":
    main()
