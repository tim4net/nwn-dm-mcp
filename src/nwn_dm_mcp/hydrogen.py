#!/usr/bin/env python3
"""ctypes wrapper for the pre-overhaul LibHydrogen (commit 850c6bd, Nov 2019).

NWN:EE ships a LibHydrogen build whose hydro_kx_XX packet sizes are
32 / 80 / 48 bytes; upstream changed the API on 2019-11-23 (commit
cf8b2bc, "Overhaul the key exchange API") to 48 / 96 / 64, which is NOT
wire-compatible with the game. This wrapper targets the old ABI.

Build the shared library from the pinned commit:

    git clone https://github.com/jedisct1/libhydrogen
    git -C libhydrogen worktree add libhydrogen-old 850c6bd
    gcc -shared -fPIC -O1 -w -Ilibhydrogen-old libhydrogen-old/hydrogen.c \\
        -o libhydrogen-old.so

Wrong-ABI defence: the old and new libraries export the same symbol
names, so symbol presence alone cannot tell them apart. Packet buffers
are therefore allocated oversized with a sentinel tail; if a kx call
writes past the old-ABI packet size (the new ABI writes 48/96/64-byte
packets), the sentinel is disturbed and the call raises instead of
overflowing a right-sized buffer or emitting a wrong-sized packet.
"""
import ctypes
import os

_STATE_BYTES = 64 + 32 * 3  # hydro_kx_state: eph_kp(64) + h + ck + k
# Oversized state allocation: a wrong-ABI library whose state struct is
# larger than the old one must not write past the allocation before the
# packet sentinel check gets a chance to reject it.
_STATE_CAPACITY = 512
_KEYPAIR_BYTES = 64
_SESSION_BYTES = 64
_PACKET1_BYTES = 32
_PACKET2_BYTES = 80
_PACKET3_BYTES = 48
# Capacities exceed the new-ABI packet sizes (48/96/64) so a wrong-ABI
# write lands inside the allocation and trips the sentinel tail.
_PACKET_CAPACITY = {_PACKET1_BYTES: 64, _PACKET2_BYTES: 128,
                    _PACKET3_BYTES: 96}
_SENTINEL = 0xA5
MAX_SECRETBOX_BYTES = 16 * 1024 * 1024

_REQUIRED_SYMBOLS = (
    "hydro_init",
    "hydro_kx_keygen",
    "hydro_kx_keygen_deterministic",
    "hydro_kx_xx_1",
    "hydro_kx_xx_2",
    "hydro_kx_xx_3",
    "hydro_kx_xx_4",
    "hydro_secretbox_encrypt",
    "hydro_secretbox_decrypt",
)

_lib = None
_lib_path = None


def _declare_signatures(lib):
    """Pin ctypes signatures so msg_id/lengths are not default C int.

    Only real ctypes function pointers accept argtypes/restype; plain
    callables (test doubles) are left alone.
    """
    void_p = ctypes.c_void_p
    signatures = {
        "hydro_init": ([], ctypes.c_int),
        "hydro_kx_keygen": ([void_p], None),
        "hydro_kx_keygen_deterministic": ([void_p, void_p], None),
        "hydro_kx_xx_1": ([void_p] * 3, ctypes.c_int),
        "hydro_kx_xx_2": ([void_p] * 5, ctypes.c_int),
        "hydro_kx_xx_3": ([void_p] * 7, ctypes.c_int),
        "hydro_kx_xx_4": ([void_p] * 5, ctypes.c_int),
        "hydro_secretbox_encrypt": (
            [void_p, void_p, ctypes.c_size_t, ctypes.c_uint64,
             void_p, void_p], ctypes.c_int),
        "hydro_secretbox_decrypt": (
            [void_p, void_p, ctypes.c_size_t, ctypes.c_uint64,
             void_p, void_p], ctypes.c_int),
    }
    for name, (argtypes, restype) in signatures.items():
        fn = getattr(lib, name, None)
        if isinstance(fn, ctypes._CFuncPtr):
            fn.argtypes = argtypes
            fn.restype = restype


