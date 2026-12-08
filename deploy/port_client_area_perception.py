#!/usr/bin/env python3
"""Drift-aware port of Glimmer's PR #34 (feat/client-area-perception,
111e8be, draft OPEN) into the xps-1 deployed nwn-dm-mcp tree.

Why a port, not a copy: the deployed tree diverges from repo HEAD
(PR #33 was ported into it by deploy/port_area_loaded_reanswer.py
and lives only there), and PR #34 is a draft off a branch stacked
on #33 - it is not merged anywhere. A wholesale copy would clobber
the deployed tree's own divergences. This script ports ONLY what
the (4, 1) client-area perception needs - the three source changes,
copied verbatim from the PR diff (read via `gh pr diff 34`, NOT
fetched: the 05:35 session's fetch route needs Tim's plain-words
clear) - and leaves everything else untouched. Deliberately NOT
ported: PLAYER.md (docs ride the merge) and the new test file
(tests/test_client_area_parse.py - copied verbatim into the
verification tree separately, see below).

Scope (2026-12-08 deploy, G1 deployed-tree sync):
  protocol.py: parse_client_area + the (4, 1) layout comment,
               inserted after parse_feedback_message.
  server.py: _area_line helper + one call in each of
             tool_dm_perception / tool_player_perception.
  session.py: parse_client_area import; current_area +
              client_area_messages fields (__init__ + connect);
              _record_client_area recorder; perception_snapshot
              docstring + area fields; both _handle_data_payload
              recorders call it; status() area fields.
  NOT ported: PLAYER.md (docs ride the merge).

Usage: python3 deploy/port_client_area_perception.py <src-dir>
       <out-dir>
  <src-dir> holds the deployed session.py, protocol.py and
  server.py (fetch them from xps-1 first); <out-dir> receives
  the patched files. The script asserts every anchor occurs
  exactly once against the DEPLOYED text (which carries the
  #33 port - anchors were verified against it, not the repo
  copy). Verify after: copy the local repo to a temp tree,
  replace its three src files with the outputs, add
  tests/test_client_area_parse.py verbatim from the diff, and
  run the suite (expect 38/38).
"""
import os
import sys


def replace_once(text, old, new, name):
    n = text.count(old)
    if n != 1:
        raise SystemExit(
            "port %s: anchor occurs %d times, want exactly 1" % (name, n))
    return text.replace(old, new)


CURRENT_AREA_BLOCK = (
    "        # Current area from the latest (4, 1) ClientArea\n"
    "        # (parse_client_area + received_at), or None before\n"
    "        # the first one. Latest wins unconditionally: entry\n"
    "        # can carry two (pre-restore, then restore area),\n"
    "        # and each cross-area transition announces the new\n"
    "        # area - latching the first would strand the seat\n"
    "        # reporting a stale area (run #94 T3, 2026-12-08).\n"
    "        self.current_area = None\n"
    "        self.client_area_messages = 0\n")

