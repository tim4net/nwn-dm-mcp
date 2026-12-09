"""Inspect-sampling probe: does repeated bridge `inspect` by shared tag
sample DIFFERENT instances (GetObjectByTag first-match churn), and
does any sample land near a target NPC's .git coords?

Enqueues N inspect rows per tag, waits for the bridge consumer (one
row per ~6 s heartbeat), prints each result's oid + loc. No actor, no
seat, no dialog, no module change. Read-only against the world.

Usage: probe_inspect_sample.py [tag count] ...  (default: the three
shared density tags + Luther's unique tag)
"""
import re
import sqlite3
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"

TARGETS = {
    # tag -> (npc name, (x, y)) from the running module's .git data
    "RiverthrowVillager": [("Lydia", (34.85, 31.53)),
                           ("Malcolm", (24.74, 33.16)),
                           ("Karl", (16.04, 21.10))],
    "Villager": [("Ters", (63.39, 26.56)),
                 ("Caretaker", (67.45, 30.72))],
    "NW_COMFEMALE": [("Misha", (26.09, 23.44))],
    "ZEP_MALEKID3": [("Luther", (15.58, 19.69))],
}
DEFAULT_COUNTS = {"RiverthrowVillager": 10, "Villager": 6,
                  "NW_COMFEMALE": 6, "ZEP_MALEKID3": 1}


def parse_loc(result):
    m = re.search(r"loc:([A-Za-z0-9_]+):([0-9.]+):([0-9.]+):([0-9.]+)",
                  result or "")
    if not m:
        return None
    return m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4))


def main():
    counts = dict(DEFAULT_COUNTS)
    if len(sys.argv) > 1:
        counts = {}
        for arg in sys.argv[1:]:
            tag, n = arg.split(":")
            counts[tag] = int(n)
    q = BridgeQueue(DB)
    jobs = []  # (tag, row_id)
    for tag, n in counts.items():
        for _ in range(n):
            jobs.append((tag, q.enqueue("inspect", target_tag=tag)))
    print("enqueued %d inspect rows" % len(jobs), flush=True)
    seen = {}
    for tag, rid in jobs:
        t0 = time.time()
        row = None
        while time.time() - t0 < 120:
            time.sleep(2)
            row = q.row(rid)
            if row and row["status"] != "pending":
                break
        res = (row or {}).get("result") or (row or {}).get("status")
        loc = parse_loc(res)
        near = ""
        if loc:
            for name, (nx, ny) in TARGETS.get(tag, []):
                d = ((loc[1] - nx) ** 2 + (loc[2] - ny) ** 2) ** 0.5
                if d < 2.5:
                    near = "  <-- NEAR %s (%.1f m)" % (name, d)
        key = (tag, res)
        seen[key] = seen.get(key, 0) + 1
        print("%s %-20s %s%s" % (time.strftime("%H:%M:%S"), tag, res, near),
              flush=True)
    q.close()
    print("distinct results: %d of %d rows" % (len(seen), len(jobs)))
    for (tag, res), n in sorted(seen.items()):
        print("  %s x%d: %s" % (tag, n, res))


if __name__ == "__main__":
    main()
