#!/usr/bin/env python3
"""player_dialog tool test: the Dialog (6, 0x08) verb
(INTERACT.md pass 15).

Pins the bound-pair contract (#349): only a parsed
(20,1) entry + (20,2) replies pair bound to this
target/seat counts as opened; a lone bound frame is
partial, unbound/parse_error/unknown frames are
reported and never count, baseline kinds
((5,1)/(54,2)/(22,0)) and pre-send/stale traffic never
witness this send, and opened=False is an honest
no-open, not proof of failure. Tool render, guard
matrices, golden queue bytes, full result tuples,
binding/pairing matrix, timing windows, and render
shape-drift branches are pinned exactly.

Audit fix (#527): every verdict goes through check()
with an explicit counter (PASS survives python3 -O,
AST no-bare-assert self-check), stub carries the full
real 11-key result shape, exact rendered text instead
of substrings, kinds dict rendered with counts,
golden wire bytes with the queue drained in every
session leg.

Run: python3 tests/test_player_dialog.py
"""
import ast
import math
import os
import queue
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))),
    "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


TARGET = 0x4DD3
OWN_WIRE = 0xFFFFFFF5
OTHER_WIRE = 0xFFFFFFF0
# Golden (6,0x08) wire bytes for TARGET, hand-derived:
# p, 06, 08, u32 len 11, u32 oid, trailing zero.
GOLDEN = bytes.fromhex("7006080b000000d34d000000")
TIMEOUT_MSG = ("timeout must be a finite number of "
               "seconds >= 0 and <= 60")
HEAD = (
    "Dialog sent on the player session (wire message "
    "6/08, target object 0x00004dd3). Dialog is the "
    "creature-talk verb: Use on a creature completes "
    "silently and never opens its conversation "
    "(INTERACT.md pass 15; Celie probe 2026-12-08).")
CHOOSE = (
    "Choose a reply with player_dialog_reply - "
    "reply_index is the index in the entry's FULL "
    "RepliesList, read straight from the (20,2) "
    "frame's per-reply x (its own slot index, "
    "pinned 2026-12-08), not the visible "
    "position (pass 18).")


def entry_body(text="Hello.", target=TARGET,
               speaker=OWN_WIRE, target2=None,
               tail=b"\x80"):
    raw = text.encode()
    if target2 is None:
        target2 = target
    return (struct.pack(
        "<III", target | 0x80000000,
        target2 | 0x80000000, speaker)
        + struct.pack("<I", len(raw)) + raw + tail)


def replies_body(entry=0, player=OWN_WIRE,
                 replies=((0, "Hi."),), gated=(),
                 tail=b"\x40"):
    out = struct.pack("<IIII", entry, player,
                      len(replies), len(gated))
    for slot, text in list(replies) + list(gated):
        raw = text.encode()
        out += (struct.pack("<I", len(raw)) + raw
                + struct.pack("<I", slot))
    return out + tail


def parsed_entry(text="Hello.", target=TARGET,
                 speaker=OWN_WIRE):
    return {"entry_text": text,
            "target_oid": target | 0x80000000,
            "player_oid": speaker}


def parsed_replies(entry=0, player=OWN_WIRE,
                   replies=((0, "Hi."),), gated=(),
                   tail=0x40):
    return {
        "entry_index": entry, "player_oid": player,
        "replies": [{"slot_index": s, "text": t}
                    for s, t in replies],
        "gated": len(gated),
        "gated_replies": [{"slot_index": s, "text": t}
                          for s, t in gated],
        "tail_byte": tail}


def frame(major, minor, body, parsed=None, bound="absent",
          parse_error=None):
    f = {"major": major, "minor": minor,
         "body_hex": body.hex() if isinstance(
             body, (bytes, bytearray)) else "",
         "body_bytes": len(body) if isinstance(
             body, (bytes, bytearray)) else None}
    if parsed is not None:
        f["parsed"] = parsed
    if bound != "absent":
        f["bound"] = bound
    if parse_error is not None:
        f["parse_error"] = parse_error
    return f


def strip_at(frames):
    return [{k: v for k, v in f.items() if k != "at_s"}
            for f in frames]


def check_result(res, label, opened, partial,
                 entry_text, replies, frames, kinds,
                 frame_kinds, baseline_kinds,
                 unbound=0, truncated=0,
                 elapsed=(0.0, 3.5)):
    check_eq(sorted(res.keys()),
             ["baseline_kinds", "elapsed_s",
              "entry_text", "frame_kinds", "frames",
              "kinds", "opened", "partial", "replies",
              "truncated_frames", "unbound_count"],
             label + " keys")
    check_eq(
        (res["opened"], res["partial"],
         res["entry_text"], res["replies"],
         res["kinds"], res["frame_kinds"],
         res["baseline_kinds"], res["unbound_count"],
         res["truncated_frames"]),
        (opened, partial, entry_text, replies, kinds,
         frame_kinds, baseline_kinds, unbound,
         truncated),
        label + " tuple")
    check_eq(strip_at(res["frames"]), frames,
             label + " frames")
    for f in res["frames"]:
        check(isinstance(f["at_s"], (int, float))
              and not isinstance(f["at_s"], bool)
              and -0.01 <= f["at_s"] <= elapsed[1],
              label + " at_s %r" % (f,))
    check(elapsed[0] <= res["elapsed_s"] <= elapsed[1],
          label + " elapsed %r" % (res["elapsed_s"],))


