#!/usr/bin/env python3
"""Overflow validators (#107): the float validators
caught TypeError/ValueError around float(), but a
huge JSON integer (10**400) raises OverflowError -
bare, outside the tool wrap, on every timeout /
coordinate / wait verb. And a finite-but-huge
coordinate (1e308) passed the finite checks, then
crashed struct.pack float32 in the builder (cast /
use_item position, use_skill ground point) or
queued a bridge move location in scientific
notation the consumer refuses. Refuse both shapes
pre-send as ToolError; numeric strings, the wait_s
clamp for large finite floats, and float32-range
coordinates stay legal.

Hardened for the #614 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, with a negative control,
so the printed count is identical plain and -O
(class 1). Refusals pin the exact tool/key/branch
message, never any ToolError (class 2). The shipped
_FLOAT32_MAX is pinned to its literal, both cap
signs and just-over legs run, and legal dispatch
args are exact (class 3). The matrix covers every
_finite_arg / _position_arg / _tail_position /
_tail_timeout / _connect_timeout call site plus
the inline toggle-mode copy, whose acceptance is
pinned equivalent to _tail_timeout (class 4).
Magnitudes span OverflowError ints, float-convertible
past-float32 ints, huge floats, huge numeric
strings, both signs, and lo-bound interaction
(class 5). No-dispatch is per-leg against an
explicit stub surface (no __getattr__ recorder),
with struct.pack float32 and bridge-queue location
format legs (class 6). The load path resolves via
realpath and env/CTX state is saved, cleared, and
restored (class 7).

Run: python3 tests/test_overflow_validators.py
     python3 -O tests/test_overflow_validators.py
"""
import math
import os
import sqlite3
import struct
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


HUGE_INT = 10 ** 400
HUGE_FLOAT = 1e308
F32_MAX = 3.4028235e38
F32_OVER = math.nextafter(F32_MAX, math.inf)
DIGITS = "9" * 400

# Class 5 shapes: OverflowError int, float-convertible
# int past float32, huge float, huge numeric strings.
COORD_BAD = [
    HUGE_INT, -HUGE_INT, 10 ** 100, -(10 ** 100),
    HUGE_FLOAT, -HUGE_FLOAT, 3.5e38, -3.5e38,
    F32_OVER, -F32_OVER,
    "1e400", "-1e400", DIGITS, "-" + DIGITS,
    float("inf"), float("-inf"), float("nan"),
    "inf", "-inf", "nan", True,
]
COORD_LEGAL = [
    (F32_MAX, F32_MAX), (-F32_MAX, -F32_MAX),
    ("3.4028235e38", F32_MAX),
    ("-3.4028235e38", -F32_MAX),
    (10 ** 38, 1e38), (-(10 ** 38), -1e38),
    (0, 0.0), ("2.5", 2.5), (-2.5, -2.5),
]


class Stub:
    """Explicit dispatch surface (class 6): a handler
    reaching for a misspelled/removed player method
    raises AttributeError instead of recording."""

    def __init__(self):
        self.calls = []

    def _rec(self, name, a, kw, result):
        self.calls.append((name, a, kw))
        return result

    def perception_snapshot(self):
        return self._rec(
            "perception_snapshot", (), {},
            {"server_texts": []})

    def move_to(self, *a, **kw):
        return self._rec("move_to", a, kw, {
            "outcome": "arrived", "from": (0, 0, 0),
            "destination": (1, 1, 0), "end": (1, 1, 0),
            "elapsed_s": 0.1, "samples": 1})

    def drive_to(self, *a, **kw):
        return self._rec("drive_to", a, kw, {
            "outcome": "arrived", "from": (0, 0, 0),
            "destination": (1, 1, 0), "end": (1, 1, 0),
            "elapsed_s": 0.1, "samples": 1, "sends": 1,
            "area_oid": 7, "area_source": "stub",
            "word": 0, "byte1": 0, "byte2": 0})

    def follow_drive(self, *a, **kw):
        return self._rec("follow_drive", a, kw, {
            "outcome": "arrived", "object_id": 7,
            "target": (1, 1, 0), "end": (1, 1, 0),
            "slices": 1, "elapsed_s": 0.1})

    def _witnessed(self, name, a, kw):
        return self._rec(name, a, kw, {
            "witnessed": True, "witness": {"mask": 1},
            "elapsed_s": 0.1, "stream_delta": 1,
            "target_updates_delta": 1,
            "basis": "own_entry"})

    def attack_witnessed(self, *a, **kw):
        return self._witnessed(
            "attack_witnessed", a, kw)

    def toggle_mode_witnessed(self, *a, **kw):
        return self._witnessed(
            "toggle_mode_witnessed", a, kw)

    def use_skill_witnessed(self, *a, **kw):
        return self._witnessed(
            "use_skill_witnessed", a, kw)

    def rest(self, *a, **kw):
        return self._rec("rest", a, kw, {})

    def cast_spell(self, *a, **kw):
        return self._rec("cast_spell", a, kw, {})

    def cast_spell_like_ability(self, *a, **kw):
        return self._rec(
            "cast_spell_like_ability", a, kw, {})

    def use_item(self, *a, **kw):
        return self._rec("use_item", a, kw, {})

    def inventory_witnessed(self, *a, **kw):
        return self._rec("inventory_witnessed", a, kw, {
            "witnessed": False, "elapsed_s": 0.1})


