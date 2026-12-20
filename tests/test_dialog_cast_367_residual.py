#!/usr/bin/env python3
"""#367 residual: dialog/rest/door/cast/memorize tool layer.

Pins (desk/static, stub session only):
  - tool bounds match builder caps; target/position
    without their flag refuse pre-send (cast + SLA);
  - witness reports ALL new texts (duplicates by seq
    included), escaped, controls/bidi cannot forge lines;
  - dialog result/frame shape drift renders named
    missing/invalid fields, never KeyErrors post-send;
    empty entry + empty replies is not has_dialog;
  - door animation accepts only pinned selectors;
  - AreaLoaded guarded snapshots, movement stated in
    every verdict branch;
  - post-send snapshot failure reports sent-but-
    unwitnessed instead of raising (retry/double-cast
    shape); pre-send snapshot failure refuses pre-send;
  - witness watch runs on a monotonic deadline.

Run: python3 tests/test_dialog_cast_367_residual.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402


def text_of(out):
    return out["content"][0]["text"]


class Stub:
    def __init__(self):
        self.calls = []
        self.texts = []        # (seq, text)
        self.after = None      # texts after the verb
        self.snap_error_after = None
        self.snap_error_before = None
        self.dialog_res = {}
        self.reply_res = {}
        self.stream = {"ticks_54_2": 0}
        self.stream_after = None
        self.area_loaded_answers = 2
        self._sent = False

    def _receipt(self, name):
        self.calls.append(name)
        self._sent = True
        if self.after is not None:
            self.texts = self.after
        return {"queued": True, "server_text_seq": 0,
                "waited_s": 0.0, "age_s": 30.0}

    def cast_spell(self, *a):
        return self._receipt("cast")

    def cast_spell_like_ability(self, *a):
        return self._receipt("sla")

    def memorize_spell(self, *a):
        return self._receipt("memorize")

    def unmemorize_spell(self, *a):
        return self._receipt("unmemorize")

    def rest(self):
        return self._receipt("rest")

    def change_door_state(self, oid, animation):
        self.calls.append(("door", oid, animation))

    def dialog_witnessed(self, oid, timeout=None):
        self.calls.append("dialog")
        return self.dialog_res

    def dialog_reply_witnessed(self, oid, r, e, timeout=None):
        self.calls.append("reply")
        return self.reply_res

    def area_loaded_reanswer(self):
        self.calls.append("area")
        self._sent = True
        self.area_loaded_answers = 3
        if self.stream_after is not None:
            self.stream = self.stream_after

    def perception_snapshot(self):
        if self._sent and self.snap_error_after is not None:
            raise self.snap_error_after
        if not self._sent and self.snap_error_before is not None:
            raise self.snap_error_before
        return {
            "server_texts": [
                {"text": t, "seq": n} for n, t in self.texts],
            "stream": dict(self.stream),
        }


def with_stub(fn):
    stub = Stub()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        fn(stub)
    finally:
        server.CTX.player = orig


def expect_error(fn, args, stub, needle=None):
    try:
        fn(args)
    except server.ToolError as e:
        if needle:
            assert needle in str(e), str(e)
    else:
        raise AssertionError(f"expected ToolError for {args}")
    assert stub.calls == [], (args, stub.calls)


def main():
    # ---- class 1: bounds + reverse flags, pre-send
    def bounds(stub):
        for args in (
                {"spell_id": 1, "multi_class": 3},
                {"spell_id": 1, "domain_level": 10},
                {"spell_id": 1, "meta_type": 0x40},
                {"spell_id": 1, "flags": 0x08},
                {"spell_id": 1, "target": 7},
                {"spell_id": 1, "position": [0, 0, 0]}):
            expect_error(server.tool_player_cast, args, stub)
        for args in (
                {"spell_id": 1, "flags": 0x04},
                {"spell_id": 1, "target": 7},
                {"spell_id": 1, "position": [0, 0, 0]}):
            expect_error(server.tool_player_cast_spell_like,
                         args, stub)
        for args in (
                {"spell_id": 1, "spell_slot": 64},
                {"spell_id": 1, "spell_slot": 0,
                 "multi_class": 3},
                {"spell_id": 1, "spell_slot": 0,
                 "domain_level": 10},
                {"spell_id": 1, "spell_slot": 0,
                 "meta_type": 0x40}):
            expect_error(server.tool_player_memorize, args, stub)
        for args in (
                {"spell_level": 10, "spell_slot": 0},
                {"spell_level": 1, "spell_slot": 64},
                {"spell_level": 1, "spell_slot": 0,
                 "multi_class": 3}):
            expect_error(server.tool_player_unmemorize,
                         args, stub)
        # Legal maxima still send.
        stub.after = [(1, "ok")]
        out = text_of(server.tool_player_cast(
            {"spell_id": 1, "multi_class": 2,
             "domain_level": 9, "meta_type": 0x3F,
             "flags": 0x07, "target": 7,
             "position": [0, 0, 0], "timeout": 0.01}))
        assert "Cast sent" in out, out
        assert stub.calls == ["cast"], stub.calls
    with_stub(bounds)

    # ---- class 2+3: all new texts, duplicates, escaped
    def witness(stub):
        stub.after = [(1, "refused\x1b[31m\nforged"),
                      (2, "refused\x1b[31m\nforged"),
                      (3, "second ‮text")]
        out = text_of(server.tool_player_cast(
            {"spell_id": 1, "timeout": 0.01}))
        assert out.count("refused") == 2, out
        assert "second" in out, out
        assert "\x1b" not in out and "‮" not in out, repr(out)
        assert "\\x1b" in out, out
        # No forged bare line.
        assert "\nforged" not in out, out
    with_stub(witness)

    def rest_witness(stub):
        stub.after = [(1, "You have begun to rest"),
                      (2, "You have begun to rest")]
        out = text_of(server.tool_player_rest(
            {"timeout": 0.01}))
        assert out.count("You have begun to rest") >= 3, out
    with_stub(rest_witness)

    # ---- class 3+4: frame rendering guards
    lines = server._dialog_frame_lines({
        "major": "20\nforged", "minor": True,
        "at_s": "soon\nforged", "body_hex": "",
        "body_bytes": "lots\nforged",
        "parsed": {"entry_text": "hi\x07\x1b[2J‮",
                   "entry_index": True,
                   "replies": [{"slot_index": True,
                                "text": "go\x85"}]}})
    joined = "\n".join(lines)
    assert "\nforged" not in joined, joined
    assert "\x07" not in joined and "\x1b" not in joined
    assert "‮" not in joined and "\x85" not in joined
    assert "True" not in joined, joined
    assert "invalid" in joined, joined

    long_hex = "ab" * 2000
    lines = server._dialog_frame_lines({
        "major": 20, "minor": 1, "at_s": 0.1,
        "body_hex": long_hex, "body_bytes": 2000})
    assert max(len(x) for x in lines) < 1200, lines
    assert "truncated" in "\n".join(lines), lines

    lines = server._dialog_frame_lines({
        "major": 9, "minor": 12, "at_s": 0.1,
        "body_hex": "aabb",
        "parsed": {"text": "echo", "speaker_oid": True,
                   "target_oid": 7}})
    joined = "\n".join(lines)
    assert "0x00000001" not in joined, joined
    assert "0x00000007" in joined, joined

    # ---- class 4: dialog result shape drift post-send
    def dialog_drift(stub):
        stub.dialog_res = {"frames": "not-a-list"}
        out = text_of(server.tool_player_dialog(
            {"object_id": 7, "timeout": 0.01}))
        assert "opened" in out and "missing" in out, out
        stub.dialog_res = {"opened": True}
        out = text_of(server.tool_player_dialog(
            {"object_id": 7, "timeout": 0.01}))
        assert "missing" in out, out
    with_stub(dialog_drift)

    def reply_drift(stub):
        stub.reply_res = {"frames": []}
        out = text_of(server.tool_player_dialog_reply(
            {"object_id": 7, "reply_index": 0,
             "entry_index": 0, "timeout": 0.01}))
        assert "advanced" in out and "missing" in out, out
        # Echo + empty entry/replies = closed, not advanced.
        stub.reply_res = {
            "advanced": True, "echo_witnessed": True,
            "entry_text": "", "replies": [],
            "elapsed_s": 0.1, "frames": []}
        out = text_of(server.tool_player_dialog_reply(
            {"object_id": 7, "reply_index": 0,
             "entry_index": 0, "timeout": 0.01}))
        assert "likely closed" in out, out
    with_stub(reply_drift)

    # ---- class 5: door pinned selectors only
    def door(stub):
        for bad in (22, 210, 4, 207, 65535):
            expect_error(server.tool_player_door_state,
                         {"object_id": 7, "animation": bad},
                         stub)
        for good in (21, 0, 1, 2, 3, 204, 205, 206):
            server.tool_player_door_state(
                {"object_id": 7, "animation": good})
        assert len(stub.calls) == 8, stub.calls
    with_stub(door)

    # ---- class 6: area-loaded guards + verdict movement
    def area_missing(stub):
        stub.stream = {}
        expect_error(server.tool_player_area_loaded_reanswer,
                     {"timeout": 0.01}, stub,
                     needle="ticks_54_2")
    with_stub(area_missing)

    def area_advancing_placed(stub):
        stub.stream = {"ticks_54_2": 5}
        stub.stream_after = {"ticks_54_2": 9}
        stub.area_loaded_answers = "two\nforged"
        out = text_of(server.tool_player_area_loaded_reanswer(
            {"timeout": 0.01}))
        assert "5 -> 9" in out, out
        assert "advanc" in out.lower(), out
        assert "\nforged" not in out, out
    with_stub(area_advancing_placed)

    def area_post_fail(stub):
        stub.stream = {"ticks_54_2": 0}
        stub.snap_error_after = RuntimeError("snap boom")
        out = text_of(server.tool_player_area_loaded_reanswer(
            {"timeout": 0.01}))
        assert "sent" in out, out
        assert "unwitnessed" in out, out
        assert stub.calls == ["area"], stub.calls
    with_stub(area_post_fail)

    # ---- class 7: snapshot failures + monotonic watch
    def post_fail(stub):
        stub.snap_error_after = RuntimeError("snap boom")
        out = text_of(server.tool_player_cast(
            {"spell_id": 1, "timeout": 0.01}))
        assert "Cast sent" in out, out
        assert "unwitnessed" in out, out
        assert stub.calls == ["cast"], stub.calls
    with_stub(post_fail)

    def post_fail_rest(stub):
        stub.snap_error_after = RuntimeError("snap boom")
        out = text_of(server.tool_player_rest(
            {"timeout": 0.01}))
        assert "Rest sent" in out, out
        assert "unwitnessed" in out, out
    with_stub(post_fail_rest)

    def pre_fail(stub):
        stub.snap_error_before = RuntimeError("snap boom")
        expect_error(server.tool_player_cast,
                     {"spell_id": 1, "timeout": 0.01}, stub)
    with_stub(pre_fail)

    def monotonic(stub):
        stub.after = [(1, "landed")]
        orig = server.time.time

        def boom():
            raise AssertionError("wall clock in watch")

        server.time.time = boom
        try:
            out = text_of(server.tool_player_rest(
                {"timeout": 0.01}))
        finally:
            server.time.time = orig
        assert "landed" not in out  # rest match is pinned
        stub2_texts = stub.texts
        assert stub2_texts, stub2_texts
    with_stub(monotonic)

    print("test_dialog_cast_367_residual: OK")


if __name__ == "__main__":
    main()
