#!/usr/bin/env python3
"""Drift-aware port of Glimmer's PR #33 (feat/area-loaded-reanswer,
6ec8c48, draft OPEN) into the xps-1 deployed nwn-dm-mcp tree.

Why a port, not a copy: the deployed tree diverges from repo HEAD
in both directions (INTERACT.md, Deployment drift), and PR #33 is
a draft off origin/main - it is not merged anywhere. A wholesale
copy would clobber the deployed tree's own divergences. This
script ports ONLY what the (4,3) re-answer needs - the session.py
change, copied verbatim from the PR diff (read via `gh pr diff
33`, NOT fetched: the 05:35 session's fetch route needs Tim's
plain-words clear) - and leaves everything else untouched.
Deliberately NOT ported: PLAYER.md (docs ride the merge) and the
test change (verified separately in the temp tree, see below).

Scope (2026-12-08 deploy, G1/G2 T3 re-run):
  session.py: area_loaded_answers counter (init + connect);
              perception_snapshot docstring correction;
              PlayerSession docstring commit-rule paragraph;
              (4,1) -> _answer_area_loaded() branch in
              PlayerSession._handle_data_payload, gated on
              _area_loaded_sent (entry (4,1) never answers
              early); _answer_area_loaded() shared by the
              entry _tick answer and every post-entry
              re-answer; status() reports area_loaded_answers;
              AREA_LOADED / MODULE_LOADED comment updates.

Usage: python3 deploy/port_area_loaded_reanswer.py <src-session.py>
       <out-session.py>
  <src-session.py> is the deployed session.py (fetch it from
  xps-1 first and md5-check it against the repo copy);
  <out-session.py> receives the patched file. The script asserts
  every anchor occurs exactly once.
"""
import os
import sys


def replace_once(text, old, new, name):
    n = text.count(old)
    if n != 1:
        raise SystemExit(
            "port %s: anchor occurs %d times, want exactly 1" % (name, n))
    return text.replace(old, new)


