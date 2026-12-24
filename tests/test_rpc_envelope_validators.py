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

Every verdict goes through the counted check()
helper, which raises AssertionError explicitly,
so no pin is a bare assert that python3 -O
strips, and the printed check count is identical
plain and -O (issue #598 class 1). Refusals pin
the FULL response dict -- jsonrpc member, id,
error code and message, no result member --
(class 2), every refusal leg proves non-execution
with a cleared call log (class 3), the branch
matrix covers notifications, invalid ids,
params omitted/None, unknown arguments, handler
ToolError vs generic exception, tools/list shape
and unknown/non-string methods (class 4), the
initialize result pins the shipped literal
versions (class 5), success legs pin the full
result and a non-empty-arguments execution
(class 6), and an object() sentinel plus id and
jsonrpc-member legs close class 7. Transport-level
survival (stdio/HTTP) is NOT exercised here; only
server._handle is called directly.

Run: python3 tests/test_rpc_envelope_validators.py
     python3 -O tests/test_rpc_envelope_validators.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))), "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]
OMIT = object()


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


def err(msg_id, code, message):
    return {"jsonrpc": "2.0", "id": msg_id,
            "error": {"code": code, "message": message}}


def ok(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def text_result(msg_id, text, is_error=False):
    return ok(msg_id, {"content": [{"type": "text",
                                    "text": text}],
                       "isError": is_error})


def call(name, arguments=OMIT, params=OMIT, msg_id=7):
    if params is OMIT:
        params = {"name": name}
        if arguments is not OMIT:
            params["arguments"] = arguments
    return server._handle({"jsonrpc": "2.0", "id": msg_id,
                           "method": "tools/call",
                           "params": params})


def main():
    calls = []
    orig_tool = server._TOOL_MAP["player_respawn"]["handler"]
    orig_party = \
        server._TOOL_MAP["player_party_transfer"]["handler"]
    server._TOOL_MAP["player_respawn"]["handler"] = \
        lambda args: calls.append(args) or \
        server._text("respawned")
    server._TOOL_MAP["player_party_transfer"]["handler"] = \
        lambda args: calls.append(args) or \
        server._text("transferred")
    try:
        # Non-object messages refuse, never crash,
        # never dispatch; full response pinned.
        for bad in ([], "x", 42, None, True):
            calls.clear()
            resp = server._handle(bad)
            check(resp == err(
                None, -32600,
                "invalid request: message must be "
                "an object"), (bad, resp))
            check(calls == [], (bad, calls))
        # Non-dict params refuse with the call id
        # kept; the string "omit" is exercisable now
        # that the sentinel is an object().
        for bad in ("x", [], 0, False, "omit"):
            calls.clear()
            resp = call("player_respawn", params=bad)
            check(resp == err(
                7, -32602,
                "invalid params: params must be "
                "an object"), (bad, resp))
            check(calls == [], (bad, calls))
        # Non-string / unhashable tool names refuse.
        for bad in ([], {}, 0, None, True):
            calls.clear()
            resp = call(bad)
            check(resp == err(
                7, -32602,
                "invalid params: tool name must be "
                "a string"), (bad, resp))
            check(calls == [], (bad, calls))
        # Unknown tool refuses, id pinned.
        calls.clear()
        resp = call("no_such_tool", arguments={})
        check(resp == err(7, -32602,
                          "unknown tool: no_such_tool"),
              resp)
        check(calls == [], calls)
        # Non-dict arguments refuse and never execute,
        # falsy ones and "omit" included.
        for bad in ([], False, 0, "", "x", 1, ["a"],
                    "omit"):
            calls.clear()
            resp = call("player_respawn", arguments=bad)
            check(resp == err(
                7, -32602,
                "invalid params: arguments must be "
                "an object"), (bad, resp))
            check(calls == [], (bad, calls))
        # Unknown argument keys refuse pre-dispatch.
        calls.clear()
        resp = call("player_respawn",
                    arguments={"bogus": 1})
        check(resp == err(
            7, -32602,
            "invalid params: unknown argument(s) for "
            "player_respawn: bogus (allowed: -)"), resp)
        check(calls == [], calls)
        # Omitted / None / {} arguments still execute,
        # full success result pinned.
        for ok_args in (OMIT, None, {}):
            calls.clear()
            resp = call("player_respawn",
                        arguments=ok_args)
            check(resp == text_result(7, "respawned"),
                  (ok_args, resp))
            check(calls == [{}], (ok_args, calls))
        # Non-empty arguments execute with exact args;
        # the handler receives the caller's dict object
        # itself (no copy is made -- pinned contract).
        args = {"object_id": 5}
        calls.clear()
        resp = server._handle(
            {"jsonrpc": "2.0", "id": 9,
             "method": "tools/call",
             "params": {"name": "player_party_transfer",
                        "arguments": args}})
        check(resp == text_result(9, "transferred"), resp)
        check(calls == [{"object_id": 5}], calls)
        check(calls[0] is args, calls)
        # Handler ToolError vs generic exception: both
        # become isError text results, never a crash.
        def raise_tool(_args):
            raise server.ToolError("nope")
        def raise_generic(_args):
            raise ValueError("boom")
        for raiser, text in (
                (raise_tool, "nope"),
                (raise_generic,
                 "internal error: ValueError: boom")):
            server._TOOL_MAP["player_respawn"]["handler"] \
                = raiser
            resp = call("player_respawn", arguments={})
            check(resp == text_result(7, text,
                                      is_error=True),
                  resp)
        server._TOOL_MAP["player_respawn"]["handler"] = \
            lambda a: calls.append(a) or \
            server._text("respawned")
        # Notifications: no id member means no response
        # and NO dispatch, even for tools/call.
        for msg in ({"method": "ping"},
                    {"method": "tools/call",
                     "params": {"name": "player_respawn",
                                "arguments": {}}},
                    {"method": "notifications/initialized"}):
            calls.clear()
            check(server._handle(msg) is None, msg)
            check(calls == [], (msg, calls))
        # A notification name stapled to an id is not a
        # request method.
        for method in ("notifications/initialized",
                       "initialized",
                       "notifications/cancelled"):
            calls.clear()
            resp = server._handle({"id": 7,
                                   "method": method})
            check(resp == err(
                7, -32601,
                f"method not found: {method}"), resp)
            check(calls == [], calls)
        # Invalid id types refuse with id null; a
        # malformed id on a notification drops silently.
        for bad_id in ([], {}, True, float("inf"),
                       float("nan"), "\ud800"):
            calls.clear()
            resp = server._handle({"id": bad_id,
                                   "method": "ping"})
            check(resp == err(
                None, -32600,
                "invalid request: id must be a string, "
                "number, or null"), (bad_id, resp))
            check(calls == [], calls)
            resp = server._handle(
                {"id": bad_id,
                 "method": "notifications/initialized"})
            check(resp is None, (bad_id, resp))
        # Id echo matrix: string, zero, float, negative
        # and explicit null (a request, not a
        # notification) round-trip with type intact.
        for good_id in ("abc", 0, 1.5, -3, None):
            resp = server._handle({"id": good_id,
                                   "method": "ping"})
            check(resp == ok(good_id, {}), resp)
            check(type(resp["id"]) is type(good_id), resp)
        # Params omitted / None on ping and tools/call.
        for msg in ({"id": 1, "method": "ping"},
                    {"id": 1, "method": "ping",
                     "params": None}):
            check(server._handle(msg) == ok(1, {}), msg)
        calls.clear()
        resp = server._handle(
            {"id": 3, "method": "tools/call",
             "params": {"name": "player_respawn"}})
        check(resp == text_result(3, "respawned"), resp)
        check(calls == [{}], calls)
        # The jsonrpc member is currently ignored by
        # _handle: missing or wrong still dispatches.
        for msg in ({"id": 4, "method": "ping"},
                    {"jsonrpc": "1.0", "id": 4,
                     "method": "ping"},
                    {"jsonrpc": 2, "id": 4,
                     "method": "ping"}):
            check(server._handle(msg) == ok(4, {}), msg)
        # Initialize: literal shipped versions pinned,
        # known versions echo, unknown/non-string/
        # missing negotiate down to "2025-03-26", and
        # capabilities/serverInfo are exact.
        def init_result(version):
            return ok(2, {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "nwn-dm-mcp",
                               "version": "0.1.0"}})
        for given, want in (
                ("2024-11-05", "2024-11-05"),
                ("2025-03-26", "2025-03-26"),
                ("2025-06-18", "2025-06-18"),
                ("1999-01-01", "2025-03-26"),
                (["x"], "2025-03-26"),
                (None, "2025-03-26")):
            resp = server._handle(
                {"id": 2, "method": "initialize",
                 "params": {"protocolVersion": given}})
            check(resp == init_result(want), (given, resp))
        for msg in ({"id": 2, "method": "initialize"},
                    {"id": 2, "method": "initialize",
                     "params": None},
                    {"id": 2, "method": "initialize",
                     "params": {}}):
            check(server._handle(msg)
                  == init_result("2025-03-26"), msg)
        # tools/list shape: exact entry key sets,
        # unique names, respawn present.
        resp = server._handle({"id": 5,
                               "method": "tools/list"})
        check(set(resp) == {"jsonrpc", "id", "result"},
              resp)
        check(resp["jsonrpc"] == "2.0"
              and resp["id"] == 5, resp)
        tools = resp["result"]["tools"]
        check(set(resp["result"]) == {"tools"}, resp)
        check(len(tools) == len(server.TOOLS), resp)
        names = [t["name"] for t in tools]
        check(len(names) == len(set(names)), names)
        check("player_respawn" in names, names)
        for entry in tools:
            check(set(entry) == {"name", "description",
                                 "inputSchema"}, entry)
        # Unknown string method and non-string methods.
        resp = server._handle({"id": 6,
                               "method": "bogus/method"})
        check(resp == err(6, -32601,
                          "method not found: "
                          "bogus/method"), resp)
        for bad_method, type_name in (([], "list"),
                                      (42, "int"),
                                      (None, "NoneType")):
            resp = server._handle(
                {"id": 6, "method": bad_method})
            check(resp == err(
                6, -32601,
                f"method not found: <{type_name}>"),
                resp)
        resp = server._handle({"id": 6})
        check(resp == err(6, -32601,
                          "method not found: <NoneType>"),
              resp)
    finally:
        server._TOOL_MAP["player_respawn"]["handler"] = \
            orig_tool
        server._TOOL_MAP["player_party_transfer"][
            "handler"] = orig_party
    # Restoration verified by identity.
    check(server._TOOL_MAP["player_respawn"]["handler"]
          is orig_tool, "respawn handler not restored")
    check(server._TOOL_MAP["player_party_transfer"][
        "handler"] is orig_party,
        "party handler not restored")
    print(f"rpc envelope validators OK "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
