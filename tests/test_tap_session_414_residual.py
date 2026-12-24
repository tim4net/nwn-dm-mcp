#!/usr/bin/env python3
"""tap_session.py second-residual tests (#414), audit-hardened (#698).

Every verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O (the
old file had 38 bare asserts; under -O every redaction, verdict,
counter and identity leg vanished and the runner still printed
6/6 passed). An AST self-check pins zero bare asserts, a
negative control proves check() can fail, the runner has an
exact test-count floor, and the final line pins the exact check
count, identical plain and -O. Per-test isolation: load()
restores sys.modules["gdb"] and the environment, temp dirs are
removed and log handles closed after each test.

Exact pins: the nine armed specs/labels in order, executed gdb
command order/count (setup prefix, examine source, one continue
last), verdict armed/total/failed/log_cap fields, redaction on
every dump path with plain-ascii AND hex absence plus exact
ptr/n fields and stop() returns, examine value/count/failure
matrices, per-command setup failure prefixes, combined
setup+continue failure, non-vacuous re-source swap/retention/
partial-arm/delete-raises legs with carried seq and counter
values and retained-tap emission, LOG_MAX edge table with the
log_cap verdict field, exact cap-line/verdict counts with
_log_bytes accounting, pre-existing-over-cap and broken-log
shapes, dump ptr/asc/minor/major fields with payload
withheld-or-dumped pinned per leg, per-class dispatch gap
deltas with seq consumption, heartbeat counts, and CALL/RET
seq equality with return-value/out-of-scope/RET-UNBOUND legs.
The stub itself is self-checked (spec/type/pending/delete,
finish-bp internal/return, unknown-command refusal, gdb-shaped
register error, distinct selected/newest frames, write capture)
so stub drift cannot silently weaken the legs above.

Residuals pinned as-is, not endorsed: examine breakpoints()
raising reads as "no breakpoints registered" FAILED; with no
gdb.breakpoints attribute the examine set arms but is NOT
registered for the re-source guard; a continue failure logs
FAILED continue yet the verdict still reads ARMED with an empty
failed list; LOG_MAX accepts whitespace/plus/underscore forms
via int(); a broken log swallows even the force=True verdict;
unverified-framing and major/minor-mismatch payloads still dump.

Run: python3 tests/test_tap_session_414_residual.py
"""
import ast
import os
import re
import shutil
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(HERE, "..", "rig")

CHECKS = [0]
EXPECTED_CHECKS = 419
EXPECTED_TESTS = 11

SPECS = [
    "CNWSMessage::HandlePlayerToServerInputMessage"
    "(CNWSPlayer*, unsigned char)",
    "CNWSMessage::HandlePlayerToServerLoginMessage"
    "(CNWSPlayer*, unsigned char)",
    "CNWSMessage::HandlePlayerToServerMessage"
    "(unsigned int, unsigned char*, unsigned int)",
    "CServerExoApp::LoadCharacterStart(unsigned char, "
    "CNWSPlayer*, CResRef, void*, unsigned int)",
    "CServerExoAppInternal::LoadCharacterStart(unsigned char, "
    "CNWSPlayer*, CResRef, void*, unsigned int)",
    "_ZN17CNWSCreatureStats16GetSpellUsesLeftEjhhh",
    "_ZN27CNWSCreatureStats_ClassInfo"
    "27GetMemorizedSpellReadyCountEjh",
    "_ZN12CNWSCreature19AddCastSpellActions"
    "Ejiiii6Vectorjiiihiiih",
    "_ZN12CNWSCreature19SendFeedbackMessage"
    "EtP16CNWCCMessageDataP10CNWSPlayer",
]
LABELS = ["input-handler", "login-handler", "dispatch",
          "loadchar-a", "loadchar-b", "GetSpellUsesLeft",
          "ReadyCount", "AddCastSpellActions",
          "SendFeedbackMessage"]
SETUP_CMDS = ["set pagination off",
              "set breakpoint pending off",
              "handle SIGUSR1 nostop noprint pass",
              "handle SIGUSR2 nostop noprint pass"]
EXAMINE_CMD = "<examine-source>"
PAYLOAD = b"PAYLOADXYZ"


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r, want %r" % (label, got, want))


def check_in(needle, text, label):
    CHECKS[0] += 1
    if needle not in text:
        raise AssertionError(
            "%s: %r not in %r" % (label, needle, text[-800:]))


def check_not_in(needle, text, label):
    CHECKS[0] += 1
    if needle in text:
        raise AssertionError(
            "%s: %r leaked into %r" % (label, needle, text[-800:]))


def check_no_payload(text, label):
    check_not_in(PAYLOAD.decode(), text, label + " ascii absent")
    check_not_in(PAYLOAD.hex(), text, label + " hex absent")


class FakeMemoryError(Exception):
    pass


class FakeGdbError(Exception):
    pass