def drain_golden(s, label, golden=GOLDEN):
    sent = s._raw_queue.get_nowait()
    check_eq(sent, golden, label + " golden queue bytes")
    try:
        extra = s._raw_queue.get_nowait()
    except queue.Empty:
        extra = None
    check_eq(extra, None, label + " queue drained empty")


def fresh_session(own=None):
    s = PlayerSession()
    s.state = "in-world"
    if own is not None:
        s._own_object_id = lambda: own
    return s


def run_dialog(events, label, timeout=0.35, delay=0.05,
               pre=(), target=TARGET, own=None,
               golden=GOLDEN, stamps=None):
    """Deliver events (major, minor, body) after delay;
    stamps optionally overrides each event at-offset."""
    s = fresh_session(own=own)
    for major, minor, body in pre:
        s.message_events.append({
            "major": major, "minor": minor,
            "body": body, "at": time.time()})

    def deliver():
        time.sleep(delay)
        for i, (major, minor, body) in enumerate(events):
            at = time.time()
            if stamps is not None and stamps[i] is not None:
                at += stamps[i]
            s.message_events.append({
                "major": major, "minor": minor,
                "body": body, "at": at})

    timer = threading.Thread(target=deliver)
    timer.start()
    res = s.dialog_witnessed(target, timeout=timeout)
    timer.join()
    drain_golden(s, label, golden)
    return res


