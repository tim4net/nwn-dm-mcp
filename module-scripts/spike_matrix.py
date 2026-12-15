#!/usr/bin/env python3
"""Spike matrix row script for the DM-action consumer (design §6;
reconciliation rows 15+ per rougaroux docs/pack-order.md point 5).

Queues the 14-row spike matrix into a spike world DB from the MCP
side, then (in --check mode) reads the verdicts back after the
poller has drained. Run on the XPS against the spike module DB;
the matrix is the slice's definition of done.

Usage:
  python3 spike_matrix.py queue <spike-db> --location AREA_TAG:x:y:z \
      --door-tag DOOR_TAG --resref RESREF
  python3 spike_matrix.py check <spike-db>

`queue` records the queued row ids (and the location/door-tag/resref
used) in <spike-db>.spike-ids.json; `check` reads that state file, so
rows queued afterwards (e.g. the manual row-3 expiry inspect) cannot
shift the alignment. `check` therefore needs no --location/--door-tag/
--resref of its own — the recorded values are authoritative.

Fixture traps from the first matrix runs (all diagnosed, none were
consumer defects): --location takes the area TAG, not its resref
(the spike area's tag is RiverthrowVillageSquare); --resref must
resolve via CreateObject on the target module AND be non-hostile
faction, or the square's inhabitants kill it within a heartbeat (on
the CEP+PRC spike module nw_goblin does not resolve — run 4 used
commoner003, module-resident and non-hostile, and went clean).

Preconditions: spike module running with the consumer scripts
installed; a DM avatar in-world (rows 4/12); the stand-in placed
(row 13). Rows drain one per heartbeat (~6 s) in queue order.

Manual steps the script cannot do for you are printed at queue time:
row 3's post-expiry inspect, and row 14's UPDATE + restart.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402


def build_rows(location, door_tag, resref="nw_goblin",
               item_resref="nw_it_mpotion001"):
    area = location.split(":")[0]
    # (label, enqueue kwargs, expected status, expected result part)
    return [
        ("1 spawn creature",
         dict(action="spawn", target_tag="spike_goblin",
              location=location, param=resref),
         "done", f"spawn {resref} as spike_goblin"),
        ("2 inspect goblin",
         dict(action="inspect", target_tag="spike_goblin"),
         "done", "type=creature"),
        ("3 freeze 10s",
         dict(action="freeze", target_tag="spike_goblin", param="10"),
         "done", "frozen 10s spike_goblin"),
        ("3b inspect during freeze",
         dict(action="inspect", target_tag="spike_goblin"),
         "done", "frozen=1"),
        ("4 jump DM to goblin",
         dict(action="jump", target_tag="spike_goblin"),
         "done", "queued jump"),
        ("5 spawn same again",
         dict(action="spawn", target_tag="spike_goblin",
              location=location, param=resref),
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
         "done", "frozen indefinite spike_goblin"),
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
         "done", "queued jump spike_goblin to"),
        ("12b inspect arrived frozen",
         dict(action="inspect", target_tag="spike_goblin"),
         "done", "frozen=1"),
        ("13a inhabitant move",
         dict(action="move", location=location),
         "done", "done: move"),
        ("13b inhabitant speak",
         dict(action="speak", message="The swamp charges the rest."),
         "done", "done: speak"),
        # Reconciliation legs (pack-order point 5). Give recipient is
        # the spawned creature; the duplicated-give and nth=2 legs
        # are manual (below) - a fresh queue row is a new rowid/tag,
        # and nth=2 needs a duplicated-tag fixture in the world.
        ("15 give potion x3",
         dict(action="give", target_tag="spike_goblin",
              message="3", param=item_resref),
         "done", f"give {item_resref} as RGX_GIVE_"),
        ("16 give oversize stack",
         dict(action="give", target_tag="spike_goblin",
              message="101", param=item_resref),
         "refused", "stack too large: 101"),
        ("17 give garbage stack",
         dict(action="give", target_tag="spike_goblin",
              message="abc", param=item_resref),
         "refused", "bad stack: abc"),
        ("18 inspect nth=0",
         dict(action="inspect", target_tag="spike_goblin", param="0"),
         "done", "nth=0"),
        ("19 inspect garbage nth",
         dict(action="inspect", target_tag="spike_goblin", param="abc"),
         "refused", "bad nth: abc"),
        ("20 inspect nth past end",
         dict(action="inspect", target_tag="spike_goblin", param="5"),
         "refused", "no such target: spike_goblin (nth 5)"),
        ("21 unfreeze by 0",
         dict(action="freeze", target_tag="spike_goblin", param="0"),
         "done", "unfrozen spike_goblin"),
        ("22 inspect unfrozen",
         dict(action="inspect", target_tag="spike_goblin"),
         "done", "frozen=0"),
        # Leg (f) remainder (pack-order point 5, 2026-12-15 desk
        # audit): refusals bare + no state change. Row 20 covers
        # nth past end; these cover give-unresolvable and garbage
        # location on jump (not only spawn).
        ("23 give unresolvable recipient",
         dict(action="give", target_tag="spike_no_such_recipient",
              message="1", param=item_resref),
         "refused", "no such recipient: spike_no_such_recipient"),
        ("24 jump garbage location",
         dict(action="jump", actor_tag="spike_goblin",
              location="garbage"),
         "refused", "bad location: garbage"),
    ]


def state_path(db):
    return db + ".spike-ids.json"


def cmd_queue(args):
    q = BridgeQueue(args.db)
    rows = build_rows(args.location, args.door_tag, args.resref,
                      args.item_resref)
    print("queued spike matrix rows:")
    ids = []
    for label, kwargs, status, part in rows:
        row_id = q.enqueue(**kwargs)
        ids.append(row_id)
        print(f"  #{row_id:<4} {label:<34} expect {status}: {part}")
    row14 = q.enqueue("spawn", target_tag="spike_goblin2",
                      location=args.location, param=args.resref)
    print(f"  #{row14:<4} {'14 crash recovery (manual)':<34} "
          "see below")
    q.close()
    state = {"ids": ids, "row14": row14,
             "location": args.location, "door_tag": args.door_tag,
             "resref": args.resref, "item_resref": args.item_resref}
    with open(state_path(args.db), "w") as f:
        json.dump(state, f, indent=2)
    print(f"queued ids recorded in {state_path(args.db)}")
    print("""
