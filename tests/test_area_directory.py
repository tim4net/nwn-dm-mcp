#!/usr/bin/env python3
"""Static area directory test (#465 hardening): four legs.

1. Parser leg (runs when the extracted module is
   available - NWN_AREA_EXTRACT_DIR, or the standing
   extract at ~/area-work/extract on the XPS): parse
   the real Hall of Heroes .are/.git pair with
   tools/area_directory.py and pin the area record and
   the Heroes' Stone. An explicitly configured extract
   that is missing or partnerless FAILS by name; only
   the unconfigured standing path may skip, and the
   verdict names legs run vs skipped.
   NWN_AREA_DIRECTORY_STRICT=1 makes any skip a failure.
2. Artifact leg (always): the committed
   data/area_directory.json - duplicate-rejecting,
   finite-only load; provenance pins; every area key
   bound to its resref; counts reconciled against the
   actual object lists document-wide; totals counted
   from the object lists, not from the counts.
3. Integration leg (always): the server's
   static-directory section for player_perception,
   asserted section-bound (header, area line, category
   headers in order, the stone line inside Placeables),
   with negative controls (no config, empty DB, wrong
   area, other identity) and a fixture schema derived
   from the production queries in server.py.
4. Negative legs (always): synthetic malformed inputs
   must refuse by name, never crash unnamed or pass.

The Hall of Heroes is dmfi_start_area ("The Heroes'
Stone - Hall of Heroes", the module entry area);
cycle #1 (2026-12-03) placed "The Real Heroes'
Stone" at the dais.

Pins (205 areas / 19786 objects / artifact sha256 /
188 facing_deg == 360.0) certify the CURRENT artifact
built from module rougaroux_portchene_test, including
the known #455 undercount/facing defects. When
#406/#455 land and the artifact is regenerated,
re-derive every pin from the new source module -
never edit a pin merely to match new output.

Run: python3 tests/test_area_directory.py
Also under -O: verdicts raise SystemExit, never assert
(the negatives leg AST-scans this file for Assert).
"""
import ast
import copy
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "src"))

import area_directory as area_directory_mod  # noqa: E402
from area_directory import parse_area  # noqa: E402
from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise SystemExit("FAIL: " + msg)


def refused_check(fn, msg):
    """fn must refuse via check() (SystemExit FAIL...).
    Returns the refusal message for name assertions."""
    CHECKS[0] += 1
    try:
        fn()
    except SystemExit as e:
        text = str(e)
        if text.startswith("FAIL:"):
            return text
        raise SystemExit(
            "FAIL (unnamed SystemExit %r): %s" % (text, msg))
    raise SystemExit("FAIL (accepted): " + msg)


def refused_exc(fn, types, msg):
    CHECKS[0] += 1
    try:
        fn()
    except types:
        return
    raise SystemExit("FAIL (accepted): " + msg)


HALL_RESREF = "dmfi_start_area"
HALL_NAME = "The Heroes' Stone - Hall of Heroes"
HALL_COUNTS = {"placeables": 133, "doors": 2,
               "waypoints": 11, "creatures": 5,
               "triggers": 1, "stores": 14,
               "encounters": 0}
STONE_TAG = "x3_plc_gg001"
STONE_NAME = "The Real Heroes' Stone"
STONE_POS = (35.409, 47.385, 0.0)
STONE_FACING = 0.0

CATEGORIES = ["placeables", "doors", "waypoints",
              "creatures", "triggers", "stores",
              "encounters"]
CATEGORY_LABELS = [("placeables", "Placeables"),
                   ("doors", "Doors"),
                   ("waypoints", "Waypoints"),
                   ("creatures", "Creatures"),
                   ("triggers", "Triggers"),
                   ("stores", "Stores"),
                   ("encounters", "Encounters")]

# Artifact identity pins - see module docstring.
FORMAT_PIN = "nwn-area-directory/1"
MODULE_PIN = "rougaroux_portchene_test"
SOURCE_PIN = ("authored module state (.are/.git) - "
              "static, not live")
