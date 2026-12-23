#!/usr/bin/env python3
"""Flee witness surface (#279, Batch 0 desk pin).

Desk verdict: flee is not a distinct wire verb. The
only flee-named send is QuickChat (22, 0) voice_id 7,
a voice line. Locomotion flee is the DriveControl
(6, 0x1D) composition: its handler ClearAllActions
then queues action 51, so one drive-away both breaks
the queued attack and moves the creature server-side.

The owed live witness is break-combat: position moves
away from the attacker, actor attack action-state
records stop, and no re-engage record naming the
attacker appears after arrival. That was not readable
from the tool surface: object_update_events (the
mask-0x40 / unknown-mask action-state records) were
retained internally but exposed in neither
perception_snapshot nor player_perception text, and
drive_to returned no before/after witness markers, so
an operator could not tell a record seen during the
drive from one that predated it. These pins keep the
witness readable in one drive result plus perception.

Fixtures are the live captures already pinned in
tests/test_object_stream.py / test_sit_emote_witness_
surface.py (2026-12-04 mover, mask-0x40 ff group).
Synthetic legs use distinct wire oids, ff counters,
and action targets per leg so a copied or re-reported
pre-drive record cannot pass as a during-drive one.

Audit-hardened (#552): every verdict goes through
check() / check_eq() / check_raises() with an explicit
counter, so the verdict survives python3 -O (bare
asserts vanish there and the old PASS print was
unconditional); an AST self-check pins zero bare
asserts in this file, and the PASS line carries the
check count so plain and -O runs compare identical.
Event, entry, stream, result, and witness dicts are
pinned exactly (key sets and values, ages stripped
and type/bound-checked) instead of by subset or
truthiness: action_target_id, record_hex, and
ff_group_hex carry exact values. The mask matrix
(known, position-only, action, unknown bits),
duplicate, multi-record, malformed/truncated,
deque eviction at maxlen=100, and snapshot last-20
truncation legs are pinned. Drive witness pins cover
arrived / stuck / timeout, the truncated flag in
both states, exact server-text before/after counts
with a mid-drive text leg, attacker-naming versus
other-target versus naming-nobody discrimination,
the pre-world / no-position / unknown-area refusal
gates with empty queues, arrival-radius boundary,
exact queued DriveControl/AbortDriveControl bytes,
and invalid-input refusals.

Residuals pinned as-is so a change is a visible diff,
not endorsed as contract: a truncated or bad-tail ff
group still mints a head-only witness event (ff None)
with the group bytes surfacing as an unparsed tail;
an unknown-mask record mints a head-only event and
its payload tails whole; a sentinel action target
does not decode and its group tails whole; invalid
or None position samples during a drive are skipped
without counting as invalid_samples.

Run: python3 tests/test_flee_witness_surface.py
"""
import ast
import inspect
import math
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_abort_drive_control,
    build_input_drive_control, parse_object_update)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

MOVER = 0x7FFFFFDB
MOVER_WIRE = 0xFFFFFFDB
SECOND = 0x12345
SECOND_WIRE = 0x80012345
ATTACKER = 24577
OTHER = 24578
AREA = 0x1987
CHECKS = [0]

MOVE_FLAG = bytes.fromhex(
    "500501170000005505dbffffff40000000ffff010000018f")
MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")
FLAG_RECORD = "5505dbffffff40000000ffff01000001"
MID_RECORD = (
    "5505dbffffff070000009d16790e0f0f360000803f"
    "0200000100e2139b0e")
DRIVE_EAST = (
    "70061d160000000000803f000000008719000000000100")
DRIVE_NORTH = (
    "70061d16000000000000000000803f8719000038000140")
ABORT = "7006210700000000"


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
    except Exception as exc:
        raise AssertionError(
            "check failed: %s raised %r, want %s"
            % (label, exc, exc_type.__name__))
    raise AssertionError(
        "check failed: %s did not raise %s"
        % (label, exc_type.__name__))


def msg(body):
    total = 6 + len(body) + 1
    return (bytes([0x50, 0x05, 0x01])
            + total.to_bytes(4, "little") + body + b"\x00")


def frame(maj, mino, body):
    return (bytes([0x50, maj, mino])
            + struct.pack("<I", 6 + len(body)) + body)


def head(wire, mask, extra=b""):
    return (bytes([0x55, 0x05])
            + struct.pack("<I", wire)
            + struct.pack("<I", mask) + extra)


