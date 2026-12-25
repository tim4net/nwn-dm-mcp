#!/usr/bin/env python3
"""#346 NWNSession transport/compression residual,
audit-hardened (#699).

Every verdict goes through counted check()/check_eq()
helpers raising AssertionError, so the verdict survives
python3 -O (the old file had 61 bare asserts and printed
PASS unconditionally). An AST self-check pins zero bare
asserts, a negative control proves check() can fail, the
runner has an exact test-count floor, and the final line
pins the exact check count, identical plain and -O.

Exact pins: constructor refusal reasons (host/port/timeout
matrix incl. padded/internal-space host, timeout=0 refused
here but accepted by recv, port 1/65535 accepted,
unresolvable host and bind-failure socket close via stubs);
handshake exact sent bytes/addresses, return value, kx
args, foreign BNK2/BNK4 discard, duplicate/short/long/
wrong-magic replies by name, silent server, the exact
64-foreign discard bound (65th raises, valid behind it
unconsumed), failed re-handshake destroying prior kx/
session/census (reset-before-validate); send exact bytes
for bytes/bytearray/memoryview/empty and the 65466/65467
MAX_PLAINTEXT_BYTES boundary, recording crypto stubs
pinning msg_id/ctx/direction key; recv refusal reasons
with counter/example/timeout/queue identity, timeout
restore on success/refusal/recv-raise, exact source census
(14 of 20 fresh sources fit the 16 cap, overflow == 6,
foreign == 21); expander non-magic/walk-break lanes,
total 80 opens / 81 bad-total with skip remaining capped
79, oversize fragment dropped with follower recovery,
unknown-base and bad-checksum census-only pass-through,
ack queueing before every framing check, reliable 0x40
variants; segment assembly exact emitted frame bytes and
header, duplicate/batched-duplicate drops, overwrite
counted with the destroyed bundle never emitted, shrunk
cap drop plus shipped 75840 cap arithmetic (max wire
buffered 75836, drops == 0), owner conflicts == 2 and
unbound continuations == 3 exact; desync events counted
once across overwrite/oversize/inflate-error, standalone
inflate error does not desync, size-0 and over-announce
refusals with stream kept in sync, failed retransmit
swallowed but same-fid different-payload expands, wire-
driven dedup eviction == 76 with evicted retransmit
counted, failed-set and skip-set evictions exact; ack
retained set/order/drop count exact (904..4999 retained,
903 dropped, second drain empty); close retained-state
snapshot pinned as-is (open segment/dedup/failed/ack/
census survive, double-close idempotent, expander and
drain still work after close, post-close handshake/send/
recv refuse by name). All patched globals (XXClient,
hydrogen.keygen, secretbox pair) are saved and restored,
with the restore itself verified.

Residuals pinned as-is, not endorsed: close() clears only
kx/session_id; a C-prefixed garbage cipher decrypts (stub)
to reversed garbage and reaches the expander, so decrypt
failure coverage is prefix-only by construction; partial
sendto return values are ignored by _send; the shipped
segment byte cap cannot bite on wire-shaped input (start
payload seeds the buffer unchecked and continuations are
948-capped, max 75836 < 75840).

Run: python3 tests/test_transport_346_residual.py
"""
import ast
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import session as session_mod  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    PLAYER_CTX, frame_checksum)
from nwn_dm_mcp.session import NWNSession, SessionError  # noqa: E402

CHECKS = [0]
EXPECTED_CHECKS = 600
EXPECTED_TESTS = 18

SERVER = ("127.0.0.1", 51220)
FOREIGN = ("127.0.0.1", 9999)
SID = b"\x01\x02\x03\x04"
RX_KEY = b"r" * 32
TX_KEY = b"t" * 32


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (label, got, want))


def refuses(exc, needle, fn, *args, **kw):
    CHECKS[0] += 1
    try:
        fn(*args, **kw)
    except exc as e:
        if needle not in str(e):
            raise AssertionError(
                "refusal reason %r lacks %r" % (str(e), needle))
        return str(e)
    raise AssertionError("accepted %r %r" % (args, kw))


# Crypto stubbed (libhydrogen is a rig dependency, as in
# neighbouring residual tests): transport logic is the
# subject here, not the kx/secretbox primitives. The stubs
# record every call so msg_id/ctx/key binding is pinned,
# and every patched global is saved for restore (#699
# class 3: the old file leaked all four, including the
# shared hydrogen module object).
CRYPTO_CALLS = []
KX_CALLS = []
KEYGEN_CALLS = [0]
_SAVED = {}


class FakeXXClient:
    def __init__(self, pk, sk, psk=None):
        KX_CALLS.append((pk, sk, psk))
        self.session = None

    def packet1(self):
        return b"P1" * 16

    def finish(self, packet2):
        check_eq(len(packet2), 80,
                 "stub finish packet2 length exact")
        KX_CALLS.append(("finish", packet2))
        self.session = (RX_KEY, TX_KEY)
        return b"P3" * 24


def _fake_keygen():
    KEYGEN_CALLS[0] += 1
    return (b"pk" * 16, b"sk" * 16)


def _fake_encrypt(plain, msg_id, ctx, key):
    CRYPTO_CALLS.append(("enc", msg_id, ctx, key, bytes(plain)))
    return b"C" + bytes(plain)[::-1]


def _fake_decrypt(cipher, msg_id, ctx, key):
    CRYPTO_CALLS.append(("dec", msg_id, ctx, key, bytes(cipher)))
    return cipher[1:][::-1] if cipher[:1] == b"C" else None


def install_stubs():
    _SAVED["XXClient"] = session_mod.XXClient
    _SAVED["keygen"] = session_mod.hydrogen.keygen
    _SAVED["enc"] = session_mod.secretbox_encrypt
    _SAVED["dec"] = session_mod.secretbox_decrypt
    session_mod.XXClient = FakeXXClient
    session_mod.hydrogen.keygen = _fake_keygen
    session_mod.secretbox_encrypt = _fake_encrypt
    session_mod.secretbox_decrypt = _fake_decrypt


def restore_stubs():
    session_mod.XXClient = _SAVED["XXClient"]
    session_mod.hydrogen.keygen = _SAVED["keygen"]
    session_mod.secretbox_encrypt = _SAVED["enc"]
    session_mod.secretbox_decrypt = _SAVED["dec"]


install_stubs()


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


def server_frames(comp, fid, bundle, start_type=0x0F,
                  cont_type=0x08):
    seg = comp.compress(bundle) + comp.flush(zlib.Z_SYNC_FLUSH)
    data = struct.pack("<I", len(bundle)) + seg
    chunks = [data[i:i + 948]
              for i in range(0, len(data), 948)]
    return [make_frame(fid + i,
                       start_type if i == 0 else cont_type,
                       len(chunks) if i == 0 else 0, chunk)
            for i, chunk in enumerate(chunks)]


def zeroed(frame):
    return b"\x00" * 7 + frame[7:]


def expected_emit(start_frame, bundle):
    hdr = bytearray(start_frame[:12])
    hdr[0] = 0x4D
    hdr[7] = 0x4A if hdr[7] & 0x40 else 0x0A
    hdr[8:10] = (1).to_bytes(2, "big")
    hdr[10:12] = len(bundle).to_bytes(2, "big")
    frame = bytes(hdr) + bundle
    csum = frame_checksum(frame)
    return frame[:1] + csum.to_bytes(2, "big") + frame[3:]


