#!/usr/bin/env python3
"""Static area directory builder: parse a module's .are/.git
pairs into a JSON directory of authored area contents.

The wire gives a protocol seat no object directory
(PLAYER.md, Perception): the roster carries no area or
position, and the (5, 1) object stream is event-driven
updates, not an enumeration. The module files, though,
author every placeable, door, waypoint, creature,
trigger, store, and encounter with tag, resref, and
coordinates. This tool turns an extracted module (a
directory of .are/.git pairs, e.g. from
tools/erf_extract.py) into data/area_directory.json,
which player_perception serves as clearly labeled
STATIC / authored state for the seat's current area -
distinct from anything the live stream reports.

Positions are metres in area coordinates. Facing is
degrees (0 = east, counter-clockwise, the NWScript
GetFacing convention), derived from the orientation
vector (XOrientation/YOrientation) or, for placeables
and doors, the Bearing field (radians on disk).

Names come from CExoLocString fields: the first
non-empty substring wins (language 0 / English is
authored first in this module). A locstring carrying
only a StrRef resolves to "" - the TLK text is not in
the module files.

Usage:
    python3 area_directory.py <extract_dir> <out.json> \
        [--module NAME]

The same module's parse functions (parse_area,
build_directory) are importable for tests.
"""

import json
import math
import os
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from gff_dump import GFF  # noqa: E402

# (output key, GIT root list label, name source, resref
# field, position style). Name source is a field label
# holding a CExoLocString, or "creature" for the
# FirstName/LastName pair. Position style "xyz" reads
# X/Y/Z + Bearing (placeables, doors); "pos" reads
# XPosition/YPosition/ZPosition + the orientation
# vector (everything else).
CATEGORIES = [
    ("placeables", "Placeable List", "LocName",
     "TemplateResRef", "xyz"),
    ("doors", "Door List", "LocName",
     "TemplateResRef", "xyz"),
    ("waypoints", "WaypointList", "LocalizedName",
     "TemplateResRef", "pos"),
    ("creatures", "Creature List", "creature",
     "TemplateResRef", "pos"),
    ("triggers", "TriggerList", "LocalizedName",
     "TemplateResRef", "pos"),
    ("stores", "StoreList", "LocName",
     "ResRef", "pos"),
    ("encounters", "Encounter List", "LocalizedName",
     "TemplateResRef", "pos"),
]

SCALAR_TYPES = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9)


def _fields(gff, struct_idx):
    out = {}
    for fi in gff.struct_field_indices(struct_idx):
        ftype, label_idx, doo = gff.fields[fi]
        out[gff.labels[label_idx]] = (ftype, doo)
    return out


def _scalar(gff, fields, label, default=None):
    tv = fields.get(label)
    if tv is None or tv[0] not in SCALAR_TYPES:
        return default
    return gff.scalar_value(*tv)


def _string(gff, fields, label, default=""):
    tv = fields.get(label)
    if tv is None:
        return default
    if tv[0] == 10:
        return gff.string_value(tv[1])
    return default


def _resref(gff, fields, label, default=""):
    tv = fields.get(label)
    if tv is None:
        return default
    if tv[0] == 11:
        return gff.resref_value(tv[1])
    if tv[0] == 10:
        return gff.string_value(tv[1])
    return default


def _locstring(gff, fields, label):
    """Resolve a CExoLocString field to display text:
    the first non-empty substring, else "" (a bare
    StrRef cannot be resolved from the module files)."""
    tv = fields.get(label)
    if tv is None:
        return ""
    if tv[0] == 10:
        return gff.string_value(tv[1])
    if tv[0] != 12:
        return ""
    _strref, subs = gff.locstring_value(tv[1])
    for _lang, text in subs:
        if text:
            return text
    return ""


def _round(value):
    return round(float(value), 3)


def _facing_deg(radians_or_none):
    if radians_or_none is None:
        return None
    deg = math.degrees(radians_or_none) % 360.0
    return round(deg, 1)


