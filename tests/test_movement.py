#!/usr/bin/env python3
"""Movement test (audit #488): the Input-family builders
pinned to exact golden wire bytes (walk/follow/turn/drive/
abort), builder bad-shape matrix, PlayerSession.move_to
watch outcomes (arrived / stuck / timeout / unverifiable /
malformed samples) with exact result fields and exact
queued frames, drive_to heading table across all quadrants
with bounded resend and exact queued sequence, refusal
matrix (pre-world, area-oid forms, malformed current_area
and position providers), and the own-name/oid latch/pin
matrix. No connection is made; sends land in the session
raw queue, which each leg drains and checks exactly, then
proves empty. Every leg uses a fresh session.

Live status (spike, 2026-12-03): the constructions are
sent and silently accepted and the creature does not
move - see PLAYER.md, Movement. 2026-12-09 client-binary
RE (Saskia): the WalkTo body was 2 bytes too long (BOOLs
inlined mid-stream instead of the trailing bit region),
so the server dropped it whole; the builder now emits
the real client 23-byte counted body, pinned below.
Live re-check still owed. This test pins the wire shapes
and the watch, not the server answer.

Run: python3 tests/test_movement.py
Verdict is an explicit counter + sys.exit, so it
survives python3 -O (bare asserts would vanish, #488).
"""
import math
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    OBJECT_INVALID,
    build_input_abort_drive_control,
    build_input_drive_control,
    build_input_follow,
    build_input_turn_on_spot,
    build_input_walk_to)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

CHECKS = 0
FAILURES = []

# Golden frames (exact bytes, header included). A builder
# appending trailing garbage, masking a field, or shifting
# an offset fails these, not just a length relation.
WALK_DEFAULT = bytes.fromhex(
    "7006011d0000000000007fe17a0d42e17a254200000000"
    "00000000007f00")
WALK_FLAGS = bytes.fromhex(
    "7006011d0000000000007f0000803f0000004000000000"
    "aabb44332211c0")
WALK_Z = bytes.fromhex(
    "7006011d000000871900000000c0bf0000204000006040"
    "ff01ffffff7f40")
WALK_AREA_NEG1 = bytes.fromhex(
    "7006011d000000ffffffff0000803f0000004000000000"
    "00000000007f00")
WALK_MOVE_TO = bytes.fromhex(
    "7006011d0000000000007f000080400000000000000000"
    "00000000007f00")
FOLLOW = bytes.fromhex(
    "70061b0f000000deffff7ffbffffff00")
FOLLOW_SMALL = bytes.fromhex(
    "70061b0f00000034120000fbffffff00")
TURN = bytes.fromhex(
    "70061c0f000000000020410000a04100")
TURN_NEG = bytes.fromhex(
    "70061c0f000000000040c00000003f00")
DRIVE_ABC = bytes.fromhex(
    "70061d1600000000000c420000204234120000ab0102c0")
DRIVE_WORD0 = bytes.fromhex(
    "70061d160000000000803f000000008719000000000100")
DRIVE_WORD_FFF = bytes.fromhex(
    "70061d1600000000000000000080bf87190000fffffef0")
ABORT = bytes.fromhex("7006210700000000")


