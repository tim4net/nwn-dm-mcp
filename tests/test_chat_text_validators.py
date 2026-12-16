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

Run: python3 tests/test_chat_text_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

BAD = [123, ["x"], True, {"x": 1}]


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


def expect_tool_error(fn, args):
    try:
        fn(args)
    except server.ToolError:
        return
    raise AssertionError(f"accepted {args!r}")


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
                    fn, {"text": bad, **extra})
            for empty in (None, "", "   ", 0, False):
                expect_tool_error(
                    fn, {"text": empty, **extra})
        for bad in BAD:
            expect_tool_error(
                server.tool_dm_runscript,
                {"script": bad})
            expect_tool_error(
                server.tool_dm_setvar,
                {"name": bad})
            expect_tool_error(
                server.tool_player_level_up,
                {"class_id": 0, "hit_die": 8,
                 "familiar_name": bad})
            expect_tool_error(
                server.tool_player_level_up,
                {"class_id": 0, "hit_die": 8,
                 "companion_name": bad})
        assert not dm.calls and not player.calls, \
            (dm.calls, player.calls)

        # Legal shapes send exactly as before,
        # stripped.
        server.tool_say({"text": "  hello dm "})
        server.tool_player_say({"text": "hi"})
        server.tool_player_shout({"text": "yo"})
        server.tool_player_tell(
            {"text": "psst", "player_id": 2})
        server.tool_player_party_say({"text": "party"})
        server.tool_dm_runscript(
            {"script": " rgx_a1_clrarc "})
        server.tool_dm_setvar(
            {"name": " RGX_FLAG ", "value": 0})
        server.tool_player_level_up(
            {"class_id": 0, "hit_die": 8,
             "familiar_name": "  Pip Squeak  ",
             "companion_name": "   "})
        names = [c[0] for c in dm.calls]
        assert names == ["say", "run_script",
                         "set_var_int"], dm.calls
        assert dm.calls[0][1] == ("hello dm",)
        assert dm.calls[1][1] == ("rgx_a1_clrarc", 0)
        assert dm.calls[2][1] == (0, "RGX_FLAG", 0)
        pnames = [c[0] for c in player.calls]
        assert pnames == ["say", "shout", "tell",
                          "party_say", "level_up"], \
            player.calls
        assert player.calls[2][1] == (2, "psst")
        assert player.calls[4][2][
            "familiar_name"] == "Pip Squeak"
        assert player.calls[4][2][
            "companion_name"] == ""
        print("test_chat_text_validators ok")
    finally:
        server.CTX.session, server.CTX.player = saved


if __name__ == "__main__":
    main()
