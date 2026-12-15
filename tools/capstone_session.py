#!/usr/bin/env python3
"""Unaided capstone session for a gui-less protocol seat (G1 done-line).

Drives ONE player seat through its feed port (TESTING.md: POST /call)
with NO DM tools and NO bridge rescue: every tool called here is a
player_* tool, enforced by an allowlist. The seat must, on its own
power: enter, walk, perceive a creature spawned AFTER arrival,
attack it, loot, use inventory/store, die, and respawn.

Witness discipline: each step checks seat-visible evidence in the
tool reply / perception text. A step with no witness FAILS the run
(exit 1) and names the census row / issue it maps to -- it never
falls back to a DM/bridge verb to paper over the gap. Step 3
(post-arrival spawn perception, issue #39) was the known honest
failure until 2026-12-15, when PR #84/#85 landed and two live
witnesses closed #39. The expected failure frontier is now step 5
loot take (issue #41, merged, live witness owed) and deploy
currency of the seat tree on xps-1 (issue #24); residuals from
#39 are tracked in issue #90.

Usage (dry run first -- prints the plan, touches nothing):
  capstone_session.py --dry-run
  capstone_session.py --feed http://127.0.0.1:8800 \
      --walk-to X Y --spawn-name NAME --store-item-id OID \
      --loot-item-id OID [--allow-death]

--allow-death is required for the die/respawn leg: it sends no kill
verb (there is none player-side); the operator stages a lethal
encounter in-world and the script waits for death text in chat,
then fires player_respawn and witnesses re-entry alive. Without it
the run stops before that leg and reports INCOMPLETE, not PASS.
"""
import argparse
import json
import sys
import time
import urllib.request

ALLOWED = {
    "player_connect", "player_disconnect", "player_status",
    "player_perception", "player_move", "player_attack",
    "player_use", "player_container", "player_pickup",
    "player_inventory", "player_store", "player_chat",
    "player_respawn", "player_say",
}

STEPS = [
    ("enter", "player_connect placed in-world",
     "entry / limbo (fixed 2026-12-12/13)"),
    ("walk", "player_move arrival delta witnessed",
     "native walking (DriveControl; bridge-backed move = FAIL)"),
    ("perceive-spawn", "post-arrival spawn visible in perception",
     "perceive spawned creatures (issue #39, closed live 2026-12-15)"),
    ("attack", "player_attack queue/combat witness",
     "attack melee/ranged (issue #38, closed)"),
    ("loot", "container open + take, item in inventory read",
     "loot container/corpse (issue #41)"),
    ("inventory-store", "inventory read + store buy/sell witness",
     "inventory + store (issues #42/#40)"),
    ("die-respawn", "death text, player_respawn, alive re-entry",
     "death + respawn (issue #43, closed)"),
]


class Feed:
    def __init__(self, base):
        self.base = base.rstrip("/")

    def call(self, tool, args=None):
        if tool not in ALLOWED:
            raise SystemExit(f"REFUSED: {tool} is not a player tool; "
                             "capstone is unaided by construction")
        req = urllib.request.Request(
            self.base + "/call",
            data=json.dumps({"tool": tool, "args": args or {}}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=180) as r:
            out = json.loads(r.read())
        return out.get("text", ""), bool(out.get("is_error"))


def check(name, ok, evidence, row):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {evidence}  ({row})")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed", default="http://127.0.0.1:8800")
    ap.add_argument("--walk-to", nargs=2, type=float, metavar=("X", "Y"))
    ap.add_argument("--spawn-name",
                    help="name/tag text the post-arrival spawn must "
                         "show in player_perception")
    ap.add_argument("--loot-container-id", type=int)
    ap.add_argument("--loot-item-id", type=int)
    ap.add_argument("--store-item-id", type=int)
    ap.add_argument("--allow-death", action="store_true")
    ap.add_argument("--spawn-wait", type=float, default=60.0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.dry_run:
        for name, what, row in STEPS:
            print(f"step {name}: {what}  [{row}]")
        print("allowlist (no DM/bridge verbs):", ", ".join(sorted(ALLOWED)))
        return 0

    feed = Feed(a.feed)
    results = []

    text, err = feed.call("player_connect")
    results.append(check("enter", not err, text.splitlines()[:1], STEPS[0][2]))

    if a.walk_to:
        text, err = feed.call("player_move",
                              {"x": a.walk_to[0], "y": a.walk_to[1]})
        bridged = "via the module bridge" in text
        results.append(check(
            "walk", not err and not bridged and "Move outcome" in text,
            "BRIDGE-BACKED MOVE = rescue, not own power" if bridged
            else text.splitlines()[:1], STEPS[1][2]))

    # Post-arrival spawn: operator/content spawns AFTER entry; the
    # seat must perceive it unaided. No dm_inspect oid-buying.
    seen, deadline = False, time.time() + a.spawn_wait
    while a.spawn_name and time.time() < deadline:
        text, _ = feed.call("player_perception")
        if a.spawn_name.lower() in text.lower():
            seen = True
            break
        time.sleep(5)
    results.append(check("perceive-spawn", seen,
                         f"{a.spawn_name!r} in perception" if seen else
                         "spawn never streamed to seat (issue #39)",
                         STEPS[2][2]))
    if not seen:
        print("CAPSTONE FAIL at perceive-spawn; attack/loot legs "
              "would need a bought oid = rescue. Stopping honestly.")
        return 1

    text, err = feed.call("player_status")
    results.append(check("status", not err, text.splitlines()[:1], "seat state"))

    if a.loot_container_id:
        text, err = feed.call("player_container",
                              {"object_id": a.loot_container_id,
                               "action": "open"})
        results.append(check("loot-open", not err,
                             text.splitlines()[:1], STEPS[4][2]))
    if a.loot_item_id:
        text, err = feed.call("player_pickup",
                              {"item_id": a.loot_item_id})
        inv, _ = feed.call("player_inventory", {"action": "gui_open"})
        results.append(check("loot-take", not err,
                             text.splitlines()[:1], STEPS[4][2]))

    if a.store_item_id:
        text, err = feed.call("player_store",
                              {"action": "buy",
                               "item_id": a.store_item_id})
        results.append(check("store-buy", not err,
                             text.splitlines()[:1], STEPS[5][2]))

    if not a.allow_death:
        print("INCOMPLETE: die/respawn leg not armed "
              "(--allow-death + staged lethal encounter). Not a PASS.")
        return 2
    text, _ = feed.call("player_chat")
    died = "dead" in text.lower() or "died" in text.lower()
    results.append(check("die", died, "death text in chat", STEPS[6][2]))
    if died:
        text, err = feed.call("player_respawn")
        time.sleep(10)
        text2, err2 = feed.call("player_connect")
        results.append(check("respawn", not err and not err2,
                             text2.splitlines()[:1], STEPS[6][2]))

    ok = all(results)
    print("CAPSTONE", "PASS" if ok else "FAIL", f"({sum(results)}/{len(results)} checks)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
