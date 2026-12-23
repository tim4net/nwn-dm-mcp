#!/usr/bin/env python3
"""Hostile feat/skill witness surface (#282 desk pin).

Rows: knockdown (feat 23) / disarm (feat 9) and taunt
(skill 18); the id-to-row mapping is pinned below
against protocol.FEAT_* / SKILL_* so the docstring
claim is a check, not prose. Wire forms are pinned
(UseFeat 6/06, UseSkill 6/07) and the queue witness
exists, but it returned on the FIRST (5, 1) action
record naming the target -- before the combat round
resolves -- so the effect traffic the flip needs
(feedback, (18, x) combat minors, target entry change,
a disarmed weapon appearing) landed after the result
and was unattributable, and a taunt refusal feedback
id 0 read the same as silence. Major-18 minors other
than 0x0B were not recorded at all.

This pin: use_feat_witnessed / use_skill_witnessed wait
the full effect window and bracket it (target entry
before/records/after, appeared/disappeared oids, new
server texts with feedback ids, new chat, major-18
census delta, Delete totals), and the session retains
a bounded major-18 census on perception.

Audit-hardened (#560): every verdict goes through
check() / check_eq() / check_raises() with an explicit
counter, so the verdict survives python3 -O (bare
asserts vanish there and the old PASS print was
unconditional); an AST self-check pins zero bare
asserts in this file. Census samples, witness results,
entry summaries, texts, and chat are pinned exactly
(key sets and values; ages/elapsed range-checked)
instead of by subset. Queue bytes are golden-pinned
per leg. Queue/effect legs are wire-driven through
_handle_data_payload (mask-0x42 action record, entry
refresh, appeared entry, standalone Delete, chat,
feedback) -- nothing is hand-inserted into the stream
or event deque. Feat/skill x success/refusal matrix,
wrong-target, other-actor, and pre-window
contamination legs must not witness. Census duplicate
/ third-minor / non-major-18 / cap-eviction /
body-truncation legs pin the retained bound. Builder
and session validator refusals pin messages and an
empty queue. Timer legs are joined with error capture
and elapsed carries an upper bound.

Residuals pinned as-is so a change is a visible diff,
not endorsed as contract: _effect_witnessed does not
validate timeout before send (a string timeout queues
the frame then raises TypeError; negative and bool
timeouts are accepted and return at once / after 1 s),
and a non-int target raises a bare TypeError from mask
arithmetic before queueing. Short (18, 0x0B) bodies
still count as server texts with empty text.

Run: python3 tests/test_hostile_feat_skill_witness_surface.py
Also under -O: same verdict, same check count.
"""
import ast
import os
import queue
import struct
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    FEAT_DISARM, FEAT_KNOCKDOWN, SKILL_TAUNT,
    build_input_use_feat, build_input_use_skill)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

OWN = 0x7FFFFFDB
TARGET = 0x12345
OTHER = 0x12346
CHECKS = [0]

# Mask-0x07 position record for OWN (live fixture shape,
# tests/test_mode_toggle_witness_surface.py).
MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")
# Golden short talk chat frame (tests/test_chat_parse.py).
CHAT = bytes.fromhex(
    "50090119000000fbffff7f0b000000"
    "68656c6c6f20776f726c64")

WITNESS_LIMIT = (
    "target entry absent from the (5, 1) stream at "
    "baseline; only its appearance in the window can "
    "witness a target-state change, so a flat entry "
    "read does not distinguish refusal from an "
    "unwatched target")

RESULT_KEYS = {
    "witnessed", "witness", "elapsed_s",
    "effect_window_s", "target_entry_known",
    "witness_limit", "target_entry_before",
    "target_entry_after", "target_entry_records",
    "target_entry_records_truncated",
    "appeared_object_ids", "disappeared_object_ids",
    "server_texts_before", "server_texts_after",
    "server_texts_new", "chat_new", "major18_before",
    "major18_after", "major18_by_minor_new",
    "deletes_before", "deletes_after"}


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


def frame(maj, mino, body):
    return (bytes([0x50, maj, mino])
            + struct.pack("<I", 6 + len(body)) + body)


