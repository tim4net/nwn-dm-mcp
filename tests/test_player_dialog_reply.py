#!/usr/bin/env python3
"""player_dialog_reply tool test: reply selection
(20, 3) (INTERACT.md passes 17-18).

Pins:
  - the exact wire construction: 'p' 20 03, length
    field, 14-byte body = oid + reply full-index DWORD
    + flag byte 0 + entry DWORD + trailing zero (the
    13-byte form is silently dropped server-side);
  - the registry carries player_dialog_reply with its
    exact schema, the tool reports advance / echo-close
    / no-advance honestly in exact text, and bad
    arguments / session refusals surface as ToolError
    with pinned messages and no session call;
  - the real PlayerSession.dialog_reply_witnessed
    queues that exact construction exactly once,
    ignores baseline kinds and pre-send/stale traffic,
    advances on a bound parsed (20,1)+(20,2) pair or
    on the bound (9,12) reply-accepted echo alone
    (exit reply), a non-dialog non-baseline frame, a
    half pair, a malformed/unbound echo, and unknown
    minors do NOT count as an advance, and the echo
    alone does NOT count as a dialog open;
  - timeout and in-world gates refuse before anything
    queues, on both dialog verbs.

Audit fix (#537): every verdict goes through check()
with an explicit counter (PASS survives python3 -O,
AST no-bare-assert self-check), golden wire forms and
builder refusal matrix instead of one self-consistent
point, exact rendered text and full result tuples
instead of substrings/membership, message-pinned guard
matrix, echo binding/malformed matrix with exact
counts, hash-pinned Celie fixtures with full-field
pins, queue drained in every session leg.

Run: python3 tests/test_player_dialog_reply.py
"""
import ast
import copy
import hashlib
import importlib.util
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
from nwn_dm_mcp.protocol import build_dialog_reply  # noqa: E402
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


def expect_raises(exc_type, message, fn, label):
    CHECKS[0] += 1
    try:
        fn()
    except exc_type as exc:
        if str(exc) != message:
            raise AssertionError(
                "check failed: %s\n got: %r\nwant: %r"
                % (label, str(exc), message))
        return
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(
            "check failed: %s raised %s: %s, want %s"
            % (label, type(exc).__name__, exc,
               exc_type.__name__))
    raise AssertionError(
        "check failed: %s did not raise" % label)


TARGET = 0x4DD3  # Celie's oid in the 2026-12-08 probes
OWN_WIRE = 0xFFFFFFF5
OTHER_WIRE = 0xFFFFFFF0
OWN_MASKED = OWN_WIRE & 0x7FFFFFFF
# Golden (20,3) wire bytes, hand-derived: p, 14, 03,
# u32 length 0x14, u32 oid, u32 reply, flag 00,
# u32 entry, trailing 00.
GOLDEN_4_7 = bytes.fromhex(
    "70140314000000d34d000004000000000700000000")
GOLDEN_0_0 = bytes.fromhex(
    "70140314000000d34d000000000000000000000000")
GOLDEN_DIALOG = bytes.fromhex(
    "7006080b000000d34d000000")
TIMEOUT_MSG = ("timeout must be a finite number of "
               "seconds >= 0 and <= 60")
HEAD_4_7 = (
    "Dialog reply sent on the player session (wire "
    "message 20/03, target object 0x00004dd3, reply "
    "full-index 4 of entry 7).")
HEAD_0_0 = (
    "Dialog reply sent on the player session (wire "
    "message 20/03, target object 0x00004dd3, reply "
    "full-index 0 of entry 0).")


def entry_body(text="Next.", target=TARGET,
               speaker=OWN_WIRE):
    raw = text.encode()
    return (struct.pack("<III", target | 0x80000000,
                        target | 0x80000000, speaker)
            + struct.pack("<I", len(raw)) + raw + b"\x80")


def replies_body(entry=1, player=OWN_WIRE,
                 replies=((0, "More."),)):
    out = struct.pack("<IIII", entry, player,
                      len(replies), 0)
    for slot, text in replies:
        raw = text.encode()
        out += (struct.pack("<I", len(raw)) + raw
                + struct.pack("<I", slot))
    return out + b"\x40"


def echo_body(text="Chosen.", speaker=OWN_WIRE,
              target=TARGET):
    raw = text.encode()
    return (struct.pack("<II", speaker, speaker)
            + struct.pack("<I", len(raw)) + raw
            + b"\x00" * 16
            + struct.pack("<I", target | 0x80000000)
            + b"\xa4")


def parsed_entry(text="Next.", target=TARGET,
                 speaker=OWN_WIRE):
    return {"entry_text": text,
            "target_oid": target | 0x80000000,
            "player_oid": speaker}


def parsed_replies(entry=1, player=OWN_WIRE,
                   replies=((0, "More."),), tail=0x40):
    return {"entry_index": entry, "player_oid": player,
            "replies": [{"slot_index": s, "text": t}
                        for s, t in replies],
            "gated": 0, "gated_replies": [],
            "tail_byte": tail}


def parsed_echo(text="Chosen.", speaker=OWN_WIRE,
                target=TARGET):
    return {"speaker_oid": speaker, "text": text,
            "resref_hex": "00" * 16,
            "target_oid": target | 0x80000000,
            "tail_byte": 0xA4}


def frame(major, minor, body, parsed=None,
          bound="absent", parse_error=None):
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


def check_frames(res, frames, label, elapsed_max):
    check_eq(strip_at(res["frames"]), frames,
             label + " frames")
    for f in res["frames"]:
        check(isinstance(f["at_s"], (int, float))
              and not isinstance(f["at_s"], bool)
              and -0.01 <= f["at_s"] <= elapsed_max,
              label + " at_s %r" % (f,))


