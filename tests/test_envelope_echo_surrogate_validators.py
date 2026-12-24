#!/usr/bin/env python3
"""Envelope echo surrogate validators (#107).

PR #188 refused lone-surrogate string ids because
the echo carried a surrogate escape no strict
UTF-8 / JSON reader can decode. The same verbatim
echo stayed live at the other _handle sites: the
initialize protocolVersion result, the unknown-tool
error, the unknown-argument-keys error, and
method-not-found (which also repr-ed non-string
methods whole, surrogate escapes and all), plus the
notifications-with-id refusal. A strict client
failed the entire reply, not just the field.

Diagnostic echoes now replace each unpaired
surrogate with U+FFFD, a surrogate-bearing or
unknown protocolVersion negotiates down to the
server version (like a non-string or empty one),
and a non-string method is named by type. Valid
Unicode - astral planes included, since a JSON
surrogate pair decodes to one codepoint above the
range - echoes exactly as before.

Hardened for the #625 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, with a negative control,
so the printed count is identical plain and -O.
Initialize pins the full result envelope for every
known version and the non-string/empty/missing
fallback matrix. Unknown-tool and method legs pin
code and exact message at leading/trailing/low/
consecutive/mid-range surrogate shapes, the
separate-codepoint HI+LO pair (two replacements,
unlike a JSON pair decoding to one astral), and
BMP boundary codepoints echoing verbatim. Unknown
argument keys pin the exact sorted message with
its allowed-list suffix, the sanitized-key
collision (bogus+HI and bogus+LO both render
bogus+FFFD, named twice), and an astral key. The
notifications-with-id echo site, None/float/missing
methods, and empty-string method are legged. Every
reply pins jsonrpc and id identity, and a
surrogate id combined with a surrogate method
refuses at the id gate. wire_clean encodes with
ensure_ascii=False (the strictest transport shape)
and the server source is pinned to never dump
with ensure_ascii=False, so the simulation cannot
drift from the real transports unnoticed.

Run: python3 tests/test_envelope_echo_surrogate_validators.py
     python3 -O tests/test_envelope_echo_surrogate_validators.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


HI = chr(0xD800)
LO = chr(0xDFFF)
MID = chr(0xDBFF)
# A paired escape in JSON is one astral codepoint: legal.
ASTRAL = json.loads('"\\ud83d\\udd25"')
FFFD = "\ufffd"


def wire_clean(resp):
    """Every string in the reply is UTF-8 encodable
    (no lone surrogate), parsed and on the wire in
    the strictest dump shape: ensure_ascii=False
    puts the actual codepoints in the bytes, so the
    encode itself raises on any residual surrogate
    instead of hiding behind ASCII escapes."""
    wire = json.dumps(resp, ensure_ascii=False)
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
    walk(resp)
    return resp


def expect_error(resp, msg_id, code, message):
    check(resp == {"jsonrpc": "2.0", "id": msg_id,
                   "error": {"code": code,
                             "message": message}},
          repr(resp))


def handle(msg_id, method, params=None):
    msg = {"jsonrpc": "2.0", "id": msg_id,
           "method": method}
    if params is not None:
        msg["params"] = params
    return wire_clean(server._handle(msg))


def test_negative_control():
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check() did not raise")
    check(CHECKS[0] == before + 1, "counter moved wrong")
    # wire_clean itself must refuse a surrogate reply.
    try:
        wire_clean({"x": HI})
    except UnicodeEncodeError:
        pass
    else:
        raise AssertionError("wire_clean passed a surrogate")
    check(True, "wire_clean negative control")


def test_initialize_version():
    def expected(version):
        return {
            "jsonrpc": "2.0", "id": 1,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": "nwn-dm-mcp",
                    "version": server.__version__}}}
    # Surrogate-bearing, unknown, astral-unknown,
    # non-string, empty, and missing versions all
    # negotiate down to ours (#351); the full
    # envelope is pinned, not one field.
    for bad in ("2025-01-01" + HI, HI, "x" + LO + "y",
                "2099-01-01" + ASTRAL, "2099-01-01",
                "", None, 20250326, True, [HI],
                {"v": HI}):
        resp = handle(1, "initialize",
                      {"protocolVersion": bad})
        check(resp == expected(server.PROTOCOL_VERSION),
              repr(resp))
    resp = handle(1, "initialize", {})
    check(resp == expected(server.PROTOCOL_VERSION),
          repr(resp))
    # Every known version echoes exactly.
    check(server.KNOWN_PROTOCOL_VERSIONS == frozenset(
        {"2024-11-05", "2025-03-26", "2025-06-18"}),
        repr(server.KNOWN_PROTOCOL_VERSIONS))
    for good in sorted(server.KNOWN_PROTOCOL_VERSIONS):
        resp = handle(1, "initialize",
                      {"protocolVersion": good})
        check(resp == expected(good), repr(resp))


def test_unknown_tool():
    shapes = [
        ("nope" + HI + "x", "nope" + FFFD + "x"),
        (HI + "nope", FFFD + "nope"),
        ("nope" + LO, "nope" + FFFD),
        ("a" + HI + HI + "b", "a" + FFFD + FFFD + "b"),
        # Separate codepoints, not a JSON pair: each
        # is unpaired and replaced on its own.
        (HI + LO, FFFD + FFFD),
        ("a" + MID + "b", "a" + FFFD + "b"),
        # Legal neighbours of the surrogate range and
        # astral codepoints echo verbatim.
        ("nope" + ASTRAL, "nope" + ASTRAL),
        ("a\ud7ffb", "a\ud7ffb"),
        ("a\ue000b", "a\ue000b"),
    ]
    for name, echoed in shapes:
        resp = handle(2, "tools/call",
                      {"name": name, "arguments": {}})
        expect_error(resp, 2, -32602,
                     "unknown tool: " + echoed)


def test_unknown_argument_keys():
    real = server.TOOLS[0]["name"]
    allowed = set(server.TOOLS[0]["inputSchema"].get(
        "properties", {}))
    allowed |= server._ARG_ALIASES.get(real, set())
    suffix = ", ".join(sorted(allowed)) or "-"
    # The bogus keys must really be unknown, or the
    # leg silently changes meaning if TOOLS reorders.
    for key in ("aaa", "bogus" + HI, "bogus" + LO,
                "key" + ASTRAL):
        check(key not in allowed, repr(key))
    # Exact message: sorted order, separator format,
    # allowed-list suffix, and the sanitized-key
    # collision naming bogus+FFFD twice.
    resp = handle(3, "tools/call", {
        "name": real,
        "arguments": {"bogus" + HI: 1, "bogus" + LO: 2,
                      "aaa": 3}})
    expect_error(
        resp, 3, -32602,
        f"invalid params: unknown argument(s) for "
        f"{real}: aaa, bogus{FFFD}, bogus{FFFD} "
        f"(allowed: {suffix})")
    # An astral key echoes verbatim.
    resp = handle(3, "tools/call", {
        "name": real,
        "arguments": {"key" + ASTRAL: 1}})
    expect_error(
        resp, 3, -32602,
        f"invalid params: unknown argument(s) for "
        f"{real}: key{ASTRAL} (allowed: {suffix})")


def test_method_not_found():
    shapes = [
        ("bogus/" + HI, "bogus/" + FFFD),
        (HI + "bogus", FFFD + "bogus"),
        ("bogus/" + LO + LO, "bogus/" + FFFD + FFFD),
        (HI + LO, FFFD + FFFD),
        ("bogus/" + ASTRAL, "bogus/" + ASTRAL),
        ("", ""),
    ]
    for method, echoed in shapes:
        resp = handle(4, method, {})
        expect_error(resp, 4, -32601,
                     "method not found: " + echoed)
    # The notifications-with-id echo site: another
    # _safe_echo refusal, surrogate names included.
    for method, echoed in (
            ("notifications/initialized",
             "notifications/initialized"),
            ("initialized", "initialized"),
            ("notifications/" + HI, "notifications/" + FFFD),
            ("notifications/" + ASTRAL,
             "notifications/" + ASTRAL)):
        resp = handle(4, method, {})
        expect_error(resp, 4, -32601,
                     "method not found: " + echoed)
    # Non-string methods are named by type, never
    # repr-ed whole into the error.
    for bad, kind in (({"a": HI}, "dict"),
                      ([HI], "list"), (42, "int"),
                      (True, "bool"), (None, "NoneType"),
                      (1.5, "float")):
        resp = handle(5, bad, {})
        expect_error(resp, 5, -32601,
                     f"method not found: <{kind}>")
    # A missing method key takes the same path.
    resp = wire_clean(server._handle(
        {"jsonrpc": "2.0", "id": 5, "params": {}}))
    expect_error(resp, 5, -32601,
                 "method not found: <NoneType>")


def test_reply_identity():
    # String and null ids correlate exactly, even on
    # a surrogate-echo error reply.
    resp = handle("abc", "bogus/" + HI, {})
    expect_error(resp, "abc", -32601,
                 "method not found: bogus/" + FFFD)
    resp = handle(None, "bogus/" + HI, {})
    expect_error(resp, None, -32601,
                 "method not found: bogus/" + FFFD)
    # A surrogate id combined with a surrogate method
    # refuses at the id gate (PR #188), id null.
    resp = handle("x" + HI, "bogus/" + HI, {})
    expect_error(resp, None, -32600,
                 "invalid request: id must be a string, "
                 "number, or null")


def test_transport_dump_settings():
    # The real transports must not dump with
    # ensure_ascii=False while any echo could carry
    # a residual surrogate; wire_clean above already
    # proves replies survive that stricter shape, and
    # this pins the source so the two cannot drift.
    path = os.path.join(ROOT, "src", "nwn_dm_mcp",
                        "server.py")
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    dumps = [ln for ln in lines if "json.dumps(" in ln]
    check(len(dumps) >= 2, repr(dumps))
    for ln in dumps:
        check("ensure_ascii=False" not in ln, ln)


def main():
    test_negative_control()
    test_initialize_version()
    test_unknown_tool()
    test_unknown_argument_keys()
    test_method_not_found()
    test_reply_identity()
    test_transport_dump_settings()
    print("test_envelope_echo_surrogate_validators: "
          f"PASS ({CHECKS[0]} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