class DMSessionStub:
    def __init__(self):
        self.calls = []

    def status(self):
        self.calls.append(("status", (), {}))
        return {"state": "in-world",
                "server_name": "stub", "module": "stub"}

    def request_roster(self):
        self.calls.append(("request_roster", (), {}))

    def roster_snapshot(self):
        self.calls.append(("roster_snapshot", (), {}))
        return []


def finite_msg(tool, key, raw, lo=None, hi=False):
    # Exact branch wording (class 2): the float()
    # failure branch has no bound suffix; the range
    # branch names lo and/or the float32 bound.
    if isinstance(raw, bool) or _float_fails(raw):
        return (f"{tool} '{key}' must be a finite "
                f"number, got {raw!r}")
    return (f"{tool} '{key}' must be a finite number"
            + (f" >= {lo:g}" if lo is not None else "")
            + (" within float32 range" if hi else "")
            + f", got {raw!r}")


def _float_fails(raw):
    try:
        float(raw)
    except (TypeError, ValueError, OverflowError):
        return True
    return False


def tail_timeout_msg(tool, raw, hi=60):
    cap = f" and <= {hi:g}" if hi is not None else ""
    return (f"{tool} timeout must be a finite number "
            f"of seconds >= 0{cap}, got {raw!r}")


def expect_refusal(fn, args, expected, stub,
                   label):
    """Exact message + per-leg no-dispatch (2, 6)."""
    before = list(stub.calls)
    try:
        fn(args)
    except server.ToolError as e:
        check(str(e) == expected,
              f"{label}: message {e!r} != {expected!r}")
    else:
        raise AssertionError(
            f"{label}: accepted, expected refusal")
    check(stub.calls == before,
          f"{label}: dispatched {stub.calls!r}")


def expect_helper_refusal(call, expected, label):
    try:
        call()
    except server.ToolError as e:
        check(str(e) == expected,
              f"{label}: message {e!r} != {expected!r}")
    else:
        raise AssertionError(
            f"{label}: accepted, expected refusal")


def expect_dispatch(fn, args, stub, expected_calls,
                    label):
    stub.calls.clear()
    fn(args)
    check(stub.calls == expected_calls,
          f"{label}: calls {stub.calls!r} != "
          f"{expected_calls!r}")
    stub.calls.clear()


ENV_KEYS = [
    "NWN_IN_WORLD_TIMEOUT", "NWN_PLAYER_ENTRY_X",
    "NWN_PLAYER_ENTRY_Y", "NWN_PLAYER_WORLD_DB",
    "NWN_BRIDGE_DB", "NWN_DM_HOST", "NWN_PUBLIC_ID",
    "NWN_PLAYER_BRIDGE_TAG", "NWN_PLAYER_ENTRY_AREA",
    "NWN_DM_PORT", "NWN_ACCOUNT",
]


def main():
    # Class 1 negative control: check() itself raises
    # under plain and -O alike.
    saved = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check(False) did not raise")
    CHECKS[0] = saved
    check(True, "negative control raised")

    # Class 3: shipped constant pinned, pack witness.
    check(server._FLOAT32_MAX == F32_MAX,
          f"shipped cap {server._FLOAT32_MAX!r}")
    for sign in (1, -1):
        packed = struct.pack("<f", sign * F32_MAX)
        check(len(packed) == 4
              and struct.unpack("<f", packed)[0]
              == sign * 3.4028234663852886e38,
              f"float32 pack cap sign {sign}")
    # The just-over leg really is past the cap.
    check(F32_OVER > F32_MAX, "nextafter past cap")

    stub = Stub()
    dm = DMSessionStub()
    orig_player = server.CTX.player
    orig_world = server.CTX.player_world
    orig_session = server.CTX.session
    orig_bridge_db = server.CTX.bridge_db
    orig_env = {k: os.environ.get(k) for k in ENV_KEYS}
    for k in ENV_KEYS:
        os.environ.pop(k, None)
    server.CTX.player = stub
    server.CTX.player_world = None
    server.CTX.session = dm
    server.CTX.bridge_db = False
    # Class 7: no leg below may depend on a world DB.
    check(server.CTX.player_world is None,
          "player_world pinned None")
    try:
        helper_legs(stub)
        coordinate_tool_legs(stub)
        tail_timeout_legs(stub)
        wait_legs(stub, dm)
        connect_legs(stub)
        bridge_queue_legs()
    finally:
        server.CTX.player = orig_player
        server.CTX.player_world = orig_world
        server.CTX.session = orig_session
        server.CTX.bridge_db = orig_bridge_db
        for k, v in orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    print(f"overflow validators OK ({CHECKS[0]} checks)")