AREA_COUNT_PIN = 205
OBJECT_TOTAL_PIN = 19786
FACING_360_KNOWN_PIN = 188  # known #455 defect count
ARTIFACT_SHA256_PIN = (
    "d48d4b37ebaabba624c80267135ec4b48925ca1658deffa255"
    "634c2cafebdebe")


def is_int(value):
    return type(value) is int


def is_num(value):
    return (type(value) in (int, float)
            and math.isfinite(value))


def check_object(obj, where):
    check(isinstance(obj, dict), where + ": not a dict")
    check({"name", "tag", "resref", "position"}
          <= set(obj) <= {"name", "tag", "resref",
                          "position", "facing_deg"},
          "%s: fields %s" % (where, sorted(obj)))
    for field in ("name", "tag", "resref"):
        check(isinstance(obj[field], str),
              "%s: %s not str" % (where, field))
    pos = obj["position"]
    check(isinstance(pos, list) and len(pos) == 3,
          "%s: position %r not length 3" % (where, pos))
    for coord in pos:
        check(is_num(coord),
              "%s: coordinate %r not finite number"
              % (where, coord))
    if "facing_deg" in obj:
        # 360.0 inclusive: known #455 builder defect,
        # count-pinned in the artifact leg. The stone
        # itself is pinned exact in check_hall.
        check(is_num(obj["facing_deg"])
              and 0.0 <= obj["facing_deg"] <= 360.0,
              "%s: facing_deg %r out of range"
              % (where, obj["facing_deg"]))


def check_area_record(area, where):
    check(isinstance(area, dict), where + ": not a dict")
    for field in ("resref", "tag", "name"):
        check(isinstance(area.get(field), str),
              "%s: %s not str" % (where, field))
    check(is_int(area.get("width_tiles")),
          "%s: width_tiles %r not int"
          % (where, area.get("width_tiles")))
    check(is_int(area.get("height_tiles")),
          "%s: height_tiles %r not int"
          % (where, area.get("height_tiles")))
    check(area.get("size_m") == [area["width_tiles"] * 10,
                                  area["height_tiles"] * 10],
          "%s: size_m %r" % (where, area.get("size_m")))
    check(sorted(area.get("counts", {})) == sorted(CATEGORIES),
          "%s: counts keys %s"
          % (where, sorted(area.get("counts", {}))))
    check(sorted(area.get("objects", {}))
          == sorted(CATEGORIES),
          "%s: objects keys %s"
          % (where, sorted(area.get("objects", {}))))
    for cat in CATEGORIES:
        count = area["counts"][cat]
        objs = area["objects"][cat]
        check(is_int(count) and count >= 0,
              "%s/%s: count %r" % (where, cat, count))
        check(isinstance(objs, list),
              "%s/%s: objects not list" % (where, cat))
        check(count == len(objs),
              "%s/%s: count %d != %d objects"
              % (where, cat, count, len(objs)))
        for i, obj in enumerate(objs):
            check_object(obj, "%s/%s[%d]" % (where, cat, i))


def check_hall(area):
    check_area_record(area, "hall")
    check(area["resref"] == HALL_RESREF, area["resref"])
    check(area["tag"] == HALL_RESREF, area["tag"])
    check(area["name"] == HALL_NAME, area["name"])
    check(area["width_tiles"] == 8, area["width_tiles"])
    check(area["height_tiles"] == 8, area["height_tiles"])
    check(area["counts"] == HALL_COUNTS, area["counts"])
    stones = [o for o in area["objects"]["placeables"]
              if o["tag"] == STONE_TAG]
    check(len(stones) == 1, "stones: %r" % (stones,))
    stone = stones[0]
    check(stone["name"] == STONE_NAME, stone)
    check(stone["resref"] == STONE_TAG, stone)
    check(len(stone["position"]) == 3, stone)
    for got, want in zip(stone["position"], STONE_POS):
        check(is_num(got) and abs(got - want) < 0.01,
              "stone position %r" % (stone["position"],))
    check(stone.get("facing_deg") == STONE_FACING,
          "stone facing_deg %r" % (stone.get("facing_deg"),))


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key %r" % (key,))
        out[key] = value
    return out


