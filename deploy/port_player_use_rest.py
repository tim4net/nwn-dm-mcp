#!/usr/bin/env python3
"""Drift-aware port of player_use / player_rest from the repo
HEAD into the xps-1 deployed nwn-dm-mcp tree.

Why a patch, not a copy: the deployed tree diverges from
repo HEAD in both directions (INTERACT.md, Deployment
drift). It carries the examine/use session methods the
repo lacks, and it lacks rest() / build_input_rest /
use_object_witnessed / the two tools. A wholesale copy
would delete examine() from the deployed tree - and the
#6 examine breakpoint session rides on it. This script
ports ONLY what player_use and player_rest need, copied
verbatim from the repo files, and leaves everything else
in the deployed tree untouched.

Scope (2026-12-06 deploy, Glimmer gate order #1):
  protocol.py: build_input_rest() + a rest-only header.
  session.py:  build_input_rest import; object_update_events
               init (x2) + witness recording in
               _record_object_stream; _own_object_id();
               use_object_witnessed(); rest().
  server.py:   docstring tool list; _USE_FORMS +
               tool_player_use + tool_player_rest;
               player_use + player_rest tool-table entries.
Deliberately NOT ported: the chat since_seq changes, the
cast builders / cast_spell (the cast probe is a separate
gate with its own deploy), the short-form chat receive
parsing. Those ride a later sync.

Usage: python3 deploy/port_player_use_rest.py <xps1-src-dir>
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
    xps1_dir, out_dir = parse_port_args("port_player_use_rest.py")

    def repo_src(name):
        return read_text(os.path.join(
            repo, "src", "nwn_dm_mcp", name))

    def xps1_src(name):
        return read_text(os.path.join(xps1_dir, name))

    vm_protocol = repo_src("protocol.py")
    vm_session = repo_src("session.py")
    vm_server = repo_src("server.py")

    # ---- extract verbatim spans from the repo ----
    rest_builder = extract_def(vm_protocol, "build_input_rest")
    witness_init = extract(
        vm_session,
        "# Recent (5, 1) UpdateObject records carrying a",
        "self.object_update_events = deque(maxlen=100)",
        "witness init")
    witness_block = extract(
        vm_session,
        "# Witness events for the interaction verbs:",
        '"oids": oids})',
        "witness block")
    own_oid = extract_def(vm_session, "_own_object_id")
    use_witnessed = extract_def(vm_session,
                                "use_object_witnessed")
    rest_method = extract_def(vm_session, "rest")
    use_forms = extract(
        vm_server, "#: player_use bit forms:",
        '"close_inventory": 0xB0}', "use forms")
    use_rest_tools = (use_forms + "\n\n\n"
                      + extract_def(vm_server,
                                    "tool_player_use")
                      + "\n\n\n"
                      + extract_def(vm_server,
                                    "tool_player_rest"))
    use_entry = extract(
        vm_server, '    {\n        "name": "player_use",',
        '"handler": tool_player_use,\n    },',
        "player_use table entry")
    rest_entry = extract(
        vm_server, '    {\n        "name": "player_rest",',
        '"handler": tool_player_rest,\n    },',
        "player_rest table entry")
    table_entries = use_entry + "\n" + rest_entry
    assert_span_names(rest_builder, {"build_input_rest"},
                      "builder")
    assert_span_names(own_oid, {"_own_object_id"}, "own oid")
    assert_span_names(use_witnessed,
                      {"use_object_witnessed"}, "witnessed")
    assert_span_names(rest_method, {"rest"}, "rest method")
    assert_span_names(use_rest_tools,
                      {"_USE_FORMS", "tool_player_use",
                       "tool_player_rest"}, "use/rest tools")
    assert_span_names(use_entry, {"player_use"}, "use entry")
    assert_span_names(rest_entry, {"player_rest"}, "rest entry")

    # ---- protocol.py ----
    p = xps1_src("protocol.py")
    for name in ("build_input_rest", "CAST_FLAG_HAS_TARGET"):
        require_absent(p, name, "protocol.py")
    rest_header = (
        "# ------------------------------------------------------- input / rest\n"
        "#\n"
        "# The resting lane (CAST_REST_RESEARCH.md): the same\n"
        "# Input dispatcher (HandlePlayerToServerInputMessage\n"
        "# @0x6655b0), same family rules - length-fielded form\n"
        "# with the trailing zero byte, overflow/underflow gate.\n"
        "# Rest is LIVE-PROVEN (2026-12-06 probe: both the\n"
        "# length-fielded form below and the bare b\"p\\\\x06\\\\x0d\"\n"
        "# drew \"You have begun to rest\" from the spike).\n"
        "\n\n")
    p = replace_once(
        p,
        '                         + b"\\x00")\n\n\n'
        '#: ExamineGui reply kinds by minor',
        '                         + b"\\x00")\n\n\n'
        + rest_header + rest_builder + '\n\n\n'
        '#: ExamineGui reply kinds by minor',
        "protocol rest builder")

    # ---- session.py ----
    s = xps1_src("session.py")
    for name in ("use_object_witnessed", "object_update_events",
                 "_own_object_id", "build_input_rest"):
        require_absent(s, name, "session.py")
    for name in ("build_input_examine",
                 "build_input_use_object"):
        require_present(
            s, name, "session.py",
            "deployed tree must carry the examine/use base "
            "first (no port script adds it)")
    s = replace_once(
        s,
        "import os\nimport queue\nimport socket\nimport threading\n",
        "import os\nimport queue\nimport socket\nimport struct\n"
        "import threading\n",
        "session struct import")
    s = replace_once(
        s,
        "                       build_input_examine,\n",
        "                       build_input_examine,\n"
        "                       build_input_rest,\n",
        "session import")
    s = replace_once(
        s,
        "        self.object_stream = {}\n"
        "        self.object_stream_messages = 0\n"
        "        # Post-AreaLoaded housekeeping ticks",
        "        self.object_stream = {}\n"
        "        self.object_stream_messages = 0\n"
        + witness_init + "\n"
        "        # Post-AreaLoaded housekeeping ticks",
        "session witness init")
    s = replace_once(
        s,
        "        self.object_stream = {}\n"
        "        self.object_stream_messages = 0\n"
        "        self.stream_ticks = 0",
        "        self.object_stream = {}\n"
        "        self.object_stream_messages = 0\n"
        "        self.object_update_events = deque(maxlen=100)\n"
        "        self.stream_ticks = 0",
        "session witness reset")
    s = replace_once(
        s,
        '                    entry["seen_at"] = now\n'
        '                    entry["updates"] += 1\n'
        "\n"
        "    def object_stream_snapshot",
        '                    entry["seen_at"] = now\n'
        '                    entry["updates"] += 1\n'
        + witness_block + "\n"
        "\n"
        "    def object_stream_snapshot",
        "session witness recording")
    s = replace_once(
        s,
        '        entries.sort(key=lambda e: -e["object_id"])\n'
        "        return entries\n"
        "\n"
        "    def perception_snapshot",
        '        entries.sort(key=lambda e: -e["object_id"])\n'
        "        return entries\n"
        "\n"
        + own_oid + "\n"
        "\n"
        "    def perception_snapshot",
        "session _own_object_id")
    s = replace_once(
        s,
        "            build_input_use_object(object_id, bit_byte))\n"
        "\n"
        "    def change_door_state",
        "            build_input_use_object(object_id, bit_byte))\n"
        "\n"
        + use_witnessed + "\n"
        "\n"
        "    def change_door_state",
        "session use_object_witnessed")
    s = replace_once(
        s,
        "            build_input_change_door_state(object_id, animation))\n"
        "\n"
        "    # ------------------------------------------------------------ movement",
        "            build_input_change_door_state(object_id, animation))\n"
        "\n"
        "    # ------------------------------------------------------------ rest\n"
        "\n"
        + rest_method + "\n"
        "\n"
        "    # ------------------------------------------------------------ movement",
        "session rest")

    # ---- server.py ----
    v = xps1_src("server.py")
    for name in ("tool_player_use", "tool_player_rest",
                 "_USE_FORMS",
                 '"player_use"', '"player_rest"'):
        require_absent(v, name, "server.py")
    require_present(v, "tool_player_accept", "server.py",
                    "deployed tree must carry player_accept "
                    "first (no port script adds it)")
    v = replace_once(
        v,
        "player_chat, player_invite,\n"
        "                            player_accept\n",
        "player_chat, player_invite,\n"
        "                            player_accept, player_use,\n"
        "                            player_rest\n",
        "server docstring")
    v = replace_once(
        v,
        "def _party_object_id(args):",
        use_rest_tools + "\n\n\ndef _party_object_id(args):",
        "server use/rest tools")
    v = replace_once(
        v,
        '        "handler": tool_player_accept,\n    },\n]',
        '        "handler": tool_player_accept,\n    },\n'
        + table_entries + "\n]",
        "server tool table")

    assert_tool_entry(v, "player_use", "tool_player_use")
    assert_tool_entry(v, "player_rest", "tool_player_rest")
    write_outputs(out_dir, {"protocol.py": p, "session.py": s, "server.py": v},
                  [xps1_dir, os.path.join(repo, "src", "nwn_dm_mcp")], "port_player_use_rest.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
