#!/usr/bin/env python3
"""Non-capstone verb validators (#107 residual, #630):
use / examine / dialog / cast family and the same-class
player/DM verbs must refuse coerced args pre-send. A
bool/float oid, spell, index, grid, or flag previously
sent at a different object/spell/entry (or parked on
nan/inf, or raised bare after the send for the
rest/cast/memorize watch timeouts) and read back as the
silent refusal pattern.

Audit-hardened (#630 classes 1-8): every verdict goes
through counted check()/check_eq() helpers raising
AssertionError, so the verdict survives python3 -O (the
old file had 5 bare asserts on the positive side, an
unconditional ok print, message-blind refusal legs, one
stub installed as both seats with three unrecorded
methods, an asymmetric bad matrix, discarded valid
results with name-membership send checks, nine bad-leg
verbs with no valid leg, one-sided boundaries, and an
unverified CTX restore). An AST self-check pins zero
bare asserts, a negative control proves check() can
fail, and the final line pins the exact check count,
identical plain and -O. Refusal legs pin the message
and the exact recorded calls on BOTH seats (chat/roster
record their status pre-read); the stubs are distinct
per seat, record every method, and refuse unknown
method names. Valid legs pin the exact ordered call
list per seat (coerced values read back: object_id "7"
to 7, limit "5" to 5, timeout/wait_s 0 stays 0, follow
timeout 120, cast target OBJECT_INVALID, spell 0), the
result envelope, and a distinctive result-text needle,
in both witness-result shapes. Timeout and oid bad
matrices are symmetric per verb; boundaries are paired
inside/outside (2**32-1 vs 2**32, multi_class 2 vs 3,
class_id 255 vs 256, domains 255, spell_slot 63 vs 64,
timeout 60 vs 61, tell player_id max vs over).

Residuals still open on #630, not endorsed here: verbs
with no timeout parameter (door/invite/accept/kick/
follow/transfer/tell/DM verbs) silently ignore an
unknown timeout argument instead of refusing it;
player_chat limit <= 0 clamps to 1 rather than
refusing; dm_roster wait_s has no upper cap leg (a huge
wait is accepted); full result prose is pinned by
envelope + needle, not byte-exact.

Run: python3 tests/test_noncapstone_verb_validators.py
"""
import ast
import os
import sys

