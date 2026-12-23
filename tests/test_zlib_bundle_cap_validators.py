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
MAX_Z_BUNDLE_BYTES (0xFFFF, the u16 reframed-length
field; live bundles are single-digit KiB), when the
inflated length differs from the announcement, or when
output/trailing bytes remain unconsumed. Exact-size
bundles inflate exactly as before on both forms.

Audit #591 hardening: counted check() verdict that
survives -O; shipped cap pinned at 0xFFFF by value with
exact-cap and real cap+1 legs on both forms; full
emitted-frame byte pins (magic, checksum, fid/ack,
0x0A vs 0x4A reliable mapping, total=1, u16 length,
exact payload, no trailing bytes) and exact b"" refusal
output; full counter/desync census delta per leg,
including empty-bundle, failed-segment, expanded-buffer
and echo-signature counters and the _zseen/_zfailed/
_z_sig_by_fid records; persistent-stream continuity
after over-cap, bomb, short, empty, size+1 and
unconsumed refusals (feed/discard keeps sync), the
4 * MAX_Z_BUNDLE_BYTES discard bound, and the poisoned
posture after a zlib error (later segments refused by
count, standalone still expands); per-branch refusal
matrix (announcement 0, corrupt bytes, standalone
truncated-adler / require_eof, unconsumed_tail,
size+1 boundary, short inflate, trailing junk, both
forms where the form matters); materialization counting
spy pinning every decompress max_length (size + 1 on
inflate, 65536 chunks on discard, zero inflate calls on
a standalone over-cap refusal); batched standalone /
plain-frame neighbours, reliable-bit forms, and
fragmented (0x08/0x48 continuation) exact, cap+1 and
bomb segments; census-after-close pinned.

Residuals pinned, not endorsed: trailing junk inside a
persistent segment is refused but does NOT set the
desync flag - the junk bytes are fed to the inflater
by the discard path, so the next well-formed segment
then fails as a fresh z_error instead of being refused
by the desynced-segment count; a small segment batched
in one buffer with a follower cannot be witnessed here
because a length-0 fragment frame walks the 948-byte
fragment payload, so fragmented forms are fed one
datagram per _expand_compressed call as on the wire.

