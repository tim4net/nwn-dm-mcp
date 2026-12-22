#!/usr/bin/env python3
"""player_cast_spell_like + player_resolve_tag tests.

SLA pins:
  - the tool passes spell/caster_level/flags/target/
    position through to cast_spell_like_ability (wire
    6/23) in every form (bare, target, position,
    combined), defaults caster_level 1 / flags 0;
  - bad shapes for every field refuse before the
    session is touched, with exact messages; a session
    refusal surfaces as ToolError;
  - the witness text names the SpecAbilityList gate
    (item casts are refused pre-queue at
    GetIsInSpellLikeAbilityList; potions ride use_item
    6/9), stays honest when no server text arrives,
    and reports server text that arrives after send;
  - the session method queues golden wire bytes per
    form behind the real in-world gate;
  - the registry carries both tools with their exact
    advertised parameter surface.

Resolve-tag pins:
  - parse_inspect_result parses every consumer form
    full-field (hex oid, type, loc with negative
    coords, nth) and refuses refusals/garbage;
  - the tool queues a bridge inspect row, polls that
    row, and reports the live oid once the consumer
    lands it (simulated by a thread flipping the
    enqueued row by id), for default and nonzero nth;
  - expiry, refused, done-without-oid, corrupt-DB and
    missing-directory legs report exact text/isError;
  - the static-directory fallback is fixture-backed;
    no bridge DB serves static only and says so; an
    unknown tag with no static instance is an error;
  - garbage tag/nth/wait_s/bridge_db refuse
    pre-enqueue; nth boundary pinned both sides;
    bridge_db argument wins over CTX.

Audit fix (#525): every verdict goes through check()
with an explicit counter (PASS survives python3 -O,
AST no-bare-assert self-check), exact rendered text
instead of substrings, golden session queue bytes,
message-pinned refusal matrices, deterministic
row-bound resolve legs, fixture static directory,
registry parameter-surface pins.

Run: python3 tests/test_player_cast_spell_like.py
"""
import ast
import math
import os
import queue
import sqlite3
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.bridge import parse_inspect_result  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


MAGE_ARMOR = 102
TARGET = 0x7FFFFFFF

SLA_HEAD = (
    "Spell-like cast sent on the player session "
    "(wire message 6/23, spell %d, caster level %d, "
    "flags 0x%02x). True spell-like abilities only: "
    "the spell must be in the creature's "
    "SpecAbilityList or the server refuses pre-queue "
    "at GetIsInSpellLikeAbilityList, silently. Item "
    "casts and potions ride player_inventory use_item "
    "(6/9); memorized spells ride player_cast (6/12).")
SLA_NO_TEXT = (
    "No new server text within %s s - the send is "
    "queued regardless. Refusals on this path are "
    "silent; there is no deny frame, so no text is "
    "not proof of failure. Witness the effect "
    "server-side and the SpecAbilityList ready flag "
    "in the saved .bic after logout.")


class StubPlayer:
    def __init__(self):
        self.sla_calls = []
        self.sla_error = None
        self.texts = []
        self.arrive_text = None
        self.waited_s = 0.0
        self.age_s = 99.0

    def cast_spell_like_ability(self, spell_id,
                                caster_level=0, flags=0,
                                target=None, position=None):
        if self.sla_error is not None:
            raise self.sla_error
        self.sla_calls.append(
            (spell_id, caster_level, flags, target,
             position))
        if self.arrive_text is not None:
            self.texts.append(self.arrive_text)
        return {"waited_s": self.waited_s,
                "age_s": self.age_s}

    def perception_snapshot(self):
        return {"server_texts": [
            {"text": t, "age_s": 0.1, "seq": i + 1}
            for i, t in enumerate(self.texts)]}


def text_of(out):
    check(set(out) >= {"content", "isError"},
          "result shape %r" % (out,))
    return out["content"][0]["text"]


def expect_tool_error(fn, args, message):
    try:
        fn(args)
    except server.ToolError as e:
        check(str(e) == message,
              "error %r != %r for %r" % (str(e), message,
                                         args))
        return
    raise AssertionError(
        "expected ToolError for %r" % (args,))


