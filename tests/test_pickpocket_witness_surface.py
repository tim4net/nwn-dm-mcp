#!/usr/bin/env python3
"""Pick-pocket transfer bracket (#105 desk pin).

pick pocket is PARTIAL (queue witness + feedback 150
detected, no transfer yet). use_skill_witnessed routed
skill 13 through the generic _effect_witnessed bracket,
which snapshots object stream / texts / chat / major-18
/ deletes only -- the one thing pick pocket flips on,
the transfer, was not carried: no own-inventory delta,
no feedback classification (observed 57/150 vs predicted
4/5/46/47/48), and no honesty guard in the tool text.

This pin: skill 13 gets a wrapper bracketing the R/I
repository union by oid (gained/lost with names and
tag before/after; an unseen baseline yields unknown,
never every post item as gained; an R->I equip move is
neither gain nor loss), each new feedback id classified
observed/predicted/other without promoting predicted
ids into FEEDBACK_NAMES, success always None (saved
.bic after logout stays the hard witness, gold
included), and the tool text naming the transfer bar.
Other skills keep byte-identical result keys.

Audit-hardened (#554): every verdict goes through
check() / check_eq() / check_raises() with an explicit
counter, so the verdict survives python3 -O (bare
asserts vanish there and the old PASS print was
unconditional); an AST self-check pins zero bare
asserts in this file. Tables, result key sets, ordered
feedback entries, inventory snapshots, queued wire
bytes, and tool renderings are pinned exactly instead
of by subset/substring. Repository state is driven
through the real (5, 1) recorder entry and the real
in-world gate (state set, not monkeypatched) except
where a leg is labelled direct-state. Seen/unseen,
move-direction, union-collision, multi-item,
simultaneous gain+loss, other-skill, refusal, and
tool forwarding/error matrices are covered.

Residuals pinned as-is so a change is a visible diff,
not endorsed as contract: seen is True when EITHER R
or I streamed (the other tag may never have streamed
and the delta still computes); a stale baseline still
counts as seen (age is reported, never aged out); an
oid present in both R and I resolves to the I entry
in the union; a negative session timeout is clamped
to a zero-length window by _effect_witnessed (the
tool layer refuses it); OBJECT_INVALID -1 is a legal
builder target; a stub RuntimeError propagates out of
the tool unwrapped (only SessionError/ValueError
become ToolError).

Run: python3 tests/test_pickpocket_witness_surface.py
"""
import ast
import copy
import importlib.util
import math
import os
import struct
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    FEEDBACK_NAMES, PICKPOCKET_PREDICTED_FEEDBACK,
    SKILL_PICKPOCKET, build_input_use_skill)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

TARGET = 0x6001
OWN_ITEM = 0x7001
STOLEN = 0x7002
EQUIPPED = 0x7005
DOOMED = 0x7004
CHECKS = [0]