def _no_constants(name):
    raise ValueError("non-finite literal %s" % name)


def load_artifact_text(text):
    return json.loads(text,
                      object_pairs_hook=_no_duplicates,
                      parse_constant=_no_constants)


def check_finite(value, where):
    if type(value) is float:
        check(math.isfinite(value),
              "%s: non-finite %r" % (where, value))
    elif isinstance(value, dict):
        for key, sub in value.items():
            check_finite(sub, where + "/" + str(key))
    elif isinstance(value, list):
        for i, sub in enumerate(value):
            check_finite(sub, "%s[%d]" % (where, i))


def validate_artifact(doc, pin_totals=True):
    check(isinstance(doc, dict), "artifact: not a dict")
    check(sorted(doc) == ["areas", "format", "module",
                          "source"],
          "artifact keys %s" % sorted(doc))
    check(doc["format"] == FORMAT_PIN, doc["format"])
    check(doc["module"] == MODULE_PIN, doc["module"])
    check(doc["source"] == SOURCE_PIN, doc["source"])
    check(isinstance(doc["areas"], dict),
          "artifact areas not dict")
    check_finite(doc, "artifact")
    total_objects = 0
    facing_360 = 0
    for key, area in doc["areas"].items():
        check(isinstance(area, dict)
              and area.get("resref") == key,
              "area key %r != resref %r"
              % (key, area.get("resref")
                 if isinstance(area, dict) else area))
        check_area_record(area, "area " + key)
        for cat in CATEGORIES:
            total_objects += len(area["objects"][cat])
            facing_360 += sum(
                1 for o in area["objects"][cat]
                if o.get("facing_deg") == 360.0)
    if pin_totals:
        check(len(doc["areas"]) == AREA_COUNT_PIN,
              "areas %d" % len(doc["areas"]))
        check(total_objects == OBJECT_TOTAL_PIN,
              "objects %d" % total_objects)
        check(facing_360 == FACING_360_KNOWN_PIN,
              "facing_deg==360.0 count %d (known #455 "
              "defect; re-derive pin with the artifact)"
              % facing_360)
    check(HALL_RESREF in doc["areas"],
          "hall %s missing from artifact" % HALL_RESREF)
    check_hall(doc["areas"][HALL_RESREF])
    return total_objects


def resolve_extract(env_value, standing_path):
    """Returns the extract dir, or None to skip. An
    explicitly configured extract that lacks the hall
    .are refuses by name - configured-but-broken must
    never read as a skip."""
    if env_value:
        check(os.path.isfile(os.path.join(
            env_value, HALL_RESREF + ".are")),
            "NWN_AREA_EXTRACT_DIR=%s has no %s.are"
            % (env_value, HALL_RESREF))
        return env_value
    if os.path.isfile(os.path.join(standing_path,
                                   HALL_RESREF + ".are")):
        return standing_path
    return None


def run_parser_leg(ext):
    are_path = os.path.join(ext, HALL_RESREF + ".are")
    git_path = os.path.join(ext, HALL_RESREF + ".git")
    check(os.path.isfile(git_path),
          "extract %s: partner %s.git missing"
          % (ext, HALL_RESREF))
    with open(are_path, "rb") as fh:
        are_data = fh.read()
    with open(git_path, "rb") as fh:
        git_data = fh.read()
    digest = hashlib.sha256(are_data + git_data).hexdigest()
    pin = os.environ.get("NWN_AREA_HALL_SHA256")
    if pin:
        check(digest == pin,
              "hall .are+.git sha256 %s != pin %s"
              % (digest, pin))
    are_count = len([fn for fn in os.listdir(ext)
                     if fn.endswith(".are")])
    check_hall(parse_area(are_data, git_data, HALL_RESREF))
    return are_count, digest


