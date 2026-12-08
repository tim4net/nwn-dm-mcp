#!/usr/bin/env python3
"""player_dialog_reply tool test: reply selection
(20, 3) (INTERACT.md passes 17-18).

Pins:
  - the exact wire construction: 'p' 20 03, length
    field, 14-byte body = oid + reply full-index DWORD
    + flag byte 0 + entry DWORD + trailing zero (the
    13-byte form is silently dropped server-side);
  - the registry carries player_dialog_reply, the tool
    reports advance / no-advance honestly, and bad
    arguments / session refusals surface as ToolError;
  - the real PlayerSession.dialog_reply_witnessed
    queues that exact construction, ignores baseline
    kinds, advances on a (20,1)+(20,2) pair or on the
    (9,12) reply-accepted echo alone (exit reply), a
    non-dialog non-baseline frame does NOT count as
    an advance, and the echo alone does NOT count as
    a dialog open.

Run: python3 tests/test_player_dialog_reply.py
"""
import os
import queue
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import build_dialog_reply  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

TARGET = 0x4DD3  # Celie's oid in the 2026-12-08 probes


class StubPlayer:
    def __init__(self):
        self.calls = []
        self.error = None
        self.result = {
            "advanced": True, "echo_witnessed": True,
            "frames": [
                {"major": 20, "minor": 1,
                 "body_hex": "deadbeef", "at_s": 0.2},
                {"major": 20, "minor": 2,
                 "body_hex": "cafe", "at_s": 0.2}],
            "kinds": {"20,1": 1, "20,2": 1},
            "elapsed_s": 0.2}

    def dialog_reply_witnessed(self, oid, reply_index,
                               entry_index, timeout=6.0):
        if self.error is not None:
            raise self.error
        self.calls.append(
            (oid, reply_index, entry_index, timeout))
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
    # Exact construction, byte for byte: full index 4
    # (a gated reply precedes - the pass-18 case where
    # the visible position would be 3), entry 7.
    body = (struct.pack("<I", TARGET)
            + struct.pack("<I", 4) + b"\x00"
            + struct.pack("<I", 7) + b"\x00")
    assert len(body) == 14, len(body)
    expected = (b"p" + bytes([20, 3])
                + struct.pack("<I", 2 + 4 + len(body))
                + body)
    assert build_dialog_reply(TARGET, 4, 7) == expected
    try:
        build_dialog_reply(TARGET, -1, 0)
    except ValueError:
        pass
    else:
        raise AssertionError("negative index accepted")

    assert "player_dialog_reply" in server._TOOL_MAP

    def t_advanced(stub):
        out = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 4,
             "entry_index": 7})
        assert stub.calls == [(TARGET, 4, 7, 6.0)], \
            stub.calls
        text = out["content"][0]["text"]
        assert "Conversation advanced" in text, text
        assert "deadbeef" in text, text
        assert "FULL" in text or "full-index" in text, text
    with_stub(t_advanced)

    def t_echo_only(stub):
        stub.result = {
            "advanced": True, "echo_witnessed": True,
            "frames": [{"major": 9, "minor": 12,
                        "body_hex": "aabb", "at_s": 0.1}],
            "kinds": {"9,12": 1}, "elapsed_s": 0.1}
        out = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 0,
             "entry_index": 0})
        text = out["content"][0]["text"]
        assert "Reply accepted" in text, text
        assert "likely closed" in text, text
        assert "aabb" in text, text
    with_stub(t_echo_only)

    def t_no_advance(stub):
        stub.result = {"advanced": False,
                       "echo_witnessed": False,
                       "frames": [],
                       "kinds": {"22,0": 2},
                       "elapsed_s": 0.5}
        out = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 0,
             "entry_index": 0, "timeout": 0.5})
        text = out["content"][0]["text"]
        assert "No dialog advance" in text, text
        assert "not" in text and "proof" in text, text
    with_stub(t_no_advance)

    def t_guards(stub):
        for bad in ({},
                    {"object_id": TARGET},
                    {"object_id": TARGET,
                     "reply_index": "x", "entry_index": 0},
                    {"object_id": TARGET,
                     "reply_index": -1, "entry_index": 0},
                    {"object_id": TARGET,
                     "reply_index": 0, "entry_index": -2}):
            try:
                server.tool_player_dialog_reply(bad)
            except server.ToolError:
                pass
            else:
                raise AssertionError(f"accepted {bad}")
        assert stub.calls == [], stub.calls
        stub.error = SessionError("not in world")
        try:
            server.tool_player_dialog_reply(
                {"object_id": TARGET, "reply_index": 0,
                 "entry_index": 0})
        except server.ToolError:
            pass
        else:
            raise AssertionError("session refusal swallowed")
    with_stub(t_guards)

    # Session level: baseline + a non-dialog frame do
    # not advance; the (20,1)+(20,2) pair does, and
    # both frames are collected (grace window).
    s = PlayerSession()
    s.state = "in-world"

    def deliver():
        time.sleep(0.1)
        for maj, mino in ((5, 1), (54, 2), (22, 0),
                          (31, 3)):
            s.message_events.append({
                "major": maj, "minor": mino,
                "body": b"\x00" * 7, "at": time.time()})
        time.sleep(0.1)
        s.message_events.append({
            "major": 20, "minor": 1,
            "body": b"\xde\xad\xbe\xef", "at": time.time()})
        time.sleep(0.1)
        s.message_events.append({
            "major": 20, "minor": 2,
            "body": b"\xca\xfe", "at": time.time()})

    timer = threading.Thread(target=deliver)
    timer.start()
    res = s.dialog_reply_witnessed(TARGET, 4, 7,
                                   timeout=3.0)
    timer.join()
    assert res["advanced"], res
    kinds = [(f["major"], f["minor"])
             for f in res["frames"]]
    assert (20, 1) in kinds and (20, 2) in kinds, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_dialog_reply(TARGET, 4, 7), \
        sent.hex()

    # Negative: baseline-only window, send still queued
    # exactly once.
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
    res = s.dialog_reply_witnessed(TARGET, 0, 0,
                                   timeout=0.3)
    timer.join()
    assert res["advanced"] is False, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_dialog_reply(TARGET, 0, 0), \
        sent.hex()
    try:
        s._raw_queue.get_nowait()
    except queue.Empty:
        pass
    else:
        raise AssertionError("extra message queued")

    # Echo-only: an exit reply closes the conversation,
    # no (20,x) pair follows - the (9,12) reply-accepted
    # echo alone witnesses acceptance.
    s = PlayerSession()
    s.state = "in-world"

    def deliver_echo():
        time.sleep(0.05)
        s.message_events.append({
            "major": 9, "minor": 12,
            "body": b"\x00" * 9, "at": time.time()})

    timer = threading.Thread(target=deliver_echo)
    timer.start()
    res = s.dialog_reply_witnessed(TARGET, 0, 0,
                                   timeout=3.0)
    timer.join()
    assert res["advanced"], res
    assert res["echo_witnessed"], res
    sent = s._raw_queue.get_nowait()
    assert sent == build_dialog_reply(TARGET, 0, 0), \
        sent.hex()

    # But the echo never counts as a dialog OPEN: it is
    # sent after an accepted reply, never after the open.
    s = PlayerSession()
    s.state = "in-world"
    timer = threading.Thread(target=lambda: (
        time.sleep(0.05),
        s.message_events.append({
            "major": 9, "minor": 12,
            "body": b"\x00" * 9, "at": time.time()})))
    timer.start()
    res = s.dialog_witnessed(TARGET, timeout=0.3)
    timer.join()
    assert res["opened"] is False, res

    print("test_player_dialog_reply: PASS")


if __name__ == "__main__":
    main()
