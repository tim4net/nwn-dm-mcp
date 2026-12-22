#!/usr/bin/env python3
"""Object-stream (5, 1) decoder test: the byte fixtures
are the live spike captures of 2026-12-04 (perception
decode lane rig, observer playbot3 + mover playbot1 in
dmfi_start_area), with ground truth from the module's
own location record:

  - mover Legal1 (roster oid 0x7fffffdb, wire form
    0xffffffdb) stood at (58.29, 37.04) before the move;
    a bridge move to (50.0, 37.44) walked it to
    (50.91, 37.40) (record after the move) - the
    stream's final position (50.90, 37.39) is that
    point at the wire's centimetre quantization, and
    the movement target the stream carried during the
    walk is the same point (the pathfinding
    destination), not the raw commanded (50.0, 37.44);
  - the entry sync carries Delete records for oids
    0x7a6d / 0x7a6c (44 05 <wire oid>; the old
    area-object pair reading 0x7a6d0544 was that head
    misread, #90 re-pin 2026-12-16) and a PlayerUpdate
    for the observer (Tharivol Ironhelm, 0x7fffffcf)
    listing those same wire oids.

Audit fix (#526): every verdict goes through check() with
an explicit counter (PASS survives python3 -O, AST
no-bare-assert self-check), both formerly unused fixtures
(SELF_SYNC_MOV, AFTER) are parsed exact, every captured
fixture record is pinned as a full dict, and body_len /
bundled-Add / action-group / header / tail-string matrices
pin current behaviour as-is below.

Run: python3 tests/test_object_stream.py
"""
import ast
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_object_update, playerupdate_body_len)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


MOVER = 0x7FFFFFDB
OBSERVER = 0x7FFFFFCF
AREA_A = 0x7A6D
AREA_B = 0x7A6C

# PlayerUpdate for the observer, sent on its own entry.
SELF_SYNC_OBS = bytes.fromhex(
    "5005011400000049cfffffff00010144240000006f")
# Entry sync to the observer when the mover loaded.
ENTRY_SYNC = bytes.fromhex(
    "5005012a00000044056d7a008044056c7a008049cfffffff"
    "0020020000006d7a00806c7a008000000000bb")
# The mover's own PlayerUpdate on entry.
SELF_SYNC_MOV = bytes.fromhex(
    "5005011400000049dbffffff00010144240000006f")
# Move start, observer's copy: bit-0x40 group only.
MOVE_FLAG = bytes.fromhex(
    "500501170000005505dbffffff40000000ffff010000018f")
# Move start, mover's self copy: position + target +
# bit-0x40 group, then a PlayerUpdate carrying the
# queued action's destination as full floats.
MOVE_SELF = bytes.fromhex(
    "500501440000005505dbffffff47000000ac16790e0f0f36"
    "0000803f0200000100e2139b0effff0100000149dbffffff"
    "0001014100000100000048428fc2154200000000a2")
# Mid-walk, observer's copy: position + target.
MOVE_MID = bytes.fromhex(
    "500501250000005505dbffffff070000009d16790e0f0f36"
    "0000803f0200000100e2139b0e82")
# Arrival, both seats' copy: position, target cleared.
MOVE_END = bytes.fromhex(
    "500501270000005505dbffffff47000000e2139b0e0f0f36"
    "0000803f0000000000ffff0000000182")
# Post-move PlayerUpdate for the mover.
AFTER = bytes.fromhex(
    "5005011400000049dbffffff000101440000010062")
# Second A/B run (the eastward walk back): the area
# sync arriving alone, a single placeable sync, and a
# walk-start update whose target is the pathfinding
# destination (58.0, 37.43) of a (58.0, 37.44) command;
# the walk ended at (57.99, 37.43) per the record.
AREA_SYNC_ALONE = bytes.fromhex(
    "5005011300000044056d7a008044056c7a0080b9")
PLACEABLE_SYNC = bytes.fromhex(
    "5005010d0000004409a719008083")
WALK_START_EAST = bytes.fromhex(
    "5005012b0000005505dbffffff47000000e813730e0f0faa"
    "0000803f0200000100a8169f0effff01000001a3")
# Pass 3 (2026-12-06, probe pair run): the acting
# creature's own copy of its UseObject action state,
# broadcast when a (6, 0x0B) use queued the action.
# Mask 0x42: no position group; the 0x40 group carries
# the action data - the target's wire oid (0xFFFFFFE5,
# the used creature) is embedded at group offset 1.
# The 0x40 action group decodes since #21 (pinned
# shape only): lead byte, target wire oid, ff ff,
# undecoded byte, 00 00 01. Movement position/target
# stay None - the embedded oid is the action target,
# never a movement target (BUGS.md 16).
USE_ACTION_STATE = bytes.fromhex(
    # Declared length corrected to 0x1d (#336: the
    # parser now checks it; the body is 23 bytes).
    "5005011d0000005505fdffffff42000000d7e5ffffff"
    "ffffff1a0000014a")


