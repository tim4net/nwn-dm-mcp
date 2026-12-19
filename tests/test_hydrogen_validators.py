#!/usr/bin/env python3
"""hydrogen.py + server.main audit validators (2026-12-18 Lane A, #276).

Defects on main 33a5914, reproduced before the fix with a fake lib:
- load() ignored its path argument after first load; empty path fell
  through to the environment/default; no symbol check, so a wrong-ABI
  library loaded cleanly and its 48/96/64-byte kx packets would
  overflow the 32/80/48-byte buffers.
- XXClient/XXServer checked only the 64-byte keypair total, so a
  31+33 split silently shifted the pk/sk boundary.
- No handshake state machine: finish() before packet1() and double
  finish() were accepted, stale session keys survived reuse.
- No ctypes argtypes; msg_id passed as default C int, bool/negative/
  >=2**64 accepted; str/list inputs leaked raw ctypes errors.
- prototype/hydrogen.py was a byte-identical copy free to drift.
- server.main: --bind/--http-port without --http silently started
  stdio; malformed NWN_MCP_PORT tracebacked even --help.

No native libhydrogen is needed: a fake library is injected.

Run: python3 tests/test_hydrogen_validators.py
"""
import ctypes
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import hydrogen as h  # noqa: E402


def expect(exc, fn, label):
    try:
        fn()
    except exc:
        return
    raise AssertionError("expected %s: %s" % (exc.__name__, label))


def fill(buf, data):
    ctypes.memmove(ctypes.addressof(buf), data, len(data))


class FakeLib:
    """Old-ABI-shaped fake: writes exactly the old packet sizes."""

    def __init__(self, packet_sizes=(32, 80, 48), fail_xx3=False):
        self.packet_sizes = packet_sizes
        self.fail_xx3 = fail_xx3
        self.encrypt_calls = []

    def hydro_init(self):
        return 0

    def hydro_kx_keygen(self, kp):
        fill(kp, b"P" * 32 + b"S" * 32)

    def hydro_kx_keygen_deterministic(self, kp, seed):
        fill(kp, b"D" * 64)

    def hydro_kx_xx_1(self, state, p1, psk):
        fill(p1, b"1" * self.packet_sizes[0])
        return 0

    def hydro_kx_xx_2(self, state, p2, p1, psk, kp):
        fill(p2, b"2" * self.packet_sizes[1])
        return 0

    def hydro_kx_xx_3(self, state, kp, p3, peer, p2, psk, static_kp):
        if self.fail_xx3:
            return -1
        fill(kp, b"R" * 32 + b"T" * 32)
        fill(p3, b"3" * self.packet_sizes[2])
        fill(peer, b"S" * 32)
        return 0

    def hydro_kx_xx_4(self, state, kp, peer, p3, psk):
        fill(kp, b"T" * 32 + b"R" * 32)
        fill(peer, b"C" * 32)
        return 0

    def hydro_secretbox_encrypt(self, c, m, mlen, msg_id, ctx, key):
        self.encrypt_calls.append((mlen, msg_id))
        fill(c, b"C" * (mlen + h.SECRETBOX_HEADERBYTES))
        return 0

    def hydro_secretbox_decrypt(self, m, c, clen, msg_id, ctx, key):
        fill(m, b"M" * (clen - h.SECRETBOX_HEADERBYTES))
        return 0


def install(lib, path="fake-libhydrogen.so"):
    h._lib = lib
    h._lib_path = path


