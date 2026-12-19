#!/usr/bin/env python3
"""Non-capstone verb validators (#107 residual):
use / examine / dialog / cast family and the
same-class player/DM verbs must refuse coerced
args pre-send, the class #161-#163 closed on the
staging/tail/capstone verbs. A bool/float oid,
spell, index, grid, or flag previously sent at a
different object/spell/entry (or parked on
nan/inf, or raised bare after the send for the
rest/cast/memorize watch timeouts) and read back
as the silent refusal pattern.

Run: python3 tests/test_noncapstone_verb_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

INVALID = 0x7F000000
NAN = float("nan")
INF = float("inf")


class Stub:
    def __init__(self):
        self.calls = []
        self.party_messages_total = 0

    def _rec(self, name, *a, **kw):
        self.calls.append((name, a, kw))
        return {"witnessed": True, "elapsed_s": 0.1,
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
                "from": (0.0, 0.0, 0.0),
                "bridge_row": 1}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **kw: self._rec(name, *a, **kw)

    def perception_snapshot(self):
        self.calls.append(("snapshot", (), {}))
        return {"server_texts": [],
                "stream": {"ticks_54_2": 1}}

    def party_snapshot(self, **kw):
        return []

    def status(self):
        return {"state": "in-world",
                "server_name": "stub", "module": "stub"}

    def roster_snapshot(self):
        return []

    def chat_snapshot(self, **kw):
        self.calls.append(("chat_snapshot", (), kw))
        return []


def main():
    stub = Stub()
    orig_player = server.CTX.player
    orig_session = server.CTX.session
    orig_world = server.CTX.player_world
    server.CTX.player = stub
    server.CTX.session = stub
    server.CTX.player_world = None
    try:
        bad = [
            # use / examine / dialog / reply / door
            (server.tool_player_use,
             {"object_id": True}),
            (server.tool_player_use,
             {"object_id": 7, "bit_byte": 168.0}),
            (server.tool_player_use,
             {"object_id": 7, "form": []}),
            (server.tool_player_use,
             {"object_id": 7, "timeout": NAN}),
            (server.tool_player_examine,
             {"object_id": 1.9}),
            (server.tool_player_examine,
             {"object_id": 0}),
            (server.tool_player_dialog,
             {"object_id": -5}),
            (server.tool_player_dialog,
             {"object_id": 7, "timeout": True}),
            (server.tool_player_dialog_reply,
             {"object_id": 7, "reply_index": True,
              "entry_index": 0}),
            (server.tool_player_dialog_reply,
             {"object_id": 7, "reply_index": 0,
              "entry_index": 1.9}),
            (server.tool_player_dialog_reply,
             {"object_id": 7, "reply_index": 2 ** 32,
              "entry_index": 0}),
            (server.tool_player_door_state,
             {"object_id": 7, "animation": 21.0}),
            (server.tool_player_door_state,
             {"object_id": True, "animation": 21}),
            # rest / area / party-list watch timeouts
            # (parsed after the send before)
            (server.tool_player_rest,
             {"timeout": NAN}),
            (server.tool_player_rest,
             {"timeout": "soon"}),
            (server.tool_player_area_loaded_reanswer,
             {"timeout": INF}),
            (server.tool_player_party_list,
             {"timeout": -1}),
            # cast family
            (server.tool_player_cast,
             {"spell_id": True}),
            (server.tool_player_cast,
             {"spell_id": 102.9}),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": True}),
            (server.tool_player_cast,
             {"spell_id": 102, "multi_class": 256}),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 1,
              "target": True}),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 2,
              "position": "123"}),
            (server.tool_player_cast,
             {"spell_id": 102, "flags": 2,
              "position": [True, 0.0, 0.0]}),
            (server.tool_player_cast,
             {"spell_id": 102, "timeout": NAN}),
            (server.tool_player_cast_spell_like,
             {"spell_id": 5, "caster_level": 1.9}),
            (server.tool_player_cast_spell_like,
             {"spell_id": 5, "flags": 2,
              "position": [0.0, INF, 0.0]}),
            (server.tool_player_memorize,
             {"spell_id": 102, "spell_slot": True}),
            (server.tool_player_memorize,
             {"spell_id": 102, "spell_slot": 0,
              "timeout": "later"}),
            (server.tool_player_unmemorize,
             {"spell_level": 1.9, "spell_slot": 0}),
            # trade / party / follow / tell
            (server.tool_player_trade,
             {"action": "start", "object_id": 7,
              "initiator_id": True}),
            (server.tool_player_trade,
             {"action": "add", "object_id": 7,
              "x": True, "y": 1}),
            (server.tool_player_trade,
             {"action": "lock", "locked": "false"}),
            (server.tool_player_trade,
             {"action": "accept",
              "accepted": "false"}),
            (server.tool_player_trade,
             {"action": "window", "open": 0}),
            (server.tool_player_trade,
             {"action": "close", "timeout": NAN}),
            (server.tool_player_invite,
             {"object_id": True}),
            (server.tool_player_accept,
             {"object_id": 1.9}),
            (server.tool_player_party_kick,
             {"object_id": 0}),
            (server.tool_player_follow,
             {"object_id": 2 ** 32}),
            (server.tool_player_party_transfer,
             {"object_id": -1}),
            (server.tool_player_tell,
             {"player_id": True, "text": "hi"}),
            # move / drive / follow-drive / level-up
            (server.tool_player_move,
             {"x": True, "y": 2.0}),
            (server.tool_player_move,
             {"x": NAN, "y": 2.0}),
            (server.tool_player_move,
             {"x": 1.0, "y": 2.0, "timeout": INF}),
            (server.tool_player_drive,
             {"x": 1.0, "y": 2.0, "word": True}),
            (server.tool_player_drive,
             {"x": 1.0, "y": 2.0, "area_oid": 1.9}),
            (server.tool_player_follow_drive,
             {"object_id": 7, "stop_radius": NAN}),
            (server.tool_player_level_up,
             {"class_id": True, "hit_die": 6}),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "feats": "12"}),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "domains": [True, 2]}),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "skill_changes": {"1": True}}),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "spells_added": {"1": "102"}}),
            (server.tool_player_level_up,
             {"class_id": 1, "hit_die": 6,
              "timeout": NAN}),
            # DM verbs + chat read + inventory bools
            (server.tool_dm_heal, {"target": True}),
            (server.tool_dm_kill, {"target": 1.9}),
            (server.tool_dm_goto, {"target": 0}),
            (server.tool_dm_select,
             {"target": 2 ** 32}),
            (server.tool_dm_runscript,
             {"script": "rgx_x", "target": True}),
            (server.tool_dm_setvar,
             {"name": "v", "value": 1.9}),
            (server.tool_player_chat,
             {"limit": True}),
            (server.tool_player_chat,
             {"raw": "false"}),
            (server.tool_player_inventory,
             {"action": "read", "refresh": "false"}),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "position": "123"}),
            (server.tool_player_inventory,
             {"action": "use_item", "item_id": 7,
              "subproperty": True}),
            # dm_roster wait_s residual: bool was 1 s,
            # nan reached time.sleep (2026-12-16).
            (server.tool_roster, {"wait_s": True}),
            (server.tool_roster, {"wait_s": NAN}),
            (server.tool_roster, {"wait_s": INF}),
            (server.tool_roster, {"wait_s": -1}),
            (server.tool_roster, {"wait_s": "soon"}),
        ]
        for fn, args in bad:
            try:
                fn(args)
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"{fn.__name__} accepted {args!r}")
        assert stub.calls == [], stub.calls

        # Valid shapes pass exact: numeric strings,
        # spell 0, OBJECT_INVALID target, timeout=0,
        # long locomotion waits over the 60 s cap.
        server.tool_player_use(
            {"object_id": "7", "timeout": 0})
        server.tool_player_examine({"object_id": 7})
        server.tool_player_dialog({"object_id": 7})
        server.tool_player_dialog_reply(
            {"object_id": 7, "reply_index": 0,
             "entry_index": 0})
        server.tool_player_door_state(
            {"object_id": 7, "animation": 21})
        server.tool_player_cast(
            {"spell_id": 102, "flags": 1,
             "target": INVALID, "timeout": 0})
        server.tool_player_cast(
            {"spell_id": 0, "flags": 2,
             "position": [1.0, 2.0, 3.0],
             "timeout": 0})
        server.tool_player_cast_spell_like(
            {"spell_id": 5, "caster_level": 3,
             "timeout": 0})
        server.tool_player_memorize(
            {"spell_id": 102, "spell_slot": 0,
             "timeout": 0})
        server.tool_player_unmemorize(
            {"spell_level": 0, "spell_slot": 0})
        server.tool_player_rest({"timeout": 0})
        server.tool_player_party_list({"timeout": 0})
        server.tool_player_trade(
            {"action": "start", "object_id": 7,
             "initiator_id": 9})
        server.tool_player_trade(
            {"action": "lock", "locked": False})
        server.tool_player_invite({"object_id": 7})
        server.tool_player_tell(
            {"player_id": 0, "text": "hi"})
        server.tool_player_move(
            {"x": 1.0, "y": 2.0, "timeout": 0})
        server.tool_player_drive(
            {"x": 1.0, "y": 2.0, "word": 0,
             "byte2": 1, "timeout": 90})
        server.tool_player_follow_drive(
            {"object_id": 7, "timeout": 120,
             "stop_radius": 0})
        server.tool_player_level_up(
            {"class_id": 1, "hit_die": 6,
             "feats": [10], "domains": [1, 2],
             "school": 0,
             "skill_changes": {"1": -1},
             "spells_added": {"1": [102]},
             "timeout": 0})
        server.tool_dm_heal({"target": 7})
        server.tool_dm_runscript(
            {"script": "rgx_x", "target": 0})
        server.tool_dm_setvar(
            {"name": "v", "target": 0, "value": -1})
        server.tool_player_chat(
            {"limit": "5", "since_seq": 0,
             "raw": False})
        # wait_s=0 is a real no-wait, not the 2 s
        # default the old `or 2.0` made it.
        server.tool_roster({"wait_s": 0})
        names = [c[0] for c in stub.calls]
        for want in ("use_object_witnessed",
                     "examine_witnessed",
                     "dialog_witnessed",
                     "dialog_reply_witnessed",
                     "change_door_state", "cast_spell",
                     "cast_spell_like_ability",
                     "memorize_spell",
                     "unmemorize_spell", "rest",
                     "party_list",
                     "barter_start_witnessed",
                     "barter_lock_witnessed",
                     "party_invite", "tell", "move_to",
                     "drive_to", "follow_drive",
                     "level_up", "heal", "run_script",
                     "set_var_int"):
            assert want in names, (want, names)
        # timeout=0 stays 0, not the handler default.
        use_call = stub.calls[0]
        assert use_call[2]["timeout"] == 0, use_call
        # long drive wait passes the witness cap.
        drive_call = [c for c in stub.calls
                      if c[0] == "drive_to"][0]
        assert drive_call[2]["timeout"] == 90
    finally:
        server.CTX.player = orig_player
        server.CTX.session = orig_session
        server.CTX.player_world = orig_world
    print("test_noncapstone_verb_validators: ok")


if __name__ == "__main__":
    main()
