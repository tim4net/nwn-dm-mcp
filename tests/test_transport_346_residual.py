#!/usr/bin/env python3
"""#346 NWNSession transport/compression residual:
constructor/handshake/send/recv contracts, source
binding, expander framing bounds, segment overwrite and
buffer caps, continuation ordering/duplicates, stream
desync posture, payload-bound dedup, bounded census
queues, close clearing state."""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import session as session_mod  # noqa: E402
from nwn_dm_mcp.protocol import frame_checksum  # noqa: E402
from nwn_dm_mcp.session import NWNSession, SessionError  # noqa: E402


# Crypto stubbed (libhydrogen is a rig dependency, as in
# neighbouring residual tests): transport logic is the
# subject here, not the kx/secretbox primitives.
class FakeXXClient:
    def __init__(self, pk, sk, psk=None):
        self.session = None

    def packet1(self):
        return b"P1" * 16

    def finish(self, packet2):
        assert len(packet2) == 80
        self.session = (b"r" * 32, b"t" * 32)
        return b"P3" * 24


session_mod.XXClient = FakeXXClient
session_mod.hydrogen.keygen = lambda: (b"pk" * 16, b"sk" * 16)
session_mod.secretbox_encrypt = \
    lambda plain, msg_id, ctx, key: b"C" + plain[::-1]
session_mod.secretbox_decrypt = \
    lambda cipher, msg_id, ctx, key: \
    cipher[1:][::-1] if cipher[:1] == b"C" else None

SERVER = ("127.0.0.1", 51220)
FOREIGN = ("127.0.0.1", 9999)


def make_frame(fid, ftype, total, payload, lenf=None):
    hdr = bytearray(b"\x4d\x00\x00")
    hdr += struct.pack(">H", fid)
    hdr += struct.pack(">H", 0)
    hdr += bytes([ftype])
    hdr += struct.pack(">H", total)
    if lenf is None:
        lenf = 0 if (ftype & 0x3F) in (0x0F, 0x08) \
            else len(payload)
    hdr += struct.pack(">H", lenf)
    frame = bytes(hdr) + payload
    csum = frame_checksum(frame)
    return frame[:1] + csum.to_bytes(2, "big") + frame[3:]


def bundle_bytes(tag=b"Bundle"):
    import random
    rng = random.Random(tag)
    body = tag + b" " + bytes(
        rng.randrange(256) for _ in range(3000))
    return (b"P" + bytes([5, 1])
            + struct.pack("<I", 6 + len(body)) + body)


def server_frames(comp, fid, bundle):
    seg = comp.compress(bundle) + comp.flush(zlib.Z_SYNC_FLUSH)
    data = struct.pack("<I", len(bundle)) + seg
    chunks = [data[i:i + 948]
              for i in range(0, len(data), 948)]
    return [make_frame(fid + i, 0x0F if i == 0 else 0x08,
                       len(chunks) if i == 0 else 0, chunk)
            for i, chunk in enumerate(chunks)]


def zeroed(frame):
    return b"\x00" * 7 + frame[7:]


class FakeSock:
    def __init__(self, server_session_id=b"\x01\x02\x03\x04"):
        self.queue = []
        self.sent = []
        self.timeout = 5.0
        self.server = None
        self.server_session_id = server_session_id
        self.closed = False

    def bind(self, addr):
        pass

    def settimeout(self, value):
        self.timeout = value

    def gettimeout(self):
        return self.timeout

    def getsockname(self):
        return ("127.0.0.1", 40000)

    def close(self):
        self.closed = True

    def sendto(self, data, addr):
        self.sent.append((data, addr))
        if data[:4] == b"BNK1":
            self.queue.append((b"BNK2" + b"S" * 80, SERVER))
        elif data[:4] == b"BNK3":
            self.queue.append(
                (b"BNK4" + self.server_session_id, SERVER))
        return len(data)

    def recvfrom(self, size):
        if not self.queue:
            raise TimeoutError("fake socket empty")
        return self.queue.pop(0)


def fake_session():
    sess = NWNSession("127.0.0.1", 51220)
    sess.sock.close()
    sess.sock = FakeSock()
    return sess


def refuses(exc, fn, *args, **kw):
    try:
        fn(*args, **kw)
    except exc:
        return
    raise AssertionError("accepted %r %r" % (args, kw))


