#!/usr/bin/env python3
"""Missing-verbs tail hardening (#460).

Lock/unlock, toggle mode, use skill and use feat builders,
session queueing, witnessed variants and tool validators.
Wire forms pinned from the spike binary dispatcher
(protocol.py missing-verbs note, INTERACT.md lane-4 pass).
No connection is made.

Hardened per #460: every verdict is an explicit check()
that raises, never a bare assert, so the verdict survives
python3 -O (an AST leg scans this file for Assert nodes).
Queued bytes compare against independent golden hex, not
builder output. Builder bad-shape matrices, exact
pre-world refusals with empty-queue checks, witnessed
negative controls (wrong oid, stale event, wrong actor),
skill/feat witnessed legs, empty-queue checks after every
drain, fresh session per timer case with joined timers
and elapsed bounds, and a message-pinned tool-validator
matrix with exact stub pass-throughs.

Run: python3 tests/test_missing_verbs.py
Also under -O: same verdict, same check count.
"""
import ast
import math
import os
import struct
import sys
import threading
import time

ROOT = os.path.realpath(os.path.join(
    os.path.dirname(os.path.realpath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import protocol, server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    FEAT_DISARM, FEAT_IMPROVED_DISARM,
    FEAT_IMPROVED_KNOCKDOWN, FEAT_KNOCKDOWN,
    MODE_COUNTERSPELL, MODE_DEFENSIVE_CAST, MODE_DETECT,
    MODE_DIRTY_FIGHTING, MODE_EXPERTISE, MODE_FLURRY,
    MODE_IMPROVED_EXPERTISE, MODE_IMPROVED_POWER_ATTACK,
    MODE_PARRY, MODE_POWER_ATTACK, MODE_RAPID_SHOT,
    MODE_STEALTH, OBJECT_INVALID, SKILL_DISABLE_TRAP,
    SKILL_HEAL, SKILL_HIDE, SKILL_MOVE_SILENTLY,
    SKILL_OPEN_LOCK, SKILL_PICKPOCKET, SKILL_SEARCH,
    SKILL_SET_TRAP, SKILL_TAUNT, build_input_lock_object,
    build_input_toggle_mode, build_input_unlock_object,
    build_input_use_feat, build_input_use_skill)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

OID = 0x11223344
OWN = 0x55667788
OTHER = 0x01020304

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


def expect_raises(fn, label, exc=ValueError, needle=None):
    try:
        fn()
    except exc as e:
        check(needle is None or needle in str(e),
              "%s: %r lacks %r" % (label, str(e), needle))
        return str(e)
    except Exception as e:  # wrong refusal type is a fail
        raise AssertionError(
            "%s: raised %s %r, want %s"
            % (label, type(e).__name__, e, exc.__name__))
    raise AssertionError("%s: accepted, want %s"
                         % (label, exc.__name__))


# Independent golden wire bytes for OID / OWN forms.
GOLDEN = {
    "unlock": "70060c0b0000004433221100",
    "lock": "70060e0b0000004433221100",
    "stealth": "70060a080000000100",
    "parry": "70060a080000000200",
    "detect": "70060a080000000000",
    "mode12": "70060a080000000c00",
    "counter": "70060a0c000000054433221100",
    "feat_kd": "7006060f000000170000004433221100",
    "feat_disarm_sub": "7006060f000000090034124433221100",
    "feat_ground": ("7006061b000000090007000000007f"
                    "0000803f000000400000404000"),
    "skill_taunt": "7006071900000012004433221100000000000000000000000000",
    "skill_search_sub": ("700607190000000e030000007f"
                         "000080400000a0400000c04000"),
    "skill_heal": ("70060719000000040044332211"
                   "0000644200000c420000000000"),
}


def golden(name):
    return bytes.fromhex(GOLDEN[name])


def check_message(msg, major, minor):
    check(msg[0:1] == b"p", msg.hex())
    check(msg[1] == major and msg[2] == minor, msg.hex())
    (length,) = struct.unpack_from("<I", msg, 3)
    check(length == len(msg) - 1, (length, len(msg)))
    check(msg[-1] == 0, msg.hex())


def fresh_session(in_world=True, own=None):
    s = PlayerSession()
    if in_world:
        s.state = "in-world"
    if own is not None:
        s._pinned_own_oid = own
    check(s._raw_queue.empty(), "fresh queue not empty")
    return s


def drain_exact(s, expected, label):
    got = [s._raw_queue.get_nowait() for _ in expected]
    check(got == list(expected),
          "%s: %r != %r" % (label, got, expected))
    check(s._raw_queue.empty(),
          "%s: extra queued sends masked" % label)


def schedule(delay, fn):
    timer = threading.Timer(delay, fn)
    timer.start()
    return timer


def join_timer(timer, label):
    timer.join(2.0)
    check(not timer.is_alive(), "%s: timer not joined" % label)


def event(actor, oids, mask=0x42, age=0.0, **extra):
    e = {"received_at": time.time() - age,
         "object_id": actor, "mask": mask,
         "oids": list(oids)}
    e.update(extra)
    return e


def main():
    # Class 1: verdict survives -O; class 9: realpath
    # root and module identity bound to this tree.
    with open(os.path.realpath(__file__)) as f:
        tree = ast.parse(f.read())
    check(not any(isinstance(n, ast.Assert)
                  for n in ast.walk(tree)),
          "bare assert node in test file")
    for mod, rel in ((protocol, "protocol.py"),
                     (server, "server.py")):
        check(os.path.realpath(mod.__file__) == os.path.join(
            ROOT, "src", "nwn_dm_mcp", rel),
            "module identity %s" % rel)
    check(os.path.realpath(sys.modules[
        PlayerSession.__module__].__file__) == os.path.join(
            ROOT, "src", "nwn_dm_mcp", "session.py"),
        "module identity session.py")

    # Class 2: every constant pinned numerically.
    for value, want, name in (
            (OBJECT_INVALID, 0x7F000000, "OBJECT_INVALID"),
            (MODE_DETECT, 0, "MODE_DETECT"),
            (MODE_STEALTH, 1, "MODE_STEALTH"),
            (MODE_PARRY, 2, "MODE_PARRY"),
            (MODE_POWER_ATTACK, 3, "MODE_POWER_ATTACK"),
            (MODE_IMPROVED_POWER_ATTACK, 4, "MODE_IPA"),
            (MODE_COUNTERSPELL, 5, "MODE_COUNTERSPELL"),
            (MODE_FLURRY, 6, "MODE_FLURRY"),
            (MODE_RAPID_SHOT, 7, "MODE_RAPID_SHOT"),
            (MODE_EXPERTISE, 8, "MODE_EXPERTISE"),
            (MODE_IMPROVED_EXPERTISE, 9, "MODE_IE"),
            (MODE_DEFENSIVE_CAST, 10, "MODE_DC"),
            (MODE_DIRTY_FIGHTING, 11, "MODE_DF"),
            (SKILL_DISABLE_TRAP, 2, "SKILL_DISABLE_TRAP"),
            (SKILL_HEAL, 4, "SKILL_HEAL"),
            (SKILL_HIDE, 5, "SKILL_HIDE"),
            (SKILL_MOVE_SILENTLY, 8, "SKILL_MS"),
            (SKILL_OPEN_LOCK, 9, "SKILL_OPEN_LOCK"),
            (SKILL_PICKPOCKET, 13, "SKILL_PICKPOCKET"),
            (SKILL_SEARCH, 14, "SKILL_SEARCH"),
            (SKILL_SET_TRAP, 15, "SKILL_SET_TRAP"),
            (SKILL_TAUNT, 18, "SKILL_TAUNT"),
            (FEAT_DISARM, 9, "FEAT_DISARM"),
            (FEAT_IMPROVED_DISARM, 16, "FEAT_ID"),
            (FEAT_IMPROVED_KNOCKDOWN, 17, "FEAT_IK"),
            (FEAT_KNOCKDOWN, 23, "FEAT_KNOCKDOWN")):
        check(value == want, "%s %r != %r" % (name, value, want))

    # Golden forms, header/length/trailing pinned each.
    forms = (
        ("unlock", build_input_unlock_object(OID), 0x06, 0x0C),
        ("lock", build_input_lock_object(OID), 0x06, 0x0E),
        ("stealth", build_input_toggle_mode(MODE_STEALTH),
         0x06, 0x0A),
        ("parry", build_input_toggle_mode(MODE_PARRY),
         0x06, 0x0A),
        ("detect", build_input_toggle_mode(MODE_DETECT),
         0x06, 0x0A),
        ("mode12", build_input_toggle_mode(12), 0x06, 0x0A),
        ("counter", build_input_toggle_mode(
            MODE_COUNTERSPELL, OID), 0x06, 0x0A),
        ("feat_kd", build_input_use_feat(FEAT_KNOCKDOWN, OID),
         0x06, 0x06),
        ("feat_disarm_sub", build_input_use_feat(
            FEAT_DISARM, OID, subfeat=0x1234), 0x06, 0x06),
        ("feat_ground", build_input_use_feat(
            FEAT_DISARM, OBJECT_INVALID, subfeat=7,
            position=(1.0, 2.0, 3.0)), 0x06, 0x06),
        ("skill_taunt", build_input_use_skill(SKILL_TAUNT, OID),
         0x06, 0x07),
        ("skill_search_sub", build_input_use_skill(
            SKILL_SEARCH, OBJECT_INVALID, subskill=3,
            position=(4.0, 5.0, 6.0)), 0x06, 0x07),
        ("skill_heal", build_input_use_skill(
            SKILL_HEAL, OID, position=(57.0, 35.0, 0.0)),
         0x06, 0x07),
    )
    for name, msg, major, minor in forms:
        check_message(msg, major, minor)
        check(msg == golden(name),
              "%s %s != %s" % (name, msg.hex(), GOLDEN[name]))
    # -1 ground spellings canonicalise to OBJECT_INVALID.
    check(build_input_use_feat(
        FEAT_DISARM, -1, subfeat=7,
        position=(1.0, 2.0, 3.0)) == golden("feat_ground"),
        "feat -1 canonical form")
    check(build_input_use_skill(
        SKILL_SEARCH, -1, subskill=3,
        position=(4.0, 5.0, 6.0)) == golden("skill_search_sub"),
        "skill -1 canonical form")
    # Field-width boundaries stay legal.
    m = build_input_use_skill(255, OID, subskill=255)
    check(m[7] == 255 and m[8] == 255, m.hex())
    m = build_input_use_feat(65535, OID, subfeat=65535)
    check(m[7:11] == b"\xff\xff\xff\xff", m.hex())

    # Class 3: builder bad-shape matrix. Targeted verbs
    # refuse module/invalid oids (#460 module fix);
    # ground skill/feat refuse module oid only.
    bad_oids = (True, False, 1.9, "door", None, -2,
                0x100000000)
    sentinel_oids = (0, 0x80000000, OBJECT_INVALID, -1,
                     0xFFFFFFFF)
    for builder, name in ((build_input_unlock_object, "unlock"),
                          (build_input_lock_object, "lock")):
        for bad in bad_oids + sentinel_oids:
            expect_raises(lambda b=builder, v=bad: b(v),
                          "%s oid %r" % (name, bad),
                          needle="object_id")
    for bad in bad_oids + sentinel_oids:
        expect_raises(
            lambda v=bad: build_input_toggle_mode(
                MODE_COUNTERSPELL, v),
            "counterspell oid %r" % (bad,), needle="object_id")
    for bad in bad_oids + (0, 0x80000000):
        expect_raises(
            lambda v=bad: build_input_use_skill(SKILL_TAUNT, v),
            "skill oid %r" % (bad,), needle="object_id")
        expect_raises(
            lambda v=bad: build_input_use_feat(
                FEAT_KNOCKDOWN, v),
            "feat oid %r" % (bad,), needle="object_id")
    for bad in (True, 1.0, "1", None, -1, 13, 300):
        expect_raises(lambda v=bad: build_input_toggle_mode(v),
                      "mode %r" % (bad,), needle="mode")
    expect_raises(lambda: build_input_toggle_mode(5),
                  "counterspell without oid",
                  needle="needs the target")
    for mode in (0, 1, 12):
        expect_raises(
            lambda v=mode: build_input_toggle_mode(v, OID),
            "mode %r with oid" % mode,
            needle="only counterspell")
    for bad in (True, 1.0, "x", None, -1, 256):
        expect_raises(
            lambda v=bad: build_input_use_skill(v, OID),
            "skill id %r" % (bad,), needle="skill_id")
        expect_raises(
            lambda v=bad: build_input_use_skill(
                SKILL_TAUNT, OID, subskill=v),
            "subskill %r" % (bad,), needle="subskill")
    for bad in (True, 23.0, "x", None, -1, 65536):
        expect_raises(
            lambda v=bad: build_input_use_feat(v, OID),
            "feat id %r" % (bad,), needle="feat_id")
        expect_raises(
            lambda v=bad: build_input_use_feat(
                FEAT_KNOCKDOWN, OID, subfeat=v),
            "subfeat %r" % (bad,), needle="subfeat")
    bad_positions = (
        None, (1.0, 2.0), (1.0, 2.0, 3.0, 4.0), "abc",
        {"x": 1.0}, (True, 0.0, 0.0), (math.nan, 0.0, 0.0),
        (math.inf, 0.0, 0.0), (0.0, -math.inf, 0.0),
        (0.0, 0.0, 1e100), ("1.0", 0.0, 0.0))
    for bad in bad_positions:
        expect_raises(
            lambda v=bad: build_input_use_skill(
                SKILL_SEARCH, OBJECT_INVALID, position=v),
            "skill position %r" % (bad,), needle="position")
        expect_raises(
            lambda v=bad: build_input_use_feat(
                FEAT_DISARM, OBJECT_INVALID, position=v),
            "feat position %r" % (bad,), needle="position")
    expect_raises(
        lambda: build_input_use_feat(
            FEAT_KNOCKDOWN, OID, position=(1.0, 2.0, 3.0)),
        "targeted feat with Vec3", needle="position rides only")
    expect_raises(
        lambda: build_input_use_feat(FEAT_DISARM, OBJECT_INVALID),
        "ground feat without position",
        needle="needs an explicit position")

    # Class 4: pre-world refusal is exact SessionError,
    # queue stays empty, witnessed variants included.
    s = fresh_session(in_world=False)
    pre_world = (
        (lambda: s.unlock_object(OID), "unlock an object"),
        (lambda: s.lock_object(OID), "lock an object"),
        (lambda: s.toggle_mode(MODE_STEALTH), "toggle a mode"),
        (lambda: s.use_skill(SKILL_SEARCH, OID), "use a skill"),
        (lambda: s.use_feat(FEAT_KNOCKDOWN, OID), "use a feat"),
        (lambda: s.unlock_object_witnessed(OID, timeout=0),
         "unlock an object"),
        (lambda: s.lock_object_witnessed(OID, timeout=0),
         "lock an object"),
        (lambda: s.toggle_mode_witnessed(
            MODE_STEALTH, timeout=0), "toggle a mode"),
        (lambda: s.use_skill_witnessed(
            SKILL_TAUNT, OID, timeout=0), "use a skill"),
        (lambda: s.use_feat_witnessed(
            FEAT_KNOCKDOWN, OID, timeout=0), "use a feat"),
    )
    for call, what in pre_world:
        expect_raises(
            call, "pre-world %s" % what, exc=SessionError,
            needle="cannot %s while session is disconnected"
            % what)
        check(s._raw_queue.empty(),
              "pre-world %s queued a send" % what)

    # In-world queueing against goldens, exact drain.
    s = fresh_session()
    s.unlock_object(OID)
    s.lock_object(OID)
    s.toggle_mode(MODE_COUNTERSPELL, OID)
    s.use_skill(SKILL_TAUNT, OID)
    s.use_feat(FEAT_DISARM, OID, subfeat=0x1234)
    drain_exact(s, [golden("unlock"), golden("lock"),
                    golden("counter"), golden("skill_taunt"),
                    golden("feat_disarm_sub")], "session queue")
    # Bad builder args through the session queue nothing.
    for call, label in (
            (lambda: s.lock_object(0), "session lock 0"),
            (lambda: s.unlock_object(OBJECT_INVALID),
             "session unlock invalid"),
            (lambda: s.toggle_mode(13), "session mode 13"),
            (lambda: s.use_skill(SKILL_TAUNT, True),
             "session skill oid True"),
            (lambda: s.use_feat(FEAT_KNOCKDOWN, OID,
                                subfeat=65536),
             "session subfeat range")):
        expect_raises(call, label)
        check(s._raw_queue.empty(), "%s queued" % label)

    # Classes 5-7: witnessed lock/unlock, fresh session
    # per case, joined timers, elapsed bounds.
    s = fresh_session(own=OWN)
    t0 = time.time()
    res = s.unlock_object_witnessed(OID, timeout=0.2)
    wall = time.time() - t0
    check(res["witnessed"] is False and res["witness"] is None,
          res)
    check(0.15 <= wall <= 1.0, "silence wall %r" % wall)
    check(0.1 <= res["elapsed_s"] <= 1.0, res)
    drain_exact(s, [golden("unlock")], "unlock silence")

    for label, ev in (
            ("wrong oid", event(OWN, [OTHER])),
            ("stale", event(OWN, [OID], age=10.0)),
            ("wrong actor", event(OTHER, [OID])),
            ("empty oids", event(OWN, []))):
        s = fresh_session(own=OWN)
        timer = schedule(
            0.05, lambda s=s, ev=ev:
            s.object_update_events.append(ev))
        res = s.lock_object_witnessed(OID, timeout=0.3)
        join_timer(timer, label)
        check(res["witnessed"] is False,
              "%s witnessed: %r" % (label, res))
        drain_exact(s, [golden("lock")], "lock %s" % label)

    # Correct event binds: actor, mask, header/raw pass
    # through; a duplicate second event changes nothing.
    s = fresh_session(own=OWN)
    def naming():
        s.object_update_events.append(event(
            OWN, [OID], mask=0x42, header_hex="aa",
            raw_hex="bb"))
        s.object_update_events.append(event(
            OWN, [OID], mask=0x43))
    timer = schedule(0.05, naming)
    t0 = time.time()
    res = s.lock_object_witnessed(OID | 0x80000000, timeout=1.0)
    wall = time.time() - t0
    join_timer(timer, "lock naming")
    check(res["witnessed"] is True, res)
    check(res["witness"]["actor_oid"] == OWN, res)
    check(res["witness"]["mask"] == 0x42, res)
    check(res["witness"]["header_hex"] == "aa", res)
    check(res["witness"]["raw_hex"] == "bb", res)
    check(wall < 0.9, "naming wall %r" % wall)
    drain_exact(s, [bytes.fromhex(
        "70060e0b0000004433229100")], "lock naming queue")

    # Skill/feat witnessed legs (class 5): silence and
    # naming, effect bracket fields, full-window wait.
    for verb, call, gold in (
            ("skill",
             lambda s: s.use_skill_witnessed(
                 SKILL_TAUNT, OID, timeout=0.2),
             golden("skill_taunt")),
            ("feat",
             lambda s: s.use_feat_witnessed(
                 FEAT_KNOCKDOWN, OID, timeout=0.2),
             golden("feat_kd"))):
        s = fresh_session(own=OWN)
        s.object_stream[OID] = {"object_id": OID, "updates": 3}
        t0 = time.time()
        res = call(s)
        wall = time.time() - t0
        check(res["witnessed"] is False and res["witness"] is None,
              res)
        check(0.15 <= wall <= 1.0, "%s silence %r" % (verb, wall))
        check(res["effect_window_s"] == 0.2, res)
        check(res["target_entry_known"] is True, res)
        check(res["target_entry_records"] == [], res)
        check(res["appeared_object_ids"] == [], res)
        drain_exact(s, [gold], "%s witnessed silence" % verb)

    s = fresh_session(own=OWN)
    s.object_stream[OID] = {"object_id": OID, "updates": 3}
    def skill_effect():
        s.object_stream[OID]["updates"] = 4
        s.object_update_events.append(event(OWN, [OID], mask=0x40))
    timer = schedule(0.05, skill_effect)
    t0 = time.time()
    res = s.use_skill_witnessed(SKILL_TAUNT, OID, timeout=0.3)
    wall = time.time() - t0
    join_timer(timer, "skill effect")
    check(res["witnessed"] is True, res)
    check(res["witness"]["mask"] == 0x40, res)
    check(wall >= 0.25, "effect window cut short %r" % wall)
    check(len(res["target_entry_records"]) == 1, res)
    check(res["target_entry_records"][0]["updates"] == 4, res)
    drain_exact(s, [golden("skill_taunt")], "skill effect queue")

    s = fresh_session(own=OWN)
    timer = schedule(
        0.05, lambda: s.object_update_events.append(
            event(OWN, [OTHER])))
    res = s.use_feat_witnessed(FEAT_KNOCKDOWN, OID, timeout=0.3)
    join_timer(timer, "feat wrong oid")
    check(res["witnessed"] is False, res)
    check(res["target_entry_known"] is False, res)
    check(res["witness_limit"]
          and "absent" in res["witness_limit"], res)
    drain_exact(s, [golden("feat_kd")], "feat wrong oid queue")

    # Toggle witnessed: original legs, fresh sessions.
    def toggle_session(own=OWN, updates=3, stream=10):
        s = fresh_session(own=own)
        if own is not None:
            s.object_stream[own] = {
                "object_id": own, "updates": updates}
        s.object_stream_messages = stream
        return s

    s = toggle_session()
    t0 = time.time()
    res = s.toggle_mode_witnessed(MODE_STEALTH, timeout=0.2)
    wall = time.time() - t0
    check(res["witnessed"] is False and res["basis"] is None, res)
    check(res["stream_delta"] == 0, res)
    check(res["own_updates_delta"] == 0, res)
    check(0.15 <= wall <= 1.0, "toggle silence %r" % wall)
    drain_exact(s, [golden("stealth")], "toggle silence")

    s = toggle_session()
    timer = schedule(
        0.05, lambda: setattr(s, "object_stream_messages", 11))
    res = s.toggle_mode_witnessed(MODE_STEALTH, timeout=0.3)
    join_timer(timer, "toggle contamination")
    check(res["witnessed"] is False and res["basis"] is None, res)
    check(res["stream_delta"] == 1, res)
    check(res["own_updates_delta"] == 0, res)
    drain_exact(s, [golden("stealth")], "toggle contamination")

    s = toggle_session()
    def accept():
        s.object_stream_messages = 12
        s.object_stream[OWN]["updates"] = 4
    timer = schedule(0.05, accept)
    res = s.toggle_mode_witnessed(MODE_PARRY, timeout=1.0)
    join_timer(timer, "toggle accept")
    check(res["witnessed"] is True, res)
    check(res["basis"] == "own_entry", res)
    check(res["own_updates_delta"] == 1, res)
    check(res["entry_before"]["updates"] == 3, res)
    check(res["entry_after"]["updates"] == 4, res)
    drain_exact(s, [golden("parry")], "toggle accept")

    # Own oid unknown: stream-only fallback, named weak.
    s = toggle_session(own=None)
    timer = schedule(
        0.05, lambda: setattr(s, "object_stream_messages", 13))
    res = s.toggle_mode_witnessed(MODE_DETECT, timeout=1.0)
    join_timer(timer, "toggle stream only")
    check(res["witnessed"] is True, res)
    check(res["basis"] == "stream_only", res)
    check(res["target_object_id"] is None, res)
    drain_exact(s, [golden("detect")], "toggle stream only")

    # timeout=0 checks once; bad timeouts refuse pre-send.
    s = toggle_session()
    t0 = time.time()
    res = s.toggle_mode_witnessed(MODE_STEALTH, timeout=0)
    check(time.time() - t0 < 0.5, "timeout 0 waited")
    check(res["witnessed"] is False, res)
    drain_exact(s, [golden("stealth")], "toggle timeout 0")
    for bad in ("soon", -1, True, math.inf, -math.inf,
                math.nan, 60.1, 1e9, None):
        expect_raises(
            lambda v=bad: s.toggle_mode_witnessed(
                MODE_STEALTH, timeout=v),
            "toggle timeout %r" % (bad,), needle="timeout")
        check(s._raw_queue.empty(),
              "bad timeout %r queued" % (bad,))
    # Exactly at the 60 s cap is accepted.
    s = toggle_session()
    def accept_at_cap():
        s.object_stream_messages = 11
        s.object_stream[OWN]["updates"] = 4
    timer = schedule(0.05, accept_at_cap)
    res = s.toggle_mode_witnessed(MODE_STEALTH, timeout=60)
    join_timer(timer, "toggle cap")
    check(res["witnessed"] is True, res)
    check(res["own_updates_delta"] == 1, res)
    drain_exact(s, [golden("stealth")], "toggle cap")

    # Targeted toggle watches the target entry only.
    s = toggle_session(stream=20)
    s.object_stream[OTHER] = {"object_id": OTHER, "updates": 7}
    def own_moves():
        s.object_stream_messages = 21
        s.object_stream[OWN]["updates"] += 1
    timer = schedule(0.05, own_moves)
    res = s.toggle_mode_witnessed(
        MODE_COUNTERSPELL, OTHER, timeout=0.3)
    join_timer(timer, "counter own moves")
    check(res["witnessed"] is False and res["basis"] is None, res)
    check(res["target_object_id"] == OTHER, res)
    check(res["target_updates_delta"] == 0, res)
    check(res["target_entry_known"] is True, res)
    check(res["witness_limit"] is None, res)
    check(res["own_updates_delta"] is None, res)
    drain_exact(s, [build_input_toggle_mode(
        MODE_COUNTERSPELL, OTHER)], "counter own moves")

    s = toggle_session(stream=20)
    s.object_stream[OTHER] = {"object_id": OTHER, "updates": 7}
    def target_moves():
        s.object_stream_messages = 22
        s.object_stream[OTHER]["updates"] = 8
    timer = schedule(0.05, target_moves)
    res = s.toggle_mode_witnessed(
        MODE_COUNTERSPELL, OTHER, timeout=1.0)
    join_timer(timer, "counter target moves")
    check(res["witnessed"] is True, res)
    check(res["basis"] == "target_entry", res)
    check(res["target_updates_delta"] == 1, res)
    drain_exact(s, [build_input_toggle_mode(
        MODE_COUNTERSPELL, OTHER)], "counter target moves")

    # Absent target: flat is unwitnessable, named; an
    # appearance anchors the delta at 1, not lifetime.
    s = toggle_session()
    res = s.toggle_mode_witnessed(
        MODE_COUNTERSPELL, OTHER, timeout=0.2)
    check(res["witnessed"] is False, res)
    check(res["target_entry_known"] is False, res)
    check(res["witness_limit"]
          and "absent" in res["witness_limit"], res)
    drain_exact(s, [build_input_toggle_mode(
        MODE_COUNTERSPELL, OTHER)], "counter absent")

    s = toggle_session()
    def target_appears():
        s.object_stream_messages += 1
        s.object_stream[OTHER] = {
            "object_id": OTHER, "updates": 7}
    timer = schedule(0.05, target_appears)
    res = s.toggle_mode_witnessed(
        MODE_COUNTERSPELL, OTHER, timeout=1.0)
    join_timer(timer, "counter appears")
    check(res["witnessed"] is True, res)
    check(res["basis"] == "target_entry", res)
    check(res["target_entry_known"] is False, res)
    check(res["target_updates_delta"] == 1, res)
    check(res["appeared_object_ids"] == [OTHER], res)
    drain_exact(s, [build_input_toggle_mode(
        MODE_COUNTERSPELL, OTHER)], "counter appears")

    # Class 8: tool validators, message-pinned, exact
    # stub pass-through for every valid verb.
    class StubTailPlayer:
        def __init__(self):
            self.calls = []

        def _flat(self, name, *a, **kw):
            self.calls.append((name, a, kw))
            return {"witnessed": False, "witness": None,
                    "elapsed_s": 0.0}

        def use_skill_witnessed(self, *a, **kw):
            return self._flat("use_skill", *a, **kw)

        def use_feat_witnessed(self, *a, **kw):
            return self._flat("use_feat", *a, **kw)

        def unlock_object_witnessed(self, *a, **kw):
            return self._flat("unlock", *a, **kw)

        def lock_object_witnessed(self, *a, **kw):
            return self._flat("lock", *a, **kw)

        def toggle_mode_witnessed(self, *a, **kw):
            self.calls.append(("toggle", a, kw))
            return {"witnessed": False, "basis": None,
                    "stream_delta": 0,
                    "target_updates_delta": 0,
                    "witness_limit": None, "elapsed_s": 0.0}

    stub = StubTailPlayer()
    old_player = server.CTX.player
    server.CTX.player = stub
    try:
        bad_calls = [
            (lambda: server.tool_player_use_skill(
                {"skill": "taunt", "object_id": True}),
             "object_id"),
            (lambda: server.tool_player_use_skill(
                {"skill": "taunt", "object_id": 1.9}),
             "object_id"),
            (lambda: server.tool_player_use_skill(
                {"skill": "taunt", "object_id": 0}),
             "positive"),
            (lambda: server.tool_player_use_feat(
                {"feat": "knockdown", "object_id": -1}),
             "positive"),
            (lambda: server.tool_player_use_feat(
                {"feat": "knockdown",
                 "object_id": 0x100000000}), "positive"),
            (lambda: server.tool_player_unlock(
                {"object_id": False}), "object_id"),
            (lambda: server.tool_player_lock(
                {"object_id": "door"}), "object_id"),
            (lambda: server.tool_player_lock({}), "object_id"),
            (lambda: server.tool_player_use_skill(
                {"object_id": OID}), "skill"),
            (lambda: server.tool_player_use_feat(
                {"object_id": OID}), "feat"),
            (lambda: server.tool_player_toggle_mode({}), "mode"),
            (lambda: server.tool_player_use_skill(
                {"skill": "dance", "object_id": OID}), "skill"),
            (lambda: server.tool_player_use_skill(
                {"skill": "Taunt", "object_id": OID}), "skill"),
            (lambda: server.tool_player_use_skill(
                {"skill": " taunt", "object_id": OID}), "skill"),
            (lambda: server.tool_player_use_skill(
                {"skill": "18", "object_id": OID}), "skill"),
            (lambda: server.tool_player_use_feat(
                {"feat": "punch", "object_id": OID}), "feat"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": "sneak"}), "mode"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": "Stealth"}), "mode"),
            (lambda: server.tool_player_use_skill(
                {"skill": True, "object_id": OID}), "skill"),
            (lambda: server.tool_player_use_feat(
                {"feat": 23.0, "object_id": OID}), "feat"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": True}), "mode"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": 1.9}), "mode"),
            (lambda: server.tool_player_use_skill(
                {"skill": "taunt", "object_id": OID,
                 "subskill": True}), "subskill"),
            (lambda: server.tool_player_use_skill(
                {"skill": "taunt", "object_id": OID,
                 "subskill": -1}), "subskill"),
            (lambda: server.tool_player_use_skill(
                {"skill": "taunt", "object_id": OID,
                 "subskill": 256}), "subskill"),
            (lambda: server.tool_player_use_feat(
                {"feat": "disarm", "object_id": OID,
                 "subfeat": "x"}), "subfeat"),
            (lambda: server.tool_player_use_feat(
                {"feat": "disarm", "object_id": OID,
                 "subfeat": True}), "subfeat"),
            (lambda: server.tool_player_use_feat(
                {"feat": "disarm", "object_id": OID,
                 "subfeat": -1}), "subfeat"),
            (lambda: server.tool_player_use_feat(
                {"feat": "disarm", "object_id": OID,
                 "subfeat": 65536}), "subfeat"),
            (lambda: server.tool_player_use_skill(
                {"skill": "search",
                 "object_id": OBJECT_INVALID, "x": True}), "x"),
            (lambda: server.tool_player_use_skill(
                {"skill": "search",
                 "object_id": OBJECT_INVALID,
                 "y": math.nan}), "y"),
            (lambda: server.tool_player_use_skill(
                {"skill": "search",
                 "object_id": OBJECT_INVALID,
                 "z": math.inf}), "z"),
            (lambda: server.tool_player_use_skill(
                {"skill": "search",
                 "object_id": OBJECT_INVALID,
                 "x": "east"}), "x"),
            (lambda: server.tool_player_use_skill(
                {"skill": "search",
                 "object_id": OBJECT_INVALID,
                 "x": 1e100}), "x"),
            (lambda: server.tool_player_use_skill(
                {"skill": "taunt", "object_id": OID,
                 "timeout": math.nan}), "timeout"),
            (lambda: server.tool_player_use_feat(
                {"feat": "knockdown", "object_id": OID,
                 "timeout": math.inf}), "timeout"),
            (lambda: server.tool_player_unlock(
                {"object_id": OID, "timeout": -1}), "timeout"),
            (lambda: server.tool_player_lock(
                {"object_id": OID, "timeout": 61}), "timeout"),
            (lambda: server.tool_player_use_skill(
                {"skill": "taunt", "object_id": OID,
                 "timeout": "soon"}), "timeout"),
            (lambda: server.tool_player_use_feat(
                {"feat": "knockdown", "object_id": OID,
                 "timeout": True}), "timeout"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": "stealth", "timeout": 60.1}),
             "timeout"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": "counterspell"}), "object_id"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": "stealth", "object_id": OID}),
             "object_id"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": 13}), "mode"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": -1}), "mode"),
            (lambda: server.tool_player_toggle_mode(
                {"mode": "1"}), "mode"),
        ]
        for call, needle in bad_calls:
            expect_raises(call, "tool bad %s" % needle,
                          exc=server.ToolError, needle=needle)
        check(stub.calls == [], stub.calls)

        # Typoed extra keys refuse at dispatch, pre-handler.
        resp = server._handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "player_use_skill",
                       "arguments": {"skill": "taunt",
                                     "object_id": OID,
                                     "objectid": OID}}})
        check(resp["error"]["code"] == -32602, resp)
        check("unknown argument" in resp["error"]["message"],
              resp)
        check(stub.calls == [], stub.calls)

        # Valid forms pass through exact; timeout=0 stays
        # 0, timeout=60 stays 60, sub-ids and z forwarded.
        server.tool_player_unlock(
            {"object_id": OID, "timeout": 0})
        check(stub.calls[-1] == (
            "unlock", (OID,), {"timeout": 0.0}), stub.calls[-1])
        server.tool_player_lock({"object_id": OID, "timeout": 60})
        check(stub.calls[-1] == (
            "lock", (OID,), {"timeout": 60.0}), stub.calls[-1])
        server.tool_player_use_skill(
            {"skill": "taunt", "object_id": OID, "subskill": 7,
             "x": 1.5, "y": 2, "z": 3.25, "timeout": 0})
        check(stub.calls[-1] == (
            "use_skill", (18, OID, 7, (1.5, 2.0, 3.25)),
            {"timeout": 0.0}), stub.calls[-1])
        server.tool_player_use_skill(
            {"skill": "search", "object_id": OBJECT_INVALID,
             "timeout": 60})
        check(stub.calls[-1] == (
            "use_skill",
            (14, OBJECT_INVALID, 0, (0.0, 0.0, 0.0)),
            {"timeout": 60.0}), stub.calls[-1])
        server.tool_player_use_feat(
            {"feat": "disarm", "object_id": OID,
             "subfeat": 0x1234, "timeout": 60})
        check(stub.calls[-1] == (
            "use_feat", (9, OID, 0x1234),
            {"timeout": 60.0}), stub.calls[-1])
        server.tool_player_toggle_mode(
            {"mode": "stealth", "timeout": 0})
        check(stub.calls[-1] == (
            "toggle", (1, None), {"timeout": 0.0}),
            stub.calls[-1])
        server.tool_player_toggle_mode(
            {"mode": "counterspell", "object_id": OID,
             "timeout": 60})
        check(stub.calls[-1] == (
            "toggle", (5, OID), {"timeout": 60.0}),
            stub.calls[-1])
        # Numeric-string oid and position spellings that
        # the tool layer documents as accepted stay exact.
        server.tool_player_lock({"object_id": str(OID)})
        check(stub.calls[-1][1] == (OID,), stub.calls[-1])
        server.tool_player_use_skill(
            {"skill": 18, "object_id": OID, "x": "1.5"})
        check(stub.calls[-1][1] == (18, OID, 0, (1.5, 0.0, 0.0)),
              stub.calls[-1])
        # Every name mapping exact.
        for name, want in sorted(server._MODE_NAMES.items()):
            args = {"mode": name}
            if want == MODE_COUNTERSPELL:
                args["object_id"] = OID
            server.tool_player_toggle_mode(args)
            check(stub.calls[-1][1][0] == want,
                  "mode name %s" % name)
        for name, want in sorted(server._SKILL_NAMES.items()):
            server.tool_player_use_skill(
                {"skill": name, "object_id": OID})
            check(stub.calls[-1][1][0] == want,
                  "skill name %s" % name)
        for name, want in sorted(server._FEAT_NAMES.items()):
            server.tool_player_use_feat(
                {"feat": name, "object_id": OID})
            check(stub.calls[-1][1][0] == want,
                  "feat name %s" % name)
    finally:
        server.CTX.player = old_player

    print("test_missing_verbs: ok (%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
