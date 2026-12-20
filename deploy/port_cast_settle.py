#!/usr/bin/env python3
"""Drift-aware port of PR #25 (feat/cast-settle-wait, 4c77ce1)
into the xps-1 deployed nwn-dm-mcp tree.

The deployed tree diverges from repo HEAD in both
directions (INTERACT.md, Deployment drift). A wholesale
copy would delete deployed-only code. This script ports
ONLY the settle change, copied verbatim from the PR
branch, and leaves everything else untouched.

Scope (2026-12-07 deploy, G1 live cast check):
  session.py: CAST_SETTLE_SECONDS constant + comment,
              cast_spell() settle wait + {waited_s, age_s}
              return.
  server.py:  tool_player_cast settle report + the
              player_cast tool-table description.

Usage: python3 deploy/port_cast_settle.py <deployed-dir>
       <out-dir>
  <deployed-dir> holds the deployed session.py /
  server.py (fetched from xps-1 first); <out-dir>
  receives the patched tree. The script refuses by name unless every
  anchor occurs exactly once and that the settle code
  is not already present.
"""
import subprocess
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _portlib import (extract, extract_before, replace_n,
                      replace_once, parse_port_args,
                      read_text, require_absent,
                      require_present, write_outputs)

def branch_src(name):
    out = subprocess.run(
        ["git", "show",
         "origin/feat/cast-settle-wait:src/nwn_dm_mcp/" + name],
        capture_output=True, text=True, check=True)
    return out.stdout

def main():
    deployed_dir, out_dir = parse_port_args("port_cast_settle.py")

    def deployed(name):
        return read_text(os.path.join(deployed_dir, name))

    b_session = branch_src("session.py")
    b_server = branch_src("server.py")

    settle_const = extract(
        b_session,
        "# Post-login settle before casting (CAST_REST_RESEARCH.md):",
        "CAST_SETTLE_SECONDS = 20.0",
        "settle constant")
    cast_method = extract_before(
        b_session,
        "    def cast_spell(self, spell_id: int,",
        "    def memorize_spell(self, spell_id: int, spell_slot: int,",
        "cast_spell")
    cast_tool = extract_before(
        b_server,
        "def tool_player_cast(args):",
        "def _party_object_id(args):",
        "tool_player_cast")
    table_desc_old = (
        '"selects the target form (0 = "\n'
        '                       "self-cast, the start point; 0x1 = "\n'
        '                       "target object id in \'target\'; 0x2 "\n'
        '                       "= ground position in \'position\'; "\n'
        '                       "0x4 = spontaneous). The builder "\n'
        '                       "and the session method are "\n'
        '                       "spec-pinned against the Input "\n'
        '                       "handler\'s read sequence "\n'
        '                       "(CAST_REST_RESEARCH.md); the tool "\n'
        '                       "itself is NOT yet live-proven. "')
    table_desc_new = (
        '"selects the target form (0 = "\n'
        '                       "self-cast, the start point; 0x1 = "\n'
        '                       "target object id in \'target\'; 0x2 "\n'
        '                       "= ground position in \'position\'; "\n'
        '                       "0x4 = spontaneous). The builder "\n'
        '                       "and the session method are "\n'
        '                       "spec-pinned against the Input "\n'
        '                       "handler\'s read sequence "\n'
        '                       "(CAST_REST_RESEARCH.md); settled "\n'
        '                       "casts are live-proven (aq5-20 / "\n'
        '                       "aq5-15 executed and spent the "\n'
        '                       "slot). The session holds the cast "\n'
        '                       "until 20 s after in-world entry "\n'
        '                       "(bisected threshold (12, 15] s) "\n'
        '                       "and reports the wait - cast-only, "\n'
        '                       "use / rest / memorize do not wait. "')

    # ---- session.py ----
    s = deployed("session.py")
    require_absent(s, "CAST_SETTLE_SECONDS", "session.py")
    require_present(s, "cast_spell", "session.py")
    s = replace_once(
        s, "class SessionError(Exception):",
        settle_const + "\n\n\nclass SessionError(Exception):",
        "session settle constant")
    old_method = extract_before(
        s,
        "    def cast_spell(self, spell_id: int,",
        "    def memorize_spell(self, spell_id: int, spell_slot: int,",
        "deployed cast_spell")
    s = replace_once(s, old_method, cast_method, "session cast_spell")

    # ---- server.py ----
    v = deployed("server.py")
    require_absent(v, "CAST_SETTLE_SECONDS", "server.py")
    require_absent(v, "waited_s", "server.py")
    old_tool = extract_before(
        v,
        "def tool_player_cast(args):",
        "def _party_object_id(args):",
        "deployed tool_player_cast")
    v = replace_once(v, old_tool, cast_tool, "server tool_player_cast")
    v = replace_once(v, table_desc_old, table_desc_new,
                     "server tool table description")

    write_outputs(out_dir, {"session.py": s, "server.py": v},
                  [deployed_dir], "port_cast_settle.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