class isolated_ctx:
    """Pin CTX + env + static directory for a leg."""

    def __init__(self, player=None, player_world=None,
                 bridge_db=None, static=None):
        self.player = player
        self.player_world = player_world
        self.bridge_db = bridge_db
        self.static = static

    def __enter__(self):
        self.saved = (server.CTX.player,
                      server.CTX.player_world,
                      server.CTX.bridge_db,
                      server._static_tag_matches,
                      os.environ.get("NWN_BRIDGE_DB"),
                      os.environ.get(
                          "NWN_PLAYER_WORLD_DB"))
        server.CTX.player = self.player
        server.CTX.player_world = self.player_world
        server.CTX.bridge_db = self.bridge_db
        if self.static is not None:
            server._static_tag_matches = self.static
        os.environ.pop("NWN_BRIDGE_DB", None)
        os.environ.pop("NWN_PLAYER_WORLD_DB", None)
        return self

    def __exit__(self, *exc):
        (server.CTX.player, server.CTX.player_world,
         server.CTX.bridge_db,
         server._static_tag_matches,
         env_bridge, env_world) = self.saved
        for key, val in (("NWN_BRIDGE_DB", env_bridge),
                         ("NWN_PLAYER_WORLD_DB",
                          env_world)):
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        return False


FIXTURE_MATCH = [{
    "area_resref": "fixarea", "area_tag": "FixArea",
    "kind": "creature", "name": "Fixture Miner",
    "resref": "fixminer", "position": [1.5, 2.5, 0.0]}]
FIXTURE_STATIC_TXT = (
    "Static area directory (authored state, NOT live; "
    "first 1 instance(s) of tag 'DwarfMiner'):\n"
    "- creature Fixture Miner (resref fixminer) in "
    "area FixArea (fixarea) @ (1.5, 2.5, 0.0)")
NO_STATIC_TXT = (
    "Static area directory has no authored instance "
    "of tag '%s' either - check the spelling, or the "
    "object is spawned at runtime. A dm_spawn creature "
    "carries its effective spawn tag (the target_tag "
    "given, or RGX_SPAWN_<spawn row id> when omitted), "
    "never its resref - resolve that tag, or use the "
    "oid from seat perception (#90).")


def fixture_static(tag, limit=8):
    return list(FIXTURE_MATCH) if tag == "DwarfMiner" \
        else []


def test_sla_tool_pass_forms():
    stub = StubPlayer()
    with isolated_ctx(player=stub):
        # target form, exact full text
        out = server.tool_player_cast_spell_like(
            {"spell_id": MAGE_ARMOR, "caster_level": 5,
             "flags": 1, "target": TARGET,
             "timeout": 0.1})
        check(stub.sla_calls == [
            (MAGE_ARMOR, 5, 1, TARGET, None)],
            stub.sla_calls)
        check(out["isError"] is False, out)
        check(text_of(out) == (
            SLA_HEAD % (MAGE_ARMOR, 5, 1) + "\n"
            + SLA_NO_TEXT % "0.1"), text_of(out))
        # defaults: caster_level 1, flags 0
        out = server.tool_player_cast_spell_like(
            {"spell_id": 43, "timeout": 0.1})
        check(stub.sla_calls[-1] == (43, 1, 0, None,
                                     None),
              stub.sla_calls)
        check(text_of(out) == (
            SLA_HEAD % (43, 1, 0) + "\n"
            + SLA_NO_TEXT % "0.1"), text_of(out))
        # position form (flags 2) positively passed
        out = server.tool_player_cast_spell_like(
            {"spell_id": 43, "caster_level": 7,
             "flags": 2, "position": [1.5, -2.5, 3.25],
             "timeout": 0.1})
        check(stub.sla_calls[-1] == (
            43, 7, 2, None, (1.5, -2.5, 3.25)),
            stub.sla_calls)
        check(text_of(out) == (
            SLA_HEAD % (43, 7, 2) + "\n"
            + SLA_NO_TEXT % "0.1"), text_of(out))
        # combined form (flags 3), distinct values
        out = server.tool_player_cast_spell_like(
            {"spell_id": 44, "caster_level": 9,
             "flags": 3, "target": 0x7FFFFFFE,
             "position": [10, 20, 0], "timeout": 0.1})
        check(stub.sla_calls[-1] == (
            44, 9, 3, 0x7FFFFFFE, (10.0, 20.0, 0.0)),
            stub.sla_calls)
        check(text_of(out).split("\n")[0]
              == SLA_HEAD % (44, 9, 3), text_of(out))
        # boundaries: spell 0 / max, level 60, timeout 0
        server.tool_player_cast_spell_like(
            {"spell_id": 0, "caster_level": 60,
             "timeout": 0})
        check(stub.sla_calls[-1] == (0, 60, 0, None,
                                     None),
              stub.sla_calls)
        server.tool_player_cast_spell_like(
            {"spell_id": 0xFFFFFFFF, "timeout": 0})
        check(stub.sla_calls[-1] == (
            0xFFFFFFFF, 1, 0, None, None), stub.sla_calls)
        # numeric-string coercions pinned as-is (the
        # _int_arg/_position_arg family accepts them)
        server.tool_player_cast_spell_like(
            {"spell_id": 43, "caster_level": "5",
             "flags": 2, "position": ["1", 0, 0],
             "timeout": 0})
        check(stub.sla_calls[-1] == (
            43, 5, 2, None, (1.0, 0.0, 0.0)),
            stub.sla_calls)
        # OBJECT_INVALID target passes the tool layer
        # as-is (session/builder own that refusal)
        server.tool_player_cast_spell_like(
            {"spell_id": 43, "flags": 1,
             "target": 0x7F000000, "timeout": 0})
        check(stub.sla_calls[-1] == (
            43, 1, 1, 0x7F000000, None), stub.sla_calls)


