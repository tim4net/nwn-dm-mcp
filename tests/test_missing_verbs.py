#!/usr/bin/env python3
"""Missing-verbs tail (lane 4, 2026-12-15): lock/unlock,
toggle mode, use skill, use feat builders + session
queueing. Wire forms pinned from the spike binary
dispatcher (protocol.py missing-verbs note, INTERACT.md
lane-4 pass). No connection is made.

Run: python3 tests/test_missing_verbs.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    FEAT_DISARM, FEAT_KNOCKDOWN, MODE_COUNTERSPELL,
    MODE_STEALTH, OBJECT_INVALID, SKILL_HEAL, SKILL_SEARCH,
    SKILL_TAUNT, build_input_lock_object,
    build_input_toggle_mode, build_input_unlock_object,
    build_input_use_feat, build_input_use_skill)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OID = 0x11223344


def check_message(msg, major, minor):
    assert msg[0:1] == b"p", msg.hex()
    assert msg[1] == major and msg[2] == minor, msg.hex()
    (length,) = struct.unpack_from("<I", msg, 3)
    assert length == len(msg) - 1, (length, len(msg))


def main():
    # Unlock (6, 0x0C) / Lock (6, 0x0E): OBJECTID + zero.
    for builder, minor in ((build_input_unlock_object, 0x0C),
                           (build_input_lock_object, 0x0E)):
        m = builder(OID)
        check_message(m, 0x06, minor)
        assert m[7:11] == struct.pack("<I", OID), m.hex()
        assert m[11] == 0x00 and len(m) == 12, m.hex()

    # ToggleMode (6, 0x0A): bare BYTE, counterspell + oid.
    m = build_input_toggle_mode(MODE_STEALTH)
    check_message(m, 0x06, 0x0A)
    assert m[7] == 1 and m[8] == 0x00 and len(m) == 9, m.hex()
    m = build_input_toggle_mode(MODE_COUNTERSPELL, OID)
    check_message(m, 0x06, 0x0A)
    assert m[7] == 5, m.hex()
    assert m[8:12] == struct.pack("<I", OID), m.hex()
    assert m[12] == 0x00 and len(m) == 13, m.hex()
    # The two gate-tripping shapes are refused, not sent.
    for bad in (lambda: build_input_toggle_mode(5),
                lambda: build_input_toggle_mode(1, OID),
                lambda: build_input_toggle_mode(300)):
        try:
            bad()
        except ValueError:
            pass
        else:
            raise AssertionError("bad toggle form accepted")

    # UseFeat (6, 0x06): WORD feat, WORD subfeat, OBJECTID;
    # Vec3 only for OBJECT_INVALID.
    m = build_input_use_feat(FEAT_KNOCKDOWN, OID)
    check_message(m, 0x06, 0x06)
    assert m[7:9] == struct.pack("<H", 23), m.hex()
    assert m[9:11] == struct.pack("<H", 0), m.hex()
    assert m[11:15] == struct.pack("<I", OID), m.hex()
    assert m[15] == 0x00 and len(m) == 16, m.hex()
    m = build_input_use_feat(FEAT_DISARM, OBJECT_INVALID,
                             position=(1.0, 2.0, 3.0))
    assert m[15:27] == struct.pack("<fff", 1.0, 2.0, 3.0), m.hex()
    assert m[27] == 0x00 and len(m) == 28, m.hex()
    try:
        build_input_use_feat(FEAT_KNOCKDOWN, OID,
                             position=(1.0, 2.0, 3.0))
    except ValueError:
        pass
    else:
        raise AssertionError("targeted feat + Vec3 accepted")

    # UseSkill (6, 0x07): BYTE skill, BYTE subskill,
    # OBJECTID, Vec3 always.
    m = build_input_use_skill(SKILL_TAUNT, OID)
    check_message(m, 0x06, 0x07)
    assert m[7] == 18 and m[8] == 0, m.hex()
    assert m[9:13] == struct.pack("<I", OID), m.hex()
    assert m[13:25] == struct.pack("<fff", 0.0, 0.0, 0.0), m.hex()
    assert m[25] == 0x00 and len(m) == 26, m.hex()
    m = build_input_use_skill(SKILL_SEARCH, OBJECT_INVALID,
                              position=(4.0, 5.0, 0.0))
    assert m[7] == 14, m.hex()
    assert m[13:25] == struct.pack("<fff", 4.0, 5.0, 0.0), m.hex()
    # Heal (skill 4) on a creature target: the targeted
    # heal-kit route (#42); use_item discards its target.
    assert SKILL_HEAL == 4
    m = build_input_use_skill(SKILL_HEAL, OID,
                              position=(57.0, 35.0, 0.0))
    check_message(m, 0x06, 0x07)
    assert m[7] == 4 and m[8] == 0, m.hex()
    assert m[9:13] == struct.pack("<I", OID), m.hex()
    assert m[13:25] == struct.pack(
        "<fff", 57.0, 35.0, 0.0), m.hex()

    # Session methods queue the builders, refuse pre-world.
    s = PlayerSession()
    for call in (lambda: s.unlock_object(OID),
                 lambda: s.lock_object(OID),
                 lambda: s.toggle_mode(MODE_STEALTH),
                 lambda: s.use_skill(SKILL_SEARCH, OID),
                 lambda: s.use_feat(FEAT_KNOCKDOWN, OID)):
        try:
            call()
        except Exception:
            pass
        else:
            raise AssertionError("pre-world call accepted")
    s.state = "in-world"
    s.unlock_object(OID)
    s.lock_object(OID)
    s.toggle_mode(MODE_COUNTERSPELL, OID)
    s.use_skill(SKILL_TAUNT, OID)
    s.use_feat(FEAT_DISARM, OID)
    q = [s._raw_queue.get_nowait() for _ in range(5)]
    assert q[0] == build_input_unlock_object(OID)
    assert q[1] == build_input_lock_object(OID)
    assert q[2] == build_input_toggle_mode(5, OID)
    assert q[3] == build_input_use_skill(SKILL_TAUNT, OID)
    assert q[4] == build_input_use_feat(FEAT_DISARM, OID)

    # Witnessed variants: silence is honest, a naming
    # (5, 1) event witnesses.
    res = s.unlock_object_witnessed(0x9999, timeout=0.2)
    assert res["witnessed"] is False, res
    s._raw_queue.get_nowait()
    import threading
    import time
    threading.Timer(0.05, lambda: s.object_update_events.append({
        "received_at": time.time(), "object_id": 0x2222,
        "mask": 0x42, "oids": [OID]})).start()
    res = s.lock_object_witnessed(OID | 0x80000000,
                                  timeout=1.0)
    assert res["witnessed"] is True, res
    s._raw_queue.get_nowait()

    # Toggle witnessed variant (#129 combat modes /
    # search detect / stealth acceptance): accepted
    # toggles refreshed the own (5, 1) entry live,
    # feat-gated refusals left the stream flat.
    s._pinned_own_oid = OID
    s.object_stream[OID] = {"object_id": OID, "updates": 3}
    s.object_stream_messages = 10
    res = s.toggle_mode_witnessed(MODE_STEALTH, timeout=0.2)
    assert res["witnessed"] is False, res
    assert res["stream_delta"] == 0, res
    assert res["own_updates_delta"] == 0, res
    assert s._raw_queue.get_nowait() == \
        build_input_toggle_mode(MODE_STEALTH)
    # Contamination: stream moves, own entry does not.
    threading.Timer(
        0.05, lambda: setattr(
            s, "object_stream_messages", 11)).start()
    res = s.toggle_mode_witnessed(MODE_STEALTH, timeout=0.3)
    assert res["witnessed"] is False, res
    assert res["stream_delta"] == 1, res
    assert res["own_updates_delta"] == 0, res
    s._raw_queue.get_nowait()
    # Acceptance: own entry refreshes.
    def accept():
        s.object_stream_messages = 12
        s.object_stream[OID]["updates"] = 4
    threading.Timer(0.05, accept).start()
    res = s.toggle_mode_witnessed(2, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["basis"] == "own_entry", res
    assert res["own_updates_delta"] == 1, res
    assert s._raw_queue.get_nowait() == \
        build_input_toggle_mode(2)
    # Own oid unknown: stream-only fallback, named weak.
    s._pinned_own_oid = None
    threading.Timer(
        0.05, lambda: setattr(
            s, "object_stream_messages", 13)).start()
    res = s.toggle_mode_witnessed(0, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["basis"] == "stream_only", res
    s._raw_queue.get_nowait()

    # Wart fixes: timeout validation + targeted watch.
    # timeout=0 checks once without waiting (it must
    # not silently become the 6 s default).
    s._pinned_own_oid = OID
    res = s.toggle_mode_witnessed(MODE_STEALTH,
                                  timeout=0)
    assert res["witnessed"] is False, res
    assert res["elapsed_s"] < 1, res
    s._raw_queue.get_nowait()
    # Non-numeric / negative / bool / infinite timeouts
    # raise ValueError before anything is sent.
    for bad_timeout in ("soon", -1, True, float("inf"),
                        float("nan")):
        try:
            s.toggle_mode_witnessed(
                MODE_STEALTH, timeout=bad_timeout)
        except ValueError:
            pass
        else:
            raise AssertionError(
                f"bad timeout {bad_timeout!r} accepted")
    assert s._raw_queue.empty()
    # Finite-but-huge timeouts refuse too: the cap is
    # 60 s, so an over-cap watch cannot park the loop
    # (and the calling tool) for its full span.
    for bad_timeout in (60.1, 1e9):
        try:
            s.toggle_mode_witnessed(
                MODE_STEALTH, timeout=bad_timeout)
        except ValueError:
            pass
        else:
            raise AssertionError(
                f"over-cap timeout {bad_timeout!r} "
                "accepted")
    assert s._raw_queue.empty()
    # Exactly at the cap is accepted (witness returns
    # as soon as the entry refreshes, no 60 s wait).
    def accept_at_cap():
        s.object_stream_messages += 1
        s.object_stream[OID]["updates"] += 1
    threading.Timer(0.05, accept_at_cap).start()
    res = s.toggle_mode_witnessed(MODE_STEALTH,
                                  timeout=60)
    assert res["witnessed"] is True, res
    assert res["own_updates_delta"] == 1, res
    s._raw_queue.get_nowait()
    # Targeted toggle (counterspell on another caster)
    # watches the TARGET entry, not the own entry:
    # an own-entry refresh alone is contamination.
    OTHER = 0x55667788
    s.object_stream[OTHER] = {"object_id": OTHER,
                              "updates": 7}
    s.object_stream_messages = 20

    def own_moves():
        s.object_stream_messages = 21
        s.object_stream[OID]["updates"] += 1
    threading.Timer(0.05, own_moves).start()
    res = s.toggle_mode_witnessed(
        MODE_COUNTERSPELL, OTHER, timeout=0.3)
    assert res["witnessed"] is False, res
    assert res["basis"] is None, res
    assert res["target_object_id"] == OTHER, res
    assert res["target_updates_delta"] == 0, res
    assert res["target_entry_known"] is True, res
    assert res["witness_limit"] is None, res
    assert res["own_updates_delta"] is None, res
    assert s._raw_queue.get_nowait() == \
        build_input_toggle_mode(MODE_COUNTERSPELL,
                                OTHER)

    def target_moves():
        s.object_stream_messages = 22
        s.object_stream[OTHER]["updates"] = 8
    threading.Timer(0.05, target_moves).start()
    res = s.toggle_mode_witnessed(
        MODE_COUNTERSPELL, OTHER, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["basis"] == "target_entry", res
    assert res["target_updates_delta"] == 1, res
    s._raw_queue.get_nowait()
    # Target absent from the stream at baseline: flat
    # is explicitly unwitnessable, not a refusal read.
    ABSENT = 0x01020304
    res = s.toggle_mode_witnessed(
        MODE_COUNTERSPELL, ABSENT, timeout=0.2)
    assert res["witnessed"] is False, res
    assert res["target_entry_known"] is False, res
    assert res["witness_limit"] \
        and "absent" in res["witness_limit"], res
    s._raw_queue.get_nowait()
    # Target entry appears mid-window carrying a
    # lifetime update total: the reported delta is
    # appearance-anchored (1 for the appearance),
    # never that total.
    def target_appears():
        s.object_stream_messages += 1
        s.object_stream[ABSENT] = {
            "object_id": ABSENT, "updates": 7}
    threading.Timer(0.05, target_appears).start()
    res = s.toggle_mode_witnessed(
        MODE_COUNTERSPELL, ABSENT, timeout=1.0)
    assert res["witnessed"] is True, res
    assert res["basis"] == "target_entry", res
    assert res["target_entry_known"] is False, res
    assert res["target_updates_delta"] == 1, res
    s._raw_queue.get_nowait()

    print("test_missing_verbs: ok")


if __name__ == "__main__":
    main()