CLIENT_AREA_PARSER = (
    "# ------------------------------------------------------------ client area\n"
    "#\n"
    "# (4, 1) ClientArea: the server's area-transition announce,\n"
    "# decoded from the run #94 T3 probe bodies (INTERACT.md\n"
    "# pass 30, 2026-12-08). Body layout, offsets from the body\n"
    "# start (after the 7-byte frame header):\n"
    "#   +0   DWORD, unpinned (0x56 in the Hall body, 0x40 in\n"
    "#        the Square/South bodies)\n"
    "#   +4   FLOAT x, +8 FLOAT y, +12 FLOAT z - the landing\n"
    "#        position (matched the bridge jump targets)\n"
    "#   +16  FLOAT facing\n"
    "#   +20  DWORD oid-ish (0x80001987 / 0x80004c97 /\n"
    "#        0x800050eb in the three bodies; likely the area\n"
    "#        OID, unpinned)\n"
    "#   +24  area resref, 16-byte NUL-padded field\n"
    "#        (dmfi_start_area / riverthrowvillag /\n"
    "#        sheninfarmsnorth)\n"
    "#   +40  display name as a CExoString: DWORD length +\n"
    "#        bytes (\"Port Chene - Market Square\" etc.)\n"
    "# The message arrives on entry and once per cross-area\n"
    "# transition; entry can carry TWO (the pre-restore area,\n"
    "# then the restore area), so the latest one is current.\n"
    "\n"
    "\n"
    "def parse_client_area(body: bytes):\n"
    "    \"\"\"Parse one (4, 1) ClientArea body (message body only,\n"
    "    without the 7-byte frame header). Returns None when the\n"
    "    body is too short to hold the resref field or the\n"
    "    resref is not printable ASCII - a truncated or alien\n"
    "    body must not invent an area. The display name is\n"
    "    best-effort: a name length running past the body\n"
    "    yields name=None, the resref still stands.\"\"\"\n"
    "    if len(body) < 40:\n"
    "        return None\n"
    "    resref = body[24:40].split(b\"\\x00\", 1)[0]\n"
    "    if not resref or any(b < 0x20 or b >= 0x7F\n"
    "                         for b in resref):\n"
    "        return None\n"
    "    name = None\n"
    "    if len(body) >= 44:\n"
    "        ln = int.from_bytes(body[40:44], \"little\")\n"
    "        if 0 < ln <= len(body) - 44:\n"
    "            name = body[44:44 + ln].decode(\n"
    "                \"utf-8\", \"replace\")\n"
    "    x, y, z, facing = struct.unpack_from(\"<ffff\", body, 4)\n"
    "    return {\n"
    "        \"resref\": resref.decode(\"ascii\"),\n"
    "        \"name\": name,\n"
    "        \"position\": [x, y, z],\n"
    "        \"facing\": facing,\n"
    "        \"area_oid\": int.from_bytes(body[20:24], \"little\"),\n"
    "        \"header_dword\": int.from_bytes(body[0:4], \"little\"),\n"
    "    }\n")

RECORDER = (
    "    def _record_client_area(self, payload: bytes):\n"
    "        \"\"\"Record (4, 1) ClientArea announces into\n"
    "        self.current_area (latest wins - see the field's\n"
    "        note in __init__). Bodies the parser rejects are\n"
    "        counted but never replace a known area: a truncated\n"
    "        announce must not blank perception back to\n"
    "        'unknown'.\"\"\"\n"
    "        for off, d, maj, mino, total in _walk_messages(payload):\n"
    "            if d != 0x50 or (maj, mino) != (0x04, 0x01):\n"
    "                continue\n"
    "            parsed = parse_client_area(\n"
    "                payload[off + 7:off + total])\n"
    "            with self._state_lock:\n"
    "                self.client_area_messages += 1\n"
    "                if parsed is not None:\n"
    "                    parsed[\"received_at\"] = time.time()\n"
    "                    self.current_area = parsed\n")

AREA_LINE = (
    "def _area_line(snap):\n"
    "    \"\"\"One current-area line for the perception tools,\n"
    "    from the latest (4, 1) ClientArea announce. No\n"
    "    announce yet reads as unknown - honestly, not as a\n"
    "    guessed area.\"\"\"\n"
    "    area = snap.get(\"area\")\n"
    "    if not area:\n"
    "        return (\"Current area: unknown (no (4, 1) \"\n"
    "                \"ClientArea announce heard yet).\")\n"
    "    name = area.get(\"name\")\n"
    "    label = f\"{name} ({area['resref']})\" if name \\\n"
    "        else area[\"resref\"]\n"
    "    x, y, z = area[\"position\"]\n"
    "    return (f\"Current area: {label}, landing \"\n"
    "            f\"({x}, {y}, {z}), announced \"\n"
    "            f\"{area['age_s']} s ago.\")\n")