def standalone_frame(fid, bundle, ftype=0x0E):
    solo = zlib.compressobj(9, zlib.DEFLATED, 15)
    seg = solo.compress(bundle) + solo.flush(zlib.Z_FINISH)
    return make_frame(fid, ftype, 1,
                      struct.pack("<I", len(bundle)) + seg)


class FakeSock:
    """Scriptable socket: auto-replies BNK2/BNK4 by default;
    with auto=False the test pre-scripts queue exactly
    (silent, duplicated, reordered, truncated replies)."""

    def __init__(self, server_session_id=SID, auto=True):
        self.queue = []
        self.sent = []
        self.timeout = 5.0
        self.timeout_log = []
        self.recv_sizes = []
        self.server_session_id = server_session_id
        self.auto = auto
        self.send_return = None
        self.closed = False
        self.close_raises = False

    def bind(self, addr):
        pass

    def settimeout(self, value):
        self.timeout = value
        self.timeout_log.append(value)

    def gettimeout(self):
        return self.timeout

    def getsockname(self):
        return ("127.0.0.1", 40000)

    def close(self):
        self.closed = True
        if self.close_raises:
            raise OSError("fake close failure")

    def sendto(self, data, addr):
        self.sent.append((bytes(data), addr))
        if self.auto:
            if data[:4] == b"BNK1":
                self.queue.append((b"BNK2" + b"S" * 80, SERVER))
            elif data[:4] == b"BNK3":
                self.queue.append(
                    (b"BNK4" + self.server_session_id, SERVER))
        return len(data) if self.send_return is None \
            else self.send_return

    def recvfrom(self, size):
        self.recv_sizes.append(size)
        if not self.queue:
            raise TimeoutError("fake socket empty")
        return self.queue.pop(0)


def fake_session(auto=True):
    sess = NWNSession("127.0.0.1", 51220)
    sess.sock.close()
    sess.sock = FakeSock(auto=auto)
    return sess


COUNTERS = (
    "z_messages", "z_errors", "z_orphans", "z_dedup_hits",
    "z_swallowed", "z_skip_leftover", "z_bad_checksum_frames",
    "z_unknown_base_frames", "z_oversize_fragments",
    "z_bad_total_frames", "z_short_compressed_frames",
    "z_segment_overwrites", "z_segment_oversize_drops",
    "z_batched_continuation_duplicates",
    "z_unbound_continuations",
    "z_continuation_owner_conflicts", "z_desync_events",
    "z_desynced_segments_refused", "z_failed_segments",
    "z_failed_retransmits", "z_dedup_evictions",
    "z_dedup_fid_reuse", "z_dedup_evicted_retransmits",
    "z_ack_pending_dropped", "z_ack_fids_noted",
    "z_rx_source_overflow", "z_rx_foreign_source",
    "z_rx_bad_type", "z_rx_session_mismatch",
    "z_rx_decrypt_failures", "z_empty_bundles_refused",
    "z_dg_buffers", "z_dg_non_magic_buffers",
    "z_dg_walk_breaks", "z_dg_remainder_bytes")


def snapshot(sess):
    return {name: getattr(sess, name) for name in COUNTERS}


