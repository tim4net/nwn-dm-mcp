#!/usr/bin/env python3
"""player_dialog tool test: the Dialog (6, 0x08) verb
(INTERACT.md pass 15).

Pins:
  - the registry carries player_dialog;
  - the tool returns the non-baseline frames a stub
    session reports, and reports a no-open window
    honestly (not proof of failure);
  - bad arguments / session refusals surface as
    ToolError;
  - the real PlayerSession.dialog_witnessed queues the
    exact (6, 0x08) construction, ignores baseline kinds
    ((5,1) / (54,2) / (22,0) - the Celie probe's ambient
    traffic), and opens on a non-baseline frame.

Run: python3 tests/test_player_dialog.py
"""
import os
import queue
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import build_input_dialog  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

TARGET = 0x4DD3  # Celie's oid in the 2026-12-08 probe
OWN_WIRE = 0xFFFFFFF5


def entry_body(text="Hello.", target=TARGET,
               speaker=OWN_WIRE):
    raw = text.encode()
    return (struct.pack("<III", target | 0x80000000,
                        target | 0x80000000, speaker)
            + struct.pack("<I", len(raw)) + raw + b"\x80")


def replies_body(entry=0, player=OWN_WIRE,
                 replies=((0, "Hi."),)):
    out = struct.pack("<IIII", entry, player,
                      len(replies), 0)
    for slot, text in replies:
        raw = text.encode()
        out += (struct.pack("<I", len(raw)) + raw
                + struct.pack("<I", slot))
    return out + b"\x40"


def deliver_later(s, events, delay=0.05):
    def run():
        time.sleep(delay)
        for major, minor, body in events:
            s.message_events.append({
                "major": major, "minor": minor,
                "body": body, "at": time.time()})
    timer = threading.Thread(target=run)
    timer.start()
    return timer


def fresh_session():
    s = PlayerSession()
    s.state = "in-world"
    return s