def port_protocol(text):
    # P-protocol: parse_client_area after parse_feedback_message.
    return replace_once(text,
        "    return out\n"
        "\n"
        "\n"
        "def parse_cutscene_fade_from_black(body: bytes):",
        "    return out\n"
        "\n"
        "\n" + CLIENT_AREA_PARSER +
        "\n"
        "def parse_cutscene_fade_from_black(body: bytes):",
        "protocol parse_client_area")


def port_server(text):
    # S1: _area_line helper before _server_text_line.
    text = replace_once(text,
        "def _server_text_line(t):",
        AREA_LINE + "\n\ndef _server_text_line(t):",
        "server _area_line")
    # S2: DM perception renders the area line.
    text = replace_once(text,
        "        \"The DM session has no own position on the wire - \"\n"
        "        \"positions below are other creatures', or \"\n"
        "        \"speakers' at the moment they spoke.\")\n"
        "    lines.append(f\"Characters in-world \"",
        "        \"The DM session has no own position on the wire - \"\n"
        "        \"positions below are other creatures', or \"\n"
        "        \"speakers' at the moment they spoke.\")\n"
        "    lines.append(_area_line(snap))\n"
        "    lines.append(f\"Characters in-world \"",
        "server dm perception area line")
    # S3: player perception renders the area line.
    text = replace_once(text,
        "        \"is read from the module location record when a \"\n"
        "        \"world DB is configured.\")\n"
        "    lines.append(f\"Characters in-world \"",
        "        \"is read from the module location record when a \"\n"
        "        \"world DB is configured.\")\n"
        "    lines.append(_area_line(snap))\n"
        "    lines.append(f\"Characters in-world \"",
        "server player perception area line")
    return text


