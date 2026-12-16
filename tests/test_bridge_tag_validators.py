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

Run: python3 tests/test_bridge_tag_validators.py
"""
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

BAD = [123, True, 1.5, ["x"], {"x": 1}, 0, False]


def expect_tool_error(fn, args):
    try:
        fn(args)
    except server.ToolError:
        return
    raise AssertionError(f"accepted {args!r}")


def rows(path):
    if not os.path.exists(path):
        return []
    conn = sqlite3.connect(path)
    try:
        return conn.execute(
            "SELECT action, actor_tag, target_tag "
            "FROM bridge_action_queue ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def main():
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.unlink(path)
    saved = server.CTX.bridge_db
    server.CTX.bridge_db = path
    try:
        # Non-string target_tag refuses pre-enqueue on
        # every bridge verb that takes one.
        for bad in BAD:
            expect_tool_error(
                server.tool_jump,
                {"target_tag": bad,
                 "location": "area1:1:2:3"})
            expect_tool_error(
                server.tool_give,
                {"resref": "nw_it_medkit001",
                 "target_tag": bad})
            expect_tool_error(
                server.tool_freeze,
                {"target_tag": bad})
            expect_tool_error(
                server.tool_inspect,
                {"target_tag": bad})
        # Non-string actor_tag refuses on all five,
        # dm_spawn included (its target_tag already
        # refused; its actor_tag did not).
        for bad in BAD:
            expect_tool_error(
                server.tool_jump,
                {"target_tag": "wp_entry",
                 "actor_tag": bad})
            expect_tool_error(
                server.tool_spawn,
                {"resref": "nw_goblin",
                 "actor_tag": bad})
            expect_tool_error(
                server.tool_give,
                {"resref": "nw_it_medkit001",
                 "target_tag": "Lueur",
                 "actor_tag": bad})
            expect_tool_error(
                server.tool_freeze,
                {"target_tag": "boss_01",
                 "actor_tag": bad})
            expect_tool_error(
                server.tool_inspect,
                {"target_tag": "door_01",
                 "actor_tag": bad})
        # No doomed/coerced row was minted.
        assert rows(path) == [], rows(path)

        # Required-tag omission still refuses with the
        # existing needs-target_tag shape.
        for empty in (None, ""):
            expect_tool_error(
                server.tool_give,
                {"resref": "nw_it_medkit001",
                 "target_tag": empty})
            expect_tool_error(
                server.tool_freeze,
                {"target_tag": empty})
            expect_tool_error(
                server.tool_inspect,
                {"target_tag": empty})
        expect_tool_error(server.tool_jump, {})

        # Whitespace-only target_tag is omission:
        # required-tag verbs refuse, dm_jump alone
        # refuses, and dm_jump with a location
        # validates that location again (a bad one
        # refuses instead of riding suppressed).
        for blank in (" ", "   ", "\t"):
            expect_tool_error(
                server.tool_give,
                {"resref": "nw_it_medkit001",
                 "target_tag": blank})
            expect_tool_error(
                server.tool_freeze,
                {"target_tag": blank})
            expect_tool_error(
                server.tool_inspect,
                {"target_tag": blank})
            expect_tool_error(
                server.tool_jump,
                {"target_tag": blank})
            expect_tool_error(
                server.tool_jump,
                {"target_tag": blank,
                 "location": "not-a-location"})
            expect_tool_error(
                server.tool_spawn,
                {"resref": "nw_goblin",
                 "target_tag": blank})
        assert rows(path) == [], rows(path)

        # Legal shapes queue verbatim: PC name with a
        # space, explicit actor, omitted/empty actor
        # (consumer default ""), jump by location.
        server.tool_give(
            {"resref": "nw_it_medkit001",
             "target_tag": "Zaf Rendar",
             "actor_tag": "dm_avatar"})
        server.tool_freeze({"target_tag": "boss_01"})
        server.tool_inspect(
            {"target_tag": "door_01",
             "actor_tag": ""})
        server.tool_jump(
            {"location": "area1:1:2:3",
             "actor_tag": None})
        server.tool_spawn({"resref": "nw_goblin"})
        # Whitespace target + real location jumps
        # by location; whitespace actor is the ""
        # consumer default.
        server.tool_jump(
            {"target_tag": "  ",
             "location": "area1:1:2:3",
             "actor_tag": " "})
        got = rows(path)
        assert got == [
            ("give", "dm_avatar", "Zaf Rendar"),
            ("freeze", "", "boss_01"),
            ("inspect", "", "door_01"),
            ("jump", "", None),
            ("spawn", "", None),
            ("jump", "", None),
        ], got
        print("test_bridge_tag_validators ok")
    finally:
        server.CTX.bridge_db = saved
        if os.path.exists(path):
            os.unlink(path)


if __name__ == "__main__":
    main()
