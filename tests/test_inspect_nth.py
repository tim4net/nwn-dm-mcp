#!/usr/bin/env python3
"""Bridge inspect-nth result parsing (density sweep v4).

Run: python3 tests/test_inspect_nth.py
Covers parse_inspect_result + inspect_loc_matches in
src/nwn_dm_mcp/bridge.py: the RESULT payload the inspect-nth poller
writes ("oid:<hex> type:<int> loc:<area>:<x>:<y>:<z> nth:<n>"),
legacy rows without the nth field, refused rows (all-None), and the
2.5 m location match the sweep uses to confirm an inspect row really
is the target NPC before sending any dialog.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                "src"))

from nwn_dm_mcp.bridge import (  # noqa: E402
    inspect_loc_matches, parse_inspect_result)


def check(name, got, want):
    if got != want:
        print(f"FAIL {name}: got {got!r}, want {want!r}")
        return False
    print(f"PASS {name}")
    return True


def main():
    ok = True
    # Full inspect-nth payload (Karl, first match of RiverthrowVillager).
    r = parse_inspect_result(
        "oid:6572 type:1 loc:BlakeHousehold:16.04:21.10:0.00 nth:0")
    ok &= check("nth payload oid", r["oid"], 0x6572)
    ok &= check("nth payload loc", r["loc"],
                ("BlakeHousehold", 16.04, 21.10, 0.0))
    ok &= check("nth payload nth", r["nth"], 0)
    # Second match: Lydia is nth 1 or 2 of RiverthrowVillager; the
    # exact index is whatever the module order gives -- the parser
    # only has to report it faithfully.
    r = parse_inspect_result(
        "oid:4dd3 type:1 loc:SerpendocHousehold:34.85:31.53:0.00 nth:2")
    ok &= check("nth=2 oid", r["oid"], 0x4DD3)
    ok &= check("nth=2 loc", r["loc"],
                ("SerpendocHousehold", 34.85, 31.53, 0.0))
    ok &= check("nth=2 nth", r["nth"], 2)
    # Legacy poller row: no nth field at all.
    r = parse_inspect_result(
        "oid:52dd type:1 loc:Temple:67.45:30.72:-0.00")
    ok &= check("legacy oid", r["oid"], 0x52DD)
    ok &= check("legacy loc", r["loc"], ("Temple", 67.45, 30.72, -0.0))
    ok &= check("legacy nth is None", r["nth"], None)
    # Refused row: the result is a refusal reason, not a payload.
    r = parse_inspect_result("no such tag: Villager (nth 9)")
    ok &= check("refusal oid", r["oid"], None)
    ok &= check("refusal loc", r["loc"], None)
    ok &= check("refusal nth", r["nth"], None)
    # Empty / missing result.
    r = parse_inspect_result(None)
    ok &= check("None result", r,
                {"oid": None, "loc": None, "nth": None})
    r = parse_inspect_result("")
    ok &= check("empty result", r,
                {"oid": None, "loc": None, "nth": None})
    # Location match: within tolerance, on the boundary, outside,
    # wrong area, no loc at all.
    ok &= check("match inside tol",
                inspect_loc_matches(("Temple", 67.45, 30.72, 0.0),
                                    "Temple", 67.45, 30.72), True)
    ok &= check("match 2.4 m off",
                inspect_loc_matches(("Temple", 69.85, 30.72, 0.0),
                                    "Temple", 67.45, 30.72), True)
    ok &= check("no match 2.6 m off",
                inspect_loc_matches(("Temple", 70.05, 30.72, 0.0),
                                    "Temple", 67.45, 30.72), False)
    ok &= check("no match wrong area",
                inspect_loc_matches(("BlakeHousehold", 67.45, 30.72, 0.0),
                                    "Temple", 67.45, 30.72), False)
    ok &= check("no match no loc",
                inspect_loc_matches(None, "Temple", 67.45, 30.72), False)
    # The nth in the payload is the nth the poller actually used --
    # a scan that asked for nth 2 must not accept a row that says 0.
    rows = [
        "oid:6572 type:1 loc:BlakeHousehold:16.04:21.10:0.00 nth:0",
        "oid:aaaa type:1 loc:SerpendocHousehold:24.74:33.16:0.37 nth:1",
        "oid:bbbb type:1 loc:SerpendocHousehold:34.85:31.53:0.00 nth:2",
    ]
    parsed = [parse_inspect_result(t) for t in rows]
    lydia = next((p for p in parsed
                  if inspect_loc_matches(p["loc"], "SerpendocHousehold",
                                         34.85, 31.53)), None)
    ok &= check("scan picks Lydia by loc",
                (lydia or {}).get("oid"), 0xBBBB)
    ok &= check("scan reports Lydia nth",
                (lydia or {}).get("nth"), 2)
    print("inspect-nth parse test:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
