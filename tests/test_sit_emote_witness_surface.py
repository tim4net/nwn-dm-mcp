#!/usr/bin/env python3
"""Sit/emotes witness surface (#278, Batch 0 desk pin).

Desk verdict: emotes ride QuickChat (22, 0) plus text
chat; sit has no voice entry and no dedicated input
verb, so sit is the player_use (6, 0x0B) seat-placeable
leg. The owed witness is a second seat perceiving the
seated state, which must ride the (5, 1) UpdateObject
stream. That capture was not diffable from the tool
surface: parse_object_update dropped the position
group opaque bytes and the mask-0x40 ff group, and the
session retained raw witness events only for mask
0x40 records, so a seated-state record on any other
mask vanished. These pins keep every candidate byte.

Fixtures are the live captures already pinned in
tests/test_object_stream.py (2026-12-04 mover walk,
2026-12-06 use action state); the unknown-mask record
is synthetic head-only and claims no wire semantics.
Synthetic second-identity legs use a distinct wire oid
and distinct opaque bytes per leg so swapped or copied
candidate bytes cannot pass.

Audit-hardened (#557): every verdict goes through
check() / check_eq() / check_raises() with an explicit
counter, so the verdict survives python3 -O (bare
asserts vanish there and the old PASS print was
unconditional); an AST self-check pins zero bare
asserts in this file. Record, entry, event, summary,
and perception dicts are pinned exactly (key sets and
values, timestamps stripped and type-checked) instead
of by subset. Seated-to-standing and standing-to-
seated overwrite legs, unknown/combined-mask parser
and session legs, the full retention mask matrix,
multi-record messages, deque eviction at maxlen=100,
perception last-20 truncation, both summary views,
the QuickChat / UseObject verb encoders, malformed
payloads, and fresh-session state are all pinned.

Residuals pinned as-is so a change is a visible diff,
not endorsed as contract: a small wire oid (top byte
0x80, middle bytes zero) reads as a leading area-
object pair, so synthetic identities must avoid that
shape; a (5, 1) frame with two trailing bytes past
the declared length still records through the session
walker; build_input_use_object accepts object_id -1
and 0; an unknown-mask record still mints a creature
entry carrying last_mask and the exact head record.

Run: python3 tests/test_sit_emote_witness_surface.py
"""
import ast
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    QUICKCHAT_MAX_ID, QUICKCHAT_NAMES, USE_FORMS,
    USE_FORM_BOTH, USE_FORM_CLOSE_INVENTORY,
    USE_FORM_LEFT_CLICK, USE_FORM_RADIAL,
    build_input_use_object, build_player_quickchat,
    parse_object_update, resolve_quickchat_voice_id)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

MOVER = 0x7FFFFFDB
MOVER_WIRE = 0xFFFFFFDB
SECOND = 0x12345
SECOND_WIRE = 0x80012345
CHECKS = [0]

MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")
MOVE_END = bytes.fromhex(
    "500501270000005505dbffffff47000000e2139b0e0f0f36"
    "0000803f0000000000ffff0000000182")
MOVE_FLAG = bytes.fromhex(
    "500501170000005505dbffffff40000000ffff010000018f")
MID_RECORD = (
    "5505dbffffff070000009d16790e0f0f360000803f"
    "0200000100e2139b0e")
END_RECORD = (
    "5505dbffffff47000000e2139b0e0f0f360000803f"
    "0000000000ffff00000001")
FLAG_RECORD = "5505dbffffff40000000ffff01000001"
ACT_RECORD = (
    "5505dbffffff42000000d701600080ffffff1a000001")
ACT_MSG = bytes.fromhex(
    "5005011d000000" + ACT_RECORD + "00")
SECOND_POS_MSG = bytes.fromhex(
    "5005011c00000055054523018007000000000a0014"
    "a1b2c30000803f00")
SECOND_POS_RECORD = (
    "55054523018007000000000a0014a1b2c30000803f")
SECOND_SEATED_MSG = bytes.fromhex(
    "5005012200000055054523018047000000000a0014"
    "d4e5f60000803fffff0700000100")
SECOND_SEATED_RECORD = (
    "55054523018047000000000a0014d4e5f60000803f"
    "ffff07000001")
MULTI_MSG = bytes.fromhex(
    "500501270000005505dbffffff40000000ffff01000001"
    "55054523018040000000ffff0200000100")
SECOND_FLAG_RECORD = "55054523018040000000ffff02000001"

QUICKCHAT_TABLE = {
    "attack": 0, "healme": 4, "help": 5, "flee": 7,
    "guardme": 9, "hold": 10, "follow": 22, "group": 24,
    "hello": 34, "yes": 35, "no": 36, "stop": 37,
    "rest": 38, "bored": 39, "goodbye": 40, "thanks": 41,
    "laugh": 42, "cheer": 44}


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


def head(wire, mask, extra=b""):
    return (bytes([0x55, 0x05])
            + struct.pack("<I", wire)
            + struct.pack("<I", mask) + extra)


