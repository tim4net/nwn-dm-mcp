#!/usr/bin/env python3
"""Regression tests for #416 (tap_prod/tap_cast/pump_trace second
residual) with the fake gdb stub from test_tap_family_378.

Run: python3 tests/test_tap_family_416_residual.py
"""
import os
import sys
import tempfile
import time as time_mod

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_tap_family_378 import Stub, load, readlog, _prod_setup  # noqa: E402


def _console_stub(**kw):
    stub = Stub(**kw)
    stub.console = []
    stub.gdb.write = stub.console.append
    return stub


def test_login_major_at_wrong_handler_redacted():
    ns, stub, logpath = load("tap_prod.py")
    bp = _prod_setup(ns, stub, name="chat", major=0x09, minor=0x01,
                     buf=b"p\x02\x01SECRETCHAT", cursor=3)
    assert bp.stop() is False
    text = readlog(logpath)
    assert "major-mismatch" in text, text
    assert "redacted=login" in text, text
    assert b"SECRETCHAT".hex() not in text, text


def test_dispatch_login_head_redacted_and_filtered_counted():
    ns, stub, logpath = load("tap_cast.py")
    bp = ns["DispatchBP"]("dispatch-spec")
    stub.mem[0x200000] = b"p\x02\x01SECRETCHAT" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x200000, "rcx": 13}
    bp.stop()
    text = readlog(logpath)
    assert "head=redacted-login" in text, text
    assert b"SECRETCHAT".hex() not in text, text
    # framed non-interesting major: filtered counter, no dispatch line
    stub.mem[0x210000] = b"p\x09\x01hello" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x210000, "rcx": 8}
    before = ns["HITS"].get("dispatch_filtered", 0)
    bp.stop()
    assert ns["HITS"]["dispatch_filtered"] == before + 1
    # unframed non-dispatch first byte also filtered, unframed login
    # major redacted
    stub.mem[0x220000] = b"\x02\x01SECRET" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x220000, "rcx": 8}
    bp.stop()
    text = readlog(logpath)
    assert "dispatch-unframed" in text and "redacted-login" in text
    assert b"SECRET".hex() not in text, text


def test_null_log_verdict_and_failed_on_console():
    tmp = tempfile.mkdtemp(prefix="tap416-")
    blocker = os.path.join(tmp, "afile")
    with open(blocker, "w") as f:
        f.write("x")
    stub = _console_stub(fail_substr="LevelUp")
    ns, stub, _ = load(
        "tap_prod.py", stub,
        env={"NWN_TAP_LOG": os.path.join(blocker, "capture.log")})
    joined = "".join(stub.console)
    assert "verdict=NOT-ARMED" in joined, joined
    assert "FAILED levelup-handler" in joined, joined
    assert "log=" in joined, joined
    assert "continue" in stub.executed, stub.executed


def test_setup_failure_still_arms_and_continues():
    stub = _console_stub()
    orig = stub.gdb.execute

    def execute(cmd):
        if "SIGUSR1" in cmd:
            raise RuntimeError("handle refused")
        orig(cmd)

    stub.gdb.execute = execute
    ns, stub, logpath = load("tap_prod.py", stub)
    text = readlog(logpath)
    assert "setup FAILED" in text, text
    assert "armed 6/6" in text, text
    assert "continue" in stub.executed, stub.executed


def test_pump_setup_failure_forces_continue():
    stub = _console_stub()
    orig = stub.gdb.execute

    def execute(cmd):
        if "SIGUSR2" in cmd:
            raise RuntimeError("handle refused")
        orig(cmd)

    stub.gdb.execute = execute
    ns, stub, logpath = load("pump_trace.py", stub)
    assert "setup FAILED" in readlog(logpath)
    assert "continue" in stub.executed, stub.executed


def test_continue_failure_named_not_raised():
    stub = _console_stub()
    orig = stub.gdb.execute

    def execute(cmd):
        if cmd == "continue":
            raise RuntimeError("inferior gone")
        orig(cmd)

    stub.gdb.execute = execute
    ns, stub, logpath = load("tap_cast.py", stub)  # must not raise
    assert "continue FAILED" in "".join(stub.console), stub.console


