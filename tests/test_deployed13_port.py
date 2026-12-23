#!/usr/bin/env python3
"""Deployed-13 port (#24): desk-pinned surface for the 10
tools named below.

Provenance split (audit #558 class 8): this file pins
main-side builder bytes, session queueing, registry
binding, and follow_drive outcomes as they exist on main
today. It does NOT read a deployed tree, fixture, or hash,
so byte-identity with any deployed tree is a historical
provenance claim this file cannot prove and no longer
asserts. The 13-vs-10 accounting is likewise stated, not
solved: NAMES holds the 10 tools this port witness owns;
the other three deployed-13 tools are not named here and
no leg in this file accounts for them (residual).

Audit-hardened (#558): every verdict goes through check()
/ check_eq() / check_raises() with an explicit counter, so
the verdict survives python3 -O (the old 15 bare asserts
vanished there and PASS printed unconditionally); an AST
self-check pins zero bare asserts in this file. Builder
legs are full-frame goldens, u32 length field included
(the old legs pinned only m[:3] and m[7:]). Registry legs
pin handler identity and the exact input schema per tool,
not name presence alone. player_door_state gets builder
and session goldens; follow_drive gets exact result
dicts, queue-empty pins, per-reason fresh-entry negatives,
validator refusals, and arrived / refused / stuck /
vanished-at-reread / unverifiable / timeout outcomes on
fresh sessions. Session legs compare against hand-built
golden bytes (not the same builders), pin return values,
assert the queue empty after draining, and exercise the
off-world refusal of every method. The manual
area_loaded_reanswer leg pins the two-call counter, the
satisfies_entry=False gate state, and source attribution.

Residuals pinned as-is so a change is a visible diff, not
endorsed as contract: dm_setvar registry schema requires
only "name" (target and value optional at the schema
layer); player_area_loaded_reanswer schema has no
required keys; the door-state builder uses the wide
_oid_field, so module oid 0 and OBJECT_INVALID -1 build
valid-looking frames; a follow_drive slice refused by
drive_to reports slices 0 (the refused slice is not
counted); DM session verbs and change_door_state return
None while party_transfer returns a queued receipt.

Run: python3 tests/test_deployed13_port.py
"""
import ast
import math
import os
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import protocol as P  # noqa: E402
from nwn_dm_mcp import server as S  # noqa: E402
from nwn_dm_mcp.server import TOOLS  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    DMSession, PlayerSession, SessionError)

NAMES = ["dm_runscript", "dm_setvar", "dm_heal", "dm_kill",
         "dm_goto", "dm_select", "player_follow_drive",
         "player_party_transfer", "player_door_state",
         "player_area_loaded_reanswer"]

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (label, got, want))


def check_raises(exc, msg, fn, label):
    CHECKS[0] += 1
    try:
        fn()
    except exc as e:
        if str(e) != msg:
            raise AssertionError(
                "%s: message %r want %r" % (label, str(e), msg))
        return
    raise AssertionError("%s: no %s raised" % (label, exc))


def frame(major, minor, body):
    """Hand-built length-fielded golden frame: the u32
    length counts everything after the direction byte."""
    return (b"p" + bytes([major, minor])
            + struct.pack("<I", 6 + len(body)) + body)


def oid_body(oid):
    return struct.pack("<I", oid) + b"\x00"


def drain(sess, n, label):
    out = [sess._raw_queue.get_nowait() for _ in range(n)]
    check(sess._raw_queue.empty(),
          label + ": queue not empty after drain")
    return out


