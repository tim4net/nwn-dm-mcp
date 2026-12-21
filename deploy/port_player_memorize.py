#!/usr/bin/env python3
"""Drift-aware port of player_memorize from the repo HEAD
into the xps-1 deployed nwn-dm-mcp tree.

Why a patch, not a copy: the deployed tree diverges
from repo HEAD in both directions (INTERACT.md,
Deployment drift). It carries the examine/use session
methods the repo lacks. A wholesale copy would delete
examine() from the deployed tree - and the #6 examine
breakpoint session rides on it. This script ports ONLY
what player_memorize needs, copied verbatim from the
repo files, and leaves everything else in the deployed
tree untouched. Deliberately NOT ported: the
unmemorize builder, the SLA builder, the chat
since_seq changes. Those ride a later sync.

Scope (2026-12-07 deploy, G1 cast probe):
  protocol.py: build_input_memorize_spell().
  session.py:  build_input_memorize_spell import;
               memorize_spell().
  server.py:   docstring tool list; tool_player_memorize;
               player_memorize tool-table entry.
Rest on the spike is not restoring Lueur's Mage Armor
slot (102): three rests after the club unequip produced
no begin text and the 00:35 CT .bic still shows
MemorizedList1 [(24, 1)]. Re-memorization over the
wire (6, 0x10) is the deterministic path back to a
memorized 102 so the cast probe can run; the tool is
the probe vehicle.

Usage: python3 deploy/port_player_memorize.py <xps1-src-dir>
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
    xps1_dir, out_dir = parse_port_args("port_player_memorize.py")

    def repo_src(name):
        return read_text(os.path.join(
            repo, "src", "nwn_dm_mcp", name))

    def xps1_src(name):
        return read_text(os.path.join(xps1_dir, name))

    vm_protocol = repo_src("protocol.py")
    vm_session = repo_src("session.py")
    vm_server = repo_src("server.py")

    # ---- extract verbatim spans from the repo ----
    mem_builder = extract_def(
        vm_protocol, "build_input_memorize_spell")
    mem_method = extract_def(vm_session, "memorize_spell")
    mem_tool = extract_def(vm_server, "tool_player_memorize")
    table_entry = extract(
        vm_server, '    {\n        "name": "player_memorize",',
        '"handler": tool_player_memorize,\n    },',
        "tool table entry")
    assert_span_names(mem_builder,
                      {"build_input_memorize_spell"}, "builder")
    assert_span_names(mem_method, {"memorize_spell"}, "method")
    assert_span_names(mem_tool, {"tool_player_memorize"}, "tool")
    assert_span_names(table_entry, {"player_memorize"}, "entry")

    # ---- protocol.py ----
    p = xps1_src("protocol.py")
    for name in ("build_input_memorize_spell",):
        require_absent(p, name, "protocol.py")
    require_present(p, "build_input_cast_spell", "protocol.py",
                    "run port_player_cast.py first")
    p = replace_once(
        p,
        'return build_message(0x06, 0x12, body + b"\\x00")\n\n\n'
        '#: ExamineGui reply kinds by minor',
        'return build_message(0x06, 0x12, body + b"\\x00")\n\n\n'
        + mem_builder
        + '\n\n\n'
        '#: ExamineGui reply kinds by minor',
        "protocol memorize builder")

    # ---- session.py ----
    s = xps1_src("session.py")
    for name in ("memorize_spell", "build_input_memorize_spell"):
        require_absent(s, name, "session.py")
    require_present(s, "cast_spell", "session.py",
                    "run port_player_cast.py first")
    s = replace_once(
        s,
        "                       build_input_examine,\n",
        "                       build_input_examine,\n"
        "                       build_input_memorize_spell,\n",
        "session import")
    s = replace_once(
        s,
        "            flags, target, position, "
        "spell_target_type))\n"
        "\n"
        "    # ------------------------------------------------------------ movement",
        "            flags, target, position, "
        "spell_target_type))\n"
        "\n"
        + mem_method + "\n"
        "\n"
        "    # ------------------------------------------------------------ movement",
        "session memorize_spell")

    # ---- server.py ----
    v = xps1_src("server.py")
    for name in ("tool_player_memorize", '"player_memorize"'):
        require_absent(v, name, "server.py")
    require_present(v, "tool_player_cast", "server.py",
                    "run port_player_cast.py first")
    v = replace_once(
        v,
        "                            player_rest, player_cast\n",
        "                            player_rest, player_cast,\n"
        "                            player_memorize\n",
        "server docstring")
    v = replace_once(
        v,
        "def _party_object_id(args):",
        mem_tool + "\n\n\ndef _party_object_id(args):",
        "server memorize tool")
    v = replace_once(
        v,
        '        "handler": tool_player_cast,\n    },\n]',
        '        "handler": tool_player_cast,\n    },\n'
        + table_entry + "\n]",
        "server tool table")

    assert_tool_entry(v, "player_memorize",
                      "tool_player_memorize")
    write_outputs(out_dir, {"protocol.py": p, "session.py": s, "server.py": v},
                  [xps1_dir, os.path.join(repo, "src", "nwn_dm_mcp")], "port_player_memorize.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