def production_location_columns():
    """Fixture schema derived from the production queries
    in server.py, so schema drift fails here instead of
    live. Returns the INSERT column order."""
    path = os.path.join(ROOT, "src", "nwn_dm_mcp",
                        "server.py")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    joined = re.sub(r'"\s*"', "", src)
    sel = re.search(
        r"SELECT ([a-z_, ]+) FROM arc1_player_location"
        r" WHERE account = \? AND charname = \?", joined)
    check(sel is not None,
          "server.py _world_location SELECT not found")
    select_cols = [c.strip()
                   for c in sel.group(1).split(",")]
    ins = re.search(
        r"INSERT OR IGNORE INTO arc1_player_location"
        r" \(([^)]+)\) VALUES", joined)
    check(ins is not None,
          "server.py _world_seed_location INSERT not found")
    insert_cols = [c.strip()
                   for c in ins.group(1).split(",")]
    check(sorted(select_cols + ["account", "charname"])
          == sorted(insert_cols),
          "SELECT cols %s + identity != INSERT cols %s"
          % (select_cols, insert_cols))
    check(sorted(insert_cols) == sorted(
        ["account", "charname", "area_tag", "area_resref",
         "x", "y", "z", "facing", "updated_at"]),
        "arc1_player_location columns drifted: %s"
        % (insert_cols,))
    return insert_cols


def integration_lines(columns, rows, configure=True):
    """Run _perception_area_directory_lines against a
    temp world DB holding `rows` (dicts by column).
    Restores CTX.player_world and the directory cache;
    cleanup failure never masks the leg result."""
    fd, db_path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    prior_world = server.CTX.player_world
    prior_cache = server._AREA_DIRECTORY
    try:
        types = {c: ("REAL" if c in ("x", "y", "z",
                                     "facing") else "TEXT")
                 for c in columns}
        con = sqlite3.connect(db_path)
        try:
            con.execute(
                "CREATE TABLE arc1_player_location (%s)"
                % ", ".join("%s %s" % (c, types[c])
                            for c in columns))
            for row in rows:
                con.execute(
                    "INSERT INTO arc1_player_location"
                    " (%s) VALUES (%s)"
                    % (", ".join(columns),
                       ", ".join("?" for _ in columns)),
                    [row[c] for c in columns])
            con.commit()
        finally:
            con.close()
        server.CTX.player_world = (
            {"db": db_path, "account": "testacct",
             "charname": "Test Hero"} if configure else None)
        return server._perception_area_directory_lines()
    finally:
        server.CTX.player_world = prior_world
        server._AREA_DIRECTORY = prior_cache
        try:
            os.unlink(db_path)
        except OSError:
            pass


def location_row(**over):
    row = {"account": "testacct", "charname": "Test Hero",
           "area_tag": HALL_RESREF,
           "area_resref": HALL_RESREF,
           "x": 35.0, "y": 47.0, "z": 0.0, "facing": 0.0,
           "updated_at": "2026-12-21 00:00:00"}
    row.update(over)
    return row


def check_integration_section(lines):
    check(len(lines) >= 3, "section lines %r" % (lines[:3],))
    check(lines[0].startswith(
        "Authored area contents (STATIC directory"),
        "header line %r" % lines[0])
    check(lines[1] == (
        "Area: %s (resref %s, tag %s, 8x8 tiles)."
        % (HALL_NAME, HALL_RESREF, HALL_RESREF)),
        "area line %r" % lines[1])
    headers = []
    sections = {}
    current = None
    object_lines = 0
    for line in lines[2:]:
        match = re.match(r"^([A-Za-z]+) \((\d+)\):$", line)
        if match:
            current = match.group(1)
            headers.append((current, int(match.group(2))))
            sections[current] = []
        else:
            check(current is not None
                  and line.startswith("- "),
                  "object line outside section: %r" % line)
            sections[current].append(line)
            object_lines += 1
    expected = [(label, HALL_COUNTS[key])
                for key, label in CATEGORY_LABELS
                if HALL_COUNTS[key] > 0]
    check(headers == expected,
          "category headers %r != %r" % (headers, expected))
    for label, count in expected:
        check(len(sections[label]) == count,
              "%s section %d lines != header %d"
              % (label, len(sections[label]), count))
    check(object_lines == sum(HALL_COUNTS.values()),
          "object lines %d" % object_lines)
    stone_line = ("- %s (tag %s, resref %s) @ (%s, %s, %s)"
                  % (STONE_NAME, STONE_TAG, STONE_TAG,
                     STONE_POS[0], STONE_POS[1],
                     STONE_POS[2]))
    check(stone_line in sections["Placeables"],
          "stone line not in Placeables section: %r"
          % stone_line)
    check(sum(1 for line in lines if "STATIC" in line) == 1,
          "STATIC must label the header only")