def registry_legs():
    by_name = {}
    for t in TOOLS:
        by_name.setdefault(t["name"], []).append(t)
    want = {
        "dm_runscript": (
            S.tool_dm_runscript,
            {"type": "object",
             "properties": {"script": {"type": "string"},
                            "target": {"type": "integer"}},
             "required": ["script"]}),
        # Residual: only "name" required at schema layer.
        "dm_setvar": (
            S.tool_dm_setvar,
            {"type": "object",
             "properties": {"target": {"type": "integer"},
                            "name": {"type": "string"},
                            "value": {"type": "integer"}},
             "required": ["name"]}),
        "dm_heal": (
            S.tool_dm_heal,
            {"type": "object",
             "properties": {"target": {"type": "integer"}},
             "required": ["target"]}),
        "dm_kill": (
            S.tool_dm_kill,
            {"type": "object",
             "properties": {"target": {"type": "integer"}},
             "required": ["target"]}),
        "dm_goto": (
            S.tool_dm_goto,
            {"type": "object",
             "properties": {"target": {"type": "integer"}},
             "required": ["target"]}),
        "dm_select": (
            S.tool_dm_select,
            {"type": "object",
             "properties": {"target": {"type": "integer"}},
             "required": ["target"]}),
        "player_follow_drive": (
            S.tool_player_follow_drive,
            {"type": "object",
             "properties": {
                 "object_id": {"type": "integer"},
                 "area_oid": {"type": "integer"},
                 "timeout": {"type": "number"},
                 "stop_radius": {"type": "number"}},
             "required": ["object_id"]}),
        "player_party_transfer": (
            S.tool_player_party_transfer,
            {"type": "object",
             "properties": {"object_id": {"type": "integer"}},
             "required": ["object_id"]}),
        "player_door_state": (
            S.tool_player_door_state,
            {"type": "object",
             "properties": {
                 "object_id": {"type": "integer"},
                 "animation": {"type": "integer"}},
             "required": ["object_id", "animation"]}),
        # Residual: no required keys at all.
        "player_area_loaded_reanswer": (
            S.tool_player_area_loaded_reanswer,
            {"type": "object",
             "properties": {"timeout": {"type": "number"}}}),
    }
    check_eq(sorted(want), sorted(NAMES), "registry want set")
    for n in NAMES:
        entries = by_name.get(n, [])
        check_eq(len(entries), 1, "registry count " + n)
        t = entries[0]
        check_eq(sorted(t.keys()),
                 ["description", "handler", "inputSchema",
                  "name"], "registry keys " + n)
        check(t["handler"] is want[n][0],
              "registry handler identity " + n)
        check_eq(t["inputSchema"], want[n][1],
                 "registry schema " + n)
        check(isinstance(t["description"], str)
              and len(t["description"]) > 20,
              "registry description " + n)
    # Swapped-handler guard: the four targeted verbs must
    # not share a handler object.
    handlers = [by_name[n][0]["handler"] for n in
                ("dm_heal", "dm_kill", "dm_goto", "dm_select")]
    check_eq(len({id(h) for h in handlers}), 4,
             "targeted handlers distinct")


