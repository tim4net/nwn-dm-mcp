#!/usr/bin/env python3
"""Level-up confirmation surface (#19 desk pin).

Levels apply with no (1D, 01) Confirmation observed in
either proven run, so the verdict surface must never
over-claim: no-verdict is not failure, applied state is
never read by this call (the persisted .bic LvlStatList
is ground truth), and a verdict frame is only a verdict
for the phase that could have produced it.

Gaps pinned here, all in PlayerSession.level_up / the
player_level_up tool text:

- A CanLevelUp()-false Begin is answered with a failure
  Confirmation (1D, 02) instead of a Begin reply, but
  the wait only looked for minor 0x04, so that denial
  was misreported as no-begin-reply / confirmation None
  after burning the whole Begin wait.
- The verdict scan covered every event since the Begin
  request, so a 0x01/0x02 arriving before the submission
  went out could be misattributed as the submission
  verdict, and when both minors appeared the LAST one
  won instead of the first verdict.
- The tool text dropped the confirmation field and
  never said no-verdict is not failure, so a caller
  could read a silent-but-applied level-up as a failure
  and resubmit.

Run: python3 tests/test_levelup_confirmation_surface.py
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import build_message  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def s2c(major, minor, body=b""):
    m = build_message(major, minor, body)
    return b"P" + m[1:]


class FakeQueue:
    def __init__(self):
        self.items = []

    def put(self, item):
        self.items.append(item)


def session():
    s = PlayerSession()
    s.state = "in-world"
    s._raw_queue = FakeQueue()
    return s


def feed(s, steps):
    def run():
        for delay, minor, body in steps:
            time.sleep(delay)
            s._record_levelup(s2c(0x1D, minor, body))
    threading.Thread(target=run, daemon=True).start()


def main():
    # Begin denied: (1D, 02) instead of a Begin reply is
    # a denial, not no-begin-reply; no submission queued.
    s = session()
    feed(s, [(0.2, 0x02, b"")])
    res = s.level_up(10, 4, timeout=5.0)
    assert res["outcome"] == "denied", res
    assert res["confirmation"] == "failure", res
    assert res["phase"] == "begin", res
    assert res["submission_sent"] is False, res
    assert res["applied"] is None, res
    assert s._raw_queue.items == [b"p\x1d\x04"], s._raw_queue.items

    # A verdict minor arriving during the Begin wait is
    # not the submission verdict: Begin reply + stray
    # 0x01, then silence, is no-verdict, not confirmed.
    s = session()
    feed(s, [(0.2, 0x01, b""), (0.2, 0x04, bytes.fromhex("ff5f"))])
    res = s.level_up(10, 4, timeout=1.5)
    assert res["outcome"] == "no-verdict", res
    assert res["confirmation"] is None, res
    assert res["submission_sent"] is True, res
    assert res["applied"] is None, res
    assert len(s._raw_queue.items) == 2, s._raw_queue.items

    # First verdict after the submission wins, even if
    # the opposite minor follows in the same window.
    s = session()
    feed(s, [(0.2, 0x04, bytes.fromhex("ff5f")), (0.3, 0x02, b""),
             (0.0, 0x01, b"")])
    res = s.level_up(10, 4, timeout=5.0)
    assert res["outcome"] == "denied", res
    assert res["confirmation"] == "failure", res
    assert res["phase"] == "submission", res
    assert res["verdict_minor"] == 0x02, res

    # Confirmed still confirms, and applied stays None:
    # the wire verdict is not a persisted-state read.
    s = session()
    feed(s, [(0.2, 0x04, bytes.fromhex("ff5f")), (0.3, 0x01, b"")])
    res = s.level_up(10, 4, timeout=5.0)
    assert res["outcome"] == "confirmed", res
    assert res["confirmation"] == "success", res
    assert res["applied"] is None, res

    # Tool text carries the honesty guard for no-verdict.
    class FakePlayer:
        def level_up(self, *a, **kw):
            return {"outcome": "no-verdict",
                    "confirmation": None,
                    "begin_reply": bytes.fromhex("ff5f"),
                    "events": [{"minor": 0x04}],
                    "elapsed_s": 1.5,
                    "phase": "submission",
                    "submission_sent": True,
                    "verdict_minor": None,
                    "applied": None}

    old = server.CTX.player
    server.CTX.player = FakePlayer()
    try:
        out = server.tool_player_level_up(
            {"class_id": 10, "hit_die": 4})
    finally:
        server.CTX.player = old
    text = out["content"][0]["text"]
    assert "no-verdict" in text, text
    assert "not failure" in text, text
    assert "LvlStatList" in text, text
    assert "confirmation: none" in text.lower(), text

    print("test_levelup_confirmation_surface: PASS")


if __name__ == "__main__":
    main()
