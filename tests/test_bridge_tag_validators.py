#!/usr/bin/env python3
"""Bridge tag string validators (#90): actor_tag /
target_tag on dm_jump/spawn/give/freeze/inspect rode
raw into the bridge row. The columns are TEXT, so
sqlite silently coerced a numeric tag to its decimal
text (123 -> tag '123', True -> tag '1', 1.5 ->
'1.5') and the consumer resolved - or refused - a
tag the caller never named, while a list/dict
deferred to a bridge-insert failure after the tool
had accepted the call. dm_spawn already refused a
non-string target_tag; its siblings and every
actor_tag did not. All now refuse ToolError before
enqueue via _tag_arg; None/"" keeps the omission
semantics (actor default, jump location fallback,
required-tag refusal), and real tags - PC names
with spaces included - queue verbatim. A
whitespace-only tag is the same omission (it
once rode verbatim and truthy, suppressing
dm_jump location validation), except dm_spawn
target_tag, whose contract refuses empty when
given - whitespace refuses there too.

Hardened for the #615 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, with a negative control,
so the printed count is identical plain and -O
(class 1). Refusals pin the exact tool/key/branch
message and the unchanged queue state, never any
ToolError, and the is_error text-return shape is
distinguished from a raised refusal (class 2).
dm_spawn target_tag gets the full bad-type plus
empty matrix its hand-rolled check was missing,
and BAD widens to bytes/tuple/set/negative/NaN/inf
(class 3). Omission and blank-character matrices
run per verb, with padded real tags queueing
verbatim (class 4). Lone-surrogate legs run per
verb/field; hostile strings are pinned as current
behaviour, not endorsed (class 5). Full row tuples
and exact replies are pinned, including the
actor-jump landing-check row, the both-given jump
note, and the dm_spawn effective-tag reply
(class 6). Refusals are interleaved after legal
rows and duplicate legal calls queue twice
(class 7). The harness uses a unique temp dir,
distinguishes missing from created-but-empty,
resolves via realpath, and restores CTX/env state
(class 8).

Run: python3 tests/test_bridge_tag_validators.py
     python3 -O tests/test_bridge_tag_validators.py
"""
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


class TagStr(str):
    """A str subclass is a string tag: legal, verbatim."""


BAD = [
    123, -7, 0, True, False, 1.5, -2.5,
    float("nan"), float("inf"), float("-inf"),
    ["x"], ("x",), {"x"}, {"x": 1},
    b"x", bytearray(b"x"),
]
BLANKS = [
    " ", "   ", "\t", "\n", "\r", "\v", "\f",
    "\u00a0", "\u2003", "\u202f", " \t\n ",
]
OMISSIONS = [None, "", " ", "\n", "\u00a0"]
SURROGATES = ["\ud800", "tag\udfff", "\udc00x"]

SPAWN_MSG = (
    "dm_spawn 'target_tag' must be a non-empty string "
    "when given (omit it for the consumer default tag)")
NEEDS = {
    "dm_give": (
        "dm_give needs 'target_tag' (recipient creature "
        "tag, or PC name - PCs do not resolve by tag "
        "server-side)"),
    "dm_freeze": "dm_freeze needs 'target_tag'",
    "dm_inspect": "dm_inspect needs 'target_tag'",
    "dm_jump": (
        "dm_jump needs 'target_tag' (jump to an object) "
        "or 'location' (area_tag:x:y:z)"),
}
NO_DB = (
    "No bridge DB configured: set NWN_BRIDGE_DB or pass "
    "bridge_db to dm_connect. Nothing was queued.")


def tag_msg(tool, key, value):
    return (
        f"{tool} {key!r} must be a string tag, "
        f"got {value!r} - a non-string tag coerces "
        "in the TEXT row column to a tag the "
        "caller never named")


def surrogate_msg(tool, key, value):
    return (
        f"{tool} {key!r} must be valid Unicode "
        "text (no lone surrogates - it cannot "
        "be encoded for the wire or the bridge "
        f"DB), got {value!r}")


