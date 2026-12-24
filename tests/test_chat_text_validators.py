#!/usr/bin/env python3
"""Chat/text string validators: the sibling of the
connect-family _str_arg wart closed in PR #166 and
the bridge_db wart in PR #167. The chat send verbs
(dm_say, player_say/shout/tell/party_say) plus
dm_runscript script, dm_setvar name, and the
level-up familiar/companion names read their
string arg as (args.get(k) or "").strip() or
args.get(k) or "" - a truthy non-string (123,
["x"], True) crashed bare AttributeError outside
the tool wrap, or flowed into the level-up
builder. All now refuse ToolError pre-send via
_str_arg; missing/empty/whitespace keep the
existing non-empty refusal, and real text is
stripped and sent exactly as before. The
familiar/companion names strip at the ends too
(a whitespace-only name is the "" omission);
internal spaces stay.

Every verdict goes through the counted check()
helper, which raises AssertionError explicitly,
so no pin is a bare assert that python3 -O
strips: the legal-shape verdicts, the exact
call tuples/kwargs, the return-text prefixes,
and the per-leg no-dispatch witness all still
evaluate under -O, and the printed check count
is identical plain and -O (issue #604 class 1,
plus the exact-call slice of class 4).

Run: python3 tests/test_chat_text_validators.py
     python3 -O tests/test_chat_text_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

BAD = [123, ["x"], True, {"x": 1}]

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


class Stub:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*a, **kw):
            self.calls.append((name, a, kw))
            if name == "level_up":
                return {"outcome": "stub",
                        "elapsed_s": 0.0,
                        "begin_reply": None,
                        "events": []}
        return record


def expect_tool_error(fn, args, dm, player):
    before = (len(dm.calls), len(player.calls))
    try:
        fn(args)
    except server.ToolError:
        check((len(dm.calls), len(player.calls))
              == before,
              f"dispatched before refusing {args!r}: "
              f"{dm.calls!r} {player.calls!r}")
        return
    raise AssertionError(f"accepted {args!r}")


def check_return(res, prefix):
    check(res["isError"] is False, res)
    check(res["content"][0]["text"].startswith(prefix),
          res)


def main():
    saved = (server.CTX.session, server.CTX.player)
    dm, player = Stub(), Stub()
    server.CTX.session, server.CTX.player = dm, player
    try:
        text_tools = [
            (server.tool_say, {}),
            (server.tool_player_say, {}),
            (server.tool_player_shout, {}),
            (server.tool_player_tell,
             {"player_id": 0}),
            (server.tool_player_party_say, {}),
        ]
        for fn, extra in text_tools:
            for bad in BAD:
                expect_tool_error(
                    fn, {"text": bad, **extra},
                    dm, player)
            for empty in (None, "", "   ", 0, False):
                expect_tool_error(
                    fn, {"text": empty, **extra},
                    dm, player)
        for bad in BAD:
            expect_tool_error(
                server.tool_dm_runscript,
                {"script": bad}, dm, player)
            expect_tool_error(
                server.tool_dm_setvar,
                {"name": bad}, dm, player)
            expect_tool_error(
                server.tool_player_level_up,
                {"class_id": 0, "hit_die": 8,
                 "familiar_name": bad}, dm, player)
            expect_tool_error(
                server.tool_player_level_up,
                {"class_id": 0, "hit_die": 8,
                 "companion_name": bad}, dm, player)
        check(not dm.calls and not player.calls,
              (dm.calls, player.calls))

        # Legal shapes send exactly as before,
        # stripped, and report success.
        check_return(
            server.tool_say({"text": "  hello dm "}),
            "DM chat queued on the session")
        check_return(
            server.tool_player_say({"text": "hi"}),
            "Player chat queued on the session")
        check_return(
            server.tool_player_shout({"text": "yo"}),
            "Player shout queued on the session")
        check_return(
            server.tool_player_tell(
                {"text": "psst", "player_id": 2}),
            "Player tell queued on the session")
        check_return(
            server.tool_player_party_say(
                {"text": "party"}),
            "Party chat queued on the player session")
        check_return(
            server.tool_dm_runscript(
                {"script": " rgx_a1_clrarc "}),
            "Cheat_RunScript (15, 0x08) queued on the "
            "DM session for script 'rgx_a1_clrarc'")
        check_return(
            server.tool_dm_setvar(
                {"name": " RGX_FLAG ", "value": 0}),
            "DM SetVar INT (31, 0x86) queued on the "
            "DM session: 'RGX_FLAG' = 0")
        check_return(
            server.tool_player_level_up(
                {"class_id": 0, "hit_die": 8,
                 "familiar_name": "  Pip Squeak  ",
                 "companion_name": "   "}),
            "Level-up verdict: stub (0.0 s).")
        check(dm.calls == [
            ("say", ("hello dm",), {}),
            ("run_script", ("rgx_a1_clrarc", 0), {}),
            ("set_var_int", (0, "RGX_FLAG", 0), {}),
        ], dm.calls)
        check(player.calls == [
            ("say", ("hi",), {}),
            ("shout", ("yo",), {}),
            ("tell", (2, "psst"), {}),
            ("party_say", ("party",), {}),
            ("level_up", (0, 8), {
                "skill_changes": None,
                "skill_points_remaining": 0,
                "feats": [],
                "spells_added": None,
                "spells_removed": None,
                "ability_gain": None,
                "familiar_type": 0,
                "familiar_name": "Pip Squeak",
                "companion_type": 0,
                "companion_name": "",
                "domains": None,
                "school": None,
                "timeout": 20.0,
            }),
        ], player.calls)
        print("test_chat_text_validators ok "
              f"({CHECKS[0]} checks)")
    finally:
        server.CTX.session, server.CTX.player = saved


if __name__ == "__main__":
    main()