def builder_goldens():
    # DM targeted verbs: full frame, length field included.
    for build, minor in [(P.build_dm_heal, 0x20),
                         (P.build_dm_kill, 0x21),
                         (P.build_dm_goto, 0x22),
                         (P.build_dm_select, 0x28)]:
        check_eq(build(0x7FFFF001),
                 frame(0x1F, minor, oid_body(0x7FFFF001)),
                 "targeted golden %#x" % minor)
        check_eq(build(1), frame(0x1F, minor, oid_body(1)),
                 "targeted oid 1 %#x" % minor)
        check_eq(build(0x7FFFFFFF),
                 frame(0x1F, minor, oid_body(0x7FFFFFFF)),
                 "targeted oid max %#x" % minor)
        # High-bit non-alias oid is a real target form.
        check_eq(build(0x80000001),
                 frame(0x1F, minor, oid_body(0x80000001)),
                 "targeted high-bit oid %#x" % minor)
    # Length field value itself, read back raw.
    m = P.build_dm_heal(0x7FFFF001)
    check_eq(struct.unpack("<I", m[3:7])[0], 11,
             "targeted length field")
    check_eq(len(m), 12, "targeted total length")

    check_eq(P.build_cheat_runscript("rgx_a1_clrarc", 0),
             frame(0x0F, 0x08,
                   struct.pack("<I", 13) + b"rgx_a1_clrarc"
                   + struct.pack("<I", 0) + b"\x00"),
             "runscript module golden")
    check_eq(P.build_cheat_runscript("s", 0x7FFFF009),
             frame(0x0F, 0x08,
                   struct.pack("<I", 1) + b"s"
                   + struct.pack("<I", 0x7FFFF009) + b"\x00"),
             "runscript nonzero target golden")
    check_eq(P.build_cheat_runscript("s"),
             P.build_cheat_runscript("s", 0),
             "runscript default target is module")

    check_eq(P.build_dm_setvar_int(0, "RGX_X", -3),
             frame(0x1F, 0x86,
                   b"\x00" + struct.pack("<I", 0)
                   + struct.pack("<I", 5) + b"RGX_X"
                   + struct.pack("<i", -3) + b"\x00"),
             "setvar golden")
    for val in (-0x80000000, 0x7FFFFFFF, 0):
        check_eq(P.build_dm_setvar_int(7, "N", val),
                 frame(0x1F, 0x86,
                       b"\x00" + struct.pack("<I", 7)
                       + struct.pack("<I", 1) + b"N"
                       + struct.pack("<i", val) + b"\x00"),
                 "setvar value edge %d" % val)

    check_eq(P.PARTY_MINOR_TRANSFER, 8, "party minor const")
    check_eq(P.build_party_transfer(0x7FFFF002),
             frame(0x0E, 0x08, oid_body(0x7FFFF002)),
             "party transfer golden")

    # Door state: every pinned selector, open and close.
    for anim in (21, 0, 1, 2, 3, 204, 205, 206):
        check_eq(P.build_input_change_door_state(0x1989, anim),
                 frame(0x06, 0x03,
                       struct.pack("<I", 0x1989)
                       + struct.pack("<H", anim) + b"\x00"),
                 "door golden anim %d" % anim)
    # Residual: wide oid field admits module / invalid.
    check_eq(P.build_input_change_door_state(0, 21),
             frame(0x06, 0x03,
                   struct.pack("<I", 0)
                   + struct.pack("<H", 21) + b"\x00"),
             "door module oid residual")
    check_eq(P.build_input_change_door_state(-1, 0),
             frame(0x06, 0x03,
                   struct.pack("<I", 0xFFFFFFFF)
                   + struct.pack("<H", 0) + b"\x00"),
             "door invalid oid residual")


