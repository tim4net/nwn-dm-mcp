#!/usr/bin/env python3
"""hydrogen.py residual validators (#305, audit #648).

Defect classes: sentinel/exception raise left phase pre-call (retry
re-entered C); non-packet C output buffers exact-sized unguarded;
load() identity was spelling-only and default was a bare dlopen name;
_as_bytes copied before size check and reinterpreted non-byte/strided
memoryviews; no locks in load()/handshake; secrets never wiped, no
close(). Minors: phase check after packet validation, partially
wrapped lib got no signature warning, hydro_init failure retried on
the same handle.

Audit #648 hardening: every verdict is a counted raise-based check
(plain and -O identical, total pinned), every refusal pins its
message, packet/overrun boundaries are plus-or-minus-one and
one-byte, FakeLib records its inputs, header/cap/symbol expectations
are literals, retry and exception legs cover every C entry, load()
env/symlink/concurrent legs and full state restore are pinned, the
_as_bytes matrix covers every argument, lock legs prove the second
caller blocked, and the wipe/close/warning surface is fully pinned.
A narrow packet (C writes one byte short) is not refused by design
of the sentinel scheme; that leg pins the sentinel byte leaking
into the returned packet so the gap stays visible, not silent.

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

# Literal expectations, never read back from the module under test.
PACKET1 = 32
PACKET2 = 80
PACKET3 = 48
HEADER = 36
CAP = 16777216
STATE_BYTES = 160
SYMBOLS = (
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

CHECKS = 0


def check(cond, msg=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg or "check %d failed" % CHECKS)


def expect(exc, needle, fn, label):
    """Counted refusal: exact type and message substring pinned."""
    global CHECKS
    CHECKS += 1
    try:
        fn()
    except BaseException as e:
        if type(e) is not exc:
            raise AssertionError(
                "%s: expected %s, got %s: %s"
                % (label, exc.__name__, type(e).__name__, e))
        if needle not in str(e):
            raise AssertionError(
                "%s: message %r lacks %r" % (label, str(e), needle))
        return e
    raise AssertionError("expected %s: %s" % (exc.__name__, label))


def fill(buf, data):
    ctypes.memmove(ctypes.addressof(buf), data, len(data))


def buf_bytes(buf, n):
    if buf is None:
        return None
    return buf.raw[:n]


def check_wiped(buf, label):
    check(buf is not None and len(buf.raw) > 0
          and set(buf.raw) == {0}, label + " wiped, non-empty")


class FakeLib:
    """Input-recording libhydrogen double.

    overrun names get overrun_bytes extra bytes past the old-ABI
    size; raise_in names raise OSError; rc maps name to return
    code; block maps name to (entered, gate) events so a leg can
    prove a second caller is blocked inside the wrapper lock.
    """

    def __init__(self, packet_sizes=(32, 80, 48), overrun=(),
                 overrun_bytes=8, raise_in=(), rc=None, block=None,
                 init_rc=0):
        self.packet_sizes = packet_sizes
        self.overrun = set(overrun)
        self.overrun_bytes = overrun_bytes
        self.raise_in = set(raise_in)
        self.rc = dict(rc or {})
        self.block = dict(block or {})
        self.init_rc = init_rc
        self.calls = []
        self.seen = {}
        self.init_calls = 0

    def _tail(self, name):
        return b"X" * self.overrun_bytes if name in self.overrun else b""

    def _enter(self, name):
        self.calls.append(name)
        if name in self.raise_in:
            raise OSError("boom-" + name)
        if name in self.block:
            entered, gate = self.block[name]
            entered.set()
            gate.wait(5)

    def hydro_init(self):
        self.init_calls += 1
        return self.init_rc

    def hydro_kx_keygen(self, kp):
        self._enter("keygen")
        fill(kp, b"P" * 32 + b"S" * 32 + self._tail("keygen"))

    def hydro_kx_keygen_deterministic(self, kp, seed):
        self.seen["seed"] = buf_bytes(seed, 32)
        self._enter("keygen_det")
        fill(kp, b"D" * 64 + self._tail("keygen_det"))

    def hydro_kx_xx_1(self, state, p1, psk):
        self.seen["psk1"] = buf_bytes(psk, 32)
        self._enter("xx1")
        fill(state, b"st" * 80 + self._tail("state"))
        fill(p1, b"1" * self.packet_sizes[0])
        return self.rc.get("xx1", 0)

    def hydro_kx_xx_2(self, state, p2, p1, psk, kp):
        self.seen["packet1"] = buf_bytes(p1, PACKET1)
        self.seen["psk2"] = buf_bytes(psk, 32)
        self.seen["kp2"] = buf_bytes(kp, 64)
        self._enter("xx2")
        fill(state, b"st" * 80 + self._tail("state"))
        fill(p2, b"2" * self.packet_sizes[1])
        return self.rc.get("xx2", 0)

    def hydro_kx_xx_3(self, state, kp, p3, peer, p2, psk, static_kp):
        self.seen["packet2"] = buf_bytes(p2, PACKET2)
        self.seen["psk3"] = buf_bytes(psk, 32)
        self.seen["kp3"] = buf_bytes(static_kp, 64)
        self._enter("xx3")
        fill(state, b"st" * 80 + self._tail("state"))
        fill(kp, b"R" * 32 + b"T" * 32 + self._tail("session"))
        fill(p3, b"3" * self.packet_sizes[2])
        fill(peer, b"S" * 32 + self._tail("peer"))
        return self.rc.get("xx3", 0)

    def hydro_kx_xx_4(self, state, kp, peer, p3, psk):
        self.seen["packet3"] = buf_bytes(p3, PACKET3)
        self.seen["psk4"] = buf_bytes(psk, 32)
        self._enter("xx4")
        fill(state, b"st" * 80 + self._tail("state"))
        fill(kp, b"T" * 32 + b"R" * 32 + self._tail("session"))
        fill(peer, b"C" * 32 + self._tail("peer"))
        return self.rc.get("xx4", 0)

    def hydro_secretbox_encrypt(self, c, m, mlen, msg_id, ctx, key):
        self.seen["msg"] = buf_bytes(m, mlen)
        self.seen["mlen"] = mlen
        self.seen["msg_id"] = msg_id
        self.seen["ctx"] = buf_bytes(ctx, 8)
        self.seen["key"] = buf_bytes(key, 32)
        self._enter("enc")
        fill(c, b"C" * (mlen + HEADER) + self._tail("secretbox"))
        return self.rc.get("enc", 0)

    def hydro_secretbox_decrypt(self, m, c, clen, msg_id, ctx, key):
        self.seen["cipher"] = buf_bytes(c, clen)
        self.seen["clen"] = clen
        self.seen["msg_id"] = msg_id
        self.seen["ctx"] = buf_bytes(ctx, 8)
        self.seen["key"] = buf_bytes(key, 32)
        self._enter("dec")
        fill(m, b"M" * (clen - HEADER) + self._tail("secretbox"))
        return self.rc.get("dec", 0)


def install(lib, path="fake-libhydrogen.so"):
    h._lib = lib
    h._lib_path = path
    return lib


def client():
    return h.XXClient(b"c" * 32, b"d" * 32)


def server():
    return h.XXServer(b"s" * 32, b"t" * 32)


def main():
    # Literal constants: a wrong header/cap/symbol in the module
    # must fail here, not pass by construction.
    check(h.SECRETBOX_HEADERBYTES == HEADER, "header literal")
    check(h.MAX_SECRETBOX_BYTES == CAP, "cap literal")
    check(tuple(h._REQUIRED_SYMBOLS) == SYMBOLS, "symbols literal")
    check(h._STATE_BYTES == STATE_BYTES, "state literal")

    # 1. Legal handshake: exact packets, session, peer, plumbing.
    fake = install(FakeLib())
    c = client()
    p1 = c.packet1()
    check(p1 == b"1" * PACKET1, "packet1 exact")
    check(c._phase == "packet1-sent", "phase after packet1")
    check(fake.seen["psk1"] == b"\x00" * 32, "default psk plumbed")
    p3 = c.finish(b"x" * PACKET2)
    check(p3 == b"3" * PACKET3, "packet3 exact")
    check(c.session == (b"R" * 32, b"T" * 32), "client session exact")
    check(c.peer_static_pk == b"S" * 32, "client peer exact")
    check(c._phase == "done", "client done")
    check(fake.seen["packet2"] == b"x" * PACKET2, "packet2 plumbed")
    check(fake.seen["kp3"] == b"c" * 32 + b"d" * 32, "client kp plumbed")
    check(fake.calls == ["xx1", "xx3"], "client call sequence")

    fake = install(FakeLib())
    s = server()
    p2 = s.answer(b"y" * PACKET1)
    check(p2 == b"2" * PACKET2, "packet2 exact")
    check(s._phase == "answered", "phase after answer")
    check(fake.seen["packet1"] == b"y" * PACKET1, "packet1 plumbed")
    check(fake.seen["kp2"] == b"s" * 32 + b"t" * 32, "server kp plumbed")
    check(s.finish(b"z" * PACKET3) is None, "server finish returns None")
    check(s.session == (b"T" * 32, b"R" * 32), "server session exact")
    check(s.peer_static_pk == b"C" * 32, "server peer exact")
    check(fake.seen["packet3"] == b"z" * PACKET3, "packet3 plumbed")
    check(fake.calls == ["xx2", "xx4"], "server call sequence")

    # psk=None is NULL, distinct from all-zero; custom psk plumbed.
    fake = install(FakeLib())
    h.XXClient(b"c" * 32, b"d" * 32, psk=None).packet1()
    check(fake.seen["psk1"] is None, "psk None passes NULL")
    fake = install(FakeLib())
    h.XXServer(b"s" * 32, b"t" * 32, psk=b"p" * 32).answer(b"y" * 32)
    check(fake.seen["psk2"] == b"p" * 32, "custom psk plumbed")

    # 2. Packet boundaries: exact ok above; +1 refused with the
    # sentinel message and terminal phase; retry never re-enters C
    # and the retry refusal names the phase, not the packet.
    for sizes, step, call in (
        ((33, 80, 48), "packet1", "xx1"),
        ((32, 80, 49), "finish", "xx3"),
    ):
        fake = install(FakeLib(packet_sizes=sizes))
        c = client()
        if step == "finish":
            c.packet1()
        fn = c.packet1 if step == "packet1" else lambda: c.finish(b"x" * 80)
        expect(RuntimeError, "wrote past the %d-byte old-ABI packet size"
               % (PACKET1 if step == "packet1" else PACKET3),
               fn, "wide " + step)
        check(c._phase == "failed" and c.session is None
              and c.peer_static_pk is None, "wide " + step + " terminal")
        check_wiped(c._state, "wide " + step + " state")
        check_wiped(c._kp, "wide " + step + " kp")
        check_wiped(c._psk, "wide " + step + " psk")
        n = fake.calls.count(call)
        expect(RuntimeError, "called in phase", fn, "retry " + step)
        check(fake.calls.count(call) == n, "retry " + step + " no re-entry")
    for sizes, step, call in (
        ((32, 81, 48), "answer", "xx2"),
        ((32, 80, 48), "finish", "xx4"),
    ):
        # Wide packet2 on answer; server finish has no packet out,
        # so its boundary leg is the session/peer overrun below.
        if step == "finish":
            continue
        fake = install(FakeLib(packet_sizes=sizes))
        s = server()
        expect(RuntimeError, "wrote past the 80-byte old-ABI packet size",
               lambda: s.answer(b"x" * 32), "wide answer")
        check(s._phase == "failed" and s.session is None, "wide answer terminal")
        expect(RuntimeError, "called in phase",
               lambda: s.answer(b"x" * 32), "retry answer")
        check(fake.calls.count(call) == 1, "retry answer no re-entry")
    # New-ABI widths (48/96/64) refused at every packet step.
    install(FakeLib(packet_sizes=(48, 96, 64)))
    expect(RuntimeError, "wrote past the 32-byte",
           client().packet1, "new-ABI packet1")
    install(FakeLib(packet_sizes=(48, 96, 64)))
    expect(RuntimeError, "wrote past the 80-byte",
           lambda: server().answer(b"x" * 32), "new-ABI packet2")
    install(FakeLib(packet_sizes=(32, 80, 64)))
    c = client()
    c.packet1()
    expect(RuntimeError, "wrote past the 48-byte",
           lambda: c.finish(b"x" * 80), "new-ABI packet3")
    # Narrow packet: one byte short is NOT refused; the sentinel
    # byte leaks into the returned packet. Pinned, not silent.
    install(FakeLib(packet_sizes=(31, 80, 48)))
    check(client().packet1() == b"1" * 31 + b"\xa5",
          "narrow packet1 sentinel leak pinned")
    install(FakeLib(packet_sizes=(32, 79, 48)))
    check(server().answer(b"x" * 32) == b"2" * 79 + b"\xa5",
          "narrow packet2 sentinel leak pinned")
    install(FakeLib(packet_sizes=(32, 80, 47)))
    c = client()
    c.packet1()
    check(c.finish(b"x" * 80) == b"3" * 47 + b"\xa5",
          "narrow packet3 sentinel leak pinned")
    check(c._phase == "done", "narrow packet3 still done")

    # 3. Guarded non-packet buffers: 1-byte and 8-byte overrun at
    # every output, client and server, each message-pinned.
    for ob in (1, 8):
        install(FakeLib(overrun={"keygen"}, overrun_bytes=ob))
        expect(RuntimeError, "hydro_kx_keygen wrote past the 64-byte",
               h.keygen, "keygen overrun %d" % ob)
        install(FakeLib(overrun={"keygen_det"}, overrun_bytes=ob))
        expect(RuntimeError,
               "hydro_kx_keygen_deterministic wrote past the 64-byte",
               lambda: h.keygen_deterministic(b"s" * 32),
               "det overrun %d" % ob)
        install(FakeLib(overrun={"secretbox"}, overrun_bytes=ob))
        expect(RuntimeError,
               "hydro_secretbox_encrypt wrote past the 38-byte",
               lambda: h.secretbox_encrypt(b"hi", 1, b"ctxctx12", b"k" * 32),
               "enc overrun %d" % ob)
        install(FakeLib(overrun={"secretbox"}, overrun_bytes=ob))
        expect(RuntimeError,
               "hydro_secretbox_decrypt wrote past the 4-byte",
               lambda: h.secretbox_decrypt(b"x" * 40, 1, b"ctxctx12",
                                           b"k" * 32),
               "dec overrun %d" % ob)
        install(FakeLib(overrun={"state"}, overrun_bytes=ob))
        c = client()
        expect(RuntimeError, "hydro_kx_xx_1 wrote past the 160-byte",
               c.packet1, "client state overrun %d" % ob)
        check(c._phase == "failed", "client state overrun terminal")
        install(FakeLib(overrun={"state"}, overrun_bytes=ob))
        s = server()
        expect(RuntimeError, "hydro_kx_xx_2 wrote past the 160-byte",
               lambda: s.answer(b"x" * 32), "server state overrun %d" % ob)
        check(s._phase == "failed", "server state overrun terminal")
        for overrun, size in (("session", 64), ("peer", 32)):
            install(FakeLib(overrun={overrun}, overrun_bytes=ob))
            c = client()
            c.packet1()
            expect(RuntimeError,
                   "hydro_kx_xx_3 wrote past the %d-byte" % size,
                   lambda: c.finish(b"x" * 80),
                   "client %s overrun %d" % (overrun, ob))
            check(c._phase == "failed" and c.session is None,
                  "client %s overrun terminal" % overrun)
            install(FakeLib(overrun={overrun}, overrun_bytes=ob))
            s = server()
            s.answer(b"x" * 32)
            expect(RuntimeError,
                   "hydro_kx_xx_4 wrote past the %d-byte" % size,
                   lambda: s.finish(b"x" * 48),
                   "server %s overrun %d" % (overrun, ob))
            check(s._phase == "failed" and s.session is None,
                  "server %s overrun terminal" % overrun)
            # Retry after server finish overrun never re-enters C.
            fake = h._lib
            expect(RuntimeError, "called in phase",
                   lambda: s.finish(b"x" * 48), "server finish retry")
            check(fake.calls.count("xx4") == 1, "xx4 retry no re-entry")

    # 4. Exception injection and nonzero rc at every C entry:
    # terminal, wiped, retry refused by phase with no re-entry.
    fake = install(FakeLib(raise_in={"xx1"}))
    c = client()
    expect(OSError, "boom-xx1", c.packet1, "xx1 raises")
    check(c._phase == "failed", "xx1 raise terminal")
    check_wiped(c._state, "xx1 raise state")
    expect(RuntimeError, "called in phase", c.packet1, "xx1 raise retry")
    check(fake.calls.count("xx1") == 1, "xx1 raise no re-entry")
    fake = install(FakeLib(raise_in={"xx2"}))
    s = server()
    expect(OSError, "boom-xx2", lambda: s.answer(b"x" * 32), "xx2 raises")
    check(s._phase == "failed", "xx2 raise terminal")
    expect(RuntimeError, "called in phase",
           lambda: s.answer(b"x" * 32), "xx2 raise retry")
    check(fake.calls.count("xx2") == 1, "xx2 raise no re-entry")
    fake = install(FakeLib(raise_in={"xx3"}))
    c = client()
    c.packet1()
    expect(OSError, "boom-xx3", lambda: c.finish(b"x" * 80), "xx3 raises")
    check(c._phase == "failed" and c.session is None, "xx3 raise terminal")
    expect(RuntimeError, "called in phase",
           lambda: c.finish(b"x" * 80), "xx3 raise retry")
    check(fake.calls.count("xx3") == 1, "xx3 raise no re-entry")
    fake = install(FakeLib(raise_in={"xx4"}))
    s = server()
    s.answer(b"x" * 32)
    expect(OSError, "boom-xx4", lambda: s.finish(b"x" * 48), "xx4 raises")
    check(s._phase == "failed" and s.session is None, "xx4 raise terminal")
    expect(RuntimeError, "called in phase",
           lambda: s.finish(b"x" * 48), "xx4 raise retry")
    check(fake.calls.count("xx4") == 1, "xx4 raise no re-entry")
    for name, fn in (
        ("keygen", h.keygen),
        ("keygen_det", lambda: h.keygen_deterministic(b"s" * 32)),
        ("enc", lambda: h.secretbox_encrypt(b"hi", 1, b"ctxctx12",
                                            b"k" * 32)),
        ("dec", lambda: h.secretbox_decrypt(b"x" * 40, 1, b"ctxctx12",
                                            b"k" * 32)),
    ):
        fake = install(FakeLib(raise_in={name}))
        expect(OSError, "boom-" + name, fn, name + " raises")
        check(fake.calls == [name], name + " raise call recorded")
    for name, needle, setup in (
        ("xx1", "hydro_kx_xx_1 failed", "client1"),
        ("xx2", "hydro_kx_xx_2 failed", "server2"),
        ("xx3", "hydro_kx_xx_3 failed", "client3"),
        ("xx4", "hydro_kx_xx_4 failed", "server4"),
    ):
        fake = install(FakeLib(rc={name: -1}))
        if setup == "client1":
            obj, fn = client(), None
            fn = obj.packet1
        elif setup == "server2":
            obj = server()
            fn = lambda: obj.answer(b"x" * 32)
        elif setup == "client3":
            obj = client()
            obj.packet1()
            fn = lambda: obj.finish(b"x" * 80)
        else:
            obj = server()
            obj.answer(b"x" * 32)
            fn = lambda: obj.finish(b"x" * 48)
        expect(RuntimeError, needle, fn, name + " rc refused")
        check(obj._phase == "failed", name + " rc terminal")
        expect(RuntimeError, "called in phase", fn, name + " rc retry")
        check(fake.calls.count(name) == 1, name + " rc no re-entry")
    install(FakeLib(rc={"enc": -1}))
    expect(RuntimeError, "hydro_secretbox_encrypt failed",
           lambda: h.secretbox_encrypt(b"hi", 1, b"ctxctx12", b"k" * 32),
           "enc rc refused")
    install(FakeLib(rc={"dec": -1}))
    check(h.secretbox_decrypt(b"x" * 40, 1, b"ctxctx12", b"k" * 32)
          is None, "dec rc returns None")

    # 5. Legal keygen / deterministic / secretbox exact outputs
    # and input plumbing.
    fake = install(FakeLib())
    check(h.keygen() == (b"P" * 32, b"S" * 32), "keygen exact")
    check(h.keygen_deterministic(b"s" * 32) == (b"D" * 32, b"D" * 32),
          "det keygen exact")
    check(fake.seen["seed"] == b"s" * 32, "seed plumbed")
    check(fake.calls == ["keygen", "keygen_det"], "keygen call sequence")
    fake = install(FakeLib())
    out = h.secretbox_encrypt(b"hello", 7, b"ctxctx12", b"k" * 32)
    check(out == b"C" * (5 + HEADER), "enc exact length and content")
    check(fake.seen["msg"] == b"hello" and fake.seen["mlen"] == 5,
          "enc msg plumbed")
    check(fake.seen["msg_id"] == 7 and fake.seen["ctx"] == b"ctxctx12"
          and fake.seen["key"] == b"k" * 32, "enc id/ctx/key plumbed")
    out = h.secretbox_decrypt(b"x" * 41, 9, b"ctxctx12", b"k" * 32)
    check(out == b"M" * 5, "dec exact")
    check(fake.seen["cipher"] == b"x" * 41 and fake.seen["clen"] == 41
          and fake.seen["msg_id"] == 9, "dec plumbing")
    check(h.secretbox_encrypt(b"", 0, b"ctxctx12", b"k" * 32)
          == b"C" * HEADER, "enc empty msg")
    check(h.secretbox_decrypt(b"x" * HEADER, 0, b"ctxctx12", b"k" * 32)
          == b"", "dec header-only cipher")
    fake = install(FakeLib())
    check(h.secretbox_decrypt(b"x" * (HEADER - 1), 0, b"ctxctx12",
                              b"k" * 32) is None, "dec under header None")
    check(fake.calls == [], "dec under header never enters C")
    # msg_id range: max legal, out-of-range and non-int refused.
    fake = install(FakeLib())
    h.secretbox_encrypt(b"hi", 2 ** 64 - 1, b"ctxctx12", b"k" * 32)
    check(fake.seen["msg_id"] == 2 ** 64 - 1, "msg_id max plumbed")
    for bad, exc, needle in (
        (-1, ValueError, "msg_id must be in [0, 2**64)"),
        (2 ** 64, ValueError, "msg_id must be in [0, 2**64)"),
        (True, TypeError, "msg_id must be an int, got bool"),
        ("1", TypeError, "msg_id must be an int, got str"),
        (1.0, TypeError, "msg_id must be an int, got float"),
        (None, TypeError, "msg_id must be an int, got NoneType"),
    ):
        expect(exc, needle,
               lambda: h.secretbox_encrypt(b"hi", bad, b"ctxctx12",
                                           b"k" * 32),
               "msg_id %r refused" % (bad,))

    # 6. _as_bytes matrix across every argument: format, stride,
    # type, and exact-length refusals all message-pinned.
    install(FakeLib())
    nonbyte = memoryview(array.array("I", [1] * 8))
    strided = memoryview(b"p" * 64)[::2]
    for label, fn, name in (
        ("client pk", lambda v: h.XXClient(v, b"d" * 32), "static_pk"),
        ("client sk", lambda v: h.XXClient(b"c" * 32, v), "static_sk"),
        ("client psk", lambda v: h.XXClient(b"c" * 32, b"d" * 32, psk=v),
         "psk"),
        ("server pk", lambda v: h.XXServer(v, b"t" * 32), "static_pk"),
        ("server sk", lambda v: h.XXServer(b"s" * 32, v), "static_sk"),
        ("server psk", lambda v: h.XXServer(b"s" * 32, b"t" * 32, psk=v),
         "psk"),
        ("seed", h.keygen_deterministic, "seed32"),
        ("ctx", lambda v: h.secretbox_encrypt(b"hi", 1, v, b"k" * 32),
         "ctx8"),
        ("key", lambda v: h.secretbox_encrypt(b"hi", 1, b"ctxctx12", v),
         "key32"),
        ("dec ctx", lambda v: h.secretbox_decrypt(b"x" * 40, 1, v,
                                                  b"k" * 32), "ctx8"),
        ("dec key", lambda v: h.secretbox_decrypt(b"x" * 40, 1,
                                                  b"ctxctx12", v), "key32"),
    ):
        expect(TypeError, "byte-format memoryview",
               lambda: fn(nonbyte), label + " non-byte format")
        expect(TypeError, "contiguous memoryview",
               lambda: fn(strided), label + " strided")
        expect(TypeError, name + " must be bytes-like, got str",
               lambda: fn("x" * 32), label + " str refused")
        expect(TypeError, name + " must be bytes-like, got int",
               lambda: fn(7), label + " int refused")
        if name != "psk":  # psk None is the legal NULL mode
            expect(TypeError, name + " must be bytes-like, got NoneType",
                   lambda: fn(None), label + " None refused")
    for label, fn, name, size in (
        ("client pk", lambda v: h.XXClient(v, b"d" * 32), "static_pk", 32),
        ("client sk", lambda v: h.XXClient(b"c" * 32, v), "static_sk", 32),
        ("client psk", lambda v: h.XXClient(b"c" * 32, b"d" * 32, psk=v),
         "psk", 32),
        ("server pk", lambda v: h.XXServer(v, b"t" * 32), "static_pk", 32),
        ("seed", h.keygen_deterministic, "seed32", 32),
        ("ctx", lambda v: h.secretbox_encrypt(b"hi", 1, v, b"k" * 32),
         "ctx8", 8),
        ("key", lambda v: h.secretbox_encrypt(b"hi", 1, b"ctxctx12", v),
         "key32", 32),
    ):
        expect(ValueError, "%s must be exactly %d bytes, got %d"
               % (name, size, size - 1),
               lambda: fn(b"x" * (size - 1)), label + " short")
        expect(ValueError, "%s must be exactly %d bytes, got %d"
               % (name, size, size + 1),
               lambda: fn(b"x" * (size + 1)), label + " long")
    # Packet arguments: type and length, phase stays usable after
    # a validation refusal (no C entry, no terminal transition).
    fake = install(FakeLib())
    c = client()
    c.packet1()
    expect(ValueError, "packet2 must be exactly 80 bytes, got 79",
           lambda: c.finish(b"x" * 79), "packet2 short")
    expect(ValueError, "packet2 must be exactly 80 bytes, got 81",
           lambda: c.finish(b"x" * 81), "packet2 long")
    expect(TypeError, "packet2 must be bytes-like, got str",
           lambda: c.finish("x" * 80), "packet2 str")
    check(c._phase == "packet1-sent" and fake.calls == ["xx1"],
          "packet2 validation refusal not terminal")
    check(c.finish(b"x" * 80) == b"3" * 48, "finish after bad packet2")
    fake = install(FakeLib())
    s = server()
    expect(ValueError, "packet1 must be exactly 32 bytes, got 31",
           lambda: s.answer(b"x" * 31), "packet1 short")
    expect(TypeError, "packet1 must be bytes-like, got NoneType",
           lambda: s.answer(None), "packet1 None")
    check(s._phase == "new" and fake.calls == [],
          "packet1 validation refusal not terminal")
    s.answer(b"x" * 32)
    expect(ValueError, "packet3 must be exactly 48 bytes, got 47",
           lambda: s.finish(b"x" * 47), "packet3 short")
    check(s._phase == "answered", "packet3 refusal not terminal")
    s.finish(b"x" * 48)
    check(s._phase == "done", "server done after bad packet3")
    # msg/cipher type refusals.
    expect(TypeError, "msg must be bytes-like, got str",
           lambda: h.secretbox_encrypt("hi", 1, b"ctxctx12", b"k" * 32),
           "msg str")
    expect(TypeError, "cipher must be bytes-like, got NoneType",
           lambda: h.secretbox_decrypt(None, 1, b"ctxctx12", b"k" * 32),
           "cipher None")
    expect(TypeError, "byte-format memoryview",
           lambda: h.secretbox_encrypt(nonbyte, 1, b"ctxctx12", b"k" * 32),
           "msg non-byte")
    # Legal views: readonly and writable, content copied not aliased.
    pk = bytearray(b"c" * 32)
    c = h.XXClient(memoryview(bytes(pk)), pk)
    pk[:] = b"Z" * 32
    check(c._kp.raw[:64] == b"c" * 64, "keypair copied, not aliased")
    c2 = h.XXClient(bytearray(b"c" * 32), memoryview(bytearray(b"d" * 32)))
    check(c2._kp.raw[:64] == b"c" * 32 + b"d" * 32,
          "writable views legal, content pinned")
    # Cap: at-cap legal, cap+1 refused pre-copy for enc and dec,
    # with the literal cap in the message.
    install(FakeLib())
    out = h.secretbox_encrypt(bytearray(CAP), 1, b"ctxctx12", b"k" * 32)
    check(len(out) == CAP + HEADER, "at-cap encrypt legal")
    expect(ValueError, "msg is %d bytes; cap is %d" % (CAP + 1, CAP),
           lambda: h.secretbox_encrypt(bytearray(CAP + 1), 1,
                                       b"ctxctx12", b"k" * 32),
           "oversized msg")
    expect(ValueError, "cipher is %d bytes; cap is %d" % (CAP + 1, CAP),
           lambda: h.secretbox_decrypt(bytearray(CAP + 1), 1,
                                       b"ctxctx12", b"k" * 32),
           "oversized cipher")

    # 7. load(): canonical identity, CDLL path argument, symlink
    # and dotdot spellings, env legs, missing symbol, init
    # failure, concurrent load, and full global-state restore.
    real_cdll = ctypes.CDLL
    old_cwd = os.getcwd()
    old_env = os.environ.pop("HYDROGEN_LIB", None)
    saved_lib, saved_path = h._lib, h._lib_path
    saved_failed = set(h._init_failed_paths)
    cdll_paths = []

    def reset_load():
        h._lib = None
        h._lib_path = None
        h._init_failed_paths.clear()

    try:
        with tempfile.TemporaryDirectory() as td:
            os.chdir(td)
            reset_load()
            ctypes.CDLL = lambda path: (cdll_paths.append(path), FakeLib())[1]
            lib = h.load("fake2.so")
            canon = os.path.realpath(os.path.join(td, "fake2.so"))
            check(cdll_paths == [canon], "CDLL got canonical path")
            check(h._lib_path == canon, "lib_path canonical")
            check(lib.init_calls == 1, "init called once")
            check(h.load("./fake2.so") is lib, "dot spelling same file")
            check(h.load(os.path.join(td, "sub", "..", "fake2.so")) is lib,
                  "dotdot spelling same file")
            os.symlink(canon, os.path.join(td, "link.so"))
            check(h.load("link.so") is lib, "symlink same file")
            check(len(cdll_paths) == 1, "same file loaded once")

            class BP(os.PathLike):
                def __fspath__(self):
                    return os.fsencode(canon)
            check(h.load(BP()) is lib, "bytes PathLike same file")
            # Different file while loaded: refusal names both.
            e = expect(RuntimeError, "already loaded from",
                       lambda: h.load("other.so"), "different file refused")
            check(canon in str(e) and "other.so" in str(e),
                  "substitution refusal names both paths")
            sub = os.path.join(td, "sub")
            os.mkdir(sub)
            os.chdir(sub)
            expect(RuntimeError, "already loaded from",
                   lambda: h.load("fake2.so"),
                   "same spelling after cwd change is different file")
            os.chdir(td)
            # Path type/empty refusals (before cache verdict).
            expect(TypeError, "path must be a string or path-like, got int",
                   lambda: h.load(7), "int path")
            expect(ValueError, "path must not be empty",
                   lambda: h.load(""), "empty path")
            # Default with nothing present names HYDROGEN_LIB.
            reset_load()
            e = expect(RuntimeError, "HYDROGEN_LIB", h.load,
                       "missing default lib")
            check("libhydrogen-old.so not found" in str(e),
                  "missing default message")
            # ./libhydrogen-old.so present: default uses it.
            open(os.path.join(td, "libhydrogen-old.so"), "wb").close()
            lib2 = h.load()
            check(h._lib_path == os.path.realpath(
                os.path.join(td, "libhydrogen-old.so")),
                "default explicit path")
            check(lib2 is h._lib and cdll_paths[-1] == h._lib_path,
                  "default CDLL path pinned")
            # Env set: valid env wins over ./libhydrogen-old.so.
            reset_load()
            os.environ["HYDROGEN_LIB"] = os.path.join(td, "env.so")
            lib3 = h.load()
            check(h._lib_path == os.path.realpath(os.path.join(td, "env.so")),
                  "env path used")
            check(cdll_paths[-1] == h._lib_path, "env CDLL path pinned")
            check(h.load() is lib3, "env reload cached")
            # Env naming a different file while loaded: default
            # load still returns cache (env only read when unloaded).
            os.environ["HYDROGEN_LIB"] = os.path.join(td, "elsewhere.so")
            check(h.load() is lib3, "loaded cache beats changed env")
            expect(RuntimeError, "already loaded from",
                   lambda: h.load(os.path.join(td, "elsewhere.so")),
                   "explicit env file refused while loaded")
            # Env empty refused; env missing file reaches CDLL with
            # the canonical env path (stub stands in for dlopen).
            reset_load()
            os.environ["HYDROGEN_LIB"] = ""
            expect(ValueError, "HYDROGEN_LIB must not be empty",
                   h.load, "empty env")
            os.environ["HYDROGEN_LIB"] = "no-such-env.so"
            h.load()
            check(cdll_paths[-1] == os.path.realpath(
                os.path.join(td, "no-such-env.so")), "env relative canonical")
            del os.environ["HYDROGEN_LIB"]
            # Missing symbol: refusal names the symbol, no cache.
            reset_load()

            holder = type("Holder", (), {})()
            for name in SYMBOLS:
                if name != "hydro_kx_xx_4":
                    setattr(holder, name, lambda *a: 0)
            ctypes.CDLL = lambda path: holder
            expect(RuntimeError,
                   "missing required symbols: hydro_kx_xx_4",
                   lambda: h.load("missing.so"), "missing symbol refused")
            check(h._lib is None and h._lib_path is None,
                  "missing symbol not cached")
            # hydro_init failure: no cache, retry does not re-init.
            reset_load()
            bad = FakeLib(init_rc=-1)
            ctypes.CDLL = lambda path: bad
            expect(RuntimeError, "hydro_init failed for",
                   lambda: h.load("bad.so"), "init fails")
            check(h._lib is None and h._lib_path is None,
                  "init failure not cached")
            check(os.path.realpath(os.path.join(td, "bad.so"))
                  in h._init_failed_paths, "failed path recorded")
            expect(RuntimeError, "hydro_init already failed for",
                   lambda: h.load("./bad.so"), "init retry refused")
            check(bad.init_calls == 1, "init not retried")
            # Concurrent load: second caller blocks on the load
            # lock, CDLL entered exactly once, both get same lib.
            reset_load()
            entered, gate = threading.Event(), threading.Event()
            entries = []

            def blocking_cdll(path):
                entries.append(path)
                entered.set()
                gate.wait(5)
                return FakeLib()
            ctypes.CDLL = blocking_cdll
            results = []
            t1 = threading.Thread(
                target=lambda: results.append(h.load("conc.so")))
            t1.start()
            check(entered.wait(5), "first load inside CDLL")
            t2 = threading.Thread(
                target=lambda: results.append(h.load("conc.so")))
            t2.start()
            threading.Event().wait(0.2)
            check(len(entries) == 1, "second load blocked, CDLL once")
            check(t2.is_alive(), "second load still waiting")
            gate.set()
            t1.join(5)
            t2.join(5)
            check(not t1.is_alive() and not t2.is_alive(),
                  "concurrent load joins")
            check(len(results) == 2 and results[0] is results[1],
                  "concurrent load same lib")
            check(len(entries) == 1, "concurrent CDLL exactly once")
    finally:
        ctypes.CDLL = real_cdll
        os.chdir(old_cwd)
        if old_env is not None:
            os.environ["HYDROGEN_LIB"] = old_env
        else:
            os.environ.pop("HYDROGEN_LIB", None)
        h._lib, h._lib_path = saved_lib, saved_path
        h._init_failed_paths.clear()
        h._init_failed_paths.update(saved_failed)
    check(ctypes.CDLL is real_cdll and os.getcwd() == old_cwd,
          "load section restores CDLL and cwd")
    check(h._lib is saved_lib and h._lib_path == saved_path
          and h._init_failed_paths == saved_failed,
          "load section restores module state")

    # 8. Locks: second caller provably blocked (entered event
    # inside C, gate held), exactly one C entry, joins pinned.
    def contention(step, call):
        entered, gate = threading.Event(), threading.Event()
        fake = install(FakeLib(block={call: (entered, gate)}))
        obj = client() if step in ("packet1", "finish") else server()
        if step == "finish":
            obj.packet1()
        if step == "answer":
            fn = lambda: obj.answer(b"x" * 32)
        elif step == "finish":
            fn = lambda: obj.finish(b"x" * 80)
        else:
            fn = obj.packet1
        results = []

        def run():
            try:
                fn()
                results.append("ok")
            except RuntimeError as e:
                results.append(str(e))
        t1 = threading.Thread(target=run)
        t1.start()
        check(entered.wait(5), step + " first caller inside C")
        t2 = threading.Thread(target=run)
        t2.start()
        threading.Event().wait(0.2)
        check(fake.calls.count(call) == 1,
              step + " second caller blocked before C")
        check(t2.is_alive() and results == [],
              step + " second caller waiting, no verdict yet")
        gate.set()
        t1.join(5)
        t2.join(5)
        check(not t1.is_alive() and not t2.is_alive(), step + " joins")
        check(fake.calls.count(call) == 1, step + " C entered once")
        oks = [r for r in results if r == "ok"]
        refused = [r for r in results if "called in phase" in r]
        check(len(oks) == 1 and len(refused) == 1,
              step + " one ok, one phase refusal: %r" % (results,))
        return obj

    contention("packet1", "xx1")
    contention("finish", "xx3")
    contention("answer", "xx2")
    # close() contends with an in-flight finish: close blocks,
    # finish completes, then close clears the session.
    entered, gate = threading.Event(), threading.Event()
    install(FakeLib(block={"xx3": (entered, gate)}))
    c = client()
    c.packet1()
    t1 = threading.Thread(target=lambda: c.finish(b"x" * 80))
    t1.start()
    check(entered.wait(5), "close leg finish inside C")
    t2 = threading.Thread(target=c.close)
    t2.start()
    threading.Event().wait(0.2)
    check(t2.is_alive() and c._phase == "packet1-sent",
          "close blocked behind finish")
    gate.set()
    t1.join(5)
    t2.join(5)
    check(not t1.is_alive() and not t2.is_alive(), "close leg joins")
    check(c._phase == "closed" and c.session is None
          and c.peer_static_pk is None, "close after finish clears")

    # 9. Wipe/close matrix.
    install(FakeLib())
    c = client()
    c.packet1()
    c.finish(b"x" * 80)
    check(c.peer_static_pk == b"S" * 32, "peer before close")
    check_wiped(c._state, "done state")
    check_wiped(c._kp, "done kp")
    check_wiped(c._psk, "done psk")
    check(len(c._state.raw) == 512, "state buffer length pinned")
    c.close()
    check(c.session is None and c.peer_static_pk is None
          and c._phase == "closed", "close clears session and peer")
    c.close()
    check(c._phase == "closed", "client double close idempotent")
    expect(RuntimeError, "packet1() called in phase 'closed'",
           c.packet1, "closed client packet1")
    expect(RuntimeError, "finish() called in phase 'closed'",
           lambda: c.finish(b"x" * 80), "closed client finish")
    # Close before packet1 / mid-handshake / after failure.
    install(FakeLib())
    c = client()
    c.close()
    check_wiped(c._kp, "close-before-start kp")
    expect(RuntimeError, "called in phase 'closed'", c.packet1,
           "close before packet1 refuses")
    c = client()
    c.packet1()
    c.close()
    check_wiped(c._state, "mid-handshake client state")
    check(c.session is None, "mid-handshake close no session")
    install(FakeLib(raise_in={"xx1"}))
    c = client()
    expect(OSError, "boom-xx1", c.packet1, "failure before close")
    c.close()
    check(c._phase == "closed", "close after failure")
    # Server: done wipe, double close, context manager paths.
    install(FakeLib())
    s = server()
    s.answer(b"x" * 32)
    s.finish(b"x" * 48)
    check_wiped(s._state, "server done state")
    check_wiped(s._kp, "server done kp")
    check_wiped(s._psk, "server done psk")
    s.close()
    s.close()
    check(s._phase == "closed" and s.session is None,
          "server double close")
    expect(RuntimeError, "answer() called in phase 'closed'",
           lambda: s.answer(b"x" * 32), "closed server answer")
    expect(RuntimeError, "finish() called in phase 'closed'",
           lambda: s.finish(b"x" * 48), "closed server finish")
    with server() as srv:
        srv.answer(b"x" * 32)
    check(srv._phase == "closed", "server context exit closes")
    check_wiped(srv._kp, "server context kp")
    with client() as cli:
        cli.packet1()
        cli.finish(b"x" * 80)
        check(cli.session is not None, "client session inside with")
    check(cli._phase == "closed" and cli.session is None,
          "client context exit closes")
    # Exception inside the with-block still closes and propagates.
    try:
        with client() as cli2:
            cli2.packet1()
            raise ValueError("inside")
    except ValueError:
        pass
    else:
        raise AssertionError("with-block exception swallowed")
    check(cli2._phase == "closed", "exception in with still closes")
    check_wiped(cli2._kp, "exception in with kp")

    # 10. Phase verdict beats packet validation, message-pinned:
    # a short packet on a terminal object names the phase, which
    # a packet-length refusal could not satisfy.
    install(FakeLib())
    c = client()
    c.packet1()
    expect(RuntimeError, "packet1() called in phase 'packet1-sent'",
           c.packet1, "packet1 twice")
    c.finish(b"x" * 80)
    e = expect(RuntimeError, "finish() called in phase 'done'",
               lambda: c.finish(b"short"), "double finish short packet")
    check("exactly 80 bytes" not in str(e),
          "double finish is phase refusal, not length")
    s = server()
    e = expect(RuntimeError, "finish() called in phase 'new'",
               lambda: s.finish(b"short"), "finish before answer short")
    check("exactly 48 bytes" not in str(e),
          "early finish is phase refusal, not length")
    s.answer(b"x" * 32)
    expect(RuntimeError, "answer() called in phase 'answered'",
           lambda: s.answer(b"x" * 32), "answer twice")
    s.finish(b"x" * 48)
    expect(RuntimeError, "finish() called in phase 'done'",
           lambda: s.finish(b"x" * 48), "server double finish")

    # 11. Signature declaration: warning category/message/count,
    # argtypes/restype pinned per symbol, missing-symbol and
    # all-plain / all-wrapped legs. Holder built from the literal
    # symbol list; each CFuncPtr from its own CDLL so signatures
    # do not overwrite each other on a shared object.
    def holder_with(plain=(), missing=()):
        holder = type("Holder", (), {})()
        for name in SYMBOLS:
            if name in missing:
                continue
            if name in plain:
                setattr(holder, name, lambda *a: 0)
            else:
                setattr(holder, name, real_cdll("libc.so.6").strlen)
        return holder

    holder = holder_with(plain=("hydro_init",))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        h._declare_signatures(holder)
    check(len(caught) == 1, "partial wrap warns exactly once")
    check(caught[0].category is RuntimeWarning, "warning category")
    check("hydro_init" in str(caught[0].message)
          and "not ctypes function pointers" in str(caught[0].message),
          "warning message names unwrapped symbol")
    void_p = ctypes.c_void_p
    expected = {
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
    for name, (argtypes, restype) in expected.items():
        fn = getattr(holder, name)
        check(list(fn.argtypes) == argtypes, name + " argtypes pinned")
        check(fn.restype is restype, name + " restype pinned")
    # All wrapped: no warning, hydro_init signature pinned.
    holder = holder_with()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        h._declare_signatures(holder)
    check(caught == [], "all wrapped no warning")
    check(list(holder.hydro_init.argtypes) == []
          and holder.hydro_init.restype is ctypes.c_int,
          "hydro_init signature pinned")
    # All plain (test double): no warning, left alone.
    holder = holder_with(plain=SYMBOLS)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        h._declare_signatures(holder)
    check(caught == [], "all plain no warning")
    # Missing symbol among wrapped: declaration does not warn
    # (load() refuses it, pinned above); present ones still pin.
    holder = holder_with(missing=("hydro_kx_xx_4",))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        h._declare_signatures(holder)
    check(caught == [], "missing symbol no declare warning")
    check(list(holder.hydro_kx_xx_3.argtypes) == [void_p] * 7,
          "present symbols still pinned")

    if CHECKS != EXPECTED_CHECKS:
        raise AssertionError("check count %d != pinned %d"
                             % (CHECKS, EXPECTED_CHECKS))
    print("test_hydrogen_305_residual: PASS (%d checks)" % CHECKS)


EXPECTED_CHECKS = 358

if __name__ == "__main__":
    main()
