#!/usr/bin/env python3
"""RPC id / float wart validators (#107), from the
Glimmer read pass on PRs #182-#187:

- A float reply id 1.0 hashed equal to int slot 1
  in dm_remote, so one caller could collect
  another reply. Slots are type-tagged now; 1 and
  1.0 (and -0.0 vs 0) stay distinct and legal.
- An invalid id stapled to a notification drew a
  -32600 reply; notifications get silence.
- A lone-surrogate string id passed _valid_rpc_id
  and echoed back as a surrogate escape no strict
  UTF-8 reader can decode.
- 1e-999 underflowed to 0.0 silently at every
  peer parse site; a nonzero mantissa rounding to
  zero refuses, true zeros and tiny-but-
  representable values still parse.

Run: python3 tests/test_rpc_id_warts_validators.py
"""
import importlib.util
import io
import json
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote")
seat_feed = load("seat_feed")

HI = chr(0xD800)
LO = chr(0xDFFF)
SURROGATE_IDS = (HI, LO, "x" + HI, HI + "x",
                 "a" + LO + "b")


def test_slot_key_distinct():
    key = dm_remote._rpc_slot_key
    assert key(1) != key(1.0)
    assert key(0) != key(0.0) != key(-0.0)
    assert key(0.0) != key(-0.0)
    assert key(1) != key("1") != key(None)
    assert key(1.5) == key(1.5)
    assert key("abc") == key("abc")


class FakeProc:
    def __init__(self, lines=()):
        # Real proc.stdout is a buffered binary
        # stream; the reader caps lines via
        # readline, so the fake is one too.
        self.stdout = io.BytesIO(b"".join(lines))
        self.stdin = io.BytesIO()


def test_reader_routes_by_id_type():
    daemon = dm_remote.Daemon({})
    slots = {}
    for mid in (1, 1.0, 0, -0.0, "1"):
        event = threading.Event()
        buf = []
        slots[mid if not isinstance(mid, float)
              else repr(mid)] = buf
        daemon.responses[
            dm_remote._rpc_slot_key(mid)] = (event, buf)
    daemon.proc = FakeProc([
        b'{"jsonrpc": "2.0", "id": 1.0,'
        b' "result": {"who": "float"}}\n',
        b'{"jsonrpc": "2.0", "id": 1,'
        b' "result": {"who": "int"}}\n',
        b'{"jsonrpc": "2.0", "id": -0.0,'
        b' "result": {"who": "negzero"}}\n',
        b'{"jsonrpc": "2.0", "id": 0,'
        b' "result": {"who": "zero"}}\n',
        b'{"jsonrpc": "2.0", "id": "1",'
        b' "result": {"who": "str"}}\n',
        # A surrogate reply id is skipped, not routed.
        b'{"jsonrpc": "2.0", "id": "\\ud800",'
        b' "result": {"who": "forged"}}\n',
    ])
    daemon._reader()
    assert slots[1][0]["result"] == {"who": "int"}, slots
    assert slots["1.0"][0]["result"] == \
        {"who": "float"}, slots
    assert slots[0][0]["result"] == {"who": "zero"}, slots
    assert slots["-0.0"][0]["result"] == \
        {"who": "negzero"}, slots
    assert slots["1"][0]["result"] == {"who": "str"}, slots
    for buf in slots.values():
        assert len(buf) == 1, slots