def test_shared_log_counter_across_taps():
    tmp = tempfile.mkdtemp(prefix="tap416-")
    shared = os.path.join(tmp, "capture_cast.log")
    stub = _console_stub()
    ns1, stub, _ = load("tap_cast.py", stub,
                        env={"NWN_TAP_LOG": shared})
    ns2, stub, _ = load("pump_trace.py", stub,
                        env={"NWN_TAP_LOG": shared})
    assert ns1["_log_state"] is ns2["_log_state"]
    before = ns2["_log_state"][0]
    ns1["safe_log"]("x" * 100 + "\n")
    assert ns2["_log_state"][0] == before + 101


def test_failed_resource_keeps_prior_and_seq():
    stub = _console_stub()
    ns1, stub, log1 = load("tap_cast.py", stub)
    first = list(stub.bps)
    ns1["_SEQ"][0] = 41
    stub.fail_substr = "InputMessage"
    ns2, stub, log2 = load("tap_cast.py", stub)
    assert not any(b.deleted for b in first), "prior tap destroyed"
    new_bps = stub.bps[len(first):]
    assert all(b.deleted for b in new_bps), "failed new set kept"
    text = readlog(log2)
    assert "verdict=NOT-ARMED" in text, text
    assert "prior gen=1 tap retained" in text, text
    assert ns2["_SEQ"][0] == 41, ns2["_SEQ"]
    assert "gen=2" in text, text
    assert "continue" in stub.executed


def test_loadchar_alias_dedupe_and_resref():
    ns, stub, logpath = load("tap_prod.py")
    stub.mem[0x600000] = b"hero\x00" + b"\x00" * 27
    stub.regs = {"rsi": 1, "rdx": 0x300000, "rcx": 0x600000}
    a = ns["LoadCharBP"]("spec-a", "loadchar-a")
    b = ns["LoadCharBP"]("spec-b", "loadchar-b")
    assert a.stop() is False and b.stop() is False
    text = readlog(logpath)
    assert text.count("loadchar seq=") == 1, text
    assert "loadchar-alias-deduped" in text, text
    assert "resref=hero" in text, text


def test_pump_rate_validated_and_suppressed_flushed_on_off():
    stub = _console_stub()
    ns, stub, logpath = load("pump_trace.py", stub,
                             env={"NWN_PUMP_RATE": "0"})
    assert ns["PUMP_RATE"] == 1
    assert "NWN_PUMP_RATE=0 invalid" in readlog(logpath)
    bp = ns["PUMP_BPS"][0]
    stub.regs = {"rdi": 0x500000}
    for _ in range(5):
        assert bp.stop() is False
    assert bp.suppressed > 0
    ns["pump_off"]()
    text = readlog(logpath)
    assert "suppressed=" in text, text
    assert "pump trace OFF" in text, text
    assert "pump trace OFF" in "".join(stub.console), stub.console


def test_minor_mismatch_asc_marker_and_ts_rounding():
    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, buf=b"p\x06\x99HELLO", cursor=3)
    bp.stop()
    text = readlog(logpath)
    assert "minor-mismatch" in text, text
    assert "major=0x06 verified" not in text, text

    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, buf=b"p\x06\x12" + b"A" * 2000,
                     cursor=3)
    bp.stop()
    assert "asc-truncated shown=512" in readlog(logpath)

    class FakeTime:
        time = staticmethod(lambda: 1700000000.9999)
        gmtime = staticmethod(time_mod.gmtime)
        strftime = staticmethod(time_mod.strftime)

    ns["time"] = FakeTime
    assert ns["ts"]() == "2023-11-14T22:13:21.000Z", ns["ts"]()


def test_arm_location_failure_deletes_bp():
    ns, stub, logpath = load("tap_cast.py")

    class BadLoc:
        pending = False

        @property
        def location(self):
            raise RuntimeError("no location")

        def __init__(self):
            self.deleted = False

        def delete(self):
            self.deleted = True

    bad = BadLoc()
    assert ns["arm"](lambda: bad, "badloc") is None
    assert bad.deleted
    assert "badloc" in ns["FAILED"]
    assert bad not in ns["BPS"]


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
