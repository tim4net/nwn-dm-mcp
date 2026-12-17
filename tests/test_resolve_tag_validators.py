#!/usr/bin/env python3
"""player_resolve_tag validators: the wait_s /
bridge_db sibling of the dm_roster wait_s wart
closed in PR #165 and the connect family in
PR #166. Bare float() made wait_s=True a 1 s poll
and wait_s=nan a 0 s no-wait via the clamp - both
read back as a flat still-pending false negative,
indistinguishable from a consumer heartbeat that
has not landed. A non-string bridge_db crashed
bare TypeError in os.path.expanduser outside the
tool wrap. Both now refuse pre-enqueue; wait_s=0
(real no-wait), numeric strings, and the 120 s
clamp for large finite waits stay legal. A falsy
non-string bridge_db ([], 0, False) also refuses
(it once slipped the or-chain and silently fell
through to the next DB source while ["x"]
refused), None/"" keeps the omission chain, and
a whitespace-only tag refuses like a missing
one. The tag itself now goes through _tag_arg
(#90): a whitespace-only tag is an omission, so
a real target_tag alias gets its turn instead
of being shadowed by the truthy " " (Glimmer
read pass, Dec 16), and a non-string tag
refuses pre-enqueue rather than falling through
to the alias. A real tag still wins verbatim.

Run: python3 tests/test_resolve_tag_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

NAN = float("nan")
INF = float("inf")


def main():
    saved = {k: os.environ.pop(k)
             for k in list(os.environ)
             if k in ("NWN_BRIDGE_DB",
                      "NWN_PLAYER_WORLD_DB")}
    saved_ctx = (server.CTX.bridge_db,
                 server.CTX.player_world)
    server.CTX.bridge_db = None
    server.CTX.player_world = None
    try:
        bad = [{"wait_s": True},
               {"wait_s": NAN},
               {"wait_s": INF},
               {"wait_s": -1},
               {"wait_s": []},
               {"wait_s": "soon"},
               {"bridge_db": 123},
               {"bridge_db": ["x"]},
               {"bridge_db": True},
               {"bridge_db": []},
               {"bridge_db": 0},
               {"bridge_db": False},
               {"bridge_db": {}},
               {"tag": "   "}]
        for extra in bad:
            args = {"tag": "RGX_NOPE", **extra}
            try:
                server.tool_player_resolve_tag(args)
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"accepted {args!r}")

        # Tag/alias shapes that refuse standalone:
        # whitespace on both spellings is still a
        # missing tag, and a non-string tag refuses
        # instead of falling through to the alias.
        for args in ({"tag": " ",
                      "target_tag": "  "},
                     {"tag": 123,
                      "target_tag": "RGX_ALIAS"},
                     {"tag": False,
                      "target_tag": "RGX_ALIAS"},
                     {"tag": [],
                      "target_tag": "RGX_ALIAS"},
                     {"tag": " ",
                      "target_tag": 123},
                     {"target_tag": 123}):
            try:
                server.tool_player_resolve_tag(args)
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"accepted {args!r}")

        # Omission forms of tag fall back to a real
        # target_tag alias; a real tag wins over
        # the alias and rides verbatim.
        for args, want in (
                ({"tag": " ",
                  "target_tag": "RGX_ALIAS"},
                 "RGX_ALIAS"),
                ({"tag": "",
                  "target_tag": "RGX_ALIAS"},
                 "RGX_ALIAS"),
                ({"tag": None,
                  "target_tag": "RGX_ALIAS"},
                 "RGX_ALIAS"),
                ({"target_tag": "RGX_ALIAS"},
                 "RGX_ALIAS"),
                ({"tag": "RGX_PRIMARY",
                  "target_tag": "RGX_ALIAS"},
                 "RGX_PRIMARY"),
                ({"tag": " RGX_PAD "}, " RGX_PAD ")):
            out = server.tool_player_resolve_tag(args)
            text = out["content"][0]["text"]
            assert f"tag '{want}'" in text, \
                (args, text)
            assert "No bridge DB configured" in text, \
                (args, text)

        # Legal shapes: no bridge DB configured, so
        # the static-only path answers and says so.
        for extra in ({}, {"wait_s": 0},
                      {"wait_s": "0"},
                      {"wait_s": 999},
                      {"bridge_db": ""},
                      {"bridge_db": None}):
            out = server.tool_player_resolve_tag(
                {"tag": "RGX_NOPE", **extra})
            text = out["content"][0]["text"]
            assert "No bridge DB configured" in text, \
                (extra, text)
        print("test_resolve_tag_validators ok")
    finally:
        os.environ.update(saved)
        (server.CTX.bridge_db,
         server.CTX.player_world) = saved_ctx


if __name__ == "__main__":
    main()