def check_reply_result(res, label, advanced,
                       echo_witnessed, partial, echo,
                       entry_text, replies, frames,
                       kinds, frame_kinds,
                       baseline_kinds, unbound=0,
                       elapsed_max=1.0):
    check_eq(sorted(res.keys()),
             ["advanced", "baseline_kinds", "echo",
              "echo_witnessed", "elapsed_s",
              "entry_text", "frame_kinds", "frames",
              "kinds", "partial", "replies",
              "truncated_frames", "unbound_count"],
             label + " keys")
    check_eq(
        (res["advanced"], res["echo_witnessed"],
         res["partial"], res["echo"],
         res["entry_text"], res["replies"],
         res["kinds"], res["frame_kinds"],
         res["baseline_kinds"], res["unbound_count"],
         res["truncated_frames"]),
        (advanced, echo_witnessed, partial, echo,
         entry_text, replies, kinds, frame_kinds,
         baseline_kinds, unbound, 0),
        label + " tuple")
    check_frames(res, frames, label, elapsed_max)
    check(0 <= res["elapsed_s"] <= elapsed_max,
          label + " elapsed %r" % (res["elapsed_s"],))


def check_open_result(res, label, opened, partial,
                      entry_text, replies, frames,
                      kinds, frame_kinds,
                      baseline_kinds, unbound=0,
                      elapsed_max=1.0):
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
         frame_kinds, baseline_kinds, unbound, 0),
        label + " tuple")
    check_frames(res, frames, label, elapsed_max)
    check(0 <= res["elapsed_s"] <= elapsed_max,
          label + " elapsed %r" % (res["elapsed_s"],))


def drain_golden(s, label, golden):
    sent = s._raw_queue.get_nowait()
    check_eq(sent, golden, label + " golden queue bytes")
    try:
        extra = s._raw_queue.get_nowait()
    except queue.Empty:
        extra = None
    check_eq(extra, None, label + " queue drained empty")


def check_queue_empty(s, label):
    check_eq(s._raw_queue.qsize(), 0,
             label + " queue empty")


def fresh_session(own="unset"):
    s = PlayerSession()
    s.state = "in-world"
    if own != "unset":
        s._pinned_own_oid = own
    return s


def deliver(s, events, delay=0.05):
    def run():
        time.sleep(delay)
        for major, minor, body in events:
            s.message_events.append({
                "major": major, "minor": minor,
                "body": body, "at": time.time()})
    timer = threading.Thread(target=run)
    timer.start()
    return timer


def run_reply(events, label, timeout=0.4, own="unset",
              pre=(), reply=4, entry=7,
              golden=GOLDEN_4_7, delay=0.05):
    s = fresh_session(own=own)
    for major, minor, body in pre:
        s.message_events.append({
            "major": major, "minor": minor,
            "body": body, "at": time.time()})
    timer = deliver(s, events, delay=delay)
    res = s.dialog_reply_witnessed(
        TARGET, reply, entry, timeout=timeout)
    timer.join()
    drain_golden(s, label, golden)
    return res


def run_open(events, label, timeout=0.4, own="unset",
             pre=(), delay=0.05):
    s = fresh_session(own=own)
    for major, minor, body in pre:
        s.message_events.append({
            "major": major, "minor": minor,
            "body": body, "at": time.time()})
    timer = deliver(s, events, delay=delay)
    res = s.dialog_witnessed(TARGET, timeout=timeout)
    timer.join()
    drain_golden(s, label, GOLDEN_DIALOG)
    return res


def make_result(**over):
    res = {
        "advanced": True, "echo_witnessed": True,
        "partial": False, "echo": None,
        "entry_text": "Next.",
        "replies": [{"slot_index": 0, "text": "More."}],
        "frames": [
            dict(frame(20, 1, bytes.fromhex("deadbeef"),
                       parsed=parsed_entry(), bound=True),
                 at_s=0.2),
            dict(frame(20, 2, bytes.fromhex("cafe"),
                       parsed=parsed_replies(entry=7),
                       bound=True),
                 at_s=0.2)],
        "kinds": {"20,1": 1, "20,2": 1},
        "frame_kinds": {"20,1": 1, "20,2": 1},
        "baseline_kinds": {}, "unbound_count": 0,
        "truncated_frames": 0, "elapsed_s": 0.2}
    res.update(over)
    return res


class StubPlayer:
    def __init__(self):
        self.calls = []
        self.error = None
        self.result = make_result()

    def dialog_reply_witnessed(self, oid, reply_index,
                               entry_index, timeout=6.0):
        if self.error is not None:
            raise self.error
        self.calls.append(
            (oid, reply_index, entry_index, timeout))
        # Per-call copy: a leg mutating its result must
        # not poison the next leg (class 10).
        return copy.deepcopy(self.result)


def with_stub(fn):
    stub = StubPlayer()
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        fn(stub)
    finally:
        server.CTX.player = orig


def check_tool_out(out, text, label):
    check_eq(out, {"content": [{"type": "text",
                                 "text": text}],
                   "isError": False}, label)