def main():
    # 1. Constructor validation.
    for host, port, timeout in (
            ("", 51220, 5.0), (None, 51220, 5.0),
            (123, 51220, 5.0), ("127.0.0.1", True, 5.0),
            ("127.0.0.1", 51220.0, 5.0),
            ("127.0.0.1", "51220", 5.0),
            ("127.0.0.1", 0, 5.0), ("127.0.0.1", 65536, 5.0),
            ("127.0.0.1", 51220, None),
            ("127.0.0.1", 51220, float("nan")),
            ("127.0.0.1", 51220, float("inf")),
            ("127.0.0.1", 51220, -1.0),
            ("127.0.0.1", 51220, True),
            ("127.0.0.1", 51220, "5")):
        refuses(ValueError, NWNSession, host, port, timeout)

    # 2. Handshake: foreign BNK2 discarded, real one wins;
    # bad shape / zero session id refused by name with no
    # stale kx/session pairing; re-handshake resets z state.
    sess = fake_session()
    sess.sock.queue.append((b"BNK2" + b"\x00" * 80, FOREIGN))
    sess.handshake()
    assert sess.session_id == b"\x01\x02\x03\x04"
    assert sess.z_rx_foreign_source == 1
    sess.z_messages = 7
    sess._zseen[55] = (1, 2)
    sess.handshake()
    assert sess.z_messages == 0 and not sess._zseen
    sess.close()
    assert sess.kx is None and sess.session_id is None
    refuses(SessionError, sess.handshake)
    refuses(SessionError, sess.send_plaintext, b"x")
    refuses(SessionError, sess.recv_plaintext)

    sess = fake_session()
    sess.sock.queue.append((b"XXXX" + b"\x00" * 80, SERVER))
    refuses(SessionError, sess.handshake)
    assert sess.kx is None and sess.session_id is None
    sess.close()

    sess = fake_session()
    sess.sock.server_session_id = b"\x00" * 4
    refuses(SessionError, sess.handshake)
    assert sess.kx is None and sess.session_id is None
    sess.close()

    # 3. Send/recv contracts.
    sess = fake_session()
    refuses(SessionError, sess.send_plaintext, b"early")
    refuses(SessionError, sess.recv_plaintext)
    sess.handshake()
    for bad in ("text", None, 7, [1, 2]):
        refuses(ValueError, sess.send_plaintext, bad)
    refuses(ValueError, sess.send_plaintext, b"x" * 70000)
    sess.send_plaintext(b"hello")
    assert sess.sock.sent[-1][0][:5] == \
        b"\x49" + sess.session_id
    for bad_timeout in (float("nan"), float("inf"), -1.0,
                        True, "1"):
        refuses(ValueError, sess.recv_plaintext,
                timeout=bad_timeout)
    plain = make_frame(9, 0x0A, 1,
                       b"P\x09\x01\x0a\x00\x00\x00hey\x00")
    cipher = session_mod.secretbox_encrypt(plain, 0, None, None)
    good = b"\x49" + sess.session_id + cipher
    # One counted refusal shape for the malformed family.
    for data, counter in (
            (b"", "z_rx_bad_type"),
            (b"\x48" + sess.session_id + cipher,
             "z_rx_bad_type"),
            (b"\x49\x09\x09\x09\x09" + cipher,
             "z_rx_session_mismatch"),
            (b"\x49" + sess.session_id + b"\x00" * 60,
             "z_rx_decrypt_failures")):
        before = getattr(sess, counter)
        sess.sock.queue.append((data, SERVER))
        refuses(SessionError, sess.recv_plaintext)
        assert getattr(sess, counter) == before + 1, counter
    # Foreign datagram discarded, valid one delivered,
    # timeout scoped (restored after the call).
    sess.sock.queue.append((good, FOREIGN))
    sess.sock.queue.append((good, SERVER))
    assert sess.recv_plaintext(timeout=0.5) == plain
    assert sess.sock.timeout == 5.0
    assert sess.z_rx_foreign_source == 1
    # Source census overflow is counted, not invisible.
    for i in range(20):
        sess.sock.queue.append(
            (good, ("127.0.0.1", 20000 + i)))
    sess.sock.queue.append((good, SERVER))
    assert sess.recv_plaintext() == plain
    assert sess.z_rx_source_overflow >= 1
    sess.close()

    # 4. Expander framing bounds + census.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        refuses(ValueError, sess._expand_compressed, None)
        refuses(ValueError, sess._expand_compressed, "text")
        out = sess._expand_compressed(
            make_frame(10, 0x0F, 0, b"\x40\x00\x00\x00xxxx"))
        assert sess.z_bad_total_frames == 1
        assert sess.z_messages == 0 and out == b""
        out = sess._expand_compressed(make_frame(
            11, 0x0F, 65535, b"\x40\x00\x00\x00xxxx"))
        assert sess.z_bad_total_frames == 2 and out == b""
        big = make_frame(12, 0x0F, 1, b"\x40\x00\x00\x00"
                         + b"x" * 2000, lenf=2004)
        sess._expand_compressed(big)
        assert sess.z_oversize_fragments == 1
        assert sess.z_messages == 0
        out = sess._expand_compressed(
            make_frame(13, 0x0F, 1, b"\x40\x00"))
        assert sess.z_short_compressed_frames == 1
        assert out == b""
        out = sess._expand_compressed(
            make_frame(14, 0x0E, 1, b"\x40"))
        assert sess.z_short_compressed_frames == 2
        assert out == b""
        unknown = make_frame(15, 0x07, 1, b"abcd")
        assert sess._expand_compressed(unknown) == unknown
        assert sess.z_unknown_base_frames == 1
        bad_csum = bytearray(make_frame(16, 0x0A, 1, b"abcd"))
        bad_csum[1] ^= 0xFF
        sess._expand_compressed(bytes(bad_csum))
        assert sess.z_bad_checksum_frames == 1
    finally:
        sess.close()

    # 5+6. Overwrite counted + desync; reordered known-fid
    # continuations inflate in fid order; duplicated
    # batched continuation does not double-append.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    bundle = bundle_bytes()
    frames = server_frames(comp, 20, bundle)
    assert len(frames) >= 3
    sess = NWNSession("127.0.0.1", 51220)
    try:
        sess._expand_compressed(frames[0])
        out = b""
        for fr in reversed(frames[1:]):
            out += sess._expand_compressed(fr)
        assert sess.z_messages == 1 and sess.z_errors == 0
        assert bundle in out
    finally:
        sess.close()

    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 30, bundle)
    lead = make_frame(29, 0x0A, 1,
                      b"P\x09\x01\x0a\x00\x00\x00hey\x00")
    sess = NWNSession("127.0.0.1", 51220)
    try:
        sess._expand_compressed(frames[0])
        sess._expand_compressed(lead + zeroed(frames[1]))
        sess._expand_compressed(lead + zeroed(frames[1]))
        assert sess.z_batched_continuation_duplicates == 1
        assert sess.z_messages == 0
        out = b""
        for fr in frames[2:]:
            out += sess._expand_compressed(lead + zeroed(fr))
        assert sess.z_messages == 1 and bundle in out
    finally:
        sess.close()

    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    first = server_frames(comp, 40, bundle)
    second = server_frames(comp, 50, bundle_bytes(b"Second"))
    sess = NWNSession("127.0.0.1", 51220)
    try:
        sess._expand_compressed(first[0])  # left open
        for fr in second:
            sess._expand_compressed(fr)
        assert sess.z_segment_overwrites == 1
        assert sess.z_stream_desynced
    finally:
        sess.close()

    # Buffered-segment cap refuses early (cap shrunk here;
    # the wire cap is structural at total*948).
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 60, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    old_cap = session_mod.MAX_Z_SEGMENT_BYTES
    session_mod.MAX_Z_SEGMENT_BYTES = 1000
    try:
        sess._expand_compressed(frames[0])
        sess._expand_compressed(frames[1])
        assert sess.z_segment_oversize_drops == 1
        assert sess._zseg is None and sess.z_stream_desynced
    finally:
        session_mod.MAX_Z_SEGMENT_BYTES = old_cap
        sess.close()

    # Owner conflict counted (open wins); foreign fid into
    # a batched-start segment refused when it is a seen fid.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    a_frames = server_frames(comp, 10, bundle)
    b_frames = server_frames(comp, 11, bundle_bytes(b"Bee"))
    assert len(a_frames) >= 3 and len(b_frames) >= 2
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fr in a_frames:
            sess._expand_compressed(fr)
        sess._expand_compressed(a_frames[0])  # dedup skip
        sess._expand_compressed(b_frames[0])
        out = b""
        for fr in b_frames[1:]:
            out += sess._expand_compressed(fr)
        assert sess.z_continuation_owner_conflicts >= 1
        assert sess.z_messages == 2
    finally:
        sess.close()

    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    done = server_frames(comp, 70, bundle_bytes(b"Done"))
    nxt = server_frames(comp, 80, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fr in done:
            sess._expand_compressed(fr)
        lead = make_frame(69, 0x0A, 1,
                          b"P\x09\x01\x0a\x00\x00\x00hey\x00")
        sess._expand_compressed(lead + zeroed(nxt[0]))
        sess._expand_compressed(
            make_frame(70, 0x08, 0, b"foreign-bytes"))
        assert sess.z_orphans == 1
        out = b""
        for fr in nxt[1:]:
            out += sess._expand_compressed(fr)
        assert sess.z_messages == 2 and bundle in out
        assert sess.z_unbound_continuations >= 1
    finally:
        sess.close()

    # 7. Desync posture: zlib error flags desync, later
    # persistent segments refused by count, standalone
    # still expands, failed fid retransmit swallowed.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        corrupt = make_frame(
            90, 0x0F, 1,
            struct.pack("<I", 100) + b"\xff" * 40)
        sess._expand_compressed(corrupt)
        assert sess.z_errors == 1 and sess.z_stream_desynced
        assert sess.z_failed_segments == 1
        errors = sess.z_errors
        sess._expand_compressed(corrupt)
        assert sess.z_failed_retransmits == 1
        assert sess.z_errors == errors
        comp = zlib.compressobj(9, zlib.DEFLATED, 15)
        good_frames = server_frames(comp, 95, bundle)
        for fr in good_frames:
            sess._expand_compressed(fr)
        assert sess.z_desynced_segments_refused == 1
        assert sess.z_messages == 0
        small = b"P" + bytes([5, 1]) \
            + struct.pack("<I", 10) + b"hey\x00"
        solo = zlib.compressobj(9, zlib.DEFLATED, 15)
        seg = solo.compress(small) + solo.flush(zlib.Z_FINISH)
        sess._expand_compressed(make_frame(
            99, 0x0E, 1, struct.pack("<I", len(small)) + seg))
        assert sess.z_messages == 1
    finally:
        sess.close()

    # Size-0 announcement: refused, no empty bundle, and
    # the deflate bytes are fed/discarded so the stream
    # stays in sync for the next segment.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    empty_seg = comp.compress(b"") + comp.flush(
        zlib.Z_SYNC_FLUSH)
    frames = server_frames(comp, 110, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = sess._expand_compressed(make_frame(
            109, 0x0F, 1, struct.pack("<I", 0) + empty_seg))
        assert sess.z_errors == 1 and sess.z_messages == 0
        assert not sess.z_stream_desynced
        out = b""
        for fr in frames:
            out += sess._expand_compressed(fr)
        assert sess.z_messages == 1 and bundle in out
    finally:
        sess.close()

    # 8. Payload-bound dedup + eviction retransmit counted.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    first = server_frames(comp, 120, bundle_bytes(b"One"))
    reuse = server_frames(comp, 120, bundle_bytes(b"Two"))
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fr in first:
            sess._expand_compressed(fr)
        for fr in reuse:
            sess._expand_compressed(fr)
        assert sess.z_dedup_fid_reuse == 1
        assert sess.z_messages == 2
    finally:
        sess.close()

    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 130, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fr in frames:
            sess._expand_compressed(fr)
        assert sess.z_messages == 1
        for fid in range(1000, 2100):
            sess._note_expanded(fid, (fid, 1))
        assert sess.z_dedup_evictions >= 1
        sess._expand_compressed(frames[0])
        assert sess.z_dedup_evicted_retransmits == 1
        assert sess.z_messages == 1
    finally:
        sess.close()

    # 9. Ack queue bounded and duplicate-free.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        frame = make_frame(200, 0x0A, 1, b"abcd")
        for _ in range(5):
            sess._expand_compressed(frame)
        assert sess.drain_ack_fids() == [200]
        for fid in range(1, 5000):
            sess._expand_compressed(
                make_frame(fid, 0x0A, 1, b"abcd"))
        pending = sess.drain_ack_fids()
        assert len(pending) <= 4096
        assert sess.z_ack_pending_dropped >= 1
    finally:
        sess.close()

    print("test_transport_346_residual: PASS")


if __name__ == "__main__":
    main()