def main():
    src, out = sys.argv[1], sys.argv[2]
    with open(src) as f:
        text = f.read()

    # E1: counter in DMSession.__init__.
    text = replace_once(text,
        "        self.stream_ticks = 0\n"
        "        self._area_loaded_sent = False\n"
        "        # Seat event emission (events.py): when configured,",
        "        self.stream_ticks = 0\n"
        "        self._area_loaded_sent = False\n"
        "        # (4, 3) AreaLoaded answers sent this connection:\n"
        "        # the scheduled entry answer plus one re-answer\n"
        "        # per post-entry (4, 1) ClientArea (PlayerSession).\n"
        "        self.area_loaded_answers = 0\n"
        "        # Seat event emission (events.py): when configured,",
        "E1 counter init")

    # E2: counter in DMSession.connect.
    text = replace_once(text,
        "        self.stream_ticks = 0\n"
        "        self._area_loaded_sent = False\n"
        "        self.selected_character = None",
        "        self.stream_ticks = 0\n"
        "        self._area_loaded_sent = False\n"
        "        # (4, 3) AreaLoaded answers sent this connection:\n"
        "        # the scheduled entry answer plus one re-answer\n"
        "        # per post-entry (4, 1) ClientArea (PlayerSession).\n"
        "        self.area_loaded_answers = 0\n"
        "        self.selected_character = None",
        "E2 counter connect")

    # E3: perception_snapshot docstring - (3,1)/(4,1) DO arrive.
    text = replace_once(text,
        "        NOT delivered on this build: (3, 1) ModuleInfo or\n"
        "        (4, 1) ClientArea (the real client's module-load\n"
        "        phase owns those), a continuous position feed, and\n"
        "        any own-position stream.\"\"\"",
        "        (3, 1) ModuleInfo and (4, 1) ClientArea DO arrive\n"
        "        on this build (census 2026-12-08: one (3, 1) and\n"
        "        three (4, 1) in a single session - entry, then one\n"
        "        per cross-area jump); an earlier census that never\n"
        "        saw them was wrong. NOT delivered: a continuous\n"
        "        position feed and any own-position stream.\"\"\"",
        "E3 perception docstring")

    # E4: PlayerSession docstring - commit rule is per-transition.
    text = replace_once(text,
        "    the restore fired.\n"
        "\n"
        "    A player session may legitimately remain in the",
        "    the restore fired. The same commit rule applies to\n"
        "    every later area transition: a cross-area jump (bridge\n"
        "    move, script jump, post-restore) leaves the creature\n"
        "    area-less - saves skip, the location row does not\n"
        "    follow - until the client re-answers (4, 3). The\n"
        "    server announces each transition with a (4, 1)\n"
        "    ClientArea, so once the entry answer has gone out,\n"
        "    every subsequent (4, 1) gets a fresh (4, 3) re-answer\n"
        "    (proven live 2026-12-08, run #94 T3 probe: row and\n"
        "    saves followed each jump only after the re-answer).\n"
        "    A (4, 1) arriving before the entry answer does not\n"
        "    trigger an early answer; the scheduled +14 s answer\n"
        "    covers it.\n"
        "\n"
        "    A player session may legitimately remain in the",
        "E4 PlayerSession docstring")

    # E5: (4,1) re-answer branch in PlayerSession._handle_data_payload.
    # The DM session's loop shares the (0x11, 0x02) line, so the
    # anchor runs through the PlayerSession-only following lines
    # (chars = parse_character_list directly, no _list_received).
    text = replace_once(text,
        "        for off, d, maj, mino, total in _walk_messages(payload):\n"
        "            if d != 0x50:\n"
        "                continue\n"
        "            if (maj, mino) == (0x11, 0x02) and not self._ifo_sent:\n"
        "                chars = parse_character_list(\n"
        "                    payload[off:off + total])",
        "        for off, d, maj, mino, total in _walk_messages(payload):\n"
        "            if d != 0x50:\n"
        "                continue\n"
        "            if (maj, mino) == (0x04, 0x01) \\\n"
        "                    and self._area_loaded_sent:\n"
        "                # Post-entry area transition (cross-area jump\n"
        "                # or post-restore): the transition commits\n"
        "                # only when the client re-answers (4, 3)\n"
        "                # AreaLoaded, exactly as the entry restore\n"
        "                # jump commits on the scheduled answer. Answer\n"
        "                # EVERY post-entry (4, 1), not just post-jump\n"
        "                # ones. Before the entry answer this is the\n"
        "                # entry (4, 1) itself - answering it early\n"
        "                # leaves the creature un-placed, so the\n"
        "                # scheduled +14 s answer covers it instead.\n"
        "                self._answer_area_loaded()\n"
        "            if (maj, mino) == (0x11, 0x02) and not self._ifo_sent:\n"
        "                chars = parse_character_list(\n"
        "                    payload[off:off + total])",
        "E5 (4,1) re-answer branch")

    # E6: shared _answer_area_loaded() before PlayerSession._tick.
    text = replace_once(text,
        "    def _tick(self, now):\n"
        "        super()._tick(now)\n"
        "        if self._load_sent_at is not None \\",
        "    def _answer_area_loaded(self):\n"
        "        \"\"\"Send one (4, 3) AreaLoaded answer on the raw\n"
        "        queue and count it. The entry answer (from _tick at\n"
        "        load + AREA_LOADED_DELAY_S) and every post-entry\n"
        "        (4, 1) re-answer go through here.\"\"\"\n"
        "        self._area_loaded_sent = True\n"
        "        self.area_loaded_answers += 1\n"
        "        self._raw_queue.put(AREA_LOADED)\n"
        "\n"
        "    def _tick(self, now):\n"
        "        super()._tick(now)\n"
        "        if self._load_sent_at is not None \\",
        "E6 _answer_area_loaded")

    # E7: _tick entry answer goes through the shared method.
    text = replace_once(text,
        "            self._area_loaded_due_at = None\n"
        "            self._area_loaded_sent = True\n"
        "            self._raw_queue.put(AREA_LOADED)",
        "            self._area_loaded_due_at = None\n"
        "            self._answer_area_loaded()",
        "E7 _tick via shared method")

    # E8: status() reports the counter.
    text = replace_once(text,
        "        st[\"upload_sent\"] = self._upload_sent\n"
        "        st[\"login_replies\"] = [",
        "        st[\"upload_sent\"] = self._upload_sent\n"
        "        st[\"area_loaded_answers\"] = self.area_loaded_answers\n"
        "        st[\"login_replies\"] = [",
        "E8 status counter")

    # E9: AREA_LOADED comment - also the per-transition commit.
    text = replace_once(text,
        "# shown sufficient (the stream began the same second).\n"
        "AREA_LOADED = b\"p\\x04\\x03\"",
        "# shown sufficient (the stream began the same second). It is\n"
        "# also the commit for every later area transition: after the\n"
        "# entry answer, each (4, 1) ClientArea gets a fresh one\n"
        "# (2026-12-08; see PlayerSession).\n"
        "AREA_LOADED = b\"p\\x04\\x03\"",
        "E9 AREA_LOADED comment")

    # E10: MODULE_LOADED comment - (3,1)/(4,1) not gated on it.
    text = replace_once(text,
        "# nothing. It does NOT unlock (3, 1) ModuleInfo or\n"
        "# (4, 1) ClientArea - those remain ungated only for the\n"
        "# real client's module-load phase (PLAYER.md, Perception).",
        "# nothing. (3, 1) ModuleInfo and (4, 1) ClientArea are not\n"
        "# gated on it either way: both arrive on a protocol seat\n"
        "# regardless (census 2026-12-08; PLAYER.md, Perception).",
        "E10 MODULE_LOADED comment")

    with open(out, "w") as f:
        f.write(text)
    print("ported session.py -> %s" % out)


if __name__ == "__main__":
    main()
