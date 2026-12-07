#!/usr/bin/env python3
"""dm_perception tool test: the DM-side witness for the
cast probe. Pins, in order:
  - the tool refuses when the DM session is
    disconnected (perception needs a live session);
  - the tool renders the DM session's perception
    snapshot - roster, object stream, heard positions,
    and the server texts (18, 0x0b) the DM has heard -
    and names the witness honestly (a cast with no line
    here is not proof it never started; the .bic after
    logout stays the slot witness);
  - the registry carries dm_perception;
  - a bare DMSession fed the live spike captures of
    2026-12-03 records the server text and the tick
    exactly as the player session does - the DM session
    already records the (18, 0x0b) channel, the tool
    only exposes it.

Run: python3 tests/test_dm_perception.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.session import DMSession  # noqa: E402

SERVER_TEXT = bytes.fromhex(
    "50120b44000000cc0037000000"
    "3c63b46a9f3e52756e6e696e67206d6f646966696564207072635f"
    "6f6e656e746572207769746820505720434420636865636b3c2f633e"
    "71")
TICK_54_2 = bytes.fromhex("5036020b0000000000000074")


class StubDM:
    def __init__(self, state="in-world"):
        self._state = state

    def status(self):
        return {"state": self._state}

    def perception_snapshot(self):
        return {
            "state": self._state,
            "server_name": "Rougaroux - Port Chene Test",
            "module": "rougaroux_portchene_test",
            "own": {"name": "Merrick", "resref": "merrickdupelade",
                    "object_id": 0x7FFFFF01},
            "characters": [
                {"name": "Glimmer Beausoleil",
                 "object_id": 0x7FFFFFD0, "class_id": 9,
                 "age_s": 3.2},
            ],
            "objects": [
                {"object_id": 0x7FFFFFD0, "kind": "creature",
                 "position": (40.7, 17.0),
                 "target": None, "age_s": 3.2},
            ],
            "heard_positions": [
                {"speaker_name": "Glimmer Beausoleil",
                 "speaker_id": None, "position": [40.7, 17.0, 0.0],
                 "text": "probe-say-0105", "channel": "talk",
                 "age_s": 12.5},
            ],
            "server_texts": [
                {"text": "You have begun to rest", "age_s": 4.0},
            ],
            "stream": {"area_loaded_sent": True,
                       "ticks_54_2": 41,
                       "object_messages_5_1": 7,
                       "module_loaded_sent": True},
        }


def with_stub(fn, state="in-world"):
    stub = StubDM(state)
    orig = server.CTX.session
    server.CTX.session = stub
    try:
        fn(stub)
    finally:
        server.CTX.session = orig


def main():
    # ---- disconnected guard
    def t_disconnected(_stub):
        try:
            server.tool_dm_perception({})
        except server.ToolError as e:
            assert "not connected" in str(e), e
            return
        raise AssertionError("expected ToolError")
    with_stub(t_disconnected, state="disconnected")

    # ---- rendering: every snapshot section lands in text
    def t_render(_stub):
        out = server.tool_dm_perception({})
        text = out["content"][0]["text"]
        assert "Perception for the DM session" in text, text
        assert "Merrick" in text, text
        assert "Glimmer Beausoleil" in text, text
        assert "0x7fffffd0" in text, text
        assert "(40.7, 17.0)" in text, text
        assert "probe-say-0105" in text, text
        assert "You have begun to rest" in text, text
        assert "(54, 2) ticks=41" in text, text
        assert "not, on its own, proof" in text, text
        assert ".bic after logout stays the slot witness" \
            in text, text
    with_stub(t_render)

    # ---- empty server texts are stated, not hidden
    def t_empty(_stub):
        stub = StubDM()
        snap = stub.perception_snapshot()
        snap["server_texts"] = []
        stub.perception_snapshot = lambda: snap
        orig = server.CTX.session
        server.CTX.session = stub
        try:
            text = server.tool_dm_perception({}
                )["content"][0]["text"]
        finally:
            server.CTX.session = orig
        assert "Server texts heard: none yet" in text, text
    with_stub(t_empty)

    # ---- registry
    assert "dm_perception" in server._TOOL_MAP
    assert server._TOOL_MAP["dm_perception"]["handler"] \
        is server.tool_dm_perception

    # ---- session level: the DM session records (18, 0x0b)
    s = DMSession()
    s._handle_data_payload(SERVER_TEXT + TICK_54_2)
    assert s.stream_ticks == 1, s.stream_ticks
    assert len(s.server_messages) == 1, s.server_messages
    assert "prc_onenter" in s.server_messages[0]["text"], \
        s.server_messages
    snap = s.perception_snapshot()
    assert len(snap["server_texts"]) == 1, snap
    assert "prc_onenter" in snap["server_texts"][0]["text"], \
        snap

    print("test_dm_perception: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