class FakeFrame:
    def __init__(self, stub, tag):
        self.stub = stub
        self.tag = tag

    def read_register(self, name):
        if name not in self.stub.regs:
            raise FakeGdbError("No register %s" % name)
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
    """Faithful-enough gdb stub; every knob is opt-in per leg."""

    def __init__(self, fail_all=False, fail_substr=None,
                 pending_substr=None, examine="ok",
                 examine_count=5, breakpoints_mode="ok",
                 setup_fail_substr=None, continue_fails=False,
                 delete_raise_substr=None,
                 finish_delete_raises=False, finish_raises=False,
                 return_value=3):
        self.regs = {}
        self.mem = {}
        self.executed = []
        self.bps = []
        self.finish_bps = []
        self.written = []
        self.fail_all = fail_all
        self.fail_substr = fail_substr
        self.pending_substr = pending_substr
        self.examine = examine
        self.examine_count = examine_count
        self.breakpoints_mode = breakpoints_mode
        self.setup_fail_substr = setup_fail_substr
        self.continue_fails = continue_fails
        self.delete_raise_substr = delete_raise_substr
        self.finish_delete_raises = finish_delete_raises
        self.finish_raises = finish_raises
        self.return_value = return_value
        self.selected = FakeFrame(self, "selected")
        self.newest = FakeFrame(self, "newest")
        stub = self

        class Breakpoint:
            def __init__(self, spec, bp_type=None):
                if stub.fail_all or (
                        stub.fail_substr
                        and stub.fail_substr in spec):
                    raise FakeGdbError("no symbol " + spec)
                self.spec = spec
                self.bp_type = bp_type
                self.location = "loc:" + spec
                self.pending = bool(
                    stub.pending_substr
                    and stub.pending_substr in spec)
                self.deleted = False
                stub.bps.append(self)

            def delete(self):
                if (stub.delete_raise_substr
                        and stub.delete_raise_substr in self.spec):
                    raise FakeGdbError("delete refused")
                self.deleted = True
                if self in stub.bps:
                    stub.bps.remove(self)

        class FinishBreakpoint:
            def __init__(self, frame, internal=False):
                if stub.finish_raises:
                    raise FakeGdbError("no finish bp")
                self.frame = frame
                self.internal = internal
                self.return_value = stub.return_value
                self.deleted = False
                stub.finish_bps.append(self)

            def delete(self):
                if stub.finish_delete_raises:
                    raise FakeGdbError("finish delete refused")
                self.deleted = True

        def execute(cmd):
            stub.executed.append(cmd)
            if cmd in SETUP_CMDS:
                if (stub.setup_fail_substr
                        and stub.setup_fail_substr in cmd):
                    raise FakeGdbError("setup boom: " + cmd)
                return
            if cmd == "continue":
                if stub.continue_fails:
                    raise FakeGdbError("not continuable")
                return
            if cmd.startswith("source ") and cmd.endswith(
                    "examine_breakpoints.gdb"):
                if stub.examine == "raise":
                    raise FakeGdbError("no examine file")
                if stub.examine == "ok":
                    for i in range(stub.examine_count):
                        Breakpoint("examine-sender-%d" % i, 1)
                return
            raise FakeGdbError("unknown command " + cmd)

        def breakpoints():
            if stub.breakpoints_mode == "raise":
                raise FakeGdbError("breakpoints unavailable")
            return list(stub.bps)

        gdb = types.ModuleType("gdb")
        gdb.Breakpoint = Breakpoint
        gdb.FinishBreakpoint = FinishBreakpoint
        gdb.BP_BREAKPOINT = 1
        gdb.MemoryError = FakeMemoryError
        gdb.error = FakeGdbError
        gdb.execute = execute
        if breakpoints_mode != "absent":
            gdb.breakpoints = breakpoints
        gdb.selected_frame = lambda: stub.selected
        gdb.newest_frame = lambda: stub.newest
        gdb.selected_inferior = lambda: FakeInferior(stub)
        gdb.write = lambda s: stub.written.append(s)
        self.gdb = gdb


_TMPDIRS = []
_LOGS = []


def load(stub=None, env=None, logpath=None):
    stub = stub or Stub()
    if logpath is None:
        tmp = tempfile.mkdtemp(prefix="tap414-")
        _TMPDIRS.append(tmp)
        logpath = os.path.join(tmp, "nested", "capture.log")
    old_env = dict(os.environ)
    had_gdb = "gdb" in sys.modules
    old_gdb = sys.modules.get("gdb")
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
        os.environ.update(old_env)
        if had_gdb:
            sys.modules["gdb"] = old_gdb
        else:
            sys.modules.pop("gdb", None)
    _LOGS.append(ns["log"])
    return ns, stub, logpath


def cleanup():
    for log in _LOGS:
        try:
            log.close()
        except Exception:
            pass
    del _LOGS[:]
    for tmp in _TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)
    del _TMPDIRS[:]


def readlog(logpath):
    with open(logpath) as f:
        return f.read()


def verdicts(text):
    return re.findall(
        r"### tap session armed (\d+)/(\d+) failed=(\[[^\]]*\]) "
        r"verdict=(\S+) log_cap=(\d+)", text)


def check_verdict(text, armed, total, failed, verdict, cap,
                   label, count=1):
    found = verdicts(text)
    check_eq(len(found), count, label + " verdict line count")
    check_eq(found[-1],
             (str(armed), str(total), repr(failed), verdict,
              str(cap)),
             label + " verdict fields exact")


def norm_executed(stub):
    return [EXAMINE_CMD if c.startswith("source ")
            else c for c in stub.executed]


def prod_setup(ns, stub, name="input", major=0x06, minor=0x12,
               buf=b"p\x06\x12HELLO", cursor=3, bufp=0x200000):
    thisp = 0x100000
    region = bytearray(0x50)
    region[0x38:0x40] = bufp.to_bytes(8, "little")
    region[0x40:0x44] = len(buf).to_bytes(4, "little")
    region[0x44:0x48] = cursor.to_bytes(4, "little")
    stub.mem[thisp] = bytes(region)
    stub.mem[bufp] = buf + b"\x00" * 64
    stub.regs = {"rdi": thisp, "rsi": 0x300000, "rdx": minor}
    return ns["ProdBP"]("spec-" + name, name, major)


def dispatch_setup(ns, stub, data, ln=None, buf=0x200000, a1=7):
    bp = ns["DispatchBP"]("dispatch-spec")
    if data is not None:
        stub.mem[buf] = data + b"\x00" * 64
    stub.regs = {"rsi": a1, "rdx": buf,
                 "rcx": len(data) if ln is None else ln}
    return bp


def test_harness_and_stub_self_check():
    with open(os.path.abspath(__file__)) as f:
        tree = ast.parse(f.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "AST zero bare asserts")
    try:
        check(False, "negative control must raise")
    except AssertionError as exc:
        check_eq(str(exc), "negative control must raise",
                 "negative control exact")
    else:
        raise AssertionError("check(False) did not raise")

    stub = Stub()
    bp = stub.gdb.Breakpoint("some-spec", stub.gdb.BP_BREAKPOINT)
    check_eq((bp.spec, bp.bp_type, bp.pending, bp.deleted),
             ("some-spec", 1, False, False), "stub bp fields")
    check_eq(stub.bps, [bp], "stub bp registered")
    bp.delete()
    check_eq((bp.deleted, stub.bps), (True, []),
             "stub bp delete removes")
    fin = stub.gdb.FinishBreakpoint(stub.newest, internal=True)
    check_eq((fin.frame is stub.newest, fin.internal,
              fin.return_value, fin.deleted),
             (True, True, 3, False), "stub finish fields")
    fin.delete()
    check_eq(fin.deleted, True, "stub finish delete")
    check(stub.selected is not stub.newest,
          "selected/newest frames distinct")
    check_eq(stub.gdb.selected_frame().tag, "selected",
             "selected frame tag")
    check_eq(stub.gdb.newest_frame().tag, "newest",
             "newest frame tag")
    try:
        stub.selected.read_register("nope")
    except FakeGdbError as exc:
        check_eq(str(exc), "No register nope",
                 "missing register gdb-shaped")
    else:
        raise AssertionError("missing register accepted")
    try:
        stub.gdb.execute("frobnicate")
    except FakeGdbError as exc:
        check_eq(str(exc), "unknown command frobnicate",
                 "unknown command refused")
    else:
        raise AssertionError("unknown command accepted")
    stub.gdb.write("hello\n")
    check_eq(stub.written, ["hello\n"], "gdb.write captured")
    stub.mem[0x1000] = b"abcd"
    inf = stub.gdb.selected_inferior()
    check_eq(inf.read_memory(0x1001, 2), b"bc",
             "stub memory slice")
    for addr, n, want in ((0x1000, 8, "short region"),
                          (0x9000, 2, "unmapped 0x9000")):
        try:
            inf.read_memory(addr, n)
        except FakeMemoryError as exc:
            check_eq(str(exc), want, "stub memory error exact")
        else:
            raise AssertionError("bad memory read accepted")

    # load() isolation: env and sys.modules restored, tmp tracked.
    sentinel = types.ModuleType("gdb")
    sys.modules["gdb"] = sentinel
    os.environ["NWN_TAP_EXAMINE"] = "ambient"
    try:
        ns, stub2, logpath = load()
        check(sys.modules["gdb"] is sentinel,
              "load restores sys.modules gdb")
        check_eq(os.environ.get("NWN_TAP_EXAMINE"), "ambient",
                 "load restores env")
        check(os.path.isdir(os.path.dirname(
            os.path.dirname(logpath))), "tmp dir exists in test")
    finally:
        sys.modules.pop("gdb", None)
        os.environ.pop("NWN_TAP_EXAMINE", None)


