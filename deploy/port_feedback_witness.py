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
    feedback_block = extract(
        vm_protocol,
        "# Feedback ids observed in the ctrl2 census, named from",
        "    return out",
        "feedback block")
    texts_loop = extract(
        vm_session,
        "        texts = []\n",
        "            texts.append(entry)",
        "snapshot texts loop")
    helper = extract_before(
        vm_server, "def _server_text_line(t):",
        "def tool_dm_chat(args):", "server text helper")

    # ---- protocol.py ----
    p = xps1_src("protocol.py")
    for name in ("FEEDBACK_NAMES", "parse_feedback_message"):
        assert name not in p, f"protocol already has {name}"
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
        assert name not in s, f"session already has {name}"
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
        assert name not in v, f"server already has {name}"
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
