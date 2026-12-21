#!/usr/bin/env python3
"""Drift-aware port of the feedback-id witness from the
repo HEAD into the xps-1 deployed nwn-dm-mcp tree.

Why a patch, not a copy: the deployed tree diverges
from repo HEAD in both directions (INTERACT.md,
Deployment drift). It carries the examine/use session
methods the repo lacks. A wholesale copy would delete
examine() from the deployed tree - and the #6 examine
breakpoint session rides on it. This script ports ONLY
what the feedback witness needs, copied verbatim from
the repo files, and leaves everything else in the
deployed tree untouched.

Scope (2026-12-07 deploy, G1 cast probe #8):
  protocol.py: FEEDBACK_NAMES + parse_feedback_message
               (the deployed tree predates the rest-feedback
               section; session.py's new import needs it.
               parse_cutscene_fade_from_black is NOT ported
               - nothing in this deploy calls it; it rides
               a later sync.)
  session.py:  parse_feedback_message import;
               perception_snapshot server_texts entries
               carry feedback_id (+ feedback_name).
  server.py:   _server_text_line helper; both perception
               tools render [feedback N] on bare-id lines.
The (6, 0x12) refusal path sends feedback 22 with no
printable string, and casts #1-7 were judged on
printable text alone - the id was invisible to every
probe. Cast #8 reads it.

Usage: python3 deploy/port_feedback_witness.py
       <xps1-src-dir> <out-dir>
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
    xps1_dir, out_dir = parse_port_args("port_feedback_witness.py")

    def repo_src(name):
        return read_text(os.path.join(
            repo, "src", "nwn_dm_mcp", name))

    def xps1_src(name):
        return read_text(os.path.join(xps1_dir, name))

    vm_protocol = repo_src("protocol.py")
    vm_session = repo_src("session.py")
    vm_server = repo_src("server.py")

    # ---- extract verbatim spans from the repo ----
    # AST-bounded pieces, not the old banner-to-first-return
    # span (stale marker at HEAD, and it truncated
    # parse_feedback_message at its first return).
    feedback_block = "\n\n\n".join([
        extract_assign(vm_protocol, "FEEDBACK_NAMES"),
        extract_assign(vm_protocol,
                       "PICKPOCKET_PREDICTED_FEEDBACK"),
        extract_assign(vm_protocol, "FEEDBACK_EMPTY_IDS"),
        extract_def(vm_protocol, "_feedback_text"),
        extract_def(vm_protocol, "parse_feedback_message")])
    texts_loop = extract(
        vm_session,
        "        texts = []\n"
        "        for e in server_texts:\n",
        "            texts.append(entry)",
        "snapshot texts loop")
    helper = extract_def(vm_server, "_server_text_line")
    assert_span_names(
        feedback_block,
        {"FEEDBACK_NAMES", "PICKPOCKET_PREDICTED_FEEDBACK",
         "FEEDBACK_EMPTY_IDS", "_feedback_text",
         "parse_feedback_message"}, "feedback block")
    assert_span_names(helper, {"_server_text_line"}, "helper")

    # ---- protocol.py ----
    p = xps1_src("protocol.py")
    for name in ("FEEDBACK_NAMES", "parse_feedback_message",
                 "PICKPOCKET_PREDICTED_FEEDBACK",
                 "FEEDBACK_EMPTY_IDS", "_feedback_text"):
        require_absent(p, name, "protocol.py")
    for name in ("_bytes_like", "_capped_hex"):
        require_present(
            p, name, "protocol.py",
            "sync the protocol byte helpers first "
            "(no port script adds them)")
    p = replace_once(
        p,
        "    out[\"strings\"] = _scan_exo_strings(body)\n"
        "    return out\n"
        "\n"
        "\n"
        "# ------------------------------------------------------------ level-up\n",
        "    out[\"strings\"] = _scan_exo_strings(body)\n"
        "    return out\n"
        "\n"
        "\n"
        + feedback_block + "\n"
        "\n"
        "\n"
        "# ------------------------------------------------------------ level-up\n",
        "protocol feedback block")

    # ---- session.py ----
    s = xps1_src("session.py")
    for name in ("parse_feedback_message", "feedback_id"):
        require_absent(s, name, "session.py")
    for name in ("server_texts", "server_messages"):
        require_present(
            s, name, "session.py",
            "deployed tree must record (18, 0x0b) server "
            "texts first (dm_perception base)")
    s = replace_once(
        s,
        "                       parse_character_list, parse_chat_message,\n"
        "                       parse_frame, parse_object_update,\n",
        "                       parse_character_list, parse_chat_message,\n"
        "                       parse_feedback_message, parse_frame,\n"
        "                       parse_object_update,\n",
        "session import")
    s = replace_once(
        s,
        "        texts = [{\"text\": e[\"text\"],\n"
        "                  \"age_s\": round(now - e[\"received_at\"], 1)}\n"
        "                 for e in server_texts]\n",
        texts_loop + "\n",
        "session snapshot texts")

    # ---- server.py ----
    v = xps1_src("server.py")
    for name in ("_server_text_line", "feedback_id"):
        require_absent(v, name, "server.py")
    v = replace_once(
        v,
        "def tool_dm_chat(args):",
        helper + "\n\n\ndef tool_dm_chat(args):",
        "server helper")
    v = replace_once(
        v,
        "            lines.append(f\"- ({t['age_s']} s ago) {t['text']}\")\n"
        "    else:\n"
        "        lines.append(\"Server texts heard: none yet on this \"\n",
        "            lines.append(_server_text_line(t))\n"
        "    else:\n"
        "        lines.append(\"Server texts heard: none yet on this \"\n",
        "server dm render")
    v = replace_once(
        v,
        "            lines.append(f\"- ({t['age_s']} s ago) {t['text']}\")\n"
        "    lines.append(\n"
        "        f\"Stream: area_loaded_sent=\"\n",
        "            lines.append(_server_text_line(t))\n"
        "    lines.append(\n"
        "        f\"Stream: area_loaded_sent=\"\n",
        "server player render")

    assert_count(v, "_server_text_line(t)", 2,
                 "server render sites")
    write_outputs(out_dir, {"protocol.py": p, "session.py": s, "server.py": v},
                  [xps1_dir, os.path.join(repo, "src", "nwn_dm_mcp")], "port_feedback_witness.py")
    return 0

if __name__ == "__main__":
    sys.exit(main())