def helper_legs(stub):
    # _finite_arg coordinate shape (hi=float32).
    for raw in COORD_BAD:
        expect_helper_refusal(
            lambda raw=raw: server._finite_arg(
                {"x": raw}, "x", "player_move",
                hi=server._FLOAT32_MAX),
            finite_msg("player_move", "x", raw,
                       hi=True),
            f"_finite coord {raw!r:.40}")
    for raw, want in COORD_LEGAL:
        got = server._finite_arg(
            {"x": raw}, "x", "player_move",
            hi=server._FLOAT32_MAX)
        check(got == want and isinstance(got, float),
              f"_finite coord legal {raw!r}: {got!r}")
    check(server._finite_arg({}, "x", "player_move",
                             default=1.5) == 1.5,
          "_finite default")

    # _finite_arg wait shape (lo=0, no hi): huge
    # finite float stays legal for the caller clamp,
    # huge int / inf-string / negative refuse.
    for raw in (HUGE_INT, -HUGE_INT, "1e400",
                "-1e400", DIGITS, float("inf"),
                float("nan"), -1, -0.5, "-2", True):
        expect_helper_refusal(
            lambda raw=raw: server._finite_arg(
                {"wait_s": raw}, "wait_s",
                "player_resolve_tag", default=45.0,
                lo=0),
            finite_msg("player_resolve_tag", "wait_s",
                       raw, lo=0),
            f"_finite wait {raw!r:.40}")
    for raw, want in ((HUGE_FLOAT, HUGE_FLOAT),
                      ("1e308", 1e308), (0, 0.0),
                      ("2.5", 2.5)):
        got = server._finite_arg(
            {"wait_s": raw}, "wait_s",
            "player_resolve_tag", default=45.0, lo=0)
        check(got == want,
              f"_finite wait legal {raw!r}: {got!r}")

    # _finite_arg lo+hi shape (stop_radius): lo and
    # float32 suffixes together; -1 is the lo branch.
    for raw in (-1, HUGE_FLOAT, -HUGE_FLOAT,
                HUGE_INT, "1e400"):
        expect_helper_refusal(
            lambda raw=raw: server._finite_arg(
                {"stop_radius": raw}, "stop_radius",
                "player_follow_drive", lo=0,
                hi=server._FLOAT32_MAX),
            finite_msg("player_follow_drive",
                       "stop_radius", raw, lo=0,
                       hi=True),
            f"_finite stop_radius {raw!r:.40}")
    check(server._finite_arg(
        {"stop_radius": F32_MAX}, "stop_radius",
        "player_follow_drive", lo=0,
        hi=server._FLOAT32_MAX) == F32_MAX,
        "_finite stop_radius cap legal")

    # _position_arg: every index, bad shapes; exact
    # legal tuple; omission stays None.
    for idx in range(3):
        for raw in (HUGE_INT, -HUGE_INT, 10 ** 100,
                    HUGE_FLOAT, -HUGE_FLOAT, F32_OVER,
                    "1e400", DIGITS, True):
            pos = [0, 0, 0]
            pos[idx] = raw
            expect_helper_refusal(
                lambda pos=pos: server._position_arg(
                    {"position": pos}, "player_cast"),
                "player_cast 'position' must be "
                f"[x, y, z] finite numbers, got {pos!r}",
                f"_position idx{idx} {raw!r:.40}")
    check(server._position_arg(
        {"position": [F32_MAX, -F32_MAX, "2.5"]},
        "player_cast") == (F32_MAX, -F32_MAX, 2.5),
        "_position legal exact")
    check(server._position_arg({}, "player_cast")
          is None, "_position omission")
    # Pack leg (class 6): the legal edge tuple packs
    # as float32, the docstring crash shape.
    pos = server._position_arg(
        {"position": [F32_MAX, -F32_MAX, 0]},
        "player_cast")
    packed = struct.pack("<fff", *pos)
    check(struct.unpack("<fff", packed) == (
        3.4028234663852886e38,
        -3.4028234663852886e38, 0.0),
        "position tuple float32 pack")

    # _tail_position: x/y/z each, exact legal/default.
    for key in ("x", "y", "z"):
        for raw in (HUGE_INT, HUGE_FLOAT, -HUGE_FLOAT,
                    10 ** 100, "1e400", F32_OVER):
            expect_helper_refusal(
                lambda key=key, raw=raw:
                server._tail_position(
                    {key: raw}, "player_use_skill"),
                finite_msg("player_use_skill", key,
                           raw),
                f"_tail_position {key} {raw!r:.40}")
    check(server._tail_position(
        {"x": F32_MAX, "y": -F32_MAX, "z": "2.5"},
        "player_use_skill")
        == (F32_MAX, -F32_MAX, 2.5),
        "_tail_position legal exact")
    check(server._tail_position({}, "player_use_skill")
          == (0.0, 0.0, 0.0), "_tail_position defaults")

    # _tail_timeout direct: capped vs hi=None.
    for raw in (HUGE_INT, -HUGE_INT, HUGE_FLOAT,
                "1e400", DIGITS, 61, -1, float("inf"),
                float("nan"), True):
        expect_helper_refusal(
            lambda raw=raw: server._tail_timeout(
                {"timeout": raw}, "player_attack"),
            tail_timeout_msg("player_attack", raw),
            f"_tail_timeout capped {raw!r:.40}")
    for raw in (HUGE_INT, "1e400", -1, float("inf"),
                float("nan"), True):
        expect_helper_refusal(
            lambda raw=raw: server._tail_timeout(
                {"timeout": raw}, "player_move",
                default=30.0, hi=None),
            tail_timeout_msg("player_move", raw,
                             hi=None),
            f"_tail_timeout uncapped {raw!r:.40}")
    # hi=None: a huge finite float is legal (long
    # locomotion waits), exactly returned.
    check(server._tail_timeout(
        {"timeout": HUGE_FLOAT}, "player_move",
        default=30.0, hi=None) == HUGE_FLOAT,
        "_tail_timeout uncapped huge float legal")
    check(server._tail_timeout(
        {"timeout": 60}, "player_attack") == 60.0
        and server._tail_timeout(
            {"timeout": "2.5"}, "player_attack") == 2.5
        and server._tail_timeout(
            {}, "player_attack") == 6.0,
        "_tail_timeout legal/default exact")

    # _connect_timeout direct: arg, env fallback,
    # empty-arg fallback, > 0 bound, huge float legal.
    for raw in (HUGE_INT, -HUGE_INT, "1e400", DIGITS,
                0, -1, float("inf"), float("nan"),
                True):
        expect_helper_refusal(
            lambda raw=raw: server._connect_timeout(
                {"in_world_timeout": raw},
                "player_connect",
                "NWN_IN_WORLD_TIMEOUT", 25.0),
            "player_connect in_world_timeout must be "
            "a finite number of seconds > 0, "
            f"got {raw!r}",
            f"_connect_timeout {raw!r:.40}")
    check(server._connect_timeout(
        {"in_world_timeout": HUGE_FLOAT},
        "player_connect", "NWN_IN_WORLD_TIMEOUT",
        25.0) == HUGE_FLOAT,
        "_connect_timeout huge float legal")
    check(server._connect_timeout(
        {}, "player_connect", "NWN_IN_WORLD_TIMEOUT",
        25.0) == 25.0, "_connect_timeout default")
    os.environ["NWN_IN_WORLD_TIMEOUT"] = "1e400"
    try:
        expect_helper_refusal(
            lambda: server._connect_timeout(
                {}, "player_connect",
                "NWN_IN_WORLD_TIMEOUT", 25.0),
            "player_connect in_world_timeout must be "
            "a finite number of seconds > 0, "
            "got '1e400'",
            "_connect_timeout env inf-string")
        expect_helper_refusal(
            lambda: server._connect_timeout(
                {"in_world_timeout": ""},
                "player_connect",
                "NWN_IN_WORLD_TIMEOUT", 25.0),
            "player_connect in_world_timeout must be "
            "a finite number of seconds > 0, "
            "got '1e400'",
            "_connect_timeout empty arg env fallback")
        os.environ["NWN_IN_WORLD_TIMEOUT"] = DIGITS
        expect_helper_refusal(
            lambda: server._connect_timeout(
                {}, "player_connect",
                "NWN_IN_WORLD_TIMEOUT", 25.0),
            "player_connect in_world_timeout must be "
            "a finite number of seconds > 0, "
            f"got {DIGITS!r}",
            "_connect_timeout env digit string")
        os.environ["NWN_IN_WORLD_TIMEOUT"] = "2.5"
        check(server._connect_timeout(
            {}, "player_connect",
            "NWN_IN_WORLD_TIMEOUT", 25.0) == 2.5,
            "_connect_timeout env legal exact")
    finally:
        os.environ.pop("NWN_IN_WORLD_TIMEOUT", None)