def main():
    # Non-(5, 1) messages are not this parser's.
    check((parse_object_update(SELF_SYNC_OBS[:2] + b"\x09"
                               + SELF_SYNC_OBS[3:]) is None), 'line 105: ' + 'parse_object_update(SELF_SYNC_OBS[:2] + b"\\x09"\n                               +')

    recs = parse_object_update(SELF_SYNC_OBS)
    check((recs == [{"kind": "player_update",
                     "object_id": OBSERVER,
                     "wire_oid": 0xFFFFFFCF,
                     "rest_len": 8,
                     "rest_hex": "0001014424000000",
                     "mask": 0x0100, "body_len": 8,
                     "bundled_hex": ""}]), repr(recs))

    # Body-length pin (2026-12-14, writer trace PR
    # #78): corpus rest shapes 8/12/20B are mask
    # 0x0100, 18B is mask 0x2000 counts 1,1.
    check((playerupdate_body_len(bytes.fromhex(
        "0001014424000000")) == 8), 'line 120: ' + 'playerupdate_body_len(bytes.fromhex(\n        "0001014424000000")) == 8')
    # 0x41 w1=0x000f: oid, no floats, no dword.
    check((playerupdate_body_len(bytes.fromhex(
        "000101410f000000feffffff")) == 12), 'line 123: ' + 'playerupdate_body_len(bytes.fromhex(\n        "000101410f000000feffffff")) == 12')
    # 0x41 w1=0: no oid, 3 floats.
    check((playerupdate_body_len(
        bytes.fromhex("0001014100000000")
        + bytes(12)) == 20), 'line 126: ' + 'playerupdate_body_len(\n        bytes.fromhex("0001014100000000")\n        + bytes')
    # 0x41 w1=4: oid + 3 floats + dword.
    check((playerupdate_body_len(
        bytes.fromhex("0001014104000000")
        + bytes(20)) == 28), 'line 130: ' + 'playerupdate_body_len(\n        bytes.fromhex("0001014104000000")\n        + bytes')
    # 0x53 item: WORD WORD oid.
    check((playerupdate_body_len(
        bytes.fromhex("00010153") + bytes(8)) == 12), 'line 134: ' + 'playerupdate_body_len(\n        bytes.fromhex("00010153") + bytes(8)) == 12')
    # 0x2000: DWORD n1 + n1 oids, DWORD n2 + n2 oids.
    check((playerupdate_body_len(bytes.fromhex(
        "0020010000006d7a0080010000006c7a0080")) == 18), 'line 137: ' + 'playerupdate_body_len(bytes.fromhex(\n        "0020010000006d7a0080010000006c7a00')
    check((playerupdate_body_len(bytes.fromhex(
        "0020020000006d7a00806c7a008000000000")) == 18), 'line 139: ' + 'playerupdate_body_len(bytes.fromhex(\n        "0020020000006d7a00806c7a0080000000')
    # Multi-bit 0x2100 concatenates in dispatch order
    # (0x0100 body first, then 0x2000).
    check((playerupdate_body_len(bytes.fromhex(
        "0021014424000000"
        "0000000000000000")) == 16), 'line 143: ' + 'playerupdate_body_len(bytes.fromhex(\n        "0021014424000000"\n        "0000000')
    # 0x1000 is never tested by the writer: header only.
    check((playerupdate_body_len(
        bytes.fromhex("0010")) == 2), 'line 147: ' + 'playerupdate_body_len(\n        bytes.fromhex("0010")) == 2')
    # Undecoded group / truncation: no guessed split.
    check((playerupdate_body_len(
        bytes.fromhex("0100") + bytes(20)) is None), 'line 150: ' + 'playerupdate_body_len(\n        bytes.fromhex("0100") + bytes(20)) is None')
    check((playerupdate_body_len(
        bytes.fromhex("00010144")) is None), 'line 152: ' + 'playerupdate_body_len(\n        bytes.fromhex("00010144")) is None')
    check((playerupdate_body_len(
        bytes.fromhex("002005000000")) is None), 'line 154: ' + 'playerupdate_body_len(\n        bytes.fromhex("002005000000")) is None')
    check((playerupdate_body_len(b"") is None), 'line 156: ' + 'playerupdate_body_len(b"") is None')

    # #39 blind spot (2026-12-14): a record bundled
    # AFTER a PlayerUpdate in the same (5, 1) used to
    # vanish - the walk broke at 0x49 and scanned the
    # remainder only for repository G-records. The
    # remainder is now retained whole as rest_hex, so
    # the bundled bytes (here a synthetic 0x41 stand-in
    # Add trailing the plain body) survive as witness.
    bundled = bytearray(SELF_SYNC_OBS[:-1]
                        + bytes.fromhex("41efbeadde0102")
                        + SELF_SYNC_OBS[-1:])
    # #336: declared length must agree with payload.
    bundled[3:7] = (len(bundled) - 1).to_bytes(4, "little")
    bundled = bytes(bundled)
    recs = parse_object_update(bundled)
    check((len(recs) == 1), repr(recs))
    check((recs[0]["kind"] == "player_update"), repr(recs))
    check((recs[0]["rest_hex"].endswith(
        "41efbeadde0102")), repr(recs))
    check((recs[0]["rest_len"] == 8 + 7), repr(recs))
    # The split now separates body from bundled bytes.
    check((recs[0]["body_len"] == 8), repr(recs))
    check((recs[0]["bundled_hex"] == "41efbeadde0102"), repr(recs))

    # The witness must reach the perception TEXT, not
    # just the snapshot dict: a bundled Add the operator
    # cannot see in player_perception is still blind.
    from nwn_dm_mcp.server import _player_update_lines
    sb = PlayerSession()
    bundled_msg = bytearray(bundled)
    bundled_msg[3:7] = (len(bundled) - 1).to_bytes(
        4, "little")
    sb._handle_data_payload(bytes(bundled_msg))
    snapb = sb.perception_snapshot()
    sample = snapb["stream"]["player_update_rest_samples"][-1]
    check((sample["bundled_hex"] == "41efbeadde0102"), repr(sample))
    check((sample["mask"] == 0x0100), repr(sample))
    check((sample["body_len"] == 8), repr(sample))
    text = "\n".join(_player_update_lines(snapb))
    check(("bundled: 41efbeadde0102" in text), repr(text))
    check(("mask 0x0100" in text), repr(text))
    # Plain PlayerUpdate renders bundled: none; no
    # samples renders nothing.
    sp = PlayerSession()
    sp._handle_data_payload(SELF_SYNC_OBS)
    text = "\n".join(_player_update_lines(
        sp.perception_snapshot()))
    check(("bundled: none" in text), repr(text))
    check((_player_update_lines(
        {"stream": {}}) == []), 'line 205: ' + '_player_update_lines(\n        {"stream": {}}) == []')

    # Live spawn witness (2026-12-15): dm_spawn
    # commoner003 at Hall (37.0, 33.6) rode Glimmer's
    # seat bundled after a mask-0x2000 PlayerUpdate as
    # 41052c7c0080 00001442 66660642 ... with the name
    # record 50052c7c0080 ffff 05000000 "Maria". The
    # bundled Add must decode to a usable object entry:
    # oid, creature kind, spawn position, name.
    spawn_bundled = bytes.fromhex(
        "41052c7c00800000144266660642000000000000803f"
        "00000000000000000000000050052c7c0080ffff"
        "050000004d61726961")
    spawn_rest = (bytes.fromhex("0020")
                  + (1).to_bytes(4, "little")
                  + bytes.fromhex("6d7a0080")
                  + (0).to_bytes(4, "little")
                  + spawn_bundled)
    spawn_body = (b"\x49" + bytes.fromhex("aaffffff")
                  + spawn_rest)
    spawn_msg = (bytes([0x50, 0x05, 0x01])
                 + (6 + len(spawn_body) + 1).to_bytes(
                     4, "little")
                 + spawn_body + b"\x00")
    recs = parse_object_update(spawn_msg)
    check((recs[0]["kind"] == "player_update"), repr(recs))
    check((recs[0]["body_len"] == 14), repr(recs))
    check((recs[-1] == {
        "kind": "bundled_add", "object_id": 0x7C2C,
        "wire_oid": 0x80007C2C, "subtype": 5,
        "position": (37.0, 33.6), "name": "Maria"}), repr(recs))
    ss = PlayerSession()
    ss._handle_data_payload(spawn_msg)
    objs = {o["object_id"]: o for o in
            ss.perception_snapshot()["objects"]}
    check((objs[0x7C2C]["kind"] == "creature"), repr(objs))
    check((objs[0x7C2C]["position"] == [37.0, 33.6]), repr(objs))
    check((objs[0x7C2C]["name"] == "Maria"), repr(objs))
    # A bundled run whose Add head is insane (the
    # synthetic stand-in wire oid has no high bit)
    # decodes nothing extra.
    check(([r["kind"] for r in
            parse_object_update(bundled)] == [
        "player_update"]), 'line 247: ' + '[r["kind"] for r in\n            parse_object_update(bundled)] == [\n        "play')

    # Entry masks 0x2b00 / 0x2a00 (#90 residual 2,
    # live capture 2026-12-15, exact to the byte):
    # 0x0200 automap BYTE-n form, 0x0100 group,
    # 0x2000 counts, 0x0800 12 ability BYTEs, then a
    # bundled UpdateObject. Body pins at 49 / 39.
    rest_2b = bytes.fromhex(
        "002b081e1e1c3c1c000000"
        "0141240000000000007f"
        "0000000002000000fbfffffffcffffff"
        "0e0d0d0a100a160f0f0a1008"
        "5505fcffffff00800000")
    check((len(rest_2b) == 59), 'line 262: ' + 'len(rest_2b) == 59')
    check((playerupdate_body_len(rest_2b) == 49), 'line 263: ' + 'playerupdate_body_len(rest_2b) == 49')
    rest_2a = bytes.fromhex(
        "002a081e1e1c3c1c000000"
        "0000000002000000fbfffffffcffffff"
        "0e0d0d0a100a160f0f0a1008"
        "5505fcffffff00800000")
    check((len(rest_2a) == 49), 'line 269: ' + 'len(rest_2a) == 49')
    check((playerupdate_body_len(rest_2a) == 39), 'line 270: ' + 'playerupdate_body_len(rest_2a) == 39')
    # No bundled remainder is a clean split too.
    check((playerupdate_body_len(rest_2b[:49]) == 49), 'line 272: ' + 'playerupdate_body_len(rest_2b[:49]) == 49')
    # A remainder that does not start with a known
    # record byte refuses the split (the other
    # automap/ability BOOL forms must not guess).
    check((playerupdate_body_len(
        rest_2b[:49] + b"\x99\x01\x02") is None), 'line 276: ' + 'playerupdate_body_len(\n        rest_2b[:49] + b"\\x99\\x01\\x02") is None')
    # Automap n out of range / truncated ability
    # group: no guessed split.
    check((playerupdate_body_len(
        bytes.fromhex("002b00") + bytes(30)) is None), 'line 280: ' + 'playerupdate_body_len(\n        bytes.fromhex("002b00") + bytes(30)) is None')
    check((playerupdate_body_len(rest_2b[:45]) is None), 'line 282: ' + 'playerupdate_body_len(rest_2b[:45]) is None')

    # Bundled Delete (#90 residual 1, layout pinned
    # 2026-12-15: 44 05 <wire oid LE>, 6 bytes): a
    # despawn riding after a mask-0x2000
    # PlayerUpdate decodes, and the session drops
    # the entry the spawn Add created.
    delete_rest = (bytes.fromhex("0020")
                   + bytes(8)
                   + bytes.fromhex("44052c7c0080"))
    delete_body = (b"\x49" + bytes.fromhex("aaffffff")
                   + delete_rest)
    delete_msg = (bytes([0x50, 0x05, 0x01])
                  + (6 + len(delete_body) + 1).to_bytes(
                      4, "little")
                  + delete_body + b"\x00")
    recs = parse_object_update(delete_msg)
    check((recs[0]["body_len"] == 10), repr(recs))
    check((recs[0]["bundled_hex"] == "44052c7c0080"), repr(recs))
    check((recs[-1] == {
        "kind": "bundled_delete", "object_id": 0x7C2C,
        "wire_oid": 0x80007C2C, "subtype": 5}), repr(recs))
    sd = PlayerSession()
    sd._handle_data_payload(spawn_msg)
    check((0x7C2C in {o["object_id"] for o in
                      sd.perception_snapshot()["objects"]}), 'line 306: ' + '0x7C2C in {o["object_id"] for o in\n                      sd.perception_snapshot(')
    sd._handle_data_payload(delete_msg)
    check((0x7C2C not in {o["object_id"] for o in
                          sd.perception_snapshot()["objects"]}), 'line 309: ' + '0x7C2C not in {o["object_id"] for o in\n                          sd.perception_s')
    # A Delete for an unknown oid creates nothing,
    # and an insane Delete head (no high bit)
    # decodes nothing extra.
    sd._handle_data_payload(delete_msg)
    check((all(o["object_id"] != 0x7C2C for o in
               sd.perception_snapshot()["objects"])), 'line 315: ' + 'all(o["object_id"] != 0x7C2C for o in\n               sd.perception_snapshot()["o')
    insane = delete_msg.replace(
        bytes.fromhex("44052c7c0080"),
        bytes.fromhex("44052c7c0000"))
    check(([r["kind"] for r in
            parse_object_update(insane)] == [
        "player_update"]), 'line 320: ' + '[r["kind"] for r in\n            parse_object_update(insane)] == [\n        "playe')
    # Only subtype 5 is a pinned Delete form: any
    # other subtype with a high-bit oid decodes
    # nothing and pops nothing from perception.
    wrong_subtype = delete_msg.replace(
        bytes.fromhex("44052c7c0080"),
        bytes.fromhex("44092c7c0080"))
    check(([r["kind"] for r in
            parse_object_update(wrong_subtype)] == [
        "player_update"]), 'line 329: ' + '[r["kind"] for r in\n            parse_object_update(wrong_subtype)] == [\n       ')
    sw = PlayerSession()
    sw._handle_data_payload(spawn_msg)
    sw._handle_data_payload(wrong_subtype)
    check((0x7C2C in {o["object_id"] for o in
                      sw.perception_snapshot()["objects"]}), 'line 335: ' + '0x7C2C in {o["object_id"] for o in\n                      sw.perception_snapshot(')

    # Chained bundled Deletes: the Delete head is
    # fixed-length (6 bytes, next record at +6 in
    # the pinned tail sample), so two despawns in
    # one tick bundle as two records and BOTH must
    # decode - decoding only the first leaves the
    # second oid lingering in perception. An insane
    # second head stops the walk without eating
    # the first Delete.
    def bundled_msg(bundled):
        rest = (bytes.fromhex("0020") + bytes(8)
                + bundled)
        body = (b"\x49" + bytes.fromhex("aaffffff")
                + rest)
        return (bytes([0x50, 0x05, 0x01])
                + (6 + len(body) + 1).to_bytes(
                    4, "little")
                + body + b"\x00")

    chain_msg = bundled_msg(bytes.fromhex(
        "44052c7c0080" "44052d7c0080"))
    recs = parse_object_update(chain_msg)
    check(([r["kind"] for r in recs] == [
        "player_update", "bundled_delete",
        "bundled_delete"]), repr(recs))
    check(([r["object_id"] for r in recs[1:]] == [
        0x7C2C, 0x7C2D]), repr(recs))
    sc = PlayerSession()
    sc._handle_data_payload(spawn_msg)
    sc._handle_data_payload(chain_msg)
    check((all(o["object_id"] not in (0x7C2C, 0x7C2D)
               for o in
               sc.perception_snapshot()["objects"])), 'line 367: ' + 'all(o["object_id"] not in (0x7C2C, 0x7C2D)\n               for o in\n             ')
    recs = parse_object_update(bundled_msg(
        bytes.fromhex("44052c7c0080" "44052d7c0000")))
    check(([r["kind"] for r in recs] == [
        "player_update", "bundled_delete"]), repr(recs))
    # A wrong-subtype second head likewise stops the
    # walk without eating the first Delete.
    recs = parse_object_update(bundled_msg(
        bytes.fromhex("44052c7c0080" "44092d7c0080")))
    check(([r["kind"] for r in recs] == [
        "player_update", "bundled_delete"]), repr(recs))
    check((recs[1]["object_id"] == 0x7C2C), repr(recs))

    # Delete-then-Add in one bundled run (despawn +
    # respawn same tick, same oid): records surface
    # in wire order, so the session pops the old
    # entry and then re-adds it - never the reverse.
    readd_msg = bundled_msg(
        bytes.fromhex("44052c7c0080") + spawn_bundled)
    recs = parse_object_update(readd_msg)
    check(([r["kind"] for r in recs] == [
        "player_update", "bundled_delete",
        "bundled_add"]), repr(recs))
    sr = PlayerSession()
    sr._handle_data_payload(spawn_msg)
    sr._handle_data_payload(readd_msg)
    objs = {o["object_id"]: o for o in
            sr.perception_snapshot()["objects"]}
    check((objs[0x7C2C]["name"] == "Maria"), repr(objs))

    recs = parse_object_update(ENTRY_SYNC)
    check((recs[0] == {"kind": "bundled_delete",
                       "object_id": AREA_A,
                       "wire_oid": 0x80007A6D,
                       "subtype": 5}), repr(recs))
    check((recs[1] == {"kind": "bundled_delete",
                       "object_id": AREA_B,
                       "wire_oid": 0x80007A6C,
                       "subtype": 5}), repr(recs))
    check((recs[2]["kind"] == "player_update"), 'line 408: ' + 'recs[2]["kind"] == "player_update"')
    check((recs[2]["object_id"] == OBSERVER), repr(recs))

    recs = parse_object_update(MOVE_FLAG)
    check((len(recs) == 1), repr(recs))
    check((recs[0]["kind"] == "update_object"), 'line 413: ' + 'recs[0]["kind"] == "update_object"')
    check((recs[0]["object_id"] == MOVER), repr(recs))
    check((recs[0]["mask"] == 0x40), repr(recs))
    check((recs[0]["position"] is None), repr(recs))

    recs = parse_object_update(MOVE_SELF)
    check((len(recs) == 2), repr(recs))
    check((recs[0]["position"] == (58.04, 37.05)), repr(recs))
    check((recs[0]["target"] == (50.90, 37.39)), repr(recs))
    check((recs[1]["kind"] == "player_update"), repr(recs))
    check((recs[1]["object_id"] == MOVER), repr(recs))

    recs = parse_object_update(MOVE_MID)
    check((recs[0]["position"] == (57.89, 37.05)), repr(recs))
    check((recs[0]["target"] == (50.90, 37.39)), repr(recs))

    recs = parse_object_update(MOVE_END)
    check((recs[0]["position"] == (50.90, 37.39)), repr(recs))
    check((recs[0]["target"] is None), repr(recs))

    recs = parse_object_update(AREA_SYNC_ALONE)
    check(([r["kind"] for r in recs] == [
        "bundled_delete", "bundled_delete"]), repr(recs))
    check(([r["object_id"] for r in recs] == [
        AREA_A, AREA_B]), repr(recs))

    # Placeable sync 44 09 a7190080: same 6-byte head
    # shape, subtype 9 - not a pinned Delete form, so
    # it pops nothing (the old area_object 0x19a70944
    # was the head misread). It surfaces bounded to
    # its 6 head bytes with subtype/oid attached, and
    # the walk CONTINUES past it (Glimmer wart on
    # #153, 2026-12-16: tail-whole swallowed every
    # record after a non-5 head).
    recs = parse_object_update(PLACEABLE_SYNC)
    check((len(recs) == 1), repr(recs))
    check((recs[0]["kind"] == "unparsed_tail"), repr(recs))
    check((recs[0]["record_type"] == 0x44), repr(recs))
    check((recs[0]["tail_len"] == 6), repr(recs))
    check((recs[0]["tail_hex"] == "4409a7190080"), repr(recs))
    check((recs[0]["subtype"] == 9), repr(recs))
    check((recs[0]["object_id"] == 0x19A7), repr(recs))
    check((recs[0]["wire_oid"] == 0x800019A7), repr(recs))

    # Standalone Delete positions captured 2026-12-15
    # (#90 comment 7758112906): before a PlayerUpdate
    # (rig seat leaving, 4405fbffffff 49...) and
    # before an UpdateObject (4405fcffffff 55...).
    # Both used to fall into unparsed_tail and pop
    # nothing; now the Delete decodes, the following
    # record still walks, and the session pops.
    def msg_of(body):
        total = 6 + len(body) + 1
        return (bytes([0x50, 0x05, 0x01])
                + total.to_bytes(4, "little")
                + body + b"\x00")

    leave = msg_of(bytes.fromhex("44052c7c0080")
                   + SELF_SYNC_OBS[7:-1])
    recs = parse_object_update(leave)
    check(([r["kind"] for r in recs] == [
        "bundled_delete", "player_update"]), repr(recs))
    check((recs[0]["object_id"] == 0x7C2C), repr(recs))
    sl = PlayerSession()
    sl._handle_data_payload(spawn_msg)
    check((0x7C2C in {o["object_id"] for o in
                      sl.perception_snapshot()["objects"]}), 'line 478: ' + '0x7C2C in {o["object_id"] for o in\n                      sl.perception_snapshot(')
    sl._handle_data_payload(leave)
    check((0x7C2C not in {o["object_id"] for o in
                          sl.perception_snapshot()["objects"]}), 'line 481: ' + '0x7C2C not in {o["object_id"] for o in\n                          sl.perception_s')
    upd = msg_of(bytes.fromhex("44052c7c0080")
                 + MOVE_FLAG[7:-1])
    recs = parse_object_update(upd)
    check(([r["kind"] for r in recs] == [
        "bundled_delete", "update_object"]), repr(recs))
    # A standalone wrong-subtype head with a sane wire
    # oid pops nothing, surfaces bounded to its 6 head
    # bytes, and the record after it still walks - the
    # tail-whole form swallowed the UpdateObject here.
    bad = msg_of(bytes.fromhex("44092c7c0080")
                 + MOVE_FLAG[7:-1])
    recs = parse_object_update(bad)
    check(([r["kind"] for r in recs] == [
        "unparsed_tail", "update_object"]), repr(recs))
    check((recs[0]["record_type"] == 0x44), repr(recs))
    check((recs[0]["tail_len"] == 6), repr(recs))
    check((recs[0]["tail_hex"] == "44092c7c0080"), repr(recs))
    check((recs[0]["subtype"] == 9), repr(recs))
    check((recs[0]["object_id"] == 0x7C2C), repr(recs))
    check((recs[1]["object_id"] == MOVER), repr(recs))
    # Session side: the skipped head neither pops the
    # named entry nor creates one for an unknown oid.
    sb = PlayerSession()
    sb._handle_data_payload(spawn_msg)
    sb._handle_data_payload(
        msg_of(bytes.fromhex("44092c7c0080")))
    check((0x7C2C in {o["object_id"] for o in
                      sb.perception_snapshot()["objects"]}), 'line 509: ' + '0x7C2C in {o["object_id"] for o in\n                      sb.perception_snapshot(')
    sb._handle_data_payload(PLACEABLE_SYNC)
    check((0x19A7 not in {o["object_id"] for o in
                          sb.perception_snapshot()["objects"]}), 'line 512: ' + '0x19A7 not in {o["object_id"] for o in\n                          sb.perception_s')
    # A non-5 head in front of a real Delete: skip the
    # head, the Delete still decodes and pops.
    mixed = msg_of(bytes.fromhex("4409a7190080")
                   + bytes.fromhex("44052c7c0080")
                   + MOVE_FLAG[7:-1])
    recs = parse_object_update(mixed)
    check(([r["kind"] for r in recs] == [
        "unparsed_tail", "bundled_delete",
        "update_object"]), repr(recs))
    # An unknown non-5/9 subtype with a sane wire oid
    # is NOT skipped: the 6-byte length is evidenced
    # for subtype 9 alone, and an unpinned form may
    # carry a longer body (Glimmer wart on #156,
    # 2026-12-16). Tail whole, following record not
    # walked onto a possible payload.
    for unknown in ("44012c7c0080", "44082c7c0080",
                    "44ff2c7c0080"):
        recs = parse_object_update(msg_of(
            bytes.fromhex(unknown) + MOVE_FLAG[7:-1]))
        check((len(recs) == 1), repr((unknown, recs)))
        check((recs[0]["kind"] == "unparsed_tail"), repr(recs))
        check((recs[0]["tail_len"] > 6), repr(recs))
    # An insane wire oid (high bit clear, or the bare
    # 0x80000000) is not a head shape: tail whole, the
    # following record is NOT walked onto garbage.
    for insane in ("44092c7c0000", "440900000080",
                   "44052c7c0000"):
        recs = parse_object_update(msg_of(
            bytes.fromhex(insane) + MOVE_FLAG[7:-1]))
        check((len(recs) == 1), repr((insane, recs)))
        check((recs[0]["kind"] == "unparsed_tail"), repr(recs))
        check((recs[0]["tail_len"] > 6), repr(recs))
    # A truncated head at the message end tails whole.
    recs = parse_object_update(
        msg_of(bytes.fromhex("44092c")))
    check((len(recs) == 1), repr(recs))
    check((recs[0]["kind"] == "unparsed_tail"), repr(recs))
    check((recs[0]["tail_hex"] == "44092c"), repr(recs))

    recs = parse_object_update(WALK_START_EAST)
    check((recs[0]["position"] == (50.96, 36.99)), repr(recs))
    check((recs[0]["target"] == (58.0, 37.43)), repr(recs))

    recs = parse_object_update(USE_ACTION_STATE)
    # #21: the mask-0x42 action group decodes to its
    # embedded target oid; it is NOT a movement target
    # (no position group in the mask) and no longer
    # surfaces as a 0xd7 unparsed_tail.
    check((len(recs) == 1), repr(recs))
    check((recs[0]["kind"] == "update_object"), repr(recs))
    check((recs[0]["object_id"] == 0x7FFFFFFD), repr(recs))
    check((recs[0]["mask"] == 0x42), repr(recs))
    check((recs[0]["position"] is None), repr(recs))
    check((recs[0]["target"] is None), repr(recs))
    check((recs[0]["action_target_id"] == 0x7FFFFFE5), repr(recs))
    check((recs[0]["action_target_wire_oid"] == \
        0xFFFFFFE5), repr(recs))
    check((recs[0]["action_group_hex"] == \
        "d7e5ffffffffffff1a000001"), repr(recs))

    # A record bundled after the action group still
    # walks: the group is consumed at its pinned
    # 12 bytes, the following UpdateObject decodes.
    def msg2(body):
        total = 6 + len(body) + 1
        return (bytes([0x50, 0x05, 0x01])
                + total.to_bytes(4, "little")
                + body + b"\x00")
    recs = parse_object_update(msg2(
        USE_ACTION_STATE[7:-1] + MOVE_FLAG[7:-1]))
    check(([r["kind"] for r in recs] == \
        ["update_object", "update_object"]), repr(recs))
    check((recs[0]["action_target_id"] == 0x7FFFFFE5), repr(recs))
    check((recs[1]["object_id"] == MOVER), repr(recs))

    # Deviations from the pinned shape keep the old
    # behaviour whole: tail surfaces, nothing decoded,
    # no movement target invented. (a) ff ff marker
    # broken; (b) embedded oid without the high bit;
    # (c) group truncated.
    for bad in (USE_ACTION_STATE.replace(
                    bytes.fromhex("ffffff1a"),
                    bytes.fromhex("fffffe1a")),
                USE_ACTION_STATE.replace(
                    bytes.fromhex("d7e5ffffff"),
                    bytes.fromhex("d7e5ffff7f"))):
        recs = parse_object_update(bad)
        check((recs[0]["action_target_id"] is None), repr(recs))
        check((recs[0]["target"] is None), repr(recs))
        check((recs[1]["kind"] == "unparsed_tail"), repr(recs))
        check((recs[1]["record_type"] == 0xD7), repr(recs))
    recs = parse_object_update(msg2(
        USE_ACTION_STATE[7:-1][:-4]))
    check((recs[0]["action_target_id"] is None), repr(recs))
    check((recs[1]["kind"] == "unparsed_tail"), repr(recs))

    # #21 residual hardening (2026-12-19): the pinned
    # group still decodes when a known non-Update
    # record follows it. A standalone Delete (0x44)
    # or repository G-record (0x47) riding behind the
    # action group used to fail the following-record
    # gate, so the group tailed whole and swallowed
    # the Delete - the despawn never popped.
    recs = parse_object_update(msg2(
        USE_ACTION_STATE[7:-1]
        + bytes.fromhex("4405fcffffff")))
    check((recs[0]["action_target_id"] == 0x7FFFFFE5), repr(recs))
    check((recs[1]["kind"] == "bundled_delete"), repr(recs))
    check((recs[1]["object_id"] == 0x7FFFFFFC), repr(recs))
    recs = parse_object_update(msg2(
        USE_ACTION_STATE[7:-1]
        + bytes.fromhex("474349")))
    check((recs[0]["action_target_id"] == 0x7FFFFFE5), repr(recs))
    check((recs[1]["kind"] == "unparsed_tail"), repr(recs))
    check((recs[1]["record_type"] == 0x47), repr(recs))

    # Sentinel embedded oids are not targets: wire
    # 0x80000000 is roster id 0 and 0xFF000000 is
    # OBJECT_INVALID (0x7F000000) in wire form. Both
    # used to decode as a real action_target_id, so
    # a witness event could name a non-object exact.
    # They tail whole like every other deviation.
    for sentinel in ("00000080", "000000ff"):
        recs = parse_object_update(
            USE_ACTION_STATE.replace(
                bytes.fromhex("e5ffffff"),
                bytes.fromhex(sentinel)))
        check((recs[0]["action_target_id"] is None), repr(recs))
        check((recs[1]["kind"] == "unparsed_tail"), repr(recs))
        check((recs[1]["record_type"] == 0xD7), repr(recs))

    # Session witness: the decoded action target is
    # exact - an event whose raw DWORD census contains
    # a different oid does not witness it, and the
    # fixture event witnesses only its real target.
    # The fixture header length was corrected to 0x1d
    # in #336 (see fixture comment above), so the
    # session leg below also feeds the fixture itself
    # in the #526 section; this leg keeps the rebuilt
    # consistent-length form for comparison.
    s4 = PlayerSession()
    s4._handle_data_payload(msg2(USE_ACTION_STATE[7:-1]))
    ev = s4.object_update_events[-1]
    check((ev["action_target_id"] == 0x7FFFFFE5), repr(ev))
    check((ev["mask"] == 0x42), repr(ev))

    # Session level: the same payloads through the
    # recorder land in the perception snapshot - the
    # mover tracked across the walk, the area objects
    # listed, positions labelled as stream data.
    s = PlayerSession()
    s._handle_data_payload(ENTRY_SYNC + MOVE_FLAG)
    s._handle_data_payload(MOVE_MID)
    snap = s.perception_snapshot()
    objs = {o["object_id"]: o for o in snap["objects"]}
    # Entry-sync Deletes create nothing: no bogus
    # area entries for oids the server just deleted.
    check((AREA_A not in objs), repr(objs))
    check((AREA_B not in objs), repr(objs))
    check((objs[MOVER]["position"] == [57.89, 37.05]), repr(objs))
    check((objs[MOVER]["target"] == [50.90, 37.39]), repr(objs))
    check((snap["stream"]["object_messages_5_1"] == 3), repr(snap))
    s._handle_data_payload(MOVE_END)
    snap = s.perception_snapshot()
    objs = {o["object_id"]: o for o in snap["objects"]}
    check((objs[MOVER]["position"] == [50.90, 37.39]), repr(objs))
    check((objs[MOVER]["target"] is None), repr(objs))

    # #39 spawn witness: an unknown record type (the
    # synthetic 'A' 0x41 Add stand-in - the real type byte
    # is unpinned) must surface as an unparsed_tail, not
    # vanish. Alone, and trailing a decoded Update.
    def msg(body):
        total = 6 + len(body) + 1  # mlen excludes dir byte
        return (bytes([0x50, 0x05, 0x01])
                + total.to_bytes(4, "little") + body + b"\x00")

    add = bytes.fromhex("41dbffffff05000102")
    recs = parse_object_update(msg(add))
    check((recs == [{"kind": "unparsed_tail",
                     "record_type": 0x41,
                     "tail_len": len(add),
                     "tail_hex": add.hex(),
                     "strings": []}]), repr(recs))
    upd_body = MOVE_FLAG[7:-1]
    recs = parse_object_update(msg(upd_body + add))
    check((recs[0]["kind"] == "update_object"), repr(recs))
    check((recs[1]["kind"] == "unparsed_tail"), repr(recs))
    check((recs[1]["record_type"] == 0x41), repr(recs))
    # Known fixtures produce no tails.
    for fx in (SELF_SYNC_OBS, ENTRY_SYNC, MOVE_SELF,
               MOVE_MID, MOVE_END, AREA_SYNC_ALONE,
               USE_ACTION_STATE):
        check((all(r["kind"] != "unparsed_tail"
                   for r in parse_object_update(fx))), repr(fx))
    # Session census: tails counted by type with samples,
    # and no phantom object invented from the tail.
    s2 = PlayerSession()
    s2._handle_data_payload(msg(add))
    snap2 = s2.perception_snapshot()
    check((snap2["stream"]["unparsed_tails_5_1"] == \
        {"0x41": 1}), repr(snap2))
    check((snap2["stream"]["unparsed_tail_samples"][0][
        "tail_hex"] == add.hex()), repr(snap2))
    check((snap2["objects"] == []), repr(snap2))

    # Repository-tail capture (2026-12-10 live #46/#47):
    # the store-open (5, 1) tail was type 0x47, 1366
    # bytes, item names visible - and the old 128-byte
    # tail_hex cap destroyed the fixture. The full tail
    # must survive parse + session snapshot, with the
    # printable strings surfaced at their offsets.
    repo = (b"\x47" + b"\x00" * 200
            + b"Dwarven War Helm" + b"\x00" * 50
            + b"Potion of Cure Light Wounds"
            + b"\x00" * 1100)
    check((len(repo) > 1366), 'line 734: ' + 'len(repo) > 1366')
    recs = parse_object_update(msg(repo))
    check((recs[0]["tail_len"] == len(repo)), repr(recs))
    check((recs[0]["tail_hex"] == repo.hex()), repr(recs))
    check((recs[0]["strings"] == [
        {"offset": 201, "text": "Dwarven War Helm",
         "heuristic": True},
        {"offset": 267,
         "text": "Potion of Cure Light Wounds",
         "heuristic": True}]), repr(recs))
    s3 = PlayerSession()
    s3._handle_data_payload(msg(repo))
    sample = s3.perception_snapshot()["stream"][
        "unparsed_tail_samples"][0]
    check((sample["tail_hex"] == repo.hex()), repr(sample))
    check((sample["strings"][0]["text"] == \
        "Dwarven War Helm"), repr(sample))

    # Raw-frame retention (#21 / #90 desk leg): every
    # (5, 1) sample and mask-0x40 witness event keeps
    # the 7-byte header and the whole message byte-exact,
    # so a live capture can settle header/mlen/bit-byte
    # questions from status alone. PlayerUpdate sample:
    s5 = PlayerSession()
    s5._handle_data_payload(SELF_SYNC_OBS)
    sample = s5.perception_snapshot()["stream"][
        "player_update_rest_samples"][-1]
    check((sample["header_hex"] == \
        SELF_SYNC_OBS[:7].hex()), repr(sample))
    check((sample["raw_hex"] == SELF_SYNC_OBS.hex()), repr(sample))
    # Unparsed-tail sample:
    tail_frame = msg(add)
    s6 = PlayerSession()
    s6._handle_data_payload(tail_frame)
    sample = s6.perception_snapshot()["stream"][
        "unparsed_tail_samples"][0]
    check((sample["header_hex"] == tail_frame[:7].hex()), repr(sample))
    check((sample["raw_hex"] == tail_frame.hex()), repr(sample))
    # Mask-0x42 action-state witness event (consistent
    # length form of the pass-3 fixture body):
    use_frame = msg2(USE_ACTION_STATE[7:-1])
    s7 = PlayerSession()
    s7._handle_data_payload(use_frame)
    ev = s7.object_update_events[-1]
    check((ev["mask"] == 0x42), repr(ev))
    check((ev["header_hex"] == use_frame[:7].hex()), repr(ev))
    check((ev["raw_hex"] == use_frame.hex()), repr(ev))


    # ---- #526 audit-fix section ----
    # AST self-check: no bare assert may return (class 1).
    tree = ast.parse(open(os.path.realpath(__file__)).read())
    bare = [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check(bare == [], "bare asserts at %r" % bare)

    # Class 2+3: exact full dicts for every captured fixture,
    # including the formerly unparsed SELF_SYNC_MOV and AFTER.
    check(parse_object_update(SELF_SYNC_MOV) == [{
        "kind": "player_update", "object_id": MOVER,
        "wire_oid": 0xFFFFFFDB, "rest_len": 8,
        "rest_hex": "0001014424000000", "mask": 0x0100,
        "body_len": 8, "bundled_hex": ""}], "SELF_SYNC_MOV exact")
    check(parse_object_update(AFTER) == [{
        "kind": "player_update", "object_id": MOVER,
        "wire_oid": 0xFFFFFFDB, "rest_len": 8,
        "rest_hex": "0001014400000100", "mask": 0x0100,
        "body_len": 8, "bundled_hex": ""}], "AFTER exact")
    # Session leg for AFTER: rest sample pinned exact.
    sa = PlayerSession()
    sa._handle_data_payload(AFTER)
    check(sa.perception_snapshot()["stream"][
        "player_update_rest_samples"][-1]["rest_hex"]
        == "0001014400000100", "AFTER session rest sample")
    check(parse_object_update(ENTRY_SYNC)[2] == {
        "kind": "player_update", "object_id": OBSERVER,
        "wire_oid": 0xFFFFFFCF, "rest_len": 18,
        "rest_hex": "0020020000006d7a00806c7a008000000000",
        "mask": 0x2000, "body_len": 18,
        "bundled_hex": ""}, "ENTRY_SYNC rec2 exact")
    check(parse_object_update(MOVE_FLAG) == [{
        "kind": "update_object", "object_id": MOVER,
        "wire_oid": 0xFFFFFFDB, "mask": 0x40,
        "position": None, "target": None,
        "action_target_id": None,
        "action_target_wire_oid": None,
        "action_group_hex": None,
        "position_opaque_hex": None,
        "ff_group_hex": "ffff01000001",
        "record_hex": "5505dbffffff40000000ffff01000001"}],
        "MOVE_FLAG exact")
    check(parse_object_update(MOVE_SELF)[0] == {
        "kind": "update_object", "object_id": MOVER,
        "wire_oid": 0xFFFFFFDB, "mask": 0x47,
        "position": (58.04, 37.05),
        "target": (50.90, 37.39),
        "action_target_id": None,
        "action_target_wire_oid": None,
        "action_group_hex": None,
        "position_opaque_hex": "0f0f36",
        "ff_group_hex": "ffff01000001",
        "record_hex": "5505dbffffff47000000ac16790e0f0f36"
                      "0000803f0200000100e2139b0effff01000001"},
        "MOVE_SELF rec0 exact")
    check(parse_object_update(MOVE_SELF)[1] == {
        "kind": "player_update", "object_id": MOVER,
        "wire_oid": 0xFFFFFFDB, "rest_len": 20,
        "rest_hex": "0001014100000100000048428fc2154200000000",
        "mask": 0x0100, "body_len": 20,
        "bundled_hex": ""}, "MOVE_SELF rec1 exact")
    check(parse_object_update(MOVE_MID) == [{
        "kind": "update_object", "object_id": MOVER,
        "wire_oid": 0xFFFFFFDB, "mask": 0x07,
        "position": (57.89, 37.05),
        "target": (50.90, 37.39),
        "action_target_id": None,
        "action_target_wire_oid": None,
        "action_group_hex": None,
        "position_opaque_hex": "0f0f36",
        "ff_group_hex": None,
        "record_hex": "5505dbffffff070000009d16790e0f0f36"
                      "0000803f0200000100e2139b0e"}],
        "MOVE_MID exact")
    check(parse_object_update(MOVE_END) == [{
        "kind": "update_object", "object_id": MOVER,
        "wire_oid": 0xFFFFFFDB, "mask": 0x47,
        "position": (50.90, 37.39), "target": None,
        "action_target_id": None,
        "action_target_wire_oid": None,
        "action_group_hex": None,
        "position_opaque_hex": "0f0f36",
        "ff_group_hex": "ffff00000001",
        "record_hex": "5505dbffffff47000000e2139b0e0f0f36"
                      "0000803f0000000000ffff00000001"}],
        "MOVE_END exact")
    check(parse_object_update(WALK_START_EAST) == [{
        "kind": "update_object", "object_id": MOVER,
        "wire_oid": 0xFFFFFFDB, "mask": 0x47,
        "position": (50.96, 36.99),
        "target": (58.0, 37.43),
        "action_target_id": None,
        "action_target_wire_oid": None,
        "action_group_hex": None,
        "position_opaque_hex": "0f0faa",
        "ff_group_hex": "ffff01000001",
        "record_hex": "5505dbffffff47000000e813730e0f0faa"
                      "0000803f0200000100a8169f0effff01000001"}],
        "WALK_START_EAST exact")
    check(parse_object_update(PLACEABLE_SYNC) == [{
        "kind": "unparsed_tail", "record_type": 0x44,
        "tail_len": 6, "tail_hex": "4409a7190080",
        "strings": [], "subtype": 9, "object_id": 0x19A7,
        "wire_oid": 0x800019A7}], "PLACEABLE_SYNC exact")
    check(parse_object_update(USE_ACTION_STATE) == [{
        "kind": "update_object", "object_id": 0x7FFFFFFD,
        "wire_oid": 0xFFFFFFFD, "mask": 0x42,
        "position": None, "target": None,
        "action_target_id": 0x7FFFFFE5,
        "action_target_wire_oid": 0xFFFFFFE5,
        "action_group_hex": "d7e5ffffffffffff1a000001",
        "position_opaque_hex": None, "ff_group_hex": None,
        "record_hex": "5505fdffffff42000000"
                      "d7e5ffffffffffff1a000001"}],
        "USE_ACTION_STATE exact")

    # Class 7: header/length negatives, exact None as-is.
    for label, badmsg in [
            ("empty", b""),
            ("short3", SELF_SYNC_OBS[:3]),
            ("short6", SELF_SYNC_OBS[:6]),
            ("bad dir", b"\x51" + SELF_SYNC_OBS[1:]),
            ("bad major", SELF_SYNC_OBS[:1] + b"\x06"
             + SELF_SYNC_OBS[2:]),
            ("bad minor", SELF_SYNC_OBS[:2] + b"\x09"
             + SELF_SYNC_OBS[3:]),
            ("declared len +1", SELF_SYNC_OBS[:3]
             + (0x15).to_bytes(4, "little") + SELF_SYNC_OBS[7:]),
            ("declared len -1", SELF_SYNC_OBS[:3]
             + (0x13).to_bytes(4, "little") + SELF_SYNC_OBS[7:]),
            ("trailing extra byte", SELF_SYNC_OBS + b"\x00"),
            ("missing bit byte", SELF_SYNC_OBS[:-1])]:
        check(parse_object_update(badmsg) is None,
              "header negative " + label)

    # Class 4: body_len boundary/truncation matrix as-is.
    for label, rest, want in [
            ("mask 0x0000 header only",
             bytes.fromhex("0000"), 2),
            ("mask 0x0200 automap n=1",
             bytes.fromhex("000201aa"), 4),
            ("mask 0x0200 automap n=32 max",
             bytes.fromhex("000220") + bytes(32), 35),
            ("mask 0x0200 automap n=33 over",
             bytes.fromhex("000221") + bytes(33), None),
            ("mask 0x0200 automap n=0",
             bytes.fromhex("000200") + bytes(10), None),
            ("mask 0x0800 ability 12B",
             bytes.fromhex("0008") + bytes(12), 14),
            ("mask 0x0800 ability truncated",
             bytes.fromhex("0008") + bytes(11), None),
            ("mask 0x2000 counts 0,0",
             bytes.fromhex("0020") + bytes(8), 10),
            ("mask 0x2000 counts 2,1",
             bytes.fromhex("0020") + (2).to_bytes(4, "little")
             + bytes(8) + (1).to_bytes(4, "little")
             + bytes(4), 22),
            ("mask 0x2000 truncated 2nd count",
             bytes.fromhex("0020") + bytes(4) + bytes(2), None),
            ("mask 0x2000 huge count",
             bytes.fromhex("0020")
             + (1000).to_bytes(4, "little") + bytes(8), None),
            ("0x41 w1=1 unpinned",
             bytes.fromhex("0001014101000000") + bytes(20), None),
            ("0x41 w1=2 unpinned",
             bytes.fromhex("0001014102000000") + bytes(20), None),
            ("0x41 w1=8 unpinned",
             bytes.fromhex("0001014108000000") + bytes(20), None),
            ("0x41 truncated",
             bytes.fromhex("00010141") + bytes(2), None),
            ("0x53 truncated",
             bytes.fromhex("00010153") + bytes(4), None),
            ("0x53 exact + bundled 0x41",
             bytes.fromhex("00010153") + bytes(8)
             + bytes.fromhex("41efbeadde"), 12),
            ("0x0100 unknown tag 0x99",
             bytes.fromhex("00010199") + bytes(10), None),
            ("single bit 0x0002 undecoded",
             bytes.fromhex("0002") + bytes(20), None),
            ("single bit 0x0004 undecoded",
             bytes.fromhex("0004") + bytes(20), None)]:
        check(playerupdate_body_len(rest) == want,
              "body_len " + label)

    # Class 5: bundled-Add matrix as-is (name forms,
    # subtype, duplicate Add collapses to one record).
    def add_kinds(bundled_bytes):
        return [r["kind"] for r in
                parse_object_update(bundled_msg(bundled_bytes))]
    noname = (spawn_bundled[:-10]
              + bytes.fromhex("50052c7c0080ffff00000000"))
    recs = parse_object_update(bundled_msg(noname))
    check(recs[-1]["name"] is None, "Add name length 0")
    onechar = (spawn_bundled[:-10]
               + bytes.fromhex("50052c7c0080ffff0100000041"))
    recs = parse_object_update(bundled_msg(onechar))
    check(recs[-1]["name"] == "A", "Add name length 1")
    recs = parse_object_update(bundled_msg(spawn_bundled[:-3]))
    check(recs[-1]["name"] is None, "Add truncated name")
    check(add_kinds(bytes([0x41, 0x09]) + spawn_bundled[2:])
          == ["player_update"], "Add subtype 9 not decoded")
    check(add_kinds(spawn_bundled + spawn_bundled)
          == ["player_update", "bundled_add"],
          "duplicate Add same oid single record as-is")
    # Exact session object list (no dict-collapse, class 8).
    sobj = PlayerSession()
    sobj._handle_data_payload(spawn_msg)
    objects = sobj.perception_snapshot()["objects"]
    check(len(objects) == 1, "session objects list len")
    check(objects[0]["object_id"] == 0x7C2C
          and objects[0]["wire_oid"] == 0x80007C2C
          and objects[0]["kind"] == "creature"
          and objects[0]["name"] == "Maria"
          and objects[0]["position"] == [37.0, 33.6]
          and objects[0]["target"] is None
          and objects[0]["updates"] == 1
          and objects[0]["stale_area"] is False,
          "session object exact fields %r" % (objects,))

    # Class 6: action-group deviation matrix as-is. Lead
    # and undecoded bytes are NOT pinned (decode stands);
    # trailer is pinned (deviation tails whole).
    recs = parse_object_update(USE_ACTION_STATE.replace(
        bytes.fromhex("00d7e5"), bytes.fromhex("00d8e5")))
    check(recs[0]["action_target_id"] == 0x7FFFFFE5
          and recs[0]["action_group_hex"].startswith("d8"),
          "action lead byte unpinned as-is")
    recs = parse_object_update(USE_ACTION_STATE.replace(
        bytes.fromhex("1a000001"), bytes.fromhex("1b000001")))
    check(recs[0]["action_target_id"] == 0x7FFFFFE5,
          "action undecoded byte unpinned as-is")
    recs = parse_object_update(USE_ACTION_STATE.replace(
        bytes.fromhex("1a000001"), bytes.fromhex("1a000002")))
    check(recs[0]["action_target_id"] is None
          and recs[1]["kind"] == "unparsed_tail"
          and recs[1]["record_type"] == 0xD7,
          "action trailer deviation tails")
    # Session leg on the fixture itself (length corrected).
    sfix = PlayerSession()
    sfix._handle_data_payload(USE_ACTION_STATE)
    check(sfix.object_update_events[-1]["action_target_id"]
          == 0x7FFFFFE5, "fixture itself session witness")

    # Class 8: sample cap + counters as-is.
    scap = PlayerSession()
    for _ in range(30):
        scap._handle_data_payload(msg(add))
    stream = scap.perception_snapshot()["stream"]
    check(stream["object_messages_5_1"] == 30, "cap msg count")
    check(stream["unparsed_tails_5_1"] == {"0x41": 30},
          "cap tail counter")
    check(len(stream["unparsed_tail_samples"]) == 10,
          "tail sample cap 10 as-is")

    # Class 9: tail-string boundary matrix as-is.
    for label, body, want in [
            ("min length 4", b"\x47\x00ABCD\x00",
             [{"offset": 2, "text": "ABCD",
               "heuristic": True}]),
            ("below min 3", b"\x47\x00ABC\x00", []),
            ("at tail end", b"\x47\x00\x00WXYZ",
             [{"offset": 3, "text": "WXYZ",
               "heuristic": True}]),
            ("adjacent", b"\x47ABCD\x00EFGH\x00",
             [{"offset": 0, "text": "GABCD",
               "heuristic": True},
              {"offset": 6, "text": "EFGH",
               "heuristic": True}]),
            ("non-ascii breaks run",
             b"\x47\x00AB\x80CD\x00", [])]:
        recs = parse_object_update(msg(body))
        check(recs[0]["strings"] == want,
              "tail strings " + label + " %r" % (recs,))

    print("test_object_stream: PASS (%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
