#!/usr/bin/env python3
"""dm_area_objects bridge verb (census lane, Dec 27 2026).

A set trap in zomarr_blynorbb streamed no oid to setter/DM
seats and its tag refused tag resolution, so inspect-by-tag
could not name it. area_objects enumerates live objects in an
area server-side (GetFirstObjectInArea), paged and type-
filterable, with trap=<base type> on trapped entries.

Pins: the enqueue shape (filter in param, offset in message),
pre-enqueue refusal of anything the consumer hard-refuses,
and parse_area_objects_result on the exact verdict form
DoDmAreaObjects composes - including refusal of rows whose
shown/next disagree with the entry list. NWScript execution
(trigger objects actually yielded, trap fields) is the spike
witness, not this test.

Run: python3 tests/test_area_objects.py
"""
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.bridge import parse_area_objects_result  # noqa: E402
from nwn_dm_mcp.server import ToolError  # noqa: E402

GOOD = (
    "done: area_objects area=zomarr_blynorbb oid:7ffffff0 "
    "filter=all total=3 offset=0 shown=3 next=-1 "
    "scan_truncated=0 entries=["
    "oid:7ffffffa type=placeable tag=RGX_TRAP1 "
    "resref=rgx_trap_marker pos=(10.0,20.5,0.0); "
    "oid:80001234 type=trigger tag=- resref=- "
    "pos=(10.0,20.5,0.0) trap=3; "
    "oid:80001235 type=creature tag=RigTrapper "
    "resref=rig_trapper pos=(11.0,21.0,0.0)]")


def check_parse():
    got = parse_area_objects_result(GOOD)
    assert got is not None
    assert got["area_tag"] == "zomarr_blynorbb", got
    assert got["area_oid"] == 0x7FFFFFF0, got
    assert got["total"] == 3 and got["next"] == -1, got
    assert got["scan_truncated"] is False, got
    trap = got["entries"][1]
    assert trap["oid"] == 0x80001234, trap
    assert trap["type"] == "trigger", trap
    assert trap["tag"] is None and trap["resref"] is None, trap
    assert trap["position"] == (10.0, 20.5, 0.0), trap
    assert trap["trap"] == 3, trap
    assert got["entries"][0]["trap"] is None, got

    # Paged form: next is the continuation offset.
    paged = GOOD.replace("total=3", "total=43").replace(
        "next=-1", "next=3")
    got = parse_area_objects_result(paged)
    assert got is not None and got["next"] == 3, got

    # Empty area.
    empty = ("done: area_objects area=empty_area oid:7ffffff0 "
             "filter=trigger total=0 offset=0 shown=0 next=-1 "
             "scan_truncated=0 entries=[]")
    got = parse_area_objects_result(empty)
    assert got is not None and got["entries"] == [], got

    # Refusals and malformed rows parse to None, never a
    # partial witness.
    for bad in (
            "refused: no such area: zomarr_blynorbb",
            "bad type filter: bogus",
            GOOD.replace("shown=3", "shown=2"),
            GOOD.replace("next=-1", "next=3"),
            GOOD.replace("total=3", "total=2"),
            GOOD.replace("type=trigger", "type=bogus"),
            GOOD.replace("oid:80001234", "oid:7f000000"),
            GOOD.replace("filter=all", "filter=bogus"),
            # No OBJECT_TYPE_SOUND in NWScript: sound is not a
            # filter and never an entry type (object fallback).
            GOOD.replace("filter=all", "filter=sound"),
            GOOD.replace("type=trigger", "type=sound"),
            GOOD + " trailing",
            "", None, 42,
            "done: area_objects " + "x" * 20000):
        assert parse_area_objects_result(bad) is None, bad
    print("area_objects: PASS parse")


def _rows(path):
    con = sqlite3.connect(path)
    try:
        return con.execute(
            "SELECT action, target_tag, message, param, status"
            " FROM bridge_action_queue ORDER BY id").fetchall()
    finally:
        con.close()


def check_enqueue():
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.unlink(path)
    old_db = server.CTX.bridge_db
    old_env = os.environ.pop("NWN_BRIDGE_DB", None)
    server.CTX.bridge_db = path
    try:
        res = server.tool_area_objects(
            {"target_tag": "zomarr_blynorbb",
             "type_filter": "trigger", "offset": 40})
        assert res["isError"] is False, res
        res = server.tool_area_objects(
            {"target_tag": "zomarr_blynorbb"})
        assert res["isError"] is False, res
        rows = _rows(path)
        assert rows == [
            ("area_objects", "zomarr_blynorbb", "40",
             "trigger", "pending"),
            ("area_objects", "zomarr_blynorbb", None,
             None, "pending")], rows
        # Anything the consumer hard-refuses refuses here,
        # before a doomed row queues.
        for args in ({}, {"target_tag": "  "},
                     {"target_tag": "a", "type_filter": "bogus"},
                     {"target_tag": "a", "type_filter": "sound"},
                     {"target_tag": "a", "type_filter": 3},
                     {"target_tag": "a", "offset": -1},
                     {"target_tag": "a", "offset": True},
                     {"target_tag": "a", "offset": 1000000000}):
            try:
                server.tool_area_objects(args)
            except ToolError:
                pass
            else:
                raise AssertionError(f"accepted {args!r}")
        assert len(_rows(path)) == 2
    finally:
        server.CTX.bridge_db = old_db
        if old_env is not None:
            os.environ["NWN_BRIDGE_DB"] = old_env
        if os.path.exists(path):
            os.unlink(path)
    print("area_objects: PASS enqueue")


def main():
    check_parse()
    check_enqueue()
    print("area_objects test: PASS (2 checks)")


if __name__ == "__main__":
    main()
