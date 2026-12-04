#!/usr/bin/env python3
"""Static area directory test: three legs.

1. Parser leg (runs when the extracted module is
   available - NWN_AREA_EXTRACT_DIR, or the standing
   extract at ~/area-work/extract on the XPS): parse
   the real Hall of Heroes .are/.git pair with
   tools/area_directory.py and pin the area record and
   the Heroes' Stone.
2. Artifact leg (always): the committed
   data/area_directory.json carries the same pins -
   205 areas, the Hall of Heroes counts, and the stone
   at its dais position.
3. Integration leg (always): with a world DB holding
   a location record in the Hall of Heroes and
   CTX.player_world set, the server's static-directory
   section for player_perception names the area, is
   labeled STATIC, and lists the stone.

The Hall of Heroes is dmfi_start_area ("The Heroes'
Stone - Hall of Heroes", the module entry area);
cycle #1 (2026-12-03) placed "The Real Heroes'
Stone" at the dais.

Run: python3 tests/test_area_directory.py
"""
import json
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "src"))

from area_directory import parse_area  # noqa: E402

HALL_RESREF = "dmfi_start_area"
HALL_NAME = "The Heroes' Stone - Hall of Heroes"
HALL_COUNTS = {"placeables": 133, "doors": 2,
               "waypoints": 11, "creatures": 5,
               "triggers": 1, "stores": 14,
               "encounters": 0}
STONE_TAG = "x3_plc_gg001"
STONE_NAME = "The Real Heroes' Stone"
STONE_POS = (35.409, 47.385, 0.0)


def check_hall(area):
    assert area["resref"] == HALL_RESREF, area["resref"]
    assert area["tag"] == HALL_RESREF, area["tag"]
    assert area["name"] == HALL_NAME, area["name"]
    assert area["width_tiles"] == 8, area
    assert area["height_tiles"] == 8, area
    assert area["counts"] == HALL_COUNTS, area["counts"]
    stones = [o for o in area["objects"]["placeables"]
              if o["tag"] == STONE_TAG]
    assert len(stones) == 1, stones
    stone = stones[0]
    assert stone["name"] == STONE_NAME, stone
    assert stone["resref"] == STONE_TAG, stone
    for got, want in zip(stone["position"], STONE_POS):
        assert abs(got - want) < 0.01, stone


def extract_dir():
    for cand in (os.environ.get("NWN_AREA_EXTRACT_DIR"),
                 os.path.expanduser("~/area-work/extract")):
        if cand and os.path.exists(
                os.path.join(cand, HALL_RESREF + ".are")):
            return cand
    return None


def main():
    # Leg 1: the parser against the real module files.
    ext = extract_dir()
    if ext:
        with open(os.path.join(ext, HALL_RESREF + ".are"),
                  "rb") as fh:
            are_data = fh.read()
        with open(os.path.join(ext, HALL_RESREF + ".git"),
                  "rb") as fh:
            git_data = fh.read()
        check_hall(parse_area(are_data, git_data,
                              HALL_RESREF))
        print("parser leg: PASS (real module files)")
    else:
        print("parser leg: SKIPPED (no extracted module "
              "found; set NWN_AREA_EXTRACT_DIR)")

    # Leg 2: the committed artifact.
    with open(os.path.join(ROOT, "data",
                           "area_directory.json"),
              encoding="utf-8") as fh:
        doc = json.load(fh)
    assert doc["format"] == "nwn-area-directory/1", doc
    assert len(doc["areas"]) == 205, len(doc["areas"])
    total = sum(sum(a["counts"].values())
                for a in doc["areas"].values())
    assert total == 19786, total
    check_hall(doc["areas"][HALL_RESREF])
    print("artifact leg: PASS (205 areas, 19786 objects)")

    # Leg 3: the server integration.
    from nwn_dm_mcp import server
    fd, db_path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    try:
        con = sqlite3.connect(db_path)
        con.execute(
            "CREATE TABLE arc1_player_location ("
            "account TEXT, charname TEXT, area_tag TEXT, "
            "area_resref TEXT, x REAL, y REAL, z REAL, "
            "facing REAL, updated_at TEXT)")
        con.execute(
            "INSERT INTO arc1_player_location VALUES "
            "(?, ?, ?, ?, 35.0, 47.0, 0.0, 0.0, "
            "datetime('now'))",
            ("testacct", "Test Hero", HALL_RESREF,
             HALL_RESREF))
        con.commit()
        con.close()
        server.CTX.player_world = {
            "db": db_path, "account": "testacct",
            "charname": "Test Hero"}
        lines = server._perception_area_directory_lines()
    finally:
        server.CTX.player_world = None
        os.unlink(db_path)
    text = "\n".join(lines)
    assert "STATIC" in text, text[:200]
    assert HALL_NAME in text, text[:300]
    assert STONE_NAME in text, text[:500]
    assert "(35.409, 47.385, 0.0)" in text, text[:500]
    print("integration leg: PASS (player_perception "
          "static section)")

    print("test_area_directory: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
