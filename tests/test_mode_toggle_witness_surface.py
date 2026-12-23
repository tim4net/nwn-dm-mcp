#!/usr/bin/env python3
"""Mode-toggle witness surface (#281, Batch 0 desk pin).

Desk verdict: combat modes / stealth / search-detect
are one distinct verb, ToggleMode (6, 0x0A) BYTE mode
(0 detect, 1 stealth, 2 parry, 3/4 power attack,
8/9 expertise); UseSkill search (6, 0x07, skill 14)
is a separate verb that stayed silent live, so the
search row contract is detect mode with the skill leg
as negative control. Acceptance witnessing already
exists (toggle_mode_witnessed); mode STATE is
unparsed.

The gap this pin closes: the accepted-toggle refresh
live was the own position record, and position-only
(mask 0x07) records are excluded from
object_update_events (anti-flood), the stream entry
retained no record_hex, and toggle_mode_witnessed
returned counts only. So the on/off record diff that
could pin a mode-state byte was lost to the next
movement update, a detectable appearing during a
detect toggle (search effect) or an entry vanishing
(stealth perceiver lose) left no attributable marker,
and a PlayerUpdate riding the toggle could not be
told from one that predated it.

Fixtures are the live captures already pinned in
tests/test_flee_witness_surface.py (2026-12-04 mover)
and tests/test_object_stream.py (standalone Deletes);
provenance is cross-checked below so drift between
copies is a visible failure, not a comment claim.

Audit-hardened (#559): every verdict goes through
check() / check_eq() / check_raises() with an explicit
counter, so the verdict survives python3 -O (bare
asserts vanish there and the old PASS print was
unconditional); an AST self-check pins zero bare
asserts in this file. Entry, stream, tombstone,
witness-result, registry, and rendered-tool surfaces
are pinned exactly (key sets and values, timestamps
and elapsed stripped and range/type-checked) instead
of by subset. Queue bytes are golden-pinned per leg;
appeared/disappeared legs are wire-parsed (bundled
Add / standalone Deletes), never hand-inserted;
brackets are absolute. Overwrite/mask matrix,
PlayerUpdate and bundled-Add interaction, delete
eviction at maxlen=100 plus snapshot last-20
truncation, re-delete and own-oid delete,
contamination, entry-records truncation, targeted /
target-absent / stream_only / high-bit-oid bases,
timeout and pre-world guards, the builder matrix,
and the tool refusal/render matrix are all pinned.
Timer legs are joined with error capture.

Residuals pinned as-is so a change is a visible diff,
not endorsed as contract: a PlayerUpdate alone bumps
the own entry updates count, so it witnesses own_entry
with byte-identical before/after records; a target
appearing with two refreshes inside one poll reads
appearance-anchored delta 1, undercounting; mode 12
is accepted by builder and tool but has no name in
_MODE_NAMES or the registry description (stops at
11); a numeric-string timeout is accepted by the
session float() conversion; a mask-0x40 record with
no position group retains the prior position/target
while clearing position_opaque_hex to None.

Run: python3 tests/test_mode_toggle_witness_surface.py
"""
import ast
import os
import queue
import struct
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_toggle_mode, build_input_use_skill)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

MOVER = 0x7FFFFFDB
SECOND = 0x12345
CHECKS = [0]

MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")
# Same record with the last opaque byte flipped: the
# shape a mode-state byte riding the position group
# would take in an on/off diff.
MOVE_MID_MODE = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f37"
    "0000803f0200000100e2139b0e82")
MOVE_END = bytes.fromhex(
    "500501270000005505dbffffff47000000e2139b0e0f0f36"
    "0000803f0000000000ffff0000000182")
MOVE_FLAG = bytes.fromhex(
    "500501170000005505dbffffff40000000ffff010000018f")
# Standalone Deletes for oids 0x7a6d / 0x7a6c.
DELETES = bytes.fromhex(
    "5005011300000044056d7a008044056c7a0080b9")
# Post-move PlayerUpdate for the mover.
AFTER_PU = bytes.fromhex(
    "5005011400000049dbffffff000101440000010062")
SECOND_MSG = bytes.fromhex(
    "5005011c00000055054523018007000000000a0014"
    "a1b2c30000803f00")
SECOND_MSG2 = bytes.fromhex(
    "5005011c00000055054523018007000000000a0014"
    "a1b2c40000803f00")

MID_RECORD = (
    "5505dbffffff070000009d16790e0f0f360000803f"
    "0200000100e2139b0e")
MODE_RECORD = (
    "5505dbffffff070000009d16790e0f0f370000803f"
    "0200000100e2139b0e")
END_RECORD = (
    "5505dbffffff47000000e2139b0e0f0f360000803f"
    "0000000000ffff00000001")
FLAG_RECORD = "5505dbffffff40000000ffff01000001"
SECOND_RECORD = (
    "55054523018007000000000a0014a1b2c30000803f")
SECOND_RECORD2 = (
    "55054523018007000000000a0014a1b2c40000803f")

WITNESS_LIMIT = (
    "target entry absent from the (5, 1) stream at "
    "baseline; only its appearance/refresh in the "
    "window can witness, so a flat read does not "
    "distinguish refusal from an unwatched target")
TIMEOUT_MSG = (
    "timeout must be a number of seconds >= 0 and "
    "<= 60 (0 checks once without waiting)")
TIMEOUT_FINITE_MSG = (
    "timeout must be a finite number of seconds "
    ">= 0 and <= 60 (0 checks once without waiting)")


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


def strip_stamp(entry, label):
    entry = dict(entry)
    seen = entry.pop("seen_at", None)
    check(isinstance(seen, float),
          label + " seen_at is a float stamp")
    return entry


def summary(object_id, kind, updates, position, mask,
            opaque, ff, record):
    return {"object_id": object_id, "kind": kind,
            "updates": updates, "position": position,
            "last_mask": mask,
            "position_opaque_hex": opaque,
            "ff_group_hex": ff,
            "last_record_hex": record}


MOVER_SUMMARY = summary(
    MOVER, "creature", 1, [57.89, 37.05], 0x07,
    "0f0f36", None, MID_RECORD)
MOVER_SUMMARY_MODE = summary(
    MOVER, "creature", 2, [57.89, 37.05], 0x07,
    "0f0f37", None, MODE_RECORD)
