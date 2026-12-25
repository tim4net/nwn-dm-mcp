#!/usr/bin/env python3
"""#347 recorder/snapshot residual, audit-hardened (#692).

Every verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O (the
old file had 37 bare asserts in one main() and printed PASS
unconditionally). An AST self-check pins zero bare asserts, a
negative control proves check() can fail, and the final line
pins the exact test/check totals, identical plain/-O.

Audit classes closed: (1) counted checks, pinned totals;
(2) refusal legs pin the exact message and unchanged state
(totals, seq heads, config/sink pair identity) before any
detach; (3) party ring 199/200/201 boundary, since_seq
0/head/head+1, limit 1/200/201, combined slicing, exact entry
readback, populated chat matrix with eviction, limit/since_seq
slicing and snapshot-mutation isolation for party and chat;
(4) join event exact fields, two joiners, own-vs-other,
rename/refresh no second join, attach wrong-type config,
reconfigure over a live pair, recording after detach,
qualification-failure event absence + census + entry fields,
containment with party/chat/server/roster all present and
each recorder raising in turn plus repeat-failure increments;
(5) tick multiplicity framed and in tail, truncated/signature
-only frames, exact retained server text per truncation shape
(newline, carriage return, leading/trailing break, short-run
noise); (6) unconditional per-batch object readback of every
field, unknown-kind and malformed-record legs, per-op
repository conflict census with known-oid move/delete, and
element-matched deep-copy mutation on every snapshot surface;
(7) area transition same-area no-bump, resref/oid change bump,
refreshed entry not stale, roster staleness neighbours with
age/order readback, full pin-revalidation matrix (absent,
mismatch, rename, rejoin, in_world_at unset, move-down window
open/closed, insertion order).

Residuals pinned as-is, not endorsed: a raising qualify_chat
is contained with no recorder-error census and no event; two
framed ticks in an unwalked tail count once (fallback kinds
dedupe) while two walked ticks count twice; a tick split
across payloads counts zero; an unknown object-stream kind
mints a creature entry; server text keeps only the longest
printable run (flagged truncated only when a dropped run is
substantial); roster stale flips past 120 s, not at the
~75-95 s reap window the comment cites.

Run: python3 tests/test_recorder_snapshot_347_residual.py
"""
import ast
import copy
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import session as sess_mod  # noqa: E402
from nwn_dm_mcp.events import EventSink, SeatEventConfig  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

CHECKS = [0]
EXPECTED_CHECKS = 384
EXPECTED_TESTS = 7


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


def check_eq(got, want, msg):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (msg, got, want))


def msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    b = text.encode()
    return struct.pack("<I", len(b)) + b


def p3103(oid, first, last=""):
    body = struct.pack("<I", oid) + exo(first) + exo(last)
    body += struct.pack("<H", 0xFFFF)
    body += b"po_hu_m_01".ljust(16, b"\x00")
    body += bytes([0x01, 0x04, 0x01, 0xD1])
    return msg(0x31, 0x03, body)


def chat_msg(text, oid=0x7FFFFFFB):
    return msg(0x09, 0x01,
               struct.pack("<I", oid) + exo(text) + b"\x00")


def server_msg(body):
    return msg(0x12, 0x0B, b"\xcc\x00\x37\x00\x00\x00" + body)


def refusal(fn, want_msg, state_fn, label):
    """Refusal pins exact reason and unchanged state."""
    before = state_fn()
    try:
        fn()
    except ValueError as exc:
        check_eq(str(exc), want_msg, label + " reason")
    else:
        raise AssertionError(label + " accepted")
    check_eq(state_fn(), before, label + " state unchanged")


