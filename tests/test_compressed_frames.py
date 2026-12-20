#!/usr/bin/env python3
"""Net-layer compression test: NWNSession._expand_compressed
against the server's compressed server->client traffic
(INTERACT.md pass 9, 2026-12-07).

The server compresses large messages with one persistent
zlib stream per connection (CNetLayerWindow's inflate
pair): a compressed message arrives as a type 0x0F frame
([u32 LE uncompressed size] + deflate bytes) plus type
0x08 continuation fragments when it spans frames. Before
the fix the seat's hold loop handled only 0x0A/0x4A
frames, so every compressed message died silently in the
seat's receive path - among them every ExamineGui reply
(major 0x1B), which passes 1-8 had chased through the
server sender, the send wrapper and the net layer before
the packet captures pinned the drop in our own client.

Golden half: fixtures/examine_lane2d_buffers.hex is a
full captured connection (playbot2 on the spike,
2026-12-07): every recv_plaintext buffer from login
through three self examines. Replaying it through the
expander must inflate all 21 compressed messages (18 on
the persistent stream, 3 standalone 0x0E frames) with
zero errors, surface the 8404-byte (3, 0x01) entry
message, and surface all three (0x1B, 0x03) ExamineGui
replies (356 bytes each).

Synthetic half: a compressor built to the same algorithm
(persistent stream, Z_SYNC_FLUSH per message, 948-byte
fragments) round-trips a fragmented message and a
repeated message (which compresses to a few bytes
against the stream dictionary), and a plain data frame
batched ahead of a compressed frame survives verbatim.

Run: python3 tests/test_compressed_frames.py
"""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import frame_checksum  # noqa: E402
from nwn_dm_mcp.session import NWNSession, iter_message_kinds  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "fixtures", "examine_lane2d_buffers.hex")


def walk_frames(buf):
    """Yield (type, payload) per frame in a buffer, using
    the expander's walk rules: a frame header is either
    the 0x4D magic form or, for frames batched behind
    another in one datagram, seven zero bytes; fragment
    frames (length 0) cap at the 948-byte payload."""
    pos, n = 0, len(buf)
    while pos + 12 <= n and (buf[pos] == 0x4D
                             or buf[pos:pos + 7] == b"\x00" * 7):
        ftype = buf[pos + 7]
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        if (ftype & 0x3F) in (0x0F, 0x08) and lenf == 0:
            plen = min(948, n - (pos + 12))
        else:
            plen = lenf
        if plen < 0 or pos + 12 + plen > n:
            return
        yield ftype, buf[pos + 12:pos + 12 + plen]
        pos += 12 + plen


def messages_in(buffers):
    """All (major, minor, span) across expanded buffers."""
    found = []
    for buf in buffers:
        if not buf or (buf[0] != 0x4D
                       and buf[:7] != b"\x00" * 7):
            continue
        for ftype, payload in walk_frames(buf):
            if ftype in (0x0A, 0x4A) and payload[:1] == b"P":
                pos = 0
                kinds = list(iter_message_kinds(payload))
                # iter_message_kinds yields kinds only; walk
                # again for spans.
                spans = []
                while pos + 7 <= len(payload):
                    mlen = int.from_bytes(
                        payload[pos + 3:pos + 7], "little")
                    if mlen < 6 or pos + 1 + mlen > len(payload):
                        break
                    spans.append(1 + mlen)
                    pos += 1 + mlen
                for (d, maj, minor), span in zip(kinds, spans):
                    found.append((maj, minor, span))
    return found


def test_golden():
    with open(FIXTURE) as f:
        buffers = [bytes.fromhex(ln.strip()) for ln in f
                   if ln.strip() and not ln.startswith("#")]
    assert len(buffers) == 126, len(buffers)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = [sess._expand_compressed(b) for b in buffers]
    finally:
        sess.close()
    assert sess.z_errors == 0, sess.z_errors
    assert sess.z_messages == 21, sess.z_messages
    found = messages_in(out)
    assert (0x03, 0x01, 8404) in found, "entry (3,1) missing"
    replies = [m for m in found if m[0] == 0x1B and m[1] == 0x03]
    assert len(replies) == 3, replies
    # Each reply's counted span is 355 (bundle 356 with one
    # trailing byte past the length field).
    assert all(m[2] == 355 for m in replies), replies
    # Buffers with no compressed frames pass through
    # byte-identical (login 'B' replies, control frames).
    plain = [b for b in buffers if b[:1] != b"M" or b[7] == 0x10]
    sess2 = NWNSession("127.0.0.1", 51220)
    try:
        for b in plain:
            assert sess2._expand_compressed(b) == b
    finally:
        sess2.close()
    print("test_compressed_frames golden: PASS "
          "(21 messages inflated, 3 examine replies)")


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


def server_frames(comp, fid, bundle):
    """Compress one bundle the server's way and packetize
    it: [u32 size] + deflate bytes, 948-byte fragments,
    0x0F first (with the frame count), 0x08 after."""
    seg = comp.compress(bundle) + comp.flush(zlib.Z_SYNC_FLUSH)
    data = struct.pack("<I", len(bundle)) + seg
    chunks = [data[i:i + 948] for i in range(0, len(data), 948)]
    frames = []
    for i, chunk in enumerate(chunks):
        frames.append(make_frame(
            fid + i, 0x0F if i == 0 else 0x08,
            len(chunks) if i == 0 else 0, chunk))
    return frames