def test_sla_tool_text_and_settle():
    stub = StubPlayer()
    stub.arrive_text = "SpecAbility ready."
    stub.waited_s = 2.5
    stub.age_s = 30.0
    with isolated_ctx(player=stub):
        out = server.tool_player_cast_spell_like(
            {"spell_id": 43, "timeout": 0.5})
        check(text_of(out) == (
            SLA_HEAD % (43, 1, 0) + "\n"
            "Post-login settle: waited 2.5 s before "
            "sending, so the cast went out 30.0 s after "
            "in-world entry (cast-family threshold). "
            "The watch window is 0.5 s after queue, so "
            "total elapsed is settle plus watch.\n"
            "New server text within the watch window "
            "(unbound - not bound to this verb; any "
            "post-queue text reads this way): "
            "\"SpecAbility ready.\"."), text_of(out))
        check(out["isError"] is False, out)


def test_sla_tool_refusals():
    stub = StubPlayer()
    tool = "player_cast_spell_like"
    cases = [
        ({}, "%s 'spell_id' must be an integer "
             "0..4294967295, got None" % tool),
        ({"spell_id": "x"},
         "%s 'spell_id' must be an integer, got 'x'"
         % tool),
        ({"spell_id": True},
         "%s 'spell_id' must be an integer, got True"
         % tool),
        ({"spell_id": 1.5},
         "%s 'spell_id' must be an integer, got 1.5"
         % tool),
        ({"spell_id": -1},
         "%s 'spell_id' must be an integer "
         "0..4294967295, got -1" % tool),
        ({"spell_id": 0x100000000},
         "%s 'spell_id' must be an integer "
         "0..4294967295, got 4294967296" % tool),
        ({"spell_id": 43, "caster_level": 0},
         "%s 'caster_level' must be an integer 1..60, "
         "got 0" % tool),
        ({"spell_id": 43, "caster_level": 61},
         "%s 'caster_level' must be an integer 1..60, "
         "got 61" % tool),
        ({"spell_id": 43, "caster_level": True},
         "%s 'caster_level' must be an integer, got "
         "True" % tool),
        ({"spell_id": 43, "caster_level": 1.5},
         "%s 'caster_level' must be an integer, got "
         "1.5" % tool),
        ({"spell_id": 43, "flags": 4},
         "%s 'flags' must be an integer 0..3, got 4"
         % tool),
        ({"spell_id": 43, "flags": 8},
         "%s 'flags' must be an integer 0..3, got 8"
         % tool),
        ({"spell_id": 43, "flags": -1},
         "%s 'flags' must be an integer 0..3, got -1"
         % tool),
        ({"spell_id": 43, "flags": True},
         "%s 'flags' must be an integer, got True"
         % tool),
        ({"spell_id": 43, "flags": 1.0},
         "%s 'flags' must be an integer, got 1.0"
         % tool),
        ({"spell_id": 43, "flags": 1},
         "%s flags HAS_TARGET (0x1) needs 'target' - "
         "the target's object id" % tool),
        ({"spell_id": 43, "flags": 2},
         "%s flags HAS_POSITION (0x2) needs "
         "'position' - [x, y, z]" % tool),
        ({"spell_id": 43, "flags": 2,
          "position": [1, 2]},
         "%s 'position' must be [x, y, z] numbers, "
         "got [1, 2]" % tool),
        ({"spell_id": 43, "flags": 2,
          "position": [1, 2, 3, 4]},
         "%s 'position' must be [x, y, z] numbers, "
         "got [1, 2, 3, 4]" % tool),
        ({"spell_id": 43, "flags": 2,
          "position": "xyz"},
         "%s 'position' must be [x, y, z] numbers, "
         "got 'xyz'" % tool),
        ({"spell_id": 43, "flags": 2,
          "position": [math.nan, 0, 0]},
         "%s 'position' must be [x, y, z] finite "
         "numbers, got [nan, 0, 0]" % tool),
        ({"spell_id": 43, "flags": 2,
          "position": [math.inf, 0, 0]},
         "%s 'position' must be [x, y, z] finite "
         "numbers, got [inf, 0, 0]" % tool),
        ({"spell_id": 43, "flags": 2,
          "position": [True, 0, 0]},
         "%s 'position' must be [x, y, z] finite "
         "numbers, got [True, 0, 0]" % tool),
        ({"spell_id": 43, "flags": 1, "target": 0},
         "%s 'target' must be a positive 32-bit object "
         "id, got 0 - 0/negative/over-range oids mask "
         "to a different object on the wire" % tool),
        ({"spell_id": 43, "flags": 1, "target": -1},
         "%s 'target' must be a positive 32-bit object "
         "id, got -1 - 0/negative/over-range oids mask "
         "to a different object on the wire" % tool),
        ({"spell_id": 43, "flags": 1,
          "target": 0x100000000},
         "%s 'target' must be a positive 32-bit object "
         "id, got 4294967296 - 0/negative/over-range "
         "oids mask to a different object on the wire"
         % tool),
        ({"spell_id": 43, "flags": 1, "target": "x"},
         "%s needs integer 'target' - the target game "
         "object id (perception stream/roster, or DM "
         "inspect)" % tool),
        ({"spell_id": 43, "flags": 1, "target": True},
         "%s needs integer 'target', got True - a "
         "bool/float oid would silently target a "
         "different object" % tool),
        ({"spell_id": 43, "target": 123},
         "%s 'target' needs flags HAS_TARGET (0x1)"
         % tool),
        ({"spell_id": 43, "position": [1, 2, 3]},
         "%s 'position' needs flags HAS_POSITION "
         "(0x2)" % tool),
        ({"spell_id": 43, "timeout": -1},
         "%s timeout must be a finite number of "
         "seconds >= 0 and <= 60, got -1" % tool),
        ({"spell_id": 43, "timeout": "x"},
         "%s timeout must be a finite number of "
         "seconds >= 0 and <= 60, got 'x'" % tool),
        ({"spell_id": 43, "timeout": True},
         "%s timeout must be a finite number of "
         "seconds >= 0 and <= 60, got True" % tool),
        ({"spell_id": 43, "timeout": math.nan},
         "%s timeout must be a finite number of "
         "seconds >= 0 and <= 60, got nan" % tool),
        ({"spell_id": 43, "timeout": math.inf},
         "%s timeout must be a finite number of "
         "seconds >= 0 and <= 60, got inf" % tool),
    ]
    with isolated_ctx(player=stub):
        for args, message in cases:
            n = len(stub.sla_calls)
            expect_tool_error(
                server.tool_player_cast_spell_like,
                args, message)
            check(len(stub.sla_calls) == n,
                  "refusal touched session: %r" % (args,))
        # session refusals surface verbatim as ToolError
        stub.sla_error = SessionError("not in-world")
        expect_tool_error(
            server.tool_player_cast_spell_like,
            {"spell_id": 43}, "not in-world")
        stub.sla_error = ValueError("bad frame shape")
        expect_tool_error(
            server.tool_player_cast_spell_like,
            {"spell_id": 43}, "bad frame shape")


