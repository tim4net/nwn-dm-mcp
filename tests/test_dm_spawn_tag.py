#!/usr/bin/env python3
"""dm_spawn effective-tag contract (#90 residual 3).

The consumer (module-scripts/rgx_bridge_dm.nss DoDmSpawn) creates
the creature with an explicit Tag: the caller's target_tag, or
RGX_SPAWN_<rowid> when omitted. The resref is not the Tag -
inspecting by resref refused "no such tag" in the #39 witness
(bridge row 627). tool_spawn must therefore name the effective
tag in its queued reply so no caller has to guess
(player_resolve_tag's no-match hint says the same; text-only,
not pinned here).

Run: python3 tests/test_dm_spawn_tag.py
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
            "SELECT id, action, target_tag, param, status"
            " FROM bridge_action_queue ORDER BY id"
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
        # No target_tag: reply names RGX_SPAWN_<row id>, the
        # consumer default, and warns resref is not the Tag.
        res = server.tool_spawn({"resref": "commoner003"})
        assert res["isError"] is False, res
        rows = _rows(path)
        assert len(rows) == 1, rows
        row_id, action, target_tag, param, status = rows[0]
        assert (action, param, status) == (
            "spawn", "commoner003", "pending"), rows[0]
        assert target_tag is None, rows[0]
        text = _text(res)
        assert f"row #{row_id}" in text, text
        assert f"RGX_SPAWN_{row_id}" in text, text
        assert "not its resref" in text, text
        assert "commoner003" in text, text

        # Explicit target_tag: that tag is the effective tag,
        # no consumer-default claim.
        res = server.tool_spawn({
            "resref": "nw_goblin", "target_tag": "spike_goblin"})
        assert res["isError"] is False, res
        rows = _rows(path)
        assert len(rows) == 2, rows
        assert rows[1][2] == "spike_goblin", rows[1]
        text = _text(res)
        assert "Effective spawn tag: 'spike_goblin'" in text, text
        assert "consumer default" not in text, text

        # Garbage target_tag refuses before enqueue: no row.
        for bad in ("", 7, True):
            try:
                server.tool_spawn({
                    "resref": "nw_goblin", "target_tag": bad})
            except ToolError:
                pass
            else:
                raise AssertionError(
                    f"target_tag={bad!r} did not refuse")
        assert len(_rows(path)) == 2, _rows(path)

        # Missing resref still refuses, unchanged.
        try:
            server.tool_spawn({})
        except ToolError:
            pass
        else:
            raise AssertionError("missing resref did not refuse")
        assert len(_rows(path)) == 2, _rows(path)

        # A resref the consumer hard-refuses (over 16
        # chars, or not a string) refuses before enqueue:
        # queueing it would mint a row that can never land
        # 'done', while the reply promises an effective tag
        # resolving once it does. Exactly 16 chars queues.
        for bad in ("a" * 17, 7, True, ["nw_goblin"]):
            try:
                server.tool_spawn({"resref": bad})
            except ToolError:
                pass
            else:
                raise AssertionError(
                    f"resref={bad!r} did not refuse")
        assert len(_rows(path)) == 2, _rows(path)
        res = server.tool_spawn({"resref": "a" * 16})
        assert res["isError"] is False, res
        assert len(_rows(path)) == 3, _rows(path)

        # A location the consumer hard-refuses (not exactly
        # area_tag:x:y:z with numeric coordinates, or not a
        # string) refuses before enqueue, same doomed-row
        # shape as the resref: the reply would promise an
        # effective tag for a row that can never land done.
        # Falsy non-strings (False/0/[]) are not omission:
        # only None or "" is legal-empty (#90 wart).
        for bad in ("area:1:2", "area:1:2:3:4", ":1:2:3",
                    "area:x:2:3", "area:1e3:2:3", 7, True,
                    False, 0, []):
            try:
                server.tool_spawn({
                    "resref": "nw_goblin", "location": bad})
            except ToolError:
                pass
            else:
                raise AssertionError(
                    f"location={bad!r} did not refuse")
        assert len(_rows(path)) == 3, _rows(path)

        # Well-formed location (negative/decimal coords the
        # consumer IsNumericString accepts) still queues.
        res = server.tool_spawn({
            "resref": "nw_goblin",
            "location": "area1:-1.5:.5:5."})
        assert res["isError"] is False, res
        assert len(_rows(path)) == 4, _rows(path)

        # Legal-empty location (None or "") still queues:
        # the falsy refusal above must not eat omission.
        for empty in (None, ""):
            res = server.tool_spawn({
                "resref": "nw_goblin", "location": empty})
            assert res["isError"] is False, (empty, res)
        assert len(_rows(path)) == 6, _rows(path)
    finally:
        server.CTX.bridge_db = old_db
        if old_env is not None:
            os.environ["NWN_BRIDGE_DB"] = old_env
        if os.path.exists(path):
            os.unlink(path)
    print("test_dm_spawn_tag: PASS")


if __name__ == "__main__":
    main()
