#!/usr/bin/env python3
"""player_cast_spell_like + player_resolve_tag tests.

SLA pins:
  - the tool passes spell/caster_level/flags/target/
    position through to cast_spell_like_ability (wire
    6/23), defaults caster_level 1 / flags 0;
  - HAS_TARGET without target, HAS_POSITION without
    position, and a non-integer spell_id refuse before
    the session is touched; a session refusal surfaces
    as ToolError;
  - the witness text names the SpecAbilityList gate
    (item casts are refused pre-queue at
    GetIsInSpellLikeAbilityList; potions ride use_item
    6/9) and stays honest when no server text arrives;
  - the session method queues exactly
    build_input_cast_spell_like_ability bytes;
  - the registry carries both new tools.

Resolve-tag pins:
  - parse_inspect_result parses the consumer RESULT
    form (hex oid, type, loc with negative coords,
    nth) and refuses refusals/garbage;
  - the tool queues a bridge inspect row, polls it,
    and reports the live oid once the consumer lands
    it (simulated by a thread flipping the row);
  - a refused row reports no live resolution but
    still serves the static-directory authored
    instances; no bridge DB serves static only and
    says so; an unknown tag with no static instance
    is an error result;
  - garbage nth / missing tag refuse pre-enqueue.

Run: python3 tests/test_player_cast_spell_like.py
"""
import os
import sqlite3
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.bridge import parse_inspect_result  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_cast_spell_like_ability)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

MAGE_ARMOR = 102
TARGET = 0x7FFFFFFF


class StubPlayer:
    def __init__(self):
        self.sla_calls = []
        self.sla_error = None
        self.texts = []

    def cast_spell_like_ability(self, spell_id,
                                caster_level=0, flags=0,
                                target=None, position=None):
        if self.sla_error is not None:
            raise self.sla_error
        self.sla_calls.append(
            (spell_id, caster_level, flags, target,
             position))
        return {"waited_s": 0.0, "age_s": 99.0}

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


def text_of(out):
    return out["content"][0]["text"]


def expect_tool_error(fn, args):
    try:
        fn(args)
    except server.ToolError:
        return
    raise AssertionError(f"expected ToolError for {args}")


def test_sla_tool():
    def run(stub):
        out = server.tool_player_cast_spell_like(
            {"spell_id": MAGE_ARMOR, "caster_level": 5,
             "flags": 1, "target": TARGET, "timeout": 0.1})
        assert stub.sla_calls == [
            (MAGE_ARMOR, 5, 1, TARGET, None)], stub.sla_calls
        txt = text_of(out)
        assert "6/23" in txt and "SpecAbilityList" in txt
        assert "GetIsInSpellLikeAbilityList" in txt
        assert "use_item" in txt
        assert "not proof of failure" in txt
        # defaults
        server.tool_player_cast_spell_like(
            {"spell_id": 43, "timeout": 0.1})
        assert stub.sla_calls[-1] == (43, 1, 0, None, None)
        # refusals before the session
        n = len(stub.sla_calls)
        expect_tool_error(server.tool_player_cast_spell_like,
                          {"spell_id": "x"})
        expect_tool_error(server.tool_player_cast_spell_like,
                          {"spell_id": 43, "flags": 1})
        expect_tool_error(server.tool_player_cast_spell_like,
                          {"spell_id": 43, "flags": 2})
        expect_tool_error(server.tool_player_cast_spell_like,
                          {"spell_id": 43, "flags": 2,
                           "position": [1, 2]})
        assert len(stub.sla_calls) == n
        stub.sla_error = SessionError("not in-world")
        expect_tool_error(server.tool_player_cast_spell_like,
                          {"spell_id": 43})
    with_stub(run)


def test_sla_session_queue():
    s = PlayerSession.__new__(PlayerSession)
    import queue
    s._raw_queue = queue.Queue()
    s.in_world_at = None
    s.connected_at = None
    s._check_in_world = lambda what: None
    res = s.cast_spell_like_ability(MAGE_ARMOR, 5, 1, TARGET)
    assert res["waited_s"] == 0.0 and res["age_s"] is None and res["queued"], res
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_cast_spell_like_ability(
        MAGE_ARMOR, 5, 1, TARGET), sent.hex()