def check(cond, label, detail=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILURES.append(label)
        print("FAIL %s %r" % (label, detail))


def check_eq(got, want, label):
    check(got == want, label, (got, want))


def expect_raises(fn, exc, substr, label):
    try:
        fn()
    except exc as e:
        check(substr in str(e), label + " message",
              (substr, str(e)))
    except Exception as e:  # noqa: BLE001
        check(False, label + " exc type",
              (type(e).__name__, str(e)))
    else:
        check(False, label + " raised", "no exception")


def fresh():
    s = PlayerSession()
    s.state = "in-world"
    return s


def drain(s):
    out = []
    while not s._raw_queue.empty():
        out.append(s._raw_queue.get_nowait())
    return out


def check_queue(s, want, label):
    got = drain(s)
    check_eq(got, want, label + " queued frames")
    check(s._raw_queue.empty(), label + " queue empty after")


def check_message(msg, major, minor, total, label):
    # Exact total per form: trailing bytes cannot hide.
    check_eq(len(msg), total, label + " total length")
    check_eq(msg[0:1], b"p", label + " direction")
    check_eq((msg[1], msg[2]), (major, minor),
             label + " major/minor")
    (length,) = struct.unpack_from("<I", msg, 3)
    check_eq(length, total - 1, label + " length field")


def builders():
    # Numeric constant pin: importing the constant from
    # the code under test must not let it drift silently.
    check_eq(OBJECT_INVALID, 0x7F000000,
             "OBJECT_INVALID numeric")

    # WalkToWayPoint (6, 1): counted body exactly 23
    # (22 stream + 1 bit-region BOOL byte).
    m = build_input_walk_to(0x7F000000, 35.37, 41.37, 0.0)
    check_message(m, 0x06, 0x01, 30, "walk default")
    check_eq(m, WALK_DEFAULT, "walk default golden")
    check_eq(len(m[7:]), 23, "walk counted body 23")
    # Flag bytes in-stream at 16/17; BOOL bits only in
    # the trailing bit-region byte, never mid-stream.
    m = build_input_walk_to(0x7F000000, 1.0, 2.0, 0.0,
                            target_oid=0x11223344,
                            flag_byte1=0xAA, flag_byte2=0xBB,
                            bool_bits=0xC0)
    check_eq(m, WALK_FLAGS, "walk flags golden")
    # Second point: z nonzero, negative x, flag edges,
    # single BOOL bit 0x40, target at roster top.
    m = build_input_walk_to(0x1987, -1.5, 2.5, 3.5,
                            target_oid=0x7FFFFFFF,
                            flag_byte1=0xFF, flag_byte2=0x01,
                            bool_bits=0x40)
    check_eq(m, WALK_Z, "walk z golden")
    for bits in (0, 0x40, 0x80, 0xC0):
        m = build_input_walk_to(0x1987, 0.0, 0.0,
                                bool_bits=bits)
        check_eq(m[-1], bits, "walk bool_bits %02x" % bits)
        check_eq(len(m), 30, "walk bool_bits length")
    # -1 area is the OBJECT_INVALID wire form, packed u32.
    m = build_input_walk_to(-1, 1.0, 2.0)
    check_eq(m, WALK_AREA_NEG1, "walk area -1 golden")

    # FollowMe (6, 0x1B): oid + constant INT -5 + zero
    # bit byte, exact total 16 (no trailing slack).
    m = build_input_follow(0x7FFFFFDE)
    check_message(m, 0x06, 0x1B, 16, "follow")
    check_eq(m, FOLLOW, "follow golden")
    check_eq(build_input_follow(0x1234), FOLLOW_SMALL,
             "follow small golden")

    # TurnOnSpot (6, 0x1C): two FLOATs + zero bit byte.
    m = build_input_turn_on_spot(10.0, 20.0)
    check_message(m, 0x06, 0x1C, 16, "turn")
    check_eq(m, TURN, "turn golden")
    check_eq(build_input_turn_on_spot(-3.0, 0.5), TURN_NEG,
             "turn negative golden")
    check_eq(build_input_turn_on_spot(0, 0)[7:],
             b"\x00" * 9, "turn origin body")

    # DriveControl (6, 0x1D): FLOAT x/y, OBJECTID area,
    # WORD(12) split main byte + trailing nibble, BYTE,
    # BYTE; counted body 16, total 23.
    m = build_input_drive_control(35.0, 40.0, 0x1234,
                                  word=0xABC, byte1=1,
                                  byte2=2)
    check_message(m, 0x06, 0x1D, 23, "drive abc")
    check_eq(m, DRIVE_ABC, "drive abc golden")
    # WORD boundaries 0x000 and 0xFFF pin both nibble
    # halves at their extremes.
    check_eq(build_input_drive_control(
        1.0, 0.0, 0x1987, word=0, byte1=0, byte2=1),
        DRIVE_WORD0, "drive word 0 golden")
    check_eq(build_input_drive_control(
        0.0, -1.0, 0x1987, word=0xFFF, byte1=0xFF,
        byte2=0xFE), DRIVE_WORD_FFF, "drive word fff golden")

    m = build_input_abort_drive_control()
    check_message(m, 0x06, 0x21, 8, "abort")
    check_eq(m, ABORT, "abort golden")


def builder_refusals():
    cases = [
        ("walk area bool",
         lambda: build_input_walk_to(True, 1, 2),
         "area_oid must be an object id"),
        ("walk area -2",
         lambda: build_input_walk_to(-2, 1, 2),
         "area_oid must be an object id"),
        ("walk area over u32",
         lambda: build_input_walk_to(0x100000000, 1, 2),
         "area_oid must be an object id"),
        ("walk area str",
         lambda: build_input_walk_to("x", 1, 2),
         "area_oid must be an object id"),
        ("walk area float",
         lambda: build_input_walk_to(1.5, 1, 2),
         "area_oid must be an object id"),
        ("walk target bool",
         lambda: build_input_walk_to(1, 1, 2,
                                     target_oid=True),
         "target_oid must be an object id"),
        ("walk x nan",
         lambda: build_input_walk_to(1, math.nan, 2),
         "x must be a finite number"),
        ("walk y inf",
         lambda: build_input_walk_to(1, 1, math.inf),
         "y must be a finite number"),
        ("walk z -inf",
         lambda: build_input_walk_to(1, 1, 2, -math.inf),
         "z must be a finite number"),
        ("walk x huge",
         lambda: build_input_walk_to(1, 1e300, 2),
         "x is outside FLOAT range"),
        ("walk x bool",
         lambda: build_input_walk_to(1, True, 2),
         "x must be a finite number"),
        ("walk x str",
         lambda: build_input_walk_to(1, "1", 2),
         "x must be a finite number"),
        ("walk flag1 256",
         lambda: build_input_walk_to(1, 1, 2,
                                     flag_byte1=256),
         "flag_byte1 must be a byte"),
        ("walk flag2 -1",
         lambda: build_input_walk_to(1, 1, 2,
                                     flag_byte2=-1),
         "flag_byte2 must be a byte"),
        ("walk bool_bits low bit",
         lambda: build_input_walk_to(1, 1, 2, bool_bits=1),
         "bool_bits must be the two BOOL bits"),
        ("walk bool_bits bool",
         lambda: build_input_walk_to(1, 1, 2,
                                     bool_bits=True),
         "bool_bits must be the two BOOL bits"),
        ("follow module 0",
         lambda: build_input_follow(0),
         "must name a target object"),
        ("follow module alias",
         lambda: build_input_follow(0x80000000),
         "must name a target object"),
        ("follow invalid -1",
         lambda: build_input_follow(-1),
         "must not be OBJECT_INVALID"),
        ("follow bool",
         lambda: build_input_follow(True),
         "object_id must be an object id"),
        ("follow float",
         lambda: build_input_follow(1.5),
         "object_id must be an object id"),
        ("follow negative",
         lambda: build_input_follow(-5),
         "object_id must be an object id"),
        ("turn x nan",
         lambda: build_input_turn_on_spot(math.nan, 1),
         "x must be a finite number"),
        ("turn y str",
         lambda: build_input_turn_on_spot(1, "2"),
         "y must be a finite number"),
        ("drive word 4096",
         lambda: build_input_drive_control(
             1, 0, 0x1987, word=4096),
         "word must be 0..4095"),
        ("drive word -1",
         lambda: build_input_drive_control(
             1, 0, 0x1987, word=-1),
         "word must be 0..4095"),
        ("drive word bool",
         lambda: build_input_drive_control(
             1, 0, 0x1987, word=True),
         "word must be 0..4095"),
        ("drive byte1 256",
         lambda: build_input_drive_control(
             1, 0, 0x1987, byte1=256),
         "byte1 must be a byte"),
        ("drive byte2 -1",
         lambda: build_input_drive_control(
             1, 0, 0x1987, byte2=-1),
         "byte2 must be a byte"),
        ("drive area str",
         lambda: build_input_drive_control(1, 0, "x"),
         "area_oid must be an object id"),
        ("drive x inf",
         lambda: build_input_drive_control(
             math.inf, 0, 0x1987),
         "x must be a finite number"),
    ]
    for label, fn, substr in cases:
        expect_raises(fn, ValueError, substr, label)


def move_watch():
    # Arrived: exact result fields, exact single queued
    # walk frame (destination/area/flags all in golden),
    # queue proven empty after the drain.
    s = fresh()
    path = iter([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                 (2.5, 0.0, 0.0), (3.6, 0.0, 0.0),
                 (3.9, 0.0, 0.0)])
    res = s.move_to(4.0, 0.0, timeout=10.0, poll_s=0.02,
                    stuck_after=5.0,
                    position_provider=lambda: next(
                        path, None))
    check_eq({k: res[k] for k in res if k != "elapsed_s"},
             {"outcome": "arrived",
              "from": (0.0, 0.0, 0.0),
              "destination": (4.0, 0.0, 0.0),
              "end": (3.6, 0.0, 0.0),
              "end_source": "sample", "samples": 3,
              "invalid_samples": 0},
             "move arrived exact result")
    check(0.0 <= res["elapsed_s"] <= 2.0,
          "move arrived elapsed bound", res)
    check_queue(s, [WALK_MOVE_TO], "move arrived")

    # Already at target: first post-send sample arrives.
    s = fresh()
    res = s.move_to(4.0, 0.0, timeout=1.0, poll_s=0.02,
                    stuck_after=5.0,
                    position_provider=lambda: (4.0, 0.0, 0.0))
    check_eq((res["outcome"], res["samples"],
              res["end"], res["end_source"]),
             ("arrived", 1, (4.0, 0.0, 0.0), "sample"),
             "move at-target")
    check_queue(s, [WALK_MOVE_TO], "move at-target")

    # Tolerance boundary: exactly arrive_radius away is
    # arrived; just outside is not (then stuck).
    s = fresh()
    path = iter([(0.0, 0.0, 0.0), (3.0, 0.0, 0.0)])
    res = s.move_to(4.0, 0.0, timeout=1.0, poll_s=0.02,
                    stuck_after=5.0,
                    position_provider=lambda: next(
                        path, None))
    check_eq((res["outcome"], res["end"]),
             ("arrived", (3.0, 0.0, 0.0)),
             "move radius boundary inside")
    check_queue(s, [WALK_MOVE_TO], "move boundary")
    s = fresh()
    res = s.move_to(4.0, 0.0, timeout=5.0, poll_s=0.02,
                    stuck_after=0.2,
                    position_provider=lambda: (2.9, 0.0, 0.0))
    check_eq(res["outcome"], "stuck",
             "move radius boundary outside stuck")
    check_queue(s, [WALK_MOVE_TO], "move outside")

    # Stuck: exact fields, queue drained and empty.
    s = fresh()
    res = s.move_to(9.0, 9.0, timeout=10.0, poll_s=0.02,
                    stuck_after=0.3,
                    position_provider=lambda: (0.0, 0.0, 0.0))
    check_eq((res["outcome"], res["from"],
              res["destination"], res["end"],
              res["end_source"], res["invalid_samples"]),
             ("stuck", (0.0, 0.0, 0.0), (9.0, 9.0, 0.0),
              (0.0, 0.0, 0.0), "sample", 0),
             "move stuck exact fields")
    check(res["samples"] >= 5, "move stuck samples",
          res)
    check(0.2 <= res["elapsed_s"] <= 2.0,
          "move stuck elapsed bound", res)
    check_eq(len(drain(s)), 1, "move stuck one send")
    check(s._raw_queue.empty(), "move stuck queue empty")

    # Unverifiable: no sample ever; end is None, never
    # the start posed as a measurement.
    s = fresh()
    res = s.move_to(9.0, 9.0, timeout=0.2, poll_s=0.02,
                    position_provider=lambda: None)
    check_eq({k: res[k] for k in res if k != "elapsed_s"},
             {"outcome": "unverifiable", "from": None,
              "destination": (9.0, 9.0, 0.0), "end": None,
              "end_source": None, "samples": 0,
              "invalid_samples": 0},
             "move unverifiable exact result")
    check_eq(len(drain(s)), 1, "move unverifiable send")
    check(s._raw_queue.empty(),
          "move unverifiable queue empty")

    # Timeout: moving but never arriving; distinct from
    # stuck and unverifiable.
    s = fresh()
    n = [0]

    def slow():
        n[0] += 1
        return (n[0] * 0.4, 0.0, 0.0)

    res = s.move_to(100.0, 0.0, timeout=0.3, poll_s=0.02,
                    stuck_after=5.0, position_provider=slow)
    check_eq((res["outcome"], res["from"],
              res["end_source"], res["invalid_samples"]),
             ("timeout", (0.4, 0.0, 0.0), "sample", 0),
             "move timeout fields")
    check(res["end"][0] > res["from"][0],
          "move timeout end advanced", res)
    check(0.2 <= res["elapsed_s"] <= 2.0,
          "move timeout elapsed bound", res)
    check_eq(len(drain(s)), 1, "move timeout one send")
    check(s._raw_queue.empty(), "move timeout queue empty")

    # Provider goes None mid-path: timeout (a valid start
    # was read), end_source start, zero post-send samples.
    s = fresh()
    path = iter([(0.0, 0.0, 0.0)])
    res = s.move_to(9.0, 0.0, timeout=0.2, poll_s=0.02,
                    stuck_after=5.0,
                    position_provider=lambda: next(
                        path, None))
    check_eq((res["outcome"], res["end"],
              res["end_source"], res["samples"]),
             ("timeout", (0.0, 0.0, 0.0), "start", 0),
             "move none mid-path")
    drain(s)

    # Malformed samples counted, never raised, never a
    # position; a 2-tuple reads as z=0 and can arrive.
    s = fresh()
    path = iter([(0.0, 0.0, 0.0), "junk",
                 (math.nan, 0.0, 0.0), (1.0, 0.0),
                 (3.9, 0.0, 0.0)])
    res = s.move_to(4.0, 0.0, timeout=2.0, poll_s=0.02,
                    stuck_after=5.0,
                    position_provider=lambda: next(
                        path, None))
    check_eq((res["outcome"], res["samples"],
              res["invalid_samples"], res["end"]),
             ("arrived", 2, 2, (3.9, 0.0, 0.0)),
             "move malformed samples")
    drain(s)

    # z destination: planar arrival on the wrong floor
    # is not arrived; z within radius is.
    s = fresh()
    path = iter([(0.0, 0.0, 0.0), (3.9, 0.0, 0.0),
                 (3.9, 0.0, 5.0)])
    res = s.move_to(4.0, 0.0, z=5.0, timeout=2.0,
                    poll_s=0.02, stuck_after=5.0,
                    position_provider=lambda: next(
                        path, None))
    check_eq((res["outcome"], res["samples"], res["end"]),
             ("arrived", 2, (3.9, 0.0, 5.0)), "move z leg")
    drain(s)

    # Provider raising at start: propagates before any
    # send; raising mid-watch propagates with the one
    # walk frame already queued (named, not swallowed).
    s = fresh()

    def boom():
        raise RuntimeError("provider down")

    expect_raises(
        lambda: s.move_to(4.0, 0.0, timeout=1.0,
                          poll_s=0.02,
                          position_provider=boom),
        RuntimeError, "provider down",
        "move provider raise start")
    check(s._raw_queue.empty(),
          "move provider raise start queue empty")
    s = fresh()
    calls = [0]

    def boom_mid():
        calls[0] += 1
        if calls[0] > 1:
            raise RuntimeError("provider down mid")
        return (0.0, 0.0, 0.0)

    expect_raises(
        lambda: s.move_to(4.0, 0.0, timeout=1.0,
                          poll_s=0.02,
                          position_provider=boom_mid),
        RuntimeError, "provider down mid",
        "move provider raise mid")
    check_queue(s, [WALK_MOVE_TO], "move provider raise mid")


def drive_legs():
    # Arrived via (4,1) current_area: masked oid wins
    # over a planted perception area record; exact
    # queued sequence is golden drive frames then
    # exactly one abort, nothing else, queue empty.
    s = fresh()
    s.object_stream = {
        0x2222: {"object_id": 0x2222, "kind": "area",
                 "seen_at": 200.0}}
    s.current_area = {"resref": "hall", "name": "Hall",
                      "position": (50.0, 30.0, 0.0),
                      "facing": 0.0,
                      "area_oid": 0x80001987,
                      "received_at": 0.0}
    path = iter([(50.0, 30.0, 0.0), (52.0, 30.0, 0.0),
                 (53.9, 30.0, 0.0)])
    res = s.drive_to(54.0, 30.0, timeout=10.0,
                     poll_s=0.02, stuck_after=5.0,
                     resend_s=0.01,
                     position_provider=lambda: next(
                         path, None))
    check_eq((res["outcome"], res["from"],
              res["destination"], res["end"],
              res["end_source"], res["samples"],
              res["invalid_samples"], res["area_oid"],
              res["area_source"], res["position_source"],
              res["position_age_s"], res["word"],
              res["word_last"], res["byte1"], res["byte2"],
              res["sender_error"]),
             ("arrived", (50.0, 30.0, 0.0),
              (54.0, 30.0, 0.0), (53.9, 30.0, 0.0),
              "sample", 2, 0, 0x1987,
              "(4,1) ClientArea area_oid masked",
              "provider", 0.0, 0, 0, 0, 1, None),
             "drive arrived exact fields")
    check_eq(sorted(res["witness"].keys()),
             ["action_events_after",
              "action_events_before",
              "action_events_during",
              "action_events_during_truncated",
              "server_texts_after",
              "server_texts_before"],
             "drive witness keys")
    queued = drain(s)
    check(s._raw_queue.empty(), "drive arrived queue empty")
    check(1 <= res["sends"] <= 20,
          "drive arrived sends bounded", res["sends"])
    check_eq(queued,
             [DRIVE_WORD0] * res["sends"] + [ABORT],
             "drive arrived exact sequence")
    check_eq(queued.count(ABORT), 1,
             "drive arrived exactly one abort")

    # Heading table: all eight compass points pin word,
    # direction vector and nibble split via golden first
    # frame; every queued frame is that golden or the
    # single trailing abort; sends bounded by resend
    # rate over the watch window (no resend storm).
    table = [
        ("east", (54.0, 30.0), 0,
         "70061d160000000000803f000000008719000000000100"),
        ("northeast", (54.0, 34.0), 450,
         "70061d16000000f304353ff304353f871900001c000120"),
        ("north", (50.0, 34.0), 900,
         "70061d16000000000000000000803f8719000038000140"),
        ("northwest", (46.0, 34.0), 1350,
         "70061d16000000f30435bff304353f8719000054000160"),
        ("west", (46.0, 30.0), 1800,
         "70061d16000000000080bf000000008719000070000180"),
        ("southwest", (46.0, 26.0), 2250,
         "70061d16000000f30435bff30435bf871900008c0001a0"),
        ("south", (50.0, 26.0), 2700,
         "70061d1600000000000000000080bf87190000a80001c0"),
        ("southeast", (54.0, 26.0), 3150,
         "70061d16000000f304353ff30435bf87190000c40001e0"),
    ]
    for label, dest, word, golden_hex in table:
        s = fresh()
        res = s.drive_to(dest[0], dest[1], area_oid=0x1987,
                         timeout=0.15, poll_s=0.02,
                         stuck_after=0.1, resend_s=0.01,
                         position_provider=lambda: (
                             50.0, 30.0, 0.0))
        golden = bytes.fromhex(golden_hex)
        check_eq((res["word"], res["word_last"],
                  res["outcome"], res["sender_error"]),
                 (word, word, "stuck", None),
                 "drive heading " + label)
        check(1 <= res["sends"] <= 30,
              "drive heading sends bounded " + label,
              res["sends"])
        check(0.05 <= res["elapsed_s"] <= 2.0,
              "drive heading elapsed " + label, res)
        queued = drain(s)
        check_eq(queued, [golden] * res["sends"] + [ABORT],
                 "drive heading sequence " + label)
        check(s._raw_queue.empty(),
              "drive heading queue empty " + label)

    # Explicit overrides land on the wire verbatim; raw
    # (4,1) area form is masked to the small oid.
    s = fresh()
    res = s.drive_to(54.0, 30.0, area_oid=0x80001987,
                     word=0xABC, byte1=7, byte2=9,
                     timeout=0.15, poll_s=0.02,
                     stuck_after=0.1, resend_s=0.01,
                     position_provider=lambda: (
                         50.0, 30.0, 0.0))
    check_eq((res["area_oid"], res["area_source"],
              res["word"], res["byte1"], res["byte2"]),
             (0x1987, "explicit", 0xABC, 7, 9),
             "drive override fields")
    golden = bytes.fromhex(
        "70061d160000000000803f0000000087190000ab0709c0")
    check_eq(drain(s), [golden] * res["sends"] + [ABORT],
             "drive override sequence")


def refusals():
    # Pre-world: all three verbs refuse by name, queue
    # nothing (fresh session each, default state).
    legs = [
        ("move pre-world",
         lambda s: s.move_to(
             1.0, 1.0,
             position_provider=lambda: (0.0, 0.0, 0.0)),
         "cannot move while session is disconnected"),
        ("drive pre-world",
         lambda s: s.drive_to(
             1.0, 1.0, area_oid=0x1987,
             position_provider=lambda: (5.0, 5.0, 0.0)),
         "cannot drive while session is disconnected"),
        ("abort pre-world",
         lambda s: s.drive_abort(),
         "cannot abort drive while session is "
         "disconnected"),
    ]
    for label, fn, substr in legs:
        s = PlayerSession()
        expect_raises(lambda fn=fn, s=s: fn(s),
                      SessionError, substr, label)
        check(s._raw_queue.empty(), label + " queue empty")

    # move_to input matrix: refused before any send.
    move_bad = [
        ("x nan", {"x": math.nan},
         "movement x must be a finite number"),
        ("y inf", {"y": math.inf},
         "movement y must be a finite number"),
        ("timeout zero", {"timeout": 0},
         "movement timeout must be a finite positive"),
        ("poll negative", {"poll_s": -1},
         "movement poll_s must be a finite positive"),
        ("stuck bool", {"stuck_after": True},
         "movement stuck_after must be a finite positive"),
        ("radius negative", {"arrive_radius": -0.5},
         "movement arrive_radius must be a finite "
         "non-negative"),
        ("area zero", {"area_oid": 0},
         "outside the small server area-oid range"),
        ("area bool", {"area_oid": True},
         "movement area_oid must be an int oid"),
        ("area perception", {"area_oid": 0x1A560941},
         "outside the small server area-oid range"),
        ("area negative", {"area_oid": -5},
         "outside the small server area-oid range"),
    ]
    for label, over, substr in move_bad:
        s = fresh()
        args = {"x": 4.0, "y": 0.0, "timeout": 0.2,
                "poll_s": 0.02,
                "position_provider": lambda: (0.0, 0.0, 0.0)}
        args.update(over)
        expect_raises(lambda s=s, args=args: s.move_to(
            **args), SessionError, substr,
            "move bad " + label)
        check(s._raw_queue.empty(),
              "move bad queue empty " + label)
    # Raw (4,1) area form masks and is accepted.
    s = fresh()
    res = s.move_to(4.0, 0.0, timeout=0.2, poll_s=0.02,
                    stuck_after=5.0, area_oid=0x80001987,
                    position_provider=lambda: (0.0, 0.0, 0.0))
    check_eq(res["outcome"], "timeout",
             "move raw area form accepted")
    queued = drain(s)
    check_eq(len(queued), 1, "move raw area one send")
    (area,) = struct.unpack_from("<I", queued[0], 7)
    check_eq(area, 0x1987, "move raw area masked on wire")

    # drive_to area/override matrix.
    drive_bad = [
        ("area zero", {"area_oid": 0},
         "outside the small server area-oid range"),
        ("area invalid", {"area_oid": OBJECT_INVALID},
         "outside the small server area-oid range"),
        ("area bool", {"area_oid": True},
         "movement area_oid must be an int oid"),
        ("area negative", {"area_oid": -5},
         "outside the small server area-oid range"),
        ("area perception", {"area_oid": 0x1A560941},
         "outside the small server area-oid range"),
        ("area str", {"area_oid": "hall"},
         "movement area_oid must be an int oid"),
        ("word over", {"area_oid": 0x1987, "word": 0x1000},
         "drive word must be an int in 0..4095"),
        ("word bool", {"area_oid": 0x1987, "word": True},
         "drive word must be an int in 0..4095"),
        ("byte1 over", {"area_oid": 0x1987, "byte1": 256},
         "drive byte1 must be an int in 0..255"),
        ("byte2 negative",
         {"area_oid": 0x1987, "byte2": -1},
         "drive byte2 must be an int in 0..255"),
        ("x nan", {"area_oid": 0x1987, "x": math.nan},
         "movement x must be a finite number"),
        ("resend zero", {"area_oid": 0x1987,
                         "resend_s": 0},
         "movement resend_s must be a finite positive"),
    ]
    for label, over, substr in drive_bad:
        s = fresh()
        args = {"x": 54.0, "y": 30.0, "timeout": 0.2,
                "poll_s": 0.02,
                "position_provider": lambda: (
                    50.0, 30.0, 0.0)}
        args.update(over)
        expect_raises(lambda s=s, args=args: s.drive_to(
            **args), SessionError, substr,
            "drive bad " + label)
        check(s._raw_queue.empty(),
              "drive bad queue empty " + label)

    # No explicit oid and no usable (4,1): refuse, even
    # with a perception area record present; malformed
    # current_area shapes all read as unknown, by name.
    for label, ca in [
            ("record only", None),
            ("missing oid", {"resref": "hall"}),
            ("oid str", {"area_oid": "x"}),
            ("oid zero", {"area_oid": 0}),
            ("oid perception", {"area_oid": 0x1A560941}),
            ("empty dict", {})]:
        s = fresh()
        s.object_stream = {
            0x2222: {"object_id": 0x2222, "kind": "area",
                     "seen_at": 200.0}}
        s.current_area = ca
        expect_raises(
            lambda s=s: s.drive_to(
                54.0, 30.0, timeout=0.2, poll_s=0.02,
                position_provider=lambda: (50.0, 30.0, 0.0)),
            SessionError, "current area oid unknown",
            "drive current_area " + label)
        check(s._raw_queue.empty(),
              "drive current_area queue empty " + label)

    # Malformed / origin / absent provider position:
    # refuse blind direction, queue nothing. A 2-tuple
    # is a valid z=0 sample and drives.
    for label, prov in [
            ("str", lambda: "junk"),
            ("nan", lambda: (math.nan, 0.0, 0.0)),
            ("arity1", lambda: (5.0,)),
            ("arity4", lambda: (5.0, 5.0, 0.0, 0.0)),
            ("none", lambda: None),
            ("origin", lambda: (0.0, 0.0, 0.0)),
            ("bool member", lambda: (True, 30.0, 0.0))]:
        s = fresh()
        expect_raises(
            lambda s=s, prov=prov: s.drive_to(
                54.0, 30.0, area_oid=0x1987, timeout=0.2,
                poll_s=0.02, position_provider=prov),
            SessionError, "own position unknown",
            "drive provider " + label)
        check(s._raw_queue.empty(),
              "drive provider queue empty " + label)
    s = fresh()
    res = s.drive_to(54.0, 30.0, area_oid=0x1987,
                     timeout=0.15, poll_s=0.02,
                     stuck_after=0.1, resend_s=0.01,
                     position_provider=lambda: (50.0, 30.0))
    check_eq((res["outcome"], res["word"]),
             ("stuck", 0), "drive provider 2-tuple")
    drain(s)

    # drive_abort on a fresh session: exact receipt and
    # exact frame, queue empty after (no shared-session
    # dependence on prior drive legs).
    s = fresh()
    check_eq(s.drive_abort(),
             {"sent": True, "queued": True,
              "flush_witness": None},
             "abort receipt exact")
    check_queue(s, [ABORT], "abort fresh")


def own_latch():
    # Merge keeps selected entry when a later list omits
    # it; order preserved, new entry appended.
    s = PlayerSession()
    s.characters = [("Hero", "hero"), ("Alt", "alt")]
    s.selected_character = "hero"
    s._selected_name = "Hero"
    s.roster = {0x7FFFFFFF: {"name": "Hero",
                             "object_id": 0x7FFFFFFF,
                             "seen_at": 0.0}}
    s._merge_characters([("Someone Else", "other")])
    check_eq(s.characters,
             [("Hero", "hero"), ("Alt", "alt"),
              ("Someone Else", "other")],
             "merge keeps selected, order")
    check_eq(s._own_name(), "Hero", "merge own name")
    check_eq(s._own_object_id(), 0x7FFFFFFF,
             "merge own oid")
    snap = s.perception_snapshot()
    check_eq(snap["own"],
             {"name": "Hero", "resref": "hero",
              "object_id": 0x7FFFFFFF,
              "object_id_ambiguous": False,
              "same_name_object_ids": [0x7FFFFFFF]},
             "snapshot own exact")
    # Snapshot characters are roster entries: stale
    # seen_at (0.0) surfaces as stale with a large age,
    # never as fresh.
    check_eq(len(snap["characters"]), 1,
             "snapshot characters count")
    entry = snap["characters"][0]
    check_eq((entry["name"], entry["object_id"],
              entry["stale"]),
             ("Hero", 0x7FFFFFFF, True),
             "snapshot roster entry stale")
    check(entry["age_s"] > 120,
          "snapshot roster age large", entry)

    # Case-insensitive resref updates in place; duplicate
    # resref inside one batch: first wins; duplicate
    # names under different resrefs both kept.
    s._merge_characters([("Hero Renamed", "HERO"),
                         ("Dup", "dup"), ("Dup2", "DUP"),
                         ("Hero", "hero2")])
    check_eq(s.characters,
             [("Hero Renamed", "HERO"), ("Alt", "alt"),
              ("Someone Else", "other"), ("Dup", "dup"),
              ("Hero", "hero2")],
             "merge duplicate/order matrix")
    check_eq(s._own_name(), "Hero",
             "latched name wins over rename")

    # Missing selected character: own surface is empty
    # until the merge supplies it, then name latches.
    s = PlayerSession()
    s.characters = [("Alt", "alt")]
    s.selected_character = "hero"
    s._selected_name = None
    s.roster = {}
    check_eq((s._own_name(), s._own_object_id()),
             (None, None), "missing selected own empty")
    check_eq(s.perception_snapshot()["own"],
             {"name": None, "resref": "hero",
              "object_id": None,
              "object_id_ambiguous": False,
              "same_name_object_ids": []},
             "missing selected snapshot own")
    s._merge_characters([("Hero", "hero")])
    check_eq((s.characters, s._selected_name,
              s._own_name()),
             ([("Alt", "alt"), ("Hero", "hero")],
              "Hero", "Hero"),
             "merge latches selected name")

    # Pin: lowest same-name oid wins; may move down at
    # 59 s after entry, never stolen at 61 s (window is
    # 60 s; exact-boundary probing with a real clock is
    # racy, so the legs sit either side of it).
    for age, want in ((59, 0x7FFFFFFE),
                      (61, 0x7FFFFFFF)):
        s = PlayerSession()
        s.characters = [("Hero", "hero")]
        s.selected_character = "hero"
        s._selected_name = "Hero"
        s.in_world_at = time.time() - age
        s.roster = {
            0x7FFFFFFF: {"name": "Hero",
                         "object_id": 0x7FFFFFFF,
                         "seen_at": 0.0}}
        check_eq(s._own_object_id(), 0x7FFFFFFF,
                 "pin initial age %d" % age)
        s.roster[0x7FFFFFFE] = {
            "name": "Hero", "object_id": 0x7FFFFFFE,
            "seen_at": 0.0}
        check_eq(s._own_object_id(), want,
                 "pin move-down age %d" % age)
        snap = s.perception_snapshot()
        check_eq(snap["own"]["object_id_ambiguous"], True,
                 "pin ambiguous age %d" % age)
        check_eq(snap["own"]["same_name_object_ids"],
                 [0x7FFFFFFE, 0x7FFFFFFF],
                 "pin same-name ids age %d" % age)

    # Departed pin revalidates even past the window: a
    # pin stuck to a gone roster entry does not outlive
    # it; the remaining same-name oid takes over.
    s = PlayerSession()
    s.characters = [("Hero", "hero")]
    s.selected_character = "hero"
    s._selected_name = "Hero"
    s.in_world_at = time.time() - 3600
    s.roster = {
        0x7FFFFFFE: {"name": "Hero",
                     "object_id": 0x7FFFFFFE,
                     "seen_at": 0.0},
        0x7FFFFFFF: {"name": "Hero",
                     "object_id": 0x7FFFFFFF,
                     "seen_at": 0.0}}
    check_eq(s._own_object_id(), 0x7FFFFFFE,
             "pin departed setup")
    del s.roster[0x7FFFFFFE]
    check_eq(s._own_object_id(), 0x7FFFFFFF,
             "pin departed revalidates")
    check_eq(s.perception_snapshot()["own"]
             ["object_id_ambiguous"], False,
             "pin departed unambiguous")


def main():
    builders()
    builder_refusals()
    move_watch()
    drive_legs()
    refusals()
    own_latch()
    if FAILURES:
        print("test_movement: %d/%d checks FAILED: %s"
              % (len(FAILURES), CHECKS, FAILURES))
        sys.exit(1)
    print("test_movement: all %d checks pass" % CHECKS)


if __name__ == "__main__":
    main()
