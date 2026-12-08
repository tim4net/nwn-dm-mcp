#!/usr/bin/env python3
"""player_examine tool test: the ship leg after the panel
parser (INTERACT.md passes 13-14).

Pins:
  - the registry carries player_examine;
  - the tool returns the parsed creature panel (name,
    description, portrait) from a stub session;
  - a no-reply window is reported honestly (not proof of
    failure), and bad arguments / session refusals
    surface as ToolError before/without a send;
  - the real PlayerSession.examine_witnessed matches a
    reply whose target oid differs only in the wire high
    bit (0x7FFFFFF5 asked, 0xFFFFFFF5 answered), ignores
    replies for other targets, and queues the exact
    (6, 0x05) construction.

Run: python3 tests/test_player_examine.py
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
from nwn_dm_mcp.protocol import build_input_examine  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

TARGET = 0x7FFFFFF5
WIRE = 0xFFFFFFF5


def creature_body(oid=WIRE):
    def exo(text):
        raw = text.encode()
        return struct.pack("<I", len(raw)) + raw
    return (struct.pack("<I", oid)
            + exo("A kitsune of the savannah.")
            + exo("Eltharion") + exo("Moonwatcher")
            + struct.pack("<H", 0xFFFE)
            + b"po_shkitsune9t_\x00"
            + bytes.fromhex("01010000803f02002c002b00")
            + b"\x86")


class StubPlayer:
    def __init__(self):
        self.calls = []
        self.error = None
        self.result = {
            "replied": True,
            "reply": {
                "minor": 0x03, "kind": "creature",
                "target_oid": WIRE,
                "panel": {
                    "name": "Eltharion Moonwatcher",
                    "description":
                        "A kitsune of the savannah.",
                    "portrait": "po_shkitsune9t_",
                    "marker": 0xFFFE,
                    "tail_hex":
                        "01010000803f02002c002b00"}},
            "elapsed_s": 0.1, "seen": 1}

    def examine_witnessed(self, oid, timeout=4.0):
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
    assert "player_examine" in server._TOOL_MAP

    def t_panel(stub):
        out = server.tool_player_examine(
            {"object_id": TARGET})
        assert stub.calls == [(TARGET, 4.0)], stub.calls
        text = out["content"][0]["text"]
        assert "Eltharion Moonwatcher" in text, text
        assert "A kitsune of the savannah." in text, text
        assert "po_shkitsune9t_" in text, text
    with_stub(t_panel)

    def t_no_reply(stub):
        stub.result = {"replied": False, "reply": None,
                       "elapsed_s": 0.5, "seen": 0}
        out = server.tool_player_examine(
            {"object_id": TARGET, "timeout": 0.5})
        text = out["content"][0]["text"]
        assert "No matching examine reply" in text, text
        assert "not proof" in text, text
    with_stub(t_no_reply)

    def t_guards(stub):
        for bad in ({}, {"object_id": "nope"}):
            try:
                server.tool_player_examine(bad)
            except server.ToolError:
                pass
            else:
                raise AssertionError(f"accepted {bad}")
        assert stub.calls == [], stub.calls
        stub.error = SessionError("not in world")
        try:
            server.tool_player_examine(
                {"object_id": TARGET})
        except server.ToolError:
            pass
        else:
            raise AssertionError("session refusal swallowed")
    with_stub(t_guards)

    # Session level: a reply for another target does not
    # satisfy the wait; the matching reply (wire high bit
    # set) does, with the panel parsed.
    s = PlayerSession()
    s.state = "in-world"

    def deliver():
        time.sleep(0.1)
        s.examine_replies.append({
            "minor": 0x03,
            "body": creature_body(0xFFFFFF01),
            "at": time.time()})
        time.sleep(0.1)
        s.examine_replies.append({
            "minor": 0x03, "body": creature_body(),
            "at": time.time()})

    timer = threading.Thread(target=deliver)
    timer.start()
    res = s.examine_witnessed(TARGET, timeout=3.0)
    timer.join()
    assert res["replied"], res
    assert res["seen"] == 2, res
    panel = res["reply"]["panel"]
    assert panel["name"] == "Eltharion Moonwatcher", panel
    assert panel["portrait"] == "po_shkitsune9t_", panel
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_examine(TARGET), sent.hex()

    # Negative: silence in the window, send still queued.
    s = PlayerSession()
    s.state = "in-world"
    res = s.examine_witnessed(TARGET, timeout=0.3)
    assert res["replied"] is False and res["seen"] == 0, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_examine(TARGET), sent.hex()
    try:
        s._raw_queue.get_nowait()
    except queue.Empty:
        pass
    else:
        raise AssertionError("extra message queued")

    print("test_player_examine: PASS")


if __name__ == "__main__":
    main()
