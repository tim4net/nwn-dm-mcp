#!/usr/bin/env python3
"""Spike matrix row script for the DM-action consumer (design §6).

Queues the 14-row spike matrix into a spike world DB from the MCP
side, then (in --check mode) reads the verdicts back after the
poller has drained. Run on the XPS against the spike module DB;
the matrix is the slice's definition of done.

Usage:
  python3 spike_matrix.py queue <spike-db> --location AREA:x:y:z \
      --door-tag DOOR_TAG
  python3 spike_matrix.py check <spike-db>

Preconditions: spike module running with the consumer scripts
installed; a DM avatar in-world (rows 4/12); the stand-in placed
(row 13). Rows drain one per heartbeat (~6 s) in queue order.

Manual steps the script cannot do for you are printed at queue time:
row 3's post-expiry inspect, and row 14's UPDATE + restart.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402


def build_rows(location, door_tag):
    area = location.split(":")[0]
    # (label, enqueue kwargs, expected status, expected result part)
    return [
        ("1 spawn goblin",
         dict(action="spawn", target_tag="spike_goblin",
              location=location, param="nw_goblin"),
         "done", "spawn nw_goblin as spike_goblin"),
        ("2 inspect goblin",
         dict(action="inspect", target_tag="spike_goblin"),
         "done", "type=creature"),
        ("3 freeze 10s",
         dict(action="freeze", target_tag="spike_goblin", param="10"),
         "done", "freeze spike_goblin for 10s"),
        ("3b inspect during freeze",
         dict(action="inspect", target_tag="spike_goblin"),
         "done", "frozen=1"),
        ("4 jump DM to goblin",
         dict(action="jump", target_tag="spike_goblin"),
         "done", "at spike_goblin"),
        ("5 spawn same again",
         dict(action="spawn", target_tag="spike_goblin",
              location=location, param="nw_goblin"),
         "done", "(already spawned)"),
        ("6 spawn bad resref",
         dict(action="spawn", location=location,
              param="no_such_thing"),
         "refused", "resref not found: no_such_thing"),
        ("7 freeze a door",
         dict(action="freeze", target_tag=door_tag),
         "refused", "freeze target is not a creature:"),
        ("8a freeze permanent (setup for 8)",
         dict(action="freeze", target_tag="spike_goblin"),
         "done", "freeze spike_goblin"),
        ("8 freeze bad duration",
         dict(action="freeze", target_tag="spike_goblin",
              param="abc"),
         "refused", "bad duration: abc"),
        ("8b inspect still frozen",
         dict(action="inspect", target_tag="spike_goblin"),
         "done", "frozen=1"),
        ("9 inspect missing",
         dict(action="inspect", target_tag="no_such_tag"),
         "refused", "no such target: no_such_tag"),
        ("10 jump bad area",
         dict(action="jump", location="no_such_area:1:2:3"),
         "refused", "bad location: no_such_area:1:2:3"),
        ("11 jump garbage coords",
         dict(action="jump", location=f"{area}:x:y:z"),
         "refused", f"bad location: {area}:x:y:z"),
        ("12 jump frozen goblin",
         dict(action="jump", actor_tag="spike_goblin",
              location=location),
         "done", "jump spike_goblin to"),
        ("12b inspect arrived frozen",
         dict(action="inspect", target_tag="spike_goblin"),
         "done", "frozen=1"),
        ("13a inhabitant move",
         dict(action="move", location=location),
         "done", "done: move"),
        ("13b inhabitant speak",
         dict(action="speak", message="The swamp charges the rest."),
         "done", "done: speak"),
    ]


def cmd_queue(args):
    q = BridgeQueue(args.db)
    rows = build_rows(args.location, args.door_tag)
    print("queued spike matrix rows:")
    for label, kwargs, status, part in rows:
        row_id = q.enqueue(**kwargs)
        print(f"  #{row_id:<4} {label:<34} expect {status}: {part}")
    row14 = q.enqueue("spawn", target_tag="spike_goblin2",
                      location=args.location, param="nw_goblin")
    print(f"  #{row14:<4} {'14 crash recovery (manual)':<34} "
          "see below")
    q.close()
    print("""
manual steps:
  row 3 expiry: ~15 s after row 3 drains, queue an inspect of
    spike_goblin and confirm frozen=0.
  row 14: UPDATE bridge_action_queue SET status='processing'
    WHERE id=<row14 id>; restart the module; let the poller run;
    expect exactly one spike_goblin2 and a done verdict.
  then: python3 spike_matrix.py check <spike-db>""")


def cmd_check(args):
    q = BridgeQueue(args.db)
    rows = build_rows(args.location, args.door_tag)
    # Rows were queued in build order, then row 14; ids ascend.
    import sqlite3
    conn = sqlite3.connect(args.db)
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM bridge_action_queue ORDER BY id DESC"
        " LIMIT ?", (len(rows) + 1,))][::-1]
    if len(ids) < len(rows) + 1:
        print("check: not enough rows in DB - queue first")
        return 1
    failures = 0
    for (label, _, status, part), row_id in zip(rows, ids):
        row = q.row(row_id)
        ok = (row["status"] == status
              and part in (row["result"] or ""))
        print(f"  #{row_id:<4} {label:<34} "
              f"{'PASS' if ok else 'FAIL'} "
              f"({row['status']}: {row['result']})")
        failures += 0 if ok else 1
    row14 = q.row(ids[-1])
    ok = (row14["status"] == "done"
          and "spike_goblin2" in (row14["result"] or ""))
    print(f"  #{ids[-1]:<4} {'14 crash recovery':<34} "
          f"{'PASS' if ok else 'FAIL'} "
          f"({row14['status']}: {row14['result']})")
    failures += 0 if ok else 1
    q.close()
    print(f"spike matrix: {'PASS' if failures == 0 else 'FAIL'} "
          f"({failures} failures)")
    return 1 if failures else 0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["queue", "check"])
    p.add_argument("db")
    p.add_argument("--location", default="area1:10:10:0",
                   help="real spike location AREA:x:y:z")
    p.add_argument("--door-tag", default="spike_door",
                   help="tag of a door/placeable in the spike area")
    args = p.parse_args()
    if args.mode == "queue":
        cmd_queue(args)
        return 0
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