def pos_group(xw, yw, opaque):
    return (struct.pack("<HH", xw, yw) + opaque
            + struct.pack("<f", 1.0))


def ff(counter):
    return bytes([0xFF, 0xFF, counter, 0, 0, 1])


def flag_msg(counter=1, wire=MOVER_WIRE):
    return msg(head(wire, 0x40, ff(counter)))


def flag_record_hex(counter=1, wire=MOVER_WIRE):
    return head(wire, 0x40, ff(counter)).hex()


def action_msg(target_wire, wire=MOVER_WIRE, lead=0xD7,
               mid=0x1A):
    extra = (bytes([lead])
             + struct.pack("<I", target_wire)
             + b"\xff\xff\xff" + bytes([mid])
             + b"\x00\x00\x01")
    return msg(head(wire, 0x42, extra))


def action_record_hex(target_wire, wire=MOVER_WIRE):
    extra = (bytes([0xD7])
             + struct.pack("<I", target_wire)
             + b"\xff\xff\xff\x1a\x00\x00\x01")
    return head(wire, 0x42, extra).hex()


def event(object_id=MOVER, mask=0x40, target=None,
          opaque=None, ff_hex="ffff01000001",
          record_hex=FLAG_RECORD):
    return {"object_id": object_id, "mask": mask,
            "action_target_id": target,
            "position_opaque_hex": opaque,
            "ff_group_hex": ff_hex,
            "record_hex": record_hex}


def strip_age(summary, label):
    got = dict(summary)
    age = got.pop("age_s", None)
    check(isinstance(age, (int, float))
          and not isinstance(age, bool)
          and 0 <= age < 5, label + " age_s sane")
    return got


def check_event(got, want, label):
    check_eq(strip_age(got, label), want,
             label + " full event")


def check_events(got, want, label):
    check_eq([strip_age(e, label) for e in got], want,
             label + " full events")


def entry(object_id=MOVER, wire=MOVER_WIRE, position=None,
          target=None, updates=1, last_mask=0x40,
          opaque=None, ff_hex="ffff01000001",
          record_hex=FLAG_RECORD):
    return {"object_id": object_id, "wire_oid": wire,
            "kind": "creature", "position": position,
            "target": target, "updates": updates,
            "last_mask": last_mask,
            "position_opaque_hex": opaque,
            "ff_group_hex": ff_hex,
            "last_record_hex": record_hex,
            "area_generation": 0, "stale_area": False}


def check_objects(sess, want, label):
    got = [strip_age(o, label)
           for o in sess.perception_snapshot()["objects"]]
    check_eq(got, want, label + " full objects")


def stream_of(sess):
    return sess.perception_snapshot()["stream"]


def check_stream(sess, want_events, want_total, label,
                 messages=1, unparsed=None):
    stream = stream_of(sess)
    check_eq(sorted(stream), [
        "area_loaded_sent", "client_area_messages_4_1",
        "major18_by_minor", "major18_messages_total",
        "major18_samples", "module_loaded_sent",
        "object_messages_5_1", "object_stream_deletes",
        "object_stream_deletes_total",
        "object_update_events",
        "object_update_events_total", "party_messages_total",
        "player_update_rest_samples",
        "player_update_rest_samples_total",
        "recorder_errors", "repository_conflicts",
        "repository_items", "repository_items_by_tag",
        "ticks_54_2", "unparsed_tail_samples",
        "unparsed_tails_5_1"],
        label + " stream key set")
    check_events(stream["object_update_events"],
                 want_events, label)
    check_eq(stream["object_update_events_total"],
             want_total, label + " event total")
    check_eq(stream["object_messages_5_1"], messages,
             label + " 5,1 message count")
    check_eq(stream["unparsed_tails_5_1"],
             unparsed or {}, label + " unparsed census")
    check_eq(stream["object_stream_deletes"], [],
             label + " no deletes")
    check_eq(stream["object_stream_deletes_total"], 0,
             label + " delete total")
    check_eq(stream["recorder_errors"], {},
             label + " recorder errors")
    return stream


def record(wire=MOVER_WIRE, mask=0x40, position=None,
           target=None, action_target_id=None,
           action_target_wire_oid=None,
           action_group_hex=None, opaque=None,
           ff_hex="ffff01000001",
           record_hex=FLAG_RECORD, **extra):
    rec = {"kind": "update_object",
           "object_id": wire & 0x7FFFFFFF,
           "wire_oid": wire, "mask": mask,
           "position": position, "target": target,
           "action_target_id": action_target_id,
           "action_target_wire_oid":
               action_target_wire_oid,
           "action_group_hex": action_group_hex,
           "position_opaque_hex": opaque,
           "ff_group_hex": ff_hex,
           "record_hex": record_hex}
    rec.update(extra)
    return rec


