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
  - the post-login settle (CAST_REST_RESEARCH.md):
    cast_spell holds the frame until 20 s after
    in-world entry (bisected threshold (12, 15] s),
    returns the wait, and the tool reports it;
    a settled or anchor-less session sends at once,
    and rest / use do not wait (cast-only).

Run: python3 tests/test_player_cast.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp import session as session_module  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    CAST_FLAG_HAS_POSITION, CAST_FLAG_HAS_TARGET,
    build_input_cast_spell, build_input_rest,
    build_input_use_object)
from nwn_dm_mcp.session import (  # noqa: E402
    CAST_SETTLE_SECONDS, PlayerSession, SessionError)

MAGE_ARMOR = 102
TARGET = 0x7FFFFFFD


class StubPlayer:
    def __init__(self):
        self.cast_calls = []
        self.use_calls = []
        self.cast_error = None
        self.cast_waited = 0.0
        self.cast_age = None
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
        return {"waited_s": self.cast_waited,
                "age_s": self.cast_age}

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


class FakeClock:
    """Stand-in for the time module: now advances only
    through sleep, so the settle wait runs instantly."""

    def __init__(self, now):
        self.now = now
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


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

    def t_settle_report(stub):
        stub.cast_waited = 12.3
        stub.cast_age = 20.0
        out = server.tool_player_cast(
            {"spell_id": MAGE_ARMOR, "timeout": 0.1})
        text = out["content"][0]["text"]
        assert "Post-login settle" in text, text
        assert "12.3" in text and "20.0" in text, text
        stub.cast_waited = 0.0
        stub.cast_age = 25.0
        out = server.tool_player_cast(
            {"spell_id": MAGE_ARMOR, "timeout": 0.1})
        assert "Post-login settle" not in \
            out["content"][0]["text"]
    with_stub(t_settle_report)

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

    # ---- settle wait (fake clock: now moves only via
    # sleep, so the 20 s hold runs instantly)
    assert CAST_SETTLE_SECONDS == 20.0
    clock = FakeClock(1000.0)
    orig_time = session_module.time
    try:
        session_module.time = clock
        # Fresh entry: the cast waits out the settle.
        s = PlayerSession()
        s.state = "in-world"
        s.in_world_at = 1000.0
        res = s.cast_spell(MAGE_ARMOR, 0)
        assert res["waited_s"] == 20.0 and res["age_s"] == 20.0 and res["queued"], res
        assert clock.sleeps, "fresh cast did not sleep"
        assert abs(sum(clock.sleeps) - 20.0) < 1e-9
        assert clock.now >= 1020.0
        sent = s._raw_queue.get_nowait()
        assert sent == build_input_cast_spell(
            MAGE_ARMOR, 0, 0, 0, 0, None, None, 0), sent.hex()

        # Settled entry: no wait, frame out at once.
        clock.sleeps.clear()
        s = PlayerSession()
        s.state = "in-world"
        s.in_world_at = 970.0
        res = s.cast_spell(MAGE_ARMOR, 0)
        assert res["waited_s"] == 0.0 and res["age_s"] == 50.0 and res["queued"], res
        assert clock.sleeps == [], clock.sleeps
        s._raw_queue.get_nowait()

        # Cast-only: rest and use send immediately on a
        # fresh seat - no settle sleep for either.
        clock.sleeps.clear()
        s = PlayerSession()
        s.state = "in-world"
        s.in_world_at = clock.now
        s.rest()
        s.use_object(0x11223344)
        assert clock.sleeps == [], clock.sleeps
        q = [s._raw_queue.get_nowait() for _ in range(2)]
        assert q[0] == build_input_rest()
        assert q[1] == build_input_use_object(0x11223344)

        # No anchor (bare session): sends immediately.
        clock.sleeps.clear()
        s = PlayerSession()
        s.state = "in-world"
        res = s.cast_spell(MAGE_ARMOR, 0)
        assert res["waited_s"] == 0.0 and res["age_s"] is None and res["queued"], res
        assert clock.sleeps == [], clock.sleeps
        s._raw_queue.get_nowait()
    finally:
        session_module.time = orig_time

    print("test_player_cast: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