def test_self_check():
    tree = ast.parse(open(os.path.abspath(__file__)).read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check_eq(len(asserts), 0, "zero bare asserts in file")
    before = CHECKS[0]
    raised = False
    try:
        check(False, "negative control")
    except AssertionError:
        raised = True
    check(raised, "check() negative control raises")
    check_eq(CHECKS[0], before + 2,
             "negative control counted exactly")
    check_eq(session_mod.MAX_Z_SEGMENT_FRAMES, 80,
             "segment frame cap exact")
    check_eq(session_mod.MAX_Z_SEGMENT_BYTES, 75840,
             "segment byte cap exact 80*948")
    check_eq(session_mod.MAX_Z_ACK_PENDING, 4096,
             "ack pending cap exact")
    check_eq(session_mod.MAX_PLAINTEXT_BYTES, 65466,
             "plaintext cap exact 65507-1-4-36")
    check_eq(session_mod.MAX_Z_BUNDLE_BYTES, 0xFFFF,
             "bundle cap exact")
    check_eq(session_mod._KNOWN_FRAME_BASES,
             frozenset((0x08, 0x0A, 0x0E, 0x0F, 0x10)),
             "known frame bases exact")
    check_eq(PLAYER_CTX, b"player\x00\x00", "player ctx exact")


def test_constructor():
    host_needle = "host must be a non-empty hostname or IP"
    for host in ("", None, 123, " 127.0.0.1", "127.0.0.1 ",
                 "local host", " \t"):
        refuses(ValueError, host_needle,
                NWNSession, host, 51220, 5.0)
    for port in (True, 51220.0, "51220", 0, 65536, -1):
        refuses(ValueError, "port must be an int in 1..65535",
                NWNSession, "127.0.0.1", port, 5.0)
    for timeout in (None, float("nan"), float("inf"), -1.0,
                    True, "5", 0, 0.0):
        refuses(ValueError,
                "timeout must be a finite positive",
                NWNSession, "127.0.0.1", 51220, timeout)
    for port in (1, 65535):
        sess = NWNSession("127.0.0.1", port, 5)
        check_eq(sess.addr, ("127.0.0.1", port),
                 "boundary port accepted exact addr")
        check_eq(sess._timeout, 5.0, "int timeout coerced")
        check_eq(sess.kx, None, "fresh kx None")
        check_eq(sess.session_id, None, "fresh session id None")
        sess.close()
    # Unresolvable host: resolver stubbed, restored after.
    real_ghbn = session_mod.socket.gethostbyname

    def boom(host):
        raise OSError("no such host")

    session_mod.socket.gethostbyname = boom
    try:
        refuses(ValueError, "host does not resolve",
                NWNSession, "no-such-host.invalid", 51220, 5.0)
    finally:
        session_mod.socket.gethostbyname = real_ghbn
    check(session_mod.socket.gethostbyname is real_ghbn,
          "resolver stub restored")
    # Bind failure closes the just-created socket.
    made = []

    class BindFailSock:
        def __init__(self):
            self.closed = False
            made.append(self)

        def bind(self, addr):
            raise OSError("bind refused")

        def settimeout(self, value):
            pass

        def close(self):
            self.closed = True

    class FakeSocketModule:
        AF_INET = session_mod.socket.AF_INET
        SOCK_DGRAM = session_mod.socket.SOCK_DGRAM
        gethostbyname = staticmethod(real_ghbn)

        @staticmethod
        def socket(family, kind):
            return BindFailSock()

    real_socket = session_mod.socket
    session_mod.socket = FakeSocketModule
    try:
        refuses(OSError, "bind refused",
                NWNSession, "127.0.0.1", 51220, 5.0)
    finally:
        session_mod.socket = real_socket
    check_eq(len(made), 1, "one socket created on bind leg")
    check(made[0].closed, "bind failure closed socket")
    check(session_mod.socket is real_socket,
          "socket module restored")


def test_handshake_exact():
    del KX_CALLS[:]
    keygens = KEYGEN_CALLS[0]
    sess = fake_session()
    sess.sock.queue.append((b"BNK2" + b"\x00" * 80, FOREIGN))
    result = sess.handshake()
    check_eq(result, (RX_KEY, TX_KEY),
             "handshake returns kx.session exact")
    check_eq(sess.session_id, SID, "session id exact")
    check_eq(sess.sock.sent,
             [(b"BNK1" + b"P1" * 16, SERVER),
              (b"BNK3" + b"P3" * 24, SERVER)],
             "handshake sent bytes/addrs exact")
    check_eq(KX_CALLS,
             [(b"pk" * 16, b"sk" * 16, None),
              ("finish", b"S" * 80)],
             "kx constructed/finished with exact args")
    check_eq(KEYGEN_CALLS[0], keygens + 1,
             "keygen called exactly once")
    check_eq(sess.z_rx_foreign_source, 1,
             "foreign BNK2 discarded counted exact")
    check_eq(sess.sock.recv_sizes, [65535, 65535, 65535],
             "recv size pinned on every datagram")
    # Re-handshake resets z state exactly.
    sess.z_messages = 7
    sess._zseen[55] = (1, 2)
    sess._expand_compressed(make_frame(200, 0x0A, 1, b"abcd"))
    sess.handshake()
    check_eq(sess.z_messages, 0, "re-handshake resets counters")
    check_eq(sess._zseen, {}, "re-handshake resets dedup")
    check_eq(sess.drain_ack_fids(), [],
             "re-handshake resets ack pending")
    check_eq(sess.session_id, SID, "re-handshake session id")
    sess.close()
    check_eq(sess.kx, None, "close clears kx")
    check_eq(sess.session_id, None, "close clears session id")
    check(sess.sock.closed, "close closed socket")
    refuses(SessionError, "transport is closed", sess.handshake)
    refuses(SessionError, "transport is closed",
            sess.send_plaintext, b"x")
    refuses(SessionError, "transport is closed",
            sess.recv_plaintext)


def test_handshake_refusals():
    # Wrong magic / short / long BNK2, duplicate BNK2 where
    # BNK4 is due, short/long BNK4, zero session id: each
    # refused by name with the received length, no stale
    # kx/session pairing, sent queue exact.
    legs = (
        ([(b"XXXX" + b"\x00" * 80, SERVER)],
         "unexpected handshake reply (84 B, want BNK2/84)", 1),
        ([(b"BNK2" + b"S" * 79, SERVER)],
         "unexpected handshake reply (83 B, want BNK2/84)", 1),
        ([(b"BNK2" + b"S" * 81, SERVER)],
         "unexpected handshake reply (85 B, want BNK2/84)", 1),
        ([(b"BNK2" + b"S" * 80, SERVER),
          (b"BNK2" + b"S" * 80, SERVER)],
         "unexpected handshake reply (84 B, want BNK4/8)", 2),
        ([(b"BNK2" + b"S" * 80, SERVER),
          (b"BNK4" + SID[:3], SERVER)],
         "unexpected handshake reply (7 B, want BNK4/8)", 2),
        ([(b"BNK2" + b"S" * 80, SERVER),
          (b"BNK4" + SID + b"x", SERVER)],
         "unexpected handshake reply (9 B, want BNK4/8)", 2),
        ([(b"BNK2" + b"S" * 80, SERVER),
          (b"BNK4" + b"\x00" * 4, SERVER)],
         "server minted a zero session id", 2),
    )
    for queue, needle, sent_count in legs:
        sess = fake_session(auto=False)
        sess.sock.queue.extend(queue)
        refuses(SessionError, needle, sess.handshake)
        check_eq(sess.kx, None, "refused handshake kx None")
        check_eq(sess.session_id, None,
                 "refused handshake session id None")
        check_eq(len(sess.sock.sent), sent_count,
                 "refused handshake sent count exact")
        check_eq(sess.sock.queue, [],
                 "refused handshake consumed script exact")
        sess.close()
    # Foreign BNK4 discarded, real one wins.
    sess = fake_session(auto=False)
    sess.sock.queue.extend([
        (b"BNK2" + b"S" * 80, SERVER),
        (b"BNK4" + b"\x09" * 4, FOREIGN),
        (b"BNK4" + SID, SERVER)])
    sess.handshake()
    check_eq(sess.session_id, SID, "foreign BNK4 ignored exact")
    check_eq(sess.z_rx_foreign_source, 1,
             "foreign BNK4 counted exact")
    sess.close()
    # Silent server: TimeoutError propagates, state clean.
    sess = fake_session(auto=False)
    refuses(TimeoutError, "fake socket empty", sess.handshake)
    check_eq(sess.kx, None, "silent handshake kx None")
    check_eq(sess.session_id, None, "silent session id None")
    check_eq(sess.sock.sent,
             [(b"BNK1" + b"P1" * 16, SERVER)],
             "silent handshake sent BNK1 only")
    sess.close()
    # Exactly 64 foreign datagrams tolerated; the 65th
    # raises and the valid datagram behind it is unconsumed.
    sess = fake_session(auto=False)
    sess.sock.queue.extend(
        [(b"BNK2" + b"\x00" * 80, FOREIGN)] * 64)
    sess.sock.queue.extend([
        (b"BNK2" + b"S" * 80, SERVER),
        (b"BNK4" + SID, SERVER)])
    sess.handshake()
    check_eq(sess.z_rx_foreign_source, 64,
             "64 foreign tolerated exact")
    check_eq(sess.session_id, SID, "handshake after 64 foreign")
    sess.close()
    sess = fake_session(auto=False)
    sess.sock.queue.extend(
        [(b"BNK2" + b"\x00" * 80, FOREIGN)] * 65)
    sess.sock.queue.append((b"BNK2" + b"S" * 80, SERVER))
    refuses(SessionError,
            "more than 64 foreign-source datagrams",
            sess.handshake)
    check_eq(sess.z_rx_foreign_source, 65,
             "65th foreign counted exact")
    check_eq(sess.sock.queue,
             [(b"BNK2" + b"S" * 80, SERVER)],
             "valid datagram behind flood unconsumed")
    check_eq(sess.kx, None, "flood refusal kx None")
    sess.close()
    # Failed re-handshake destroys prior state
    # (reset-before-validate pinned as-is).
    sess = fake_session()
    sess.handshake()
    sess.z_messages = 9
    sess._zseen[77] = (3, 4)
    sess._expand_compressed(make_frame(201, 0x0A, 1, b"abcd"))
    sess.sock.auto = False
    sess.sock.queue.append((b"XXXX" + b"\x00" * 80, SERVER))
    refuses(SessionError, "want BNK2/84", sess.handshake)
    check_eq(sess.kx, None, "failed re-handshake kx destroyed")
    check_eq(sess.session_id, None,
             "failed re-handshake session id destroyed")
    check_eq(sess.z_messages, 0,
             "failed re-handshake census reset")
    check_eq(sess._zseen, {}, "failed re-handshake dedup reset")
    check_eq(sess.drain_ack_fids(), [],
             "failed re-handshake ack reset")
    sess.close()
    # Partial sendto return ignored as-is.
    sess = fake_session()
    sess.sock.send_return = 1
    sess.handshake()
    check_eq(sess.session_id, SID,
             "partial send return ignored pinned as-is")
    sess.close()


def test_send_contracts():
    sess = fake_session()
    refuses(SessionError,
            "send_plaintext before handshake completed",
            sess.send_plaintext, b"early")
    refuses(SessionError,
            "recv_plaintext before handshake completed",
            sess.recv_plaintext)
    check_eq(sess.sock.sent, [],
             "pre-handshake refusals sent nothing")
    sess.handshake()
    sent_after_hs = list(sess.sock.sent)
    for bad, tname in (("text", "str"), (None, "NoneType"),
                       (7, "int"), ([1, 2], "list")):
        refuses(ValueError, "plain must be bytes, got " + tname,
                sess.send_plaintext, bad)
    refuses(ValueError,
            "plain is 65467 B, past the 65466 B",
            sess.send_plaintext, b"x" * 65467)
    refuses(ValueError, "past the 65466 B single-datagram cap",
            sess.send_plaintext, b"x" * 70000)
    check_eq(sess.sock.sent, sent_after_hs,
             "refused sends queued nothing exact")
    del CRYPTO_CALLS[:]
    sess.send_plaintext(b"hello")
    check_eq(sess.sock.sent[-1],
             (b"\x49" + SID + b"C" + b"olleh", SERVER),
             "send exact bytes and address")
    check_eq(CRYPTO_CALLS,
             [("enc", 0, PLAYER_CTX, TX_KEY, b"hello")],
             "encrypt pinned msg_id/ctx/tx key exact")
    sess.send_plaintext(bytearray(b"ab"))
    check_eq(sess.sock.sent[-1][0],
             b"\x49" + SID + b"C" + b"ba",
             "bytearray send exact bytes")
    sess.send_plaintext(memoryview(b"cd"))
    check_eq(sess.sock.sent[-1][0],
             b"\x49" + SID + b"C" + b"dc",
             "memoryview send exact bytes")
    sess.send_plaintext(b"")
    check_eq(sess.sock.sent[-1][0], b"\x49" + SID + b"C",
             "empty plaintext send exact bytes")
    big = bytes(range(256)) * 255 + b"z" * 186
    check_eq(len(big), 65466, "boundary payload length exact")
    sess.send_plaintext(big)
    check_eq(sess.sock.sent[-1][0],
             b"\x49" + SID + b"C" + big[::-1],
             "65466 boundary send exact bytes")
    check_eq(CRYPTO_CALLS[-1],
             ("enc", 0, PLAYER_CTX, TX_KEY, big),
             "boundary encrypt call exact")
    sess.close()


def test_recv_contracts():
    sess = fake_session()
    sess.handshake()
    plain = make_frame(9, 0x0A, 1,
                       b"P\x09\x01\x0a\x00\x00\x00hey\x00")
    cipher = b"C" + plain[::-1]
    good = b"\x49" + SID + cipher
    # Bad timeouts refuse by name, queue/timeout untouched.
    for bad_timeout in (float("nan"), float("inf"), -1.0,
                        True, "1"):
        sess.sock.queue.append((good, SERVER))
        refuses(ValueError,
                "timeout must be a finite non-negative",
                sess.recv_plaintext, timeout=bad_timeout)
        check_eq(sess.sock.queue, [(good, SERVER)],
                 "bad timeout left queue untouched")
        check_eq(sess.sock.timeout, 5.0,
                 "bad timeout left socket timeout untouched")
        sess.sock.queue.clear()
    # Malformed family: exact counter, reason, example.
    legs = (
        (b"", "z_rx_bad_type", "malformed datagram (0 B)"),
        (b"\x49\x01\x02", "z_rx_bad_type",
         "malformed datagram (3 B)"),
        (b"\x48" + SID + cipher, "z_rx_bad_type",
         "malformed datagram (%d B)" % (5 + len(cipher))),
        (b"\x49\x09\x09\x09\x09" + cipher,
         "z_rx_session_mismatch", "session id mismatch"),
        (b"\x49" + SID + b"\x00" * 60,
         "z_rx_decrypt_failures", "decrypt failure"),
    )
    for data, counter, needle in legs:
        before = snapshot(sess)
        examples = len(sess.z_rx_examples)
        sess.sock.queue.append((data, SERVER))
        refuses(SessionError, needle, sess.recv_plaintext,
                timeout=0.5)
        after = snapshot(sess)
        for name in COUNTERS:
            want = before[name] + (
                1 if name in (counter, "z_dg_buffers")
                else 0)
            if name == "z_dg_buffers":
                want = before[name]
            check_eq(after[name], want,
                     "malformed leg counter delta " + name)
        check_eq(len(sess.z_rx_examples), examples + 1,
                 "malformed leg example recorded")
        check_eq(sess.sock.timeout, 5.0,
                 "timeout restored after refusal")
        check_eq(sess.sock.timeout_log[-2:], [0.5, 5.0],
                 "timeout set/restore sequence exact")
    # C-prefixed garbage decrypts (stub) to reversed garbage
    # and reaches the expander verbatim: decrypt-failure
    # coverage is prefix-only, pinned as-is.
    garbage_plain = b"garbage-plain-bytes!"
    sess.sock.queue.append(
        (b"\x49" + SID + b"C" + garbage_plain[::-1], SERVER))
    out = sess.recv_plaintext()
    check_eq(out, garbage_plain,
             "garbage cipher reaches expander verbatim")
    check_eq(sess.z_dg_non_magic_buffers, 1,
             "garbage counted non-magic exact")
    # Foreign discarded, valid delivered, decrypt args exact,
    # timeout=0 accepted and restored.
    del CRYPTO_CALLS[:]
    sess.sock.queue.append((good, FOREIGN))
    sess.sock.queue.append((good, SERVER))
    check_eq(sess.recv_plaintext(timeout=0), plain,
             "recv exact plain after foreign discard")
    check_eq(sess.sock.timeout_log[-2:], [0.0, 5.0],
             "recv timeout=0 set/restore exact")
    check_eq(sess.z_rx_foreign_source, 1,
             "foreign recv counted exact")
    check_eq(CRYPTO_CALLS,
             [("dec", 0, PLAYER_CTX, RX_KEY, cipher)],
             "decrypt pinned msg_id/ctx/rx key exact")
    # Timeout restored when _recv itself raises.
    refuses(TimeoutError, "fake socket empty",
            sess.recv_plaintext, timeout=0.25)
    check_eq(sess.sock.timeout, 5.0,
             "timeout restored after recv raise")
    check_eq(sess.sock.timeout_log[-2:], [0.25, 5.0],
             "recv-raise timeout sequence exact")
    sess.close()


def test_recv_source_census():
    sess = fake_session()
    sess.handshake()
    plain = make_frame(9, 0x0A, 1,
                       b"P\x09\x01\x0a\x00\x00\x00hey\x00")
    good = b"\x49" + SID + b"C" + plain[::-1]
    sess.sock.queue.append((good, FOREIGN))
    sess.sock.queue.append((good, SERVER))
    check_eq(sess.recv_plaintext(), plain, "census warmup recv")
    for i in range(20):
        sess.sock.queue.append(
            (good, ("127.0.0.1", 20000 + i)))
    sess.sock.queue.append((good, SERVER))
    check_eq(sess.recv_plaintext(), plain,
             "recv after source flood exact")
    check_eq(sess.z_rx_source_overflow, 6,
             "source overflow exact 20-14")
    check_eq(sess.z_rx_foreign_source, 21,
             "foreign source exact 1+20")
    check_eq(len(sess.z_rx_sources), 16,
             "source census capped at 16 exact")
    check_eq(sess.z_rx_sources["127.0.0.1:51220"], 4,
             "server source count exact")
    check_eq(sess.z_rx_sources["127.0.0.1:9999"], 1,
             "foreign source count exact")
    for i in range(14):
        check_eq(sess.z_rx_sources["127.0.0.1:%d"
                                   % (20000 + i)], 1,
                 "fitted fresh source exact")
    for i in range(14, 20):
        check("127.0.0.1:%d" % (20000 + i)
              not in sess.z_rx_sources,
              "overflowed source absent exact")
    sess.close()


def test_expander_framing():
    sess = NWNSession("127.0.0.1", 51220)
    try:
        refuses(ValueError, "buf must be bytes, got NoneType",
                sess._expand_compressed, None)
        refuses(ValueError, "buf must be bytes, got str",
                sess._expand_compressed, "text")
        # Non-magic and under-12 buffers verbatim + census.
        echo = session_mod.ECHO_SIGNATURE
        buf = b"hello" + echo + b"world!"
        check_eq(sess._expand_compressed(buf), buf,
                 "non-magic buffer verbatim exact")
        check_eq(sess.z_dg_non_magic_buffers, 1,
                 "non-magic counted exact")
        check_eq(sess.z_dg_non_magic_bytes, len(buf),
                 "non-magic bytes exact")
        check_eq(sess.z_dg_non_magic_echo_signatures, 1,
                 "non-magic echo signature exact")
        check_eq(sess._expand_compressed(b"\x4d\x00\x01"),
                 b"\x4d\x00\x01", "under-12 buffer verbatim")
        check_eq(sess.z_dg_non_magic_buffers, 2,
                 "under-12 counted non-magic exact")
        check_eq(sess._expand_compressed(bytearray(buf)), buf,
                 "bytearray buffer accepted verbatim")
        # Walk breaks: bad magic tail, plen overrun, short
        # tail; remainder verbatim, example exact.
        good = make_frame(9, 0x0A, 1, b"abcd")
        tail = b"XYZ-not-a-frame"
        check_eq(sess._expand_compressed(good + tail),
                 good + tail, "bad-magic tail verbatim exact")
        check_eq(sess.z_dg_walk_breaks, 1,
                 "bad-magic walk break exact")
        check_eq(sess.z_dg_remainder_bytes, len(tail),
                 "bad-magic remainder exact")
        check_eq(sess.z_dg_break_examples[-1]["reason"],
                 "bad_frame_magic", "break reason exact")
        overrun = make_frame(10, 0x0A, 1, b"abcd", lenf=500)
        check_eq(sess._expand_compressed(overrun), overrun,
                 "plen overrun verbatim exact")
        check_eq(sess.z_dg_walk_breaks, 2,
                 "plen overrun break exact")
        check_eq(sess.z_dg_break_examples[-1]["reason"],
                 "plen_overrun", "overrun reason exact")
        check_eq(sess._expand_compressed(good + b"12345"),
                 good + b"12345", "short tail verbatim exact")
        check_eq(sess.z_dg_walk_breaks, 3, "short tail break")
        check_eq(sess.z_dg_break_examples[-1]["reason"],
                 "short_tail", "short tail reason exact")
        # Bad totals exact, skip remaining capped at 79.
        out = sess._expand_compressed(
            make_frame(20, 0x0F, 0, b"\x40\x00\x00\x00xxxx"))
        check_eq(out, b"", "total 0 emits nothing exact")
        check_eq(sess.z_bad_total_frames, 1, "total 0 counted")
        out = sess._expand_compressed(
            make_frame(21, 0x0F, 81, b"\x40\x00\x00\x00xxxx"))
        check_eq(out, b"", "total 81 emits nothing exact")
        check_eq(sess.z_bad_total_frames, 2, "total 81 counted")
        check_eq(sess._zskips[-1]["remaining"], 79,
                 "total 81 skip remaining capped 79 exact")
        check_eq(sess._zskips[-1]["total"], 80,
                 "total 81 skip total capped 80 exact")
        out = sess._expand_compressed(make_frame(
            22, 0x0F, 65535, b"\x40\x00\x00\x00xxxx"))
        check_eq(out, b"", "total 65535 emits nothing")
        check_eq(sess.z_bad_total_frames, 3,
                 "total 65535 counted exact")
        check_eq(sess.z_messages, 0, "bad totals no messages")
        # Total 80 opens with 79 frags owed.
        out = sess._expand_compressed(make_frame(
            23, 0x0F, 80, struct.pack("<I", 100) + b"x" * 20))
        check_eq(out, b"", "total 80 start held exact")
        check_eq(sess._zfrags, 79, "total 80 frags owed exact")
        check(sess._zseg is not None, "total 80 segment open")
        check_eq(sess.z_bad_total_frames, 3,
                 "total 80 not bad-total exact")
    finally:
        sess.close()
    # Oversize fragment dropped, follower recovers; short
    # frames; unknown base; bad checksum census-only.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        big = make_frame(12, 0x0F, 1,
                         b"\x40\x00\x00\x00" + b"x" * 2000,
                         lenf=2004)
        follower = make_frame(13, 0x0A, 1, b"abcd")
        check_eq(sess._expand_compressed(big + follower),
                 follower,
                 "oversize dropped follower exact")
        check_eq(sess.z_oversize_fragments, 1,
                 "oversize counted exact")
        check_eq(sess.z_messages, 0, "oversize no message")
        out = sess._expand_compressed(
            make_frame(14, 0x0F, 1, b"\x40\x00"))
        check_eq(out, b"", "short start emits nothing")
        check_eq(sess.z_short_compressed_frames, 1,
                 "short start counted exact")
        out = sess._expand_compressed(
            make_frame(15, 0x0E, 1, b"\x40"))
        check_eq(out, b"", "short standalone emits nothing")
        check_eq(sess.z_short_compressed_frames, 2,
                 "short standalone counted exact")
        for fid, ftype in ((16, 0x07), (17, 0x47), (18, 0x00)):
            unknown = make_frame(fid, ftype, 1, b"abcd")
            check_eq(sess._expand_compressed(unknown), unknown,
                     "unknown base verbatim exact")
        check_eq(sess.z_unknown_base_frames, 3,
                 "unknown bases counted exact")
        bad_csum = bytearray(make_frame(19, 0x0A, 1, b"abcd"))
        bad_csum[1] ^= 0xFF
        check_eq(sess._expand_compressed(bytes(bad_csum)),
                 bytes(bad_csum),
                 "bad checksum pass-through exact")
        check_eq(sess.z_bad_checksum_frames, 1,
                 "bad checksum counted exact")
        # Ack queueing happens before every framing check:
        # oversize, follower, short, unknown, bad-checksum
        # fids all queued in order.
        check_eq(sess.drain_ack_fids(),
                 [12, 13, 14, 15, 16, 17, 18, 19],
                 "ack queued before framing checks exact")
        check_eq(sess.drain_ack_fids(), [],
                 "second drain empty exact")
    finally:
        sess.close()