def coordinate_tool_legs(stub):
    bad_shapes = (HUGE_INT, -HUGE_INT, 10 ** 100,
                  HUGE_FLOAT, -HUGE_FLOAT, "1e400")
    # player_move x/y/z (class 4: z included).
    for key in ("x", "y", "z"):
        for raw in bad_shapes:
            args = {"x": 1, "y": 1, key: raw}
            expect_refusal(
                server.tool_player_move, args,
                finite_msg("player_move", key, raw,
                           hi=True),
                stub, f"move {key} {raw!r:.40}")
    expect_dispatch(
        server.tool_player_move,
        {"x": F32_MAX, "y": -F32_MAX, "z": "2.5",
         "timeout": 0},
        stub,
        [("move_to", (F32_MAX, -F32_MAX, 2.5),
          {"timeout": 0.0})],
        "move cap-edge exact dispatch")
    expect_dispatch(
        server.tool_player_move,
        {"x": "1.5", "y": 2, "timeout": "3"},
        stub,
        [("move_to", (1.5, 2.0, 0.0),
          {"timeout": 3.0})],
        "move numeric strings exact dispatch")

    # player_drive x/y (class 4: drive x included).
    for key in ("x", "y"):
        for raw in bad_shapes:
            args = {"x": 1, "y": 1, key: raw}
            expect_refusal(
                server.tool_player_drive, args,
                finite_msg("player_drive", key, raw,
                           hi=True),
                stub, f"drive {key} {raw!r:.40}")
    expect_dispatch(
        server.tool_player_drive,
        {"x": -F32_MAX, "y": F32_MAX},
        stub,
        [("drive_to", (-F32_MAX, F32_MAX), {})],
        "drive cap-edge exact dispatch")

    # player_follow_drive stop_radius.
    for raw in (HUGE_INT, HUGE_FLOAT, -HUGE_FLOAT,
                -1, "1e400"):
        expect_refusal(
            server.tool_player_follow_drive,
            {"object_id": 7, "stop_radius": raw},
            finite_msg("player_follow_drive",
                       "stop_radius", raw, lo=0,
                       hi=True),
            stub, f"follow stop_radius {raw!r:.40}")
    expect_dispatch(
        server.tool_player_follow_drive,
        {"object_id": 7, "stop_radius": F32_MAX,
         "timeout": 0},
        stub,
        [("follow_drive", (7,),
          {"timeout": 0.0, "stop_radius": F32_MAX})],
        "follow stop_radius cap exact dispatch")

    # player_use_skill x/y/z via _tail_position.
    for key in ("x", "y", "z"):
        for raw in bad_shapes:
            expect_refusal(
                server.tool_player_use_skill,
                {"skill": "search", "object_id": 7,
                 key: raw},
                finite_msg("player_use_skill", key,
                           raw),
                stub, f"use_skill {key} {raw!r:.40}")
    expect_dispatch(
        server.tool_player_use_skill,
        {"skill": "search", "object_id": 7,
         "x": F32_MAX, "y": -F32_MAX, "z": "2.5",
         "timeout": 0},
        stub,
        [("use_skill_witnessed",
          (14, 7, 0, (F32_MAX, -F32_MAX, 2.5)),
          {"timeout": 0.0})],
        "use_skill cap-edge exact dispatch")

    # player_inventory drop x/y/z via _tail_position.
    for key in ("x", "y", "z"):
        for raw in bad_shapes:
            expect_refusal(
                server.tool_player_inventory,
                {"action": "drop", "item_id": 7,
                 key: raw},
                finite_msg("player_inventory", key,
                           raw),
                stub, f"drop {key} {raw!r:.40}")
    expect_dispatch(
        server.tool_player_inventory,
        {"action": "drop", "item_id": 7,
         "x": F32_MAX, "y": -F32_MAX, "z": 0,
         "timeout": 0},
        stub,
        [("inventory_witnessed", ("drop", 7),
          {"timeout": 0.0, "x": F32_MAX,
           "y": -F32_MAX, "z": 0.0})],
        "drop cap-edge exact dispatch")

    # _position_arg consumers: cast, cast_spell_like,
    # inventory use_item (class 4), every index.
    consumers = [
        (server.tool_player_cast, "player_cast",
         {"spell_id": 1, "flags": 2}),
        (server.tool_player_cast_spell_like,
         "player_cast_spell_like",
         {"spell_id": 1, "flags": 2}),
        (server.tool_player_inventory,
         "player_inventory",
         {"action": "use_item", "item_id": 7}),
    ]
    for fn, tool, base in consumers:
        for idx in range(3):
            for raw in (HUGE_INT, HUGE_FLOAT,
                        -HUGE_FLOAT, "1e400"):
                pos = [0, 0, 0]
                pos[idx] = raw
                args = dict(base, position=pos)
                expect_refusal(
                    fn, args,
                    f"{tool} 'position' must be "
                    "[x, y, z] finite numbers, "
                    f"got {pos!r}",
                    stub,
                    f"{tool} position[{idx}] "
                    f"{raw!r:.40}")
    expect_dispatch(
        server.tool_player_cast,
        {"spell_id": 1, "flags": 2,
         "position": [F32_MAX, -F32_MAX, "2.5"],
         "timeout": 0},
        stub,
        [("perception_snapshot", (), {}),
         ("cast_spell",
          (1, 0, 0, 0, 2, None,
           (F32_MAX, -F32_MAX, 2.5), 0), {}),
         ("perception_snapshot", (), {})],
        "cast cap-edge exact dispatch")
    expect_dispatch(
        server.tool_player_cast_spell_like,
        {"spell_id": 1, "flags": 2,
         "position": [-F32_MAX, F32_MAX, 0],
         "timeout": 0},
        stub,
        [("perception_snapshot", (), {}),
         ("cast_spell_like_ability",
          (1, 1, 2, None, (-F32_MAX, F32_MAX, 0.0)),
          {}),
         ("perception_snapshot", (), {})],
        "cast_spell_like cap-edge exact dispatch")
    expect_dispatch(
        server.tool_player_inventory,
        {"action": "use_item", "item_id": 7,
         "position": [F32_MAX, -F32_MAX, 0],
         "timeout": 0},
        stub,
        [("use_item",
          (7, 0, None, None, (F32_MAX, -F32_MAX, 0.0)),
          {})],
        "use_item cap-edge exact dispatch")

    # entry_x/entry_y via _player_world_config,
    # including the env fallback shape (class 4).
    for key in ("entry_x", "entry_y"):
        for raw in (HUGE_INT, HUGE_FLOAT, -HUGE_FLOAT,
                    "1e400"):
            expect_helper_refusal(
                lambda key=key, raw=raw:
                server._player_world_config(
                    {"world_db": "w.db", key: raw},
                    "acct", "char"),
                finite_msg("player_connect", key, raw,
                           hi=True),
                f"entry {key} {raw!r:.40}")
    cfg = server._player_world_config(
        {"world_db": "w.db", "entry_x": F32_MAX,
         "entry_y": -F32_MAX}, "acct", "char")
    check(cfg["entry_x"] == F32_MAX
          and cfg["entry_y"] == -F32_MAX
          and cfg["entry_area"] == "dmfi_start_area",
          f"entry cap-edge exact {cfg!r}")
    cfg = server._player_world_config(
        {"world_db": "w.db"}, "acct", "char")
    check(cfg["entry_x"] == 54.0
          and cfg["entry_y"] == 34.0,
          f"entry defaults exact {cfg!r}")
    os.environ["NWN_PLAYER_ENTRY_X"] = "1e400"
    try:
        expect_helper_refusal(
            lambda: server._player_world_config(
                {"world_db": "w.db"}, "acct", "char"),
            finite_msg("player_connect", "entry_x",
                       "1e400", hi=True),
            "entry_x env inf-string")
        os.environ["NWN_PLAYER_ENTRY_X"] = "12.5"
        cfg = server._player_world_config(
            {"world_db": "w.db"}, "acct", "char")
        check(cfg["entry_x"] == 12.5,
              f"entry_x env legal {cfg!r}")
    finally:
        os.environ.pop("NWN_PLAYER_ENTRY_X", None)


