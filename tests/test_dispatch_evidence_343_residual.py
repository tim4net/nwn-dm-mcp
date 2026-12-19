#!/usr/bin/env python3
"""Dispatch / in-world evidence honesty (#343).

Desk audit findings pinned here: the message walk desync
was silent and the signature fallback only ran when the
walk found nothing, so a (31, 03) behind a schema-less
second message was missed; the fallback scanned the whole
payload, so signature bytes inside chat text minted
evidence (and a fallback (36, 02) fed the world-traffic
leg); any unknown framed kind latched world traffic and
could flip a seat in-world; truncated / zero-length /
unknown-type frames dispatched or vanished with no
census; non-P data dropped silently; one recorder
exception killed the hold loop and the seat; non-magic
buffers dropped silently; server_status_at survived
reconnect.

Run: python3 tests/test_dispatch_evidence_343_residual.py
"""
import os
import socket
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.session import DMSession, PlayerSession  # noqa: E402


def msg(major, minor, body=b""):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def frame(frame_id, payload, ftype=0x4A):
    out = bytearray(b"\x4d\x00\x00")
    out += struct.pack(">H", frame_id)
    out += struct.pack(">H", 0)
    out += bytes([ftype])
    out += struct.pack(">H", 1)
    out += struct.pack(">H", len(payload))
    out += payload
    return bytes(out)


