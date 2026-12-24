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

Hardened for the #628 audit: every verdict goes through the counted
check() helper raising AssertionError explicitly, with a negative
control and a pinned check denominator, so the printed count is
identical plain and -O. Refusal legs pin the message reason, the
unchanged state, and zero (or exactly-one) C entries via counters on
every FakeLib entry point. load() legs cover the env/default/
spelling/cwd/init-failure/partial-symbol matrix and the full
nine-symbol argtypes+restype table. Keypair/psk/seed legs cover the
per-argument type/length matrix, psk=None versus all-zero, and
memoryview format/contiguity branches, with deterministic keygen
read back. Handshake legs cover per-step rc/exception failure with
terminal-phase and secret-wipe pins, the packet matrix in both
directions (validation refusals retryable), close/context-manager
legs, and the server peer pin. Sentinel legs induce a one-byte tail
overrun on every guarded surface. Secretbox legs are symmetric with
pinned constants, empty/exact-cap legs, and rc-failure legs in both
directions. The prototype shim identity table and the exact CLI
rc/stdout/stderr matrix close the file, and module globals, env,
cwd, ctypes.CDLL, and sys.path are restored afterwards.

No native libhydrogen is needed: a fake library is injected.

Run: python3 tests/test_hydrogen_validators.py
     python3 -O tests/test_hydrogen_validators.py