def drain(sess):
    out = []
    while not sess._raw_queue.empty():
        out.append(sess._raw_queue.get().hex())
    return out


def check_drive(res, queue, want, label,
                drive_frame=DRIVE_EAST):
    got = dict(res)
    elapsed = got.pop("elapsed_s", None)
    check(isinstance(elapsed, (int, float))
          and not isinstance(elapsed, bool)
          and 0 <= elapsed < 5,
          label + " elapsed_s shape")
    sends = got.pop("sends", None)
    check(isinstance(sends, int)
          and not isinstance(sends, bool) and sends >= 1,
          label + " sends at least one")
    witness = dict(got.pop("witness"))
    during = witness.pop("action_events_during")
    want_witness = dict(want.pop("witness"))
    want_during = want_witness.pop(
        "action_events_during")
    if isinstance(want_during, dict):
        # Truncated leg: exact length and both ends.
        check_eq(len(during), want_during["len"],
                 label + " during length")
        check_event(during[0], want_during["first"],
                    label + " during first")
        check_event(during[-1], want_during["last"],
                    label + " during last")
    else:
        check_events(during, want_during,
                     label + " during")
    check_eq(witness, want_witness,
             label + " witness counters")
    check_eq(got, want, label + " full result")
    check_eq(sorted(set(queue[:-1])), [drive_frame],
             label + " queued drive bytes golden")
    check_eq(queue[-1:], [ABORT],
             label + " queued abort last")
    check_eq(len(queue), sends + 1,
             label + " queue length is sends plus abort")


def drive_want(outcome, end, samples, before, after,
               during, texts_before=0, texts_after=0,
               truncated=False, dest=(54.0, 30.0, 0.0),
               start=(50.0, 30.0, 0.0), word=0):
    return {
        "outcome": outcome, "from": start,
        "destination": dest, "end": end,
        "end_source": "sample", "samples": samples,
        "invalid_samples": 0, "area_oid": AREA,
        "area_source": "explicit",
        "position_source": "provider",
        "position_age_s": 0.0, "word": word,
        "word_last": word, "byte1": 0, "byte2": 1,
        "sender_error": None,
        "witness": {
            "action_events_before": before,
            "server_texts_before": texts_before,
            "action_events_after": after,
            "server_texts_after": texts_after,
            "action_events_during": during,
            "action_events_during_truncated": truncated}}


def run_drive(positions, label, inject=None, pre=None,
              dest=(54.0, 30.0), timeout=2.0,
              stuck_after=5.0, arrive_radius=1.0):
    sess = PlayerSession()
    sess.state = "in-world"
    if pre is None:
        sess._handle_data_payload(MOVE_FLAG)
    else:
        pre(sess)
    it = iter(positions)
    calls = [0]

    def provider():
        calls[0] += 1
        pos = next(it, positions[-1])
        if inject is not None:
            inject(sess, calls[0])
        return pos

    res = sess.drive_to(
        dest[0], dest[1], area_oid=AREA, timeout=timeout,
        poll_s=0.02, stuck_after=stuck_after,
        resend_s=0.01, arrive_radius=arrive_radius,
        position_provider=provider)
    return sess, res, drain(sess), calls[0]