sys.path.insert(
    0, os.path.join(
        os.path.dirname(os.path.dirname(
            os.path.realpath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

INVALID = 0x7F000000
NAN = float("nan")
INF = float("inf")
CHECKS = [0]
EXPECTED_CHECKS = 1127


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (label, got, want))


class _Stub:
    METHODS = frozenset()
    # Both witness shapes: default is the unwitnessed
    # side, alt flips every shape field the handlers
    # branch on (witnessed/replied/opened/advanced).
    ALT = {"witnessed": False, "replied": True, "seen": 2,
           "opened": True, "advanced": True,
           "kinds": ["dialog"]}

    def __init__(self):
        self.calls = []
        self.party_messages_total = 0
        self.alt = False

    def _rec(self, name, *a, **kw):
        self.calls.append((name, a, kw))
        res = {"witnessed": True, "elapsed_s": 0.1,
               "witness": {"mask": 1, "minor": 2},
               "replied": False, "seen": 0,
               "opened": False, "advanced": False,
               "kinds": [], "frames": [],
               "outcome": "arrived",
               "destination": (1.0, 2.0, 0.0),
               "end": (1.0, 2.0, 0.0), "samples": 1,
               "area_oid": 7, "area_source": "explicit",
               "word": 0, "byte1": 0, "byte2": 1,
               "sends": 1, "object_id": 7,
               "target": (1.0, 2.0, 0.0), "slices": 1,
               "begin_reply": None, "events": [],
               "from": (0.0, 0.0, 0.0), "bridge_row": 1}
        if self.alt:
            res.update(self.ALT)
        return res

    def __getattr__(self, name):
        if name not in self.METHODS:
            raise AttributeError(name)
        return lambda *a, **kw: self._rec(name, *a, **kw)

    def perception_snapshot(self):
        self.calls.append(("snapshot", (), {}))
        return {"server_texts": [],
                "stream": {"ticks_54_2": 1}}

    def party_snapshot(self, **kw):
        self.calls.append(("party_snapshot", (), kw))
        return []

    def status(self):
        self.calls.append(("status", (), {}))
        return {"state": "in-world",
                "server_name": "stub", "module": "stub"}

    def roster_snapshot(self):
        self.calls.append(("roster_snapshot", (), {}))
        return []

    def chat_snapshot(self, **kw):
        self.calls.append(("chat_snapshot", (), kw))
        return []


class PlayerStub(_Stub):
    METHODS = frozenset({
        "use_object_witnessed", "examine_witnessed",
        "dialog_witnessed", "dialog_reply_witnessed",
        "change_door_state", "cast_spell",
        "cast_spell_like_ability", "memorize_spell",
        "unmemorize_spell", "rest",
        "area_loaded_reanswer", "party_list",
        "barter_start_witnessed", "barter_add_item",
        "barter_lock_witnessed",
        "barter_accept_witnessed", "barter_window",
        "barter_close_witnessed", "party_invite",
        "party_accept", "party_remove", "follow",
        "party_transfer", "tell", "move_to", "drive_to",
        "follow_drive", "level_up", "inventory_read",
        "use_item"})


class SessionStub(_Stub):
    METHODS = frozenset({
        "heal", "kill", "goto", "select", "run_script",
        "set_var_int", "request_roster"})


def main():
    # AST self-check: zero bare asserts in this file,
    # so -O cannot void any verdict below.
    with open(os.path.realpath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "bare assert count")
    # Negative control: check() really can fail.
    try:
        check(False, "negative control")
    except AssertionError:
        check(True, "negative control raised")
    else:
        raise AssertionError("check(False) did not raise")
    # INVALID is the shipped OBJECT_INVALID literal;
    # no server constant exports it, so pin the value
    # the cast leg below sends on the wire.
    check_eq(INVALID, 2130706432, "OBJECT_INVALID literal")
    # Unknown stub methods refuse instead of recording
    # a renamed/mistyped send happily.
    for stub_cls in (PlayerStub, SessionStub):
        try:
            getattr(stub_cls(), "no_such_verb")
        except AttributeError:
            check(True, stub_cls.__name__ + " unknown verb")
        else:
            raise AssertionError(
                stub_cls.__name__ + " accepted unknown verb")

    player = PlayerStub()
    session = SessionStub()
    orig_player = server.CTX.player
    orig_session = server.CTX.session
    orig_world = server.CTX.player_world
    server.CTX.player = player
    server.CTX.session = session
    server.CTX.player_world = None
    try:
        def refuse(fn, args, needle, pre_p=(), pre_s=()):
            player.calls.clear()
            session.calls.clear()
            label = "%s %r" % (fn.__name__, args)
            try:
                fn(args)
            except server.ToolError as exc:
                check(needle in str(exc),
                      label + " message: " + str(exc))
            else:
                raise AssertionError(
                    label + " accepted, want " + needle)
            check_eq(player.calls, list(pre_p),
                     label + " player calls")
            check_eq(session.calls, list(pre_s),
                     label + " session calls")

        # Explicit refusal legs: original matrix plus
        # the asymmetric gaps (malformed numeric
        # strings, surrogates, position shapes,
        # range edges). Message + no-call pinned.
        bad = [
            (server.tool_player_use, {"object_id": True},
             "player_use needs integer 'object_id', got True"),
            (server.tool_player_use,
             {"object_id": 7, "bit_byte": 168.0},
             "player_use 'bit_byte' must be an integer"),
            (server.tool_player_use,
             {"object_id": 7, "bit_byte": 255},
             "bit_byte 255 is refused"),
            (server.tool_player_use,
             {"object_id": 7, "form": []},
             "'form' must be one of"),
            (server.tool_player_use, {"object_id": "7x"},
             "player_use needs integer 'object_id' -"),
            (server.tool_player_use, {"object_id": ""},
             "player_use needs integer 'object_id' -"),
            (server.tool_player_use, {"object_id": " 7"},
             "player_use needs integer 'object_id' -"),
            (server.tool_player_dialog_reply,
             {"object_id": 7, "reply_index": True,
              "entry_index": 0},
             "'reply_index' must be an integer, got True"),
            (server.tool_player_dialog_reply,
             {"object_id": 7, "reply_index": 0,
              "entry_index": 1.9},
             "'entry_index' must be an integer, got 1.9"),
            (server.tool_player_dialog_reply,
             {"object_id": 7, "reply_index": 2 ** 32,
              "entry_index": 0},
             "'reply_index' must be an integer "
             "0..4294967295"),
            (server.tool_player_door_state,
             {"object_id": 7, "animation": 21.0},
             "'animation' must be an integer, got 21.0"),
            (server.tool_player_door_state,
             {"object_id": True, "animation": 21},
             "player_door_state needs integer "
             "'object_id', got True"),
            (server.tool_player_door_state,
             {"object_id": 7, "animation": -1},
             "'animation' must be an integer 0..65535"),
            (server.tool_player_door_state,
             {"object_id": 7, "animation": 65536},
             "'animation' must be an integer 0..65535"),
            (server.tool_player_cast, {"spell_id": True},
             "player_cast 'spell_id' must be an integer"),
            (server.tool_player_cast, {"spell_id": 102.9},
             "player_cast 'spell_id' must be an integer"),
            (server.tool_player_cast, {"spell_id": -1},
             "'spell_id' must be an integer "
             "0..4294967295"),
            (server.tool_player_cast,
             {"spell_id": 2 ** 32},
             "'spell_id' must be an integer "
             "0..4294967295"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": True},
             "player_cast 'flags' must be an integer"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": -1},
             "'flags' must be an integer 0..7"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 8},
             "'flags' must be an integer 0..7"),
            (server.tool_player_cast,
             {"spell_id": 102, "multi_class": 256},
             "'multi_class' must be an integer 0..2"),
            (server.tool_player_cast,
             {"spell_id": 102, "multi_class": 3},
             "'multi_class' must be an integer 0..2"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 1,
              "target": True},
             "player_cast needs integer 'target', "
             "got True"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 2,
              "position": "123"},
             "'position' must be [x, y, z] numbers"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 2,
              "position": [1.0, 2.0]},
             "'position' must be [x, y, z] numbers"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 2,
              "position": [True, 0.0, 0.0]},
             "'position' must be [x, y, z] finite "
             "numbers"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 2,
              "position": [NAN, 0.0, 0.0]},
             "'position' must be [x, y, z] finite "
             "numbers"),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 2,
              "position": [[1.0], 0.0, 0.0]},
             "'position' must be [x, y, z] finite "
             "numbers"),
            (server.tool_player_cast_spell_like,
             {"spell_id": 5, "caster_level": 1.9},
             "'caster_level' must be an integer"),
            (server.tool_player_cast_spell_like,
             {"spell_id": 5, "flags": 2,
              "position": [0.0, INF, 0.0]},
             "'position' must be [x, y, z] finite "
             "numbers"),
            (server.tool_player_memorize,
             {"spell_id": 102, "spell_slot": True},
             "'spell_slot' must be an integer, got True"),
            (server.tool_player_memorize,
             {"spell_id": 102, "spell_slot": -1},
             "'spell_slot' must be an integer 0..63"),
            (server.tool_player_memorize,
             {"spell_id": 102, "spell_slot": 64},
             "'spell_slot' must be an integer 0..63"),
            (server.tool_player_unmemorize,
             {"spell_level": 1.9, "spell_slot": 0},
             "'spell_level' must be an integer"),
            (server.tool_player_trade,
             {"action": "start", "object_id": 7,
              "initiator_id": True},
             "player_trade needs integer "
             "'initiator_id', got True"),
            (server.tool_player_trade,
             {"action": "add", "object_id": 7,
              "x": True, "y": 1},
             "player_trade 'x' must be an integer"),
            (server.tool_player_trade,
             {"action": "lock", "locked": "false"},
             "player_trade 'locked' must be a boolean"),
            (server.tool_player_trade,
             {"action": "accept", "accepted": "false"},
             "player_trade 'accepted' must be a boolean"),
            (server.tool_player_trade,
             {"action": "window", "open": 0},
             "player_trade 'open' must be a boolean"),
            (server.tool_player_tell,
             {"player_id": True, "text": "hi"},
             "player_tell needs a non-negative 32-bit "
             "integer 'player_id'"),
            (server.tool_player_tell,
             {"player_id": 2 ** 32, "text": "hi"},
             "player_tell needs a non-negative 32-bit "
             "integer 'player_id'"),
            (server.tool_player_tell,
             {"player_id": 0, "text": "\ud800hi"},
             "player_tell 'text' must be valid Unicode"),
            (server.tool_player_move, {"x": True, "y": 2.0},
             "player_move 'x' must be a finite number, "
             "got True"),
            (server.tool_player_move, {"x": NAN, "y": 2.0},
             "player_move 'x' must be a finite number "
             "within float32 range"),
            (server.tool_player_drive,
             {"x": 1.0, "y": 2.0, "word": True},
             "player_drive 'word' must be an integer"),
            (server.tool_player_drive,
             {"x": 1.0, "y": 2.0, "word": 65536},
             "player_drive 'word' must be an integer "
             "0..4095"),
            (server.tool_player_drive,
             {"x": 1.0, "y": 2.0, "area_oid": 1.9},
             "player_drive needs integer 'area_oid', "
             "got 1.9"),
            (server.tool_player_follow_drive,
             {"object_id": 7, "stop_radius": NAN},
             "'stop_radius' must be a finite number "
             ">= 0"),
            (server.tool_player_level_up,
             {"class_id": True, "hit_die": 6},
             "'class_id' must be an integer, got True"),
            (server.tool_player_level_up,
             {"class_id": -1, "hit_die": 6},
             "'class_id' must be an integer 0..255"),
            (server.tool_player_level_up,
             {"class_id": 256, "hit_die": 6},
             "'class_id' must be an integer 0..255"),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": True},
             "'hit_die' must be an integer, got True"),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "feats": "12"},
             "'feats' must be a list of feat ids"),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "domains": [True, 2]},
             "'domains' entry must be an integer "
             "0..255"),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "skill_changes": {"1": True}},
             "skill_changes value must be an integer "
             "-128..127"),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "spells_added": {"1": "102"}},
             "spells_added values must be lists"),
            (server.tool_dm_heal, {"target": True},
             "dm_heal needs integer 'target', got True"),
            (server.tool_dm_kill, {"target": 1.9},
             "dm_kill needs integer 'target', got 1.9"),
            (server.tool_dm_goto, {"target": 0},
             "dm_goto 'target' must be a positive "
             "32-bit object id"),
            (server.tool_dm_select, {"target": 2 ** 32},
             "dm_select 'target' must be a positive "
             "32-bit object id"),
            (server.tool_dm_runscript,
             {"script": "rgx_x", "target": True},
             "dm_runscript 'target' must be an integer"),
            (server.tool_dm_runscript,
             {"script": "\ud800x", "target": 0},
             "dm_runscript 'script' must be valid "
             "Unicode"),
            (server.tool_dm_setvar,
             {"name": "v", "value": 1.9},
             "dm_setvar 'value' must be an integer"),
            (server.tool_dm_setvar,
             {"name": "v", "value": 2 ** 31},
             "dm_setvar 'value' must be an integer "
             "-2147483648..2147483647"),
            (server.tool_dm_setvar,
             {"name": "\ud800v", "value": 1},
             "dm_setvar 'name' must be valid Unicode"),
            (server.tool_player_inventory,
             {"action": "read", "refresh": "false"},
             "player_inventory 'refresh' must be a "
             "boolean"),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": True},
             "player_inventory needs integer "
             "'item_id', got True"),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "position": "123"},
             "player_inventory 'position' must be "
             "[x, y, z] numbers"),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "subproperty": True},
             "player_inventory 'subproperty' must be "
             "an integer"),
        ]
        for fn, args, needle in bad:
            refuse(fn, args, needle)
        # Chat/roster read status before validating;
        # that pre-read is recorded and pinned, and
        # nothing else may be sent.
        for args, needle in [
                ({"limit": True},
                 "player 'limit' must be an integer, "
                 "got True"),
                ({"limit": "7x"},
                 "player 'limit' must be an integer, "
                 "got '7x'"),
                ({"raw": "false"},
                 "player 'raw' must be a boolean")]:
            refuse(server.tool_player_chat, args, needle,
                   pre_p=[("status", (), {})])
        for wait in (True, NAN, INF, -INF, -1, "soon"):
            refuse(server.tool_roster, {"wait_s": wait},
                   "dm_roster 'wait_s' must be a finite "
                   "number",
                   pre_s=[("status", (), {})])

        # Symmetric oid matrix: every object_id verb
        # refuses every bad shape pre-send, message
        # pinned to verb + field + shape class.
        oid_verbs = [
            (server.tool_player_examine, "player_examine"),
            (server.tool_player_dialog, "player_dialog"),
            (server.tool_player_invite, "player_invite"),
            (server.tool_player_accept, "player_accept"),
            (server.tool_player_party_kick,
             "player_party_kick"),
            (server.tool_player_follow, "player_follow"),
            (server.tool_player_party_transfer,
             "player_party_transfer"),
        ]
        oid_shapes = [
            (True, "needs integer 'object_id', got True"),
            (1.9, "needs integer 'object_id', got 1.9"),
            (0, "'object_id' must be a positive "
                "32-bit object id, got 0"),
            (-1, "'object_id' must be a positive "
                 "32-bit object id, got -1"),
            (2 ** 32, "'object_id' must be a positive "
                      "32-bit object id, got 4294967296"),
            ("7x", "needs integer 'object_id' -"),
        ]
        for fn, name in oid_verbs:
            for shape, tail in oid_shapes:
                refuse(fn, {"object_id": shape},
                       name + " " + tail)

        # Symmetric timeout matrix: every timeout-
        # bearing verb refuses nan/inf/-inf/bool/
        # string/negative pre-send; capped verbs also
        # refuse above the 60 s cap. Locomotion and
        # level-up waits are uncapped (valid legs pin
        # 90/120/3600 below).
        capped = [
            (server.tool_player_use, "player_use",
             {"object_id": 7}),
            (server.tool_player_examine, "player_examine",
             {"object_id": 7}),
            (server.tool_player_dialog, "player_dialog",
             {"object_id": 7}),
            (server.tool_player_dialog_reply,
             "player_dialog_reply",
             {"object_id": 7, "reply_index": 0,
              "entry_index": 0}),
            (server.tool_player_rest, "player_rest", {}),
            (server.tool_player_area_loaded_reanswer,
             "player_area_loaded_reanswer", {}),
            (server.tool_player_party_list,
             "player_party_list", {}),
            (server.tool_player_cast, "player_cast",
             {"spell_id": 102}),
            (server.tool_player_cast_spell_like,
             "player_cast_spell_like", {"spell_id": 5}),
            (server.tool_player_memorize,
             "player_memorize",
             {"spell_id": 102, "spell_slot": 0}),
            (server.tool_player_unmemorize,
             "player_unmemorize",
             {"spell_level": 0, "spell_slot": 0}),
            (server.tool_player_trade, "player_trade",
             {"action": "close"}),
            (server.tool_player_inventory,
             "player_inventory", {"action": "read"}),
        ]
        uncapped = [
            (server.tool_player_move, "player_move",
             {"x": 1.0, "y": 2.0}),
            (server.tool_player_drive, "player_drive",
             {"x": 1.0, "y": 2.0}),
            (server.tool_player_follow_drive,
             "player_follow_drive", {"object_id": 7}),
            (server.tool_player_level_up,
             "player_level_up",
             {"class_id": 1, "hit_die": 6}),
        ]
        bad_timeouts = [NAN, INF, -INF, True, "soon", -1]
        for fn, name, base in capped:
            for wait in bad_timeouts + [61, 1e9]:
                refuse(fn, dict(base, timeout=wait),
                       name + " timeout must be a finite "
                       "number of seconds >= 0 and <= 60")
        for fn, name, base in uncapped:
            for wait in bad_timeouts:
                refuse(fn, dict(base, timeout=wait),
                       name + " timeout must be a finite "
                       "number of seconds >= 0,")

        # Valid legs: exact ordered calls per seat,
        # result envelope, distinctive text needle.
        # Numeric strings, spell 0, OBJECT_INVALID
        # target, timeout/wait_s 0 (not the handler
        # default), long locomotion waits over the
        # 60 s cap, and a valid leg for every verb
        # with a bad leg above.
        snap = ("snapshot", (), {})

        def valid(fn, args, want_p, want_s, needle):
            player.calls.clear()
            session.calls.clear()
            label = "%s %r" % (fn.__name__, args)
            res = fn(args)
            check_eq(sorted(res), ["content", "isError"],
                     label + " envelope keys")
            check_eq(res["isError"], False,
                     label + " isError")
            check_eq(len(res["content"]), 1,
                     label + " content count")
            check_eq(res["content"][0]["type"], "text",
                     label + " content type")
            check(needle in res["content"][0]["text"],
                  label + " text needle " + needle)
            check_eq(player.calls, want_p,
                     label + " player calls")
            check_eq(session.calls, want_s,
                     label + " session calls")

        valid(server.tool_player_use,
              {"object_id": "7", "timeout": 0},
              [("use_object_witnessed", (7, 168),
                {"timeout": 0.0})], [], "Use queued")
        valid(server.tool_player_use,
              {"object_id": 7, "timeout": 60},
              [("use_object_witnessed", (7, 168),
                {"timeout": 60.0})], [], "Use queued")
        valid(server.tool_player_examine,
              {"object_id": 7, "timeout": 0},
              [("examine_witnessed", (7,),
                {"timeout": 0.0})], [],
              "No matching examine reply")
        valid(server.tool_player_dialog,
              {"object_id": 7, "timeout": 0},
              [("dialog_witnessed", (7,),
                {"timeout": 0.0})], [],
              "No conversation opened")
        valid(server.tool_player_dialog_reply,
              {"object_id": 7, "reply_index": 0,
               "entry_index": 0, "timeout": 0},
              [("dialog_reply_witnessed", (7, 0, 0),
                {"timeout": 0.0})], [],
              "No dialog advance")
        valid(server.tool_player_dialog_reply,
              {"object_id": 7,
               "reply_index": 2 ** 32 - 1,
               "entry_index": 2 ** 32 - 1, "timeout": 0},
              [("dialog_reply_witnessed",
                (7, 4294967295, 4294967295),
                {"timeout": 0.0})], [],
              "reply full-index 4294967295")
        valid(server.tool_player_door_state,
              {"object_id": 7, "animation": 21},
              [("change_door_state", (7, 21), {})], [],
              "ChangeDoorState sent")
        valid(server.tool_player_cast,
              {"spell_id": 102, "flags": 1,
               "target": INVALID, "timeout": 0},
              [snap,
               ("cast_spell",
                (102, 0, 0, 0, 1, INVALID, None, 0), {}),
               snap], [], "Cast sent")
        valid(server.tool_player_cast,
              {"spell_id": 0, "flags": 2,
               "position": [1.0, 2.0, 3.0],
               "timeout": 0},
              [snap,
               ("cast_spell",
                (0, 0, 0, 0, 2, None, (1.0, 2.0, 3.0), 0),
                {}),
               snap], [], "spell 0, class index 0")
        valid(server.tool_player_cast,
              {"spell_id": 102, "flags": 2,
               "position": (1.0, 2.0, 3.0),
               "timeout": 0},
              [snap,
               ("cast_spell",
                (102, 0, 0, 0, 2, None, (1.0, 2.0, 3.0),
                 0), {}),
               snap], [], "Cast sent")
        valid(server.tool_player_cast,
              {"spell_id": 102, "multi_class": 2,
               "timeout": 0},
              [snap,
               ("cast_spell",
                (102, 2, 0, 0, 0, None, None, 0), {}),
               snap], [], "class index 2")
        valid(server.tool_player_cast_spell_like,
              {"spell_id": 5, "caster_level": 3,
               "timeout": 0},
              [snap,
               ("cast_spell_like_ability",
                (5, 3, 0, None, None), {}),
               snap], [], "Spell-like cast sent")
        valid(server.tool_player_memorize,
              {"spell_id": 102, "spell_slot": 63,
               "timeout": 0},
              [snap,
               ("memorize_spell", (102, 63, 0, 0, 0), {}),
               snap], [], "Memorize sent")
        valid(server.tool_player_unmemorize,
              {"spell_level": 0, "spell_slot": 0,
               "timeout": 0},
              [snap,
               ("unmemorize_spell", (0, 0, 0), {}),
               snap], [], "Unmemorize sent")
        valid(server.tool_player_rest, {"timeout": 0},
              [snap, ("rest", (), {}), snap], [],
              "Rest sent")
        valid(server.tool_player_area_loaded_reanswer,
              {"timeout": 0},
              [snap, ("area_loaded_reanswer", (), {}),
               snap], [],
              "Manual AreaLoaded re-answer sent")
        valid(server.tool_player_party_list,
              {"timeout": 0},
              [("party_list", (), {}),
               ("party_snapshot", (),
                {"since_seq": 0})], [],
              "Party-list request queued")
        valid(server.tool_player_trade,
              {"action": "start", "object_id": 7,
               "initiator_id": 9, "timeout": 0},
              [("barter_start_witnessed", (7, 9),
                {"timeout": 0.0})], [],
              "Trade started with recipient")
        valid(server.tool_player_trade,
              {"action": "add", "object_id": 7,
               "x": 1, "y": 2, "timeout": 0},
              [("barter_add_item", (7, 1, 2), {})], [],
              "Trade add queued")
        valid(server.tool_player_trade,
              {"action": "lock", "locked": False,
               "timeout": 0},
              [("barter_lock_witnessed", (False,),
                {"timeout": 0.0})], [],
              "Trade list unlock sent")
        valid(server.tool_player_trade,
              {"action": "accept", "accepted": True,
               "timeout": 0},
              [("barter_accept_witnessed", (True,),
                {"timeout": 0.0})], [],
              "Trade accept=True sent")
        valid(server.tool_player_trade,
              {"action": "window", "open": True,
               "timeout": 0},
              [("barter_window", (True,), {})], [],
              "Trade window notice queued")
        valid(server.tool_player_trade,
              {"action": "close", "timeout": 0},
              [("barter_close_witnessed", (),
                {"timeout": 0.0})], [],
              "Trade close sent")
        for fn, call, needle in [
                (server.tool_player_invite,
                 "party_invite", "Party invitation queued"),
                (server.tool_player_accept,
                 "party_accept", "Party accept queued"),
                (server.tool_player_party_kick,
                 "party_remove", "Party kick queued"),
                (server.tool_player_follow,
                 "follow", "Follow queued"),
                (server.tool_player_party_transfer,
                 "party_transfer",
                 "Party leadership transfer queued")]:
            valid(fn, {"object_id": 7},
                  [(call, (7,), {})], [], needle)
        valid(server.tool_player_follow,
              {"object_id": 2 ** 32 - 1},
              [("follow", (4294967295,), {})], [],
              "object 0xffffffff")
        valid(server.tool_player_tell,
              {"player_id": 0, "text": "hi"},
              [("tell", (0, "hi"), {})], [],
              "Player tell queued")
        valid(server.tool_player_tell,
              {"player_id": 2 ** 32 - 1, "text": "hi"},
              [("tell", (4294967295, "hi"), {})], [],
              "Player tell queued")
        valid(server.tool_player_move,
              {"x": 1.0, "y": 2.0, "timeout": 0},
              [("move_to", (1.0, 2.0, 0.0),
                {"timeout": 0.0})], [],
              "Move outcome: arrived")
        valid(server.tool_player_move,
              {"x": 1.0, "y": 2.0, "timeout": 3600},
              [("move_to", (1.0, 2.0, 0.0),
                {"timeout": 3600.0})], [],
              "Move outcome: arrived")
        valid(server.tool_player_drive,
              {"x": 1.0, "y": 2.0, "word": 0,
               "byte2": 1, "timeout": 90},
              [("drive_to", (1.0, 2.0),
                {"word": 0, "byte2": 1,
                 "timeout": 90.0})], [],
              "Drive outcome: arrived")
        valid(server.tool_player_follow_drive,
              {"object_id": 7, "timeout": 120,
               "stop_radius": 0},
              [("follow_drive", (7,),
                {"timeout": 120.0,
                 "stop_radius": 0.0})], [],
              "Follow outcome: arrived")
        valid(server.tool_player_level_up,
              {"class_id": 1, "hit_die": 6,
               "feats": [10], "domains": [1, 2],
               "school": 0,
               "skill_changes": {"1": -1},
               "spells_added": {"1": [102]},
               "timeout": 0},
              [("level_up", (1, 6),
                {"skill_changes": {1: -1},
                 "skill_points_remaining": 0,
                 "feats": [10],
                 "spells_added": {1: [102]},
                 "spells_removed": None,
                 "ability_gain": None,
                 "familiar_type": 0,
                 "familiar_name": "",
                 "companion_type": 0,
                 "companion_name": "",
                 "domains": [1, 2], "school": 0,
                 "timeout": 0.0})], [],
              "Level-up verdict: arrived")
        valid(server.tool_player_level_up,
              {"class_id": 255, "hit_die": 6,
               "domains": [255, 255], "timeout": 0},
              [("level_up", (255, 6),
                {"skill_changes": None,
                 "skill_points_remaining": 0,
                 "feats": [], "spells_added": None,
                 "spells_removed": None,
                 "ability_gain": None,
                 "familiar_type": 0,
                 "familiar_name": "",
                 "companion_type": 0,
                 "companion_name": "",
                 "domains": [255, 255],
                 "school": None, "timeout": 0.0})], [],
              "Level-up verdict: arrived")
        for fn, args, call, needle in [
                (server.tool_dm_heal, {"target": 7},
                 ("heal", (7,), {}), "DM Heal"),
                (server.tool_dm_kill, {"target": 7},
                 ("kill", (7,), {}), "DM Kill"),
                (server.tool_dm_goto, {"target": 7},
                 ("goto", (7,), {}), "DM Goto"),
                (server.tool_dm_select,
                 {"target": 2 ** 32 - 1},
                 ("select", (4294967295,), {}),
                 "DM Select"),
                (server.tool_dm_runscript,
                 {"script": "rgx_x", "target": 0},
                 ("run_script", ("rgx_x", 0), {}),
                 "Cheat_RunScript"),
                (server.tool_dm_setvar,
                 {"name": "v", "target": 0,
                  "value": 2 ** 31 - 1},
                 ("set_var_int", (0, "v", 2147483647),
                  {}), "DM SetVar INT")]:
            valid(fn, args, [], [call], needle)
        valid(server.tool_player_inventory,
              {"action": "read", "refresh": True,
               "timeout": 0},
              [("inventory_read", (),
                {"refresh": True, "timeout": 0.0})], [],
              "Inventory not streamed yet")
        valid(server.tool_player_inventory,
              {"action": "use_item", "item_id": 7,
               "timeout": 0},
              [("use_item", (7, 0, None, None, None),
                {})], [], "UseItem sent")
        valid(server.tool_player_chat,
              {"limit": "5", "since_seq": 0,
               "raw": False},
              [("status", (), {}),
               ("roster_snapshot", (), {}),
               ("chat_snapshot", (),
                {"limit": 5, "since_seq": 0})], [],
              "0 message(s)")
        # wait_s=0 is a real no-wait, not the 2 s
        # default the old `or 2.0` made it; roster
        # rides the session seat, chat the player.
        valid(server.tool_roster, {"wait_s": 0}, [],
              [("status", (), {}),
               ("request_roster", (), {}),
               ("roster_snapshot", (), {})],
              "0 character(s)")

        # Alt witness shape: witnessed False, replied/
        # opened/advanced True. The other branch of
        # each shape-keyed result is pinned too.
        player.alt = True
        try:
            valid(server.tool_player_use,
                  {"object_id": 7, "timeout": 0},
                  [("use_object_witnessed", (7, 168),
                    {"timeout": 0.0})], [],
                  "No queue witness within 0 s")
            valid(server.tool_player_examine,
                  {"object_id": 7, "timeout": 0},
                  [("examine_witnessed", (7,),
                    {"timeout": 0.0})], [],
                  "arrived within 0.1 s")
            valid(server.tool_player_dialog,
                  {"object_id": 7, "timeout": 0},
                  [("dialog_witnessed", (7,),
                    {"timeout": 0.0})], [],
                  "Conversation traffic arrived")
            valid(server.tool_player_dialog_reply,
                  {"object_id": 7, "reply_index": 0,
                   "entry_index": 0, "timeout": 0},
                  [("dialog_reply_witnessed", (7, 0, 0),
                    {"timeout": 0.0})], [],
                  "Conversation advanced within 0.1 s")
            valid(server.tool_player_trade,
                  {"action": "lock", "locked": True,
                   "timeout": 0},
                  [("barter_lock_witnessed", (True,),
                    {"timeout": 0.0})], [],
                  "lock reply not seen within 0 s")
            valid(server.tool_player_trade,
                  {"action": "start", "object_id": 7,
                   "initiator_id": 9, "timeout": 0},
                  [("barter_start_witnessed", (7, 9),
                    {"timeout": 0.0})], [],
                  "no (35/2) start or (35/11) reject")
        finally:
            player.alt = False
    finally:
        server.CTX.player = orig_player
        server.CTX.session = orig_session
        server.CTX.player_world = orig_world
    # Restore identity is asserted, not assumed.
    check(server.CTX.player is orig_player,
          "CTX.player restored")
    check(server.CTX.session is orig_session,
          "CTX.session restored")
    check(server.CTX.player_world is orig_world,
          "CTX.player_world restored")
    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        raise AssertionError(
            "check count %d != %d"
            % (CHECKS[0], EXPECTED_CHECKS))
    print("test_noncapstone_verb_validators: ok "
          "(%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
