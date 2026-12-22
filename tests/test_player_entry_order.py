#!/usr/bin/env python3
"""Player entry-order test: the vault character list must
produce select (11, 03) + direct load (02, 11) immediately,
and the entry request (02, 0f) only after IFO_DELAY_S, from
the hold-loop tick. The order is the placement fix
(2026-12-03, PLAYER.md "Placement"): IFO before the load
leaves the creature un-placed; IFO after it lets the
module entry chain place the creature (restore jump,
location saves). Also: the entry (4, 1) ClientArea must
not trigger an early (4, 3) AreaLoaded answer, and every
post-entry (4, 1) must get a fresh (4, 3) re-answer (the
transition commit, 2026-12-08), and the entry answer must
be retried until the (54, 2) stream starts if the restore
jump lands after the single +14 s shot (2026-12-09).

Audit fix (#530): every verdict goes through check() with
an explicit counter (PASS survives python3 -O, AST
no-bare-assert self-check); timing constants are pinned to
literals and every due boundary is ticked at due-epsilon
and exactly due; wire witnesses are golden literal bytes
with ftype asserted, never builder/constant self-reads;
selection matrix covers pick-second, case variant,
want-None, missing-want, empty, duplicate list and
upload mode with selected fields pinned; the char-list
fixture is golden-byte pinned, refuses overlong resrefs
instead of truncating, and malformed/truncated/count-
mismatch lists send nothing; timeline and status witnesses
are exact dicts; retry matrix covers stream-before-
scheduled, (4, 1) during a pending retry, same-now and
backwards ticks; manual-answer, timeline eviction,
failing-IFO-send and never-loaded legs pin current
semantics exactly.

Run: python3 tests/test_player_entry_order.py
"""
import ast
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import parse_character_list  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


# Golden wire bytes, pinned as literals (#530 class 3):
# a builder or constant byte regression must fail here,
# not pass by comparing the code against itself.
GOLDEN_SELECT_LEGAL = bytes.fromhex(
    "70110317000000006c6567616c706c617965723200000000")
GOLDEN_LOAD_LEGAL = bytes.fromhex(
    "700211170000006c6567616c706c6179657232000000000d")
GOLDEN_SELECT_FIRST = bytes.fromhex(
    "701103170000000066697273746f6e650000000000000000")
GOLDEN_LOAD_FIRST = bytes.fromhex(
    "7002111700000066697273746f6e6500000000000000000d")
GOLDEN_SELECT_16 = bytes.fromhex(
    "70110317000000006162636465666768696a6b6c6d6e6f70")
GOLDEN_LOAD_16 = bytes.fromhex(
    "700211170000006162636465666768696a6b6c6d6e6f700d")
GOLDEN_IFO = bytes.fromhex("70020f06000000")
GOLDEN_AREA_LOADED = bytes.fromhex("700403")
GOLDEN_MODULE_LOADED = bytes.fromhex("700302")
GOLDEN_CHAR_LIST = bytes.fromhex(
    "501102420000000100090000004c6567616c2054776f"
    "000000006c6567616c706c61796572320000000011ffff"
    "706f5f68755f6d5f3031000000000000010300000001")
FTYPE = 0x4A


def server_msg(major, minor, body, declared=None):
    total = 2 + 4 + len(body) if declared is None else declared
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", total) + body)


def char_list(entries, last=b""):
    body = struct.pack("<H", len(entries))
    for name, resref in entries:
        name_b = name.encode() if isinstance(name, str) else name
        resref_b = (resref.encode()
                    if isinstance(resref, str) else resref)
        if len(resref_b) > 16:
            # The old fixture truncated silently, masking
            # parser behaviour (#530 class 5). Refuse.
            raise ValueError("fixture resref over 16 bytes")
        body += struct.pack("<I", len(name_b)) + name_b
        body += struct.pack("<I", len(last)) + last
        body += resref_b.ljust(16, b"\x00")
        body += (b"\x11\xff\xff"
                 + b"po_hu_m_01".ljust(16, b"\x00")
                 + b"\x01\x03\x00\x00\x00\x01")  # real tail
    return server_msg(0x11, 0x02, body)