def test_reliable_variants():
    bundle = bundle_bytes(b"Rel")
    sess = NWNSession("127.0.0.1", 51220)
    try:
        frame = standalone_frame(30, bundle, ftype=0x4E)
        check_eq(sess._expand_compressed(frame),
                 expected_emit(frame, bundle),
                 "0x4E standalone emit exact 0x4A header")
        check_eq(sess.z_messages, 1, "0x4E message exact")
        for fid, ftype in ((31, 0x4A), (32, 0x50),
                           (33, 0x10)):
            data = make_frame(fid, ftype, 1, b"abcd")
            check_eq(sess._expand_compressed(data), data,
                     "data/control variant verbatim exact")
        check_eq(sess.z_unknown_base_frames, 0,
                 "reliable variants known bases exact")
    finally:
        sess.close()
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 40, bundle,
                           start_type=0x4F, cont_type=0x48)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = b""
        for fr in frames:
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(frames[0], bundle),
                 "0x4F/0x48 segment emit exact")
        check_eq(sess.z_messages, 1, "reliable segment exact")
        check_eq(sess.z_errors, 0, "reliable segment no error")
    finally:
        sess.close()


def test_segment_assembly():
    bundle = bundle_bytes()
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 20, bundle)
    check(len(frames) >= 3, "fixture segment multi-frame")
    sess = NWNSession("127.0.0.1", 51220)
    try:
        check_eq(sess._expand_compressed(frames[0]), b"",
                 "start held exact")
        out = b""
        for fr in reversed(frames[1:]):
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(frames[0], bundle),
                 "reversed continuations exact emitted frame")
        check_eq(sess.z_messages, 1, "reversed messages exact")
        check_eq(sess.z_errors, 0, "reversed errors exact")
        check_eq(sess.z_orphans, 0, "reversed orphans exact")
    finally:
        sess.close()
    # Duplicate known-fid continuation dropped exact.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 25, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        sess._expand_compressed(frames[0])
        check_eq(sess._expand_compressed(frames[1]), b"",
                 "first continuation held exact")
        check_eq(sess._expand_compressed(frames[1]), b"",
                 "duplicate continuation dropped exact")
        out = b""
        for fr in frames[2:]:
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(frames[0], bundle),
                 "duplicate continuation emit exact")
        check_eq(sess.z_messages, 1, "duplicate messages exact")
    finally:
        sess.close()
    # Batched (fid=0) continuation duplicate exact.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 30, bundle)
    lead = make_frame(29, 0x0A, 1,
                      b"P\x09\x01\x0a\x00\x00\x00hey\x00")
    sess = NWNSession("127.0.0.1", 51220)
    try:
        check_eq(sess._expand_compressed(frames[0]), b"",
                 "batched leg start held")
        check_eq(sess._expand_compressed(
            lead + zeroed(frames[1])), lead,
            "batched continuation lead only exact")
        check_eq(sess._expand_compressed(
            lead + zeroed(frames[1])), lead,
            "batched duplicate lead only exact")
        check_eq(sess.z_batched_continuation_duplicates, 1,
                 "batched duplicate counted exact")
        check_eq(sess.z_messages, 0, "batched not yet emitted")
        outs = [sess._expand_compressed(lead + zeroed(fr))
                for fr in frames[2:]]
        check_eq(outs[-1],
                 lead + expected_emit(frames[0], bundle),
                 "batched final emit exact")
        for earlier in outs[:-1]:
            check_eq(earlier, lead,
                     "batched intermediate lead exact")
        check_eq(sess.z_messages, 1, "batched messages exact")
    finally:
        sess.close()