manual steps:
  row 3 expiry: ~15 s after row 3 drains, queue an inspect of
    spike_goblin and confirm frozen=0. (Safe to queue before check:
    check aligns on the recorded ids, not on row position.)
  row 14: UPDATE bridge_action_queue SET status='processing'
    WHERE id=<row14 id>; restart the module; let the poller run;
    expect exactly one spike_goblin2 and a done verdict.
  duplicated give (row 15): UPDATE bridge_action_queue
    SET status='pending' WHERE id=<row15 id>; let it drain; expect
    done "(already given)" and the recipient stack unchanged - this
    is also the stackable-to-a-holder leg (row 15 made the holder).
    If a second stack appears, merge ate the RGX_GIVE tag: fall back
    to the recipient SetLocalInt guard (pack-order point 2).
  inspect nth=2: queue inspect param=2 on a duplicated world tag
    (e.g. Villager) and confirm the third match, not the first.
  stale timed unfreeze (leg e): queue freeze param=2 on
    spike_goblin, then immediately freeze with empty param
    (indefinite re-freeze before expiry); wait past the 2 s expiry,
    queue inspect and confirm frozen=1 (generation counter held);
    then freeze param=0 and confirm frozen=0 on a paired inspect.
  stuck give row (leg g): UPDATE bridge_action_queue
    SET status='processing' WHERE id=<row15 id> before a module
    restart with the recipient stack counted; after load it must
    requeue and execute exactly once - done "(already given)",
    stack unchanged, no duplicate. In the same run, one DM verb
    (freeze or inspect) must execute with no stand-in actor
    present (actor bypass set).
  then: python3 spike_matrix.py check <spike-db>""")


def cmd_check(args):
    try:
        with open(state_path(args.db)) as f:
            state = json.load(f)
    except (OSError, ValueError):
        print(f"check: no queued-ids state at {state_path(args.db)}"
              " - run queue first")
        return 1
    ids = state["ids"]
    row14_id = state["row14"]
    # Recorded queue-time values are authoritative; --location /
    # --door-tag / --resref passed to check are ignored. State files
    # from before resref was recorded fall back to the old default.
    rows = build_rows(state["location"], state["door_tag"],
                      state.get("resref", "nw_goblin"),
                      state.get("item_resref", "nw_it_mpotion001"))
    if len(ids) != len(rows):
        print("check: state file id count does not match the matrix"
              " - re-queue")
        return 1
    q = BridgeQueue(args.db)
    failures = 0
    for (label, _, status, part), row_id in zip(rows, ids):
        row = q.row(row_id)
        ok = (row["status"] == status
              and part in (row["result"] or ""))
        print(f"  #{row_id:<4} {label:<34} "
              f"{'PASS' if ok else 'FAIL'} "
              f"({row['status']}: {row['result']})")
        failures += 0 if ok else 1
    row14 = q.row(row14_id)
    ok = (row14["status"] == "done"
          and "spike_goblin2" in (row14["result"] or ""))
    print(f"  #{row14_id:<4} {'14 crash recovery':<34} "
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
                   help="real spike location AREA_TAG:x:y:z - the "
                        "area tag, not its resref (queue only; "
                        "check uses the recorded value)")
    p.add_argument("--door-tag", default="spike_door",
                   help="tag of a door/placeable in the spike area "
                        "(queue only; check uses the recorded value)")
    p.add_argument("--resref", default="nw_goblin",
                   help="creature resref for the spawn rows; must "
                        "resolve via CreateObject on the target "
                        "module and be non-hostile faction (on the "
                        "CEP+PRC spike module use commoner003, "
                        "nw_goblin does not resolve) (queue only; "
                        "check uses the recorded value)")
    p.add_argument("--item-resref", default="nw_it_mpotion001",
                   help="item resref for the give rows; must resolve "
                        "via CreateItemOnObject on the target module "
                        "(queue only; check uses the recorded value)")
    args = p.parse_args()
    if args.mode == "queue":
        cmd_queue(args)
        return 0
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