def bare_session(state="in-world"):
    s = PlayerSession.__new__(PlayerSession)
    s._raw_queue = queue.Queue()
    s._state_lock = threading.Lock()
    s.state = state
    s.in_world_at = None
    s.connected_at = None
    s._witness_generation = 0
    s.server_messages_total = 0
    return s


def test_sla_session_queue():
    # golden wire bytes per form (not builder-derived)
    goldens = [
        ((MAGE_ARMOR, 5, 1, TARGET, None),
         "70062311000000660000000501ffffff7f00"),
        ((43, 1, 0, None, None),
         "7006230d0000002b000000010000"),
        ((43, 2, 2, None, (1.5, -2.5, 3.25)),
         "700623190000002b00000002020000c03f000020c0"
         "0000504000"),
        ((43, 3, 3, 0x7FFFFFFE, (10.0, 20.0, 0.0)),
         "7006231d0000002b0000000303feffff7f00002041"
         "0000a0410000000000"),
    ]
    for args, golden in goldens:
        s = bare_session()
        res = s.cast_spell_like_ability(*args)
        check(res["queued"] is True, res)
        check(res["waited_s"] == 0.0, res)
        check(res["age_s"] is None, res)
        check(res["state"] == "in-world", res)
        sent = s._raw_queue.get_nowait()
        check(sent.hex() == golden,
              "%r != %r" % (sent.hex(), golden))
        check(s._raw_queue.empty(),
              "duplicate send queued for %r" % (args,))
    # real gate, refusing state: nothing queued
    s = bare_session(state="lobby")
    try:
        s.cast_spell_like_ability(MAGE_ARMOR, 5, 1, TARGET)
        raise AssertionError("lobby cast not refused")
    except SessionError as e:
        check(str(e) == "cannot cast a spell-like "
                        "ability while session is lobby",
              str(e))
    check(s._raw_queue.empty(), "lobby cast queued")