def test_overwrite_and_caps():
    bundle = bundle_bytes()
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    first = server_frames(comp, 40, bundle)
    second = server_frames(comp, 50, bundle_bytes(b"Second"))
    sess = NWNSession("127.0.0.1", 51220)
    try:
        sess._expand_compressed(first[0])
        out = b""
        for fr in second:
            out += sess._expand_compressed(fr)
        check_eq(out, b"",
                 "overwritten and desynced emit nothing exact")
        check_eq(sess.z_segment_overwrites, 1,
                 "overwrite counted exact")
        check(sess.z_stream_desynced, "overwrite desyncs")
        check_eq(sess.z_desync_events, 1,
                 "overwrite desync event exact")
        check_eq(sess.z_desynced_segments_refused, 1,
                 "second segment refused desynced exact")
        check_eq(sess.z_messages, 0,
                 "destroyed bundle never emitted exact")
        check(40 in sess._zfailed,
              "overwritten fid in failed set exact")
        check_eq(sess.z_failed_segments, 2,
                 "failed segments exact overwrite+refused")
    finally:
        sess.close()
    # Shrunk cap drop exact, global restored.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 60, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    old_cap = session_mod.MAX_Z_SEGMENT_BYTES
    session_mod.MAX_Z_SEGMENT_BYTES = 1000
    try:
        sess._expand_compressed(frames[0])
        check_eq(sess._expand_compressed(frames[1]), b"",
                 "cap drop emits nothing exact")
        check_eq(sess.z_segment_oversize_drops, 1,
                 "shrunk cap drop counted exact")
        check_eq(sess._zseg, None, "cap drop clears segment")
        check(sess.z_stream_desynced, "cap drop desyncs")
        check_eq(sess.z_desync_events, 1, "cap desync event")
    finally:
        session_mod.MAX_Z_SEGMENT_BYTES = old_cap
        sess.close()
    check_eq(session_mod.MAX_Z_SEGMENT_BYTES, 75840,
             "segment cap global restored exact")
    # Shipped cap: max wire buffered is 944 + 79*948 =
    # 75836 < 75840, so drops stay 0 even at total 80 with
    # full fragments; pinned as-is.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        start = make_frame(70, 0x0F, 80,
                           struct.pack("<I", 100) + b"x" * 944)
        sess._expand_compressed(start)
        out = b""
        for i in range(79):
            out += sess._expand_compressed(
                make_frame(71 + i, 0x08, 0, b"y" * 948))
        check_eq(out, b"", "full segment inflate fails exact")
        check_eq(sess.z_segment_oversize_drops, 0,
                 "shipped cap never bites exact")
        check_eq(sess.z_errors, 1, "full segment error exact")
        check(sess.z_stream_desynced, "full segment desyncs")
    finally:
        sess.close()