def test_request_float_int_coexist():
    daemon = dm_remote.Daemon({})
    daemon.proc = FakeProc()
    event = threading.Event()
    buf = []
    daemon.responses[
        dm_remote._rpc_slot_key(1)] = (event, buf)
    # Exact duplicate still refuses pre-send.
    for dup in (1,):
        try:
            daemon.request({"jsonrpc": "2.0", "id": dup,
                            "method": "ping"})
        except dm_remote.DriverError:
            pass
        else:
            raise AssertionError(
                f"duplicate id {dup!r} accepted")
    # 1.0 is a different id: it sends and waits on
    # its own slot while int 1 stays in flight.
    out = {}

    def run():
        try:
            out["resp"] = daemon.request(
                {"jsonrpc": "2.0", "id": 1.0,
                 "method": "ping"})
        except Exception as e:  # surfaced below
            out["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    deadline = time.time() + 10
    while dm_remote._rpc_slot_key(1.0) \
            not in daemon.responses:
        assert time.time() < deadline, daemon.responses
        time.sleep(0.01)
    daemon.proc = FakeProc([
        b'{"jsonrpc": "2.0", "id": 1.0,'
        b' "result": {"who": "float"}}\n'])
    daemon._reader()
    t.join(timeout=10)
    assert not t.is_alive()
    assert out.get("resp", {}).get("result") == \
        {"who": "float"}, out
    assert buf == [], buf  # int slot untouched
    # Surrogate ids refuse pre-send.
    for bad in SURROGATE_IDS:
        try:
            daemon.request({"jsonrpc": "2.0", "id": bad,
                            "method": "ping"})
        except dm_remote.DriverError:
            pass
        else:
            raise AssertionError(
                f"request accepted id {bad!r}")


def test_server_surrogate_and_float_ids():
    calls = []
    orig = server._TOOL_MAP["player_respawn"]["handler"]
    server._TOOL_MAP["player_respawn"]["handler"] = \
        lambda args: calls.append(args) or \
        server._text("respawned")
    try:
        for bad in SURROGATE_IDS:
            for method, params in (
                    ("ping", {}),
                    ("tools/call",
                     {"name": "player_respawn",
                      "arguments": {}})):
                resp = server._handle(
                    {"jsonrpc": "2.0", "id": bad,
                     "method": method, "params": params})
                assert resp["id"] is None, (bad, resp)
                assert resp["error"]["code"] == -32600, \
                    (bad, resp)
        assert calls == [], calls
        # Legal ids echo with their type intact: int
        # 1 and float 1.0 are different wire ids, and
        # a surrogate PAIR (one codepoint) is legal.
        for ok in (1, 1.0, -0.0, 0, "abc",
                   "\U0001f600"):
            resp = server._handle(
                {"jsonrpc": "2.0", "id": ok,
                 "method": "ping"})
            assert resp["result"] == {}, (ok, resp)
            assert resp["id"] == ok, (ok, resp)
            assert type(resp["id"]) is type(ok), \
                (ok, resp)
            json.dumps(resp).encode("utf-8")
    finally:
        server._TOOL_MAP["player_respawn"]["handler"] = \
            orig


def test_server_notification_invalid_id_silent():
    for method in ("notifications/initialized",
                   "notifications/unknown",
                   "initialized"):
        for bad in ([], {}, True, HI):
            resp = server._handle(
                {"jsonrpc": "2.0", "id": bad,
                 "method": method})
            assert resp is None, (method, bad, resp)
    # A request method with an invalid id still
    # gets the -32600 refusal, and a notification
    # with no id is still silent.
    resp = server._handle(
        {"jsonrpc": "2.0", "id": [], "method": "ping"})
    assert resp["error"]["code"] == -32600, resp
    assert server._handle(
        {"jsonrpc": "2.0",
         "method": "notifications/initialized"}) is None


def parse(mod, raw):
    return json.loads(
        raw,
        object_pairs_hook=mod._no_dup_object,
        parse_float=mod._finite_json_float,
        parse_constant=mod._refuse_json_constant)


def test_underflow_refused():
    for mod in (server, dm_remote, seat_feed):
        for bad in ("1e-999", "-1e-999", "1e-324",
                    "0.1e-998", "123e-1000"):
            try:
                parse(mod, '{"a": %s}' % bad)
            except ValueError:
                pass
            else:
                raise AssertionError(
                    f"{mod.__name__} accepted {bad}")
        # True zeros and tiny-but-representable
        # values parse as before.
        assert parse(mod, '{"a": 0e-999}') == {"a": 0.0}
        assert parse(mod, '{"a": 0.0}') == {"a": 0.0}
        got = parse(mod, '{"a": -0.0}')["a"]
        assert got == 0.0 and repr(got) == "-0.0", got
        assert parse(mod, '{"a": 5e-324}') == \
            {"a": 5e-324}
        assert parse(mod, '{"a": 1e-320}') == \
            {"a": 1e-320}
        assert parse(mod, '{"a": 1.5}') == {"a": 1.5}


def main():
    test_slot_key_distinct()
    test_reader_routes_by_id_type()
    test_request_float_int_coexist()
    test_server_surrogate_and_float_ids()
    test_server_notification_invalid_id_silent()
    test_underflow_refused()
    print("rpc id warts validators OK")


if __name__ == "__main__":
    main()