def _parse_object(gff, struct_idx, name_source, resref_field,
                  pos_style):
    f = _fields(gff, struct_idx)
    if name_source == "creature":
        first = _locstring(gff, f, "FirstName")
        last = _locstring(gff, f, "LastName")
        name = (first + " " + last).strip()
    else:
        name = _locstring(gff, f, name_source)
    obj = {
        "name": name,
        "tag": _string(gff, f, "Tag"),
        "resref": _resref(gff, f, resref_field),
    }
    if pos_style == "xyz":
        pos = [_round(_scalar(gff, f, axis, 0.0))
               for axis in ("X", "Y", "Z")]
        facing = _facing_deg(_scalar(gff, f, "Bearing"))
    else:
        pos = [_round(_scalar(gff, f, axis, 0.0))
               for axis in ("XPosition", "YPosition",
                            "ZPosition")]
        xo = _scalar(gff, f, "XOrientation")
        yo = _scalar(gff, f, "YOrientation")
        if xo is not None and yo is not None \
                and (xo or yo):
            facing = _facing_deg(math.atan2(yo, xo))
        else:
            facing = None
    obj["position"] = pos
    if facing is not None:
        obj["facing_deg"] = facing
    return obj


def parse_area(are_data, git_data, resref):
    """Parse one .are/.git pair into a directory record.
    `resref` is the area resref (the resource name - the
    ARE file itself does not carry it)."""
    are = GFF(are_data)
    af = _fields(are, 0)
    width = _scalar(are, af, "Width")
    height = _scalar(are, af, "Height")
    record = {
        "resref": resref,
        "tag": _string(are, af, "Tag"),
        "name": _locstring(are, af, "Name"),
        "width_tiles": width,
        "height_tiles": height,
    }
    if width is not None and height is not None:
        # One tile is 10 m x 10 m in area coordinates.
        record["size_m"] = [width * 10, height * 10]
    objects = {}
    counts = {}
    if git_data is not None:
        git = GFF(git_data)
        gf = _fields(git, 0)
        for key, list_label, name_source, resref_field, \
                pos_style in CATEGORIES:
            tv = gf.get(list_label)
            if tv is None or tv[0] != 15:
                objects[key] = []
                counts[key] = 0
                continue
            objs = [_parse_object(git, m, name_source,
                                  resref_field, pos_style)
                    for m in git.list_struct_indices(tv[1])]
            objects[key] = objs
            counts[key] = len(objs)
    record["objects"] = objects
    record["counts"] = counts
    return record


def build_directory(extract_dir, module=None):
    """Parse every .are/.git pair in a directory into
    the directory document {format, module, areas}."""
    areas = {}
    for fn in sorted(os.listdir(extract_dir)):
        if not fn.endswith(".are"):
            continue
        resref = fn[:-4].lower()
        with open(os.path.join(extract_dir, fn), "rb") as fh:
            are_data = fh.read()
        git_path = os.path.join(extract_dir, resref + ".git")
        git_data = None
        if os.path.exists(git_path):
            with open(git_path, "rb") as fh:
                git_data = fh.read()
        areas[resref] = parse_area(are_data, git_data, resref)
    return {
        "format": "nwn-area-directory/1",
        "module": module,
        "source": "authored module state (.are/.git) - "
                  "static, not live",
        "areas": areas,
    }


def main(argv):
    if len(argv) < 3:
        print(__doc__.strip().splitlines()[-6], file=sys.stderr)
        print("usage: area_directory.py <extract_dir> "
              "<out.json> [--module NAME]", file=sys.stderr)
        return 2
    extract_dir, out_path = argv[1], argv[2]
    module = None
    if "--module" in argv:
        module = argv[argv.index("--module") + 1]
    doc = build_directory(extract_dir, module=module)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
        fh.write("\n")
    total = sum(sum(a["counts"].values())
                for a in doc["areas"].values())
    print(f"area_directory: {len(doc['areas'])} areas, "
          f"{total} authored objects -> {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