def run_integration_leg():
    columns = production_location_columns()
    check_integration_section(
        integration_lines(columns, [location_row()]))
    # Negative controls.
    check(integration_lines(columns, [location_row()],
                            configure=False) == [],
          "player_world unset must serve no section")
    check(integration_lines(columns, []) == [],
          "empty location table must serve no section")
    check(integration_lines(columns, [location_row(
        account="otheracct")]) == [],
        "another identity row must serve no section")
    wrong = integration_lines(columns, [location_row(
        area_tag="no_such_area",
        area_resref="no_such_area")])
    check(len(wrong) == 1 and "no entry" in wrong[0]
          and "no_such_area" in wrong[0]
          and STONE_NAME not in wrong[0],
          "wrong-area lines %r" % (wrong,))
    # Staleness pin: the server has NO staleness gate on
    # updated_at today, so an ancient record still serves
    # the section. If a gate is added, this leg must be
    # updated deliberately, not silently.
    check_integration_section(integration_lines(
        columns, [location_row(
            updated_at="2000-01-01 00:00:00")]))


def run_negative_legs(doc):
    # This file itself: no assert verdicts anywhere, so
    # python -O cannot strip a check.
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    check(not any(isinstance(node, ast.Assert)
                   for node in ast.walk(tree)),
          "bare assert found in test file")
    # Loader negatives.
    refused_exc(lambda: load_artifact_text(
        '{"a": 1, "a": 2}'), ValueError, "duplicate key")
    refused_exc(lambda: load_artifact_text(
        '{"a": NaN}'), ValueError, "NaN literal")
    refused_exc(lambda: load_artifact_text(
        '{"a": Infinity}'), ValueError, "Infinity literal")
    refused_exc(lambda: load_artifact_text("{"),
                ValueError, "malformed JSON")
    refused_exc(lambda: validate_artifact(
        load_artifact_text('{"format": "x"}')),
        SystemExit, "wrong-shape artifact")
    # Document mutations (structural: pin_totals off so
    # the refusal is the named class, not a total).
    def mutated(fn):
        bad = copy.deepcopy(doc)
        fn(bad)
        return bad
    refused_check(lambda: validate_artifact(mutated(
        lambda d: d["areas"].__setitem__(
            "miskeyed", d["areas"].pop(HALL_RESREF))),
        pin_totals=False), "miskeyed hall area")
    refused_check(lambda: validate_artifact(mutated(
        lambda d: d["areas"][HALL_RESREF]["counts"]
        .__setitem__("placeables", 134)),
        pin_totals=False), "counts lie about objects")
    refused_check(lambda: validate_artifact(mutated(
        lambda d: d.__setitem__("module", "other_module")),
        pin_totals=False), "provenance module drift")
    refused_check(lambda: validate_artifact(mutated(
        lambda d: d["areas"].pop(HALL_RESREF)),
        pin_totals=False), "missing hall key")
    refused_check(lambda: validate_artifact(mutated(
        lambda d: d["areas"].pop(
            sorted(d["areas"])[0]))),
        "area count pin")
    # Hall-record mutations.
    hall = doc["areas"][HALL_RESREF]
    def bad_hall(fn):
        bad = copy.deepcopy(hall)
        fn(bad)
        return bad
    refused_check(lambda: check_hall(bad_hall(
        lambda a: a.__setitem__("width_tiles", 8.0))),
        "width_tiles 8.0 float")
    refused_check(lambda: check_hall(bad_hall(
        lambda a: [o.__setitem__("position", [35.409])
                   for o in a["objects"]["placeables"]
                   if o["tag"] == STONE_TAG])),
        "truncated stone position")
    refused_check(lambda: check_hall(bad_hall(
        lambda a: [o.__setitem__(
            "position", [35.409, 47.385, 0.0, 9.0])
            for o in a["objects"]["placeables"]
            if o["tag"] == STONE_TAG])),
        "extra stone coordinate")
    refused_check(lambda: check_hall(bad_hall(
        lambda a: [o.__setitem__("facing_deg", 90.0)
                   for o in a["objects"]["placeables"]
                   if o["tag"] == STONE_TAG])),
        "stone facing drift")
    # Parser negatives: malformed bytes refuse by name
    # (GFF ValueError), never a silent empty record.
    refused_exc(lambda: parse_area(b"junk", b"junk", "x"),
                ValueError, "malformed .are bytes")
    refused_exc(lambda: parse_area(b"", b"", "x"),
                ValueError, "empty .are bytes")
    # Extract negatives: configured-but-broken and
    # partnerless extracts refuse by name.
    with tempfile.TemporaryDirectory() as tmp:
        msg = refused_check(
            lambda: resolve_extract(tmp, tmp),
            "explicit extract without hall .are")
        check("NWN_AREA_EXTRACT_DIR" in msg, msg)
        with open(os.path.join(tmp, HALL_RESREF + ".are"),
                  "wb") as fh:
            fh.write(b"junk")
        msg = refused_check(lambda: run_parser_leg(tmp),
                            "partnerless extract")
        check(".git" in msg and "missing" in msg, msg)
    check(resolve_extract(None, "/nonexistent-extract")
          is None, "unconfigured standing path may skip")