def test_synthetic():
    import random
    rng = random.Random(20261207)
    body = (b"The Heroes Stone - Rougaroux. " * 40
            + bytes(rng.randrange(256) for _ in range(3000)))
    bundle = (b"P" + bytes([5, 1])
              + struct.pack("<I", 6 + len(body)) + body)
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames1 = server_frames(comp, 10, bundle)
    assert len(frames1) > 1, "bundle must fragment"
    frames2 = server_frames(comp, 20, bundle)
    assert len(frames2) == 1 and len(frames2[0]) < 100, \
        "repeat bundle must compress to one small frame"
    sess = NWNSession("127.0.0.1", 51220)
    try:
        got = []
        for fr in frames1 + frames2:
            got.append(sess._expand_compressed(fr))
    finally:
        sess.close()
    assert sess.z_errors == 0, sess.z_errors
    assert sess.z_messages == 2, sess.z_messages
    found = messages_in(got)
    assert found.count((5, 1, len(bundle))) == 2, found
    # A plain data frame batched ahead of a compressed
    # frame survives verbatim, bundle still surfaces.
    chat = (b"P" + bytes([9, 1]) + struct.pack("<I", 10)
            + b"hey\x00")
    plain_frame = make_frame(30, 0x0A, 1, chat)
    comp2 = zlib.compressobj(9, zlib.DEFLATED, 15)
    cframes = server_frames(comp2, 31, bundle)
    sess2 = NWNSession("127.0.0.1", 51220)
    try:
        out = sess2._expand_compressed(plain_frame + cframes[0])
        for fr in cframes[1:]:
            out += sess2._expand_compressed(fr)
    finally:
        sess2.close()
    assert out[:len(plain_frame)] == plain_frame
    assert (5, 1, len(bundle)) in messages_in([out])
    # Standalone form (0x0E): a complete fresh zlib stream
    # in one frame, unrelated to the persistent stream.
    solo = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = solo.compress(bundle) + solo.flush(zlib.Z_FINISH)
    frame = make_frame(40, 0x0E, 1,
                       struct.pack("<I", len(bundle)) + seg)
    sess3 = NWNSession("127.0.0.1", 51220)
    try:
        out3 = sess3._expand_compressed(frame)
    finally:
        sess3.close()
    assert sess3.z_messages == 1 and sess3.z_errors == 0
    assert (5, 1, len(bundle)) in messages_in([out3])
    # Reliable-window retransmission (0x4F copy of a 0x0F
    # segment): expanded once, dropped the second time,
    # and the persistent stream stays in sync for the
    # next message.
    comp3 = zlib.compressobj(9, zlib.DEFLATED, 15)
    first = server_frames(comp3, 50, bundle)
    second = server_frames(comp3, 60, bundle)
    resends = [fr[:7] + bytes([fr[7] | 0x40]) + fr[8:]
               for fr in first]
    # fix checksums on the retransmission copies
    resends = [fr[:1] + frame_checksum(fr).to_bytes(2, "big")
               + fr[3:] for fr in resends]
    sess4 = NWNSession("127.0.0.1", 51220)
    try:
        got = []
        for fr in first + resends + second:
            got.append(sess4._expand_compressed(fr))
    finally:
        sess4.close()
    assert sess4.z_errors == 0, sess4.z_errors
    assert sess4.z_messages == 2, sess4.z_messages
    assert messages_in(got).count((5, 1, len(bundle))) == 2
    print("test_compressed_frames synthetic: PASS")


def test_ack_tracker():
    """The cumulative ack (INTERACT.md pass 9): the stock
    tracker advanced only when a buffer-leading frame id
    exactly matched the next expected id, so batched or
    fragmented arrivals starved the ack, the server's
    reliable window jammed on retransmissions, and new
    reliable deliveries (ExamineGui replies) never came.
    The ack must follow the highest id received, gaps and
    all, and survive an id wrap."""
    from nwn_dm_mcp.session import DMSession, _buffer_frame_ids
    s = DMSession()
    assert s._last_ack == 0xFFFF
    for fid in (11, 13, 14, 12, 29):
        s._note_server_frame(fid)
    assert s._last_ack == 29, s._last_ack
    s._note_server_frame(0)  # zeroed batch header: no-op
    assert s._last_ack == 29
    s._last_ack = 65000
    s._note_server_frame(3)  # wrapped cycle
    assert s._last_ack == 3, s._last_ack
    # Buffer walk: a data frame batched with a compressed
    # start frame registers both ids.
    f1 = make_frame(7, 0x0A, 1, b"P\x09\x01\x0a\x00\x00\x00hey\x00")
    f2 = make_frame(8, 0x0F, 1, b"\x40\x00\x00\x00xxxx")
    assert list(_buffer_frame_ids(f1 + f2)) == [7, 8]
    # Per-connection reset (PR #74 witness 2026-12-12):
    # entry 1 placed with server fids to 118, entry 2 in
    # the same daemon limbo with every (4, 3) header
    # ack=118 against a fresh bundle running fids 2-17;
    # the server window never accepted the stale ack,
    # retransmitted the bundle, and the echo stayed
    # queued. connect() resets the ack bookkeeping.
    s._last_ack = 118
    s._seen_server_ids = {100, 118}
    s._reset_ack_bookkeeping()
    assert s._last_ack == 0xFFFF, s._last_ack
    assert s._seen_server_ids == set()
    s._note_server_frame(17)
    assert s._last_ack == 17, s._last_ack
    print("test_compressed_frames ack tracker: PASS")