def test_parse_inspect_result():
    forms = [
        ("RESULT:oid:7fffffff type:1 "
         "loc:thereachingwoods:-28.72:-117.74:-0.50 "
         "nth:3",
         {"oid": 0x7FFFFFFF, "type": 1,
          "area_tag": "thereachingwoods",
          "position": (-28.72, -117.74, -0.5),
          "nth": 3}),
        # deployed consumer omits the RESULT: prefix
        ("oid:7ffffffe type:1 "
         "loc:TheReachingWoodsSouth:28.72:117.74:0.00 "
         "nth:0",
         {"oid": 0x7FFFFFFE, "type": 1,
          "area_tag": "TheReachingWoodsSouth",
          "position": (28.72, 117.74, 0.0), "nth": 0}),
        # newer consumer: no oid at all
        ("done: inspect type=door "
         "tag=dmfi_start_door_merchants "
         "name=\"dmfi_start_door_merchants\" "
         "resref=nw_door_metal area=dmfi_start_area "
         "pos=(35.0,20.0,0.0) locked=0 open=1 nth=0",
         {"oid": None, "type": "door",
          "area_tag": "dmfi_start_area",
          "position": (35.0, 20.0, 0.0), "nth": 0}),
        ("done: inspect type=creature oid:0000002a "
         "tag=X name=\"X\" resref=r area=A "
         "pos=(-1.5,-2.5,0.0) hp=5/5 pc=0 nth=2",
         {"oid": 0x2A, "type": "creature",
          "area_tag": "A",
          "position": (-1.5, -2.5, 0.0), "nth": 2}),
        ("RESULT:oid:0000001a",
         {"oid": 0x1A, "type": None, "area_tag": None,
          "position": None, "nth": None}),
        ("  RESULT:oid:0000001a  ",
         {"oid": 0x1A, "type": None, "area_tag": None,
          "position": None, "nth": None}),
    ]
    for payload, expected in forms:
        check(parse_inspect_result(payload) == expected,
              "%r -> %r" % (payload,
                            parse_inspect_result(payload)))
    garbage = [
        "no such tag: X (nth 0)", "", "  ", None, 123,
        ["x"], {"a": 1}, b"RESULT:oid:0000001a",
        "RESULT:oid:zzzz", "RESULT:oid:123456789",
        "RESULT:oid:00000000", "RESULT:oid:7f000000",
        "RESULT:oid:ffffffff",
        "RESULT:oid:0000001a oid:0000001b",
        "RESULT:oid:0000001a extra tokens here",
        "RESULT:oid:0000001a type:abc",
        "RESULT:oid:0000001a nth:-1",
        "RESULT:oid:0000001a nth:999999999999",
        "done: inspect type=door type=creature tag=X "
        "area=A pos=(1,2,3) nth=0",
        "garbage", "RESULT:", "oid:",
    ]
    for payload in garbage:
        check(parse_inspect_result(payload) is None,
              "garbage accepted: %r -> %r"
              % (payload, parse_inspect_result(payload)))


def flip_enqueued_row(db, status, result):
    """Flip the first pending inspect row by its id,
    deterministically (poll for the row, no fixed
    sleep race). Returns (thread, captured dict)."""
    captured = {}

    def run():
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                con = sqlite3.connect(db, timeout=5)
                try:
                    row = con.execute(
                        "SELECT id FROM "
                        "bridge_action_queue WHERE "
                        "action='inspect' AND "
                        "status='pending' ORDER BY id"
                        ).fetchone()
                    if row is not None:
                        captured["id"] = row[0]
                        con.execute(
                            "UPDATE bridge_action_queue "
                            "SET status=?, result=? "
                            "WHERE id=?",
                            (status, result, row[0]))
                        con.commit()
                        return
                finally:
                    con.close()
            except sqlite3.Error:
                pass
            time.sleep(0.02)
        captured["id"] = None

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, captured


def queue_rows(db):
    con = sqlite3.connect(db)
    try:
        return con.execute(
            "SELECT id, action, actor_tag, target_tag, "
            "param, status FROM bridge_action_queue "
            "ORDER BY id").fetchall()
    finally:
        con.close()


