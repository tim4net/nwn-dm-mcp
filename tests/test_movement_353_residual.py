#!/usr/bin/env python3
"""#353 residual: session movement/drive hardening.

Echo binding (baseline/channel/speaker/newest), finite
input validation before any send, deadline-bounded watch
with shape-checked samples and named end_source, sender
error capture and abort-after-thread-exit ordering,
strict position validation with source/age, follow
vanished/stale target and refusal outcomes. Bare
sessions only; nothing connects.

Run: python3 tests/test_movement_353_residual.py
"""
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import session as session_mod  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)


def bare():
    s = PlayerSession()
    s.state = "in-world"
    return s


def refused(fn, needle):
    try:
        fn()
    except SessionError as e:
        assert needle in str(e), (needle, e)
        return
    raise AssertionError(f"not refused: {needle}")


def chat_entry(seq, text, speaker, pos, channel="shout"):
    return {"channel": channel, "minor": 0x02,
            "speaker_id": 1, "speaker_name": speaker,
            "text": text, "position": pos, "seq": seq,
            "received_at": time.time()}


def main():
    # --- echo binding: prior same-marker echo is not a
    # witness; foreign speaker ignored; own newest wins
    s = bare()
    s._selected_name = "Hero"
    s.chat_log.append(chat_entry(
        1, "pcpos-x", "Hero", (1.0, 1.0, 0.0)))
    s._chat_seq = 1
    s.shout = lambda text: None
    assert s._echo_position("pcpos-x", wait_s=0.2) is None

    def shout_foreign_then_own(text):
        s._chat_seq += 1
        s.chat_log.append(chat_entry(
            s._chat_seq, text, "Hero", (2.0, 2.0, 0.0)))
        s._chat_seq += 1
        s.chat_log.append(chat_entry(
            s._chat_seq, text, "Villain", (9.0, 9.0, 0.0)))
        s._chat_seq += 1
        s.chat_log.append(chat_entry(
            s._chat_seq, text, "Hero", (3.0, 3.0, 0.0),
            channel="talk"))
    s.shout = shout_foreign_then_own
    assert s._echo_position("pcpos-x", wait_s=1.0) == \
        (2.0, 2.0, 0.0)
    # wait_s validated before shouting
    s2 = bare()
    refused(lambda: s2._echo_position("m", wait_s=math.inf),
            "wait_s")
    assert s2._raw_queue.empty()

    # --- numeric validation before any send/thread
    for fn, needle in (
            (lambda s: s.move_to(math.nan, 0.0), "x"),
            (lambda s: s.move_to(1.0, 0.0, timeout=math.inf),
             "timeout"),
            (lambda s: s.move_to(1.0, 0.0, poll_s=0), "poll_s"),
            (lambda s: s.move_to(1.0, 0.0, arrive_radius=-1),
             "arrive_radius"),
            (lambda s: s.drive_to(1.0, 0.0, area_oid=0x1987,
                                  resend_s=math.nan),
             "resend_s"),
            (lambda s: s.drive_to(1.0, 0.0,
                                  area_oid=0x1A560941),
             "area_oid"),
            (lambda s: s.drive_to(1.0, 0.0, area_oid=0x1987,
                                  word=True), "word"),
            (lambda s: s.follow_drive(0x123, slice_s=0),
             "slice_s"),
            (lambda s: s.follow_drive(True), "object_id")):
        s = bare()
        refused(lambda fn=fn, s=s: fn(s), needle)
        assert s._raw_queue.empty(), needle

    # --- watch: malformed samples counted, not raised;
    # arrival after them still reads arrived
    s = bare()
    path = iter([(0.0, 0.0, 0.0), (1.0,), "12",
                 (math.nan, 0.0, 0.0), (3.9, 0.0, 0.0)])
    res = s.move_to(4.0, 0.0, timeout=5.0, poll_s=0.01,
                    stuck_after=5.0,
                    position_provider=lambda: next(path, None))
    assert res["outcome"] == "arrived", res
    assert res["invalid_samples"] == 3, res
    assert res["end_source"] == "sample", res

    # timeout with no post-send sample names end as start
    s = bare()
    calls = iter([(1.0, 1.0, 0.0)])
    res = s.move_to(9.0, 9.0, timeout=0.15, poll_s=0.02,
                    position_provider=lambda: next(calls, None))
    assert res["outcome"] == "timeout", res
    assert res["end"] == (1.0, 1.0, 0.0), res
    assert res["end_source"] == "start", res
    assert res["samples"] == 0, res

    # different floor is not arrived when dest z non-zero
    s = bare()
    path = iter([(0.0, 0.0, 0.0), (4.0, 0.0, 0.0),
                 (4.0, 0.0, 5.0)])
    res = s.move_to(4.0, 0.0, z=5.0, timeout=5.0,
                    poll_s=0.01, stuck_after=5.0,
                    position_provider=lambda: next(path, None))
    assert res["outcome"] == "arrived", res
    assert res["end"] == (4.0, 0.0, 5.0), res
    assert res["samples"] == 2, res

    # jitter does not reset the stuck clock
    s = bare()
    flip = [0]

    def jitter():
        flip[0] += 1
        return (0.1 if flip[0] % 2 else -0.1, 0.0, 0.0)
    t0 = time.time()
    res = s.move_to(9.0, 0.0, timeout=5.0, poll_s=0.01,
                    stuck_after=0.2, position_provider=jitter)
    assert res["outcome"] == "stuck", res
    assert time.time() - t0 < 2.0, res

    # --- drive: provider string/NaN refused, nothing queued
    for bad in ("12", (math.nan, 0.0, 0.0), (1.0,)):
        s = bare()
        refused(lambda s=s, bad=bad: s.drive_to(
            54.0, 30.0, area_oid=0x1987, timeout=0.2,
            poll_s=0.02, position_provider=lambda: bad),
            "own position unknown")
        assert s._raw_queue.empty(), bad

    # stale (4,1) landing is not a start position
    s = bare()
    s.current_area = {"resref": "hall", "name": "Hall",
                      "position": (50.0, 30.0, 0.0),
                      "area_oid": 0x80001987,
                      "received_at": time.time() - 10000}
    s._echo_position = lambda *a, **k: None
    refused(lambda: s.drive_to(54.0, 30.0, timeout=0.2,
                               poll_s=0.02),
            "own position unknown")
    assert s._raw_queue.empty()

    # position source/age reported; word_last tracked;
    # abort is the last frame even with slow resend
    s = bare()
    t0 = time.time()
    res = s.drive_to(54.0, 30.0, area_oid=0x1987,
                     timeout=0.3, poll_s=0.02,
                     stuck_after=0.1, resend_s=2.0,
                     position_provider=lambda: (50.0, 30.0, 0.0))
    assert time.time() - t0 < 1.5, res
    assert res["position_source"] == "provider", res
    assert res["position_age_s"] == 0.0, res
    assert res["word_last"] == res["word"] == 0, res
    assert res["sender_error"] is None, res
    queued = []
    while not s._raw_queue.empty():
        queued.append(s._raw_queue.get_nowait())
    drives = [m for m in queued if m[2] == 0x1D]
    assert len(drives) == res["sends"] >= 1, res
    assert queued[-1][2] == 0x21, queued[-1].hex()

    # sender builder failure surfaces in the result
    s = bare()
    real = session_mod.build_input_drive_control

    def boom(*a, **k):
        raise ValueError("builder boom")
    session_mod.build_input_drive_control = boom
    try:
        res = s.drive_to(54.0, 30.0, area_oid=0x1987,
                         timeout=0.3, poll_s=0.02,
                         stuck_after=0.1, resend_s=0.01,
                         position_provider=lambda: (50.0, 30.0, 0.0))
    finally:
        session_mod.build_input_drive_control = real
    assert res["sends"] == 0, res
    assert "builder boom" in res["sender_error"], res
    queued = []
    while not s._raw_queue.empty():
        queued.append(s._raw_queue.get_nowait())
    assert [m[2] for m in queued] == [0x21], queued

    # drive_abort names the frame queued, no flush witness
    s = bare()
    res = s.drive_abort()
    assert res == {"sent": True, "queued": True,
                   "flush_witness": None}, res

    # --- follow: stale target is target-lost up front
    s = bare()
    s.object_stream = {0x123: {
        "object_id": 0x123, "position": (10.0, 10.0, 0.0),
        "seen_at": time.time() - 100}}
    res = s.follow_drive(0x123, timeout=1.0,
                         max_target_age_s=30.0)
    assert res["outcome"] == "target-lost", res
    assert res["slices"] == 0, res

    # malformed target position is target-lost, not raised
    s = bare()
    s.object_stream = {0x123: {
        "object_id": 0x123, "position": (10.0,),
        "seen_at": time.time()}}
    res = s.follow_drive(0x123, timeout=1.0)
    assert res["outcome"] == "target-lost", res

    # target vanishing at the arrival re-read: target-lost
    s = bare()
    s.object_stream = {0x123: {
        "object_id": 0x123, "position": (10.0, 10.0, 0.0),
        "seen_at": time.time()}}

    def drive_then_vanish(x, y, **k):
        s.object_stream = {}
        return {"outcome": "arrived", "end": (10.0, 10.0, 0.0)}
    s.drive_to = drive_then_vanish
    res = s.follow_drive(0x123, timeout=5.0)
    assert res["outcome"] == "target-lost", res
    assert res["slices"] == 1, res

    # drive refusal inside follow: named outcome
    s = bare()
    s.object_stream = {0x123: {
        "object_id": 0x123, "position": (10.0, 10.0, 0.0),
        "seen_at": time.time()}}

    def drive_refuse(x, y, **k):
        raise SessionError("drive: own position unknown")
    s.drive_to = drive_refuse
    res = s.follow_drive(0x123, timeout=5.0)
    assert res["outcome"] == "refused", res
    assert "own position" in res["error"], res

    print("test_movement_353_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