def test_orphan_continuation_counted():
    """Entry-limbo census 2026-12-12: limbo entries showed
    0x08/0x48 frame types AFTER expansion - orphan
    continuations whose segment start was missed or whose
    id was not the next expected. The bundle never
    inflates, so anything riding it (EchoRequest among
    them) is invisible to plaintext counters. Orphans must
    be counted in z_orphans, not dropped silently."""
    sess = NWNSession.__new__(NWNSession)
    # Minimal transport state _expand_compressed touches.
    import collections
    sess._zobj = zlib.decompressobj()
    sess._zseg = None
    sess._zsize = 0
    sess._zfrags = 0
    sess._zhdr = None
    sess._zfid = 0
    sess._znext = 0
    sess._zcont_fids = set()
    sess._zskips = []
    sess._ztotal = 0
    sess._zseq = 0
    sess._zopen_seq = 0
    sess._zseen = set()
    sess._zseen_order = collections.deque()
    sess.z_messages = 0
    sess.z_errors = 0
    sess.z_orphans = 0
    sess._z_ack_pending = []
    sess.z_ack_fids_noted = 0
    orphan = make_frame(9, 0x48, 3, b"deflate-bytes")
    out = sess._expand_compressed(orphan)
    assert sess.z_orphans == 1, sess.z_orphans
    assert out == orphan  # passes through verbatim
    print("test_compressed_frames orphan census: PASS")


def test_batched_segment_reassembly():
    """Entry limbo 2026-12-12: limbo census showed orphan
    continuations (0x08:4, 0x48:60) with no 0x0F/0x4F
    counted and raw echo signatures 0 - the segment
    start rode batched in a datagram (zeroed header, fid
    read as 0), so the sequential-id rule expected
    continuation id 1 and orphaned every real one; a
    batched continuation (fid 0) orphaned the same way.
    Continuations are now accepted by fragment count
    while a segment is open, retransmitted continuations
    of a deduped segment are swallowed (not orphans),
    and a lenf=0 fragment no longer swallows a batched
    follower past the 948-byte fragment cap."""
    import random
    rng = random.Random(20261212)
    body = (b"Echo bundle. " * 40
            + bytes(rng.randrange(256) for _ in range(3000)))
    bundle = (b"P" + bytes([5, 1])
              + struct.pack("<I", 6 + len(body)) + body)
    plain = make_frame(9, 0x0A, 1,
                       b"P\x09\x01\x0a\x00\x00\x00hey\x00")

    def zeroed(fr):
        return b"\x00" * 7 + fr[7:]

    # Batched start (fid zeroed), leading continuations.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 10, bundle)
    assert len(frames) > 1
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = sess._expand_compressed(plain + zeroed(frames[0]))
        for fr in frames[1:]:
            out += sess._expand_compressed(fr)
    finally:
        sess.close()
    assert sess.z_messages == 1 and sess.z_orphans == 0, \
        (sess.z_messages, sess.z_orphans)
    assert (5, 1, len(bundle)) in messages_in([out])

    # Leading start, batched continuation (fid zeroed).
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 10, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = sess._expand_compressed(frames[0])
        out += sess._expand_compressed(plain + zeroed(frames[1]))
        for fr in frames[2:]:
            out += sess._expand_compressed(fr)
    finally:
        sess.close()
    assert sess.z_messages == 1 and sess.z_orphans == 0, \
        (sess.z_messages, sess.z_orphans)
    assert (5, 1, len(bundle)) in messages_in([out])

    # Retransmitted segment: start deduped, its
    # continuations swallowed, not counted as orphans.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 10, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fr in frames:
            sess._expand_compressed(fr)
        resends = [fr[:7] + bytes([fr[7] | 0x40]) + fr[8:]
                   for fr in frames]
        for fr in resends:
            sess._expand_compressed(fr)
    finally:
        sess.close()
    assert sess.z_messages == 1 and sess.z_orphans == 0, \
        (sess.z_messages, sess.z_orphans)

    # lenf=0 start batched ahead of a plain frame: the
    # plain frame survives (948 cap), segment completes.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 10, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = sess._expand_compressed(frames[0] + zeroed(plain))
        for fr in frames[1:]:
            out += sess._expand_compressed(fr)
    finally:
        sess.close()
    assert b"hey" in out
    assert sess.z_messages == 1 and sess.z_orphans == 0, \
        (sess.z_messages, sess.z_orphans)
    assert (5, 1, len(bundle)) in messages_in([out])
    print("test_compressed_frames batched reassembly: PASS")


