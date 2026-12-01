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
"""
import ctypes
import os

_STATE_BYTES = 64 + 32 * 3  # hydro_kx_state: eph_kp(64) + h + ck + k
_KEYPAIR_BYTES = 64
_SESSION_BYTES = 64

_lib = None


def load(path=None):
    global _lib
    if _lib is not None:
        return _lib
    path = path or os.environ.get("HYDROGEN_LIB", "libhydrogen-old.so")
    lib = ctypes.CDLL(path)
    if lib.hydro_init() != 0:
        raise RuntimeError("hydro_init failed")
    _lib = lib
    return lib


def _buf(n, data=None):
    b = ctypes.create_string_buffer(n)
    if data is not None:
        if len(data) != n:
            raise ValueError(f"need {n} bytes, got {len(data)}")
        ctypes.memmove(b, data, n)
    return b


def keygen():
    lib = load()
    kp = _buf(_KEYPAIR_BYTES)
    lib.hydro_kx_keygen(kp)
    raw = kp.raw
    return raw[:32], raw[32:]  # pk, sk


def keygen_deterministic(seed32):
    lib = load()
    kp = _buf(_KEYPAIR_BYTES)
    seed = _buf(32, seed32)
    lib.hydro_kx_keygen_deterministic(kp, seed)
    raw = kp.raw
    return raw[:32], raw[32:]


class XXClient:
    """Initiator side of hydro_kx_XX (NWN client role)."""

    def __init__(self, static_pk, static_sk, psk=b"\x00" * 32):
        self._lib = load()
        self._state = _buf(_STATE_BYTES)
        self._kp = _buf(_KEYPAIR_BYTES, static_pk + static_sk)
        # psk=None passes NULL to libhydrogen (unkeyed handshake hash),
        # which is a distinct mode from a 32-byte all-zero PSK.
        self._psk = None if psk is None else _buf(32, psk)
        self.session = None
        self.peer_static_pk = None

    def packet1(self):
        p1 = _buf(32)
        rc = self._lib.hydro_kx_xx_1(self._state, p1, self._psk)
        if rc != 0:
            raise RuntimeError("hydro_kx_xx_1 failed")
        return p1.raw

    def finish(self, packet2):
        """Consume packet2 (80B), produce packet3 (48B) + session keys."""
        p3 = _buf(48)
        kp = _buf(_SESSION_BYTES)
        peer = _buf(32)
        rc = self._lib.hydro_kx_xx_3(self._state, kp, p3, peer,
                                     _buf(80, packet2), self._psk, self._kp)
        if rc != 0:
            raise RuntimeError("hydro_kx_xx_3 failed (bad packet2 / psk?)")
        self.peer_static_pk = peer.raw
        self.session = (kp.raw[:32], kp.raw[32:])  # rx, tx
        return p3.raw


class XXServer:
    """Responder side of hydro_kx_XX (used for self-tests)."""
    def __init__(self, static_pk, static_sk, psk=b"\x00" * 32):
        self._lib = load()
        self._state = _buf(_STATE_BYTES)
        self._kp = _buf(_KEYPAIR_BYTES, static_pk + static_sk)
        self._psk = None if psk is None else _buf(32, psk)
        self.session = None
        self.peer_static_pk = None

    def answer(self, packet1):
        p2 = _buf(80)
        rc = self._lib.hydro_kx_xx_2(self._state, p2, _buf(32, packet1),
                                     self._psk, self._kp)
        if rc != 0:
            raise RuntimeError("hydro_kx_xx_2 failed")
        return p2.raw

    def finish(self, packet3):
        kp = _buf(_SESSION_BYTES)
        peer = _buf(32)
        rc = self._lib.hydro_kx_xx_4(self._state, kp, peer,
                                     _buf(48, packet3), self._psk)
        if rc != 0:
            raise RuntimeError("hydro_kx_xx_4 failed")
        self.peer_static_pk = peer.raw
        self.session = (kp.raw[:32], kp.raw[32:])  # rx, tx


SECRETBOX_HEADERBYTES = 36  # hydro_secretbox_HEADERBYTES (20 + 16)


def secretbox_encrypt(msg, msg_id, ctx8, key32):
    lib = load()
    if len(ctx8) != 8:
        raise ValueError("ctx must be exactly 8 bytes")
    c = _buf(len(msg) + SECRETBOX_HEADERBYTES)
    m = _buf(len(msg), msg)
    rc = lib.hydro_secretbox_encrypt(c, m, len(msg), msg_id,
                                     _buf(8, ctx8), _buf(32, key32))
    if rc != 0:
        raise RuntimeError("hydro_secretbox_encrypt failed")
    return c.raw


def secretbox_decrypt(cipher, msg_id, ctx8, key32):
    """Returns plaintext bytes, or None if verification fails."""
    lib = load()
    if len(ctx8) != 8:
        raise ValueError("ctx must be exactly 8 bytes")
    if len(cipher) < SECRETBOX_HEADERBYTES:
        return None
    m = _buf(len(cipher) - SECRETBOX_HEADERBYTES)
    rc = lib.hydro_secretbox_decrypt(m, _buf(len(cipher), cipher),
                                     len(cipher), msg_id,
                                     _buf(8, ctx8), _buf(32, key32))
    if rc != 0:
        return None
    return m.raw
