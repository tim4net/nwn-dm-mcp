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

Hardened per #491: every verdict is an explicit check() that
raises, never a bare assert, so the verdict survives
python3 -O (an AST leg scans this file for Assert nodes, and
no dispatch side effect lives inside a check). Golden header
hex pins the wire form independently of the builder. Every
dispatch leg pins the full state tuple (ticks, frames_in,
frame_type_census, raw_echo_signatures, _last_ack, seen ids,
recorded sends, full dispatch_census), so double-dispatch
and census pollution cannot hide behind subset asserts.
Batching, duplicate/wrap id, unknown/zero-length/truncated/
dropped-tail, desync fallback (36,02)/(31,03)/(01,03),
body-embedded signature, and control-frame matrices are
pinned exactly as the source behaves today.

Run: python3 tests/test_frame_iteration.py
Also under -O: same verdict, same check count.
"""
import ast
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import parse_frame  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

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


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def server_frame(frame_id, payload, ftype=0x4A, ack=0,
                 total=1, checksum=b"\x00\x00"):
    """One inbound 0x4D frame: [8:10] total frames,
    [10:12] payload length (u16 BE) - the form
    _buffer_frame_ids / _expand_compressed already walk."""
    out = bytearray(b"\x4d" + checksum)
    out += struct.pack(">H", frame_id)
    out += struct.pack(">H", ack)
    out += bytes([ftype])
    out += struct.pack(">H", total)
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


EMPTY_DC = {"truncated_frames": 0, "zero_length_frames": 0,
            "dropped_tail_bytes": 0,
            "unknown_frame_types": {},
            "unrouted_data_frames": {},
            "message_walk_desyncs": 0,
            "message_remainder_bytes": 0,
            "fallback_kinds": 0,
            "non_magic_buffers": 0,
            "hold_loop_errors": 0}


def expect_state(s, label, ticks, frames, census, raw, ack,
                 seen, dc=None, sent=None):
    want_dc = dict(EMPTY_DC)
    if dc:
        want_dc.update(dc)
    got = (s.stream_ticks, s.frames_in, s.frame_type_census,
           s.raw_echo_signatures, s._last_ack,
           sorted(s._seen_server_ids), s.sent,
           s.dispatch_census)
    want = (ticks, frames, census, raw, ack, seen,
            [] if sent is None else sent, want_dc)
    check(got == want,
          label + ": got " + repr(got) + " want " + repr(want))


def main():
    # AST leg: no bare assert verdicts anywhere in this file,
    # so -O cannot strip a check or a dispatch side effect.
    with open(os.path.realpath(__file__), "rb") as f:
        tree = ast.parse(f.read())
    check(not [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)],
          "no bare asserts in file")

    echo = server_msg(0x36, 0x02, b"")
    status = server_msg(0x03, 0x03, b"")
    check(echo.hex() == "50360206000000", "echo golden")
    check(status.hex() == "50030306000000", "status golden")
    # Golden frame bytes, independent of the builder: magic,
    # zeroed checksum, fid 7, ack 0, type 0x4A, total 1,
    # length 7, then the status message.
    check(server_frame(7, status).hex()
          == "4d0000000700004a0001000750030306000000",
          "server_frame golden header")

    # parse_frame bounds its payload by [10:12]: frame 2's
    # header must not leak into frame 1's payload, and every
    # header field is pinned, not just the payload. The
    # zeroed checksum bytes do not verify: checksum_ok False
    # is the pinned value for this builder form.
    batched = server_frame(7, status) + server_frame(8, echo)
    fr = parse_frame(batched)
    check(fr == {"checksum_ok": False, "frame_id": 7,
                 "ack": 0, "type": 0x4A, "payload": status,
                 "length_fallback": False,
                 "length_capped": False, "total_frames": 1,
                 "frame_length": 19, "oversize": False},
          "parse_frame full dict batched: " + repr(fr))

    # Nonzero ack and multi-total header fields parse back
    # exactly as stamped.
    fr = parse_frame(server_frame(7, status, ack=9, total=3))
    check(fr == {"checksum_ok": False, "frame_id": 7,
                 "ack": 9, "type": 0x4A, "payload": status,
                 "length_fallback": False,
                 "length_capped": False, "total_frames": 3,
                 "frame_length": 19, "oversize": False},
          "parse_frame ack/total: " + repr(fr))

    # Length field past the buffer end: fallback to the rest
    # of the buffer, flagged, never truncated-and-confident.
    bad = bytearray(server_frame(7, echo))
    bad[10:12] = struct.pack(">H", 0x7FFF)
    fr = parse_frame(bytes(bad))
    check(fr == {"checksum_ok": False, "frame_id": 7,
                 "ack": 0, "type": 0x4A, "payload": echo,
                 "length_fallback": True,
                 "length_capped": False, "total_frames": 1,
                 "frame_length": 19, "oversize": False},
          "parse_frame length fallback: " + repr(fr))

    # Zero-length payload at exactly header size parses
    # clean, no fallback.
    fr = parse_frame(server_frame(7, b""))
    check(fr == {"checksum_ok": False, "frame_id": 7,
                 "ack": 0, "type": 0x4A, "payload": b"",
                 "length_fallback": False,
                 "length_capped": False, "total_frames": 1,
                 "frame_length": 12, "oversize": False},
          "parse_frame zero length: " + repr(fr))

    # Near-cap 948-byte payload: frame_length 960, not
    # oversize, payload bounded exactly.
    big = server_msg(0x03, 0x03, b"\x00" * (948 - 7))
    fr = parse_frame(server_frame(7, big))
    check((len(fr["payload"]), fr["frame_length"],
           fr["oversize"], fr["length_fallback"])
          == (948, 960, False, False),
          "parse_frame 948 payload: "
          + repr((len(fr["payload"]), fr["frame_length"],
                  fr["oversize"], fr["length_fallback"])))

    # Truncated header and bad magic raise with exact
    # messages.
    expect_raises(
        ValueError, lambda: parse_frame(b"\x4d\x00\x00"),
        "parse_frame short buffer",
        "frame buffer too short: 3 B, header alone is 12")
    expect_raises(
        ValueError, lambda: parse_frame(b"\x00" * 12),
        "parse_frame bad magic",
        "frame magic must be 0x4D, got 0x00")

    # Batched datagram: echo in frame 2 is dispatched and
    # counted; both frame ids are ack-registered; data-only
    # buffer returns exactly False; nothing is sent back.
    # The short echo form carries no raw signature (that
    # needs the 0x0B length form), so raw stays 0.
    s = FakePlayer()
    check(s.first_stream_tick_at is None, "first tick unset")
    ret = s._dispatch_buffer(batched)
    check(ret is False, "data-only return False")
    expect_state(s, "batched status+echo", 1, 2,
                 {"0x4a": 2}, 0, 8, [7, 8])
    check(s.first_stream_tick_at is not None,
          "first tick stamped")
    first_at = s.first_stream_tick_at
    ret = s._dispatch_buffer(server_frame(9, echo))
    check(ret is False, "second echo return False")
    expect_state(s, "second echo", 2, 3, {"0x4a": 3}, 0, 9,
                 [7, 8, 9])
    check(s.first_stream_tick_at == first_at,
          "first tick unchanged by second echo")

    # Echo in frame 1, other traffic in frame 2: still
    # counted exactly once.
    s = FakePlayer()
    ret = s._dispatch_buffer(server_frame(7, echo)
                             + server_frame(8, status))
    check(ret is False, "echo+status return False")
    expect_state(s, "echo+status", 1, 2, {"0x4a": 2}, 0, 8,
                 [7, 8])

    # Two echoes batched: both counted.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, echo)
                       + server_frame(8, echo))
    expect_state(s, "two echoes", 2, 2, {"0x4a": 2}, 0, 8,
                 [7, 8])

    # Three-frame datagram: middle echo counted once, all
    # three ids registered.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, status)
                       + server_frame(8, echo)
                       + server_frame(9, status))
    expect_state(s, "three frames", 1, 3, {"0x4a": 3}, 0, 9,
                 [7, 8, 9])

    # Duplicate/retransmitted frame id: both payloads
    # dispatch (ticks 2), seen set holds the id once, ack
    # stays at that id.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, echo)
                       + server_frame(7, echo))
    expect_state(s, "duplicate id", 2, 2, {"0x4a": 2}, 0, 7,
                 [7])

    # Id wraparound: 0xFFFE then 1 clears the seen set and
    # restarts the ack at the wrapped id.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(0xFFFE, status)
                       + server_frame(1, echo))
    expect_state(s, "id wraparound", 1, 2, {"0x4a": 2}, 0, 1,
                 [1])

    # Schema-less message ahead of the echo in ONE payload:
    # the walk desyncs at the bad length; the tail scan
    # still counts the echo. Direct payload leg first (the
    # recorder path), then the framed leg, which also pins
    # the desync census: 1 desync, 18 remainder bytes
    # (11 schemaless + 7 echo), 1 fallback kind.
    schemaless = b"P\x09\x09" + b"\xff\xff\xff\xff" + b"\x00" * 4
    s = FakePlayer()
    s._handle_data_payload(schemaless + echo)
    expect_state(s, "schemaless+echo direct", 1, 0, {}, 0,
                 0xFFFF, [])
    s = FakePlayer()
    ret = s._dispatch_buffer(
        server_frame(7, schemaless + echo))
    check(ret is False, "schemaless framed return False")
    expect_state(s, "schemaless+echo framed", 1, 1,
                 {"0x4a": 1}, 0, 7, [7],
                 dc={"message_walk_desyncs": 1,
                     "message_remainder_bytes": 18,
                     "fallback_kinds": 1})

    # Walkable payload: no double count from the tail scan
    # (the walk covers the whole payload, tail is empty).
    s = FakePlayer()
    s._handle_data_payload(status + echo)
    expect_state(s, "walkable direct", 1, 0, {}, 0, 0xFFFF,
                 [])

    # (31, 03) and (01, 03) desync fallback legs: the
    # signature in the unwalked remainder latches its
    # evidence (3103 sighting / server_status_at) and mints
    # no tick.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(
        7, schemaless + server_msg(0x31, 0x03, b"")))
    expect_state(s, "tail 31,03", 0, 1, {"0x4a": 1}, 0, 7,
                 [7],
                 dc={"message_walk_desyncs": 1,
                     "message_remainder_bytes": 18,
                     "fallback_kinds": 1})
    check(s._3103_seen_at is not None, "3103 fallback latched")
    check(s.first_stream_tick_at is None,
          "31,03 mints no tick")
    s = FakePlayer()
    s._dispatch_buffer(server_frame(
        7, schemaless + server_msg(0x01, 0x03, b"")))
    expect_state(s, "tail 01,03", 0, 1, {"0x4a": 1}, 0, 7,
                 [7],
                 dc={"message_walk_desyncs": 1,
                     "message_remainder_bytes": 18,
                     "fallback_kinds": 1})
    check(s.server_status_at is not None,
          "01,03 fallback stamps server_status_at")

    # Signature bytes in the remainder whose length field
    # does not frame inside the payload mint nothing: the
    # framing guard, not a raw byte scan.
    bad_sig = b"P\x36\x02" + b"\xff\xff\xff\xff" + b"\x00" * 4
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, schemaless + bad_sig))
    expect_state(s, "tail sig bad length", 0, 1,
                 {"0x4a": 1}, 0, 7, [7],
                 dc={"message_walk_desyncs": 1,
                     "message_remainder_bytes": 22,
                     "fallback_kinds": 0})

    # Echo signature embedded in a walked message body: raw
    # census counts the bytes, walked ticks do not - body
    # content is not a header.
    real_echo = server_msg(0x36, 0x02, b"\x00" * 5)
    check(real_echo[:7] == b"P\x36\x02\x0b\x00\x00\x00",
          "real echo signature golden")
    s = FakePlayer()
    s._dispatch_buffer(server_frame(
        7, server_msg(0x03, 0x03, real_echo)))
    expect_state(s, "embedded signature", 0, 1,
                 {"0x4a": 1}, 1, 7, [7])

    # Echo split across two frames mints no tick: frame 1
    # payload is a 4-byte fragment (walk desyncs, 4
    # remainder bytes, no fallback), frame 2 payload does
    # not start with P and is censused unrouted.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, echo[:4])
                       + server_frame(8, echo[4:]))
    expect_state(s, "split echo", 0, 2, {"0x4a": 2}, 0, 8,
                 [7, 8],
                 dc={"unrouted_data_frames": {"0x4a": 1},
                     "message_walk_desyncs": 1,
                     "message_remainder_bytes": 4})

    # Framing surprise (length field past buffer end) never
    # does worse than the old single-frame dispatch: the
    # payload still reaches the recorders, censused as one
    # truncated frame.
    s = FakePlayer()
    ret = s._dispatch_buffer(bytes(bad))
    check(ret is False, "bad length return False")
    expect_state(s, "bad length framed", 1, 1, {"0x4a": 1},
                 0, 7, [7], dc={"truncated_frames": 1})

    # Second frame after a bad-length first frame, pinned
    # as-is: the truncated first frame swallows the rest of
    # the buffer as its payload, so frame 8 never registers
    # (ack stays 7, frames_in 1) - but its echo still ticks
    # via the desync tail scan (2 ticks total, 19 remainder
    # bytes: 7 echo + 12 header... walked_end stops at the
    # header bytes inside the payload).
    s = FakePlayer()
    s._dispatch_buffer(bytes(bad) + server_frame(8, echo))
    expect_state(s, "bad length then frame2", 2, 1,
                 {"0x4a": 1}, 0, 7, [7],
                 dc={"truncated_frames": 1,
                     "message_walk_desyncs": 1,
                     "message_remainder_bytes": 19,
                     "fallback_kinds": 1})

    # Length field shorter than the real payload: the walk
    # steps by the declared length, the trailing echo bytes
    # are not a frame header and land in dropped tail.
    short = bytearray(server_frame(7, status + echo))
    short[10:12] = struct.pack(">H", len(status))
    s = FakePlayer()
    s._dispatch_buffer(bytes(short))
    expect_state(s, "short length trailing", 0, 1,
                 {"0x4a": 1}, 0, 7, [7],
                 dc={"dropped_tail_bytes": 7})

    # Raw echo census (PR #63 residual): full signature
    # 50 36 02 0b000000 counted in every plaintext buffer
    # before dispatch, frame types censused beside it, and
    # status() surfaces exactly those values.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, real_echo)
                       + server_frame(8, status))
    expect_state(s, "real echo+status", 1, 2, {"0x4a": 2},
                 1, 8, [7, 8])
    st = s.status()
    check({k: st[k] for k in ("raw_echo_signatures",
                              "frame_type_census",
                              "stream_ticks", "frames_in")}
          == {"raw_echo_signatures": 1,
              "frame_type_census": {"0x4a": 2},
              "stream_ticks": 1, "frames_in": 2},
          "status census subset exact")

    # Echo signature inside a non-DATA frame (fragment
    # form): raw counts it, walked ticks do not - the
    # exact raw > ticks discriminator for the residual.
    s = FakePlayer()
    ret = s._dispatch_buffer(
        server_frame(7, real_echo, ftype=0x0F))
    check(ret is False, "fragment return False")
    expect_state(s, "real echo fragment", 0, 1,
                 {"0x0f": 1}, 1, 7, [7])

    # Unknown frame type: census only. Its fid must not
    # advance the ack and its payload must not reach the
    # recorders; the following known frame still dispatches.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, echo, ftype=0x4B)
                       + server_frame(8, status))
    expect_state(s, "unknown ftype", 0, 2,
                 {"0x4b": 1, "0x4a": 1}, 0, 8, [8],
                 dc={"unknown_frame_types": {"0x4b": 1}})

    # Zero-length DATA frame: censused zero-length and
    # unrouted, and the walk continues to the echo frame
    # behind it instead of discarding the datagram.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, b"")
                       + server_frame(8, echo))
    expect_state(s, "zero-length data then echo", 1, 2,
                 {"0x4a": 2}, 0, 8, [7, 8],
                 dc={"zero_length_frames": 1,
                     "unrouted_data_frames": {"0x4a": 1}})

    # Non-P data payload: censused unrouted, no tick, ack
    # still registered.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, b"XYZ"))
    expect_state(s, "unrouted data", 0, 1, {"0x4a": 1}, 0,
                 7, [7],
                 dc={"unrouted_data_frames": {"0x4a": 1}})

    # Trailing garbage after a clean frame: dropped tail
    # censused by exact byte count, echo still counted.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, echo) + b"\x01\x02\x03")
    expect_state(s, "dropped tail", 1, 1, {"0x4a": 1}, 0, 7,
                 [7], dc={"dropped_tail_bytes": 3})

    # Empty buffer and truncated header: nothing dispatched,
    # truncated bytes censused as dropped tail.
    s = FakePlayer()
    ret = s._dispatch_buffer(b"")
    check(ret is False, "empty buffer return False")
    expect_state(s, "empty buffer", 0, 0, {}, 0, 0xFFFF, [])
    s = FakePlayer()
    ret = s._dispatch_buffer(b"\x4d\x00\x00\x00")
    check(ret is False, "truncated header return False")
    expect_state(s, "truncated header", 0, 0, {}, 0, 0xFFFF,
                 [], dc={"dropped_tail_bytes": 4})

    # All-zero buffer, pinned as-is: seven zero bytes read
    # as a zeroed later-frame header, type 0x00 is unknown
    # (census only, fid 0 never ack-registered), and the
    # remaining 8 bytes drop as tail.
    s = FakePlayer()
    ret = s._dispatch_buffer(b"\x00" * 20)
    check(ret is False, "zero buffer return False")
    expect_state(s, "zero buffer", 0, 1, {"0x00": 1}, 0,
                 0xFFFF, [],
                 dc={"unknown_frame_types": {"0x00": 1},
                     "dropped_tail_bytes": 8})

    # Near-cap payload batched ahead of an echo frame: the
    # 948-byte frame does not swallow frame 2.
    s = FakePlayer()
    s._dispatch_buffer(server_frame(7, big)
                       + server_frame(8, echo))
    expect_state(s, "948 payload batched", 1, 2,
                 {"0x4a": 2}, 0, 8, [7, 8])

    # Real wire batching: only frame 1 carries the magic
    # + id fields; later headers are seven zero bytes +
    # type/total/length (lane2d capture). Golden literal
    # bytes for the zeroed frame 2, not sliced builder
    # output. Its fid reads 0, so the ack stays at frame
    # 1's id and the seen set holds only {7}, while census
    # counts both frames and the echo still dispatches.
    zeroed_echo = bytes.fromhex(
        "000000000000004a0001000750360206000000")
    s = FakePlayer()
    ret = s._dispatch_buffer(
        server_frame(7, status) + zeroed_echo)
    check(ret is False, "zeroed header return False")
    expect_state(s, "zeroed header frame2", 1, 2,
                 {"0x4a": 2}, 0, 7, [7])

    # Control frames, fresh session per ftype, dispatch
    # hoisted out of any check: 0x50 (control|0x40, the
    # reliable-window copy) and 0x10 both return exactly
    # True, census under their own type, mint no tick, and
    # fid 0 never advances the ack off 0xFFFF.
    for ftype, key in ((0x50, "0x50"), (0x10, "0x10")):
        s = FakePlayer()
        ret = s._dispatch_buffer(
            server_frame(0, b"", ftype=ftype))
        check(ret is True,
              "control " + key + " return True")
        expect_state(s, "control " + key, 0, 1, {key: 1}, 0,
                     0xFFFF, [])

    # Data plus control in one buffer: control_seen True,
    # echo counted, both ids registered.
    s = FakePlayer()
    ret = s._dispatch_buffer(
        server_frame(7, echo)
        + server_frame(8, b"", ftype=0x10))
    check(ret is True, "data+control return True")
    expect_state(s, "data+control", 1, 2,
                 {"0x4a": 1, "0x10": 1}, 0, 8, [7, 8])

    print("test_frame_iteration: ok (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