def tail_timeout_legs(stub):
    # Every _tail_timeout call site (class 4):
    # (fn, tool, base args, hi). Huge-int refusal with
    # the exact per-tool message, no dispatch; capped
    # sites also refuse a huge float (cap branch),
    # hi=None sites accept it (helper-pinned above;
    # dispatching 1e308 here would park real verbs,
    # so tool-level hi=None leg is the refusal only).
    sites = [
        (server.tool_player_level_up,
         "player_level_up",
         {"class_id": 1, "hit_die": 8}, None),
        (server.tool_player_move, "player_move",
         {"x": 1, "y": 1}, None),
        (server.tool_player_drive, "player_drive",
         {"x": 1, "y": 1}, None),
        (server.tool_player_follow_drive,
         "player_follow_drive", {"object_id": 7},
         None),
        (server.tool_player_attack, "player_attack",
         {"object_id": 7}, 60),
        (server.tool_player_unlock, "player_unlock",
         {"object_id": 7}, 60),
        (server.tool_player_lock, "player_lock",
         {"object_id": 7}, 60),
        (server.tool_player_use_skill,
         "player_use_skill",
         {"skill": "search", "object_id": 7}, 60),
        (server.tool_player_use_feat, "player_use_feat",
         {"feat": 1, "object_id": 7}, 60),
        (server.tool_player_trade, "player_trade",
         {"action": "start", "object_id": 7}, 60),
        (server.tool_player_use, "player_use",
         {"object_id": 7}, 60),
        (server.tool_player_container,
         "player_container",
         {"action": "open", "object_id": 7}, 60),
        (server.tool_player_pickup, "player_pickup",
         {"item_id": 7}, 60),
        (server.tool_player_store, "player_store",
         {"action": "close"}, 60),
        (server.tool_player_inventory,
         "player_inventory", {"action": "read"}, 60),
        (server.tool_player_examine, "player_examine",
         {"object_id": 7}, 60),
        (server.tool_player_dialog, "player_dialog",
         {"object_id": 7}, 60),
        (server.tool_player_dialog_reply,
         "player_dialog_reply",
         {"object_id": 7, "reply_index": 0,
          "entry_index": 0}, 60),
        (server.tool_player_rest, "player_rest", {}, 60),
        (server.tool_player_area_loaded_reanswer,
         "player_area_loaded_reanswer", {}, 60),
        (server.tool_player_cast, "player_cast",
         {"spell_id": 1}, 60),
        (server.tool_player_cast_spell_like,
         "player_cast_spell_like", {"spell_id": 1},
         60),
        (server.tool_player_memorize, "player_memorize",
         {"spell_id": 1, "spell_slot": 0}, 60),
        (server.tool_player_party_list,
         "player_party_list", {}, 60),
        (server.tool_player_unmemorize,
         "player_unmemorize",
         {"spell_level": 0, "spell_slot": 0}, 60),
    ]
    check(len(sites) == 25,
          f"tail-timeout site census {len(sites)}")
    for fn, tool, base, hi in sites:
        for raw in (HUGE_INT, -HUGE_INT, "1e400"):
            expect_refusal(
                fn, dict(base, timeout=raw),
                tail_timeout_msg(tool, raw, hi=hi),
                stub, f"{tool} timeout {raw!r:.40}")
        if hi is not None:
            expect_refusal(
                fn, dict(base, timeout=HUGE_FLOAT),
                tail_timeout_msg(tool, HUGE_FLOAT,
                                 hi=hi),
                stub, f"{tool} timeout huge float")

    # Inline toggle-mode copy (class 4): acceptance
    # equivalent to _tail_timeout capped, messages
    # pinned per branch.
    toggle_float_msg = (
        "player_toggle_mode timeout must be a number "
        "of seconds >= 0 and <= 60 (0 checks once "
        "without waiting)")
    toggle_range_msg = (
        "player_toggle_mode timeout must be a finite "
        "number of seconds >= 0 and <= 60 (0 checks "
        "once without waiting)")
    for raw, msg in (
            (HUGE_INT, toggle_float_msg),
            (-HUGE_INT, toggle_float_msg),
            (DIGITS, toggle_range_msg),
            (True, toggle_float_msg),
            (HUGE_FLOAT, toggle_range_msg),
            ("1e400", toggle_range_msg),
            (61, toggle_range_msg),
            (-1, toggle_range_msg),
            (float("inf"), toggle_range_msg),
            (float("nan"), toggle_range_msg)):
        expect_refusal(
            server.tool_player_toggle_mode,
            {"mode": "stealth", "timeout": raw},
            msg, stub, f"toggle timeout {raw!r:.40}")
        # Equivalence: the helper refuses the same raw.
        expect_helper_refusal(
            lambda raw=raw: server._tail_timeout(
                {"timeout": raw}, "player_toggle_mode"),
            tail_timeout_msg("player_toggle_mode", raw),
            f"toggle/helper equivalence {raw!r:.40}")
    for raw, want in ((0, 0.0), (60, 60.0),
                      ("2.5", 2.5)):
        check(server._tail_timeout(
            {"timeout": raw},
            "player_toggle_mode") == want,
            f"toggle/helper legal {raw!r}")
        expect_dispatch(
            server.tool_player_toggle_mode,
            {"mode": "stealth", "timeout": raw},
            stub,
            [("toggle_mode_witnessed", (1, None),
              {"timeout": want})],
            f"toggle legal {raw!r} exact dispatch")

    # Legal tail dispatch examples, exact args.
    expect_dispatch(
        server.tool_player_attack,
        {"object_id": 7, "timeout": "2.5"},
        stub,
        [("attack_witnessed", (7,),
          {"timeout": 2.5})],
        "attack legal exact dispatch")
    expect_dispatch(
        server.tool_player_rest, {"timeout": 0},
        stub,
        [("perception_snapshot", (), {}),
         ("rest", (), {}),
         ("perception_snapshot", (), {})],
        "rest legal exact dispatch")


