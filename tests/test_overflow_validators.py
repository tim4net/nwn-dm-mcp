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

Run: python3 tests/test_overflow_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

HUGE_INT = 10 ** 400
HUGE_FLOAT = 1e308
F32_MAX = 3.4028235e38


class Stub:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def rec(*a, **kw):
            self.calls.append((name, a, kw))
            return {"witnessed": True, "elapsed_s": 0.1,
                    "stream_delta": 1,
                    "target_updates_delta": 1,
                    "basis": "own_entry",
                    "outcome": "arrived",
                    "from": (0, 0, 0),
                    "destination": (1, 1, 0),
                    "end": (1, 1, 0), "samples": 1}
        return rec

    def perception_snapshot(self):
        return {"server_texts": []}


def refused(fn, args):
    try:
        fn(args)
    except server.ToolError:
        return True
    return False


def main():
    stub = Stub()
    orig_player = server.CTX.player
    orig_world = server.CTX.player_world
    server.CTX.player = stub
    server.CTX.player_world = None
    try:
        bad = [
            # Huge-int timeouts: OverflowError before.
            (server.tool_player_attack,
             {"object_id": 7, "timeout": HUGE_INT}),
            (server.tool_player_toggle_mode,
             {"mode": "stealth", "timeout": HUGE_INT}),
            (server.tool_player_rest,
             {"timeout": HUGE_INT}),
            # Huge-int / unpackable coordinates.
            (server.tool_player_move,
             {"x": HUGE_INT, "y": 1}),
            (server.tool_player_move,
             {"x": HUGE_FLOAT, "y": 1}),
            (server.tool_player_move,
             {"x": 1, "y": -HUGE_FLOAT}),
            (server.tool_player_drive,
             {"x": 1, "y": HUGE_FLOAT}),
            (server.tool_player_cast,
             {"spell_id": 1, "flags": 2,
              "position": [HUGE_FLOAT, 0, 0]}),
            (server.tool_player_cast,
             {"spell_id": 1, "flags": 2,
              "position": [HUGE_INT, 0, 0]}),
            (server.tool_player_use_skill,
             {"skill": "search", "object_id": 7,
              "x": HUGE_FLOAT}),
            (server.tool_player_use_skill,
             {"skill": "search", "object_id": 7,
              "y": HUGE_INT}),
            # Connect timeout, same OverflowError.
            (server.tool_player_connect,
             {"host": "h", "public_id": "p",
              "in_world_timeout": HUGE_INT}),
        ]
        for fn, args in bad:
            assert refused(fn, args), (fn.__name__, args)
        assert not stub.calls, stub.calls

        # Legal shapes still pass the validators:
        # float32-edge coordinate, numeric strings,
        # and the wait_s clamp for a large finite
        # float (resolve_tag with no bridge DB
        # answers from the static directory only).
        server.tool_player_move(
            {"x": F32_MAX, "y": "2.5", "timeout": 0})
        assert stub.calls, "legal move refused"
        # wait_s keeps no float32 bound: a large
        # finite float still reaches the caller
        # clamp, a huge int refuses as ToolError.
        assert server._finite_arg(
            {"wait_s": HUGE_FLOAT}, "wait_s",
            "player_resolve_tag", default=45.0,
            lo=0) == HUGE_FLOAT
        try:
            server._finite_arg(
                {"wait_s": HUGE_INT}, "wait_s",
                "player_resolve_tag", default=45.0,
                lo=0)
        except server.ToolError:
            pass
        else:
            raise AssertionError("huge-int wait_s accepted")
    finally:
        server.CTX.player = orig_player
        server.CTX.player_world = orig_world
    print("overflow validators OK")


if __name__ == "__main__":
    main()
