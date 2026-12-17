#!/usr/bin/env python3
"""parse_inspect_result numeric bounds (#107): the bridge
result column is consumer-written free text, but the parse
did unbounded int()/float() on its fields. A digit run past
Python's 4300-digit conversion limit raised a bare
ValueError out of player_resolve_tag, a 400-digit
coordinate parsed to inf and was reported as a live
position, and a non-str row value (SQLite flexible typing:
int/blob) crashed the regex search with TypeError.
Malformed fields now return None; legitimate rows,
including leading-zero oids, still parse.

Run: python3 tests/test_bridge_inspect_result_bounds.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.bridge import parse_inspect_result as p  # noqa: E402


def test_legit_rows_still_parse():
    r = p("oid:7ffffffe type:1 "
          "loc:TheReachingWoodsSouth:28.72:117.74:0.00 nth:0")
    assert r["oid"] == 0x7FFFFFFE and r["type"] == 1
    assert r["position"] == (28.72, 117.74, 0.0) and r["nth"] == 0
    r = p("done: inspect type=creature oid:1a tag=x "
          "area=A pos=(35.0,20.0,-1.5) nth=2")
    assert r["oid"] == 0x1A and r["position"] == (35.0, 20.0, -1.5)
    assert r["nth"] == 2
    r = p("done: inspect type=area oid:2b tag=A nth=0")
    assert r["oid"] == 0x2B and r["type"] == "area"
    # Leading zeros are free, however many.
    assert p("oid:" + "0" * 5000 + "1a")["oid"] == 0x1A
    assert p("oid:1a nth:" + "0" * 5000 + "3")["nth"] == 3


def test_overlong_int_fields_refused_not_crash():
    assert p("oid:" + "f" * 5000) is None
    assert p("oid:123456789") is None  # >32-bit oid
    assert p("oid:1a nth:" + "9" * 5000) is None
    assert p("oid:1a type:" + "9" * 5000) is None
    assert p("oid:1a type:-" + "9" * 5000) is None
    assert p("done: inspect type=creature oid:" + "f" * 5000 +
             " area=A pos=(1,2,3)") is None
    assert p("done: inspect type=area oid:1a tag=A nth=" +
             "9" * 5000) is None


def test_nonfinite_or_overlong_coords_refused():
    assert p("oid:1a loc:A:" + "9" * 400 + ":0:0") is None
    assert p("oid:1a loc:A:1." + "9" * 5000 + ":0:0") is None
    assert p("done: inspect type=creature oid:1a area=A pos=(" +
             "9" * 400 + ",0,0)") is None


def test_non_str_result_refused_not_crash():
    assert p(None) is None
    assert p("") is None
    assert p(123) is None
    assert p(1.5) is None
    assert p(b"oid:1a") is None


if __name__ == "__main__":
    test_legit_rows_still_parse()
    test_overlong_int_fields_refused_not_crash()
    test_nonfinite_or_overlong_coords_refused()
    test_non_str_result_refused_not_crash()
    print("test_bridge_inspect_result_bounds: OK")