SECOND_SUMMARY = summary(
    SECOND, "creature", 1, [25.6, 51.2], 0x07,
    "a1b2c3", None, SECOND_RECORD)
SECOND_SUMMARY2 = summary(
    SECOND, "creature", 2, [25.6, 51.2], 0x07,
    "a1b2c4", None, SECOND_RECORD2)


def mover_entry(updates, mask, opaque, ff, record,
                position, target):
    return {"object_id": MOVER, "wire_oid": 0xFFFFFFDB,
            "kind": "creature", "position": position,
            "target": target, "updates": updates,
            "last_mask": mask,
            "position_opaque_hex": opaque,
            "ff_group_hex": ff,
            "last_record_hex": record,
            "area_generation": 0}


def stream_dict(messages=0, deletes=None, deletes_total=0,
                events=None, events_total=0,
                pu_samples=None, pu_total=0):
    return {
        "area_loaded_sent": False,
        "ticks_54_2": 0,
        "object_messages_5_1": messages,
        "client_area_messages_4_1": 0,
        "module_loaded_sent": False,
        "recorder_errors": {},
        "repository_conflicts": 0,
        "party_messages_total": 0,
        "unparsed_tails_5_1": {},
        "unparsed_tail_samples": [],
        "player_update_rest_samples": pu_samples or [],
        "object_update_events": events or [],
        "object_update_events_total": events_total,
        "object_stream_deletes": deletes or [],
        "object_stream_deletes_total": deletes_total,
        "player_update_rest_samples_total": pu_total,
        "major18_messages_total": 0,
        "major18_by_minor": {},
        "major18_samples": [],
        "repository_items": None,
        "repository_items_by_tag": {}}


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
    session._pinned_own_oid = MOVER
    session._handle_data_payload(MOVE_MID)
    return session


def toggle_golden(mode):
    return "70060a08000000%02x00" % mode


def check_result(res, want, label, elapsed_lo=0.0,
                 elapsed_hi=1.0):
    res = dict(res)
    elapsed = res.pop("elapsed_s")
    check(isinstance(elapsed, float),
          label + " elapsed_s is float")
    check(elapsed_lo <= elapsed <= elapsed_hi,
          label + " elapsed_s in range: %r" % elapsed)
    check_eq(res, want, label + " exact result")


def result(witnessed, basis, stream_delta, target_oid,
           target_delta, known, limit, own_delta,
           own_oid, before, after, records, truncated,
           appeared, disappeared, deletes_before,
           deletes_after, pu_before, pu_after):
    return {
        "witnessed": witnessed, "basis": basis,
        "stream_delta": stream_delta,
        "target_object_id": target_oid,
        "target_updates_delta": target_delta,
        "target_entry_known": known,
        "witness_limit": limit,
        "own_updates_delta": own_delta,
        "own_object_id": own_oid,
        "entry_before": before, "entry_after": after,
        "entry_records": records,
        "entry_records_truncated": truncated,
        "appeared_object_ids": appeared,
        "disappeared_object_ids": disappeared,
        "deletes_before": deletes_before,
        "deletes_after": deletes_after,
        "player_update_samples_before": pu_before,
        "player_update_samples_after": pu_after}


def run_witness(session, mode, timeout, action=None,
                object_id=None):
    errors = []

    def fire():
        try:
            action()
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    timer = None
    if action is not None:
        timer = threading.Timer(0.05, fire)
        timer.start()
    try:
        res = session.toggle_mode_witnessed(
            mode, object_id=object_id, timeout=timeout)
    finally:
        if timer is not None:
            timer.join()
    check_eq(errors, [], "timer leg raised nothing")
    return res


def delete_frame(oids):
    body = b"".join(
        b"\x44\x05" + struct.pack(
            "<I", oid | 0x80000000) for oid in oids)
    return (bytes([0x50, 0x05, 0x01])
            + (6 + len(body) + 1).to_bytes(4, "little")
            + body + b"\xb9")


def spawn_msg():
    bundled = bytes.fromhex(
        "41052c7c00800000144266660642000000000000803f"
        "00000000000000000000000050052c7c0080ffff"
        "050000004d61726961")
    rest = (bytes.fromhex("0020")
            + (1).to_bytes(4, "little")
            + bytes.fromhex("6d7a0080")
            + (0).to_bytes(4, "little") + bundled)
    body = b"\x49" + bytes.fromhex("aaffffff") + rest
    return (bytes([0x50, 0x05, 0x01])
            + (6 + len(body) + 1).to_bytes(4, "little")
            + body + b"\x00")


