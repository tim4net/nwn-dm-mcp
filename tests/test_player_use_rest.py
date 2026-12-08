#!/usr/bin/env python3
"""player_use / player_rest tool test: mock-level tool
behaviour against a stub player session swapped into
server.CTX (the test_world_bridge pattern), plus the
real PlayerSession witness machinery driven by the
pass-3 live fixture (INTERACT.md): the acting
creature's (5, 1) UpdateObject mask 0x42 whose 0x40
group embeds the used target's wire oid.

Pins, in order:
  - the tool defaults to the left_click form (0x40)
    and maps radial / close_inventory to 0x00 / 0x80;
  - the 0xC0 both-bits form is unreachable: a raw
    bit_byte of 0xC0 (or any unproven byte) is refused
    before the session is touched, a bogus form name
    is refused, form/bit_byte disagreement is refused,
    and the session method itself raises on 0xC0
    without queueing anything;
  - the witness text is honest both ways (witness
    reported when the action-state record lands; "not
    proof of failure" when it does not);
  - player_rest sends (6, 0x0D) and reports the
    "begun to rest" server text when it arrives;
  - the registry carries player_use and player_rest
    and deliberately no player_examine.

Run: python3 tests/test_player_use_rest.py
"""
import os
import queue
import sys
import threading

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_rest, build_input_use_object)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

ACTOR = 0x7FFFFFFD
TARGET = 0x7FFFFFE5

# Pass 3 live fixture (also in test_object_stream.py):
# the acting creature's own copy of its UseObject
# action state - mask 0x42, target wire oid 0xFFFFFFE5
# embedded in the 0x40 group.
USE_ACTION_STATE = bytes.fromhex(
    "500501160000005505fdffffff42000000d7e5ffffff"
    "ffffff1a0000014a")


class StubPlayer:
    def __init__(self):
        self.use_calls = []
        self.rest_calls = 0
        self.use_error = None
        self.use_result = {
            "witnessed": True,
            "witness": {"actor_oid": ACTOR, "mask": 0x42,
                        "age_s": 0.1},
            "elapsed_s": 0.2, "bit_byte": 0x40}
        self.texts = []
        self.texts_after_rest = None

    def use_object_witnessed(self, oid, bit_byte,
                             timeout=4.0):
        if self.use_error is not None:
            raise self.use_error
        self.use_calls.append((oid, bit_byte, timeout))
        return dict(self.use_result, bit_byte=bit_byte)

    def rest(self):
        if self.use_error is not None:
            raise self.use_error
        self.rest_calls += 1
        if self.texts_after_rest is not None:
            self.texts = self.texts_after_rest

    def perception_snapshot(self):
        return {"server_texts": [{"text": t, "age_s": 0.1}
                                  for t in self.texts]}


def with_stub(fn):
    stub = StubPlayer()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        fn(stub)
    finally:
        server.CTX.player = orig


def expect_tool_error(args, fn=server.tool_player_use):
    try:
        fn(args)
    except server.ToolError:
        return
    raise AssertionError(f"expected ToolError for {args}")


def main():
    # ---- tool level (stub session)
    def t_default(stub):
        out = server.tool_player_use({"object_id": TARGET})
        assert stub.use_calls == [(TARGET, 0x40, 4.0)], \
            stub.use_calls
        text = out["content"][0]["text"]
        assert "Queue witness" in text, text
        assert "0x42" in text, text
    with_stub(t_default)

    def t_forms(stub):
        server.tool_player_use({"object_id": TARGET,
                                "form": "radial"})
        server.tool_player_use({"object_id": TARGET,
                                "form": "close_inventory"})
        server.tool_player_use({"object_id": TARGET,
                                "bit_byte": 0x80})
        assert [c[1] for c in stub.use_calls] == \
            [0x00, 0x80, 0x80], stub.use_calls
    with_stub(t_forms)

    def t_no_witness(stub):
        stub.use_result = {"witnessed": False,
                           "witness": None, "elapsed_s": 4.0,
                           "bit_byte": 0x40}
        out = server.tool_player_use({"object_id": TARGET,
                                      "timeout": 0.5})
        text = out["content"][0]["text"]
        assert "not proof of failure" in text, text
    with_stub(t_no_witness)

    def t_guards(stub):
        # 0xC0 and every other unproven byte are refused
        # before the session is touched.
        for bad in (0xC0, 0x01, 0xFF, -1):
            expect_tool_error({"object_id": TARGET,
                               "bit_byte": bad})
        expect_tool_error({"object_id": TARGET,
                           "form": "both"})
        expect_tool_error({"object_id": TARGET,
                           "form": "left_click",
                           "bit_byte": 0x00})
        expect_tool_error({"form": "left_click"})
        expect_tool_error({"object_id": "not-a-number"})
        assert stub.use_calls == [], stub.use_calls
        # A session refusal surfaces as a ToolError.
        stub.use_error = SessionError("not in world")
        expect_tool_error({"object_id": TARGET})
    with_stub(t_guards)

    def t_rest(stub):
        stub.texts_after_rest = ["You have begun to rest"]
        out = server.tool_player_rest({"timeout": 2.0})
        assert stub.rest_calls == 1
        text = out["content"][0]["text"]
        assert "You have begun to rest" in text, text
        stub.texts = []
        stub.texts_after_rest = None
        out = server.tool_player_rest({"timeout": 0.2})
        text = out["content"][0]["text"]
        assert "No rest server text" in text, text
    with_stub(t_rest)

    # Registry: all three tools in -- examine shipped with PR #30
    # and is deployed alongside use/rest, so it belongs here now.
    assert "player_use" in server._TOOL_MAP
    assert "player_rest" in server._TOOL_MAP
    assert "player_examine" in server._TOOL_MAP

    # ---- session level (bare PlayerSession)
    # 0xC0 raises before anything is queued.
    s = PlayerSession()
    s.state = "in-world"
    try:
        s.use_object_witnessed(TARGET, 0xC0, timeout=0.1)
    except ValueError:
        pass
    else:
        raise AssertionError("0xC0 accepted at session level")
    try:
        s._raw_queue.get_nowait()
    except queue.Empty:
        pass
    else:
        raise AssertionError("0xC0 queued a message")

    # Positive witness: the pass-3 fixture lands during
    # the watch; the send on the queue is the default
    # 0x40 construction.
    s = PlayerSession()
    s.state = "in-world"
    s.characters = [("Legal3", "legalplayer3")]
    s.selected_character = "legalplayer3"
    s.roster = {ACTOR: {"name": "Legal3",
                        "object_id": ACTOR}}
    timer = threading.Timer(
        0.2, lambda: s._handle_data_payload(
            USE_ACTION_STATE))
    timer.start()
    res = s.use_object_witnessed(TARGET, timeout=3.0)
    timer.join()
    assert res["witnessed"], res
    assert res["witness"]["mask"] == 0x42, res
    assert res["witness"]["actor_oid"] == ACTOR, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_use_object(TARGET, 0x40), \
        sent.hex()

    # Negative witness: nothing arrives; the send still
    # queued and the verdict is an honest False.
    s = PlayerSession()
    s.state = "in-world"
    res = s.use_object_witnessed(TARGET, 0x00, timeout=0.3)
    assert res["witnessed"] is False, res
    assert res["bit_byte"] == 0x00, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_use_object(TARGET, 0x00), \
        sent.hex()

    # Rest queues the empty-body (6, 0x0D).
    s = PlayerSession()
    s.state = "in-world"
    s.rest()
    assert s._raw_queue.get_nowait() == build_input_rest()

    print("test_player_use_rest: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
