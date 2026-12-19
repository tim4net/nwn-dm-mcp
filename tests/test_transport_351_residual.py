#!/usr/bin/env python3
"""MCP transport residual validators (#351): notification
semantics, initialize negotiation, duplicate auth,
serialization guard, startup spelling.

Run: python3 tests/test_transport_351_residual.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402


def test_notification_never_dispatches():
    calls = []
    orig = server._TOOL_MAP["player_respawn"]["handler"]
    server._TOOL_MAP["player_respawn"]["handler"] = \
        lambda a: calls.append(a) or {}
    try:
        for msg in (
                {"jsonrpc": "2.0", "method": "tools/call",
                 "params": {"name": "player_respawn",
                            "arguments": {}}},
                {"jsonrpc": "2.0", "method": "ping"},
                {"jsonrpc": "2.0", "method": "initialize",
                 "params": {}},
                {"jsonrpc": "2.0", "method": "bogus"},
                {"jsonrpc": "2.0",
                 "method": "notifications/unknown"}):
            assert server._handle(msg) is None, msg
        assert calls == [], calls
        # Explicit null id is a request: normal replies.
        resp = server._handle(
            {"jsonrpc": "2.0", "id": None, "method": "bogus"})
        assert resp["error"]["code"] == -32601, resp
        resp = server._handle(
            {"jsonrpc": "2.0", "id": None, "method": "ping"})
        assert resp["result"] == {}, resp
        # Notification name WITH an id: method not found.
        resp = server._handle(
            {"jsonrpc": "2.0", "id": 7,
             "method": "notifications/initialized"})
        assert resp["error"]["code"] == -32601, resp
    finally:
        server._TOOL_MAP["player_respawn"]["handler"] = orig
    print("notification semantics: PASS")


def test_initialize_negotiates():
    for bad in ("2099-01-01", "x" * 100000, "2025-03-26\n",
                "", None, 42, "2025-03-26" + chr(0xD800)):
        resp = server._handle(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": bad}})
        assert resp["result"]["protocolVersion"] == \
            server.PROTOCOL_VERSION, bad
    for good in ("2024-11-05", "2025-03-26", "2025-06-18"):
        resp = server._handle(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": good}})
        assert resp["result"]["protocolVersion"] == good, good
    print("initialize negotiation: PASS")


def test_text_pins_str():
    out = server._text(12345)
    assert out["content"][0]["text"] == "12345", out
    out = server._text(object())
    assert isinstance(out["content"][0]["text"], str), out
    print("_text str pin: PASS")


def test_startup_spelling():
    for env in ("8_765", "+8765", " 8765", "8765 ",
                "٨٧٦٥", "123456"):
        os.environ["NWN_MCP_PORT"] = env
        try:
            server.main(["--http"])
            raise AssertionError(env)
        except SystemExit as e:
            assert e.code == 2, (env, e.code)
    os.environ.pop("NWN_MCP_PORT", None)
    for bind in ("", " ", " 127.0.0.1"):
        try:
            server.main(["--http", "--bind", bind])
            raise AssertionError(repr(bind))
        except SystemExit as e:
            assert e.code == 2, (bind, e.code)
    # Whitespace-only token refuses like empty.
    os.environ["NWN_MCP_TOKEN"] = "   "
    try:
        assert server.run_http("127.0.0.1", 0) == 2
    finally:
        os.environ.pop("NWN_MCP_TOKEN", None)
    print("startup spelling: PASS")


if __name__ == "__main__":
    test_notification_never_dispatches()
    test_initialize_negotiates()
    test_text_pins_str()
    test_startup_spelling()
    print("ALL PASS")