def main():
    # AST self-check: zero bare asserts, so -O cannot
    # silently drop the verdict (class 1).
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts in file")

    # Fresh session: exact empty witness surface.
    s = PlayerSession()
    check_eq(s.state, "disconnected", "fresh state")
    check_eq(s.object_update_events.maxlen, 100,
             "deque maxlen pinned 100")
    check_eq(len(s.object_update_events), 0,
             "fresh deque empty")
    check_stream(s, [], 0, "fresh", messages=0)
    check_objects(s, [], "fresh")
    snap = s.perception_snapshot()
    check_eq(snap["server_texts"], [],
             "fresh server texts")
    check_eq(snap["server_texts_total"], 0,
             "fresh server text total")
    check_eq(snap["server_texts_truncated"], False,
             "fresh server texts not truncated")

    # Live ff fixture: full parse record, full event
    # with exact action_target_id None and record_hex,
    # full entry (class 2).
    check_eq(parse_object_update(MOVE_FLAG), [record()],
             "MOVE_FLAG full parse")
    s._handle_data_payload(MOVE_FLAG)
    check_stream(s, [event()], 1, "flag")
    check_objects(s, [entry()], "flag")
    check_eq([e["seq"] for e in s.object_update_events],
             [1], "flag internal seq")
    internal = dict(s.object_update_events[0])
    received = internal.pop("received_at")
    check(isinstance(received, float) and received > 0,
          "flag received_at stamp")
    oids = internal.pop("oids")
    check(MOVER in oids, "flag oid census names mover")
    check_eq(internal, {
        "seq": 1, "generation": 0, "object_id": MOVER,
        "mask": 0x40, "action_target_id": None,
        "position_opaque_hex": None,
        "ff_group_hex": "ffff01000001",
        "record_hex": FLAG_RECORD,
        "header_hex": "50050117000000",
        "raw_hex": MOVE_FLAG.hex()},
        "flag internal event exact")

    # Position-only movement: parsed position and
    # target pinned on the entry, witness counters and
    # event unchanged, so a dropped payload cannot pass
    # as parsed movement (class 4).
    check_eq(parse_object_update(MOVE_MID), [record(
        mask=0x07, position=(57.89, 37.05),
        target=(50.9, 37.39), opaque="0f0f36",
        ff_hex=None, record_hex=MID_RECORD)],
        "MOVE_MID full parse")
    s._handle_data_payload(MOVE_MID)
    check_stream(s, [event()], 1, "mid non-flood",
                 messages=2)
    check_objects(s, [entry(
        position=[57.89, 37.05], target=[50.9, 37.39],
        updates=2, last_mask=0x07, opaque="0f0f36",
        ff_hex=None, record_hex=MID_RECORD)], "mid")

    # Action-state fixture naming the attacker: the
    # decoded action_target_id is exact, not present-
    # only (class 2).
    act = action_msg(0x80000000 | ATTACKER)
    act_hex = action_record_hex(0x80000000 | ATTACKER)
    check_eq(act_hex,
             "5505dbffffff42000000d701600080ffffff1a"
             "000001", "action fixture bytes")
    check_eq(parse_object_update(act), [record(
        mask=0x42, action_target_id=ATTACKER,
        action_target_wire_oid=0x80000000 | ATTACKER,
        action_group_hex="d701600080ffffff1a000001",
        ff_hex=None, record_hex=act_hex)],
        "action full parse")
    sa = PlayerSession()
    sa._handle_data_payload(act)
    check_stream(sa, [event(
        mask=0x42, target=ATTACKER, ff_hex=None,
        record_hex=act_hex)], 1, "action")
    check_objects(sa, [entry(
        last_mask=0x42, ff_hex=None,
        record_hex=act_hex)], "action")

    # Second identity and ordering: two records in one
    # message surface in wire order with distinct oids
    # and ff counters (classes 2, 3).
    multi = msg(head(MOVER_WIRE, 0x40, ff(1))
                + head(SECOND_WIRE, 0x40, ff(2)))
    check_eq(parse_object_update(multi), [
        record(),
        record(wire=SECOND_WIRE, ff_hex="ffff02000001",
               record_hex=flag_record_hex(2, SECOND_WIRE))],
        "multi full parse")
    sm = PlayerSession()
    sm._handle_data_payload(multi)
    check_stream(sm, [
        event(),
        event(object_id=SECOND, ff_hex="ffff02000001",
              record_hex=flag_record_hex(2, SECOND_WIRE))],
        2, "multi")
    check_eq([e["seq"] for e in sm.object_update_events],
             [1, 2], "multi seq order")

    # Duplicate record: counted twice, seq advances;
    # dedupe would hide a re-engage repeat (class 3).
    sd = PlayerSession()
    sd._handle_data_payload(MOVE_FLAG)
    sd._handle_data_payload(MOVE_FLAG)
    check_stream(sd, [event(), event()], 2, "duplicate",
                 messages=2)
    check_eq([e["seq"] for e in sd.object_update_events],
             [1, 2], "duplicate seq")

    # Mask matrix (class 3): known non-action masks
    # stay out of the deque, 0x40/0x42/0x47 retain,
    # unknown bits retain head-only with payload tail.
    pos = pos_group(1000, 2000, b"\x01\x02\x03")
    matrix = [
        # mask, extra, retained, event-or-None, unparsed
        (0x00, b"", False, None, {}),
        (0x01, b"", False, None, {}),
        (0x02, b"", False, None, {}),
        (0x04, b"", False, None, {}),
        (0x07, pos, False, None, {}),
        (0x40, ff(3), True,
         event(ff_hex="ffff03000001",
               record_hex=flag_record_hex(3)), {}),
        (0x47, pos + ff(4), True,
         event(mask=0x47, opaque="010203",
               ff_hex="ffff04000001",
               record_hex=head(
                   MOVER_WIRE, 0x47, pos + ff(4)).hex()),
         {}),
        (0x80, b"\xaa\xbb", True,
         event(mask=0x80, ff_hex=None,
               record_hex=head(
                   MOVER_WIRE, 0x80).hex()),
         {"0xaa": 1}),
        (0x08, b"\xaa", True,
         event(mask=0x08, ff_hex=None,
               record_hex=head(
                   MOVER_WIRE, 0x08).hex()),
         {"0xaa": 1}),
        (0x48, b"\xaa", True,
         event(mask=0x48, ff_hex=None,
               record_hex=head(
                   MOVER_WIRE, 0x48).hex()),
         {"0xaa": 1}),
        (0xFF, b"\xaa", True,
         event(mask=0xFF, ff_hex=None,
               record_hex=head(
                   MOVER_WIRE, 0xFF).hex()),
         {"0xaa": 1}),
    ]
    for mask, extra, retained, want_ev, unparsed in matrix:
        label = "mask 0x%02x" % mask
        payload = msg(head(MOVER_WIRE, mask, extra))
        sess = PlayerSession()
        sess._handle_data_payload(payload)
        check_stream(
            sess, [want_ev] if retained else [],
            1 if retained else 0, label,
            unparsed=unparsed)
    # Unknown-mask parse flags the unknown bits exact.
    unknown = parse_object_update(
        msg(head(MOVER_WIRE, 0x80, b"\xaa\xbb")))
    check_eq(unknown[0]["unknown_mask_bits"], 0x80,
             "unknown bits exact")
    check_eq(unknown[1], {
        "kind": "unparsed_tail", "record_type": 0xAA,
        "tail_len": 2, "tail_hex": "aabb", "strings": []},
        "unknown payload tail exact")

    # Malformed legs (class 3): mis-framed payloads
    # parse None and mint nothing; sentinel/zero/
    # subtype/short heads tail whole; truncated or
    # bad-tail ff groups mint head-only events with
    # the group bytes as unparsed tail (residual).
    for label, payload in [
            ("truncated frame", MOVE_FLAG[:-2]),
            ("short frame", MOVE_FLAG[:10]),
            ("empty", b""),
            ("header only", b"\x50\x05\x01")]:
        check_eq(parse_object_update(payload), None,
                 label + " parse None")
        sess = PlayerSession()
        sess._handle_data_payload(payload)
        check_eq(sess.object_update_events_total, 0,
                 label + " mints nothing")
    for label, body in [
            ("sentinel wire",
             head(0xFF000000, 0x40, ff(1))),
            ("zero wire", head(0, 0x40, ff(1))),
            ("subtype 9",
             bytes([0x55, 0x09])
             + struct.pack("<I", MOVER_WIRE)
             + struct.pack("<I", 0x40) + ff(1)),
            ("short head", b"\x55\x05\xdb\xff")]:
        sess = PlayerSession()
        sess._handle_data_payload(msg(body))
        check_stream(sess, [], 0, label,
                     unparsed={"0x55": 1})
    for label, extra in [
            ("truncated ff", bytes.fromhex("ffff01")),
            ("bad ff tail",
             bytes.fromhex("ffff01000002")),
            ("no ff group", b"")]:
        sess = PlayerSession()
        sess._handle_data_payload(
            msg(head(MOVER_WIRE, 0x40, extra)))
        check_stream(sess, [event(
            ff_hex=None,
            record_hex=head(MOVER_WIRE, 0x40).hex())],
            1, label,
            unparsed={"0xff": 1} if extra else {})
    # Sentinel action targets never decode as naming
    # a non-object (class 6 guard).
    for twire in (0x80000000, 0xFF000000):
        sess = PlayerSession()
        sess._handle_data_payload(action_msg(twire))
        check_stream(sess, [event(
            mask=0x42, target=None, ff_hex=None,
            record_hex=head(MOVER_WIRE, 0x42).hex())],
            1, "sentinel target 0x%08x" % twire,
            unparsed={"0xd7": 1})

    # Snapshot truncation: exactly 20 shown whole, 21
    # drops the oldest, 25 keeps the newest 20 with
    # total intact (class 3).
    for count, first in [(20, 0), (21, 1), (25, 5)]:
        sess = PlayerSession()
        for i in range(count):
            sess._handle_data_payload(flag_msg(i))
        stream = stream_of(sess)
        check_eq(stream["object_update_events_total"],
                 count, "trunc %d total" % count)
        check_eq(
            [e["ff_group_hex"]
             for e in stream["object_update_events"]],
            ["ffff%02x000001" % i
             for i in range(first, count)],
            "trunc %d newest survive" % count)

    # Deque eviction: 105 fed, 100 retained, seq gap
    # 6..105, total-vs-retained gap is 5, snapshot
    # shows newest 20 (class 3).
    se = PlayerSession()
    for i in range(105):
        se._handle_data_payload(flag_msg(i))
    check_eq(se.object_update_events_total, 105,
             "evict total")
    check_eq(len(se.object_update_events), 100,
             "evict retained")
    check_eq(se.object_update_events_total
             - len(se.object_update_events), 5,
             "evict gap detectable")
    check_eq([se.object_update_events[0]["seq"],
              se.object_update_events[-1]["seq"]],
             [6, 105], "evict seq window")
    stream = stream_of(se)
    check_eq([e["ff_group_hex"]
              for e in stream["object_update_events"]],
             ["ffff%02x000001" % i
              for i in range(85, 105)],
             "evict snapshot newest 20")

    # Builder goldens and refusals (class 7).
    check_eq(build_input_drive_control(
        1.0, 0.0, AREA, word=0, byte1=0,
        byte2=1).hex(), DRIVE_EAST, "drive east golden")
    check_eq(build_input_drive_control(
        0.0, 1.0, AREA, word=900, byte1=0,
        byte2=1).hex(), DRIVE_NORTH,
        "drive north golden")
    check_eq(build_input_abort_drive_control().hex(),
             ABORT, "abort golden")
    check_raises(ValueError, lambda:
                 build_input_drive_control(
                     1.0, 0.0, AREA, word=4096),
                 "builder word range")
    sig = inspect.signature(PlayerSession.drive_to)
    check_eq(
        {k: v.default for k, v in sig.parameters.items()
         if k != "self"},
        {"x": inspect.Parameter.empty,
         "y": inspect.Parameter.empty, "area_oid": None,
         "word": None, "byte1": 0, "byte2": 1,
         "timeout": 30.0, "arrive_radius": 1.0,
         "position_provider": None, "poll_s": 2.0,
         "stuck_after": 6.0, "resend_s": 0.25},
        "drive_to defaults pinned")

    # Clean break-combat: arrived, no during event,
    # exact witness and result, golden queue. The
    # operator reading is pinned, not implied
    # (classes 5, 6, 7).
    _, res, queue, calls = run_drive(
        [(50.0, 30.0, 0.0), (52.0, 30.0, 0.0),
         (53.9, 30.0, 0.0)], "clean")
    check_drive(res, queue, drive_want(
        "arrived", (53.9, 30.0, 0.0), 2, 1, 1, []),
        "clean break")
    check_eq(calls, 3, "clean provider calls")
    check_eq(round(math.hypot(54.0 - res["end"][0],
                              30.0 - res["end"][1]), 6),
             0.1, "clean distance to target")
    reading = [e["action_target_id"] for e in
               res["witness"]["action_events_during"]]
    check_eq(reading, [], "clean reading names nobody")
    check(res["outcome"] == "arrived"
          and ATTACKER not in reading,
          "clean break-combat reading")

    # Re-engage: during event naming the attacker,
    # distinct from the pre-drive ff record, full
    # during-event pin (classes 5, 6).
    def inject_attacker(sess, call):
        if call == 2:
            sess._handle_data_payload(
                action_msg(0x80000000 | ATTACKER))
    _, res, queue, calls = run_drive(
        [(50.0, 30.0, 0.0), (52.0, 30.0, 0.0),
         (53.9, 30.0, 0.0)], "re-engage",
        inject=inject_attacker)
    check_drive(res, queue, drive_want(
        "arrived", (53.9, 30.0, 0.0), 2, 1, 2,
        [event(mask=0x42, target=ATTACKER, ff_hex=None,
               record_hex=act_hex)]), "re-engage")
    reading = [e["action_target_id"] for e in
               res["witness"]["action_events_during"]]
    check_eq(reading, [ATTACKER],
             "re-engage reading names attacker")

    # During event naming another target, and one
    # naming nobody with a distinct ff counter: both
    # read as not-the-attacker, and neither can be the
    # pre-drive record re-reported (class 6).
    def inject_other(sess, call):
        if call == 2:
            sess._handle_data_payload(
                action_msg(0x80000000 | OTHER))
    other_hex = action_record_hex(0x80000000 | OTHER)
    _, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (52.0, 30.0, 0.0),
         (53.9, 30.0, 0.0)], "other", inject=inject_other)
    check_drive(res, queue, drive_want(
        "arrived", (53.9, 30.0, 0.0), 2, 1, 2,
        [event(mask=0x42, target=OTHER, ff_hex=None,
               record_hex=other_hex)]), "other target")
    check(ATTACKER not in [e["action_target_id"] for e in
          res["witness"]["action_events_during"]],
          "other-target reading is not attacker")

    def inject_nobody(sess, call):
        if call == 2:
            sess._handle_data_payload(flag_msg(2))
    _, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (52.0, 30.0, 0.0),
         (53.9, 30.0, 0.0)], "nobody",
        inject=inject_nobody)
    check_drive(res, queue, drive_want(
        "arrived", (53.9, 30.0, 0.0), 2, 1, 2,
        [event(ff_hex="ffff02000001",
               record_hex=flag_record_hex(2))]),
        "naming nobody")

    # Stuck and timeout legs carry the same exact
    # witness shape; a during event on the stuck leg
    # is not lost (class 5). Sample counts on timed
    # legs are bounded, not exact, so the check count
    # stays deterministic.
    _, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (50.0, 30.0, 0.0)],
        "stuck", inject=inject_attacker, timeout=2.0,
        stuck_after=0.06)
    stuck_samples = res["samples"]
    check(stuck_samples >= 1, "stuck samples bounded")
    check_drive(res, queue, drive_want(
        "stuck", (50.0, 30.0, 0.0), stuck_samples, 1, 2,
        [event(mask=0x42, target=ATTACKER, ff_hex=None,
               record_hex=act_hex)]), "stuck witness")

    _, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (50.5, 30.0, 0.0),
         (51.0, 30.0, 0.0), (51.5, 30.0, 0.0),
         (52.0, 30.0, 0.0)], "timeout", timeout=0.11,
        stuck_after=5.0)
    timeout_samples = res["samples"]
    check(timeout_samples >= 1, "timeout samples bounded")
    check_drive(res, queue, drive_want(
        "timeout", res["end"], timeout_samples, 1, 1,
        []), "timeout witness")
    check(res["end"][0] < 53.0,
          "timeout end short of arrival radius")

    # Truncated during list: 105 events during the
    # drive, deque keeps 100, flag True, exact ends
    # (class 5).
    def inject_many(sess, call):
        if call == 2:
            for i in range(105):
                sess._handle_data_payload(flag_msg(i))
    _, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (52.0, 30.0, 0.0),
         (53.9, 30.0, 0.0)], "truncated",
        inject=inject_many)
    check_drive(res, queue, drive_want(
        "arrived", (53.9, 30.0, 0.0), 2, 1, 106,
        {"len": 100,
         "first": event(ff_hex="ffff05000001",
                        record_hex=flag_record_hex(5)),
         "last": event(ff_hex="ffff68000001",
                       record_hex=flag_record_hex(104))},
        truncated=True), "truncated during")

    # Server-text delta: one text before, one landing
    # mid-drive, exact before/after counts (class 5).
    def pre_text(sess):
        sess._handle_data_payload(MOVE_FLAG)
        sess._handle_data_payload(
            frame(0x12, 0x0B, b"\x00before\x00"))
    def inject_text(sess, call):
        if call == 2:
            sess._handle_data_payload(
                frame(0x12, 0x0B, b"\x00during\x00"))
    sess, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (52.0, 30.0, 0.0),
         (53.9, 30.0, 0.0)], "texts", pre=pre_text,
        inject=inject_text)
    check_drive(res, queue, drive_want(
        "arrived", (53.9, 30.0, 0.0), 2, 1, 1, [],
        texts_before=1, texts_after=2), "server texts")
    check_eq(sess.server_messages_total, 2,
             "server text total after drive")
    check_eq([t["text"] for t in
              sess.perception_snapshot()["server_texts"]],
             ["before", "during"],
             "server text bodies in order")

    # Arrival boundary: exactly at radius arrives,
    # just outside does not (class 7).
    _, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (53.0, 30.0, 0.0)],
        "boundary in")
    check_drive(res, queue, drive_want(
        "arrived", (53.0, 30.0, 0.0), 1, 1, 1, []),
        "boundary exact radius")
    _, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (52.99, 30.0, 0.0)],
        "boundary out", timeout=0.11)
    out_samples = res["samples"]
    check(out_samples >= 1, "boundary out samples")
    check_drive(res, queue, drive_want(
        "timeout", (52.99, 30.0, 0.0), out_samples,
        1, 1, []), "boundary just outside")

    # North drive: heading word and direction bytes
    # recomputed for the leg (class 7).
    _, res, queue, _ = run_drive(
        [(50.0, 30.0, 0.0), (50.0, 53.9, 0.0)],
        "north", dest=(50.0, 54.0))
    check_drive(res, queue, drive_want(
        "arrived", (50.0, 53.9, 0.0), 1, 1, 1, [],
        dest=(50.0, 54.0, 0.0), word=900),
        "north drive", drive_frame=DRIVE_NORTH)

    # Invalid/None samples mid-drive are skipped and
    # the drive still arrives on the next valid sample
    # (residual: invalid_samples stays 0).
    for label, bad in [("none sample", None),
                       ("string sample", "bad"),
                       ("nan sample",
                        (math.nan, 30.0, 0.0))]:
        _, res, queue, _ = run_drive(
            [(50.0, 30.0, 0.0), bad, (53.9, 30.0, 0.0)],
            label)
        check_drive(res, queue, drive_want(
            "arrived", (53.9, 30.0, 0.0), 1, 1, 1, []),
            label)

    # Refusal gates: pre-world, no position, unknown
    # area. Exact causes, provider untouched where the
    # gate precedes sampling, queue empty (class 7).
    sess = PlayerSession()
    calls = [0]
    def counting_provider():
        calls[0] += 1
        return (50.0, 30.0, 0.0)
    exc = check_raises(SessionError, lambda:
                       sess.drive_to(
                           54.0, 30.0, area_oid=AREA,
                           position_provider=
                           counting_provider),
                       "pre-world gate",
                       needle="cannot drive while session "
                              "is disconnected")
    check_eq(str(exc),
             "cannot drive while session is disconnected",
             "pre-world exact cause")
    check_eq(calls[0], 0, "pre-world provider untouched")
    check_eq(drain(sess), [], "pre-world queue empty")

    sess = PlayerSession()
    sess.state = "in-world"
    check_raises(SessionError, lambda: sess.drive_to(
        54.0, 30.0, area_oid=AREA,
        position_provider=lambda: None),
        "no-position gate",
        needle="own position unknown")
    check_eq(drain(sess), [], "no-position queue empty")

    sess = PlayerSession()
    sess.state = "in-world"
    check_raises(SessionError, lambda: sess.drive_to(
        54.0, 30.0,
        position_provider=lambda: (50.0, 30.0, 0.0)),
        "unknown-area gate",
        needle="current area oid unknown")
    check_eq(drain(sess), [], "unknown-area queue empty")

    # Invalid inputs refuse before any send, naming
    # the field (class 7).
    for label, kwargs, needle in [
            ("word bool", {"word": True}, "drive word"),
            ("byte2 range", {"byte2": 256}, "drive byte2"),
            ("timeout zero", {"timeout": 0},
             "movement timeout"),
            ("timeout nan", {"timeout": math.nan},
             "movement timeout"),
            ("radius negative", {"arrive_radius": -1},
             "movement arrive_radius"),
            ("area zero", {"area_oid": 0},
             "movement area_oid"),
            ("x inf", {"x": math.inf}, "movement x")]:
        sess = PlayerSession()
        sess.state = "in-world"
        args = {"x": 54.0, "y": 30.0, "area_oid": AREA,
                "position_provider":
                    lambda: (50.0, 30.0, 0.0)}
        args.update(kwargs)
        check_raises(SessionError,
                     lambda a=args, s=sess:
                     s.drive_to(**a), label, needle=needle)
        check_eq(drain(sess), [], label + " queue empty")

    print("test_flee_witness_surface: PASS (%d checks)"
          % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