def test_resolve_tag_live():
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        t, captured = flip_enqueued_row(
            db, "done",
            "RESULT:oid:7fffffff type:1 "
            "loc:dmfi_start_area:54.00:34.00:0.00 nth:0")
        with isolated_ctx(static=fixture_static):
            out = server.tool_player_resolve_tag(
                {"tag": "RGX_PC2", "bridge_db": db,
                 "wait_s": 5})
        t.join(5)
        check(captured.get("id") == 1, captured)
        check(out["isError"] is False, out)
        check(text_of(out) == (
            "Tag 'RGX_PC2' resolves LIVE to object "
            "0x7fffffff (2147483647), type 1, at "
            "dmfi_start_area:54.00:34.00:0.00 (bridge "
            "inspect row #1, server-side GetObjectByTag "
            "at the consumer heartbeat). Use this oid "
            "for player_attack / player_use / cast "
            "targets."), text_of(out))
        check(queue_rows(db) == [
            (1, "inspect", "", "RGX_PC2", None, "done")],
            queue_rows(db))


def test_resolve_tag_live_nonzero_nth():
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        t, captured = flip_enqueued_row(
            db, "done",
            "RESULT:oid:7ffffffe type:1 "
            "loc:FixArea:1.50:2.50:0.00 nth:2")
        with isolated_ctx(static=fixture_static):
            out = server.tool_player_resolve_tag(
                {"tag": "DwarfMiner", "bridge_db": db,
                 "wait_s": 5, "nth": 2})
        t.join(5)
        check(captured.get("id") == 1, captured)
        check(out["isError"] is False, out)
        check(text_of(out) == (
            "Tag 'DwarfMiner' nth 2 resolves LIVE to "
            "object 0x7ffffffe (2147483646), type 1, at "
            "FixArea:1.50:2.50:0.00 (bridge inspect row "
            "#1, server-side GetObjectByTag at the "
            "consumer heartbeat). Use this oid for "
            "player_attack / player_use / cast "
            "targets.\n" + FIXTURE_STATIC_TXT),
            text_of(out))
        check(queue_rows(db) == [
            (1, "inspect", "", "DwarfMiner", "2",
             "done")], queue_rows(db))


def test_resolve_tag_refused_and_static():
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        t, captured = flip_enqueued_row(
            db, "refused", "no such tag: DwarfMiner "
                           "(nth 0)")
        with isolated_ctx(static=fixture_static):
            out = server.tool_player_resolve_tag(
                {"tag": "DwarfMiner", "bridge_db": db,
                 "wait_s": 5})
        t.join(5)
        check(captured.get("id") == 1, captured)
        check(out["isError"] is False, out)
        check(text_of(out) == (
            "Tag 'DwarfMiner' does not resolve live: "
            "bridge inspect row #1 refused: no such "
            "tag: DwarfMiner (nth 0)\n"
            + FIXTURE_STATIC_TXT), text_of(out))


def test_resolve_tag_refused_unknown():
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        t, captured = flip_enqueued_row(
            db, "refused", "no such tag: NoSuchTagXYZ123 "
                           "(nth 0)")
        with isolated_ctx(static=fixture_static):
            out = server.tool_player_resolve_tag(
                {"tag": "NoSuchTagXYZ123",
                 "bridge_db": db, "wait_s": 5})
        t.join(5)
        check(captured.get("id") == 1, captured)
        check(out["isError"] is True, out)
        check(text_of(out) == (
            "Tag 'NoSuchTagXYZ123' does not resolve "
            "live: bridge inspect row #1 refused: no "
            "such tag: NoSuchTagXYZ123 (nth 0)\n"
            + NO_STATIC_TXT % "NoSuchTagXYZ123"),
            text_of(out))


def test_resolve_tag_expiry_and_done_shapes():
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        with isolated_ctx(static=fixture_static):
            # expiry: row stays pending, wait 0
            out = server.tool_player_resolve_tag(
                {"tag": "RGX_PC2", "bridge_db": db,
                 "wait_s": 0})
            check(out["isError"] is True, out)
            check(text_of(out) == (
                "Bridge inspect row #1 still 'pending' "
                "after 0 s - the consumer heartbeat has "
                "not landed it; read the row later or "
                "retry with a longer wait_s.\n"
                + NO_STATIC_TXT % "RGX_PC2"),
                text_of(out))
            # nth boundary, largest accepted enqueues
            out = server.tool_player_resolve_tag(
                {"tag": "RGX_PC2", "bridge_db": db,
                 "wait_s": 0, "nth": 999999999})
            check("row #2 still 'pending'"
                  in text_of(out), text_of(out))
        check(queue_rows(db) == [
            (1, "inspect", "", "RGX_PC2", None,
             "pending"),
            (2, "inspect", "", "RGX_PC2", "999999999",
             "pending")], queue_rows(db))
    # done but no oid in the consumer result
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        payload = ("done: inspect type=door "
                   "tag=dmfi_start_door_merchants "
                   "name=\"x\" resref=nw_door_metal "
                   "area=dmfi_start_area "
                   "pos=(35.0,20.0,0.0) locked=0 "
                   "open=1 nth=0")
        t, captured = flip_enqueued_row(db, "done",
                                        payload)
        with isolated_ctx(static=fixture_static):
            out = server.tool_player_resolve_tag(
                {"tag": "NoSuchTagXYZ123",
                 "bridge_db": db, "wait_s": 5})
        t.join(5)
        check(captured.get("id") == 1, captured)
        check(out["isError"] is True, out)
        check(text_of(out) == (
            "Tag 'NoSuchTagXYZ123' exists LIVE (door "
            "at dmfi_start_area:35.00:20.00:0.00, "
            "bridge inspect row #1) but the deployed "
            "consumer result carries NO oid - tag->oid "
            "cannot complete until the consumer reports "
            "it again (the oid: form). Raw: " + payload
            + "\n" + NO_STATIC_TXT % "NoSuchTagXYZ123"),
            text_of(out))
    # done with garbage result
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        t, captured = flip_enqueued_row(db, "done",
                                        "banana")
        with isolated_ctx(static=fixture_static):
            out = server.tool_player_resolve_tag(
                {"tag": "NoSuchTagXYZ123",
                 "bridge_db": db, "wait_s": 5})
        t.join(5)
        check(captured.get("id") == 1, captured)
        check(out["isError"] is True, out)
        check(text_of(out) == (
            "Bridge inspect row #1 finished but its "
            "result carries no oid: 'banana'\n"
            + NO_STATIC_TXT % "NoSuchTagXYZ123"),
            text_of(out))


