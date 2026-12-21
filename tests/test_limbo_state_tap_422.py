#!/usr/bin/env python3
"""Regression tests for #422 (rig/limbo_state_tap.gdb) fake gdb.

Run: python3 tests/test_limbo_state_tap_422.py
"""
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
GDB_FILE = os.path.join(HERE, "..", "rig", "limbo_state_tap.gdb")


class Stub:
    def __init__(self, fail_specs=(), multi_specs=(), write_fails=False):
        self.regs = {}
        self.mem = {}
        self.executed = []
        self.bps = []
        self.finish_bps = []
        self.lines = []
        stub = self

        class Breakpoint:
            def __init__(self, spec):
                if spec in fail_specs:
                    raise RuntimeError("no symbol " + spec)
                self.spec = spec
                self.pending = False
                self.deleted = False
                self.locations = ([spec + "a", spec + "b"]
                                  if spec in multi_specs else [spec])
                stub.bps.append(self)

            def delete(self):
                self.deleted = True
                if self in stub.bps:
                    stub.bps.remove(self)

        class FinishBreakpoint:
            def __init__(self, frame, internal=False):
                self.deleted = False
                stub.finish_bps.append(self)

            def delete(self):
                self.deleted = True

        class Frame:
            def read_register(self, name):
                return stub.regs[name]  # KeyError = unreadable

        class Inferior:
            def read_memory(self, addr, n):
                for base, data in stub.mem.items():
                    if base <= addr < base + len(data):
                        return data[addr - base:addr - base + n]
                raise RuntimeError("unmapped")

        def write(s):
            if write_fails:
                raise RuntimeError("log dead")
            stub.lines.append(s)

        gdb = types.ModuleType("gdb")
        gdb.Breakpoint = Breakpoint
        gdb.FinishBreakpoint = FinishBreakpoint
        gdb.execute = lambda c: stub.executed.append(c)
        gdb.write = write
        gdb.selected_frame = lambda: Frame()
        gdb.selected_inferior = lambda: Inferior()
        gdb.selected_thread = lambda: types.SimpleNamespace(global_num=7)
        gdb.parameter = lambda name: True
        gdb.objfiles = lambda: [types.SimpleNamespace(
            filename="/srv/nwserver", build_id="abc123")]
        self.gdb = gdb

    def text(self):
        return "".join(self.lines)

    def set_state(self, ptr, state):
        region = bytearray(0x60)
        region[0x50] = state
        self.mem[ptr] = bytes(region)


def load(stub=None):
    stub = stub or Stub()
    with open(GDB_FILE) as f:
        raw = f.read()
    code = raw.split("\npython\n", 1)[1].rsplit("\nend\n", 1)[0]
    sys.modules["gdb"] = stub.gdb
    ns = {"__name__": "limbo_under_test"}
    exec(compile(code, "limbo_state_tap.gdb", "exec"), ns)
    return ns, stub


def test_ready_logging_first_and_partial_not_ready():
    ns, stub = load()
    text = stub.text()
    assert "READY armed 4/4" in text, text
    assert "LOG file=" in text and "append=on" in text, text
    assert "BUILD objfiles=/srv/nwserver build-id=abc123" in text, text
    # logging enabled before any breakpoint constructed is proxied by
    # execute order: logging commands precede pagination/arm verdict.
    assert stub.executed[0].startswith("set logging file /"), stub.executed
    assert "set logging overwrite off" in stub.executed, stub.executed
    assert "locations=1" in text, text
    # VALIDATE demangled fallback present in target specs.
    specs = [s for _, _, ss in ns["_TARGETS"] for s in ss]
    assert "CServerExoApp::ValidatePlayerLogin" in specs, specs

    # Partial arm: NOT-READY and partial set deleted.
    fail = tuple(s for label, _, ss in ns["_TARGETS"]
                 if label == "VALIDATE" for s in ss)
    ns2, stub2 = load(Stub(fail_specs=fail))
    text2 = stub2.text()
    assert "NOT-READY armed 3/4" in text2, text2
    assert "UNRESOLVED VALIDATE" in text2, text2
    assert stub2.bps == [], stub2.bps

    # Multi-location spec refused, next spec tried.
    first_update = ns["_TARGETS"][2][2][0]
    ns3, stub3 = load(Stub(multi_specs=(first_update,)))
    assert "AMBIGUOUS UPDATE" in stub3.text(), stub3.text()
    assert "READY armed 4/4" in stub3.text(), stub3.text()