def location_msg(value):
    return (
        "dm_jump 'location' must be 'area_tag:x:y:z' "
        "with numeric coordinates (the consumer "
        "refuses any other shape outright); "
        f"got {value!r}")


def rows_state(path):
    """Missing file vs created-but-empty queue are
    different states (class 8), never conflated."""
    if not os.path.exists(path):
        return ("missing",)
    import sqlite3
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            "SELECT id, actor_tag, action, target_tag, "
            "location, message, param, status, result, "
            "sent_at FROM bridge_action_queue ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return ("present", tuple(rows))


class Harness:
    def __init__(self, path):
        self.path = path
        self.expected = []

    @property
    def next_id(self):
        return len(self.expected) + 1

    def base_reply(self, action, row_id):
        return (
            f"Queued bridge action '{action}' as row "
            f"#{row_id} (status 'pending') in "
            f"{self.path}. A server-side consumer "
            "executes or refuses it on its heartbeat; "
            "the row's status/result fields record "
            "the outcome.")

    def refusal(self, fn, args, expected, label):
        """Exact message + queue untouched (2, 7)."""
        before = rows_state(self.path)
        try:
            fn(args)
        except server.ToolError as e:
            check(str(e) == expected,
                  f"{label}: message {e!r} != "
                  f"{expected!r}")
        else:
            raise AssertionError(
                f"{label}: accepted, expected refusal")
        check(rows_state(self.path) == before,
              f"{label}: queue changed on refusal")

    def queue(self, fn, args, new_rows, expected_text,
              label):
        """Exact reply + full row tuples (class 6).
        new_rows: (actor, action, target, location,
        message, param) per minted row, in order."""
        result = fn(args)
        check(result == {
            "content": [{"type": "text",
                         "text": expected_text}],
            "isError": False},
            f"{label}: reply {result!r} != "
            f"{expected_text!r}")
        for actor, action, target, location, \
                message, param in new_rows:
            self.expected.append((
                self.next_id, actor, action, target,
                location, message, param, "pending",
                None, None))
        check(rows_state(self.path) ==
              ("present", tuple(self.expected)),
              f"{label}: rows {rows_state(self.path)!r} "
              f"!= {self.expected!r}")


