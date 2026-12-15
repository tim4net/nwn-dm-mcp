#!/usr/bin/env python3
"""Drift-aware port of the #39 PlayerUpdate split
(PR #77, merged 2026-12-15) plus its perception-text
witness into the xps-1 deployed nwn-dm-mcp tree.

Why a patch, not a copy: the deployed tree diverges
from repo HEAD in both directions. It carries the
Dec 12 entry-limbo census and the corrected
[0x41][subtype][wire oid] area-object walk the repo
lacks; a wholesale copy would regress both. The
deployed tree also predates the whole rest-retention
chain (2026-12-14): its 0x49 branch records only the
subject oid and scans the remainder for repository
G-records, so a spawn Add bundled after a PlayerUpdate
vanishes with no witness - exactly the #39 blind spot.
This script ports ONLY:

  protocol.py: playerupdate_body_len (verbatim from
               repo) + rest_len/rest_hex/mask/body_len/
               bundled_hex on the player_update record.
  session.py:  object_stream_player_update_samples
               deque (init + reset), sample recording
               in _record_object_stream, and
               stream.player_update_rest_samples in
               perception_snapshot.
  server.py:   _player_update_lines (verbatim) called
               from both perception tools, so the
               bundled witness reaches the text an
               operator actually reads.

Usage: python3 deploy/port_playerupdate_split.py
       <xps1-src-dir> <out-dir>
  <xps1-src-dir> is a local copy of the deployed
  src/nwn_dm_mcp tree (fetch the files from xps-1
  first); <out-dir> receives the patched tree. The
  script asserts every anchor occurs the expected
  number of times and that none of the ported names
  already exist in the deployed files.
"""
import os
import sys


def extract_before(text, start, end_marker, name):
    i = text.find(start)
    if i < 0:
        raise SystemExit(f"extract {name}: start missing")
    j = text.find(end_marker, i + len(start))
    if j < 0:
        raise SystemExit(f"extract {name}: end missing")
    return text[i:j].rstrip("\n")


def replace_n(text, old, new, name, want=1):
    n = text.count(old)
    if n != want:
        raise SystemExit(
            f"replace {name}: anchor occurs {n} times, "
            f"want {want}")
    return text.replace(old, new)