def pos_group(xw, yw, opaque):
    return (struct.pack("<HH", xw, yw) + opaque
            + struct.pack("<f", 1.0))


def record(wire, mask, position=None, target=None,
           action_target_id=None,
           action_target_wire_oid=None,
           action_group_hex=None,
           position_opaque_hex=None, ff_group_hex=None,
           record_hex=None, **extra):
    rec = {"kind": "update_object",
           "object_id": wire & 0x7FFFFFFF,
           "wire_oid": wire, "mask": mask,
           "position": position, "target": target,
           "action_target_id": action_target_id,
           "action_target_wire_oid":
               action_target_wire_oid,
           "action_group_hex": action_group_hex,
           "position_opaque_hex": position_opaque_hex,
           "ff_group_hex": ff_group_hex,
           "record_hex": record_hex}
    rec.update(extra)
    return rec


def entry(object_id, wire_oid, position, target, updates,
          last_mask, position_opaque_hex, ff_group_hex,
          last_record_hex):
    return {"object_id": object_id, "wire_oid": wire_oid,
            "kind": "creature", "position": position,
            "target": target, "updates": updates,
            "last_mask": last_mask,
            "position_opaque_hex": position_opaque_hex,
            "ff_group_hex": ff_group_hex,
            "last_record_hex": last_record_hex,
            "area_generation": 0}


def check_entry(sess, want, label):
    check_eq(sorted(sess.object_stream), [want["object_id"]],
             label + " entry census")
    got = dict(sess.object_stream[want["object_id"]])
    seen_at = got.pop("seen_at", None)
    check(isinstance(seen_at, float) and seen_at > 0,
          label + " seen_at stamp")
    check_eq(got, want, label + " full entry")


def check_event(ev, want, label):
    got = dict(ev)
    received_at = got.pop("received_at", None)
    check(isinstance(received_at, float)
          and received_at > 0,
          label + " received_at stamp")
    check_eq(got, want, label + " full event")


def strip_age(summary, label):
    got = dict(summary)
    age = got.pop("age_s", None)
    check(isinstance(age, (int, float))
          and 0 <= age < 5, label + " age_s sane")
    return got


