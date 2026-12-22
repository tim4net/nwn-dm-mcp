#!/usr/bin/env python3
"""player_examine tool test: the ship leg after the panel
parser (INTERACT.md passes 13-14).

Pins:
  - the registry carries player_examine with its exact
    advertised parameter surface and handler;
  - the tool renders the parsed creature panel (and the
    other panel kinds / malformed shapes) exactly, from
    a stub whose result is derived from the real
    parse_examine_reply shape;
  - a no-reply window is reported honestly (not proof of
    failure), with the seen count and forwarded timeout
    pinned, and bad arguments / session refusals surface
    as message-pinned ToolError without a send;
  - the real PlayerSession.examine_witnessed, fed through
    the real _record_examine_replies recorder, matches a
    reply whose target oid differs only in the wire high
    bit (either direction), ignores other-target,
    near-miss, wrong-minor and malformed replies, does
    not let a stale baseline satisfy a fresh examine,
    and queues the exact golden (6, 0x05) bytes with an
    empty queue after every drain.

Audit-hardened (#536): every verdict goes through
check()/check_eq()/expect_raises() with an explicit
counter, so the verdict and its count survive
python3 -O identically (bare asserts vanish there and
the old PASS print was unconditional); an AST self-check
pins zero bare asserts in this file.

Run: python3 tests/test_player_examine.py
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
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_examine, parse_examine_reply)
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
        if message not in str(exc):
            raise AssertionError(
                "check failed: %s\nmessage %r does not "
                "contain %r" % (label, str(exc), message))
        return
    except Exception as exc:
        raise AssertionError(
            "check failed: %s\nraised %s: %s, want %s"
            % (label, type(exc).__name__, exc,
               exc_type.__name__))
    raise AssertionError(
        "check failed: %s\naccepted, want %s refusal"
        % (label, exc_type.__name__))


TARGET = 0x7FFFFFF5
WIRE = 0xFFFFFFF5
# Golden queued (6, 0x05) frames: dir 0x70, major 0x06,
# minor 0x05, length 0x0b, OBJECTID little-endian, one
# structural trailing zero byte. Pinned as literals so a
# builder wire regression cannot pass by agreeing with
# itself (#536 class 6).
GOLDEN = {
    TARGET: bytes.fromhex("7006050b000000f5ffff7f00"),
    WIRE: bytes.fromhex("7006050b000000f5ffffff00"),
    1: bytes.fromhex("7006050b0000000100000000"),
}

HEADER = (
    "Examine sent on the player session (wire "
    "message 6/05, target object 0x7ffffff5). No "
    "action is queued and the creature does not "
    "walk; the reply is an ExamineGui frame "
    "(major 0x1B).")


def creature_body(oid=WIRE):
    def exo(text):
        raw = text.encode()
        return struct.pack("<I", len(raw)) + raw
    return (struct.pack("<I", oid)
            + exo("A kitsune of the savannah.")
            + exo("Eltharion") + exo("Moonwatcher")
            + struct.pack("<H", 0xFFFE)
            + b"po_shkitsune9t_\x00"
            + bytes.fromhex("01010000803f02002c002b00")
            + b"\x86")


def examine_frame(minor, body):
    return (b"P\x1b" + bytes([minor])
            + struct.pack("<I", 6 + len(body)) + body)


CREATURE_FRAME = examine_frame(0x03, creature_body())
PARSED = parse_examine_reply(CREATURE_FRAME)
PANEL = {
    "target_oid": WIRE,
    "description": "A kitsune of the savannah.",
    "first_name": "Eltharion",
    "last_name": "Moonwatcher",
    "name": "Eltharion Moonwatcher",
    "marker": 0xFFFE,
    "portrait": "po_shkitsune9t_",
    "tail_hex": "01010000803f02002c002b00",
    "tail_fields": {"u8_0": 1, "u8_1": 1, "f32": 1.0,
                    "u16_0": 2, "u16_1": 44,
                    "u16_2": 43},
    "trailing": 0x86,
}
PARSED_EXPECTED = {
    "minor": 0x03, "kind": "creature",
    "raw": creature_body().hex(),
    "target_oid": WIRE,
    "strings": [(4, "A kitsune of the savannah."),
                (34, "Eltharion"),
                (47, "Moonwatcher")],
    "strings_heuristic": True,
    "panel": PANEL,
}


class StubPlayer:
    """Tool-layer stub. The default result is derived
    from the real parser output (not hand-rolled), so
    shape drift between examine_witnessed and the tool
    renderer is visible here (#536 class 4). attempts
    records every call; calls only the ones that did
    not raise, so a refusal leg can pin both."""

    def __init__(self):
        self.attempts = []
        self.calls = []
        self.error = None
        self.result = {
            "replied": True,
            "reply": parse_examine_reply(CREATURE_FRAME),
            "elapsed_s": 0.1, "seen": 1,
            "strings_changed": None}

    def examine_witnessed(self, oid, timeout=4.0):
        self.attempts.append((oid, timeout))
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
    check(server.CTX.player is orig,
          "CTX.player restored after stub leg")


def text_out(text):
    return {"content": [{"type": "text", "text": text}],
            "isError": False}


def drain_exact(session, want, label):
    try:
        sent = session._raw_queue.get_nowait()
    except queue.Empty:
        raise AssertionError(
            "check failed: %s\nqueue empty, want %s"
            % (label, want.hex()))
    check_eq(sent, want, label + " golden queued bytes")
    check_eq(session._raw_queue.qsize(), 0,
             label + " queue empty after drain")


def fresh_session():
    s = PlayerSession()
    s.state = "in-world"
    return s


def deliver_later(session, frames, delay=0.05):
    def run():
        time.sleep(delay)
        for frame in frames:
            session._record_examine_replies(frame)
    timer = threading.Thread(target=run)
    timer.start()
    return timer


def main():
    # No bare asserts anywhere in this file: the
    # verdict must not vanish under python3 -O.
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts in file")

    # Registry: exactly one entry, exact advertised
    # surface, handler identity (#536 class 2).
    entries = [t for t in server.TOOLS
               if t["name"] == "player_examine"]
    check_eq(len(entries), 1, "one registry entry")
    entry = entries[0]
    check(entry["handler"] is server.tool_player_examine,
          "registry handler identity")
    check(server._TOOL_MAP["player_examine"] is entry,
          "tool map carries the registry entry")
    check_eq(entry["inputSchema"], {
        "type": "object",
        "properties": {
            "object_id": {"type": "integer"},
            "timeout": {"type": "number"}},
        "required": ["object_id"],
        "additionalProperties": False},
        "registry input schema exact")
    check_eq(entry["description"],
             "Examine an in-world object on the "
             "player session (wire message 6/05): "
             "the server answers with an ExamineGui "
             "panel (major 0x1B, per-type minor - "
             "creature / placeable / door / item / "
             "trap). No action is queued and the "
             "creature does not walk. 'object_id' "
             "is the target's game object id (from "
             "player_perception's object stream or "
             "the roster). Creature replies return "
             "the parsed panel - name, description, "
             "portrait resref (INTERACT.md pass "
             "13); other kinds return their panel "
             "text and raw body. Live-proven: "
             "non-self examine 3/3 with frames "
             "confirmed at the socket, 2026-12-07 "
             "(INTERACT.md pass 14). Requires the "
             "player session in-world.",
             "registry description exact")

    # The stub fixture itself is the real parsed shape.
    check_eq(PARSED, PARSED_EXPECTED,
             "creature frame parses to exact dict")

    # Golden builder bytes per target form.
    for oid, want in sorted(GOLDEN.items()):
        check_eq(build_input_examine(oid), want,
                 "builder golden 0x%08x" % oid)

    def t_panel(stub):
        out = server.tool_player_examine(
            {"object_id": TARGET})
        check_eq(stub.attempts, [(TARGET, 4.0)],
                 "panel leg attempts")
        check_eq(stub.calls, [(TARGET, 4.0)],
                 "panel leg default timeout forwarded")
        check_eq(out, text_out(
            HEADER + "\n"
            "Reply: creature panel (minor 0x03) for "
            "target 0xfffffff5, arrived within 0.1 s.\n"
            "Name: Eltharion Moonwatcher\n"
            "Description: A kitsune of the savannah.\n"
            "Portrait: po_shkitsune9t_ (marker "
            "0xfffe, tail 01010000803f02002c002b00 - "
            "tail semantics open, INTERACT.md "
            "pass 13)\n"
            "No previous panel for this target this "
            "session - this reply is the baseline."),
            "panel leg exact output")
    with_stub(t_panel)

    def t_no_reply(stub):
        for seen, noun in ((0, "replies"),
                           (1, "reply"),
                           (2, "replies")):
            stub.result = {"replied": False,
                           "reply": None,
                           "elapsed_s": 0.5,
                           "seen": seen}
            out = server.tool_player_examine(
                {"object_id": TARGET, "timeout": 0.5})
            check_eq(out, text_out(
                HEADER + "\n"
                "No matching examine reply within "
                "0.5 s (%d new examine %s seen in "
                "the window). That is not proof the "
                "send failed - it queues on the hold "
                "loop - but replies are immediate "
                "when they come (non-self examine "
                "3/3 live 2026-12-07, INTERACT.md "
                "pass 14); check the object id is "
                "live in the stream and retry."
                % (seen, noun)),
                "no-reply exact output seen=%d" % seen)
        check_eq(stub.calls,
                 [(TARGET, 0.5)] * 3,
                 "no-reply timeout forwarded each time")
        # A bool seen is shape drift, floored to 0 in
        # the rendering rather than read as 1.
        stub.result = {"replied": False, "reply": None,
                       "elapsed_s": 0.5, "seen": True}
        out = server.tool_player_examine(
            {"object_id": TARGET, "timeout": 1.5})
        check("(0 new examine replies seen"
              in out["content"][0]["text"],
              "bool seen floored in no-reply text")
        check_eq(out["isError"], False,
                 "no-reply is not an error result")
    with_stub(t_no_reply)

    def t_kinds_and_malformed(stub):
        cases = [
            # Replied but the reply record is missing.
            ({"replied": True, "reply": None,
              "elapsed_s": 0.2, "seen": 1},
             HEADER + "\nReply: <missing/malformed "
             "reply record> arrived within 0.2 s."),
            # Non-creature kind: panel text + raw body.
            ({"replied": True,
              "reply": {"kind": "door", "minor": 0x04,
                        "target_oid": WIRE,
                        "strings": [(4, "Oak door")],
                        "raw": "f5ffff00"},
              "elapsed_s": 0.2, "seen": 1,
              "strings_changed": False},
             HEADER + "\nReply: door panel (minor "
             "0x04) for target 0xfffffff5, arrived "
             "within 0.2 s.\nPanel text: Oak door\n"
             "Raw body (4 bytes): f5ffff00\nPanel "
             "strings unchanged vs previous reply "
             "for this target."),
            # Item kind carries the undecoded note and
            # the changed-strings diff.
            ({"replied": True,
              "reply": {"kind": "item", "minor": 0x02,
                        "target_oid": WIRE,
                        "strings": [(4, "Gem")],
                        "raw": "abcd",
                        "panel": {"strings": []}},
              "elapsed_s": 0.2, "seen": 1,
              "strings_changed": True,
              "strings_added": ["Gem"],
              "strings_removed": []},
             HEADER + "\nReply: item panel (minor "
             "0x02) for target 0xfffffff5, arrived "
             "within 0.2 s.\nPanel text: Gem\nRaw "
             "body (2 bytes): abcd\nIdentified "
             "state: undecoded (no ItemData flag "
             "offset pinned, #105) - the panel "
             "strings are the lore-identify "
             "witness.\nPanel strings CHANGED vs "
             "previous reply for this target: "
             "added=['Gem'] removed=[]."),
            # Invalid minor/target/marker are named,
            # not floored or crashed on.
            ({"replied": True,
              "reply": {"kind": "creature",
                        "minor": "x",
                        "target_oid": True,
                        "panel": {"name": "N",
                                  "portrait": "po_x",
                                  "marker": "y",
                                  "tail_hex": "zz"}},
              "elapsed_s": 0.2, "seen": 1,
              "strings_changed": False},
             HEADER + "\nReply: creature panel "
             "(minor <missing/invalid minor>) for "
             "target <missing/invalid target_oid>, "
             "arrived within 0.2 s.\nName: N\n"
             "Portrait: po_x (marker "
             "<missing/invalid marker>, tail zz - "
             "tail semantics open, INTERACT.md "
             "pass 13)\nPanel strings unchanged vs "
             "previous reply for this target."),
            # Malformed string entries are counted and
            # named; odd-length raw hex is named.
            ({"replied": True,
              "reply": {"kind": "placeable",
                        "minor": 0x04,
                        "target_oid": WIRE,
                        "strings": [(4, "Chest"),
                                    "junk", (9,)],
                        "raw": "abc"},
              "elapsed_s": 0.2, "seen": 1},
             HEADER + "\nReply: placeable panel "
             "(minor 0x04) for target 0xfffffff5, "
             "arrived within 0.2 s.\nPanel text: "
             "Chest\nPanel strings: 2 malformed "
             "string entries named, not rendered.\n"
             "Raw body: <missing/invalid raw hex: "
             "'abc'>\nNo previous panel for this "
             "target this session - this reply is "
             "the baseline."),
            # Empty raw body and a removed-only diff.
            ({"replied": True,
              "reply": {"kind": "trap", "minor": 0x05,
                        "target_oid": WIRE,
                        "strings": [], "raw": ""},
              "elapsed_s": 0.2, "seen": 1,
              "strings_changed": True,
              "strings_added": [],
              "strings_removed": ["Old"]},
             HEADER + "\nReply: trap panel (minor "
             "0x05) for target 0xfffffff5, arrived "
             "within 0.2 s.\nRaw body (0 bytes): \n"
             "Panel strings CHANGED vs previous "
             "reply for this target: added=[] "
             "removed=['Old']."),
        ]
        for result, want_text in cases:
            stub.result = result
            out = server.tool_player_examine(
                {"object_id": TARGET})
            check_eq(out, text_out(want_text),
                     "kind/malformed exact output %r"
                     % (result["reply"],))
        # A non-dict session result reads as no-reply,
        # never as a fabricated panel.
        for result in ("junk", None):
            stub.result = result
            out = server.tool_player_examine(
                {"object_id": TARGET})
            check("No matching examine reply within "
                  "4 s (0 new examine replies seen"
                  in out["content"][0]["text"],
                  "non-dict result %r reads no-reply"
                  % (result,))
            check_eq(out["isError"], False,
                     "non-dict result not error")
    with_stub(t_kinds_and_malformed)

    def t_guards(stub):
        oid_msg = ("player_examine needs integer "
                   "'object_id'")
        range_msg = ("player_examine 'object_id' "
                     "must be a positive 32-bit "
                     "object id")
        timeout_msg = ("player_examine timeout must "
                       "be a finite number of seconds "
                       ">= 0 and <= 60")
        bad = [
            ({}, oid_msg),
            ({"object_id": None}, oid_msg),
            ({"object_id": "nope"}, oid_msg),
            ({"object_id": True},
             oid_msg + ", got True"),
            ({"object_id": 1.5},
             oid_msg + ", got 1.5"),
            ({"object_id": 0}, range_msg + ", got 0"),
            ({"object_id": -1}, range_msg + ", got -1"),
            ({"object_id": 0x100000000},
             range_msg + ", got 4294967296"),
            ({"object_id": TARGET, "timeout": -1},
             timeout_msg + ", got -1"),
            ({"object_id": TARGET, "timeout": "x"},
             timeout_msg + ", got 'x'"),
            ({"object_id": TARGET, "timeout": True},
             timeout_msg + ", got True"),
            ({"object_id": TARGET,
              "timeout": float("nan")},
             timeout_msg + ", got nan"),
            ({"object_id": TARGET,
              "timeout": float("inf")},
             timeout_msg + ", got inf"),
            ({"object_id": TARGET, "timeout": 61},
             timeout_msg + ", got 61"),
            ({"object_id": TARGET, "bogus": 1},
             "player_examine does not take "
             "argument(s) ['bogus']; allowed: "
             "['object_id', 'timeout']"),
        ]
        for args, message in bad:
            expect_raises(
                server.ToolError, message,
                lambda a=args:
                    server.tool_player_examine(a),
                "guard refuses %r" % (args,))
            check_eq(stub.attempts, [],
                     "guard %r never reached session"
                     % (args,))
        # Deliberate coercions stay pinned: a numeric
        # string oid/timeout and timeout 0 are real
        # requests, forwarded exactly.
        stub.result = {"replied": False, "reply": None,
                       "elapsed_s": 0.0, "seen": 0}
        server.tool_player_examine(
            {"object_id": "123", "timeout": "0.5"})
        server.tool_player_examine(
            {"object_id": WIRE, "timeout": 0})
        check_eq(stub.calls, [(123, 0.5), (WIRE, 0.0)],
                 "coerced oid/timeout forwarded exact")
        # Session refusal surfaces with its message;
        # the attempt is recorded, no call completes.
        stub.error = SessionError("not in world")
        expect_raises(
            server.ToolError, "not in world",
            lambda: server.tool_player_examine(
                {"object_id": TARGET}),
            "session refusal surfaces")
        check_eq(stub.attempts[-1], (TARGET, 4.0),
                 "session refusal attempt recorded")
        check_eq(len(stub.calls), 2,
                 "session refusal completed no call")
    with_stub(t_guards)

    # Session level, through the real recorder: a reply
    # for another target does not satisfy the wait; the
    # matching reply (wire high bit set) does, with the
    # full parsed reply pinned.
    s = fresh_session()
    other = examine_frame(0x03, creature_body(0xFFFFFF01))
    timer = deliver_later(s, [other, CREATURE_FRAME])
    res = s.examine_witnessed(TARGET, timeout=3.0)
    timer.join()
    check_eq(res["replied"], True, "match replied")
    check_eq(res["seen"], 2, "match seen counts other")
    check_eq(res["reply"], PARSED_EXPECTED,
             "match reply exact dict")
    check_eq(res["reset"], False, "match not reset")
    check_eq(res["previous_reply"], None,
             "match has no previous baseline")
    check_eq(res["previous_age_s"], None,
             "match previous age none")
    check_eq(res["previous_seq"], None,
             "match previous seq none")
    check_eq(res["strings_changed"], None,
             "match strings baseline")
    check_eq(res["strings_added"], [],
             "match strings added empty")
    check_eq(res["strings_removed"], [],
             "match strings removed empty")
    check(isinstance(res["elapsed_s"], float)
          and 0.0 <= res["elapsed_s"] < 3.0,
          "match elapsed in window: %r"
          % (res["elapsed_s"],))
    receipt = res["receipt"]
    check_eq(receipt["queued"], True, "receipt queued")
    check_eq(receipt["state"], "in-world",
             "receipt state")
    check_eq(receipt["generation"], 0,
             "receipt generation")
    check(isinstance(receipt["queued_at"], float),
          "receipt queued_at is a timestamp")
    drain_exact(s, GOLDEN[TARGET], "match leg")

    # Asked in wire form, answered in roster form: the
    # high-bit mask works in both directions, and the
    # queued bytes carry the wire form asked for.
    s = fresh_session()
    timer = deliver_later(
        s, [examine_frame(0x03, creature_body(TARGET))])
    res = s.examine_witnessed(WIRE, timeout=3.0)
    timer.join()
    check_eq(res["replied"], True, "wire-asked replied")
    check_eq(res["seen"], 1, "wire-asked seen")
    check_eq(res["reply"]["target_oid"], TARGET,
             "wire-asked reply target roster form")
    check_eq(res["reply"]["panel"]["target_oid"],
             TARGET, "wire-asked panel target")
    drain_exact(s, GOLDEN[WIRE], "wire-asked leg")

    # Duplicate matching replies: the first wins and
    # seen stops at it.
    s = fresh_session()
    timer = deliver_later(
        s, [CREATURE_FRAME, CREATURE_FRAME])
    res = s.examine_witnessed(TARGET, timeout=3.0)
    timer.join()
    check_eq(res["replied"], True, "duplicate replied")
    check_eq(res["seen"], 1, "duplicate first wins")
    drain_exact(s, GOLDEN[TARGET], "duplicate leg")

    # Stale baseline: a matching reply already recorded
    # before the send is the previous_reply baseline,
    # never a fresh satisfaction.
    s = fresh_session()
    s._record_examine_replies(CREATURE_FRAME)
    res = s.examine_witnessed(TARGET, timeout=0.05)
    check_eq(res["replied"], False,
             "stale baseline does not satisfy")
    check_eq(res["reply"], None, "stale reply none")
    check_eq(res["seen"], 0, "stale seen zero")
    check_eq(res["previous_reply"], PARSED_EXPECTED,
             "stale previous reply exact")
    check_eq(res["previous_seq"], 1, "stale prev seq")
    check_eq(res["previous_generation"], 0,
             "stale previous generation")
    check(isinstance(res["previous_age_s"], float)
          and res["previous_age_s"] >= 0.0,
          "stale previous age pinned shape")
    drain_exact(s, GOLDEN[TARGET], "stale leg")

    # Silence, near-miss, wrong-minor and malformed
    # legs: none satisfies the wait; seen counts only
    # recorded examine replies.
    silence_cases = [
        ("silence", [], 0),
        ("near-miss oid",
         [examine_frame(
             0x03, creature_body(WIRE ^ 0x01))], 1),
        ("wrong minor",
         [examine_frame(0x07, creature_body())], 0),
        ("wrong major",
         [b"P\x1c\x03"
          + struct.pack(
              "<I", 6 + len(creature_body()))
          + creature_body()], 0),
        ("malformed short body",
         [examine_frame(0x03, b"\xf5\xff")], 1),
    ]
    for label, frames, want_seen in silence_cases:
        s = fresh_session()
        timer = deliver_later(s, frames, delay=0.01)
        res = s.examine_witnessed(TARGET, timeout=0.25)
        timer.join()
        check_eq(res["replied"], False,
                 label + " does not satisfy")
        check_eq(res["reply"], None, label + " reply")
        check_eq(res["seen"], want_seen,
                 label + " seen")
        check(isinstance(res["elapsed_s"], float)
              and res["elapsed_s"] >= 0.2,
              label + " waited the window")
        drain_exact(s, GOLDEN[TARGET], label + " leg")

    # A reply landing after the timeout does not
    # retroactively satisfy the returned result.
    s = fresh_session()
    res = s.examine_witnessed(TARGET, timeout=0.05)
    s._record_examine_replies(CREATURE_FRAME)
    check_eq(res["replied"], False, "late reply result")
    check_eq(res["seen"], 0, "late reply seen")
    drain_exact(s, GOLDEN[TARGET], "late leg")

    # Pre-world gate: refused before any send, exact
    # message, queue untouched.
    s = PlayerSession()
    check_eq(s.state, "disconnected", "fresh state")
    expect_raises(
        SessionError,
        "cannot examine an object while session is "
        "disconnected",
        lambda: s.examine_witnessed(TARGET,
                                    timeout=0.01),
        "pre-world refusal")
    check_eq(s._raw_queue.qsize(), 0,
             "pre-world queue untouched")

    # Session guard matrix: bad oid/timeout refused
    # before any send, message-pinned, queue empty.
    timeout_msg = ("timeout must be a finite number "
                   "of seconds >= 0 and <= 60 "
                   "(0 checks once without waiting)")
    session_bad = [
        (True, 1.0, "object_id must be a target "
                    "object id, got True"),
        (1.5, 1.0, "object_id must be a target "
                   "object id, got 1.5"),
        ("x", 1.0, "object_id must be a target "
                   "object id, got 'x'"),
        (0, 1.0, "must name a target object"),
        (0x80000000, 1.0, "must name a target object"),
        (-1, 1.0, "must name a target object"),
        (0xFFFFFFFF, 1.0, "must name a target object"),
        (TARGET, -1.0, timeout_msg + ", got -1.0"),
        (TARGET, "x", timeout_msg + ", got 'x'"),
        (TARGET, True, timeout_msg + ", got True"),
        (TARGET, math.nan, timeout_msg + ", got nan"),
        (TARGET, math.inf, timeout_msg + ", got inf"),
        (TARGET, 61.0, timeout_msg + ", got 61.0"),
    ]
    for oid, timeout, message in session_bad:
        s = fresh_session()
        expect_raises(
            SessionError, message,
            lambda o=oid, t=timeout:
                s.examine_witnessed(o, timeout=t),
            "session guard %r/%r" % (oid, timeout))
        check_eq(s._raw_queue.qsize(), 0,
                 "session guard %r queue empty" % (oid,))

    print("test_player_examine: PASS (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
