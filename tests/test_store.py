#!/usr/bin/env python3
"""Store lane test (census #40): buy/sell/close/identify/
panel builders pinned from the server binary (INTERACT.md
store pass), the (7, 3) confirm and (7, 4) panel parsers,
the session witness machinery driven by synthetic reply
frames, and the tool against a stub session.

Run: python3 tests/test_store.py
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
    OBJECT_INVALID, build_store_buy, build_store_close,
    build_store_identify, build_store_panel,
    build_store_sell, parse_store_confirm,
    parse_store_open)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

ITEM = 0x52E9


def confirm_frame(item, gold):
    body = struct.pack("<Ii", item, gold)
    return (b"P" + bytes([0x07, 0x03])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


class StubPlayer:
    def __init__(self):
        self.calls = []
        self.result = {"witnessed": True,
                       "reply": {"object_id": ITEM,
                                 "store_gold": 500,
                                 "raw": ""},
                       "elapsed_s": 0.1}

    def store_buy_witnessed(self, item, x, y, target,
                            timeout=4.0):
        self.calls.append(("buy", item, x, y, target, timeout))
        return self.result

    def store_sell_witnessed(self, item, timeout=4.0):
        self.calls.append(("sell", item, timeout))
        return self.result

    def store_close(self):
        self.calls.append(("close",))

    def store_identify_witnessed(self, item, timeout=4.0):
        self.calls.append(("identify", item, timeout))
        return {"traffic_seen": False, "success": None,
                "elapsed_s": timeout,
                "new_server_texts": [],
                "new_store_replies": [],
                "new_examine_replies": [],
                "item_present_before": True,
                "item_present_after": True}

    def store_panel(self, minor, value):
        self.calls.append(("panel", minor, value))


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
    assert build_store_buy(ITEM, 1, 2).hex() == \
        "70070111000000e952000001020000007f00"
    assert build_store_sell(ITEM).hex() == \
        "7007020b000000e952000000"
    assert build_store_close().hex() == "7007060700000000"
    assert build_store_identify(ITEM).hex() == \
        "7007070b000000e952000000"
    assert build_store_panel(4, 3).hex() == \
        "700704080000000300"
    assert build_store_panel(5, 3).hex() == \
        "700705080000000300"
    try:
        build_store_panel(1, 0)
    except ValueError:
        pass
    else:
        raise AssertionError("panel minor guard")

    # ---- reply parsers
    parsed = parse_store_confirm(struct.pack("<Ii", ITEM, -1))
    assert parsed["object_id"] == ITEM
    assert parsed["store_gold"] == -1
    assert parse_store_confirm(b"\x01\x02") is None
    body = (bytes([2]) + struct.pack("<h", 110)
            + bytes([90, 7])
            + struct.pack("<iii", 11, 22, 500)
            + b"\x80\x90")
    panel = parse_store_open(body)
    assert panel["page"] == 2 and panel["sell_rate"] == 110
    assert panel["buy_rate"] == 90
    assert panel["field_374"] == 7
    assert panel["field_388"] == 11
    assert panel["field_38c"] == 22
    assert panel["store_gold"] == 500
    assert panel["tail"] == "8090"
    assert parse_store_open(b"\x01" * 10) is None

    # ---- session witness: synthetic confirm recorded
    # and matched; another item does not witness.
    sess = PlayerSession()
    sess._check_in_world = lambda what: None
    queued = []
    sess._raw_queue.put = queued.append

    def deliver(frame, delay=0.05):
        def run():
            time.sleep(delay)
            sess._record_loot(frame)
        threading.Thread(target=run, daemon=True).start()

    deliver(confirm_frame(ITEM, 500))
    res = sess.store_buy_witnessed(ITEM, 1, 2, timeout=2.0)
    assert res["witnessed"], res
    assert res["reply"]["store_gold"] == 500
    assert queued[-1] == build_store_buy(ITEM, 1, 2)

    deliver(confirm_frame(ITEM, 750))
    res = sess.store_sell_witnessed(ITEM, timeout=2.0)
    assert res["witnessed"], res
    assert res["reply"]["store_gold"] == 750
    assert queued[-1] == build_store_sell(ITEM)

    deliver(confirm_frame(0x9999, 1))
    res = sess.store_sell_witnessed(ITEM, timeout=0.3)
    assert not res["witnessed"], res
    assert res["other_replies"], res

    sess.store_close()
    assert queued[-1] == build_store_close()
    sess.store_identify(ITEM)
    assert queued[-1] == build_store_identify(ITEM)

    # ---- tool (stub session)
    def t_store(stub):
        out = server.tool_player_store(
            {"action": "buy", "item_id": ITEM,
             "x": 1, "y": 2})
        assert stub.calls == [
            ("buy", ITEM, 1, 2, OBJECT_INVALID, 4.0)]
        text = out["content"][0]["text"]
        assert "Confirm reply" in text, text
        assert "no success" in text, text
        server.tool_player_store(
            {"action": "sell", "item_id": ITEM})
        assert stub.calls[-1] == ("sell", ITEM, 4.0)
        server.tool_player_store({"action": "close"})
        assert stub.calls[-1] == ("close",)
        server.tool_player_store(
            {"action": "identify", "item_id": ITEM})
        assert stub.calls[-1] == ("identify", ITEM, 4.0)
        server.tool_player_store(
            {"action": "panel", "minor": 5, "value": 3})
        assert stub.calls[-1] == ("panel", 5, 3)
    with_stub(t_store)

    def t_guards(stub):
        for args in ({"action": "bogus"},
                     {"action": "buy"},
                     {"action": "sell"}):
            try:
                server.tool_player_store(args)
            except server.ToolError:
                pass
            else:
                raise AssertionError(f"expected ToolError {args}")
        assert stub.calls == []
    with_stub(t_guards)

    names = {t["name"] for t in server.TOOLS}
    assert "player_store" in names

    print("test_store: all pass")


if __name__ == "__main__":
    main()
