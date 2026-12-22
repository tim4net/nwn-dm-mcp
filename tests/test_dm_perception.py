#!/usr/bin/env python3
"""dm_perception tool test: the DM-side witness for the
cast probe. Pins, in order:
  - the tool refuses when the DM session is
    disconnected (perception needs a live session);
  - the tool renders the DM session's perception
    snapshot - roster, object stream, heard positions,
    and the server texts (18, 0x0b) the DM has heard -
    and names the witness honestly (a cast with no line
    here is not proof it never started; the .bic after
    logout stays the slot witness);
  - the registry carries dm_perception;
  - a bare DMSession fed the live spike captures of
    2026-12-03 records the server text and the tick
    exactly as the player session does - the DM session
    already records the (18, 0x0b) channel, the tool
    only exposes it.

Hardened per #517: every verdict is an explicit check()
that raises, never a bare assert, so the verdict survives
python3 -O (an AST leg scans this file for Assert nodes,
and no dispatch side effect lives inside a check). The
guard matrix varies status() state and snapshot state
independently, so the leg proves which source the guard
reads. Rendering is pinned as exact full lines with a
distinct value per section (no shared name or position
can mask a dropped section), the envelope shape exact,
empty/multi/duplicate/fallback/eviction shapes exact,
malformed snapshots pinned to their exact exception and
message as the source behaves today, the registry entry
pinned whole with one dispatch through _TOOL_MAP, and
the session leg runs a delivery/dispatch matrix (concat,
split, reversed, duplicate, alone, truncated, wrong
type/subtype) with the exact captured text, entry shapes,
and stream counters. ROOT is realpath-based.

Run: python3 tests/test_dm_perception.py
Also under -O: same verdict, same check count.
"""
import ast
import copy
import os
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.session import DMSession  # noqa: E402

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + label)


def expect_raises(exc, fn, label, message=None):
    CHECKS[0] += 1
    try:
        fn()
    except exc as e:
        if message is not None and str(e) != message:
            raise AssertionError(
                label + ": wrong message " + repr(str(e)))
        return
    except Exception as e:  # noqa: BLE001
        raise AssertionError(
            label + ": wrong exception " + repr(e))
    raise AssertionError(label + ": no exception raised")


SERVER_TEXT = bytes.fromhex(
    "50120b44000000cc0037000000"
    "3c63b46a9f3e52756e6e696e67206d6f646966696564207072635f"
    "6f6e656e746572207769746820505720434420636865636b3c2f633e"
    "71")
TICK_54_2 = bytes.fromhex("5036020b0000000000000074")
CAPTURED_TEXT = (">Running modified prc_onenter with PW CD "
                 "check</c>q")
WITNESS_LINE = (
    "Witness note: server texts are the (18, 0x0b) "
    "module/server text channel - on-enter notices, "
    "script feedback, engine notices such as 'You have "
    "begun to rest'. A cast that produced no line here "
    "is not, on its own, proof the cast never started: "
    "whether combat text rides this channel for a "
    "protocol DM seat is the open question (the "
    "(6, 0x12) body-layout suspect is refuted as "
    "prime - casts #8/#10 reach the uses-left gate), "
    "and the .bic after logout stays the slot witness. "
    "No static area directory is appended here - the "
    "DM's current area is not tracked on the wire "
    "(that section is a player-seat feature).")