def test_parse_inspect_result():
    r = parse_inspect_result(
        "RESULT:oid:7fffffff type:1 "
        "loc:thereachingwoods:28.72:117.74:-0.00 nth:0")
    assert r["oid"] == 0x7FFFFFFF and r["type"] == 1
    assert r["area_tag"] == "thereachingwoods"
    assert r["position"] == (28.72, 117.74, 0.0)
    assert r["nth"] == 0
    # deployed consumer omits the RESULT: prefix (live
    # 2026-12-15 bridge row)
    r = parse_inspect_result(
        "oid:7ffffffe type:1 "
        "loc:TheReachingWoodsSouth:28.72:117.74:0.00 nth:0")
    assert r["oid"] == 0x7FFFFFFE and r["type"] == 1
    assert r["area_tag"] == "TheReachingWoodsSouth"
    # newer consumer: no oid at all (live 2026-12-15)
    r = parse_inspect_result(
        "done: inspect type=door "
        "tag=dmfi_start_door_merchants "
        "name=\"dmfi_start_door_merchants\" "
        "resref=nw_door_metal area=dmfi_start_area "
        "pos=(35.0,20.0,0.0) locked=0 open=1 nth=0")
    assert r["oid"] is None and r["type"] == "door"
    assert r["area_tag"] == "dmfi_start_area"
    assert r["position"] == (35.0, 20.0, 0.0)
    r = parse_inspect_result("RESULT:oid:0000001a")
    assert r["oid"] == 0x1A and r["type"] is None
    assert r["position"] is None and r["nth"] is None
    assert parse_inspect_result("no such tag: X (nth 0)") is None
    assert parse_inspect_result("") is None
    assert parse_inspect_result(None) is None


def _flip_row(db, status, result, delay=0.3):
    def run():
        time.sleep(delay)
        con = sqlite3.connect(db, timeout=10)
        try:
            con.execute(
                "UPDATE bridge_action_queue SET status=?,"
                " result=? WHERE action='inspect'",
                (status, result))
            con.commit()
        finally:
            con.close()
    threading.Thread(target=run, daemon=True).start()


def test_resolve_tag_live():
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        _flip_row(db, "done",
                  "RESULT:oid:7fffffff type:1 "
                  "loc:dmfi_start_area:54.00:34.00:0.00 nth:0")
        out = server.tool_player_resolve_tag(
            {"tag": "RGX_PC2", "bridge_db": db,
             "wait_s": 5})
        txt = text_of(out)
        assert not out["isError"], txt
        assert "0x7fffffff" in txt and "LIVE" in txt, txt
        con = sqlite3.connect(db)
        row = con.execute(
            "SELECT action, target_tag, param FROM"
            " bridge_action_queue").fetchone()
        con.close()
        assert row == ("inspect", "RGX_PC2", None), row


def test_resolve_tag_refused_and_static():
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        _flip_row(db, "refused",
                  "no such tag: DwarfMiner (nth 0)")
        out = server.tool_player_resolve_tag(
            {"tag": "DwarfMiner", "bridge_db": db,
             "wait_s": 5})
        txt = text_of(out)
        assert "does not resolve live" in txt, txt
        # static directory still answers (authored state)
        assert "Static area directory" in txt, txt
        assert "Dwarf Miner" in txt, txt


def test_resolve_tag_no_bridge_static_only():
    orig_world, orig_db = server.CTX.player_world, \
        server.CTX.bridge_db
    server.CTX.player_world = None
    server.CTX.bridge_db = None
    try:
        out = server.tool_player_resolve_tag(
            {"tag": "DwarfMiner"})
        txt = text_of(out)
        assert "No bridge DB configured" in txt, txt
        assert "Static area directory" in txt, txt
        out = server.tool_player_resolve_tag(
            {"tag": "NoSuchTagXYZ123"})
        assert out["isError"], text_of(out)
        expect_tool_error(server.tool_player_resolve_tag, {})
        expect_tool_error(server.tool_player_resolve_tag,
                          {"tag": "X", "nth": -1})
        expect_tool_error(server.tool_player_resolve_tag,
                          {"tag": "X", "nth": True})
        # 10+-digit nth: consumer IsIntegerString refuses it
        # as "bad nth" before resolution, so refuse here
        # instead of polling a doomed inspect row (#90).
        expect_tool_error(server.tool_player_resolve_tag,
                          {"tag": "X", "nth": 1000000000})
    finally:
        server.CTX.player_world = orig_world
        server.CTX.bridge_db = orig_db


def test_registry():
    assert "player_cast_spell_like" in server._TOOL_MAP
    assert server._TOOL_MAP["player_cast_spell_like"][
        "handler"] is server.tool_player_cast_spell_like
    assert "player_resolve_tag" in server._TOOL_MAP
    assert server._TOOL_MAP["player_resolve_tag"][
        "handler"] is server.tool_player_resolve_tag


if __name__ == "__main__":
    test_sla_tool()
    test_sla_session_queue()
    test_parse_inspect_result()
    test_resolve_tag_live()
    test_resolve_tag_refused_and_static()
    test_resolve_tag_no_bridge_static_only()
    test_registry()
    print("test_player_cast_spell_like: PASS")
