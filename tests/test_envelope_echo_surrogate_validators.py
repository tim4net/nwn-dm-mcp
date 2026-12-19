#!/usr/bin/env python3
"""Envelope echo surrogate validators (#107).

PR #188 refused lone-surrogate string ids because
the echo carried a surrogate escape no strict
UTF-8 / JSON reader can decode. The same verbatim
echo stayed live at four other _handle sites:
the initialize protocolVersion result, the
unknown-tool error, the unknown-argument-keys
error, and method-not-found (which also repr-ed
non-string methods whole, surrogate escapes and
all). A strict client failed the entire reply,
not just the field.

Diagnostic echoes now replace each unpaired
surrogate with U+FFFD, a surrogate-bearing
protocolVersion falls back to the server version
(like a non-string or empty one already did), and
a non-string method is named by type. Valid
Unicode - astral planes included, since a JSON
surrogate pair decodes to one codepoint above
the range - echoes exactly as before.

Run: python3 tests/test_envelope_echo_surrogate_validators.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402

HI = chr(0xD800)
LO = chr(0xDFFF)
# A paired escape in JSON is one astral codepoint: legal.
ASTRAL = json.loads('"\\ud83d\\udd25"')
FFFD = "\ufffd"


def wire_clean(resp):
    """Every string in the reply is UTF-8 encodable
    (no lone surrogate), on the wire and parsed.
    A legal astral pair escape is fine: it parses
    back to one codepoint above the range."""
    wire = json.dumps(resp)
    parsed = json.loads(wire.encode("utf-8").decode("utf-8"))

    def walk(value):
        if isinstance(value, str):
            value.encode("utf-8")  # raises on lone surrogate
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(k)
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    walk(parsed)
    return resp


def test_initialize_version():
    for bad in ("2025-01-01" + HI, HI, "x" + LO + "y"):
        resp = wire_clean(server._handle({
            "jsonrpc": "2.0", "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": bad}}))
        assert resp["result"]["protocolVersion"] == \
            server.PROTOCOL_VERSION, resp
    # Known versions echo exactly; unknown revisions
    # (astral-bearing included) negotiate down to ours
    # instead of echoing (#351).
    resp = wire_clean(server._handle({
        "jsonrpc": "2.0", "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2099-01-01" + ASTRAL}}))
    assert resp["result"]["protocolVersion"] == \
        server.PROTOCOL_VERSION, resp
    for good in ("2025-03-26", "2024-11-05"):
        resp = wire_clean(server._handle({
            "jsonrpc": "2.0", "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": good}}))
        assert resp["result"]["protocolVersion"] == good, resp
    print("initialize version echo: PASS")


def test_unknown_tool():
    resp = wire_clean(server._handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "nope" + HI + "x",
                   "arguments": {}}}))
    assert resp["error"]["code"] == -32602, resp
    assert resp["error"]["message"] == \
        "unknown tool: nope" + FFFD + "x", resp
    resp = wire_clean(server._handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "nope" + ASTRAL,
                   "arguments": {}}}))
    assert resp["error"]["message"] == \
        "unknown tool: nope" + ASTRAL, resp
    print("unknown tool echo: PASS")


def test_unknown_argument_keys():
    real = server.TOOLS[0]["name"]
    resp = wire_clean(server._handle({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": real,
                   "arguments": {"bogus" + HI: 1,
                                 "also" + LO: 2}}}))
    assert resp["error"]["code"] == -32602, resp
    msg = resp["error"]["message"]
    assert "bogus" + FFFD in msg and "also" + FFFD in msg, msg
    print("unknown argument key echo: PASS")


def test_method_not_found():
    resp = wire_clean(server._handle({
        "jsonrpc": "2.0", "id": 4,
        "method": "bogus/" + HI, "params": {}}))
    assert resp["error"]["code"] == -32601, resp
    assert resp["error"]["message"] == \
        "method not found: bogus/" + FFFD, resp
    # Non-string methods are named by type, never
    # repr-ed whole into the error.
    for bad, kind in (({"a": HI}, "dict"),
                      ([HI], "list"), (42, "int"),
                      (True, "bool")):
        resp = wire_clean(server._handle({
            "jsonrpc": "2.0", "id": 5,
            "method": bad, "params": {}}))
        assert resp["error"]["code"] == -32601, resp
        assert resp["error"]["message"] == \
            f"method not found: <{kind}>", resp
    # Legal method strings echo exactly as before.
    resp = wire_clean(server._handle({
        "jsonrpc": "2.0", "id": 6,
        "method": "bogus/" + ASTRAL, "params": {}}))
    assert resp["error"]["message"] == \
        "method not found: bogus/" + ASTRAL, resp
    print("method not found echo: PASS")


def main():
    test_initialize_version()
    test_unknown_tool()
    test_unknown_argument_keys()
    test_method_not_found()
    print("test_envelope_echo_surrogate_validators: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