def test_owner_and_unbound():
    bundle = bundle_bytes()
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    a_frames = server_frames(comp, 10, bundle)
    b_frames = server_frames(comp, 11, bundle_bytes(b"Bee"))
    check_eq(len(a_frames), 4, "owner fixture a frames exact")
    check_eq(len(b_frames), 4, "owner fixture b frames exact")
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = b""
        for fr in a_frames:
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(a_frames[0],
                                    bundle_bytes()),
                 "owner a emit exact")
        check_eq(sess._expand_compressed(a_frames[0]), b"",
                 "dedup retransmit start dropped exact")
        check_eq(sess.z_dedup_hits, 1, "dedup hit exact")
        sess._expand_compressed(b_frames[0])
        out = b""
        for fr in b_frames[1:]:
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(b_frames[0],
                                    bundle_bytes(b"Bee")),
                 "owner b emit exact open wins")
        # b continuations 12,13 sit in both the deduped
        # a-range (11..13) and the open b-range; 14 does
        # not. Exact 2.
        check_eq(sess.z_continuation_owner_conflicts, 2,
                 "owner conflicts exact")
        check_eq(sess.z_messages, 2, "owner messages exact")
        check_eq(sess.z_swallowed, 0,
                 "owner leg swallowed none exact")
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
        check_eq(sess._expand_compressed(
            lead + zeroed(nxt[0])), lead,
            "batched start lead only exact")
        orphan = make_frame(70, 0x08, 0, b"foreign-bytes")
        check_eq(sess._expand_compressed(orphan), orphan,
                 "seen-fid continuation orphan verbatim")
        check_eq(sess.z_orphans, 1, "orphan counted exact")
        out = b""
        for fr in nxt[1:]:
            out += sess._expand_compressed(fr)
        # Batched start header is zeroed: emit fid 0.
        check_eq(out, expected_emit(zeroed(nxt[0]), bundle),
                 "unbound emit exact fid0 header")
        check_eq(sess.z_unbound_continuations, 3,
                 "unbound continuations exact len-1")
        check_eq(sess.z_messages, 2, "unbound messages exact")
    finally:
        sess.close()