PREDICTED = {
    4: "SKILL_PICKPOCKET_STOLE_ITEM",
    5: "SKILL_PICKPOCKET_STOLE_GOLD",
    46: "SKILL_PICKPOCKET_ATTEMPTING_TO_STEAL",
    47: "SKILL_PICKPOCKET_STOLE_ITEM_TARGET",
    48: "SKILL_PICKPOCKET_STOLE_GOLD_TARGET",
}
FEEDBACK = {
    15: "OBJECT_SPECIAL_KEY",
    18: "REST_BEGINNING_REST",
    19: "REST_FINISHED_REST",
    57: "SKILL_PICKPOCKET_TARGET_BROKE",
    94: "FLOATY_TEXT_STRING",
    121: "EQUIP_ONE_HANDED_WEAPON",
    150: "SKILL_PICKPOCKET_ATTEMPT_DETECTED",
    204: "SEND_MESSAGE_TO_PC",
}
EFFECT_KEYS = {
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
PICK_KEYS = EFFECT_KEYS | {
    "inventory_before", "inventory_after", "success",
    "inventory_gained", "inventory_lost"}
TARGET_LIMIT = (
    "target entry absent from the (5, 1) stream at "
    "baseline; only its appearance in the window can "
    "witness a target-state change, so a flat entry "
    "read does not distinguish refusal from an "
    "unwatched target")
GOLDEN_123 = bytes.fromhex(
    "700607190000000d00016000000000803f00000040"
    "0000404000")
GOLDEN_0 = (bytes.fromhex(
    "700607190000000d0001600000") + bytes(13))
GOLDEN_TAUNT = (bytes.fromhex(
    "70060719000000120001600000") + bytes(13))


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


def feedback_frame(fid):
    body = struct.pack("<H", fid) + b"\x00"
    return (b"P" + bytes([0x12, 0x0B])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def repo_msg(body):
    total = 6 + len(body) + 1
    return (bytes([0x50, 0x05, 0x01])
            + total.to_bytes(4, "little") + body + b"\x00")


def add_rec(tag, x, y, oid, name=b"", base=17):
    return (b"G" + tag + b"A" + bytes([x, y])
            + (oid | 0x80000000).to_bytes(4, "little")
            + bytes([base]) + b"\x00\x00" + name
            + b"\x00" * 8)


def slot_rec(mask, oid):
    return (b"GIA" + mask.to_bytes(4, "little")
            + (oid | 0x80000000).to_bytes(4, "little")
            + b"\x00" * 8)


def del_rec(tag, oid):
    return (b"G" + tag + b"D"
            + (oid | 0x80000000).to_bytes(4, "little"))


def apply_repo(sess, *records):
    sess._handle_data_payload(
        repo_msg(b"".join(records)))


def fresh_session():
    sess = PlayerSession()
    sess.state = "in-world"
    queued = []
    sess._raw_queue.put = queued.append
    return sess, queued


def run_leg(before=(), deliver=None, skill=13,
            timeout=0.22, sub=0, pos=(0.0, 0.0, 0.0),
            pre_feedback=()):
    sess, queued = fresh_session()
    if before:
        apply_repo(sess, *before)
    for fid in pre_feedback:
        sess._record_server_messages(feedback_frame(fid))
    if deliver is not None:
        def _deliver():
            time.sleep(0.03)
            deliver(sess)
        threading.Thread(target=_deliver,
                         daemon=True).start()
    res = sess.use_skill_witnessed(
        skill, TARGET, sub, pos, timeout=timeout)
    return sess, queued, res


def strip_age(snap):
    out = {"seen": snap["seen"], "tags": {}}
    for tag, slot in snap["tags"].items():
        check(isinstance(slot["age_s"], float)
              and 0.0 <= slot["age_s"] < 5.0,
              "age_s sane " + tag)
        check_eq(sorted(slot), ["age_s", "items"],
                 "slot keys " + tag)
        out["tags"][tag] = {"items": slot["items"]}
    check_eq(sorted(snap), ["seen", "tags"],
             "snapshot keys")
    return out


def repo_item(tag, oid, name, grid, base=17, slot=None):
    it = {"tag": tag, "op": "A", "object_id": oid,
          "wire_oid": oid | 0x80000000, "grid": grid,
          "base_item": base, "slot_mask": slot,
          "name": name, "signature_scan": True}
    if name is not None:
        it["name_heuristic"] = True
    return it


def check_common(res, timeout, label):
    check_eq(res["witnessed"], False, label + " witnessed")
    check_eq(res["witness"], None, label + " witness")
    check_eq(res["effect_window_s"], timeout,
             label + " window")
    check(isinstance(res["elapsed_s"], float)
          and timeout - 0.06 <= res["elapsed_s"]
          < timeout + 0.3, label + " elapsed sane")
    check_eq(res["target_entry_known"], False,
             label + " target known")
    check_eq(res["target_entry_before"], None,
             label + " entry before")
    check_eq(res["target_entry_after"], None,
             label + " entry after")
    check_eq(res["target_entry_records"], [],
             label + " records")
    check_eq(res["target_entry_records_truncated"],
             False, label + " truncated")
    check_eq(res["appeared_object_ids"], [],
             label + " appeared")
    check_eq(res["disappeared_object_ids"], [],
             label + " disappeared")
    check_eq(res["chat_new"], [], label + " chat")
    check_eq(res["deletes_before"], 0,
             label + " deletes before")
    check_eq(res["deletes_after"], 0,
             label + " deletes after")


def unseen_limit(which):
    return (TARGET_LIMIT + "; own-inventory repository "
            "unseen at " + which + " (R/I tags never "
            "streamed); transfer delta is unknown, not "
            "empty -- refresh with player_inventory "
            "{action: read, refresh: true} before firing")


def main():
    # AST self-check: zero bare asserts in this file,
    # so the counted verdict is the only verdict.
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    check_eq([n.lineno for n in ast.walk(tree)
              if isinstance(n, ast.Assert)], [],
             "zero bare asserts")

    # ---- tables exact, types pinned, staging agrees
    check_eq(SKILL_PICKPOCKET, 13, "skill id")
    check(type(SKILL_PICKPOCKET) is int, "skill type")
    check_eq(PICKPOCKET_PREDICTED_FEEDBACK, PREDICTED,
             "predicted table exact")
    check_eq(FEEDBACK_NAMES, FEEDBACK,
             "feedback table exact")
    for table, label in (
            (PICKPOCKET_PREDICTED_FEEDBACK, "predicted"),
            (FEEDBACK_NAMES, "feedback")):
        for k, v in table.items():
            check(type(k) is int and type(v) is str,
                  label + " entry types %r" % (k,))
    check_eq(set(PREDICTED) & set(FEEDBACK), set(),
             "predicted never promoted")
    spec = importlib.util.spec_from_file_location(
        "staging_specs",
        os.path.join(ROOT, "tools", "staging_specs.py"))
    staging = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(staging)
    check_eq(dict(staging.PICKPOCKET_PREDICTED_FEEDBACK),
             PREDICTED, "staging predicted exact")
    check_eq(staging.SKILL_PICKPOCKET, 13,
             "staging skill id")

    # ---- builder goldens + refusal matrix
    check_eq(build_input_use_skill(
        13, TARGET, 0, (1.0, 2.0, 3.0)), GOLDEN_123,
        "golden 1,2,3")
    check_eq(build_input_use_skill(
        13, TARGET, 0, (0.0, 0.0, 0.0)), GOLDEN_0,
        "golden origin")
    check_eq(build_input_use_skill(
        18, TARGET, 0, (0.0, 0.0, 0.0)), GOLDEN_TAUNT,
        "golden taunt")
    check_eq(len(GOLDEN_123), 26, "golden length")
    # Residual: OBJECT_INVALID -1 is a legal target.
    check_eq(build_input_use_skill(
        13, -1, 0, (0.0, 0.0, 0.0)),
        bytes.fromhex("700607190000000d000000007f")
        + bytes(13), "golden invalid target")
    for label, args, needle in [
            ("skill 256", (256, TARGET, 0, (0, 0, 0)),
             "skill_id must be a byte 0..255, got 256"),
            ("skill -1", (-1, TARGET, 0, (0, 0, 0)),
             "skill_id must be a byte"),
            ("skill bool", (True, TARGET, 0, (0, 0, 0)),
             "skill_id must be a byte 0..255, got True"),
            ("sub 256", (13, TARGET, 256, (0, 0, 0)),
             "subskill must be a byte 0..255, got 256"),
            ("sub bool", (13, TARGET, True, (0, 0, 0)),
             "subskill must be a byte"),
            ("oid 0", (13, 0, 0, (0, 0, 0)),
             "must name a target object"),
            ("oid str", (13, "x", 0, (0, 0, 0)),
             "object_id must be an object id"),
            ("oid bool", (13, True, 0, (0, 0, 0)),
             "object_id must be an object id"),
            ("oid huge", (13, 0x100000000, 0, (0, 0, 0)),
             "object_id must be an object id"),
            ("pos nan", (13, TARGET, 0,
                         (math.nan, 0, 0)),
             "position[0] must be a finite number"),
            ("pos inf", (13, TARGET, 0,
                         (0, math.inf, 0)),
             "position[1] must be a finite number"),
            ("pos bool", (13, TARGET, 0, (True, 0, 0)),
             "position[0]")]:
        check_raises(
            ValueError,
            lambda a=args: build_input_use_skill(*a),
            "builder " + label, needle)

    # ---- main leg: multi gain (R + I), simultaneous
    # loss, every feedback id classified in order,
    # duplicates kept, pre-window feedback excluded.
    def deliver_main(sess):
        apply_repo(
            sess,
            slot_rec(1, EQUIPPED),
            add_rec(b"R", 1, 0, STOLEN, b"Stolen Gem"),
            del_rec(b"R", DOOMED))
        for fid in (4, 5, 46, 47, 48, 57, 150, 999, 999):
            sess._record_server_messages(
                feedback_frame(fid))
    sess, queued, res = run_leg(
        before=(add_rec(b"R", 0, 0, OWN_ITEM,
                        b"Own Dagger"),
                add_rec(b"R", 2, 0, DOOMED,
                        b"Doomed Coin")),
        deliver=deliver_main, pos=(1.0, 2.0, 3.0),
        pre_feedback=(150,))
    check_eq(queued, [GOLDEN_123], "main queued exact")
    check_eq(set(res), PICK_KEYS, "main result keys")
    check_common(res, 0.22, "main")
    check_eq(res["witness_limit"], TARGET_LIMIT,
             "main limit")
    check_eq(res["success"], None, "main success None")
    check_eq(res["inventory_gained"], [
        {"object_id": STOLEN, "name": "Stolen Gem",
         "tag_before": None, "tag_after": "R"},
        {"object_id": EQUIPPED, "name": None,
         "tag_before": None, "tag_after": "I"}],
        "main gained ordered exact")
    check_eq(res["inventory_lost"], [
        {"object_id": DOOMED, "name": "Doomed Coin",
         "tag_before": "R", "tag_after": None}],
        "main lost exact")
    check_eq(strip_age(res["inventory_before"]), {
        "seen": True, "tags": {"R": {"items": [
            repo_item("R", OWN_ITEM, "Own Dagger",
                      [0, 0]),
            repo_item("R", DOOMED, "Doomed Coin",
                      [2, 0])]}}}, "main before exact")
    check_eq(strip_age(res["inventory_after"]), {
        "seen": True, "tags": {
            "R": {"items": [
                repo_item("R", OWN_ITEM, "Own Dagger",
                          [0, 0]),
                repo_item("R", STOLEN, "Stolen Gem",
                          [1, 0])]},
            "I": {"items": [
                repo_item("I", EQUIPPED, None, None,
                          base=None, slot=1)]}}},
        "main after exact")
    check_eq(res["server_texts_before"], 1,
             "main texts before")
    check_eq(res["server_texts_after"], 10,
             "main texts after")
    check_eq(res["major18_before"], 1, "main m18 before")
    check_eq(res["major18_after"], 10, "main m18 after")
    check_eq(res["major18_by_minor_new"], {"0x0b": 9},
             "main m18 delta")
    want_texts = []
    for i, (fid, cls, name, pred, text) in enumerate([
            (4, "predicted", None, PREDICTED[4], ""),
            (5, "predicted", None, PREDICTED[5], ""),
            (46, "predicted", None, PREDICTED[46], "."),
            (47, "predicted", None, PREDICTED[47], "/"),
            (48, "predicted", None, PREDICTED[48], "0"),
            (57, "observed", FEEDBACK[57], None, "9"),
            (150, "observed", FEEDBACK[150], None, ""),
            (999, "other", None, None, ""),
            (999, "other", None, None, "")]):
        want_texts.append({
            "seq": i + 2, "text": text,
            "feedback_id": fid, "feedback_name": name,
            "feedback_class": cls,
            "predicted_name": pred})
    check_eq(res["server_texts_new"], want_texts,
             "main feedback ordered exact")
    main_res = copy.deepcopy(res)

    # ---- moves, name change, union collision
    # R->I equip move: neither gain nor loss.
    sess, queued, res = run_leg(
        before=(add_rec(b"R", 0, 0, OWN_ITEM,
                        b"Own Dagger"),),
        deliver=lambda s: apply_repo(
            s, del_rec(b"R", OWN_ITEM),
            slot_rec(1, OWN_ITEM)))
    check_eq(queued, [GOLDEN_0], "R2I queued")
    check_eq(set(res), PICK_KEYS, "R2I keys")
    check_common(res, 0.22, "R2I")
    check_eq(res["inventory_gained"], [], "R2I gained")
    check_eq(res["inventory_lost"], [], "R2I lost")
    check_eq(res["success"], None, "R2I success")
    check_eq(res["witness_limit"], TARGET_LIMIT,
             "R2I limit")
    # The delete+add of one oid in a single payload
    # carries the parser duplicate/conflict flags.
    check_eq(strip_age(res["inventory_after"]), {
        "seen": True, "tags": {
            "R": {"items": []},
            "I": {"items": [
                dict(repo_item("I", OWN_ITEM, None, None,
                               base=None, slot=1),
                     duplicate_oid=True,
                     conflicting_ops=True)]}}},
        "R2I after exact")

    # I->R move (direct-state leg: a GID slot delete
    # does not remove the equipped item, pinned in
    # test_repository_items, so the I slot is cleared
    # directly to model the unequip refresh).
    def deliver_i2r(s):
        apply_repo(s, add_rec(b"R", 0, 0, OWN_ITEM,
                              b"Own Dagger"))
        s.repository_items_by_tag["I"]["items"] = {}
    sess, queued, res = run_leg(
        before=(slot_rec(1, OWN_ITEM),),
        deliver=deliver_i2r)
    check_eq(queued, [GOLDEN_0], "I2R queued")
    check_eq(res["inventory_gained"], [], "I2R gained")
    check_eq(res["inventory_lost"], [], "I2R lost")
    check_eq(res["success"], None, "I2R success")
    check_eq(strip_age(res["inventory_before"]), {
        "seen": True, "tags": {"I": {"items": [
            repo_item("I", OWN_ITEM, None, None,
                      base=None, slot=1)]}}},
        "I2R before exact")

    # Loss from I and gain into I in one window.
    def deliver_i_loss(s):
        s.repository_items_by_tag["I"]["items"] = {}
        apply_repo(s, slot_rec(2, EQUIPPED))
    sess, queued, res = run_leg(
        before=(slot_rec(1, OWN_ITEM),),
        deliver=deliver_i_loss)
    check_eq(res["inventory_gained"], [
        {"object_id": EQUIPPED, "name": None,
         "tag_before": None, "tag_after": "I"}],
        "I gain exact")
    check_eq(res["inventory_lost"], [
        {"object_id": OWN_ITEM, "name": None,
         "tag_before": "I", "tag_after": None}],
        "I loss exact")

    # Same-oid name change is neither gain nor loss.
    sess, queued, res = run_leg(
        before=(add_rec(b"R", 0, 0, OWN_ITEM,
                        b"Own Dagger"),),
        deliver=lambda s: apply_repo(
            s, add_rec(b"R", 0, 0, OWN_ITEM,
                       b"Renamed Dagger")))
    check_eq(res["inventory_gained"], [], "rename gained")
    check_eq(res["inventory_lost"], [], "rename lost")
    check_eq(strip_age(res["inventory_after"])["tags"]
             ["R"]["items"][0]["name"],
             "Renamed Dagger", "rename after name")

    # Union collision: oid in both R and I resolves to
    # I; deleting the R copy is then neither gain nor
    # loss, and the item is not double-counted.
    sess, queued, res = run_leg(
        before=(add_rec(b"R", 0, 0, OWN_ITEM,
                        b"Own Dagger"),
                slot_rec(1, OWN_ITEM)),
        deliver=lambda s: apply_repo(
            s, del_rec(b"R", OWN_ITEM)))
    check_eq(res["inventory_gained"], [],
             "collision gained")
    check_eq(res["inventory_lost"], [], "collision lost")
    check_eq(sorted(strip_age(res["inventory_before"])
                    ["tags"]), ["I", "R"],
             "collision before tags")

    # ---- seen/unseen matrix
    # Both unseen: unknown, never all-gained.
    sess, queued, res = run_leg()
    check_eq(queued, [GOLDEN_0], "unseen queued")
    check_eq(set(res), PICK_KEYS, "unseen keys")
    check_common(res, 0.22, "unseen")
    check_eq(res["inventory_gained"], None,
             "unseen gained None")
    check_eq(res["inventory_lost"], None,
             "unseen lost None")
    check_eq(res["success"], None, "unseen success")
    check_eq(res["witness_limit"], unseen_limit("baseline"),
             "unseen limit exact")
    check_eq(strip_age(res["inventory_before"]),
             {"seen": False, "tags": {}},
             "unseen before exact")
    check_eq(strip_age(res["inventory_after"]),
             {"seen": False, "tags": {}},
             "unseen after exact")

    # Unseen baseline, seen at window end.
    sess, queued, res = run_leg(
        deliver=lambda s: apply_repo(
            s, add_rec(b"R", 0, 0, STOLEN,
                       b"Stolen Gem")))
    check_eq(res["inventory_gained"], None,
             "unseen-base gained None")
    check_eq(res["inventory_lost"], None,
             "unseen-base lost None")
    check_eq(res["witness_limit"],
             unseen_limit("baseline"),
             "unseen-base limit exact")
    check_eq(strip_age(res["inventory_after"])["seen"],
             True, "unseen-base after seen")

    # Seen baseline, unseen at window end
    # (direct-state: repository cleared in window).
    def deliver_clear(s):
        s.repository_items_by_tag = {}
    sess, queued, res = run_leg(
        before=(add_rec(b"R", 0, 0, OWN_ITEM,
                        b"Own Dagger"),),
        deliver=deliver_clear)
    check_eq(res["inventory_gained"], None,
             "unseen-end gained None")
    check_eq(res["inventory_lost"], None,
             "unseen-end lost None")
    check_eq(res["witness_limit"],
             unseen_limit("window end"),
             "unseen-end limit exact")
    check_eq(strip_age(res["inventory_before"])["seen"],
             True, "unseen-end before seen")
    check_eq(strip_age(res["inventory_after"]),
             {"seen": False, "tags": {}},
             "unseen-end after exact")

    # Residual: R-only (I never streamed) still seen,
    # delta computes. Same for I-only.
    sess, queued, res = run_leg(
        before=(add_rec(b"R", 0, 0, OWN_ITEM,
                        b"Own Dagger"),),
        deliver=lambda s: apply_repo(
            s, add_rec(b"R", 1, 0, STOLEN,
                       b"Stolen Gem")))
    check_eq(res["inventory_gained"], [
        {"object_id": STOLEN, "name": "Stolen Gem",
         "tag_before": None, "tag_after": "R"}],
        "R-only gained exact")
    check_eq(res["witness_limit"], TARGET_LIMIT,
             "R-only limit has no unseen clause")
    sess, queued, res = run_leg(
        before=(slot_rec(1, OWN_ITEM),),
        deliver=lambda s: apply_repo(
            s, slot_rec(2, EQUIPPED)))
    check_eq(res["inventory_gained"], [
        {"object_id": EQUIPPED, "name": None,
         "tag_before": None, "tag_after": "I"}],
        "I-only gained exact")
    check_eq(res["witness_limit"], TARGET_LIMIT,
             "I-only limit has no unseen clause")

    # Residual: stale baseline still counts as seen;
    # age is reported, never aged out.
    sess, queued = fresh_session()
    apply_repo(sess, add_rec(b"R", 0, 0, OWN_ITEM,
                             b"Own Dagger"))
    sess.repository_items_by_tag["R"]["received_at"] = \
        time.time() - 3600
    res = sess.use_skill_witnessed(
        13, TARGET, timeout=0.15)
    check_eq(queued, [GOLDEN_0], "stale queued")
    check_eq(res["inventory_gained"], [], "stale gained")
    check_eq(res["inventory_lost"], [], "stale lost")
    check(res["inventory_before"]["tags"]["R"]["age_s"]
          >= 3599.0, "stale age reported")
    check_eq(res["witness_limit"], TARGET_LIMIT,
             "stale limit has no unseen clause")

    # Feedback entry with no feedback id classifies
    # as class None / predicted None (direct-state
    # injection of a non-feedback server text).
    def deliver_plain(s):
        with s._state_lock:
            s.server_messages_total += 1
            s.server_messages.append({
                "received_at": time.time(),
                "text": "plain notice",
                "text_truncated": False, "raw": "",
                "seq": s.server_messages_total})
    sess, queued, res = run_leg(
        before=(add_rec(b"R", 0, 0, OWN_ITEM,
                        b"Own Dagger"),),
        deliver=deliver_plain)
    check_eq(res["server_texts_new"], [{
        "seq": 1, "text": "plain notice",
        "feedback_id": None, "feedback_name": None,
        "feedback_class": None, "predicted_name": None}],
        "plain text classification exact")

    # ---- other skills: exact effect keys, no
    # pickpocket keys, feedback entries unclassified
    for skill, golden in ((18, GOLDEN_TAUNT),):
        sess, queued, res = run_leg(
            skill=skill, timeout=0.15,
            deliver=lambda s: s._record_server_messages(
                feedback_frame(150)))
        check_eq(queued, [golden], "other queued exact")
        check_eq(set(res), EFFECT_KEYS, "other keys exact")
        check_common(res, 0.15, "other")
        check_eq(res["witness_limit"], TARGET_LIMIT,
                 "other limit")
        check_eq(res["server_texts_new"], [{
            "seq": 1, "text": "", "feedback_id": 150,
            "feedback_name": FEEDBACK[150]}],
            "other feedback unclassified exact")
        for key in ("inventory_gained", "inventory_lost",
                    "inventory_before", "inventory_after",
                    "success"):
            check(key not in res, "other lacks " + key)

    # ---- session refusals: real gate, queue untouched
    sess = PlayerSession()
    queued = []
    sess._raw_queue.put = queued.append
    check_eq(sess.state, "disconnected", "default state")
    for skill in (13, 18):
        exc = check_raises(
            SessionError,
            lambda sk=skill: sess.use_skill_witnessed(
                sk, TARGET, timeout=0.05),
            "not in world skill %d" % skill)
        check_eq(str(exc),
                 "cannot use a skill while session is "
                 "disconnected", "gate message exact")
    check_eq(queued, [], "gate queued nothing")
    for label, kwargs, needle in [
            ("skill 256", {"skill": 256},
             "skill_id must be a byte"),
            ("oid 0", {"oid": 0},
             "must name a target object"),
            ("sub 256", {"sub": 256},
             "subskill must be a byte"),
            ("pos nan", {"pos": (math.nan, 0, 0)},
             "position[0] must be a finite number")]:
        sess, queued = fresh_session()
        apply_repo(sess, add_rec(b"R", 0, 0, OWN_ITEM,
                                 b"Own Dagger"))
        call = {"skill": 13, "oid": TARGET, "sub": 0,
                "pos": (0.0, 0.0, 0.0)}
        call.update(kwargs)
        check_raises(
            ValueError,
            lambda c=call, s=sess:
                s.use_skill_witnessed(
                    c["skill"], c["oid"], c["sub"],
                    c["pos"], timeout=0.05),
            "session refusal " + label, needle)
        check_eq(queued, [],
                 "refusal queued nothing " + label)

    # Residual: negative session timeout clamps to a
    # zero-length window (tool layer refuses it).
    sess, queued, res = run_leg(
        before=(add_rec(b"R", 0, 0, OWN_ITEM,
                        b"Own Dagger"),),
        timeout=-0.5)
    check_eq(queued, [GOLDEN_0], "neg timeout queued")
    check_eq(res["effect_window_s"], -0.5,
             "neg timeout window pinned")
    check_eq(res["inventory_gained"], [],
             "neg timeout gained")
    check_eq(res["success"], None, "neg timeout success")

    # ---- tool leg: stub bound to the real session
    # result shape (deepcopy of the main leg), full
    # text pinned, forwarded args pinned.
    calls = []

    class Stub:
        def __init__(self, result):
            self.result = result

        def use_skill_witnessed(self, skill, oid, sub,
                                pos, timeout=6.0):
            calls.append((skill, oid, sub, pos, timeout))
            return copy.deepcopy(self.result)

    orig = server.CTX.player
    try:
        server.CTX.player = Stub(main_res)
        out = server.tool_player_use_skill(
            {"skill": "pickpocket", "object_id": TARGET})
        check_eq(calls, [(13, TARGET, 0, (0.0, 0.0, 0.0),
                          6.0)], "tool forwarded exact")
        check_eq(sorted(out), ["content", "isError"],
                 "tool out keys")
        check_eq(out["isError"], False, "tool isError")
        check_eq(len(out["content"]), 1, "tool content len")
        check_eq(out["content"][0]["type"], "text",
                 "tool content type")
        want = "\n".join([
            "Use skill 13 sent on the player session "
            "(wire message 6/07, target object "
            "0x00006001). Server runs UseSkill "
            "(search/taunt/pickpocket/open lock/disable "
            "trap/set trap by id). Waits the full "
            "timeout as the effect window and brackets "
            "it (target entry diff, feedback, major-18 "
            "traffic) per #282. Pick pocket "
            "additionally brackets the own-inventory "
            "R/I union (gained/lost by oid) and "
            "classifies feedback observed (57/150) vs "
            "predicted (4/5/46/47/48) vs other per "
            "#105; refresh inventory before firing or "
            "the delta reads unknown.",
            "No queue witness within 6 s. Not proof of "
            "failure: acceptance is server-side, a "
            "gated target (already locked/unlocked, "
            "feat/skill absent) queues nothing "
            "silently, and stream blind spots hide "
            "records. Witness the effect: door locked "
            "state via bridge inspect, combat-chat "
            "(18, x), feedback, the object stream.",
            "Effect window 0.22 s: target-entry "
            "before: absent; after: absent (0 "
            "record(s) in window).",
            "Server text in window: [feedback 4 "
            "(predicted: SKILL_PICKPOCKET_STOLE_ITEM)] ",
            "Server text in window: [feedback 5 "
            "(predicted: SKILL_PICKPOCKET_STOLE_GOLD)] ",
            "Server text in window: [feedback 46 "
            "(predicted: "
            "SKILL_PICKPOCKET_ATTEMPTING_TO_STEAL)] .",
            "Server text in window: [feedback 47 "
            "(predicted: "
            "SKILL_PICKPOCKET_STOLE_ITEM_TARGET)] /",
            "Server text in window: [feedback 48 "
            "(predicted: "
            "SKILL_PICKPOCKET_STOLE_GOLD_TARGET)] 0",
            "Server text in window: [feedback 57 "
            "SKILL_PICKPOCKET_TARGET_BROKE (observed)] 9",
            "Server text in window: [feedback 150 "
            "SKILL_PICKPOCKET_ATTEMPT_DETECTED "
            "(observed)] ",
            "Server text in window: [feedback 999 "
            "(other)] ",
            "Server text in window: [feedback 999 "
            "(other)] ",
            "Own-inventory bracket (R/I union by "
            "oid): gained 0x00007002 Stolen Gem "
            "[- -> R], 0x00007005 (unnamed) [- -> I]; "
            "lost 0x00007004 Doomed Coin [R -> -].",
            "Transfer bar: queue witness + feedback "
            "prove send/attempt only, not a transfer; "
            "a repository gain in the window is the "
            "in-session hint and success stays "
            "unclaimed -- hard-confirm item + gold "
            "in the saved .bic after logout (no "
            "surface reads own gold), and pin any "
            "predicted feedback id only once "
            "observed live.",
            "Major-18 traffic in window: 1 -> 10 "
            "({'0x0b': 9}).",
            "Witness limit: " + TARGET_LIMIT + ".",
        ])
        check_eq(out["content"][0]["text"], want,
                 "tool full text exact")

        # Forwarding variants: int skill, subskill,
        # position, explicit timeout incl. 0.
        calls.clear()
        server.tool_player_use_skill({
            "skill": 13, "object_id": TARGET,
            "subskill": 3, "x": 1.5, "y": -2, "z": 0,
            "timeout": 0})
        check_eq(calls, [(13, TARGET, 3,
                          (1.5, -2.0, 0.0), 0.0)],
                 "tool forwarding variant exact")

        # Other-skill tool text carries no pickpocket
        # paragraph and no transfer bracket.
        other_res = {k: copy.deepcopy(main_res[k])
                     for k in EFFECT_KEYS}
        other_res["server_texts_new"] = []
        other_res["major18_before"] = 0
        other_res["major18_after"] = 0
        other_res["major18_by_minor_new"] = {}
        other_res["witness_limit"] = None
        server.CTX.player = Stub(other_res)
        calls.clear()
        out = server.tool_player_use_skill(
            {"skill": "taunt", "object_id": TARGET,
             "timeout": 2})
        check_eq(calls, [(18, TARGET, 0, (0.0, 0.0, 0.0),
                          2.0)], "taunt forwarded exact")
        text = out["content"][0]["text"]
        check("Pick pocket additionally" not in text,
              "taunt note has no pickpocket paragraph")
        check("Own-inventory bracket" not in text,
              "taunt text has no transfer bracket")
        check("Transfer bar" not in text,
              "taunt text has no transfer bar")
        check(text.startswith(
            "Use skill 18 sent on the player session "
            "(wire message 6/07, target object "
            "0x00006001)."), "taunt header exact")

        # Unseen rendering: unknown bracket, witnessed
        # queue line, appeared/disappeared, plain and
        # other texts, truncated records.
        unseen_res = copy.deepcopy(main_res)
        unseen_res.update({
            "witnessed": True, "witness": {"mask": 0x2A},
            "elapsed_s": 0.4, "effect_window_s": 6.0,
            "target_entry_records": [{}, {}],
            "target_entry_records_truncated": True,
            "appeared_object_ids": [0x8001],
            "disappeared_object_ids": [0x8002, 0x8003],
            "server_texts_new": [
                {"seq": 1, "text": "detected",
                 "feedback_id": 150,
                 "feedback_name": FEEDBACK[150],
                 "feedback_class": "observed",
                 "predicted_name": None},
                {"seq": 2, "text": "plain notice",
                 "feedback_id": None,
                 "feedback_name": None,
                 "feedback_class": None,
                 "predicted_name": None}],
            "major18_before": 3, "major18_after": 3,
            "major18_by_minor_new": {},
            "witness_limit": "custom limit",
            "inventory_gained": None,
            "inventory_lost": None})
        server.CTX.player = Stub(unseen_res)
        out = server.tool_player_use_skill(
            {"skill": "pickpocket", "object_id": TARGET})
        lines = out["content"][0]["text"].split("\n")
        check_eq(lines[1],
                 "Queue witness: a (5, 1) UpdateObject "
                 "mask 0x2a for this creature naming the "
                 "target within 0.4 s - the server "
                 "accepted and queued the action.",
                 "witnessed line exact")
        check_eq(lines[2],
                 "Effect window 6 s: target-entry "
                 "before: absent; after: absent (2 "
                 "record(s) in window, truncated by "
                 "poll cadence).",
                 "effect line exact")
        check_eq(lines[3],
                 "Appeared oids: 0x00008001; "
                 "disappeared oids: 0x00008002, "
                 "0x00008003.", "appeared line exact")
        check_eq(lines[4],
                 "Server text in window: [feedback 150 "
                 "SKILL_PICKPOCKET_ATTEMPT_DETECTED "
                 "(observed)] detected",
                 "observed line exact")
        check_eq(lines[5],
                 "Server text in window: plain notice",
                 "plain line exact")
        check_eq(lines[6],
                 "Own-inventory bracket (R/I union by "
                 "oid): gained unknown (repository "
                 "unseen); lost unknown (repository "
                 "unseen).", "unseen bracket exact")
        check(lines[7].startswith("Transfer bar:"),
              "unseen transfer bar present")
        check_eq(lines[8],
                 "Witness limit: custom limit.",
                 "unseen limit line exact")
        check_eq(len(lines), 9, "unseen line count")

        # Tool refusal matrix: stub never called.
        server.CTX.player = Stub(main_res)
        calls.clear()
        for label, args, needle in [
                ("skill name",
                 {"skill": "nope", "object_id": 1},
                 "'skill' must be one of"),
                ("skill bool",
                 {"skill": True, "object_id": 1},
                 "needs 'skill' (name or integer id)"),
                ("skill float",
                 {"skill": 13.0, "object_id": 1},
                 "needs 'skill'"),
                ("oid missing", {"skill": "pickpocket"},
                 "needs integer 'object_id'"),
                ("oid 0",
                 {"skill": "pickpocket", "object_id": 0},
                 "must be a positive 32-bit object id"),
                ("oid bool",
                 {"skill": "pickpocket",
                  "object_id": True},
                 "needs integer 'object_id'"),
                ("oid float",
                 {"skill": "pickpocket",
                  "object_id": 1.5},
                 "needs integer 'object_id'"),
                ("sub 256",
                 {"skill": "pickpocket", "object_id": 1,
                  "subskill": 256},
                 "'subskill' must be an integer 0..255"),
                ("sub bool",
                 {"skill": "pickpocket", "object_id": 1,
                  "subskill": True},
                 "'subskill' must be an integer"),
                ("x nan",
                 {"skill": "pickpocket", "object_id": 1,
                  "x": math.nan},
                 "'x' must be a finite number"),
                ("y inf",
                 {"skill": "pickpocket", "object_id": 1,
                  "y": math.inf},
                 "'y' must be a finite number"),
                ("z bool",
                 {"skill": "pickpocket", "object_id": 1,
                  "z": True},
                 "'z' must be a finite number"),
                ("timeout neg",
                 {"skill": "pickpocket", "object_id": 1,
                  "timeout": -1},
                 "timeout must be a finite number"),
                ("timeout cap",
                 {"skill": "pickpocket", "object_id": 1,
                  "timeout": 61},
                 "timeout must be a finite number"),
                ("timeout nan",
                 {"skill": "pickpocket", "object_id": 1,
                  "timeout": math.nan},
                 "timeout must be a finite number"),
                ("timeout bool",
                 {"skill": "pickpocket", "object_id": 1,
                  "timeout": True},
                 "timeout must be a finite number")]:
            check_raises(
                server.ToolError,
                lambda a=args:
                    server.tool_player_use_skill(a),
                "tool refusal " + label, needle)
        check_eq(calls, [], "tool refusals never forwarded")

        # Stub errors: SessionError/ValueError wrap to
        # ToolError with the message exact; other
        # exceptions propagate (residual).
        class Boom:
            def __init__(self, exc):
                self.exc = exc

            def use_skill_witnessed(self, *a, **k):
                raise self.exc
        for exc, want_type in [
                (SessionError("cannot use a skill while "
                              "session is disconnected"),
                 server.ToolError),
                (ValueError("skill_id must be a byte"),
                 server.ToolError),
                (RuntimeError("boom"), RuntimeError)]:
            server.CTX.player = Boom(exc)
            got = check_raises(
                want_type,
                lambda: server.tool_player_use_skill(
                    {"skill": "pickpocket",
                     "object_id": TARGET}),
                "stub error " + type(exc).__name__)
            check_eq(str(got), str(exc),
                     "stub error message exact")
    finally:
        server.CTX.player = orig
    check(server.CTX.player is orig, "player restored")

    print("test_pickpocket_witness_surface: PASS "
          "(%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