def entry_msg(oid, opaque="a1b2c3"):
    rec = (bytes([0x55, 0x05])
           + struct.pack("<I", oid | 0x80000000)
           + bytes([0x07, 0, 0, 0, 0, 0x0A, 0, 0x14])
           + bytes.fromhex(opaque)
           + bytes.fromhex("0000803f"))
    body = rec + b"\x00"
    return (bytes([0x50, 0x05, 0x01])
            + struct.pack("<I", 6 + len(body)) + body)


def action_frame(actor, target):
    rec = (bytes([0x55, 0x05])
           + struct.pack("<I", actor | 0x80000000)
           + bytes([0x42, 0, 0, 0, 0xD7])
           + struct.pack("<I", target | 0x80000000)
           + bytes.fromhex("ffffff1a000001"))
    body = rec + b"\x4a"
    return (bytes([0x50, 0x05, 0x01])
            + struct.pack("<I", 6 + len(body)) + body)


def delete_frame(oid):
    body = (bytes([0x44, 0x05])
            + struct.pack("<I", oid | 0x80000000)
            + b"\xb9")
    return (bytes([0x50, 0x05, 0x01])
            + struct.pack("<I", 6 + len(body)) + body)


def entry_summary(updates, opaque):
    return {
        "object_id": TARGET, "kind": "creature",
        "updates": updates, "position": [25.6, 51.2],
        "last_mask": 0x07,
        "position_opaque_hex": opaque,
        "ff_group_hex": None,
        "last_record_hex": (
            "55054523018007000000000a0014" + opaque
            + "0000803f")}


def drain(session):
    out = []
    while True:
        try:
            out.append(
                session._raw_queue.get_nowait().hex())
        except queue.Empty:
            return out


def fresh_world():
    session = PlayerSession()
    session.state = "in-world"
    session._pinned_own_oid = OWN
    session._handle_data_payload(MOVE_MID)
    session._handle_data_payload(entry_msg(TARGET))
    return session


def run_window(session, call, inject, timeout, label):
    errors = []

    def go():
        try:
            time.sleep(0.05)
            inject(session)
        except Exception as exc:  # surfaced below
            errors.append(repr(exc))

    thread = threading.Thread(target=go)
    thread.start()
    t0 = time.time()
    res = call(timeout)
    elapsed = time.time() - t0
    thread.join(timeout=5)
    check(not thread.is_alive(), label + " injector joined")
    check_eq(errors, [], label + " injector errors")
    check(elapsed >= timeout - 0.05,
          label + " waits the full effect window")
    check(elapsed < timeout + 0.5,
          label + " returns promptly after the window")
    check_eq(set(res), RESULT_KEYS, label + " result keys")
    check_eq(res["effect_window_s"], timeout,
             label + " effect window")
    check(timeout - 0.15 <= res["elapsed_s"]
          <= timeout + 0.5,
          label + " elapsed_s in window range")
    return res


def strip_witness(res, label):
    res = dict(res)
    res.pop("elapsed_s")
    witness = res.get("witness")
    if witness is not None:
        witness = dict(witness)
        age = witness.pop("age_s")
        check(isinstance(age, float) and 0.0 <= age <= 1.0,
              label + " witness age_s range")
        res["witness"] = witness
    return res


def base_result(**over):
    res = {
        "witnessed": False, "witness": None,
        "effect_window_s": 0.3,
        "target_entry_known": True,
        "witness_limit": None,
        "target_entry_before": entry_summary(1, "a1b2c3"),
        "target_entry_after": entry_summary(1, "a1b2c3"),
        "target_entry_records": [],
        "target_entry_records_truncated": False,
        "appeared_object_ids": [],
        "disappeared_object_ids": [],
        "server_texts_before": 0, "server_texts_after": 0,
        "server_texts_new": [], "chat_new": [],
        "major18_before": 0, "major18_after": 0,
        "major18_by_minor_new": {},
        "deletes_before": 0, "deletes_after": 0}
    res.update(over)
    return res