def test_self_check():
    tree = ast.parse(open(os.path.abspath(__file__)).read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check() cannot fail")
    check_eq(CHECKS[0], before + 1, "negative control counted")


def test_party_chat_rings():
    # Boundary neighbours both sides of the 200 cap.
    for n, want_len, want_first in ((199, 199, 1),
                                    (200, 200, 1),
                                    (201, 200, 2)):
        s = PlayerSession()
        for i in range(n):
            s._record_party(msg(0x0E, 0x03,
                                struct.pack("<I", i)))
        snap = s.party_snapshot()
        check_eq(len(snap), want_len, "party len n=%d" % n)
        check_eq(s.party_messages_total, n, "party total")
        check_eq(snap[0]["seq"], want_first, "party first seq")
        check_eq(snap[-1]["seq"], n, "party last seq")
        check_eq(snap[0]["major"], 0x0E, "party major pinned")
        check_eq(snap[0]["minor"], 0x03, "party minor pinned")
        check_eq(snap[0]["body"],
                 struct.pack("<I", want_first - 1).hex(),
                 "party body content pinned, not just seq")
        check_eq([m["seq"] for m in snap],
                 list(range(want_first, n + 1)),
                 "party seqs contiguous across eviction seam")
    # Slicing matrix on the 250-in shape.
    s = PlayerSession()
    for i in range(250):
        s._record_party(msg(0x0E, 0x03, struct.pack("<I", i)))
    cases = [
        (dict(since_seq=0), list(range(51, 251))),
        (dict(since_seq=50), list(range(51, 251))),
        (dict(since_seq=248), [249, 250]),
        (dict(since_seq=250), []),
        (dict(since_seq=251), []),
        (dict(limit=1), [250]),
        (dict(limit=2), [249, 250]),
        (dict(limit=200), list(range(51, 251))),
        (dict(limit=201), list(range(51, 251))),
        (dict(limit=2, since_seq=248), [249, 250]),
        (dict(limit=10, since_seq=248), [249, 250]),
        (dict(limit=1, since_seq=0), [250]),
    ]
    for kw, want in cases:
        check_eq([m["seq"] for m in s.party_snapshot(**kw)],
                 want, "party slice %r" % (kw,))
    # Snapshot mutation isolation (element-matched).
    snap = s.party_snapshot(limit=1)
    snap[0]["seq"] = 999
    snap[0]["body"] = "ff"
    again = s.party_snapshot(limit=1)
    check_eq(again[0]["seq"], 250, "party snap seq isolated")
    check_eq(again[0]["body"], struct.pack("<I", 249).hex(),
             "party snap body isolated")
    # Refusals: reason + unchanged total/head.
    def pstate():
        return (s.party_messages_total,
                [m["seq"] for m in s.party_snapshot(limit=2)])
    for kw, want in [
            (dict(limit=0),
             "limit must be a positive int, got 0"),
            (dict(limit=-1),
             "limit must be a positive int, got -1"),
            (dict(limit=True),
             "limit must be a positive int, got True"),
            (dict(limit="5"),
             "limit must be a positive int, got '5'"),
            (dict(since_seq=-1),
             "since_seq must be a non-negative int or None, "
             "got -1"),
            (dict(since_seq=1.5),
             "since_seq must be a non-negative int or None, "
             "got 1.5"),
            (dict(since_seq=True),
             "since_seq must be a non-negative int or None, "
             "got True")]:
        refusal(lambda kw=kw: s.party_snapshot(**kw), want,
                pstate, "party %r" % (kw,))

    # Populated chat matrix: ordering, slicing, eviction.
    s = PlayerSession()
    check_eq(s.chat_snapshot(limit=5, since_seq=0), [],
             "chat empty positive")
    for i in range(210):
        s._record_chat(chat_msg("m%d" % i))
    snap = s.chat_snapshot(limit=500)
    check_eq(len(snap), 200, "chat ring cap 200")
    check_eq([e["seq"] for e in snap], list(range(11, 211)),
             "chat seqs contiguous after eviction")
    check_eq(snap[0]["text"], "m10", "chat first text")
    check_eq(snap[-1]["text"], "m209", "chat last text")
    check_eq(len(s.chat_snapshot()), 20,
             "chat default limit 20")
    check_eq([e["text"] for e in s.chat_snapshot(limit=3)],
             ["m207", "m208", "m209"], "chat limit slice")
    check_eq([e["seq"] for e in
              s.chat_snapshot(limit=500, since_seq=208)],
             [209, 210], "chat since_seq slice")
    check_eq(s.chat_snapshot(limit=500, since_seq=210), [],
             "chat since_seq at head empty")
    check_eq(s.chat_snapshot(limit=500, since_seq=211), [],
             "chat since_seq past head empty")
    check_eq([e["seq"] for e in
              s.chat_snapshot(limit=2, since_seq=0)],
             [209, 210], "chat combined limit+since_seq")
    entry = snap[-1]
    check_eq(entry["channel"], "talk", "chat channel")
    check_eq(entry["speaker_id"], 0x7FFFFFFB, "chat speaker")
    check_eq(entry["wire_oid"], 0x7FFFFFFB, "chat wire oid")
    check_eq(entry["decode_lossy"], False, "chat lossy flag")
    check_eq(entry["tail_ok"], True, "chat tail flag")
    # Mutation isolation, element-matched.
    snap[-1]["text"] = "mutated"
    check_eq(s.chat_snapshot(limit=1)[0]["text"], "m209",
             "chat snap isolated")
    def cstate():
        return [e["seq"] for e in s.chat_snapshot(limit=3)]
    for kw, want in [
            (dict(limit=0),
             "limit must be a positive int, got 0"),
            (dict(limit=-1),
             "limit must be a positive int, got -1"),
            (dict(limit="5"),
             "limit must be a positive int, got '5'"),
            (dict(limit=2.0),
             "limit must be a positive int, got 2.0"),
            (dict(since_seq=-2),
             "since_seq must be a non-negative int or None, "
             "got -2"),
            (dict(since_seq=True),
             "since_seq must be a non-negative int or None, "
             "got True")]:
        refusal(lambda kw=kw: s.chat_snapshot(**kw), want,
                cstate, "chat %r" % (kw,))


def test_join_attach_qualify():
    cfg = SeatEventConfig(seat="t", own_names=("Hero",))
    s = PlayerSession()
    sink = EventSink(None)
    s.configure_events(cfg, sink)
    # Duplicate in one payload: one join, exact fields.
    s._record_roster(p3103(0x7FFFFFFB, "Hero")
                     + p3103(0x7FFFFFFB, "Hero"))
    joins = [e for e in sink.events if e["kind"] == "join"]
    check_eq(len(joins), 1, "duplicate payload one join")
    check_eq(len(sink.events), 1, "no other event kinds")
    e = joins[0]
    check_eq(e["seat"], "t", "join seat")
    check_eq(e["character"], "Hero", "join character")
    check_eq(e["object_id"], 0x7FFFFFFB, "join oid")
    check_eq(e["class_id"], 4, "join class")
    check_eq(e["self"], True, "join self for own name")
    check_eq(e["seq"], 1, "join seq")
    # Refresh and rename are not second joins; roster updates.
    s._record_roster(p3103(0x7FFFFFFB, "Hero"))
    s._record_roster(p3103(0x7FFFFFFB, "HeroRenamed"))
    check_eq(len([e for e in sink.events
                  if e["kind"] == "join"]), 1,
             "refresh/rename no second join")
    roster = s.roster_snapshot()
    check_eq(len(roster), 1, "roster one entry")
    check_eq(roster[0]["name"], "HeroRenamed",
             "roster rename readback")
    check_eq(roster[0]["first_name"], "HeroRenamed",
             "roster first name")
    check_eq(roster[0]["portrait"], "po_hu_m_01",
             "roster portrait")
    check_eq(roster[0]["stale"], False, "roster fresh")
    # Second distinct joiner, own-vs-other.
    s._record_roster(p3103(0x7FFFFFFA, "Other"))
    joins = [e for e in sink.events if e["kind"] == "join"]
    check_eq(len(joins), 2, "two distinct joiners")
    check_eq(joins[1]["character"], "Other", "second joiner")
    check_eq(joins[1]["self"], False, "other not self")
    check_eq(joins[1]["seq"], 2, "second join seq")
    check_eq([r["object_id"] for r in s.roster_snapshot()],
             [0x7FFFFFFB, 0x7FFFFFFA],
             "roster order oid descending")

    # Attach refusals pin reason + pair identity, checked
    # before any detach can mask a half-assigned pair.
    def pair():
        return (id(s.event_config), id(s.event_sink))
    both = ("configure_events needs both config and sink, "
            "or both None to detach")
    refusal(lambda: s.configure_events(cfg, None), both,
            pair, "half-None cfg")
    refusal(lambda: s.configure_events(None, sink), both,
            pair, "half-None sink")
    refusal(lambda: s.configure_events(sink, cfg),
            "configure_events config must be a "
            "SeatEventConfig, got EventSink", pair, "swapped")
    refusal(lambda: s.configure_events(object(), sink),
            "configure_events config must be a "
            "SeatEventConfig, got object", pair,
            "wrong-type config")
    refusal(lambda: s.configure_events("cfg", sink),
            "configure_events config must be a "
            "SeatEventConfig, got str", pair, "str config")
    refusal(lambda: s.configure_events(cfg, object()),
            "configure_events sink must provide emit(), "
            "got object", pair, "non-sink")
    check(s.event_config is cfg and s.event_sink is sink,
          "live pair survives every refusal")
    # Reconfigure over a live pair routes to the new sink.
    sink2 = EventSink(None)
    s.configure_events(cfg, sink2)
    check(s.event_sink is sink2, "reconfigure swaps sink")
    s._record_roster(p3103(0x7FFFFFF9, "Third"))
    check_eq(len(sink.events), 2, "old sink gets nothing new")
    check_eq(len(sink2.events), 1, "new sink gets join")
    check_eq(sink2.events[0]["character"], "Third",
             "reconfigured join character")
    # Detach is legitimate; recording continues, emits stop.
    s.configure_events(None, None)
    check(s.event_config is None and s.event_sink is None,
          "detach clears pair")
    s._record_roster(p3103(0x7FFFFFF8, "Fourth"))
    check_eq(len(s.roster), 4, "recording after detach")
    check_eq(len(sink2.events), 1, "no emit after detach")

    # Qualification boom: contained, text survives, and the
    # residual is pinned - no event, no error census.
    s = PlayerSession()
    sink = EventSink(None)
    s.configure_events(cfg, sink)
    orig = sess_mod.qualify_chat

    def boom(config, entry):
        raise RuntimeError("qualify bug")

    sess_mod.qualify_chat = boom
    try:
        s._record_chat(chat_msg("hello"))
    finally:
        sess_mod.qualify_chat = orig
    check(sess_mod.qualify_chat is orig,
          "qualify_chat restored after boom")
    snap = s.chat_snapshot()
    check_eq([e["text"] for e in snap], ["hello"],
             "chat text survives qualify boom")
    check_eq(snap[0]["seq"], 1, "chat seq after boom")
    check_eq(snap[0]["speaker_id"], 0x7FFFFFFB,
             "chat speaker after boom")
    check_eq(sink.events, [], "qualify boom emits no event")
    check_eq(s.recorder_errors, {},
             "residual: qualify boom not censused")
    # Recorder still works after the contained failure.
    s._record_chat(chat_msg("again"))
    check_eq([e["text"] for e in s.chat_snapshot()],
             ["hello", "again"], "chat continues after boom")


def test_containment():
    payload = (p3103(0x7FFFFFFB, "Hero")
               + msg(0x0E, 0x03, b"\x01\x00\x00\x00")
               + chat_msg("hi there")
               + server_msg(b"server notice\x71"))
    surfaces = {
        "roster": lambda s: len(s.roster),
        "party": lambda s: len(s.party_snapshot()),
        "chat": lambda s: len(s.chat_snapshot()),
        "server_messages": lambda s: len(s.server_messages),
    }
    for bad in ("roster", "party", "chat", "server_messages"):
        s = PlayerSession()

        def raiser(p):
            raise RuntimeError("recorder bug")

        setattr(s, "_record_" + bad, raiser)
        s._handle_data_payload(payload)
        for name, fn in surfaces.items():
            check_eq(fn(s), 0 if name == bad else 1,
                     "contain %s: %s surface" % (bad, name))
        check_eq(s.recorder_errors, {bad: 1},
                 "contain %s census" % bad)
        perc = s.perception_snapshot()
        check_eq(perc["stream"]["recorder_errors"], {bad: 1},
                 "contain %s perception census" % bad)
        # Repeat failure increments, others keep recording.
        s._handle_data_payload(payload)
        check_eq(s.recorder_errors, {bad: 2},
                 "contain %s repeat increments" % bad)
        for name, fn in surfaces.items():
            if name != bad:
                check(fn(s) >= 1,
                      "contain %s: %s still records"
                      % (bad, name))
    # Clean payload: every class present, no census.
    s = PlayerSession()
    s._handle_data_payload(payload)
    for name, fn in surfaces.items():
        check_eq(fn(s), 1, "clean payload %s" % name)
    check_eq(s.recorder_errors, {}, "clean payload no census")
    check_eq(s.chat_snapshot()[0]["text"], "hi there",
             "clean payload chat text")
    check_eq(s.server_messages[0]["text"], "server noticeq",
             "clean payload server text")


def test_ticks_server_text():
    tick = bytes.fromhex("5036020b0000000000000074")
    junk = (b"P\x09\x01" + struct.pack("<I", 9999)
            + b"chat text P\x36\x02 more text here")
    cases = [
        ("signature in unwalked text", junk, 0),
        ("framed tick in tail", junk[:10] + tick, 1),
        ("two tail ticks dedupe (residual)",
         junk[:10] + tick + tick, 1),
        ("one walked tick", tick, 1),
        ("two walked ticks", tick + tick, 2),
        ("three walked ticks", tick * 3, 3),
        ("truncated tick frame", tick[:8], 0),
        ("signature only", b"P\x36\x02", 0),
        ("walked plus tail tick", tick + junk[:10] + tick, 2),
        ("empty payload", b"", 0),
    ]
    for label, payload, want in cases:
        s = PlayerSession()
        s._record_server_messages(payload)
        check_eq(s.stream_ticks, want, "tick " + label)
        check_eq(s.first_stream_tick_at is not None, want > 0,
                 "tick first stamp " + label)
        check_eq(len(s.entry_timeline), 1 if want else 0,
                 "tick timeline entries " + label)
    # Split across payloads counts zero (residual).
    s = PlayerSession()
    s._record_server_messages(tick[:6])
    s._record_server_messages(tick[6:])
    check_eq(s.stream_ticks, 0, "tick split across payloads")
    # Exact retained text per truncation shape.
    shapes = [
        (b"plain notice text\x71", "plain notice textq",
         False),
        (b"first half here\nsecond half operative\x71",
         "second half operativeq", True),
        (b"ab\nlonger fragment here\x71",
         "longer fragment hereq", False),
        (b"longer fragment here\nab\x71",
         "longer fragment here", True),
        (b"aaa bbb\nccc ddd\x71", "ccc dddq", True),
        (b"\nlead text here\x71", "lead text hereq", False),
        (b"trail text here\n\x71", "trail text here", False),
        (b"one two\rthree four\x71", "three fourq", True),
    ]
    for body, want_text, want_trunc in shapes:
        s = PlayerSession()
        s._record_server_messages(server_msg(body))
        check_eq(len(s.server_messages), 1,
                 "server one entry %r" % body)
        entry = s.server_messages[0]
        check_eq(entry["text"], want_text,
                 "server retained text %r" % body)
        check_eq(entry["text_truncated"], want_trunc,
                 "server truncated flag %r" % body)
        check_eq(entry["seq"], 1, "server seq")
        check_eq(s.server_messages_total, 1, "server total")
        perc = s.perception_snapshot()
        check_eq(perc["server_texts"][0]["text"], want_text,
                 "perception server text %r" % body)
        check_eq(perc["server_texts"][0]["text_truncated"],
                 want_trunc, "perception truncated %r" % body)
    # Seq increments across messages.
    s = PlayerSession()
    s._record_server_messages(server_msg(b"first notice\x71")
                              + server_msg(b"second notice\x71"))
    check_eq([e["seq"] for e in s.server_messages], [1, 2],
             "server seq increments")
    check_eq(s.server_messages_total, 2, "server total two")


def drive_batches(s, batches):
    orig = sess_mod.parse_object_update
    try:
        for batch in batches:
            sess_mod.parse_object_update = (
                lambda raw, b=batch: copy.deepcopy(b))
            s._record_object_stream(msg(0x05, 0x01, b"\x00" * 8))
            yield batch
    finally:
        sess_mod.parse_object_update = orig


def test_object_repository():
    s = PlayerSession()
    batches = [
        [{"kind": "area_object", "object_id": 100}],
        [{"kind": "update_object", "object_id": 100,
          "wire_oid": 100 | 0x80000000,
          "position": [1.0, 2.0, 0.0],
          "target": [3.0, 4.0, 0.0], "mask": 0x07}],
        [{"kind": "area_object", "object_id": 100}],
        [{"kind": "player_update", "object_id": 200,
          "rest_len": 0, "rest_hex": "", "mask": None,
          "body_len": 0, "bundled_hex": None}],
        [{"kind": "bundled_add", "object_id": 100,
          "subtype": 5, "wire_oid": 100 | 0x80000000,
          "position": [5.0, 6.0, 0.0], "name": "Spawned"}],
    ]
    # Unconditional per-batch readback of every field.
    expect = [
        # kind, wire, position, target, updates, keys
        ("area", 100, None, None, 1, [100]),
        ("creature", 100 | 0x80000000, [1.0, 2.0, 0.0],
         [3.0, 4.0, 0.0], 2, [100]),
        ("area", 100, [1.0, 2.0, 0.0], [3.0, 4.0, 0.0],
         3, [100]),
        ("area", 100, [1.0, 2.0, 0.0], [3.0, 4.0, 0.0],
         3, [100]),
        ("creature", 100 | 0x80000000, [5.0, 6.0, 0.0],
         [3.0, 4.0, 0.0], 4, [100]),
    ]
    for batch, want in zip(drive_batches(s, batches), expect):
        e = s.object_stream[100]
        check_eq(e["kind"], want[0],
                 "batch %s kind" % batch[0]["kind"])
        check_eq(e["wire_oid"], want[1], "batch wire_oid")
        check_eq(e["position"], want[2], "batch position")
        check_eq(e["target"], want[3], "batch target")
        check_eq(e["updates"], want[4], "batch updates")
        check_eq(sorted(s.object_stream), want[5],
                 "batch keys (player_update mints nothing)")
    e = s.object_stream[100]
    check_eq(e["name"], "Spawned", "bundled_add name")
    check_eq(e["last_mask"], 0x07, "update mask retained")
    check_eq(s.object_stream_messages, 5, "object msg count")
    check_eq(s.recorder_errors, {}, "object no census")
    # Unknown kind mints a creature entry (residual);
    # malformed dict records are censused, mint nothing.
    s2 = PlayerSession()
    list(drive_batches(s2, [[{"kind": "mystery_kind",
                              "object_id": 300}]]))
    check_eq(sorted(s2.object_stream), [300],
             "residual: unknown kind mints entry")
    check_eq(s2.object_stream[300]["kind"], "creature",
             "unknown kind reads creature")
    check_eq(s2.object_stream[300]["wire_oid"], None,
             "unknown kind wire oid None")
    for rec in ({}, {"kind": ""}, {"object_id": 1}):
        s3 = PlayerSession()
        list(drive_batches(s3, [[rec]]))
        check_eq(s3.object_stream, {},
                 "malformed %r mints nothing" % (rec,))
        check_eq(s3.recorder_errors,
                 {"object_stream_record": 1},
                 "malformed %r censused" % (rec,))

    # Per-op repository conflict census, step by step.
    s = PlayerSession()
    steps = [
        ([{"tag": "R", "op": "A", "object_id": 0,
           "grid": [0, 0]}], 1, {}),
        ([{"tag": "R", "op": "D", "object_id": 999,
           "grid": [0, 0]}], 2, {}),
        ([{"tag": "R", "op": "M", "object_id": 998,
           "grid": [1, 1]}], 3, {}),
        ([{"tag": "R", "op": "A", "object_id": 900,
           "grid": [2, 2], "name": "Helm"}], 3,
         {900: [2, 2]}),
        ([{"tag": "R", "op": "M", "object_id": 900,
           "grid": [3, 3]}], 3, {900: [3, 3]}),
        ([{"tag": "R", "op": "X", "object_id": 901,
           "grid": [0, 0]}], 4, {900: [3, 3]}),
        ([{"tag": "R", "op": "D", "object_id": 900,
           "grid": [3, 3]}], 4, {}),
    ]
    for items, want_conflicts, want_by_tag in steps:
        list(drive_batches(
            s, [[{"kind": "repository_items", "items": items}]]))
        check_eq(s.repository_conflicts, want_conflicts,
                 "repo conflicts after %s/%s"
                 % (items[0]["op"], items[0]["object_id"]))
        got = {oid: it["grid"] for oid, it in
               s.repository_items_by_tag["R"]["items"].items()}
        check_eq(got, want_by_tag, "repo by-tag contents")
        check_eq(s.repository_items["items"], items,
                 "repo latest items readback")
    perc = s.perception_snapshot()
    check_eq(perc["stream"]["repository_conflicts"], 4,
             "perception conflict census")

    # Element-matched deep-copy mutation, every surface.
    s = PlayerSession()
    list(drive_batches(s, [
        [{"kind": "bundled_add", "object_id": 100,
          "subtype": 5, "wire_oid": 100 | 0x80000000,
          "position": [5.0, 6.0, 0.0], "name": "Spawned"}],
        [{"kind": "repository_items", "items": [
            {"tag": "R", "op": "A", "object_id": 900,
             "grid": [2, 2], "name": "Helm"},
            {"tag": "R", "op": "A", "object_id": 901,
             "grid": [4, 4], "name": "Shield"}]}],
    ]))
    snap_objs = s.object_stream_snapshot()
    check_eq(len(snap_objs), 1, "snap one object")
    snap_objs[0]["position"][0] = 999.0
    snap_objs[0]["name"] = "Mutated"
    check_eq(s.object_stream[100]["position"], [5.0, 6.0, 0.0],
             "object position element-matched isolation")
    check_eq(s.object_stream[100]["name"], "Spawned",
             "object name isolation")
    perc = s.perception_snapshot()
    items = perc["stream"]["repository_items"]["items"]
    check_eq([it["object_id"] for it in items], [900, 901],
             "perc repo item order")
    items[0]["grid"][0] = 77
    items[1]["grid"][0] = 78
    check_eq(s.repository_items["items"][0]["grid"], [2, 2],
             "repo items[0] element-matched isolation")
    check_eq(s.repository_items["items"][1]["grid"], [4, 4],
             "repo items[1] element-matched isolation")
    perc = s.perception_snapshot()
    by_tag = perc["stream"]["repository_items_by_tag"]["R"]
    check_eq([it["object_id"] for it in by_tag["items"]],
             [900, 901], "perc by-tag item order")
    by_tag["items"][0]["grid"][0] = 79
    by_tag["items"][1]["grid"][1] = 80
    check_eq(
        s.repository_items_by_tag["R"]["items"][900]["grid"],
        [2, 2], "by-tag 900 element-matched isolation")
    check_eq(
        s.repository_items_by_tag["R"]["items"][901]["grid"],
        [4, 4], "by-tag 901 element-matched isolation")
    # Roster snapshot isolation too.
    s.roster[0x7FFFFFFB] = {
        "object_id": 0x7FFFFFFB, "name": "Hero",
        "seen_at": time.time()}
    roster = s.roster_snapshot()
    roster[0]["name"] = "Mutated"
    check_eq(s.roster[0x7FFFFFFB]["name"], "Hero",
             "roster snap isolation")
    return s


def test_stale_roster_pin(s):
    # Area generation: same area no bump, change bumps,
    # refreshed entry not stale.
    gen0 = s._area_generation
    parsed = {"resref": "area_a", "name": "A",
              "position": [0.0, 0.0, 0.0], "facing": 0.0,
              "area_oid": 1, "received_at": time.time()}
    s._note_area_transition(parsed)
    s.current_area = parsed
    check_eq(s._area_generation, gen0 + 1,
             "first area announce bumps")
    objs = {o["object_id"]: o
            for o in s.object_stream_snapshot()}
    check_eq(objs[100]["stale_area"], True,
             "prior-area object stale")
    perc = s.perception_snapshot()
    check_eq(perc["stream"]["repository_items"]
             ["stale_area"], True, "repo stale_area")
    check_eq(perc["stream"]["repository_items_by_tag"]["R"]
             ["stale_area"], True, "by-tag stale_area")
    # Same resref + oid re-announce: no bump.
    s._note_area_transition(dict(parsed))
    s.current_area = dict(parsed)
    check_eq(s._area_generation, gen0 + 1,
             "same-area re-transition no bump")
    # Refreshed entry in current generation: not stale,
    # while the unrefreshed repo view stays stale.
    list(drive_batches(s, [[{"kind": "area_object",
                             "object_id": 100}]]))
    objs = {o["object_id"]: o
            for o in s.object_stream_snapshot()}
    check_eq(objs[100]["stale_area"], False,
             "refreshed entry not stale")
    perc = s.perception_snapshot()
    check_eq(perc["stream"]["repository_items"]
             ["stale_area"], True,
             "unrefreshed repo still stale")
    # Resref change and oid-only change both bump.
    for resref, oid in (("area_b", 1), ("area_b", 2)):
        nxt = dict(parsed, resref=resref, area_oid=oid)
        before = s._area_generation
        s._note_area_transition(nxt)
        s.current_area = nxt
        check_eq(s._area_generation, before + 1,
                 "transition %s/%d bumps" % (resref, oid))
        objs = {o["object_id"]: o
                for o in s.object_stream_snapshot()}
        check_eq(objs[100]["stale_area"], True,
                 "stale again after %s/%d" % (resref, oid))

    # Roster staleness neighbours, age + order readback.
    s = PlayerSession()
    now = time.time()
    for oid, age in ((30, 0), (29, 119), (28, 121),
                     (27, 1000)):
        s.roster[oid] = {"object_id": oid,
                         "name": "N%d" % oid,
                         "seen_at": now - age}
    roster = s.roster_snapshot()
    check_eq([r["object_id"] for r in roster],
             [30, 29, 28, 27], "roster order oid descending")
    check_eq([r["stale"] for r in roster],
             [False, False, True, True],
             "stale flips past 120 s (119 fresh, 121 stale)")
    for r, age in zip(roster, (0, 119, 121, 1000)):
        check(abs(r["age_s"] - age) <= 1,
              "roster age readback oid %d" % r["object_id"])
        check_eq(r["name"], "N%d" % r["object_id"],
                 "roster name readback")

    # Pin revalidation matrix.
    def pinsetup(pairs, selected="Hero", age=0):
        sess = PlayerSession()
        sess._selected_name = selected
        sess.in_world_at = (None if age is None
                            else time.time() - age)
        for oid, name in pairs:
            sess.roster[oid] = {"object_id": oid, "name": name,
                                "seen_at": time.time()}
        return sess

    check_eq(pinsetup([])._own_object_id(), None,
             "pin empty roster")
    check_eq(pinsetup([(10, "Other")])._own_object_id(),
             None, "pin selected name absent")
    check_eq(pinsetup([(10, "Hero")],
                      selected="Villain")._own_object_id(),
             None, "pin name mismatch")
    # Insertion order does not decide: lowest oid wins.
    for pairs in ([(15, "Hero"), (10, "Hero")],
                  [(10, "Hero"), (15, "Hero")]):
        sess = pinsetup(pairs)
        check_eq(sess._own_object_id(), 10,
                 "pin lowest same-name oid %r" % (pairs,))
        check_eq(sess._pinned_own_oid, 10, "pin stored")
    # Move-down window open: late lower oid takes the pin.
    sess = pinsetup([(15, "Hero"), (10, "Hero")], age=10)
    check_eq(sess._own_object_id(), 10, "pin young first")
    sess.roster[5] = {"object_id": 5, "name": "Hero",
                      "seen_at": time.time()}
    check_eq(sess._own_object_id(), 5,
             "pin moves down inside 60 s window")
    # Window closed: later same-named joiner cannot steal.
    sess = pinsetup([(15, "Hero"), (10, "Hero")], age=3600)
    check_eq(sess._own_object_id(), 10, "pin old first")
    sess.roster[5] = {"object_id": 5, "name": "Hero",
                      "seen_at": time.time()}
    check_eq(sess._own_object_id(), 10,
             "pin locked past 60 s window")
    # Pinned oid renamed in place: pin revalidates away.
    sess.roster[10]["name"] = "Renamed"
    check_eq(sess._own_object_id(), 5,
             "pin renamed away falls to next same-name")
    check_eq(sess._pinned_own_oid, 5, "pin re-pinned")
    # Departure, then rejoin under the same oid.
    sess = pinsetup([(10, "Hero"), (15, "Hero")])
    check_eq(sess._own_object_id(), 10, "pin before depart")
    del sess.roster[10]
    check_eq(sess._own_object_id(), 15,
             "pin does not stick to departed oid")
    del sess.roster[15]
    check_eq(sess._own_object_id(), None,
             "pin all departed")
    check_eq(sess._pinned_own_oid, None, "pin cleared")
    sess.roster[10] = {"object_id": 10, "name": "Hero",
                       "seen_at": time.time()}
    check_eq(sess._own_object_id(), 10,
             "pin rejoin same oid")
    # in_world_at unset: pin still resolves and moves down.
    sess = pinsetup([(10, "Hero")], age=None)
    check_eq(sess._own_object_id(), 10,
             "pin in_world_at unset")
    sess.roster[5] = {"object_id": 5, "name": "Hero",
                      "seen_at": time.time()}
    check_eq(sess._own_object_id(), 5,
             "pin unset in_world_at moves down")
    check_eq(sess._same_name_object_ids(), [5, 10],
             "same-name census sorted")


def main():
    tests = [test_self_check, test_party_chat_rings,
             test_join_attach_qualify, test_containment,
             test_ticks_server_text]
    for fn in tests:
        fn()
    s = test_object_repository()
    test_stale_roster_pin(s)
    # 7 test functions ran (object + stale counted here).
    check_eq(CHECKS[0] + 1, EXPECTED_CHECKS,
             "pinned check total")
    print("test_recorder_snapshot_347_residual: PASS "
          "(%d tests, %d checks)"
          % (EXPECTED_TESTS, EXPECTED_CHECKS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