def main():
    # Class 1: zero bare asserts in this file, so the
    # counted verdict is the only verdict and python3
    # -O cannot report success with zero checks run.
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(bare, [], "zero bare asserts")

    # Class 3: the msg() helper is validated against a
    # literal frame, and fixture lengths are pinned so
    # a derived-expectation drift cannot hide.
    check_eq(msg(head(MOVER_WIRE, 0x80)).hex(),
             "500501110000005505dbffffff8000000000",
             "msg helper literal frame")
    check_eq([len(MOVE_MID), len(MOVE_END),
              len(MOVE_FLAG), len(ACT_MSG),
              len(SECOND_POS_MSG),
              len(SECOND_SEATED_MSG), len(MULTI_MSG)],
             [38, 40, 24, 30, 29, 35, 40],
             "fixture lengths")
    check_eq([len(MID_RECORD), len(END_RECORD),
              len(FLAG_RECORD), len(ACT_RECORD),
              len(SECOND_POS_RECORD),
              len(SECOND_SEATED_RECORD)],
             [60, 64, 32, 44, 42, 54],
             "literal record hex lengths")

    # Classes 2+3: full record-dict pins, count and
    # identity included, literal expected hex.
    check_eq(parse_object_update(MOVE_MID), [record(
        MOVER_WIRE, 0x07, position=(57.89, 37.05),
        target=(50.9, 37.39),
        position_opaque_hex="0f0f36",
        record_hex=MID_RECORD)],
        "MOVE_MID full record")
    check_eq(parse_object_update(MOVE_END), [record(
        MOVER_WIRE, 0x47, position=(50.9, 37.39),
        position_opaque_hex="0f0f36",
        ff_group_hex="ffff00000001",
        record_hex=END_RECORD)],
        "MOVE_END full record")
    check_eq(parse_object_update(MOVE_FLAG), [record(
        MOVER_WIRE, 0x40, ff_group_hex="ffff01000001",
        record_hex=FLAG_RECORD)],
        "MOVE_FLAG full record")
    check_eq(parse_object_update(ACT_MSG), [record(
        MOVER_WIRE, 0x42, action_target_id=0x6001,
        action_target_wire_oid=0x80006001,
        action_group_hex="d701600080ffffff1a000001",
        record_hex=ACT_RECORD)],
        "mask 0x42 action-state full record")
    # Second identity, distinct opaque bytes per leg.
    check_eq(parse_object_update(SECOND_POS_MSG),
             [record(SECOND_WIRE, 0x07,
                     position=(25.6, 51.2),
                     position_opaque_hex="a1b2c3",
                     record_hex=SECOND_POS_RECORD)],
             "second oid position full record")
    check_eq(parse_object_update(SECOND_SEATED_MSG),
             [record(SECOND_WIRE, 0x47,
                     position=(25.6, 51.2),
                     position_opaque_hex="d4e5f6",
                     ff_group_hex="ffff07000001",
                     record_hex=SECOND_SEATED_RECORD)],
             "second oid seated full record")
    # Movement-target group on the second identity:
    # nonzero flag dword, one byte, target words.
    tgt = (struct.pack("<I", 1) + b"\x00"
           + struct.pack("<HH", 0x0C00, 0x1800))
    tgt_msg = msg(head(SECOND_WIRE, 0x07,
                       pos_group(0x0A00, 0x1400,
                                 bytes.fromhex("a1b2c3"))
                       + tgt))
    check_eq(parse_object_update(tgt_msg), [record(
        SECOND_WIRE, 0x07, position=(25.6, 51.2),
        target=(30.72, 61.44),
        position_opaque_hex="a1b2c3",
        record_hex=SECOND_POS_RECORD
        + "0100000000000c0018")],
        "second oid target full record")
    # Zero-flag target group (5 bytes) before the ff
    # group, the MOVE_END shape on the second identity.
    zero_tgt_msg = msg(head(
        SECOND_WIRE, 0x47,
        pos_group(0x0A00, 0x1400, bytes.fromhex("d4e5f6"))
        + struct.pack("<I", 0) + b"\x00"
        + bytes.fromhex("ffff07000001")))
    check_eq(parse_object_update(zero_tgt_msg), [record(
        SECOND_WIRE, 0x47, position=(25.6, 51.2),
        position_opaque_hex="d4e5f6",
        ff_group_hex="ffff07000001",
        record_hex="55054523018047000000000a0014"
                   "d4e5f60000803f0000000000"
                   "ffff07000001")],
        "zero-flag target plus ff full record")
    # Multi-record message: both records, wire order,
    # distinct ff bytes per identity.
    check_eq(parse_object_update(MULTI_MSG), [
        record(MOVER_WIRE, 0x40,
               ff_group_hex="ffff01000001",
               record_hex=FLAG_RECORD),
        record(SECOND_WIRE, 0x40,
               ff_group_hex="ffff02000001",
               record_hex=SECOND_FLAG_RECORD)],
        "multi-record full records")
    # Residual: a small wire oid reads as a leading
    # area-object pair; synthetic identities avoid it.
    small = msg(head(0x80001234, 0x07,
                     pos_group(0x0A00, 0x1400,
                               bytes.fromhex("a1b2c3"))))
    check_eq(parse_object_update(small), [
        {"kind": "area_object",
         "object_id": 0x12340555},
        {"kind": "unparsed_tail", "record_type": 0x07,
         "tail_len": 15,
         "tail_hex": "07000000000a0014a1b2c30000803f",
         "strings": []}],
        "small wire oid area-pair residual")

    # Class 8 (parser half): malformed inputs mint no
    # update_object record.
    check_eq(parse_object_update(None), None,
             "parser None input")
    check_eq(parse_object_update("text"), None,
             "parser str input")
    check_eq(parse_object_update(123), None,
             "parser int input")
    check_eq(parse_object_update(b"hello world!!"), None,
             "parser garbage")
    check_eq(parse_object_update(
        b"P\x05\x02" + (7).to_bytes(4, "little")), None,
        "parser non-(5,1)")
    check_eq(parse_object_update(msg(b"")), [],
             "parser empty body")
    check_eq(parse_object_update(
        bytes([0x50, 0x05, 0x01])
        + (99).to_bytes(4, "little")
        + head(MOVER_WIRE, 0x40) + b"\x00"), None,
        "parser declared-length mismatch")
    check_eq(parse_object_update(
        msg(bytes([0x55, 0x05, 0xDB, 0xFF]))),
        [{"kind": "unparsed_tail", "record_type": 0x55,
          "tail_len": 4, "tail_hex": "5505dbff",
          "strings": []}],
        "parser truncated head tail")
    check_eq(parse_object_update(
        msg(head(MOVER_WIRE, 0x07, b"\x01\x02\x03"))),
        [record(MOVER_WIRE, 0x07,
                record_hex="5505dbffffff07000000"),
         {"kind": "unparsed_tail", "record_type": 0x01,
          "tail_len": 3, "tail_hex": "010203",
          "strings": []}],
        "parser truncated position group")
    nan_group = (struct.pack("<HH", 0x0A00, 0x1400)
                 + bytes.fromhex("a1b2c3")
                 + struct.pack("<f", float("nan")))
    check_eq(parse_object_update(
        msg(head(MOVER_WIRE, 0x07, nan_group))),
        [record(MOVER_WIRE, 0x07,
                position_opaque_hex="a1b2c3",
                record_hex="5505dbffffff07000000000a0014"
                           "a1b2c30000c07f",
                position_group_invalid=True)],
        "parser NaN scale flagged, opaque kept")
    check_eq(parse_object_update(msg(head(
        MOVER_WIRE, 0x40,
        bytes.fromhex("ffff01000002")))),
        [record(MOVER_WIRE, 0x40,
                record_hex="5505dbffffff40000000"),
         {"kind": "unparsed_tail", "record_type": 0xFF,
          "tail_len": 6, "tail_hex": "ffff01000002",
          "strings": []}],
        "parser ff bad tail not consumed")

    # Class 5 (parser half): unknown-mask bits flag
    # the record, optional groups are not consumed,
    # and trailing body bytes surface as a tail.
    check_eq(parse_object_update(
        msg(head(MOVER_WIRE, 0x80))),
        [record(MOVER_WIRE, 0x80,
                record_hex="5505dbffffff80000000",
                unknown_mask_bits=0x80)],
        "unknown mask 0x80 head")
    check_eq(parse_object_update(
        msg(head(MOVER_WIRE, 0xC0))),
        [record(MOVER_WIRE, 0xC0,
                record_hex="5505dbffffffc0000000",
                unknown_mask_bits=0x80)],
        "combined mask 0xC0 head")
    check_eq(parse_object_update(msg(head(
        MOVER_WIRE, 0x80, b"\x11\x22\x33"))),
        [record(MOVER_WIRE, 0x80,
                record_hex="5505dbffffff80000000",
                unknown_mask_bits=0x80),
         {"kind": "unparsed_tail", "record_type": 0x11,
          "tail_len": 3, "tail_hex": "112233",
          "strings": []}],
        "unknown mask with body bytes tails")
    grp = pos_group(0x0A00, 0x1400,
                    bytes.fromhex("a1b2c3"))
    check_eq(parse_object_update(
        msg(head(MOVER_WIRE, 0x87, grp))),
        [record(MOVER_WIRE, 0x87,
                position=(25.6, 51.2),
                position_opaque_hex="a1b2c3",
                record_hex="5505dbffffff87000000000a0014"
                           "a1b2c30000803f",
                unknown_mask_bits=0x80)],
        "unknown plus position mask 0x87")
    check_eq(parse_object_update(msg(head(
        MOVER_WIRE, 0xC7, grp
        + bytes.fromhex("ffff01000001")))),
        [record(MOVER_WIRE, 0xC7,
                position=(25.6, 51.2),
                position_opaque_hex="a1b2c3",
                record_hex="5505dbffffffc7000000000a0014"
                           "a1b2c30000803f",
                unknown_mask_bits=0x80),
         {"kind": "unparsed_tail", "record_type": 0xFF,
          "tail_len": 6, "tail_hex": "ffff01000001",
          "strings": []}],
        "combined 0xC7 ff group not consumed")

    # Class 8: fresh-session state is pinned, not
    # assumed.
    fresh = PlayerSession()
    check_eq(fresh.object_stream, {}, "fresh stream")
    check_eq(fresh.object_stream_messages, 0,
             "fresh message count")
    check_eq(list(fresh.object_update_events), [],
             "fresh witness deque")
    check_eq(fresh.object_update_events.maxlen, 100,
             "witness deque maxlen")
    check_eq(fresh.object_update_events_total, 0,
             "fresh witness total")
    check_eq(fresh._object_update_seq, 0, "fresh seq")
    check_eq(fresh.object_stream_unparsed, {},
             "fresh unparsed census")
    snap = fresh.perception_snapshot()
    check_eq(sorted(snap),
             ["area", "characters", "heard_positions",
              "module", "objects", "own", "server_name",
              "server_texts", "server_texts_dropped",
              "server_texts_total",
              "server_texts_truncated", "state",
              "stream"],
             "fresh perception keys")
    check_eq(snap["objects"], [], "fresh objects")
    check_eq(snap["state"], "disconnected",
             "fresh state")
    check_eq(snap["stream"], {
        "area_loaded_sent": False, "ticks_54_2": 0,
        "object_messages_5_1": 0,
        "client_area_messages_4_1": 0,
        "module_loaded_sent": False,
        "recorder_errors": {},
        "repository_conflicts": 0,
        "party_messages_total": 0,
        "unparsed_tails_5_1": {},
        "unparsed_tail_samples": [],
        "player_update_rest_samples": [],
        "object_update_events": [],
        "object_update_events_total": 0,
        "object_stream_deletes": [],
        "object_stream_deletes_total": 0,
        "player_update_rest_samples_total": 0,
        "major18_messages_total": 0,
        "major18_by_minor": {},
        "major18_samples": [],
        "repository_items": None,
        "repository_items_by_tag": {}},
        "fresh perception stream")

    # Classes 4+7: observer entry full pin, event full
    # pin, both summary views, perception surface.
    s = PlayerSession()
    s._handle_data_payload(MOVE_END)
    want_entry = entry(
        MOVER, MOVER_WIRE, [50.9, 37.39], None, 1, 0x47,
        "0f0f36", "ffff00000001", END_RECORD)
    check_entry(s, want_entry, "MOVE_END observer")
    check_eq(s.object_stream_messages, 1,
             "MOVE_END message count")
    check_eq(s.object_update_events_total, 1,
             "MOVE_END witness total")
    check_eq(len(s.object_update_events), 1,
             "MOVE_END witness deque len")
    check_event(list(s.object_update_events)[0], {
        "seq": 1, "generation": 0, "object_id": MOVER,
        "mask": 0x47, "action_target_id": None,
        "position_opaque_hex": "0f0f36",
        "ff_group_hex": "ffff00000001",
        "record_hex": END_RECORD,
        "header_hex": "50050127000000",
        "raw_hex": MOVE_END.hex(),
        "oids": {0, 54, 63, 71, 255, 13839, 16256,
                 18431, 65535, 4161536, 3542799,
                 4718591, 16777216, 16776960, 33619968,
                 252615443, 252645019, 245044194,
                 333578240, 454287872, 906956558,
                 1065353216, 1207959551, 1644167168,
                 2130706432, 2145060181, 2147418112,
                 2147474181, MOVER}},
        "MOVE_END witness")
    ev = list(s.object_update_events)[0]
    check_eq(PlayerSession._action_event_summary(
        ev, ev["received_at"] + 2.34), {
        "object_id": MOVER, "mask": 0x47,
        "action_target_id": None,
        "position_opaque_hex": "0f0f36",
        "ff_group_hex": "ffff00000001",
        "record_hex": END_RECORD, "age_s": 2.3},
        "action event summary exact")
    check_eq(PlayerSession._entry_witness_summary(
        s.object_stream[MOVER]), {
        "object_id": MOVER, "kind": "creature",
        "updates": 1, "position": [50.9, 37.39],
        "last_mask": 0x47,
        "position_opaque_hex": "0f0f36",
        "ff_group_hex": "ffff00000001",
        "last_record_hex": END_RECORD},
        "entry witness summary exact")
    check_eq(PlayerSession._entry_witness_summary(None),
             None, "entry summary absent entry")
    check_eq(PlayerSession._entry_witness_summary({}), {
        "object_id": None, "kind": None,
        "updates": None, "position": None,
        "last_mask": None,
        "position_opaque_hex": None,
        "ff_group_hex": None, "last_record_hex": None},
        "entry summary empty entry")
    snap = s.perception_snapshot()
    check_eq(len(snap["objects"]), 1,
             "perception object count")
    obj = dict(snap["objects"][0])
    check_eq(obj.pop("age_s"), 0.0,
             "perception object age")
    check_eq(obj.pop("stale_area"), False,
             "perception object stale flag")
    check_eq(obj, want_entry, "perception object exact")
    check_eq([strip_age(e, "perception event")
              for e in
              snap["stream"]["object_update_events"]],
             [{"object_id": MOVER, "mask": 0x47,
               "action_target_id": None,
               "position_opaque_hex": "0f0f36",
               "ff_group_hex": "ffff00000001",
               "record_hex": END_RECORD}],
             "perception action events exact")
    check_eq(snap["stream"]["object_update_events_total"],
             1, "perception witness total")
    check_eq(snap["stream"]["object_messages_5_1"], 1,
             "perception message count")

    # Class 4: seated-to-standing transition clears
    # the ff group and refreshes opaque/record, then
    # standing-to-seated restores distinct bytes. The
    # witness deque keeps only the seated legs.
    s._handle_data_payload(MOVE_MID)
    check_entry(s, entry(
        MOVER, MOVER_WIRE, [57.89, 37.05],
        [50.9, 37.39], 2, 0x07, "0f0f36", None,
        MID_RECORD), "seated to standing")
    check_eq(s.object_update_events_total, 1,
             "standing leg adds no witness event")
    check_eq(s.object_stream_messages, 2,
             "transition message count")
    # Second identity, distinct opaque per state.
    s2 = PlayerSession()
    s2._handle_data_payload(SECOND_SEATED_MSG)
    check_entry(s2, entry(
        SECOND, SECOND_WIRE, [25.6, 51.2], None, 1,
        0x47, "d4e5f6", "ffff07000001",
        SECOND_SEATED_RECORD), "second seated")
    stood = msg(head(SECOND_WIRE, 0x07,
                     pos_group(0x0B00, 0x1500,
                               bytes.fromhex("112233"))))
    s2._handle_data_payload(stood)
    check_entry(s2, entry(
        SECOND, SECOND_WIRE, [28.16, 53.76], None, 2,
        0x07, "112233", None,
        "55054523018007000000000b00151122330000803f"),
        "second stood clears ff")
    reseated = msg(head(
        SECOND_WIRE, 0x47,
        pos_group(0x0C00, 0x1600,
                  bytes.fromhex("445566"))
        + bytes.fromhex("ffff08000001")))
    s2._handle_data_payload(reseated)
    check_entry(s2, entry(
        SECOND, SECOND_WIRE, [30.72, 56.32], None, 3,
        0x47, "445566", "ffff08000001",
        "55054523018047000000000c00164455660000803f"
        "ffff08000001"), "second reseated")
    check_eq([e["seq"] for e in s2.object_update_events],
             [1, 2], "reseat witness seqs")
    check_eq(s2.object_update_events_total, 2,
             "reseat witness total")
    # ff-only then seated: position arrives, ff bytes
    # are replaced, not merged.
    s3 = PlayerSession()
    s3._handle_data_payload(MOVE_FLAG)
    check_entry(s3, entry(
        MOVER, MOVER_WIRE, None, None, 1, 0x40, None,
        "ffff01000001", FLAG_RECORD), "ff only entry")
    s3._handle_data_payload(MOVE_END)
    check_entry(s3, entry(
        MOVER, MOVER_WIRE, [50.9, 37.39], None, 2,
        0x47, "0f0f36", "ffff00000001", END_RECORD),
        "ff only to seated")
    check_eq(s3.object_update_events_total, 2,
             "ff to seated witness total")
    # Duplicate records for one oid in one message:
    # one entry (last wins), two witness events; the
    # objects list length is pinned so a dict-keyed
    # comprehension cannot mask duplicates.
    dup = msg(head(MOVER_WIRE, 0x40,
                   bytes.fromhex("ffff01000001"))
              + head(MOVER_WIRE, 0x40,
                     bytes.fromhex("ffff09000001")))
    s4 = PlayerSession()
    s4._handle_data_payload(dup)
    check_entry(s4, entry(
        MOVER, MOVER_WIRE, None, None, 2, 0x40, None,
        "ffff09000001", "5505dbffffff40000000"
        "ffff09000001"), "duplicate oid last wins")
    check_eq(len(s4.perception_snapshot()["objects"]), 1,
             "duplicate oid one perception object")
    check_eq(s4.object_update_events_total, 2,
             "duplicate oid two witness events")
    # Multi-record, two identities, one message.
    s5 = PlayerSession()
    s5._handle_data_payload(MULTI_MSG)
    check_eq(sorted(s5.object_stream), [SECOND, MOVER],
             "multi entry census")
    check_eq(len(s5.perception_snapshot()["objects"]), 2,
             "multi perception object count")
    check_eq([(e["seq"], e["object_id"],
               e["ff_group_hex"])
              for e in s5.object_update_events],
             [(1, MOVER, "ffff01000001"),
              (2, SECOND, "ffff02000001")],
             "multi witness events ordered")
    check_eq(s5.object_update_events_total, 2,
             "multi witness total")
    check_eq(s5.object_stream_messages, 1,
             "multi one message")

    # Class 5 (session half): unknown-mask event full
    # pin including seq, generation, header, oids
    # census, and total; combined and body-carrying
    # legs retain too and census their tails.
    s6 = PlayerSession()
    unk = msg(head(MOVER_WIRE, 0x80))
    s6._handle_data_payload(unk)
    check_entry(s6, entry(
        MOVER, MOVER_WIRE, None, None, 1, 0x80, None,
        None, "5505dbffffff80000000"),
        "unknown mask entry")
    check_event(list(s6.object_update_events)[0], {
        "seq": 1, "generation": 0, "object_id": MOVER,
        "mask": 0x80, "action_target_id": None,
        "position_opaque_hex": None,
        "ff_group_hex": None,
        "record_hex": "5505dbffffff80000000",
        "header_hex": "50050111000000",
        "raw_hex": "500501110000005505dbffffff"
                   "8000000000",
        "oids": {0, 128, 33023, 8454143, 16777215,
                 2145060181, 2147474181, MOVER}},
        "unknown mask witness")
    check_eq(s6.object_update_events_total, 1,
             "unknown witness total")
    check_eq(s6.object_stream_unparsed, {},
             "unknown head no tail census")
    snap6 = s6.perception_snapshot()
    check_eq([strip_age(e, "unknown perception event")
              for e in
              snap6["stream"]["object_update_events"]],
             [{"object_id": MOVER, "mask": 0x80,
               "action_target_id": None,
               "position_opaque_hex": None,
               "ff_group_hex": None,
               "record_hex": "5505dbffffff80000000"}],
             "unknown perception event exact")
    s7 = PlayerSession()
    s7._handle_data_payload(msg(head(
        MOVER_WIRE, 0x80, b"\x11\x22\x33")))
    check_eq(s7.object_update_events_total, 1,
             "unknown body witness total")
    check_eq(s7.object_stream_unparsed, {0x11: 1},
             "unknown body tail census")
    check_eq(list(s7.object_update_events)[0]["raw_hex"],
             "500501140000005505dbffffff80000000"
             "11223300", "unknown body raw kept")
    s8 = PlayerSession()
    s8._handle_data_payload(msg(head(MOVER_WIRE, 0xC0)))
    check_eq([e["mask"] for e in s8.object_update_events],
             [0xC0], "combined mask retained")
    check_eq(s8.object_update_events_total, 1,
             "combined witness total")

    # Class 6: retention gate matrix. Known masks
    # without 0x40 stay out; 0x40, the 0x42 seat leg,
    # 0x47, and unknown bits are retained. Every leg
    # still mints/refreshes its entry.
    matrix = [
        (0x00, msg(head(MOVER_WIRE, 0x00)), 0),
        (0x01, msg(head(MOVER_WIRE, 0x01)), 0),
        (0x02, msg(head(MOVER_WIRE, 0x02)), 0),
        (0x04, msg(head(MOVER_WIRE, 0x04)), 0),
        (0x07, MOVE_MID, 0),
        (0x40, MOVE_FLAG, 1),
        (0x42, ACT_MSG, 1),
        (0x47, MOVE_END, 1),
        (0x80, msg(head(MOVER_WIRE, 0x80)), 1),
        (0xC0, msg(head(MOVER_WIRE, 0xC0)), 1)]
    for mask, payload, retained in matrix:
        sess = PlayerSession()
        sess._handle_data_payload(payload)
        check_eq(len(sess.object_update_events), retained,
                 "retention mask %#04x deque" % mask)
        check_eq(sess.object_update_events_total, retained,
                 "retention mask %#04x total" % mask)
        check_eq(sess.object_stream[MOVER]["last_mask"],
                 mask, "retention mask %#04x entry" % mask)
        check_eq(sess.object_stream_messages, 1,
                 "retention mask %#04x messages" % mask)
    # The 0x42 seat leg event names its target exact.
    s9 = PlayerSession()
    s9._handle_data_payload(ACT_MSG)
    check_event(list(s9.object_update_events)[0], {
        "seq": 1, "generation": 0, "object_id": MOVER,
        "mask": 0x42, "action_target_id": 0x6001,
        "position_opaque_hex": None,
        "ff_group_hex": None, "record_hex": ACT_RECORD,
        "header_hex": "5005011d000000",
        "raw_hex": ACT_MSG.hex(),
        "oids": {66, 6911, 17151, 24577, 65536,
                 1769471, 4390911, 6291927, 16777242,
                 30867456, 452984831, 1124073471,
                 1459617792, 1610733312, 2139095136,
                 2145060181, 2147450880, 2147474181,
                 2147483520, MOVER}},
        "0x42 seat witness")
    check_eq([strip_age(
        e, "0x42 perception event") for e in
        s9.perception_snapshot()["stream"]
        ["object_update_events"]],
        [{"object_id": MOVER, "mask": 0x42,
          "action_target_id": 0x6001,
          "position_opaque_hex": None,
          "ff_group_hex": None,
          "record_hex": ACT_RECORD}],
        "0x42 perception event exact")
    # Eviction at maxlen=100 and perception last-20
    # truncation, totals counting past both bounds.
    s10 = PlayerSession()
    for i in range(105):
        s10._handle_data_payload(msg(head(
            0x80010000 + i, 0x40,
            bytes.fromhex("ffff01000001"))))
    check_eq(len(s10.object_update_events), 100,
             "eviction deque capped")
    check_eq(s10.object_update_events_total, 105,
             "eviction total counts past cap")
    check_eq([s10.object_update_events[0]["seq"],
              s10.object_update_events[-1]["seq"]],
             [6, 105], "eviction seq window")
    check_eq([s10.object_update_events[0]["object_id"],
              s10.object_update_events[-1]["object_id"]],
             [0x10005, 0x10068], "eviction oid window")
    check_eq(len(s10.object_stream), 105,
             "eviction entries survive deque")
    check_eq(s10.object_stream_messages, 105,
             "eviction message count")
    snap10 = s10.perception_snapshot()
    events10 = snap10["stream"]["object_update_events"]
    check_eq(len(events10), 20,
             "perception last-20 truncation")
    check_eq([events10[0]["object_id"],
              events10[-1]["object_id"]],
             [0x10055, 0x10068],
             "perception truncation window")
    check_eq(snap10["stream"]
             ["object_update_events_total"], 105,
             "perception total past truncation")
    check_eq(len(snap10["objects"]), 105,
             "perception objects past truncation")

    # Class 8 (session half): garbage mints neither
    # entries nor events; truncated heads census as
    # unparsed tails; a frame with trailing bytes
    # past the declared length still records
    # (residual, pinned as-is).
    for label, payload in [
            ("empty", b""), ("garbage", b"garbage!!"),
            ("short header", b"P\x05\x01"),
            ("truncated frame", MOVE_MID[:-3])]:
        sess = PlayerSession()
        sess._handle_data_payload(payload)
        check_eq(sess.object_stream, {},
                 "malformed %s no entry" % label)
        check_eq(len(sess.object_update_events), 0,
                 "malformed %s no event" % label)
        check_eq(sess.object_update_events_total, 0,
                 "malformed %s total" % label)
        check_eq(sess.object_stream_messages, 0,
                 "malformed %s no message" % label)
    for label, payload in [
            ("lone 0x55", msg(b"\x55")),
            ("truncated head",
             msg(bytes([0x55, 0x05, 0xDB])))]:
        sess = PlayerSession()
        sess._handle_data_payload(payload)
        check_eq(sess.object_stream, {},
                 "malformed %s no entry" % label)
        check_eq(sess.object_stream_unparsed, {0x55: 1},
                 "malformed %s tail census" % label)
        check_eq(sess.object_stream_messages, 1,
                 "malformed %s message counted" % label)
        check_eq(sess.object_update_events_total, 0,
                 "malformed %s no witness" % label)
    sess = PlayerSession()
    sess._handle_data_payload(MOVE_MID + b"\x00\x00")
    check_entry(sess, entry(
        MOVER, MOVER_WIRE, [57.89, 37.05],
        [50.9, 37.39], 1, 0x07, "0f0f36", None,
        MID_RECORD), "trailing bytes residual")

    # Class 7 (verb side): QuickChat encoder goldens,
    # the exact name table with no sit entry, and
    # refusal matrices; UseObject goldens for every
    # fragment form and its refusals.
    check_eq(QUICKCHAT_NAMES, QUICKCHAT_TABLE,
             "quickchat name table exact")
    check_eq(QUICKCHAT_MAX_ID, 48, "quickchat max id")
    check("sit" not in QUICKCHAT_NAMES,
          "no sit voice entry")
    check_eq(build_player_quickchat(42).hex(),
             "701600090000002a0000", "quickchat laugh wire")
    check_eq(build_player_quickchat(0).hex(),
             "70160009000000000000", "quickchat id 0 wire")
    check_eq(build_player_quickchat(48).hex(),
             "70160009000000300000", "quickchat id 48 wire")
    check_eq(resolve_quickchat_voice_id(name="laugh"), 42,
             "resolve laugh")
    check_eq(resolve_quickchat_voice_id(name=" Laugh "),
             42, "resolve trims and lowers")
    check_eq(resolve_quickchat_voice_id(voice_id=42,
                                        name="laugh"), 42,
             "resolve agreeing pair")
    for bad in [-1, 49, True, "42", None, 4.2]:
        check_raises(
            ValueError,
            lambda bad=bad: build_player_quickchat(bad),
            "quickchat builder refuses %r" % (bad,),
            needle="voice_id must be an int 0..48")
    check_raises(ValueError,
                 lambda: resolve_quickchat_voice_id(),
                 "resolve needs an argument",
                 needle="needs voice_id")
    check_raises(
        ValueError,
        lambda: resolve_quickchat_voice_id(name="sit"),
        "resolve sit refused", needle="unknown quickchat")
    check_raises(
        ValueError,
        lambda: resolve_quickchat_voice_id(
            name="laugh", voice_id=41),
        "resolve disagreeing pair",
        needle="is voice_id 42")
    check_raises(
        ValueError,
        lambda: resolve_quickchat_voice_id(name=42),
        "resolve non-string name",
        needle="must be a string")
    check_eq([USE_FORM_RADIAL, USE_FORM_LEFT_CLICK,
              USE_FORM_CLOSE_INVENTORY, USE_FORM_BOTH],
             [0xA0, 0xA8, 0xB0, 0xB8], "use form values")
    check_eq(list(USE_FORMS),
             [0xA0, 0xA8, 0xB0, 0xB8], "use forms tuple")
    check_eq(build_input_use_object(0x6001).hex(),
             "70060b0b00000001600000a8",
             "use left-click default wire")
    for form, tail in [(0xA0, "a0"), (0xA8, "a8"),
                       (0xB0, "b0"), (0xB8, "b8")]:
        check_eq(build_input_use_object(0x6001, form).hex(),
                 "70060b0b00000001600000" + tail,
                 "use form %#04x wire" % form)
    for bad in [0x00, 0x40, 0x80, 0xC0, None, "x"]:
        check_raises(
            ValueError,
            lambda bad=bad: build_input_use_object(
                0x6001, bad),
            "use refuses form %r" % (bad,),
            needle="use fragment form")
    check_raises(
        ValueError,
        lambda: build_input_use_object(2 ** 32),
        "use refuses oversize oid",
        needle="object id")
    check_raises(
        ValueError,
        lambda: build_input_use_object(True),
        "use refuses bool oid", needle="object id")
    # Residuals: -1 and 0 are accepted builder targets.
    check_eq(build_input_use_object(-1).hex(),
             "70060b0b000000ffffffffa8",
             "use oid -1 residual")
    check_eq(build_input_use_object(0).hex(),
             "70060b0b00000000000000a8",
             "use oid 0 residual")

    print("test_sit_emote_witness_surface: PASS "
          "(%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