def test_default_arm_exact():
    ns, stub, logpath = load()
    text = readlog(logpath)
    check_eq(ns["ARMED"], LABELS, "armed labels exact order")
    check_eq(ns["FAILED"], [], "failed empty")
    check_eq([b.spec for b in ns["BPS"]], SPECS,
             "armed specs exact order")
    check_eq([b.bp_type for b in ns["BPS"]],
             [1, 1] + [None] * 7,
             "bp types: only ProdBP passes BP_BREAKPOINT")
    check_eq([b.pending for b in ns["BPS"]], [False] * 9,
             "no pending bps")
    check_eq(norm_executed(stub), SETUP_CMDS + ["continue"],
             "executed order exact, continue once last")
    check_verdict(text, 9, 9, [], "ARMED", 67108864,
                  "default")
    check_eq(text.count("### armed "), 9, "armed lines count")
    for label, spec in zip(LABELS, SPECS):
        check_in("### armed %s at loc:%s\n" % (label, spec),
                 text, "armed line " + label)
    check_in("### examine_breakpoints.gdb skipped "
             "(set NWN_TAP_EXAMINE=1", text, "examine skipped")
    check_eq(ns["HITS"], {"dispatch_seen": 0,
                          "dispatch_interesting": 0,
                          "dispatch_gap": 0, "handler": 0},
             "hits initial exact")
    check_eq(ns["_SEQ"], [0], "seq initial")
    reg = stub.gdb._tap_family_registry["tap_session"]
    check(reg["bps"] is ns["BPS"], "registry bps by reference")
    check(reg["hits"] is ns["HITS"], "registry hits reference")
    check(reg["seq"] is ns["_SEQ"], "registry seq reference")
    check(reg["log"] is ns["log"], "registry log reference")
    check_eq(ns["LOG_MAX"], 67108864, "default log cap")
    check_eq(ns["MAXDUMP"], 16384, "maxdump")
    check_eq(ns["DISPATCH_MAJORS"], (2, 29, 6),
             "dispatch majors exact")


def test_redaction_every_dump_path():
    # Login framing on the INPUT handler.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, minor=0x01,
                    buf=b"p\x02\x01" + PAYLOAD, cursor=3)
    check_eq(bp.stop(), False, "input login stop False")
    text = readlog(logpath)
    check_in("handler=input seq=1 major-mismatch "
             "expected=0x06 observed=0x02 minor-buf=0x01 "
             "minor=0x01 this=0x100000 player=0x300000 "
             "buflen=13 cursor=3 hits=1", text,
             "input login handler line exact")
    check_in("  buf@+0x38 ptr=0x200003 n=10 redacted=login "
             "payload\n", text, "input login redacted line")
    check_no_payload(text, "input login")
    check_eq(ns["HITS"]["handler"], 1, "handler hit counted")

    # The login handler itself, verified framing.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, name="login", major=0x02,
                    minor=0x01, buf=b"p\x02\x01" + PAYLOAD,
                    cursor=0)
    check_eq(bp.stop(), False, "login handler stop False")
    text = readlog(logpath)
    check_in("handler=login seq=1 major=0x02 verified "
             "minor=0x01", text, "login verified line")
    check_in("ptr=0x200000 n=13 redacted=login", text,
             "login cursor0 redacted n exact")
    check_no_payload(text, "login handler")

    # Login-named handler redacts even non-login framing.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, name="login-x", major=0x06,
                    minor=0x12, buf=b"p\x06\x12" + PAYLOAD,
                    cursor=3)
    check_eq(bp.stop(), False, "login-named stop False")
    text = readlog(logpath)
    check_in("redacted=login", text, "login-named redacts")
    check_no_payload(text, "login-named")

    # Unreadable head cannot prove non-login: redacts.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, minor=0x12,
                    buf=b"p\x06\x12" + PAYLOAD, cursor=3,
                    bufp=0x500000)
    del stub.mem[0x500000]
    check_eq(bp.stop(), False, "unreadable head stop False")
    text = readlog(logpath)
    check_in("major=unreadable-head", text, "unreadable head")
    check_in("ptr=0x500003 n=10 redacted=login", text,
             "unreadable head redacted line")
    check_no_payload(text, "unreadable head")

    # Cursor at/past buflen: no dump at all, payload absent.
    for cursor, want in ((13, "buf@+0x38 n=0 empty; no dump"),
                         (99, "buf-gap cursor-past-buflen "
                              "cursor=99 buflen=13; no dump")):
        ns, stub, logpath = load()
        bp = prod_setup(ns, stub, minor=0x01,
                        buf=b"p\x02\x01" + PAYLOAD,
                        cursor=cursor)
        check_eq(bp.stop(), False, "cursor edge stop False")
        text = readlog(logpath)
        check_in(want, text, "cursor edge line")
        check_no_payload(text, "cursor edge")

    # Dispatch login framing: head redacted, census counted.
    ns, stub, logpath = load()
    bp = dispatch_setup(ns, stub, b"p\x02\x01" + PAYLOAD)
    check_eq(bp.stop(), False, "dispatch login stop False")
    text = readlog(logpath)
    check_in("dispatch seq=1 a1(rsi)=7 len=13 major=0x02 "
             "minor=0x01 head=redacted-login", text,
             "dispatch login line exact")
    check_no_payload(text, "dispatch login")
    check_eq(ns["HITS"], {"dispatch_seen": 1,
                          "dispatch_interesting": 1,
                          "dispatch_gap": 0, "handler": 0},
             "dispatch login counters")

    # Unframed login-major head: first byte only.
    ns, stub, logpath = load()
    bp = dispatch_setup(ns, stub, b"\x02\x01" + PAYLOAD)
    check_eq(bp.stop(), False, "unframed login stop False")
    text = readlog(logpath)
    check_in("dispatch-unframed seq=1 a1(rsi)=7 len=12 "
             "head0=0x02 redacted=unframed; not minted",
             text, "unframed login line exact")
    check_no_payload(text, "unframed login")
    check_eq((ns["HITS"]["dispatch_gap"],
              ns["HITS"]["dispatch_interesting"]), (1, 0),
             "unframed login counters")


