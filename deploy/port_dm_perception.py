#!/usr/bin/env python3
"""Drift-aware port of dm_perception from the repo HEAD
into the xps-1 deployed nwn-dm-mcp tree.

Why a patch, not a copy: the deployed tree diverges
from repo HEAD in both directions (INTERACT.md,
Deployment drift). It carries the examine/use session
methods the repo lacks. A wholesale copy would delete
examine() from the deployed tree - and the #6 examine
breakpoint session rides on it. This script ports ONLY
what dm_perception needs, copied verbatim from the
repo file, and leaves everything else in the deployed
tree untouched.

Scope (2026-12-07 deploy, G1 cast probe): server.py
only - tool_dm_perception + the dm_perception
tool-table entry. No protocol/session change: the
deployed DMSession already records (18, 0x0b) server
texts and serves them in perception_snapshot(); the
tool only exposes them. The DM session is the cast
probe's witness (dm_chat carries chat only, not
combat), so the tool lets the next cast attempt be
read from the DM side live.

Usage: python3 deploy/port_dm_perception.py <xps1-src-dir>
       <out-dir>
  <xps1-src-dir> is a local copy of the deployed
  src/nwn_dm_mcp tree (fetch the files from xps-1 first);
  <out-dir> receives the patched tree. The script asserts
  every anchor occurs exactly once and that none of the
  ported names already exist in the deployed files.
"""
import os
import sys


def extract_before(text, start, end_marker, name):
    i = text.find(start)
    if i < 0:
        raise SystemExit(f"extract {name}: start marker missing")
    j = text.find(end_marker, i + len(start))
    if j < 0:
        raise SystemExit(f"extract {name}: end marker missing")
    return text[i:j].rstrip("\n")


def extract(text, start, end, name):
    i = text.find(start)
    if i < 0:
        raise SystemExit(f"extract {name}: start marker missing")
    j = text.find(end, i + len(start))
    if j < 0:
        raise SystemExit(f"extract {name}: end marker missing")
    return text[i:j + len(end)]


def replace_once(text, old, new, name):
    n = text.count(old)
    if n != 1:
        raise SystemExit(
            f"replace {name}: anchor occurs {n} times, want 1")
    return text.replace(old, new)


def main():
    repo = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    xps1_dir, out_dir = sys.argv[1], sys.argv[2]

    def repo_src(name):
        with open(os.path.join(repo, "src", "nwn_dm_mcp",
                               name)) as f:
            return f.read()

    def xps1_src(name):
        with open(os.path.join(xps1_dir, name)) as f:
            return f.read()

    vm_server = repo_src("server.py")

    # ---- extract verbatim spans from the repo ----
    dm_tool = extract_before(
        vm_server, "def tool_dm_perception(args):",
        "def tool_player_chat(args):", "tool_dm_perception")
    table_entry = extract(
        vm_server, '    {\n        "name": "dm_perception",',
        '"handler": tool_dm_perception,\n    },',
        "tool table entry")

    # ---- server.py ----
    v = xps1_src("server.py")
    for name in ("tool_dm_perception", '"dm_perception"'):
        assert name not in v, f"server already has {name}"
    v = replace_once(
        v,
        "def tool_dm_chat(args):\n"
        "    return _tool_chat(CTX.session, \"DM\", args)\n"
        "\n\n\ndef tool_player_chat(args):",
        "def tool_dm_chat(args):\n"
        "    return _tool_chat(CTX.session, \"DM\", args)\n"
        "\n\n\n" + dm_tool + "\n\n\ndef tool_player_chat(args):",
        "server dm_perception tool")
    v = replace_once(
        v,
        '        "handler": tool_inspect,\n    },\n'
        '    {\n        "name": "player_connect",',
        '        "handler": tool_inspect,\n    },\n'
        + table_entry + "\n"
        '    {\n        "name": "player_connect",',
        "server tool table")

    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "server.py"), "w") as f:
        f.write(v)
    print("patched: server.py -> " + out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