class FakePlayer(PlayerSession):
    def __init__(self, fail_ifo=False):
        super().__init__()
        self.sent = []
        self.attempts = []
        self.fail_ifo = fail_ifo

    def _send_data(self, ftype, payload):
        self.attempts.append((ftype, payload))
        if self.fail_ifo and payload == GOLDEN_IFO:
            raise OSError("injected IFO send failure")
        self.sent.append((ftype, payload))
        return 0.0


def drain_raw(session):
    queued = []
    while not session._raw_queue.empty():
        queued.append(session._raw_queue.get_nowait())
    return queued


def timeline(session):
    """Entry timeline as exact dicts modulo at/age_s,
    whose types and presence are checked per entry."""
    out = []
    for entry in session.status()["entry_timeline"]:
        check(isinstance(entry["at"], float)
              and entry["at"] > 0, "timeline at stamp")
        check(isinstance(entry["age_s"], float)
              and entry["age_s"] >= 0, "timeline age_s")
        out.append({k: v for k, v in entry.items()
                    if k not in ("at", "age_s")})
    return out


def status_subset(session):
    st = session.status()
    keys = ("phase", "characters", "selected_character",
            "upload_sent", "area_loaded_answers",
            "area_loaded_retries", "stream_ticks",
            "client_area_messages", "module_loaded_sent",
            "direct_load_sent", "want_character")
    return {k: st[k] for k in keys}


def fresh_selected(want="legalplayer2", entries=None,
                   fail_ifo=False):
    session = FakePlayer(fail_ifo=fail_ifo)
    session._want_character = want
    if entries is None:
        entries = [("Legal Two", "legalplayer2")]
    session._handle_data_payload(char_list(entries))
    return session