def test_register_failure_and_reason_gating():
    ns, stub = load()
    bp = ns["_AreaHandler"]("spec-area")
    # rsi/rdx unreadable: no minted 0, no finish armed.
    stub.regs = {"rdi": 0x100000}
    stub.set_state(0x100000, 1)
    assert bp.stop() is False
    assert "player=UNREADABLE" in stub.text(), stub.text()
    assert "minor=UNREADABLE" in stub.text(), stub.text()
    assert "EXIT-MISSING" in stub.text(), stub.text()
    assert stub.finish_bps == [], stub.finish_bps

    # Entry 1 exit unreadable mints no early-return reason.
    reason = ns["_reason"]
    assert "unreadable" in reason("AREA-HANDLER", 1, None, 3)
    assert "early-return" not in reason("AREA-HANDLER", 1, None, 3)
    assert "promoted-despite" in reason("AREA-HANDLER", 0, 2, 3)
    assert "reset-2to1" in reason("AREA-HANDLER", 2, 1, 3)
    assert "reset-2to1" in reason("VALIDATE", 2, 1, None)
    assert "early-return-or-promote-then-reset" in reason(
        "AREA-HANDLER", 1, 1, 3)


def test_guarded_log_and_double_source():
    # Dead log channel: stop still returns False.
    ns, stub = load(Stub(write_fails=True))
    bp = ns["_Update"]("spec-upd")
    stub.regs = {"rdi": 0x200000}
    stub.set_state(0x200000, 2)
    assert bp.stop() is False

    # Double source deletes prior set, leaves one set of 4.
    stub2 = Stub()
    ns2, stub2 = load(stub2)
    first = list(stub2.bps)
    assert len(first) == 4, first
    ns3, stub2 = load(stub2)
    assert all(b.deleted for b in first), first
    assert len(stub2.bps) == 4, stub2.bps
    # Disarm deletes and restores settings.
    ns3["limbo_disarm"]()
    assert stub2.bps == [], stub2.bps
    assert "set pagination on" in stub2.executed, stub2.executed


def test_update_bounds_none_and_forget():
    ns, stub = load()
    bp = ns["_Update"]("spec-upd")
    ptr = 0x200000
    stub.regs = {"rdi": ptr}
    stub.set_state(ptr, 1)
    bp.stop()
    assert "first-sight" in stub.text(), stub.text()
    # Unreadable is not a state transition.
    stub.mem.pop(ptr)
    bp.stop()
    assert "UPDATE unreadable" in stub.text(), stub.text()
    assert "1->None" not in stub.text(), stub.text()
    stub.set_state(ptr, 1)
    bp.stop()
    assert "transition" not in stub.text(), stub.text()
    # Forget (disconnect) makes reused pointer first-sight again.
    ns["limbo_forget_player"](ptr)
    bp.stop()
    assert stub.text().count("UPDATE first-sight") == 2, stub.text()
    # Bounded table.
    ns["_MAX_TRACKED"] = 3
    for i in range(6):
        p = 0x300000 + i * 0x10000
        stub.regs = {"rdi": p}
        stub.set_state(p, 2)
        bp.stop()
    assert len(ns["_Update"]._seen) <= 3, ns["_Update"]._seen
    ns["limbo_summary"]()
    assert "SUMMARY update" in stub.text(), stub.text()


def test_echo_entry_not_send_until_exit_state2():
    ns, stub = load()
    bp = ns["_Echo"]("spec-echo")
    ptr = 0x200000
    stub.regs = {"rdi": 0x100000, "rsi": ptr}
    stub.set_state(0x100000, 0)
    stub.set_state(ptr, 1)
    assert bp.stop() is False
    assert "ECHO-ENTRY" in stub.text(), stub.text()
    assert "ECHO-SEND #" not in stub.text(), stub.text()
    # Exit with state 1: not counted.
    fin = stub.finish_bps[-1]
    assert fin.stop() is False
    assert "ECHO-EXIT-NOT-SEND" in stub.text(), stub.text()
    assert ns["_Echo"]._counts == {}, ns["_Echo"]._counts
    # Exit with state 2: counted send.
    bp.stop()
    stub.set_state(ptr, 2)
    stub.finish_bps[-1].stop()
    assert "ECHO-SEND #1" in stub.text(), stub.text()
    assert ns["_Echo"]._counts[ptr] == 1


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
