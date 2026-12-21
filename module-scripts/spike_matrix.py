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
  python3 spike_matrix.py attest <spike-db> --manual-leg LEG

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
import contextlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone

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


# Manual legs printed at queue time. Check cannot PASS until each is
# attested via `attest` mode (#369 class 6): the green verdict must
# not overclaim legs no row verdict covers.
MANUAL_LEGS = ("row3_expiry", "duplicated_give", "nth2",
               "stale_unfreeze", "stuck_give")

_PLACEHOLDER_LOCATION = "area1:10:10:0"
_STATE_KEYS = {"ids", "row14", "location", "door_tag", "resref",
               "item_resref", "manual_legs", "queued_at", "partial",
               "error"}


def _valid_location(location):
    if not isinstance(location, str):
        return False
    parts = location.split(":")
    if len(parts) != 4 or not parts[0] \
            or any(c.isspace() for c in parts[0]):
        return False
    try:
        coords = [float(p) for p in parts[1:]]
    except ValueError:
        return False
    return all(c == c and abs(c) != float("inf") for c in coords)


def _valid_token(value):
    return isinstance(value, str) and bool(value) \
        and value == value.strip() \
        and not any(c.isspace() for c in value)


def validate_queue_args(args):
    """Return a refusal string, or None. Runs before any enqueue
    and before the DB is opened (#369 class 2)."""
    if not _valid_location(getattr(args, "location", None)):
        return ("--location is required as AREA_TAG:x:y:z with "
                "numeric coords")
    if args.location == _PLACEHOLDER_LOCATION:
        return ("--location area1:10:10:0 is the placeholder "
                "default, not a real spike area")
    for flag, value in (("--door-tag", getattr(args, "door_tag", None)),
                        ("--resref", getattr(args, "resref", None)),
                        ("--item-resref",
                         getattr(args, "item_resref", None))):
        if not _valid_token(value):
            return f"{flag} is required and must be one token"
    return None


