#!/usr/bin/env python3
"""player_follow test: session.follow loop behaviour
against a bare PlayerSession with stubbed perception
and drive_to, plus tool/registry surface.

Pins:
  - arrived: one slice lands within stop_radius of a
    fresh perceived position -> outcome arrived;
  - moved target: slice arrives at the old spot, fresh
    read shows the target elsewhere -> second slice
    drives at the new position;
  - stale/absent target -> target-lost, no drive;
  - stuck slice -> outcome stuck, loop stops;
  - registry carries player_follow and the tool
    refuses a missing object_id before touching the
    session.

Run: python3 tests/test_player_follow.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OID = 0x7FFFFFFF


def bare_session(positions, drive_results):
    s = PlayerSession.__new__(PlayerSession)
    s._check_in_world = lambda verb: None
    reads = {"n": 0}

    def snapshot():
        i = min(reads["n"], len(positions) - 1)
        reads["n"] += 1
        pos, age = positions[i]
        if pos is None:
            return []
        return [{"object_id": OID, "position": pos,
                 "age_s": age}]

    s.object_stream_snapshot = snapshot
    calls = []

    def drive_to(x, y, area_oid=None, timeout=None,
                 arrive_radius=None):
        calls.append((x, y, area_oid, arrive_radius))
        outcome, end = drive_results[
            min(len(calls) - 1, len(drive_results) - 1)]
        return {"outcome": outcome, "end": end}

    s.drive_to = drive_to
    return s, calls


def main():
    # arrived in one slice
    s, calls = bare_session(
        [((10.0, 10.0, 0.0), 1.0)],
        [("arrived", (9.0, 10.0, 0.0))])
    res = s.follow_drive(OID, area_oid=0x1987)
    assert res["outcome"] == "arrived", res
    assert res["slices"] == 1 and calls[0][:2] == (10.0, 10.0)

    # target moved between slice arrival and fresh read
    s, calls = bare_session(
        [((10.0, 10.0, 0.0), 1.0),
         ((20.0, 10.0, 0.0), 0.5),
         ((20.0, 10.0, 0.0), 0.5),
         ((20.0, 10.0, 0.0), 0.5)],
        [("arrived", (10.0, 10.0, 0.0)),
         ("arrived", (19.0, 10.0, 0.0))])
    res = s.follow_drive(OID)
    assert res["outcome"] == "arrived", res
    assert res["slices"] == 2, res
    assert calls[1][:2] == (20.0, 10.0), calls

    # stale target: no drive at a ghost
    s, calls = bare_session(
        [((10.0, 10.0, 0.0), 999.0)],
        [("arrived", (10.0, 10.0, 0.0))])
    res = s.follow_drive(OID)
    assert res["outcome"] == "target-lost", res
    assert calls == [], calls

    # absent target
    s, calls = bare_session(
        [(None, 0.0)], [("arrived", (0.0, 0.0, 0.0))])
    res = s.follow_drive(OID)
    assert res["outcome"] == "target-lost", res
    assert calls == [], calls

    # stuck slice stops the loop
    s, calls = bare_session(
        [((10.0, 10.0, 0.0), 1.0)],
        [("stuck", (5.0, 5.0, 0.0))])
    res = s.follow_drive(OID)
    assert res["outcome"] == "stuck", res
    assert res["slices"] == 1, res

    # registry + tool refusal
    assert "player_follow_drive" in server._TOOL_MAP
    try:
        server.tool_player_follow_drive({})
    except server.ToolError:
        pass
    else:
        raise AssertionError("missing object_id accepted")

    print("test_player_follow PASS")


if __name__ == "__main__":
    main()