def load_fixture_module(name):
    path = os.path.join(
        os.path.dirname(os.path.realpath(__file__)),
        name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    # Class 1: no bare assert anywhere in this file, so
    # the verdict cannot vanish under -O.
    with open(os.path.realpath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(bare, [], "no bare assert statements")

    # Class 2: golden wire forms, hand-derived hex -
    # never compared against the builder itself.
    check_eq(build_dialog_reply(TARGET, 4, 7),
             GOLDEN_4_7, "golden reply 4 entry 7")
    check_eq(build_dialog_reply(TARGET, 0, 0),
             GOLDEN_0_0, "golden reply 0 entry 0")
    check_eq(build_dialog_reply(0, 0, 0).hex(),
             "70140314000000" + "00" * 14,
             "golden oid 0")
    check_eq(
        build_dialog_reply(0xFFFFFFFF, 0xFFFFFFFF,
                           0xFFFFFFFF).hex(),
        "70140314000000ffffffffffffffff00ffffffff00",
        "golden max dword fields")
    check_eq(build_dialog_reply(-1, 1, 2, flag=255).hex(),
             "70140314000000ffffffff01000000ff0200000000",
             "golden invalid oid flag 255")
    # Reply/entry field order: swapping the indices
    # must change the bytes (a field swap in the
    # builder cannot hide behind a symmetric point).
    check(build_dialog_reply(TARGET, 4, 7)
          != build_dialog_reply(TARGET, 7, 4),
          "reply/entry order discriminated")
    check_eq(build_dialog_reply(TARGET, 7, 4).hex(),
             "70140314000000d34d000007000000000400000000",
             "golden reply 7 entry 4")
    check_eq(len(GOLDEN_4_7), 21, "golden length 21")
    # Builder refusal matrix, message-pinned per field.
    for args, kwargs, msg in (
            ((TARGET, -1, 0), {},
             "reply_index must be "
             "0..4294967295, got -1"),
            ((TARGET, 0, -2), {},
             "entry_index must be "
             "0..4294967295, got -2"),
            ((TARGET, True, 0), {},
             "reply_index must be "
             "0..4294967295, got True"),
            ((TARGET, 0, 1.0), {},
             "entry_index must be "
             "0..4294967295, got 1.0"),
            ((TARGET, "4", 0), {},
             "reply_index must be "
             "0..4294967295, got '4'"),
            ((TARGET, 0x100000000, 0), {},
             "reply_index must be "
             "0..4294967295, got 4294967296"),
            ((TARGET, 0, 0x100000000), {},
             "entry_index must be "
             "0..4294967295, got 4294967296"),
            ((True, 0, 0), {},
             "object_id must be an object id "
             "-1..4294967295, got True"),
            ((1.5, 0, 0), {},
             "object_id must be an object id "
             "-1..4294967295, got 1.5"),
            (("x", 0, 0), {},
             "object_id must be an object id "
             "-1..4294967295, got 'x'"),
            ((-2, 0, 0), {},
             "object_id must be an object id "
             "-1..4294967295, got -2"),
            ((0x100000000, 0, 0), {},
             "object_id must be an object id "
             "-1..4294967295, got 4294967296"),
            ((TARGET, 0, 0), {"flag": 256},
             "flag must be a byte 0..255, got 256"),
            ((TARGET, 0, 0), {"flag": True},
             "flag must be a byte 0..255, got True"),
            ((TARGET, 0, 0), {"flag": -1},
             "flag must be a byte 0..255, got -1")):
        expect_raises(
            ValueError, msg,
            lambda a=args, k=kwargs:
                build_dialog_reply(*a, **k),
            "builder refuses %r %r" % (args, kwargs))

    # Class 3: registry entry pinned whole - schema,
    # required list, description, handler identity.
    entry = server._TOOL_MAP["player_dialog_reply"]
    check_eq(entry["name"], "player_dialog_reply",
             "registry name")
    check_eq(entry["inputSchema"],
             {"type": "object",
              "properties": {
                  "object_id": {"type": "integer"},
                  "reply_index": {"type": "integer"},
                  "entry_index": {"type": "integer"},
                  "timeout": {"type": "number"}},
              "required": ["object_id", "reply_index",
                           "entry_index"]},
             "registry schema")
    check_eq(
        entry["description"],
        "Select a reply in an open conversation on "
        "the player session (wire message 20/03: "
        "object id + reply-index DWORD + flag byte + "
        "entry-index DWORD + trailing zero; the "
        "trailing byte is load-bearing). "
        "'reply_index' is the reply's index in the "
        "entry's FULL RepliesList - the (20,2) "
        "frame's per-reply x, its own slot index "
        "(pinned 2026-12-08) - NOT its visible "
        "position: visible positions land one slot "
        "early wherever a gated reply precedes "
        "(INTERACT.md passes 17-18; Celie legs R2-R7 "
        "driven live 2026-12-08). 'entry_index' is "
        "the entry the reply belongs to. The tool "
        "watches for the next (20,1) + (20,2) pair, "
        "or the (9,12) reply-accepted echo alone when "
        "an exit reply closes the conversation, and "
        "returns the raw frames. Requires the player "
        "session in-world with a conversation open.",
        "registry description")
    check(entry["handler"]
          is server.tool_player_dialog_reply,
          "registry handler identity")
    check_eq(sorted(entry.keys()),
             ["description", "handler", "inputSchema",
              "name"], "registry keys")

    # Tool legs: exact full text, exact envelope.
    def t_advanced(stub):
        out = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 4,
             "entry_index": 7})
        check_eq(stub.calls, [(TARGET, 4, 7, 6.0)],
                 "advanced call default timeout")
        check_tool_out(
            out,
            HEAD_4_7 + "\n"
            "Conversation advanced within 0.2 s: 2 "
            "non-baseline frame(s); the (9,12) "
            "reply-accepted echo is among them. Read "
            "them before the next selection - a "
            "visible-position index advances to the "
            "wrong entry instead of failing (pass 18)."
            "\n  (20, 1) at +0.2 s, 4 bytes: deadbeef"
            "\n    entry: Next."
            "\n  (20, 2) at +0.2 s, 2 bytes: cafe"
            "\n    replies for entry 7 (slot_index = "
            "full-RepliesList index):"
            "\n      [0] More.",
            "advanced exact text")
    with_stub(t_advanced)

    def t_advanced_no_echo(stub):
        stub.result = make_result(echo_witnessed=False)
        out = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 4,
             "entry_index": 7, "timeout": 2.5})
        check_eq(stub.calls, [(TARGET, 4, 7, 2.5)],
                 "advanced no-echo call timeout")
        text = out["content"][0]["text"]
        check_eq(
            text.split("\n")[1],
            "Conversation advanced within 0.2 s: 2 "
            "non-baseline frame(s). Read them before "
            "the next selection - a visible-position "
            "index advances to the wrong entry instead "
            "of failing (pass 18).",
            "advanced no-echo line")
    with_stub(t_advanced_no_echo)

    def t_echo_only(stub):
        stub.result = make_result(
            entry_text=None, replies=None,
            echo=parsed_echo(),
            frames=[dict(
                frame(9, 12, bytes.fromhex("aabb"),
                      parsed=parsed_echo(), bound=True),
                at_s=0.1)],
            kinds={"9,12": 1},
            frame_kinds={"9,12": 1}, elapsed_s=0.1)
        out = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 0,
             "entry_index": 0})
        check_eq(stub.calls, [(TARGET, 0, 0, 6.0)],
                 "echo-only call")
        check_tool_out(
            out,
            HEAD_0_0 + "\n"
            "Reply accepted within 0.1 s: the (9,12) "
            "reply-accepted echo arrived with no "
            "(20,x) pair after it - the conversation "
            "likely closed (exit reply). 1 "
            "non-baseline frame(s) follow."
            "\n  (9, 12) at +0.1 s, 2 bytes: aabb"
            "\n    echo: Chosen. (speaker 0xfffffff5, "
            "target 0x80004dd3)",
            "echo-only exact text")
    with_stub(t_echo_only)

    def t_no_advance(stub):
        stub.result = make_result(
            advanced=False, echo_witnessed=False,
            entry_text=None, replies=None, frames=[],
            kinds={"22,0": 2}, frame_kinds={},
            baseline_kinds={"22,0": 2}, elapsed_s=0.5)
        out = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 0,
             "entry_index": 0, "timeout": 0.5})
        check_eq(stub.calls, [(TARGET, 0, 0, 0.5)],
                 "no-advance call")
        check_tool_out(
            out,
            HEAD_0_0 + "\n"
            "No dialog advance within 0.5 s (new "
            "message kinds: 22,0 x2). That is not "
            "proof the send failed; check a "
            "conversation is open with this target "
            "and that the indices are the "
            "full-RepliesList index and current entry, "
            "then retry.",
            "no-advance exact text")
    with_stub(t_no_advance)

    # Numeric strings and unknown keys: accepted shapes
    # pinned as-is (unambiguous coercion, extra keys
    # ignored), distinct timeout pass-through points.
    def t_coercion(stub):
        for args, want in (
                ({"object_id": str(TARGET),
                  "reply_index": "4", "entry_index": "7",
                  "timeout": "0.5", "extra": 1},
                 (TARGET, 4, 7, 0.5)),
                ({"object_id": TARGET, "reply_index": 0,
                  "entry_index": 0, "timeout": 0},
                 (TARGET, 0, 0, 0.0)),
                ({"object_id": TARGET, "reply_index": 0,
                  "entry_index": 0, "timeout": 60},
                 (TARGET, 0, 0, 60.0)),
                ({"object_id": 0xFFFFFFFF,
                  "reply_index": 0xFFFFFFFF,
                  "entry_index": 0xFFFFFFFF},
                 (0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF,
                  6.0))):
            stub.calls = []
            server.tool_player_dialog_reply(args)
            check_eq(stub.calls, [want],
                     "coercion call %r" % (args,))
    with_stub(t_coercion)

    # Class 4: guard matrix, message-pinned, call count
    # unchanged after EVERY refusal.
    def t_guards(stub):
        oid_msg = ("player_dialog_reply needs integer "
                   "'object_id' - the target game "
                   "object id (perception stream/roster, "
                   "or DM inspect)")
        cases = (
            ({}, oid_msg),
            ({"reply_index": 0, "entry_index": 0},
             oid_msg),
            ({"object_id": None, "reply_index": 0,
              "entry_index": 0}, oid_msg),
            ({"object_id": "x", "reply_index": 0,
              "entry_index": 0}, oid_msg),
            ({"object_id": True, "reply_index": 0,
              "entry_index": 0},
             "player_dialog_reply needs integer "
             "'object_id', got True - a bool/float oid "
             "would silently target a different object"),
            ({"object_id": 1.5, "reply_index": 0,
              "entry_index": 0},
             "player_dialog_reply needs integer "
             "'object_id', got 1.5 - a bool/float oid "
             "would silently target a different object"),
            ({"object_id": 0, "reply_index": 0,
              "entry_index": 0},
             "player_dialog_reply 'object_id' must be "
             "a positive 32-bit object id, got 0 - "
             "0/negative/over-range oids mask to a "
             "different object on the wire"),
            ({"object_id": -1, "reply_index": 0,
              "entry_index": 0},
             "player_dialog_reply 'object_id' must be "
             "a positive 32-bit object id, got -1 - "
             "0/negative/over-range oids mask to a "
             "different object on the wire"),
            ({"object_id": 0x100000000,
              "reply_index": 0, "entry_index": 0},
             "player_dialog_reply 'object_id' must be "
             "a positive 32-bit object id, got "
             "4294967296 - 0/negative/over-range oids "
             "mask to a different object on the wire"),
            ({"object_id": TARGET, "entry_index": 0},
             "player_dialog_reply 'reply_index' must "
             "be an integer 0..4294967295, got None"),
            ({"object_id": TARGET, "reply_index": 0},
             "player_dialog_reply 'entry_index' must "
             "be an integer 0..4294967295, got None"),
            ({"object_id": TARGET, "reply_index": "x",
              "entry_index": 0},
             "player_dialog_reply 'reply_index' must "
             "be an integer, got 'x'"),
            ({"object_id": TARGET, "reply_index": True,
              "entry_index": 0},
             "player_dialog_reply 'reply_index' must "
             "be an integer, got True"),
            ({"object_id": TARGET, "reply_index": 1.0,
              "entry_index": 0},
             "player_dialog_reply 'reply_index' must "
             "be an integer, got 1.0"),
            ({"object_id": TARGET, "reply_index": -1,
              "entry_index": 0},
             "player_dialog_reply 'reply_index' must "
             "be an integer 0..4294967295, got -1"),
            ({"object_id": TARGET,
              "reply_index": 0x100000000,
              "entry_index": 0},
             "player_dialog_reply 'reply_index' must "
             "be an integer 0..4294967295, got "
             "4294967296"),
            ({"object_id": TARGET, "reply_index": 0,
              "entry_index": False},
             "player_dialog_reply 'entry_index' must "
             "be an integer, got False"),
            ({"object_id": TARGET, "reply_index": 0,
              "entry_index": 2.5},
             "player_dialog_reply 'entry_index' must "
             "be an integer, got 2.5"),
            ({"object_id": TARGET, "reply_index": 0,
              "entry_index": -2},
             "player_dialog_reply 'entry_index' must "
             "be an integer 0..4294967295, got -2"),
            ({"object_id": TARGET, "reply_index": 0,
              "entry_index": 0x100000000},
             "player_dialog_reply 'entry_index' must "
             "be an integer 0..4294967295, got "
             "4294967296"))
        for bad, msg in cases:
            expect_raises(
                server.ToolError, msg,
                lambda b=bad:
                    server.tool_player_dialog_reply(b),
                "guard refuses %r" % (bad,))
            check_eq(stub.calls, [],
                     "guard no call %r" % (bad,))
        for bad_timeout in (float("nan"), float("inf"),
                            float("-inf"), -1, "x", True,
                            61, [1]):
            expect_raises(
                server.ToolError,
                "player_dialog_reply " + TIMEOUT_MSG
                + ", got %r" % (bad_timeout,),
                lambda t=bad_timeout:
                    server.tool_player_dialog_reply(
                        {"object_id": TARGET,
                         "reply_index": 0,
                         "entry_index": 0,
                         "timeout": t}),
                "guard timeout %r" % (bad_timeout,))
            check_eq(stub.calls, [],
                     "guard timeout no call %r"
                     % (bad_timeout,))
        # Session refusals surface verbatim as ToolError.
        for err in (SessionError(
                "cannot select a dialog reply while "
                "session is disconnected"),
                ValueError(TIMEOUT_MSG)):
            stub.error = err
            expect_raises(
                server.ToolError, str(err),
                lambda: server.tool_player_dialog_reply(
                    {"object_id": TARGET,
                     "reply_index": 0, "entry_index": 0}),
                "session refusal %r" % (err,))
    with_stub(t_guards)

    # Stub isolation: mutating one result cannot poison
    # the stub template for the next call.
    def t_stub_isolation(stub):
        out1 = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 4,
             "entry_index": 7})
        stub.result["frames"][0]["parsed"][
            "entry_text"] = "POISONED"
        stub.result["entry_text"] = "POISONED"
        stub2 = StubPlayer()
        check_eq(stub2.result["entry_text"], "Next.",
                 "fresh stub unpoisoned")
        check("POISONED" not in
              out1["content"][0]["text"],
              "first render unpoisoned")
    with_stub(t_stub_isolation)

    # Class 5: session pair advance, exact tuple.
    # Baseline kinds (5,1)/(54,2)/(22,0) are census
    # only; (31,3) is a reported non-dialog frame and
    # does not advance on its own (next leg).
    eb, rb = entry_body(), replies_body()
    res = run_reply(
        [(5, 1, b"\x00" * 7), (54, 2, b"\x00" * 7),
         (22, 0, b"\x00" * 7), (31, 3, b"\x00" * 7),
         (20, 1, eb), (20, 2, rb)],
        "pair advance")
    check_reply_result(
        res, "pair advance", True, False, False, None,
        "Next.", [{"slot_index": 0, "text": "More."}],
        [frame(31, 3, b"\x00" * 7),
         frame(20, 1, eb, parsed=parsed_entry(),
               bound=True),
         frame(20, 2, rb, parsed=parsed_replies(),
               bound=True)],
        {"5,1": 1, "54,2": 1, "22,0": 1, "31,3": 1,
         "20,1": 1, "20,2": 1},
        {"31,3": 1, "20,1": 1, "20,2": 1},
        {"5,1": 1, "54,2": 1, "22,0": 1})

    # Replies-before-entry order still pairs.
    res = run_reply([(20, 2, rb), (20, 1, eb)],
                    "reversed pair")
    check_reply_result(
        res, "reversed pair", True, False, False, None,
        "Next.", [{"slot_index": 0, "text": "More."}],
        [frame(20, 2, rb, parsed=parsed_replies(),
               bound=None),
         frame(20, 1, eb, parsed=parsed_entry(),
               bound=True)],
        {"20,2": 1, "20,1": 1},
        {"20,2": 1, "20,1": 1}, {})

    # Baseline-only and non-dialog-only windows: honest
    # no-advance, exact census.
    res = run_reply(
        [(22, 0, b"\xe6\x4d\x00\x80\x2a\x00\x61")],
        "baseline only", timeout=0.3, reply=0, entry=0,
        golden=GOLDEN_0_0)
    check_reply_result(
        res, "baseline only", False, False, False, None,
        None, None, [], {"22,0": 1}, {}, {"22,0": 1})
    res = run_reply([(31, 3, b"\x00" * 7)],
                    "non-dialog only", timeout=0.3,
                    reply=0, entry=0, golden=GOLDEN_0_0)
    check_reply_result(
        res, "non-dialog only", False, False, False,
        None, None, None,
        [frame(31, 3, b"\x00" * 7)],
        {"31,3": 1}, {"31,3": 1}, {})

    # Stale/pre-send traffic never witnesses this send:
    # a full pair already in the census at the send
    # mark is baseline, not an advance.
    res = run_reply([], "stale pair", timeout=0.3,
                    pre=[(20, 1, eb), (20, 2, rb),
                         (9, 12, echo_body())],
                    reply=0, entry=0, golden=GOLDEN_0_0)
    check_reply_result(
        res, "stale pair", False, False, False, None,
        None, None, [], {}, {}, {})

    # Half pairs: lone entry and lone replies are
    # partial, never advanced, summary fields exact.
    res = run_reply([(20, 1, eb)], "entry only",
                    timeout=0.3, reply=0, entry=0,
                    golden=GOLDEN_0_0)
    check_reply_result(
        res, "entry only", False, False, True, None,
        "Next.", None,
        [frame(20, 1, eb, parsed=parsed_entry(),
               bound=True)],
        {"20,1": 1}, {"20,1": 1}, {})
    res = run_reply([(20, 2, rb)], "replies only",
                    timeout=0.3, reply=0, entry=0,
                    golden=GOLDEN_0_0)
    check_reply_result(
        res, "replies only", False, False, True, None,
        None, [{"slot_index": 0, "text": "More."}],
        [frame(20, 2, rb, parsed=parsed_replies(),
               bound=None)],
        {"20,2": 1}, {"20,2": 1}, {})

    # Pair arriving after the deadline does not count.
    res = run_reply([(20, 1, eb), (20, 2, rb)],
                    "late pair", timeout=0.25, delay=0.45,
                    reply=0, entry=0, golden=GOLDEN_0_0)
    check_reply_result(
        res, "late pair", False, False, False, None,
        None, None, [], {}, {}, {})

    # Duplicate pair frames: counts exact, still one
    # advance, summary from the matched pair.
    res = run_reply(
        [(20, 1, eb), (20, 2, rb), (20, 1, eb),
         (20, 2, rb)], "duplicate pair")
    check_eq((res["advanced"], res["kinds"],
              len(res["frames"])),
             (True, {"20,1": 2, "20,2": 2}, 4),
             "duplicate pair counts")

    # Unbound entry (wrong target) never pairs.
    wb = entry_body(target=0x1234)
    res = run_reply([(20, 1, wb), (20, 2, rb)],
                    "unbound entry", timeout=0.3,
                    reply=0, entry=0, golden=GOLDEN_0_0)
    check_eq((res["advanced"], res["unbound_count"],
              res["frames"][0]["bound"]),
             (False, 1, False), "unbound entry tuple")

    # Echo-only advance (exit reply), exact echo dict.
    xb = echo_body()
    res = run_reply([(9, 12, xb)], "echo advance",
                    reply=0, entry=0, golden=GOLDEN_0_0)
    check_reply_result(
        res, "echo advance", True, True, False,
        parsed_echo(), None, None,
        [frame(9, 12, xb, parsed=parsed_echo(),
               bound=True)],
        {"9,12": 1}, {"9,12": 1}, {})

    # Echo plus pair combined arrival: both witnessed.
    res = run_reply([(9, 12, xb), (20, 1, eb),
                     (20, 2, rb)], "echo plus pair")
    check_eq((res["advanced"], res["echo_witnessed"],
              res["echo"], res["entry_text"],
              res["kinds"]),
             (True, True, parsed_echo(), "Next.",
              {"9,12": 1, "20,1": 1, "20,2": 1}),
             "echo plus pair tuple")

    # The echo never counts as a dialog OPEN.
    res = run_open([(9, 12, b"\x00" * 9)],
                   "echo not open", timeout=0.3)
    check_open_result(
        res, "echo not open", False, False, None, None,
        [frame(9, 12, b"\x00" * 9, parse_error=(
            "ValueError: dialog reply echo frame too "
            "short: 9 bytes"))],
        {"9,12": 1}, {"9,12": 1}, {})
    res = run_open([(9, 12, xb)], "bound echo not open",
                   timeout=0.3)
    check_eq((res["opened"], res["partial"],
              res["frames"][0]["bound"]),
             (False, False, True),
             "bound echo not open tuple")

    # Class 6: malformed echo matrix, exact
    # parse_error identity per shape.
    for body, want_frame in (
            (b"", frame(9, 12, b"", parse_error=(
                "ValueError: dialog reply echo frame "
                "too short: 0 bytes"))),
            (b"\x00" * 9, frame(9, 12, b"\x00" * 9,
                                parse_error=(
                "ValueError: dialog reply echo frame "
                "too short: 9 bytes"))),
            (xb[:20], frame(9, 12, xb[:20],
                            parse_error=(
                "ValueError: dialog reply echo frame "
                "too short: 20 bytes"))),
            ("nope", frame(9, 12, "nope", parse_error=(
                "TypeError: dialog frame body is not "
                "bytes: str"))),
            (None, frame(9, 12, None, parse_error=(
                "TypeError: dialog frame body is not "
                "bytes: NoneType")))):
        res = run_reply([(9, 12, body)],
                        "malformed echo %r" % (body,),
                        timeout=0.25, reply=0, entry=0,
                        golden=GOLDEN_0_0)
        check_reply_result(
            res, "malformed echo %r" % (body,),
            False, False, False, None, None, None,
            [want_frame], {"9,12": 1}, {"9,12": 1}, {})

    # Echo binding: wrong target and wrong speaker
    # (own known) are exact unbound; bound echo with
    # own known advances; wrong speaker with own
    # UNKNOWN binds on target alone (pinned as-is).
    for label, body, own, want in (
            ("wrong target", echo_body(target=0x1234),
             OWN_MASKED, (False, False, 1, None)),
            ("wrong speaker",
             echo_body(speaker=OTHER_WIRE),
             OWN_MASKED, (False, False, 1, None)),
            ("bound own known", xb, OWN_MASKED,
             (True, True, 0, parsed_echo())),
            ("wrong speaker own unknown",
             echo_body(speaker=OTHER_WIRE), "unset",
             (True, True, 0,
              parsed_echo(speaker=OTHER_WIRE)))):
        res = run_reply([(9, 12, body)], label,
                        timeout=0.3, own=own, reply=0,
                        entry=0, golden=GOLDEN_0_0)
        check_eq((res["advanced"],
                  res["echo_witnessed"],
                  res["unbound_count"], res["echo"]),
                 want, label + " tuple")
        check_eq(res["frames"][0]["bound"], want[0],
                 label + " bound flag")
        check_eq(res["kinds"], {"9,12": 1},
                 label + " kinds")

    # Multiple echoes: first unbound, second bound -
    # the bound one witnesses, count stays exact.
    res = run_reply(
        [(9, 12, echo_body(target=0x1234)), (9, 12, xb)],
        "unbound then bound echo", own=OWN_MASKED,
        reply=0, entry=0, golden=GOLDEN_0_0)
    check_eq((res["advanced"], res["echo_witnessed"],
              res["unbound_count"], res["echo"],
              [f["bound"] for f in res["frames"]],
              res["kinds"]),
             (True, True, 1, parsed_echo(),
              [False, True], {"9,12": 2}),
             "unbound then bound echo tuple")

    # Parse-error (20,2) and unknown (20,9) never
    # advance; exact frames.
    res = run_reply(
        [(20, 9, b"\x00" * 8), (20, 2, b"\xca\xfe")],
        "unknown and parse error", timeout=0.3,
        reply=0, entry=0, golden=GOLDEN_0_0)
    check_eq(res["advanced"], False,
             "unknown/parse-error no advance")
    check_eq(strip_at(res["frames"])[0],
             frame(20, 9, b"\x00" * 8),
             "unknown minor frame")
    check_eq(res["frames"][1]["major"], 20,
             "parse-error frame major")
    check("parse_error" in res["frames"][1]
          and "parsed" not in res["frames"][1],
          "parse-error frame shape %r"
          % (res["frames"][1],))
    check_eq(res["kinds"], {"20,9": 1, "20,2": 1},
             "unknown/parse-error kinds")

    # Class 7: Celie fixtures hash-pinned, full-field
    # pins through the session watch.
    replies_fx = load_fixture_module(
        "test_dialog_replies_parse")
    echo_fx = load_fixture_module(
        "test_dialog_reply_echo_parse")
    for mod, name, want_hash in (
            (replies_fx, "ROOT_20_1",
             "2c5087991f8e786c6235239d2712a1c0a5d9f4ac"
             "d8b15222a6b2b2302adefa7e"),
            (replies_fx, "ROOT_20_2",
             "73e393e4251745920e2906fc339685365fd3c635"
             "a3fec57d51f30241a3c793b8"),
            (replies_fx, "ENTRY1_20_2",
             "2687b6e08ebe97d98fa7f5986450da9d65e0adc1"
             "39c950f79069ad57544ff5e7"),
            (echo_fx, "ECHO_BAG",
             "eb43b195764daa93728db153b02b9e3ca36ad77"
             "11b3a5aa542581a5fb1af9f6b")):
        raw = bytes.fromhex(getattr(mod, name))
        check_eq(hashlib.sha256(raw).hexdigest(),
                 want_hash, "fixture hash " + name)

    celie_entry = (
        "Well, look who crawled back into Market "
        "Square all at once. Buy a lucky root before "
        "you talk to me, because whatever's trailing "
        "you is already ruining my morning trade.")
    celie_replies = [
        {"slot_index": 0,
         "text": "Did you tie that new gris-gris bag "
                 "on the oak?"},
        {"slot_index": 2,
         "text": "What have people been saying about "
                 "the dead livestock?"},
        {"slot_index": 3,
         "text": "Are folks buying charms against "
                 "the rougarou?"},
        {"slot_index": 4,
         "text": "Do you know anything about silver "
                 "freight coming through town?"},
        {"slot_index": 6, "text": "That's all for now."}]
    root1 = bytes.fromhex(replies_fx.ROOT_20_1)
    root2 = bytes.fromhex(replies_fx.ROOT_20_2)
    res = run_open([(20, 1, root1), (20, 2, root2)],
                   "celie open")
    check_open_result(
        res, "celie open", True, False, celie_entry,
        celie_replies,
        [frame(20, 1, root1,
               parsed=parsed_entry(text=celie_entry),
               bound=True),
         frame(20, 2, root2,
               parsed={"entry_index": 0,
                       "player_oid": OWN_WIRE,
                       "replies": celie_replies,
                       "gated": 0, "gated_replies": [],
                       "tail_byte": 0x40},
               bound=True)],
        {"20,1": 1, "20,2": 1},
        {"20,1": 1, "20,2": 1}, {})

    bag = bytes.fromhex(echo_fx.ECHO_BAG)
    celie_echo = parsed_echo(
        text="Did you tie that new gris-gris bag on "
             "the oak?")
    res = run_reply([(9, 12, bag)], "celie echo",
                    reply=0, entry=0, golden=GOLDEN_0_0)
    check_reply_result(
        res, "celie echo", True, True, False,
        celie_echo, None, None,
        [frame(9, 12, bag, parsed=celie_echo,
               bound=True)],
        {"9,12": 1}, {"9,12": 1}, {})

    # Tool level parsed output: exact full text with
    # speaker/target oids and raw hex witness.
    def t_parsed_output(stub):
        stub.result = make_result(
            echo=celie_echo, entry_text=None,
            replies=None,
            frames=[
                dict(frame(9, 12, bag,
                           parsed=celie_echo,
                           bound=True), at_s=0.1),
                dict(frame(
                    20, 2,
                    bytes.fromhex(replies_fx.ENTRY1_20_2),
                    parsed={
                        "entry_index": 1,
                        "player_oid": OWN_WIRE,
                        "replies": [
                            {"slot_index": 0,
                             "text": "Let me ask about "
                                     "something else."},
                            {"slot_index": 1,
                             "text": "That's all for "
                                     "now."}],
                        "gated": 0, "gated_replies": [],
                        "tail_byte": 0xE0},
                    bound=True), at_s=0.2)],
            kinds={"9,12": 1, "20,2": 1},
            frame_kinds={"9,12": 1, "20,2": 1})
        out = server.tool_player_dialog_reply(
            {"object_id": TARGET, "reply_index": 0,
             "entry_index": 0})
        check_tool_out(
            out,
            HEAD_0_0 + "\n"
            "Conversation advanced within 0.2 s: 2 "
            "non-baseline frame(s); the (9,12) "
            "reply-accepted echo is among them. Read "
            "them before the next selection - a "
            "visible-position index advances to the "
            "wrong entry instead of failing (pass 18)."
            "\n  (9, 12) at +0.1 s, 79 bytes: "
            + echo_fx.ECHO_BAG
            + "\n    echo: Did you tie that new "
              "gris-gris bag on the oak? (speaker "
              "0xfffffff5, target 0x80004dd3)"
            + "\n  (20, 2) at +0.2 s, 84 bytes: "
            + replies_fx.ENTRY1_20_2
            + "\n    replies for entry 1 (slot_index "
              "= full-RepliesList index):"
            + "\n      [0] Let me ask about something "
              "else."
            + "\n      [1] That's all for now.",
            "parsed output exact text")
    with_stub(t_parsed_output)

    # Class 8: timeout boundaries both verbs.
    for bad in (float("nan"), float("inf"),
                float("-inf"), -1, -0.5, "3", True,
                None, 61, 60.5, [1]):
        for verb in ("reply", "open"):
            s = fresh_session()
            fn = (lambda s=s, b=bad:
                  s.dialog_reply_witnessed(
                      TARGET, 0, 0, timeout=b)) \
                if verb == "reply" else \
                (lambda s=s, b=bad:
                 s.dialog_witnessed(TARGET, timeout=b))
            expect_raises(ValueError, TIMEOUT_MSG, fn,
                          "%s timeout %r" % (verb, bad))
            check_queue_empty(
                s, "%s timeout %r" % (verb, bad))
    # Accepted boundaries: 0 and -0.0 check once and
    # still queue exactly once; tiny positive runs;
    # exact cap 60 accepted (echo witness returns on
    # the grace window, not after 60 s).
    for timeout in (0, -0.0, 0.01):
        s = fresh_session()
        res = s.dialog_reply_witnessed(
            TARGET, 0, 0, timeout=timeout)
        check_eq((res["advanced"], res["frames"],
                   res["kinds"]),
                 (False, [], {}),
                 "timeout boundary %r" % (timeout,))
        drain_golden(s, "timeout boundary %r"
                     % (timeout,), GOLDEN_0_0)
    s = fresh_session()
    res = s.dialog_witnessed(TARGET, timeout=0)
    check_eq((res["opened"], res["frames"]),
             (False, []), "open timeout 0")
    drain_golden(s, "open timeout 0", GOLDEN_DIALOG)
    res = run_reply([(9, 12, xb)], "timeout cap 60",
                    timeout=60, reply=0, entry=0,
                    golden=GOLDEN_0_0)
    check_eq((res["advanced"], res["echo_witnessed"]),
             (True, True), "timeout cap 60 tuple")
    check(res["elapsed_s"] < 5,
          "timeout cap 60 grace return %r"
          % (res["elapsed_s"],))
    check(math.isfinite(res["elapsed_s"]),
          "elapsed finite")

    # Class 9: in-world gate both states, both verbs,
    # exact message, nothing queued; timeout refusal
    # precedes the gate (validation order pinned).
    for state in ("disconnected", "connecting"):
        for verb, what in (
                ("reply", "select a dialog reply"),
                ("open", "start a dialog")):
            s = PlayerSession()
            s.state = state
            fn = (lambda s=s:
                  s.dialog_reply_witnessed(
                      TARGET, 0, 0, timeout=0.1)) \
                if verb == "reply" else \
                (lambda s=s: s.dialog_witnessed(
                    TARGET, timeout=0.1))
            expect_raises(
                SessionError,
                "cannot %s while session is %s"
                % (what, state), fn,
                "gate %s %s" % (verb, state))
            check_queue_empty(s, "gate %s %s"
                              % (verb, state))
    s = PlayerSession()
    check_eq(s.state, "disconnected",
             "fresh session state")
    expect_raises(
        SessionError,
        "cannot select a dialog reply while session "
        "is disconnected",
        lambda: s.dialog_reply(TARGET, 0, 0),
        "direct dialog_reply gate")
    check_queue_empty(s, "direct dialog_reply gate")
    expect_raises(
        ValueError, TIMEOUT_MSG,
        lambda: s.dialog_reply_witnessed(
            TARGET, 0, 0, timeout=float("nan")),
        "timeout validation before gate")
    check_queue_empty(s, "timeout before gate")

    print("test_player_dialog_reply: PASS (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