def wait_legs(stub, dm):
    # dm_roster wait_s tool-level (class 4): refusal
    # before request_roster; huge finite float legal
    # and clamped to 10 s (sleep captured, not slept).
    for raw in (HUGE_INT, -HUGE_INT, "1e400", -1):
        dm.calls.clear()
        expect_refusal(
            server.tool_roster, {"wait_s": raw},
            finite_msg("dm_roster", "wait_s", raw,
                       lo=0),
            stub, f"roster wait_s {raw!r:.40}")
        check(dm.calls == [("status", (), {})],
              f"roster wait_s {raw!r:.40} dm calls "
              f"{dm.calls!r}")
    sleeps = []
    orig_sleep = time.sleep
    time.sleep = sleeps.append
    try:
        dm.calls.clear()
        server.tool_roster({"wait_s": HUGE_FLOAT})
    finally:
        time.sleep = orig_sleep
    check(sleeps == [10.0],
          f"roster wait_s clamp sleep {sleeps!r}")
    check(dm.calls == [("status", (), {}),
                       ("request_roster", (), {}),
                       ("roster_snapshot", (), {})],
          f"roster legal dm calls {dm.calls!r}")
    dm.calls.clear()

    # player_resolve_tag wait_s tool-level: refusal
    # exact; huge finite float legal, answered from
    # the static directory only (no bridge DB).
    for raw in (HUGE_INT, -HUGE_INT, "1e400", -1):
        expect_refusal(
            server.tool_player_resolve_tag,
            {"tag": "no_such_tag_614", "wait_s": raw},
            finite_msg("player_resolve_tag", "wait_s",
                       raw, lo=0),
            stub, f"resolve_tag wait_s {raw!r:.40}")
    stub.calls.clear()
    result = server.tool_player_resolve_tag(
        {"tag": "no_such_tag_614",
         "wait_s": HUGE_FLOAT})
    check(stub.calls == [],
          f"resolve_tag legal dispatched {stub.calls!r}")
    check("no_such_tag_614" in str(result),
          f"resolve_tag legal result {result!r:.200}")


