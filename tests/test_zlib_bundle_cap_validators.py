#!/usr/bin/env python3
"""Compressed-bundle inflate cap (#107): both inflate sites
in NWNSession._expand_compressed - the persistent-stream
0x0F segment and the standalone 0x0E frame - called
zlib decompress() with no output bound, trusting the
peer-announced u32 size only as a post-hoc census check.
A small deflate segment of zeros expands ~1000x, so a
crafted or corrupted segment materialized unbounded in
memory; and a bundle that inflated past its announcement
was still emitted, with _emit_bundle masking its length
into the u16 frame field and corrupting the reframed
walk. The real client inflates with avail_out = the
announced size (INTERACT.md), so past-announcement output
is corruption by definition.

_inflate_announced now refuses, counting z_errors and
emitting nothing, when the announcement exceeds
MAX_Z_BUNDLE_BYTES (1 MiB, the transport cap used in
server.py; live bundles are single-digit KiB), when the
inflated length differs from the announcement, or when
output/trailing bytes remain unconsumed. Exact-size
bundles inflate exactly as before on both forms.

Run: python3 tests/test_zlib_bundle_cap_validators.py
"""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import frame_checksum  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    MAX_Z_BUNDLE_BYTES, NWNSession)


def make_frame(fid, ftype, total, payload):
    hdr = bytearray(b"\x4d\x00\x00")
    hdr += struct.pack(">H", fid)
    hdr += struct.pack(">H", 0)
    hdr += bytes([ftype])
    hdr += struct.pack(">H", total)
    hdr += struct.pack(">H", 0 if ftype in (0x0F, 0x08)
                       else len(payload))
    frame = bytes(hdr) + payload
    csum = frame_checksum(frame)
    return frame[:1] + csum.to_bytes(2, "big") + frame[3:]


def segment_frame(fid, announced, seg):
    return make_frame(fid, 0x0F, 1,
                      struct.pack("<I", announced) + seg)


def standalone_frame(fid, announced, seg):
    return make_frame(fid, 0x0E, 1,
                      struct.pack("<I", announced) + seg)


def fresh_sess():
    return NWNSession("127.0.0.1", 51220)


def test_exact_size_still_inflates():
    bundle = b"P" + bytes([5, 1]) + b"x" * 300
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = comp.compress(bundle) + comp.flush(zlib.Z_SYNC_FLUSH)
    sess = fresh_sess()
    try:
        out = sess._expand_compressed(
            segment_frame(10, len(bundle), seg))
    finally:
        sess.close()
    assert sess.z_messages == 1 and sess.z_errors == 0
    assert bundle in out
    solo = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = solo.compress(bundle) + solo.flush(zlib.Z_FINISH)
    sess = fresh_sess()
    try:
        out = sess._expand_compressed(
            standalone_frame(10, len(bundle), seg))
    finally:
        sess.close()
    assert sess.z_messages == 1 and sess.z_errors == 0
    assert bundle in out
    print("exact-size bundles inflate: PASS")


def test_announced_over_cap_refused_pre_inflate():
    # Announcement alone past the cap: refused on both
    # forms even though the deflate bytes are tiny.
    bundle = b"P" + bytes([5, 1]) + b"x" * 300
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = comp.compress(bundle) + comp.flush(zlib.Z_SYNC_FLUSH)
    sess = fresh_sess()
    try:
        out = sess._expand_compressed(segment_frame(
            10, MAX_Z_BUNDLE_BYTES + 1, seg))
    finally:
        sess.close()
    assert sess.z_messages == 0 and sess.z_errors == 1
    assert bundle not in out
    solo = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = solo.compress(bundle) + solo.flush(zlib.Z_FINISH)
    sess = fresh_sess()
    try:
        out = sess._expand_compressed(standalone_frame(
            10, 0xFFFFFFFF, seg))
    finally:
        sess.close()
    assert sess.z_messages == 0 and sess.z_errors == 1
    assert bundle not in out
    print("over-cap announcement refused: PASS")


def test_expansion_past_announcement_refused():
    # The bomb shape: a few hundred deflate bytes that
    # expand far past a small announcement. Output must
    # be capped at announcement + 1 and nothing emitted.
    big = b"\x00" * (MAX_Z_BUNDLE_BYTES * 4)
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = comp.compress(big) + comp.flush(zlib.Z_SYNC_FLUSH)
    assert len(seg) < 8192, len(seg)
    sess = fresh_sess()
    try:
        out = sess._expand_compressed(
            segment_frame(10, 64, seg))
    finally:
        sess.close()
    assert sess.z_messages == 0 and sess.z_errors == 1
    assert len(out) < 8192, len(out)
    solo = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = solo.compress(big) + solo.flush(zlib.Z_FINISH)
    sess = fresh_sess()
    try:
        out = sess._expand_compressed(
            standalone_frame(10, 64, seg))
    finally:
        sess.close()
    assert sess.z_messages == 0 and sess.z_errors == 1
    assert len(out) < 8192, len(out)
    print("past-announcement expansion refused: PASS")


def test_short_inflate_refused():
    # Announcement larger than the actual bundle (within
    # cap): previously counted yet still emitted.
    bundle = b"P" + bytes([5, 1]) + b"x" * 300
    solo = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = solo.compress(bundle) + solo.flush(zlib.Z_FINISH)
    sess = fresh_sess()
    try:
        out = sess._expand_compressed(
            standalone_frame(10, len(bundle) + 50, seg))
    finally:
        sess.close()
    assert sess.z_messages == 0 and sess.z_errors == 1
    assert bundle not in out
    print("short inflate refused: PASS")


def test_standalone_trailing_junk_refused():
    bundle = b"P" + bytes([5, 1]) + b"x" * 300
    solo = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = solo.compress(bundle) + solo.flush(zlib.Z_FINISH)
    sess = fresh_sess()
    try:
        out = sess._expand_compressed(standalone_frame(
            10, len(bundle), seg + b"junk"))
    finally:
        sess.close()
    assert sess.z_messages == 0 and sess.z_errors == 1
    assert bundle not in out
    print("standalone trailing junk refused: PASS")


def main():
    test_exact_size_still_inflates()
    test_announced_over_cap_refused_pre_inflate()
    test_expansion_past_announcement_refused()
    test_short_inflate_refused()
    test_standalone_trailing_junk_refused()
    print("test_zlib_bundle_cap_validators: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
