#!/usr/bin/env python3
"""Net-layer fragmentation test: protocol.build_frame_multi's
header form and DMSession._send_data's behaviour above the
948-byte frame payload cap.

The frame form is the one traced from the real client
(INWORLD.md Door 1): header [8:10] = u16 BE total frame
count for the message, [10:12] = u16 BE payload length of
this frame, payload capped at 948 bytes (960-byte frame
cap minus the 12-byte header). Until 2026-12-04 _send_data
emitted any payload as ONE frame, so the (02, 0x13)
character upload - the only message this client sends
over the cap - went out as a single oversized frame and
died in the server's net layer before dispatch
(CHARGEN_RESEARCH.md SS5 L3). These tests pin: small
payloads keep the established single-frame build_frame
form byte-for-byte; large payloads fragment with correct
headers, sequential frame ids, valid checksums, and
chunks that reassemble to the original payload.

Run: python3 tests/test_fragmentation.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (build_frame,  # noqa: E402
                                 build_frame_multi,
                                 frame_checksum)
from nwn_dm_mcp.session import DMSession  # noqa: E402


class FakeTransport:
    def __init__(self):
        self.sent = []

    def send_plaintext(self, data):
        self.sent.append(data)


def check_header(frame, total, chunk_len):
    assert frame[0] == 0x4D, frame[:12].hex()
    assert frame_checksum(frame) == int.from_bytes(
        frame[1:3], "big"), "frame checksum must verify"
    assert frame[7] == 0x4A, frame[:12].hex()
    (count,) = struct.unpack_from(">H", frame, 8)
    (plen,) = struct.unpack_from(">H", frame, 10)
    assert count == total, (count, total)
    assert plen == chunk_len, (plen, chunk_len)
    assert len(frame) == 12 + chunk_len


def main():
    # ---- build_frame_multi header form
    f = build_frame_multi(7, 0xFFFF, 0x4A, b"abc" * 100, 5)
    check_header(f, 5, 300)
    assert f[3:5] == struct.pack(">H", 7)
    assert f[12:] == b"abc" * 100

    # ---- Session: a small payload keeps the single-frame
    # build_frame form exactly
    s = DMSession()
    s.FRAGMENT_FRAME_PAUSE_S = 0
    s.FRAGMENT_BATCH_PAUSE_S = 0
    s._sess = FakeTransport()
    s._next_id = 41
    s._last_ack = 0xFFFF
    small = b"p\x09\x01" + b"\x00" * 40
    s._send_data(0x4A, small)
    assert len(s._sess.sent) == 1
    assert s._sess.sent[0] == build_frame(41, 0xFFFF, 0x4A,
                                          small)
    assert s._next_id == 42 and s.frames_out == 1

    # ---- Session: a payload at exactly the cap still
    # rides one frame; one byte over fragments
    s2 = DMSession()
    s2.FRAGMENT_FRAME_PAUSE_S = 0
    s2.FRAGMENT_BATCH_PAUSE_S = 0
    s2._sess = FakeTransport()
    s2._next_id = 0
    s2._last_ack = 0xFFFF
    s2._send_data(0x4A, bytes(948))
    assert len(s2._sess.sent) == 1
    s2._send_data(0x4A, bytes(949))
    assert len(s2._sess.sent) == 3

    # ---- Session: an upload-sized payload fragments into
    # ceil(n/948) frames, ids sequential, chunks reassemble
    s3 = DMSession()
    s3.FRAGMENT_FRAME_PAUSE_S = 0
    s3.FRAGMENT_BATCH_PAUSE_S = 0
    s3._sess = FakeTransport()
    s3._next_id = 100
    s3._last_ack = 0xFFFF
    payload = bytes((i * 7) & 0xFF for i in range(29267))
    s3._send_data(0x4A, payload)
    frames = s3._sess.sent
    expect_total = (len(payload) + 947) // 948
    assert len(frames) == expect_total, (len(frames),
                                         expect_total)
    joined = b""
    for i, fr in enumerate(frames):
        chunk_len = min(948, len(payload) - i * 948)
        check_header(fr, expect_total, chunk_len)
        (fid,) = struct.unpack_from(">H", fr, 3)
        assert fid == (100 + i) & 0xFFFF, (fid, i)
        assert len(fr) <= 960
        joined += fr[12:]
    assert joined == payload
    assert s3._next_id == (100 + expect_total) & 0xFFFF
    assert s3.frames_out == expect_total

    print("test_fragmentation: PASS")


if __name__ == "__main__":
    main()
