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
Anchors asserted; ported names must not pre-exist.
"""
import os
import sys


def extract_before(text, start, end_marker, name):
    i = text.find(start)
    if i < 0:
        raise SystemExit(f"extract {name}: start missing")
    j = text.find(end_marker, i + len(start))
    if j < 0:
        raise SystemExit(f"extract {name}: end missing")
    return text[i:j].rstrip("\n")


def replace_n(text, old, new, name, want=1):
    n = text.count(old)
    if n != want:
        raise SystemExit(
            f"replace {name}: anchor occurs {n} times, "
            f"want {want}")
    return text.replace(old, new)


def main():
    repo = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    xps1_dir, out_dir = sys.argv[1], sys.argv[2]

    def repo_src(name):
        with open(os.path.join(
                repo, "src", "nwn_dm_mcp", name)) as f:
            return f.read()

    def xps1_src(name):
        with open(os.path.join(xps1_dir, name)) as f:
            return f.read()

    add_fn = extract_before(
        repo_src("protocol.py"),
        "def _bundled_add_records(bundled: bytes):",
        "\ndef parse_object_update(payload: bytes):",
        "_bundled_add_records")

    p = xps1_src("protocol.py")
    assert "_bundled_add_records" not in p
    assert "playerupdate_body_len" in p, (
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
    assert "bundled_add" not in s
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
    assert "o.get(\"name\")" not in v
    v = replace_n(
        v,
        "            label = names.get(o[\"object_id\"])\n",
        "            label = names.get(o[\"object_id\"]) "
        "or o.get(\"name\")\n",
        "server label fallback", want=2)

    os.makedirs(out_dir, exist_ok=True)
    for name, text in (("protocol.py", p),
                       ("session.py", s),
                       ("server.py", v)):
        with open(os.path.join(out_dir, name), "w") as f:
            f.write(text)
    print("patched: protocol.py session.py server.py -> "
          + out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