def test_desync_posture():
    bundle = bundle_bytes()
    sess = NWNSession("127.0.0.1", 51220)
    try:
        corrupt = make_frame(
            90, 0x0F, 1,
            struct.pack("<I", 100) + b"\xff" * 40)
        check_eq(sess._expand_compressed(corrupt), b"",
                 "corrupt persistent emits nothing")
        check_eq(sess.z_errors, 1, "corrupt error exact")
        check(sess.z_stream_desynced, "corrupt desyncs")
        check_eq(sess.z_desync_events, 1, "desync event exact")
        check_eq(sess.z_failed_segments, 1, "failed exact")
        check_eq(sess._expand_compressed(corrupt), b"",
                 "failed retransmit swallowed exact")
        check_eq(sess.z_failed_retransmits, 1,
                 "failed retransmit counted exact")
        check_eq(sess.z_errors, 1,
                 "failed retransmit no new error exact")
        comp = zlib.compressobj(9, zlib.DEFLATED, 15)
        good_frames = server_frames(comp, 95, bundle)
        out = b""
        for fr in good_frames:
            out += sess._expand_compressed(fr)
        check_eq(out, b"", "desynced segment emits nothing")
        check_eq(sess.z_desynced_segments_refused, 1,
                 "desynced refused exact")
        check_eq(sess.z_messages, 0, "desynced no messages")
        # Standalone still expands, exact bytes.
        small = b"P" + bytes([5, 1]) \
            + struct.pack("<I", 10) + b"hey\x00"
        frame = standalone_frame(99, small)
        check_eq(sess._expand_compressed(frame),
                 expected_emit(frame, small),
                 "standalone after desync exact emit")
        check_eq(sess.z_messages, 1, "standalone message exact")
        check_eq(sess.z_desync_events, 1,
                 "desync events still one exact")
    finally:
        sess.close()
    # Standalone inflate error does not desync; same fid
    # with different payload after failure expands.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        corrupt = make_frame(
            90, 0x0E, 1,
            struct.pack("<I", 100) + b"\xff" * 40)
        check_eq(sess._expand_compressed(corrupt), b"",
                 "corrupt standalone emits nothing")
        check_eq(sess.z_errors, 1, "standalone error exact")
        check(not sess.z_stream_desynced,
              "standalone error does not desync exact")
        check_eq(sess.z_desync_events, 0, "no desync event")
        small = b"P" + bytes([5, 1]) \
            + struct.pack("<I", 10) + b"hey\x00"
        frame = standalone_frame(90, small)
        check_eq(sess._expand_compressed(frame),
                 expected_emit(frame, small),
                 "failed fid different payload expands exact")
        check_eq(sess.z_messages, 1, "diff payload message")
        check_eq(sess.z_failed_retransmits, 0,
                 "diff payload not retransmit exact")
    finally:
        sess.close()
    # Desync event counted once across inflate-error,
    # overwrite, and cap-drop sequences.
    sess = NWNSession("127.0.0.1", 51220)
    old_cap = session_mod.MAX_Z_SEGMENT_BYTES
    try:
        corrupt = make_frame(
            90, 0x0F, 1,
            struct.pack("<I", 100) + b"\xff" * 40)
        sess._expand_compressed(corrupt)
        comp = zlib.compressobj(9, zlib.DEFLATED, 15)
        first = server_frames(comp, 100, bundle)
        second = server_frames(comp, 110,
                               bundle_bytes(b"Two"))
        sess._expand_compressed(first[0])
        sess._expand_compressed(second[0])
        check_eq(sess.z_segment_overwrites, 1,
                 "sequence overwrite exact")
        session_mod.MAX_Z_SEGMENT_BYTES = 10
        comp = zlib.compressobj(9, zlib.DEFLATED, 15)
        third = server_frames(comp, 120, bundle)
        sess._expand_compressed(third[0])
        sess._expand_compressed(third[1])
        check_eq(sess.z_segment_oversize_drops, 1,
                 "sequence cap drop exact")
        check_eq(sess.z_desync_events, 1,
                 "desync event once across sequence exact")
    finally:
        session_mod.MAX_Z_SEGMENT_BYTES = old_cap
        sess.close()


def test_size_announcements():
    bundle = bundle_bytes()
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    empty_seg = comp.compress(b"") + comp.flush(
        zlib.Z_SYNC_FLUSH)
    frames = server_frames(comp, 110, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = sess._expand_compressed(make_frame(
            109, 0x0F, 1, struct.pack("<I", 0) + empty_seg))
        check_eq(out, b"", "size-0 emits nothing exact")
        check_eq(sess.z_errors, 1, "size-0 error exact")
        check_eq(sess.z_empty_bundles_refused, 1,
                 "size-0 empty refused exact")
        check_eq(sess.z_messages, 0, "size-0 no message")
        check(not sess.z_stream_desynced,
              "size-0 keeps stream in sync exact")
        out = b""
        for fr in frames:
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(frames[0], bundle),
                 "segment after size-0 exact emit")
        check_eq(sess.z_messages, 1, "after size-0 message")
    finally:
        sess.close()
    # Over-announce past MAX_Z_BUNDLE_BYTES refused, fed/
    # discarded so the stream stays in sync.
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    small_seg = comp.compress(b"tiny") + comp.flush(
        zlib.Z_SYNC_FLUSH)
    frames = server_frames(comp, 130, bundle)
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = sess._expand_compressed(make_frame(
            129, 0x0F, 1,
            struct.pack("<I", 0x10000) + small_seg))
        check_eq(out, b"", "over-announce emits nothing")
        check_eq(sess.z_errors, 1, "over-announce error exact")
        check_eq(sess.z_empty_bundles_refused, 0,
                 "over-announce not empty-refused exact")
        check(not sess.z_stream_desynced,
              "over-announce keeps sync exact")
        out = b""
        for fr in frames:
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(frames[0], bundle),
                 "segment after over-announce exact")
        check_eq(sess.z_messages, 1, "after over-announce msg")
    finally:
        sess.close()