def builder_validators():
    oid_msg = ("target_object_id must be an object id "
               "-1..4294967295, got %r")
    for build in (P.build_dm_heal, P.build_dm_kill,
                  P.build_dm_goto, P.build_dm_select):
        name = build.__name__
        for bad in (True, 0x100000000, -2, "5", 5.0, None):
            check_raises(
                ValueError, oid_msg % (bad,),
                lambda b=build, v=bad: b(v),
                "%s oid refusal %r" % (name, bad))
        check_raises(
            ValueError,
            "target_object_id must not be OBJECT_INVALID, "
            "got -1",
            lambda b=build: b(-1), name + " invalid refusal")
        check_raises(
            ValueError,
            "target_object_id must not be OBJECT_INVALID, "
            "got 4294967295",
            lambda b=build: b(0xFFFFFFFF),
            name + " invalid u32 refusal")
        for bad in (0, 0x80000000):
            check_raises(
                ValueError,
                "target_object_id must name a target object, "
                "not the module object 0",
                lambda b=build, v=bad: b(v),
                "%s module refusal %#x" % (name, bad))

    # Generic-minor guards refuse unnamed verbs.
    check_raises(
        ValueError,
        "minor must be a named DM targeted verb "
        "[32, 33, 34, 40], got 35",
        lambda: P.build_dm_targeted(0x23, 5),
        "dm generic minor refusal")
    check_raises(
        ValueError,
        "minor must be a named DM targeted verb "
        "[32, 33, 34, 40], got True",
        lambda: P.build_dm_targeted(True, 5),
        "dm generic bool minor refusal")
    for minor in (10, 12, 13, 0):
        check_raises(
            ValueError,
            "minor must be a named party verb "
            "[2, 7, 8, 9, 11], got %d" % minor,
            lambda mn=minor: P.build_party_action(mn, 5),
            "party generic minor refusal %d" % minor)
    check_raises(
        ValueError, "party-list carries oid 0, got 5",
        lambda: P.build_party_action(P.PARTY_MINOR_LIST, 5),
        "party list nonzero oid refusal")
    check_raises(
        ValueError,
        "party accept must name the inviter, not the "
        "decline sentinel 0x7f000000",
        lambda: P.build_party_action(
            P.PARTY_MINOR_ACCEPT, 0x7F000000),
        "party accept sentinel refusal")
    check_raises(
        ValueError,
        "object_id must name a target object, not the "
        "module object 0",
        lambda: P.build_party_transfer(0),
        "party transfer module refusal")

    # Chat-text validators via runscript script + setvar name.
    for bad in ("", "   ", 5, None):
        check_raises(
            ValueError,
            "script must be a non-empty string, got %r"
            % (bad,),
            lambda v=bad: P.build_cheat_runscript(v, 0),
            "runscript script refusal %r" % (bad,))
    for bad in ("a\x00b", "a\nb", "a\x7fb", "a\u200bb"):
        check_raises(
            ValueError,
            "script must not contain NUL/control characters",
            lambda v=bad: P.build_cheat_runscript(v, 0),
            "runscript control refusal %r" % (bad,))
    check_raises(
        ValueError, "script exceeds 16384 bytes",
        lambda: P.build_cheat_runscript("x" * 16385, 0),
        "runscript oversize refusal")
    ok = P.build_cheat_runscript("x" * 16384, 0)
    check_eq(struct.unpack("<I", ok[3:7])[0],
             6 + 4 + 16384 + 4 + 1, "runscript max length")
    check_raises(
        ValueError,
        "target_object_id must not be OBJECT_INVALID, "
        "got -1",
        lambda: P.build_cheat_runscript("s", -1),
        "runscript invalid target refusal")

    for bad in (True, 0x80000000, -0x80000001, "1", 1.5):
        check_raises(
            ValueError,
            "value must be a signed 32-bit int, got %r"
            % (bad,),
            lambda v=bad: P.build_dm_setvar_int(0, "N", v),
            "setvar value refusal %r" % (bad,))
    check_raises(
        ValueError,
        "name must be a non-empty string, got ''",
        lambda: P.build_dm_setvar_int(0, "", 1),
        "setvar empty name refusal")
    check_raises(
        ValueError,
        "target_object_id must not be OBJECT_INVALID, "
        "got -1",
        lambda: P.build_dm_setvar_int(-1, "N", 1),
        "setvar invalid target refusal")

    for bad in (210, -1, True, "21", 22):
        check_raises(
            ValueError,
            "animation must be a pinned door selector "
            "(21 open; 0/1/2/3/204/205/206 close), got %r"
            % (bad,),
            lambda v=bad: P.build_input_change_door_state(
                0x1989, v),
            "door animation refusal %r" % (bad,))
    check_raises(
        ValueError,
        "object_id must be an object id -1..4294967295, "
        "got True",
        lambda: P.build_input_change_door_state(True, 21),
        "door bool oid refusal")