def connect_legs(stub):
    # All three _connect_timeout call sites (class 4).
    with tempfile.TemporaryDirectory() as tmp:
        bic = os.path.join(tmp, "char.bic")
        with open(bic, "wb") as fh:
            fh.write(b"\0" * 128)
        sites = [
            (server.tool_connect, "dm_connect",
             {"host": "h", "public_id": "p"}),
            (server.tool_player_connect,
             "player_connect",
             {"host": "h", "public_id": "p"}),
            (server.tool_player_create, "player_create",
             {"bic_file": bic, "host": "h",
              "public_id": "p"}),
        ]
        for fn, tool, base in sites:
            for raw in (HUGE_INT, -HUGE_INT, "1e400",
                        DIGITS, 0, -1):
                expect_refusal(
                    fn, dict(base, in_world_timeout=raw),
                    f"{tool} in_world_timeout must be "
                    "a finite number of seconds > 0, "
                    f"got {raw!r}",
                    stub,
                    f"{tool} timeout {raw!r:.40}")
        # Env fallback at tool level + huge-float
        # legal proceeding to the next guard (dm
        # character), proving acceptance branch.
        os.environ["NWN_IN_WORLD_TIMEOUT"] = "1e400"
        try:
            expect_refusal(
                server.tool_connect,
                {"host": "h", "public_id": "p"},
                "dm_connect in_world_timeout must be "
                "a finite number of seconds > 0, "
                "got '1e400'",
                stub, "dm_connect env timeout")
        finally:
            os.environ.pop("NWN_IN_WORLD_TIMEOUT",
                           None)
        expect_refusal(
            server.tool_connect,
            {"host": "h", "public_id": "p",
             "in_world_timeout": HUGE_FLOAT},
            "DM entry needs a character resref: pass "
            "'character' or set NWN_DM_CHARACTER - "
            "the DM vault list is empty by "
            "construction, so there is no default "
            "to fall back to",
            stub, "dm_connect huge float past timeout")


