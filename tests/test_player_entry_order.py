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

Run: python3 tests/test_player_entry_order.py
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (build_character_select,  # noqa: E402
                                 build_login_ifo,
                                 build_login_load_character)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def char_list(entries):
    body = struct.pack("<H", len(entries))
    for name, resref in entries:
        body += struct.pack("<I", len(name)) + name.encode()
        body += b"\x00" * 4
        body += resref.encode().ljust(16, b"\x00")[:16]
        body += (b"\x11\xff\xff"
                 + b"po_hu_m_01".ljust(16, b"\x00")
                 + b"\x01\x03\x00\x00\x00\x01")  # real tail
    return server_msg(0x11, 0x02, body)


class FakePlayer(PlayerSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    def _send_data(self, ftype, payload):
        self.sent.append((ftype, payload))
        return 0.0


def main():
    s = FakePlayer()
    s._want_character = "legalplayer2"
    s._handle_data_payload(char_list(
        [("Legal Two", "legalplayer2")]))
    kinds = [(p[1], p[2]) for _f, p in s.sent]
    assert kinds == [(0x11, 0x03), (0x02, 0x11)], kinds
    assert s.sent[0][1] == build_character_select(
        0, "legalplayer2")
    assert s.sent[1][1] == build_login_load_character(
        "legalplayer2")
    assert not s._ifo_sent, "IFO must wait for the delay"
    assert s._load_sent_at is not None

    # Too early for the IFO - but the (3, 2) ModuleLoaded
    # elicitation (due at load + MODULE_LOADED_DELAY_S,
    # test_module_loaded.py) has already gone out by then.
    from nwn_dm_mcp.session import MODULE_LOADED
    load_at = s._load_sent_at
    s._tick(load_at + s.IFO_DELAY_S - 1.0)
    assert not s._ifo_sent and len(s.sent) == 3
    assert s.sent[2][1] == MODULE_LOADED

    # At the delay: the IFO goes out, exactly once.
    s._tick(load_at + s.IFO_DELAY_S + 0.1)
    assert s._ifo_sent, "IFO not sent after the delay"
    assert len(s.sent) == 4
    assert s.sent[3][1] == build_login_ifo()
    s._tick(load_at + s.IFO_DELAY_S + 0.2)
    assert len(s.sent) == 4, "IFO sent twice"

    # The (4, 3) AreaLoaded answer is scheduled for after
    # the module restore jump (load + AREA_LOADED_DELAY_S):
    # not before, and exactly once, on the raw queue. The
    # entry (4, 1) ClientArea (live census 2026-12-08: it
    # arrives ~2 s after load) must NOT trigger an early
    # answer - answering before the restore jump leaves
    # the creature un-placed.
    from nwn_dm_mcp.session import AREA_LOADED
    assert not s._area_loaded_sent
    s._handle_data_payload(server_msg(0x04, 0x01, b"\x00" * 8))
    assert not s._area_loaded_sent, \
        "entry (4,1) answered early"
    assert s._raw_queue.empty(), "early AreaLoaded queued"
    s._tick(load_at + s.AREA_LOADED_DELAY_S - 1.0)
    assert not s._area_loaded_sent, "AreaLoaded answered early"
    s._tick(load_at + s.AREA_LOADED_DELAY_S + 0.1)
    assert s._area_loaded_sent, "AreaLoaded never answered"
    queued = []
    while not s._raw_queue.empty():
        queued.append(s._raw_queue.get_nowait())
    assert queued == [AREA_LOADED], queued
    assert s.area_loaded_answers == 1
    # The (54, 2) housekeeping stream starting proves the
    # entry answer committed the restore transition, so
    # no retry follows (2026-12-09 retry-until-stream).
    s._handle_data_payload(server_msg(0x36, 0x02, b""))
    assert s.stream_ticks == 1
    s._tick(load_at + s.AREA_LOADED_DELAY_S + 10.0)
    assert s._raw_queue.empty(), "entry AreaLoaded answered twice"
    assert s.area_loaded_retries == 0

    # Post-entry, EVERY (4, 1) ClientArea (cross-area jump,
    # post-restore) gets a fresh (4, 3) re-answer - that is
    # what commits the transition (run #94 T3 probe,
    # 2026-12-08: row and saves followed each jump only
    # after the re-answer).
    s._handle_data_payload(server_msg(0x04, 0x01, b"\x00" * 8))
    s._handle_data_payload(server_msg(0x04, 0x01, b"\x00" * 8)
                           + server_msg(0x04, 0x01, b"\x00" * 8))
    queued = []
    while not s._raw_queue.empty():
        queued.append(s._raw_queue.get_nowait())
    assert queued == [AREA_LOADED] * 3, queued
    assert s.area_loaded_answers == 4
    assert s.status()["area_loaded_answers"] == 4
    # Entry timeline witness (2026-12-12): the pre-answer
    # (4, 1) is recorded with answers_before=0 (not
    # answered by design), then scheduled answer, first
    # tick, and one post_entry_4_1 answer per later (4, 1)
    # - the seat-side read that separates "committing
    # (4, 1) never arrived" from "arrived pre-answer".
    tl = s.status()["entry_timeline"]
    assert [(e["kind"], e.get("source")) for e in tl] == [
        ("client_area_4_1", None),
        ("area_loaded_4_3", "scheduled"),
        ("first_tick_54_2", None),
        ("client_area_4_1", None),
        ("area_loaded_4_3", "post_entry_4_1"),
        # Batched payload: both (4, 1)s record before
        # either re-answer fires (recorder runs first).
        ("client_area_4_1", None),
        ("client_area_4_1", None),
        ("area_loaded_4_3", "post_entry_4_1"),
        ("area_loaded_4_3", "post_entry_4_1")], tl
    assert tl[0]["answers_before"] == 0
    assert tl[0]["area_loaded_sent"] is False
    assert tl[3]["answers_before"] == 1
    assert s.status()["stream_ticks"] == 1
    assert s.status()["first_stream_tick_age_s"] is not None

    # Entry retry (2026-12-09): a fresh feed-driven seat
    # whose restore jump lands AFTER the +14 s shot never
    # commits - the pre-answer restore (4, 1) is ignored
    # and no further (4, 1) follows the landing, so the
    # (54, 2) stream never starts. The entry answer must
    # repeat on the retry interval until the stream
    # starts, then stop.
    s3 = FakePlayer()
    s3._want_character = "legalplayer2"
    s3._handle_data_payload(char_list(
        [("Legal Two", "legalplayer2")]))
    load3 = s3._load_sent_at
    entry3 = load3 + s3.AREA_LOADED_DELAY_S
    s3._tick(entry3 + 0.1)
    assert s3.area_loaded_answers == 1
    s3._raw_queue.get_nowait()
    s3._tick(entry3 + s3.AREA_LOADED_RETRY_INTERVAL_S - 1.0)
    assert s3._raw_queue.empty(), "retry answered early"
    s3._tick(entry3 + s3.AREA_LOADED_RETRY_INTERVAL_S + 0.1)
    assert [s3._raw_queue.get_nowait()] == [AREA_LOADED]
    assert s3.area_loaded_retries == 1
    assert s3.status()["area_loaded_retries"] == 1
    # Stream starts: retries stop for good.
    s3._handle_data_payload(server_msg(0x36, 0x02, b""))
    s3._tick(entry3 + 10 * s3.AREA_LOADED_RETRY_INTERVAL_S)
    assert s3._raw_queue.empty(), "retry after stream start"
    assert s3.area_loaded_answers == 2

    # The retry is bounded: a seat whose stream never
    # starts answers 1 + AREA_LOADED_RETRY_MAX times, no
    # more, however long the tick runs.
    s4 = FakePlayer()
    s4._want_character = "legalplayer2"
    s4._handle_data_payload(char_list(
        [("Legal Two", "legalplayer2")]))
    load4 = s4._load_sent_at
    for i in range(s4.AREA_LOADED_RETRY_MAX + 5):
        s4._tick(load4 + s4.AREA_LOADED_DELAY_S
                 + i * s4.AREA_LOADED_RETRY_INTERVAL_S + 0.1)
    assert s4.area_loaded_retries == s4.AREA_LOADED_RETRY_MAX
    assert s4.area_loaded_answers == \
        1 + s4.AREA_LOADED_RETRY_MAX
    queued = []
    while not s4._raw_queue.empty():
        queued.append(s4._raw_queue.get_nowait())
    assert queued == [AREA_LOADED] * len(queued)
    assert len(queued) == 1 + s4.AREA_LOADED_RETRY_MAX
    # Limbo shape (2026-12-12 verbatim): answers exhaust
    # the retry cap, no (4, 1) ever recorded, no first
    # tick - timeline says so explicitly.
    tl4 = s4.status()["entry_timeline"]
    assert [e.get("source") for e in tl4] == (
        ["scheduled"]
        + ["retry"] * s4.AREA_LOADED_RETRY_MAX), tl4
    assert s4.status()["client_area_messages"] == 0
    assert s4.status()["first_stream_tick_age_s"] is None

    # A fresh session that never loaded sends no IFO.
    s2 = FakePlayer()
    s2._tick(time.time() + 1000)
    assert s2.sent == []
    print("player entry order: ok")


if __name__ == "__main__":
    main()