def test_resolve_tag_bridge_failures():
    with tempfile.TemporaryDirectory() as td:
        bad = os.path.join(td, "bad.db")
        with open(bad, "wb") as f:
            f.write(b"not a database at all" * 10)
        with isolated_ctx(static=fixture_static):
            out = server.tool_player_resolve_tag(
                {"tag": "DwarfMiner", "bridge_db": bad,
                 "wait_s": 0})
            check(out["isError"] is False, out)
            check(text_of(out) == (
                "Bridge inspect unavailable: cannot open "
                "bridge DB '%s': file is not a database\n"
                % bad + FIXTURE_STATIC_TXT),
                text_of(out))
            missing_dir = os.path.join(td, "nope")
            out = server.tool_player_resolve_tag(
                {"tag": "DwarfMiner",
                 "bridge_db": os.path.join(missing_dir,
                                           "w.db"),
                 "wait_s": 0})
            check(out["isError"] is False, out)
            check(text_of(out) == (
                "Bridge inspect unavailable: bridge DB "
                "directory does not exist: %s\n"
                % missing_dir + FIXTURE_STATIC_TXT),
                text_of(out))


def test_resolve_tag_no_bridge():
    with isolated_ctx(static=fixture_static):
        out = server.tool_player_resolve_tag(
            {"tag": "DwarfMiner"})
        check(out["isError"] is False, out)
        check(text_of(out) == (
            "No bridge DB configured (pass bridge_db, "
            "connect the player seat with world_db, or "
            "set NWN_BRIDGE_DB): no live oid can be "
            "resolved from here.\n"
            + FIXTURE_STATIC_TXT), text_of(out))
        out = server.tool_player_resolve_tag(
            {"tag": "NoSuchTagXYZ123"})
        check(out["isError"] is True, out)
        check(text_of(out) == (
            "No bridge DB configured (pass bridge_db, "
            "connect the player seat with world_db, or "
            "set NWN_BRIDGE_DB): no live oid can be "
            "resolved from here.\n"
            + NO_STATIC_TXT % "NoSuchTagXYZ123"),
            text_of(out))


def test_resolve_tag_refusals():
    tool = "player_resolve_tag"
    nth_msg = ("%s 'nth' must be an integer between 0 "
               "and 999999999 (the consumer refuses a "
               "longer nth outright)" % tool)
    cases = [
        ({}, "%s needs 'tag' (the object Tag to "
             "resolve)" % tool),
        ({"tag": ""}, "%s needs 'tag' (the object Tag "
                      "to resolve)" % tool),
        ({"tag": "   "}, "%s needs 'tag' (the object "
                         "Tag to resolve)" % tool),
        ({"tag": None}, "%s needs 'tag' (the object "
                        "Tag to resolve)" % tool),
        ({"tag": 123},
         "%s 'tag' must be a string tag, got 123 - a "
         "non-string tag coerces in the TEXT row column "
         "to a tag the caller never named" % tool),
        ({"tag": "X", "nth": -1}, nth_msg),
        ({"tag": "X", "nth": True}, nth_msg),
        ({"tag": "X", "nth": 1.5}, nth_msg),
        ({"tag": "X", "nth": "2"}, nth_msg),
        ({"tag": "X", "nth": 1000000000}, nth_msg),
        ({"tag": "X", "wait_s": -1},
         "%s 'wait_s' must be a finite number >= 0, "
         "got -1" % tool),
        ({"tag": "X", "wait_s": "x"},
         "%s 'wait_s' must be a finite number, got 'x'"
         % tool),
        ({"tag": "X", "wait_s": True},
         "%s 'wait_s' must be a finite number, got "
         "True" % tool),
        ({"tag": "X", "wait_s": math.nan},
         "%s 'wait_s' must be a finite number >= 0, "
         "got nan" % tool),
        ({"tag": "X", "bridge_db": 123},
         "%s 'bridge_db' must be a string, got 123"
         % tool),
        ({"tag": "X", "bridge_db": ["x"]},
         "%s 'bridge_db' must be a string, got ['x']"
         % tool),
    ]
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "world.db")
        with isolated_ctx(static=fixture_static):
            for args, message in cases:
                full = dict(args)
                if "bridge_db" not in full:
                    full["bridge_db"] = db
                expect_tool_error(
                    server.tool_player_resolve_tag,
                    full, message)
        check(not os.path.exists(db),
              "refusal created/enqueued in bridge DB")