class StubPlayer:
    """Full real 11-key dialog_witnessed shape."""

    def __init__(self):
        self.calls = []
        self.error = None
        self.result = {
            "opened": True, "partial": False,
            "entry_text": "Hello.",
            "replies": [{"slot_index": 0, "text": "Hi."}],
            "frames": [
                {"major": 20, "minor": 1, "at_s": 0.1,
                 "body_hex": "aabbccdd", "body_bytes": 4,
                 "bound": True,
                 "parsed": {"entry_text": "Hello.",
                            "target_oid": 0x80004DD3,
                            "player_oid": OWN_WIRE}},
                {"major": 20, "minor": 2, "at_s": 0.12,
                 "body_hex": "11223344", "body_bytes": 4,
                 "bound": True,
                 "parsed": {
                     "entry_index": 0,
                     "player_oid": OWN_WIRE,
                     "replies": [{"slot_index": 0,
                                  "text": "Hi."}],
                     "gated": 0, "gated_replies": [],
                     "tail_byte": 0x40}}],
            "kinds": {"5,1": 3, "20,1": 1, "20,2": 1},
            "frame_kinds": {"20,1": 1, "20,2": 1},
            "baseline_kinds": {"5,1": 3},
            "unbound_count": 0, "truncated_frames": 0,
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


def tool_text(stub, args):
    out = server.tool_player_dialog(args)
    check_eq(sorted(out.keys()), ["content", "isError"],
             "tool envelope keys")
    check_eq(out["isError"], False, "tool not error")
    check_eq(len(out["content"]), 1, "tool content len")
    check_eq(out["content"][0]["type"], "text",
             "tool content type")
    return out["content"][0]["text"]


def expect_tool_error(args, want_msg, label):
    def fn(stub):
        try:
            server.tool_player_dialog(args)
        except server.ToolError as exc:
            check_eq(str(exc), want_msg, label)
        else:
            raise AssertionError(
                "check failed: %s accepted" % label)
        check_eq(stub.calls, [], label + " stub untouched")
    with_stub(fn)


def main():
    # AST self-check: no bare assert verdicts anywhere.
    with open(os.path.realpath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(bare, [], "no bare assert nodes")

    # Registry: handler identity + exact schema.
    entry = server._TOOL_MAP["player_dialog"]
    check(entry["handler"] is server.tool_player_dialog,
          "registry handler identity")
    check_eq(entry["inputSchema"],
             {"type": "object",
              "properties": {
                  "object_id": {"type": "integer"},
                  "timeout": {"type": "number"}},
              "required": ["object_id"]},
             "registry schema")

    # --- Tool legs, exact rendered text ---
    def t_opened(stub):
        text = tool_text(stub, {"object_id": TARGET})
        check_eq(stub.calls, [(TARGET, 6.0)],
                 "opened stub call")
        check_eq(text, "\n".join([
            HEAD,
            "Conversation traffic arrived within 0.2 s: "
            "2 non-baseline frame(s).",
            "  (20, 1) at +0.1 s, 4 bytes: aabbccdd",
            "    entry: Hello.",
            "  (20, 2) at +0.12 s, 4 bytes: 11223344",
            "    replies for entry 0 (slot_index = "
            "full-RepliesList index):",
            "      [0] Hi.",
            CHOOSE]), "opened exact text")
    with_stub(t_opened)

    def t_no_open(stub):
        stub.result = {
            "opened": False, "partial": False,
            "entry_text": None, "replies": None,
            "frames": [],
            "kinds": {"5,1": 9, "22,0": 1},
            "frame_kinds": {},
            "baseline_kinds": {"5,1": 9, "22,0": 1},
            "unbound_count": 0, "truncated_frames": 0,
            "elapsed_s": 0.5}
        text = tool_text(
            stub, {"object_id": TARGET, "timeout": 0.5})
        check_eq(stub.calls, [(TARGET, 0.5)],
                 "no-open stub call")
        check_eq(text, "\n".join([
            HEAD,
            "No conversation opened within 0.5 s (new "
            "message kinds: 5,1 x9, 22,0 x1). That is "
            "not proof the send failed - it queues on "
            "the hold loop; check the object id is a "
            "live, in-range, dialog-bearing creature "
            "and retry. (The verb itself is "
            "live-proven: Celie opened 0.06 s after "
            "the send, 2026-12-08.)"]),
            "no-open exact text kinds dict counts")
    with_stub(t_no_open)

    def t_partial_truncated(stub):
        stub.result["partial"] = True
        stub.result["truncated_frames"] = 2
        text = tool_text(stub, {"object_id": TARGET})
        lines = text.split("\n")
        check_eq(lines[2],
                 "Partial witness: a bound entry or "
                 "replies frame arrived without its "
                 "pair; that is not a complete "
                 "open/advance.", "partial tail line")
        check_eq(lines[-2],
                 "2 further frame(s) truncated from "
                 "this result.", "truncated tail line")
        check_eq(lines[-1], CHOOSE, "choose last")
    with_stub(t_partial_truncated)

    # Shape drift: opened/frames/kinds/elapsed.
    def drift(mutate, want_lines, label, opened=True):
        def fn(stub):
            mutate(stub.result)
            text = tool_text(
                stub, {"object_id": TARGET,
                       "timeout": 0.5})
            check_eq(text, "\n".join([HEAD] + want_lines),
                     label)
        with_stub(fn)

    drift(lambda r: r.pop("opened"),
          ["Result missing/invalid 'opened' field; the "
           "dialog was already sent - do not retry "
           "blindly, witness state first.",
           "  (20, 1) at +0.1 s, 4 bytes: aabbccdd",
           "    entry: Hello.",
           "  (20, 2) at +0.12 s, 4 bytes: 11223344",
           "    replies for entry 0 (slot_index = "
           "full-RepliesList index):",
           "      [0] Hi."],
          "missing opened drift")
    drift(lambda r: r.update(opened="yes", frames=None),
          ["Result missing/invalid 'opened' field; the "
           "dialog was already sent - do not retry "
           "blindly, witness state first.",
           "Result missing 'frames' field; the dialog "
           "was already sent - do not retry blindly."],
          "invalid opened + missing frames drift")
    drift(lambda r: r.update(frames="nope"),
          ["Conversation traffic arrived within 0.2 s: "
           "0 non-baseline frame(s).",
           "Result 'frames' field invalid (str); the "
           "dialog was already sent - do not retry "
           "blindly.",
           CHOOSE],
          "invalid frames drift")
    drift(lambda r: r.pop("elapsed_s"),
          ["Conversation traffic arrived within "
           "<missing/invalid elapsed_s> s: 2 "
           "non-baseline frame(s).",
           "  (20, 1) at +0.1 s, 4 bytes: aabbccdd",
           "    entry: Hello.",
           "  (20, 2) at +0.12 s, 4 bytes: 11223344",
           "    replies for entry 0 (slot_index = "
           "full-RepliesList index):",
           "      [0] Hi.",
           CHOOSE],
          "missing elapsed drift")

    def no_open_drift(kinds_marker, kinds_txt, label):
        def fn(stub):
            stub.result.update(opened=False, frames=[])
            if kinds_marker == "missing":
                stub.result.pop("kinds")
            else:
                stub.result["kinds"] = kinds_marker
            text = tool_text(
                stub, {"object_id": TARGET,
                       "timeout": 0.5})
            check(("new message kinds: %s)" % kinds_txt)
                  in text, label + " " + text)
        with_stub(fn)

    no_open_drift("missing", "missing 'kinds' field",
                  "kinds missing")
    no_open_drift({}, "none", "kinds empty dict")
    no_open_drift("5,1", "invalid 'kinds' field",
                  "kinds string invalid")
    no_open_drift({"5,1": "nine"},
                  "invalid 'kinds' field",
                  "kinds count invalid")
    no_open_drift({"5,1": True},
                  "invalid 'kinds' field",
                  "kinds bool count invalid")
    no_open_drift(["5,1", "22,0"], "5,1, 22,0",
                  "kinds legacy list")

    def t_non_dict_result(stub):
        stub.result = ["opened"]
        text = tool_text(stub, {"object_id": TARGET})
        check_eq(text, "\n".join([
            HEAD,
            "Result missing/invalid 'opened' field; "
            "the dialog was already sent - do not "
            "retry blindly, witness state first.",
            "Result record malformed (list); the "
            "dialog was already sent - do not retry "
            "blindly, witness state first."]),
            "non-dict result drift")
    with_stub(t_non_dict_result)

    # Guard matrix: object_id shapes, exact messages.
    oid_msg = ("player_dialog needs integer "
               "'object_id' - the target game object "
               "id (perception stream/roster, or DM "
               "inspect)")
    for args, msg, label in [
            ({}, oid_msg, "oid missing"),
            ({"object_id": "nope"}, oid_msg, "oid string"),
            ({"object_id": None}, oid_msg, "oid none"),
            ({"object_id": True},
             "player_dialog needs integer 'object_id', "
             "got True - a bool/float oid would "
             "silently target a different object",
             "oid bool"),
            ({"object_id": 1.9},
             "player_dialog needs integer 'object_id', "
             "got 1.9 - a bool/float oid would "
             "silently target a different object",
             "oid float"),
            ({"object_id": 0},
             "player_dialog 'object_id' must be a "
             "positive 32-bit object id, got 0 - "
             "0/negative/over-range oids mask to a "
             "different object on the wire", "oid zero"),
            ({"object_id": -1},
             "player_dialog 'object_id' must be a "
             "positive 32-bit object id, got -1 - "
             "0/negative/over-range oids mask to a "
             "different object on the wire",
             "oid negative"),
            ({"object_id": 0x100000000},
             "player_dialog 'object_id' must be a "
             "positive 32-bit object id, got "
             "4294967296 - 0/negative/over-range oids "
             "mask to a different object on the wire",
             "oid over 32-bit")]:
        expect_tool_error(args, msg, label)

    # Guard matrix: timeout shapes at tool layer.
    for bad in (True, float("nan"), float("inf"), -1,
                61, "soon"):
        expect_tool_error(
            {"object_id": TARGET, "timeout": bad},
            "player_dialog timeout must be a finite "
            "number of seconds >= 0 and <= 60, got %r"
            % (bad,), "tool timeout %r" % (bad,))

    # Session refusal / ValueError surface exactly.
    for err in (SessionError("not in world"),
                ValueError("bad oid downstream")):
        def fn(stub, err=err):
            stub.error = err
            try:
                server.tool_player_dialog(
                    {"object_id": TARGET})
            except server.ToolError as exc:
                check_eq(str(exc), str(err),
                         "refusal exact %r" % (err,))
            else:
                raise AssertionError(
                    "check failed: refusal swallowed")
        with_stub(fn)

    # --- Session legs ---
    eb, rb = entry_body(), replies_body()
    # Opened: baseline traffic + bound pair, exact tuple.
    res = run_dialog([
        (5, 1, b"\x00" * 7), (54, 2, b"\x00" * 7),
        (22, 0, b"\xe6\x4d\x00\x80\x2a\x00\x61"),
        (20, 1, eb), (20, 2, rb)], "opened")
    check_result(
        res, "opened", True, False, "Hello.",
        [{"slot_index": 0, "text": "Hi."}],
        [frame(20, 1, eb, parsed_entry(), True),
         frame(20, 2, rb, parsed_replies(), True)],
        {"5,1": 1, "54,2": 1, "22,0": 1,
         "20,1": 1, "20,2": 1},
        {"20,1": 1, "20,2": 1},
        {"5,1": 1, "54,2": 1, "22,0": 1},
        elapsed=(0.3, 0.75))

    # Baseline only: honest no-open, full timeout waited.
    b22 = b"\xe6\x4d\x00\x80\x2a\x00\x61"
    res = run_dialog([(22, 0, b22)], "baseline-only",
                     timeout=0.3)
    check_result(res, "baseline-only", False, False,
                 None, None, [], {"22,0": 1}, {},
                 {"22,0": 1}, elapsed=(0.28, 0.6))

    # Unknown minor + parse failures, exact errors.
    res = run_dialog([
        (20, 9, b"\x00" * 8),
        (20, 1, b"\xde\xad\xbe\xef"),
        (20, 2, b"\xca\xfe")], "parse-failures",
        timeout=0.3)
    check_result(
        res, "parse-failures", False, False, None, None,
        [frame(20, 9, b"\x00" * 8),
         frame(20, 1, b"\xde\xad\xbe\xef",
               parse_error="ValueError: dialog entry "
               "frame too short: 4 bytes"),
         frame(20, 2, b"\xca\xfe",
               parse_error="ValueError: dialog "
               "replies frame too short: 2 bytes")],
        {"20,9": 1, "20,1": 1, "20,2": 1},
        {"20,9": 1, "20,1": 1, "20,2": 1}, {},
        elapsed=(0.28, 0.6))

    # Header-slot target mismatch: parser refusal leg.
    bad_eb = entry_body(target2=0x1234)
    res = run_dialog([(20, 1, bad_eb), (20, 2, rb)],
                     "header-mismatch", timeout=0.3)
    check_result(
        res, "header-mismatch", False, True, None,
        [{"slot_index": 0, "text": "Hi."}],
        [frame(20, 1, bad_eb,
               parse_error="ValueError: dialog entry "
               "header target oids differ"),
         frame(20, 2, rb, parsed_replies(), None)],
        {"20,1": 1, "20,2": 1},
        {"20,1": 1, "20,2": 1}, {},
        elapsed=(0.28, 0.6))

    # Pre-send census pair never witnesses; an equal
    # copy delivered after the mark does (identity,
    # not equality, is the baseline exclusion).
    res = run_dialog([], "pre-existing", timeout=0.25,
                     pre=[(20, 1, eb), (20, 2, rb)])
    check_result(res, "pre-existing", False, False,
                 None, None, [], {}, {}, {},
                 elapsed=(0.23, 0.55))
    res = run_dialog([(20, 1, eb), (20, 2, rb)],
                     "equal-copy", timeout=0.35,
                     pre=[(20, 1, eb), (20, 2, rb)])
    check_eq((res["opened"], res["kinds"]),
             (True, {"20,1": 1, "20,2": 1}),
             "equal copy after mark opens")

    # Stale-stamped pair never witnesses.
    res = run_dialog([(20, 1, eb), (20, 2, rb)],
                     "stale", timeout=0.3,
                     stamps=[-60, -60])
    check_result(res, "stale", False, False, None, None,
                 [], {}, {}, {}, elapsed=(0.28, 0.6))

    # Unbound entry target; replies pend unbound-unknown.
    wrong_eb = entry_body(target=0x1234)
    res = run_dialog([(20, 1, wrong_eb), (20, 2, rb)],
                     "unbound-target", timeout=0.3)
    check_result(
        res, "unbound-target", False, True, None,
        [{"slot_index": 0, "text": "Hi."}],
        [frame(20, 1, wrong_eb,
               parsed_entry(target=0x1234), False),
         frame(20, 2, rb, parsed_replies(), None)],
        {"20,1": 1, "20,2": 1},
        {"20,1": 1, "20,2": 1}, {}, unbound=1,
        elapsed=(0.28, 0.6))

    # Replies player mismatch against entry player.
    wrong_rb = replies_body(player=OTHER_WIRE)
    res = run_dialog([(20, 1, eb), (20, 2, wrong_rb)],
                     "replies-player-mismatch",
                     timeout=0.3)
    check_result(
        res, "replies-player-mismatch", False, True,
        "Hello.", None,
        [frame(20, 1, eb, parsed_entry(), True),
         frame(20, 2, wrong_rb,
               parsed_replies(player=OTHER_WIRE), False)],
        {"20,1": 1, "20,2": 1},
        {"20,1": 1, "20,2": 1}, {}, unbound=1,
        elapsed=(0.28, 0.6))

    # Entry player vs known own oid: both unbound.
    other_eb = entry_body(speaker=OTHER_WIRE)
    res = run_dialog(
        [(20, 1, other_eb), (20, 2, wrong_rb)],
        "own-mismatch", timeout=0.3,
        own=OWN_WIRE & 0x7FFFFFFF)
    check_result(
        res, "own-mismatch", False, False, None, None,
        [frame(20, 1, other_eb,
               parsed_entry(speaker=OTHER_WIRE), False),
         frame(20, 2, wrong_rb,
               parsed_replies(player=OTHER_WIRE), False)],
        {"20,1": 1, "20,2": 1},
        {"20,1": 1, "20,2": 1}, {}, unbound=2,
        elapsed=(0.28, 0.6))

    # Replies-before-entry pairing.
    res = run_dialog([(20, 2, rb), (20, 1, eb)],
                     "replies-first", timeout=0.35)
    check_result(
        res, "replies-first", True, False, "Hello.",
        [{"slot_index": 0, "text": "Hi."}],
        [frame(20, 2, rb, parsed_replies(), None),
         frame(20, 1, eb, parsed_entry(), True)],
        {"20,2": 1, "20,1": 1},
        {"20,2": 1, "20,1": 1}, {},
        elapsed=(0.3, 0.75))

    # High-bit target form binds and queues golden.
    hi_golden = bytes.fromhex(
        "7006080b000000d34d008000")
    res = run_dialog(
        [(20, 1, eb), (20, 2, rb)], "high-bit-target",
        timeout=0.35, target=TARGET | 0x80000000,
        golden=hi_golden)
    check_eq(res["opened"], True, "high-bit opens")

    # Matched-state summary: second entry after the
    # pair does not steal entry_text/replies.
    ea, eb2 = entry_body("State A"), entry_body("State B")
    ra = replies_body(replies=((0, "Reply A"),))
    res = run_dialog(
        [(20, 1, ea), (20, 2, ra), (20, 1, eb2)],
        "matched-state", timeout=0.4)
    # partial stays True: the trailing lone entry B
    # is a pending pair half even though A opened.
    check_result(
        res, "matched-state", True, True, "State A",
        [{"slot_index": 0, "text": "Reply A"}],
        [frame(20, 1, ea, parsed_entry("State A"), True),
         frame(20, 2, ra,
               parsed_replies(replies=((0, "Reply A"),)),
               True),
         frame(20, 1, eb2, parsed_entry("State B"),
               True)],
        {"20,1": 2, "20,2": 1},
        {"20,1": 2, "20,2": 1}, {},
        elapsed=(0.35, 0.8))

    # Gated + multi-reply + non-zero slots + entry idx.
    grb = replies_body(
        entry=3, replies=((2, "Two"), (5, "Five")),
        gated=((7, "Gated"),))
    res = run_dialog([(20, 1, eb), (20, 2, grb)],
                     "gated-multi", timeout=0.35)
    check_result(
        res, "gated-multi", True, False, "Hello.",
        [{"slot_index": 2, "text": "Two"},
         {"slot_index": 5, "text": "Five"}],
        [frame(20, 1, eb, parsed_entry(), True),
         frame(20, 2, grb,
               parsed_replies(
                   entry=3,
                   replies=((2, "Two"), (5, "Five")),
                   gated=((7, "Gated"),)), True)],
        {"20,1": 1, "20,2": 1},
        {"20,1": 1, "20,2": 1}, {},
        elapsed=(0.3, 0.75))

    # Empty entry text + non-ASCII both sides.
    ueb = entry_body("")
    urb = replies_body(replies=((3, "Oui café"),))
    res = run_dialog([(20, 1, ueb), (20, 2, urb)],
                     "empty-nonascii", timeout=0.35)
    check_eq((res["opened"], res["entry_text"],
              res["replies"]),
             (True, "",
              [{"slot_index": 3, "text": "Oui café"}]),
             "empty entry non-ascii reply")
    neb = entry_body("Café ☕")
    res = run_dialog([(20, 1, neb), (20, 2, rb)],
                     "nonascii-entry", timeout=0.35)
    check_eq((res["opened"], res["entry_text"]),
             (True, "Café ☕"), "non-ascii entry")

    # Lone entry partial; lone replies partial.
    res = run_dialog([(20, 1, eb)], "partial-entry",
                     timeout=0.3)
    check_result(
        res, "partial-entry", False, True, "Hello.",
        None,
        [frame(20, 1, eb, parsed_entry(), True)],
        {"20,1": 1}, {"20,1": 1}, {},
        elapsed=(0.28, 0.6))
    res = run_dialog([(20, 2, rb)], "partial-replies",
                     timeout=0.3)
    check_result(
        res, "partial-replies", False, True, None,
        [{"slot_index": 0, "text": "Hi."}],
        [frame(20, 2, rb, parsed_replies(), None)],
        {"20,2": 1}, {"20,2": 1}, {},
        elapsed=(0.28, 0.6))

    # Malformed family: parser struct.error + non-bytes.
    from nwn_dm_mcp import session as session_mod
    orig_parse = session_mod.parse_dialog_replies_frame

    def boom(body):
        raise struct.error("synthetic struct failure")

    session_mod.parse_dialog_replies_frame = boom
    try:
        res = run_dialog(
            [(20, 2, rb), (20, 1, 12345)],
            "malformed-family", timeout=0.3)
    finally:
        session_mod.parse_dialog_replies_frame = orig_parse
    check_result(
        res, "malformed-family", False, False, None,
        None,
        [frame(20, 2, rb,
               parse_error="error: synthetic struct "
               "failure"),
         frame(20, 1, 12345,
               parse_error="TypeError: dialog frame "
               "body is not bytes: int")],
        {"20,2": 1, "20,1": 1},
        {"20,2": 1, "20,1": 1}, {},
        elapsed=(0.28, 0.6))

    # Frame cap: 130 unknown frames, 128 stored.
    res = run_dialog([(20, 9, b"\x00" * 8)] * 130,
                     "frame-cap", timeout=0.3)
    check_eq((len(res["frames"]), res["truncated_frames"],
              res["kinds"], res["frame_kinds"],
              res["opened"]),
             (128, 2, {"20,9": 130}, {"20,9": 130},
              False), "frame cap exact")

    # Body cap: oversized unknown frame truncated named.
    big = b"\xab" * 5000
    res = run_dialog([(20, 9, big)], "body-cap",
                     timeout=0.3)
    bf = res["frames"][0]
    check_eq((bf["body_bytes"], bf["body_truncated"],
              len(bf["body_hex"])),
             (5000, True, 8192), "body cap exact")

    # Timing: opened returns on grace, not full timeout;
    # grace collects paired traffic after the pair.
    s = fresh_session()

    def deliver_grace():
        time.sleep(0.05)
        for major, minor, body in (
                (20, 1, eb), (20, 2, rb)):
            s.message_events.append({
                "major": major, "minor": minor,
                "body": body, "at": time.time()})
        time.sleep(0.25)
        s.message_events.append({
            "major": 20, "minor": 9,
            "body": b"\x00" * 8, "at": time.time()})

    timer = threading.Thread(target=deliver_grace)
    timer.start()
    res = s.dialog_witnessed(TARGET, timeout=3.0)
    timer.join()
    drain_golden(s, "grace")
    check_eq((res["opened"], res["frame_kinds"]),
             (True, {"20,1": 1, "20,2": 1, "20,9": 1}),
             "grace collects paired traffic")
    check(0.7 <= res["elapsed_s"] <= 1.4,
          "grace elapsed %r" % (res["elapsed_s"],))

    # Frame after deadline never witnesses.
    res = run_dialog([(20, 1, eb), (20, 2, rb)],
                     "after-deadline", timeout=0.2,
                     delay=0.4)
    check_eq((res["opened"], res["frames"],
              res["kinds"]),
             (False, [], {}), "after deadline excluded")
    check(0.18 <= res["elapsed_s"] <= 0.45,
          "deadline elapsed %r" % (res["elapsed_s"],))

    # Timeout validation: exact message, nothing queued;
    # valid boundaries 0 and 60 exercised.
    for bad in (float("nan"), float("inf"),
                float("-inf"), -1, -0.0001, "3", True,
                61, 60.0001, None):
        s = fresh_session()
        try:
            s.dialog_witnessed(TARGET, timeout=bad)
        except ValueError as exc:
            check_eq(str(exc), TIMEOUT_MSG,
                     "session timeout %r" % (bad,))
        else:
            raise AssertionError(
                "check failed: timeout %r accepted"
                % (bad,))
        check_eq(s._raw_queue.qsize(), 0,
                 "timeout %r queued nothing" % (bad,))
    s = fresh_session()
    res = s.dialog_witnessed(TARGET, timeout=0)
    drain_golden(s, "timeout-zero")
    check_eq((res["opened"], res["frames"]),
             (False, []), "timeout zero check once")
    check(res["elapsed_s"] <= 0.2,
          "timeout zero elapsed %r" % (res["elapsed_s"],))
    res = run_dialog([(20, 1, eb), (20, 2, rb)],
                     "timeout-sixty", timeout=60)
    check_eq(res["opened"], True, "timeout 60 valid")
    check(res["elapsed_s"] <= 1.4,
          "timeout 60 grace return %r"
          % (res["elapsed_s"],))

    # Session object_id validation, exact messages.
    for bad in (True, 1.9, "19923", -2, 0x100000000,
                None):
        s = fresh_session()
        try:
            s.dialog_witnessed(bad, timeout=0.1)
        except ValueError as exc:
            check_eq(
                str(exc),
                "object_id must be an object id "
                "-1..4294967295, got %r" % (bad,),
                "session oid %r" % (bad,))
        else:
            raise AssertionError(
                "check failed: oid %r accepted" % (bad,))
        check_eq(s._raw_queue.qsize(), 0,
                 "oid %r queued nothing" % (bad,))
    # Builder-legal boundary oids queue golden bytes
    # (tool layer refuses these; session builder does
    # not mask them to another object).
    for oid, golden in (
            (-1, bytes.fromhex(
                "7006080b000000ffffffff00")),
            (0, bytes.fromhex(
                "7006080b0000000000000000"))):
        s = fresh_session()
        res = s.dialog_witnessed(oid, timeout=0)
        drain_golden(s, "oid boundary %r" % (oid,),
                     golden)
        check_eq(res["opened"], False,
                 "oid boundary no-open %r" % (oid,))

    # Not-in-world refusal, exact, nothing queued.
    s = PlayerSession()
    try:
        s.dialog_witnessed(TARGET, timeout=0.1)
    except SessionError as exc:
        check("cannot start a dialog while session is "
              in str(exc), "not in world %r" % (exc,))
    else:
        raise AssertionError(
            "check failed: not-in-world accepted")
    check_eq(s._raw_queue.qsize(), 0,
             "not in world queued nothing")

    # --- Render helper exact line lists ---
    fl = server._dialog_frame_lines
    check_eq(fl({"major": 20, "minor": 1, "at_s": 0.1,
                 "body_hex": "aabb", "body_bytes": 2,
                 "bound": True,
                 "parsed": {"entry_text": "Hello."}}),
             ["  (20, 1) at +0.1 s, 2 bytes: aabb",
              "    entry: Hello."], "render entry exact")
    check_eq(fl({"major": 20, "minor": 2, "at_s": 0.1,
                 "body_hex": "aabb", "body_bytes": 2,
                 "parsed": {"entry_index": 3,
                            "replies": [
                                {"slot_index": 2,
                                 "text": "Two"}]}}),
             ["  (20, 2) at +0.1 s, 2 bytes: aabb",
              "    replies for entry 3 (slot_index = "
              "full-RepliesList index):",
              "      [2] Two"], "render replies exact")
    check_eq(fl({"major": 9, "minor": 12, "at_s": 0.1,
                 "body_hex": "aabb", "body_bytes": 2,
                 "parsed": {"text": "Bye",
                            "speaker_oid": OWN_WIRE,
                            "target_oid": 0x80004DD3}}),
             ["  (9, 12) at +0.1 s, 2 bytes: aabb",
              "    echo: Bye (speaker 0xfffffff5, "
              "target 0x80004dd3)"], "render echo exact")
    check_eq(fl({"major": 20, "minor": 1, "at_s": 0.1,
                 "body_hex": "aabb", "body_bytes": 2,
                 "bound": False,
                 "parse_error": "ValueError: nope"}),
             ["  (20, 1) at +0.1 s, 2 bytes: aabb",
              "    unbound: identity does not match "
              "this dialog target/seat; not counted",
              "    parse_error: ValueError: nope"],
             "render unbound+parse_error exact")
    check_eq(fl("junk"),
             ["  <malformed frame record: " + chr(39) + "junk" + chr(39) + ">"],
             "render non-dict frame")
    check_eq(fl({"major": 20, "minor": 1, "at_s": 0.1,
                 "body_hex": "aabb", "body_bytes": 2,
                 "parsed": "junk"}),
             ["  (20, 1) at +0.1 s, 2 bytes: aabb",
              "    parsed: <malformed parsed record>"],
             "render non-dict parsed")
    check_eq(fl({"major": 20, "minor": 2, "at_s": 0.1,
                 "body_hex": "aabb", "body_bytes": 2,
                 "parsed": {"entry_index": 0,
                            "replies": "junk"}}),
             ["  (20, 2) at +0.1 s, 2 bytes: aabb",
              "    replies for entry 0 (slot_index = "
              "full-RepliesList index):",
              "      <missing replies list>"],
             "render replies non-list")
    check_eq(fl({"major": 20, "minor": 2, "at_s": 0.1,
                 "body_hex": "aabb", "body_bytes": 2,
                 "parsed": {"entry_index": 0,
                            "replies": ["junk",
                                        {"text": "x"},
                                        {"slot_index": 1}]}}),
             ["  (20, 2) at +0.1 s, 2 bytes: aabb",
              "    replies for entry 0 (slot_index = "
              "full-RepliesList index):",
              "      <malformed reply record>",
              "      [<missing>] x",
              "      [1] <missing>"],
             "render reply drift exact")
    # Forged-line escaping, odd hex named.
    check_eq(fl({"major": 20, "minor": 1, "at_s": 0.1,
                 "body_hex": "abc",
                 "parsed": {"entry_text":
                            "hi\n  (20, 2) forged"}}),
             ["  (20, 1) at +0.1 s, invalid "
              "body_hex/body_bytes: abc",
              "    entry: hi\\n  (20, 2) forged"],
             "render forged entry escaped")
    # Hex cap, truncated size, invalid fields.
    long_hex = "ab" * 300
    lines = fl({"major": 20, "minor": 9, "at_s": "soon",
                "body_hex": long_hex, "body_bytes": 300})
    check_eq(lines,
             ["  (20, 9) at +<invalid> s, 300 bytes: "
              + long_hex[:512]
              + "...<truncated, 600 hex chars total>"],
             "render hex cap + invalid at_s")
    check_eq(fl({"major": 20, "minor": 9, "at_s": 0.1,
                 "body_hex": "aabb", "body_bytes": 5000,
                 "body_truncated": True}),
             ["  (20, 9) at +0.1 s, 2 bytes shown of "
              "5000 total, truncated: aabb"],
             "render body truncated size")
    check_eq(fl({"major": True, "minor": None,
                 "at_s": float("nan")}),
             ["  (<invalid>, <missing>) at +<invalid> "
              "s, invalid body_hex/body_bytes: "
              "<missing>"],
             "render invalid header fields")
    check_eq(fl({"major": 20, "minor": 9, "at_s": 0.1,
                 "body_hex": "", "body_bytes": 0}),
             ["  (20, 9) at +0.1 s, 0 bytes: "],
             "render empty body")
    check_eq(fl({"major": 20, "minor": 9, "at_s": 0.1,
                 "body_hex": "zz", "body_bytes": 1}),
             ["  (20, 9) at +0.1 s, invalid "
              "body_hex/body_bytes: zz"],
             "render non-hex body")

    check(math.isfinite(CHECKS[0]), "counter finite")
    print("test_player_dialog: PASS (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