def make_snap():
    """One snapshot, a distinct value in every section so
    no section can pass on another section's copy."""
    return {
        "state": "snap-state",
        "server_name": "Srv Distinct",
        "module": "mod_distinct",
        "own": {"name": "OwnName", "resref": "ownres",
                "object_id": 0x111},
        "characters": [
            {"name": "CharAlpha", "object_id": 0x222,
             "class_id": 9, "age_s": 3.2},
            {"name": "CharBeta", "object_id": 0x333,
             "class_id": 4, "age_s": 8.5},
            {"name": "CharAlpha", "object_id": 0x222,
             "class_id": 9, "age_s": 3.2},
        ],
        "objects": [
            {"object_id": 0x222, "kind": "creature",
             "position": (40.7, 17.0),
             "target": (41.5, 18.25), "age_s": 1.5},
            {"object_id": 0x444, "kind": "door",
             "name": "ObjName", "position": None,
             "target": None, "age_s": 2.5},
            {"object_id": 0x555, "kind": "placeable",
             "position": (9.0, 8.0), "target": None,
             "age_s": 6.5},
        ],
        "heard_positions": [
            {"speaker_name": "SpeakerOne", "speaker_id": 777,
             "position": [1.0, 2.0, 3.0],
             "text": "heard-one", "channel": "talk",
             "age_s": 12.5},
            {"speaker_name": None, "speaker_id": 888,
             "position": [4.0, 5.0, 6.0],
             "text": "heard-two", "channel": "shout",
             "age_s": 0.5},
        ],
        "server_texts": [
            {"text": "rest text distinct", "age_s": 4.0},
            {"text": "", "age_s": 1.0, "feedback_id": 22,
             "feedback_name": "refusal-name"},
            {"text": "fb no name", "age_s": 2.0,
             "feedback_id": 7},
        ],
        "stream": {"area_loaded_sent": True,
                   "ticks_54_2": 41,
                   "object_messages_5_1": 7,
                   "client_area_messages_4_1": 3,
                   "module_loaded_sent": False},
        "area": {"name": "Area Name", "resref": "area_res",
                 "position": [10.0, 20.0, 0.5],
                 "age_s": 9.5},
    }


EXPECTED_LINES = [
    "Perception for the DM session (Srv Distinct, "
    "module: mod_distinct), state snap-state.",
    "DM character: OwnName (resref ownres, object 0x111). "
    "The DM session has no own position on the wire - "
    "positions below are other creatures', or speakers' "
    "at the moment they spoke.",
    "Current area: Area Name (area_res), landing "
    "(10.0, 20.0, 0.5), announced 9.5 s ago.",
    "Characters in-world (3):",
    "- CharAlpha (object 0x00000222, class 9, "
    "reported 3.2 s ago)",
    "- CharBeta (object 0x00000333, class 4, "
    "reported 8.5 s ago)",
    "- CharAlpha (object 0x00000222, class 9, "
    "reported 3.2 s ago)",
    "Object stream (LIVE, from (5, 1) game-object "
    "updates - event-driven: a position is where the "
    "object was when it last changed, not a continuous "
    "feed):",
    "- CharAlpha object 0x00000222 (creature) "
    "@ (40.7, 17.0) -> moving to (41.5, 18.25) "
    "- updated 1.5 s ago",
    "- ObjName object 0x00000444 (door) "
    "(no position reported) - updated 2.5 s ago",
    "- object 0x00000555 (placeable) @ (9.0, 8.0) "
    "- updated 6.5 s ago",
    "Heard positions (speakers, at the moment they "
    "spoke):",
    '- SpeakerOne @ (1.0, 2.0, 3.0) via talk 12.5 s '
    'ago: "heard-one"',
    '- 888 @ (4.0, 5.0, 6.0) via shout 0.5 s ago: '
    '"heard-two"',
    "Server texts heard:",
    "- (4.0 s ago) rest text distinct",
    "- (1.0 s ago) [feedback 22 refusal-name] ",
    "- (2.0 s ago) [feedback 7] fb no name",
    "Stream: area_loaded_sent=True, (54, 2) ticks=41, "
    "(5, 1) object messages=7, (4, 1) client-area "
    "messages=3, module_loaded_sent=False.",
    WITNESS_LINE,
]
EXPECTED_TEXT = "\n".join(EXPECTED_LINES)


class StubDM:
    """status() state and snapshot are independent, and
    every call is recorded, so guard legs prove which
    source the tool reads and in what order."""

    def __init__(self, status_state="in-world", snap=None,
                 status_obj=None):
        self._status_state = status_state
        self._snap = make_snap() if snap is None else snap
        self._status_obj = status_obj
        self.calls = []

    def status(self):
        self.calls.append("status")
        if self._status_obj is not None:
            return copy.deepcopy(self._status_obj)
        return {"state": self._status_state}

    def perception_snapshot(self):
        self.calls.append("snap")
        return copy.deepcopy(self._snap)


