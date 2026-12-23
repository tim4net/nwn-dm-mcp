#!/usr/bin/env python3
"""Level-up confirmation surface (#19 desk pin, #562 audit).

Levels apply with no (1D, 01) Confirmation observed in
either proven run, so the verdict surface must never
over-claim: no-verdict is not failure, applied state is
never read by this call (the persisted .bic LvlStatList
is ground truth), and a verdict frame is only a verdict
for the phase that could have produced it.

Gaps pinned here, all in PlayerSession.level_up / the
player_level_up tool text:

- A CanLevelUp()-false Begin is answered with a failure
  Confirmation (1D, 02) instead of a Begin reply, but
  the wait only looked for minor 0x04, so that denial
  was misreported as no-begin-reply / confirmation None
  after burning the whole Begin wait.
- The verdict scan covered every event since the Begin
  request, so a 0x01/0x02 arriving before the submission
  went out could be misattributed as the submission
  verdict, and when both minors appeared the LAST one
  won instead of the first verdict.
- The tool text dropped the confirmation field and
  never said no-verdict is not failure, so a caller
  could read a silent-but-applied level-up as a failure
  and resubmit.

Audit-hardened (#562): every verdict goes through
check() / check_eq() / check_raises() with an explicit
counter, so the verdict survives python3 -O (bare
asserts vanish there and the old PASS print was
unconditional); an AST self-check pins zero bare
asserts in this file. Result dicts are pinned in full
(every key, events minors/bodies/order, elapsed range)
instead of by subset, and queued wire bytes are
golden-pinned on every leg (exact Begin and submission
bytes; no submission on any no-submit outcome). Server
frames are injected deterministically when the Begin /
submission is queued -- no feed threads, no sleeps
racing a phase boundary -- covering stray-verdict
ordering both ways, LevelUpButtonOn / unrelated-minor
noise, non-empty verdict bodies, empty/short/long Begin
bodies, pre-existing-event mark isolation, and repeat
calls on one session. The missing outcomes are covered:
no-begin-reply silence, class-not-offered bit-clear,
empty-mask and out-of-mask ids, timeout validation,
builder refusal and not-in-world refusal with an empty
queue. Recorder direction/major filtering, body
slicing, batched payloads, and truncated tails are
pinned directly. Tool legs use an arg-capturing fake
with complete result dicts and exact full-text pins per
outcome plus validator and error-mapping legs, and the
registry surface (handler, required, properties,
description contract) is pinned exactly.

Residuals pinned as-is, not endorsed: a verdict frame
with a non-empty body still counts (the minor is the
flag), an empty Begin body proceeds to submission with
offered/class_offered None, and the recorder keeps any
0x1D minor, not only 01/02/03/04.

Run: python3 tests/test_levelup_confirmation_surface.py
Also under -O: same verdict, same check count.
"""
import ast
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import build_message  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

CHECKS = [0]
BEGIN = b"p\x1d\x04"
# Golden submission bytes (1D, 00), class 10 / hit die 4,
# all other choices default: 53 bytes, header + class +
# hit die + 44 zero bytes of default fields.
SUB_10_4 = bytes.fromhex(
    "701d00340000000a04" + "00" * 44)
OFFERED_FF5F = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11,
                12, 14]
RESULT_KEYS = {
    "outcome", "confirmation", "phase",
    "submission_sent", "verdict_minor", "applied",
    "begin_reply", "offered_classes", "class_offered",
    "events", "elapsed_s"}


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def check_raises(exc_type, fn, label, needle=None):
    CHECKS[0] += 1
    try:
        fn()
    except exc_type as exc:
        if needle is not None:
            check(needle in str(exc),
                  label + " message names " + needle)
        return exc
    raise AssertionError(
        "check failed: %s did not raise %s"
        % (label, exc_type.__name__))


def s2c(major, minor, body=b""):
    m = build_message(major, minor, body)
    return b"P" + m[1:]


def submission(class_id, hit_die):
    return (bytes.fromhex("701d0034000000")
            + bytes([class_id, hit_die]) + b"\x00" * 44)


class ScriptedQueue:
    """Raw queue that injects server frames into the
    session recorder at the exact moment a chosen queued
    frame goes out: put index 0 is the Begin request,
    put index 1 the submission, and so on. Deterministic
    phase attribution with no feed threads."""

    def __init__(self, plan):
        self.items = []
        self.plan = plan
        self.session = None

    def put(self, item):
        index = len(self.items)
        self.items.append(item)
        for payload in self.plan.get(index, []):
            self.session._record_levelup(payload)


