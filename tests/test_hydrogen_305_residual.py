#!/usr/bin/env python3
"""hydrogen.py residual validators (#305).

Defect classes: sentinel/exception raise left phase pre-call (retry
re-entered C); non-packet C output buffers exact-sized unguarded;
load() identity was spelling-only and default was a bare dlopen name;
_as_bytes copied before size check and reinterpreted non-byte/strided
memoryviews; no locks in load()/handshake; secrets never wiped, no
close(). Minors: phase check after packet validation, partially
wrapped lib got no signature warning, hydro_init failure retried on
the same handle.

Run: python3 tests/test_hydrogen_305_residual.py
"""
import array
import ctypes
import os
import sys
import tempfile
import threading
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import hydrogen as h  # noqa: E402


def expect(exc, fn, label):
    try:
        fn()
    except exc as e:
        return e
    raise AssertionError("expected %s: %s" % (exc.__name__, label))


def fill(buf, data):
    ctypes.memmove(ctypes.addressof(buf), data, len(data))


class FakeLib:
    def __init__(self, packet_sizes=(32, 80, 48), overrun=(), raise_xx1=False,
                 init_rc=0, block_xx3=None):
        self.packet_sizes = packet_sizes
        self.overrun = set(overrun)
        self.raise_xx1 = raise_xx1
        self.init_rc = init_rc
        self.block_xx3 = block_xx3
        self.calls = []
        self.init_calls = 0

    def hydro_init(self):
        self.init_calls += 1
        return self.init_rc

    def hydro_kx_keygen(self, kp):
        self.calls.append("keygen")
        fill(kp, b"P" * 32 + b"S" * 32 + (b"X" * 8 if "keygen" in self.overrun else b""))

    def hydro_kx_keygen_deterministic(self, kp, seed):
        fill(kp, b"D" * 64 + (b"X" * 8 if "keygen_det" in self.overrun else b""))

    def hydro_kx_xx_1(self, state, p1, psk):
        self.calls.append("xx1")
        if self.raise_xx1:
            raise OSError("boom")
        fill(state, b"st" * 80 + (b"X" * 8 if "state" in self.overrun else b""))
        fill(p1, b"1" * self.packet_sizes[0])
        return 0

    def hydro_kx_xx_2(self, state, p2, p1, psk, kp):
        self.calls.append("xx2")
        fill(p2, b"2" * self.packet_sizes[1])
        return 0

    def hydro_kx_xx_3(self, state, kp, p3, peer, p2, psk, static_kp):
        self.calls.append("xx3")
        if self.block_xx3 is not None:
            self.block_xx3.wait(5)
        fill(kp, b"R" * 32 + b"T" * 32 + (b"X" * 8 if "session" in self.overrun else b""))
        fill(p3, b"3" * self.packet_sizes[2])
        fill(peer, b"S" * 32 + (b"X" * 8 if "peer" in self.overrun else b""))
        return 0

    def hydro_kx_xx_4(self, state, kp, peer, p3, psk):
        self.calls.append("xx4")
        fill(kp, b"T" * 32 + b"R" * 32 + (b"X" * 8 if "session" in self.overrun else b""))
        fill(peer, b"C" * 32)
        return 0

    def hydro_secretbox_encrypt(self, c, m, mlen, msg_id, ctx, key):
        fill(c, b"C" * (mlen + h.SECRETBOX_HEADERBYTES)
             + (b"X" * 8 if "secretbox" in self.overrun else b""))
        return 0

    def hydro_secretbox_decrypt(self, m, c, clen, msg_id, ctx, key):
        fill(m, b"M" * (clen - h.SECRETBOX_HEADERBYTES)
             + (b"X" * 8 if "secretbox" in self.overrun else b""))
        return 0


def install(lib, path="fake-libhydrogen.so"):
    h._lib = lib
    h._lib_path = path


