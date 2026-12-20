#!/usr/bin/env python3
"""Regression tests for #378 (rig tap family: tap_prod/tap_cast/
tap_session/pump_trace) with a fake gdb stub.

Run: python3 tests/test_tap_family_378.py
"""
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(HERE, "..", "rig")


class FakeMemoryError(Exception):
    pass


class FakeFrame:
    def __init__(self, stub):
        self.stub = stub

    def read_register(self, name):
        return self.stub.regs[name]


class FakeInferior:
    def __init__(self, stub):
        self.stub = stub

    def read_memory(self, addr, n):
        for base, data in self.stub.mem.items():
            if base <= addr < base + len(data):
                chunk = data[addr - base:addr - base + n]
                if len(chunk) < n:
                    raise FakeMemoryError("short region")
                return chunk
        raise FakeMemoryError("unmapped 0x%x" % addr)


class Stub:
    def __init__(self, fail_substr=None, pending_substr=None,
                 finish_fails=False):
        self.regs = {}
        self.mem = {}
        self.executed = []
        self.bps = []
        self.finish_bps = []
        self.fail_substr = fail_substr
        self.pending_substr = pending_substr
        self.finish_fails = finish_fails
        stub = self

        class Breakpoint:
            def __init__(self, spec, bp_type=None):
                if stub.fail_substr and stub.fail_substr in spec:
                    raise RuntimeError("no symbol " + spec)
                self.spec = spec
                self.location = "loc:" + spec
                self.pending = bool(stub.pending_substr
                                    and stub.pending_substr in spec)
                self.deleted = False
                self.delete_fails = False
                stub.bps.append(self)

            def delete(self):
                if self.delete_fails:
                    raise RuntimeError("delete refused")
                self.deleted = True

        class FinishBreakpoint:
            def __init__(self, frame, internal=False):
                if stub.finish_fails:
                    raise RuntimeError("no finish bp")
                self.return_value = 3
                stub.finish_bps.append(self)

        gdb = types.ModuleType("gdb")
        gdb.Breakpoint = Breakpoint
        gdb.FinishBreakpoint = FinishBreakpoint
        gdb.BP_BREAKPOINT = 1
        gdb.MemoryError = FakeMemoryError
        gdb.execute = lambda cmd: stub.executed.append(cmd)
        gdb.selected_frame = lambda: FakeFrame(stub)
        gdb.newest_frame = lambda: FakeFrame(stub)
        gdb.selected_inferior = lambda: FakeInferior(stub)
        gdb.write = lambda s: None
        self.gdb = gdb


def load(fname, stub=None, env=None):
    stub = stub or Stub()
    tmp = tempfile.mkdtemp(prefix="tap378-")
    logpath = os.path.join(tmp, "nested", "capture.log")
    old = dict(os.environ)
    os.environ["NWN_TAP_LOG"] = logpath
    os.environ.pop("NWN_TAP_EXAMINE", None)
    os.environ.pop("NWN_TAP_LOG_MAX", None)
    if env:
        os.environ.update(env)
    sys.modules["gdb"] = stub.gdb
    ns = {"__name__": "tap_under_test"}
    try:
        with open(os.path.join(RIG, fname)) as f:
            code = compile(f.read(), fname, "exec")
        exec(code, ns)
    finally:
        os.environ.clear()
        os.environ.update(old)
    return ns, stub, logpath


def readlog(logpath):
    with open(logpath) as f:
        return f.read()


def test_session_arms_all_including_prod_handlers():
    ns, stub, logpath = load("tap_session.py")
    text = readlog(logpath)
    assert "armed 9/9" in text, text
    assert "verdict=ARMED" in text, text
    assert "FAILED" not in text, text
    assert "examine" in text and "skipped" in text, text
    assert "continue" in stub.executed, stub.executed
    assert any("SIGUSR1" in c for c in stub.executed)
    assert any("SIGUSR2" in c for c in stub.executed)
    assert any("breakpoint pending off" in c for c in stub.executed)


