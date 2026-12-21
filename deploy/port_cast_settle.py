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

# Pinned source identity (#417 class 3): PR #25 at this
# exact commit, read from this script repo regardless of
# cwd. A moved/unfetched ref refuses by name.
PINNED_COMMIT = "4c77ce11adedebf7d3bb28f8c52ebd4dbac36c67"
PINNED_REF = "origin/feat/cast-settle-wait"


def _repo_dir():
    return os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))


def _git(args, what):
    out = subprocess.run(["git"] + args, cwd=_repo_dir(),
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(
            "port refused: " + what + " failed in "
            + _repo_dir() + ": "
            + (out.stderr.strip() or "git error"))
    return out.stdout


def branch_src(name):
    got = _git(["rev-parse", "--verify",
                PINNED_REF + "^{commit}"],
               "resolving " + PINNED_REF).strip()
    if got != PINNED_COMMIT:
        raise SystemExit(
            "port refused: " + PINNED_REF + " is at " + got
            + ", pinned source is " + PINNED_COMMIT
            + "; fetch or re-pin deliberately")
    return _git(["show", PINNED_COMMIT
                 + ":src/nwn_dm_mcp/" + name],
                "reading " + name + " at pinned commit")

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
    cast_method = extract_def(b_session, "cast_spell")
    cast_tool = extract_def(b_server, "tool_player_cast")
    assert_span_names(cast_method, {"cast_spell"}, "method")
    assert_span_names(cast_tool, {"tool_player_cast"}, "tool")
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
    require_absent(s, "waited_s", "session.py")
    require_present(s, "cast_spell", "session.py",
                    "run port_player_cast.py first")
    s = replace_once(
        s, "class SessionError(Exception):",
        settle_const + "\n\n\nclass SessionError(Exception):",
        "session settle constant")
    old_method = extract_def(s, "cast_spell",
                             "deployed cast_spell")
    s = replace_once(s, old_method, cast_method, "session cast_spell")

    # ---- server.py ----
    v = deployed("server.py")
    # waited_s is what this port puts in server.py; the old
    # CAST_SETTLE_SECONDS server guard was dead (the constant
    # lands in session.py only).
    require_absent(v, "waited_s", "server.py")
    require_present(v, "tool_player_cast", "server.py",
                    "run port_player_cast.py first")
    old_tool = extract_def(v, "tool_player_cast",
                           "deployed tool_player_cast")
    v = replace_once(v, old_tool, cast_tool, "server tool_player_cast")
    v = replace_once(v, table_desc_old, table_desc_new,
                     "server tool table description")

    assert_count(v, "waited_s", 1, "server settle report")
    assert_count(s, "CAST_SETTLE_SECONDS", 3,
                 "session settle constant + use")
    write_outputs(out_dir, {"session.py": s, "server.py": v},
                  [deployed_dir], "port_cast_settle.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
