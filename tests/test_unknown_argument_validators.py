#!/usr/bin/env python3
"""Unknown argument-key validators (#107, hardened per #601 audit).

Dispatch ignored keys outside a tool schema and executed the
defaults, so a typoed actionn="read" on player_inventory sent
the default equip, actionn="close" on player_store sent the
default buy, and a dry_run flag on a no-arg verb (respawn,
disconnect) ran the verb anyway. Refuse unknown keys
pre-dispatch; schema keys and the audited player_resolve_tag
target_tag alias still pass.

Every verdict goes through the explicit check() counter below
so the result survives python3 -O (bare assert statements would
be stripped and the runner would still print OK); an AST leg
pins zero Assert nodes in this file. Refusal and result
envelopes are pinned exactly (full dict equality), the alias
surface and the whole advertised tool/property surface are
independent literals, and every leg records handler calls.

Residuals pinned, not endorsed: the dispatcher hands the
handler the caller's own arguments dict (identity leg below),
so a mutating handler rewrites caller state; a non-string
argument key via direct _handle raises TypeError out of the
unknown-key sort/echo instead of refusing cleanly; the refusal
message discloses the full allowed list; alias precedence
inside tool_player_resolve_tag cannot be witnessed through a
stub handler.

Run: python3 tests/test_unknown_argument_validators.py
     python3 -O tests/test_unknown_argument_validators.py
     (same check count)
"""
import ast
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

# ------------------------------------------------------------ verdict
CHECKS = [0]
FAILURES = []


def check(condition, label):
    CHECKS[0] += 1
    if not condition:
        FAILURES.append(label)
        print("FAIL check:", label)
    return bool(condition)


# ------------------------------------------------------------ literals
EXPECTED_NAMES = ['dm_connect', 'dm_disconnect', 'dm_status', 'dm_who', 'dm_roster', 'dm_say', 'dm_chat', 'dm_jump', 'dm_spawn', 'dm_freeze', 'dm_inspect', 'dm_area_objects', 'dm_give', 'dm_pcattack', 'dm_runscript', 'dm_setvar', 'dm_heal', 'dm_kill', 'dm_goto', 'dm_select', 'dm_perception', 'player_connect', 'player_create', 'player_disconnect', 'player_status', 'player_say', 'player_chat', 'player_shout', 'player_tell', 'player_level_up', 'player_perception', 'player_move', 'player_attack', 'player_unlock', 'player_lock', 'player_toggle_mode', 'player_use_skill', 'player_use_feat', 'player_trade', 'player_drive', 'player_drive_abort', 'player_follow_drive', 'player_use', 'player_container', 'player_examine', 'player_pickup', 'player_store', 'player_inventory', 'player_dialog', 'player_dialog_reply', 'player_rest', 'player_door_state', 'player_area_loaded_reanswer', 'player_cast', 'player_cast_spell_like', 'player_memorize', 'player_resolve_tag', 'player_invite', 'player_accept', 'player_party_list', 'player_party_leave', 'player_party_kick', 'player_party_say', 'player_quickchat', 'player_follow', 'player_unmemorize', 'player_respawn', 'player_party_transfer']

