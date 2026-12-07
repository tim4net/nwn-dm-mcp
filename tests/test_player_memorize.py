#!/usr/bin/env python3
"""player_memorize tool test: mock-level tool behaviour
against a stub player session swapped into
server.CTX (the test_player_cast pattern), plus
the session method's queue behaviour on a bare
session.

Pins, in order:
  - the tool defaults to multi_class 0,
    domain_level 0, meta_type 0 and passes the
    spell id and slot through;
  - a non-integer spell_id or spell_slot is
    refused before the session is touched, as is
    a missing spell_slot; a session refusal
    surfaces as a ToolError;
  - the witness text is honest both ways (a new
    server text is reported when one arrives; no
    text is not proof of failure - refusals are
    silent, the .bic after logout is the witness);
  - the registry carries player_memorize;
  - the memorize goes through memorize_spell
    (wire 6/10), NOT through use_object_witnessed
    (wire 6/0B) and NOT through cast_spell (wire
    6/12): memorizing is its own verb.

Run: python3 tests/test_player_memorize.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_memorize_spell)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

MAGE_ARMOR = 102
SLOT = 1


class StubPlayer:
    def __init__(self):
        self.memorize_calls = []
        self.cast_calls = []
        self.use_calls = []
        self.memorize_error = None
        self.texts = []
        self.texts_after_memorize = None

    def memorize_spell(self, spell_id, spell_slot,
                       multi_class=0, domain_level=0,
                       meta_type=0):
        if self.memorize_error is not None:
            raise self.memorize_error
        self.memorize_calls.append(
            (spell_id, spell_slot, multi_class,
             domain_level, meta_type))
        if self.texts_after_memorize is not None:
            self.texts = self.texts_after_memorize

    def cast_spell(self, spell_id, multi_class,
                   domain_level=0, meta_type=0, flags=0,
                   target=None, position=None,
                   spell_target_type=0):
        self.cast_calls.append(
            (spell_id, multi_class, domain_level,
             meta_type, flags, target, position,
             spell_target_type))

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
        server.tool_player_memorize(args)
    except server.ToolError:
        return
    raise AssertionError(
        f"expected ToolError for {args}")


def main():
    # ---- tool level (stub session)
    def t_default(stub):
        out = server.tool_player_memorize(
            {"spell_id": MAGE_ARMOR, "spell_slot": SLOT})
        assert stub.memorize_calls == [
            (MAGE_ARMOR, SLOT, 0, 0, 0)], \
            stub.memorize_calls
        assert stub.cast_calls == [], stub.cast_calls
        assert stub.use_calls == [], stub.use_calls
        text = out["content"][0]["text"]
        assert "6/10" in text, text
        assert "not proof of failure" in text, text
    with_stub(t_default)

    def t_forms(stub):
        server.tool_player_memorize(
            {"spell_id": MAGE_ARMOR, "spell_slot": 0,
             "multi_class": 0, "domain_level": 1,
             "meta_type": 2, "timeout": 1.0})
        assert stub.memorize_calls[0] == (
            MAGE_ARMOR, 0, 0, 1, 2), stub.memorize_calls
    with_stub(t_forms)

    def t_witness(stub):
        stub.texts_after_memorize = [
            "Spell memorized: Mage Armor"]
        out = server.tool_player_memorize(
            {"spell_id": MAGE_ARMOR, "spell_slot": SLOT,
             "timeout": 1.0})
        text = out["content"][0]["text"]
        assert "Spell memorized: Mage Armor" in text, text
    with_stub(t_witness)

    def t_guards(stub):
        expect_tool_error({"spell_id": "not-a-number",
                           "spell_slot": SLOT})
        expect_tool_error({"spell_id": MAGE_ARMOR,
                           "spell_slot": "one"})
        expect_tool_error({"spell_id": MAGE_ARMOR})
        expect_tool_error({"spell_slot": SLOT})
        expect_tool_error({})
        assert stub.memorize_calls == [], \
            stub.memorize_calls
        stub.memorize_error = SessionError("not in world")
        expect_tool_error({"spell_id": MAGE_ARMOR,
                           "spell_slot": SLOT})
    with_stub(t_guards)

    # Registry: player_memorize in, and it is not cast.
    assert "player_memorize" in server._TOOL_MAP
    assert server._TOOL_MAP["player_memorize"]["handler"] \
        is server.tool_player_memorize

    # ---- session level (bare PlayerSession)
    s = PlayerSession()
    s.state = "in-world"
    s.memorize_spell(MAGE_ARMOR, SLOT, 0)
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_memorize_spell(
        0, MAGE_ARMOR, SLOT, 0, 0), sent.hex()

    s = PlayerSession()
    s.state = "in-world"
    s.memorize_spell(MAGE_ARMOR, 0, 0, 1, 2)
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_memorize_spell(
        0, MAGE_ARMOR, 0, 1, 2), sent.hex()

    print("test_player_memorize: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