def port_session(text):
    # P1: import parse_client_area (alphabetical: after
    # parse_chat_message, before parse_examine_reply).
    text = replace_once(text,
        "                       parse_character_list, parse_chat_message,\n"
        "                       parse_examine_reply,",
        "                       parse_character_list, parse_chat_message,\n"
        "                       parse_client_area,\n"
        "                       parse_examine_reply,",
        "session import")
    # P2: current_area fields in __init__ (after the #33
    # area_loaded_answers block, before the Seat-event note).
    text = replace_once(text,
        "        self.area_loaded_answers = 0\n"
        "        # Seat event emission (events.py): when configured,",
        "        self.area_loaded_answers = 0\n"
        + CURRENT_AREA_BLOCK +
        "        # Seat event emission (events.py): when configured,",
        "session __init__ current_area")
    # P3: current_area fields in connect() (after the #33
    # block, before selected_character).
    text = replace_once(text,
        "        self.area_loaded_answers = 0\n"
        "        self.selected_character = None",
        "        self.area_loaded_answers = 0\n"
        + CURRENT_AREA_BLOCK +
        "        self.selected_character = None",
        "session connect current_area")
    # P4: _record_client_area after _record_server_messages.
    text = replace_once(text,
        "            elif (maj, mino) == (0x36, 0x02):\n"
        "                with self._state_lock:\n"
        "                    self.stream_ticks += 1\n"
        "\n"
        "    def _record_object_stream(self, payload: bytes):",
        "            elif (maj, mino) == (0x36, 0x02):\n"
        "                with self._state_lock:\n"
        "                    self.stream_ticks += 1\n"
        "\n" + RECORDER +
        "\n"
        "    def _record_object_stream(self, payload: bytes):",
        "session recorder")
    # P5: perception_snapshot docstring - the (4, 1) is parsed.
    text = replace_once(text,
        "        saw them was wrong. NOT delivered: a continuous\n"
        "        position feed and any own-position stream.\"\"\"",
        "        saw them was wrong. The (4, 1) is parsed\n"
        "        (parse_client_area, pass 30) and surfaces as\n"
        "        `area`: the seat's current area resref + display\n"
        "        name + landing position, latest announce wins.\n"
        "        NOT delivered: a continuous position feed and any\n"
        "        own-position stream.\"\"\"",
        "session perception docstring")
    # P6: perception_snapshot reads current_area under the lock.
    text = replace_once(text,
        "            area_loaded = self._area_loaded_sent",
        "            area_loaded = self._area_loaded_sent\n"
        "            area = (dict(self.current_area)\n"
        "                    if self.current_area else None)\n"
        "            area_messages = self.client_area_messages",
        "session perception area read")
    # P7a: perception_snapshot return dict gains "area".
    text = replace_once(text,
        "            \"own\": {\"name\": own_name,\n"
        "                    \"resref\": self.selected_character,\n"
        "                    \"object_id\": own_oid},\n"
        "            \"characters\": self.roster_snapshot(),",
        "            \"own\": {\"name\": own_name,\n"
        "                    \"resref\": self.selected_character,\n"
        "                    \"object_id\": own_oid},\n"
        "            \"area\": (\n"
        "                {\"resref\": area[\"resref\"],\n"
        "                 \"name\": area[\"name\"],\n"
        "                 \"position\": [round(v, 2)\n"
        "                              for v in area[\"position\"]],\n"
        "                 \"facing\": round(area[\"facing\"], 3),\n"
        "                 \"area_oid\": area[\"area_oid\"],\n"
        "                 \"age_s\": round(now - area[\"received_at\"], 1)}\n"
        "                if area else None),\n"
        "            \"characters\": self.roster_snapshot(),",
        "session perception area dict")
    # P7b: perception_snapshot stream gains the (4, 1) count.
    text = replace_once(text,
        "            \"stream\": {\"area_loaded_sent\": area_loaded,\n"
        "                       \"ticks_54_2\": ticks,\n"
        "                       \"object_messages_5_1\": stream_messages,",
        "            \"stream\": {\"area_loaded_sent\": area_loaded,\n"
        "                       \"ticks_54_2\": ticks,\n"
        "                       \"object_messages_5_1\": stream_messages,\n"
        "                       \"client_area_messages_4_1\":\n"
        "                           area_messages,",
        "session perception stream count")
    # P8: PlayerSession handler records (4, 1) (distinguished
    # by the entry-confirmation comment that follows).
    text = replace_once(text,
        "        self._record_server_messages(payload)\n"
        "        self._record_object_stream(payload)\n"
        "        # The entry confirmation is a bare 3-byte message",
        "        self._record_server_messages(payload)\n"
        "        self._record_client_area(payload)\n"
        "        self._record_object_stream(payload)\n"
        "        # The entry confirmation is a bare 3-byte message",
        "session player handler records area")
    # P9: DM handler records (4, 1) (distinguished by the
    # _record_levelup that follows).
    text = replace_once(text,
        "        self._record_server_messages(payload)\n"
        "        self._record_object_stream(payload)\n"
        "        self._record_levelup(payload)",
        "        self._record_server_messages(payload)\n"
        "        self._record_client_area(payload)\n"
        "        self._record_object_stream(payload)\n"
        "        self._record_levelup(payload)",
        "session dm handler records area")
    # P10: status() gains the area fields.
    text = replace_once(text,
        "        st[\"module_loaded_sent\"] = self._module_loaded_sent\n"
        "        st[\"seat_events\"] = (self.event_sink.stats()",
        "        st[\"module_loaded_sent\"] = self._module_loaded_sent\n"
        "        with self._state_lock:\n"
        "            area = self.current_area\n"
        "        st[\"area\"] = (\n"
        "            {\"resref\": area[\"resref\"], \"name\": area[\"name\"]}\n"
        "            if area else None)\n"
        "        st[\"client_area_messages\"] = self.client_area_messages\n"
        "        st[\"seat_events\"] = (self.event_sink.stats()",
        "session status area")
    return text


def main():
    src_dir, out_dir = sys.argv[1], sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    jobs = [
        ("protocol.py", port_protocol),
        ("server.py", port_server),
        ("session.py", port_session),
    ]
    for name, fn in jobs:
        with open(os.path.join(src_dir, name)) as f:
            text = f.read()
        text = fn(text)
        with open(os.path.join(out_dir, name), "w") as f:
            f.write(text)
        print("ported %s" % name)


if __name__ == "__main__":
    main()