EXPECTED_PROPS = {'dm_connect': ['account', 'always_channels', 'bridge_db', 'cdkey_ini', 'character', 'events_file', 'flood_file', 'host', 'in_world_timeout', 'mention', 'mention_names', 'own_names', 'password_file', 'port', 'public_id', 'seat_name'], 'dm_disconnect': [], 'dm_status': [], 'dm_who': ['account', 'host', 'port', 'public_id'], 'dm_roster': ['wait_s'], 'dm_say': ['text'], 'dm_chat': ['limit', 'raw', 'since_seq'], 'dm_jump': ['actor_tag', 'location', 'target_tag'], 'dm_spawn': ['actor_tag', 'location', 'resref', 'target_tag'], 'dm_freeze': ['actor_tag', 'param', 'target_tag'], 'dm_inspect': ['actor_tag', 'nth', 'target_tag'], 'dm_area_objects': ['actor_tag', 'offset', 'target_tag', 'type_filter'], 'dm_give': ['actor_tag', 'resref', 'stack', 'target_tag'], 'dm_pcattack': ['actor_tag', 'nth', 'target_tag'], 'dm_runscript': ['script', 'target'], 'dm_setvar': ['name', 'target', 'value'], 'dm_heal': ['target'], 'dm_kill': ['target'], 'dm_goto': ['target'], 'dm_select': ['target'], 'dm_perception': [], 'player_connect': ['account', 'always_channels', 'bridge_tag', 'cdkey_ini', 'character', 'entry_area', 'entry_x', 'entry_y', 'events_file', 'flood_file', 'host', 'in_world_timeout', 'mention', 'mention_names', 'own_names', 'password_file', 'port', 'public_id', 'seat_name', 'world_db'], 'player_create': ['account', 'bic_file', 'cdkey_ini', 'flood_file', 'host', 'in_world_timeout', 'password_file', 'port', 'public_id'], 'player_disconnect': [], 'player_status': [], 'player_say': ['text'], 'player_chat': ['limit', 'raw', 'since_seq'], 'player_shout': ['text'], 'player_tell': ['player_id', 'text'], 'player_level_up': ['ability_gain', 'class_id', 'companion_name', 'companion_type', 'domains', 'familiar_name', 'familiar_type', 'feats', 'hit_die', 'school', 'skill_changes', 'skill_points_remaining', 'spells_added', 'spells_removed', 'timeout'], 'player_perception': [], 'player_move': ['timeout', 'x', 'y', 'z'], 'player_attack': ['object_id', 'timeout'], 'player_unlock': ['object_id', 'timeout'], 'player_lock': ['object_id', 'timeout'], 'player_toggle_mode': ['mode', 'object_id', 'timeout'], 'player_use_skill': ['object_id', 'skill', 'subskill', 'timeout', 'x', 'y', 'z'], 'player_use_feat': ['feat', 'object_id', 'subfeat', 'timeout'], 'player_trade': ['accepted', 'action', 'initiator_id', 'locked', 'object_id', 'open', 'timeout', 'x', 'y'], 'player_drive': ['area_oid', 'byte1', 'byte2', 'timeout', 'word', 'x', 'y'], 'player_drive_abort': [], 'player_follow_drive': ['area_oid', 'object_id', 'stop_radius', 'timeout'], 'player_use': ['bit_byte', 'form', 'object_id', 'timeout'], 'player_container': ['action', 'object_id', 'timeout'], 'player_examine': ['object_id', 'timeout'], 'player_pickup': ['container_id', 'item_id', 'timeout', 'x', 'y'], 'player_store': ['action', 'item_id', 'minor', 'target_id', 'timeout', 'value', 'x', 'y'], 'player_inventory': ['action', 'creature_id', 'flag', 'item_id', 'owner_id', 'panel', 'position', 'property_index', 'refresh', 'repository_id', 'slot', 'subproperty', 'swap_id', 'target_id', 'timeout', 'x', 'y', 'z'], 'player_dialog': ['object_id', 'timeout'], 'player_dialog_reply': ['entry_index', 'object_id', 'reply_index', 'timeout'], 'player_rest': ['timeout'], 'player_door_state': ['animation', 'object_id'], 'player_area_loaded_reanswer': ['timeout'], 'player_cast': ['domain_level', 'flags', 'meta_type', 'multi_class', 'position', 'spell_id', 'spell_target_type', 'target', 'timeout'], 'player_cast_spell_like': ['caster_level', 'flags', 'position', 'spell_id', 'target', 'timeout'], 'player_memorize': ['domain_level', 'meta_type', 'multi_class', 'spell_id', 'spell_slot', 'timeout'], 'player_resolve_tag': ['bridge_db', 'nth', 'tag', 'wait_s'], 'player_invite': ['object_id'], 'player_accept': ['object_id'], 'player_party_list': ['timeout'], 'player_party_leave': ['object_id'], 'player_party_kick': ['object_id'], 'player_party_say': ['text'], 'player_quickchat': ['name', 'voice_id'], 'player_follow': ['object_id'], 'player_unmemorize': ['multi_class', 'spell_level', 'spell_slot', 'timeout'], 'player_respawn': [], 'player_party_transfer': ['object_id']}