def test_expanded_census_and_dedup_swallow():
    """PR #64 residual census (2026-12-12): orphans
    eliminated, limbo entry still ticks=0 raw=0, no
    0x08/0x48. Split inflated-but-unwalked vs
    never-inflated vs dedup-swallow: echo signatures are
    counted inside each inflated bundle at emit time
    (expanded_*), deduped starts and the continuations
    _zskip swallows are counted (dedup_hits / swallowed),
    and _zskip left over when the next start overwrites
    it is counted (skip_leftover) - the over-count
    evidence if a deduped total over-reads."""
    import random
    rng = random.Random(20261212)
    echo = b"P\x36\x02\x0b\x00\x00\x00" + b"\x00" * 5
    body = (echo + b"Echo bundle. " * 40
            + bytes(rng.randrange(256) for _ in range(3000))
            + echo)
    bundle = (b"P" + bytes([5, 1])
              + struct.pack("<I", 6 + len(body)) + body)
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 10, bundle)
    assert len(frames) > 1
    second = server_frames(comp, 60, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fr in frames:
            sess._expand_compressed(fr)
        assert sess.z_expanded_buffers == 1
        assert sess.z_expanded_raw_signatures == 2, \
            sess.z_expanded_raw_signatures
        assert sess.z_expanded_with_signature == 1
        assert sess.z_dedup_hits == 0
        assert sess.z_swallowed == 0
        # Retransmission whose start over-reads total by 3:
        # deduped, real continuations swallowed, leftover
        # Over-read remainder stays pending by fid; the
        # next segment neither discards nor feeds it.
        resends = [fr[:7] + bytes([fr[7] | 0x40]) + fr[8:]
                   for fr in frames]
        start = bytearray(resends[0])
        start[8:10] = struct.pack(">H", len(frames) + 3)
        resends[0] = bytes(start)
        resends = [fr[:1]
                   + frame_checksum(fr).to_bytes(2, "big")
                   + fr[3:] for fr in resends]
        for fr in resends:
            sess._expand_compressed(fr)
        assert sess.z_dedup_hits == 1, sess.z_dedup_hits
        assert sess.z_swallowed == len(frames) - 1, \
            sess.z_swallowed
        assert sess.z_orphans == 0, sess.z_orphans
        assert sess.z_expanded_buffers == 1
        for fr in second:
            sess._expand_compressed(fr)
        assert sess.z_skip_leftover == 0, sess.z_skip_leftover
        assert sess._zskips[0]["remaining"] == 3
        assert sess.z_messages == 2, sess.z_messages
        assert sess.z_expanded_buffers == 2
        assert sess.z_expanded_raw_signatures == 4
        # The census surfaces in player_status z_census.
        from nwn_dm_mcp.session import DMSession
        dm = DMSession()
        dm._sess = sess
        dm._dispatch_buffer(make_frame(99, 0x10, 1, b""))
        z = dm.status()["z_census"]
        assert z["dedup_hits"] == 1, z
        assert z["swallowed"] == len(frames) - 1, z
        assert z["skip_leftover"] == 0, z
        assert z["expanded_buffers"] == 2, z
        assert z["expanded_raw_signatures"] == 4, z
        assert z["expanded_with_signature"] == 2, z
    finally:
        sess.close()
    print("test_compressed_frames expanded census: PASS")

def test_dedup_retransmission_does_not_clobber_open():
    """PR #65 witness 2026-12-12: limbo entry
    dedup_hits=129 swallowed=67 skip_leftover=0 vs
    placed 0/0 - dedup-swallow pinned. Mechanism: the
    dedup branch set _zseg=None unconditionally, so a
    retransmitted start arriving while a NEW segment
    was open awaiting continuations destroyed the open
    segment; its continuations then fed _zskip by
    count. The destroyed bundle never emits or acks,
    the server retransmits more starts, each clobbers
    again. Fix: a deduped start never touches the open
    segment, and continuations route by fid range
    (start fid + total) for open vs deduped segments,
    count only as the fid=0 batched fallback."""
    import random
    rng = random.Random(20261213)

    def bundle(tag, n):
        body = (tag * 40
                + bytes(rng.randrange(256) for _ in range(n)))
        return (b"P" + bytes([5, 1])
                + struct.pack("<I", 6 + len(body)) + body)

    bundle_a = bundle(b"Alpha bundle. ", 3000)
    bundle_b = bundle(b"Bravo bundle, longer. ", 4200)
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames_a = server_frames(comp, 10, bundle_a)
    frames_b = server_frames(comp, 20, bundle_b)
    assert len(frames_a) > 1 and len(frames_b) > 2
    resends_a = [fr[:7] + bytes([fr[7] | 0x40]) + fr[8:]
                 for fr in frames_a]
    resends_a = [fr[:1]
                 + frame_checksum(fr).to_bytes(2, "big")
                 + fr[3:] for fr in resends_a]

    # B open, A retransmission interleaves: B must
    # survive and inflate; A's continuations swallow
    # by fid, B's route to the open segment by fid.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        got = [sess._expand_compressed(fr) for fr in frames_a]
        got.append(sess._expand_compressed(frames_b[0]))
        got.append(sess._expand_compressed(resends_a[0]))
        rest_b, rest_a = frames_b[1:], resends_a[1:]
        for i in range(max(len(rest_b), len(rest_a))):
            if i < len(rest_b):
                got.append(sess._expand_compressed(rest_b[i]))
            if i < len(rest_a):
                got.append(sess._expand_compressed(rest_a[i]))
    finally:
        sess.close()
    assert sess.z_errors == 0, sess.z_errors
    assert sess.z_messages == 2, sess.z_messages
    assert sess.z_orphans == 0, sess.z_orphans
    assert sess.z_dedup_hits == 1, sess.z_dedup_hits
    assert sess.z_swallowed == len(frames_a) - 1, \
        sess.z_swallowed
    found = messages_in(got)
    assert (5, 1, len(bundle_a)) in found, found
    assert (5, 1, len(bundle_b)) in found, found

    # Batched (fid=0) dedup continuations after the
    # deduped start: count fallback swallows them, the
    # open segment's real-fid continuations still land.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames_a = server_frames(comp, 10, bundle_a)
    frames_b = server_frames(comp, 20, bundle_b)
    resends_a = [fr[:7] + bytes([fr[7] | 0x40]) + fr[8:]
                 for fr in frames_a]
    sess = NWNSession("127.0.0.1", 51220)
    try:
        got = [sess._expand_compressed(fr) for fr in frames_a]
        got.append(sess._expand_compressed(frames_b[0]))
        got.append(sess._expand_compressed(resends_a[0]))
        plain = make_frame(
            9, 0x0A, 1, b"P\x09\x01\x0a\x00\x00\x00hey\x00")
        for fr in resends_a[1:]:
            got.append(sess._expand_compressed(
                plain + b"\x00" * 7 + fr[7:]))
        for fr in frames_b[1:]:
            got.append(sess._expand_compressed(fr))
    finally:
        sess.close()
    assert sess.z_errors == 0, sess.z_errors
    assert sess.z_messages == 2, sess.z_messages
    assert sess.z_orphans == 0, sess.z_orphans
    assert sess.z_swallowed == len(frames_a) - 1, \
        sess.z_swallowed
    assert (5, 1, len(bundle_b)) in messages_in(got)

    # A foreign continuation (fid in neither range)
    # must not be appended to the open segment: orphan,
    # and the open segment still completes clean.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames_b = server_frames(comp, 20, bundle_b)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        got = [sess._expand_compressed(frames_b[0]),
               sess._expand_compressed(
                   make_frame(99, 0x48, 0, b"foreign-bytes"))]
        got += [sess._expand_compressed(fr)
                for fr in frames_b[1:]]
    finally:
        sess.close()
    assert sess.z_orphans == 1, sess.z_orphans
    assert sess.z_errors == 0, sess.z_errors
    assert sess.z_messages == 1, sess.z_messages
    assert (5, 1, len(bundle_b)) in messages_in(got)
    print("test_compressed_frames dedup no-clobber: PASS")