def test_examine_matrix():
    for value in ("0", "true", "", "2", " 1", "01"):
        ns, stub, logpath = load(
            env={"NWN_TAP_EXAMINE": value})
        check_eq(ns["ARMED"], LABELS,
                 "examine value %r skipped labels" % value)
        check_eq(norm_executed(stub), SETUP_CMDS + ["continue"],
                 "examine value %r no source" % value)
        check_verdict(readlog(logpath), 9, 9, [], "ARMED",
                      67108864, "examine value %r" % value)

    # Source raising: FAILED named, continue still last once.
    ns, stub, logpath = load(Stub(examine="raise"),
                             env={"NWN_TAP_EXAMINE": "1"})
    text = readlog(logpath)
    check_eq(ns["FAILED"], ["examine-breakpoints"],
             "examine raise failed exact")
    check_eq(ns["ARMED"], LABELS, "examine raise armed labels")
    check_eq(norm_executed(stub),
             SETUP_CMDS + [EXAMINE_CMD, "continue"],
             "examine raise executed exact")
    check_verdict(text, 9, 10, ["examine-breakpoints"],
                  "NOT-ARMED", 67108864, "examine raise")
    check_in("### WARNING examine_breakpoints.gdb sourcing",
             text, "examine warning line")
    check_in("### FAILED examine source: "
             "FakeGdbError('no examine file')", text,
             "examine raise reason exact")

    # Sourced clean, armed nothing: FAILED.
    ns, stub, logpath = load(Stub(examine="empty"),
                             env={"NWN_TAP_EXAMINE": "1"})
    text = readlog(logpath)
    check_eq(ns["FAILED"], ["examine-breakpoints"],
             "examine empty failed exact")
    check_verdict(text, 9, 10, ["examine-breakpoints"],
                  "NOT-ARMED", 67108864, "examine empty")
    check_in("### FAILED examine source: no breakpoints "
             "registered", text, "examine empty reason")

    # Partial examine sets 1..5 all register and count once.
    for count in (1, 2, 3, 4, 5):
        stub = Stub(examine="ok", examine_count=count)
        ns, stub, logpath = load(
            stub, env={"NWN_TAP_EXAMINE": "1"})
        text = readlog(logpath)
        check_eq(ns["ARMED"], LABELS + ["examine-breakpoints"],
                 "examine count %d labels" % count)
        check_eq([b.spec for b in ns["BPS"]],
                 SPECS + ["examine-sender-%d" % i
                          for i in range(count)],
                 "examine count %d specs registered" % count)
        check_verdict(text, 10, 10, [], "ARMED", 67108864,
                      "examine count %d" % count)
        check_in("### examine_breakpoints.gdb sourced, %d "
                 "breakpoint(s) registered" % count, text,
                 "examine count %d line" % count)
        check_eq(norm_executed(stub),
                 SETUP_CMDS + [EXAMINE_CMD, "continue"],
                 "examine count %d executed" % count)

    # breakpoints() raising: residual, reads as none registered.
    ns, stub, logpath = load(
        Stub(examine="ok", breakpoints_mode="raise"),
        env={"NWN_TAP_EXAMINE": "1"})
    text = readlog(logpath)
    check_eq(ns["FAILED"], ["examine-breakpoints"],
             "breakpoints raise failed exact")
    check_eq(len(stub.bps), 14,
             "breakpoints raise bps really armed")
    check_eq(len(ns["BPS"]), 9,
             "breakpoints raise none registered")
    check_verdict(text, 9, 10, ["examine-breakpoints"],
                  "NOT-ARMED", 67108864, "breakpoints raise")

    # No breakpoints attribute: residual, armed unregistered.
    ns, stub, logpath = load(
        Stub(examine="ok", breakpoints_mode="absent"),
        env={"NWN_TAP_EXAMINE": "1"})
    text = readlog(logpath)
    check_eq(ns["ARMED"], LABELS + ["examine-breakpoints"],
             "no breakpoints attr labels")
    check_eq((len(stub.bps), len(ns["BPS"])), (14, 9),
             "no breakpoints attr unregistered residual")
    check_in("### examine_breakpoints.gdb sourced\n", text,
             "no breakpoints attr line")
    check_verdict(text, 10, 10, [], "ARMED", 67108864,
                  "no breakpoints attr")

    # Registered examine set deleted on re-source swap.
    stub = Stub(examine="ok")
    ns, stub, logpath = load(stub, env={"NWN_TAP_EXAMINE": "1"})
    examine_bps = [b for b in stub.bps
                   if b.spec.startswith("examine-sender")]
    check_eq(len(examine_bps), 5, "examine set non-vacuous")
    ns2, stub, logpath2 = load(stub)
    check_eq([b.deleted for b in examine_bps], [True] * 5,
             "examine set deleted on swap")
    check_eq([b.spec for b in ns2["BPS"]], SPECS,
             "swap back to nine specs")