def main():
    repo = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    xps1_dir, out_dir = sys.argv[1], sys.argv[2]

    def repo_src(name):
        with open(os.path.join(
                repo, "src", "nwn_dm_mcp", name)) as f:
            return f.read()

    def xps1_src(name):
        with open(os.path.join(xps1_dir, name)) as f:
            return f.read()

    body_len_fn = extract_before(
        repo_src("protocol.py"),
        "def playerupdate_body_len(rest: bytes):",
        "\ndef parse_object_update(payload: bytes):",
        "playerupdate_body_len")
    lines_helper = extract_before(
        repo_src("server.py"),
        "def _player_update_lines(snap):",
        "\n_REPOSITORY_TAG_LABELS = {",
        "_player_update_lines")

    # ---- protocol.py ----
    p = xps1_src("protocol.py")
    for name in ("playerupdate_body_len", "bundled_hex"):
        assert name not in p, f"protocol already has {name}"
    p = replace_n(
        p,
        "def parse_object_update(payload: bytes):",
        body_len_fn + "\n\n\n"
        "def parse_object_update(payload: bytes):",
        "protocol body_len fn")
    p = replace_n(
        p,
        '        {"kind": "player_update", "object_id",'
        ' "wire_oid"}\n',
        '        {"kind": "player_update", "object_id",\n'
        '         "wire_oid", "rest_len", "rest_hex",\n'
        '         "mask", "body_len", "bundled_hex"}\n'
        '         (rest = PlayerUpdate body PLUS\n'
        '         anything bundled after it in the\n'
        '         same message, retained whole - #39;\n'
        '         bundled_hex is the bytes after the\n'
        '         pinned body, empty for a plain\n'
        '         PlayerUpdate, None when the mask\n'
        '         carries an undecoded group)\n',
        "protocol docstring")
    p = replace_n(
        p,
        "            (wire,) = struct.unpack_from"
        "(\"<I\", body, pos + 1)\n"
        "            records.append({\n"
        "                \"kind\": \"player_update\",\n"
        "                \"object_id\": wire & 0x7FFFFFFF,\n"
        "                \"wire_oid\": wire})\n"
        "            rest = body[pos + 5:end]\n",
        "            (wire,) = struct.unpack_from"
        "(\"<I\", body, pos + 1)\n"
        "            rest = body[pos + 5:end]\n"
        "            body_len = playerupdate_body_len(rest)\n"
        "            records.append({\n"
        "                \"kind\": \"player_update\",\n"
        "                \"object_id\": wire & 0x7FFFFFFF,\n"
        "                \"wire_oid\": wire,\n"
        "                \"rest_len\": len(rest),\n"
        "                \"rest_hex\": rest.hex(),\n"
        "                \"mask\": (struct.unpack_from(\n"
        "                    \"<H\", rest, 0)[0]\n"
        "                    if len(rest) >= 2 else None),\n"
        "                \"body_len\": body_len,\n"
        "                \"bundled_hex\": (\n"
        "                    rest[body_len:].hex()\n"
        "                    if body_len is not None\n"
        "                    else None)})\n",
        "protocol 0x49 branch")

    # ---- session.py ----
    s = xps1_src("session.py")
    for name in ("object_stream_player_update_samples",
                 "player_update_rest_samples"):
        assert name not in s, f"session already has {name}"
    s = replace_n(
        s,
        "        self.object_stream_unparsed_samples = "
        "deque(maxlen=10)\n"
        "        # Latest decoded (5, 1) repository "
        "contents\n",
        "        self.object_stream_unparsed_samples = "
        "deque(maxlen=10)\n"
        "        # Post-PlayerUpdate remainders (#39 "
        "witness):\n"
        "        # last few rest samples with the "
        "body/bundled\n"
        "        # split, so a record bundled after a "
        "0x49 in\n"
        "        # the same (5, 1) is visible in "
        "perception.\n"
        "        self.object_stream_player_update_samples"
        " = \\\n"
        "            deque(maxlen=10)\n"
        "        # Latest decoded (5, 1) repository "
        "contents\n",
        "session samples init+reset", want=2)
    s = replace_n(
        s,
        "                    if rec[\"kind\"] == "
        "\"area_object\":\n",
        "                    if rec[\"kind\"] == "
        "\"player_update\":\n"
        "                        self.\\\n"
        "                            object_stream_player_"
        "update_samples\\\n"
        "                            .append({\n"
        "                                \"received_at\":"
        " now,\n"
        "                                \"object_id\":"
        " rec[\"object_id\"],\n"
        "                                \"rest_len\":"
        " rec.get(\n"
        "                                    \"rest_len\","
        " 0),\n"
        "                                \"rest_hex\":"
        " rec.get(\n"
        "                                    \"rest_hex\","
        " \"\"),\n"
        "                                \"mask\":"
        " rec.get(\"mask\"),\n"
        "                                \"body_len\":"
        " rec.get(\n"
        "                                    \"body_len\"),\n"
        "                                \"bundled_hex\":"
        " rec.get(\n"
        "                                    \"bundled_hex\")})\n"
        "                    if rec[\"kind\"] == "
        "\"area_object\":\n",
        "session record sample")
    s = replace_n(
        s,
        "                for e in "
        "self.object_stream_unparsed_samples]\n"
        "        return {\n",
        "                for e in "
        "self.object_stream_unparsed_samples]\n"
        "            player_update_samples = [{\n"
        "                \"object_id\": e[\"object_id\"],\n"
        "                \"rest_len\": e[\"rest_len\"],\n"
        "                \"rest_hex\": e[\"rest_hex\"],\n"
        "                \"mask\": e.get(\"mask\"),\n"
        "                \"body_len\": e.get(\"body_len\"),\n"
        "                \"bundled_hex\": e.get(\n"
        "                    \"bundled_hex\"),\n"
        "                \"age_s\": round(\n"
        "                    now - e[\"received_at\"], 1)}\n"
        "                for e in\n"
        "                self."
        "object_stream_player_update_samples]\n"
        "        return {\n",
        "session snapshot samples")
    s = replace_n(
        s,
        "                       \"unparsed_tail_samples\":\n"
        "                           unparsed_samples,\n",
        "                       \"unparsed_tail_samples\":\n"
        "                           unparsed_samples,\n"
        "                       \"player_update_rest_samples\":\n"
        "                           player_update_samples,\n",
        "session snapshot stream key")

    # ---- server.py ----
    v = xps1_src("server.py")
    for name in ("_player_update_lines",
                 "player_update_rest_samples"):
        assert name not in v, f"server already has {name}"
    v = replace_n(
        v,
        "\n_REPOSITORY_TAG_LABELS = {",
        "\n\n" + lines_helper +
        "\n\n_REPOSITORY_TAG_LABELS = {",
        "server helper")
    v = replace_n(
        v,
        "    lines.extend(_unparsed_tail_lines(snap))\n",
        "    lines.extend(_unparsed_tail_lines(snap))\n"
        "    lines.extend(_player_update_lines(snap))\n",
        "server perception calls", want=2)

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