"""
import array
import ctypes
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import hydrogen as h  # noqa: E402

CHECKS = [0]
EXPECTED_CHECKS = 352  # pinned denominator, plain and -O identical


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


def expect(exc, needle, fn, label):
    """Refusal leg: exact exception type and message reason pinned."""
    try:
        fn()
    except exc as err:
        check(needle in str(err),
              "%s: %s %r lacks %r" % (label, exc.__name__, str(err),
                                      needle))
        return err
    except BaseException as err:  # wrong type is a failed verdict
        raise AssertionError(
            "%s: expected %s, got %s: %s"
            % (label, exc.__name__, type(err).__name__, err))
    raise AssertionError(
        "%s: expected %s, call succeeded" % (label, exc.__name__))


def fill(buf, data):
    ctypes.memmove(ctypes.addressof(buf), data, len(data))


def read(buf, n):
    if buf is None:
        return None
    return ctypes.string_at(ctypes.addressof(buf), n)


class FakeLib:
    """Old-ABI-shaped fake: writes exactly the old packet sizes.

    Every entry point is counted and its inputs recorded, so refusal
    legs can prove no C entry happened and positive legs can pin
    what crossed the boundary. fail/raise_on/overrun are keyed by
    surface name: fail returns that rc, raise_on raises inside the
    call, overrun writes that many extra bytes past the old-ABI
    size (one-byte tail legs included).
    """

    def __init__(self, packet_sizes=(32, 80, 48), fail=None,
                 raise_on=None, overrun=None, init_rc=0):
        self.packet_sizes = packet_sizes
        self.fail = fail or {}
        self.raise_on = raise_on or {}
        self.overrun = overrun or {}
        self.init_rc = init_rc
        self.calls = {}
        self.seen = {}

    def _enter(self, name):
        self.calls[name] = self.calls.get(name, 0) + 1
        if name in self.raise_on:
            raise self.raise_on[name]

    def _write(self, surface, buf, data):
        fill(buf, data)
        extra = self.overrun.get(surface, 0)
        if extra:
            fill_at = ctypes.addressof(buf) + len(data)
            ctypes.memmove(fill_at, b"X" * extra, extra)

    def _state_overrun(self, state, step):
        extra = (self.overrun.get("state", 0)
                 or self.overrun.get("state_" + step, 0))
        if extra:
            ctypes.memmove(ctypes.addressof(state) + 160,
                           b"X" * extra, extra)

    def hydro_init(self):
        self._enter("hydro_init")
        return self.init_rc

    def hydro_kx_keygen(self, kp):
        self._enter("hydro_kx_keygen")
        self._write("keygen", kp, b"P" * 32 + b"S" * 32)

    def hydro_kx_keygen_deterministic(self, kp, seed):
        self._enter("hydro_kx_keygen_deterministic")
        self.seen["seed"] = read(seed, 32)
        self._write("keygen_det", kp, b"D" * 32 + b"E" * 32)

    def hydro_kx_xx_1(self, state, p1, psk):
        self._enter("hydro_kx_xx_1")
        self.seen["xx1_psk"] = read(psk, 32)
        self._state_overrun(state, "xx1")
        self._write("xx1_packet", p1, b"1" * self.packet_sizes[0])
        return self.fail.get("xx1", 0)

    def hydro_kx_xx_2(self, state, p2, p1, psk, kp):
        self._enter("hydro_kx_xx_2")
        self.seen["xx2_packet1"] = read(p1, 32)
        self.seen["xx2_psk"] = read(psk, 32)
        self.seen["xx2_kp"] = read(kp, 64)
        self._state_overrun(state, "xx2")
        self._write("xx2_packet", p2, b"2" * self.packet_sizes[1])
        return self.fail.get("xx2", 0)

    def hydro_kx_xx_3(self, state, kp, p3, peer, p2, psk, static_kp):
        self._enter("hydro_kx_xx_3")
        self.seen["xx3_packet2"] = read(p2, 80)
        self.seen["xx3_psk"] = read(psk, 32)
        self.seen["xx3_static_kp"] = read(static_kp, 64)
        self._state_overrun(state, "xx3")
        self._write("xx3_session", kp, b"R" * 32 + b"T" * 32)
        self._write("xx3_packet", p3, b"3" * self.packet_sizes[2])
        self._write("xx3_peer", peer, b"S" * 32)
        return self.fail.get("xx3", 0)

    def hydro_kx_xx_4(self, state, kp, peer, p3, psk):
        self._enter("hydro_kx_xx_4")
        self.seen["xx4_packet3"] = read(p3, 48)
        self.seen["xx4_psk"] = read(psk, 32)
        self._state_overrun(state, "xx4")
        self._write("xx4_session", kp, b"T" * 32 + b"R" * 32)
        self._write("xx4_peer", peer, b"C" * 32)
        return self.fail.get("xx4", 0)

    def hydro_secretbox_encrypt(self, c, m, mlen, msg_id, ctx, key):
        self._enter("hydro_secretbox_encrypt")
        self.seen["encrypt"] = (read(m, mlen), mlen, msg_id,
                                read(ctx, 8), read(key, 32))
        self._write("encrypt_out", c,
                    b"C" * (mlen + h.SECRETBOX_HEADERBYTES))
        return self.fail.get("encrypt", 0)

    def hydro_secretbox_decrypt(self, m, c, clen, msg_id, ctx, key):
        self._enter("hydro_secretbox_decrypt")
        self.seen["decrypt"] = (read(c, clen), clen, msg_id,
                                read(ctx, 8), read(key, 32))
        self._write("decrypt_out", m,
                    b"M" * (clen - h.SECRETBOX_HEADERBYTES))
        return self.fail.get("decrypt", 0)


def install(lib, path="fake-libhydrogen.so"):
    h._lib = lib
    h._lib_path = path
    return lib


def reset_load():
    h._lib = None
    h._lib_path = None
    h._init_failed_paths.clear()


def snapshot(obj):
    return (obj._phase, obj.session, obj.peer_static_pk)


def secrets_wiped(obj):
    return (set(obj._state.raw) <= {0}
            and set(obj._kp.raw) <= {0}
            and (obj._psk is None or set(obj._psk.raw) <= {0}))


def main():
    # Negative control: the verdict helper itself must raise, plain
    # and -O alike, or every count below is meaningless.
    try:
        check(False, "negative control")
    except AssertionError as err:
        check(str(err) == "negative control",
              "check() negative control raised the wrong verdict")
    else:
        raise AssertionError("check(False) did not raise")

    saved_lib, saved_path = h._lib, h._lib_path
    saved_failed = set(h._init_failed_paths)
    saved_cdll = ctypes.CDLL
    saved_cwd = os.getcwd()
    saved_env = {k: os.environ.get(k)
                 for k in ("HYDROGEN_LIB", "NWN_MCP_PORT",
                           "NWN_MCP_TOKEN", "NWN_MCP_BIND")}
    saved_syspath = list(sys.path)
    try:
        run_legs()
    finally:
        h._lib, h._lib_path = saved_lib, saved_path
        h._init_failed_paths.clear()
        h._init_failed_paths.update(saved_failed)
        ctypes.CDLL = saved_cdll
        os.chdir(saved_cwd)
        for key, val in saved_env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        sys.path[:] = saved_syspath
    check((h._lib, h._lib_path) == (saved_lib, saved_path),
          "hydrogen globals restored after the run")
    check(ctypes.CDLL is saved_cdll, "ctypes.CDLL restored")
    check(os.getcwd() == saved_cwd, "cwd restored")
    check(sys.path == saved_syspath, "sys.path restored")
    check(CHECKS[0] + 1 == EXPECTED_CHECKS,
          "check denominator drifted: %d executed, %d pinned"
          % (CHECKS[0] + 1, EXPECTED_CHECKS))
    print("test_hydrogen_validators: PASS (%d checks)" % EXPECTED_CHECKS)


def run_legs():
    load_legs()
    signature_legs()
    keypair_legs()
    handshake_legs()
    sentinel_legs()
    secretbox_legs()
    shim_legs()
    cli_legs()


def load_legs():
    # --- cached identity: spelling, path-like, refusal reasons -----
    fake = install(FakeLib())
    check(h.load() is fake, "load() returns the cached lib")
    check(h.load("fake-libhydrogen.so") is fake,
          "load(same spelling) returns the cached lib")
    check(h.load("./fake-libhydrogen.so") is fake,
          "same file under a different spelling returns the cache")
    check(h.load(pathlib.Path("fake-libhydrogen.so")) is fake,
          "path-like naming the cached file returns the cache")
    before = (h._lib, h._lib_path, dict(fake.calls))
    expect(RuntimeError, "refusing to silently substitute",
           lambda: h.load("other.so"),
           "different path after load must not be silently ignored")
    expect(RuntimeError, "already loaded from",
           lambda: h.load(pathlib.Path("other.so")),
           "different path-like after load refused")
    # Path("") decodes to "." so it names the cwd, a different file:
    # refused as a substitution, not as an empty path. Pinned quirk.
    expect(RuntimeError, "refusing to silently substitute",
           lambda: h.load(pathlib.Path("")),
           "Path('') names the cwd and is refused as different")
    check((h._lib, h._lib_path, dict(fake.calls)) == before,
          "substitution refusals leave lib, path, and C calls unchanged")
    expect(ValueError, "path must not be empty",
           lambda: h.load(""), "empty path")
    expect(TypeError, "path must be a string or path-like, got int",
           lambda: h.load(123), "non-path path")
    expect(TypeError, "path must be a string or path-like, got bytes",
           lambda: h.load(b"fake-libhydrogen.so"), "bytes path")
    check((h._lib, h._lib_path) == (fake, "fake-libhydrogen.so"),
          "type/empty refusals leave the cached lib unchanged")

    # --- fresh load through a CDLL stub: env/default/explicit ------
    cdll_paths = []
    cdll_result = [None]

    def stub_cdll(path):
        cdll_paths.append(path)
        result = cdll_result[0]
        if isinstance(result, BaseException):
            raise result
        return result

    ctypes.CDLL = stub_cdll
    with tempfile.TemporaryDirectory() as tmp:
        # HYDROGEN_LIB set: wins, canonicalised, init counted once.
        reset_load()
        os.environ["HYDROGEN_LIB"] = os.path.join(tmp, "env-lib.so")
        cdll_result[0] = FakeLib()
        lib = h.load()
        check(lib is cdll_result[0], "env load returns the stub lib")
        check(cdll_paths[-1] == os.path.realpath(
            os.path.join(tmp, "env-lib.so")),
            "HYDROGEN_LIB path canonicalised for CDLL: %r"
            % (cdll_paths[-1],))
        check(h._lib_path == cdll_paths[-1],
              "cached path is the canonical env path")
        check(lib.calls == {"hydro_init": 1},
              "hydro_init entered exactly once: %r" % (lib.calls,))
        check(h.load(os.path.join(tmp, "./env-lib.so")) is lib,
              "env-loaded lib returned under another spelling")
        check(lib.calls == {"hydro_init": 1},
              "cached return does not re-enter hydro_init")

        # Explicit path wins over HYDROGEN_LIB.
        reset_load()
        cdll_result[0] = FakeLib()
        h.load(os.path.join(tmp, "explicit.so"))
        check(cdll_paths[-1] == os.path.realpath(
            os.path.join(tmp, "explicit.so")),
            "explicit path wins over HYDROGEN_LIB")

        # HYDROGEN_LIB empty: refused before CDLL, nothing cached.
        reset_load()
        os.environ["HYDROGEN_LIB"] = ""
        n_cdll = len(cdll_paths)
        expect(ValueError, "HYDROGEN_LIB must not be empty",
               h.load, "empty HYDROGEN_LIB")
        check(h._lib is None and len(cdll_paths) == n_cdll,
              "empty HYDROGEN_LIB: no CDLL call, nothing cached")

        # Env wins over a present ./libhydrogen-old.so; without env
        # the present default is used; absent default names the env.
        with open(os.path.join(tmp, "libhydrogen-old.so"), "wb"):
            pass
        os.chdir(tmp)
        reset_load()
        os.environ["HYDROGEN_LIB"] = os.path.join(tmp, "env-lib.so")
        cdll_result[0] = FakeLib()
        h.load()
        check(cdll_paths[-1].endswith("env-lib.so"),
              "HYDROGEN_LIB wins over ./libhydrogen-old.so")
        reset_load()
        del os.environ["HYDROGEN_LIB"]
        cdll_result[0] = FakeLib()
        h.load()
        check(cdll_paths[-1] == os.path.realpath(
            os.path.join(tmp, "libhydrogen-old.so")),
            "./libhydrogen-old.so present: default uses that path")
        os.remove(os.path.join(tmp, "libhydrogen-old.so"))
        reset_load()
        n_cdll = len(cdll_paths)
        expect(RuntimeError, "or set HYDROGEN_LIB to its path",
               h.load, "no env and no default file")
        check(h._lib is None and len(cdll_paths) == n_cdll,
              "absent default: no CDLL call, nothing cached")

        # Same relative spelling after a cwd change names a
        # different file and is refused; the absolute path is not.
        reset_load()
        cdll_result[0] = FakeLib()
        lib = h.load("rel-lib.so")
        sub = os.path.join(tmp, "sub")
        os.mkdir(sub)
        os.chdir(sub)
        expect(RuntimeError, "refusing to silently substitute",
               lambda: h.load("rel-lib.so"),
               "same spelling after cwd change refused")
        check(h.load(os.path.join(tmp, "rel-lib.so")) is lib,
              "absolute path to the loaded file returns the cache")
        os.chdir(tmp)

        # CDLL itself raising: propagates, nothing cached, retryable.
        reset_load()
        cdll_result[0] = OSError("cannot open shared object file")
        expect(OSError, "cannot open shared object file",
               lambda: h.load("missing.so"), "CDLL OSError propagates")
        check(h._lib is None and h._lib_path is None,
              "CDLL failure caches nothing")
        cdll_result[0] = FakeLib()
        check(h.load("missing.so") is cdll_result[0],
              "retry after CDLL failure succeeds")

        # Missing symbols: all nine named in order for a bare object;
        # exactly one named when exactly one is missing.
        reset_load()
        cdll_result[0] = object()
        err = expect(RuntimeError, "missing required symbols:",
                     lambda: h.load("bare.so"),
                     "missing symbols rejected at load")
        check(str(err).endswith(", ".join(h._REQUIRED_SYMBOLS)),
              "bare lib refusal names all nine symbols in order: %r"
              % str(err))
        check(h._lib is None, "failed load must not cache")
        partial = types.SimpleNamespace(**{
            name: (lambda: 0) for name in h._REQUIRED_SYMBOLS
            if name != "hydro_kx_xx_4"})
        cdll_result[0] = partial
        err = expect(RuntimeError, "missing required symbols:",
                     lambda: h.load("partial.so"),
                     "one missing symbol rejected at load")
        check(str(err).endswith("symbols: hydro_kx_xx_4"),
              "partial refusal names exactly the missing symbol: %r"
              % str(err))
        check(h._lib is None, "partial-symbol load caches nothing")

        # hydro_init nonzero: refused, no retry of the same path
        # (CDLL not re-entered), a different path still loads.
        reset_load()
        cdll_result[0] = FakeLib(init_rc=-1)
        expect(RuntimeError, "hydro_init failed",
               lambda: h.load("initfail.so"), "hydro_init nonzero")
        check(h._lib is None, "init failure caches nothing")
        n_cdll = len(cdll_paths)
        expect(RuntimeError, "hydro_init already failed",
               lambda: h.load("./initfail.so"),
               "init-failed path refused on retry, any spelling")
        check(len(cdll_paths) == n_cdll,
              "init-failed retry does not re-enter CDLL")
        cdll_result[0] = FakeLib()
        check(h.load("other-init.so") is cdll_result[0],
              "different path loads after an init failure elsewhere")
    ctypes.CDLL = _REAL_CDLL
    reset_load()


_REAL_CDLL = ctypes.CDLL


def signature_legs():
    # Full nine-symbol argtypes+restype table on real ctypes function
    # pointers (CFUNCTYPE callbacks, so no libc dependency).
    void_p = ctypes.c_void_p
    expected = {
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
    check(tuple(expected) == h._REQUIRED_SYMBOLS,
          "signature table covers exactly the required symbols")
    holder = types.SimpleNamespace(**{
        name: ctypes.CFUNCTYPE(ctypes.c_int)(lambda: 0)
        for name in h._REQUIRED_SYMBOLS})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        h._declare_signatures(holder)
    check(caught == [],
          "all-wrapped holder draws no warning: %r" % (caught,))
    for name, (argtypes, restype) in expected.items():
        fn = getattr(holder, name)
        check(fn.argtypes == argtypes,
              "%s argtypes pinned: %r" % (name, fn.argtypes))
        check(fn.restype is restype,
              "%s restype pinned: %r" % (name, fn.restype))

    # All-plain callables (test doubles): left alone, no warning.
    plain = types.SimpleNamespace(**{
        name: (lambda: 0) for name in h._REQUIRED_SYMBOLS})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        h._declare_signatures(plain)
    check(caught == [],
          "all-plain holder draws no warning: %r" % (caught,))

    # Mixed wrapped/unwrapped: RuntimeWarning naming the unwrapped.
    mixed = types.SimpleNamespace(**{
        name: (lambda: 0) for name in h._REQUIRED_SYMBOLS})
    mixed.hydro_init = ctypes.CFUNCTYPE(ctypes.c_int)(lambda: 0)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        h._declare_signatures(mixed)
    check(len(caught) == 1
          and issubclass(caught[0].category, RuntimeWarning),
          "mixed holder warns exactly once: %r" % (caught,))
    check("hydro_kx_xx_4" in str(caught[0].message)
          and "hydro_init" not in str(caught[0].message),
          "warning names unwrapped symbols only: %r"
          % str(caught[0].message))
    check(mixed.hydro_init.argtypes == []
          and mixed.hydro_init.restype is ctypes.c_int,
          "wrapped symbol still pinned in the mixed holder")


def keypair_legs():
    fake = install(FakeLib())
    pk, sk = b"p" * 32, b"s" * 32
    bad_views = (
        ("str", "x" * 32, TypeError, "must be bytes-like, got str"),
        ("None", None, TypeError, "must be bytes-like, got NoneType"),
        ("int", 7, TypeError, "must be bytes-like, got int"),
        ("31 bytes", b"x" * 31, ValueError,
         "must be exactly 32 bytes, got 31"),
        ("33 bytes", b"x" * 33, ValueError,
         "must be exactly 32 bytes, got 33"),
        ("non-byte memoryview",
         memoryview(array.array("I", [0] * 8)), TypeError,
         "byte-format memoryview, got format 'I'"),
        ("non-contiguous memoryview",
         memoryview(bytearray(64))[::2], TypeError,
         "contiguous memoryview"),
    )
    for label, bad, exc, needle in bad_views:
        for ctor, args in (
                (h.XXClient, (bad, sk)), (h.XXClient, (pk, bad)),
                (h.XXServer, (bad, sk)), (h.XXServer, (pk, bad))):
            expect(exc, needle, lambda c=ctor, a=args: c(*a),
                   "%s %s" % (ctor.__name__, label))
    check(fake.calls == {},
          "keypair refusals enter no C call: %r" % (fake.calls,))
    # The 31+33 / 33+31 splits name the offending half (pk first),
    # not the 64-byte total.
    expect(ValueError, "static_pk must be exactly 32 bytes, got 31",
           lambda: h.XXClient(b"p" * 31, b"s" * 33), "31+33 split")
    expect(ValueError, "static_pk must be exactly 32 bytes, got 33",
           lambda: h.XXServer(b"p" * 33, b"s" * 31), "33+31 split")
    # bytearray and byte-format memoryview inputs are accepted.
    client = h.XXClient(bytearray(pk), memoryview(sk))
    check(snapshot(client) == ("new", None, None),
          "bytearray/memoryview keypair constructs in phase new")
    client.close()

    # psk matrix, including None (NULL) versus all-zero distinction.
    for label, bad, exc, needle in bad_views:
        if label == "None":
            continue  # psk=None is the valid NULL mode, legged below
        expect(exc, needle.replace("must be", "psk must be", 1),
               lambda b=bad: h.XXClient(pk, sk, psk=b),
               "psk %s" % label)
    check(fake.calls == {},
          "psk refusals enter no C call: %r" % (fake.calls,))
    none_client = h.XXClient(pk, sk, psk=None)
    check(none_client.packet1() == b"1" * 32,
          "psk=None handshake packet1 succeeds")
    check(fake.seen["xx1_psk"] is None,
          "psk=None crosses the boundary as NULL")
    zero_client = h.XXClient(pk, sk, psk=b"\x00" * 32)
    zero_client.packet1()
    check(fake.seen["xx1_psk"] == b"\x00" * 32,
          "all-zero psk crosses as a 32-byte buffer, not NULL")
    ba_client = h.XXClient(pk, sk, psk=bytearray(b"z" * 32))
    ba_client.packet1()
    check(fake.seen["xx1_psk"] == b"z" * 32,
          "bytearray psk content crosses the boundary")

    # Seed matrix plus deterministic success readback (pk/sk split
    # and the seed bytes themselves, so a swap cannot pass).
    for label, bad, exc, needle in bad_views:
        expect(exc, needle,
               lambda b=bad: h.keygen_deterministic(b),
               "seed %s" % label)
    check("hydro_kx_keygen_deterministic" not in fake.calls,
          "seed refusals enter no C call")
    check(h.keygen_deterministic(b"q" * 32) == (b"D" * 32, b"E" * 32),
          "deterministic keygen split read back exactly")
    check(fake.seen["seed"] == b"q" * 32,
          "seed bytes cross the boundary exactly")
    check(h.keygen_deterministic(bytearray(b"r" * 32))
          == (b"D" * 32, b"E" * 32),
          "bytearray seed accepted")
    check(fake.seen["seed"] == b"r" * 32,
          "bytearray seed content crosses exactly")
    check(h.keygen() == (b"P" * 32, b"S" * 32),
          "keygen split read back exactly")
    check(fake.calls.get("hydro_kx_keygen") == 1,
          "keygen entered C exactly once")


def handshake_legs():
    fake = install(FakeLib())
    client = h.XXClient(b"c" * 32, b"d" * 32)
    server = h.XXServer(b"s" * 32, b"t" * 32)
    expect(RuntimeError, "finish() called in phase 'new'",
           lambda: client.finish(b"x" * 80),
           "client finish before packet1")
    expect(RuntimeError, "finish() called in phase 'new'",
           lambda: server.finish(b"x" * 48),
           "server finish before answer")
    check(fake.calls == {},
          "out-of-order refusals enter no C call: %r" % (fake.calls,))

    # Packet validation refusals are retryable: phase and secrets
    # unchanged, no C entry, the correct packet then succeeds.
    for bad, exc, needle in (
            (b"x" * 31, ValueError,
             "packet1 must be exactly 32 bytes, got 31"),
            (b"x" * 33, ValueError,
             "packet1 must be exactly 32 bytes, got 33"),
            ("x" * 32, TypeError, "packet1 must be bytes-like"),
            (None, TypeError, "packet1 must be bytes-like")):
        expect(exc, needle, lambda b=bad: server.answer(b),
               "server.answer bad packet1 %r" % (bad,))
    check(snapshot(server) == ("new", None, None),
          "answer validation refusals leave the server in phase new")
    check(fake.calls == {},
          "answer validation refusals enter no C call")

    p1 = client.packet1()
    check(p1 == b"1" * 32, "packet1 content exact")
    expect(RuntimeError, "packet1() called in phase 'packet1-sent'",
           client.packet1, "double packet1")
    p2 = server.answer(p1)
    check(p2 == b"2" * 80, "packet2 content exact")
    check(fake.seen["xx2_packet1"] == p1,
          "packet1 bytes cross into xx_2 exactly")
    check(fake.seen["xx2_kp"] == b"s" * 32 + b"t" * 32,
          "server static keypair crosses into xx_2 in pk+sk order")
    expect(RuntimeError, "answer() called in phase 'answered'",
           lambda: server.answer(p1), "double answer")

    for bad, exc, needle in (
            (b"x" * 79, ValueError,
             "packet2 must be exactly 80 bytes, got 79"),
            (b"x" * 81, ValueError,
             "packet2 must be exactly 80 bytes, got 81"),
            ("x" * 80, TypeError, "packet2 must be bytes-like")):
        expect(exc, needle, lambda b=bad: client.finish(b),
               "client.finish bad packet2")
    check(snapshot(client) == ("packet1-sent", None, None),
          "finish validation refusals are retryable (phase kept)")
    check("hydro_kx_xx_3" not in fake.calls,
          "finish validation refusals enter no xx_3 call")

    p3 = client.finish(p2)
    check(p3 == b"3" * 48, "packet3 content exact")
    check(fake.seen["xx3_packet2"] == p2,
          "packet2 bytes cross into xx_3 exactly")
    check(fake.seen["xx3_static_kp"] == b"c" * 32 + b"d" * 32,
          "client static keypair crosses into xx_3 in pk+sk order")
    check(client.session == (b"R" * 32, b"T" * 32),
          "client session split exact")
    check(client.peer_static_pk == b"S" * 32,
          "client peer_static_pk exact")
    check(snapshot(client)[0] == "done", "client phase done")
    check(secrets_wiped(client),
          "client secrets wiped on done")
    expect(RuntimeError, "finish() called in phase 'done'",
           lambda: client.finish(p2), "double finish")

    for bad, exc, needle in (
            (b"x" * 47, ValueError,
             "packet3 must be exactly 48 bytes, got 47"),
            (b"x" * 49, ValueError,
             "packet3 must be exactly 48 bytes, got 49"),
            ("x" * 48, TypeError, "packet3 must be bytes-like")):
        expect(exc, needle, lambda b=bad: server.finish(b),
               "server.finish bad packet3")
    check(snapshot(server) == ("answered", None, None),
          "server finish validation refusals are retryable")
    check("hydro_kx_xx_4" not in fake.calls,
          "server finish validation refusals enter no xx_4 call")
    server.finish(p3)
    check(fake.seen["xx4_packet3"] == p3,
          "packet3 bytes cross into xx_4 exactly")
    check(server.session == (b"T" * 32, b"R" * 32),
          "server session split exact (mirror of client)")
    check(server.peer_static_pk == b"C" * 32,
          "server peer_static_pk exact")
    check(secrets_wiped(server), "server secrets wiped on done")
    expect(RuntimeError, "finish() called in phase 'done'",
           lambda: server.finish(p3), "server double finish")
    check(fake.calls == {"hydro_kx_xx_1": 1, "hydro_kx_xx_2": 1,
                         "hydro_kx_xx_3": 1, "hydro_kx_xx_4": 1},
          "happy path entered each C step exactly once: %r"
          % (fake.calls,))

    # Per-step rc failure: terminal phase, cleared session/peer,
    # wiped secrets, retry refused without re-entering C.
    def rc_leg(step, make, drive, retry):
        lib = install(FakeLib(fail={step: -1}))
        obj = make()
        expect(RuntimeError,
               "hydro_kx_xx_%s failed" % step[-1],
               lambda: drive(obj), "%s rc=-1" % step)
        check(snapshot(obj) == ("failed", None, None),
              "%s failure is terminal with cleared state" % step)
        check(secrets_wiped(obj), "%s failure wipes secrets" % step)
        calls = dict(lib.calls)
        expect(RuntimeError, "called in phase 'failed'",
               lambda: retry(obj), "retry after %s failure" % step)
        check(lib.calls == calls,
              "retry after %s failure re-enters no C call" % step)

    rc_leg("xx1", lambda: h.XXClient(b"c" * 32, b"d" * 32),
           lambda o: o.packet1(), lambda o: o.packet1())
    rc_leg("xx2", lambda: h.XXServer(b"s" * 32, b"t" * 32),
           lambda o: o.answer(b"x" * 32), lambda o: o.answer(b"x" * 32))
    def client_sent():
        obj = h.XXClient(b"c" * 32, b"d" * 32)
        obj.packet1()
        return obj
    rc_leg("xx3", client_sent,
           lambda o: o.finish(b"x" * 80), lambda o: o.finish(b"x" * 80))
    def server_answered():
        obj = h.XXServer(b"s" * 32, b"t" * 32)
        obj.answer(b"x" * 32)
        return obj
    rc_leg("xx4", server_answered,
           lambda o: o.finish(b"x" * 48), lambda o: o.finish(b"x" * 48))

    # Exceptions raised inside the fake are terminal too, and the
    # original exception propagates unwrapped.
    install(FakeLib(raise_on={"hydro_kx_xx_1":
                              ValueError("fake xx_1 boom")}))
    boom = h.XXClient(b"c" * 32, b"d" * 32)
    expect(ValueError, "fake xx_1 boom", boom.packet1,
           "exception inside xx_1 propagates")
    check(snapshot(boom) == ("failed", None, None)
          and secrets_wiped(boom),
          "exception inside xx_1 is terminal and wipes secrets")
    install(FakeLib(raise_on={"hydro_kx_xx_4":
                              KeyError("fake xx_4 boom")}))
    boom_server = h.XXServer(b"s" * 32, b"t" * 32)
    boom_server.answer(b"x" * 32)
    expect(KeyError, "fake xx_4 boom",
           lambda: boom_server.finish(b"x" * 48),
           "exception inside xx_4 propagates")
    check(snapshot(boom_server) == ("failed", None, None),
          "exception inside xx_4 is terminal")

    # close(): idempotent, clears session/peer, wipes, refuses use.
    install(FakeLib())
    done_client = h.XXClient(b"c" * 32, b"d" * 32)
    done_server = h.XXServer(b"s" * 32, b"t" * 32)
    done_client.finish(done_server.answer(done_client.packet1()))
    check(done_client.session is not None,
          "pre-close session present")
    done_client.close()
    check(snapshot(done_client) == ("closed", None, None),
          "close clears session/peer and lands in phase closed")
    check(secrets_wiped(done_client), "close wipes secrets")
    done_client.close()
    check(snapshot(done_client) == ("closed", None, None),
          "close is idempotent")
    expect(RuntimeError, "packet1() called in phase 'closed'",
           done_client.packet1, "use after close (packet1)")
    expect(RuntimeError, "finish() called in phase 'closed'",
           lambda: done_client.finish(b"x" * 80),
           "use after close (client finish)")
    fresh_server = h.XXServer(b"s" * 32, b"t" * 32)
    fresh_server.close()
    expect(RuntimeError, "answer() called in phase 'closed'",
           lambda: fresh_server.answer(b"x" * 32),
           "use after close (answer)")

    # Context manager: exit closes, on success and on exception.
    with h.XXClient(b"c" * 32, b"d" * 32) as ctx_client:
        check(ctx_client.packet1() == b"1" * 32,
              "context-manager client packet1 works")
    check(snapshot(ctx_client) == ("closed", None, None)
          and secrets_wiped(ctx_client),
          "context-manager exit closes and wipes")
    try:
        with h.XXServer(b"s" * 32, b"t" * 32) as ctx_server:
            raise ValueError("body boom")
    except ValueError:
        check(True, "context-manager body exception propagates")
    check(snapshot(ctx_server) == ("closed", None, None),
          "context-manager exit closes on exception too")


def sentinel_legs():
    # Full new-ABI packet sizes (the original wrong-ABI witness).
    install(FakeLib(packet_sizes=(48, 96, 64)))
    wide = h.XXClient(b"c" * 32, b"d" * 32)
    expect(RuntimeError, "hydro_kx_xx_1 wrote past the 32-byte",
           wide.packet1,
           "48-byte packet1 from new-ABI lib rejected")
    check(snapshot(wide) == ("failed", None, None),
          "packet1 sentinel trip is terminal")
    wide_server = h.XXServer(b"s" * 32, b"t" * 32)
    expect(RuntimeError, "hydro_kx_xx_2 wrote past the 80-byte",
           lambda: wide_server.answer(b"x" * 32),
           "96-byte packet2 from new-ABI lib rejected")
    check(snapshot(wide_server) == ("failed", None, None),
          "packet2 sentinel trip is terminal")

    # One-byte tail overrun on every guarded surface.
    def overrun_leg(surface, make, drive, needle):
        install(FakeLib(overrun={surface: 1}))
        obj = make()
        expect(RuntimeError, needle, lambda: drive(obj),
               "one-byte overrun on %s" % surface)
        return obj

    overrun_leg("keygen", lambda: None, lambda o: h.keygen(),
                "hydro_kx_keygen wrote past the 64-byte")
    overrun_leg("keygen_det", lambda: None,
                lambda o: h.keygen_deterministic(b"q" * 32),
                "hydro_kx_keygen_deterministic wrote past the 64-byte")
    obj = overrun_leg("xx1_packet",
                      lambda: h.XXClient(b"c" * 32, b"d" * 32),
                      lambda o: o.packet1(),
                      "hydro_kx_xx_1 wrote past the 32-byte")
    check(snapshot(obj)[0] == "failed",
          "xx1 packet overrun is terminal")
    obj = overrun_leg("xx2_packet",
                      lambda: h.XXServer(b"s" * 32, b"t" * 32),
                      lambda o: o.answer(b"x" * 32),
                      "hydro_kx_xx_2 wrote past the 80-byte")
    check(snapshot(obj)[0] == "failed",
          "xx2 packet overrun is terminal")

    def client_sent():
        obj = h.XXClient(b"c" * 32, b"d" * 32)
        obj.packet1()
        return obj

    def server_answered():
        obj = h.XXServer(b"s" * 32, b"t" * 32)
        obj.answer(b"x" * 32)
        return obj

    for surface, size in (("xx3_packet", 48), ("xx3_session", 64),
                          ("xx3_peer", 32)):
        obj = overrun_leg(surface, client_sent,
                          lambda o: o.finish(b"x" * 80),
                          "hydro_kx_xx_3 wrote past the %d-byte" % size)
        check(snapshot(obj) == ("failed", None, None),
              "%s overrun is terminal with cleared state" % surface)
    for surface, size in (("xx4_session", 64), ("xx4_peer", 32)):
        obj = overrun_leg(surface, server_answered,
                          lambda o: o.finish(b"x" * 48),
                          "hydro_kx_xx_4 wrote past the %d-byte" % size)
        check(snapshot(obj) == ("failed", None, None),
              "%s overrun is terminal with cleared state" % surface)
    # State tail overrun at each step that checks it.
    obj = overrun_leg("state_xx1",
                      lambda: h.XXClient(b"c" * 32, b"d" * 32),
                      lambda o: o.packet1(),
                      "hydro_kx_xx_1 wrote past the 160-byte")
    check(snapshot(obj)[0] == "failed",
          "state overrun at xx_1 is terminal")
    obj = overrun_leg("state_xx2",
                      lambda: h.XXServer(b"s" * 32, b"t" * 32),
                      lambda o: o.answer(b"x" * 32),
                      "hydro_kx_xx_2 wrote past the 160-byte")
    check(snapshot(obj)[0] == "failed",
          "state overrun at xx_2 is terminal")
    obj = overrun_leg("state_xx3", client_sent,
                      lambda o: o.finish(b"x" * 80),
                      "hydro_kx_xx_3 wrote past the 160-byte")
    check(snapshot(obj)[0] == "failed",
          "state overrun at xx_3 is terminal")
    obj = overrun_leg("state_xx4", server_answered,
                      lambda o: o.finish(b"x" * 48),
                      "hydro_kx_xx_4 wrote past the 160-byte")
    check(snapshot(obj)[0] == "failed",
          "state overrun at xx_4 is terminal")
    # Secretbox output buffers, both directions.
    overrun_leg("encrypt_out", lambda: None,
                lambda o: h.secretbox_encrypt(b"hi", 1, b"ctxctx12",
                                              b"k" * 32),
                "hydro_secretbox_encrypt wrote past the 38-byte")
    overrun_leg("decrypt_out", lambda: None,
                lambda o: h.secretbox_decrypt(b"x" * 40, 1,
                                              b"ctxctx12", b"k" * 32),
                "hydro_secretbox_decrypt wrote past the 4-byte")

    # A tail byte equal to the 0xA5 sentinel is indistinguishable
    # from an untouched tail: pinned as the known witness limit.
    class SentinelByteLib(FakeLib):
        def hydro_kx_xx_1(self, state, p1, psk):
            self._enter("hydro_kx_xx_1")
            fill(p1, b"1" * 32 + b"\xa5")
            return 0
    install(SentinelByteLib())
    limit_client = h.XXClient(b"c" * 32, b"d" * 32)
    check(limit_client.packet1() == b"1" * 32,
          "sentinel-valued tail byte passes (known witness limit)")


def secretbox_legs():
    check(h.SECRETBOX_HEADERBYTES == 36,
          "SECRETBOX_HEADERBYTES pinned at 36")
    check(h.MAX_SECRETBOX_BYTES == 16 * 1024 * 1024,
          "MAX_SECRETBOX_BYTES pinned at 16 MiB")
    fake = install(FakeLib())
    ctx, key = b"ctxctx12", b"k" * 32
    out = h.secretbox_encrypt(b"hi", 2 ** 63, ctx, key)
    check(out == b"C" * (2 + 36), "encrypt output content exact")
    check(fake.seen["encrypt"] == (b"hi", 2, 2 ** 63, ctx, key),
          "encrypt inputs cross the boundary exactly")
    check(h.secretbox_encrypt(b"", 0, ctx, key) == b"C" * 36,
          "empty msg encrypts to header-only output")
    check(fake.seen["encrypt"][1] == 0,
          "empty msg crosses with length 0")
    check(len(h.secretbox_encrypt(b"hi", 2 ** 64 - 1, ctx, key))
          == 38, "msg_id 2**64-1 accepted")
    plain = h.secretbox_decrypt(b"x" * 40, 1, ctx, key)
    check(plain == b"M" * 4, "decrypt output content exact")
    check(fake.seen["decrypt"] == (b"x" * 40, 40, 1, ctx, key),
          "decrypt inputs cross the boundary exactly")
    check(h.secretbox_decrypt(b"x" * 36, 0, ctx, key) == b"",
          "header-only cipher decrypts to empty plaintext")
    check(fake.calls.get("hydro_secretbox_decrypt") == 2,
          "header-only cipher still enters decrypt C call")

    # Symmetric validation matrix: every refusal in both directions,
    # message pinned, zero C entries.
    calls_before = dict(fake.calls)
    for direction, fn, payload in (
            ("encrypt", h.secretbox_encrypt, b"hi"),
            ("decrypt", h.secretbox_decrypt, b"x" * 40)):
        for bad_id in (True, "1", 1.5, None):
            expect(TypeError, "msg_id must be an int",
                   lambda f=fn, p=payload, i=bad_id: f(p, i, ctx, key),
                   "%s msg_id %r" % (direction, bad_id))
        for bad_id in (-1, 2 ** 64):
            expect(ValueError, "msg_id must be in [0, 2**64)",
                   lambda f=fn, p=payload, i=bad_id: f(p, i, ctx, key),
                   "%s msg_id %r" % (direction, bad_id))
        expect(TypeError, "must be bytes-like",
               lambda f=fn: f("hi", 1, ctx, key),
               "%s str payload" % direction)
        expect(TypeError, "ctx8 must be bytes-like",
               lambda f=fn, p=payload: f(p, 1, "ctxctx12", key),
               "%s str ctx" % direction)
        expect(TypeError, "ctx8 must be bytes-like, got NoneType",
               lambda f=fn, p=payload: f(p, 1, None, key),
               "%s None ctx (no silent zero buffer)" % direction)
        expect(TypeError, "key32 must be bytes-like, got NoneType",
               lambda f=fn, p=payload: f(p, 1, ctx, None),
               "%s None key (no silent zero buffer)" % direction)
        expect(ValueError, "ctx8 must be exactly 8 bytes, got 5",
               lambda f=fn, p=payload: f(p, 1, b"short", key),
               "%s short ctx" % direction)
        expect(ValueError, "ctx8 must be exactly 8 bytes, got 9",
               lambda f=fn, p=payload: f(p, 1, b"ctxctx123", key),
               "%s long ctx" % direction)
        expect(TypeError, "key32 must be bytes-like",
               lambda f=fn, p=payload: f(p, 1, ctx, "k" * 32),
               "%s str key" % direction)
        expect(ValueError, "key32 must be exactly 32 bytes, got 31",
               lambda f=fn, p=payload: f(p, 1, ctx, b"k" * 31),
               "%s short key" % direction)
        expect(ValueError, "key32 must be exactly 32 bytes, got 33",
               lambda f=fn, p=payload: f(p, 1, ctx, b"k" * 33),
               "%s long key" % direction)
    expect(ValueError, "cap is 16777216",
           lambda: h.secretbox_encrypt(
               b"x" * (h.MAX_SECRETBOX_BYTES + 1), 1, ctx, key),
           "oversized msg refused at the pinned cap")
    expect(ValueError, "cap is 16777216",
           lambda: h.secretbox_decrypt(
               b"x" * (h.MAX_SECRETBOX_BYTES + 1), 1, ctx, key),
           "oversized cipher refused at the pinned cap")
    check(fake.calls == calls_before,
          "secretbox validation refusals enter no C call")

    # Exact-cap legs (content length and edges, not just length).
    big = h.secretbox_encrypt(b"x" * h.MAX_SECRETBOX_BYTES, 1, ctx, key)
    check(len(big) == h.MAX_SECRETBOX_BYTES + 36
          and big[:1] == b"C" and big[-1:] == b"C",
          "exact-cap msg encrypts to cap+header output")
    del big
    big_plain = h.secretbox_decrypt(b"x" * h.MAX_SECRETBOX_BYTES,
                                    1, ctx, key)
    check(len(big_plain) == h.MAX_SECRETBOX_BYTES - 36
          and big_plain[:1] == b"M" and big_plain[-1:] == b"M",
          "exact-cap cipher decrypts to cap-header plaintext")
    del big_plain

    # Short cipher: None with NO decrypt entry (distinct from a
    # verification failure, which enters C and returns rc!=0).
    calls_before = dict(fake.calls)
    check(h.secretbox_decrypt(b"", 1, ctx, key) is None,
          "empty cipher decrypts to None")
    check(h.secretbox_decrypt(b"x" * 35, 1, ctx, key) is None,
          "sub-header cipher decrypts to None")
    check(fake.calls == calls_before,
          "short-cipher None enters no decrypt C call")
    install(FakeLib(fail={"decrypt": -1}))
    check(h.secretbox_decrypt(b"x" * 40, 1, ctx, key) is None,
          "verification failure (rc!=0) decrypts to None")
    check(h._lib.calls.get("hydro_secretbox_decrypt") == 1,
          "verification-failure None did enter the decrypt C call")
    install(FakeLib(fail={"encrypt": -1}))
    expect(RuntimeError, "hydro_secretbox_encrypt failed",
           lambda: h.secretbox_encrypt(b"hi", 1, ctx, key),
           "encrypt rc!=0 raises")
    check(h._lib.calls.get("hydro_secretbox_encrypt") == 1,
          "encrypt rc failure entered C exactly once")


def shim_legs():
    sys.path.insert(0, os.path.join(ROOT, "prototype"))
    try:
        import hydrogen as proto_hydrogen
    finally:
        sys.path.remove(os.path.join(ROOT, "prototype"))
    for name in ("XXClient", "XXServer", "keygen",
                 "keygen_deterministic", "load",
                 "secretbox_encrypt", "secretbox_decrypt"):
        check(getattr(proto_hydrogen, name) is getattr(h, name),
              "prototype shim %s is the src implementation" % name)
    check(proto_hydrogen.SECRETBOX_HEADERBYTES == 36
          and proto_hydrogen.MAX_SECRETBOX_BYTES == 16 * 1024 * 1024,
          "prototype shim constants match the pinned values")


def cli_legs():
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.join(ROOT, "src")
    env["NWN_MCP_PORT"] = "not-a-port"
    env.pop("NWN_MCP_TOKEN", None)
    env.pop("HYDROGEN_LIB", None)

    def run_cli(args, extra_env=None):
        run_env = dict(env)
        if extra_env:
            run_env.update(extra_env)
        return subprocess.run(
            [sys.executable, "-m", "nwn_dm_mcp", *args],
            capture_output=True, text=True, timeout=30, env=run_env,
            input="")

    def cli_leg(args, rc, out_needle, err_needle, label,
                extra_env=None):
        proc = run_cli(args, extra_env)
        check(proc.returncode == rc,
              "%s: rc %d, want %d (stderr %r)"
              % (label, proc.returncode, rc, proc.stderr))
        if out_needle is None:
            check(proc.stdout == "",
                  "%s: stdout not empty: %r" % (label, proc.stdout))
        else:
            check(out_needle in proc.stdout,
                  "%s: stdout lacks %r: %r"
                  % (label, out_needle, proc.stdout))
        if err_needle is None:
            check(proc.stderr == "",
                  "%s: stderr not empty: %r" % (label, proc.stderr))
        else:
            check(err_needle in proc.stderr,
                  "%s: stderr lacks %r: %r"
                  % (label, err_needle, proc.stderr))
        check("Traceback" not in proc.stderr,
              "%s: traceback leaked: %r" % (label, proc.stderr))
        return proc

    # --help and stdio ignore the malformed NWN_MCP_PORT entirely.
    proc = cli_leg(["--help"], 0, "usage: nwn-dm-mcp", None, "--help")
    for needle in ("NWN:EE DM MCP server (stdio by default)",
                   "--http", "--bind", "--http-port",
                   "default 8765 or NWN_MCP_PORT"):
        check(needle in proc.stdout,
              "--help stdout names %r" % needle)
    cli_leg([], 0, None, "nwn-dm-mcp server ready (stdio)",
            "stdio empty input")
    # HTTP-only flags without --http, singly and together.
    cli_leg(["--http-port", "9999"], 2, None,
            "--bind/--http-port require --http", "--http-port alone")
    cli_leg(["--bind", "127.0.0.1"], 2, None,
            "--bind/--http-port require --http", "--bind alone")
    cli_leg(["--bind", "127.0.0.1", "--http-port", "9999"], 2, None,
            "--bind/--http-port require --http",
            "--bind plus --http-port without --http")
    # Malformed env port only bites on the HTTP path.
    cli_leg(["--http"], 2, None,
            "NWN_MCP_PORT must be plain ASCII digits",
            "--http with malformed NWN_MCP_PORT")
    # Valid env port and boundary ports reach the token gate (no
    # token configured, so nothing starts serving).
    cli_leg(["--http"], 2, None, "NWN_MCP_TOKEN is not set",
            "--http with valid NWN_MCP_PORT",
            extra_env={"NWN_MCP_PORT": "8765"})
    cli_leg(["--http", "--http-port", "65535"], 2, None,
            "NWN_MCP_TOKEN is not set", "--http-port 65535 accepted")
    cli_leg(["--http", "--http-port", "1"], 2, None,
            "NWN_MCP_TOKEN is not set", "--http-port 1 accepted")
    # Out-of-range and non-numeric ports.
    cli_leg(["--http", "--http-port", "70000"], 2, None,
            "HTTP port must be in 1..65535, got 70000",
            "--http-port 70000")
    cli_leg(["--http", "--http-port", "0"], 2, None,
            "HTTP port must be in 1..65535, got 0", "--http-port 0")
    cli_leg(["--http", "--http-port=-1"], 2, None,
            "HTTP port must be in 1..65535, got -1",
            "--http-port -1")
    cli_leg(["--http", "--http-port", "abc"], 2, None,
            "invalid int value", "--http-port non-numeric")


if __name__ == "__main__":
    main()