def test_setup_continue_and_arm_failures():
    # Each setup command failing aborts setup at that prefix;
    # arms and the single continue still happen.
    for idx, cmd in enumerate(SETUP_CMDS):
        ns, stub, logpath = load(
            Stub(setup_fail_substr=cmd.split()[1]))
        text = readlog(logpath)
        check_eq(norm_executed(stub),
                 SETUP_CMDS[:idx + 1] + ["continue"],
                 "setup fail %s executed prefix" % cmd)
        check_eq(ns["FAILED"], ["setup_gdb"],
                 "setup fail %s failed exact" % cmd)
        check_eq([b.spec for b in ns["BPS"]], SPECS,
                 "setup fail %s bps still armed" % cmd)
        check_verdict(text, 9, 10, ["setup_gdb"], "NOT-ARMED",
                      67108864, "setup fail " + cmd)
        check_in("### FAILED setup_gdb: "
                 "FakeGdbError('setup boom: %s')" % cmd, text,
                 "setup fail reason exact")

    # Continue failure alone: residual ARMED, empty failed list.
    ns, stub, logpath = load(Stub(continue_fails=True))
    text = readlog(logpath)
    check_eq(ns["FAILED"], [], "continue fail failed list")
    check_verdict(text, 9, 9, [], "ARMED", 67108864,
                  "continue fail residual verdict")
    check_in("### FAILED continue: "
             "FakeGdbError('not continuable') (inferior may "
             "still be stopped; continue manually)", text,
             "continue fail line exact")
    check_eq(norm_executed(stub), SETUP_CMDS + ["continue"],
             "continue attempted once last")
    check_eq([b.spec for b in ns["BPS"]], SPECS,
             "continue fail bps retained")

    # Setup and continue both failing.
    ns, stub, logpath = load(Stub(
        setup_fail_substr="pagination", continue_fails=True))
    text = readlog(logpath)
    check_eq(ns["FAILED"], ["setup_gdb"], "both fail list")
    check_verdict(text, 9, 10, ["setup_gdb"], "NOT-ARMED",
                  67108864, "both fail")
    check_in("### FAILED setup_gdb:", text, "both fail setup")
    check_in("### FAILED continue:", text, "both fail continue")
    check_eq(norm_executed(stub), [SETUP_CMDS[0], "continue"],
             "both fail executed exact")

    # One arm failure and one pending arm, separately exact.
    ns, stub, logpath = load(
        Stub(fail_substr="HandlePlayerToServerMessage"))
    text = readlog(logpath)
    check_eq(ns["FAILED"], ["dispatch"], "arm fail label")
    check_eq(ns["ARMED"],
             [x for x in LABELS if x != "dispatch"],
             "arm fail armed labels")
    check_eq(len(ns["BPS"]), 8, "arm fail bp count")
    check_verdict(text, 8, 9, ["dispatch"], "NOT-ARMED",
                  67108864, "arm fail")
    check_in("### FAILED dispatch: FakeGdbError("
             "'no symbol CNWSMessage::", text,
             "arm fail reason")

    ns, stub, logpath = load(
        Stub(pending_substr="GetSpellUsesLeft"))
    text = readlog(logpath)
    check_eq(ns["FAILED"], ["GetSpellUsesLeft"],
             "pending label exact")
    pending = [b for b in stub.bps
               if "GetSpellUsesLeft" in b.spec]
    check_eq(len(pending), 0, "pending bp deleted from stub")
    check_eq(len(ns["BPS"]), 8, "pending bp not registered")
    check_verdict(text, 8, 9, ["GetSpellUsesLeft"],
                  "NOT-ARMED", 67108864, "pending")
    check_in("breakpoint pending/unresolved", text,
             "pending reason exact")

    # Every arm failing still verdicts and continues.
    ns, stub, logpath = load(Stub(fail_all=True))
    text = readlog(logpath)
    check_eq((ns["ARMED"], ns["FAILED"]), ([], LABELS),
             "fail all labels exact")
    check_verdict(text, 0, 9, LABELS, "NOT-ARMED", 67108864,
                  "fail all")
    check_eq(norm_executed(stub), SETUP_CMDS + ["continue"],
             "fail all continue still issued")


def test_resource_swap_retention_partial_delete_raises():
    # Success swap: non-vacuous first set, carried seq/counters,
    # two RET bps retired, prior log closed, registry swapped.
    stub = Stub()
    ns, stub, logpath = load(stub)
    first_bps = list(ns["BPS"])
    check_eq([b.spec for b in first_bps], SPECS,
             "first set specs non-vacuous")
    bp = ns["UsesLeftBP"]("uses-spec")
    stub.regs = {"rdi": 0x400000, "rsi": 42, "rdx": 1,
                 "rcx": 0, "r8": 0}
    check_eq(bp.stop(), False, "uses stop False")
    check_eq(bp.stop(), False, "uses stop2 False")
    check_eq(len(stub.finish_bps), 2, "two RET bps pending")
    check_eq(ns["_SEQ"], [2], "seq before swap exact")
    ns["HITS"]["dispatch_seen"] = 11
    ns["HITS"]["handler"] = 4
    prior_log = ns["log"]
    ns2, stub, logpath2 = load(stub, logpath=logpath)
    check_eq([b.deleted for b in first_bps], [True] * 9,
             "first set all deleted on swap")
    check_eq([b.deleted for b in stub.finish_bps],
             [True, True], "RET bps retired on swap")
    check_eq(ns2["_SEQ"], [2], "seq carried exact")
    check(ns2["HITS"] is ns["HITS"], "hits identity carried")
    check_eq((ns2["HITS"]["dispatch_seen"],
              ns2["HITS"]["handler"]), (11, 4),
             "counter values carried")
    check_eq(prior_log.closed, True, "prior log closed")
    text = readlog(logpath)
    check_eq(text.count("retired 2 pending RET"), 1,
             "retired line count exact")
    check_verdict(text, 9, 9, [], "ARMED", 67108864,
                  "swap second verdict", count=2)
    reg = stub.gdb._tap_family_registry["tap_session"]
    check(reg["bps"] is ns2["BPS"], "registry swapped to new")

    # Arm-nothing re-source retains prior set, which still emits
    # with the carried seq.
    live_before = list(ns2["BPS"])
    check_eq(len(live_before), 9, "retained set non-vacuous")
    stub.fail_all = True
    ns3, stub, logpath3 = load(stub, logpath=logpath)
    check_eq([b.deleted for b in live_before], [False] * 9,
             "retained set not deleted")
    text = readlog(logpath)
    check_in("### re-source armed nothing; prior tap set "
             "retained (9 bps)", text, "retained line exact")
    check_verdict(text, 0, 9, LABELS, "NOT-ARMED", 67108864,
                  "retained verdict", count=3)
    reg = stub.gdb._tap_family_registry["tap_session"]
    check(reg["bps"] is ns2["BPS"],
          "registry restored to prior set")
    check_eq(ns3["_SEQ"], [2], "seq still carried retained")
    dispatch_bp = live_before[2]
    stub.mem[0x200000] = b"p\x06\x12hello" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x200000, "rcx": 8}
    check_eq(dispatch_bp.stop(), False,
             "retained dispatch stop False")
    text = readlog(logpath)
    check_in("dispatch seq=3 a1(rsi)=7 len=8 major=0x06",
             text, "retained tap emits carried seq")
    check_eq(ns2["HITS"]["dispatch_seen"], 12,
             "retained tap counter advances")

    # Partial-arm swap: new set wins, prior deleted, FAILED named.
    stub = Stub()
    ns, stub, logpath = load(stub)
    first_bps = list(ns["BPS"])
    stub.fail_substr = "HandlePlayerToServerMessage"
    ns2, stub, logpath2 = load(stub, logpath=logpath)
    check_eq([b.deleted for b in first_bps], [True] * 9,
             "partial swap prior deleted")
    check_eq(ns2["FAILED"], ["dispatch"],
             "partial swap failed exact")
    check_eq(len(ns2["BPS"]), 8, "partial swap new count")
    reg = stub.gdb._tap_family_registry["tap_session"]
    check(reg["bps"] is ns2["BPS"], "partial swap registry new")
    check_verdict(readlog(logpath), 8, 9, ["dispatch"],
                  "NOT-ARMED", 67108864, "partial swap",
                  count=2)

    # Delete raising on a prior bp and a RET bp is swallowed;
    # the raising RET is not counted as retired.
    stub = Stub()
    ns, stub, logpath = load(stub)
    first_bps = list(ns["BPS"])
    bp = ns["UsesLeftBP"]("uses-spec")
    stub.regs = {"rdi": 0x400000, "rsi": 42, "rdx": 1,
                 "rcx": 0, "r8": 0}
    bp.stop()
    bp.stop()
    stub.delete_raise_substr = "SendFeedbackMessage"
    stub.finish_delete_raises = True
    ns2, stub, logpath2 = load(stub, logpath=logpath)
    check_eq([b.deleted for b in first_bps],
             [True] * 8 + [False],
             "delete-raises bp survives, rest deleted")
    check_eq([b.deleted for b in stub.finish_bps],
             [False, False], "RET delete-raises survive")
    text = readlog(logpath)
    check_not_in("pending RET", text,
                 "raising RETs not counted retired")
    check_verdict(text, 9, 9, [], "ARMED", 67108864,
                  "delete-raises swap verdict", count=2)
    reg = stub.gdb._tap_family_registry["tap_session"]
    check(reg["bps"] is ns2["BPS"],
          "delete-raises registry still swapped")

    # Prior log close raising is swallowed too.
    stub = Stub()
    ns, stub, logpath = load(stub)

    def bad_close():
        raise OSError("close refused")
    ns["log"].close = bad_close
    ns2, stub, logpath2 = load(stub, logpath=logpath)
    check_verdict(readlog(logpath), 9, 9, [], "ARMED",
                  67108864, "close-raises swap", count=2)
    ns["log"].close = lambda: None


