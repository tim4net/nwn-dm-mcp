#!/usr/bin/env python3
"""spike_matrix harness hardening tests (#369, audit #464).

Run: python3 tests/test_spike_matrix_369.py
Also under -O: same verdict, same check count.
Stub BridgeQueue only - no live DB, no seat.

Hardened per #464: every verdict is an explicit check() that
raises, never a bare assert, so the verdict survives python3 -O
(the negatives leg AST-scans this file for Assert nodes). The
28-row matrix is pinned to an independent golden table below,
never derived from build_rows, so a wrong action/param/status/
result table cannot witness itself. StubQueue derives
pending_count from row statuses, returns copies from row(), and
refuses use after close. Negative controls cover every identity
field, status/result shapes, attest variants, the state-schema
matrix (bool/negative ids, corrupt JSON, manual_legs/queued_at
types), refusal side-effect absence, queue closure on refusal,
and force-reset state. Module identity is bound by realpath and
timing values are parsed and ordered, not substring-matched.
"""
import argparse
import ast
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), ".."))
MODULE_PATH = os.path.join(ROOT, "module-scripts", "spike_matrix.py")
spec = importlib.util.spec_from_file_location("spike_matrix",
                                              MODULE_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

LOC = "RiverthrowVillageSquare:10:10:0"
DOOR = "spike_door_real"
RESREF = "commoner003"
ITEM = "nw_it_mpotion001"

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


# Independent golden table (#464 class 2): label, enqueue kwargs,
# expected status, expected result part, for LOC/DOOR/RESREF/ITEM.
# Written out by hand from the matrix design; build_rows must
# match it exactly, and complete_rows synthesises verdicts from
# this table only.
GOLDEN = [
    ("1 spawn creature",
     dict(action="spawn", target_tag="spike_goblin", location=LOC,
          param=RESREF),
     "done", "spawn commoner003 as spike_goblin"),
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
     dict(action="spawn", target_tag="spike_goblin", location=LOC,
          param=RESREF),
     "done", "(already spawned)"),
    ("6 spawn bad resref",
     dict(action="spawn", location=LOC, param="no_such_thing"),
     "refused", "resref not found: no_such_thing"),
    ("7 freeze a door",
     dict(action="freeze", target_tag=DOOR),
     "refused", "freeze target is not a creature:"),
    ("8a freeze permanent (setup for 8)",
     dict(action="freeze", target_tag="spike_goblin"),
     "done", "frozen indefinite spike_goblin"),
    ("8 freeze bad duration",
     dict(action="freeze", target_tag="spike_goblin", param="abc"),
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
     dict(action="jump", location="RiverthrowVillageSquare:x:y:z"),
     "refused", "bad location: RiverthrowVillageSquare:x:y:z"),
    ("12 jump frozen goblin",
     dict(action="jump", actor_tag="spike_goblin", location=LOC),
     "done", "queued jump spike_goblin to"),
    ("12b inspect arrived frozen",
     dict(action="inspect", target_tag="spike_goblin"),
     "done", "frozen=1"),
    ("13a inhabitant move",
     dict(action="move", location=LOC),
     "done", "done: move"),
    ("13b inhabitant speak",
     dict(action="speak", message="The swamp charges the rest."),
     "done", "done: speak"),
    ("15 give potion x3",
     dict(action="give", target_tag="spike_goblin", message="3",
          param=ITEM),
     "done", "give nw_it_mpotion001 as RGX_GIVE_"),
    ("16 give oversize stack",
     dict(action="give", target_tag="spike_goblin", message="101",
          param=ITEM),
     "refused", "stack too large: 101"),
    ("17 give garbage stack",
     dict(action="give", target_tag="spike_goblin", message="abc",
          param=ITEM),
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
    ("23 give unresolvable recipient",
     dict(action="give", target_tag="spike_no_such_recipient",
          message="1", param=ITEM),
     "refused", "no such recipient: spike_no_such_recipient"),
    ("24 jump garbage location",
     dict(action="jump", actor_tag="spike_goblin",
          location="garbage"),
     "refused", "bad location: garbage"),
]
ROW14_KWARGS = dict(action="spawn", target_tag="spike_goblin2",
                    location=LOC, param=RESREF)
MANUAL_GOLDEN = ("row3_expiry", "duplicated_give", "nth2",
                 "stale_unfreeze", "stuck_give")
ENQUEUE_KEYS = {"action", "actor_tag", "target_tag", "location",
                "message", "param"}


class StubQueue:
    """Faithful-enough queue (#464 class 3): pending_count is
    derived from row statuses, row() returns a copy, use after
    close raises, unknown enqueue kwargs raise, created_at is
    strictly increasing per enqueue."""
    instances = []
    fail_at = None        # 1-based enqueue call that raises

    def __init__(self, db):
        self.db = db
        self.calls = []
        self.rows = {}
        self.closed = False
        self.next_id = 100
        self.clock = datetime(2026, 12, 20, 4, 40, 0)
        StubQueue.instances.append(self)

    def _require_open(self):
        if self.closed:
            raise RuntimeError("queue is closed")

    def enqueue(self, action=None, **kwargs):
        self._require_open()
        if action is not None:
            kwargs["action"] = action
        unknown = set(kwargs) - ENQUEUE_KEYS
        if unknown:
            raise TypeError("unknown enqueue keys %s" % sorted(unknown))
        if not isinstance(kwargs.get("action"), str) \
                or not kwargs["action"]:
            raise TypeError("action must be a non-empty string")
        self.calls.append(dict(kwargs))
        if StubQueue.fail_at == len(self.calls):
            raise RuntimeError("db locked")
        self.next_id += 1
        self.clock += timedelta(seconds=1)
        row = {"id": self.next_id,
               "created_at": self.clock.strftime("%Y-%m-%d %H:%M:%S"),
               "actor_tag": kwargs.get("actor_tag", ""),
               "action": kwargs.get("action"),
               "target_tag": kwargs.get("target_tag"),
               "location": kwargs.get("location"),
               "message": kwargs.get("message"),
               "param": kwargs.get("param"),
               "status": "pending", "result": None, "sent_at": None}
        self.rows[self.next_id] = row
        return self.next_id

    def row(self, row_id):
        self._require_open()
        row = self.rows.get(row_id)
        return dict(row) if row is not None else None

    def pending_count(self):
        self._require_open()
        return sum(1 for r in self.rows.values()
                   if r["status"] in ("pending", "processing"))

    def close(self):
        self.closed = True


@contextlib.contextmanager
def reset_stub():
    """Class state reset in finally (#464 class 4) so a failure
    mid-case cannot arm fail_at for the next case."""
    StubQueue.instances.clear()
    StubQueue.fail_at = None
    try:
        yield
    finally:
        StubQueue.instances.clear()
        StubQueue.fail_at = None


def factory(db):
    return StubQueue(db)


def bound(stub):
    return lambda _db: stub


def qargs(db, **over):
    base = dict(db=db, location=LOC, door_tag=DOOR, resref=RESREF,
                item_resref=ITEM, force=False)
    base.update(over)
    return argparse.Namespace(**base)


def run(fn, *a, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*a, **kw)
    return rc, buf.getvalue()


def fresh_db(tmp):
    return os.path.join(tmp, "spike.sqlite3")


def read_state(db):
    with open(mod.state_path(db), encoding="utf-8") as f:
        return json.load(f)


def write_state(db, state):
    with open(mod.state_path(db), "w", encoding="utf-8") as f:
        json.dump(state, f)


def queue_ok(tmp):
    db = fresh_db(tmp)
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    rc, out = run(mod.cmd_queue, qargs(db), queue_factory=factory)
    after = datetime.now(timezone.utc).replace(tzinfo=None)
    check(rc == 0, (rc, out))
    check(len(StubQueue.instances) == 1, StubQueue.instances)
    stub = StubQueue.instances[0]
    # Enqueued calls are exactly the golden kwargs plus row14.
    check(stub.calls == [kw for _l, kw, _s, _p in GOLDEN]
          + [ROW14_KWARGS], stub.calls)
    # queued_at parses and falls inside the queue window (UTC).
    queued = datetime.strptime(read_state(db)["queued_at"],
                               "%Y-%m-%d %H:%M:%S")
    check(before - timedelta(seconds=2) <= queued
          <= after + timedelta(seconds=2), (before, queued, after))
    return db, stub


def complete_rows(db, stub):
    """Mark every queued row with its golden terminal verdict.
    Derived from GOLDEN only, never from build_rows."""
    state = read_state(db)
    for (_label, _kw, status, part), rid in zip(GOLDEN,
                                                state["ids"]):
        row = stub.rows[rid]
        row["status"] = status
        row["result"] = part + ("7" if part.endswith("_") else " ok")
        row["sent_at"] = "2026-12-20 04:41:00"
    r14 = stub.rows[state["row14"]]
    r14["status"] = "done"
    r14["result"] = "done: spawn spike_goblin2 ok"
    r14["sent_at"] = "2026-12-20 04:42:00"
    return state


def check_with(db, stub):
    stub.closed = False
    return run(mod.cmd_check, argparse.Namespace(db=db),
               queue_factory=bound(stub))


def attest(db, legs):
    return run(mod.cmd_attest,
               argparse.Namespace(db=db, manual_leg=legs))


def main():
    # Class 8: module identity bound by realpath and name.
    check(os.path.realpath(mod.__file__) == MODULE_PATH, mod.__file__)
    check(os.path.basename(MODULE_PATH) == "spike_matrix.py",
          MODULE_PATH)
    check(os.path.basename(os.path.dirname(MODULE_PATH))
          == "module-scripts", MODULE_PATH)
    check(mod.MANUAL_LEGS == MANUAL_GOLDEN, mod.MANUAL_LEGS)
    check(mod.state_path("/x/y.db") == "/x/y.db.spike-ids.json",
          mod.state_path("/x/y.db"))

    # Class 2: golden table pinned against build_rows, including
    # the default resref/item legs.
    check(len(GOLDEN) == 28, len(GOLDEN))
    check(mod.build_rows(LOC, DOOR, RESREF, ITEM) == GOLDEN,
          "build_rows drifted from golden table")
    default_rows = mod.build_rows(LOC, DOOR)
    check(default_rows[0][3] == "spawn nw_goblin as spike_goblin",
          default_rows[0])
    check(default_rows[18][1]["param"] == "nw_it_mpotion001",
          default_rows[18])
    check(len({label for label, _k, _s, _p in GOLDEN}) == 28,
          "golden labels not unique")

    # Validators: location/token matrices.
    for good_loc in (LOC, "A:0:0:0", "A:-1.5:2e3:+4"):
        check(mod._valid_location(good_loc), good_loc)
    for bad_loc in (None, 42, "", "A:1:2", "A:1:2:3:4", ":1:2:3",
                    "A B:1:2:3", "A:x:y:z", "A:nan:2:3",
                    "A:inf:2:3", "A::2:3"):
        check(not mod._valid_location(bad_loc), bad_loc)
    for good_tok in ("door1", "nw_it_mpotion001"):
        check(mod._valid_token(good_tok), good_tok)
    for bad_tok in (None, 7, "", "  ", " a", "a ", "a b", "a\tb"):
        check(not mod._valid_token(bad_tok), bad_tok)

    # _result_matches anchoring matrix.
    for part, result, want in (
            ("frozen=1", "frozen=1 ok", True),
            ("frozen=1", "frozen=10 ok", False),
            ("frozen=1", "xfrozen=1", False),
            ("frozen=1", "a frozen=1", True),
            ("nth=0", "nth=05", False),
            ("nth=0", "nth=0", True),
            ("RGX_GIVE_", "give x as RGX_GIVE_7", True),
            ("done: move", "done: move ok", True),
            ("done: move", "done: movement", False),
            ("frozen=1", "", False),
            ("frozen=1", None, False)):
        check(mod._result_matches(part, result) is want,
              (part, result, want))

    # Class 3: stub faithfulness in isolation.
    with reset_stub():
        stub = StubQueue("db")
        rid = stub.enqueue(action="inspect", target_tag="t")
        check(stub.pending_count() == 1, stub.pending_count())
        copy = stub.row(rid)
        copy["status"] = "done"
        check(stub.rows[rid]["status"] == "pending",
              "row() copy leaked into stored state")
        check(stub.pending_count() == 1, stub.pending_count())
        stub.rows[rid]["status"] = "processing"
        check(stub.pending_count() == 1, stub.pending_count())
        stub.rows[rid]["status"] = "done"
        check(stub.pending_count() == 0, stub.pending_count())
        check(stub.row(999999) is None, stub.row(999999))
        for bad_call in (lambda: stub.enqueue(action="x", bogus=1),
                         lambda: stub.enqueue(),
                         lambda: stub.enqueue(action=""),
                         lambda: stub.enqueue(action=7)):
            try:
                bad_call()
            except TypeError:
                check(True, "bad enqueue refused")
            else:
                check(False, "bad enqueue accepted")
        rid2 = stub.enqueue(action="inspect", target_tag="t")
        check(rid2 > rid, (rid, rid2))
        check(stub.rows[rid2]["created_at"]
              > stub.rows[rid]["created_at"], "created_at order")
        stub.close()
        stub.close()
        for use in (lambda: stub.enqueue(action="inspect"),
                    lambda: stub.row(rid),
                    lambda: stub.pending_count()):
            try:
                use()
            except RuntimeError:
                check(True, "use after close refused")
            else:
                check(False, "use after close accepted")

    with tempfile.TemporaryDirectory() as tmp, reset_stub():
        # Pre-enqueue refusals: no queue opened, and no state, DB,
        # or lock side effect on disk (#464 class 7).
        db = fresh_db(tmp)
        for over in (dict(location=None), dict(door_tag=None),
                     dict(resref=None), dict(item_resref=None),
                     dict(location="area1:10:10:0"),
                     dict(location="Area:x:y:z"),
                     dict(location="Area:1:2"), dict(location=":1:2:3"),
                     dict(location="Area:nan:2:3"),
                     dict(door_tag=""), dict(resref="  "),
                     dict(item_resref=""), dict(location="A B:1:2:3"),
                     dict(door_tag="two words")):
            rc, out = run(mod.cmd_queue, qargs(db, **over),
                          queue_factory=factory)
            check(rc == 2 and "refusing" in out, (over, rc, out))
            check(StubQueue.instances == [], over)
            check(not os.path.exists(mod.state_path(db)), over)
            check(not os.path.exists(db), over)
            check(not os.path.exists(mod.state_path(db) + ".lock"),
                  over)

        # Happy queue: state recorded, manual legs not-run, ids
        # distinct, queue closed, recorded values exact.
        db, stub = queue_ok(tmp)
        state = read_state(db)
        check(len(state["ids"]) == 28, state)
        check(len(set(state["ids"] + [state["row14"]])) == 29, state)
        check(state["partial"] is False, state)
        check(state["location"] == LOC and state["door_tag"] == DOOR
              and state["resref"] == RESREF
              and state["item_resref"] == ITEM, state)
        check(state["manual_legs"]
              == {leg: "not-run" for leg in MANUAL_GOLDEN}, state)
        check(stub.closed, "queue not closed after queue")

        # Terminal rows but unattested manual legs: INCOMPLETE.
        complete_rows(db, stub)
        rc, out = check_with(db, stub)
        check(rc == 2 and "INCOMPLETE" in out
              and "spike matrix: PASS" not in out, out)
        for leg in MANUAL_GOLDEN:
            check(leg in out, (leg, out))
        check(stub.closed, "queue not closed after check")

        # Attest variants: unknown, empty, partial, duplicate.
        rc, out = attest(db, ["no_such_leg"])
        check(rc == 2 and "refusing" in out, (rc, out))
        rc, out = attest(db, [])
        check(rc == 2 and "refusing" in out, (rc, out))
        rc, out = attest(db, [MANUAL_GOLDEN[0], MANUAL_GOLDEN[0]])
        check(rc == 0, (rc, out))
        rc, out = check_with(db, stub)
        check(rc == 2 and "INCOMPLETE" in out, out)
        check(MANUAL_GOLDEN[0] not in out.split("manual legs")[-1],
              out)
        rc, out = attest(db, list(MANUAL_GOLDEN))
        check(rc == 0, (rc, out))
        rc, out = check_with(db, stub)
        check(rc == 0 and "spike matrix: PASS" in out, (rc, out))
        # Timing values exact, not substrings (#464 class 8).
        check("queued_at=%s" % state["queued_at"] in out, out)
        check("sent_at=2026-12-20 04:41:00" in out, out)
        check("sent_at=2026-12-20 04:42:00" in out, out)
        check("created_at=2026-12-20 04:40:01" in out, out)

        # Extra rows in the queue do not shift alignment: check
        # aligns on recorded ids by design.
        stub.closed = False
        extra = stub.enqueue(action="inspect", target_tag="other")
        stub.rows[extra]["status"] = "done"
        rc, out = check_with(db, stub)
        check(rc == 0 and "spike matrix: PASS" in out, (rc, out))
        del stub.rows[extra]

        # Substring traps and glued fragments fail.
        state = read_state(db)
        traps = [(state["ids"][3], "frozen=10 ok"),
                 (state["ids"][3], "xfrozen=1 ok"),
                 (state["ids"][3], "frozen=1x ok"),
                 (state["ids"][21], "nth=05 ok"),
                 (state["ids"][21], "nth=0x ok")]
        for rid, bad_result in traps:
            saved = stub.rows[rid]["result"]
            stub.rows[rid]["result"] = bad_result
            rc, out = check_with(db, stub)
            check(rc == 1 and "FAIL" in out, (bad_result, rc, out))
            stub.rows[rid]["result"] = saved

        # Every identity field, mutated one at a time, fails by
        # name (#464 class 5).
        for idx, field, bad in (
                (0, "action", "inspect"),
                (0, "actor_tag", "someone_else"),
                (0, "target_tag", "someone_else"),
                (0, "location", "Elsewhere:1:2:3"),
                (17, "message", "other words"),
                (0, "param", "someone_else"),
                (0, "param", None)):
            rid = state["ids"][idx]
            saved = stub.rows[rid][field]
            stub.rows[rid][field] = bad
            rc, out = check_with(db, stub)
            check(rc == 1 and "identity" in out and field in out,
                  (field, bad, rc, out))
            stub.rows[rid][field] = saved

        # Status/result shapes: wrong, unknown, None, empty.
        rid = state["ids"][1]
        for field, bad in (("status", "refused"),
                           ("status", "bogus"),
                           ("status", None),
                           ("status", ""),
                           ("result", None),
                           ("result", ""),
                           ("result", "type=door")):
            saved = stub.rows[rid][field]
            stub.rows[rid][field] = bad
            rc, out = check_with(db, stub)
            check(rc == 1 and "FAIL" in out, (field, bad, rc, out))
            stub.rows[rid][field] = saved
        # Row14 wrong result and wrong status fail too.
        r14 = state["row14"]
        for field, bad in (("result", "done: spawn other ok"),
                           ("status", "refused")):
            saved = stub.rows[r14][field]
            stub.rows[r14][field] = bad
            rc, out = check_with(db, stub)
            check(rc == 1 and "14 crash recovery" in out,
                  (field, rc, out))
            stub.rows[r14][field] = saved

        # Missing row: named FAIL, rest still report, closed.
        missing = state["ids"][1]
        saved = stub.rows.pop(missing)
        rc, out = check_with(db, stub)
        check(rc == 1 and "missing row" in out, out)
        check("14 crash recovery" in out, out)
        check(stub.closed, "queue not closed after missing row")
        stub.rows[missing] = saved

        # Row read raising is a FAIL, not a traceback.
        class ExplodingQueue(StubQueue):
            def row(self, row_id):
                raise RuntimeError("db gone")
        rc, out = run(mod.cmd_check, argparse.Namespace(db=db),
                      queue_factory=bound(ExplodingQueue(db)))
        check(rc == 1 and "row read failed" in out, (rc, out))

        # Pending and processing rows are INCOMPLETE, not FAIL.
        for status in ("pending", "processing"):
            stub.rows[state["ids"][2]]["status"] = status
            rc, out = check_with(db, stub)
            check(rc == 2 and "INCOMPLETE" in out, (status, rc, out))
            stub.rows[state["ids"][2]]["status"] = "done"

        # State-schema matrix (#464 class 6): each malformed shape
        # refuses by name with rc 2 and no traceback.
        good = read_state(db)
        bad_states = [
            dict(good, ids=good["ids"][:-1] + [good["ids"][0]]),
            dict(good, row14=good["ids"][0]),
            dict(good, ids=["x"] * 28),
            dict(good, ids=[True] * 28),
            dict(good, ids=[0] + good["ids"][1:]),
            dict(good, ids=[-5] + good["ids"][1:]),
            dict(good, ids=good["ids"][:-1]),
            dict(good, ids=good["ids"] + [999999]),
            dict(good, ids=[]),
            dict(good, ids="notalist"),
            dict(good, row14=True),
            dict(good, row14=0),
            dict(good, row14=-1),
            dict(good, row14="x"),
            dict(good, row14=None),
            dict(good, partial="yes"),
            dict(good, partial=1),
            dict(good, queued_at=12345),
            dict(good, queued_at=None),
            dict(good, manual_legs="attested"),
            dict(good, manual_legs={"row3_expiry": "attested"}),
            dict(good, manual_legs=dict(
                {leg: "attested" for leg in MANUAL_GOLDEN},
                surprise="attested")),
            dict(good, manual_legs=dict(
                {leg: "attested" for leg in MANUAL_GOLDEN},
                nth2="maybe")),
            dict(good, location=42),
            dict(good, location="garbage"),
            dict(good, door_tag="two words"),
            dict(good, resref=""),
            dict(good, item_resref=None),
            dict(good, surprise=1),
            {k: v for k, v in good.items() if k != "ids"},
            ["not", "a", "dict"],
            "just a string",
            42,
        ]
        for bad in bad_states:
            write_state(db, bad)
            rc, out = check_with(db, stub)
            check(rc == 2 and "Traceback" not in out, (bad, rc, out))
            check("state" in out or "check:" in out, (bad, out))
        # Empty ids is schema-valid only for a partial queue
        # (failed on first enqueue): check reports partial, and
        # the same shape with partial False refused above.
        write_state(db, dict(good, ids=[], row14=None, partial=True,
                             error="RuntimeError: db locked"))
        rc, out = check_with(db, stub)
        check(rc == 2 and "partial" in out.lower(), (rc, out))
        # Corrupt, truncated, and empty state files.
        for raw in ("{not json", '{"ids": [1, 2', ""):
            with open(mod.state_path(db), "w",
                      encoding="utf-8") as f:
                f.write(raw)
            rc, out = check_with(db, stub)
            check(rc == 2 and "no queued-ids state" in out,
                  (raw, rc, out))
        # Missing state file.
        os.unlink(mod.state_path(db))
        rc, out = check_with(db, stub)
        check(rc == 2 and "no queued-ids state" in out, (rc, out))
        write_state(db, good)
        rc, out = check_with(db, stub)
        check(rc == 0 and "spike matrix: PASS" in out, (rc, out))

        # In-flight refusal: seeded pending row in the bound
        # queue; refusal closes the queue and leaves state bytes
        # untouched (#464 class 7).
        with open(mod.state_path(db), "rb") as f:
            state_bytes = f.read()
        inflight_stub = StubQueue(db)
        seed = inflight_stub.enqueue(action="inspect",
                                     target_tag="t")
        check(inflight_stub.pending_count() == 1,
              inflight_stub.pending_count())
        rc, out = run(mod.cmd_queue, qargs(db),
                      queue_factory=bound(inflight_stub))
        check(rc == 2 and "in-flight" in out, (rc, out))
        check(inflight_stub.closed, "in-flight refusal left open")
        with open(mod.state_path(db), "rb") as f:
            check(f.read() == state_bytes, "state changed on refusal")
        del seed

        # Existing state naming a row the queue no longer holds
        # refuses without force (pending_count is 0, so this is
        # the existing-state leg, not in-flight), and the opened
        # queue is closed.
        saved_row = stub.rows.pop(state["ids"][0])
        stub.closed = False
        check(stub.pending_count() == 0, stub.pending_count())
        rc, out = run(mod.cmd_queue, qargs(db),
                      queue_factory=bound(stub))
        check(rc == 2 and "existing" in out, (rc, out))
        check(stub.closed, "existing refusal left queue open")
        stub.rows[state["ids"][0]] = saved_row

        # Force re-queue: fresh ids, manual legs reset, partial
        # cleared, old state fully replaced.
        old_ids = set(state["ids"] + [state["row14"]])
        stub.closed = False
        rc, out = run(mod.cmd_queue, qargs(db, force=True),
                      queue_factory=bound(stub))
        check(rc == 0, (rc, out))
        forced = read_state(db)
        check(not (set(forced["ids"] + [forced["row14"]]) & old_ids),
              forced)
        check(forced["manual_legs"]
              == {leg: "not-run" for leg in MANUAL_GOLDEN}, forced)
        check(forced["partial"] is False, forced)
        check(len(forced["ids"]) == 28, forced)

    # Mid-queue failure at first, middle, and row14 enqueues:
    # landed ids recorded, partial verdict, queue closed, check
    # reports partial INCOMPLETE.
    for fail_at, landed in ((1, 0), (4, 3), (29, 28)):
        with tempfile.TemporaryDirectory() as tmp, reset_stub():
            StubQueue.fail_at = fail_at
            db = fresh_db(tmp)
            rc, out = run(mod.cmd_queue, qargs(db),
                          queue_factory=factory)
            check(rc == 1 and "PARTIAL" in out, (fail_at, rc, out))
            state = read_state(db)
            check(state["partial"] is True
                  and len(state["ids"]) == landed, state)
            check(state["row14"] is None, state)
            check("db locked" in state.get("error", ""), state)
            stub = StubQueue.instances[0]
            check(stub.closed, "partial queue not closed")
            StubQueue.fail_at = None
            rc, out = check_with(db, stub)
            check(rc == 2 and "partial" in out.lower(), (rc, out))

    # Class 1: no bare assert anywhere in this file, so the
    # verdict cannot vanish under -O.
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check(asserts == [], "bare assert nodes present: %s" % asserts)

    print("test_spike_matrix_369: PASS (%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
