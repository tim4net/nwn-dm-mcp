#!/usr/bin/env python3
"""player_cast tool test: mock-level tool behaviour
against a stub player session swapped into
server.CTX (the test_player_use_rest pattern), plus
the session method's queue behaviour on a bare
session.

Pins, in order:
  - the tool defaults to a flags=0 self-cast
    (multi_class 0, domain_level 0, meta_type 0,
    spell_target_type 0) and passes target /
    position through when the flags ask for them;
  - a HAS_TARGET cast without a target and a
    HAS_POSITION cast without a position are
    refused before the session is touched, as is a
    non-integer spell_id; a session refusal surfaces
    as a ToolError;
  - the witness text is honest both ways (a new
    server text is reported when one arrives; no
    text is not proof of failure - refusals are
    silent, the .bic after logout is the witness);
  - the registry carries player_cast;
  - the cast goes through cast_spell (wire 6/12),
    NOT through use_object_witnessed (wire 6/0B):
    the 23:07 CT probe call's "cast via player_use"
    was a wire-level error, and this test pins the
    correction - player_use cannot cast.

Run: python3 tests/test_player_cast.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    CAST_FLAG_HAS_POSITION, CAST_FLAG_HAS_TARGET,
    build_input_cast_spell)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

MAGE_ARMOR = 102
TARGET = 0x7FFFFFFD


class StubPlayer:
    def __init__(self):
        self.cast_calls = []
        self.use_calls = []
        self.cast_error = None
        self.texts = []
        self.texts_after_cast = None

    def cast_spell(self, spell_id, multi_class,
                   domain_level=0, meta_type=0, flags=0,
                   target=None, position=None,
                   spell_target_type=0):
        if self.cast_error is not None:
            raise self.cast_error
        self.cast_calls.append(
            (spell_id, multi_class, domain_level,
             meta_type, flags, target, position,
             spell_target_type))
        if self.texts_after_cast is not None:
            self.texts = self.texts_after_cast

    def use_object_witnessed(self, oid, bit_byte,
                             timeout=4.0):
        self.use_calls.append((oid, bit_byte, timeout))
        return {"witnessed": False, "witness": None,
                "elapsed_s": timeout, "bit_byte": bit_byte}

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


def expect_tool_error(args):
    try:
        server.tool_player_cast(args)
    except server.ToolError:
        return
    raise AssertionError(
        f"expected ToolError for {args}")


def main():
    # ---- tool level (stub session)
    def t_default(stub):
        out = server.tool_player_cast(
            {"spell_id": MAGE_ARMOR})
        assert stub.cast_calls == [
            (MAGE_ARMOR, 0, 0, 0, 0, None, None, 0)], \
            stub.cast_calls
        assert stub.use_calls == [], stub.use_calls
        text = out["content"][0]["text"]
        assert "6/12" in text, text
        assert "not proof of failure" in text, text
    with_stub(t_default)

    def t_forms(stub):
        server.tool_player_cast(
            {"spell_id": MAGE_ARMOR,
             "flags": CAST_FLAG_HAS_TARGET,
             "target": TARGET})
        server.tool_player_cast(
            {"spell_id": MAGE_ARMOR,
             "flags": CAST_FLAG_HAS_POSITION,
             "position": [1.0, 2.0, 3.0]})
        server.tool_player_cast(
            {"spell_id": MAGE_ARMOR, "multi_class": 0,
             "domain_level": 1, "meta_type": 2,
             "spell_target_type": 3, "timeout": 1.0})
        assert stub.cast_calls[0][4:] == (
            CAST_FLAG_HAS_TARGET, TARGET, None, 0), \
            stub.cast_calls
        assert stub.cast_calls[1][4:] == (
            CAST_FLAG_HAS_POSITION, None, (1.0, 2.0, 3.0),
            0), stub.cast_calls
        assert stub.cast_calls[2][1:5] == (0, 1, 2, 0), \
            stub.cast_calls
        assert stub.cast_calls[2][7] == 3, stub.cast_calls
    with_stub(t_forms)

    def t_witness(stub):
        stub.texts_after_cast = ["You cast Mage Armor"]
        out = server.tool_player_cast(
            {"spell_id": MAGE_ARMOR, "timeout": 1.0})
        text = out["content"][0]["text"]
        assert "You cast Mage Armor" in text, text
    with_stub(t_witness)

    def t_guards(stub):
        expect_tool_error({"spell_id": "not-a-number"})
        expect_tool_error({})
        expect_tool_error(
            {"spell_id": MAGE_ARMOR,
             "flags": CAST_FLAG_HAS_TARGET})
        expect_tool_error(
            {"spell_id": MAGE_ARMOR,
             "flags": CAST_FLAG_HAS_POSITION})
        expect_tool_error(
            {"spell_id": MAGE_ARMOR,
             "flags": CAST_FLAG_HAS_POSITION,
             "position": [1.0, 2.0]})
        expect_tool_error(
            {"spell_id": MAGE_ARMOR, "target": "x"})
        assert stub.cast_calls == [], stub.cast_calls
        stub.cast_error = SessionError("not in world")
        expect_tool_error({"spell_id": MAGE_ARMOR})
    with_stub(t_guards)

    # Registry: player_cast in, and it is not use.
    assert "player_cast" in server._TOOL_MAP
    assert server._TOOL_MAP["player_cast"]["handler"] \
        is server.tool_player_cast

    # ---- session level (bare PlayerSession)
    s = PlayerSession()
    s.state = "in-world"
    s.cast_spell(MAGE_ARMOR, 0)
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_cast_spell(
        MAGE_ARMOR, 0, 0, 0, 0, None, None, 0), sent.hex()

    s = PlayerSession()
    s.state = "in-world"
    s.cast_spell(MAGE_ARMOR, 0, 0, 0,
                 CAST_FLAG_HAS_TARGET, target=TARGET)
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_cast_spell(
        MAGE_ARMOR, 0, 0, 0, CAST_FLAG_HAS_TARGET,
        target=TARGET), sent.hex()

    print("test_player_cast: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
