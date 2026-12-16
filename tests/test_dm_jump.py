#!/usr/bin/env python3
"""dm_jump landing check (#27): a jump row's 'done' means the
consumer issued the jump, not that the actor landed — bridge
move/jump rows reported done without relocating player PCs.
dm_jump therefore queues a follow-up inspect row for the actor
tag (next heartbeat after the jump); the inspect row's RESULT:
payload is the landing verdict.

Run: python3 tests/test_dm_jump.py
"""
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.server import ToolError  # noqa: E402


def _rows(path):
    con = sqlite3.connect(path)
    try:
        return con.execute(
            "SELECT id, actor_tag, action, target_tag, location,"
            " status FROM bridge_action_queue ORDER BY id"
        ).fetchall()
    finally:
        con.close()


def _text(res):
    return res["content"][0]["text"]


def main():
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.unlink(path)  # let BridgeQueue create it fresh
    old_db = server.CTX.bridge_db
    old_env = os.environ.pop("NWN_BRIDGE_DB", None)
    server.CTX.bridge_db = path
    try:
        # Jump with an actor tag: jump row + follow-up inspect
        # row for the actor, in that order, both pending.
        res = server.tool_jump({
            "actor_tag": "RGX_PC1",
            "location": "dmfi_start_area:54:34:0",
        })
        assert res["isError"] is False, res
        rows = _rows(path)
        assert len(rows) == 2, rows
        jump, inspect = rows
        assert jump[2] == "jump" and jump[1] == "RGX_PC1", jump
        assert jump[4] == "dmfi_start_area:54:34:0", jump
        assert jump[5] == "pending", jump
        assert inspect[2] == "inspect", inspect
        assert inspect[3] == "RGX_PC1", inspect
        assert inspect[1] == "", inspect  # inspect needs no actor
        assert inspect[5] == "pending", inspect
        assert inspect[0] == jump[0] + 1, rows  # next heartbeat
        text = _text(res)
        assert f"row #{jump[0]}" in text, text
        assert f"inspect row #{inspect[0]}" in text, text
        assert "landing verdict" in text, text

        # Jump-to-object form queues the same pair.
        res = server.tool_jump({
            "actor_tag": "RGX_IRONHELM",
            "target_tag": "RGX_MOUTHPIECE",
        })
        rows = _rows(path)
        assert len(rows) == 4, rows
        jump2, inspect2 = rows[2], rows[3]
        assert (jump2[2], jump2[1], jump2[3]) == (
            "jump", "RGX_IRONHELM", "RGX_MOUTHPIECE"), jump2
        assert (inspect2[2], inspect2[3]) == (
            "inspect", "RGX_IRONHELM"), inspect2

        # No actor tag: jump row only, and the text says so.
        res = server.tool_jump(
            {"location": "dmfi_start_area:54:34:0"})
        rows = _rows(path)
        assert len(rows) == 5, rows
        assert rows[4][2] == "jump" and rows[4][1] == "", rows[4]
        assert "No landing check queued" in _text(res), res

        # Neither target nor location: ToolError, no new row.
        try:
            server.tool_jump({"actor_tag": "RGX_PC1"})
        except ToolError as e:
            assert "target_tag" in str(e) and "location" in str(e)
        else:
            raise AssertionError("expected ToolError")
        assert len(_rows(path)) == 5, _rows(path)

        # A location the consumer hard-refuses (not exactly
        # area_tag:x:y:z with numeric coordinates, or not a
        # string) refuses before enqueue: no jump row, and
        # no orphan landing-check inspect row either. Falsy
        # non-strings (False/0/[]) are not omission either:
        # only None or "" is legal-empty (#90 wart).
        for bad in ("area:1:2", "area:1:2:3:4", ":1:2:3",
                    "area:x:2:3", "area:1e3:2:3", 7, True,
                    False, 0, []):
            try:
                server.tool_jump({
                    "actor_tag": "RGX_PC1", "location": bad})
            except ToolError:
                pass
            else:
                raise AssertionError(
                    f"location={bad!r} did not refuse")
        assert len(_rows(path)) == 5, _rows(path)

        # Both target_tag and location: the consumer jumps
        # to target_tag and never parses location, so even a
        # malformed location queues - and the reply says the
        # location is ignored instead of implying both apply.
        res = server.tool_jump({
            "actor_tag": "RGX_PC1",
            "target_tag": "RGX_MOUTHPIECE",
            "location": "not-a-location",
        })
        assert res["isError"] is False, res
        assert "ignores location" in _text(res), res
        assert len(_rows(path)) == 7, _rows(path)

        # No bridge DB configured: error text, nothing queued.
        server.CTX.bridge_db = None
        res = server.tool_jump({
            "actor_tag": "RGX_PC1",
            "location": "dmfi_start_area:54:34:0",
        })
        assert res["isError"] is True, res
        assert "No bridge DB configured" in _text(res), res
        assert len(_rows(path)) == 7, _rows(path)

        print("dm_jump landing check: PASS "
              "(jump+inspect pair, no-actor single, "
              "ToolError + no-DB errors)")
        return 0
    finally:
        server.CTX.bridge_db = old_db
        if old_env is not None:
            os.environ["NWN_BRIDGE_DB"] = old_env
        if os.path.exists(path):
            os.unlink(path)


if __name__ == "__main__":
    sys.exit(main())