def test_log_max_edges_cap_and_broken_log():
    table = [("0", 4096), ("-5", 4096), ("4095", 4096),
             ("4096", 4096), ("4097", 4097),
             ("999999999999", 1073741824),
             ("1073741824", 1073741824),
             ("1073741825", 1073741824),
             ("garbage", 67108864), ("", 67108864),
             (" 8192 ", 8192), ("+8192", 8192),
             ("8192.0", 67108864), ("0x2000", 67108864),
             ("1_000", 4096), ("67108864", 67108864)]
    for raw, want in table:
        ns, stub, logpath = load(env={"NWN_TAP_LOG_MAX": raw})
        check_eq(ns["LOG_MAX"], want,
                 "LOG_MAX %r exact" % raw)
        check_verdict(readlog(logpath), 9, 9, [], "ARMED",
                      want, "LOG_MAX %r verdict field" % raw)

    # Cap accounting exact: cap line once, drops after, force
    # verdict lands exactly once more.
    ns, stub, logpath = load(env={"NWN_TAP_LOG_MAX": "4096"})
    check_eq(ns["_log_bytes"], os.path.getsize(logpath),
             "log bytes matches file at load")
    check_eq(ns["_log_capped"], False, "not capped at load")
    for _ in range(50):
        ns["safe_log"]("x" * 500 + "\n")
    check_eq(ns["_log_capped"], True, "cap reached")
    text = readlog(logpath)
    check_eq(text.count("### log-cap reached"), 1,
             "cap line exactly once")
    check_in("### log-cap reached cap=4096 bytes=", text,
             "cap line fields")
    size_capped = os.path.getsize(logpath)
    ns["safe_log"]("dropped\n")
    check_eq(os.path.getsize(logpath), size_capped,
             "non-force line dropped after cap")
    check_not_in("dropped-marker-xyz", readlog(logpath),
                 "dropped line absent")
    ns["finish_arm"]("tap session", continue_after=False)
    text = readlog(logpath)
    check_eq(text.count("verdict=ARMED"), 2,
             "force verdict exactly second")
    check_eq(text.count("### log-cap reached"), 1,
             "cap line still once after force")
    last = text.rstrip("\n").split("\n")[-1]
    check_in("verdict=ARMED", last, "force verdict is last")
    check_eq(os.path.getsize(logpath) - size_capped,
             len(last) + 1, "force verdict bytes exact")

    # Pre-existing log already over cap at load.
    tmp = tempfile.mkdtemp(prefix="tap414-")
    _TMPDIRS.append(tmp)
    logpath = os.path.join(tmp, "capture.log")
    with open(logpath, "w") as f:
        f.write("y" * 5000 + "\n")
    ns, stub, logpath = load(
        env={"NWN_TAP_LOG_MAX": "4096"}, logpath=logpath)
    text = readlog(logpath)
    check_eq(ns["_log_capped"], True, "pre-over-cap capped")
    check_eq(text.count("### log-cap reached"), 1,
             "pre-over-cap cap line once")
    check_eq(text.count("### armed "), 0,
             "pre-over-cap armed lines dropped")
    check_eq(text.count("verdict=ARMED"), 1,
             "pre-over-cap verdict force lands")
    check_eq([b.spec for b in ns["BPS"]], SPECS,
             "pre-over-cap bps armed")

    # Broken log: write failure disables logging, even force.
    ns, stub, logpath = load()

    def bad_write(s):
        raise OSError("disk gone")
    ns["log"].write = bad_write
    ns["safe_log"]("boom\n")
    check_eq(ns["_log_broken"], True, "broken flag set")
    check_eq(stub.written,
             ["### tap log write FAILED; tap logging "
              "disabled, server continues\n"],
             "broken log gdb.write exact")
    ns["finish_arm"]("tap session", continue_after=False)
    check_eq(len(stub.written), 1,
             "broken log force verdict swallowed residual")
    check_eq(readlog(logpath).count("verdict=ARMED"), 1,
             "broken log only first verdict on disk")

    # Unwritable log path: NullLog, tap still arms/continues.
    tmp = tempfile.mkdtemp(prefix="tap414-")
    _TMPDIRS.append(tmp)
    ns, stub, logpath = load(logpath=tmp)
    check_eq(type(ns["log"]).__name__, "_NullLog",
             "unwritable log NullLog")
    check_eq([b.spec for b in ns["BPS"]], SPECS,
             "unwritable log bps armed")
    check_eq(norm_executed(stub), SETUP_CMDS + ["continue"],
             "unwritable log continue issued")
    check_eq(len(stub.written), 1, "unwritable log warned once")
    check_in("### tap log open FAILED " + tmp, stub.written[0],
             "unwritable log warning names path")


