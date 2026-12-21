#!/usr/bin/env python3
"""Regression tests for #414 (rig/tap_session.py second residual
audit) with a fake gdb stub. Plain desk tests; no gdb, no server.

Run: python3 tests/test_tap_session_414_residual.py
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
    def __init__(self, fail_all=False, examine="ok",
                 setup_fails=False, continue_fails=False):
        self.regs = {}
        self.mem = {}
        self.executed = []
        self.bps = []
        self.finish_bps = []
        self.fail_all = fail_all
        self.examine = examine
        self.setup_fails = setup_fails
        self.continue_fails = continue_fails
        stub = self

        class Breakpoint:
            def __init__(self, spec, bp_type=None):
                if stub.fail_all:
                    raise RuntimeError("no symbol " + spec)
                self.spec = spec
                self.location = "loc:" + spec
                self.pending = False
                self.deleted = False
                stub.bps.append(self)

            def delete(self):
                self.deleted = True
                if self in stub.bps:
                    stub.bps.remove(self)

        class FinishBreakpoint:
            def __init__(self, frame, internal=False):
                self.return_value = 3
                self.deleted = False
                stub.finish_bps.append(self)

            def delete(self):
                self.deleted = True

        def execute(cmd):
            stub.executed.append(cmd)
            if stub.setup_fails and "pagination" in cmd:
                raise RuntimeError("setup boom")
            if stub.continue_fails and cmd == "continue":
                raise RuntimeError("not continuable")
            if "examine_breakpoints" in cmd:
                if stub.examine == "raise":
                    raise RuntimeError("no examine file")
                if stub.examine == "ok":
                    for i in range(5):
                        Breakpoint("examine-sender-%d" % i)
                # examine == "empty": sources clean, arms nothing

        gdb = types.ModuleType("gdb")
        gdb.Breakpoint = Breakpoint
        gdb.FinishBreakpoint = FinishBreakpoint
        gdb.BP_BREAKPOINT = 1
        gdb.MemoryError = FakeMemoryError
        gdb.execute = execute
        gdb.breakpoints = lambda: list(stub.bps)
        gdb.selected_frame = lambda: FakeFrame(stub)
        gdb.newest_frame = lambda: FakeFrame(stub)
        gdb.selected_inferior = lambda: FakeInferior(stub)
        gdb.write = lambda s: None
        self.gdb = gdb


def load(stub=None, env=None, logpath=None):
    stub = stub or Stub()
    if logpath is None:
        tmp = tempfile.mkdtemp(prefix="tap414-")
        logpath = os.path.join(tmp, "nested", "capture.log")
    old = dict(os.environ)
    os.environ["NWN_TAP_LOG"] = logpath
    os.environ.pop("NWN_TAP_EXAMINE", None)
    os.environ.pop("NWN_TAP_LOG_MAX", None)
    if env:
        os.environ.update(env)
    sys.modules["gdb"] = stub.gdb
    ns = {"__name__": "tap_session_under_test"}
    try:
        with open(os.path.join(RIG, "tap_session.py")) as f:
            exec(compile(f.read(), "tap_session.py", "exec"), ns)
    finally:
        os.environ.clear()
        os.environ.update(old)
    return ns, stub, logpath


def readlog(logpath):
    with open(logpath) as f:
        return f.read()


def prod_setup(ns, stub, name="input", major=0x06, minor=0x12,
               buf=b"p\x06\x12HELLO", cursor=3):
    thisp, bufp = 0x100000, 0x200000
    region = bytearray(0x50)
    region[0x38:0x40] = bufp.to_bytes(8, "little")
    region[0x40:0x44] = len(buf).to_bytes(4, "little")
    region[0x44:0x48] = cursor.to_bytes(4, "little")
    stub.mem[thisp] = bytes(region)
    stub.mem[bufp] = buf + b"\x00" * 64
    stub.regs = {"rdi": thisp, "rsi": 0x300000, "rdx": minor}
    return ns["ProdBP"]("spec-" + name, name, major)


def test_login_framing_redacted_on_input_handler_and_dispatch():
    # Class 1: login-framed bytes on the INPUT handler redact.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, buf=b"p\x02\x01PAYLOADXYZ", cursor=3)
    assert bp.stop() is False
    text = readlog(logpath)
    assert "redacted=login" in text, text
    assert b"PAYLOADXYZ".hex() not in text, text

    # Dispatch major 2: head hex redacted, framing still censused.
    ns, stub, logpath = load()
    bp = ns["DispatchBP"]("dispatch-spec")
    stub.mem[0x200000] = b"p\x02\x01PAYLOADXYZ" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x200000, "rcx": 13}
    bp.stop()
    text = readlog(logpath)
    assert "head=redacted-login" in text, text
    assert b"PAYLOADXYZ".hex() not in text, text

    # Unframed head starting 0x02: no head bytes dumped.
    stub.mem[0x210000] = b"\x02\x01PAYLOADXYZ" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x210000, "rcx": 12}
    bp.stop()
    text = readlog(logpath)
    assert "redacted=unframed" in text, text
    assert b"PAYLOADXYZ".hex() not in text, text


def test_examine_failure_not_armed_and_success_registered():
    # Class 2: examine source raising lands in FAILED.
    ns, stub, logpath = load(Stub(examine="raise"),
                             env={"NWN_TAP_EXAMINE": "1"})
    text = readlog(logpath)
    assert "verdict=NOT-ARMED" in text, text
    assert "examine-breakpoints" in text.split("failed=")[1], text
    assert "continue" in stub.executed, stub.executed

    # Sourced clean but armed nothing is also FAILED.
    ns, stub, logpath = load(Stub(examine="empty"),
                             env={"NWN_TAP_EXAMINE": "1"})
    text = readlog(logpath)
    assert "verdict=NOT-ARMED" in text, text
    assert "no breakpoints registered" in text, text

    # Success: examine bps registered, verdict counts them, and a
    # re-source deletes them with the rest of the prior set.
    stub = Stub(examine="ok")
    ns, stub, logpath = load(stub, env={"NWN_TAP_EXAMINE": "1"})
    text = readlog(logpath)
    assert "armed 10/10" in text and "verdict=ARMED" in text, text
    examine_bps = [b for b in stub.bps
                   if b.spec.startswith("examine-sender")]
    assert len(examine_bps) == 5, examine_bps
    ns2, stub, logpath2 = load(stub)
    assert all(b.deleted for b in examine_bps), examine_bps


def test_setup_and_continue_failures_guarded():
    # Class 3: setup_gdb failure still emits verdict + continues.
    ns, stub, logpath = load(Stub(setup_fails=True))
    text = readlog(logpath)
    assert "FAILED setup_gdb" in text, text
    assert "verdict=NOT-ARMED" in text, text
    assert "continue" in stub.executed, stub.executed

    # Continue failure is named, never propagates.
    ns, stub, logpath = load(Stub(continue_fails=True))
    text = readlog(logpath)
    assert "FAILED continue" in text, text
    assert "verdict=ARMED" in text, text


def test_resource_arm_then_swap_seq_carry_ret_retired():
    # Class 4: seq/HITS carry across re-source; prior set deleted
    # only after the new set arms; pending RET bps retired.
    stub = Stub()
    ns, stub, logpath = load(stub)
    first_bps = list(stub.bps)
    bp = ns["UsesLeftBP"]("uses-spec")
    stub.regs = {"rdi": 0x400000, "rsi": 42, "rdx": 1, "rcx": 0,
                 "r8": 0}
    bp.stop()
    assert stub.finish_bps, "RetLogger not created"
    ret = stub.finish_bps[-1]
    seq_before = ns["_SEQ"][0]
    assert seq_before >= 1

    ns2, stub, logpath2 = load(stub, logpath=logpath)
    assert all(b.deleted for b in first_bps), first_bps
    assert ret.deleted, "pending RET bp not retired on swap"
    assert ns2["_SEQ"][0] == seq_before, (ns2["_SEQ"], seq_before)
    assert ns2["HITS"] is ns["HITS"]
    text = readlog(logpath)
    assert "retired 1 pending RET" in text, text

    # A re-source that arms nothing retains the prior working set.
    live_before = list(stub.bps)
    stub.fail_all = True
    ns3, stub, logpath3 = load(stub, logpath=logpath)
    assert not any(b.deleted for b in live_before), live_before
    text = readlog(logpath)
    assert "prior tap set retained" in text, text
    assert "verdict=NOT-ARMED" in text, text


def test_log_max_clamped_and_verdict_cap_exempt():
    # Class 5: zero/negative/huge clamp; verdict still emitted.
    for raw, lo, hi in (("0", 4096, 4096), ("-5", 4096, 4096),
                        ("999999999999", 1073741824, 1073741824),
                        ("garbage", 67108864, 67108864)):
        ns, stub, logpath = load(env={"NWN_TAP_LOG_MAX": raw})
        assert lo <= ns["LOG_MAX"] <= hi, (raw, ns["LOG_MAX"])
        assert "verdict=ARMED" in readlog(logpath), raw

    # Cap reached: verdict line is exempt and still lands.
    ns, stub, logpath = load(env={"NWN_TAP_LOG_MAX": "4096"})
    for _ in range(50):
        ns["safe_log"]("x" * 500 + "\n")
    assert ns["_log_capped"], "cap never reached"
    ns["finish_arm"]("tap session", continue_after=False)
    text = readlog(logpath)
    assert text.count("verdict=ARMED") >= 2, text[-500:]


def test_dump_labels_minor_binding_dispatch_gaps():
    # Class 6: ptr label is p+cur, asc truncation marked, minor
    # register bound to buffer minor.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, buf=b"p\x06\x12" + b"A" * 600,
                    cursor=3)
    bp.stop()
    text = readlog(logpath)
    assert "ptr=0x200003" in text, text
    assert "asc-truncated shown=512 of 600" in text, text

    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, minor=0x99)
    bp.stop()
    text = readlog(logpath)
    assert "minor-mismatch reg=0x99 buf=0x12" in text, text

    # Dropped dispatch classes gap-counted: uninteresting major and
    # unframed unknown first byte.
    ns, stub, logpath = load()
    bp = ns["DispatchBP"]("dispatch-spec")
    gap0 = ns["HITS"]["dispatch_gap"]
    stub.mem[0x200000] = b"p\x09\x12payload" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x200000, "rcx": 10}
    bp.stop()
    stub.mem[0x210000] = b"\x09\x12payload" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x210000, "rcx": 10}
    bp.stop()
    assert ns["HITS"]["dispatch_gap"] == gap0 + 2, ns["HITS"]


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
