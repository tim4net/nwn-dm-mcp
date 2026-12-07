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
  receives the patched tree. The script asserts every
  anchor occurs exactly once and that the settle code
  is not already present.
"""
import os
import subprocess
import sys


def branch_src(name):
    out = subprocess.run(
        ["git", "show",
         "origin/feat/cast-settle-wait:src/nwn_dm_mcp/" + name],
        capture_output=True, text=True, check=True)
    return out.stdout


def extract(text, start, end, name):
    i = text.find(start)
    if i < 0:
        raise SystemExit("extract %s: start marker missing" % name)
    j = text.find(end, i + len(start))
    if j < 0:
        raise SystemExit("extract %s: end marker missing" % name)
    return text[i:j + len(end)]


def extract_before(text, start, end_marker, name):
    i = text.find(start)
    if i < 0:
        raise SystemExit("extract %s: start marker missing" % name)
    j = text.find(end_marker, i + len(start))
    if j < 0:
        raise SystemExit("extract %s: end marker missing" % name)
    return text[i:j].rstrip("\n")


def replace_once(text, old, new, name):
    n = text.count(old)
    if n != 1:
        raise SystemExit(
            "replace %s: anchor occurs %d times, want 1" % (name, n))
    return text.replace(old, new)


def main():
    deployed_dir, out_dir = sys.argv[1], sys.argv[2]

    def deployed(name):
        with open(os.path.join(deployed_dir, name)) as f:
            return f.read()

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
    assert "CAST_SETTLE_SECONDS" not in s, "session already has settle"
    assert "def cast_spell" in s, "session lacks cast_spell"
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
    assert "CAST_SETTLE_SECONDS" not in v, "server already has settle"
    assert "waited_s" not in v, "server already reports settle"
    old_tool = extract_before(
        v,
        "def tool_player_cast(args):",
        "def _party_object_id(args):",
        "deployed tool_player_cast")
    v = replace_once(v, old_tool, cast_tool, "server tool_player_cast")
    v = replace_once(v, table_desc_old, table_desc_new,
                     "server tool table description")

    os.makedirs(out_dir, exist_ok=True)
    for name, text in (("session.py", s), ("server.py", v)):
        with open(os.path.join(out_dir, name), "w") as f:
            f.write(text)
    print("patched: session.py server.py -> " + out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