def session(plan=None):
    s = PlayerSession()
    s.state = "in-world"
    s._raw_queue = ScriptedQueue(plan or {})
    s._raw_queue.session = s
    check_eq(s.levelup_events, [],
             "fresh session has no levelup events")
    return s


def pin_events(events, want, label, t0):
    check_eq([(e["minor"], e["body"]) for e in events],
             want, label + " events minors/bodies/order")
    for e in events:
        check_eq(set(e), {"minor", "body", "at"},
                 label + " event keys")
        check(isinstance(e["at"], float)
              and t0 - 1.0 <= e["at"] <= time.time() + 1.0,
              label + " event timestamp in window")


def pin_result(res, want, want_events, label, t0,
               elapsed_lo=0.0, elapsed_hi=2.0):
    check_eq(set(res), RESULT_KEYS, label + " result keys")
    for key, value in want.items():
        check_eq(res[key], value, label + " " + key)
    pin_events(res["events"], want_events, label, t0)
    check(isinstance(res["elapsed_s"], float)
          and elapsed_lo <= res["elapsed_s"] <= elapsed_hi,
          label + " elapsed_s in [%s, %s], got %r"
          % (elapsed_lo, elapsed_hi, res["elapsed_s"]))


def want(outcome, confirmation, phase, sent, verdict,
         begin_reply, offered, class_offered):
    return {"outcome": outcome,
            "confirmation": confirmation,
            "phase": phase,
            "submission_sent": sent,
            "verdict_minor": verdict,
            "applied": None,
            "begin_reply": begin_reply,
            "offered_classes": offered,
            "class_offered": class_offered}


FF5F = bytes.fromhex("ff5f")


