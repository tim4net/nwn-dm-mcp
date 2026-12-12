#!/usr/bin/env python3
"""Frame-iteration dispatch test (2026-12-12 limbo pin).

The tap proved the server innocent in entry limbo: state
promoted 1->2, EchoRequest (54, 2) sent every ~6 s,
perception live, seat ticks=0. The failure is seat-side
dispatch: the hold loop parsed ONE frame per datagram and
parse_frame's payload ran unbounded past the [10:12] length,
so an echo riding frame 2+ of a batched datagram was walked
as garbage ('M' header read as a message) and never counted.
Same hole after a schema-less message inside one payload:
the walk desyncs and the desync fallback scanned only
(31, 03)/(01, 03), not (36, 02). Stochastic placed/limbo
follows from whether the echo happens to land in frame 1.

Fix: iterate every frame in the buffer and dispatch each
payload; bound parse_frame's payload by [10:12]; scan the
unwalked tail for the (36, 02) signature on desync.

Run: python3 tests/test_frame_iteration.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import parse_frame  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def server_frame(frame_id, payload, ftype=0x4A):
    """One inbound 0x4D frame: [8:10] total frames,
    [10:12] payload length (u16 BE) - the form
    _buffer_frame_ids / _expand_compressed already walk."""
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


def main():
    echo = server_msg(0x36, 0x02, b"")
    status = server_msg(0x03, 0x03, b"")

    # parse_frame bounds its payload by [10:12]: frame 2's
    # header must not leak into frame 1's payload.
    batched = server_frame(7, status) + server_frame(8, echo)
    fr = parse_frame(batched)
    assert fr["payload"] == status, fr["payload"].hex()

    # Batched datagram: echo in frame 2 is dispatched and
    # counted; both frame ids are ack-registered.
    s = FakePlayer()
    s._dispatch_buffer(batched)
    assert s.stream_ticks == 1, s.stream_ticks
    assert s.first_stream_tick_at is not None
    assert s.frames_in == 2, s.frames_in

    # Echo in frame 1, other traffic in frame 2: still
    # counted exactly once.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, echo)
                       + server_frame(8, status))
    assert s.stream_ticks == 1, s.stream_ticks

    # Two echoes batched: both counted.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, echo)
                       + server_frame(8, echo))
    assert s.stream_ticks == 2, s.stream_ticks

    # Schema-less message ahead of the echo in ONE payload:
    # the walk desyncs at the bad length; the tail scan
    # still counts the echo.
    s = FakePlayer()
    schemaless = b"P\x09\x09" + b"\xff\xff\xff\xff" + b"\x00" * 4
    s._handle_data_payload(schemaless + echo)
    assert s.stream_ticks == 1, s.stream_ticks

    # Walkable payload: no double count from the tail scan
    # (the walk covers the whole payload, tail is empty).
    s = FakePlayer()
    s._handle_data_payload(status + echo)
    assert s.stream_ticks == 1, s.stream_ticks

    # Framing surprise (length field past buffer end) never
    # does worse than the old single-frame dispatch: the
    # payload still reaches the recorders.
    s = FakePlayer()
    bad = bytearray(server_frame(7, echo))
    bad[10:12] = struct.pack(">H", 0x7FFF)
    s._dispatch_buffer(bytes(bad))
    assert s.stream_ticks == 1, s.stream_ticks

    # Raw echo census (PR #63 residual): full signature
    # 50 36 02 0b000000 counted in every plaintext buffer
    # before dispatch, frame types censused beside it.
    real_echo = server_msg(0x36, 0x02, b"\x00" * 5)
    assert real_echo[:7] == b"P\x36\x02\x0b\x00\x00\x00"
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, real_echo)
                       + server_frame(8, status))
    assert s.raw_echo_signatures == 1, s.raw_echo_signatures
    assert s.stream_ticks == 1, s.stream_ticks
    assert s.frame_type_census == {"0x4a": 2}, \
        s.frame_type_census
    st = s.status()
    assert st["raw_echo_signatures"] == 1, st
    assert st["frame_type_census"] == {"0x4a": 2}, st

    # Echo signature inside a non-DATA frame (fragment
    # form): raw counts it, walked ticks do not - the
    # exact raw > ticks discriminator for the residual.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, real_echo,
                                    ftype=0x0F))
    assert s.raw_echo_signatures == 1, s.raw_echo_signatures
    assert s.stream_ticks == 0, s.stream_ticks
    assert s.frame_type_census == {"0x0f": 1}, \
        s.frame_type_census

    # Real wire batching: only frame 1 carries the magic
    # + id fields; later headers are seven zero bytes +
    # type/total/length (lane2d capture). An echo riding
    # a zeroed-header frame 2 must still dispatch.
    s = FakePlayer()
    zeroed_echo = b"\x00" * 7 + server_frame(8, echo)[7:]
    s._dispatch_buffer(server_frame(7, status) + zeroed_echo)
    assert s.stream_ticks == 1, s.stream_ticks
    assert s.frames_in == 2, s.frames_in

    # 0x50 (control|0x40, reliable-window copy) counts
    # as control seen, same as 0x10.
    s = FakePlayer()
    assert s._dispatch_buffer(server_frame(0, b"", ftype=0x50))
    assert s._dispatch_buffer(server_frame(0, b"", ftype=0x10))

    print("test_frame_iteration: ok")


if __name__ == "__main__":
    main()