ALLOWED = {
    "player_inventory":
        "action, creature_id, flag, item_id, owner_id, panel, "
        "position, property_index, refresh, repository_id, "
        "slot, subproperty, swap_id, target_id, timeout, "
        "x, y, z",
    "player_store":
        "action, item_id, minor, target_id, timeout, value, "
        "x, y",
    "player_respawn": "-",
    "player_disconnect": "-",
    "player_resolve_tag":
        "bridge_db, nth, tag, target_tag, wait_s",
}

OK_RESULT = {"jsonrpc": "2.0", "id": 7,
             "result": {"content": [{"type": "text",
                                     "text": "ok"}],
                        "isError": False}}


def refusal(name, unknown_echo):
    return {"jsonrpc": "2.0", "id": 7,
            "error": {"code": -32602,
                      "message":
                          "invalid params: unknown "
                          "argument(s) for %s: %s "
                          "(allowed: %s)"
                          % (name, unknown_echo,
                             ALLOWED[name])}}


def call(name, arguments):
    return server._handle({
        "jsonrpc": "2.0", "id": 7,
        "method": "tools/call",
        "params": {"name": name,
                   "arguments": arguments}})


def main():
    # Zero bare asserts: the verdict cannot vanish under -O.
    with open(os.path.realpath(__file__)) as fh:
        tree = ast.parse(fh.read())
    check(not [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)],
          "zero Assert nodes in this file")

    # Literal alias and advertised-surface pins: a silently
    # added alias, dropped/renamed/added schema key, dropped
    # tool, or duplicated tool name fails here, not by
    # construction.
    check(server._ARG_ALIASES ==
          {"player_resolve_tag": {"target_tag"}},
          "_ARG_ALIASES literal pin: %r"
          % (server._ARG_ALIASES,))
    names = [t["name"] for t in server.TOOLS]
    check(names == EXPECTED_NAMES,
          "tool name list literal pin")
    check(len(names) == 68 and len(set(names)) == 68,
          "68 tools, no duplicate names")
    check(sorted(server._TOOL_MAP) == sorted(EXPECTED_NAMES)
          and len(server._TOOL_MAP) == 68,
          "_TOOL_MAP keys match literal name set")
    props = {t["name"]: sorted(
        t["inputSchema"].get("properties", {}))
        for t in server.TOOLS}
    check(props == EXPECTED_PROPS,
          "per-tool property sets literal pin")
    for name, allowed in ALLOWED.items():
        literal = sorted(EXPECTED_PROPS[name] + (
            ["target_tag"] if name == "player_resolve_tag"
            else []))
        check(", ".join(literal) ==
              (allowed if allowed != "-" else ""),
              "allowed literal matches surface for " + name)

    originals = {name: tool["handler"]
                 for name, tool in server._TOOL_MAP.items()}
    calls = []
    stubbed = ("player_inventory", "player_store",
               "player_respawn", "player_disconnect",
               "player_resolve_tag")
    for name in stubbed:
        server._TOOL_MAP[name]["handler"] = (
            lambda args, n=name:
            calls.append((n, args))
            or server._text("ok"))
    try:
        # Typoed / case-variant / empty / alias-scope keys
        # refuse with the exact envelope and never execute.
        for name, args, echo in (
                ("player_inventory",
                 {"actionn": "read", "item_id": 1},
                 "actionn"),
                ("player_store",
                 {"actionn": "close", "item_id": 1},
                 "actionn"),
                ("player_respawn", {"dry_run": True},
                 "dry_run"),
                ("player_disconnect", {"dry_run": True},
                 "dry_run"),
                ("player_inventory",
                 {"action": "read", "timout": 2},
                 "timout"),
                ("player_inventory", {"Action": "read"},
                 "Action"),
                ("player_inventory", {"ACTION": "read"},
                 "ACTION"),
                ("player_inventory", {"": "read"}, ""),
                ("player_inventory",
                 {"target_tag": "rgx_x"}, "target_tag"),
                ("player_resolve_tag",
                 {"target_tag": "rgx_x", "timout": 2},
                 "timout"),
                ("player_inventory",
                 {"zz": 1, "aa": 2}, "aa, zz"),
                ("player_inventory",
                 {"\ud800x": 1}, "\ufffdx")):
            calls.clear()
            resp = call(name, args)
            check(resp == refusal(name, echo),
                  "exact refusal %s %r: %r"
                  % (name, args, resp))
            check(calls == [],
                  "refusal never executes %s %r"
                  % (name, args))

        # Schema keys, the alias alone, and tag+target_tag
        # together execute exactly once with the exact result
        # envelope; the handler receives the caller's dict
        # itself (identity residual, pinned not endorsed).
        for name, args in (
                ("player_inventory",
                 {"action": "read", "timeout": 2}),
                ("player_store", {"action": "close"}),
                ("player_respawn", {}),
                ("player_disconnect", {}),
                ("player_resolve_tag",
                 {"target_tag": "rgx_x"}),
                ("player_resolve_tag",
                 {"tag": "rgx_x",
                  "target_tag": "rgx_y"})):
            calls.clear()
            resp = call(name, args)
            check(resp == OK_RESULT,
                  "exact result %s %r: %r"
                  % (name, args, resp))
            check(len(calls) == 1
                  and calls[0][0] == name
                  and calls[0][1] is args,
                  "exactly-once identity call %s %r: %r"
                  % (name, args, calls))

        # Omitted and None arguments keep the empty-args form.
        for params in ({"name": "player_respawn"},
                       {"name": "player_respawn",
                        "arguments": None}):
            calls.clear()
            resp = server._handle({
                "jsonrpc": "2.0", "id": 7,
                "method": "tools/call", "params": params})
            check(resp == OK_RESULT,
                  "empty-args form %r: %r" % (params, resp))
            check(calls == [("player_respawn", {})],
                  "empty-args call %r: %r" % (params, calls))

        # Non-string key residual: TypeError escapes _handle
        # from the unknown-key sort/echo; nothing executes.
        calls.clear()
        try:
            call("player_inventory", {1: "read"})
            check(False, "non-string key raised nothing")
        except TypeError:
            check(True, "non-string key raises TypeError")
        check(calls == [], "non-string key never executes")

        # Every advertised schema key is allowed for its own
        # tool (no self-refusal), witnessed by a recording
        # stub, exact result, exactly one call per tool. The
        # key sets come from the literal surface above, not
        # from the schema under test.
        for name in EXPECTED_NAMES:
            seen = []
            orig = server._TOOL_MAP[name]["handler"]
            server._TOOL_MAP[name]["handler"] = (
                lambda args, s=seen:
                s.append(args) or server._text("ok"))
            try:
                args = {k: None
                        for k in EXPECTED_PROPS[name]}
                resp = call(name, args)
            finally:
                server._TOOL_MAP[name]["handler"] = orig
            check(resp == OK_RESULT,
                  "every-key exact result %s: %r"
                  % (name, resp))
            check(len(seen) == 1 and seen[0] is args,
                  "every-key exactly-once %s" % name)
    finally:
        for name in stubbed:
            server._TOOL_MAP[name]["handler"] = \
                originals[name]

    # Every handler is the original again after the run.
    check(all(server._TOOL_MAP[name]["handler"] is handler
              for name, handler in originals.items()),
          "all handlers restored to originals")

    if FAILURES:
        print("unknown argument validators FAILED: "
              "%d of %d checks" % (len(FAILURES), CHECKS[0]))
        return 1
    print("unknown argument validators OK (%d checks)"
          % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