def main():
    # Import identity: the modules under test are the
    # ones beside this file, by realpath - not whatever
    # a symlinked spelling resolves to.
    for mod, sub in ((area_directory_mod, "tools"),
                     (server, "src")):
        path = os.path.realpath(mod.__file__)
        check(path.startswith(os.path.join(ROOT, sub)
                              + os.sep),
              "%s imported from %s, outside %s"
              % (mod.__name__, path, ROOT))
    check(parse_area.__module__ == "area_directory",
          parse_area.__module__)

    legs_run = []
    legs_skipped = []

    ext = resolve_extract(
        os.environ.get("NWN_AREA_EXTRACT_DIR"),
        os.path.expanduser("~/area-work/extract"))
    if ext:
        are_count, digest = run_parser_leg(ext)
        legs_run.append("parser")
        print("parser leg: PASS (extract %s, %d .are, "
              "hall sha256 %s)" % (ext, are_count, digest))
    else:
        legs_skipped.append("parser")
        print("parser leg: SKIPPED (no extracted module "
              "found; set NWN_AREA_EXTRACT_DIR)")

    artifact_path = os.path.join(
        ROOT, "data", "area_directory.json")
    with open(artifact_path, "rb") as fh:
        raw = fh.read()
    digest = hashlib.sha256(raw).hexdigest()
    check(digest == ARTIFACT_SHA256_PIN,
          "artifact sha256 %s != pin %s (regenerated? "
          "re-derive pins from the source module, see "
          "docstring)" % (digest, ARTIFACT_SHA256_PIN))
    doc = load_artifact_text(raw.decode("utf-8"))
    total = validate_artifact(doc)
    legs_run.append("artifact")
    print("artifact leg: PASS (%d areas, %d objects "
          "counted from object lists, module %s)"
          % (len(doc["areas"]), total, doc["module"]))

    run_integration_leg()
    legs_run.append("integration")
    print("integration leg: PASS (section-bound, "
          "negative controls, production schema)")

    run_negative_legs(doc)
    legs_run.append("negatives")
    print("negative legs: PASS (synthetic refusals)")

    if legs_skipped and os.environ.get(
            "NWN_AREA_DIRECTORY_STRICT") == "1":
        raise SystemExit(
            "FAIL: strict mode, legs skipped: %s"
            % ", ".join(legs_skipped))
    print("test_area_directory: PASS (legs run: %s; "
          "skipped: %s; %d checks)"
          % (", ".join(legs_run),
             ", ".join(legs_skipped) or "none",
             CHECKS[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