def main():
    # 1. Sentinel / exception raise is terminal; retry never re-enters C.
    fake = FakeLib(packet_sizes=(48, 96, 64))
    install(fake)
    wide = h.XXClient(b"c" * 32, b"d" * 32)
    expect(RuntimeError, wide.packet1, "wide packet1")
    assert wide._phase == "failed" and wide.session is None
    expect(RuntimeError, wide.packet1, "retry after sentinel")
    assert fake.calls.count("xx1") == 1, fake.calls

    fake = FakeLib(raise_xx1=True)
    install(fake)
    boom = h.XXClient(b"c" * 32, b"d" * 32)
    expect(OSError, boom.packet1, "C call raises")
    assert boom._phase == "failed"
    expect(RuntimeError, boom.packet1, "retry after exception")
    assert fake.calls.count("xx1") == 1

    # Wide packet3 on client finish / wide packet2 on server answer.
    install(FakeLib(packet_sizes=(32, 80, 64)))
    c = h.XXClient(b"c" * 32, b"d" * 32)
    c.packet1()
    expect(RuntimeError, lambda: c.finish(b"x" * 80), "wide packet3")
    assert c._phase == "failed" and c.session is None
    install(FakeLib(packet_sizes=(32, 96, 48)))
    s = h.XXServer(b"s" * 32, b"t" * 32)
    expect(RuntimeError, lambda: s.answer(b"x" * 32), "wide packet2")
    assert s._phase == "failed"

    # 2. Non-packet output buffers are sentinel-guarded.
    for overrun, fn, label in (
        ("keygen", h.keygen, "keygen overrun"),
        ("keygen_det", lambda: h.keygen_deterministic(b"s" * 32), "det keygen overrun"),
        ("secretbox", lambda: h.secretbox_encrypt(b"hi", 1, b"ctxctx12", b"k" * 32),
         "secretbox encrypt overrun"),
        ("secretbox", lambda: h.secretbox_decrypt(b"x" * 40, 1, b"ctxctx12", b"k" * 32),
         "secretbox decrypt overrun"),
        ("state", lambda: h.XXClient(b"c" * 32, b"d" * 32).packet1(), "state overrun"),
    ):
        install(FakeLib(overrun={overrun}))
        expect(RuntimeError, fn, label)
    for overrun in ("session", "peer"):
        install(FakeLib(overrun={overrun}))
        c = h.XXClient(b"c" * 32, b"d" * 32)
        c.packet1()
        expect(RuntimeError, lambda: c.finish(b"x" * 80), overrun + " overrun")
        assert c._phase == "failed" and c.session is None

    # 3. load() canonical identity + explicit default.
    real_cdll = ctypes.CDLL
    old_cwd = os.getcwd()
    old_env = os.environ.pop("HYDROGEN_LIB", None)
    try:
        with tempfile.TemporaryDirectory() as td:
            os.chdir(td)
            h._lib = None
            h._lib_path = None
            if hasattr(h, "_init_failed_paths"):
                h._init_failed_paths.clear()
            ctypes.CDLL = lambda path: FakeLib()
            lib = h.load("fake2.so")
            assert h.load("./fake2.so") is lib, "same file, two spellings"
            assert h.load(os.path.join(td, "fake2.so")) is lib
            assert h._lib_path == os.path.realpath(os.path.join(td, "fake2.so"))
            sub = os.path.join(td, "sub")
            os.mkdir(sub)
            os.chdir(sub)
            expect(RuntimeError, lambda: h.load("fake2.so"),
                   "same spelling after cwd change is a different file")
            # Bytes-returning PathLike for the same file loads once.
            class BP(os.PathLike):
                def __fspath__(self):
                    return os.fsencode(os.path.join(td, "fake2.so"))
            assert h.load(BP()) is lib
            # Default with no ./libhydrogen-old.so names HYDROGEN_LIB.
            h._lib = None
            h._lib_path = None
            e = expect(RuntimeError, h.load, "missing default lib")
            assert "HYDROGEN_LIB" in str(e), e
            # ./libhydrogen-old.so present: default uses that explicit path.
            open(os.path.join(sub, "libhydrogen-old.so"), "wb").close()
            lib2 = h.load()
            assert h._lib_path == os.path.realpath(
                os.path.join(sub, "libhydrogen-old.so"))
            assert lib2 is h._lib
            # hydro_init failure: no cache, retry does not re-init same path.
            h._lib = None
            h._lib_path = None
            bad = FakeLib(init_rc=-1)
            ctypes.CDLL = lambda path: bad
            expect(RuntimeError, lambda: h.load("bad.so"), "init fails")
            assert h._lib is None
            expect(RuntimeError, lambda: h.load("./bad.so"), "init retry refused")
            assert bad.init_calls == 1, bad.init_calls
    finally:
        ctypes.CDLL = real_cdll
        os.chdir(old_cwd)
        if old_env is not None:
            os.environ["HYDROGEN_LIB"] = old_env

    # 4. _as_bytes: format/contiguity pinned, length before copy.
    install(FakeLib())
    expect(TypeError, lambda: h.XXClient(array.array("I", [1] * 8), b"s" * 32),
           "non-byte memoryview format")
    expect(TypeError, lambda: h.XXClient(memoryview(b"p" * 64)[::2], b"s" * 32),
           "strided memoryview")
    assert h.XXClient(memoryview(b"p" * 32), bytearray(b"s" * 32)) is not None
    # Oversized secretbox refused by length (cap checked pre-copy).
    expect(ValueError,
           lambda: h.secretbox_encrypt(bytearray(h.MAX_SECRETBOX_BYTES + 1),
                                        1, b"ctxctx12", b"k" * 32),
           "oversized msg")

    # 5. Locks: concurrent finish enters C exactly once; load is atomic.
    gate = threading.Event()
    fake = FakeLib(block_xx3=gate)
    install(fake)
    c = h.XXClient(b"c" * 32, b"d" * 32)
    c.packet1()
    results = []
    def do_finish():
        try:
            c.finish(b"x" * 80)
            results.append("ok")
        except RuntimeError:
            results.append("refused")
    t1 = threading.Thread(target=do_finish)
    t1.start()
    # Wait until first finish is inside C, then contend.
    for _ in range(500):
        if "xx3" in fake.calls:
            break
        threading.Event().wait(0.01)
    t2 = threading.Thread(target=do_finish)
    t2.start()
    threading.Event().wait(0.2)
    gate.set()
    t1.join(5)
    t2.join(5)
    assert sorted(results) == ["ok", "refused"], results
    assert fake.calls.count("xx3") == 1, fake.calls

    # 6. Wiping + close() / context manager.
    install(FakeLib())
    c = h.XXClient(b"c" * 32, b"d" * 32)
    c.packet1()
    c.finish(b"x" * 80)
    assert c.session == (b"R" * 32, b"T" * 32)
    assert set(c._state.raw) <= {0}, "state wiped on done"
    assert set(c._kp.raw) <= {0}, "static kp wiped on done"
    assert c._psk is None or set(c._psk.raw) <= {0}, "psk wiped on done"
    c.close()
    assert c.session is None and c.peer_static_pk is None
    c.close()  # idempotent
    expect(RuntimeError, c.packet1, "closed client refuses steps")
    with h.XXServer(b"s" * 32, b"t" * 32) as srv:
        srv.answer(b"x" * 32)
    assert set(srv._kp.raw) <= {0}, "close wipes kp mid-handshake"

    # Minor: phase verdict beats packet validation on terminal objects.
    install(FakeLib())
    c = h.XXClient(b"c" * 32, b"d" * 32)
    c.packet1()
    c.finish(b"x" * 80)
    expect(RuntimeError, lambda: c.finish(b"short"), "double finish, short packet")
    s = h.XXServer(b"s" * 32, b"t" * 32)
    expect(RuntimeError, lambda: s.finish(b"short"), "finish before answer, short")

    # Minor: partially wrapped library warns on signature declaration.
    holder = type("Holder", (), {})()
    for name in h._REQUIRED_SYMBOLS:
        setattr(holder, name, real_cdll("libc.so.6").strlen)
    holder.hydro_init = lambda: 0  # one plain callable among CFuncPtrs
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        h._declare_signatures(holder)
    assert caught, "partially wrapped lib must warn"

    print("test_hydrogen_305_residual: PASS")


if __name__ == "__main__":
    main()