def main():
    # Class 1 negative control: check() itself raises
    # under plain and -O alike.
    saved_checks = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check(False) did not raise")
    CHECKS[0] = saved_checks
    check(True, "negative control raised")

    saved_bridge_db = server.CTX.bridge_db
    saved_env = os.environ.get("NWN_BRIDGE_DB")
    os.environ.pop("NWN_BRIDGE_DB", None)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(
            os.path.realpath(tmp), "bridge.sqlite3")
        empty_path = os.path.join(
            os.path.realpath(tmp), "empty.sqlite3")
        h = Harness(path)
        server.CTX.bridge_db = path
        try:
            # Class 8: missing is not created-but-empty,
            # and refusals never create the file.
            check(rows_state(path) == ("missing",),
                  "queue file exists before any call")
            q = server.BridgeQueue(empty_path)
            q.close()
            check(rows_state(empty_path) ==
                  ("present", ()),
                  "created-but-empty queue state")
            check(rows_state(empty_path) !=
                  rows_state(path),
                  "missing conflated with empty")

            # Class 3: bad-type target_tag refuses
            # pre-enqueue on every verb, dm_spawn's
            # hand-rolled check included.
            for bad in BAD:
                h.refusal(
                    server.tool_jump,
                    {"target_tag": bad,
                     "location": "area1:1:2:3"},
                    tag_msg("dm_jump", "target_tag", bad),
                    f"jump target {bad!r}")
                h.refusal(
                    server.tool_spawn,
                    {"resref": "nw_goblin",
                     "target_tag": bad},
                    SPAWN_MSG, f"spawn target {bad!r}")
                h.refusal(
                    server.tool_give,
                    {"resref": "nw_it_medkit001",
                     "target_tag": bad},
                    tag_msg("dm_give", "target_tag", bad),
                    f"give target {bad!r}")
                h.refusal(
                    server.tool_freeze,
                    {"target_tag": bad},
                    tag_msg("dm_freeze", "target_tag",
                            bad),
                    f"freeze target {bad!r}")
                h.refusal(
                    server.tool_inspect,
                    {"target_tag": bad},
                    tag_msg("dm_inspect", "target_tag",
                            bad),
                    f"inspect target {bad!r}")
            # Bad-type actor_tag refuses on all five.
            for bad in BAD:
                h.refusal(
                    server.tool_jump,
                    {"target_tag": "wp_entry",
                     "actor_tag": bad},
                    tag_msg("dm_jump", "actor_tag", bad),
                    f"jump actor {bad!r}")
                h.refusal(
                    server.tool_spawn,
                    {"resref": "nw_goblin",
                     "actor_tag": bad},
                    tag_msg("dm_spawn", "actor_tag", bad),
                    f"spawn actor {bad!r}")
                h.refusal(
                    server.tool_give,
                    {"resref": "nw_it_medkit001",
                     "target_tag": "Lueur",
                     "actor_tag": bad},
                    tag_msg("dm_give", "actor_tag", bad),
                    f"give actor {bad!r}")
                h.refusal(
                    server.tool_freeze,
                    {"target_tag": "boss_01",
                     "actor_tag": bad},
                    tag_msg("dm_freeze", "actor_tag",
                            bad),
                    f"freeze actor {bad!r}")
                h.refusal(
                    server.tool_inspect,
                    {"target_tag": "door_01",
                     "actor_tag": bad},
                    tag_msg("dm_inspect", "actor_tag",
                            bad),
                    f"inspect actor {bad!r}")
            check(rows_state(path) == ("missing",),
                  "a refusal created the queue file")

            # Class 4: required-tag omission and blank
            # matrices refuse with the needs shape;
            # dm_jump alone refuses, dm_jump with a bad
            # location validates it again, dm_spawn
            # refuses empty/blank when given.
            for empty in [None, ""] + BLANKS:
                h.refusal(
                    server.tool_give,
                    {"resref": "nw_it_medkit001",
                     "target_tag": empty},
                    NEEDS["dm_give"],
                    f"give omission {empty!r}")
                h.refusal(
                    server.tool_freeze,
                    {"target_tag": empty},
                    NEEDS["dm_freeze"],
                    f"freeze omission {empty!r}")
                h.refusal(
                    server.tool_inspect,
                    {"target_tag": empty},
                    NEEDS["dm_inspect"],
                    f"inspect omission {empty!r}")
                h.refusal(
                    server.tool_jump,
                    {"target_tag": empty},
                    NEEDS["dm_jump"],
                    f"jump omission {empty!r}")
                h.refusal(
                    server.tool_jump,
                    {"target_tag": empty,
                     "location": "not-a-location"},
                    location_msg("not-a-location"),
                    f"jump blank+bad loc {empty!r}")
            h.refusal(server.tool_jump, {},
                      NEEDS["dm_jump"], "jump bare {}")
            for empty in [""] + BLANKS:
                h.refusal(
                    server.tool_spawn,
                    {"resref": "nw_goblin",
                     "target_tag": empty},
                    SPAWN_MSG,
                    f"spawn empty {empty!r}")

            # Class 5: lone surrogates refuse per
            # verb/field, spawn target included.
            for bad in SURROGATES:
                h.refusal(
                    server.tool_jump,
                    {"target_tag": bad},
                    surrogate_msg("dm_jump",
                                  "target_tag", bad),
                    f"jump surrogate target {bad!r}")
                h.refusal(
                    server.tool_spawn,
                    {"resref": "nw_goblin",
                     "target_tag": bad},
                    surrogate_msg("dm_spawn",
                                  "target_tag", bad),
                    f"spawn surrogate target {bad!r}")
                h.refusal(
                    server.tool_give,
                    {"resref": "nw_it_medkit001",
                     "target_tag": bad},
                    surrogate_msg("dm_give",
                                  "target_tag", bad),
                    f"give surrogate target {bad!r}")
                h.refusal(
                    server.tool_freeze,
                    {"target_tag": bad},
                    surrogate_msg("dm_freeze",
                                  "target_tag", bad),
                    f"freeze surrogate target {bad!r}")
                h.refusal(
                    server.tool_inspect,
                    {"target_tag": bad},
                    surrogate_msg("dm_inspect",
                                  "target_tag", bad),
                    f"inspect surrogate {bad!r}")
                h.refusal(
                    server.tool_jump,
                    {"target_tag": "wp_entry",
                     "actor_tag": bad},
                    surrogate_msg("dm_jump",
                                  "actor_tag", bad),
                    f"jump surrogate actor {bad!r}")
                h.refusal(
                    server.tool_spawn,
                    {"resref": "nw_goblin",
                     "actor_tag": bad},
                    surrogate_msg("dm_spawn",
                                  "actor_tag", bad),
                    f"spawn surrogate actor {bad!r}")
                h.refusal(
                    server.tool_give,
                    {"resref": "nw_it_medkit001",
                     "target_tag": "Lueur",
                     "actor_tag": bad},
                    surrogate_msg("dm_give",
                                  "actor_tag", bad),
                    f"give surrogate actor {bad!r}")
                h.refusal(
                    server.tool_freeze,
                    {"target_tag": "boss_01",
                     "actor_tag": bad},
                    surrogate_msg("dm_freeze",
                                  "actor_tag", bad),
                    f"freeze surrogate actor {bad!r}")
                h.refusal(
                    server.tool_inspect,
                    {"target_tag": "door_01",
                     "actor_tag": bad},
                    surrogate_msg("dm_inspect",
                                  "actor_tag", bad),
                    f"inspect surrogate actor {bad!r}")

            # Class 2: no bridge DB is an is_error
            # text return, not a raised ToolError -
            # while a validator refusal still raises
            # before the DB is ever consulted.
            server.CTX.bridge_db = False
            for fn, args, label in [
                    (server.tool_freeze,
                     {"target_tag": "boss_01"},
                     "freeze no-db"),
                    (server.tool_give,
                     {"resref": "nw_it_medkit001",
                      "target_tag": "Lueur"},
                     "give no-db"),
                    (server.tool_inspect,
                     {"target_tag": "door_01"},
                     "inspect no-db"),
                    (server.tool_jump,
                     {"target_tag": "wp_entry"},
                     "jump no-db"),
                    (server.tool_spawn,
                     {"resref": "nw_goblin"},
                     "spawn no-db")]:
                result = fn(args)
                check(result == {
                    "content": [{"type": "text",
                                 "text": NO_DB}],
                    "isError": True},
                    f"{label}: {result!r}")
            h.refusal(
                server.tool_freeze, {"target_tag": 123},
                tag_msg("dm_freeze", "target_tag", 123),
                "freeze bad tag still raises no-db")
            check(rows_state(path) == ("missing",),
                  "no-db leg created the queue file")
            server.CTX.bridge_db = path

            # Class 4/6: actor omission matrix queues
            # the "" consumer default on every verb,
            # full row and exact reply per leg.
            for actor in OMISSIONS:
                row = h.next_id
                h.queue(
                    server.tool_give,
                    {"resref": "nw_it_medkit001",
                     "target_tag": "Zaf Rendar",
                     "actor_tag": actor},
                    [("", "give", "Zaf Rendar", None,
                      "1", "nw_it_medkit001")],
                    h.base_reply("give", row),
                    f"give actor omission {actor!r}")
                row = h.next_id
                h.queue(
                    server.tool_freeze,
                    {"target_tag": "boss_01",
                     "actor_tag": actor},
                    [("", "freeze", "boss_01", None,
                      None, None)],
                    h.base_reply("freeze", row),
                    f"freeze actor omission {actor!r}")
                row = h.next_id
                h.queue(
                    server.tool_inspect,
                    {"target_tag": "door_01",
                     "actor_tag": actor},
                    [("", "inspect", "door_01", None,
                      None, None)],
                    h.base_reply("inspect", row),
                    f"inspect actor omission {actor!r}")
                row = h.next_id
                h.queue(
                    server.tool_jump,
                    {"target_tag": "wp_entry",
                     "actor_tag": actor},
                    [("", "jump", "wp_entry", None,
                      None, None)],
                    h.base_reply("jump", row) + (
                        " No landing check queued: no "
                        "actor_tag given, so there is "
                        "no tag to inspect — pass "
                        "actor_tag to get one."),
                    f"jump actor omission {actor!r}")
                row = h.next_id
                effective = f"RGX_SPAWN_{row}"
                h.queue(
                    server.tool_spawn,
                    {"resref": "nw_goblin",
                     "actor_tag": actor},
                    [("", "spawn", None, None, None,
                      "nw_goblin")],
                    h.base_reply("spawn", row) + (
                        f" Effective spawn tag: "
                        f"'{effective}' (consumer "
                        "default for this row; no "
                        "target_tag given) - the "
                        "creature carries that Tag, "
                        "not its resref 'nw_goblin'. "
                        "Once the row is 'done', reach "
                        "it by tag with dm_inspect / "
                        "player_resolve_tag "
                        f"target_tag='{effective}' "
                        "(resolving by resref refuses); "
                        "the oid from seat perception "
                        "is the other handle."),
                    f"spawn actor omission {actor!r}")

            # Class 4: jump target omission/blank with
            # a real location jumps by location; spawn
            # target None is the consumer default.
            for empty in [None, ""] + BLANKS:
                row = h.next_id
                h.queue(
                    server.tool_jump,
                    {"target_tag": empty,
                     "location": "area1:1:2:3"},
                    [("", "jump", None, "area1:1:2:3",
                      None, None)],
                    h.base_reply("jump", row) + (
                        " No landing check queued: no "
                        "actor_tag given, so there is "
                        "no tag to inspect — pass "
                        "actor_tag to get one."),
                    f"jump by location {empty!r}")
            row = h.next_id
            effective = f"RGX_SPAWN_{row}"
            h.queue(
                server.tool_spawn,
                {"resref": "nw_goblin",
                 "target_tag": None,
                 "location": "area1:4:5:6",
                 "actor_tag": "dm_avatar"},
                [("dm_avatar", "spawn", None,
                  "area1:4:5:6", None, "nw_goblin")],
                h.base_reply("spawn", row) + (
                    f" Effective spawn tag: "
                    f"'{effective}' (consumer default "
                    "for this row; no target_tag "
                    "given) - the creature carries "
                    "that Tag, not its resref "
                    "'nw_goblin'. Once the row is "
                    "'done', reach it by tag with "
                    "dm_inspect / player_resolve_tag "
                    f"target_tag='{effective}' "
                    "(resolving by resref refuses); "
                    "the oid from seat perception is "
                    "the other handle."),
                "spawn explicit None target + location")
            row = h.next_id
            h.queue(
                server.tool_spawn,
                {"resref": "nw_goblin",
                 "target_tag": "goblin_boss"},
                [("", "spawn", "goblin_boss", None,
                  None, "nw_goblin")],
                h.base_reply("spawn", row) + (
                    " Effective spawn tag: "
                    "'goblin_boss' - the creature "
                    "carries that Tag, not its "
                    "resref 'nw_goblin'. Once the "
                    "row is 'done', reach it by tag "
                    "with dm_inspect / "
                    "player_resolve_tag "
                    "target_tag='goblin_boss' "
                    "(resolving by resref refuses); "
                    "the oid from seat perception is "
                    "the other handle."),
                "spawn explicit target")

            # Class 4/5/6: padded real tags, a str
            # subclass, and hostile strings queue
            # verbatim (pinned, not endorsed); stack /
            # duration / nth ride in message/param.
            row = h.next_id
            h.queue(
                server.tool_freeze,
                {"target_tag": " boss_01 ",
                 "actor_tag": " dm_avatar ",
                 "param": "30"},
                [(" dm_avatar ", "freeze", " boss_01 ",
                  None, None, "30")],
                h.base_reply("freeze", row),
                "freeze padded tags + param")
            row = h.next_id
            h.queue(
                server.tool_give,
                {"resref": "nw_it_medkit001",
                 "target_tag": " Zaf Rendar ",
                 "stack": 3},
                [("", "give", " Zaf Rendar ", None,
                  "3", "nw_it_medkit001")],
                h.base_reply("give", row),
                "give padded target + stack")
            row = h.next_id
            h.queue(
                server.tool_inspect,
                {"target_tag": TagStr("door_sub"),
                 "nth": 2},
                [("", "inspect", "door_sub", None,
                  None, "2")],
                h.base_reply("inspect", row),
                "inspect str subclass + nth")
            for hostile in [
                    "a\x01b", "a\nb", "a\x00b",
                    "\u200b", "tag\U0001f600",
                    "x" * 256]:
                row = h.next_id
                h.queue(
                    server.tool_freeze,
                    {"target_tag": hostile},
                    [("", "freeze", hostile, None,
                      None, None)],
                    h.base_reply("freeze", row),
                    f"freeze hostile {hostile[:12]!r}")
            # Over the 256-char bridge field cap the
            # tag validator accepts but enqueue returns
            # the is_error shape and mints no row.
            for hostile in ["x" * 257, "x" * 5000]:
                before = rows_state(path)
                result = server.tool_freeze(
                    {"target_tag": hostile})
                check(result == {
                    "content": [{
                        "type": "text",
                        "text": "bridge target_tag "
                                "exceeds 256 chars"}],
                    "isError": True},
                    f"freeze over-cap {len(hostile)}: "
                    f"{result!r}")
                check(rows_state(path) == before,
                      "over-cap tag minted a row")

            # Class 6: actor jump queues the landing-
            # check inspect row; both-given jump pins
            # the consumer-ignores-location note.
            row = h.next_id
            h.queue(
                server.tool_jump,
                {"target_tag": "wp_entry",
                 "actor_tag": "dm_avatar"},
                [("dm_avatar", "jump", "wp_entry",
                  None, None, None),
                 ("", "inspect", "dm_avatar", None,
                  None, None)],
                h.base_reply("jump", row) + (
                    f" Landing check queued as "
                    f"inspect row #{row + 1} for "
                    "'dm_avatar' (next heartbeat "
                    "after the jump): read that "
                    "row's result for the landing "
                    "verdict, not the jump row's "
                    "'done'."),
                "jump target + actor landing check")
            row = h.next_id
            h.queue(
                server.tool_jump,
                {"location": "area1:1:2:3",
                 "actor_tag": " dm_avatar "},
                [(" dm_avatar ", "jump", None,
                  "area1:1:2:3", None, None),
                 ("", "inspect", " dm_avatar ", None,
                  None, None)],
                h.base_reply("jump", row) + (
                    f" Landing check queued as "
                    f"inspect row #{row + 1} for "
                    "' dm_avatar ' (next heartbeat "
                    "after the jump): read that "
                    "row's result for the landing "
                    "verdict, not the jump row's "
                    "'done'."),
                "jump location + padded actor")
            row = h.next_id
            h.queue(
                server.tool_jump,
                {"target_tag": "wp_entry",
                 "location": "not-a-location",
                 "actor_tag": "dm_avatar"},
                [("dm_avatar", "jump", "wp_entry",
                  "not-a-location", None, None),
                 ("", "inspect", "dm_avatar", None,
                  None, None)],
                h.base_reply("jump", row) + (
                    f" Landing check queued as "
                    f"inspect row #{row + 1} for "
                    "'dm_avatar' (next heartbeat "
                    "after the jump): read that "
                    "row's result for the landing "
                    "verdict, not the jump row's "
                    "'done'. Note: both target_tag "
                    "and location were given; the "
                    "consumer jumps to target_tag "
                    "and ignores location."),
                "jump both given + actor")
            row = h.next_id
            h.queue(
                server.tool_jump,
                {"target_tag": "wp_entry",
                 "location": "area1:1:2:3"},
                [("", "jump", "wp_entry",
                  "area1:1:2:3", None, None)],
                h.base_reply("jump", row) + (
                    " No landing check queued: no "
                    "actor_tag given, so there is "
                    "no tag to inspect — pass "
                    "actor_tag to get one. Note: "
                    "both target_tag and location "
                    "were given; the consumer jumps "
                    "to target_tag and ignores "
                    "location."),
                "jump both given, no actor")

            # Class 7: duplicate legal calls queue
            # twice; refusals after legal rows mint
            # nothing, mutate nothing, and leave the
            # id sequence undisturbed.
            for dup in (1, 2):
                row = h.next_id
                h.queue(
                    server.tool_freeze,
                    {"target_tag": "boss_01"},
                    [("", "freeze", "boss_01", None,
                      None, None)],
                    h.base_reply("freeze", row),
                    f"duplicate freeze {dup}")
            h.refusal(
                server.tool_freeze, {"target_tag": 123},
                tag_msg("dm_freeze", "target_tag", 123),
                "refusal after legal: bad target")
            h.refusal(
                server.tool_spawn,
                {"resref": "nw_goblin",
                 "target_tag": ["x"]},
                SPAWN_MSG,
                "refusal after legal: spawn target")
            h.refusal(
                server.tool_give,
                {"resref": "nw_it_medkit001",
                 "target_tag": "  "},
                NEEDS["dm_give"],
                "refusal after legal: blank target")
            h.refusal(
                server.tool_inspect,
                {"target_tag": "door_01",
                 "actor_tag": "\ud800"},
                surrogate_msg("dm_inspect",
                              "actor_tag", "\ud800"),
                "refusal after legal: surrogate actor")
            row = h.next_id
            h.queue(
                server.tool_freeze,
                {"target_tag": "boss_01"},
                [("", "freeze", "boss_01", None,
                  None, None)],
                h.base_reply("freeze", row),
                "legal after refusals, id undisturbed")

            # created_at is the one non-deterministic
            # column: pin its shape on every row.
            import sqlite3
            conn = sqlite3.connect(path)
            try:
                stamps = [r[0] for r in conn.execute(
                    "SELECT created_at FROM "
                    "bridge_action_queue ORDER BY id")]
            finally:
                conn.close()
            check(len(stamps) == len(h.expected),
                  f"created_at count {len(stamps)}")
            check(all(
                isinstance(s, str) and re.fullmatch(
                    r"\d{4}-\d{2}-\d{2} "
                    r"\d{2}:\d{2}:\d{2}", s)
                for s in stamps),
                f"created_at shapes {stamps!r}")
        finally:
            server.CTX.bridge_db = saved_bridge_db
    if saved_env is None:
        os.environ.pop("NWN_BRIDGE_DB", None)
    else:
        os.environ["NWN_BRIDGE_DB"] = saved_env
    check(server.CTX.bridge_db == saved_bridge_db,
          "CTX.bridge_db not restored")
    check(os.environ.get("NWN_BRIDGE_DB") == saved_env,
          "NWN_BRIDGE_DB not restored")
    print("bridge tag validators OK "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