class FakePlayer(PlayerSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    def _send_data(self, ftype, payload):
        self.sent.append((ftype, payload))
        return 0.0


SCHEMALESS = b"P\x09\x09" + b"\xff\xff\xff\xff" + b"\x00" * 4
ECHO = msg(0x36, 0x02)
STATUS = msg(0x03, 0x03)


def test_remainder_fallback():
    # Valid first message, schema-less second, (31, 03)
    # third: the fallback must run on the unwalked
    # remainder even though the walk found kinds.
    s = FakePlayer()
    s._dispatch_buffer(frame(
        7, STATUS + SCHEMALESS + msg(0x31, 0x03, b"y" * 43)))
    assert s._3103_seen_at is not None, \
        "(31,03) behind desync missed"
    cen = s.dispatch_census
    assert cen["message_walk_desyncs"] == 1, cen
    assert cen["fallback_kinds"] >= 1, cen


def test_embedded_signatures_mint_nothing():
    # Signature bytes inside junk / chat text are not a
    # message header: no (31, 03) latch, no status stamp.
    s = FakePlayer()
    junk = (SCHEMALESS + b"xxP\x31\x03hello world, this is "
            b"chat text P\x01\x03 more text here")
    s._dispatch_buffer(frame(7, junk))
    assert s._3103_seen_at is None, "embedded P 31 03 minted"
    assert s.server_status_at is None, \
        "embedded P 01 03 minted"
    # IFO confirmation: embedded in a walked chat body
    # mints nothing; at a message boundary it confirms.
    s = DMSession()
    s._send_data = lambda *a, **k: None
    s._ifo_sent = True
    chat = msg(0x09, 0x01, b"\x01\x00\x00\x00\x08\x00\x00\x00"
               b"say P\x02\x10 hi\x00")
    s._handle_data_payload(chat)
    assert not s._ifo_confirmed, "embedded P 02 10 minted"
    s._handle_data_payload(STATUS + b"P\x02\x10")
    assert s._ifo_confirmed, \
        "boundary P 02 10 must confirm"


def test_unknown_kind_no_world_flip():
    s = DMSession()
    s._send_data = lambda *a, **k: None
    s._ifo_sent = True
    s._mark_entry_requested()
    s._note_kinds({(0x7E, 0x01)})
    assert s._world_traffic_at is None, \
        "unknown kind latched world traffic"
    assert not s._in_world_evt.is_set()
    # Echo housekeeping flows in limbo; not world proof.
    s._note_kinds({(0x36, 0x02)})
    assert s._world_traffic_at is None
    assert not s._in_world_evt.is_set()
    # Allowlisted object-stream traffic confirms.
    s._note_kinds({(0x05, 0x01)})
    assert s._world_traffic_at is not None
    assert s._in_world_evt.is_set(), \
        "allowlisted world traffic must confirm entry"


def test_fallback_echo_no_world_leg():
    # A fallback-minted (36, 02) behind a schema-less
    # message still counts as a stream tick (limbo pin)
    # but must not supply the world-traffic leg.
    s = FakePlayer()
    s._ifo_sent = True
    s._mark_entry_requested()
    s._dispatch_buffer(frame(7, SCHEMALESS + ECHO))
    assert s.stream_ticks == 1, s.stream_ticks
    assert s._world_traffic_at is None, \
        "fallback (36,02) fed the world-traffic leg"
    assert not s._in_world_evt.is_set()


def test_frame_census():
    # Overrun length: censused truncated, payload still
    # recorded (the limbo pin: never worse than the old
    # single-frame dispatch).
    s = FakePlayer()
    bad = bytearray(frame(7, ECHO))
    bad[10:12] = struct.pack(">H", 0x7FFF)
    s._dispatch_buffer(bytes(bad))
    assert s.stream_ticks == 1, s.stream_ticks
    assert s.dispatch_census["truncated_frames"] == 1, \
        s.dispatch_census

    # Zero-length data frame must not swallow later
    # frames in the datagram.
    s = FakePlayer()
    zeroed_echo = b"\x00" * 7 + frame(8, ECHO)[7:]
    s._dispatch_buffer(frame(7, b"") + zeroed_echo)
    assert s.stream_ticks == 1, \
        "zero-length frame swallowed the echo frame"
    assert s.dispatch_census["zero_length_frames"] == 1, \
        s.dispatch_census

    # Dropped tail bytes are censused, not silent.
    s = FakePlayer()
    s._dispatch_buffer(frame(7, STATUS) + b"\x01\x02\x03")
    assert s.dispatch_census["dropped_tail_bytes"] == 3, \
        s.dispatch_census

    # Unknown frame type: censused, not dispatched, and
    # its fid does not advance the cumulative ack.
    s = FakePlayer()
    before = s._last_ack
    s._dispatch_buffer(frame(9, ECHO, ftype=0x77))
    assert s.stream_ticks == 0
    assert s.dispatch_census["unknown_frame_types"] == \
        {"0x77": 1}, s.dispatch_census
    assert s._last_ack == before, \
        "unknown-type fid advanced the ack"

    # Data frame whose payload is not P-leading:
    # censused as unrouted, by type.
    s = FakePlayer()
    s._dispatch_buffer(frame(7, b"X" + b"\x00" * 10))
    assert s.dispatch_census["unrouted_data_frames"] == \
        {"0x4a": 1}, s.dispatch_census

    # Reliable-bit variant of the data type routes on
    # the masked type.
    s = FakePlayer()
    s._dispatch_buffer(frame(7, ECHO, ftype=0x8A))
    assert s.stream_ticks == 1, \
        "masked data type 0x8a did not route"


class StubSock:
    def settimeout(self, _t):
        pass


class StubSess:
    """recv_plaintext script for the hold loop."""

    def __init__(self, buffers, owner):
        self.sock = StubSock()
        self.buffers = list(buffers)
        self.owner = owner
        self.closed = False

    def recv_plaintext(self, timeout=None):
        if self.buffers:
            return self.buffers.pop(0)
        self.owner._stop.set()
        raise socket.timeout()

    def close(self):
        self.closed = True

    def drain_ack_fids(self):
        return []

    def __getattr__(self, name):
        # z census fields _dispatch_buffer snapshots.
        if name.endswith("examples"):
            return []
        if name.endswith("sources"):
            return {}
        if name.endswith("snapshot"):
            return lambda: {}
        return 0


def test_hold_loop_containment():
    # One recorder raising on a buffer must not kill the
    # seat: the next buffer still dispatches, the error
    # is censused and surfaced, non-magic buffers are
    # censused instead of silently dropped.
    s = FakePlayer()
    real_handle = s._handle_data_payload
    calls = {"n": 0}

    def flaky(payload):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("recorder boom")
        return real_handle(payload)

    s._handle_data_payload = flaky
    s._tick = lambda now: None
    s._send_control = lambda: 0.0
    s.state = "connected"
    s._sess = StubSess(
        [b"\x00not magic", frame(7, STATUS), frame(8, ECHO)],
        s)
    s._hold_loop()
    assert s.stream_ticks == 1, \
        "buffer after the raising one never dispatched"
    cen = s.dispatch_census
    assert cen["hold_loop_errors"] == 1, cen
    assert cen["non_magic_buffers"] == 1, cen
    assert s.last_error and "recorder boom" in s.last_error, \
        s.last_error


def test_status_and_reset():
    s = FakePlayer()
    s._chat_queue.put("hello")
    st = s.status()
    assert st["chat_queue_depth"] == 1, st
    assert st["raw_queue_depth"] == 0, st
    assert st["dispatch_census"]["truncated_frames"] == 0, st
    # Reconnect reset clears the status stamp with the
    # other evidence latches.
    s.server_status_at = 123.0
    s._3103_seen_at = 124.0
    s._reset_entry_evidence()
    assert s.server_status_at is None
    assert s._3103_seen_at is None


def main():
    test_remainder_fallback()
    test_embedded_signatures_mint_nothing()
    test_unknown_kind_no_world_flip()
    test_fallback_echo_no_world_leg()
    test_frame_census()
    test_hold_loop_containment()
    test_status_and_reset()
    print("test_dispatch_evidence_343_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