def main():
    # --- load(): path handling and symbol check ---------------------
    install(FakeLib())
    assert h.load() is h._lib
    assert h.load("fake-libhydrogen.so") is h._lib
    expect(RuntimeError, lambda: h.load("other.so"),
           "different path after load must not be silently ignored")
    expect(ValueError, lambda: h.load(""), "empty path")
    expect(TypeError, lambda: h.load(123), "non-path path")

    real_cdll = ctypes.CDLL
    try:
        h._lib = None
        h._lib_path = None
        ctypes.CDLL = lambda path: object()  # no symbols at all
        expect(RuntimeError, lambda: h.load("bare.so"),
               "missing symbols rejected at load")
        assert h._lib is None, "failed load must not cache"
        ctypes.CDLL = lambda path: FakeLib()
        lib = h.load("fake2.so")
        assert lib is h._lib
        assert h._lib_path == os.path.realpath(os.path.abspath("fake2.so"))
    finally:
        ctypes.CDLL = real_cdll

    # Signatures are pinned on real ctypes function pointers.
    holder = type("Holder", (), {})()
    for name in h._REQUIRED_SYMBOLS:
        # Fresh CDLL per name: one library caches one function object
        # per symbol, and every name here borrows the same symbol.
        setattr(holder, name, real_cdll("libc.so.6").strlen)
    h._declare_signatures(holder)
    assert holder.hydro_secretbox_encrypt.argtypes[3] is ctypes.c_uint64
    assert holder.hydro_secretbox_encrypt.argtypes[2] is ctypes.c_size_t
    assert holder.hydro_init.argtypes in ([], None)
    assert holder.hydro_kx_xx_3.argtypes == [ctypes.c_void_p] * 7

    # --- keypair boundary / psk / seed validation -------------------
    install(FakeLib())
    expect(ValueError, lambda: h.XXClient(b"p" * 31, b"s" * 33),
           "31+33 keypair split")
    expect(ValueError, lambda: h.XXServer(b"p" * 33, b"s" * 31),
           "33+31 keypair split")
    expect(TypeError, lambda: h.XXClient("p" * 32, b"s" * 32),
           "str static_pk")
    expect(ValueError,
           lambda: h.XXClient(b"p" * 32, b"s" * 32, psk=b"x" * 31),
           "short psk")
    expect(TypeError, lambda: h.keygen_deterministic("x" * 32),
           "str seed")
    assert h.keygen() == (b"P" * 32, b"S" * 32)

    # --- handshake state machine ------------------------------------
    client = h.XXClient(b"c" * 32, b"d" * 32)
    server = h.XXServer(b"s" * 32, b"t" * 32)
    expect(RuntimeError, lambda: client.finish(b"x" * 80),
           "client finish before packet1")
    expect(RuntimeError, lambda: server.finish(b"x" * 48),
           "server finish before answer")
    expect(ValueError, lambda: server.answer(b"x" * 31),
           "short packet1")
    p1 = client.packet1()
    assert p1 == b"1" * 32
    expect(RuntimeError, client.packet1, "double packet1")
    p2 = server.answer(p1)
    assert p2 == b"2" * 80
    expect(RuntimeError, lambda: server.answer(p1), "double answer")
    p3 = client.finish(p2)
    assert p3 == b"3" * 48
    assert client.session == (b"R" * 32, b"T" * 32)
    assert client.peer_static_pk == b"S" * 32
    expect(RuntimeError, lambda: client.finish(p2), "double finish")
    server.finish(p3)
    assert server.session == (b"T" * 32, b"R" * 32)
    expect(RuntimeError, lambda: server.finish(p3),
           "server double finish")

    # Failed finish clears session state and is terminal.
    install(FakeLib(fail_xx3=True))
    bad = h.XXClient(b"c" * 32, b"d" * 32)
    bad.packet1()
    expect(RuntimeError, lambda: bad.finish(b"x" * 80), "xx_3 failure")
    assert bad.session is None and bad.peer_static_pk is None
    expect(RuntimeError, lambda: bad.finish(b"x" * 80),
           "finish after failure")

    # --- wrong-ABI sentinel -----------------------------------------
    install(FakeLib(packet_sizes=(48, 96, 64)))
    wide = h.XXClient(b"c" * 32, b"d" * 32)
    expect(RuntimeError, wide.packet1,
           "48-byte packet1 from new-ABI lib rejected, not overflowed")
    wide_server = h.XXServer(b"s" * 32, b"t" * 32)
    expect(RuntimeError, lambda: wide_server.answer(b"x" * 32),
           "96-byte packet2 from new-ABI lib rejected")

    # --- secretbox validation ---------------------------------------
    fake = FakeLib()
    install(fake)
    ctx, key = b"ctxctx12", b"k" * 32
    out = h.secretbox_encrypt(b"hi", 2 ** 63, ctx, key)
    assert len(out) == 2 + h.SECRETBOX_HEADERBYTES
    assert fake.encrypt_calls[-1] == (2, 2 ** 63)
    for bad_id in (True, "1", 1.5, None):
        expect(TypeError,
               lambda i=bad_id: h.secretbox_encrypt(b"hi", i, ctx, key),
               "msg_id %r" % (bad_id,))
    for bad_id in (-1, 2 ** 64):
        expect(ValueError,
               lambda i=bad_id: h.secretbox_encrypt(b"hi", i, ctx, key),
               "msg_id %r" % (bad_id,))
    expect(TypeError, lambda: h.secretbox_encrypt("hi", 1, ctx, key),
           "str msg")
    expect(TypeError,
           lambda: h.secretbox_encrypt(b"hi", 1, "ctxctx12", key),
           "str ctx")
    expect(ValueError, lambda: h.secretbox_encrypt(b"hi", 1, b"short", key),
           "short ctx")
    expect(ValueError,
           lambda: h.secretbox_encrypt(b"x" * (h.MAX_SECRETBOX_BYTES + 1),
                                        1, ctx, key),
           "oversized msg")
    expect(TypeError, lambda: h.secretbox_decrypt("x" * 40, 1, ctx, key),
           "str cipher")
    assert h.secretbox_decrypt(b"x" * 10, 1, ctx, key) is None
    plain = h.secretbox_decrypt(b"x" * 40, 1, ctx, key)
    assert plain == b"M" * 4

    # --- prototype shim shares the implementation -------------------
    sys.path.insert(0, os.path.join(ROOT, "prototype"))
    import hydrogen as proto_hydrogen
    assert proto_hydrogen.XXClient is h.XXClient
    assert proto_hydrogen.load is h.load

    # --- server.main CLI warts --------------------------------------
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.join(ROOT, "src")
    env["NWN_MCP_PORT"] = "not-a-port"

    def run_cli(args, extra_env=None):
        run_env = dict(env)
        if extra_env:
            run_env.update(extra_env)
        return subprocess.run(
            [sys.executable, "-m", "nwn_dm_mcp", *args],
            capture_output=True, text=True, timeout=30, env=run_env,
            input="")

    proc = run_cli(["--help"])
    assert proc.returncode == 0, proc.stderr
    proc = run_cli(["--http-port", "9999"])
    assert proc.returncode == 2 and "require --http" in proc.stderr, \
        proc.stderr
    proc = run_cli(["--bind", "127.0.0.1"])
    assert proc.returncode == 2 and "require --http" in proc.stderr, \
        proc.stderr
    proc = run_cli(["--http"])
    assert proc.returncode == 2 and "NWN_MCP_PORT" in proc.stderr, \
        proc.stderr
    proc = run_cli(["--http", "--http-port", "70000"])
    assert proc.returncode == 2 and "1..65535" in proc.stderr, \
        proc.stderr

    print("test_hydrogen_validators: PASS")


if __name__ == "__main__":
    main()
