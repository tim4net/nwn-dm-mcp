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
  <out-dir> receives the patched tree. The script refuses by name unless
  every anchor occurs exactly once and that none of the
  ported names already exist in the deployed files.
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
    xps1_dir, out_dir = parse_port_args("port_dm_perception.py")

    def repo_src(name):
        return read_text(os.path.join(
            repo, "src", "nwn_dm_mcp", name))

    def xps1_src(name):
        return read_text(os.path.join(xps1_dir, name))

    vm_server = repo_src("server.py")

    # ---- extract verbatim spans from the repo ----
    dm_tool = extract_def(vm_server, "tool_dm_perception")
    table_entry = extract(
        vm_server, '    {\n        "name": "dm_perception",',
        '"handler": tool_dm_perception,\n    },',
        "tool table entry")
    assert_span_names(dm_tool, {"tool_dm_perception"}, "tool")
    assert_span_names(table_entry, {"dm_perception"}, "entry")

    # ---- server.py ----
    v = xps1_src("server.py")
    for name in ("tool_dm_perception", '"dm_perception"'):
        require_absent(v, name, "server.py")
    for name in ("CTX", "_tool_chat", "perception_snapshot",
                 "tool_dm_chat", "tool_inspect"):
        require_present(
            v, name, "server.py",
            "deployed tree must carry the DM session + "
            "perception_snapshot server_texts base first "
            "(no port script adds it)")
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

    assert_tool_entry(v, "dm_perception",
                      "tool_dm_perception")
    write_outputs(out_dir, {"server.py": v},
                  [xps1_dir, os.path.join(repo, "src", "nwn_dm_mcp")], "port_dm_perception.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