Run: python3 tests/test_zlib_bundle_cap_validators.py
(plain and -O must report the identical check count)
"""
import os
import struct
import sys
import types
import zlib

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import session as session_mod  # noqa: E402
from nwn_dm_mcp.protocol import frame_checksum  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    ECHO_SIGNATURE, MAX_Z_BUNDLE_BYTES, NWNSession)

CHECKS = 0

CENSUS_FIELDS = (
    "z_messages", "z_errors", "z_empty_bundles_refused",
    "z_stream_desynced", "z_desync_events",
    "z_desynced_segments_refused", "z_failed_segments",
    "z_expanded_buffers", "z_expanded_raw_signatures",
    "z_expanded_with_signature")

BUNDLE = ECHO_SIGNATURE + b"x" * 300


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def snap(sess):
    return {name: getattr(sess, name)
            for name in CENSUS_FIELDS}


def check_delta(sess, before, expected, label):
    after = snap(sess)
    for name in CENSUS_FIELDS:
        want = expected.get(name, 0)
        if isinstance(before[name], bool):
            check(after[name] is bool(want),
                  "%s %s: %r" % (label, name, after[name]))
        else:
            check(after[name] - before[name] == want,
                  "%s %s delta %r != %r" % (
                      label, name,
                      after[name] - before[name], want))


def make_frame(fid, ftype, total, payload, ack=0):
    hdr = bytearray(b"\x4d\x00\x00")
    hdr += struct.pack(">H", fid)
    hdr += struct.pack(">H", ack)
    hdr += bytes([ftype])
    hdr += struct.pack(">H", total)
    hdr += struct.pack(
        ">H", 0 if ftype & 0x3F in (0x0F, 0x08)
        else len(payload))
    frame = bytes(hdr) + payload
    csum = frame_checksum(frame)
    return frame[:1] + csum.to_bytes(2, "big") + frame[3:]


def segment_frame(fid, announced, seg, ftype=0x0F,
                  total=1, ack=0):
    return make_frame(
        fid, ftype, total,
        struct.pack("<I", announced) + seg, ack)


def standalone_frame(fid, announced, seg, ftype=0x0E,
                     ack=0):
    return make_frame(
        fid, ftype, 1,
        struct.pack("<I", announced) + seg, ack)


def expected_frame(fid, ack, reliable, bundle):
    hdr = bytearray(b"\x4d\x00\x00")
    hdr += struct.pack(">H", fid)
    hdr += struct.pack(">H", ack)
    hdr += bytes([0x4A if reliable else 0x0A])
    hdr += struct.pack(">H", 1)
    hdr += struct.pack(">H", len(bundle))
    frame = bytes(hdr) + bundle
    csum = frame_checksum(frame)
    return frame[:1] + csum.to_bytes(2, "big") + frame[3:]


def fresh_sess():
    return NWNSession("127.0.0.1", 51220)


class PersistentStream:
    """One compressor feeding a session's persistent
    inflater segment by segment, as the server does."""

    def __init__(self):
        self.comp = zlib.compressobj(
            9, zlib.DEFLATED, 15)

    def seg(self, bundle):
        return (self.comp.compress(bundle)
                + self.comp.flush(zlib.Z_SYNC_FLUSH))


def solo_seg(bundle):
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    return (comp.compress(bundle)
            + comp.flush(zlib.Z_FINISH))


SUCCESS = {"z_messages": 1, "z_expanded_buffers": 1,
           "z_expanded_raw_signatures": 1,
           "z_expanded_with_signature": 1}
REFUSED = {"z_errors": 1, "z_failed_segments": 1}


def check_success(sess, before, out, fid, ack, reliable,
                  bundle, label, sigs=1):
    check(out == expected_frame(fid, ack, reliable,
                                bundle),
          label + ": emitted frame bytes")
    check(len(out) == 12 + len(bundle),
          label + ": emitted length")
    expected = dict(SUCCESS)
    expected["z_expanded_raw_signatures"] = sigs
    expected["z_expanded_with_signature"] = 1 if sigs else 0
    check_delta(sess, before, expected, label)
    check(fid in sess._zseen, label + ": _zseen record")
    check(sess._z_sig_by_fid.get(fid) == sigs,
          label + ": _z_sig_by_fid record")


def check_refused(sess, before, out, fid, label,
                  extra=None):
    check(out == b"", label + ": refusal emits nothing")
    expected = dict(REFUSED)
    if extra:
        expected.update(extra)
    check_delta(sess, before, expected, label)
    check(fid in sess._zfailed,
          label + ": _zfailed record")
    check(fid not in sess._zseen,
          label + ": no _zseen record")


def test_shipped_cap():
    check(MAX_Z_BUNDLE_BYTES == 0xFFFF, "cap value hex")
    check(MAX_Z_BUNDLE_BYTES == 65535, "cap value dec")
    check(isinstance(MAX_Z_BUNDLE_BYTES, int),
          "cap type")
    check(4 * MAX_Z_BUNDLE_BYTES == 262140,
          "discard bound value")
    check(len(ECHO_SIGNATURE) == 7, "echo signature len")
    check(BUNDLE.count(ECHO_SIGNATURE) == 1,
          "bundle carries one signature")


def test_exact_size_both_forms():
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, len(BUNDLE), stream.seg(BUNDLE), ack=7))
        check_success(sess, before, out, 10, 7, False,
                      BUNDLE, "exact segment")
        after = snap(sess)
    finally:
        sess.close()
    check(snap(sess) == after,
          "census survives close unchanged")
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            11, len(BUNDLE), solo_seg(BUNDLE), ack=8))
        check_success(sess, before, out, 11, 8, False,
                      BUNDLE, "exact standalone")
    finally:
        sess.close()
    # Reliable-bit forms map to 0x4A, fid/ack preserved.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            12, len(BUNDLE), stream.seg(BUNDLE),
            ftype=0x4F, ack=9))
        check_success(sess, before, out, 12, 9, True,
                      BUNDLE, "reliable segment")
        check(out[7] == 0x4A, "reliable segment type")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            13, len(BUNDLE), solo_seg(BUNDLE),
            ftype=0x4E, ack=9))
        check_success(sess, before, out, 13, 9, True,
                      BUNDLE, "reliable standalone")
        check(out[7] == 0x4A, "reliable standalone type")
    finally:
        sess.close()


def test_exact_cap_and_one_byte():
    big = b"\x00" * 65535
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 65535, stream.seg(big)))
        check_success(sess, before, out, 10, 0, False,
                      big, "exact-cap segment", sigs=0)
        check(out[10:12] == b"\xff\xff",
              "exact-cap u16 length field")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 65535, solo_seg(big)))
        check_success(sess, before, out, 10, 0, False,
                      big, "exact-cap standalone", sigs=0)
        check(out[10:12] == b"\xff\xff",
              "exact-cap standalone length field")
    finally:
        sess.close()
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 1, stream.seg(b"Q")))
        check_success(sess, before, out, 10, 0, False,
                      b"Q", "one-byte segment", sigs=0)
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 1, solo_seg(b"Q")))
        check_success(sess, before, out, 10, 0, False,
                      b"Q", "one-byte standalone", sigs=0)
    finally:
        sess.close()


def test_over_cap_refused_and_continuity():
    # Real cap+1 output behind a cap+1 announcement.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 65536, stream.seg(b"\x00" * 65536)))
        check_refused(sess, before, out, 10,
                      "cap+1 segment")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 11, 0, False,
                      BUNDLE, "segment after cap+1")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 65536, solo_seg(b"\x00" * 65536)))
        check_refused(sess, before, out, 10,
                      "cap+1 standalone")
    finally:
        sess.close()
    # Maximal announcement, tiny deflate bytes, both.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 0xFFFFFFFF, stream.seg(BUNDLE)))
        check_refused(sess, before, out, 10,
                      "0xFFFFFFFF segment")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 11, 0, False,
                      BUNDLE, "segment after 0xFFFFFFFF")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 0xFFFFFFFF, solo_seg(BUNDLE)))
        check_refused(sess, before, out, 10,
                      "0xFFFFFFFF standalone")
    finally:
        sess.close()


def test_past_announcement_refused():
    # 256 KiB bomb behind a 64-byte announcement; the
    # discard path keeps the persistent stream in sync.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        seg = stream.seg(b"\x00" * (65535 * 4 + 4))
        check(len(seg) < 948, "bomb segment fits frame")
        before = snap(sess)
        out = sess._expand_compressed(
            segment_frame(10, 64, seg))
        check_refused(sess, before, out, 10, "bomb segment")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 11, 0, False,
                      BUNDLE, "segment after bomb")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 64, solo_seg(b"\x00" * (65535 * 4 + 4))))
        check_refused(sess, before, out, 10,
                      "bomb standalone")
    finally:
        sess.close()
    # Larger-ratio standalone bomb: 1 MiB of zeros.
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 64, solo_seg(b"\x00" * (1024 * 1024))))
        check_refused(sess, before, out, 10,
                      "1 MiB bomb standalone")
    finally:
        sess.close()
    # size+1 boundary exactly, both forms.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 64, stream.seg(b"y" * 65)))
        check_refused(sess, before, out, 10,
                      "size+1 segment")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 11, 0, False,
                      BUNDLE, "segment after size+1")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 64, solo_seg(b"y" * 65)))
        check_refused(sess, before, out, 10,
                      "size+1 standalone")
    finally:
        sess.close()
    # unconsumed_tail: output cap hit with input left.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 10, stream.seg(BUNDLE)))
        check_refused(sess, before, out, 10,
                      "unconsumed segment")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 11, 0, False,
                      BUNDLE, "segment after unconsumed")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 10, solo_seg(BUNDLE)))
        check_refused(sess, before, out, 10,
                      "unconsumed standalone")
    finally:
        sess.close()


def test_short_and_empty_refused():
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, len(BUNDLE) + 50, stream.seg(BUNDLE)))
        check_refused(sess, before, out, 10, "short segment")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 11, 0, False,
                      BUNDLE, "segment after short")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, len(BUNDLE) + 50, solo_seg(BUNDLE)))
        check_refused(sess, before, out, 10,
                      "short standalone")
    finally:
        sess.close()
    # Announcement 0: empty-bundle refusal, both forms.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 0, stream.seg(b"")))
        check_refused(
            sess, before, out, 10, "empty segment",
            extra={"z_empty_bundles_refused": 1})
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 11, 0, False,
                      BUNDLE, "segment after empty")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, 0, solo_seg(b"")))
        check_refused(
            sess, before, out, 10, "empty standalone",
            extra={"z_empty_bundles_refused": 1})
    finally:
        sess.close()
    # _emit_bundle itself refuses an empty bundle.
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = bytearray(b"keep")
        sess._emit_bundle(out, b"\x00" * 12, b"", fid=10)
        check(bytes(out) == b"keep",
              "empty emit leaves output untouched")
        check_delta(sess, before,
                    {"z_empty_bundles_refused": 1},
                    "empty emit census")
    finally:
        sess.close()


def test_corrupt_and_desync_posture():
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, len(BUNDLE), b"\xff" * 20))
        check_refused(
            sess, before, out, 10, "corrupt segment",
            extra={"z_stream_desynced": 1,
                   "z_desync_events": 1})
        # Poisoned stream: later segments refused by
        # count, no fresh z_error.
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check(out == b"", "desynced segment emits nothing")
        check_delta(
            sess, before,
            {"z_stream_desynced": 1,
             "z_desynced_segments_refused": 1,
             "z_failed_segments": 1},
            "desynced segment census")
        check(11 in sess._zfailed,
              "desynced segment _zfailed record")
        # Standalone still expands on a desynced session.
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            12, len(BUNDLE), solo_seg(BUNDLE)))
        check(out == expected_frame(12, 0, False, BUNDLE),
              "standalone after desync frame")
        expected = dict(SUCCESS)
        expected["z_stream_desynced"] = 1
        check_delta(sess, before, expected,
                    "standalone after desync census")
    finally:
        sess.close()
    # Standalone corrupt: fresh stream each time, the
    # next standalone recovers, no desync flag.
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            10, len(BUNDLE), b"\xff" * 20))
        check_refused(sess, before, out, 10,
                      "corrupt standalone")
        before = snap(sess)
        out = sess._expand_compressed(standalone_frame(
            11, len(BUNDLE), solo_seg(BUNDLE)))
        check_success(sess, before, out, 11, 0, False,
                      BUNDLE, "standalone after corrupt")
    finally:
        sess.close()


def test_standalone_eof_and_trailing():
    full = solo_seg(BUNDLE)
    for label, data in (
            ("truncated adler", full[:-4]),
            ("truncated stream", full[:-6]),
            ("trailing junk", full + b"junk")):
        sess = fresh_sess()
        try:
            before = snap(sess)
            out = sess._expand_compressed(
                standalone_frame(10, len(BUNDLE), data))
            check_refused(sess, before, out, 10,
                          "standalone " + label)
        finally:
            sess.close()
    # Residual: segment trailing junk is refused with
    # no desync flag, yet poisons the inflater - the
    # next good segment fails as a fresh z_error.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, len(BUNDLE), stream.seg(BUNDLE) + b"junk"))
        check_refused(sess, before, out, 10,
                      "segment trailing junk")
        check(sess.z_stream_desynced is False,
              "trailing junk sets no desync flag")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check_refused(sess, before, out, 11,
                      "segment after trailing junk")
        check(sess.z_desynced_segments_refused == 0,
              "poisoned segment not refused by count")
    finally:
        sess.close()


def test_discard_bound_desyncs():
    # Over-cap segment whose discarded output passes
    # 4 * MAX_Z_BUNDLE_BYTES: stream marked desynced.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 300000, stream.seg(b"\x00" * 300000)))
        check_refused(
            sess, before, out, 10, "discard-bound segment",
            extra={"z_stream_desynced": 1,
                   "z_desync_events": 1})
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            11, len(BUNDLE), stream.seg(BUNDLE)))
        check(out == b"",
              "segment after discard bound emits nothing")
        check_delta(
            sess, before,
            {"z_stream_desynced": 1,
             "z_desynced_segments_refused": 1,
             "z_failed_segments": 1},
            "segment after discard bound census")
    finally:
        sess.close()


class CountingInflater:
    """Decompressobj proxy recording every max_length
    and output size - the materialization witness."""

    def __init__(self, real):
        self.real = real
        self.calls = []

    def decompress(self, data, max_length=0):
        out = self.real.decompress(data, max_length)
        self.calls.append((max_length, len(out)))
        return out

    @property
    def unconsumed_tail(self):
        return self.real.unconsumed_tail

    @property
    def unused_data(self):
        return self.real.unused_data

    @property
    def eof(self):
        return self.real.eof


def test_materialization_counting():
    # Segment bomb: inflate capped at announcement + 1,
    # discard in 65536 chunks, nothing materializes
    # past those bounds.
    stream = PersistentStream()
    sess = fresh_sess()
    try:
        spy = CountingInflater(sess._zobj)
        sess._zobj = spy
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 64, stream.seg(b"\x00" * (65535 * 4 + 4))))
        check_refused(sess, before, out, 10,
                      "counted bomb segment")
        check(spy.calls[0] == (65, 65),
              "inflate capped at size+1: %r" % (spy.calls,))
        check(all(limit == 65536
                  for limit, _ in spy.calls[1:]),
              "discard chunk bound: %r" % (spy.calls,))
        check(all(size <= limit
                  for limit, size in spy.calls),
              "no output past its bound")
        check(sum(size for _, size in spy.calls)
              == 65535 * 4 + 4,
              "discard consumed the whole bomb")
    finally:
        sess.close()
    # Standalone bomb through a counting factory.
    created = []

    def factory(*args, **kwargs):
        spy = CountingInflater(
            zlib.decompressobj(*args, **kwargs))
        created.append(spy)
        return spy

    fake = types.SimpleNamespace(
        decompressobj=factory, crc32=zlib.crc32,
        error=zlib.error)
    real_zlib = session_mod.zlib
    sess = fresh_sess()
    try:
        session_mod.zlib = fake
        try:
            before = snap(sess)
            out = sess._expand_compressed(
                standalone_frame(
                    10, 64,
                    solo_seg(b"\x00" * (1024 * 1024))))
        finally:
            session_mod.zlib = real_zlib
        check(session_mod.zlib is real_zlib,
              "session zlib restored")
        check_refused(sess, before, out, 10,
                      "counted bomb standalone")
        check(len(created) == 1, "one standalone inflater")
        check(created[0].calls == [(65, 65)],
              "standalone inflate capped at size+1: %r"
              % (created[0].calls,))
    finally:
        sess.close()
    # Standalone over-cap: refused pre-inflate, the
    # inflater is created but never fed.
    created = []
    sess = fresh_sess()
    try:
        session_mod.zlib = fake
        try:
            before = snap(sess)
            out = sess._expand_compressed(
                standalone_frame(
                    10, 65536,
                    solo_seg(b"\x00" * 65536)))
        finally:
            session_mod.zlib = real_zlib
        check_refused(sess, before, out, 10,
                      "counted cap+1 standalone")
        check(len(created) == 1, "one inflater created")
        check(created[0].calls == [],
              "over-cap standalone never inflates")
    finally:
        sess.close()


def test_batched_and_fragmented():
    plain = make_frame(20, 0x0A, 1, b"hello-plain")
    # Refused standalone batched with a plain frame and
    # a good standalone: neighbours survive verbatim /
    # expanded, in order, nothing extra.
    sess = fresh_sess()
    try:
        before = snap(sess)
        buf = (standalone_frame(10, 0xFFFFFFFF,
                                solo_seg(BUNDLE))
               + plain
               + standalone_frame(11, len(BUNDLE),
                                  solo_seg(BUNDLE)))
        out = sess._expand_compressed(buf)
        check(out == plain + expected_frame(
            11, 0, False, BUNDLE),
            "batched refused+plain+good bytes")
        expected = dict(SUCCESS)
        expected.update(REFUSED)
        check_delta(sess, before, expected,
                    "batched refused+plain+good census")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(
            plain + standalone_frame(10, 0, solo_seg(b"")))
        check(out == plain, "batched plain+refused bytes")
        check_delta(
            sess, before,
            {"z_errors": 1, "z_failed_segments": 1,
             "z_empty_bundles_refused": 1},
            "batched plain+refused census")
    finally:
        sess.close()
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(
            standalone_frame(10, len(BUNDLE),
                             solo_seg(BUNDLE))
            + standalone_frame(11, len(BUNDLE),
                               solo_seg(BUNDLE)))
        check(out == expected_frame(10, 0, False, BUNDLE)
              + expected_frame(11, 0, False, BUNDLE),
              "batched good+good bytes")
        check_delta(
            sess, before,
            {"z_messages": 2, "z_expanded_buffers": 2,
             "z_expanded_raw_signatures": 2,
             "z_expanded_with_signature": 2},
            "batched good+good census")
    finally:
        sess.close()
    # Fragmented segment: start held open (nothing
    # emitted, no census movement), continuation
    # completes it. Reliable 0x4F/0x48 form too.
    for start_type, cont_type, reliable in (
            (0x0F, 0x08, False), (0x4F, 0x48, True)):
        stream = PersistentStream()
        seg = stream.seg(BUNDLE)
        cut = len(seg) // 2
        sess = fresh_sess()
        try:
            before = snap(sess)
            out = sess._expand_compressed(segment_frame(
                10, len(BUNDLE), seg[:cut],
                ftype=start_type, total=2))
            check(out == b"", "fragment start held open")
            check_delta(sess, before, {},
                        "fragment start census")
            out = sess._expand_compressed(make_frame(
                11, cont_type, 1, seg[cut:]))
            check_success(
                sess, before, out, 10, 0, reliable,
                BUNDLE,
                "fragmented segment 0x%02x" % start_type)
        finally:
            sess.close()
    # Plain frame interleaved between fragments passes
    # verbatim and does not disturb reassembly.
    stream = PersistentStream()
    seg = stream.seg(BUNDLE)
    cut = len(seg) // 2
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, len(BUNDLE), seg[:cut], total=2))
        check(out == b"", "interleave start held open")
        out = sess._expand_compressed(plain)
        check(out == plain, "interleaved plain verbatim")
        out = sess._expand_compressed(
            make_frame(11, 0x08, 1, seg[cut:]))
        check_success(sess, before, out, 10, 0, False,
                      BUNDLE, "interleaved fragmented")
    finally:
        sess.close()
    # Fragmented cap+1 and fragmented bomb reach the
    # same cap through _emit_segment assembly.
    stream = PersistentStream()
    seg = stream.seg(b"\x00" * 65536)
    cut = len(seg) // 2
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 65536, seg[:cut], total=2))
        check(out == b"", "fragmented cap+1 start held")
        out = sess._expand_compressed(
            make_frame(11, 0x08, 1, seg[cut:]))
        check_refused(sess, before, out, 10,
                      "fragmented cap+1 segment")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            12, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 12, 0, False,
                      BUNDLE, "segment after fragmented cap+1")
    finally:
        sess.close()
    stream = PersistentStream()
    seg = stream.seg(b"\x00" * (65535 * 4 + 4))
    cut = len(seg) // 2
    sess = fresh_sess()
    try:
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            10, 64, seg[:cut], total=2))
        check(out == b"", "fragmented bomb start held")
        out = sess._expand_compressed(
            make_frame(11, 0x08, 1, seg[cut:]))
        check_refused(sess, before, out, 10,
                      "fragmented bomb segment")
        before = snap(sess)
        out = sess._expand_compressed(segment_frame(
            12, len(BUNDLE), stream.seg(BUNDLE)))
        check_success(sess, before, out, 12, 0, False,
                      BUNDLE, "segment after fragmented bomb")
    finally:
        sess.close()


def main():
    test_shipped_cap()
    test_exact_size_both_forms()
    test_exact_cap_and_one_byte()
    test_over_cap_refused_and_continuity()
    test_past_announcement_refused()
    test_short_and_empty_refused()
    test_corrupt_and_desync_posture()
    test_standalone_eof_and_trailing()
    test_discard_bound_desyncs()
    test_materialization_counting()
    test_batched_and_fragmented()
    print("test_zlib_bundle_cap_validators: PASS "
          "(%d checks)" % CHECKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
