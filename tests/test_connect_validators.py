#!/usr/bin/env python3
"""Connect-family validators (#107 residual carried
from PR #164): dm_connect / player_connect /
player_create / dm_who port + in_world_timeout and
the string fields, plus player entry coords and
seat-event names, must refuse coerced args
pre-send, the class #161-#165 closed on the verb
surface. Bare int()/float() turned port=True into
port 1, truncated 5122.9, silently defaulted an
explicit port/timeout 0, let nan/inf park the
login wait, seeded entry (True, nan), and let
non-string host/account/paths crash bare in
expanduser/open/socket outside the tool wrap.

Run: python3 tests/test_connect_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

NAN = float("nan")
INF = float("inf")
ENV_KEYS = [k for k in list(os.environ)
            if k.startswith("NWN_")]


def main():
    saved = {k: os.environ.pop(k) for k in ENV_KEYS}
    try:
        base = {"host": "127.0.0.1", "public_id": "PUB"}
        bad = []
        for fn in (server.tool_connect,
                   server.tool_player_connect):
            for extra in ({"port": True},
                          {"port": 5122.9},
                          {"port": 0},
                          {"port": -1},
                          {"port": 70000},
                          {"port": []},
                          {"port": "soon"},
                          {"in_world_timeout": True},
                          {"in_world_timeout": 0},
                          {"in_world_timeout": -5},
                          {"in_world_timeout": NAN},
                          {"in_world_timeout": INF},
                          {"in_world_timeout": []},
                          {"host": 123},
                          {"host": []},
                          {"account": True},
                          {"public_id": 42},
                          {"character": []}):
                bad.append((fn, {**base, **extra}))
        # dm_who shares the port coercion.
        bad.append((server.tool_who, {"port": True}))
        bad.append((server.tool_who, {"port": 5122.9}))
        bad.append((server.tool_who, {"host": []}))
        # player_create bic_file / port / timeout.
        bad.append((server.tool_player_create,
                    {"bic_file": 123}))
        bad.append((server.tool_player_create,
                    {"bic_file": []}))
        for fn, args in bad:
            try:
                fn(args)
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"{fn.__name__} accepted {args!r}")

        # Entry coords + world strings (direct: the
        # config resolves after login in the tool).
        for extra in ({"entry_x": True},
                      {"entry_x": NAN},
                      {"entry_y": INF},
                      {"entry_y": []},
                      {"bridge_tag": 7},
                      {"entry_area": []},
                      {"world_db": 123}):
            args = {"world_db": "/tmp/x.db", **extra}
            try:
                server._player_world_config(
                    args, "acct", "Char")
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"world config accepted {args!r}")
        assert server._player_world_config(
            {}, "acct", "Char") is None
        cfg = server._player_world_config(
            {"world_db": "/tmp/x.db", "entry_x": 0,
             "entry_y": "12.5"}, "acct", "Char")
        assert cfg["entry_x"] == 0.0, cfg
        assert cfg["entry_y"] == 12.5, cfg

        # Seat-event names: a list crashed bare on
        # .split; non-string seat/file likewise.
        class Sess:
            def configure_events(self, *a):
                pass
        for args in ({"events_file": 123},
                     {"events_file": "/tmp/e.jsonl",
                      "own_names": ["A"]},
                     {"events_file": "/tmp/e.jsonl",
                      "mention_names": 7},
                     {"events_file": "/tmp/e.jsonl",
                      "seat_name": []}):
            try:
                server._configure_seat_events(
                    Sess(), "NWN_DM", args, "dm", dm=True)
            except server.ToolError:
                pass
            else:
                raise AssertionError(
                    f"seat events accepted {args!r}")

        # Valid shapes stay legal: numeric strings
        # (env config), env/default fallbacks,
        # empty-string fallback, port bounds.
        assert server._connect_port(
            {"port": "5121"}, "t") == 5121
        assert server._connect_port({}, "t") == 5122
        assert server._connect_port(
            {"port": ""}, "t", "5123") == 5123
        assert server._connect_port(
            {"port": 65535}, "t") == 65535
        assert server._connect_timeout(
            {"in_world_timeout": "30"}, "t",
            "NWN_IN_WORLD_TIMEOUT", 25.0) == 30.0
        assert server._connect_timeout(
            {}, "t", "NWN_IN_WORLD_TIMEOUT",
            25.0) == 25.0
        assert server._str_arg(
            {"host": ""}, "host", "t") is None
        assert server._str_arg(
            {"host": "h"}, "host", "t") == "h"
    finally:
        os.environ.update(saved)
    print("test_connect_validators: ok")


if __name__ == "__main__":
    main()