def test_ack_covers_consumed_fids():
    """PR #66 witness 2026-12-12: limbo entry
    dedup_hits=163 swallowed=84 expanded_raw=0, placed
    0/0. _zseen is only marked at emit, so every dedup
    hit is a segment already expanded once and then
    retransmitted - the server still counts it unacked.
    Ack audit: _dispatch_buffer notes fids from the
    POST-expansion buffer only, and the emitted bundle
    frame carries the segment START fid, so continuation
    fids (start+1 .. start+total-1) and every deduped /
    swallowed fid never advance the cumulative ack. When
    compressed traffic is the highest traffic (limbo),
    the ack lags the last fragment forever and the
    reliable window retransmits the segment in a storm.
    The ack must cover every fid the expander consumes."""
    import random
    from nwn_dm_mcp.session import DMSession
    rng = random.Random(20261214)
    body = (b"Ack bundle. " * 40
            + bytes(rng.randrange(256) for _ in range(3000)))
    bundle = (b"P" + bytes([5, 1])
              + struct.pack("<I", 6 + len(body)) + body)
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 10, bundle)
    assert len(frames) > 2
    sess = NWNSession("127.0.0.1", 51220)
    dm = DMSession()
    dm._sess = sess
    try:
        for fr in frames:
            dm._dispatch_buffer(sess._expand_compressed(fr))
        # Ack reaches the LAST continuation fid, not the
        # segment start fid the bundle frame carries.
        assert dm._last_ack == 10 + len(frames) - 1, \
            dm._last_ack
        z = dm.status()["z_census"]
        assert z["ack_fids_noted"] >= len(frames), z
        # Retransmission: deduped + swallowed, ack holds
        # at the last fragment (already covered), and the
        # consumed fids are still noted for the census.
        resends = [fr[:7] + bytes([fr[7] | 0x40]) + fr[8:]
                   for fr in frames]
        resends = [fr[:1]
                   + frame_checksum(fr).to_bytes(2, "big")
                   + fr[3:] for fr in resends]
        for fr in resends:
            dm._dispatch_buffer(sess._expand_compressed(fr))
        assert sess.z_dedup_hits == 1, sess.z_dedup_hits
        assert dm._last_ack == 10 + len(frames) - 1, \
            dm._last_ack
        z = dm.status()["z_census"]
        assert z["ack_fids_noted"] >= 2 * len(frames), z
    finally:
        sess.close()
    print("test_compressed_frames ack consumed fids: PASS")


def test_ack_vs_dedup_census():
    """PR #67 witness 2026-12-12: ack fix live, limbo
    storm identical (dedup_hits=163 swallowed=84).
    The next witness must show, in one census read,
    whether last_ack covers the deduped fid range,
    whether ack control frames went on the wire, and
    whether the deduped bundles carried the echo.
    Deduped echo count comes from the emit-time
    signature record keyed by start fid - re-inflating
    a deduped segment on the persistent stream is
    unreliable and can silently undercount."""
    import random
    from nwn_dm_mcp.session import DMSession
    rng = random.Random(20261215)
    echo = b"P\x36\x02\x0b\x00\x00\x00" + b"\x00" * 5
    body = (echo + b"Echo bundle. " * 40
            + bytes(rng.randrange(256) for _ in range(3000))
            + echo)
    bundle = (b"P" + bytes([5, 1])
              + struct.pack("<I", 6 + len(body)) + body)
    plain_body = b"No echo here. " * 40 + bytes(
        rng.randrange(256) for _ in range(3000))
    plain = (b"P" + bytes([5, 1])
             + struct.pack("<I", 6 + len(plain_body))
             + plain_body)
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 10, bundle)
    second = server_frames(comp, 60, plain)
    assert len(frames) > 1 and len(second) > 1

    def resend(frames_in):
        out = [fr[:7] + bytes([fr[7] | 0x40]) + fr[8:]
               for fr in frames_in]
        return [fr[:1]
                + frame_checksum(fr).to_bytes(2, "big")
                + fr[3:] for fr in out]

    sess = NWNSession("127.0.0.1", 51220)
    dm = DMSession()
    dm._sess = sess
    sent = []
    sess.send_plaintext = sent.append
    try:
        for fr in frames + second:
            dm._dispatch_buffer(sess._expand_compressed(fr))
        z = dm.status()["z_census"]
        assert z["dedup_hits"] == 0, z
        assert z["deduped_echo_signatures"] == 0, z
        assert z["dedup_fid_min"] == 0, z
        assert z["dedup_fid_max"] == 0, z
        # Two retransmissions of the echo bundle: each
        # dedup hit adds the emit-time count (2).
        for fr in resend(frames) + resend(frames):
            dm._dispatch_buffer(sess._expand_compressed(fr))
        # One retransmission of the echo-free bundle:
        # range widens, echo count does not move.
        for fr in resend(second):
            dm._dispatch_buffer(sess._expand_compressed(fr))
        dm._send_control()
        assert len(sent) == 1
        z = dm.status()["z_census"]
        assert z["dedup_hits"] == 3, z
        assert z["deduped_echo_signatures"] == 4, z
        assert z["dedup_fid_min"] == 10, z
        assert z["dedup_fid_max"] == 60, z
        # Ack covers the whole deduped range and a
        # control ack frame went on the wire: a storm
        # with this census is server-side, not our ack.
        assert z["last_ack"] >= z["dedup_fid_max"], z
        assert z["ack_frames_sent"] == 1, z
    finally:
        sess.close()
    print("test_compressed_frames ack vs dedup census: PASS")