def session_legs():
    dm = DMSession()
    check_eq(dm.state, "disconnected", "dm fresh state")
    # Off-world refusals, queue stays empty.
    off = [
        ("cannot heal while session is disconnected",
         lambda: dm.heal(5)),
        ("cannot kill while session is disconnected",
         lambda: dm.kill(5)),
        ("cannot goto while session is disconnected",
         lambda: dm.goto(5)),
        ("cannot select while session is disconnected",
         lambda: dm.select(5)),
        ("cannot run a script while session is "
         "disconnected",
         lambda: dm.run_script("s", 0)),
        ("cannot set a variable while session is "
         "disconnected",
         lambda: dm.set_var_int(0, "N", 1)),
    ]
    for msg, fn in off:
        check_raises(SessionError, msg, fn, "dm off-world")
    check(dm._raw_queue.empty(), "dm off-world queue empty")

    dm.state = "in-world"
    rets = [dm.heal(5), dm.kill(6), dm.goto(7), dm.select(8),
            dm.run_script("s", 0), dm.set_var_int(0, "N", 1)]
    check_eq(rets, [None] * 6, "dm verb returns residual")
    check_eq(drain(dm, 6, "dm queue"), [
        frame(0x1F, 0x20, oid_body(5)),
        frame(0x1F, 0x21, oid_body(6)),
        frame(0x1F, 0x22, oid_body(7)),
        frame(0x1F, 0x28, oid_body(8)),
        frame(0x0F, 0x08,
              struct.pack("<I", 1) + b"s"
              + struct.pack("<I", 0) + b"\x00"),
        frame(0x1F, 0x86,
              b"\x00" + struct.pack("<I", 0)
              + struct.pack("<I", 1) + b"N"
              + struct.pack("<i", 1) + b"\x00"),
    ], "dm queue goldens")
    # In-world validator refusal queues nothing.
    check_raises(
        ValueError,
        "target_object_id must name a target object, not "
        "the module object 0",
        lambda: dm.heal(0), "dm heal module refusal")
    check(dm._raw_queue.empty(), "dm refusal queue empty")

    pl = PlayerSession()
    check_eq(pl.state, "disconnected", "pl fresh state")
    for msg, fn in [
            ("cannot transfer party leadership while "
             "session is disconnected",
             lambda: pl.party_transfer(9)),
            ("cannot change a door state while session is "
             "disconnected",
             lambda: pl.change_door_state(0x1989, 21)),
            ("cannot re-answer AreaLoaded while session is "
             "disconnected",
             lambda: pl.area_loaded_reanswer()),
            ("cannot follow while session is disconnected",
             lambda: pl.follow_drive(0x7FFFF003,
                                     timeout=5.0))]:
        check_raises(SessionError, msg, fn, "pl off-world")
    check(pl._raw_queue.empty(), "pl off-world queue empty")

    pl.state = "in-world"
    receipt = pl.party_transfer(9)
    check_eq(sorted(receipt.keys()),
             ["generation", "queued", "queued_at",
              "server_text_seq", "state"],
             "party receipt keys")
    check_eq(receipt["queued"], True, "party receipt queued")
    check_eq(receipt["state"], "in-world",
             "party receipt state")
    check_eq(receipt["generation"], 0,
             "party receipt generation")
    check_eq(receipt["server_text_seq"], 0,
             "party receipt seq")
    check(isinstance(receipt["queued_at"], float),
          "party receipt queued_at type")
    check_eq(drain(pl, 1, "party queue"),
             [frame(0x0E, 0x08, oid_body(9))],
             "party queue golden")

    check_eq(pl.change_door_state(0x1989, 21), None,
             "door session return residual")
    check_eq(pl.change_door_state(0x1989, 0), None,
             "door close return")
    check_eq(drain(pl, 2, "door queue"), [
        frame(0x06, 0x03,
              struct.pack("<I", 0x1989)
              + struct.pack("<H", 21) + b"\x00"),
        frame(0x06, 0x03,
              struct.pack("<I", 0x1989)
              + struct.pack("<H", 0) + b"\x00"),
    ], "door queue goldens")


def area_legs():
    pl = PlayerSession()
    pl.state = "in-world"
    check_eq(pl.area_loaded_answers, 0, "area counter fresh")
    check_eq(pl._area_loaded_sent, False, "area gate fresh")
    pl._area_loaded_due_at = 12345.0
    pl.area_loaded_reanswer()
    check_eq(drain(pl, 1, "area queue 1"), [b"p\x04\x03"],
             "area frame 1")
    check_eq(pl.area_loaded_answers, 1, "area counter 1")
    pl.area_loaded_reanswer()
    check_eq(drain(pl, 1, "area queue 2"), [b"p\x04\x03"],
             "area frame 2")
    check_eq(pl.area_loaded_answers, 2,
             "area counter increments")
    # satisfies_entry=False: scheduled gate untouched.
    check_eq(pl._area_loaded_sent, False,
             "manual answer does not satisfy entry gate")
    check_eq(pl._area_loaded_due_at, 12345.0,
             "manual answer keeps scheduled due time")
    timeline = [{k: v for k, v in e.items() if k != "at"}
                for e in pl.entry_timeline]
    check_eq(timeline, [
        {"kind": "area_loaded_4_3", "source": "manual",
         "satisfies_entry": False, "answers": 1,
         "client_area_messages": 0, "ticks": 0},
        {"kind": "area_loaded_4_3", "source": "manual",
         "satisfies_entry": False, "answers": 2,
         "client_area_messages": 0, "ticks": 0},
    ], "area timeline attribution")


