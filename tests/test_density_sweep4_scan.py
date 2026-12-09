#!/usr/bin/env python3
"""Density sweep v4 scan logic (desk test, no server).

Run: python3 tests/test_density_sweep4_scan.py
Loads rig/probe_density_sweep4.py with the heavy protocol deps
stubbed (hydrogen / protocol / session) and drives its inspect_scan
against a fake bridge queue serving canned inspect rows. Covers:
the scan finds Lydia at nth 2 past Karl and a South villager; a
refusal ends the scan; no match returns (None, None); and
bridge_inspect passes param=str(nth) to the queue.
"""
import importlib.util
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _stub(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


import nwn_dm_mcp  # noqa: E402  (real package, import-safe)

_stub("nwn_dm_mcp.hydrogen", load=lambda: None)
_stub("nwn_dm_mcp.protocol",
       load_cdkey_token=lambda *a: None,
       parse_dialog_replies_frame=lambda *a: None,
       parse_dialog_entry_frame=lambda *a: None)


class _SessionError(Exception):
    pass


_stub("nwn_dm_mcp.session",
       AREA_LOADED=b"",
       PlayerSession=object,
       SessionError=_SessionError,
       _walk_messages=lambda *a: [])

RIG = os.path.join(os.path.dirname(__file__), "..", "rig",
                   "probe_density_sweep4.py")
spec = importlib.util.spec_from_file_location("probe_density_sweep4",
                                              RIG)
rig = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rig)


class FakeQueue:
    """Canned bridge queue: rows keyed by the param (nth) of the
    inspect that enqueued them. attempt log records every enqueue."""
    canned = {}
    attempts = []

    def __init__(self, db_path):
        pass

    def enqueue(self, action, actor_tag="", target_tag=None,
                location=None, message=None, param=None):
        FakeQueue.attempts.append(
            {"action": action, "target_tag": target_tag,
             "param": param})
        return len(FakeQueue.attempts)

    def row(self, row_id):
        att = FakeQueue.attempts[row_id - 1]
        return FakeQueue.canned.get(att["param"])

    def close(self):
        pass


LYDIA = {"name": "Lydia", "display": "Lydia",
         "area_tag": "SerpendocHousehold",
         "area_resref": "serpendochouseho",
         "x": 33.35, "y": 31.53, "z": 0.0, "facing": 0.0,
         "npc_x": 34.85, "npc_y": 31.53,
         "tag": "RiverthrowVillager", "conv": "rgx_lydia"}


def _done_row(result):
    return {"id": 1, "status": "done", "result": result}


def _refused_row(result):
    return {"id": 1, "status": "refused", "result": result}


def check(name, got, want):
    if got != want:
        print(f"FAIL {name}: got {got!r}, want {want!r}")
        return False
    print(f"PASS {name}")
    return True


def main():
    ok = True
    rig.BridgeQueue = FakeQueue
    # The rig's bridge_wait sleeps 2 s per poll; a done row lands on
    # the first poll. Patch sleep out for the desk test.
    rig.time.sleep = lambda *a: None

    # Case 1: Lydia at nth 2 (nth 0 Karl, nth 1 South villager).
    FakeQueue.canned = {
        "0": _done_row("oid:6572 type:1 loc:BlakeHousehold:16.04:21.10:0.00 nth:0"),
        "1": _done_row("oid:aaaa type:1 loc:RiverthrowVillageSouth:90.00:50.00:0.00 nth:1"),
        "2": _done_row("oid:bbbb type:1 loc:SerpendocHousehold:34.85:31.53:0.00 nth:2"),
    }
    FakeQueue.attempts = []
    row, parsed, scanned = rig.inspect_scan(LYDIA)
    ok &= check("case1 found oid", parsed["oid"], 0xBBBB)
    ok &= check("case1 found nth", parsed["nth"], 2)
    ok &= check("case1 scanned rows", len(scanned), 3)
    ok &= check("case1 attempts are nth params",
                [a["param"] for a in FakeQueue.attempts],
                ["0", "1", "2"])
    ok &= check("case1 attempts are inspect",
                all(a["action"] == "inspect"
                    for a in FakeQueue.attempts), True)

    # Case 2: no match -- nth 0 wrong loc, nth 1 refused: scan ends,
    # never attempts nth 2.
    FakeQueue.canned = {
        "0": _done_row("oid:6572 type:1 loc:BlakeHousehold:16.04:21.10:0.00 nth:0"),
        "1": _refused_row("no such tag: RiverthrowVillager (nth 1)"),
    }
    FakeQueue.attempts = []
    row, parsed, scanned = rig.inspect_scan(LYDIA)
    ok &= check("case2 no row", row, None)
    ok &= check("case2 no parsed", parsed, None)
    ok &= check("case2 scanned rows", len(scanned), 2)
    ok &= check("case2 stopped after refusal",
                [a["param"] for a in FakeQueue.attempts], ["0", "1"])

    # Case 3: scan cap -- matches never arrive, 20 + 1 attempts max.
    FakeQueue.canned = {
        str(n): _done_row(
            "oid:1000 type:1 loc:RiverthrowVillageSouth:90.00:50.00:0.00 nth:%d" % n)
        for n in range(21)}
    FakeQueue.attempts = []
    row, parsed, scanned = rig.inspect_scan(LYDIA, max_n=20)
    ok &= check("case3 no row", row, None)
    ok &= check("case3 scanned rows", len(scanned), 21)
    ok &= check("case3 last nth attempted",
                FakeQueue.attempts[-1]["param"], "20")

    print("density sweep v4 scan test:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
