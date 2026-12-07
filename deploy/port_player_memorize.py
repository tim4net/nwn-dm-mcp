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
  <out-dir> receives the patched tree. The script asserts
  every anchor occurs exactly once and that none of the
  ported names already exist in the deployed files.
"""
import os
import sys


def extract(text, start, end, name):
    i = text.find(start)
    if i < 0:
        raise SystemExit(f"extract {name}: start marker missing")
    j = text.find(end, i + len(start))
    if j < 0:
        raise SystemExit(f"extract {name}: end marker missing")
    return text[i:j + len(end)]


def extract_before(text, start, end_marker, name):
    i = text.find(start)
    if i < 0:
        raise SystemExit(f"extract {name}: start marker missing")
    j = text.find(end_marker, i + len(start))
    if j < 0:
        raise SystemExit(f"extract {name}: end marker missing")
    return text[i:j].rstrip("\n")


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

    vm_protocol = repo_src("protocol.py")
    vm_session = repo_src("session.py")
    vm_server = repo_src("server.py")

    # ---- extract verbatim spans from the repo ----
    mem_builder = extract(
        vm_protocol, "def build_input_memorize_spell(",
        'return build_message(0x06, 0x10, body + b"\\x00")',
        "build_input_memorize_spell")
    mem_method = extract_before(
        vm_session, "    def memorize_spell(self, spell_id: int,",
        "    # ------------------------------------------------------------ movement",
        "memorize_spell")
    mem_tool = extract_before(
        vm_server, "def tool_player_memorize(args):",
        "def _party_object_id(args):", "tool_player_memorize")
    table_entry = extract(
        vm_server, '    {\n        "name": "player_memorize",',
        '"handler": tool_player_memorize,\n    },',
        "tool table entry")

    # ---- protocol.py ----
    p = xps1_src("protocol.py")
    for name in ("build_input_memorize_spell",):
        assert name not in p, f"protocol already has {name}"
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
        assert name not in s, f"session already has {name}"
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
        assert name not in v, f"server already has {name}"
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