def fresh_player(snapshot):
    pl = PlayerSession()
    pl.state = "in-world"
    pl.object_stream_snapshot = lambda: snapshot
    return pl


def result_core(res):
    check(isinstance(res["elapsed_s"], float)
          and 0.0 <= res["elapsed_s"] < 5.0,
          "follow elapsed range %r" % (res,))
    return {k: v for k, v in res.items()
            if k != "elapsed_s"}


def follow_legs():
    oid = 0x7FFFF003
    lost = {"outcome": "target-lost", "object_id": oid,
            "target": None, "end": None, "slices": 0}
    # Nothing perceived: immediate, no drive frame.
    pl = fresh_player([])
    t0 = time.time()
    res = pl.follow_drive(oid, timeout=5.0)
    check(time.time() - t0 < 1.0, "follow lost is immediate")
    check_eq(result_core(res), lost, "follow empty result")
    check(pl._raw_queue.empty(), "follow lost queue empty")

    # Per-reason fresh-entry negatives.
    base = {"object_id": oid, "position": (10.0, 20.0, 0.0),
            "age_s": 1.0, "stale_area": False}
    variants = [
        dict(base, stale_area=True),
        dict(base, age_s=31.0),
        {k: v for k, v in base.items() if k != "age_s"},
        dict(base, age_s=True),
        dict(base, age_s=math.nan),
        dict(base, age_s=math.inf),
        dict(base, position="10,20"),
        dict(base, position=(10.0,)),
        dict(base, position=(10.0, math.nan, 0.0)),
        dict(base, position=None),
        dict(base, object_id=oid + 1),
    ]
    for i, entry in enumerate(variants):
        pl = fresh_player([entry])
        res = pl.follow_drive(oid, timeout=5.0)
        check_eq(result_core(res), lost,
                 "follow negative %d" % i)
        check(pl._raw_queue.empty(),
              "follow negative queue %d" % i)

    # Validators refuse before any send.
    pl = fresh_player([base])
    for bad in (True, 0, -1, 0x100000000, "5", 5.0):
        check_raises(
            SessionError,
            "follow object_id must be an int oid, got %r"
            % (bad,),
            lambda v=bad: pl.follow_drive(v, timeout=5.0),
            "follow oid refusal %r" % (bad,))
    for kw, msg in [
            ({"timeout": 0},
             "movement timeout must be a finite positive "
             "number, got 0"),
            ({"timeout": -1.0},
             "movement timeout must be a finite positive "
             "number, got -1.0"),
            ({"timeout": True},
             "movement timeout must be a finite positive "
             "number, got True"),
            ({"timeout": "5"},
             "movement timeout must be a finite positive "
             "number, got '5'"),
            ({"stop_radius": -1.0},
             "movement stop_radius must be a finite "
             "non-negative number, got -1.0"),
            ({"slice_s": 0},
             "movement slice_s must be a finite positive "
             "number, got 0"),
            ({"max_target_age_s": 0},
             "movement max_target_age_s must be a finite "
             "positive number, got 0"),
            ({"area_oid": True},
             "movement area_oid must be an int oid, "
             "got True"),
            ({"area_oid": 0x1A560941},
             "movement area_oid 0x1a560941 is outside the "
             "small server area-oid range - perception "
             "area_object records are not wire oids and a "
             "wrong oid queues nothing, silently")]:
        kw.setdefault("timeout", 5.0)
        check_raises(
            SessionError, msg,
            lambda k=kw: pl.follow_drive(oid, **k),
            "follow validator %r" % (kw,))
    check(pl._raw_queue.empty(), "follow validator queue")

    # Arrived: drive slice + fresh re-read + own sample.
    pl = fresh_player([base])
    calls = []

    def drive_ok(x, y, area_oid=None, timeout=None,
                 arrive_radius=None):
        calls.append((x, y, area_oid, timeout,
                      arrive_radius))
        return {"outcome": "arrived", "end": (9.0, 20.0)}

    pl.drive_to = drive_ok
    pl._drive_position_sample = lambda: (9.5, 20.0, 0.0)
    res = pl.follow_drive(oid, timeout=30.0, slice_s=7.0,
                          stop_radius=2.0)
    check_eq(calls, [(10.0, 20.0, None, 7.0, 2.0)],
             "follow arrived drive args")
    check_eq(result_core(res),
             {"outcome": "arrived", "object_id": oid,
              "target": (10.0, 20.0), "end": (9.5, 20.0, 0.0),
              "slices": 1}, "follow arrived result")
    check(pl._raw_queue.empty(), "follow arrived queue")

    # Refused slice: error named, slice not counted.
    pl = fresh_player([base])

    def drive_refused(*a, **k):
        raise SessionError("drive gate closed")

    pl.drive_to = drive_refused
    res = pl.follow_drive(oid, timeout=5.0)
    check_eq(result_core(res),
             {"outcome": "refused", "object_id": oid,
              "target": (10.0, 20.0), "end": None,
              "slices": 0, "error": "drive gate closed"},
             "follow refused result residual")

    # Stuck slice passes through with slice counted.
    pl = fresh_player([base])
    pl.drive_to = lambda *a, **k: {
        "outcome": "stuck", "end": (1.0, 2.0)}
    res = pl.follow_drive(oid, timeout=5.0)
    check_eq(result_core(res),
             {"outcome": "stuck", "object_id": oid,
              "target": (10.0, 20.0), "end": (1.0, 2.0),
              "slices": 1}, "follow stuck result")

    # Vanished at the arrival re-read: target-lost.
    snaps = iter([[base], []])
    pl = fresh_player(None)
    pl.object_stream_snapshot = lambda: next(snaps)
    pl.drive_to = lambda *a, **k: {
        "outcome": "arrived", "end": (9.0, 20.0)}
    res = pl.follow_drive(oid, timeout=5.0)
    check_eq(result_core(res),
             {"outcome": "target-lost", "object_id": oid,
              "target": (10.0, 20.0), "end": (9.0, 20.0),
              "slices": 1}, "follow vanished result")

    # Arrived but no own position anywhere: unverifiable.
    pl = fresh_player([base])
    pl.drive_to = lambda *a, **k: {
        "outcome": "arrived", "end": None}
    pl._drive_position_sample = lambda: None
    res = pl.follow_drive(oid, timeout=5.0)
    check_eq(result_core(res),
             {"outcome": "unverifiable", "object_id": oid,
              "target": (10.0, 20.0), "end": None,
              "slices": 1}, "follow unverifiable result")

    # Slice timeouts until the overall deadline: timeout.
    pl = fresh_player([base])
    pl.drive_to = lambda *a, **k: {
        "outcome": "timeout", "end": (3.0, 4.0)}
    res = pl.follow_drive(oid, timeout=0.05, slice_s=0.01)
    core = result_core(res)
    check_eq(core["outcome"], "timeout",
             "follow timeout outcome")
    check(core["slices"] >= 1, "follow timeout slices")
    check_eq(core["target"], (10.0, 20.0),
             "follow timeout target")
    check_eq(core["end"], (3.0, 4.0), "follow timeout end")


def main():
    # AST self-check: zero bare asserts, so -O cannot
    # strip the verdict (audit class 1).
    with open(os.path.realpath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    registry_legs()
    builder_goldens()
    builder_validators()
    session_legs()
    area_legs()
    follow_legs()
    print("test_deployed13_port: PASS (%d checks)"
          % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
