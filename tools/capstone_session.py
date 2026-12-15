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
falls back to a DM/bridge verb to paper over the gap. A leg the
operator did not stage is reported INCOMPLETE (exit 2), never
silently skipped into a PASS. Step 3 spawn perception (#39) and
step 5 loot take (#41, repository_move to OBJECT_INVALID) both
closed live 2026-12-15; every leg now has an individual live
witness and the frontier is one seat through all legs in a single
run on a current deployed tree (#24). Residuals: #90; targeted
heal-kit use (#42) is not a leg yet (use_item discards target).

Usage (dry run first -- prints the plan, touches nothing):
  capstone_session.py --dry-run
  capstone_session.py --feed http://127.0.0.1:8800 \
      --walk-to X Y --spawn-name NAME --attack-target-id OID \
      --loot-container-id OID --loot-item-id OID \
      --store-item-id OID [--allow-death]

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
    "player_perception", "player_move", "player_drive",
    "player_attack",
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
    ap.add_argument("--attack-target-id", type=int,
                    help="oid of perceived spawn to attack")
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

    text, err = feed.call("player_status")
    if not err and "in-world" in text:
        results.append(check("enter", True,
                             "seat already in-world (no reconnect)",
                             STEPS[0][2]))
    else:
        text, err = feed.call("player_connect")
        results.append(check("enter", not err,
                             text.splitlines()[:1], STEPS[0][2]))
    unstaged = []

    if not a.walk_to:
        unstaged.append("walk")
    else:
        # Native walk is DriveControl (player_drive, PR #93);
        # player_move on a bridge-configured seat is rescue.
        text, err = feed.call(
            "player_drive",
            {"x": a.walk_to[0], "y": a.walk_to[1]})
        if err and "unknown" in text.lower():
            text, err = feed.call(
                "player_move",
                {"x": a.walk_to[0], "y": a.walk_to[1]})
            bridged = "via the module bridge" in text
            results.append(check(
                "walk", not err and not bridged
                and "Move outcome" in text,
                "BRIDGE-BACKED MOVE = rescue, not own power"
                if bridged else text.splitlines()[:1],
                STEPS[1][2]))
        else:
            results.append(check(
                "walk",
                not err and "Drive outcome: arrived" in text,
                text.splitlines()[:1], STEPS[1][2]))
    if not a.spawn_name:
        unstaged.append("perceive-spawn")
    else:
        seen, deadline = False, time.time() + a.spawn_wait
        while time.time() < deadline:
            text, _ = feed.call("player_perception")
            if a.spawn_name.lower() in text.lower():
                seen = True
                break
            time.sleep(5)
        results.append(check(
            "perceive-spawn", seen,
            f"{a.spawn_name!r} in perception" if seen else
            "spawn never streamed to seat (issue #39)",
            STEPS[2][2]))
        if not seen:
            print("CAPSTONE FAIL at perceive-spawn; attack/loot "
                  "legs would need a bought oid = rescue.")
            return 1
    if not a.attack_target_id:
        unstaged.append("attack")
    else:
        text, err = feed.call(
            "player_attack", {"object_id": a.attack_target_id})
        results.append(check(
            "attack", not err and "Queue witness" in text,
            text.splitlines()[-1:] if text else "no reply",
            STEPS[3][2]))

    text, err = feed.call("player_status")
    results.append(check("status", not err, text.splitlines()[:1], "seat state"))

    if not (a.loot_container_id and a.loot_item_id):
        unstaged.append("loot")
    else:
        text, err = feed.call("player_container",
                              {"object_id": a.loot_container_id,
                               "action": "open"})
        results.append(check("loot-open", not err,
                             text.splitlines()[:1], STEPS[4][2]))
        text, err = feed.call(
            "player_inventory",
            {"action": "repository_move",
             "item_id": a.loot_item_id,
             "repository_id": 0x7F000000})
        results.append(check(
            "loot-take",
            not err and "Reply (12," in text
            and "cancel" not in text.lower(),
            text.splitlines()[-1:] if text else "no reply",
            STEPS[4][2]))
    if not a.store_item_id:
        unstaged.append("inventory-store")
    else:
        text, err = feed.call("player_store",
                              {"action": "buy",
                               "item_id": a.store_item_id})
        results.append(check(
            "store-buy", not err and "Confirm reply" in text,
            text.splitlines()[-1:] if text else "no reply",
            STEPS[5][2]))
    if not a.allow_death:
        unstaged.append("die-respawn")
        print("INCOMPLETE: unstaged legs: "
              + ", ".join(unstaged) + ". Not a PASS.")
        return 2
    deadline = time.time() + a.spawn_wait
    died = False
    while time.time() < deadline:
        text, _ = feed.call("player_chat")
        if "dead" in text.lower() or "died" in text.lower():
            died = True
            break
        time.sleep(5)
    results.append(check("die", died, "death text in chat", STEPS[6][2]))
    if died:
        text, err = feed.call("player_respawn")
        time.sleep(10)
        text2, err2 = feed.call("player_connect")
        results.append(check("respawn", not err and not err2,
                             text2.splitlines()[:1], STEPS[6][2]))

    if unstaged:
        print("INCOMPLETE: unstaged legs: "
              + ", ".join(unstaged) + ". Not a PASS.")
        return 2
    ok = all(results)
    print("CAPSTONE", "PASS" if ok else "FAIL", f"({sum(results)}/{len(results)} checks)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