def test_outbound_census():
    """PR #68 witness 2026-12-12: ack covers deduped
    range, 123 ack frames sent, deduped bundles carry
    no echo, server still retransmits and (54, 2)
    never starts. Next discriminator is what we send
    on limbo vs placed: outbound frame types and
    (major, minor) message counts at the send sites,
    surviving disconnect via status()."""
    from nwn_dm_mcp.session import DMSession
    sess = NWNSession("127.0.0.1", 51220)
    dm = DMSession()
    dm._sess = sess
    sent = []
    sess.send_plaintext = sent.append
    try:
        dm._send_data(0x4A, b"p\x04\x03")
        dm._send_data(0x4A, b"p\x04\x03")
        dm._send_data(0x4A, b"p\x03\x02")
        dm._send_data(0x0A, b"\x00\x01")
        dm._send_control()
        dm._send_control()
        # Fragmented message: frame type per fragment,
        # message counted once.
        dm._send_data(0x4A, b"p\x02\x13" + b"x" * 3000)
        st = dm.status()
        assert st["out_message_census"] == {
            "4,3": 2, "3,2": 1, "raw": 1, "2,19": 1}, st
        assert st["out_frame_type_census"]["0x10"] == 2, st
        assert st["out_frame_type_census"]["0x0a"] == 1, st
        assert st["out_frame_type_census"]["0x4a"] > 3, st
        assert sum(st["out_frame_type_census"].values()) \
            == st["frames_out"] == len(sent), st
    finally:
        sess.close()
    print("test_compressed_frames outbound census: PASS")


def test_area_loaded_send_headers():
    """PR #69 witness 2026-12-12: placed vs limbo
    outbound identical except (4, 3) retry repeats --
    promotion is not waiting on a missing client
    message. Next discriminator: the (4, 3) frame
    header itself -- fid and ack at send time. A
    limbo (4, 3) whose ack trails the entry set, or
    whose fid collides with the flood sequence, is
    a header the server can silently drop; identical
    headers placed vs limbo close the client side."""
    from nwn_dm_mcp.session import DMSession
    sess = NWNSession("127.0.0.1", 51220)
    dm = DMSession()
    dm._sess = sess
    sent = []
    sess.send_plaintext = sent.append
    try:
        dm._next_id = 7
        dm._last_ack = 35
        dm._send_data(0x4A, b"p\x04\x03")
        dm._last_ack = 41
        dm._send_data(0x4A, b"p\x04\x03")
        dm._send_data(0x4A, b"p\x03\x02")
        st = dm.status()
        assert st["area_loaded_send_headers"] == [
            {"fid": 7, "ack": 35},
            {"fid": 8, "ack": 41}], st
        # Headers recorded match the wire bytes.
        import struct
        for frame, hdr in zip(sent[:2],
                              st["area_loaded_send_headers"]):
            assert struct.unpack(">H", frame[3:5])[0] \
                == hdr["fid"], frame.hex()
            assert struct.unpack(">H", frame[5:7])[0] \
                == hdr["ack"], frame.hex()
    finally:
        sess.close()
    print("test_compressed_frames area-loaded headers: PASS")