def session_legs():
    # Begin denied: (1D, 02) instead of a Begin reply is
    # a denial, not no-begin-reply; no submission queued.
    s = session({0: [s2c(0x1D, 0x02)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("denied", "failure", "begin",
                         False, 0x02, None, None, None),
               [(0x02, b"")], "begin-denied", t0)
    check_eq(s._raw_queue.items, [BEGIN],
             "begin-denied queue is Begin only")

    # Deny recorded before the Begin reply in the same
    # window: the scan meets the denial first.
    s = session({0: [s2c(0x1D, 0x02), s2c(0x1D, 0x04, FF5F)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("denied", "failure", "begin",
                         False, 0x02, None, None, None),
               [(0x02, b""), (0x04, FF5F)],
               "deny-before-begin-reply", t0)
    check_eq(s._raw_queue.items, [BEGIN],
             "deny-before-begin-reply queue")

    # A stray success during the Begin wait is not the
    # submission verdict: Begin reply + stray 0x01, then
    # silence, is no-verdict, not confirmed.
    s = session({0: [s2c(0x1D, 0x01), s2c(0x1D, 0x04, FF5F)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=0.6)
    pin_result(res, want("no-verdict", None, "submission",
                         True, None, FF5F, OFFERED_FF5F,
                         True),
               [(0x01, b""), (0x04, FF5F)],
               "stray-success-then-silence", t0,
               elapsed_lo=0.5)
    check_eq(s._raw_queue.items, [BEGIN, SUB_10_4],
             "stray-success queue exact bytes")

    # A stray deny after the Begin reply but before the
    # submission likewise cannot judge the submission.
    s = session({0: [s2c(0x1D, 0x04, FF5F), s2c(0x1D, 0x02)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=0.6)
    pin_result(res, want("no-verdict", None, "submission",
                         True, None, FF5F, OFFERED_FF5F,
                         True),
               [(0x04, FF5F), (0x02, b"")],
               "stray-deny-then-silence", t0,
               elapsed_lo=0.5)
    check_eq(s._raw_queue.items, [BEGIN, SUB_10_4],
             "stray-deny queue exact bytes")

    # First verdict after the submission wins, even if
    # the opposite minor follows in the same window.
    s = session({0: [s2c(0x1D, 0x04, FF5F)],
                 1: [s2c(0x1D, 0x02), s2c(0x1D, 0x01)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("denied", "failure", "submission",
                         True, 0x02, FF5F, OFFERED_FF5F,
                         True),
               [(0x04, FF5F), (0x02, b""), (0x01, b"")],
               "submission-denied-first-wins", t0)
    check_eq(s._raw_queue.items, [BEGIN, SUB_10_4],
             "submission-denied queue exact bytes")

    # Confirmed still confirms, applied stays None: the
    # wire verdict is not a persisted-state read. A deny
    # recorded after the success does not flip it.
    s = session({0: [s2c(0x1D, 0x04, FF5F)],
                 1: [s2c(0x1D, 0x01), s2c(0x1D, 0x02)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01, FF5F,
                         OFFERED_FF5F, True),
               [(0x04, FF5F), (0x01, b""), (0x02, b"")],
               "confirmed-first-wins", t0)
    check_eq(s._raw_queue.items, [BEGIN, SUB_10_4],
             "confirmed queue exact bytes")

    # Noise minors (LevelUpButtonOn 0x03, unrelated
    # 0x00/0x05) in both phases change nothing, and a
    # verdict with a non-empty body still counts: the
    # minor is the flag (residual, pinned as-is).
    s = session({0: [s2c(0x1D, 0x03), s2c(0x1D, 0x00, b"n"),
                     s2c(0x1D, 0x04, FF5F), s2c(0x1D, 0x05)],
                 1: [s2c(0x1D, 0x03),
                     s2c(0x1D, 0x01, b"xyz")]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01, FF5F,
                         OFFERED_FF5F, True),
               [(0x03, b""), (0x00, b"n"), (0x04, FF5F),
                (0x05, b""), (0x03, b""), (0x01, b"xyz")],
               "noise-and-nonempty-verdict", t0)
    check_eq(s._raw_queue.items, [BEGIN, SUB_10_4],
             "noise queue exact bytes")

    # Silence: no Begin reply, no submission ever.
    s = session()
    t0 = time.time()
    res = s.level_up(10, 4, timeout=0.35)
    pin_result(res, want("no-begin-reply", None, None,
                         False, None, None, None, None),
               [], "no-begin-reply", t0, elapsed_lo=0.3)
    check_eq(s._raw_queue.items, [BEGIN],
             "no-begin-reply queue is Begin only")

    # Class-not-offered: ff5f covers class 13 and its
    # bit is clear, so nothing is submitted.
    s = session({0: [s2c(0x1D, 0x04, FF5F)]})
    t0 = time.time()
    res = s.level_up(13, 4, timeout=5.0)
    pin_result(res, want("class-not-offered", None,
                         "begin", False, None, FF5F,
                         OFFERED_FF5F, False),
               [(0x04, FF5F)], "class-not-offered", t0)
    check_eq(s._raw_queue.items, [BEGIN],
             "class-not-offered queue is Begin only")

    # Empty Begin body: offered/class_offered None and
    # the submission still goes out (residual).
    s = session({0: [s2c(0x1D, 0x04, b"")],
                 1: [s2c(0x1D, 0x01)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01, b"",
                         None, None),
               [(0x04, b""), (0x01, b"")],
               "empty-begin-body", t0)
    check_eq(s._raw_queue.items, [BEGIN, SUB_10_4],
             "empty-begin-body queue exact bytes")

    # Short Begin body not covering the class: no gate
    # is claimed, submission proceeds.
    s = session({0: [s2c(0x1D, 0x04, b"\xff")],
                 1: [s2c(0x1D, 0x01)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01, b"\xff",
                         list(range(8)), None),
               [(0x04, b"\xff"), (0x01, b"")],
               "short-begin-body", t0)
    check_eq(s._raw_queue.items, [BEGIN, SUB_10_4],
             "short-begin-body queue exact bytes")

    # Long Begin body: trailing zero bytes add no
    # offered classes.
    long_body = bytes.fromhex("ff5f0000")
    s = session({0: [s2c(0x1D, 0x04, long_body)],
                 1: [s2c(0x1D, 0x01)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01,
                         long_body, OFFERED_FF5F, True),
               [(0x04, long_body), (0x01, b"")],
               "long-begin-body", t0)
    check_eq(s._raw_queue.items, [BEGIN, SUB_10_4],
             "long-begin-body queue exact bytes")

    # Out-of-mask prestige id past a short mask is not
    # gated and submits with its own class byte.
    s = session({0: [s2c(0x1D, 0x04, FF5F)],
                 1: [s2c(0x1D, 0x01)]})
    t0 = time.time()
    res = s.level_up(40, 6, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01, FF5F,
                         OFFERED_FF5F, None),
               [(0x04, FF5F), (0x01, b"")],
               "out-of-mask-class", t0)
    check_eq(s._raw_queue.items,
             [BEGIN, submission(40, 6)],
             "out-of-mask queue exact bytes")

    # A second identity end to end: class 0 / hit die 1
    # with a one-class mask, and class 14 / hit die 12.
    s = session({0: [s2c(0x1D, 0x04, b"\x01")],
                 1: [s2c(0x1D, 0x01)]})
    t0 = time.time()
    res = s.level_up(0, 1, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01, b"\x01",
                         [0], True),
               [(0x04, b"\x01"), (0x01, b"")],
               "class-0-identity", t0)
    check_eq(s._raw_queue.items,
             [BEGIN, submission(0, 1)],
             "class-0 queue exact bytes")

    s = session({0: [s2c(0x1D, 0x04, FF5F)],
                 1: [s2c(0x1D, 0x02)]})
    t0 = time.time()
    res = s.level_up(14, 12, timeout=5.0)
    pin_result(res, want("denied", "failure", "submission",
                         True, 0x02, FF5F, OFFERED_FF5F,
                         True),
               [(0x04, FF5F), (0x02, b"")],
               "class-14-identity", t0)
    check_eq(s._raw_queue.items,
             [BEGIN, submission(14, 12)],
             "class-14 queue exact bytes")

    # Mark isolation: Begin reply + verdict recorded
    # before the call judge nothing in it.
    s = session()
    s._record_levelup(s2c(0x1D, 0x04, FF5F))
    s._record_levelup(s2c(0x1D, 0x01))
    check_eq(len(s.levelup_events), 2,
             "pre-existing events recorded")
    t0 = time.time()
    res = s.level_up(10, 4, timeout=0.35)
    pin_result(res, want("no-begin-reply", None, None,
                         False, None, None, None, None),
               [], "pre-existing-events-isolated", t0,
               elapsed_lo=0.3)
    check_eq(s._raw_queue.items, [BEGIN],
             "pre-existing queue is Begin only")

    # Repeat calls on one session: a confirmed call, a
    # silent call that must not reuse the stale verdict,
    # then a fresh confirmed call.
    s = session({0: [s2c(0x1D, 0x04, FF5F)],
                 1: [s2c(0x1D, 0x01)],
                 3: [s2c(0x1D, 0x04, FF5F)],
                 4: [s2c(0x1D, 0x01)]})
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01, FF5F,
                         OFFERED_FF5F, True),
               [(0x04, FF5F), (0x01, b"")],
               "repeat-call-first", t0)
    t0 = time.time()
    res = s.level_up(10, 4, timeout=0.35)
    pin_result(res, want("no-begin-reply", None, None,
                         False, None, None, None, None),
               [], "repeat-call-stale-not-reused", t0,
               elapsed_lo=0.3)
    t0 = time.time()
    res = s.level_up(10, 4, timeout=5.0)
    pin_result(res, want("confirmed", "success",
                         "submission", True, 0x01, FF5F,
                         OFFERED_FF5F, True),
               [(0x04, FF5F), (0x01, b"")],
               "repeat-call-third", t0)
    check_eq(s._raw_queue.items,
             [BEGIN, SUB_10_4, BEGIN, BEGIN, SUB_10_4],
             "repeat-call queue exact bytes")


def refusal_legs():
    # Timeout validation lands before any wire traffic.
    for bad in (True, 0, -1, math.nan, math.inf, "5",
                None):
        s = session()
        check_raises(
            ValueError,
            lambda s=s, bad=bad: s.level_up(
                10, 4, timeout=bad),
            "timeout %r refused" % (bad,),
            needle="level_up timeout must be a positive "
                   "finite number")
        check_eq(s._raw_queue.items, [],
                 "timeout %r queue empty" % (bad,))

    # Builder refusals also land before Begin.
    for label, kwargs in (
            ("class 256", {"class_id": 256}),
            ("hit die -1", {"hit_die": -1}),
            ("skill row 32",
             {"skill_changes": {32: 1}})):
        s = session()
        args = {"class_id": 10, "hit_die": 4}
        args.update(kwargs)
        check_raises(
            ValueError,
            lambda s=s, args=args: s.level_up(**args),
            "builder refusal " + label)
        check_eq(s._raw_queue.items, [],
                 "builder refusal " + label + " queue empty")

    # Not in world: SessionError, nothing queued.
    s = session()
    s.state = "disconnected"
    check_raises(SessionError, lambda: s.level_up(10, 4),
                 "not-in-world refused",
                 needle="cannot level up while session "
                        "is disconnected")
    check_eq(s._raw_queue.items, [],
             "not-in-world queue empty")


def recorder_legs():
    t0 = time.time()
    cases = [
        ("client-direction",
         build_message(0x1D, 0x04, b"\xff\x5f"), []),
        ("wrong-major", s2c(0x1C, 0x04, b"\xff\x5f"), []),
        ("batched",
         s2c(0x1D, 0x04, FF5F) + s2c(0x1D, 0x01, b"ab")
         + s2c(0x1D, 0x03),
         [(0x04, FF5F), (0x01, b"ab"), (0x03, b"")]),
        ("truncated-body",
         s2c(0x1D, 0x04, FF5F)[:8], []),
        ("truncated-header",
         s2c(0x1D, 0x04, b"x")[:4], []),
        ("empty-payload", b"", []),
        ("garbage", b"xyz", []),
        ("body-slice-exact",
         s2c(0x1D, 0x04, bytes(range(16))),
         [(0x04, bytes(range(16)))]),
    ]
    for label, payload, want_events in cases:
        s = session()
        s._record_levelup(payload)
        pin_events(s.levelup_events, want_events,
                   "recorder " + label, t0)


def full_result(outcome, confirmation, phase, sent,
                verdict, begin_reply, offered,
                class_offered, minors, elapsed):
    return {"outcome": outcome,
            "confirmation": confirmation,
            "phase": phase,
            "submission_sent": sent,
            "verdict_minor": verdict,
            "applied": None,
            "begin_reply": begin_reply,
            "offered_classes": offered,
            "class_offered": class_offered,
            "events": [{"minor": m, "body": b"",
                        "at": 0.0} for m in minors],
            "elapsed_s": elapsed}


WIRE_FLOW = (
    "Wire flow: (1D, 04) Begin -> server Begin "
    "reply -> (1D, 00) submission -> (1D, 01) "
    "Confirmation / (1D, 02) Deny. See PLAYER.md, "
    "Level-up, and "
    "docs/levelup-confirmation-witness.md.")
BEGIN_LINE = (
    "Begin reply (1D, 04): 2 bytes, offered classes "
    "[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14], "
    "class_offered True, raw ff5f")


def tool_legs():
    cases = [
        ("confirmed",
         full_result("confirmed", "success",
                     "submission", True, 0x01, FF5F,
                     OFFERED_FF5F, True, [0x04, 0x01],
                     0.2),
         "Level-up verdict: confirmed (0.2 s).\n"
         "Confirmation: success (answered the "
         "submission); submission sent: True; applied: "
         "unknown (this call does not read persisted "
         "state).\n" + BEGIN_LINE + "\n"
         "Level-up family messages seen: 0x04, 0x01.\n"
         + WIRE_FLOW),
        ("denied-submission",
         full_result("denied", "failure", "submission",
                     True, 0x02, FF5F, OFFERED_FF5F,
                     True, [0x04, 0x02], 0.3),
         "Level-up verdict: denied (0.3 s).\n"
         "Confirmation: failure (answered the "
         "submission); submission sent: True; applied: "
         "unknown (this call does not read persisted "
         "state).\n" + BEGIN_LINE + "\n"
         "Level-up family messages seen: 0x04, 0x02.\n"
         + WIRE_FLOW),
        ("denied-begin",
         full_result("denied", "failure", "begin",
                     False, 0x02, None, None, None,
                     [0x02], 0.1),
         "Level-up verdict: denied (0.1 s).\n"
         "Confirmation: failure (answered the begin); "
         "submission sent: False; applied: unknown "
         "(this call does not read persisted state).\n"
         "Begin reply (1D, 04): none - the Begin "
         "itself was denied (1D, 02); no submission "
         "was sent.\n"
         "Level-up family messages seen: 0x02.\n"
         + WIRE_FLOW),
        ("no-verdict",
         full_result("no-verdict", None, "submission",
                     True, None, FF5F, OFFERED_FF5F,
                     True, [0x04], 1.5),
         "Level-up verdict: no-verdict (1.5 s).\n"
         "Confirmation: none (answered the "
         "submission); submission sent: True; applied: "
         "unknown (this call does not read persisted "
         "state).\n" + BEGIN_LINE + "\n"
         "Level-up family messages seen: 0x04.\n"
         "No-verdict is not failure (#19): both "
         "proven level-ups applied with NO (1D, 01) "
         "Confirmation on the wire. Ground truth is "
         "the persisted .bic LvlStatList - check it "
         "before resubmitting, or a silent-but-applied "
         "level can be taken twice.\n" + WIRE_FLOW),
        ("no-begin-reply",
         full_result("no-begin-reply", None, None,
                     False, None, None, None, None,
                     [], 5.0),
         "Level-up verdict: no-begin-reply (5.0 s).\n"
         "Confirmation: none; submission sent: False; "
         "applied: unknown (this call does not read "
         "persisted state).\n"
         "Begin reply (1D, 04): none arrived; no "
         "submission was sent.\n"
         "Level-up family messages seen: none.\n"
         + WIRE_FLOW),
        ("class-not-offered",
         full_result("class-not-offered", None,
                     "begin", False, None, FF5F,
                     OFFERED_FF5F, False, [0x04], 0.1),
         "Level-up verdict: class-not-offered "
         "(0.1 s).\n"
         "Confirmation: none (answered the begin); "
         "submission sent: False; applied: unknown "
         "(this call does not read persisted state).\n"
         "Begin reply (1D, 04): 2 bytes, offered "
         "classes [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, "
         "11, 12, 14], class_offered False, raw "
         "ff5f\n"
         "Level-up family messages seen: 0x04.\n"
         + WIRE_FLOW),
    ]

    class FakePlayer:
        def __init__(self, result=None, exc=None):
            self.result = result
            self.exc = exc
            self.calls = []

        def level_up(self, *a, **kw):
            self.calls.append((a, kw))
            if self.exc is not None:
                raise self.exc
            return self.result

    old = server.CTX.player
    try:
        for label, result, text in cases:
            fake = FakePlayer(result=result)
            server.CTX.player = fake
            out = server.tool_player_level_up(
                {"class_id": 10, "hit_die": 4})
            check_eq(out, {"content": [
                {"type": "text", "text": text}],
                "isError": False},
                "tool " + label + " exact output")
            check_eq(fake.calls, [((10, 4), {
                "skill_changes": None,
                "skill_points_remaining": 0,
                "feats": [],
                "spells_added": None,
                "spells_removed": None,
                "ability_gain": None,
                "familiar_type": 0,
                "familiar_name": "",
                "companion_type": 0,
                "companion_name": "",
                "domains": None,
                "school": None,
                "timeout": 20.0})],
                "tool " + label + " default forwarding")

        # Full forwarding: every choice, names stripped
        # at the ends, internal spaces kept.
        fake = FakePlayer(result=cases[0][1])
        server.CTX.player = fake
        server.tool_player_level_up({
            "class_id": 10, "hit_die": 4,
            "ability_gain": 2,
            "skill_changes": {"3": 2, "0": -1},
            "skill_points_remaining": 8,
            "feats": [10, 23],
            "spells_added": {"1": [66, 417]},
            "spells_removed": {"0": [5]},
            "familiar_type": 6,
            "familiar_name": "  Pip Squeak  ",
            "companion_type": 3,
            "companion_name": " Limarik ",
            "domains": [1, 2], "school": 3,
            "timeout": 7})
        check_eq(fake.calls, [((10, 4), {
            "skill_changes": {3: 2, 0: -1},
            "skill_points_remaining": 8,
            "feats": [10, 23],
            "spells_added": {1: [66, 417]},
            "spells_removed": {0: [5]},
            "ability_gain": 2,
            "familiar_type": 6,
            "familiar_name": "Pip Squeak",
            "companion_type": 3,
            "companion_name": "Limarik",
            "domains": [1, 2],
            "school": 3,
            "timeout": 7.0})],
            "tool full forwarding")

        # Validators refuse before the session is touched.
        fake = FakePlayer(result=cases[0][1])
        server.CTX.player = fake
        for label, args, needle in (
                ("missing class", {"hit_die": 4},
                 "'class_id' must be an integer 0..255"),
                ("bool class",
                 {"class_id": True, "hit_die": 4},
                 "'class_id' must be an integer"),
                ("class 256",
                 {"class_id": 256, "hit_die": 4},
                 "'class_id' must be an integer 0..255"),
                ("domains short",
                 {"class_id": 10, "hit_die": 4,
                  "domains": [1]},
                 "'domains' must be [domain1, domain2]"),
                ("feats string",
                 {"class_id": 10, "hit_die": 4,
                  "feats": "12"},
                 "'feats' must be a list of feat ids"),
                ("negative timeout",
                 {"class_id": 10, "hit_die": 4,
                  "timeout": -1},
                 "timeout must be a finite number"),
                ("familiar name int",
                 {"class_id": 10, "hit_die": 4,
                  "familiar_name": 5},
                 "'familiar_name' must be a string")):
            check_raises(
                server.ToolError,
                lambda args=args:
                    server.tool_player_level_up(args),
                "tool validator " + label, needle=needle)
        check_eq(fake.calls, [],
                 "tool validators never reach session")

        # Error mapping: SessionError verbatim, builder
        # ValueError wrapped.
        server.CTX.player = FakePlayer(exc=SessionError(
            "cannot level up while session is "
            "disconnected"))
        check_raises(
            server.ToolError,
            lambda: server.tool_player_level_up(
                {"class_id": 10, "hit_die": 4}),
            "tool SessionError mapping",
            needle="cannot level up while session is "
                   "disconnected")
        server.CTX.player = FakePlayer(exc=ValueError(
            "class_id must be a byte 0..255, got 256"))
        check_raises(
            server.ToolError,
            lambda: server.tool_player_level_up(
                {"class_id": 10, "hit_die": 4}),
            "tool ValueError mapping",
            needle="invalid level-up submission: "
                   "class_id must be a byte")
    finally:
        server.CTX.player = old
    check(server.CTX.player is old,
          "tool legs restore CTX.player")


def registry_legs():
    entries = [t for t in server.TOOLS
               if t["name"] == "player_level_up"]
    check_eq(len(entries), 1,
             "exactly one player_level_up registry entry")
    entry = entries[0]
    check_eq(set(entry),
             {"name", "description", "inputSchema",
              "handler"},
             "registry entry keys")
    check(entry["handler"] is server.tool_player_level_up,
          "registry handler identity")
    check_eq(entry["inputSchema"]["type"], "object",
             "registry schema type")
    check_eq(entry["inputSchema"]["required"],
             ["class_id", "hit_die"],
             "registry required")
    check_eq(entry["inputSchema"]["properties"], {
        "class_id": {"type": "integer"},
        "hit_die": {"type": "integer"},
        "ability_gain": {"type": ["integer", "null"]},
        "skill_changes": {"type": "object"},
        "skill_points_remaining": {"type": "integer"},
        "feats": {"type": "array",
                  "items": {"type": "integer"}},
        "spells_added": {"type": "object"},
        "spells_removed": {"type": "object"},
        "familiar_type": {"type": "integer"},
        "familiar_name": server._STR,
        "companion_type": {"type": "integer"},
        "companion_name": server._STR,
        "domains": {"type": ["array", "null"],
                    "items": {"type": "integer"}},
        "school": {"type": ["integer", "null"]},
        "timeout": {"type": "number"}},
        "registry properties exact")
    check_eq(len(entry["inputSchema"]["properties"]), 15,
             "registry fifteen properties")
    for needle in ("No-verdict is not failure (#19)",
                   ".bic LvlStatList is ground truth",
                   "applied state is never read",
                   "(1D, 04)", "(1D, 00)", "(1D, 01)",
                   "(1D, 02)"):
        check(needle in entry["description"],
              "registry description names " + needle)


def main():
    # Zero bare asserts: the verdict must survive -O.
    with open(os.path.realpath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts in file")
    check_eq(len(SUB_10_4), 53, "golden submission length")
    check_eq(submission(10, 4), SUB_10_4,
             "golden submission construction")

    session_legs()
    refusal_legs()
    recorder_legs()
    tool_legs()
    registry_legs()

    print("test_levelup_confirmation_surface: PASS "
          "(%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
