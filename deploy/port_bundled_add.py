#!/usr/bin/env python3
"""Drift-aware port of the #39 bundled-Add decode
into the xps-1 deployed nwn-dm-mcp tree, on top of
port_playerupdate_split.py (deployed 2026-12-15).

Live witness that pinned the format: dm_spawn
commoner003 at Hall (37.0, 33.6), bridge row 624
done oid:7c2c, rode Glimmer's seat bundled after a
mask-0x2000 PlayerUpdate (body_len 14) as
41052c7c0080 00001442 66660642 ... 50052c7c0080
ffff 05000000 "Maria". The split retained the bytes;
this port decodes the leading Add into an object
entry with oid, creature kind, spawn position, and
name, so a spawned creature is perceivable, not
just witnessed in hex.

Scope:
  protocol.py: _bundled_add_records (verbatim) +
               call after the repository scan in the
               0x49 branch.
  session.py:  bundled_add entry handling (kind by
               subtype, position, name).
  server.py:   object label falls back to the
               entry name in both perception tools.

Usage: python3 deploy/port_bundled_add.py
       <xps1-src-dir> <out-dir>
Anchors checked by name; ported names must not pre-exist.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _portlib as _pl
if getattr(_pl, "PORTLIB_VERSION", None) != "417-1":
    raise SystemExit(
        "port refused: _portlib version mismatch: script "
        "wants 417-1, library is "
        + str(getattr(_pl, "PORTLIB_VERSION", "missing"))
        + "; copy deploy/ as one generation")
from _portlib import (assert_count, assert_span_names,
                      assert_tool_entry, extract,
                      extract_assign, extract_before,
                      extract_def, replace_n, replace_once,
                      parse_port_args, read_text,
                      require_absent, require_no_call,
                      require_present, write_outputs)

def main():
    repo = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    xps1_dir, out_dir = parse_port_args("port_bundled_add.py")

    def repo_src(name):
        return read_text(os.path.join(
                repo, "src", "nwn_dm_mcp", name))

    def xps1_src(name):
        return read_text(os.path.join(xps1_dir, name))

    add_fn = extract_def(repo_src("protocol.py"),
                         "_bundled_add_records")
    assert_span_names(add_fn, {"_bundled_add_records"},
                      "add fn")

    p = xps1_src("protocol.py")
    require_absent(p, "_bundled_add_records", "protocol.py")
    require_present(p, "playerupdate_body_len", "protocol.py",
                    "run port_playerupdate_split.py first")
    p = replace_n(
        p,
        "def parse_object_update(payload: bytes):",
        add_fn + "\n\n\n"
        "def parse_object_update(payload: bytes):",
        "protocol add fn")
    p = replace_n(
        p,
        "                    \"after_player_update\": True})\n"
        "            break\n",
        "                    \"after_player_update\": True})\n"
        "            if body_len is not None:\n"
        "                records.extend("
        "_bundled_add_records(\n"
        "                    rest[body_len:]))\n"
        "            break\n",
        "protocol 0x49 bundled call")

    s = xps1_src("session.py")
    require_absent(s, "bundled_add", "session.py")
    s = replace_n(
        s,
        "                        if rec[\"kind\"] == "
        "\"update_object\" \\\n"
        "                                and rec[\"position\"]"
        " is not None:\n"
        "                            entry[\"position\"] = \\\n"
        "                                list(rec[\"position\"])\n"
        "                            entry[\"target\"] = (\n"
        "                                list(rec[\"target\"])\n"
        "                                if rec[\"target\"]"
        " is not None\n"
        "                                else None)\n",
        "                        if rec[\"kind\"] == "
        "\"update_object\" \\\n"
        "                                and rec[\"position\"]"
        " is not None:\n"
        "                            entry[\"position\"] = \\\n"
        "                                list(rec[\"position\"])\n"
        "                            entry[\"target\"] = (\n"
        "                                list(rec[\"target\"])\n"
        "                                if rec[\"target\"]"
        " is not None\n"
        "                                else None)\n"
        "                        if rec[\"kind\"] == "
        "\"bundled_add\":\n"
        "                            if rec.get(\"subtype\")"
        " != 5:\n"
        "                                entry[\"kind\"] = "
        "\"area\"\n"
        "                            if rec.get(\"position\"):\n"
        "                                entry[\"position\"]"
        " = list(\n"
        "                                    rec[\"position\"])\n"
        "                            if rec.get(\"name\"):\n"
        "                                entry[\"name\"] = "
        "rec[\"name\"]\n",
        "session bundled_add entry")

    v = xps1_src("server.py")
    require_no_call(v, "o", "get", "name", "server.py")
    v = replace_n(
        v,
        "            label = names.get(o[\"object_id\"])\n",
        "            label = names.get(o[\"object_id\"]) "
        "or o.get(\"name\")\n",
        "server label fallback", want=2)

    assert_count(v, 'or o.get("name")', 2,
                 "server label fallback sites")
    write_outputs(out_dir, {"protocol.py": p, "session.py": s, "server.py": v},
                  [xps1_dir, os.path.join(repo, "src", "nwn_dm_mcp")], "port_bundled_add.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
