#!/usr/bin/env python3
"""Loot lane test (census #41): container open/page and
item pickup builders pinned from the server binary
(INTERACT.md loot pass), the OBJECTID+BOOL reply parser,
the session witness machinery driven by synthetic reply
frames, and the two tools against a stub session.

Run: python3 tests/test_loot.py
"""
import os
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    OBJECT_INVALID, build_gui_container_open,
    build_gui_container_page, build_inventory_pickup,
    parse_oid_flag_reply)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

CONTAINER = 0x4DED
ITEM = 0x52E9


def reply_frame(major, minor, oid, flag):
    # Server form: 'P' + major/minor + u32 length + body
    # (OBJECTID + fragment byte: bitpos 4 top bits, BOOL
    # at mask 0x10).
    body = struct.pack("<I", oid) + bytes(
        [0x80 | (0x10 if flag else 0)])
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


class StubPlayer:
    def __init__(self):
        self.calls = []
        self.result = {"witnessed": True,
                       "reply": {"object_id": CONTAINER,
                                 "flag": True,
                                 "fragment": 0x90,
                                 "raw": ""},
                       "elapsed_s": 0.1}

    def container_open_witnessed(self, oid, timeout=4.0):
        self.calls.append(("open", oid, timeout))
        return self.result

    def container_page(self, next_page=True):
        self.calls.append(("page", next_page))

    def pickup_witnessed(self, item, container, x, y,
                         timeout=8.0):
        self.calls.append(
            ("pickup", item, container, x, y, timeout))
        return self.result


def with_stub(fn):
    stub = StubPlayer()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        fn(stub)
    finally:
        server.CTX.player = orig


def main():
    # ---- builders: exact wire bytes
    assert build_gui_container_open(CONTAINER).hex() == \
        "7019010b000000ed4d000000"
    assert build_gui_container_open(OBJECT_INVALID).hex() == \
        "7019010b0000000000007f00"
    assert build_gui_container_page(True).hex() == \
        "7019020700000000"
    assert build_gui_container_page(False).hex() == \
        "7019030700000000"
    assert build_inventory_pickup(ITEM, CONTAINER, 1, 2).hex() == \
        "700c0511000000e9520000ed4d0000010200"
    # ground pickup defaults container to OBJECT_INVALID
    assert build_inventory_pickup(ITEM).hex() == \
        "700c0511000000e95200000000007f000000"

    # ---- reply parser
    parsed = parse_oid_flag_reply(
        struct.pack("<I", ITEM) + b"\x90")
    assert parsed["object_id"] == ITEM and parsed["flag"]
    parsed = parse_oid_flag_reply(
        struct.pack("<I", ITEM) + b"\x80")
    assert parsed["object_id"] == ITEM
    assert not parsed["flag"]
    assert parse_oid_flag_reply(b"\x01\x02") is None

    # ---- session witness: synthetic replies recorded
    # and matched; a reply naming another oid does not
    # witness.
    sess = PlayerSession()
    sess._check_in_world = lambda what: None
    queued = []
    sess._raw_queue.put = queued.append

    def deliver(frame, delay=0.05):
        def run():
            time.sleep(delay)
            sess._record_loot(frame)
        threading.Thread(target=run, daemon=True).start()

    deliver(reply_frame(0x19, 0x01, CONTAINER, True))
    res = sess.container_open_witnessed(CONTAINER, timeout=2.0)
    assert res["witnessed"] and res["reply"]["flag"], res
    assert queued[-1] == build_gui_container_open(CONTAINER)

    deliver(reply_frame(0x0C, 0x05, ITEM, False))
    res = sess.pickup_witnessed(ITEM, CONTAINER, 1, 2,
                                timeout=2.0)
    assert res["witnessed"] and not res["reply"]["flag"], res
    assert queued[-1] == build_inventory_pickup(
        ITEM, CONTAINER, 1, 2)

    deliver(reply_frame(0x0C, 0x05, 0x9999, True))
    res = sess.pickup_witnessed(ITEM, CONTAINER,
                                timeout=0.3)
    assert not res["witnessed"], res
    assert res["other_replies"], res

    # ---- tools (stub session)
    def t_container(stub):
        out = server.tool_player_container(
            {"object_id": CONTAINER})
        assert stub.calls == [("open", CONTAINER, 4.0)]
        text = out["content"][0]["text"]
        assert "Status reply" in text, text
        assert "Contents are NOT" in text, text
        server.tool_player_container(
            {"action": "close"})
        assert stub.calls[-1] == ("open", OBJECT_INVALID, 4.0)
        server.tool_player_container(
            {"action": "next"})
        assert stub.calls[-1] == ("page", True)
    with_stub(t_container)

    def t_pickup(stub):
        # Contained pickup refuses pre-send (#365):
        # ground items only, container take is
        # repository_move.
        try:
            server.tool_player_pickup(
                {"item_id": ITEM,
                 "container_id": CONTAINER,
                 "x": 1, "y": 2})
        except server.ToolError:
            pass
        else:
            raise AssertionError(
                "contained pickup accepted")
        assert stub.calls == []
        out = server.tool_player_pickup(
            {"item_id": ITEM, "x": 1, "y": 2})
        assert stub.calls == [
            ("pickup", ITEM, OBJECT_INVALID, 1, 2, 8.0)]
        text = out["content"][0]["text"]
        assert "Pickup reply" in text, text
        server.tool_player_pickup({"item_id": ITEM})
        assert stub.calls[-1][2] == OBJECT_INVALID
    with_stub(t_pickup)

    def t_guards(stub):
        for fn, args in (
                (server.tool_player_container, {}),
                (server.tool_player_container,
                 {"object_id": 1, "action": "bogus"}),
                (server.tool_player_pickup, {})):
            try:
                fn(args)
            except server.ToolError:
                pass
            else:
                raise AssertionError(f"expected ToolError {args}")
        assert stub.calls == []
    with_stub(t_guards)

    # ---- registry carries both tools
    names = {t["name"] for t in server.TOOLS}
    assert {"player_container", "player_pickup"} <= names

    print("test_loot: all pass")


if __name__ == "__main__":
    main()
