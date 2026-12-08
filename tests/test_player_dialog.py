#!/usr/bin/env python3
"""player_dialog tool test: the Dialog (6, 0x08) verb
(INTERACT.md pass 15).

Pins:
  - the registry carries player_dialog;
  - the tool returns the non-baseline frames a stub
    session reports, and reports a no-open window
    honestly (not proof of failure);
  - bad arguments / session refusals surface as
    ToolError;
  - the real PlayerSession.dialog_witnessed queues the
    exact (6, 0x08) construction, ignores baseline kinds
    ((5,1) / (54,2) / (22,0) - the Celie probe's ambient
    traffic), and opens on a non-baseline frame.

Run: python3 tests/test_player_dialog.py
"""
import os
import queue
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import build_input_dialog  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

TARGET = 0x4DD3  # Celie's oid in the 2026-12-08 probe


class StubPlayer:
    def __init__(self):
        self.calls = []
        self.error = None
        self.result = {
            "opened": True,
            "frames": [{"major": 0x0E, "minor": 0x01,
                        "body_hex": "deadbeef", "at_s": 0.2}],
            "kinds": {"5,1": 3, "14,1": 1},
            "elapsed_s": 0.2}

    def dialog_witnessed(self, oid, timeout=6.0):
        if self.error is not None:
            raise self.error
        self.calls.append((oid, timeout))
        return self.result


def with_stub(fn):
    stub = StubPlayer()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        fn(stub)
    finally:
        server.CTX.player = orig


def main():
    assert "player_dialog" in server._TOOL_MAP

    def t_opened(stub):
        out = server.tool_player_dialog(
            {"object_id": TARGET})
        assert stub.calls == [(TARGET, 6.0)], stub.calls
        text = out["content"][0]["text"]
        assert "Conversation traffic arrived" in text, text
        assert "deadbeef" in text, text
    with_stub(t_opened)

    def t_no_open(stub):
        stub.result = {"opened": False, "frames": [],
                       "kinds": {"5,1": 9, "22,0": 1},
                       "elapsed_s": 0.5}
        out = server.tool_player_dialog(
            {"object_id": TARGET, "timeout": 0.5})
        text = out["content"][0]["text"]
        assert "No conversation opened" in text, text
        assert "not proof" in text, text
    with_stub(t_no_open)

    def t_guards(stub):
        for bad in ({}, {"object_id": "nope"}):
            try:
                server.tool_player_dialog(bad)
            except server.ToolError:
                pass
            else:
                raise AssertionError(f"accepted {bad}")
        assert stub.calls == [], stub.calls
        stub.error = SessionError("not in world")
        try:
            server.tool_player_dialog(
                {"object_id": TARGET})
        except server.ToolError:
            pass
        else:
            raise AssertionError("session refusal swallowed")
    with_stub(t_guards)

    # Session level: baseline traffic does not open; a
    # non-baseline frame does, raw body carried through.
    s = PlayerSession()
    s.state = "in-world"

    def deliver():
        time.sleep(0.1)
        for maj, mino in ((5, 1), (54, 2), (22, 0)):
            s.message_events.append({
                "major": maj, "minor": mino,
                "body": b"\x00" * 7, "at": time.time()})
        time.sleep(0.1)
        s.message_events.append({
            "major": 0x0E, "minor": 0x01,
            "body": b"\xde\xad\xbe\xef", "at": time.time()})

    timer = threading.Thread(target=deliver)
    timer.start()
    res = s.dialog_witnessed(TARGET, timeout=3.0)
    timer.join()
    assert res["opened"], res
    assert len(res["frames"]) == 1, res
    assert res["frames"][0]["body_hex"] == "deadbeef", res
    assert res["kinds"].get("22,0") == 1, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_dialog(TARGET), sent.hex()

    # Negative: baseline-only window, send still queued.
    s = PlayerSession()
    s.state = "in-world"

    def deliver_baseline():
        time.sleep(0.05)
        s.message_events.append({
            "major": 22, "minor": 0,
            "body": b"\xe6\x4d\x00\x80\x2a\x00\x61",
            "at": time.time()})

    timer = threading.Thread(target=deliver_baseline)
    timer.start()
    res = s.dialog_witnessed(TARGET, timeout=0.3)
    timer.join()
    assert res["opened"] is False, res
    assert res["kinds"] == {"22,0": 1}, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_dialog(TARGET), sent.hex()
    try:
        s._raw_queue.get_nowait()
    except queue.Empty:
        pass
    else:
        raise AssertionError("extra message queued")

    print("test_player_dialog: PASS")


if __name__ == "__main__":
    main()