def test_dump_labels_and_payload_binding():
    # Normal dump exact fields.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, buf=b"p\x06\x12HELLO", cursor=3)
    check_eq(bp.stop(), False, "normal dump stop False")
    text = readlog(logpath)
    check_in("handler=input seq=1 major=0x06 verified "
             "minor=0x12 this=0x100000 player=0x300000 "
             "buflen=8 cursor=3 hits=1", text,
             "normal handler line exact")
    check_in("  buf@+0x38 ptr=0x200003 n=5 of remaining=5 "
             "hex=" + b"HELLO".hex() + "\n", text,
             "normal hex line exact")
    check_in("  asc@+0x38 HELLO\n", text, "normal asc exact")

    # Asc truncation at 512 of 600, hex complete.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, buf=b"p\x06\x12" + b"A" * 600,
                    cursor=3)
    check_eq(bp.stop(), False, "asc trunc stop False")
    text = readlog(logpath)
    check_in("ptr=0x200003 n=600 of remaining=600 hex="
             + (b"A" * 600).hex(), text, "asc trunc hex exact")
    check_in("asc@+0x38 " + "A" * 512
             + " asc-truncated shown=512 of 600\n", text,
             "asc trunc line exact")

    # MAXDUMP truncation.
    ns, stub, logpath = load()
    big = b"p\x06\x12" + b"B" * 20000
    bp = prod_setup(ns, stub, buf=big, cursor=3)
    stub.mem[0x200000] = big
    check_eq(bp.stop(), False, "maxdump stop False")
    text = readlog(logpath)
    check_in("n=16384 of remaining=20000 truncated hex="
             + (b"B" * 16384).hex(), text, "maxdump hex exact")
    check_in("asc-truncated shown=512 of 16384", text,
             "maxdump asc exact")

    # Minor mismatch: named, payload still dumped (pinned).
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, minor=0x99)
    check_eq(bp.stop(), False, "minor mismatch stop False")
    text = readlog(logpath)
    check_in("major=0x06 verified minor-mismatch reg=0x99 "
             "buf=0x12 minor=0x99", text,
             "minor mismatch line exact")
    check_in("hex=" + b"HELLO".hex(), text,
             "minor mismatch payload dumped pinned")

    # Major mismatch non-login: named, payload still dumped.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, minor=0x12,
                    buf=b"p\x09\x12HELLO", cursor=3)
    check_eq(bp.stop(), False, "major mismatch stop False")
    text = readlog(logpath)
    check_in("major-mismatch expected=0x06 observed=0x09 "
             "minor-buf=0x12", text, "major mismatch exact")
    check_in("hex=" + b"HELLO".hex(), text,
             "major mismatch payload dumped pinned")

    # Unverified framing: payload dumped (pinned residual).
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, minor=0x12,
                    buf=b"XYZHELLO!", cursor=3)
    check_eq(bp.stop(), False, "unverified stop False")
    text = readlog(logpath)
    check_in("major=unverified-framing", text,
             "unverified framing named")
    check_in("hex=" + b"HELLO!".hex(), text,
             "unverified payload dumped residual")

    # Empty, bad ptr, unreadable, short-read shapes.
    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, buf=b"p\x06\x12", cursor=3)
    check_eq(bp.stop(), False, "empty dump stop False")
    check_in("buf@+0x38 n=0 empty; no dump",
             readlog(logpath), "empty dump line")

    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, buf=b"p\x06\x12HELLO", cursor=3,
                    bufp=0x8000)
    check_eq(bp.stop(), False, "bad ptr stop False")
    text = readlog(logpath)
    check_in("buf-gap bad-buffer-ptr ptr=0x8000; no dump",
             text, "bad ptr line exact")
    check_not_in(b"HELLO".hex(), text, "bad ptr no payload")

    ns, stub, logpath = load()
    bp = prod_setup(ns, stub, buf=b"p\x06\x12HELLO", cursor=3)
    del stub.mem[0x200000]
    stub.mem[0x200000] = b"p\x06\x12"
    check_eq(bp.stop(), False, "unreadable dump stop False")
    text = readlog(logpath)
    check_in("buf-gap unreadable ptr=0x200003 n=5", text,
             "unreadable dump line exact")

    ns, stub, logpath = load()
    bp = prod_setup(ns, stub,
                    buf=b"p\x06\x12" + b"C" * 1000, cursor=3)
    stub.mem[0x200000] = b"p\x06\x12" + b"C" * 297
    check_eq(bp.stop(), False, "short read stop False")
    text = readlog(logpath)
    check_in("n=256 of remaining=1000 short-read hex="
             + (b"C" * 256).hex(), text, "short read exact")


def test_dispatch_gaps_heartbeat_and_majors():
    # Interesting majors 29 and 6 with exact head hex.
    for major in (29, 6):
        ns, stub, logpath = load()
        data = bytes([0x70, major, 0x12]) + b"hello"
        bp = dispatch_setup(ns, stub, data)
        check_eq(bp.stop(), False,
                 "major %d stop False" % major)
        text = readlog(logpath)
        check_in("dispatch seq=1 a1(rsi)=7 len=8 "
                 "major=0x%02x minor=0x12 head=%s"
                 % (major, data.hex()), text,
                 "major %d line exact" % major)
        check_eq((ns["HITS"]["dispatch_seen"],
                  ns["HITS"]["dispatch_interesting"],
                  ns["HITS"]["dispatch_gap"]), (1, 1, 0),
                 "major %d counters" % major)

    # Each gap class alone: delta exactly +1, seq consumed.
    gap_cases = [
        ("empty", b"p\x06\x12hello", 0, "reason=empty"),
        ("oversize", b"p\x06\x12hello", 200001,
         "reason=oversize"),
        ("short", b"p\x06", 2, "reason=short"),
        ("uninteresting", b"p\x09\x12hello", 8, None),
        ("unframed-unknown", b"\x09\x12hello", 7, None),
    ]
    for name, data, ln, reason in gap_cases:
        ns, stub, logpath = load()
        bp = dispatch_setup(ns, stub, data, ln=ln)
        check_eq(bp.stop(), False, "gap %s stop False" % name)
        text = readlog(logpath)
        check_eq((ns["HITS"]["dispatch_seen"],
                  ns["HITS"]["dispatch_interesting"],
                  ns["HITS"]["dispatch_gap"]), (1, 0, 1),
                 "gap %s counters exact" % name)
        check_eq(ns["_SEQ"], [1], "gap %s seq consumed" % name)
        if reason:
            check_in("dispatch-gap seq=1 %s a1(rsi)=7 len=%d"
                     % (reason, ln), text,
                     "gap %s line exact" % name)
        else:
            check_not_in("dispatch seq=", text,
                         "gap %s no dispatch line" % name)
            check_not_in("dispatch-gap", text,
                         "gap %s silent pinned" % name)

    # Bad-buf and unreadable gap reasons.
    ns, stub, logpath = load()
    bp = dispatch_setup(ns, stub, None, ln=8, buf=0x8000)
    check_eq(bp.stop(), False, "bad-buf stop False")
    check_in("dispatch-gap seq=1 reason=bad-buf a1(rsi)=7 "
             "len=8 buf=0x8000", readlog(logpath),
             "bad-buf line exact")
    check_eq(ns["HITS"]["dispatch_gap"], 1, "bad-buf counter")

    ns, stub, logpath = load()
    bp = dispatch_setup(ns, stub, None, ln=8, buf=0x600000)
    check_eq(bp.stop(), False, "unreadable gap stop False")
    check_in("dispatch-gap seq=1 reason=unreadable a1(rsi)=7 "
             "len=8 buf=0x600000", readlog(logpath),
             "unreadable gap line exact")
    check_eq(ns["HITS"]["dispatch_gap"], 1,
             "unreadable gap counter")

    # Heartbeat at seen=1000 carries pre-increment counters.
    ns, stub, logpath = load()
    ns["HITS"].update({"dispatch_seen": 999,
                       "dispatch_interesting": 40,
                       "dispatch_gap": 9, "handler": 3})
    bp = dispatch_setup(ns, stub, b"p\x06\x12hello")
    check_eq(bp.stop(), False, "heartbeat stop False")
    text = readlog(logpath)
    check_in("dispatch-heartbeat seen=1000 interesting=40 "
             "gap=9 handler=3", text, "heartbeat line exact")
    check_in("dispatch seq=1", text, "heartbeat then dispatch")
    check_eq(ns["HITS"]["dispatch_interesting"], 41,
             "heartbeat interesting after")


