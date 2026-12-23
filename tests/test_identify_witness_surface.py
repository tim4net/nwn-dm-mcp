#!/usr/bin/env python3
"""Identify witness surface (#105 desk pin).

Rows: identify PARTIAL (lore route live PASS, store
control owed). Both verbs exist -- lore examine
(6, 5) -> ItemData (0x1B, 0x02), store identify
(7, 7) PayToIdentifyItem -- but the witness surface
did not: store identify was fire-and-forget, so any
reply / feedback / repository delta landed after the
tool returned and was unattributable, and the tool
told the caller to witness gold/item state that no
surface bracketed (own gold is still unreadable).
The lore panel carried only an unstructured string
scan, so a baseline vs post-roll strings flip had
to be eyeballed across two tool results.

This pin: store_identify_witnessed waits the full
window and brackets it (new server texts with
feedback ids, new loot/store replies, new examine
panels, message-kind delta, repository item
presence before/after per tag); parse_examine_reply
gives item panels a structured panel dict with
identified_state explicitly undecoded (no fixture
pins a flag offset -- strings are the witness);
examine_witnessed diffs panel strings against the
previous reply for the same target.

Audit-hardened (#551): every verdict goes through
check() / check_eq() with an explicit counter, so
the verdict survives python3 -O (bare asserts vanish
there and the old PASS print was unconditional); an
AST self-check pins zero bare asserts in this file.
Panel / lore-diff / store-bracket / tool-render legs
pin exact dicts, lists, offsets, wire goldens, and
render lines instead of membership/subset/substring
witnesses. Malformed-panel, baseline-isolation,
timeout, one-source-at-a-time bracket, timing-bound,
item-id/timeout refusal, multi-tag repository, and
tool error/exception matrices are covered.

Residuals pinned as-is so a change is a visible diff,
not endorsed as contract: a non-int item_id to
store_identify_witnessed raises a bare TypeError from
the repository bracket mask before the builder can
refuse it by name (bool and out-of-range ints do get
the builder ValueError, nothing queued either way);
server text alone is ambient_traffic_seen, never
traffic_seen; a stale repository snapshot still
counts as present-before (received_at is not aged
out by the bracket); build_store_identify accepts
the module object 0 and OBJECT_INVALID -1 (the
targeted-verb refusal lives in examine, not here).

Run: python3 tests/test_identify_witness_surface.py
"""
import ast
import math
import os
import struct
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_store_identify, parse_examine_reply)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

ITEM = 0x52E9
OTHER = 0x9999
CHECKS = [0]

STORE_KEYS = {
    "traffic_seen", "ambient_traffic_seen", "reset",
    "success", "elapsed_s", "new_server_texts",
    "new_store_replies", "new_other_loot_replies",
    "new_examine_replies",
    "new_unbound_examine_replies", "message_kinds",
    "repository_before", "repository_after",
    "repository_delta", "item_present_before",
    "item_present_after"}
LORE_KEYS = {
    "replied", "reply", "elapsed_s", "seen", "reset",
    "receipt", "previous_reply", "previous_age_s",
    "previous_seq", "previous_generation",
    "generation", "strings_changed",
    "strings_reordered", "strings_added",
    "strings_removed"}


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


def check_raises(exc_type, fn, label, needle=None):
    CHECKS[0] += 1
    try:
        fn()
    except exc_type as exc:
        if needle is not None:
            check(needle in str(exc),
                  label + " message names " + needle)
        return exc
    except Exception as exc:
        raise AssertionError(
            "check failed: %s raised %s: %s, want %s"
            % (label, type(exc).__name__, exc,
               exc_type.__name__))
    raise AssertionError(
        "check failed: %s did not raise %s"
        % (label, exc_type.__name__))


def exo(text):
    raw = text.encode()
    return struct.pack("<I", len(raw)) + raw