def bridge_queue_legs():
    # Class 6: queued bridge-move location format is
    # plain decimal, never scientific notation.
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "world.db")
        con = sqlite3.connect(db)
        con.execute(
            "CREATE TABLE bridge_action_queue ("
            "id INTEGER PRIMARY KEY, created_at TEXT, "
            "actor_tag TEXT, action TEXT, "
            "target_tag TEXT, location TEXT, "
            "message TEXT, param TEXT, status TEXT)")
        con.commit()
        con.close()
        cfg = {"db": db, "bridge_tag": "seat"}
        row_id = server._bridge_queue_move(
            cfg, "area_tag", 54.0, 34.0, 0.0)
        row_id2 = server._bridge_queue_move(
            cfg, "area_tag", 1.5, -2.25, 0.125)
        con = sqlite3.connect(db)
        rows = con.execute(
            "SELECT id, actor_tag, action, location, "
            "status FROM bridge_action_queue "
            "ORDER BY id").fetchall()
        con.close()
    check(rows == [
        (row_id, "seat", "move",
         "area_tag:54.0:34.0:0.0", "pending"),
        (row_id2, "seat", "move",
         "area_tag:1.5:-2.25:0.125", "pending")],
        f"bridge queue rows exact {rows!r}")
    for row in rows:
        coords = row[3].split(":", 1)[1]
        check("e" not in coords and "E" not in coords,
              f"bridge location scientific {row[3]!r}")


if __name__ == "__main__":
    main()