def test_inbound_fid_hash_census():
    """State-tap witness 2026-12-12: three limbo
    entries all promoted 1->2 server-side with
    EchoRequest sending every ~6 s, ticks=0 -- the
    echo is sent and never counted client-side, amid
    a dedup retransmit storm (fids 3-16 repeating,
    last_ack frozen). Next discriminator: is a
    repeated fid a true retransmit (identical
    payload) or the server reusing the fid for NEW
    content our dedup swallows as already-seen?
    Hash every inbound fid-bearing frame payload in
    the expander walk; repeats split same vs diff.
    diff>0 on a limbo entry = fid reuse eating new
    bundles (echo included); diff=0 = true
    retransmits only, echo never rides a deduped
    fid and the loss is elsewhere in receive."""
    import random
    from nwn_dm_mcp.session import DMSession
    rng = random.Random(20261216)
    body = (b"Fid hash bundle. " * 40
            + bytes(rng.randrange(256) for _ in range(3000)))
    bundle = (b"P" + bytes([5, 1])
              + struct.pack("<I", 6 + len(body)) + body)
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 10, bundle)
    assert len(frames) > 1
    sess = NWNSession("127.0.0.1", 51220)
    dm = DMSession()
    dm._sess = sess
    try:
        for fr in frames:
            dm._dispatch_buffer(sess._expand_compressed(fr))
        z = dm.status()["z_census"]
        assert z["fid_frames"] == len(frames), z
        assert z["fid_repeats"] == 0, z
        assert z["fid_repeats_same"] == 0, z
        assert z["fid_repeats_diff"] == 0, z
        # True retransmit: same fids, 0x40 bit set,
        # payloads identical -- all repeats same.
        for fr in frames:
            again = fr[:7] + bytes([fr[7] | 0x40]) + fr[8:]
            again = (again[:1]
                     + frame_checksum(again).to_bytes(2, "big")
                     + again[3:])
            dm._dispatch_buffer(sess._expand_compressed(again))
        z = dm.status()["z_census"]
        assert z["fid_repeats"] == len(frames), z
        assert z["fid_repeats_same"] == len(frames), z
        assert z["fid_repeats_diff"] == 0, z
        # Fid reuse: a plain data frame reusing fid 10
        # with different payload counts diff, with an
        # example recorded; fid 0 never counts.
        dm._dispatch_buffer(sess._expand_compressed(
            make_frame(10, 0x0A, 1, b"P\x36\x02new")))
        dm._dispatch_buffer(sess._expand_compressed(
            make_frame(0, 0x0A, 1, b"P\x36\x02zero")))
        z = dm.status()["z_census"]
        assert z["fid_repeats_diff"] == 1, z
        assert z["fid_diff_examples"][0]["fid"] == 10, z
        assert z["fid_diff_examples"][0]["new_len"] == 6, z
    finally:
        sess.close()
    print("test_compressed_frames inbound fid hash: PASS")


def test_datagram_census():
    """PR #71 witness 2026-12-12: fid reuse refuted --
    limbo entry 348 fid frames, 331 repeats all
    same-hash, only 17 unique fids, while the state
    tap showed EchoRequest sending every ~6 s. The
    echo either rides an unreliable fid=0 frame that
    never arrives, goes to a stale address, or sits
    in a datagram remainder the expander walk breaks
    before. Datagram census splits never-arrives
    from arrives-unwalked: buffers/bytes in,
    non-0x4D buffers, walk breaks + remainder bytes
    (with echo signatures in the remainder), and
    fid=0 frames the walk touches."""
    from nwn_dm_mcp.session import DMSession
    echo = b"P\x36\x02\x0b\x00\x00\x00" + b"\x00" * 4
    sess = NWNSession("127.0.0.1", 51220)
    dm = DMSession()
    dm._sess = sess
    try:
        # Clean fid-bearing frame: walked, no break.
        dm._dispatch_buffer(sess._expand_compressed(
            make_frame(7, 0x0A, 1, b"P\x05\x01hi")))
        # fid=0 frame (unreliable/batched form).
        dm._dispatch_buffer(sess._expand_compressed(
            make_frame(0, 0x0A, 1, echo)))
        # Non-0x4D buffer carrying an echo signature.
        dm._dispatch_buffer(sess._expand_compressed(
            b"\x00" * 7 + echo))
        # Walk break: header promises more payload
        # than the datagram holds; echo sits in the
        # un-walked remainder.
        broken = bytearray(make_frame(8, 0x0A, 1, echo))
        broken[10:12] = struct.pack(">H", 500)
        dm._dispatch_buffer(sess._expand_compressed(
            bytes(broken)))
        # Short tail after a clean frame.
        dm._dispatch_buffer(sess._expand_compressed(
            make_frame(9, 0x0A, 1, b"P\x05\x01hi")
            + b"\x4d\x01\x02"))
        z = dm.status()["z_census"]
        assert z["dg_buffers"] == 5, z
        assert z["dg_bytes"] > 0, z
        assert z["dg_frames_walked"] == 3, z
        assert z["dg_fid0_frames"] == 1, z
        assert z["dg_non_magic_buffers"] == 1, z
        assert z["dg_non_magic_echo_signatures"] == 1, z
        assert z["dg_walk_breaks"] == 2, z
        assert z["dg_remainder_bytes"] == len(broken) + 3, z
        assert z["dg_remainder_echo_signatures"] == 1, z
        reasons = [e["reason"]
                   for e in z["dg_break_examples"]]
        assert reasons == ["plen_overrun", "short_tail"], z
    finally:
        sess.close()
    print("test_compressed_frames datagram census: PASS")