def test_failed_and_pending_arm_not_armed_but_continues():
    for kwargs in ({"fail_substr": "GetSpellUsesLeft"},
                   {"pending_substr": "GetSpellUsesLeft"}):
        ns, stub, logpath = load("tap_session.py", Stub(**kwargs))
        text = readlog(logpath)
        assert "verdict=NOT-ARMED" in text, text
        assert "GetSpellUsesLeft" in text.split("failed=")[1], text
        assert "continue" in stub.executed, stub.executed


def test_prod_and_cast_arm_verdicts_and_signals():
    for fname, total in (("tap_prod.py", "6/6"), ("tap_cast.py", "5/5")):
        ns, stub, logpath = load(fname)
        text = readlog(logpath)
        assert ("armed " + total) in text, text
        assert "verdict=ARMED" in text, text
        assert any("SIGUSR2" in c for c in stub.executed), stub.executed
        assert "continue" in stub.executed


def _prod_setup(ns, stub, name="input", major=0x06, minor=0x12,
                buf=b"p\x06\x12HELLO", cursor=3, blen=None):
    thisp, bufp = 0x100000, 0x200000
    if blen is None:
        blen = len(buf)
    stub.mem[thisp] = (bufp.to_bytes(8, "little") + b"\x00" * 0x30
                       + blen.to_bytes(4, "little")
                       + cursor.to_bytes(4, "little") + b"\x00" * 8)
    # buffer ptr lives at this+0x38: rebuild region properly
    region = bytearray(0x50)
    region[0x38:0x40] = bufp.to_bytes(8, "little")
    region[0x40:0x44] = blen.to_bytes(4, "little")
    region[0x44:0x48] = cursor.to_bytes(4, "little")
    stub.mem[thisp] = bytes(region)
    stub.mem[bufp] = buf + b"\x00" * 64
    stub.regs = {"rdi": thisp, "rsi": 0x300000, "rdx": minor}
    return ns["ProdBP"]("spec-" + name, name, major)


def test_dump_cursor_empty_truncation_login_redact_major():
    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub)
    assert bp.stop() is False
    text = readlog(logpath)
    assert "48454c4c4f" in text, text  # HELLO only, from cursor
    assert "700612" not in text.split("handler=input")[1], text

    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, buf=b"p\x06\x12", cursor=3)
    bp.stop()
    assert "n=0" in readlog(logpath) and "empty" in readlog(logpath)

    ns, stub, logpath = load("tap_cast.py")
    big = b"p\x06\x12" + b"A" * 20000
    bp = _prod_setup(ns, stub, buf=big, cursor=3)
    bp.stop()
    text = readlog(logpath)
    assert "truncated" in text and "buflen=20003" in text, text[:2000]

    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, name="login", major=0x02, minor=0x01,
                     buf=b"p\x02\x01SECRETCHAT", cursor=3)
    bp.stop()
    text = readlog(logpath)
    assert "redacted" in text, text
    assert "SECRETCHAT".encode().hex() not in text, text

    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, buf=b"p\x09\x12HELLO", cursor=3)
    bp.stop()
    assert "major-mismatch" in readlog(logpath)

    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, cursor=99)
    bp.stop()
    assert "cursor-past-buflen" in readlog(logpath)


def test_dispatch_gaps_and_framing():
    ns, stub, logpath = load("tap_cast.py")
    bp = ns["DispatchBP"]("dispatch-spec")
    stub.mem[0x200000] = b"p\x06\x12payload" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x200000, "rcx": 10}
    bp.stop()
    text = readlog(logpath)
    assert "dispatch seq=" in text and "a1(rsi)=7" in text, text

    stub.regs = {"rsi": 7, "rdx": 0x200000, "rcx": 999999}
    bp.stop()
    assert "dispatch-gap" in readlog(logpath)

    stub.mem[0x210000] = b"\x06\x12unframed" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x210000, "rcx": 10}
    before = readlog(logpath).count("dispatch seq=")
    bp.stop()
    text = readlog(logpath)
    assert text.count("dispatch seq=") == before, text
    assert "unframed" in text, text

    stub.regs = {"rsi": 7, "rdx": 0x999000, "rcx": 10}
    bp.stop()
    assert "unreadable" in readlog(logpath)


