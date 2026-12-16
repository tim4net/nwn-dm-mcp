#!/usr/bin/env python3
"""Unknown argument-key validators (#107): dispatch
ignored keys outside a tool schema and executed the
defaults, so a typoed actionn="read" on
player_inventory sent the default equip,
actionn="close" on player_store sent the default
buy, and a dry_run flag on a no-arg verb (respawn,
disconnect) ran the verb anyway. Refuse unknown
keys pre-dispatch; schema keys and the audited
player_resolve_tag target_tag alias still pass.

Run: python3 tests/test_unknown_argument_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402


def call(name, arguments):
    return server._handle({
        "jsonrpc": "2.0", "id": 7,
        "method": "tools/call",
        "params": {"name": name,
                   "arguments": arguments}})


def main():
    calls = []
    saved = {}
    for name in ("player_inventory", "player_store",
                 "player_respawn", "player_resolve_tag"):
        saved[name] = server._TOOL_MAP[name]["handler"]
        server._TOOL_MAP[name]["handler"] = (
            lambda args, n=name:
            calls.append((n, args))
            or server._text("ok"))
    try:
        # Typoed keys refuse and never execute.
        for name, args in (
                ("player_inventory",
                 {"actionn": "read", "item_id": 1}),
                ("player_store",
                 {"actionn": "close", "item_id": 1}),
                ("player_respawn", {"dry_run": True}),
                ("player_inventory",
                 {"action": "read", "timout": 2})):
            calls.clear()
            resp = call(name, args)
            assert resp["error"]["code"] == -32602, resp
            assert "unknown argument" in \
                resp["error"]["message"], resp
            assert calls == [], (name, args, calls)
        # Schema keys still execute unchanged.
        for name, args in (
                ("player_inventory",
                 {"action": "read", "timeout": 2}),
                ("player_store", {"action": "close"}),
                ("player_respawn", {})):
            calls.clear()
            resp = call(name, args)
            assert "result" in resp, resp
            assert calls == [(name, args)], calls
        # The audited alias still passes.
        calls.clear()
        resp = call("player_resolve_tag",
                    {"target_tag": "rgx_x"})
        assert "result" in resp, resp
        assert calls == [("player_resolve_tag",
                          {"target_tag": "rgx_x"})], calls
        # Every advertised schema key is allowed for
        # its own tool (no self-refusal).
        for tool in server.TOOLS:
            name = tool["name"]
            props = tool["inputSchema"].get(
                "properties", {})
            orig = server._TOOL_MAP[name]["handler"]
            server._TOOL_MAP[name]["handler"] = \
                lambda args: server._text("ok")
            try:
                resp = call(name, {k: None for k in props})
            finally:
                server._TOOL_MAP[name]["handler"] = orig
            assert "result" in resp, (name, resp)
    finally:
        for name, handler in saved.items():
            server._TOOL_MAP[name]["handler"] = handler
    print("unknown argument validators OK")


if __name__ == "__main__":
    main()