def test_recv_census():
    """PR #72 witness 2026-12-12: arrives-unwalked
    refuted -- limbo dg_buffers=485 walked=680
    breaks=0 remainder=0 non-magic sig=0, fid repeats
    376 all same-hash. The echo never reaches the
    expander as new content. Remaining split is above
    the expander: dropped in _recv/recv_plaintext
    before expansion (source address, session-id
    mismatch -- the hold loop catches that assert and
    silently continues -- or decrypt failure), or the
    datagram never reaches the socket. Recv census
    counts every socket datagram with its source,
    bad type, session mismatch, decrypt failure, and
    echo signatures in the decrypted plaintext BEFORE
    expansion."""
    from nwn_dm_mcp import session as sess_mod
    from nwn_dm_mcp.session import DMSession, SessionError
    echo = b"P\x36\x02\x0b\x00\x00\x00" + b"\x00" * 4
    sess = NWNSession("127.0.0.1", 51220)
    dm = DMSession()
    dm._sess = sess
    sess.session_id = b"\x01\x02\x03\x04"

    class FakeKx:
        session = (b"r" * 32, b"t" * 32)
    sess.kx = FakeKx()
    queue = [
        # Clean datagram from the server address.
        (b"\x49\x01\x02\x03\x04cipher",
         ("127.0.0.1", 51220)),
        # Session mismatch: hold loop drops silently.
        (b"\x49\x09\x09\x09\x09cipher",
         ("127.0.0.1", 51220)),
        # Bad type byte from a foreign source.
        (b"\x00junk", ("10.0.0.9", 9999)),
        # Decrypt failure (secretbox returns None).
        (b"\x49\x01\x02\x03\x04badmac",
         ("127.0.0.1", 51220)),
    ]

    class FakeSock:
        def recvfrom(self, _n):
            return queue.pop(0)

        def settimeout(self, _t):
            pass

        def close(self):
            pass
    real_sock = sess.sock
    sess.sock = FakeSock()
    real_decrypt = sess_mod.secretbox_decrypt
    sess_mod.secretbox_decrypt = (
        lambda cipher, _mid, _ctx, _key:
        None if cipher == b"badmac"
        else make_frame(7, 0x0A, 1, echo))
    try:
        dm._dispatch_buffer(sess.recv_plaintext())
        # #346: one counted SessionError refusal shape;
        # the foreign-source datagram is discarded inside
        # _recv, so the second refusal is the decrypt
        # failure behind it.
        for _ in range(2):
            try:
                sess.recv_plaintext()
            except SessionError:
                pass
        z = dm.status()["z_census"]
        assert z["rx_datagrams"] == 4, z
        assert z["rx_bytes"] > 0, z
        assert z["rx_sources"] == {
            "127.0.0.1:51220": 3, "10.0.0.9:9999": 1}, z
        assert z["rx_bad_type"] == 0, z
        assert z["rx_foreign_source"] == 1, z
        assert z["rx_session_mismatch"] == 1, z
        assert z["rx_decrypt_failures"] == 1, z
        assert z["rx_pre_expansion_echo_signatures"] == 1, z
        reasons = [e["reason"] for e in z["rx_examples"]]
        assert reasons == ["session_mismatch",
                           "foreign_source",
                           "decrypt_failure"], z
    finally:
        sess_mod.secretbox_decrypt = real_decrypt
        sess.sock = real_sock
        sess.close()
    print("test_compressed_frames recv census: PASS")


def test_ctl_fid_census():
    """Loopback-capture witness 2026-12-12: limbo wire
    accounting exact (370 = rx_datagrams), post-entry
    wire = 16-packet retransmit bundle every ~3.5 s
    plus one 53-byte packet every ~5.5 s matching
    frame_type 0x50 count 10, no datagram at the ~6 s
    ECHO-SEND cadence. 0x50 is control|0x40 (reliable
    retransmit copy) and dispatch already prompt-acks
    it like 0x10; the open pin is its fid/ack identity
    -- same fid retransmitted vs fresh keepalive, and
    the ack value it carries (last client fid the
    server consumed). Per-type fid/ack census in the
    expander walk + verbatim control headers."""
    from nwn_dm_mcp.session import DMSession
    sess = NWNSession("127.0.0.1", 51220)
    dm = DMSession()
    dm._sess = sess

    def ctl(fid, ftype, ack):
        frame = bytearray(make_frame(fid, ftype, 1, b""))
        frame[5:7] = struct.pack(">H", ack)
        return bytes(frame)
    try:
        dm._dispatch_buffer(sess._expand_compressed(
            ctl(5, 0x10, 76)))
        # Reliable copy of the same control frame.
        dm._dispatch_buffer(sess._expand_compressed(
            ctl(5, 0x50, 76)))
        dm._dispatch_buffer(sess._expand_compressed(
            ctl(5, 0x50, 76)))
        # Fresh control fid, ack advanced.
        dm._dispatch_buffer(sess._expand_compressed(
            ctl(6, 0x50, 87)))
        dm._dispatch_buffer(sess._expand_compressed(
            make_frame(7, 0x4A, 1, b"P\x05\x01hi")))
        z = dm.status()["z_census"]
        fids = z["frame_type_fids"]
        assert fids["0x10"]["count"] == 1, z
        assert fids["0x10"]["fid_unique"] == 1, z
        assert fids["0x50"]["count"] == 3, z
        assert fids["0x50"]["fid_min"] == 5, z
        assert fids["0x50"]["fid_max"] == 6, z
        assert fids["0x50"]["fid_unique"] == 2, z
        assert fids["0x50"]["fid_last"] == 6, z
        assert fids["0x50"]["ack_min"] == 76, z
        assert fids["0x50"]["ack_max"] == 87, z
        assert fids["0x50"]["ack_last"] == 87, z
        assert fids["0x50"]["plen_max"] == 0, z
        assert fids["0x4a"]["count"] == 1, z
        assert z["ctl_examples"] == [
            {"type": "0x10", "fid": 5, "ack": 76,
             "plen": 0},
            {"type": "0x50", "fid": 5, "ack": 76,
             "plen": 0},
            {"type": "0x50", "fid": 5, "ack": 76,
             "plen": 0},
            {"type": "0x50", "fid": 6, "ack": 87,
             "plen": 0}], z
    finally:
        sess.close()
    print("test_compressed_frames ctl fid census: PASS")


def main():
    test_golden()
    test_synthetic()
    test_ack_tracker()
    test_orphan_continuation_counted()
    test_batched_segment_reassembly()
    test_expanded_census_and_dedup_swallow()
    test_dedup_retransmission_does_not_clobber_open()
    test_ack_covers_consumed_fids()
    test_ack_vs_dedup_census()
    test_outbound_census()
    test_area_loaded_send_headers()
    test_inbound_fid_hash_census()
    test_datagram_census()
    test_recv_census()
    test_ctl_fid_census()
    print("test_compressed_frames: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