class StubPlayer:
    def __init__(self):
        self.calls = []
        self.error = None
        self.result = {
            "opened": True,
            "frames": [{"major": 20, "minor": 1,
                        "body_hex": "deadbeef", "at_s": 0.2}],
            "kinds": {"5,1": 3, "20,1": 1},
            "elapsed_s": 0.2}

    def dialog_witnessed(self, oid, timeout=6.0):
        if self.error is not None:
            raise self.error
        self.calls.append((oid, timeout))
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
    assert "player_dialog" in server._TOOL_MAP

    def t_opened(stub):
        out = server.tool_player_dialog(
            {"object_id": TARGET})
        assert stub.calls == [(TARGET, 6.0)], stub.calls
        text = out["content"][0]["text"]
        assert "Conversation traffic arrived" in text, text
        assert "deadbeef" in text, text
    with_stub(t_opened)

    def t_no_open(stub):
        stub.result = {"opened": False, "frames": [],
                       "kinds": {"5,1": 9, "22,0": 1},
                       "elapsed_s": 0.5}
        out = server.tool_player_dialog(
            {"object_id": TARGET, "timeout": 0.5})
        text = out["content"][0]["text"]
        assert "No conversation opened" in text, text
        assert "not proof" in text, text
    with_stub(t_no_open)

    def t_guards(stub):
        for bad in ({}, {"object_id": "nope"}):
            try:
                server.tool_player_dialog(bad)
            except server.ToolError:
                pass
            else:
                raise AssertionError(f"accepted {bad}")
        assert stub.calls == [], stub.calls
        stub.error = SessionError("not in world")
        try:
            server.tool_player_dialog(
                {"object_id": TARGET})
        except server.ToolError:
            pass
        else:
            raise AssertionError("session refusal swallowed")
    with_stub(t_guards)

    # Session level: baseline traffic does not open; a
    # non-baseline frame does, raw body carried through.
    s = PlayerSession()
    s.state = "in-world"

    def deliver():
        time.sleep(0.1)
        for maj, mino in ((5, 1), (54, 2), (22, 0)):
            s.message_events.append({
                "major": maj, "minor": mino,
                "body": b"\x00" * 7, "at": time.time()})
        time.sleep(0.1)
        s.message_events.append({
            "major": 20, "minor": 1,
            "body": entry_body(), "at": time.time()})
        s.message_events.append({
            "major": 20, "minor": 2,
            "body": replies_body(), "at": time.time()})

    timer = threading.Thread(target=deliver)
    timer.start()
    res = s.dialog_witnessed(TARGET, timeout=3.0)
    timer.join()
    assert res["opened"], res
    assert len(res["frames"]) == 2, res
    assert res["entry_text"] == "Hello.", res
    assert res["replies"] == [
        {"slot_index": 0, "text": "Hi."}], res
    assert res["kinds"].get("22,0") == 1, res
    assert res["baseline_kinds"].get("22,0") == 1, res
    assert res["frame_kinds"] == {"20,1": 1, "20,2": 1}, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_dialog(TARGET), sent.hex()

    # Negative: baseline-only window, send still queued.
    s = PlayerSession()
    s.state = "in-world"

    def deliver_baseline():
        time.sleep(0.05)
        s.message_events.append({
            "major": 22, "minor": 0,
            "body": b"\xe6\x4d\x00\x80\x2a\x00\x61",
            "at": time.time()})

    timer = threading.Thread(target=deliver_baseline)
    timer.start()
    res = s.dialog_witnessed(TARGET, timeout=0.3)
    timer.join()
    assert res["opened"] is False, res
    assert res["kinds"] == {"22,0": 1}, res
    sent = s._raw_queue.get_nowait()
    assert sent == build_input_dialog(TARGET), sent.hex()
    try:
        s._raw_queue.get_nowait()
    except queue.Empty:
        pass
    else:
        raise AssertionError("extra message queued")

    # #349: unknown dialog minors and parse failures are
    # reported, never counted as an open.
    s = fresh_session()
    timer = deliver_later(s, [
        (20, 9, b"\x00" * 8),
        (20, 1, b"\xde\xad\xbe\xef"),
        (20, 2, b"\xca\xfe")])
    res = s.dialog_witnessed(TARGET, timeout=0.3)
    timer.join()
    assert res["opened"] is False, res
    assert any(f.get("parse_error")
               for f in res["frames"]), res

    # #349: traffic already in the census before the
    # send mark, and a frame stamped before the mark,
    # do not witness this send.
    s = fresh_session()
    for major, minor, body in (
            (20, 1, entry_body()),
            (20, 2, replies_body())):
        s.message_events.append({
            "major": major, "minor": minor,
            "body": body, "at": time.time()})
    res = s.dialog_witnessed(TARGET, timeout=0.2)
    assert res["opened"] is False, res
    assert res["frames"] == [], res
    s = fresh_session()

    def deliver_stale():
        time.sleep(0.05)
        for major, minor, body in (
                (20, 1, entry_body()),
                (20, 2, replies_body())):
            s.message_events.append({
                "major": major, "minor": minor,
                "body": body, "at": time.time() - 60})
    timer = threading.Thread(target=deliver_stale)
    timer.start()
    res = s.dialog_witnessed(TARGET, timeout=0.3)
    timer.join()
    assert res["opened"] is False, res

    # #349: a bound entry for another target is named
    # unbound and does not open this dialog.
    s = fresh_session()
    timer = deliver_later(s, [
        (20, 1, entry_body(target=0x1234)),
        (20, 2, replies_body())])
    res = s.dialog_witnessed(TARGET, timeout=0.3)
    timer.join()
    assert res["opened"] is False, res
    assert res["unbound_count"] >= 1, res
    assert any(f.get("bound") is False
               for f in res["frames"]), res

    # #349: entry without its replies is partial, not a
    # complete open.
    s = fresh_session()
    timer = deliver_later(s, [(20, 1, entry_body())])
    res = s.dialog_witnessed(TARGET, timeout=0.3)
    timer.join()
    assert res["opened"] is False, res
    assert res["partial"] is True, res
    assert res["entry_text"] == "Hello.", res
    assert res["replies"] is None, res

    # #349: summary entry/replies come from one matched
    # state, not independent last-wins scans.
    s = fresh_session()
    timer = deliver_later(s, [
        (20, 1, entry_body("State A")),
        (20, 2, replies_body(
            0, replies=((0, "Reply A"),))),
        (20, 1, entry_body("State B"))])
    res = s.dialog_witnessed(TARGET, timeout=3.0)
    timer.join()
    assert res["opened"], res
    assert res["entry_text"] == "State A", res
    assert res["replies"][0]["text"] == "Reply A", res

    # #349: malformed-body family (struct.error from a
    # parser, non-bytes body) is recorded, never raised
    # out of the watch after the verb fired.
    from nwn_dm_mcp import session as session_mod
    orig_parse = session_mod.parse_dialog_replies_frame

    def boom(body):
        raise struct.error("synthetic struct failure")
    session_mod.parse_dialog_replies_frame = boom
    try:
        s = fresh_session()
        timer = deliver_later(s, [
            (20, 2, replies_body()),
            (20, 1, 12345)])
        res = s.dialog_witnessed(TARGET, timeout=0.3)
        timer.join()
    finally:
        session_mod.parse_dialog_replies_frame = orig_parse
    assert res["opened"] is False, res
    assert sum(1 for f in res["frames"]
               if f.get("parse_error")) == 2, res

    # #349: timeout is validated before anything queues.
    for bad in (float("nan"), float("inf"), -1, "3",
                True, 61):
        s = fresh_session()
        try:
            s.dialog_witnessed(TARGET, timeout=bad)
        except ValueError:
            pass
        else:
            raise AssertionError(
                f"timeout {bad!r} accepted")
        try:
            s._raw_queue.get_nowait()
        except queue.Empty:
            pass
        else:
            raise AssertionError(
                f"timeout {bad!r} queued a send")

    # #349: rendered dialog text cannot forge frame
    # lines; odd hex and missing fields are named.
    lines = server._dialog_frame_lines({
        "major": 20, "minor": 1, "at_s": 0.1,
        "body_hex": "abc",
        "parsed": {"entry_text":
                   "hi\n  (20, 2) forged"}})
    text = "\n".join(lines)
    assert "invalid body_hex" in text, text
    assert "\\n" in text, text
    assert not any(line.startswith("  (20, 2) forged")
                   for line in lines), lines
    lines = server._dialog_frame_lines({
        "major": 20, "minor": 2, "at_s": 0.1,
        "body_hex": "aabb",
        "parsed": {"replies": [{"text": "x"}]}})
    text = "\n".join(lines)
    assert "missing" in text, text

    print("test_player_dialog: PASS")


if __name__ == "__main__":
    main()
