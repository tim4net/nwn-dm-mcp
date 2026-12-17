#!/usr/bin/env python3
"""Lone-surrogate string validators: JSON can carry an
unpaired surrogate escape that json.loads turns into a
str no UTF-8 encoder accepts. It passed every isinstance
check, then dm_say/player_say queued it and reported
success - and the hold-loop encode raised
UnicodeEncodeError, whose outer handler disconnected
the seat. Bridge tags/resrefs/locations hit the same
wall as a bare UnicodeEncodeError from the sqlite
insert (not sqlite3.Error, so it escaped the
BridgeError wrap), and shout/tell/party builders
raised it bare in the tool thread.

All string validators (_str_arg, _tag_arg, resref,
location, spawn target_tag) now refuse ToolError
pre-queue; session chat methods refuse SessionError
pre-queue; BridgeQueue wraps the encode failure as
BridgeError. Valid Unicode - astral planes included
(a JSON surrogate pair decodes to one codepoint) -
sends exactly as before.

Run: python3 tests/test_surrogate_string_validators.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.bridge import BridgeError, BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import DMSession, SessionError  # noqa: E402

HI = chr(0xD800)
LO = chr(0xDFFF)
BAD = [HI, "a" + HI + "b", LO + "x", "x" + chr(0xDC00)]
# A paired escape in JSON is one astral codepoint: legal.
ASTRAL = json.loads('"\\ud83d\\udd25"')
LEGAL = "hello " + ASTRAL + " caf\u00e9"


class Stub:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*a, **kw):
            self.calls.append((name, a, kw))
        return record


def expect_tool_error(fn, args):
    try:
        fn(args)
    except server.ToolError:
        return
    raise AssertionError(f"accepted {args!r}")


def main():
    assert len(ASTRAL) == 1 and ord(ASTRAL) > 0xFFFF
    saved = (server.CTX.session, server.CTX.player,
             server.CTX.bridge_db)
    dm, player = Stub(), Stub()
    server.CTX.session, server.CTX.player = dm, player
    server.CTX.bridge_db = None
    try:
        text_tools = [
            (server.tool_say, {}),
            (server.tool_player_say, {}),
            (server.tool_player_shout, {}),
            (server.tool_player_tell, {"player_id": 0}),
            (server.tool_player_party_say, {}),
        ]
        for fn, extra in text_tools:
            for bad in BAD:
                expect_tool_error(fn, {"text": bad, **extra})
        for bad in BAD:
            expect_tool_error(
                server.tool_dm_runscript, {"script": bad})
            expect_tool_error(
                server.tool_dm_setvar, {"name": bad})
            # Bridge fields refuse before any DB touch.
            expect_tool_error(
                server.tool_give,
                {"resref": "nw_it_mpotion001",
                 "target_tag": bad})
            expect_tool_error(
                server.tool_spawn, {"resref": bad})
            expect_tool_error(
                server.tool_spawn,
                {"resref": "nw_goblin", "target_tag": bad})
            expect_tool_error(
                server.tool_jump,
                {"location": bad + ":1:2:3"})
            expect_tool_error(
                server.tool_player_resolve_tag,
                {"tag": bad})
        assert not dm.calls and not player.calls, \
            (dm.calls, player.calls)

        # Legal Unicode sends exactly as before.
        server.tool_say({"text": " " + LEGAL + " "})
        server.tool_player_say({"text": LEGAL})
        assert dm.calls[0][1] == (LEGAL,), dm.calls
        assert player.calls[0][1] == (LEGAL,), player.calls
    finally:
        (server.CTX.session, server.CTX.player,
         server.CTX.bridge_db) = saved

    # Session layer: refuse pre-queue, seat untouched.
    sess = DMSession()
    sess.state = "in-world"
    for bad in BAD:
        try:
            sess.say(bad)
        except SessionError:
            pass
        else:
            raise AssertionError(f"say accepted {bad!r}")
    assert sess._chat_queue.empty()
    sess.say(LEGAL)
    assert sess._chat_queue.get_nowait() == LEGAL

    # Bridge layer: encode failure is BridgeError,
    # no row lands; a legal row still enqueues.
    with tempfile.TemporaryDirectory() as td:
        q = BridgeQueue(os.path.join(td, "bridge.db"))
        try:
            try:
                q.enqueue("inspect", target_tag="a" + HI)
            except BridgeError:
                pass
            else:
                raise AssertionError("enqueue accepted surrogate")
            row_id = q.enqueue("inspect", target_tag=LEGAL)
            assert q.row(row_id)["target_tag"] == LEGAL
            assert q.row(row_id - 1) is None or \
                q.row(row_id - 1)["target_tag"] != "a" + HI
        finally:
            q.close()
    print("test_surrogate_string_validators ok")


if __name__ == "__main__":
    main()