def test_cast_seq_binding_and_ret_unbound():
    ns, stub, logpath = load("tap_session.py")
    bp = ns["UsesLeftBP"]("uses-spec")
    stub.regs = {"rdi": 0x400000, "rsi": 42, "rdx": 1, "rcx": 0, "r8": 0}
    assert bp.stop() is False
    text = readlog(logpath)
    assert "CALL GetSpellUsesLeft seq=" in text, text
    assert "stats=0x400000" in text, text
    assert stub.finish_bps, "RetLogger not created"
    ret = stub.finish_bps[-1]
    assert "seq=" in ret.label and "0x400000" in ret.label, ret.label
    assert ret.stop() is False
    assert ("RET " + ret.label) in readlog(logpath)

    ns, stub, logpath = load("tap_session.py", Stub(finish_fails=True))
    bp = ns["UsesLeftBP"]("uses-spec")
    stub.regs = {"rdi": 0x400000, "rsi": 42, "rdx": 1, "rcx": 0, "r8": 0}
    assert bp.stop() is False
    assert "RET-UNBOUND" in readlog(logpath)


def test_double_source_deletes_prior_set():
    stub = Stub()
    ns1, stub, log1 = load("tap_cast.py", stub)
    first = list(stub.bps)
    ns2, stub, log2 = load("tap_cast.py", stub)
    assert all(b.deleted for b in first), [b.spec for b in first]
    live = [b for b in stub.bps if not b.deleted]
    assert len(live) == 5, len(live)


def test_pump_off_honest_and_rate_limit():
    ns, stub, logpath = load("pump_trace.py")
    text = readlog(logpath)
    assert "armed 2/2" in text and "verdict=ARMED" in text, text
    bp = ns["PUMP_BPS"][0]
    stub.regs = {"rdi": 0x500000}
    for _ in range(30):
        assert bp.stop() is False
    text = readlog(logpath)
    assert text.count("PUMP RunActions") <= 21, text.count("PUMP RunActions")
    assert bp.suppressed > 0
    # honest off: one delete fails -> not OFF, failed bp retained
    ns["PUMP_BPS"][1].delete_fails = True
    ns["pump_off"]()
    text = readlog(logpath)
    assert "pump trace OFF" not in text, text
    assert "NOT-OFF" in text, text
    assert len(ns["PUMP_BPS"]) == 1
    ns["PUMP_BPS"][0].delete_fails = False
    ns["pump_off"]()
    assert "pump trace OFF" in readlog(logpath)
    ns["pump_off"]()
    assert "already-off" in readlog(logpath)


def test_err_write_failure_never_propagates_and_log_cap():
    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub)

    class Exploding:
        def write(self, s):
            raise OSError("disk full")

        def close(self):
            pass

    ns["log"] = Exploding()
    stub.regs = {}  # stop() will raise internally, ERR write explodes
    assert bp.stop() is False

    ns, stub, logpath = load("tap_cast.py",
                             env={"NWN_TAP_LOG_MAX": "300"})
    bp = _prod_setup(ns, stub, buf=b"p\x06\x12" + b"B" * 5000, cursor=3)
    bp.stop()
    bp.stop()
    text = readlog(logpath)
    assert "log-cap" in text, text
    assert len(text) < 2000, len(text)


def test_unwritable_log_still_continues():
    tmp = tempfile.mkdtemp(prefix="tap378-")
    blocker = os.path.join(tmp, "afile")
    with open(blocker, "w") as f:
        f.write("x")
    stub = Stub()
    old = dict(os.environ)
    os.environ["NWN_TAP_LOG"] = os.path.join(blocker, "capture.log")
    sys.modules["gdb"] = stub.gdb
    ns = {"__name__": "tap_under_test"}
    try:
        with open(os.path.join(RIG, "tap_prod.py")) as f:
            exec(compile(f.read(), "tap_prod.py", "exec"), ns)
    finally:
        os.environ.clear()
        os.environ.update(old)
    assert "continue" in stub.executed, stub.executed


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as e:
            failed += 1
            print("FAIL", name, repr(e))
    print("%d/%d passed" % (len(tests) - failed, len(tests)))
    sys.exit(1 if failed else 0)