def test_call_ret_binding():
    ns, stub, logpath = load()
    bp = ns["UsesLeftBP"]("uses-spec")
    stub.regs = {"rdi": 0x400000, "rsi": 42, "rdx": 1,
                 "rcx": 0, "r8": 0}
    check_eq(bp.stop(), False, "uses stop False")
    text = readlog(logpath)
    check_in("CALL GetSpellUsesLeft seq=1 spell=42 class=1 "
             "domain=0 meta=0 stats=0x400000", text,
             "uses CALL exact")
    check_eq(len(stub.finish_bps), 1, "one RET bp")
    ret = ns["_RET_BPS"][-1]
    check_eq(ret.label,
             "GetSpellUsesLeft seq=1 spell=42 stats=0x400000",
             "RET label seq equals CALL seq")
    check_eq(ret.internal, True, "RET internal")
    check(ret.frame is stub.newest, "RET on newest frame")
    check_eq(ret.stop(), False, "RET stop False")
    check_in("RET GetSpellUsesLeft seq=1 spell=42 "
             "stats=0x400000 -> 3", readlog(logpath),
             "RET value exact")
    ret.return_value = None
    check_eq(ret.stop(), False, "RET none stop False")
    check_in("stats=0x400000 -> -1", readlog(logpath),
             "RET None maps -1")
    ret.out_of_scope()
    check_in("RET GetSpellUsesLeft seq=1 spell=42 "
             "stats=0x400000 out-of-scope", readlog(logpath),
             "RET out-of-scope exact")

    # ReadyCount / AddCast / Feedback / LoadChar exact lines.
    bp = ns["ReadyCountBP"]("ready-spec")
    stub.regs = {"rdi": 0x410000, "rsi": 7, "rdx": 3}
    check_eq(bp.stop(), False, "ready stop False")
    check_in("CALL ReadyCount seq=2 spell=7 level=3 "
             "classinfo=0x410000", readlog(logpath),
             "ready CALL exact")
    check_eq(ns["_RET_BPS"][-1].label,
             "ReadyCount seq=2 spell=7 classinfo=0x410000",
             "ready RET label seq")

    bp = ns["AddCastBP"]("addcast-spec")
    stub.regs = {"rdi": 0x420000, "rsi": 9, "rdx": 0x11,
                 "rcx": 0x22, "r8": 0x33, "r9": 0x44}
    check_eq(bp.stop(), False, "addcast stop False")
    check_in("CALL AddCastSpellActions seq=3 spell=9 "
             "creature=0x420000 rdx=0x11 rcx=0x22 r8=0x33 "
             "r9=0x44", readlog(logpath), "addcast CALL exact")

    bp = ns["FeedbackBP"]("feedback-spec")
    stub.regs = {"rdi": 0x420000, "rsi": 22}
    check_eq(bp.stop(), False, "feedback stop False")
    check_in("CALL SendFeedbackMessage seq=4 id=22 "
             "creature=0x420000", readlog(logpath),
             "feedback CALL exact")

    bp = ns["LoadCharBP"]("loadchar-spec")
    stub.regs = {"rsi": 1, "rdx": 0x300000}
    check_eq(bp.stop(), False, "loadchar stop False")
    check_in("loadchar seq=5 type=0x01 player=0x300000",
             readlog(logpath), "loadchar line exact")
    check_eq(ns["_SEQ"], [5], "seq total exact")

    # Finish-bp failure: RET-UNBOUND named, CALL still landed.
    stub.finish_raises = True
    bp = ns["UsesLeftBP"]("uses-spec2")
    stub.regs = {"rdi": 0x400000, "rsi": 43, "rdx": 1,
                 "rcx": 0, "r8": 0}
    check_eq(bp.stop(), False, "unbound stop False")
    text = readlog(logpath)
    check_in("CALL GetSpellUsesLeft seq=6 spell=43", text,
             "unbound CALL landed")
    check_in("RET-UNBOUND GetSpellUsesLeft seq=6 spell=43 "
             "stats=0x400000 finish-bp failed: "
             "FakeGdbError('no finish bp')", text,
             "RET-UNBOUND line exact")


def main():
    tests = [test_harness_and_stub_self_check,
             test_default_arm_exact,
             test_redaction_every_dump_path,
             test_examine_matrix,
             test_setup_continue_and_arm_failures,
             test_resource_swap_retention_partial_delete_raises,
             test_log_max_edges_cap_and_broken_log,
             test_dump_labels_and_payload_binding,
             test_dispatch_gaps_heartbeat_and_majors,
             test_call_ret_binding]
    # One counted floor check plus the ten test functions.
    check_eq(len(tests) + 1, EXPECTED_TESTS, "test count floor")
    for fn in tests:
        try:
            fn()
        finally:
            cleanup()
    if EXPECTED_CHECKS:
        check_eq(CHECKS[0], EXPECTED_CHECKS,
                 "exact check count")
    print("tap_session 414 residual OK (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