def write_state_atomic(db, state):
    """Temp file in the same directory + rename, so a crash cannot
    truncate the previous state (#369 class 1)."""
    path = state_path(db)
    fd, tmp = tempfile.mkstemp(
        dir=os.path.dirname(os.path.abspath(path)),
        prefix=".spike-ids-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_state(db):
    """Return (state, error). Schema-validated (#369 class 3):
    wrong-shape state is a named refusal, never a traceback, and
    duplicate ids cannot count one row as several."""
    try:
        with open(state_path(db)) as f:
            state = json.load(f)
    except (OSError, ValueError):
        return None, (f"no queued-ids state at {state_path(db)}"
                      " - run queue first")
    if not isinstance(state, dict):
        return None, "state file is not a JSON object - re-queue"
    unknown = set(state) - _STATE_KEYS
    if unknown:
        return None, (f"state file has unknown keys "
                      f"{sorted(unknown)} - re-queue")
    partial = state.get("partial", False)
    if not isinstance(partial, bool):
        return None, "state partial flag is not a bool - re-queue"
    ids = state.get("ids")
    # A partial queue that failed on the first enqueue lands zero
    # ids; that state must stay readable so check can report the
    # partial verdict instead of a schema refusal (#464).
    if not isinstance(ids, list) or (not ids and not partial) or any(
            isinstance(i, bool) or not isinstance(i, int) or i <= 0
            for i in ids):
        return None, "state ids must be positive ints - re-queue"
    if len(set(ids)) != len(ids):
        return None, "state ids contain duplicates - re-queue"
    row14 = state.get("row14")
    if row14 is None and not partial:
        return None, "state row14 is missing - re-queue"
    if row14 is not None and (isinstance(row14, bool)
                              or not isinstance(row14, int)
                              or row14 <= 0 or row14 in ids):
        return None, ("state row14 must be a positive int distinct "
                      "from ids - re-queue")
    if not _valid_location(state.get("location")):
        return None, "state location is malformed - re-queue"
    if not _valid_token(state.get("door_tag")):
        return None, "state door_tag is malformed - re-queue"
    # Recorded queue-time values are authoritative; --location /
    # --door-tag / --resref passed to check are ignored. State files
    # from before resref was recorded fall back to the old default.
    if not _valid_token(state.get("resref", "nw_goblin")):
        return None, "state resref is malformed - re-queue"
    if not _valid_token(state.get("item_resref",
                                  "nw_it_mpotion001")):
        return None, "state item_resref is malformed - re-queue"
    legs = state.get("manual_legs")
    if legs is not None:
        if not isinstance(legs, dict) \
                or set(legs) != set(MANUAL_LEGS) \
                or any(v not in ("attested", "not-run")
                       for v in legs.values()):
            return None, "state manual_legs is malformed - re-queue"
    if "queued_at" in state and not isinstance(state["queued_at"],
                                                str):
        return None, "state queued_at is malformed - re-queue"
    return state, None


@contextlib.contextmanager
def _queue_lock(db):
    """Exclusive non-blocking flock around queue/attest so two
    operators cannot interleave matrices (#369 class 7). Yields
    False when another holder has it."""
    try:
        import fcntl
    except ImportError:
        yield True
        return
    fd = os.open(state_path(db) + ".lock",
                 os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def _inflight_count(q, db):
    if hasattr(q, "pending_count"):
        return q.pending_count()
    conn = getattr(q, "_conn", None)
    if conn is not None:
        return conn.execute(
            "SELECT COUNT(*) FROM bridge_action_queue "
            "WHERE status IN ('pending', 'processing')"
        ).fetchone()[0]
    return 0


def _existing_state_blocks(db, q):
    """True when a prior state file names rows that have not all
    reached a terminal status (#369 class 7)."""
    if not os.path.exists(state_path(db)):
        return False
    state, err = load_state(db)
    if err is not None or state.get("partial"):
        return True
    for row_id in state["ids"] + [state["row14"]]:
        try:
            row = q.row(row_id)
        except Exception:
            return True
        if row is None or row.get("status") in ("pending",
                                                "processing"):
            return True
    return False


def cmd_queue(args, queue_factory=BridgeQueue):
    refusal = validate_queue_args(args)
    if refusal is not None:
        print(f"queue: refusing - {refusal}")
        return 2
    with _queue_lock(args.db) as locked:
        if not locked:
            print("queue: refusing - another queue/attest holds "
                  "the lock")
            return 2
        return _cmd_queue_locked(args, queue_factory)


def _cmd_queue_locked(args, queue_factory):
    q = queue_factory(args.db)
    try:
        if not getattr(args, "force", False):
            inflight = _inflight_count(q, args.db)
            if inflight:
                print(f"queue: refusing - {inflight} in-flight "
                      "(pending/processing) row(s) already in "
                      "this DB; let the matrix drain or pass "
                      "--force")
                return 2
            if _existing_state_blocks(args.db, q):
                print("queue: refusing - existing state file "
                      "names rows not yet terminal; check first "
                      "or pass --force")
                return 2
        rows = build_rows(args.location, args.door_tag, args.resref,
                          args.item_resref)
        state = {"ids": [], "row14": None,
                 "location": args.location,
                 "door_tag": args.door_tag,
                 "resref": args.resref,
                 "item_resref": args.item_resref,
                 "manual_legs": {leg: "not-run"
                                 for leg in MANUAL_LEGS},
                 "queued_at": datetime.now(timezone.utc).strftime(
                     "%Y-%m-%d %H:%M:%S"),
                 "partial": True}
        # Intent + landed ids are on disk (atomically) before the
        # first enqueue and after each one, so a crash mid-matrix
        # leaves an exact record instead of orphan live rows.
        write_state_atomic(args.db, state)
        print("queued spike matrix rows:")
        try:
            for label, kwargs, status, part in rows:
                row_id = q.enqueue(**kwargs)
                state["ids"].append(row_id)
                write_state_atomic(args.db, state)
                print(f"  #{row_id:<4} {label:<34} "
                      f"expect {status}: {part}")
            row14 = q.enqueue("spawn", target_tag="spike_goblin2",
                              location=args.location,
                              param=args.resref)
            state["row14"] = row14
            print(f"  #{row14:<4} {'14 crash recovery (manual)':<34} "
                  "see below")
        except Exception as e:
            state["error"] = f"{type(e).__name__}: {e}"
            try:
                write_state_atomic(args.db, state)
            except OSError as we:
                print(f"queue: PARTIAL - state write also failed: "
                      f"{we}; landed ids {state['ids']} "
                      f"row14 {state['row14']}")
                return 1
            print(f"queue: PARTIAL - {state['error']}; landed ids "
                  f"{state['ids']} row14 {state['row14']} recorded "
                  f"in {state_path(args.db)}; do not re-queue "
                  "blind, the landed rows are live")
            return 1
        state["partial"] = False
        write_state_atomic(args.db, state)
    finally:
        q.close()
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
  attest each manual leg as it is witnessed, e.g.:
    python3 spike_matrix.py attest <spike-db> \\
        --manual-leg row3_expiry --manual-leg duplicated_give
  then: python3 spike_matrix.py check <spike-db>""")
    return 0


def cmd_attest(args):
    legs = getattr(args, "manual_leg", None) or []
    if not legs or any(leg not in MANUAL_LEGS for leg in legs):
        print("attest: refusing - pass --manual-leg one of "
              + ", ".join(MANUAL_LEGS))
        return 2
    with _queue_lock(args.db) as locked:
        if not locked:
            print("attest: refusing - another queue/attest holds "
                  "the lock")
            return 2
        state, err = load_state(args.db)
        if err is not None:
            print(f"attest: {err}")
            return 2
        manual = state.get("manual_legs") or {
            leg: "not-run" for leg in MANUAL_LEGS}
        for leg in legs:
            manual[leg] = "attested"
        state["manual_legs"] = manual
        write_state_atomic(args.db, state)
    print("attested: " + ", ".join(legs))
    return 0


def _result_matches(part, result):
    """Anchored fragment match (#369 class 4): frozen=1 must not
    match frozen=10, nth=0 must not match nth=05. A fragment ending
    in a non-word char (the RGX_GIVE_ tag prefix) may run into its
    suffix."""
    if not result:
        return False
    start = 0
    while True:
        idx = result.find(part, start)
        if idx < 0:
            return False
        before = result[idx - 1] if idx > 0 else ""
        after_idx = idx + len(part)
        after = result[after_idx] if after_idx < len(result) else ""
        before_ok = not (part[0].isalnum() or part[0] == "_") \
            or not (before.isalnum() or before == "_")
        after_ok = not (part[-1].isalnum()) \
            or not (after.isalnum() or after == "_")
        if before_ok and after_ok:
            return True
        start = idx + 1


def _identity_mismatch(row, kwargs):
    expected = {"action": kwargs.get("action"),
                "actor_tag": kwargs.get("actor_tag", ""),
                "target_tag": kwargs.get("target_tag"),
                "location": kwargs.get("location"),
                "message": kwargs.get("message"),
                "param": kwargs.get("param")}
    return [k for k, v in expected.items() if row.get(k) != v]


def cmd_check(args, queue_factory=BridgeQueue):
    state, err = load_state(args.db)
    if err is not None:
        print(f"check: {err}")
        return 2
    ids = state["ids"]
    row14_id = state["row14"]
    rows = build_rows(state["location"], state["door_tag"],
                      state.get("resref", "nw_goblin"),
                      state.get("item_resref", "nw_it_mpotion001"))
    if state.get("partial"):
        print(f"check: partial queue recorded ({len(ids)} of "
              f"{len(rows)} rows landed, row14={row14_id}, "
              f"error={state.get('error')}) - INCOMPLETE")
        return 2
    if len(ids) != len(rows):
        print("check: state file id count does not match the matrix"
              " - re-queue")
        return 2
    print(f"check: queued_at={state.get('queued_at')} "
          f"location={state['location']}")
    q = queue_factory(args.db)
    failures = 0
    incomplete = 0
    try:
        checks = [(label, kwargs, status, part, row_id)
                  for (label, kwargs, status, part), row_id
                  in zip(rows, ids)]
        checks.append((
            "14 crash recovery",
            dict(action="spawn", target_tag="spike_goblin2",
                 location=state["location"],
                 param=state.get("resref", "nw_goblin")),
            "done", "spike_goblin2", row14_id))
        for label, kwargs, status, part, row_id in checks:
            try:
                row = q.row(row_id)
            except Exception as e:
                row = None
                print(f"  #{row_id:<4} {label:<34} FAIL "
                      f"(row read failed: {e})")
                failures += 1
                continue
            if row is None:
                print(f"  #{row_id:<4} {label:<34} FAIL "
                      "(missing row)")
                failures += 1
                continue
            timing = (f"created_at={row.get('created_at')} "
                      f"sent_at={row.get('sent_at')}")
            if row.get("status") in ("pending", "processing"):
                print(f"  #{row_id:<4} {label:<34} INCOMPLETE "
                      f"({row['status']}: not yet drained; "
                      f"{timing})")
                incomplete += 1
                continue
            mismatch = _identity_mismatch(row, kwargs)
            if mismatch:
                print(f"  #{row_id:<4} {label:<34} FAIL "
                      f"(identity mismatch on {mismatch}: "
                      f"{row.get('status')}: {row.get('result')}; "
                      f"{timing})")
                failures += 1
                continue
            ok = (row.get("status") == status
                  and _result_matches(part, row.get("result") or ""))
            print(f"  #{row_id:<4} {label:<34} "
                  f"{'PASS' if ok else 'FAIL'} "
                  f"({row.get('status')}: {row.get('result')}; "
                  f"{timing})")
            failures += 0 if ok else 1
    finally:
        q.close()
    legs = state.get("manual_legs") or {}
    unattested = [leg for leg in MANUAL_LEGS
                  if legs.get(leg) != "attested"]
    if unattested:
        print("manual legs not attested: " + ", ".join(unattested)
              + " - witness and attest before PASS")
        incomplete += len(unattested)
    if failures:
        print(f"spike matrix: FAIL ({failures} failures, "
              f"{incomplete} incomplete)")
        return 1
    if incomplete:
        print(f"spike matrix: INCOMPLETE ({incomplete} incomplete, "
              "0 failures)")
        return 2
    print("spike matrix: PASS (0 failures)")
    return 0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["queue", "check", "attest"])
    p.add_argument("db")
    p.add_argument("--location", default=None,
                   help="real spike location AREA_TAG:x:y:z - the "
                        "area tag, not its resref (required for "
                        "queue; check uses the recorded value)")
    p.add_argument("--door-tag", default=None,
                   help="tag of a door/placeable in the spike area "
                        "(required for queue; check uses the "
                        "recorded value)")
    p.add_argument("--resref", default=None,
                   help="creature resref for the spawn rows; must "
                        "resolve via CreateObject on the target "
                        "module and be non-hostile faction (on the "
                        "CEP+PRC spike module use commoner003, "
                        "nw_goblin does not resolve) (required for "
                        "queue; check uses the recorded value)")
    p.add_argument("--item-resref", default="nw_it_mpotion001",
                   help="item resref for the give rows; must resolve "
                        "via CreateItemOnObject on the target module "
                        "(queue only; check uses the recorded value)")
    p.add_argument("--force", action="store_true",
                   help="queue even with in-flight rows or a "
                        "non-terminal existing state file")
    p.add_argument("--manual-leg", action="append", default=[],
                   choices=list(MANUAL_LEGS),
                   help="manual leg witnessed (attest mode; repeat)")
    args = p.parse_args()
    if args.mode == "queue":
        return cmd_queue(args)
    if args.mode == "attest":
        return cmd_attest(args)
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
