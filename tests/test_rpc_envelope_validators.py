#!/usr/bin/env python3
"""JSON-RPC envelope validators (#107): dispatch
assumed dict shapes the wire does not guarantee.
A valid-JSON non-object message crashed _handle
and both transports' recovery handlers (killing
stdio), params="x" crashed likewise, an
unhashable tool name crashed the map lookup, and
falsy non-dict arguments ([], False, 0, "")
coerced via `or {}` and EXECUTED the tool with
no args (respawn/disconnect/defaulting verbs).

Run: python3 tests/test_rpc_envelope_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402


def call(name, arguments="omit", params="omit"):
    if params == "omit":
        params = {"name": name}
        if arguments != "omit":
            params["arguments"] = arguments
    return server._handle({"jsonrpc": "2.0", "id": 7,
                           "method": "tools/call",
                           "params": params})


def main():
    calls = []
    orig = server.CTX.player
    orig_tool = server._TOOL_MAP["player_respawn"]["handler"]
    server._TOOL_MAP["player_respawn"]["handler"] = \
        lambda args: calls.append(args) or \
        server._text("respawned")
    try:
        # Non-object messages refuse, never crash.
        for bad in ([], "x", 42, None, True):
            resp = server._handle(bad)
            assert resp["id"] is None, (bad, resp)
            assert resp["error"]["code"] == -32600, resp
        # Non-dict params refuse with the call id kept.
        for bad in ("x", [], 0, False):
            resp = call("player_respawn", params=bad)
            assert resp["id"] == 7, resp
            assert resp["error"]["code"] == -32602, resp
        # Non-string / unhashable tool names refuse.
        for bad in ([], {}, 0, None, True):
            resp = call(bad)
            assert resp["error"]["code"] == -32602, resp
        # Non-dict arguments refuse and never execute,
        # falsy ones included (the `or {}` trap).
        for bad in ([], False, 0, "", "x", 1, ["a"]):
            calls.clear()
            resp = call("player_respawn", arguments=bad)
            assert resp["error"]["code"] == -32602, resp
            assert calls == [], (bad, calls)
        # Omitted / None / {} arguments still execute.
        for ok in ("omit", None, {}):
            calls.clear()
            resp = call("player_respawn", arguments=ok)
            assert "result" in resp, resp
            assert calls == [{}], (ok, calls)
        # Well-formed envelope paths unchanged.
        resp = server._handle({"id": 1, "method": "ping"})
        assert resp == {"jsonrpc": "2.0", "id": 1,
                        "result": {}}, resp
        resp = server._handle(
            {"id": 2, "method": "initialize",
             "params": {"protocolVersion": ["x"]}})
        assert resp["result"]["protocolVersion"] == \
            server.PROTOCOL_VERSION, resp
        resp = call("no_such_tool", arguments={})
        assert resp["error"]["code"] == -32602, resp
    finally:
        server._TOOL_MAP["player_respawn"]["handler"] = \
            orig_tool
        server.CTX.player = orig
    print("rpc envelope validators OK")


if __name__ == "__main__":
    main()