def main():
    # ---- class 1: no bare assert anywhere in this file.
    with open(os.path.abspath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "no bare assert statements")

    # ---- class 2: timing constants pinned to literals.
    for attr, want in (("IFO_DELAY_S", 8.0),
                       ("AREA_LOADED_DELAY_S", 14.0),
                       ("AREA_LOADED_RETRY_INTERVAL_S", 5.0),
                       ("MODULE_LOADED_DELAY_S", 1.0)):
        got = getattr(PlayerSession, attr)
        check_eq(got, want, attr + " literal")
        check(type(got) is float, attr + " is float")
    check_eq(PlayerSession.AREA_LOADED_RETRY_MAX, 18,
             "AREA_LOADED_RETRY_MAX literal")
    check(type(PlayerSession.AREA_LOADED_RETRY_MAX) is int,
          "AREA_LOADED_RETRY_MAX is int, not bool")

    # ---- class 5: fixture golden bytes + refusal.
    check_eq(char_list([("Legal Two", "legalplayer2")]),
             GOLDEN_CHAR_LIST, "char_list fixture golden")
    check_eq(parse_character_list(GOLDEN_CHAR_LIST),
             [("Legal Two", "legalplayer2")],
             "golden char list parses exact")
    try:
        char_list([("Legal Two", "a" * 17)])
        refused = False
    except ValueError:
        refused = True
    check(refused, "fixture refuses overlong resref")

    # ---- main flow, exact boundaries, golden wire.
    s = fresh_selected()
    check_eq(s.sent, [(FTYPE, GOLDEN_SELECT_LEGAL),
                      (FTYPE, GOLDEN_LOAD_LEGAL)],
             "select+load golden with ftype")
    check_eq(s.characters, [("Legal Two", "legalplayer2")],
             "characters exact")
    check_eq(s.selected_character, "legalplayer2",
             "selected_character")
    check_eq(s._selected_name, "Legal Two", "selected name")
    check(s._select_sent, "select sent latch")
    check(not s._ifo_sent, "IFO must wait for the delay")
    check(s._load_sent_at is not None, "load stamp set")
    load_at = s._load_sent_at
    check_eq(s._area_loaded_due_at - load_at, 14.0,
             "area due is load + 14.0 literal")
    check_eq(s._module_loaded_due_at - load_at, 1.0,
             "module due is load + 1.0 literal")
    check_eq(status_subset(s), {
        "phase": "character-list",
        "characters": [{"name": "Legal Two",
                        "resref": "legalplayer2"}],
        "selected_character": "legalplayer2",
        "upload_sent": False, "area_loaded_answers": 0,
        "area_loaded_retries": 0, "stream_ticks": 0,
        "client_area_messages": 0,
        "module_loaded_sent": False,
        "direct_load_sent": True,
        "want_character": "legalplayer2"},
        "status subset after select")

    # ModuleLoaded: due-epsilon nothing, exactly due sends,
    # same-now repeat sends nothing more.
    s._tick(load_at + 1.0 - 1e-6)
    check_eq(len(s.sent), 2, "module loaded early")
    s._tick(load_at + 1.0)
    check_eq(s.sent[2], (FTYPE, GOLDEN_MODULE_LOADED),
             "module loaded golden at exact due")
    s._tick(load_at + 1.0)
    check_eq(len(s.sent), 3, "module loaded sent twice")

    # IFO: due-epsilon nothing, exactly due sends once.
    s._tick(load_at + 8.0 - 1e-6)
    check(not s._ifo_sent, "IFO sent before due")
    check_eq(len(s.sent), 3, "IFO early send")
    s._tick(load_at + 8.0)
    check(s._ifo_sent, "IFO not sent at exact due")
    check_eq(s.sent[3], (FTYPE, GOLDEN_IFO),
             "IFO golden with ftype")
    check_eq(s._load_sent_at, None,
             "load stamp cleared by IFO leg")
    s._tick(load_at + 8.0)
    s._tick(load_at + 8.1)
    check_eq(len(s.sent), 4, "IFO sent twice")

    # Entry (4,1) must not answer early; scheduled answer
    # at exactly load + 14.0, once, golden on the raw queue.
    check(not s._area_loaded_sent, "area sent before due")
    s._handle_data_payload(server_msg(0x04, 0x01, b"\x00" * 8))
    check(not s._area_loaded_sent, "entry (4,1) answered early")
    check_eq(drain_raw(s), [], "early AreaLoaded queued")
    s._tick(load_at + 14.0 - 1e-6)
    check(not s._area_loaded_sent, "AreaLoaded before due")
    check_eq(drain_raw(s), [], "AreaLoaded queued early")
    s._tick(load_at + 14.0)
    check(s._area_loaded_sent, "AreaLoaded never answered")
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "scheduled AreaLoaded golden")
    check_eq(s.area_loaded_answers, 1, "answers after scheduled")
    check_eq(s._area_loaded_retry_due_at, load_at + 19.0,
             "retry armed at scheduled + 5.0 literal")
    s._tick(load_at + 14.0)
    check_eq(drain_raw(s), [], "scheduled answered twice")

    # Stream start stops retries for good.
    s._handle_data_payload(server_msg(0x36, 0x02, b""))
    check_eq(s.stream_ticks, 1, "stream tick counted")
    s._tick(load_at + 24.0)
    check_eq(drain_raw(s), [], "retry after stream start")
    check_eq(s.area_loaded_retries, 0, "retries after stream")
    check_eq(s._area_loaded_retry_due_at, None,
             "retry disarmed after stream tick")

    # Post-entry: every (4,1) re-answers, batched included.
    s._handle_data_payload(server_msg(0x04, 0x01, b"\x00" * 8))
    s._handle_data_payload(server_msg(0x04, 0x01, b"\x00" * 8)
                           + server_msg(0x04, 0x01, b"\x00" * 8))
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED] * 3,
             "post-entry re-answers golden")
    check_eq(s.client_area_messages, 4,
             "client_area_messages exact on main seat")
    check_eq(status_subset(s), {
        "phase": "in-world",
        "characters": [{"name": "Legal Two",
                        "resref": "legalplayer2"}],
        "selected_character": "legalplayer2",
        "upload_sent": False, "area_loaded_answers": 4,
        "area_loaded_retries": 0, "stream_ticks": 1,
        "client_area_messages": 4,
        "module_loaded_sent": True,
        "direct_load_sent": True,
        "want_character": "legalplayer2"},
        "status subset after entry")
    check(s.status()["first_stream_tick_age_s"] is not None,
          "first stream tick age present")
    check_eq(timeline(s), [
        {"kind": "client_area_4_1", "resref": None,
         "parsed": False, "answers_before": 0,
         "area_loaded_sent": False, "ticks": 0},
        {"kind": "area_loaded_4_3", "source": "scheduled",
         "satisfies_entry": True, "answers": 1,
         "client_area_messages": 1, "ticks": 0},
        {"kind": "first_tick_54_2", "answers": 1,
         "client_area_messages": 1},
        {"kind": "client_area_4_1", "resref": None,
         "parsed": False, "answers_before": 1,
         "area_loaded_sent": True, "ticks": 1},
        {"kind": "area_loaded_4_3", "source": "post_entry_4_1",
         "satisfies_entry": True, "answers": 2,
         "client_area_messages": 2, "ticks": 1},
        {"kind": "client_area_4_1", "resref": None,
         "parsed": False, "answers_before": 2,
         "area_loaded_sent": True, "ticks": 1},
        {"kind": "client_area_4_1", "resref": None,
         "parsed": False, "answers_before": 2,
         "area_loaded_sent": True, "ticks": 1},
        {"kind": "area_loaded_4_3", "source": "post_entry_4_1",
         "satisfies_entry": True, "answers": 3,
         "client_area_messages": 4, "ticks": 1},
        {"kind": "area_loaded_4_3", "source": "post_entry_4_1",
         "satisfies_entry": True, "answers": 4,
         "client_area_messages": 4, "ticks": 1}],
        "main timeline exact dicts")

    # ---- class 4: selection matrix.
    s = fresh_selected(want="LEGALPLAYER2", entries=[
        ("First One", "firstone"),
        ("Legal Two", "legalplayer2"),
        ("Third", "thirdchar")])
    check_eq(s.sent, [(FTYPE, GOLDEN_SELECT_LEGAL),
                      (FTYPE, GOLDEN_LOAD_LEGAL)],
             "pick-second case-variant golden")
    check_eq((s.selected_character, s._selected_name),
             ("legalplayer2", "Legal Two"),
             "pick-second selected fields")
    check_eq(s.characters,
             [("First One", "firstone"),
              ("Legal Two", "legalplayer2"),
              ("Third", "thirdchar")],
             "pick-second characters exact")

    s = fresh_selected(want=None, entries=[
        ("First One", "firstone"),
        ("Legal Two", "legalplayer2")])
    check_eq(s.sent, [(FTYPE, GOLDEN_SELECT_FIRST),
                      (FTYPE, GOLDEN_LOAD_FIRST)],
             "want-None picks first golden")
    check_eq((s.selected_character, s._selected_name),
             ("firstone", "First One"), "want-None fields")

    for label, want, entries in (
            ("missing-want", "missing",
             [("First One", "firstone")]),
            ("empty list", "legalplayer2", [])):
        s = fresh_selected(want=want, entries=entries)
        check_eq(s.sent, [], label + " sends nothing")
        check_eq(s.selected_character, None,
                 label + " no selection")
        check_eq(s._selected_name, None, label + " no name")
        check(not s._select_sent, label + " select latch clear")
        check_eq(s._load_sent_at, None, label + " no load stamp")
        check_eq(s.characters, entries, label + " characters")
        check_eq(s.status()["phase"],
                 "character-list" if entries else "disconnected",
                 label + " phase")

    # Duplicate list: second identical list sends nothing.
    s = fresh_selected()
    s._handle_data_payload(char_list(
        [("Legal Two", "legalplayer2")]))
    check_eq(len(s.sent), 2, "duplicate list re-selected")
    check_eq(s.characters, [("Legal Two", "legalplayer2")],
             "duplicate list characters")

    # Upload mode never selects.
    s = FakePlayer()
    s._want_upload = b"fake-bic"
    s.characters = [("Legal Two", "legalplayer2")]
    s._maybe_select()
    check_eq(s.sent, [], "upload mode sends no select")
    check_eq(s.selected_character, None,
             "upload mode no selection")
    check(not s._select_sent, "upload mode latch clear")

    # Name/resref shapes: 64-byte name and non-ASCII name
    # and a last name all select; 16-byte resref is exact.
    s = fresh_selected(entries=[("A" * 64, "legalplayer2")])
    check_eq(s._selected_name, "A" * 64, "64-byte name")
    check_eq(s.sent[0], (FTYPE, GOLDEN_SELECT_LEGAL),
             "64-byte name select golden")
    s = fresh_selected(entries=[("Légal Üser", "legalplayer2")])
    check_eq(s._selected_name, "Légal Üser", "non-ASCII name")
    s = FakePlayer()
    s._want_character = "legalplayer2"
    s._handle_data_payload(char_list(
        [("Legal", "legalplayer2")], last=b"Two"))
    check_eq(s._selected_name, "Legal Two", "last name joined")
    s = fresh_selected(want="abcdefghijklmnop", entries=[
        ("Legal Two", "abcdefghijklmnop")])
    check_eq(s.sent, [(FTYPE, GOLDEN_SELECT_16),
                      (FTYPE, GOLDEN_LOAD_16)],
             "16-byte resref golden, no padding")

    # ---- class 5: malformed lists send nothing.
    good = char_list([("Legal Two", "legalplayer2")])
    malformed = (
        ("truncated last byte", good[:-1]),
        ("truncated half", good[:30]),
        ("count overstates", good[:7] + bytes([2]) + good[8:]),
        ("count zero with entry",
         good[:7] + bytes([0]) + good[8:]),
        ("declared length huge",
         good[:3] + struct.pack("<I", 999) + good[7:]),
        ("declared length short",
         good[:3] + struct.pack("<I", 10) + good[7:]),
        ("65-byte name",
         char_list([("A" * 65, "legalplayer2")])),
        ("empty name", char_list([("", "legalplayer2")])),
        ("duplicate resref case-folded", char_list(
            [("One", "samechar"), ("Two", "SAMECHAR")])),
        ("resref with space",
         char_list([("Legal Two", "legal player")])),
        ("resref with slash",
         char_list([("Legal Two", "legal/player")])),
    )
    for label, payload in malformed:
        s = FakePlayer()
        s._want_character = "legalplayer2"
        s._handle_data_payload(payload)
        check_eq(s.sent, [], label + " sends nothing")
        check_eq(s.characters, [], label + " no characters")
        check_eq(s.selected_character, None,
                 label + " no selection")
        check_eq(s.status()["phase"], "disconnected",
                 label + " phase")
    # Trailing byte past the declared frame: the parser
    # refuses the whole buffer, but the handler walks the
    # declared frame and selects; pin that distinction.
    check_eq(parse_character_list(good + b"\x00"), None,
             "trailing byte parse refusal")
    s = FakePlayer()
    s._want_character = "legalplayer2"
    s._handle_data_payload(good + b"\x00")
    check_eq(s.sent, [(FTYPE, GOLDEN_SELECT_LEGAL),
                      (FTYPE, GOLDEN_LOAD_LEGAL)],
             "trailing byte handler selects on declared frame")

    # ---- class 7: retry matrix.
    # Exact retry boundary, same-now and backwards ticks.
    s = fresh_selected()
    load_at = s._load_sent_at
    s._tick(load_at + 14.0)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "retry seat scheduled golden")
    s._tick(load_at + 19.0 - 1e-6)
    check_eq(drain_raw(s), [], "retry before exact due")
    s._tick(load_at + 19.0)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "retry at exact due golden")
    check_eq((s.area_loaded_answers, s.area_loaded_retries),
             (2, 1), "retry counts exact")
    s._tick(load_at + 19.0)
    check_eq(drain_raw(s), [], "retry same-now repeat")
    s._tick(load_at + 10.0)
    check_eq(drain_raw(s), [], "retry backwards tick")
    check_eq(s._area_loaded_retry_due_at, load_at + 24.0,
             "retry next due literal")
    s._handle_data_payload(server_msg(0x36, 0x02, b""))
    s._tick(load_at + 24.0)
    check_eq(drain_raw(s), [], "retry stops at stream")
    check_eq(s.area_loaded_answers, 2, "answers after stream")

    # Stream before the scheduled answer: retry never arms.
    s = fresh_selected()
    load_at = s._load_sent_at
    s._handle_data_payload(server_msg(0x36, 0x02, b""))
    s._tick(load_at + 14.0)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "pre-stream scheduled golden")
    check_eq(s._area_loaded_retry_due_at, None,
             "pre-stream retry never armed")
    s._tick(load_at + 100.0)
    check_eq(drain_raw(s), [], "pre-stream later retry")
    check_eq((s.area_loaded_answers, s.area_loaded_retries),
             (1, 0), "pre-stream counts")

    # (4,1) during a pending retry: post-entry answer fires
    # and the pending retry still fires at its exact due.
    s = fresh_selected()
    load_at = s._load_sent_at
    s._tick(load_at + 14.0)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "pending-retry scheduled golden")
    s._handle_data_payload(server_msg(0x04, 0x01, b"\x00" * 8))
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "(4,1) during retry re-answer golden")
    check_eq((s.area_loaded_answers, s.area_loaded_retries),
             (2, 0), "(4,1) during retry counts")
    s._tick(load_at + 19.0)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "pending retry still fires golden")
    check_eq((s.area_loaded_answers, s.area_loaded_retries),
             (3, 1), "pending retry counts after due")

    # Retry cap: 1 scheduled + 18 retries, then disarmed.
    s = fresh_selected()
    load_at = s._load_sent_at
    for i in range(24):
        s._tick(load_at + 14.0 + i * 5.0)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED] * 19,
             "cap raw queue exact golden list")
    check_eq((s.area_loaded_answers, s.area_loaded_retries),
             (19, 18), "cap counts literal")
    check_eq(s._area_loaded_retry_due_at, None,
             "cap retry disarmed")
    check_eq(s.client_area_messages, 0, "limbo client areas")
    check_eq(s.status()["first_stream_tick_age_s"], None,
             "limbo first tick age")
    tl = timeline(s)
    check_eq([e.get("source") for e in tl],
             ["scheduled"] + ["retry"] * 18,
             "limbo timeline sources literal")
    check_eq([e["answers"] for e in tl], list(range(1, 20)),
             "limbo timeline answers sequence")
    check(all(e["satisfies_entry"] is True for e in tl),
          "limbo timeline satisfies_entry")
    check(all(e["client_area_messages"] == 0
              and e["ticks"] == 0 for e in tl),
          "limbo timeline counters zero")
    s._tick(load_at + 1000.0)
    check_eq(drain_raw(s), [], "cap far-future tick")

    # ---- class 6: manual answer does not satisfy entry.
    s = fresh_selected()
    load_at = s._load_sent_at
    s._answer_area_loaded(source="manual",
                          satisfies_entry=False)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "manual answer golden")
    check(not s._area_loaded_sent,
          "manual answer leaves entry unsatisfied")
    check_eq(s.area_loaded_answers, 1, "manual answer counted")
    s._handle_data_payload(server_msg(0x04, 0x01, b"\x00" * 8))
    check_eq(drain_raw(s), [],
             "(4,1) after manual still pre-entry")
    s._tick(load_at + 14.0)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "scheduled still fires after manual")
    check_eq(timeline(s), [
        {"kind": "area_loaded_4_3", "source": "manual",
         "satisfies_entry": False, "answers": 1,
         "client_area_messages": 0, "ticks": 0},
        {"kind": "client_area_4_1", "resref": None,
         "parsed": False, "answers_before": 1,
         "area_loaded_sent": False, "ticks": 0},
        {"kind": "area_loaded_4_3", "source": "scheduled",
         "satisfies_entry": True, "answers": 2,
         "client_area_messages": 1, "ticks": 0}],
        "manual timeline exact dicts")

    # Timeline eviction: deque maxlen 64, oldest evicted.
    s = fresh_selected()
    load_at = s._load_sent_at
    s._tick(load_at + 14.0)
    drain_raw(s)
    for _ in range(70):
        s._handle_data_payload(
            server_msg(0x04, 0x01, b"\x00" * 8))
    check_eq(s.entry_timeline.maxlen, 64, "timeline maxlen")
    check_eq(len(s.entry_timeline), 64, "timeline evicted len")
    check_eq((s.area_loaded_answers, s.client_area_messages),
             (71, 70), "eviction counters exact")
    tl = timeline(s)
    check_eq(tl[0], {"kind": "client_area_4_1",
                     "resref": None, "parsed": False,
                     "answers_before": 39,
                     "area_loaded_sent": True, "ticks": 0},
             "eviction first surviving entry")
    check_eq(tl[-1], {"kind": "area_loaded_4_3",
                      "source": "post_entry_4_1",
                      "satisfies_entry": True, "answers": 71,
                      "client_area_messages": 70, "ticks": 0},
             "eviction last entry")

    # ---- class 8: failing IFO send, never-loaded.
    s = fresh_selected(fail_ifo=True)
    load_at = s._load_sent_at
    # One jump tick past every due: the IFO failure returns
    # early, so the scheduled answer waits for the next
    # tick; the IFO itself is never retried.
    s._tick(load_at + 20.0)
    check_eq(s.attempts[-1], (FTYPE, GOLDEN_IFO),
             "failing IFO attempted golden")
    check(not s._ifo_sent, "failing IFO latch clear")
    check_eq(s._load_sent_at, None,
             "failing IFO load stamp already cleared")
    check_eq(drain_raw(s), [],
             "failing IFO tick answers nothing")
    check_eq(s.status()["phase"], "character-list",
             "failing IFO phase")
    s._tick(load_at + 20.0)
    check_eq(drain_raw(s), [GOLDEN_AREA_LOADED],
             "next tick scheduled answer golden")
    ifo_attempts = [a for a in s.attempts
                    if a[1] == GOLDEN_IFO]
    check_eq(len(ifo_attempts), 1, "IFO never retried")

    s = FakePlayer()
    s._tick(time.time() + 1000)
    check_eq(s.sent, [], "never-loaded sends nothing")
    check_eq(s.attempts, [], "never-loaded attempts nothing")
    check_eq(drain_raw(s), [], "never-loaded raw queue empty")
    check(not s._ifo_sent, "never-loaded IFO latch")
    check(not s._area_loaded_sent, "never-loaded area latch")
    check_eq((s.area_loaded_answers, s.area_loaded_retries,
              s.stream_ticks, s.client_area_messages),
             (0, 0, 0, 0), "never-loaded counters")
    check_eq(list(s.entry_timeline), [],
             "never-loaded timeline empty")
    check_eq(status_subset(s), {
        "phase": "disconnected", "characters": [],
        "selected_character": None, "upload_sent": False,
        "area_loaded_answers": 0, "area_loaded_retries": 0,
        "stream_ticks": 0, "client_area_messages": 0,
        "module_loaded_sent": False,
        "direct_load_sent": False, "want_character": None},
        "never-loaded status subset")

    print("player entry order: ok (%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