def load(path=None):
    """Load libhydrogen once; a later explicit different path is an error.

    Silently returning the first library for a caller who asked for a
    specific other one would run different code than requested, so that
    case raises instead. Re-loading with no path, or the same path,
    returns the cached library.
    """
    global _lib, _lib_path
    if path is not None:
        if not isinstance(path, (str, os.PathLike)):
            raise TypeError("path must be a string or path-like, got %s"
                            % type(path).__name__)
        path = os.fspath(path)
        if not path:
            raise ValueError("path must not be empty")
    if _lib is not None:
        if path is not None and path != _lib_path:
            raise RuntimeError(
                "libhydrogen already loaded from %r; refusing to "
                "silently substitute it for requested %r"
                % (_lib_path, path))
        return _lib
    if path is None:
        path = os.environ.get("HYDROGEN_LIB", "libhydrogen-old.so")
        if not path:
            raise ValueError("HYDROGEN_LIB must not be empty")
    lib = ctypes.CDLL(path)
    missing = [name for name in _REQUIRED_SYMBOLS
               if not hasattr(lib, name)]
    if missing:
        raise RuntimeError(
            "library %r is missing required symbols: %s"
            % (path, ", ".join(missing)))
    _declare_signatures(lib)
    if lib.hydro_init() != 0:
        raise RuntimeError("hydro_init failed")
    _lib = lib
    _lib_path = path
    return lib


def _as_bytes(name, data, size=None):
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("%s must be bytes-like, got %s"
                        % (name, type(data).__name__))
    raw = bytes(data)
    if size is not None and len(raw) != size:
        raise ValueError("%s must be exactly %d bytes, got %d"
                         % (name, size, len(raw)))
    return raw


def _buf(n, data=None, name="data"):
    b = ctypes.create_string_buffer(n)
    if data is not None:
        raw = _as_bytes(name, data, n)
        ctypes.memmove(b, raw, n)
    return b


def _packet_buf(size):
    capacity = _PACKET_CAPACITY[size]
    b = ctypes.create_string_buffer(capacity)
    ctypes.memset(b, _SENTINEL, capacity)
    return b


def _packet_raw(buf, size, call):
    tail = buf.raw[size:]
    if tail != bytes([_SENTINEL]) * len(tail):
        raise RuntimeError(
            "%s wrote past the %d-byte old-ABI packet size; this is "
            "the post-2019-11-23 LibHydrogen ABI, which is not "
            "wire-compatible with NWN:EE (see hydrogen.py docstring)"
            % (call, size))
    return buf.raw[:size]


def _validate_keypair(static_pk, static_sk):
    pk = _as_bytes("static_pk", static_pk, 32)
    sk = _as_bytes("static_sk", static_sk, 32)
    return pk + sk


def _validate_psk(psk):
    # psk=None passes NULL to libhydrogen (unkeyed handshake hash),
    # which is a distinct mode from a 32-byte all-zero PSK.
    if psk is None:
        return None
    return _buf(32, psk, "psk")


def keygen():
    lib = load()
    kp = _buf(_KEYPAIR_BYTES)
    lib.hydro_kx_keygen(kp)
    raw = kp.raw
    return raw[:32], raw[32:]  # pk, sk


def keygen_deterministic(seed32):
    seed = _buf(32, seed32, "seed32")
    lib = load()
    kp = _buf(_KEYPAIR_BYTES)
    lib.hydro_kx_keygen_deterministic(kp, seed)
    raw = kp.raw
    return raw[:32], raw[32:]


class XXClient:
    """Initiator side of hydro_kx_XX (NWN client role).

    State machine: new -> packet1-sent -> done, or -> failed. Any
    out-of-order or repeated step raises; a failed finish clears any
    session/peer state so stale keys never read as a live session.
    """

    def __init__(self, static_pk, static_sk, psk=b"\x00" * 32):
        kp_raw = _validate_keypair(static_pk, static_sk)
        psk_buf = _validate_psk(psk)
        self._lib = load()
        self._state = _buf(_STATE_CAPACITY)
        self._kp = _buf(_KEYPAIR_BYTES, kp_raw, "static keypair")
        self._psk = psk_buf
        self.session = None
        self.peer_static_pk = None
        self._phase = "new"

    def packet1(self):
        if self._phase != "new":
            raise RuntimeError(
                "packet1() called in phase %r; expected new"
                % self._phase)
        p1 = _packet_buf(_PACKET1_BYTES)
        rc = self._lib.hydro_kx_xx_1(self._state, p1, self._psk)
        if rc != 0:
            self._phase = "failed"
            raise RuntimeError("hydro_kx_xx_1 failed")
        raw = _packet_raw(p1, _PACKET1_BYTES, "hydro_kx_xx_1")
        self._phase = "packet1-sent"
        return raw

    def finish(self, packet2):
        """Consume packet2 (80B), produce packet3 (48B) + session keys."""
        packet2_buf = _buf(_PACKET2_BYTES, packet2, "packet2")
        if self._phase != "packet1-sent":
            raise RuntimeError(
                "finish() called in phase %r; expected packet1-sent"
                % self._phase)
        p3 = _packet_buf(_PACKET3_BYTES)
        kp = _buf(_SESSION_BYTES)
        peer = _buf(32)
        rc = self._lib.hydro_kx_xx_3(self._state, kp, p3, peer,
                                     packet2_buf, self._psk, self._kp)
        if rc != 0:
            self._phase = "failed"
            self.session = None
            self.peer_static_pk = None
            raise RuntimeError("hydro_kx_xx_3 failed (bad packet2 / psk?)")
        raw = _packet_raw(p3, _PACKET3_BYTES, "hydro_kx_xx_3")
        self.peer_static_pk = peer.raw
        self.session = (kp.raw[:32], kp.raw[32:])  # rx, tx
        self._phase = "done"
        return raw