def test_resolve_tag_ctx_precedence():
    with tempfile.TemporaryDirectory() as td:
        ctx_db = os.path.join(td, "ctx.db")
        arg_db = os.path.join(td, "arg.db")
        with isolated_ctx(
                player_world={"db": ctx_db},
                static=fixture_static):
            out = server.tool_player_resolve_tag(
                {"tag": "RGX_PC2", "wait_s": 0})
            check("row #1 still 'pending'"
                  in text_of(out), text_of(out))
            check(os.path.exists(ctx_db),
                  "CTX player_world db not used")
            check(not os.path.exists(arg_db), arg_db)
            out = server.tool_player_resolve_tag(
                {"tag": "RGX_PC2", "wait_s": 0,
                 "bridge_db": arg_db})
            check("row #1 still 'pending'"
                  in text_of(out), text_of(out))
            check(os.path.exists(arg_db),
                  "bridge_db arg did not win over CTX")
        check(len(queue_rows(ctx_db)) == 1,
              queue_rows(ctx_db))
        check(len(queue_rows(arg_db)) == 1,
              queue_rows(arg_db))


def test_registry():
    sla = server._TOOL_MAP["player_cast_spell_like"]
    check(sla["handler"]
          is server.tool_player_cast_spell_like, sla)
    check(sla["inputSchema"] == {
        "type": "object",
        "properties": {
            "spell_id": {"type": "integer"},
            "caster_level": {"type": "integer"},
            "flags": {"type": "integer"},
            "target": {"type": "integer"},
            "position": {"type": "array",
                         "items": {"type": "number"}},
            "timeout": {"type": "number"}},
        "required": ["spell_id"]}, sla["inputSchema"])
    for phrase in ("wire message 6/23",
                   "SpecAbilityList",
                   "GetIsInSpellLikeAbilityList",
                   "use_item (6/9)"):
        check(phrase in sla["description"],
              "SLA description missing %r" % phrase)
    res = server._TOOL_MAP["player_resolve_tag"]
    check(res["handler"]
          is server.tool_player_resolve_tag, res)
    check(res["inputSchema"] == {
        "type": "object",
        "properties": {
            "tag": {"type": "string"},
            "nth": {"type": "integer", "minimum": 0,
                    "maximum": 999999999},
            "wait_s": {"type": "number"},
            "bridge_db": {"type": "string"}},
        "required": ["tag"]}, res["inputSchema"])
    for phrase in ("LIVE object id", "GetObjectByTag",
                   "static area directory",
                   "NWN_BRIDGE_DB"):
        check(phrase in res["description"],
              "resolve description missing %r" % phrase)


if __name__ == "__main__":
    test_sla_tool_pass_forms()
    test_sla_tool_text_and_settle()
    test_sla_tool_refusals()
    test_sla_session_queue()
    test_parse_inspect_result()
    test_resolve_tag_live()
    test_resolve_tag_live_nonzero_nth()
    test_resolve_tag_refused_and_static()
    test_resolve_tag_refused_unknown()
    test_resolve_tag_expiry_and_done_shapes()
    test_resolve_tag_bridge_failures()
    test_resolve_tag_no_bridge()
    test_resolve_tag_refusals()
    test_resolve_tag_ctx_precedence()
    test_registry()
    # AST self-check: no bare assert may return
    # (class 1).
    with open(os.path.realpath(__file__)) as f:
        tree = ast.parse(f.read())
    bare = [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check(bare == [], "bare asserts at %r" % bare)
    print("test_player_cast_spell_like: PASS "
          "(%d checks)" % CHECKS[0])
