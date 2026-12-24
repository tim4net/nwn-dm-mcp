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
names, so symbol presence alone cannot tell them apart. Every buffer
the C library writes (packets, keypairs, session keys, peer keys,
secretbox output, and the handshake state) is therefore allocated
oversized with a sentinel tail; if a call writes past the old-ABI
size, the sentinel is disturbed and the call raises instead of
overflowing a right-sized buffer or emitting wrong-sized output.

Secret hygiene: internal key/state buffers are wiped on terminal
transitions and on close(); session keys and secret keys returned as
bytes are caller-owned and cannot be wiped by this module.
"""
import ctypes
import os
import threading
import warnings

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

_GUARD_BYTES = 64
_lib = None
_lib_path = None
_load_lock = threading.RLock()
_init_failed_paths = set()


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
    wrapped = [name for name in signatures
               if isinstance(getattr(lib, name, None), ctypes._CFuncPtr)]
    unwrapped = [name for name in signatures
                 if getattr(lib, name, None) is not None
                 and name not in wrapped]
    if wrapped and unwrapped:
        warnings.warn(
            "libhydrogen symbols %s are not ctypes function pointers; "
            "their signatures could not be pinned" % ", ".join(unwrapped),
            RuntimeWarning, stacklevel=2)
    for name, (argtypes, restype) in signatures.items():
        fn = getattr(lib, name, None)
        if isinstance(fn, ctypes._CFuncPtr):
            fn.argtypes = argtypes
            fn.restype = restype


def _canonical(path):
    return os.path.realpath(os.path.abspath(os.fsdecode(path)))


def load(path=None):
    """Load libhydrogen once; a later explicit different file is an error.

    Identity is the resolved absolute path, not the spelling: the same
    file under another spelling returns the cached library, while the
    same relative spelling after a cwd change names a different file
    and is refused rather than silently substituted. With no path,
    HYDROGEN_LIB wins; otherwise ./libhydrogen-old.so (the build
    recipe output) is used if present, else this raises naming
    HYDROGEN_LIB instead of handing a bare name to the loader search
    path, which could pick up a same-named library elsewhere.
    """
    global _lib, _lib_path
    if path is not None:
        if not isinstance(path, (str, os.PathLike)):
            raise TypeError("path must be a string or path-like, got %s"
                            % type(path).__name__)
        if not os.fsdecode(path):
            raise ValueError("path must not be empty")
        path = _canonical(path)
    with _load_lock:
        if _lib is not None:
            if path is not None and path != _canonical(_lib_path):
                raise RuntimeError(
                    "libhydrogen already loaded from %r; refusing to "
                    "silently substitute it for requested %r"
                    % (_lib_path, path))
            return _lib
        if path is None:
            env = os.environ.get("HYDROGEN_LIB")
            if env is not None:
                if not env:
                    raise ValueError("HYDROGEN_LIB must not be empty")
                path = _canonical(env)
            elif os.path.isfile("libhydrogen-old.so"):
                path = _canonical("libhydrogen-old.so")
            else:
                raise RuntimeError(
                    "libhydrogen-old.so not found in the current "
                    "directory; build it (see hydrogen.py docstring) "
                    "or set HYDROGEN_LIB to its path")
        if path in _init_failed_paths:
            raise RuntimeError(
                "hydro_init already failed for %r; refusing to "
                "re-initialize the same library handle" % path)
        lib = ctypes.CDLL(path)
        missing = [name for name in _REQUIRED_SYMBOLS
                   if not hasattr(lib, name)]
        if missing:
            raise RuntimeError(
                "library %r is missing required symbols: %s"
                % (path, ", ".join(missing)))
        _declare_signatures(lib)
        if lib.hydro_init() != 0:
            _init_failed_paths.add(path)
            raise RuntimeError("hydro_init failed for %r" % path)
        _lib = lib
        _lib_path = path
        return lib


def _as_bytes(name, data, size=None, max_size=None):
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("%s must be bytes-like, got %s"
                        % (name, type(data).__name__))
    if isinstance(data, memoryview):
        if data.format not in (None, "B", "b", "c"):
            raise TypeError(
                "%s must be a byte-format memoryview, got format %r"
                % (name, data.format))
        if not data.contiguous:
            raise TypeError("%s must be a contiguous memoryview" % name)
    # Length verdicts come before the copy, so an oversized input is
    # refused without first duplicating it.
    if size is not None and len(data) != size:
        raise ValueError("%s must be exactly %d bytes, got %d"
                         % (name, size, len(data)))
    if max_size is not None and len(data) > max_size:
        raise ValueError("%s is %d bytes; cap is %d"
                         % (name, len(data), max_size))
    return bytes(data)


_NO_DATA = object()


def _buf(n, data=_NO_DATA, name="data"):
    # Explicit None is a caller value, not "no data": it must refuse
    # like any other non-bytes input instead of silently becoming a
    # zero buffer (zero seed / ctx / key / packet). Only the omitted
    # argument (the empty-msg scratch buffer) skips validation.
    b = ctypes.create_string_buffer(n)
    if data is not _NO_DATA:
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


def _guarded_buf(size):
    """Oversized C-output buffer with a sentinel tail past size."""
    b = ctypes.create_string_buffer(size + _GUARD_BYTES)
    ctypes.memset(b, _SENTINEL, size + _GUARD_BYTES)
    return b


def _guarded_raw(buf, size, call):
    tail = buf.raw[size:]
    if tail != bytes([_SENTINEL]) * len(tail):
        raise RuntimeError(
            "%s wrote past the %d-byte old-ABI size; this is not the "
            "pre-overhaul LibHydrogen ABI NWN:EE speaks "
            "(see hydrogen.py docstring)" % (call, size))
    return buf.raw[:size]


def _wipe(buf):
    if buf is not None:
        ctypes.memset(buf, 0, len(buf))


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
    kp = _guarded_buf(_KEYPAIR_BYTES)
    try:
        lib.hydro_kx_keygen(kp)
        raw = _guarded_raw(kp, _KEYPAIR_BYTES, "hydro_kx_keygen")
    finally:
        _wipe(kp)
    return raw[:32], raw[32:]  # pk, sk (caller-owned bytes)


def keygen_deterministic(seed32):
    seed = _buf(32, seed32, "seed32")
    lib = load()
    kp = _guarded_buf(_KEYPAIR_BYTES)
    try:
        lib.hydro_kx_keygen_deterministic(kp, seed)
        raw = _guarded_raw(kp, _KEYPAIR_BYTES,
                           "hydro_kx_keygen_deterministic")
    finally:
        _wipe(kp)
        _wipe(seed)
    return raw[:32], raw[32:]


class _XXBase:
    """Shared handshake plumbing: per-object lock, terminal failure
    on any C-call/sentinel error, secret wiping, close()."""

    def _init_common(self, static_pk, static_sk, psk):
        kp_raw = _validate_keypair(static_pk, static_sk)
        psk_buf = _validate_psk(psk)
        self._lib = load()
        self._state = ctypes.create_string_buffer(_STATE_CAPACITY)
        ctypes.memset(self._state, _SENTINEL, _STATE_CAPACITY)
        self._kp = _buf(_KEYPAIR_BYTES, kp_raw, "static keypair")
        self._psk = psk_buf
        self.session = None
        self.peer_static_pk = None
        self._phase = "new"
        self._lock = threading.RLock()

    def _check_state(self, call):
        tail = self._state.raw[_STATE_BYTES:]
        if tail != bytes([_SENTINEL]) * len(tail):
            raise RuntimeError(
                "%s wrote past the %d-byte old-ABI hydro_kx_state; "
                "this is not the pre-overhaul LibHydrogen ABI NWN:EE "
                "speaks (see hydrogen.py docstring)"
                % (call, _STATE_BYTES))

    def _wipe_secrets(self):
        _wipe(self._state)
        _wipe(self._kp)
        _wipe(self._psk)

    def _fail(self):
        self._phase = "failed"
        self.session = None
        self.peer_static_pk = None
        self._wipe_secrets()

    def _done(self, session_raw, peer_raw):
        self.peer_static_pk = peer_raw
        self.session = (session_raw[:32], session_raw[32:])  # rx, tx
        self._phase = "done"
        self._wipe_secrets()

    def close(self):
        """Wipe internal secrets and clear session/peer. Idempotent."""
        with self._lock:
            self._wipe_secrets()
            self.session = None
            self.peer_static_pk = None
            self._phase = "closed"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def _require(self, phase, step):
        if self._phase != phase:
            raise RuntimeError(
                "%s called in phase %r; expected %s"
                % (step, self._phase, phase))


class XXClient(_XXBase):
    """Initiator side of hydro_kx_XX (NWN client role).

    State machine: new -> packet1-sent -> done, or -> failed. Any
    out-of-order or repeated step raises; any failure inside a C
    call (rc, sentinel trip, or exception) is terminal, so a retry
    never re-enters C on a consumed state. Returned session keys
    are caller-owned bytes.
    """

    def __init__(self, static_pk, static_sk, psk=b"\x00" * 32):
        self._init_common(static_pk, static_sk, psk)

    def packet1(self):
        with self._lock:
            self._require("new", "packet1()")
            p1 = _packet_buf(_PACKET1_BYTES)
            try:
                rc = self._lib.hydro_kx_xx_1(self._state, p1, self._psk)
                if rc != 0:
                    raise RuntimeError("hydro_kx_xx_1 failed")
                raw = _packet_raw(p1, _PACKET1_BYTES, "hydro_kx_xx_1")
                self._check_state("hydro_kx_xx_1")
            except BaseException:
                self._fail()
                raise
            self._phase = "packet1-sent"
            return raw

    def finish(self, packet2):
        """Consume packet2 (80B), produce packet3 (48B) + session keys."""
        with self._lock:
            self._require("packet1-sent", "finish()")
            packet2_buf = _buf(_PACKET2_BYTES, packet2, "packet2")
            p3 = _packet_buf(_PACKET3_BYTES)
            kp = _guarded_buf(_SESSION_BYTES)
            peer = _guarded_buf(32)
            try:
                rc = self._lib.hydro_kx_xx_3(
                    self._state, kp, p3, peer, packet2_buf,
                    self._psk, self._kp)
                if rc != 0:
                    raise RuntimeError(
                        "hydro_kx_xx_3 failed (bad packet2 / psk?)")
                raw = _packet_raw(p3, _PACKET3_BYTES, "hydro_kx_xx_3")
                self._check_state("hydro_kx_xx_3")
                session_raw = _guarded_raw(kp, _SESSION_BYTES,
                                           "hydro_kx_xx_3")
                peer_raw = _guarded_raw(peer, 32, "hydro_kx_xx_3")
            except BaseException:
                self._fail()
                raise
            finally:
                _wipe(kp)
                _wipe(peer)
                _wipe(packet2_buf)
            self._done(session_raw, peer_raw)
            return raw


class XXServer(_XXBase):
    """Responder side of hydro_kx_XX (used for self-tests).

    State machine: new -> answered -> done, or -> failed. Same
    terminal-failure and wiping rules as XXClient.
    """

    def __init__(self, static_pk, static_sk, psk=b"\x00" * 32):
        self._init_common(static_pk, static_sk, psk)

    def answer(self, packet1):
        with self._lock:
            self._require("new", "answer()")
            packet1_buf = _buf(_PACKET1_BYTES, packet1, "packet1")
            p2 = _packet_buf(_PACKET2_BYTES)
            try:
                rc = self._lib.hydro_kx_xx_2(
                    self._state, p2, packet1_buf, self._psk, self._kp)
                if rc != 0:
                    raise RuntimeError("hydro_kx_xx_2 failed")
                raw = _packet_raw(p2, _PACKET2_BYTES, "hydro_kx_xx_2")
                self._check_state("hydro_kx_xx_2")
            except BaseException:
                self._fail()
                raise
            finally:
                _wipe(packet1_buf)
            self._phase = "answered"
            return raw

    def finish(self, packet3):
        with self._lock:
            self._require("answered", "finish()")
            packet3_buf = _buf(_PACKET3_BYTES, packet3, "packet3")
            kp = _guarded_buf(_SESSION_BYTES)
            peer = _guarded_buf(32)
            try:
                rc = self._lib.hydro_kx_xx_4(
                    self._state, kp, peer, packet3_buf, self._psk)
                if rc != 0:
                    raise RuntimeError("hydro_kx_xx_4 failed")
                self._check_state("hydro_kx_xx_4")
                session_raw = _guarded_raw(kp, _SESSION_BYTES,
                                           "hydro_kx_xx_4")
                peer_raw = _guarded_raw(peer, 32, "hydro_kx_xx_4")
            except BaseException:
                self._fail()
                raise
            finally:
                _wipe(kp)
                _wipe(peer)
                _wipe(packet3_buf)
            self._done(session_raw, peer_raw)


SECRETBOX_HEADERBYTES = 36  # hydro_secretbox_HEADERBYTES (20 + 16)


def _validate_msg_id(msg_id):
    if isinstance(msg_id, bool) or not isinstance(msg_id, int):
        raise TypeError("msg_id must be an int, got %s"
                        % type(msg_id).__name__)
    if not 0 <= msg_id < 2 ** 64:
        raise ValueError("msg_id must be in [0, 2**64), got %d" % msg_id)
    return msg_id


def _validate_secretbox(msg_name, msg, msg_id, ctx8, key32):
    raw = _as_bytes(msg_name, msg, max_size=MAX_SECRETBOX_BYTES)
    return (raw, _validate_msg_id(msg_id),
            _buf(8, ctx8, "ctx8"), _buf(32, key32, "key32"))


def secretbox_encrypt(msg, msg_id, ctx8, key32):
    raw, msg_id, ctx_buf, key_buf = _validate_secretbox(
        "msg", msg, msg_id, ctx8, key32)
    lib = load()
    out_len = len(raw) + SECRETBOX_HEADERBYTES
    c = _guarded_buf(out_len)
    m = _buf(len(raw), raw, "msg") if raw else _buf(1)
    try:
        rc = lib.hydro_secretbox_encrypt(c, m, len(raw), msg_id,
                                         ctx_buf, key_buf)
        if rc != 0:
            raise RuntimeError("hydro_secretbox_encrypt failed")
        return _guarded_raw(c, out_len, "hydro_secretbox_encrypt")
    finally:
        _wipe(c)
        _wipe(m)
        _wipe(ctx_buf)
        _wipe(key_buf)


def secretbox_decrypt(cipher, msg_id, ctx8, key32):
    """Returns plaintext bytes (caller-owned), or None if
    verification fails."""
    raw, msg_id, ctx_buf, key_buf = _validate_secretbox(
        "cipher", cipher, msg_id, ctx8, key32)
    if len(raw) < SECRETBOX_HEADERBYTES:
        _wipe(ctx_buf)
        _wipe(key_buf)
        return None
    lib = load()
    out_len = len(raw) - SECRETBOX_HEADERBYTES
    m = _guarded_buf(out_len)
    c = _buf(len(raw), raw, "cipher")
    try:
        rc = lib.hydro_secretbox_decrypt(m, c, len(raw), msg_id,
                                         ctx_buf, key_buf)
        if rc != 0:
            return None
        return _guarded_raw(m, out_len, "hydro_secretbox_decrypt")
    finally:
        _wipe(m)
        _wipe(c)
        _wipe(ctx_buf)
        _wipe(key_buf)
