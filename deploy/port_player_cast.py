#!/usr/bin/env python3
"""Drift-aware port of player_cast from the repo HEAD
into the xps-1 deployed nwn-dm-mcp tree.

Why a patch, not a copy: the deployed tree diverges
from repo HEAD in both directions (INTERACT.md,
Deployment drift). It carries the examine/use session
methods the repo lacks. A wholesale copy would delete
examine() from the deployed tree - and the #6 examine
breakpoint session rides on it. This script ports ONLY
what player_cast needs, copied verbatim from the repo
files, and leaves everything else in the deployed tree
untouched. Deliberately NOT ported: the memorize /
unmemorize builders and session methods, the SLA
builder, the chat since_seq changes. Those ride a
later sync.

Scope (2026-12-07 deploy, G1 cast probe):
  protocol.py: CAST_FLAG_* constants +
               build_input_cast_spell().
  session.py:  build_input_cast_spell import;
               cast_spell().
  server.py:   docstring tool list; tool_player_cast;
               player_cast tool-table entry.
The 23:07 CT probe call said "cast via player_use" -
that is a wire-level error (player_use is the
UseObject verb, 6/0B, and cannot cast); the cast needs
(6, 0x12) and this tool is the probe vehicle.

Usage: python3 deploy/port_player_cast.py <xps1-src-dir>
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
    xps1_dir, out_dir = parse_port_args("port_player_cast.py")

    def repo_src(name):
        return read_text(os.path.join(
            repo, "src", "nwn_dm_mcp", name))

    def xps1_src(name):
        return read_text(os.path.join(xps1_dir, name))

    vm_protocol = repo_src("protocol.py")
    vm_session = repo_src("session.py")
    vm_server = repo_src("server.py")

    # ---- extract verbatim spans from the repo ----
    cast_flags = extract(
        vm_protocol, "#: CastSpell (6, 0x12) flags byte bits (spec).",
        "CAST_FLAG_SPONTANEOUS = 0x04", "cast flags")
    cast_builder = extract_def(
        vm_protocol, "build_input_cast_spell")
    cast_method = extract_def(vm_session, "cast_spell")
    cast_tool = extract_def(vm_server, "tool_player_cast")
    table_entry = extract(
        vm_server, '    {\n        "name": "player_cast",',
        '"handler": tool_player_cast,\n    },',
        "tool table entry")
    assert_span_names(cast_flags,
                      {"CAST_FLAG_HAS_TARGET",
                       "CAST_FLAG_HAS_POSITION",
                       "CAST_FLAG_SPONTANEOUS"}, "cast flags")
    assert_span_names(cast_builder,
                      {"build_input_cast_spell"}, "builder")
    assert_span_names(cast_method, {"cast_spell"}, "method")
    assert_span_names(cast_tool, {"tool_player_cast"}, "tool")
    assert_span_names(table_entry, {"player_cast"}, "entry")

    # ---- protocol.py ----
    p = xps1_src("protocol.py")
    for name in ("build_input_cast_spell", "CAST_FLAG_HAS_TARGET",
                 "CAST_FLAG_HAS_POSITION", "CAST_FLAG_SPONTANEOUS"):
        require_absent(p, name, "protocol.py")
    cast_header = (
        "# CastSpell (6, 0x12) - spec-pinned from the\n"
        "# research doc, NOT yet live-probed; the cast\n"
        "# probe is the first live run (CAST_REST_RESEARCH.md).\n"
        "#\n")
    p = replace_once(
        p,
        '    return build_message(0x06, 0x0D, b"\\x00")\n\n\n'
        '#: ExamineGui reply kinds by minor',
        '    return build_message(0x06, 0x0D, b"\\x00")\n\n\n'
        + cast_header + cast_flags + '\n\n\n' + cast_builder
        + '\n\n\n'
        '#: ExamineGui reply kinds by minor',
        "protocol cast builder")

    # ---- session.py ----
    s = xps1_src("session.py")
    for name in ("cast_spell", "build_input_cast_spell"):
        require_absent(s, name, "session.py")
    require_present(s, "build_input_rest", "session.py",
                    "run port_player_use_rest.py first")
    s = replace_once(
        s,
        "                       build_input_rest,\n",
        "                       build_input_cast_spell,\n"
        "                       build_input_rest,\n",
        "session import")
    s = replace_once(
        s,
        "        self._raw_queue.put(build_input_rest())\n"
        "\n"
        "    # ------------------------------------------------------------ movement",
        "        self._raw_queue.put(build_input_rest())\n"
        "\n"
        + cast_method + "\n"
        "\n"
        "    # ------------------------------------------------------------ movement",
        "session cast_spell")

    # ---- server.py ----
    v = xps1_src("server.py")
    for name in ("tool_player_cast", '"player_cast"'):
        require_absent(v, name, "server.py")
    require_present(v, "tool_player_rest", "server.py",
                    "run port_player_use_rest.py first")
    v = replace_once(
        v,
        "player_accept, player_use,\n"
        "                            player_rest\n",
        "player_accept, player_use,\n"
        "                            player_rest, player_cast\n",
        "server docstring")
    v = replace_once(
        v,
        "def _party_object_id(args):",
        cast_tool + "\n\n\ndef _party_object_id(args):",
        "server cast tool")
    v = replace_once(
        v,
        '        "handler": tool_player_rest,\n    },\n]',
        '        "handler": tool_player_rest,\n    },\n'
        + table_entry + "\n]",
        "server tool table")

    assert_tool_entry(v, "player_cast", "tool_player_cast")
    write_outputs(out_dir, {"protocol.py": p, "session.py": s, "server.py": v},
                  [xps1_dir, os.path.join(repo, "src", "nwn_dm_mcp")], "port_player_cast.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
