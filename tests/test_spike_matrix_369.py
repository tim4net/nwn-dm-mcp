#!/usr/bin/env python3
"""spike_matrix harness hardening tests (#369).

Run: python3 tests/test_spike_matrix_369.py
Stub BridgeQueue only - no live DB, no seat.
"""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import tempfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
spec = importlib.util.spec_from_file_location(
    "spike_matrix", os.path.join(ROOT, "module-scripts",
                                 "spike_matrix.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

LOC = "RiverthrowVillageSquare:10:10:0"


class StubQueue:
    instances = []
    fail_at = None        # 1-based enqueue call that raises
    inflight = 0

    def __init__(self, db):
        self.db = db
        self.calls = []
        self.rows = {}
        self.closed = False
        self.next_id = 100
        StubQueue.instances.append(self)

    def enqueue(self, action=None, **kwargs):
        if action is not None:
            kwargs["action"] = action
        self.calls.append(dict(kwargs))
        if StubQueue.fail_at == len(self.calls):
            raise RuntimeError("db locked")
        self.next_id += 1
        row = {"id": self.next_id, "created_at": "2026-12-20 04:40:00",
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
        return self.rows.get(row_id)

    def pending_count(self):
        return StubQueue.inflight

    def close(self):
        self.closed = True


def factory(db):
    return StubQueue(db)


def qargs(db, **over):
    base = dict(db=db, location=LOC, door_tag="spike_door_real",
                resref="commoner003", item_resref="nw_it_mpotion001",
                force=False)
    base.update(over)
    return argparse.Namespace(**base)


def run(fn, *a, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*a, **kw)
    return rc, buf.getvalue()


def fresh_db(tmp):
    return os.path.join(tmp, "spike.sqlite3")


def queue_ok(tmp):
    StubQueue.instances.clear()
    StubQueue.fail_at = None
    StubQueue.inflight = 0
    db = fresh_db(tmp)
    rc, out = run(mod.cmd_queue, qargs(db), queue_factory=factory)
    assert rc == 0, (rc, out)
    return db, StubQueue.instances[-1]


def complete_rows(db, stub):
    """Mark every queued row with its expected terminal verdict."""
    state = json.load(open(mod.state_path(db)))
    rows = mod.build_rows(state["location"], state["door_tag"],
                          state["resref"], state["item_resref"])
    for (label, kwargs, status, part), rid in zip(rows, state["ids"]):
        row = stub.rows[rid]
        row["status"] = status
        # give row part ends in RGX_GIVE_ prefix; suffix is the tag id
        row["result"] = part + ("7" if part.endswith("_") else " ok")
        row["sent_at"] = "2026-12-20 04:41:00"
    r14 = stub.rows[state["row14"]]
    r14["status"] = "done"
    r14["result"] = "done: spawn spike_goblin2 ok"
    r14["sent_at"] = "2026-12-20 04:42:00"
    return state


def check_with(db, stub):
    return run(mod.cmd_check, argparse.Namespace(db=db),
               queue_factory=lambda _db: stub)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        # Class 2: omitted / doomed / malformed args refuse pre-enqueue,
        # before any queue (DB) is opened.
        for over in (dict(location=None), dict(door_tag=None),
                     dict(resref=None), dict(location="area1:10:10:0"),
                     dict(location="Area:x:y:z"),
                     dict(location="Area:1:2"), dict(location=":1:2:3"),
                     dict(door_tag=""), dict(resref="  "),
                     dict(item_resref=""), dict(location="A B:1:2:3")):
            StubQueue.instances.clear()
            rc, out = run(mod.cmd_queue, qargs(fresh_db(tmp), **over),
                          queue_factory=factory)
            assert rc == 2 and "refusing" in out, (over, rc, out)
            assert StubQueue.instances == [], over

        # Happy queue: state recorded atomically, manual legs not-run,
        # queued_at present, queue closed.
        db, stub = queue_ok(tmp)
        state = json.load(open(mod.state_path(db)))
        assert len(state["ids"]) == 28, state
        assert len(set(state["ids"] + [state["row14"]])) == 29
        assert state["partial"] is False
        assert state["queued_at"], state
        assert set(state["manual_legs"].values()) == {"not-run"}
        assert stub.closed

        # Class 6: terminal rows but unattested manual legs is
        # INCOMPLETE (exit 2), never PASS.
        complete_rows(db, stub)
        rc, out = check_with(db, stub)
        assert rc == 2 and "INCOMPLETE" in out and "spike matrix: PASS" not in out, out
        assert "manual" in out, out

        # Attest all manual legs, then check passes.
        rc, out = run(mod.cmd_attest,
                      argparse.Namespace(
                          db=db, manual_leg=list(mod.MANUAL_LEGS)))
        assert rc == 0, (rc, out)
        rc, out = check_with(db, stub)
        assert rc == 0 and "spike matrix: PASS" in out, (rc, out)
        # Timing evidence is printed (class 8).
        assert "queued_at=" in out and "sent_at=" in out, out

        # Class 4: substring traps and foreign rows fail.
        state = json.load(open(mod.state_path(db)))
        rows = mod.build_rows(state["location"], state["door_tag"],
                              state["resref"], state["item_resref"])
        frozen_id = state["ids"][3]      # 3b expects frozen=1
        stub.rows[frozen_id]["result"] = "frozen=10 ok"
        rc, out = check_with(db, stub)
        assert rc == 1 and "FAIL" in out, out
        stub.rows[frozen_id]["result"] = "frozen=1 ok"
        nth_id = state["ids"][21]        # 18 expects nth=0
        stub.rows[nth_id]["result"] = "nth=05 ok"
        rc, out = check_with(db, stub)
        assert rc == 1, out
        stub.rows[nth_id]["result"] = "nth=0 ok"
        foreign = state["ids"][0]
        stub.rows[foreign]["param"] = "someone_else"
        rc, out = check_with(db, stub)
        assert rc == 1 and "identity" in out, out
        stub.rows[foreign]["param"] = rows[0][1]["param"]

        # Class 5: missing row is a named FAIL, rest still report,
        # queue closed in finally.
        missing = state["ids"][1]
        saved = stub.rows.pop(missing)
        stub.closed = False
        rc, out = check_with(db, stub)
        assert rc == 1 and "missing row" in out, out
        assert "14 crash recovery" in out, out
        assert stub.closed
        stub.rows[missing] = saved

        # Class 6b: pending row is INCOMPLETE, distinct from FAIL.
        stub.rows[state["ids"][2]]["status"] = "pending"
        rc, out = check_with(db, stub)
        assert rc == 2 and "INCOMPLETE" in out, out
        stub.rows[state["ids"][2]]["status"] = "done"

        # Class 3: malformed state schemas refuse by name, no traceback.
        good = json.load(open(mod.state_path(db)))
        for bad in (dict(good, ids=good["ids"][:-1] + [good["ids"][0]]),
                    dict(good, row14=good["ids"][0]),
                    dict(good, ids=["x"] * 28),
                    {k: v for k, v in good.items() if k != "ids"},
                    dict(good, location=42),
                    dict(good, surprise=1),
                    ["not", "a", "dict"]):
            with open(mod.state_path(db), "w") as f:
                json.dump(bad, f)
            rc, out = check_with(db, stub)
            assert rc == 2 and "state" in out, (bad, rc, out)
        with open(mod.state_path(db), "w") as f:
            json.dump(good, f)

        # Class 7: re-queue over in-flight rows refuses; --force allows.
        StubQueue.inflight = 3
        rc, out = run(mod.cmd_queue, qargs(db), queue_factory=factory)
        assert rc == 2 and "in-flight" in out, (rc, out)
        StubQueue.inflight = 0
        # Existing non-terminal state also refuses without force.
        rc, out = run(mod.cmd_queue, qargs(db), queue_factory=factory)
        assert rc == 2 and "existing" in out, (rc, out)
        rc, out = run(mod.cmd_queue, qargs(db, force=True),
                      queue_factory=factory)
        assert rc == 0, (rc, out)

    with tempfile.TemporaryDirectory() as tmp:
        # Class 1: mid-queue failure records landed ids + partial
        # verdict, closes the queue, state stays readable.
        StubQueue.instances.clear()
        StubQueue.inflight = 0
        StubQueue.fail_at = 4
        db = fresh_db(tmp)
        rc, out = run(mod.cmd_queue, qargs(db), queue_factory=factory)
        assert rc == 1 and "PARTIAL" in out, (rc, out)
        state = json.load(open(mod.state_path(db)))
        assert state["partial"] is True and len(state["ids"]) == 3, state
        assert state["row14"] is None
        assert StubQueue.instances[-1].closed
        StubQueue.fail_at = None
        rc, out = check_with(db, StubQueue.instances[-1])
        assert rc == 2 and "partial" in out.lower(), (rc, out)

    print("test_spike_matrix_369: PASS")


if __name__ == "__main__":
    main()