def main():
    # AST self-check: zero bare asserts, so no verdict
    # can vanish under -O.
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    bare = [node for node in ast.walk(tree)
            if isinstance(node, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts in file")

    # Fixture provenance cross-check: the copied live
    # captures still match their source pins byte for
    # byte (hex fragments as written there).
    with open(os.path.join(
            ROOT, "tests",
            "test_flee_witness_surface.py"),
            encoding="utf-8") as fh:
        flee_src = fh.read()
    check("500501250000005505dbffffff070000009d16790e"
          "0f0f36" in flee_src,
          "MOVE_MID provenance in flee pin")
    check("0000803f0200000100e2139b0e82" in flee_src,
          "MOVE_MID tail provenance in flee pin")
    with open(os.path.join(
            ROOT, "tests", "test_object_stream.py"),
            encoding="utf-8") as fh:
        stream_src = fh.read()
    check("5005011300000044056d7a008044056c7a0080b9"
          in stream_src,
          "DELETES provenance in object-stream pin")
    check("5005011400000049dbffffff000101440000010062"
          in stream_src,
          "AFTER_PU provenance in object-stream pin")
    diff = [i for i, (a, b) in enumerate(
        zip(MOVE_MID, MOVE_MID_MODE)) if a != b]
    check_eq(len(MOVE_MID), len(MOVE_MID_MODE),
             "mode fixture same length")
    check_eq(diff, [23], "mode fixture one byte differs")
    check_eq((MOVE_MID[23], MOVE_MID_MODE[23]),
             (0x36, 0x37), "mode fixture opaque flip")
    check_eq(delete_frame([0x7A6D, 0x7A6C]), DELETES,
             "delete frame builder matches capture")

    # Fresh session state.
    fresh = PlayerSession()
    check_eq(fresh.state, "disconnected", "fresh state")
    check_eq(fresh.object_stream, {}, "fresh stream")
    check_eq(fresh.object_stream_messages, 0,
             "fresh message total")
    check_eq(fresh.object_stream_deletes.maxlen, 100,
             "deletes deque maxlen")
    check_eq(fresh.object_update_events.maxlen, 100,
             "events deque maxlen")
    check_eq(fresh.object_stream_deletes_total, 0,
             "fresh deletes total")
    check_eq(fresh.object_update_events_total, 0,
             "fresh events total")
    check_eq(
        fresh.object_stream_player_update_samples_total,
        0, "fresh player-update total")
    check_eq(drain(fresh), [], "fresh queue empty")
    check_eq(PlayerSession._entry_witness_summary(None),
             None, "summary of absent entry")
    check_eq(
        PlayerSession._entry_witness_summary(
            {"object_id": 7}),
        summary(7, None, None, None, None, None, None,
                None),
        "summary of sparse hand entry")

    # Entry retains the exact last record bytes, so a
    # position-only refresh is diffable after the fact
    # instead of only in the evictable witness deque
    # (which excludes mask 0x07 by design).
    s = PlayerSession()
    s._handle_data_payload(MOVE_MID)
    check_eq(strip_stamp(s.object_stream[MOVER], "mid"),
             mover_entry(1, 0x07, "0f0f36", None,
                         MID_RECORD, [57.89, 37.05],
                         [50.9, 37.39]),
             "exact entry after MOVE_MID")
    snap = s.perception_snapshot()
    check_eq(snap["stream"], stream_dict(messages=1),
             "exact stream after MOVE_MID")
    check_eq(snap["own"],
             {"name": None, "resref": None,
              "object_id": None,
              "object_id_ambiguous": False,
              "same_name_object_ids": []},
             "exact own block, unpinned session")
    objects = [dict(o) for o in snap["objects"]]
    age = objects[0].pop("age_s")
    check(isinstance(age, float) and age >= 0,
          "object age_s float")
    want_object = mover_entry(
        1, 0x07, "0f0f36", None, MID_RECORD,
        [57.89, 37.05], [50.9, 37.39])
    want_object["stale_area"] = False
    check_eq(objects, [want_object],
             "exact perception object after MOVE_MID")

    # Second-update overwrite: the mode-flipped record
    # replaces mask/opaque/record and bumps updates.
    s._handle_data_payload(MOVE_MID_MODE)
    check_eq(strip_stamp(s.object_stream[MOVER], "mode"),
             mover_entry(2, 0x07, "0f0f37", None,
                         MODE_RECORD, [57.89, 37.05],
                         [50.9, 37.39]),
             "exact entry after mode-flip overwrite")
    check_eq(s.object_update_events_total, 0,
             "mask 0x07 stays out of witness deque")

    # Non-position masks: 0x47 carries ff group and
    # clears target; 0x40 has no position group, so
    # opaque clears to None while position/target are
    # retained stale (residual, pinned not endorsed).
    s._handle_data_payload(MOVE_END)
    check_eq(strip_stamp(s.object_stream[MOVER], "end"),
             mover_entry(3, 0x47, "0f0f36",
                         "ffff00000001", END_RECORD,
                         [50.9, 37.39], None),
             "exact entry after MOVE_END")
    s._handle_data_payload(MOVE_FLAG)
    check_eq(strip_stamp(s.object_stream[MOVER], "flag"),
             mover_entry(4, 0x40, None,
                         "ffff01000001", FLAG_RECORD,
                         [50.9, 37.39], None),
             "exact entry after MOVE_FLAG stale position")
    stream = s.perception_snapshot()["stream"]
    events = [dict(e) for e in
              stream.pop("object_update_events")]
    for event in events:
        event_age = event.pop("age_s")
        check(isinstance(event_age, float)
              and event_age >= 0, "event age_s float")
    check_eq(events, [
        {"object_id": MOVER, "mask": 0x47,
         "action_target_id": None,
         "position_opaque_hex": "0f0f36",
         "ff_group_hex": "ffff00000001",
         "record_hex": END_RECORD},
        {"object_id": MOVER, "mask": 0x40,
         "action_target_id": None,
         "position_opaque_hex": None,
         "ff_group_hex": "ffff01000001",
         "record_hex": FLAG_RECORD}],
        "exact witness events for 0x47/0x40")
    want_stream = stream_dict(messages=4, events_total=2)
    want_stream.pop("object_update_events")
    check_eq(stream, want_stream,
             "exact stream after mask matrix")

    # Second identity: distinct oid/opaque/record, so
    # copied candidate bytes cannot pass.
    s._handle_data_payload(SECOND_MSG)
    check_eq(
        strip_stamp(s.object_stream[SECOND], "second"),
        {"object_id": SECOND, "wire_oid": 0x80012345,
         "kind": "creature", "position": [25.6, 51.2],
         "target": None, "updates": 1, "last_mask": 0x07,
         "position_opaque_hex": "a1b2c3",
         "ff_group_hex": None,
         "last_record_hex": SECOND_RECORD,
         "area_generation": 0},
        "exact second-identity entry")

    # PlayerUpdate interaction: refreshes an existing
    # entry stamp/updates only (record retained), and
    # never mints an entry for an absent oid.
    pu = PlayerSession()
    pu._handle_data_payload(MOVE_MID)
    pu._handle_data_payload(AFTER_PU)
    check_eq(strip_stamp(pu.object_stream[MOVER], "pu"),
             mover_entry(2, 0x07, "0f0f36", None,
                         MID_RECORD, [57.89, 37.05],
                         [50.9, 37.39]),
             "PlayerUpdate bumps updates, record retained")
    pu_stream = pu.perception_snapshot()["stream"]
    samples = [dict(e) for e in
               pu_stream.pop("player_update_rest_samples")]
    for sample in samples:
        sample_age = sample.pop("age_s")
        check(isinstance(sample_age, float)
              and sample_age >= 0, "sample age_s float")
    check_eq(samples, [{
        "object_id": MOVER, "rest_len": 8,
        "rest_hex": "0001014400000100", "mask": 0x0100,
        "body_len": 8, "bundled_hex": "",
        "header_hex": "50050114000000",
        "raw_hex": AFTER_PU.hex()}],
        "exact player-update sample")
    want_pu_stream = stream_dict(messages=2, pu_total=1)
    want_pu_stream.pop("player_update_rest_samples")
    check_eq(pu_stream, want_pu_stream,
             "exact stream after PlayerUpdate")
    pu_absent = PlayerSession()
    pu_absent._handle_data_payload(AFTER_PU)
    check_eq(pu_absent.object_stream, {},
             "PlayerUpdate mints no entry")
    check_eq(
        pu_absent.object_stream_player_update_samples_total,
        1, "absent PlayerUpdate still sampled")

    # Bundled Add interaction: wire-parsed appearance
    # with name/position, no last-record fields.
    spawn = PlayerSession()
    spawn._handle_data_payload(spawn_msg())
    check_eq(
        strip_stamp(spawn.object_stream[0x7C2C], "spawn"),
        {"object_id": 0x7C2C, "wire_oid": 0x80007C2C,
         "kind": "creature", "position": [37.0, 33.6],
         "target": None, "updates": 1, "name": "Maria",
         "area_generation": 0},
        "exact bundled-add entry")
    check_eq(spawn.object_stream_messages, 1,
             "spawn message counted once")
    check_eq(
        spawn.object_stream_player_update_samples_total,
        1, "spawn carrier PlayerUpdate sampled")

    # Delete tombstones: exact dicts both ways, absent
    # oid never mints, re-delete and own-oid legs.
    d = PlayerSession()
    d._handle_data_payload(MOVE_MID)
    d.object_stream[0x7A6D] = {
        "object_id": 0x7A6D, "kind": "creature",
        "position": [1.0, 2.0], "target": None,
        "updates": 1, "seen_at": 0.0}
    d._handle_data_payload(DELETES)
    check_eq(sorted(d.object_stream), [MOVER],
             "delete pops present, absent never mints")
    d_stream = d.perception_snapshot()["stream"]
    tombstones = [dict(t) for t in
                  d_stream["object_stream_deletes"]]
    for tomb in tombstones:
        tomb_age = tomb.pop("age_s")
        check(isinstance(tomb_age, float)
              and tomb_age >= 0, "tombstone age_s float")
    check_eq(tombstones, [
        {"object_id": 0x7A6D, "was_present": True},
        {"object_id": 0x7A6C, "was_present": False}],
        "exact tombstones")
    check_eq(d_stream,
             stream_dict(messages=2,
                         deletes=d_stream[
                             "object_stream_deletes"],
                         deletes_total=2),
             "exact stream after deletes")
    d._handle_data_payload(DELETES)
    check_eq(
        [(t["object_id"], t["was_present"]) for t in
         d.perception_snapshot()["stream"][
             "object_stream_deletes"]],
        [(0x7A6D, True), (0x7A6C, False),
         (0x7A6D, False), (0x7A6C, False)],
        "re-delete reads was_present False")
    check_eq(d.object_stream_deletes_total, 4,
             "re-delete total")
    own_del = PlayerSession()
    own_del._handle_data_payload(MOVE_MID)
    own_del._handle_data_payload(
        delete_frame([MOVER, 0x7A6C]))
    check_eq(own_del.object_stream, {},
             "own-oid delete pops own entry")
    check_eq(
        [(t["object_id"], t["was_present"]) for t in
         own_del.perception_snapshot()["stream"][
             "object_stream_deletes"]],
        [(MOVER, True), (0x7A6C, False)],
        "own-oid tombstone")

    # Eviction: 110 deletes, deque retains 100,
    # snapshot shows last 20, total diverges.
    evict = PlayerSession()
    for i in range(0, 110, 2):
        evict._handle_data_payload(
            delete_frame([0x1000 + i, 0x1000 + i + 1]))
    e_stream = evict.perception_snapshot()["stream"]
    check_eq(e_stream["object_stream_deletes_total"],
             110, "eviction total")
    check_eq(len(evict.object_stream_deletes), 100,
             "eviction deque retained")
    check_eq(len(e_stream["object_stream_deletes"]), 20,
             "snapshot last-20 truncation")
    check_eq(e_stream["object_stream_deletes"][0][
                 "object_id"], 0x105A,
             "snapshot window first oid")
    check_eq(e_stream["object_stream_deletes"][-1][
                 "object_id"], 0x106D,
             "snapshot window last oid")
    check_eq(evict.object_stream, {},
             "absent deletes mint nothing at volume")

    # Builder matrix: golden bytes per mode, counter-
    # spell oid form, exact refusals, and the UseSkill
    # search negative control (distinct verb bytes).
    for mode in (0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12):
        check_eq(build_input_toggle_mode(mode).hex(),
                 toggle_golden(mode),
                 "golden toggle bytes mode %d" % mode)
    check_eq(build_input_toggle_mode(5, 0x7A6D).hex(),
             "70060a0c000000056d7a000000",
             "golden counterspell bytes")
    check_eq(build_input_use_skill(14, MOVER).hex(),
             "700607190000000e00dbffff7f00000000000000"
             "000000000000",
             "golden UseSkill search bytes")
    check(build_input_use_skill(14, MOVER)
          != build_input_toggle_mode(0),
          "search verb distinct from detect toggle")
    for args, needle in [
            ((5,), "counterspell (mode 5) needs the "
                   "target object_id"),
            ((0, 0x7A6D), "only counterspell (mode 5) "
                          "carries an object_id"),
            ((-1,), "mode must be 0..12, got -1"),
            ((13,), "mode must be 0..12, got 13"),
            ((True,), "mode must be 0..12, got True"),
            ((1.0,), "mode must be 0..12, got 1.0"),
            (("1",), "mode must be 0..12, got '1'"),
            ((5, 0), "not the module object 0"),
            ((5, -1), "not OBJECT_INVALID"),
            ((5, 0x100000000),
             "object_id must be an object id")]:
        check_raises(
            ValueError,
            lambda a=args: build_input_toggle_mode(*a),
            "builder refusal %r" % (args,), needle)

    # Accepted own-entry toggle with a wire-parsed
    # appearance riding the window: exact result,
    # absolute brackets, golden queue bytes.
    s2 = fresh_world()

    def accept():
        s2._handle_data_payload(spawn_msg())
        s2._handle_data_payload(MOVE_MID_MODE)

    res = run_witness(s2, 0, 2.0, accept)
    check_result(res, result(
        True, "own_entry", 2, MOVER, 1, True, None, 1,
        MOVER, MOVER_SUMMARY, MOVER_SUMMARY_MODE,
        [MOVER_SUMMARY_MODE], False, [0x7C2C], [],
        0, 0, 0, 1), "accepted detect toggle")
    check_eq(drain(s2), [toggle_golden(0)],
             "accepted leg queue bytes")

    # Flat refusal read still carries the baseline.
    res = run_witness(s2, 3, 0.2)
    flat_summary = summary(
        MOVER, "creature", 2, [57.89, 37.05], 0x07,
        "0f0f37", None, MODE_RECORD)
    check_result(res, result(
        False, None, 0, MOVER, 0, True, None, 0, MOVER,
        flat_summary, flat_summary, [], False, [], [],
        0, 0, 1, 1), "flat power-attack toggle",
        elapsed_lo=0.2, elapsed_hi=1.0)
    check_eq(drain(s2), [toggle_golden(3)],
             "flat leg queue bytes")

    # Timeout 0 checks once without waiting.
    s3 = fresh_world()
    res = run_witness(s3, 2, 0)
    check_result(res, result(
        False, None, 0, MOVER, 0, True, None, 0, MOVER,
        MOVER_SUMMARY, MOVER_SUMMARY, [], False, [], [],
        0, 0, 0, 0), "timeout-zero check once",
        elapsed_lo=0.0, elapsed_hi=0.0)
    check_eq(drain(s3), [toggle_golden(2)],
             "timeout-zero queue bytes")

    # Contamination: another entry refreshing in the
    # window is a stream delta, never witnessed.
    s4 = fresh_world()
    s4._handle_data_payload(SECOND_MSG)
    res = run_witness(
        s4, 0, 0.35,
        lambda: s4._handle_data_payload(SECOND_MSG2))
    check_result(res, result(
        False, None, 1, MOVER, 0, True, None, 0, MOVER,
        MOVER_SUMMARY, MOVER_SUMMARY, [], False, [], [],
        0, 0, 0, 0), "contamination leg",
        elapsed_lo=0.3, elapsed_hi=1.0)
    check_eq(drain(s4), [toggle_golden(0)],
             "contamination queue bytes")

    # Multiple records inside one poll: delta 3, one
    # record captured, truncation named.
    s5 = fresh_world()

    def triple():
        for _ in range(3):
            s5._handle_data_payload(MOVE_MID_MODE)

    res = run_witness(s5, 0, 2.0, triple)
    trunc_summary = summary(
        MOVER, "creature", 4, [57.89, 37.05], 0x07,
        "0f0f37", None, MODE_RECORD)
    check_result(res, result(
        True, "own_entry", 3, MOVER, 3, True, None, 3,
        MOVER, MOVER_SUMMARY, trunc_summary,
        [trunc_summary], True, [], [], 0, 0, 0, 0),
        "truncated records leg")
    check_eq(drain(s5), [toggle_golden(0)],
             "truncation queue bytes")

    # Disappeared oid + Delete bracket movement.
    s6 = fresh_world()
    s6.object_stream[0x7A6D] = {
        "object_id": 0x7A6D, "kind": "creature",
        "position": [1.0, 2.0], "target": None,
        "updates": 1, "seen_at": 0.0}

    def vanish():
        s6._handle_data_payload(DELETES)
        s6._handle_data_payload(MOVE_MID_MODE)

    res = run_witness(s6, 1, 2.0, vanish)
    check_result(res, result(
        True, "own_entry", 2, MOVER, 1, True, None, 1,
        MOVER, MOVER_SUMMARY, MOVER_SUMMARY_MODE,
        [MOVER_SUMMARY_MODE], False, [], [0x7A6D],
        0, 2, 0, 0), "disappeared leg")
    check_eq(drain(s6), [toggle_golden(1)],
             "disappeared queue bytes")

    # PlayerUpdate + Deletes + refresh all riding the
    # window: both brackets move absolutely; the
    # PlayerUpdate bump counts in the updates delta.
    s7 = fresh_world()
    s7.object_stream[0x7A6D] = {
        "object_id": 0x7A6D, "kind": "creature",
        "position": [1.0, 2.0], "target": None,
        "updates": 1, "seen_at": 0.0}

    def ride():
        s7._handle_data_payload(AFTER_PU)
        s7._handle_data_payload(DELETES)
        s7._handle_data_payload(MOVE_MID_MODE)

    res = run_witness(s7, 0, 2.0, ride)
    ride_summary = summary(
        MOVER, "creature", 3, [57.89, 37.05], 0x07,
        "0f0f37", None, MODE_RECORD)
    check_result(res, result(
        True, "own_entry", 3, MOVER, 2, True, None, 2,
        MOVER, MOVER_SUMMARY, ride_summary,
        [ride_summary], True, [], [0x7A6D],
        0, 2, 0, 1), "bracket-movement leg")
    check_eq(drain(s7), [toggle_golden(0)],
             "bracket queue bytes")

    # Residual: a PlayerUpdate alone witnesses
    # own_entry with byte-identical records.
    s8 = fresh_world()
    res = run_witness(
        s8, 0, 2.0,
        lambda: s8._handle_data_payload(AFTER_PU))
    pu_summary = summary(
        MOVER, "creature", 2, [57.89, 37.05], 0x07,
        "0f0f36", None, MID_RECORD)
    check_result(res, result(
        True, "own_entry", 1, MOVER, 1, True, None, 1,
        MOVER, MOVER_SUMMARY, pu_summary, [pu_summary],
        False, [], [], 0, 0, 0, 1),
        "player-update-only residual leg")
    check_eq(drain(s8), [toggle_golden(0)],
             "player-update-only queue bytes")

    # Targeted counterspell, target known at baseline.
    s9 = fresh_world()
    s9._handle_data_payload(SECOND_MSG)
    res = run_witness(
        s9, 5, 2.0,
        lambda: s9._handle_data_payload(SECOND_MSG2),
        object_id=SECOND)
    check_result(res, result(
        True, "target_entry", 1, SECOND, 1, True, None,
        None, MOVER, SECOND_SUMMARY, SECOND_SUMMARY2,
        [SECOND_SUMMARY2], False, [], [], 0, 0, 0, 0),
        "targeted counterspell leg")
    check_eq(drain(s9),
             ["70060a0c000000054523010000"],
             "counterspell queue bytes")

    # Target absent at baseline, appears with two
    # refreshes inside one poll: appearance-anchored
    # delta reads 1 (residual undercount), limit text
    # exact.
    s10 = fresh_world()

    def appear_twice():
        s10._handle_data_payload(SECOND_MSG)
        s10._handle_data_payload(SECOND_MSG2)

    res = run_witness(s10, 5, 2.0, appear_twice,
                      object_id=SECOND)
    check_result(res, result(
        True, "target_entry", 2, SECOND, 1, False,
        WITNESS_LIMIT, None, MOVER, None,
        SECOND_SUMMARY2, [SECOND_SUMMARY2], False,
        [SECOND], [], 0, 0, 0, 0),
        "target-appears leg")
    check_eq(drain(s10),
             ["70060a0c000000054523010000"],
             "target-appears queue bytes")

    # Target absent and flat: limit text carries the
    # ambiguity, delta None.
    s11 = fresh_world()
    res = run_witness(s11, 5, 0.2, object_id=SECOND)
    check_result(res, result(
        False, None, 0, SECOND, None, False,
        WITNESS_LIMIT, None, MOVER, None, None, [],
        False, [], [], 0, 0, 0, 0),
        "target-absent flat leg",
        elapsed_lo=0.2, elapsed_hi=1.0)
    check_eq(drain(s11),
             ["70060a0c000000054523010000"],
             "target-absent queue bytes")

    # Own oid unknown: stream_only fallback, accepted
    # and flat forms.
    s12 = PlayerSession()
    s12.state = "in-world"
    res = run_witness(
        s12, 1, 2.0,
        lambda: s12._handle_data_payload(MOVE_MID))
    check_result(res, result(
        True, "stream_only", 1, None, None, False, None,
        None, None, None, None, [], False, [MOVER], [],
        0, 0, 0, 0), "stream-only accepted leg")
    check_eq(drain(s12), [toggle_golden(1)],
             "stream-only queue bytes")
    s13 = PlayerSession()
    s13.state = "in-world"
    res = run_witness(s13, 1, 0)
    check_result(res, result(
        False, None, 0, None, None, False, None, None,
        None, None, None, [], False, [], [],
        0, 0, 0, 0), "stream-only flat leg",
        elapsed_lo=0.0, elapsed_hi=0.0)
    check_eq(drain(s13), [toggle_golden(1)],
             "stream-only flat queue bytes")

    # High-bit oid candidate matching: caller passes
    # the wire form, entry found via masked candidate,
    # queue carries the wire oid verbatim.
    s14 = fresh_world()
    res = run_witness(
        s14, 5, 2.0,
        lambda: s14._handle_data_payload(MOVE_MID_MODE),
        object_id=MOVER | 0x80000000)
    check_result(res, result(
        True, "target_entry", 1, MOVER | 0x80000000, 1,
        True, None, None, MOVER, MOVER_SUMMARY,
        MOVER_SUMMARY_MODE, [MOVER_SUMMARY_MODE], False,
        [], [], 0, 0, 0, 0), "high-bit target leg")
    check_eq(drain(s14),
             ["70060a0c00000005dbffffff00"],
             "high-bit queue bytes")

    # Explicit own oid on counterspell reads as a self
    # toggle (own_entry basis, own delta populated).
    s15 = fresh_world()
    res = run_witness(
        s15, 5, 2.0,
        lambda: s15._handle_data_payload(MOVE_MID_MODE),
        object_id=MOVER)
    check_result(res, result(
        True, "own_entry", 1, MOVER, 1, True, None, 1,
        MOVER, MOVER_SUMMARY, MOVER_SUMMARY_MODE,
        [MOVER_SUMMARY_MODE], False, [], [],
        0, 0, 0, 0), "explicit own-oid leg")
    check_eq(drain(s15),
             ["70060a0c00000005dbffff7f00"],
             "explicit own-oid queue bytes")

    # Every bare mode sends its golden byte and reads
    # flat at timeout 0 on a known own entry.
    for mode in (0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12):
        sweep = fresh_world()
        res = run_witness(sweep, mode, 0)
        check_result(res, result(
            False, None, 0, MOVER, 0, True, None, 0,
            MOVER, MOVER_SUMMARY, MOVER_SUMMARY, [],
            False, [], [], 0, 0, 0, 0),
            "mode sweep %d" % mode,
            elapsed_lo=0.0, elapsed_hi=0.0)
        check_eq(drain(sweep), [toggle_golden(mode)],
                 "mode sweep queue %d" % mode)

    # Timeout validation matrix: exact messages, queue
    # stays empty (nothing sent on refusal).
    for bad, needle in [
            (True, TIMEOUT_MSG), (False, TIMEOUT_MSG),
            (-1, TIMEOUT_FINITE_MSG),
            (float("nan"), TIMEOUT_FINITE_MSG),
            (float("inf"), TIMEOUT_FINITE_MSG),
            (61, TIMEOUT_FINITE_MSG),
            ("x", TIMEOUT_MSG), (None, TIMEOUT_MSG)]:
        guard = fresh_world()
        exc = check_raises(
            ValueError,
            lambda g=guard, b=bad:
                g.toggle_mode_witnessed(0, timeout=b),
            "timeout refusal %r" % (bad,))
        check_eq(str(exc), needle,
                 "timeout refusal message %r" % (bad,))
        check_eq(drain(guard), [],
                 "timeout refusal sends nothing %r" % (bad,))
    # Residual: numeric-string timeout converts.
    guard = fresh_world()
    res = guard.toggle_mode_witnessed(0, timeout="0")
    check_eq(res["witnessed"], False,
             "numeric-string timeout accepted")
    check_eq(drain(guard), [toggle_golden(0)],
             "numeric-string timeout queue")

    # Pre-world guard and builder refusals through the
    # session send nothing.
    pre = PlayerSession()
    exc = check_raises(
        SessionError,
        lambda: pre.toggle_mode_witnessed(0, timeout=0),
        "pre-world witnessed toggle")
    check_eq(str(exc),
             "cannot toggle a mode while session is "
             "disconnected", "pre-world message")
    check_eq(drain(pre), [], "pre-world sends nothing")
    exc = check_raises(
        SessionError, lambda: pre.toggle_mode(0),
        "pre-world bare toggle")
    check_eq(drain(pre), [], "pre-world bare sends none")
    world = fresh_world()
    check_raises(ValueError, lambda: world.toggle_mode(5),
                 "session counterspell without oid",
                 "counterspell (mode 5) needs")
    check_raises(
        ValueError, lambda: world.toggle_mode(0, SECOND),
        "session bare mode with oid",
        "only counterspell (mode 5) carries")
    check_raises(ValueError, lambda: world.toggle_mode(13),
                 "session mode out of range",
                 "mode must be 0..12, got 13")
    check_eq(drain(world), [],
             "session builder refusals send nothing")
    world.toggle_mode(1)
    check_eq(drain(world), [toggle_golden(1)],
             "bare toggle queue bytes")

    # Tool and registry surface.
    check_eq(server._MODE_NAMES, {
        "detect": 0, "stealth": 1, "parry": 2,
        "power_attack": 3, "improved_power_attack": 4,
        "counterspell": 5, "flurry": 6, "rapid_shot": 7,
        "expertise": 8, "improved_expertise": 9,
        "defensive_cast": 10, "dirty_fighting": 11},
        "exact mode name table")
    entries = [t for t in server.TOOLS
               if t["name"] == "player_toggle_mode"]
    check_eq(len(entries), 1, "one registry entry")
    entry = entries[0]
    check(entry["handler"] is server.tool_player_toggle_mode,
          "registry handler identity")
    check_eq(entry["inputSchema"], {
        "type": "object",
        "properties": {"mode": {},
                       "object_id": {"type": "integer"},
                       "timeout": {"type": "number"}},
        "required": ["mode"]}, "exact registry schema")
    check_eq(entry["description"],
             "Toggle an action mode (wire 6/0A "
             "ToggleMode): 'mode' name or int - "
             "detect 0, stealth 1, parry 2, "
             "power_attack 3, improved_power_attack 4, "
             "counterspell 5 (needs object_id = "
             "caster to counter), flurry 6, "
             "rapid_shot 7, expertise 8, "
             "improved_expertise 9, defensive_cast 10, "
             "dirty_fighting 11. Instant server-side "
             "flip; toggle again to turn off. No queue "
             "record; watches for the acceptance "
             "witness (the toggle target (5, 1) entry "
             "refresh - own entry, or the object_id "
             "entry for counterspell; flat stream is "
             "the feat/skill-gated refusal pattern). "
             "Optional timeout seconds (default 6, max "
             "60; 0 checks once without waiting). "
             "Acceptance is not mode-state or effect "
             "proof.", "exact registry description")
    check_eq(sorted(entry), ["description", "handler",
                             "inputSchema", "name"],
             "registry entry key set")

    class FakePlayer:
        def __init__(self, res=None, error=None):
            self.res = res
            self.error = error
            self.calls = []

        def toggle_mode_witnessed(self, mode, oid,
                                  timeout=6.0):
            self.calls.append((mode, oid, timeout))
            if self.error is not None:
                raise self.error
            return self.res

    original_player = server.CTX.player
    try:
        # Refusal matrix: exact messages, session never
        # called.
        fake = FakePlayer()
        server.CTX.player = fake
        mode_msg = (
            "player_toggle_mode needs 'mode' (name or "
            "integer 0-12); got %r - a bool/float/"
            "string/out-of-range mode would silently "
            "toggle a different mode (True is stealth)")
        name_msg = (
            "'mode' must be one of counterspell / "
            "defensive_cast / detect / dirty_fighting / "
            "expertise / flurry / improved_expertise / "
            "improved_power_attack / parry / "
            "power_attack / rapid_shot / stealth or "
            "its integer (got %r)")
        for args, want in [
                ({}, mode_msg % None),
                ({"mode": "bogus"}, name_msg % "bogus"),
                ({"mode": "5"}, name_msg % "5"),
                ({"mode": True}, mode_msg % True),
                ({"mode": 1.0}, mode_msg % 1.0),
                ({"mode": 13}, mode_msg % 13),
                ({"mode": -1}, mode_msg % -1),
                ({"mode": 5},
                 "player_toggle_mode counterspell "
                 "(mode 5) needs 'object_id' (the "
                 "caster to counter)"),
                ({"mode": 0, "object_id": 0x7A6D},
                 "player_toggle_mode only counterspell "
                 "(mode 5) takes 'object_id'; other "
                 "modes are the bare mode byte"),
                ({"mode": 5, "object_id": True},
                 "player_toggle_mode needs integer "
                 "'object_id', got True - a bool/float "
                 "oid would silently target a "
                 "different object"),
                ({"mode": 5, "object_id": 1.5},
                 "player_toggle_mode needs integer "
                 "'object_id', got 1.5 - a bool/float "
                 "oid would silently target a "
                 "different object"),
                ({"mode": 5, "object_id": 0},
                 "player_toggle_mode 'object_id' must "
                 "be a positive 32-bit object id, got "
                 "0 - 0/negative/over-range oids mask "
                 "to a different object on the wire"),
                ({"mode": 5, "object_id": -1},
                 "player_toggle_mode 'object_id' must "
                 "be a positive 32-bit object id, got "
                 "-1 - 0/negative/over-range oids mask "
                 "to a different object on the wire"),
                ({"mode": 0, "timeout": True},
                 "player_toggle_mode timeout must be a "
                 "number of seconds >= 0 and <= 60 (0 "
                 "checks once without waiting)"),
                ({"mode": 0, "timeout": -1},
                 "player_toggle_mode timeout must be a "
                 "finite number of seconds >= 0 and "
                 "<= 60 (0 checks once without "
                 "waiting)"),
                ({"mode": 0, "timeout": float("nan")},
                 "player_toggle_mode timeout must be a "
                 "finite number of seconds >= 0 and "
                 "<= 60 (0 checks once without "
                 "waiting)"),
                ({"mode": 0, "timeout": float("inf")},
                 "player_toggle_mode timeout must be a "
                 "finite number of seconds >= 0 and "
                 "<= 60 (0 checks once without "
                 "waiting)"),
                ({"mode": 0, "timeout": 61},
                 "player_toggle_mode timeout must be a "
                 "finite number of seconds >= 0 and "
                 "<= 60 (0 checks once without "
                 "waiting)"),
                ({"mode": 0, "timeout": "x"},
                 "player_toggle_mode timeout must be a "
                 "number of seconds >= 0 and <= 60 (0 "
                 "checks once without waiting)")]:
            exc = check_raises(
                server.ToolError,
                lambda a=args:
                    server.tool_player_toggle_mode(a),
                "tool refusal %r" % (args,))
            check_eq(str(exc), want,
                     "tool refusal message %r" % (args,))
        check_eq(fake.calls, [],
                 "tool refusals never reach session")

        # Rendered legs: exact text and exact calls.
        base = {
            "witnessed": True, "basis": "own_entry",
            "stream_delta": 1, "target_updates_delta": 1,
            "elapsed_s": 0.1,
            "entry_before": {
                "last_mask": 7,
                "position_opaque_hex": "0f0f36",
                "ff_group_hex": None,
                "last_record_hex": "aa"},
            "entry_after": {
                "last_mask": 7,
                "position_opaque_hex": "0f0f37",
                "ff_group_hex": None,
                "last_record_hex": "bb"},
            "appeared_object_ids": [0x7A6D],
            "disappeared_object_ids": [],
            "witness_limit": None}
        render_cases = [
            ({"mode": "detect"}, base,
             [(0, None, 6.0)],
             "Toggle detect sent (wire message 6/0A). "
             "Instant server-side mode flip, no queue "
             "record; toggling again turns it off. "
             "Acceptance witness (own_entry): (5, 1) "
             "stream delta 1, own-entry updates delta "
             "1 within 0.1 s - the pattern accepted "
             "toggles showed live. Mode state itself "
             "is unparsed; this is not effect proof, "
             "so confirm the mode effect (combat "
             "delta, perception change, detection) "
             "before claiming the verb works. "
             "own-entry before: mask 0x0007 opaque "
             "0f0f36 ff - record aa; after: mask "
             "0x0007 opaque 0f0f37 ff - record bb. "
             "Appeared oids: 0x00007a6d; disappeared "
             "oids: none."),
            ({"mode": 3, "timeout": 0.2},
             dict(base, witnessed=False, basis=None,
                  stream_delta=0, target_updates_delta=0,
                  appeared_object_ids=[]),
             [(3, None, 0.2)],
             "Toggle power_attack sent (wire message "
             "6/0A). Instant server-side mode flip, no "
             "queue record; toggling again turns it "
             "off. No acceptance witness within 0.2 s "
             "((5, 1) stream delta 0, own-entry "
             "updates delta 0). Flat is the pattern a "
             "feat/skill-gated refusal showed live (a "
             "mode the creature lacks refuses silently "
             "server-side); a stream delta without a "
             "own-entry refresh is contamination, not "
             "acceptance. Not proof the send was "
             "dropped. own-entry before: mask 0x0007 "
             "opaque 0f0f36 ff - record aa; after: "
             "mask 0x0007 opaque 0f0f37 ff - record "
             "bb."),
            ({"mode": 5, "object_id": 0x7A6D},
             dict(base, basis="target_entry"),
             [(5, 0x7A6D, 6.0)],
             "Toggle counterspell on caster "
             "0x00007a6d sent (wire message 6/0A). "
             "Instant server-side mode flip, no queue "
             "record; toggling again turns it off. "
             "Acceptance witness (target_entry): "
             "(5, 1) stream delta 1, target-entry "
             "updates delta 1 within 0.1 s - the "
             "pattern accepted toggles showed live. "
             "Mode state itself is unparsed; this is "
             "not effect proof, so confirm the mode "
             "effect (combat delta, perception "
             "change, detection) before claiming the "
             "verb works. target-entry before: mask "
             "0x0007 opaque 0f0f36 ff - record aa; "
             "after: mask 0x0007 opaque 0f0f37 ff - "
             "record bb. Appeared oids: 0x00007a6d; "
             "disappeared oids: none."),
            ({"mode": 12},
             dict(base, witnessed=False, basis=None,
                  witness_limit="lim text",
                  entry_before=None, entry_after=None,
                  appeared_object_ids=[],
                  disappeared_object_ids=[0x7A6C]),
             [(12, None, 6.0)],
             "Toggle mode 12 sent (wire message 6/0A). "
             "Instant server-side mode flip, no queue "
             "record; toggling again turns it off. No "
             "acceptance witness within 6 s ((5, 1) "
             "stream delta 1, own-entry updates delta "
             "1). Flat is the pattern a feat/skill-"
             "gated refusal showed live (a mode the "
             "creature lacks refuses silently "
             "server-side); a stream delta without a "
             "own-entry refresh is contamination, not "
             "acceptance. Not proof the send was "
             "dropped. Witness limit: lim text. "
             "own-entry before: absent; after: "
             "absent. Appeared oids: none; "
             "disappeared oids: 0x00007a6c.")]
        for args, res, calls, text in render_cases:
            fake = FakePlayer(res=res)
            server.CTX.player = fake
            out = server.tool_player_toggle_mode(args)
            check_eq(out, {"content": [{
                "type": "text", "text": text}],
                "isError": False},
                "rendered tool text %r" % (args,))
            check_eq(fake.calls, calls,
                     "tool session call %r" % (args,))

        # Session/Value errors shape as ToolError.
        for error in [
                SessionError(
                    "cannot toggle a mode while session "
                    "is disconnected"),
                ValueError(TIMEOUT_MSG)]:
            server.CTX.player = FakePlayer(error=error)
            exc = check_raises(
                server.ToolError,
                lambda: server.tool_player_toggle_mode(
                    {"mode": 0}),
                "tool error shaping %r" % (error,))
            check_eq(str(exc), str(error),
                     "tool error message preserved")
    finally:
        server.CTX.player = original_player

    print("test_mode_toggle_witness_surface: PASS "
          "(%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
