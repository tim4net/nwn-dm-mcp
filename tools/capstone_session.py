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
run on a current deployed tree (#24, closed 2026-12-15: deployed-
only tools ported PR #98, main fe4428d at staging time).

Single-run staging (--auto-stage, added 2026-12-15 Lane C): the
operator no longer has to pre-harvest oids by hand between legs,
which is what made every earlier run stop at INCOMPLETE. With
--auto-stage the script stages each leg from the seat's OWN
perception, in one process, in leg order:

  walk      own streamed position (or area landing) + --walk-offset
  perceive  baseline creature oids are snapshotted BEFORE the walk;
            the first NEW creature oid streamed after arrival
            (not own, not a roster PC) is the post-arrival spawn
  attack    that discovered spawn oid (no bought oid)
  loot      items in the [C container] repository section of
            perception; if C items already surfaced the container
            is already open, else --loot-container-id opens it and
            perception is re-read for the items. The take is
            repository_move (12, 9) to OBJECT_INVALID at an
            explicit FREE inventory grid cell read from the [R]
            section (never the tool-default grid (0, 0): the
            2026-12-16 manual run, issue #107 comment 7777554812,
            took nothing from an 8-item container into an 8-item
            inventory, and the INTERACT.md close-out for this
            verb specifies a free grid). A cancel (12, 10) or a
            silent window retries the next free cell, then the
            next [C] item, each attempt recorded; player_pickup
            (12, 5) is ground-only and is never the container
            form. After the take, inventory GUI close+open
            forces a full [R] re-send and a taken item must
            appear there.
  store     first item in the [M store] repository section. A store
            must already be open server-side (dialog/script; there
            is no client open verb), so if no M section surfaces
            within --stage-wait the leg is INCOMPLETE, named.
  die       still operator-staged (--allow-death): no player kill
            verb exists, so a lethal encounter is staged in-world
            and the script waits for death text, then respawns.

Explicit --walk-to / --spawn-name / --*-id arguments always win
over discovery, so a fully hand-staged run behaves as before.

Usage (dry run first -- prints the plan, touches nothing):
  capstone_session.py --dry-run
  capstone_session.py --feed http://127.0.0.1:8797 --auto-stage \
      [--loot-container-id OID] [--allow-death]

--allow-death is required for the die/respawn leg: it sends no kill
verb (there is none player-side); the operator stages a lethal
encounter in-world and the script waits for death text in chat,
then fires player_respawn and witnesses re-entry alive. Without it
the run stops before that leg and reports INCOMPLETE, not PASS.
"""
import argparse
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ALLOWED = {
    "player_connect", "player_disconnect", "player_status",
    "player_perception", "player_move", "player_drive",
    "player_drive_abort", "player_attack",
    "player_use", "player_container", "player_pickup",
    "player_inventory", "player_store", "player_chat",
    "player_respawn", "player_say",
}

STEPS = [
    ("enter", "player_connect placed in-world",
     "entry / limbo (fixed 2026-12-12/13)"),
    ("walk", "player_drive arrival witnessed (native DriveControl)",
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

# Floats are spelled strictly: the old -?[\d.]+ also
# matched ".." and "1.2.3", and float() on those crashed
# parse_perception with a bare ValueError mid-run instead
# of the leg reporting no landing / no position (#107).
# Oid / grid digit runs are bounded for the same reason:
# a giant decimal item id or grid coordinate crashed int()
# conversion (or, for grid, fed free_inventory_grids an
# extent it would spend minutes enumerating). A line that
# does not match is simply not staging evidence.
_FLOAT = r"-?\d+(?:\.\d+)?"
_OWN_RE = re.compile(
    r"Own character: (.+?) \(resref .*?, object "
    r"(0x[0-9a-fA-F]{1,16}|\?)\)")
_LANDING_RE = re.compile(
    r"landing \((" + _FLOAT + r"), (" + _FLOAT + r"),")
_CHAR_RE = re.compile(
    r"^- .+ \(object (0x[0-9a-fA-F]{1,16}), class ", re.M)
_OBJ_RE = re.compile(
    r"^- (?:(.+?) )?object (0x[0-9a-fA-F]{1,16}) \((\w+)\)"
    r"(?: @ \((" + _FLOAT + r"), (" + _FLOAT + r")\))?", re.M)
_REPO_HEAD_RE = re.compile(
    r"^Repository items \[(\w) [^\]]+\] \(\d+,", re.M)
_REPO_ITEM_RE = re.compile(
    r"^- item (0x[0-9a-fA-F]{1,16}(?![0-9a-fA-F])"
    r"|\d{1,19}(?!\d))"
    r"(?:.*? grid \((\d{1,6})(?!\d), (\d{1,6})(?!\d)\))?",
    re.M)
# Enter witness anchored to the status line server.py
# emits: a bare "in-world" substring also matches
# "not in-world", which passed the enter leg and skipped
# player_connect on a seat that was never in-world (#107).
_ENTER_RE = re.compile(r"session state: in-world\b")
# Death witness on word boundaries: bare "dead" matched
# "undead" in ordinary chat, staging a respawn leg off a
# death that never happened (#107).
_DEATH_RE = re.compile(r"\b(?:dead|died)\b", re.I)


def _oid_hex(oid):
    return f"0x{oid:08x}"


def bound_witness(text, oid, witness_re):
    """True only when the reply names THIS oid (server
    first lines carry target/item 0x%08x) AND carries the
    anchored witness line for it. A bare witness phrase
    from stale/unrelated traffic, or a witness for a
    different oid, does not witness this leg (#290)."""
    return (_oid_hex(oid) in (text or "").lower()
            and witness_re.search(text or "") is not None)


_ATTACK_WITNESS_RE = re.compile(
    r"^Queue witness: .*naming the target", re.M)
_LOOT_WITNESS_RE = re.compile(
    r"^Reply \(12, 9\) naming the item", re.M)
_STORE_WITNESS_RE = re.compile(
    r"^Confirm reply \(7, 3\) naming the item", re.M)


def _sleep_until(deadline, poll_interval):
    """Sleep one poll interval, capped at the deadline so
    a wait never overshoots by a full interval (#290)."""
    remaining = deadline - time.time()
    if remaining > 0:
        time.sleep(min(poll_interval, remaining))


def parse_perception(text):
    """Seat-visible staging facts from player_perception text.

    Returns dict: own_name, own_oid, landing (x, y) or None,
    character_oids (roster PCs), creatures [{label, oid, pos}],
    repo {tag: [item_oid, ...]} and repo_grids
    {tag: {item_oid: (x, y)}} for the [C]/[R]/[M]/[I]
    repository sections. Pure text parse -- unit-tested against
    the exact line shapes server.py emits.
    """
    out = {"own_name": None, "own_oid": None, "landing": None,
           "character_oids": set(), "creatures": [], "repo": {},
           "repo_grids": {}}
    m = _OWN_RE.search(text or "")
    if m:
        out["own_name"] = m.group(1)
        if m.group(2) != "?":
            out["own_oid"] = int(m.group(2), 16)
    m = _LANDING_RE.search(text or "")
    if m:
        out["landing"] = (float(m.group(1)), float(m.group(2)))
    out["character_oids"] = {
        int(h, 16) for h in _CHAR_RE.findall(text or "")}
    for label, oid, kind, x, y in _OBJ_RE.findall(text or ""):
        if kind != "creature":
            continue
        out["creatures"].append({
            "label": label or None, "oid": int(oid, 16),
            "pos": (float(x), float(y)) if x else None})
    # Repository sections: items belong to the most recent
    # [tag label] header above them.
    tag = None
    for line in (text or "").splitlines():
        hm = _REPO_HEAD_RE.match(line)
        if hm:
            tag = hm.group(1)
            out["repo"].setdefault(tag, [])
            continue
        if line.startswith("Repository items ("):
            tag = None  # untagged fallback section: unusable
            continue
        # A later non-repository section (or a non-item
        # list line) ends the repository section: item
        # lines after it are not container/store/
        # inventory items (#290).
        if (line and not line.startswith("- item ")
                and (line.endswith(":")
                     or line.startswith("- "))):
            tag = None
            continue
        im = _REPO_ITEM_RE.match(line)
        if im and tag:
            oid = int(im.group(1), 0)
            out["repo"][tag].append(oid)
            if im.group(2) is not None:
                out["repo_grids"].setdefault(tag, {})[oid] = (
                    int(im.group(2)), int(im.group(3)))
    return out


def free_inventory_grids(occupied, limit=3):
    """Free destination cells for a repository_move take,
    best first. occupied is the set of (x, y) anchor cells
    the [R] inventory section shows. Footprints are not in
    perception -- only anchors -- so an anchor-only check
    misses a held item whose footprint extends into the
    candidate cell (a 2-wide item anchored at (1, 0) may
    cover (2, 0), which anchor-only read as free; Glimmer
    wart 2026-12-16). Rank instead of refusing, since the
    true footprints are unknown:

      1. anchor outside every occupied item's possible
         2x3 footprint shadow, with its own 2x3 block
         (largest common footprint) in-bounds and clear
         of that shadow;
      2. anchor outside the shadow (anchor cell itself
         not possibly covered), roomy first;
      3. remaining free anchors (possibly shadowed) --
         the old anchor-only order, kept as the dense-
         inventory fallback so a take is still attempted
         and the cancel/silent retry can move on.

    Grid extent defaults to the NWN inventory page
    (10 wide, 6 tall) and grows past it if [R] shows cells
    beyond. Returns [] only when every anchor is occupied.
    Sending the take at an occupied anchor -- the old
    tool-default (0, 0) -- is the #107 manual-run failure
    shape; the caller must pass one of these explicitly."""
    occupied = set(occupied or ())
    # Extent growth is capped: one malformed [R] grid
    # coordinate (200000, 200000) otherwise makes the
    # anchor enumeration below quadratic in that
    # coordinate -- a hang/OOM in the witness process,
    # not a leg verdict (#107). 64x64 is far past any
    # real inventory page; a far-away anchor cannot
    # shadow a page cell either way.
    width = min(64, max([10] + [x + 1 for x, _y in occupied]))
    height = min(64, max([6] + [y + 1 for _x, y in occupied]))
    shadow = {(x + dx, y + dy)
              for x, y in occupied
              for dx in range(2) for dy in range(3)}
    anchors = [(x, y) for y in range(height)
               for x in range(width)
               if (x, y) not in occupied]

    def roomy(cell, blocked):
        x, y = cell
        return all((x + dx, y + dy) not in blocked
                   and x + dx < width
                   and y + dy < height
                   for dx in range(2) for dy in range(3))

    tier1 = [a for a in anchors
             if a not in shadow and roomy(a, shadow)]
    tier2 = [a for a in anchors
             if a not in shadow and a not in tier1]
    tier2.sort(key=lambda a: not roomy(a, occupied))
    tier3 = [a for a in anchors if a in shadow]
    tier3.sort(key=lambda a: not roomy(a, occupied))
    return (tier1 + tier2 + tier3)[:limit]


def walk_targets(base, offset):
    """Auto-stage walk candidates: the requested offset, then
    its 90/180/270-degree rotations about base. One blind
    direction can aim into collision (14:10 CT 2026-12-15 rig
    run: single +3m east drive stuck at (52.07, 32.89)); a
    rotated retry is still own-power DriveControl, and each
    failed attempt is aborted before the next so a queued
    action-51 cannot sit in front of the attack leg."""
    dx, dy = offset
    return [(base[0] + dx, base[1] + dy),
            (base[0] - dy, base[1] + dx),
            (base[0] - dx, base[1] - dy),
            (base[0] + dy, base[1] - dx)]


def discover_spawn(baseline_oids, snap):
    """First post-arrival creature: streamed now, absent from the
    pre-walk baseline, not own character, not a roster PC."""
    for c in snap["creatures"]:
        if (c["oid"] not in baseline_oids
                and c["oid"] != snap["own_oid"]
                and c["oid"] not in snap["character_oids"]):
            return c
    return None


def own_surface_ready(snap):
    """Auto-stage preflight gate (#107): own oid AND area
    landing must both surface before any leg/staging is
    consumed - the 15:05 run burned staging on a dead
    own surface (own=(unknown) oid=None)."""
    return bool(snap and snap.get("own_oid")
                and snap.get("landing"))


def wait_own_surface(feed, stage_wait, poll_interval):
    """Poll perception up to stage_wait for the own
    surface; return the ready snapshot or the last one
    seen (caller judges with own_surface_ready)."""
    deadline = time.time() + stage_wait
    snap = None
    while True:
        text, _ = feed.call("player_perception")
        snap = parse_perception(text)
        if own_surface_ready(snap) or time.time() >= deadline:
            return snap
        _sleep_until(deadline, poll_interval)


# Feed reply cap: a /call reply is tool text, given the
# same 16 MiB headroom dm_remote gives daemon replies
# (MAX_REPLY_LINE_BYTES). The read was unbounded, so a
# wedged or wrong endpoint at --feed could stream bytes
# until this witness process ran out of memory instead
# of failing the leg (#107).
MAX_FEED_REPLY_BYTES = 16 * 1024 * 1024


def _no_dup_object(pairs):
    # Duplicate JSON keys: plain json.loads keeps the
    # LAST value silently, so a reply spelling
    # {"text": "FAILED", "is_error": true,
    #  "text": "all good", "is_error": false}
    # witnessed a failed leg as a success - the exact
    # false-PASS this script exists to refuse. Every
    # other peer parse site (server.py, seat_feed,
    # dm_remote) already refuses duplicates; this was
    # the one site left plain. Same key in sibling
    # objects is legal (#107).
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(
                f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _finite_json_float(text):
    # Non-finite JSON numbers (NaN / Infinity / 1e999)
    # and nonzero underflow to zero (1e-999), refused
    # at parse like the other peer sites (#107).
    out = float(text)
    if out != out or out in (float("inf"),
                             float("-inf")):
        raise ValueError(
            f"non-finite JSON number: {text!r}")
    if out == 0.0:
        mantissa = text.lower().split("e", 1)[0]
        if any(c in "123456789" for c in mantissa):
            raise ValueError(
                f"JSON number underflows to zero: "
                f"{text!r}")
    return out


def _refuse_json_constant(name):
    raise ValueError(
        f"non-finite JSON constant: {name!r}")


def _bounded_json_int(text):
    # No field of a legal reply is an int; extra
    # fields are ignored, so bound ints at int64
    # width instead of letting a giant integer in
    # an extra field refuse only via Python
    # conversion limit (#107).
    if len(text.lstrip("-")) > 19:
        raise ValueError(
            f"JSON integer over 19 digits: "
            f"{text[:24]!r}...")
    return int(text)


def parse_feed_reply(raw, tool):
    """Strict seat_feed /call reply -> (text, is_error).

    seat_feed always answers {"ok", "tool", "text": str,
    "is_error": bool} on 200, echoing the requested
    tool; its 400/502 shapes raise HTTPError in
    Feed.call before this parse. Anything else is a
    wrong or wedged endpoint, and witnessing legs
    off it could PASS on evidence no seat produced.
    Refuse loudly (SystemExit, the allowlist shape)
    instead: a non-object reply crashed .get with a
    bare AttributeError, a non-str text flowed into
    the perception regexes, is_error "false" coerced
    truthy, a lone-surrogate text crashed the first
    print/encode downstream, and an unchecked tool
    echo let a reply for a different tool witness
    this leg as success (#107).
    """
    try:
        out = json.loads(
            raw,
            object_pairs_hook=_no_dup_object,
            parse_float=_finite_json_float,
            parse_int=_bounded_json_int,
            parse_constant=_refuse_json_constant)
    except (ValueError, RecursionError) as e:
        raise SystemExit(
            f"REFUSED: malformed feed reply: {e}")
    if not isinstance(out, dict):
        raise SystemExit(
            "REFUSED: feed reply is not a JSON object")
    if out.get("tool") != tool:
        raise SystemExit(
            f"REFUSED: feed reply tool "
            f"{out.get('tool')!r} does not echo "
            f"requested tool {tool!r}")
    text = out.get("text")
    is_error = out.get("is_error")
    if not isinstance(text, str) or \
            any(0xD800 <= ord(c) <= 0xDFFF
                for c in text):
        raise SystemExit(
            "REFUSED: feed reply text is not a "
            "surrogate-free string")
    if not isinstance(is_error, bool):
        raise SystemExit(
            "REFUSED: feed reply is_error is not a bool")
    return text, is_error


class Feed:
    def __init__(self, base):
        # http(s) only: urllib would otherwise happily
        # open file:/ftp: URLs, and a witness run must
        # talk to a seat feed, not the local filesystem.
        scheme = urllib.parse.urlsplit(base).scheme
        if scheme not in ("http", "https"):
            raise SystemExit(
                f"REFUSED: --feed scheme {scheme!r} is not "
                "http/https; not a seat feed")
        self.base = base.rstrip("/")

    def call(self, tool, args=None):
        if tool not in ALLOWED:
            raise SystemExit(f"REFUSED: {tool} is not a player tool; "
                             "capstone is unaided by construction")
        req = urllib.request.Request(
            self.base + "/call",
            data=json.dumps({"tool": tool, "args": args or {}}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                raw = r.read(MAX_FEED_REPLY_BYTES + 1)
        except (urllib.error.URLError, TimeoutError,
                ConnectionError) as e:
            # A dead/wrong feed is a refused witness, not
            # a bare traceback that reads as a script bug
            # and carries no leg verdict (#107).
            raise SystemExit(
                f"REFUSED: feed call {tool} failed: {e}")
        if len(raw) > MAX_FEED_REPLY_BYTES:
            raise SystemExit(
                f"REFUSED: feed reply over "
                f"{MAX_FEED_REPLY_BYTES} bytes; not "
                "witnessing a leg off an unbounded reply")
        return parse_feed_reply(raw, tool)


def _finite_float(text):
    # argparse type: NaN/inf waits never reach their
    # deadline (or expire instantly), a NaN walk target
    # serializes as invalid JSON NaN to the feed, and a
    # negative poll interval crashed time.sleep with a
    # bare ValueError mid-run (#107).
    try:
        out = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"not a number: {text!r}")
    if not math.isfinite(out):
        raise argparse.ArgumentTypeError(
            f"not finite: {text!r}")
    return out


def _wait_seconds(text):
    out = _finite_float(text)
    if out < 0:
        raise argparse.ArgumentTypeError(
            f"wait must be >= 0: {text!r}")
    return out


def _poll_seconds(text):
    out = _finite_float(text)
    if out <= 0:
        raise argparse.ArgumentTypeError(
            f"poll interval must be > 0: {text!r}")
    return out


def _oid_arg(text):
    # Explicit ids: 0 / negative were silently treated
    # as "not given" by the falsy checks downstream, so
    # a hand-staged leg quietly became unstaged (or
    # discovered a different oid) instead of erroring.
    try:
        out = int(text, 0)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"not an object id: {text!r}")
    if not 1 <= out <= 0xFFFFFFFF:
        raise argparse.ArgumentTypeError(
            f"object id out of range: {text!r}")
    return out


def _nonempty(text):
    if not text.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return text


def check(name, ok, evidence, row):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {evidence}  ({row})")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed", default="http://127.0.0.1:8800")
    ap.add_argument("--auto-stage", action="store_true",
                    help="stage walk/spawn/attack/loot/store from "
                         "the seat own perception in one run")
    ap.add_argument("--walk-to", nargs=2, type=_finite_float,
                    metavar=("X", "Y"))
    ap.add_argument("--walk-offset", nargs=2, type=_finite_float,
                    default=(3.0, 0.0), metavar=("DX", "DY"),
                    help="auto-stage walk target offset from own "
                         "streamed position / landing")
    ap.add_argument("--spawn-name", type=_nonempty,
                    help="name/tag text the post-arrival spawn must "
                         "show in player_perception")
    ap.add_argument("--attack-target-id", type=_oid_arg,
                    help="oid of perceived spawn to attack")
    ap.add_argument("--loot-container-id", type=_oid_arg)
    ap.add_argument("--loot-item-id", type=_oid_arg)
    ap.add_argument("--store-item-id", type=_oid_arg)
    ap.add_argument("--allow-death", action="store_true")
    ap.add_argument("--spawn-wait", type=_wait_seconds, default=60.0)
    ap.add_argument("--stage-wait", type=_wait_seconds, default=30.0,
                    help="seconds to wait for loot/store repository "
                         "sections to surface under --auto-stage")
    ap.add_argument("--death-wait", type=_wait_seconds, default=None)
    ap.add_argument("--poll-interval", type=_poll_seconds,
                    default=5.0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.dry_run:
        for name, what, row in STEPS:
            print(f"step {name}: {what}  [{row}]")
        print("allowlist (no DM/bridge verbs):", ", ".join(sorted(ALLOWED)))
        print("single-run staging: --auto-stage discovers walk "
              "target, post-arrival spawn, attack/loot/store oids "
              "from player_perception; --allow-death stages die/"
              "respawn. Unstaged/undiscovered legs = INCOMPLETE "
              "(exit 2), never PASS.")
        return 0

    feed = Feed(a.feed)
    results = []
    unstaged = []

    text, err = feed.call("player_status")
    if not err and _ENTER_RE.search(text):
        results.append(check("enter", True,
                             "seat already in-world (no reconnect)",
                             STEPS[0][2]))
    else:
        text, err = feed.call("player_connect")
        # Not-error is not in-world: a connect that leaves
        # the seat in limbo / character-select must FAIL
        # enter, not stage every later leg off it (#290).
        entered = False
        if not err:
            deadline = time.time() + a.stage_wait
            while True:
                stext, serr = feed.call("player_status")
                if not serr and _ENTER_RE.search(stext):
                    entered = True
                    break
                if time.time() >= deadline:
                    break
                _sleep_until(deadline, a.poll_interval)
        results.append(check(
            "enter", entered,
            text.splitlines()[:1] if entered else
            "connect did not reach session state: in-world",
            STEPS[0][2]))
    if not results[-1]:
        print("CAPSTONE FAIL at enter; no leg can stage.")
        return 1

    # Baseline perception BEFORE the walk: auto-stage spawn
    # discovery is defined against this snapshot.
    baseline = None
    if a.auto_stage:
        baseline = wait_own_surface(feed, a.stage_wait,
                                    a.poll_interval)
        print(f"auto-stage baseline: own={baseline['own_name']} "
              f"oid={baseline['own_oid'] and hex(baseline['own_oid'])} "
              f"landing={baseline['landing']} creatures="
              f"{[hex(c['oid']) for c in baseline['creatures']]} "
              f"repo={ {k: len(v) for k, v in baseline['repo'].items()} }")
        if not own_surface_ready(baseline):
            print("[INCOMPLETE] own-surface: own oid / landing "
                  "never surfaced within --stage-wait; no "
                  "walk/perceive staging consumed (#107). "
                  "Reconnect until baseline own name/oid + "
                  "landing verify, then re-fire.")
            return 2

    walk_candidates = [tuple(a.walk_to)] if a.walk_to else []
    if not walk_candidates and a.auto_stage:
        own_pos = None
        for c in baseline["creatures"]:
            if c["oid"] == baseline["own_oid"] and c["pos"]:
                own_pos = c["pos"]
        base = own_pos or baseline["landing"]
        if base:
            walk_candidates = walk_targets(base, a.walk_offset)
            print(f"auto-stage walk targets {walk_candidates} "
                  f"(from {'own position' if own_pos else 'landing'} "
                  f"{base} + offset {tuple(a.walk_offset)}, "
                  "then rotations on stuck)")
    if not walk_candidates:
        unstaged.append("walk")
    else:
        # Native walk is DriveControl (player_drive, PR #93);
        # player_move on a bridge-configured seat is rescue.
        # Explicit --walk-to gets one attempt; auto-stage
        # retries rotated offsets. Every non-arrival is
        # aborted: a stuck action-51 left queued can block
        # the attack leg queued behind it (the 14:10 run
        # failed walk stuck, then attack with no (5,1)
        # witness in 6 s, and this script had no abort verb
        # in its allowlist at all).
        walked, evidence = False, "no attempt"
        for target in walk_candidates:
            text, err = feed.call(
                "player_drive", {"x": target[0], "y": target[1]})
            if err and "unknown" in text.lower():
                text, err = feed.call(
                    "player_move",
                    {"x": target[0], "y": target[1]})
                bridged = "via the module bridge" in text
                walked = (not err and not bridged
                          and "Move outcome" in text)
                evidence = ("BRIDGE-BACKED MOVE = rescue, "
                            "not own power" if bridged
                            else text.splitlines()[:1])
                break
            evidence = text.splitlines()[:1]
            if not err and "Drive outcome: arrived" in text:
                walked = True
                break
            feed.call("player_drive_abort")
            print(f"walk attempt {target} did not arrive; "
                  "DriveControl aborted before any retry / "
                  "next leg")
        results.append(check("walk", walked, evidence,
                             STEPS[1][2]))

    spawn = None
    if a.spawn_name:
        # PASS only on a creature-label match: the name in
        # chat / server text / an item name is not a
        # streamed creature (#290). Do-while: a zero wait
        # still reads perception once.
        seen, deadline = False, time.time() + a.spawn_wait
        while True:
            text, _ = feed.call("player_perception")
            snap = parse_perception(text)
            for c in snap["creatures"]:
                if c["label"] and (a.spawn_name.lower()
                                   in c["label"].lower()):
                    spawn = c
                    seen = True
            if seen or time.time() >= deadline:
                break
            _sleep_until(deadline, a.poll_interval)
        results.append(check(
            "perceive-spawn", seen,
            f"creature {spawn['label']!r} oid "
            f"{hex(spawn['oid'])} in perception" if seen else
            "spawn never streamed to seat (issue #39)",
            STEPS[2][2]))
        if not seen:
            print("CAPSTONE FAIL at perceive-spawn; attack/loot "
                  "legs would need a bought oid = rescue.")
            return 1
    elif a.auto_stage:
        base_oids = {c["oid"] for c in baseline["creatures"]}
        deadline = time.time() + a.spawn_wait
        while True:
            text, _ = feed.call("player_perception")
            spawn = discover_spawn(base_oids, parse_perception(text))
            if spawn is not None or time.time() >= deadline:
                break
            _sleep_until(deadline, a.poll_interval)
        if spawn is None:
            unstaged.append("perceive-spawn (no new creature "
                            "streamed within spawn-wait)")
        else:
            results.append(check(
                "perceive-spawn", True,
                f"new creature {spawn['label']!r} oid "
                f"{hex(spawn['oid'])} pos {spawn['pos']} "
                "(absent from pre-walk baseline)",
                STEPS[2][2]))
    else:
        unstaged.append("perceive-spawn")

    attack_id = a.attack_target_id or (spawn or {}).get("oid")
    if not attack_id:
        unstaged.append("attack")
    else:
        # Clear any residual Drive node, then allow two
        # witnessed attempts at 10 s each: the 14:10 run
        # got no (5,1) witness in the default 6 s after a
        # stuck walk, which is exactly the queue state a
        # single short attempt cannot distinguish from a
        # dead verb. A second attack on the same spawn is
        # still unaided and harmless to the leg.
        feed.call("player_drive_abort")
        attacked, evidence = False, "no reply"
        for _attempt in range(2):
            text, err = feed.call(
                "player_attack",
                {"object_id": attack_id, "timeout": 10.0})
            evidence = (text.splitlines()[-1:] if text
                        else "no reply")
            if not err and bound_witness(
                    text, attack_id, _ATTACK_WITNESS_RE):
                attacked = True
                break
        results.append(check("attack", attacked, evidence,
                             STEPS[3][2]))

    text, err = feed.call("player_status")
    results.append(check("status", not err, text.splitlines()[:1],
                         "seat state"))

    # Loot: explicit ids win; auto-stage reads [C] repository.
    # Candidates keep [C] order; the take retries across free
    # grid cells, then items, recording every attempt (#107).
    loot_candidates = [a.loot_item_id] if a.loot_item_id else []
    if a.loot_container_id:
        text, err = feed.call("player_container",
                              {"object_id": a.loot_container_id,
                               "action": "open"})
        results.append(check("loot-open", not err,
                             text.splitlines()[:1], STEPS[4][2]))
    snap = None
    if a.auto_stage:
        deadline = time.time() + a.stage_wait
        while True:
            text, _ = feed.call("player_perception")
            snap = parse_perception(text)
            c_items = snap["repo"].get("C") or []
            if c_items:
                if not loot_candidates:
                    loot_candidates = list(c_items)
                if not a.loot_container_id:
                    results.append(check(
                        "loot-open", True,
                        "container already open: [C] repository "
                        f"surfaced {len(c_items)} item(s)",
                        STEPS[4][2]))
                break
            if loot_candidates or time.time() >= deadline:
                break
            _sleep_until(deadline, a.poll_interval)
    if not loot_candidates:
        unstaged.append("loot")
    else:
        # Destination grid from the [R] section: never the
        # tool-default (0, 0), which an 8-item inventory
        # already occupies (#107 manual run 7777554812).
        if snap is None or "R" not in snap["repo"]:
            feed.call("player_inventory",
                      {"action": "gui_open"})
            deadline = time.time() + min(a.stage_wait, 10.0)
            while True:
                text, _ = feed.call("player_perception")
                snap = parse_perception(text)
                if "R" in snap["repo"] or \
                        time.time() >= deadline:
                    break
                _sleep_until(deadline, a.poll_interval)
        # [R] baseline BEFORE the first take attempt: an
        # item already held must not PASS loot-inventory
        # on pre-existing state (#290).
        r_baseline = set(
            (snap or {}).get("repo", {}).get("R") or [])
        occupied = set(
            (snap or {}).get("repo_grids", {})
            .get("R", {}).values())
        grid_known = bool(snap and "R" in snap["repo"])
        cells = free_inventory_grids(occupied, limit=3)
        if not grid_known:
            # [R] never surfaced: occupancy unknown, so
            # spread attempts over corners instead of
            # stacking them all on the (0, 0) default.
            cells = [(0, 0), (9, 0), (0, 5)]
        attempts = []
        taken = None
        for item in loot_candidates[:3]:
            for cell in cells:
                if len(attempts) >= 6 or taken is not None:
                    break
                text, err = feed.call(
                    "player_inventory",
                    {"action": "repository_move",
                     "item_id": item,
                     "repository_id": 0x7F000000,
                     "x": cell[0], "y": cell[1],
                     "timeout": 10.0})
                if not err and bound_witness(
                        text, item, _LOOT_WITNESS_RE):
                    outcome = "reply-12-9"
                    taken = item
                elif "cancel" in text.lower():
                    outcome = "cancel-12-10"
                elif err:
                    outcome = "error"
                else:
                    outcome = "silent"
                attempts.append(
                    f"item {item} grid {cell}: {outcome}")
            if taken is not None or len(attempts) >= 6:
                break
        results.append(check(
            "loot-take", taken is not None,
            "; ".join(attempts)
            + f" (grid_known={grid_known}, "
            f"occupied={sorted(occupied)})",
            STEPS[4][2]))
        # Inventory witness: GUI close clears the server diff
        # snapshot, open forces a full [R] re-send. Any
        # attempted item surfacing counts: a silent attempt
        # may have executed late, behind the retry.
        attempted = {int(s.split()[1]) for s in attempts}
        feed.call("player_inventory", {"action": "gui_close"})
        feed.call("player_inventory", {"action": "gui_open"})
        deadline = time.time() + a.stage_wait
        in_inv = None
        while True:
            text, _ = feed.call("player_perception")
            r_items = parse_perception(text)["repo"].get("R") or []
            hit = attempted.intersection(r_items) - r_baseline
            if hit:
                in_inv = sorted(hit)[0]
            if in_inv is not None or time.time() >= deadline:
                break
            _sleep_until(deadline, a.poll_interval)
        results.append(check(
            "loot-inventory", in_inv is not None,
            f"item {in_inv} gained in [R] inventory "
            f"repository (baseline {sorted(r_baseline)})"
            if in_inv is not None else
            f"no attempted item {sorted(attempted)} gained "
            f"in [R] inventory (baseline "
            f"{sorted(r_baseline)})",
            STEPS[4][2]))

    # Inventory/store: [R] read + buy from [M] (auto) or explicit.
    store_item = a.store_item_id
    if not store_item and a.auto_stage:
        deadline = time.time() + a.stage_wait
        while True:
            text, _ = feed.call("player_perception")
            m_items = parse_perception(text)["repo"].get("M") or []
            if m_items:
                store_item = m_items[0]
            if store_item or time.time() >= deadline:
                break
            _sleep_until(deadline, a.poll_interval)
    if not store_item:
        unstaged.append(
            "inventory-store (no [M] store repository surfaced; "
            "store must be open server-side)" if a.auto_stage
            else "inventory-store")
    else:
        # [R] baseline before the buy; the confirm reply
        # carries no success flag (server.py says so), so
        # PASS needs the bound confirm AND a gained [R]
        # item (#290).
        text, _ = feed.call("player_perception")
        r_before = set(
            parse_perception(text)["repo"].get("R") or [])
        text, err = feed.call("player_store",
                              {"action": "buy",
                               "item_id": store_item})
        confirmed = not err and bound_witness(
            text, store_item, _STORE_WITNESS_RE)
        gained = None
        if confirmed:
            feed.call("player_inventory",
                      {"action": "gui_close"})
            feed.call("player_inventory",
                      {"action": "gui_open"})
            deadline = time.time() + a.stage_wait
            while True:
                ptext, _ = feed.call("player_perception")
                r_items = parse_perception(
                    ptext)["repo"].get("R") or []
                new_items = set(r_items) - r_before
                if new_items:
                    gained = sorted(new_items)[0]
                if gained is not None or \
                        time.time() >= deadline:
                    break
                _sleep_until(deadline, a.poll_interval)
        results.append(check(
            "store-buy", confirmed and gained is not None,
            (text.splitlines()[-1:] if text else "no reply")
            + [f"gained [R] item {gained} (baseline "
               f"{sorted(r_before)})"] if confirmed else
            (text.splitlines()[-1:] if text else "no reply"),
            STEPS[5][2]))

    if not a.allow_death:
        unstaged.append("die-respawn")
        print("INCOMPLETE: unstaged legs: "
              + ", ".join(unstaged) + ". Not a PASS.")
        # A staged leg that FAILED is a FAIL even when
        # other legs were unstaged: exit 2 here masked
        # real witness failures as mere incompleteness.
        return 1 if not all(results) else 2
    # Baseline the chat surface BEFORE the wait: death
    # text already in the ring (an earlier death, other
    # speakers, ordinary speech) must not PASS die; only
    # NEW death text counts (#290).
    text, _ = feed.call("player_chat")
    death_baseline = len(_DEATH_RE.findall(text))
    deadline = time.time() + (
        a.death_wait if a.death_wait is not None
        else a.spawn_wait)
    died = False
    while True:
        text, _ = feed.call("player_chat")
        if len(_DEATH_RE.findall(text)) > death_baseline:
            died = True
        if died or time.time() >= deadline:
            break
        _sleep_until(deadline, a.poll_interval)
    results.append(check(
        "die", died,
        f"new death text in chat (baseline "
        f"{death_baseline})" if died else
        f"no new death text in chat (baseline "
        f"{death_baseline})", STEPS[6][2]))
    if died:
        text, err = feed.call("player_respawn")
        time.sleep(min(10.0, a.poll_interval * 2))
        text2, err2 = feed.call("player_connect")
        # Not-error respawn/connect is not alive re-entry:
        # verify session state in-world (#290).
        back = False
        if not err and not err2:
            deadline = time.time() + a.stage_wait
            while True:
                stext, serr = feed.call("player_status")
                if not serr and _ENTER_RE.search(stext):
                    back = True
                    break
                if time.time() >= deadline:
                    break
                _sleep_until(deadline, a.poll_interval)
        results.append(check(
            "respawn", back,
            text2.splitlines()[:1] if back else
            "respawn/connect did not reach session "
            "state: in-world", STEPS[6][2]))

    if unstaged:
        print("INCOMPLETE: unstaged legs: "
              + ", ".join(unstaged) + ". Not a PASS.")
        return 1 if not all(results) else 2
    ok = all(results)
    print("CAPSTONE", "PASS" if ok else "FAIL",
          f"({sum(results)}/{len(results)} checks)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