def witness_dict():
    return {
        "actor_oid": OWN, "mask": 0x42,
        "header_hex": "5005011d000000",
        "raw_hex": (
            "5005011d0000005505dbffffff42000000"
            "d745230180ffffff1a0000014a")}


def main():
    # AST self-check: no bare asserts anywhere.
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    check_eq([n for n in ast.walk(tree)
              if isinstance(n, ast.Assert)], [],
             "zero bare asserts in this file")

    # Id-to-row mapping pinned against protocol constants.
    check_eq((FEAT_KNOCKDOWN, FEAT_DISARM, SKILL_TAUNT),
             (23, 9, 18), "knockdown/disarm/taunt ids")

    # Builder goldens: exact queue wire forms.
    check_eq(build_input_use_feat(23, TARGET).hex(),
             "7006060f000000170000004523010000",
             "UseFeat knockdown golden")
    check_eq(build_input_use_feat(9, TARGET).hex(),
             "7006060f000000090000004523010000",
             "UseFeat disarm golden")
    check_eq(build_input_use_skill(18, TARGET).hex(),
             "70060719000000120045230100"
             "00000000000000000000000000",
             "UseSkill taunt golden")

    # Builder validator matrix.
    for label, fn, needle in [
            ("feat too big",
             lambda: build_input_use_feat(65536, TARGET),
             "feat_id must be a word 0..65535"),
            ("feat negative",
             lambda: build_input_use_feat(-1, TARGET),
             "feat_id must be a word 0..65535"),
            ("feat bool",
             lambda: build_input_use_feat(True, TARGET),
             "feat_id must be a word 0..65535"),
            ("feat str",
             lambda: build_input_use_feat("23", TARGET),
             "feat_id must be a word 0..65535"),
            ("subfeat too big",
             lambda: build_input_use_feat(
                 23, TARGET, subfeat=65536),
             "subfeat must be a word 0..65535"),
            ("feat module target",
             lambda: build_input_use_feat(23, 0),
             "not the module object"),
            ("feat module alias",
             lambda: build_input_use_feat(23, 0x80000000),
             "not the module object"),
            ("feat ground no position",
             lambda: build_input_use_feat(23, -1),
             "needs an explicit position"),
            ("feat targeted position",
             lambda: build_input_use_feat(
                 23, TARGET, position=(1, 2, 3)),
             "position rides only"),
            ("skill too big",
             lambda: build_input_use_skill(256, TARGET),
             "skill_id must be a byte 0..255"),
            ("skill negative",
             lambda: build_input_use_skill(-1, TARGET),
             "skill_id must be a byte 0..255"),
            ("skill bool",
             lambda: build_input_use_skill(True, TARGET),
             "skill_id must be a byte 0..255"),
            ("subskill too big",
             lambda: build_input_use_skill(
                 18, TARGET, subskill=256),
             "subskill must be a byte 0..255"),
            ("skill module target",
             lambda: build_input_use_skill(18, 0),
             "not the module object"),
            ("skill short position",
             lambda: build_input_use_skill(
                 18, TARGET, position=(1, 2)),
             "position must be [x, y, z]")]:
        check_raises(ValueError, fn, label, needle)
    # Ground forms canonicalise OBJECT_INVALID.
    check_eq(build_input_use_feat(
        23, -1, position=(1, 2, 3)).hex(),
        "7006061b000000170000000000007f"
        "0000803f000000400000404000",
        "ground UseFeat golden")
    check_eq(build_input_use_skill(18, -1).hex(),
             "7006071900000012000000007f"
             "00000000000000000000000000",
             "ground UseSkill golden")

    # Major-18 census: exact samples, duplicate minor,
    # third minor, non-major-18 frame not counted, and
    # the 0x0B leg records as a server text.
    s = PlayerSession()
    s._handle_data_payload(frame(0x12, 0x02, b"\x01\x02\x03\x00"))
    s._handle_data_payload(frame(0x12, 0x0B, b"\x00\x00\x00"))
    s._handle_data_payload(frame(0x12, 0x02, b"\x09"))
    s._handle_data_payload(frame(0x12, 0x07, b""))
    s._handle_data_payload(frame(0x11, 0x02, b"\x01"))
    stream = s.perception_snapshot()["stream"]
    check_eq(stream["major18_messages_total"], 4,
             "census total excludes non-major-18")
    check_eq(stream["major18_by_minor"],
             {"0x02": 2, "0x07": 1, "0x0b": 1},
             "census by-minor exact")
    samples = []
    for sample in stream["major18_samples"]:
        sample = dict(sample)
        age = sample.pop("age_s")
        check(isinstance(age, float) and age >= 0.0,
              "census sample age_s")
        samples.append(sample)
    check_eq(samples, [
        {"minor": 2, "body_len": 4, "body_hex": "01020300"},
        {"minor": 11, "body_len": 3, "body_hex": "000000"},
        {"minor": 2, "body_len": 1, "body_hex": "09"},
        {"minor": 7, "body_len": 0, "body_hex": ""}],
        "census samples exact")
    check_eq(s.server_messages_total, 1,
             "only 0x0B counts as server text")

    # Census bound: samples ring caps at 10, oldest
    # evicted first, totals keep counting; body_hex
    # truncates at 128 bytes while body_len is exact.
    capped = PlayerSession()
    for i in range(12):
        capped._handle_data_payload(
            frame(0x12, 0x02, bytes([i])))
    cstream = capped.perception_snapshot()["stream"]
    check_eq(cstream["major18_messages_total"], 12,
             "census total past cap")
    check_eq([x["body_hex"]
              for x in cstream["major18_samples"]],
             ["%02x" % i for i in range(2, 12)],
             "census samples evict oldest at cap 10")
    check_eq(capped.major18_samples.maxlen, 10,
             "census sample ring maxlen")
    long_s = PlayerSession()
    long_s._handle_data_payload(
        frame(0x12, 0x02, bytes(range(200))))
    lsample = long_s.perception_snapshot(
    )["stream"]["major18_samples"][0]
    check_eq(lsample["body_len"], 200, "long body_len exact")
    check_eq(lsample["body_hex"], bytes(range(128)).hex(),
             "long body_hex truncates at 128")

    # Short 0x0B bodies: still server texts, empty text;
    # a text-bearing feedback body carries its text.
    for body, want_text in [(b"", ""), (b"\x05", ""),
                            (b"\x05\x00", ""),
                            (b"\x05\x00hello", "hello")]:
        short = PlayerSession()
        short._handle_data_payload(frame(0x12, 0x0B, body))
        check_eq(short.server_messages_total, 1,
                 "short feedback counts %r" % body)
        check_eq(short.server_messages[0]["text"],
                 want_text, "short feedback text %r" % body)

    # Feat success, fully wire-driven: queue action
    # record early, effect traffic later in the window;
    # the result must carry both, not return at the
    # queue record. Exact bracket incl. chat + Delete
    # totals (zero here) and appeared oid.
    s2 = fresh_world()

    def feat_effect(session):
        session._handle_data_payload(
            action_frame(OWN, TARGET))
        time.sleep(0.1)
        session._handle_data_payload(
            entry_msg(TARGET, "a1b2c9"))
        session._handle_data_payload(
            entry_msg(OTHER, "a1b2c4"))
        session._handle_data_payload(
            frame(0x12, 0x0B, b"\x00\x00\x00"))
        session._handle_data_payload(
            frame(0x12, 0x02, b"\x09\x00"))
        session._handle_data_payload(CHAT)

    res = run_window(
        s2,
        lambda t: s2.use_feat_witnessed(23, TARGET,
                                        timeout=t),
        feat_effect, 0.6, "feat success")
    check_eq(strip_witness(res, "feat success"),
             base_result(
                 witnessed=True, witness=witness_dict(),
                 effect_window_s=0.6,
                 target_entry_after=entry_summary(
                     2, "a1b2c9"),
                 target_entry_records=[
                     entry_summary(2, "a1b2c9")],
                 appeared_object_ids=[OTHER],
                 server_texts_after=1,
                 server_texts_new=[{
                     "seq": 1, "text": "",
                     "feedback_id": 0,
                     "feedback_name": None}],
                 chat_new=[{
                     "seq": 1, "channel": "talk",
                     "speaker_id": 0x7FFFFFFB,
                     "speaker_name": None,
                     "text": "hello world"}],
                 major18_after=2,
                 major18_by_minor_new={
                     "0x02": 1, "0x0b": 1}),
             "feat success exact result")
    check_eq(drain(s2), ["7006060f000000170000004523010000"],
             "feat success queue bytes")

    # Skill success with a disappearance: standalone
    # Delete inside the window pops OTHER, Delete totals
    # move, disappeared carries the oid.
    s3 = fresh_world()
    s3._handle_data_payload(entry_msg(OTHER, "a1b2c4"))

    def skill_effect(session):
        session._handle_data_payload(
            action_frame(OWN, TARGET))
        session._handle_data_payload(delete_frame(OTHER))

    res = run_window(
        s3,
        lambda t: s3.use_skill_witnessed(18, TARGET,
                                         timeout=t),
        skill_effect, 0.4, "skill success")
    check_eq(strip_witness(res, "skill success"),
             base_result(
                 witnessed=True, witness=witness_dict(),
                 effect_window_s=0.4,
                 disappeared_object_ids=[OTHER],
                 deletes_after=1),
             "skill success exact result")
    check_eq(drain(s3),
             ["70060719000000120045230100"
              "00000000000000000000000000"],
             "skill success queue bytes")

    # Feat refusal: feedback only, no queue record --
    # distinguishable from pure silence, not witnessed.
    s4 = fresh_world()
    res = run_window(
        s4,
        lambda t: s4.use_feat_witnessed(9, TARGET,
                                        timeout=t),
        lambda session: session._handle_data_payload(
            frame(0x12, 0x0B, b"\x00\x00\x00")),
        0.3, "feat refusal")
    check_eq(strip_witness(res, "feat refusal"),
             base_result(
                 server_texts_after=1,
                 server_texts_new=[{
                     "seq": 1, "text": "",
                     "feedback_id": 0,
                     "feedback_name": None}],
                 major18_after=1,
                 major18_by_minor_new={"0x0b": 1}),
             "feat refusal exact result")
    check_eq(drain(s4), ["7006060f000000090000004523010000"],
             "feat refusal queue bytes")

    # Skill refusal with text-bearing feedback: id and
    # text both pinned, still not witnessed.
    s5 = fresh_world()
    res = run_window(
        s5,
        lambda t: s5.use_skill_witnessed(18, TARGET,
                                         timeout=t),
        lambda session: session._handle_data_payload(
            frame(0x12, 0x0B, b"\x05\x00hello")),
        0.3, "skill refusal")
    check_eq(strip_witness(res, "skill refusal"),
             base_result(
                 server_texts_after=1,
                 server_texts_new=[{
                     "seq": 1, "text": "hello",
                     "feedback_id": 5,
                     "feedback_name": None}],
                 major18_after=1,
                 major18_by_minor_new={"0x0b": 1}),
             "skill refusal exact result")
    check_eq(drain(s5),
             ["70060719000000120045230100"
              "00000000000000000000000000"],
             "skill refusal queue bytes")

    # Wrong-target queue record must not witness.
    s6 = fresh_world()
    res = run_window(
        s6,
        lambda t: s6.use_feat_witnessed(23, TARGET,
                                        timeout=t),
        lambda session: session._handle_data_payload(
            action_frame(OWN, OTHER)),
        0.3, "wrong target")
    check_eq(strip_witness(res, "wrong target"),
             base_result(), "wrong target exact result")
    drain(s6)

    # Another actor naming the target must not witness.
    s7 = fresh_world()
    res = run_window(
        s7,
        lambda t: s7.use_feat_witnessed(23, TARGET,
                                        timeout=t),
        lambda session: session._handle_data_payload(
            action_frame(0x7FFFFFDC, TARGET)),
        0.3, "other actor")
    check_eq(strip_witness(res, "other actor"),
             base_result(
                 appeared_object_ids=[0x7FFFFFDC]),
             "other actor exact result")
    drain(s7)

    # Pre-window contamination: queue record, feedback,
    # and chat already present at baseline witness
    # nothing and bracket as before-totals only.
    s8 = fresh_world()
    s8._handle_data_payload(action_frame(OWN, TARGET))
    s8._handle_data_payload(frame(0x12, 0x0B, b"\x00\x00\x00"))
    s8._handle_data_payload(CHAT)
    res = run_window(
        s8,
        lambda t: s8.use_feat_witnessed(23, TARGET,
                                        timeout=t),
        lambda session: None, 0.25, "contamination")
    check_eq(strip_witness(res, "contamination"),
             base_result(
                 effect_window_s=0.25,
                 server_texts_before=1,
                 server_texts_after=1,
                 major18_before=1, major18_after=1),
             "contamination exact result")
    drain(s8)

    # Absent target entry at baseline: named limit exact,
    # known flag False, flat bracket.
    s9 = fresh_world()
    res = run_window(
        s9,
        lambda t: s9.use_feat_witnessed(9, 0x1234,
                                        timeout=t),
        lambda session: None, 0.05, "absent target")
    check_eq(strip_witness(res, "absent target"),
             base_result(
                 effect_window_s=0.05,
                 target_entry_known=False,
                 witness_limit=WITNESS_LIMIT,
                 target_entry_before=None,
                 target_entry_after=None),
             "absent target exact result")
    check_eq(drain(s9), ["7006060f000000090000003412000000"],
             "absent target queue bytes")

    # Session validators: refusals queue nothing.
    sv = fresh_world()
    for label, fn, exc, needle in [
            ("session feat too big",
             lambda: sv.use_feat_witnessed(
                 65536, TARGET, timeout=0.01),
             ValueError, "feat_id must be a word"),
            ("session skill too big",
             lambda: sv.use_skill_witnessed(
                 256, TARGET, timeout=0.01),
             ValueError, "skill_id must be a byte"),
            ("session module target",
             lambda: sv.use_feat_witnessed(
                 23, 0, timeout=0.01),
             ValueError, "not the module object"),
            ("session str target",
             lambda: sv.use_feat_witnessed(
                 23, "x", timeout=0.01),
             TypeError, None)]:
        check_raises(exc, fn, label, needle)
        check_eq(drain(sv), [], label + " queues nothing")

    # Pre-world refusals queue nothing.
    pre = PlayerSession()
    check_raises(
        SessionError,
        lambda: pre.use_feat_witnessed(23, TARGET,
                                       timeout=0.01),
        "pre-world feat", "cannot use a feat")
    check_raises(
        SessionError,
        lambda: pre.use_skill_witnessed(18, TARGET,
                                        timeout=0.01),
        "pre-world skill", "cannot use a skill")
    check_eq(drain(pre), [], "pre-world queues nothing")

    # Timeout residuals pinned as-is: no pre-send
    # validation in _effect_witnessed. String timeout
    # queues then raises; negative returns at once;
    # bool True waits one second; zero checks once.
    st = fresh_world()
    check_raises(
        TypeError,
        lambda: st.use_feat_witnessed(23, TARGET,
                                      timeout="x"),
        "string timeout raises after send")
    check_eq(drain(st), ["7006060f000000170000004523010000"],
             "string timeout already queued (residual)")
    res = st.use_feat_witnessed(23, TARGET, timeout=-1)
    check_eq((res["witnessed"], res["effect_window_s"]),
             (False, -1), "negative timeout accepted")
    drain(st)
    res = st.use_feat_witnessed(23, TARGET, timeout=0)
    check_eq((res["witnessed"], res["effect_window_s"]),
             (False, 0), "zero timeout checks once")
    drain(st)
    t0 = time.time()
    res = st.use_feat_witnessed(23, TARGET, timeout=True)
    check(time.time() - t0 >= 0.9,
          "bool timeout waits one second (residual)")
    check_eq(res["effect_window_s"], True,
             "bool timeout echoed (residual)")
    drain(st)

    print("test_hostile_feat_skill_witness_surface: "
          "PASS (%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