class XXServer:
    """Responder side of hydro_kx_XX (used for self-tests).

    State machine: new -> answered -> done, or -> failed.
    """

    def __init__(self, static_pk, static_sk, psk=b"\x00" * 32):
        kp_raw = _validate_keypair(static_pk, static_sk)
        psk_buf = _validate_psk(psk)
        self._lib = load()
        self._state = _buf(_STATE_CAPACITY)
        self._kp = _buf(_KEYPAIR_BYTES, kp_raw, "static keypair")
        self._psk = psk_buf
        self.session = None
        self.peer_static_pk = None
        self._phase = "new"

    def answer(self, packet1):
        packet1_buf = _buf(_PACKET1_BYTES, packet1, "packet1")
        if self._phase != "new":
            raise RuntimeError(
                "answer() called in phase %r; expected new"
                % self._phase)
        p2 = _packet_buf(_PACKET2_BYTES)
        rc = self._lib.hydro_kx_xx_2(self._state, p2, packet1_buf,
                                     self._psk, self._kp)
        if rc != 0:
            self._phase = "failed"
            raise RuntimeError("hydro_kx_xx_2 failed")
        raw = _packet_raw(p2, _PACKET2_BYTES, "hydro_kx_xx_2")
        self._phase = "answered"
        return raw

    def finish(self, packet3):
        packet3_buf = _buf(_PACKET3_BYTES, packet3, "packet3")
        if self._phase != "answered":
            raise RuntimeError(
                "finish() called in phase %r; expected answered"
                % self._phase)
        kp = _buf(_SESSION_BYTES)
        peer = _buf(32)
        rc = self._lib.hydro_kx_xx_4(self._state, kp, peer,
                                     packet3_buf, self._psk)
        if rc != 0:
            self._phase = "failed"
            self.session = None
            self.peer_static_pk = None
            raise RuntimeError("hydro_kx_xx_4 failed")
        self.peer_static_pk = peer.raw
        self.session = (kp.raw[:32], kp.raw[32:])  # rx, tx
        self._phase = "done"


SECRETBOX_HEADERBYTES = 36  # hydro_secretbox_HEADERBYTES (20 + 16)


def _validate_msg_id(msg_id):
    if isinstance(msg_id, bool) or not isinstance(msg_id, int):
        raise TypeError("msg_id must be an int, got %s"
                        % type(msg_id).__name__)
    if not 0 <= msg_id < 2 ** 64:
        raise ValueError("msg_id must be in [0, 2**64), got %d" % msg_id)
    return msg_id


def _validate_secretbox(msg_name, msg, msg_id, ctx8, key32):
    raw = _as_bytes(msg_name, msg)
    if len(raw) > MAX_SECRETBOX_BYTES:
        raise ValueError("%s is %d bytes; cap is %d"
                         % (msg_name, len(raw), MAX_SECRETBOX_BYTES))
    return (raw, _validate_msg_id(msg_id),
            _buf(8, ctx8, "ctx8"), _buf(32, key32, "key32"))


def secretbox_encrypt(msg, msg_id, ctx8, key32):
    raw, msg_id, ctx_buf, key_buf = _validate_secretbox(
        "msg", msg, msg_id, ctx8, key32)
    lib = load()
    c = _buf(len(raw) + SECRETBOX_HEADERBYTES)
    m = _buf(len(raw), raw, "msg") if raw else _buf(1)
    rc = lib.hydro_secretbox_encrypt(c, m, len(raw), msg_id,
                                     ctx_buf, key_buf)
    if rc != 0:
        raise RuntimeError("hydro_secretbox_encrypt failed")
    return c.raw


def secretbox_decrypt(cipher, msg_id, ctx8, key32):
    """Returns plaintext bytes, or None if verification fails."""
    raw, msg_id, ctx_buf, key_buf = _validate_secretbox(
        "cipher", cipher, msg_id, ctx8, key32)
    if len(raw) < SECRETBOX_HEADERBYTES:
        return None
    lib = load()
    m = _buf(len(raw) - SECRETBOX_HEADERBYTES)
    rc = lib.hydro_secretbox_decrypt(m, _buf(len(raw), raw, "cipher"),
                                     len(raw), msg_id, ctx_buf, key_buf)
    if rc != 0:
        return None
    return m.raw
