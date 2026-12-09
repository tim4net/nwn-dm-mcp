#!/usr/bin/env python3
"""Drift-aware port of Glimmer's PR #35 (feat/entry-area-loaded-retry,
a38431e, draft OPEN) into the xps-1 deployed nwn-dm-mcp tree.

Why a port, not a copy: the deployed tree diverges from repo HEAD
in both directions (INTERACT.md, Deployment drift), and PR #35 is
a draft off the #34 branch - it is not merged anywhere. A wholesale
copy would clobber the deployed tree's own divergences. This
script ports ONLY what the entry-(4,3) retry needs - the session.py
change, copied verbatim from the PR diff (read via `gh pr diff
35`, NOT fetched) - and leaves everything else untouched.
Deliberately NOT ported: PLAYER.md (docs ride the merge) and the
test change (verified separately in the temp tree, see below).

Scope (2026-12-09 port, G1 feed-driver (4,3) defect):
  session.py: PlayerSession docstring retry paragraph;
              AREA_LOADED_RETRY_INTERVAL_S (5.0) /
              AREA_LOADED_RETRY_MAX (18) constants;
              retry state in __init__ + connect
              (_area_loaded_retry_due_at, area_loaded_retries);
              _tick arms the retry when the entry answer goes
              out with the (54, 2) stream still silent and
              re-answers on the interval until the stream
              starts (stream_ticks > 0) or the cap is hit;
              status() reports area_loaded_retries.

The deployed tree already carries PR #33 (the (4, 1)-driven
re-answer, ported 2026-12-08) and PR #32 (dialog verbs,
ported 2026-12-09 12:40 CT window): the anchors below are
checked against the deployed session.py
(md5 314012d73b76c6bbcbe814ffc47a58be), not repo HEAD, which
predates both ports.

Test verification: tests/test_player_entry_order.py as
extended by PR #35 runs in a temp tree against the patched
session.py (repo test file + PR #33 test diff + PR #35 test
diff); the deployed tree's own test file is the pre-#33
version and is left untouched, as with the #33 port.

Usage: python3 deploy/port_entry_area_loaded_retry.py
       <src-session.py> <out-session.py>
  <src-session.py> is the deployed session.py (fetch it from
  xps-1 first and md5-check it against the live file);
  <out-session.py> receives the patched file. The script asserts
  every anchor occurs exactly once.
"""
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

    # E1: PlayerSession docstring - the entry answer is not a
    # single shot; the restore jump can land after it.
    text = replace_once(text,
        "    covers it.\n"
        "\n"
        "    A player session may legitimately remain in the",
        "    covers it - usually. That answer is a single fixed-\n"
        "    delay shot, and the restore jump can land after it\n"
        "    (proven live 2026-12-09: a fresh feed-driven seat's\n"
        "    entry never committed, saves skipping \"no area\"\n"
        "    through +95 s, while a probe-driven seat on the same\n"
        "    boot committed; the pre-answer restore (4, 1) had\n"
        "    been ignored and no further (4, 1) followed the\n"
        "    landing). So the entry answer is retried on an\n"
        "    interval until the (54, 2) housekeeping stream\n"
        "    starts - the stream only starts once an answer has\n"
        "    committed the transition - bounded by\n"
        "    AREA_LOADED_RETRY_MAX so a seat that never commits\n"
        "    does not answer forever.\n"
        "\n"
        "    A player session may legitimately remain in the",
        "E1 docstring")

    # E2: retry constants after AREA_LOADED_DELAY_S.
    text = replace_once(text,
        "    AREA_LOADED_DELAY_S = 14.0\n"
        "\n"
        "    def __init__(self):",
        "    AREA_LOADED_DELAY_S = 14.0\n"
        "\n"
        "    # Entry-answer retry (2026-12-09): if the restore jump\n"
        "    # lands after the single +14 s answer, no further\n"
        "    # (4, 1) announces the landing and the transition\n"
        "    # never commits. Re-answer every interval until the\n"
        "    # (54, 2) stream starts (stream_ticks > 0 - it starts\n"
        "    # only after a committing answer), at most this many\n"
        "    # retries (~90 s past the entry answer).\n"
        "    AREA_LOADED_RETRY_INTERVAL_S = 5.0\n"
        "    AREA_LOADED_RETRY_MAX = 18\n"
        "\n"
        "    def __init__(self):",
        "E2 constants")

    # E3: retry state in __init__.
    text = replace_once(text,
        "        self._area_loaded_due_at = None\n"
        "        # Character creation (PLAYER.md, Creation): when an",
        "        self._area_loaded_due_at = None\n"
        "        self._area_loaded_retry_due_at = None\n"
        "        self.area_loaded_retries = 0\n"
        "        # Character creation (PLAYER.md, Creation): when an",
        "E3 __init__ state")

    # E4: retry state in connect.
    text = replace_once(text,
        "        self._area_loaded_due_at = None\n"
        "        self._upload_sent = False",
        "        self._area_loaded_due_at = None\n"
        "        self._area_loaded_retry_due_at = None\n"
        "        self.area_loaded_retries = 0\n"
        "        self._upload_sent = False",
        "E4 connect state")

    # E5: _tick arms the retry after the entry answer and
    # re-answers on the interval until the stream starts.
    text = replace_once(text,
        "            self._area_loaded_due_at = None\n"
        "            self._answer_area_loaded()\n"
        "\n"
        "    def status(self) -> dict:",
        "            self._area_loaded_due_at = None\n"
        "            self._answer_area_loaded()\n"
        "            if self.stream_ticks == 0:\n"
        "                # The restore jump may still land after this\n"
        "                # shot (2026-12-09); retry until the (54, 2)\n"
        "                # stream proves an answer committed.\n"
        "                self._area_loaded_retry_due_at = (\n"
        "                    now + self.AREA_LOADED_RETRY_INTERVAL_S)\n"
        "        if self._area_loaded_retry_due_at is not None \\\n"
        "                and now >= self._area_loaded_retry_due_at:\n"
        "            if self.stream_ticks > 0 \\\n"
        "                    or self.area_loaded_retries \\\n"
        "                    >= self.AREA_LOADED_RETRY_MAX:\n"
        "                self._area_loaded_retry_due_at = None\n"
        "            else:\n"
        "                self.area_loaded_retries += 1\n"
        "                self._answer_area_loaded()\n"
        "                self._area_loaded_retry_due_at = (\n"
        "                    now + self.AREA_LOADED_RETRY_INTERVAL_S)\n"
        "\n"
        "    def status(self) -> dict:",
        "E5 _tick retry")

    # E6: status() reports the retry counter.
    text = replace_once(text,
        "        st[\"area_loaded_answers\"] = self.area_loaded_answers\n",
        "        st[\"area_loaded_answers\"] = self.area_loaded_answers\n"
        "        st[\"area_loaded_retries\"] = self.area_loaded_retries\n",
        "E6 status counter")

    with open(out, "w") as f:
        f.write(text)
    print("ported session.py -> %s" % out)


if __name__ == "__main__":
    main()