def run_tool(stub, args=None, handler=None):
    orig = server.CTX.session
    server.CTX.session = stub
    try:
        fn = handler or server.tool_dm_perception
        return fn({} if args is None else args)
    finally:
        server.CTX.session = orig


def lines_of(stub, args=None, handler=None):
    out = run_tool(stub, args, handler)
    return out["content"][0]["text"].splitlines()


def main():
    # ---- -O-proof verdict: no bare asserts in this file
    with open(os.path.realpath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    check(not [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)],
          "no Assert nodes (verdict survives -O)")
    check(ROOT == os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))), "ROOT is realpath")

    # ---- guard: status state is the source, snapshot
    # state is not; refusal never reaches the snapshot
    stub = StubDM(status_state="disconnected")
    expect_raises(
        server.ToolError, lambda: run_tool(stub),
        "disconnected status refuses",
        "the DM session is not connected; perception "
        "needs a live session")
    check(stub.calls == ["status"],
          "refusal does not read the snapshot")
    snap = make_snap()
    snap["state"] = "disconnected"
    stub = StubDM(status_state="in-world", snap=snap)
    got = lines_of(stub)
    check(got[0] == "Perception for the DM session "
          "(Srv Distinct, module: mod_distinct), "
          "state disconnected.",
          "snapshot disconnected does not refuse")
    check(stub.calls == ["status", "snap"],
          "guard reads status then snapshot")
    for state in ("connecting", "in-world",
                  "character-select", "", None):
        stub = StubDM(status_state=state)
        got = lines_of(stub)
        check(got == EXPECTED_LINES,
              "status state %r renders" % (state,))
        check(stub.calls == ["status", "snap"],
              "status state %r call order" % (state,))
    stub = StubDM(status_obj={})
    expect_raises(KeyError, lambda: run_tool(stub),
                  "status without state", "'state'")
    check(stub.calls == ["status"],
          "status KeyError before snapshot")
    stub = StubDM(status_obj=None)
    # status_obj None means the default shape; use a
    # status returning None via a sentinel object instead
    stub.status = lambda: None
    expect_raises(
        TypeError, lambda: run_tool(stub),
        "status None",
        "'NoneType' object is not subscriptable")

    # ---- args are ignored whole, whatever their shape
    for args in ({}, {"x": 1}, None, "junk", [], 42):
        stub = StubDM()
        out = run_tool(stub, args=args)
        check(out == {"content": [{"type": "text",
                                   "text": EXPECTED_TEXT}],
                      "isError": False},
              "args %r ignored, envelope exact" % (args,))
        check(stub.calls == ["status", "snap"],
              "args %r call order" % (args,))

    # ---- empty sections are stated / omitted exactly
    snap = make_snap()
    snap.update(characters=[], objects=[],
                heard_positions=[], server_texts=[])
    check(lines_of(StubDM(snap=snap)) == [
        EXPECTED_LINES[0], EXPECTED_LINES[1],
        EXPECTED_LINES[2], "Characters in-world (0):",
        "Server texts heard: none yet on this session.",
        EXPECTED_LINES[18], WITNESS_LINE],
        "empty sections exact lines")
    snap = make_snap()
    del snap["objects"]
    check(lines_of(StubDM(snap=snap)) ==
          EXPECTED_LINES[:7] + EXPECTED_LINES[11:],
          "missing objects key omits object section")

    # ---- fallbacks: unnamed server/module/own, no area,
    # area without a display name, stream defaults
    snap = make_snap()
    snap.update(server_name=None, module="", area=None)
    snap["own"] = {"name": None, "resref": None,
                   "object_id": 0}
    got = lines_of(StubDM(snap=snap))
    check(got[:3] == [
        "Perception for the DM session "
        "((unnamed server), module: ?), state snap-state.",
        "DM character: (unknown) (resref ?, object ?). "
        "The DM session has no own position on the wire "
        "- positions below are other creatures', or "
        "speakers' at the moment they spoke.",
        "Current area: unknown (no (4, 1) ClientArea "
        "announce heard yet)."],
        "fallback header lines exact")
    check(got[3:] == EXPECTED_LINES[3:],
          "fallback leg rest unchanged")
    snap = make_snap()
    snap["area"] = {"name": None, "resref": "only_res",
                    "position": [1, 2, 3], "age_s": 0}
    check(lines_of(StubDM(snap=snap))[2] ==
          "Current area: only_res, landing (1, 2, 3), "
          "announced 0 s ago.",
          "area without display name")
    snap = make_snap()
    del snap["area"]
    check(lines_of(StubDM(snap=snap))[2] ==
          "Current area: unknown (no (4, 1) ClientArea "
          "announce heard yet).",
          "missing area key reads unknown")
    snap = make_snap()
    snap["stream"] = {"area_loaded_sent": False,
                      "ticks_54_2": 0}
    check(lines_of(StubDM(snap=snap))[18] ==
          "Stream: area_loaded_sent=False, (54, 2) "
          "ticks=0, (5, 1) object messages=0, (4, 1) "
          "client-area messages=0, "
          "module_loaded_sent=None.",
          "stream optional counters default")

    # ---- eviction header states exact counts, and only
    # when older texts were actually dropped
    snap = make_snap()
    snap["server_texts_total"] = 10
    snap["server_texts_dropped"] = 7
    check(lines_of(StubDM(snap=snap))[14] ==
          "Server texts heard (showing 3 of 10; 7 older "
          "evicted from the ring):",
          "eviction header exact counts")
    snap = make_snap()
    snap["server_texts_total"] = 3
    snap["server_texts_dropped"] = 0
    check(lines_of(StubDM(snap=snap))[14] ==
          "Server texts heard:",
          "no eviction, plain header")

    # ---- malformed snapshots: exact exception + message
    def mutated(fn):
        snap = make_snap()
        fn(snap)
        return StubDM(snap=snap)

    malformed = [
        ("no own", lambda s: s.pop("own"),
         KeyError, "'own'"),
        ("own None", lambda s: s.update(own=None),
         TypeError, "'NoneType' object is not subscriptable"),
        ("no characters", lambda s: s.pop("characters"),
         KeyError, "'characters'"),
        ("no heard", lambda s: s.pop("heard_positions"),
         KeyError, "'heard_positions'"),
        ("no server texts", lambda s: s.pop("server_texts"),
         KeyError, "'server_texts'"),
        ("no stream", lambda s: s.pop("stream"),
         KeyError, "'stream'"),
        ("stream no ticks",
         lambda s: s["stream"].pop("ticks_54_2"),
         KeyError, "'ticks_54_2'"),
        ("stream no area_loaded",
         lambda s: s["stream"].pop("area_loaded_sent"),
         KeyError, "'area_loaded_sent'"),
        ("char no class",
         lambda s: s["characters"][0].pop("class_id"),
         KeyError, "'class_id'"),
        ("object no kind",
         lambda s: s["objects"][0].pop("kind"),
         KeyError, "'kind'"),
        ("heard short position",
         lambda s: s["heard_positions"][0].update(
             position=[1, 2]),
         ValueError,
         "not enough values to unpack (expected 3, got 2)"),
        ("text no age",
         lambda s: s["server_texts"][0].pop("age_s"),
         KeyError, "'age_s'"),
    ]
    for label, fn, exc, message in malformed:
        stub = mutated(fn)
        expect_raises(exc, lambda stub=stub: run_tool(stub),
                      "malformed " + label, message)
        check(stub.calls == ["status", "snap"],
              "malformed " + label + " call order")
    stub = StubDM()
    stub.perception_snapshot = lambda: None
    expect_raises(
        TypeError, lambda: run_tool(stub), "snapshot None",
        "'NoneType' object is not subscriptable")

    # ---- registry: whole entry pinned, dispatch through
    # the map reaches the same render
    entry = server._TOOL_MAP["dm_perception"]
    check({k: v for k, v in entry.items()
           if k != "handler"} == {
        "name": "dm_perception",
        "description":
            "What the DM session can currently perceive: "
            "the in-world roster (names, classes, object "
            "ids - no positions), the live object stream "
            "((5, 1) game-object updates, elicited by "
            "(3, 2) ModuleLoaded: other creatures' "
            "positions as they change, with movement "
            "targets, plus the area's object ids), "
            "positions of speakers heard (full-form chat "
            "carries the speaker's true position), server "
            "text messages (18, 0x0b), and the stream "
            "state. The cast probe's DM-side witness: "
            "dm_chat carries chat only, not combat - a "
            "cast line, if the server sends one, can only "
            "show in the server texts here. The tool "
            "reports exactly what the DM session heard; "
            "it does not claim combat text rides the "
            "(18, 0x0b) channel.",
        "inputSchema": {"type": "object",
                        "properties": {}}},
        "registry entry exact")
    check(entry["handler"] is server.tool_dm_perception,
          "registry handler identity")
    stub = StubDM()
    out = run_tool(stub, handler=entry["handler"])
    check(out == {"content": [{"type": "text",
                               "text": EXPECTED_TEXT}],
                  "isError": False},
          "dispatch through registry renders exact")
    check(stub.calls == ["status", "snap"],
          "registry dispatch call order")

    # ---- session level: delivery/dispatch matrix on the
    # live spike captures, exact text and counters
    def session_leg(chunks):
        sess = DMSession()
        for chunk in chunks:
            sess._handle_data_payload(chunk)
        snap = sess.perception_snapshot()
        msgs = []
        for entry_msg in sess.server_messages:
            entry_msg = dict(entry_msg)
            received = entry_msg.pop("received_at")
            check(isinstance(received, float),
                  "server message received_at is float")
            msgs.append(entry_msg)
        texts = []
        for entry_text in snap["server_texts"]:
            entry_text = dict(entry_text)
            age = entry_text.pop("age_s")
            check(0 <= age < 5, "server text age fresh")
            texts.append(entry_text)
        stream = dict(snap["stream"])
        samples = []
        for sample in stream["major18_samples"]:
            sample = dict(sample)
            age = sample.pop("age_s")
            check(0 <= age < 5, "major18 sample age fresh")
            samples.append(sample)
        stream["major18_samples"] = samples
        return (sess.stream_ticks, msgs, texts,
                snap["server_texts_total"],
                snap["server_texts_dropped"], stream,
                snap["state"])

    def stream_expected(ticks, total, by_minor, samples):
        return {
            "area_loaded_sent": False,
            "ticks_54_2": ticks,
            "object_messages_5_1": 0,
            "client_area_messages_4_1": 0,
            "module_loaded_sent": False,
            "recorder_errors": {},
            "repository_conflicts": 0,
            "party_messages_total": 0,
            "unparsed_tails_5_1": {},
            "unparsed_tail_samples": [],
            "player_update_rest_samples": [],
            "object_update_events": [],
            "object_update_events_total": 0,
            "object_stream_deletes": [],
            "object_stream_deletes_total": 0,
            "player_update_rest_samples_total": 0,
            "major18_messages_total": total,
            "major18_by_minor": by_minor,
            "major18_samples": samples,
            "repository_items": None,
            "repository_items_by_tag": {},
        }

    def msg_expected(seq):
        return {"text": CAPTURED_TEXT,
                "text_truncated": False,
                "raw": SERVER_TEXT.hex(), "seq": seq}

    def text_expected(seq):
        return {"text": CAPTURED_TEXT,
                "text_truncated": False, "seq": seq,
                "feedback_id": 204,
                "feedback_name": "SEND_MESSAGE_TO_PC"}

    sample_0b = {"minor": 11, "body_len": 62,
                 "body_hex": SERVER_TEXT[7:].hex()}
    one_text = ([msg_expected(1)], [text_expected(1)], 1, 0)
    legs = [
        ("concat", [SERVER_TEXT + TICK_54_2], 1,
         one_text, stream_expected(
             1, 1, {"0x0b": 1}, [sample_0b])),
        ("separate payloads", [SERVER_TEXT, TICK_54_2], 1,
         one_text, stream_expected(
             1, 1, {"0x0b": 1}, [sample_0b])),
        ("reversed", [TICK_54_2 + SERVER_TEXT], 1,
         one_text, stream_expected(
             1, 1, {"0x0b": 1}, [sample_0b])),
        # Split mid-frame across payloads: the handler is
        # per-datagram, the text frame is lost whole and
        # only the intact tick in the second chunk lands.
        ("split mid-text",
         [SERVER_TEXT[:10], SERVER_TEXT[10:] + TICK_54_2],
         1, ([], [], 0, 0),
         stream_expected(1, 0, {}, [])),
        ("duplicate text", [SERVER_TEXT + SERVER_TEXT], 0,
         ([msg_expected(1), msg_expected(2)],
          [text_expected(1), text_expected(2)], 2, 0),
         stream_expected(0, 2, {"0x0b": 2},
                         [sample_0b, sample_0b])),
        ("tick alone", [TICK_54_2], 1, ([], [], 0, 0),
         stream_expected(1, 0, {}, [])),
        ("duplicate tick", [TICK_54_2 + TICK_54_2], 2,
         ([], [], 0, 0), stream_expected(2, 0, {}, [])),
        ("text alone", [SERVER_TEXT], 0, one_text,
         stream_expected(0, 1, {"0x0b": 1}, [sample_0b])),
        ("truncated text", [SERVER_TEXT[:20]], 0,
         ([], [], 0, 0), stream_expected(0, 0, {}, [])),
        ("truncated tick", [TICK_54_2[:8]], 0,
         ([], [], 0, 0), stream_expected(0, 0, {}, [])),
        ("empty payload", [b""], 0, ([], [], 0, 0),
         stream_expected(0, 0, {}, [])),
    ]
    wrong_sub = bytearray(SERVER_TEXT)
    wrong_sub[2] = 0x0C
    legs.append(
        ("wrong subtype", [bytes(wrong_sub)], 0,
         ([], [], 0, 0),
         stream_expected(
             0, 1, {"0x0c": 1},
             [{"minor": 12, "body_len": 62,
               "body_hex": SERVER_TEXT[7:].hex()}])))
    wrong_type = bytearray(SERVER_TEXT)
    wrong_type[1] = 0x13
    legs.append(
        ("wrong type", [bytes(wrong_type)], 0,
         ([], [], 0, 0), stream_expected(0, 0, {}, [])))
    for label, chunks, ticks, texts, stream in legs:
        got = session_leg(chunks)
        check(got == (ticks, texts[0], texts[1], texts[2],
                      texts[3], stream, "disconnected"),
              "session leg " + label)

    # ---- fresh session snapshot shape, whole
    snap = DMSession().perception_snapshot()
    check(sorted(snap.keys()) == [
        "area", "characters", "heard_positions", "module",
        "objects", "own", "server_name", "server_texts",
        "server_texts_dropped", "server_texts_total",
        "server_texts_truncated", "state", "stream"],
        "fresh snapshot keys exact")
    check({k: snap[k] for k in (
        "state", "server_name", "module", "own",
        "characters", "objects", "heard_positions",
        "server_texts", "server_texts_total",
        "server_texts_dropped",
        "server_texts_truncated", "area")} == {
        "state": "disconnected", "server_name": None,
        "module": None,
        "own": {"name": None, "resref": None,
                "object_id": None,
                "object_id_ambiguous": False,
                "same_name_object_ids": []},
        "characters": [], "objects": [],
        "heard_positions": [], "server_texts": [],
        "server_texts_total": 0, "server_texts_dropped": 0,
        "server_texts_truncated": False, "area": None},
        "fresh snapshot values exact")
    check(snap["stream"] ==
          stream_expected(0, 0, {}, []),
          "fresh snapshot stream exact")

    print("test_dm_perception: PASS (%d checks)"
          % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