def frame_of(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def item_panel_frame(item, name, desc, minor=0x02):
    body = struct.pack("<I", item) + exo(name) \
        + exo(desc) + b"\x00"
    return frame_of(0x1B, minor, body)


def feedback_frame(fid, text=None):
    body = struct.pack("<H", fid)
    if text is not None:
        body += exo(text)
    body += b"\x00"
    return frame_of(0x12, 0x0B, body)


def store_confirm_frame(item, gold):
    body = struct.pack("<Ii", item, gold)
    return frame_of(0x07, 0x03, body)


def fresh_session(state="in-world"):
    sess = PlayerSession()
    # In-world for real (#361): queueing rechecks state
    # atomically, so stubbing the check no longer
    # bypasses.
    sess.state = state
    queued = []
    sess._raw_queue.put = queued.append
    return sess, queued


def deliver(fn, delay=0.05):
    def run():
        time.sleep(delay)
        fn()
    threading.Thread(target=run, daemon=True).start()


def panel_dict(item, strings, body_len):
    return {
        "target_oid": item,
        "strings": [{"offset": off, "text": text}
                    for off, text in strings],
        "strings_heuristic": True,
        "identified_state": "undecoded",
        "body_len": body_len}


def parsed_item(item, name, desc):
    # Exact parse_examine_reply shape for the two-string
    # hand-built frame: offsets are body-relative, the
    # first string field opens right after the oid.
    body = struct.pack("<I", item) + exo(name) \
        + exo(desc) + b"\x00"
    strings = [(4, name), (8 + len(name.encode()), desc)]
    return {
        "minor": 0x02, "kind": "item",
        "raw": body.hex(), "target_oid": item,
        "strings": strings, "strings_heuristic": True,
        "panel": panel_dict(item, strings, len(body))}


MAGIC = parsed_item(ITEM, "Magic Amulet",
                    "A humming amulet.")
UNID = parsed_item(ITEM, "Unidentified Amulet",
                   "An amulet.")
MAGIC_FRAME = item_panel_frame(ITEM, "Magic Amulet",
                               "A humming amulet.")
STORE_WIRE = bytes.fromhex("7007070b000000e952000000")
EXAMINE_WIRE = bytes.fromhex("7006050b000000e952000000")


def check_store_silence(res, label):
    check_eq(set(res), STORE_KEYS, label + " key set")
    stripped = dict(res)
    elapsed = stripped.pop("elapsed_s")
    check_eq(stripped, {
        "traffic_seen": False,
        "ambient_traffic_seen": False, "reset": False,
        "success": None, "new_server_texts": [],
        "new_store_replies": [],
        "new_other_loot_replies": [],
        "new_examine_replies": [],
        "new_unbound_examine_replies": [],
        "message_kinds": {}, "repository_before": {},
        "repository_after": {},
        "repository_delta": False,
        "item_present_before": False,
        "item_present_after": False}, label + " exact")
    return elapsed


def test_panel_parse():
    # ---- item panel: exact structured dict, flag
    # honestly undecoded, offsets exact not type-only
    check_eq(parse_examine_reply(MAGIC_FRAME), MAGIC,
             "magic panel exact parse")
    check_eq(MAGIC["panel"]["strings"],
             [{"offset": 4, "text": "Magic Amulet"},
              {"offset": 20,
               "text": "A humming amulet."}],
             "panel string offsets exact")
    check_eq(MAGIC["panel"]["body_len"], 42,
             "panel body_len exact")
    # bytes-like inputs parse identically
    check_eq(parse_examine_reply(bytearray(MAGIC_FRAME)),
             MAGIC, "bytearray frame parses same")
    check_eq(parse_examine_reply(memoryview(MAGIC_FRAME)),
             MAGIC, "memoryview frame parses same")
    # One / three / duplicate / empty-desc strings
    one_body = struct.pack("<I", ITEM) + exo("Solo") \
        + b"\x00"
    check_eq(parse_examine_reply(
        frame_of(0x1B, 0x02, one_body))["panel"],
        panel_dict(ITEM, [(4, "Solo")], len(one_body)),
        "one-string panel exact")
    three_body = struct.pack("<I", ITEM) + exo("A") \
        + exo("B") + exo("C") + b"\x00"
    check_eq(parse_examine_reply(
        frame_of(0x1B, 0x02, three_body))["panel"],
        panel_dict(ITEM, [(4, "A"), (9, "B"), (14, "C")],
                   len(three_body)),
        "three-string panel exact")
    dup = parse_examine_reply(
        item_panel_frame(ITEM, "Same", "Same"))
    check_eq([s["text"] for s in dup["panel"]["strings"]],
             ["Same", "Same"],
             "duplicate strings both kept")
    check_eq([s["offset"]
              for s in dup["panel"]["strings"]],
             [4, 12], "duplicate offsets exact")
    # Empty name/desc: no strings scan, panel refused
    # explicitly, never a silently omitted key
    empty = parse_examine_reply(
        item_panel_frame(ITEM, "", ""))
    check_eq(empty["strings"], [], "empty strings scan")
    check_eq(empty["panel"], None, "empty panel refused")
    check_eq(empty["panel_refused"],
             "item panel body refused",
             "empty panel refusal named")
    check_eq(set(empty),
             {"minor", "kind", "raw", "target_oid",
              "strings", "strings_heuristic", "panel",
              "panel_refused"}, "refused parse key set")
    # Non-item kinds: no panel key at all; creature
    # form refuses its panel on this body shape
    for minor, kind in [(0x04, "placeable"),
                        (0x05, "trap"), (0x06, "door")]:
        got = parse_examine_reply(item_panel_frame(
            ITEM, "A", "B", minor=minor))
        check_eq(got["kind"], kind,
                 "kind for minor %d" % minor)
        check_eq(got["minor"], minor,
                 "minor echoed %d" % minor)
        check("panel" not in got,
              "no panel key for " + kind)
        check_eq(got["strings"], [(4, "A"), (9, "B")],
                 kind + " strings exact")
        check_eq(got["target_oid"], ITEM,
                 kind + " target exact")
    creature = parse_examine_reply(item_panel_frame(
        ITEM, "A", "B", minor=0x03))
    check_eq(creature["kind"], "creature",
             "creature kind")
    check_eq(creature["panel"], None,
             "creature panel refused on item body")
    check_eq(creature["panel_refused"],
             "creature panel body refused",
             "creature refusal named")
    # Malformed matrix: every refusal is None
    good = MAGIC_FRAME
    malformed = [
        ("empty", b""), ("short header", b"P\x1b\x02"),
        ("wrong direction", b"p" + good[1:]),
        ("wrong major", good[:1] + b"\x1c" + good[2:]),
        ("unknown minor",
         item_panel_frame(ITEM, "A", "B", minor=0x09)),
        ("minor zero",
         item_panel_frame(ITEM, "A", "B", minor=0x00)),
        ("length lies high",
         good[:3] + struct.pack("<I", 999) + good[7:]),
        ("length lies low",
         good[:3] + struct.pack("<I", 6) + good[7:]),
        ("trailing bytes", good + b"XX"),
        ("truncated body", good[:-3]),
        ("str payload", "not bytes"),
        ("None payload", None),
        ("int payload", 21225),
        ("list payload", [0x50, 0x1B, 0x02]),
    ]
    for label, payload in malformed:
        check_eq(parse_examine_reply(payload), None,
                 "malformed refused: " + label)
    # Non-UTF8 / control / overlong string fields do
    # not mint panel strings
    raw_body = struct.pack("<I", ITEM) \
        + struct.pack("<I", 3) + b"\xff\xfe\xfd" + b"\x00"
    got = parse_examine_reply(frame_of(0x1B, 0x02,
                                       raw_body))
    check_eq(got["strings"], [],
             "non-UTF8 field mints no string")
    check_eq(got["panel"], None,
             "non-UTF8 panel refused")
    ctrl_body = struct.pack("<I", ITEM) \
        + struct.pack("<I", 3) + b"a\x01b" + b"\x00"
    got = parse_examine_reply(frame_of(0x1B, 0x02,
                                       ctrl_body))
    check_eq(got["strings"], [],
             "control-char field mints no string")
    over_body = struct.pack("<I", ITEM) \
        + struct.pack("<I", 5000) + b"short" + b"\x00"
    got = parse_examine_reply(frame_of(0x1B, 0x02,
                                       over_body))
    check_eq(got["strings"], [],
             "overlong length mints no string")
    check_eq(got["panel"], None,
             "overlong panel refused")


def lore_leg(seed, reply_frame, label, **kw):
    sess, queued = fresh_session()
    for fr in seed:
        sess._record_examine_replies(fr)
    deliver(lambda: sess._record_examine_replies(
        reply_frame))
    res = sess.examine_witnessed(ITEM, timeout=2.0, **kw)
    check_eq(set(res), LORE_KEYS, label + " key set")
    check_eq(queued, [EXAMINE_WIRE],
             label + " queued examine golden exact")
    check_eq(res["reset"], False, label + " no reset")
    check_eq(res["generation"], 0, label + " generation")
    check(0 <= res["elapsed_s"] < 1.0,
          label + " elapsed bounded")
    receipt = res["receipt"]
    check_eq(set(receipt),
             {"queued", "state", "generation",
              "queued_at", "server_text_seq"},
             label + " receipt key set")
    check_eq(receipt["queued"], True,
             label + " receipt queued")
    check_eq(receipt["state"], "in-world",
             label + " receipt state")
    check_eq(receipt["server_text_seq"], 0,
             label + " receipt text seq")
    return res


def test_lore_diff():
    unid_frame = item_panel_frame(
        ITEM, "Unidentified Amulet", "An amulet.")
    other_frame = item_panel_frame(OTHER, "Other",
                                   "Other desc.")
    # Baseline flip; the other-target panel seeded
    # AFTER the baseline must not become the baseline
    res = lore_leg([unid_frame, other_frame],
                   MAGIC_FRAME, "lore flip")
    check_eq(res["replied"], True, "lore flip replied")
    check_eq(res["reply"], MAGIC, "lore flip reply exact")
    check_eq(res["previous_reply"], UNID,
             "lore previous is same-target baseline")
    check_eq(res["previous_seq"], 1,
             "lore previous seq is baseline not other")
    check_eq(res["previous_generation"], 0,
             "lore previous generation")
    check_eq(res["previous_age_s"], 0.0,
             "lore previous age fresh")
    check_eq(res["seen"], 1, "lore flip seen count")
    check_eq(res["strings_changed"], True,
             "lore flip changed")
    check_eq(res["strings_reordered"], False,
             "lore flip not reorder")
    check_eq(res["strings_added"],
             ["Magic Amulet", "A humming amulet."],
             "lore added exact list")
    check_eq(res["strings_removed"],
             ["Unidentified Amulet", "An amulet."],
             "lore removed exact list")
    # Same strings again: no change, baseline advances
    sess, queued = fresh_session()
    sess._record_examine_replies(unid_frame)
    deliver(lambda: sess._record_examine_replies(
        MAGIC_FRAME))
    first = sess.examine_witnessed(ITEM, timeout=2.0)
    check_eq(first["strings_changed"], True,
             "first flip changed")
    deliver(lambda: sess._record_examine_replies(
        MAGIC_FRAME))
    res = sess.examine_witnessed(ITEM, timeout=2.0)
    check_eq(res["previous_reply"], MAGIC,
             "second baseline is first reply")
    check_eq(res["previous_seq"], 2,
             "second baseline seq advances")
    check_eq(res["strings_changed"], False,
             "same strings unchanged")
    check_eq(res["strings_added"], [],
             "same strings added empty")
    check_eq(res["strings_removed"], [],
             "same strings removed empty")
    check_eq(queued, [EXAMINE_WIRE, EXAMINE_WIRE],
             "two examines queued exact")
    # Name-only and desc-only changes diff exactly
    res = lore_leg(
        [item_panel_frame(ITEM, "Old Name", "Same desc.")],
        item_panel_frame(ITEM, "New Name", "Same desc."),
        "name only")
    check_eq(res["strings_added"], ["New Name"],
             "name-only added")
    check_eq(res["strings_removed"], ["Old Name"],
             "name-only removed")
    res = lore_leg(
        [item_panel_frame(ITEM, "Same Name", "Old desc.")],
        item_panel_frame(ITEM, "Same Name", "New desc."),
        "desc only")
    check_eq(res["strings_added"], ["New desc."],
             "desc-only added")
    check_eq(res["strings_removed"], ["Old desc."],
             "desc-only removed")
    # Duplicate dropped / reorder are changes, exact
    res = lore_leg(
        [item_panel_frame(ITEM, "Same", "Same")],
        item_panel_frame(ITEM, "Same", "Other"),
        "duplicate drop")
    check_eq(res["strings_added"], ["Other"],
             "duplicate-drop added")
    check_eq(res["strings_removed"], ["Same"],
             "duplicate-drop removed one copy")
    res = lore_leg([item_panel_frame(ITEM, "A", "B")],
                   item_panel_frame(ITEM, "B", "A"),
                   "reorder")
    check_eq(res["strings_changed"], True,
             "reorder is a change")
    check_eq(res["strings_reordered"], True,
             "reorder flagged")
    check_eq(res["strings_added"], [], "reorder added")
    check_eq(res["strings_removed"], [],
             "reorder removed")
    # No baseline at all: changed is None, not False
    res = lore_leg([], MAGIC_FRAME, "no baseline")
    check_eq(res["replied"], True, "no-baseline replied")
    check_eq(res["previous_reply"], None,
             "no-baseline previous None")
    check_eq(res["previous_seq"], None,
             "no-baseline previous seq None")
    check_eq(res["previous_age_s"], None,
             "no-baseline previous age None")
    check_eq(res["strings_changed"], None,
             "no-baseline changed None")
    check_eq(res["strings_added"], [],
             "no-baseline added empty")
    # Explicit None baseline overrides seeded history;
    # explicit dict binds that exact baseline
    res = lore_leg([unid_frame], MAGIC_FRAME,
                   "explicit none", previous_reply=None)
    check_eq(res["previous_reply"], None,
             "explicit None ignores history")
    check_eq(res["strings_changed"], None,
             "explicit None changed None")
    bound = parsed_item(ITEM, "Bound Name", "Bound desc.")
    res = lore_leg([unid_frame], MAGIC_FRAME,
                   "explicit dict", previous_reply=bound)
    check_eq(res["previous_reply"], bound,
             "explicit dict bound exact")
    check_eq(res["previous_seq"], None,
             "explicit dict has no seq")
    check_eq(res["strings_added"],
             ["Magic Amulet", "A humming amulet."],
             "explicit dict added exact")
    check_eq(res["strings_removed"],
             ["Bound Name", "Bound desc."],
             "explicit dict removed exact")
    # Wrong-typed baseline refuses before any send
    sess, queued = fresh_session()
    check_raises(
        SessionError,
        lambda: sess.examine_witnessed(
            ITEM, timeout=0.1, previous_reply="nope"),
        "str baseline refused",
        "previous_reply must be a parsed reply dict")
    check_eq(queued, [], "str baseline queued nothing")
    # Other-target-only reply: timeout leg, seen counts
    # it, replied stays False, elapsed bounded both
    # sides of the window
    sess, queued = fresh_session()
    deliver(lambda: sess._record_examine_replies(
        other_frame))
    t0 = time.monotonic()
    res = sess.examine_witnessed(ITEM, timeout=0.3)
    wall = time.monotonic() - t0
    check_eq(set(res), LORE_KEYS, "timeout key set")
    check_eq(res["replied"], False, "timeout not replied")
    check_eq(res["reply"], None, "timeout reply None")
    check_eq(res["seen"], 1, "timeout seen other panel")
    check_eq(res["strings_changed"], None,
             "timeout changed None")
    check_eq(res["strings_added"], [], "timeout added")
    check_eq(res["strings_removed"], [],
             "timeout removed")
    check_eq(res["previous_reply"], None,
             "timeout previous None")
    check(0.3 <= wall < 1.0, "timeout wall bounded")
    check(0.3 <= res["elapsed_s"] < 1.0,
          "timeout elapsed bounded")
    check_eq(queued, [EXAMINE_WIRE],
             "timeout queued golden exact")
    # Silence with a baseline: baseline still named
    sess, queued = fresh_session()
    sess._record_examine_replies(unid_frame)
    res = sess.examine_witnessed(ITEM, timeout=0.2)
    check_eq(res["replied"], False, "silence not replied")
    check_eq(res["seen"], 0, "silence seen zero")
    check_eq(res["previous_reply"], UNID,
             "silence previous named exact")
    check_eq(res["previous_seq"], 1, "silence prev seq")
    # Target / timeout refusals queue nothing
    for bad in [0, -1, 0x80000000, 0xFFFFFFFF]:
        sess, queued = fresh_session()
        check_raises(
            SessionError,
            lambda s=sess, b=bad: s.examine_witnessed(
                b, timeout=0.1),
            "examine target refused %r" % (bad,),
            "must name a target object")
        check_eq(queued, [],
                 "examine refusal queued nothing")
    for bad in [True, "x", 1.5, None]:
        sess, queued = fresh_session()
        check_raises(
            SessionError,
            lambda s=sess, b=bad: s.examine_witnessed(
                b, timeout=0.1),
            "examine target type refused %r" % (bad,),
            "must be a target object id")
        check_eq(queued, [],
                 "examine type refusal queued nothing")
    for bad_t in [-1, math.nan, math.inf, "x", True, 61]:
        sess, queued = fresh_session()
        check_raises(
            SessionError,
            lambda s=sess, b=bad_t: s.examine_witnessed(
                ITEM, timeout=b),
            "examine timeout refused %r" % (bad_t,),
            "timeout must be a finite number")
        check_eq(queued, [],
                 "examine timeout refusal queued nothing")
    sess, queued = fresh_session(state="login")
    check_raises(
        SessionError,
        lambda: sess.examine_witnessed(ITEM, timeout=0.1),
        "examine not-in-world refused",
        "cannot examine an object while session is login")
    check_eq(queued, [], "not-in-world queued nothing")


def test_wire_goldens():
    check_eq(build_store_identify(ITEM), STORE_WIRE,
             "store identify wire golden")
    check_eq(build_store_identify(0),
             bytes.fromhex("7007070b0000000000000000"),
             "store identify module-object golden")
    check_eq(build_store_identify(0xFFFFFFFF),
             bytes.fromhex("7007070b000000ffffffff00"),
             "store identify OBJECT_INVALID golden")
    check_eq(build_store_identify(-1),
             bytes.fromhex("7007070b000000ffffffff00"),
             "store identify -1 alias golden")
    check_eq(build_store_identify(0x80000000),
             bytes.fromhex("7007070b0000000000008000"),
             "store identify high-bit golden")
    for bad in [True, False, 1.5, "x", None, -2,
                0x100000000]:
        check_raises(
            ValueError,
            lambda b=bad: build_store_identify(b),
            "builder refuses %r" % (bad,),
            "item_id must be an object id")


def seed_repo(sess, tag="R", item=ITEM,
              name="Unidentified Amulet", received_at=None):
    sess.repository_items_by_tag[tag] = {
        "received_at": (time.time()
                        if received_at is None
                        else received_at),
        "items": {item: {"tag": tag, "op": "A",
                         "object_id": item,
                         "name": name}}}


def test_store_bracket():
    # ---- full window: every source lands, exact
    # bracket; pre-window traffic of EVERY source is
    # excluded, not just server text
    sess, queued = fresh_session()
    seed_repo(sess)
    sess._record_server_messages(
        feedback_frame(204, "before"))
    sess._record_loot(store_confirm_frame(ITEM, 1))
    sess._record_examine_replies(
        item_panel_frame(ITEM, "Pre", "Pre desc."))
    sess._record_message_census(
        store_confirm_frame(ITEM, 1))

    def deliver_store():
        sess._record_server_messages(
            feedback_frame(204, "identified"))
        sess._record_loot(store_confirm_frame(ITEM, 500))
        sess._record_examine_replies(MAGIC_FRAME)
        sess._record_message_census(
            store_confirm_frame(ITEM, 500))
    deliver(deliver_store)
    t0 = time.monotonic()
    res = sess.store_identify_witnessed(ITEM,
                                        timeout=0.4)
    wall = time.monotonic() - t0
    # Waits the full window, bounded above too: an
    # early return loses late traffic, a hang is a bug
    check(0.4 <= wall < 1.0, "store wall full window")
    check_eq(set(res), STORE_KEYS, "store key set")
    check(0.4 <= res["elapsed_s"] < 1.0,
          "store elapsed full window")
    stripped = dict(res)
    stripped.pop("elapsed_s")
    repo = {"R": {"tag": "R", "op": "A",
                  "object_id": ITEM,
                  "name": "Unidentified Amulet"}}
    check_eq(stripped, {
        "traffic_seen": True,
        # Server text is ambient by design (#357)
        "ambient_traffic_seen": True, "reset": False,
        "success": None,
        "new_server_texts": [{
            "text": "identified", "seq": 2,
            "feedback_id": 204,
            "feedback_name": "SEND_MESSAGE_TO_PC",
            "feedback_text": "identified"}],
        "new_store_replies": [{
            "major": 7, "minor": 3,
            "parsed": {"object_id": ITEM,
                       "store_gold": 500,
                       "raw": "e9520000f4010000"}}],
        "new_other_loot_replies": [],
        "new_examine_replies": [MAGIC],
        "new_unbound_examine_replies": [],
        "message_kinds": {"7,3": 1},
        "repository_before": repo,
        "repository_after": repo,
        "repository_delta": False,
        "item_present_before": True,
        "item_present_after": True},
        "store bracket exact, pre-window excluded")
    check_eq(queued, [STORE_WIRE],
             "store queued golden exact, one frame")

    # ---- silence: exact empty bracket, both presence
    # flags False, elapsed bounded
    sess, queued = fresh_session()
    t0 = time.monotonic()
    res = sess.store_identify_witnessed(ITEM,
                                        timeout=0.2)
    wall = time.monotonic() - t0
    elapsed = check_store_silence(res, "silence")
    check(0.2 <= wall < 0.8, "silence wall bounded")
    check(0.2 <= elapsed < 0.8, "silence elapsed bounded")
    check_eq(queued, [STORE_WIRE],
             "silence queued golden exact")

    # ---- timeout 0: checks once, no wait, still sends
    sess, queued = fresh_session()
    res = sess.store_identify_witnessed(ITEM, timeout=0)
    elapsed = check_store_silence(res, "timeout zero")
    check(elapsed < 0.2, "timeout zero does not wait")
    check_eq(queued, [STORE_WIRE],
             "timeout zero queued golden")

    # ---- late traffic is not attributed: lands after
    # the window, bracket stays silent, and the panel
    # really does arrive in the session afterwards
    sess, queued = fresh_session()
    deliver(lambda: sess._record_examine_replies(
        MAGIC_FRAME), delay=0.35)
    res = sess.store_identify_witnessed(ITEM,
                                        timeout=0.2)
    check_store_silence(res, "late traffic excluded")
    time.sleep(0.3)
    check_eq(len(sess.examine_replies), 1,
             "late panel landed after window")


def one_source_leg(label, deliver_fn, want):
    sess, queued = fresh_session()
    if deliver_fn is not None:
        deliver(lambda: deliver_fn(sess))
    res = sess.store_identify_witnessed(ITEM,
                                        timeout=0.25)
    check_eq(set(res), STORE_KEYS, label + " key set")
    check(0.25 <= res["elapsed_s"] < 0.9,
          label + " elapsed bounded")
    stripped = dict(res)
    stripped.pop("elapsed_s")
    base = {
        "traffic_seen": False,
        "ambient_traffic_seen": False, "reset": False,
        "success": None, "new_server_texts": [],
        "new_store_replies": [],
        "new_other_loot_replies": [],
        "new_examine_replies": [],
        "new_unbound_examine_replies": [],
        "message_kinds": {}, "repository_before": {},
        "repository_after": {},
        "repository_delta": False,
        "item_present_before": False,
        "item_present_after": False}
    base.update(want)
    check_eq(stripped, base, label + " exact bracket")
    check_eq(queued, [STORE_WIRE],
             label + " queued golden exact")
    return res


def test_store_one_source_matrix():
    # Each source alone: a bracket blind to any one
    # source fails its leg instead of hiding behind
    # the others; ambient sources never set traffic
    one_source_leg(
        "text only",
        lambda s: s._record_server_messages(
            feedback_frame(204, "hi")),
        {"ambient_traffic_seen": True,
         "new_server_texts": [{
             "text": "hi", "seq": 1, "feedback_id": 204,
             "feedback_name": "SEND_MESSAGE_TO_PC",
             "feedback_text": "hi"}]})
    one_source_leg(
        "store reply only",
        lambda s: s._record_loot(
            store_confirm_frame(ITEM, 500)),
        {"traffic_seen": True,
         "new_store_replies": [{
             "major": 7, "minor": 3,
             "parsed": {"object_id": ITEM,
                        "store_gold": 500,
                        "raw": "e9520000f4010000"}}]})
    one_source_leg(
        "examine panel only",
        lambda s: s._record_examine_replies(MAGIC_FRAME),
        {"traffic_seen": True,
         "new_examine_replies": [MAGIC]})
    one_source_leg(
        "message kinds only",
        lambda s: s._record_message_census(
            store_confirm_frame(ITEM, 500)),
        {"traffic_seen": True,
         "message_kinds": {"7,3": 1}})
    one_source_leg(
        "unbound panel only",
        lambda s: s._record_examine_replies(
            item_panel_frame(OTHER, "Other",
                             "Other desc.")),
        {"ambient_traffic_seen": True,
         "new_unbound_examine_replies": [
             parsed_item(OTHER, "Other", "Other desc.")]})
    pickup = frame_of(0x0C, 0x05,
                      struct.pack("<I", ITEM) + b"\x01\x00")
    one_source_leg(
        "other loot only",
        lambda s: s._record_loot(pickup),
        {"ambient_traffic_seen": True,
         "new_other_loot_replies": [{
             "major": 12, "minor": 5, "parsed": None}]})
    # Ambient census kinds are excluded from the delta
    def ambient_kinds(sess):
        for major, minor in [(5, 1), (54, 2), (22, 0)]:
            sess._record_message_census(
                frame_of(major, minor, b""))
    one_source_leg("ambient kinds only", ambient_kinds,
                   {})


def test_store_repository():
    # Repository delta alone is traffic: entry renamed
    # mid-window, exact before/after per tag
    sess, queued = fresh_session()
    seed_repo(sess)
    seed_repo(sess, tag="S", item=OTHER, name="Other")

    def rename():
        sess.repository_items_by_tag["R"]["items"][
            ITEM]["name"] = "Magic Amulet"
    deliver(rename)
    res = sess.store_identify_witnessed(ITEM,
                                        timeout=0.25)
    check_eq(res["traffic_seen"], True,
             "repo delta is traffic")
    check_eq(res["ambient_traffic_seen"], False,
             "repo delta not ambient")
    check_eq(res["repository_delta"], True,
             "repo delta flagged")
    check_eq(res["repository_before"], {
        "R": {"tag": "R", "op": "A", "object_id": ITEM,
              "name": "Unidentified Amulet"},
        "S": None}, "repo before multi-tag exact")
    check_eq(res["repository_after"], {
        "R": {"tag": "R", "op": "A", "object_id": ITEM,
              "name": "Magic Amulet"},
        "S": None}, "repo after multi-tag exact")
    check_eq(res["item_present_before"], True,
             "repo present before")
    check_eq(res["item_present_after"], True,
             "repo present after")
    check_eq(res["message_kinds"], {},
             "repo leg kinds empty")
    check_eq(queued, [STORE_WIRE], "repo queued golden")
    # Item appears mid-window under a second tag
    sess, queued = fresh_session()
    seed_repo(sess, tag="S", item=OTHER, name="Other")
    deliver(lambda: seed_repo(sess, tag="R",
                              name="Magic Amulet"))
    res = sess.store_identify_witnessed(ITEM,
                                        timeout=0.25)
    check_eq(res["repository_before"], {"S": None},
             "appear before exact")
    check_eq(res["repository_after"], {
        "S": None,
        "R": {"tag": "R", "op": "A", "object_id": ITEM,
              "name": "Magic Amulet"}},
        "appear after exact")
    check_eq(res["item_present_before"], False,
             "appear absent before")
    check_eq(res["item_present_after"], True,
             "appear present after")
    check_eq(res["traffic_seen"], True,
             "appear is traffic")
    # Stale snapshot still counts present (residual):
    # received_at a day old, bracket does not age it
    sess, queued = fresh_session()
    seed_repo(sess, received_at=time.time() - 86400)
    res = sess.store_identify_witnessed(ITEM,
                                        timeout=0.15)
    check_eq(res["item_present_before"], True,
             "stale snapshot present before")
    check_eq(res["item_present_after"], True,
             "stale snapshot present after")
    check_eq(res["repository_delta"], False,
             "stale snapshot no delta")
    check_eq(res["traffic_seen"], False,
             "stale snapshot alone not traffic")


def test_store_refusals():
    for bad_t in [-1, math.nan, math.inf, -math.inf,
                  "x", True, 61]:
        sess, queued = fresh_session()
        check_raises(
            SessionError,
            lambda s=sess, b=bad_t:
                s.store_identify_witnessed(ITEM,
                                           timeout=b),
            "store timeout refused %r" % (bad_t,),
            "timeout must be a finite number")
        check_eq(queued, [],
                 "store timeout refusal queued nothing")
    sess, queued = fresh_session(state="login")
    check_raises(
        SessionError,
        lambda: sess.store_identify_witnessed(
            ITEM, timeout=0.1),
        "store not-in-world refused",
        "cannot identify at a store while session is "
        "login")
    check_eq(queued, [], "store login queued nothing")
    # Bool / out-of-range ints get the builder refusal
    for bad in [True, -2, 0x100000000]:
        sess, queued = fresh_session()
        check_raises(
            ValueError,
            lambda s=sess, b=bad:
                s.store_identify_witnessed(b, timeout=0.05),
            "store item refused %r" % (bad,),
            "item_id must be an object id")
        check_eq(queued, [],
                 "store item refusal queued nothing")
    # Residual: non-int item_id dies in the bracket
    # mask with a bare TypeError, still nothing queued
    for bad in ["x", 1.5, None]:
        sess, queued = fresh_session()
        check_raises(
            TypeError,
            lambda s=sess, b=bad:
                s.store_identify_witnessed(b, timeout=0.05),
            "store non-int residual %r" % (bad,))
        check_eq(queued, [],
                 "store non-int queued nothing")
    # Boundary ids the builder accepts queue goldens
    for item, wire in [
            (0, "7007070b0000000000000000"),
            (0xFFFFFFFF, "7007070b000000ffffffff00")]:
        sess, queued = fresh_session()
        res = sess.store_identify_witnessed(item,
                                            timeout=0)
        check_store_silence(
            res, "boundary item %r" % (item,))
        check_eq(queued, [bytes.fromhex(wire)],
                 "boundary queued golden %r" % (item,))


def stub_result(**over):
    # Full real key set, pinned against a live silence
    # bracket in test_tool_leg: shape drift in the
    # witnessed result breaks this stub loudly
    res = {
        "traffic_seen": True,
        "ambient_traffic_seen": False, "reset": False,
        "success": None, "elapsed_s": 0.4,
        "new_server_texts": [{
            "text": "identified", "seq": 7,
            "feedback_id": 204,
            "feedback_name": "SEND_MESSAGE_TO_PC",
            "feedback_text": "identified"}],
        "new_store_replies": [],
        "new_other_loot_replies": [],
        "new_examine_replies": [],
        "new_unbound_examine_replies": [],
        "message_kinds": {}, "repository_before": {},
        "repository_after": {},
        "repository_delta": False,
        "item_present_before": True,
        "item_present_after": True}
    res.update(over)
    return res


class Stub:
    def __init__(self, result=None, exc=None):
        self.calls = []
        self.result = result
        self.exc = exc

    def store_identify_witnessed(self, item,
                                 timeout=4.0):
        self.calls.append((item, timeout))
        if self.exc is not None:
            raise self.exc
        return self.result


def run_tool(stub, args):
    orig = server.CTX.player
    server.CTX.player = stub
    try:
        return server.tool_player_store(args)
    finally:
        check(server.CTX.player is stub,
              "tool leg player still stub inside")
        server.CTX.player = orig


HEADER = (
    "Store identify sent (wire 7/7, item 0x000052e9); "
    "watched the full %s s window (#105). The store "
    "is implicit - it must already be open "
    "server-side (script/dialog; no client open verb).")
TRAFFIC_LINE = (
    "Item-bound traffic in the window (store reply / "
    "item panel / new kinds / repository delta) "
    "followed this send, but it is NOT a success "
    "witness: identified state and own gold are not "
    "readable on this surface - confirm Identified=1 "
    "and the gold fee in the saved character after "
    "logout (docs/identify-witness.md).")
SILENCE_LINE = (
    "No item-bound traffic in the window. That is "
    "not proof of failure (no store open, "
    "insufficient gold, already identified, or wrong "
    "oid are all silent candidates) and not a success "
    "witness either - check the saved character after "
    "logout.")
AMBIENT_LINE = (
    "Ambient traffic (server text / unbound panels / "
    "non-store replies) also landed in the window; "
    "it is not bound to this item and does not count "
    "as identify traffic.")


def test_tool_leg():
    # Stub shape pinned to the real result key set
    sess, queued = fresh_session()
    real = sess.store_identify_witnessed(ITEM, timeout=0)
    check_eq(set(stub_result()), set(real),
             "stub key set equals real result")
    check_eq(set(real), STORE_KEYS, "real key set exact")
    # Traffic render: exact full text, exact call
    stub = Stub(stub_result())
    out = run_tool(stub, {"action": "identify",
                          "item_id": ITEM})
    check_eq(stub.calls, [(ITEM, 4.0)],
             "tool default timeout call exact")
    check_eq(out, {"content": [{
        "type": "text",
        "text": "\n".join([
            HEADER % "4",
            "Server text feedback 204 "
            "SEND_MESSAGE_TO_PC: identified",
            "Item in streamed repository: "
            "before=True after=True.",
            TRAFFIC_LINE])}], "isError": False},
        "tool traffic render exact")
    # Timeout passthrough reaches the witnessed twin
    # and the header
    stub = Stub(stub_result())
    out = run_tool(stub, {"action": "identify",
                          "item_id": ITEM,
                          "timeout": 1.5})
    check_eq(stub.calls, [(ITEM, 1.5)],
             "tool timeout passthrough exact")
    check_eq(out["content"][0]["text"].split("\n")[0],
             HEADER % "1.5", "tool header timeout exact")
    check_eq(len(out["content"]), 1,
             "tool single content entry")
    # Silence + ambient render exact
    stub = Stub(stub_result(
        traffic_seen=False, ambient_traffic_seen=True,
        new_server_texts=[],
        item_present_before=False,
        item_present_after=False))
    out = run_tool(stub, {"action": "identify",
                          "item_id": ITEM})
    check_eq(out["content"][0]["text"], "\n".join([
        HEADER % "4",
        "Item in streamed repository: "
        "before=False after=False.",
        AMBIENT_LINE, SILENCE_LINE]),
        "tool silence ambient render exact")
    # Store reply + examine panel + malformed entries
    stub = Stub(stub_result(
        new_server_texts=["junk"],
        new_store_replies=[
            {"major": 7, "minor": 3,
             "parsed": {"object_id": ITEM,
                        "store_gold": 500,
                        "raw": "e9520000f4010000"}},
            "junk"],
        new_examine_replies=[MAGIC, "junk"]))
    out = run_tool(stub, {"action": "identify",
                          "item_id": ITEM})
    lines = out["content"][0]["text"].split("\n")
    check_eq(lines[0], HEADER % "4", "mixed header")
    check_eq(lines[1],
             "Server text <malformed entry: 'junk'>",
             "malformed text entry rendered")
    check(lines[2].startswith("Store reply (7, 3): "),
          "store reply line prefix")
    check("store_gold" in lines[2] and "500" in lines[2],
          "store reply line carries gold")
    check_eq(lines[3],
             "Store reply <malformed entry: 'junk'>",
             "malformed store entry rendered")
    check_eq(lines[4],
             "Examine panel item for 0x000052e9: "
             "Magic Amulet | A humming amulet.",
             "examine panel line exact")
    check_eq(lines[5],
             "Examine panel <malformed entry: 'junk'>",
             "malformed panel entry rendered")
    check_eq(lines[6],
             "Item in streamed repository: "
             "before=True after=True.",
             "mixed presence line")
    check_eq(lines[7], TRAFFIC_LINE, "mixed traffic line")
    check_eq(len(lines), 8, "mixed line count exact")
    # Argument refusals: named, stub never called
    for args, needle in [
            ({"action": "identify"},
             "needs integer 'item_id'"),
            ({"action": "identify", "item_id": "x"},
             "needs integer 'item_id'"),
            ({"action": "identify", "item_id": True},
             "needs integer 'item_id'"),
            ({"action": "bogus", "item_id": ITEM},
             "'action' must be buy / sell / close / "
             "identify / panel"),
            ({"action": "identify", "item_id": ITEM,
              "bogus": 1},
             "does not take argument(s) ['bogus']")]:
        stub = Stub(stub_result())
        check_raises(
            server.ToolError,
            lambda s=stub, a=args: run_tool(s, a),
            "tool refuses %r" % (args,), needle)
        check_eq(stub.calls, [],
                 "tool refusal never called stub")
    # Witnessed call raising propagates and the player
    # slot is restored to the original object
    orig = server.CTX.player
    stub = Stub(exc=RuntimeError("seat gone"))
    check_raises(
        RuntimeError,
        lambda: run_tool(stub, {"action": "identify",
                                "item_id": ITEM}),
        "tool propagates witnessed failure", "seat gone")
    check_eq(stub.calls, [(ITEM, 4.0)],
             "raising stub was called once")
    check(server.CTX.player is orig,
          "player restored after exception")


def main():
    # AST self-check: zero bare asserts, so -O cannot
    # silently void the verdict
    with open(os.path.abspath(__file__)) as f:
        tree = ast.parse(f.read())
    check_eq([n.lineno for n in ast.walk(tree)
              if isinstance(n, ast.Assert)], [],
             "zero bare asserts in this file")
    test_panel_parse()
    test_lore_diff()
    test_wire_goldens()
    test_store_bracket()
    test_store_one_source_matrix()
    test_store_repository()
    test_store_refusals()
    test_tool_leg()
    print("test_identify_witness_surface: PASS "
          "(%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