def test_dedup():
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    first = server_frames(comp, 120, bundle_bytes(b"One"))
    reuse = server_frames(comp, 120, bundle_bytes(b"Two"))
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = b""
        for fr in first:
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(first[0],
                                    bundle_bytes(b"One")),
                 "dedup first emit exact")
        out = b""
        for fr in reuse:
            out += sess._expand_compressed(fr)
        check_eq(out, expected_emit(reuse[0],
                                    bundle_bytes(b"Two")),
                 "fid reuse emit exact")
        check_eq(sess.z_dedup_fid_reuse, 1, "fid reuse exact")
        check_eq(sess.z_messages, 2, "reuse messages exact")
        check_eq(sess.z_dedup_hits, 0, "reuse no dedup hit")
    finally:
        sess.close()
    # Wire-driven dedup eviction: 1100 standalone segments
    # against the 1024 cap evict exactly 76; the evicted
    # fid retransmit is counted, not re-expanded.
    small = b"P" + bytes([5, 1]) \
        + struct.pack("<I", 10) + b"hey\x00"
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fid in range(1, 1101):
            sess._expand_compressed(
                standalone_frame(fid, small))
        check_eq(sess.z_messages, 1100, "eviction messages")
        check_eq(sess.z_dedup_evictions, 76,
                 "dedup evictions exact 1100-1024")
        check_eq(len(sess._zseen), 1024,
                 "dedup seen capped exact")
        check(1 not in sess._zseen, "oldest fid evicted exact")
        check(1100 in sess._zseen, "newest fid retained exact")
        out = sess._expand_compressed(
            standalone_frame(1, small))
        check_eq(out, b"", "evicted retransmit swallowed")
        check_eq(sess.z_dedup_evicted_retransmits, 1,
                 "evicted retransmit counted exact")
        check_eq(sess.z_messages, 1100,
                 "evicted retransmit no message exact")
    finally:
        sess.close()
    # Failed-set eviction past 1024 is silent (no counter);
    # the evicted corrupt fid falls into the evicted-
    # retransmit lane on retransmit (hash same, no longer
    # in failed/seen), counted there instead.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fid in range(1, 1031):
            sess._expand_compressed(make_frame(
                fid, 0x0E, 1,
                struct.pack("<I", 100) + b"\xff" * 40))
        check_eq(sess.z_failed_segments, 1030,
                 "failed segments exact")
        check_eq(len(sess._zfailed), 1024,
                 "failed set capped exact")
        check(1 not in sess._zfailed,
              "oldest failed fid evicted exact")
        sess._expand_compressed(make_frame(
            1, 0x0E, 1,
            struct.pack("<I", 100) + b"\xff" * 40))
        check_eq(sess.z_errors, 1030,
                 "evicted failed fid no new error exact")
        check_eq(sess.z_failed_retransmits, 0,
                 "evicted failed not failed-retransmit exact")
        check_eq(sess.z_dedup_evicted_retransmits, 1,
                 "evicted failed hits evicted-retransmit lane")
    finally:
        sess.close()
    # Skip-set eviction past 32 adds remaining to leftover.
    sess = NWNSession("127.0.0.1", 51220)
    try:
        for fid in range(100, 133):
            sess._expand_compressed(make_frame(
                fid, 0x0F, 81, b"\x40\x00\x00\x00xxxx"))
        check_eq(sess.z_bad_total_frames, 33,
                 "skip leg bad totals exact")
        check_eq(len(sess._zskips), 32, "skips capped exact")
        check_eq(sess.z_skip_leftover, 79,
                 "skip leftover exact evicted remaining")
        check_eq(sess._zskips[0]["fid"], 101,
                 "oldest skip evicted exact")
    finally:
        sess.close()


def test_ack_queue():
    sess = NWNSession("127.0.0.1", 51220)
    try:
        frame = make_frame(200, 0x0A, 1, b"abcd")
        for _ in range(5):
            check_eq(sess._expand_compressed(frame), frame,
                     "duplicate ack frame verbatim exact")
        check_eq(sess.drain_ack_fids(), [200],
                 "duplicate ack queued once exact")
        check_eq(sess.z_ack_fids_noted, 1,
                 "ack noted once exact")
        # fid 0 never queued.
        sess._expand_compressed(make_frame(0, 0x0A, 1, b"abcd"))
        check_eq(sess.drain_ack_fids(), [],
                 "fid0 ack never queued exact")
        for fid in range(1, 5000):
            sess._expand_compressed(
                make_frame(fid, 0x0A, 1, b"abcd"))
        pending = sess.drain_ack_fids()
        check_eq(pending, list(range(904, 5000)),
                 "ack retained set/order exact 904..4999")
        check_eq(len(pending), 4096, "ack retained cap exact")
        check_eq(sess.z_ack_pending_dropped, 903,
                 "ack dropped exact 4999-4096")
        check_eq(sess.z_ack_fids_noted, 5000,
                 "ack noted exact 1+4999")
        check_eq(sess.drain_ack_fids(), [],
                 "second drain empty exact")
    finally:
        sess.close()


def test_close_matrix():
    sess = fake_session()
    sess.handshake()
    bundle = bundle_bytes()
    comp = zlib.compressobj(9, zlib.DEFLATED, 15)
    frames = server_frames(comp, 40, bundle)
    sess._expand_compressed(frames[0])  # open segment
    sess._expand_compressed(make_frame(
        90, 0x0E, 1, struct.pack("<I", 100) + b"\xff" * 40))
    before = snapshot(sess)
    ack_before = list(sess._z_ack_pending)
    seen_before = dict(sess._zseen)
    failed_before = dict(sess._zfailed)
    sess.close()
    check_eq(sess.kx, None, "close kx cleared")
    check_eq(sess.session_id, None, "close session id cleared")
    check(sess.sock.closed, "close socket closed")
    # Retained-state snapshot pinned as-is: close clears
    # almost nothing else.
    check(sess._zseg is not None,
          "close retains open segment as-is")
    check_eq(sess._z_ack_pending, ack_before,
             "close retains ack pending as-is")
    check_eq(sess._zseen, seen_before,
             "close retains dedup as-is")
    check_eq(sess._zfailed, failed_before,
             "close retains failed set as-is")
    check_eq(snapshot(sess), before,
             "close retains census snapshot as-is")
    sess.close()
    check_eq(sess.kx, None, "double close idempotent kx")
    check_eq(snapshot(sess), before,
             "double close census unchanged exact")
    refuses(SessionError, "transport is closed", sess.handshake)
    refuses(SessionError, "transport is closed",
            sess.send_plaintext, b"x")
    refuses(SessionError, "transport is closed",
            sess.recv_plaintext)
    # Expander and drain still work after close, as-is.
    data = make_frame(300, 0x0A, 1, b"abcd")
    check_eq(sess._expand_compressed(data), data,
             "expander works after close as-is")
    check_eq(sess.drain_ack_fids(), ack_before + [300],
             "drain works after close as-is")
    # Close swallows socket OSError.
    sess.sock.close_raises = True
    sess.close()
    check_eq(sess.kx, None, "close OSError swallowed exact")


def test_restore_globals():
    check(session_mod.XXClient is FakeXXClient,
          "stub XXClient installed")
    check(session_mod.hydrogen.keygen is _fake_keygen,
          "stub keygen installed on shared module")
    check(session_mod.secretbox_encrypt is _fake_encrypt,
          "stub encrypt installed")
    check(session_mod.secretbox_decrypt is _fake_decrypt,
          "stub decrypt installed")
    restore_stubs()
    check(session_mod.XXClient is _SAVED["XXClient"],
          "XXClient restored exact")
    check(session_mod.hydrogen.keygen is _SAVED["keygen"],
          "hydrogen.keygen restored exact")
    check(session_mod.secretbox_encrypt is _SAVED["enc"],
          "secretbox_encrypt restored exact")
    check(session_mod.secretbox_decrypt is _SAVED["dec"],
          "secretbox_decrypt restored exact")
    install_stubs()
    check(session_mod.XXClient is FakeXXClient,
          "stubs reinstalled for runner teardown")


TESTS = [
    test_self_check,
    test_constructor,
    test_handshake_exact,
    test_handshake_refusals,
    test_send_contracts,
    test_recv_contracts,
    test_recv_source_census,
    test_expander_framing,
    test_reliable_variants,
    test_segment_assembly,
    test_overwrite_and_caps,
    test_owner_and_unbound,
    test_desync_posture,
    test_size_announcements,
    test_dedup,
    test_ack_queue,
    test_close_matrix,
    test_restore_globals,
]


if __name__ == "__main__":
    if len(TESTS) != EXPECTED_TESTS:
        print("FAIL test count %d != %d"
              % (len(TESTS), EXPECTED_TESTS))
        sys.exit(1)
    failed = 0
    try:
        for fn in TESTS:
            try:
                fn()
                print("PASS", fn.__name__)
            except Exception as e:
                failed += 1
                print("FAIL", fn.__name__, repr(e))
    finally:
        restore_stubs()
    print("%d/%d passed, %d checks"
          % (len(TESTS) - failed, len(TESTS), CHECKS[0]))
    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        print("FAIL check count %d != %d"
              % (CHECKS[0], EXPECTED_CHECKS))
        sys.exit(1)
    sys.exit(1 if failed else 0)
