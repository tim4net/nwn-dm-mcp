#!/usr/bin/env python3
"""player_unmemorize tool test: mock-level tool
behaviour against a stub player session swapped into
server.CTX (the test_player_memorize pattern), plus
the session method's queue behaviour on a bare
session.

Pins, in order:
  - the tool defaults to multi_class 0 and passes
    spell level and slot through;
  - a non-integer spell_level or spell_slot is
    refused before the session is touched, as is a
    missing spell_slot; a session refusal surfaces
    as a ToolError;
  - the witness text is honest both ways (a new
    server text is reported when one arrives; no
    text is not proof of failure - refusals are
    silent, the .bic after logout is the witness);
  - the registry carries player_unmemorize;
  - the unmemorize goes through unmemorize_spell
    (wire 6/11), NOT through memorize_spell (wire
    6/10): clearing a slot is its own verb.

Run: python3 tests/test_player_unmemorize.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_unmemorize_spell)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

LEVEL = 1
SLOT = 1


class StubPlayer:
    def __init__(self):
        self.unmemorize_calls = []
        self.memorize_calls = []
        self.unmemorize_error = None
        self.texts = []
        self.texts_after_unmemorize = None

    def unmemorize_spell(self, spell_level, spell_slot,
                         multi_class=0):
        if self.unmemorize_error is not None:
            raise self.unmemorize_error
        self.unmemorize_calls.append(
            (spell_level, spell_slot, multi_class))
        if self.texts_after_unmemorize is not None:
            self.texts = list(self.texts_after_unmemorize)

    def memorize_spell(self, *args, **kwargs):
        self.memorize_calls.append((args, kwargs))

    def perception_snapshot(self):
        return {"server_texts": [{"text": t}
                                  for t in self.texts]}


def run_tool(stub, args):
    old = server.CTX.player
    server.CTX.player = stub
    try:
        return server.tool_player_unmemorize(args)
    finally:
        server.CTX.player = old


def text_of(result):
    return result["content"][0]["text"]


def main():
    # defaults + pass-through + no-text witness
    stub = StubPlayer()
    out = text_of(run_tool(stub, {
        "spell_level": LEVEL, "spell_slot": SLOT,
        "timeout": 0.1}))
    assert stub.unmemorize_calls == [(LEVEL, SLOT, 0)], \
        stub.unmemorize_calls
    assert stub.memorize_calls == [], stub.memorize_calls
    assert "6/11" in out, out
    assert "not proof of failure" in out, out
    print("defaults/pass-through/no-text: PASS")

    # new server text reported
    stub = StubPlayer()
    stub.texts_after_unmemorize = ["slot cleared"]
    out = text_of(run_tool(stub, {
        "spell_level": LEVEL, "spell_slot": SLOT,
        "multi_class": 1, "timeout": 1}))
    assert stub.unmemorize_calls == [(LEVEL, SLOT, 1)]
    assert "slot cleared" in out, out
    print("server-text witness: PASS")

    # bad args refused before the session
    for bad in ({"spell_level": "x", "spell_slot": SLOT},
                {"spell_level": LEVEL},
                {"spell_level": LEVEL,
                 "spell_slot": "y"}):
        stub = StubPlayer()
        try:
            run_tool(stub, bad)
        except server.ToolError:
            pass
        else:
            raise AssertionError(f"accepted {bad}")
        assert stub.unmemorize_calls == []
    print("bad-args refusal: PASS")

    # session refusal surfaces as ToolError
    stub = StubPlayer()
    stub.unmemorize_error = SessionError("not in-world")
    try:
        run_tool(stub, {"spell_level": LEVEL,
                        "spell_slot": SLOT})
    except server.ToolError as e:
        assert "not in-world" in str(e)
    else:
        raise AssertionError("session error swallowed")
    print("session-refusal surfacing: PASS")

    # registry carries the tool
    names = {t["name"] for t in server.TOOLS}
    assert "player_unmemorize" in names, names
    print("registry: PASS")

    # session method queues the 6/11 frame
    sess = PlayerSession.__new__(PlayerSession)
    import queue
    sess._raw_queue = queue.Queue()
    sess._check_in_world = lambda what: None
    sess.unmemorize_spell(LEVEL, SLOT, 0)
    frame = sess._raw_queue.get_nowait()
    assert frame == build_input_unmemorize_spell(
        0, LEVEL, SLOT), frame.hex()
    print("session queue frame: PASS")

    print("test_player_unmemorize: PASS")


if __name__ == "__main__":
    main()
