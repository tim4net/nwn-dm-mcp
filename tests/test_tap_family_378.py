#!/usr/bin/env python3
"""Rig tap family tests (#378), audit-hardened (#695).

Every verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O (the
old file had 53 bare asserts; under -O the arm, redaction, seq
and rate-limit legs vanished). An AST self-check pins zero bare
asserts, a negative control proves check() can fail, the runner
has an exact test-count floor, and the final line pins the exact
check count, identical plain and -O. Per-test isolation: load()
restores sys.modules["gdb"] and the environment (including the
per-tag NWN_TAP_LOG_* overrides and NWN_PUMP_RATE), temp dirs are
removed and log handles closed after each test. The stub itself
is self-checked (spec/type/pending/delete, finish-bp internal
and return value, unknown-command refusal, gdb-shaped register
error, distinct selected/newest frames, write capture).

Exact pins: armed specs/labels in order and executed-command
order/count for all four files (setup prefix, one continue last,
pump_trace no auto-continue), verdict armed/total/failed/log_cap
/gen fields, failed vs pending arm legs split with residue pins
(pending bp deleted, failed bp never created, first/middle/last
and multi-failure shapes, examine-enabled load), dump legs with
exact n/remaining/ptr/hex/asc fields, redaction hex AND ascii
absence on login and login-framed-on-input legs, payload withheld
on cursor/bad-ptr/unreadable legs, exact MAXDUMP and asc caps
with boundary matrix, dispatch seq consumption across
good/gap/unframed/unreadable/filtered legs with exact HITS,
CALL/RET seq equality with return-value/None/out-of-scope/
RET-UNBOUND legs, re-source swap/retention/delete-failure legs
across the family with seq/HITS/gen carry-over and prior-log
close, deterministic-clock pump limiter with exact admitted/
suppressed/hits/flush counts and window-slide boundary, pump
rate env matrix, failing gdb.execute setup/continue shapes,
exploding-log and log-cap legs per file, per-tag log env
hermeticity, LOG_MAX env matrix, shared-log joint cap accounting,
and unwritable-log legs for every file.

Residuals pinned as-is, not endorsed: major/minor-mismatch
payloads still dump in tap_cast; cast/prod/pump verdicts are not
cap-exempt (console mirror still fires) while the session verdict
is force=True; negative/zero LOG_MAX caps cast/prod/pump on the
first line while tap_session clamps to 4096; NWN_PUMP_RATE=abc
silently defaults to 20 with no line while 0/negative clamps to
1 with a line; tap_session has no per-tag log override; every
dispatch stop consumes a seq including gap/filtered legs.

Run: python3 tests/test_tap_family_378.py
"""
import ast
import os
import re
import shutil
import sys
import tempfile
import time as real_time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(HERE, "..", "rig")

CHECKS = [0]
EXPECTED_CHECKS = 347
EXPECTED_TESTS = 14

SETUP_CMDS = ["set pagination off",
              "set breakpoint pending off",
              "handle SIGUSR1 nostop noprint pass",
              "handle SIGUSR2 nostop noprint pass"]
INPUT_SPEC = ("CNWSMessage::HandlePlayerToServerInputMessage"
              "(CNWSPlayer*, unsigned char)")
LOGIN_SPEC = ("CNWSMessage::HandlePlayerToServerLoginMessage"
              "(CNWSPlayer*, unsigned char)")
CHAT_SPEC = ("CNWSMessage::HandlePlayerToServerChatMessage"
             "(CNWSPlayer*, unsigned char)")
LEVELUP_SPEC = ("CNWSMessage::HandlePlayerToServerLevelUpMessage"
                "(CNWSPlayer*, unsigned char)")
DISPATCH_SPEC = ("CNWSMessage::HandlePlayerToServerMessage"
                 "(unsigned int, unsigned char*, unsigned int)")
LOADCHAR_A = ("CServerExoApp::LoadCharacterStart(unsigned char, "
              "CNWSPlayer*, CResRef, void*, unsigned int)")
LOADCHAR_B = ("CServerExoAppInternal::LoadCharacterStart"
              "(unsigned char, CNWSPlayer*, CResRef, void*, "
              "unsigned int)")
SESSION_SPECS = [
    INPUT_SPEC, LOGIN_SPEC, DISPATCH_SPEC, LOADCHAR_A, LOADCHAR_B,
    "_ZN17CNWSCreatureStats16GetSpellUsesLeftEjhhh",
    "_ZN27CNWSCreatureStats_ClassInfo"
    "27GetMemorizedSpellReadyCountEjh",
    "_ZN12CNWSCreature19AddCastSpellActions"
    "Ejiiii6Vectorjiiihiiih",
    "_ZN12CNWSCreature19SendFeedbackMessage"
    "EtP16CNWCCMessageDataP10CNWSPlayer",
]
SESSION_LABELS = ["input-handler", "login-handler", "dispatch",
                  "loadchar-a", "loadchar-b", "GetSpellUsesLeft",
                  "ReadyCount", "AddCastSpellActions",
                  "SendFeedbackMessage"]
CAST_SPECS = [INPUT_SPEC, LOGIN_SPEC, DISPATCH_SPEC,
              LOADCHAR_A, LOADCHAR_B]
CAST_LABELS = SESSION_LABELS[:5]
PROD_SPECS = [CHAT_SPEC, LEVELUP_SPEC, LOGIN_SPEC, DISPATCH_SPEC,
              LOADCHAR_A, LOADCHAR_B]
PROD_LABELS = ["chat-handler", "levelup-handler", "login-handler",
               "dispatch", "loadchar-a", "loadchar-b"]
PUMP_SPECS = ["_ZN10CNWSObject10RunActionsEjjm",
              "_ZN12CNWSCreature17UpdateActionQueueEv"]
PUMP_LABELS = ["pump-RunActions", "pump-UpdateActionQueue"]
SECRET = b"SECRETCHAT"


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


def check_no_secret(text, label):
    check_not_in(SECRET.decode(), text, label + " ascii absent")
    check_not_in(SECRET.hex(), text, label + " hex absent")


class FakeMemoryError(Exception):
    pass


class FakeGdbError(RuntimeError):
    pass


class FakeFrame:
    def __init__(self, stub, tag):
        self.stub = stub
        self.tag = tag

    def read_register(self, name):
        # Bare KeyError pinned as-is: the landed 416 residual
        # suite imports this stub and pins that shape.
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

    def __init__(self, fail_all=False, fail_substrs=(),
                 fail_substr=None,
                 pending_substr=None, finish_fails=False,
                 return_value=3, setup_fail_substr=None,
                 continue_fails=False, examine_count=5):
        self.regs = {}
        self.mem = {}
        self.executed = []
        self.bps = []
        self.finish_bps = []
        self.written = []
        self.fail_all = fail_all
        self.fail_substrs = tuple(fail_substrs)
        # Historical singular knob, also settable after
        # construction (test_tap_family_416_residual).
        self.fail_substr = fail_substr
        self.pending_substr = pending_substr
        self.finish_fails = finish_fails
        self.return_value = return_value
        self.setup_fail_substr = setup_fail_substr
        self.continue_fails = continue_fails
        self.examine_count = examine_count
        self.selected = FakeFrame(self, "selected")
        self.newest = FakeFrame(self, "newest")
        stub = self

        class Breakpoint:
            def __init__(self, spec, bp_type=None):
                if stub.fail_all or (
                        stub.fail_substr
                        and stub.fail_substr in spec) or any(
                        s in spec for s in stub.fail_substrs):
                    raise RuntimeError("no symbol " + spec)
                self.spec = spec
                self.bp_type = bp_type
                self.location = "loc:" + spec
                self.pending = bool(
                    stub.pending_substr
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
                self.frame = frame
                self.internal = internal
                self.return_value = stub.return_value
                self.deleted = False
                stub.finish_bps.append(self)

            def delete(self):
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
                for i in range(stub.examine_count):
                    Breakpoint("examine-sender-%d" % i, 1)
                return
            raise FakeGdbError("unknown command " + cmd)

        gdb = types.ModuleType("gdb")
        gdb.Breakpoint = Breakpoint
        gdb.FinishBreakpoint = FinishBreakpoint
        gdb.BP_BREAKPOINT = 1
        gdb.MemoryError = FakeMemoryError
        gdb.error = FakeGdbError
        gdb.execute = execute
        gdb.breakpoints = lambda: list(stub.bps)
        gdb.selected_frame = lambda: stub.selected
        gdb.newest_frame = lambda: stub.newest
        gdb.selected_inferior = lambda: FakeInferior(stub)
        gdb.write = lambda s: stub.written.append(s)
        self.gdb = gdb


_TMPDIRS = []
_LOGS = []
ENV_KEYS = ["NWN_TAP_LOG", "NWN_TAP_EXAMINE", "NWN_TAP_LOG_MAX",
            "NWN_TAP_LOG_TAP_CAST", "NWN_TAP_LOG_TAP_PROD",
            "NWN_TAP_LOG_PUMP_TRACE", "NWN_TAP_LOG_TAP_SESSION",
            "NWN_PUMP_RATE"]


def load(fname, stub=None, env=None, logpath=None):
    stub = stub or Stub()
    if logpath is None:
        tmp = tempfile.mkdtemp(prefix="tap378-")
        _TMPDIRS.append(tmp)
        logpath = os.path.join(tmp, "nested", "capture.log")
    old_env = dict(os.environ)
    had_gdb = "gdb" in sys.modules
    old_gdb = sys.modules.get("gdb")
    for key in ENV_KEYS:
        os.environ.pop(key, None)
    os.environ["NWN_TAP_LOG"] = logpath
    if env:
        os.environ.update(env)
    sys.modules["gdb"] = stub.gdb
    ns = {"__name__": "tap_under_test"}
    try:
        with open(os.path.join(RIG, fname)) as f:
            exec(compile(f.read(), fname, "exec"), ns)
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


def verdicts(text, name):
    return re.findall(
        r"### " + re.escape(name) + r" armed (\d+)/(\d+) "
        r"failed=(\[[^\]]*\]) verdict=(\S+)", text)


def check_verdict(text, name, armed, total, failed, verdict,
                  label, count=1):
    found = verdicts(text, name)
    check_eq(len(found), count, label + " verdict line count")
    check_eq(found[-1],
             (str(armed), str(total), repr(failed), verdict),
             label + " verdict fields exact")


def check_arm_shape(ns, stub, specs, labels, label, types=None):
    check_eq([b.spec for b in stub.bps], specs,
             label + " specs exact in order")
    check_eq([b.bp_type for b in stub.bps],
             types if types is not None else [1] * len(specs),
             label + " bp_type exact per class")
    check_eq(ns["ARMED"], labels, label + " ARMED labels exact")
    check_eq(ns["FAILED"], [], label + " FAILED empty")
    check_eq([b.deleted for b in stub.bps],
             [False] * len(specs), label + " none deleted")


def prod_setup(ns, stub, name="input", major=0x06, minor=0x12,
               buf=b"p\x06\x12HELLO", cursor=3, blen=None,
               bufp=0x200000, mem_extra=64):
    thisp = 0x100000
    if blen is None:
        blen = len(buf)
    region = bytearray(0x50)
    region[0x38:0x40] = bufp.to_bytes(8, "little")
    region[0x40:0x44] = blen.to_bytes(4, "little")
    region[0x44:0x48] = cursor.to_bytes(4, "little")
    stub.mem[thisp] = bytes(region)
    stub.mem[bufp] = buf + b"\x00" * mem_extra
    stub.regs = {"rdi": thisp, "rsi": 0x300000, "rdx": minor}
    return ns["ProdBP"]("spec-" + name, name, major)


# Compatibility alias: test_tap_family_416_residual imports
# this helper by its historical name.
_prod_setup = prod_setup


def dispatch(ns, stub, buf, ln, addr=0x200000, a1=7, idx=2):
    if buf is not None:
        stub.mem[addr] = buf + b"\x00" * 64
    stub.regs = {"rsi": a1, "rdx": addr, "rcx": ln}
    return ns["BPS"][idx].stop()


class FakeTime:
    def __init__(self, now):
        self.now = now

    def time(self):
        return self.now

    def strftime(self, fmt, tup):
        return real_time.strftime(fmt, tup)

    def gmtime(self, sec=None):
        return real_time.gmtime(sec)


def test_harness_self_check():
    with open(os.path.abspath(__file__)) as f:
        tree = ast.parse(f.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts AST-pinned")
    before = CHECKS[0]
    try:
        check(False, "negative control")
        raised = False
    except AssertionError:
        raised = True
    check(raised, "check() negative control raises")
    check_eq(CHECKS[0], before + 2,
             "negative control counted exactly")
    stub = Stub()
    check(stub.selected is not stub.newest,
          "selected/newest frames distinct")
    check_eq(stub.selected.tag, "selected", "selected tag")
    check_eq(stub.newest.tag, "newest", "newest tag")
    try:
        stub.selected.read_register("rdi")
        raised = False
    except KeyError:
        raised = True
    check(raised, "unknown register KeyError pinned as-is")
    try:
        stub.gdb.execute("bogus command")
        raised = False
    except FakeGdbError:
        raised = True
    check(raised, "unknown gdb command refused")
    check_eq(stub.executed, ["bogus command"],
             "executed records refused command")
    stub.gdb.write("hello\n")
    check_eq(stub.written, ["hello\n"], "gdb.write captured")
    bp = stub.gdb.Breakpoint("some-spec", 1)
    check_eq((bp.spec, bp.bp_type, bp.pending, bp.deleted),
             ("some-spec", 1, False, False), "stub bp fields")
    bp.delete()
    check_eq(bp.deleted, True, "stub bp delete")
    fin = stub.gdb.FinishBreakpoint(stub.newest, internal=True)
    check_eq((fin.internal, fin.return_value), (True, 3),
             "stub finish bp fields")
    check(fin.frame is stub.newest, "finish bp frame identity")


def test_family_arms_all_exact():
    ns, stub, logpath = load("tap_session.py")
    text = readlog(logpath)
    check_arm_shape(ns, stub, SESSION_SPECS, SESSION_LABELS,
                    "session", [1, 1] + [None] * 7)
    check_verdict(text, "tap session", 9, 9, [], "ARMED",
                  "session")
    check_in("log_cap=67108864", text, "session log_cap field")
    check_in("examine_breakpoints.gdb skipped", text,
             "session examine skipped line")
    check_not_in("FAILED", text, "session no FAILED text")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "session executed order/count exact")
    for lab in SESSION_LABELS:
        check_in("### armed %s at loc:" % lab, text,
                 "session armed line " + lab)

    ns, stub, logpath = load("tap_cast.py")
    text = readlog(logpath)
    check_arm_shape(ns, stub, CAST_SPECS, CAST_LABELS, "cast",
                    [1, 1, None, 1, 1])
    check_verdict(text, "tap cast-probe", 5, 5, [], "ARMED",
                  "cast")
    check_in("log=%s log_cap=67108864 gen=1" % logpath, text,
             "cast verdict log/cap/gen fields")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "cast executed order/count exact")
    check_eq(ns["DISPATCH_MAJORS"], (2, 29, 6),
             "cast dispatch majors")
    check_eq(ns["MAXDUMP"], 16384, "cast MAXDUMP")

    ns, stub, logpath = load("tap_prod.py")
    text = readlog(logpath)
    check_arm_shape(ns, stub, PROD_SPECS, PROD_LABELS, "prod",
                    [1, 1, 1, None, 1, 1])
    check_verdict(text, "tap production", 6, 6, [], "ARMED",
                  "prod")
    check_in("gen=1", text, "prod verdict gen field")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "prod executed order/count exact")
    check_eq(ns["DISPATCH_MAJORS"], (2, 29),
             "prod dispatch majors narrower")

    ns, stub, logpath = load("pump_trace.py")
    text = readlog(logpath)
    check_arm_shape(ns, stub, PUMP_SPECS, PUMP_LABELS, "pump")
    check_verdict(text, "pump trace", 2, 2, [], "ARMED", "pump")
    check_eq(stub.executed, SETUP_CMDS,
             "pump executed setup only, no auto-continue")
    check_eq(ns["PUMP_RATE"], 20, "pump default rate")
    check_eq([b.tap_name for b in ns["PUMP_BPS"]],
             ["RunActions", "UpdateActionQueue"],
             "pump bp names exact")


def test_failed_and_pending_split():
    # Failed: constructor raises, no bp object survives.
    ns, stub, logpath = load(
        "tap_session.py",
        Stub(fail_substrs=("GetSpellUsesLeft",)))
    text = readlog(logpath)
    check_verdict(text, "tap session", 8, 9,
                  ["GetSpellUsesLeft"], "NOT-ARMED", "failed")
    check_in("### FAILED GetSpellUsesLeft: "
             "RuntimeError('no symbol ", text,
             "failed reason text exact")
    check_eq([b.spec for b in stub.bps],
             [s for s in SESSION_SPECS
              if "GetSpellUsesLeft" not in s],
             "failed bp never created, rest exact")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "failed leg still continues last")

    # Pending: bp created, then deleted before the raise.
    ns, stub, logpath = load(
        "tap_session.py",
        Stub(pending_substr="GetSpellUsesLeft"))
    text = readlog(logpath)
    check_verdict(text, "tap session", 8, 9,
                  ["GetSpellUsesLeft"], "NOT-ARMED", "pending")
    check_in("pending/unresolved", text,
             "pending reason text")
    pend = [b for b in stub.bps
            if "GetSpellUsesLeft" in b.spec]
    check_eq(len(pend), 1, "pending bp was created")
    check_eq(pend[0].deleted, True,
             "pending bp deleted before raise, no residue")
    check_eq([b.deleted for b in stub.bps
              if "GetSpellUsesLeft" not in b.spec],
             [False] * 8, "pending leg others live")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "pending leg still continues last")

    # First / middle / last single failures, cast file.
    for substr, label in (
            ("HandlePlayerToServerInputMessage",
             "input-handler"),
            ("HandlePlayerToServerMessage(unsigned", "dispatch"),
            ("Internal::LoadCharacterStart", "loadchar-b")):
        ns, stub, logpath = load(
            "tap_cast.py", Stub(fail_substrs=(substr,)))
        text = readlog(logpath)
        check_verdict(text, "tap cast-probe", 4, 5, [label],
                      "NOT-ARMED", "cast fail " + label)
        check_eq(ns["FAILED"], [label],
                 "cast FAILED exact " + label)
        check_eq(len(stub.bps), 4,
                 "cast live bp count " + label)

    # Multi-failure keeps arm order in the failed list.
    ns, stub, logpath = load(
        "tap_cast.py",
        Stub(fail_substrs=(
            "HandlePlayerToServerLoginMessage",
            "HandlePlayerToServerInputMessage")))
    text = readlog(logpath)
    check_verdict(text, "tap cast-probe", 3, 5,
                  ["input-handler", "login-handler"],
                  "NOT-ARMED", "cast multi-fail")
    check_eq([b.spec for b in stub.bps],
             [DISPATCH_SPEC, LOADCHAR_A, LOADCHAR_B],
             "cast multi-fail survivors exact")

    # Examine enabled: sourced, registered, verdict counts it.
    ns, stub, logpath = load(
        "tap_session.py", env={"NWN_TAP_EXAMINE": "1"})
    text = readlog(logpath)
    check_verdict(text, "tap session", 10, 10, [], "ARMED",
                  "examine enabled")
    check_in("WARNING examine_breakpoints.gdb sourcing", text,
             "examine warning line")
    check_in("examine_breakpoints.gdb sourced, 5 "
             "breakpoint(s) registered", text,
             "examine registered count exact")
    check_eq(ns["ARMED"][-1], "examine-breakpoints",
             "examine label last")
    check_eq(stub.executed[-1], "continue",
             "examine leg continue last")
    check_eq(len([c for c in stub.executed
                  if c.startswith("source ")]), 1,
             "examine sourced exactly once")


def test_dump_matrix():
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub)
    check_eq(bp.stop(), False, "dump stop returns False")
    text = readlog(logpath)
    check_in("handler=input seq=1 major=0x06 verified "
             "minor=0x12", text, "dump handler line fields")
    check_in("buflen=8 cursor=3 hits=1", text,
             "dump buflen/cursor/hits exact")
    check_in("buf@+0x38 ptr=0x200000 n=5 of remaining=5 "
             "hex=48454c4c4f", text, "dump hex exact from cursor")
    check_in("asc@+0x38 HELLO\n", text, "dump asc exact")
    check_not_in("700612", text.split("handler=input")[1],
                 "dump header bytes withheld")

    # Empty shapes: cursor == buflen, buflen 0.
    for buf, cursor, blen, tag in (
            (b"p\x06\x12", 3, 3, "cursor==buflen"),
            (b"", 0, 0, "buflen0")):
        ns, stub, logpath = load("tap_cast.py")
        bp = prod_setup(ns, stub, buf=buf, cursor=cursor,
                        blen=blen)
        check_eq(bp.stop(), False, tag + " stop False")
        text = readlog(logpath)
        check_in("buf@+0x38 n=0 empty; no dump", text,
                 tag + " empty line exact")
        check_not_in("hex=", text.split("handler=input")[1],
                     tag + " no hex dump")

    # Cursor past buflen (incl. u32-wrapped negative): withheld.
    for cursor, tag in ((99, "cursor99"),
                        (0xFFFFFFFF, "cursor u32 max")):
        ns, stub, logpath = load("tap_cast.py")
        bp = prod_setup(ns, stub, cursor=cursor)
        check_eq(bp.stop(), False, tag + " stop False")
        text = readlog(logpath)
        check_in("buf-gap cursor-past-buflen cursor=%d "
                 "buflen=8; no dump" % cursor, text,
                 tag + " gap line exact")
        check_not_in("48454c4c4f", text, tag + " payload withheld")
        check_not_in("HELLO", text, tag + " ascii withheld")

    # Login redaction: hex AND ascii absent, exact n.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub, name="login", major=0x02,
                    minor=0x01, buf=b"p\x02\x01" + SECRET,
                    cursor=3)
    check_eq(bp.stop(), False, "login stop False")
    text = readlog(logpath)
    check_in("buf@+0x38 ptr=0x200000 n=10 redacted=login "
             "payload", text, "login redacted line exact")
    check_no_secret(text, "login")

    # Login-framed bytes on the input handler redact too.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub, name="input", major=0x06,
                    minor=0x01, buf=b"p\x02\x01" + SECRET,
                    cursor=3)
    check_eq(bp.stop(), False, "login-framed input stop False")
    text = readlog(logpath)
    check_in("major-mismatch expected=0x06 observed=0x02",
             text, "login-framed mismatch note")
    check_in("redacted=login", text, "login-framed redacted")
    check_no_secret(text, "login-framed input")

    # Major mismatch (non-login) still dumps: pinned as-is.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub, buf=b"p\x09\x12HELLO", cursor=3)
    check_eq(bp.stop(), False, "major mismatch stop False")
    text = readlog(logpath)
    check_in("major-mismatch expected=0x06 observed=0x09 "
             "minor-buf=0x12", text, "major mismatch note exact")
    check_in("hex=48454c4c4f", text,
             "major mismatch payload dumped as-is")

    # Minor mismatch note exact.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub, minor=0x99)
    check_eq(bp.stop(), False, "minor mismatch stop False")
    check_in("minor-mismatch major=0x06 minor-reg=0x99 "
             "minor-buf=0x12", readlog(logpath),
             "minor mismatch note exact")

    # Bad buffer pointer withheld.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub, bufp=0x1000)
    check_eq(bp.stop(), False, "bad ptr stop False")
    text = readlog(logpath)
    check_in("buf-gap bad-buffer-ptr ptr=0x1000; no dump",
             text, "bad ptr line exact")
    check_not_in("HELLO", text, "bad ptr payload withheld")

    # Unreadable small dump: head unreadable, gap line, withheld.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub, bufp=0x200000)
    del stub.mem[0x200000]
    check_eq(bp.stop(), False, "unreadable stop False")
    text = readlog(logpath)
    check_in("major=unreadable-head", text,
             "unreadable head note")
    check_in("buf-gap unreadable ptr=0x200003 n=5", text,
             "unreadable gap line exact")
    check_not_in("hex=", text.split("handler=input")[1],
                 "unreadable no hex")


def test_dump_caps_and_short_read():
    # Exactly MAXDUMP remaining: no truncation marker.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub,
                    buf=b"p\x06\x12" + b"A" * 16384, cursor=3)
    check_eq(bp.stop(), False, "exact cap stop False")
    text = readlog(logpath)
    check_in("n=16384 of remaining=16384 hex=", text,
             "exact cap n/remaining")
    check_not_in("truncated", text.split("handler=input")[1]
                 .split("asc@")[0], "exact cap no truncated")
    hexpart = text.split("hex=")[1].split("\n")[0]
    check_eq(len(hexpart), 32768, "exact cap hex length")
    check_in("asc-truncated shown=512 of 16384", text,
             "asc cap line exact")

    # MAXDUMP+1 remaining: truncated, dumped length capped.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub,
                    buf=b"p\x06\x12" + b"A" * 16385, cursor=3)
    check_eq(bp.stop(), False, "over cap stop False")
    text = readlog(logpath)
    check_in("buflen=16388", text, "over cap buflen exact")
    check_in("n=16384 of remaining=16385 truncated hex=",
             text, "over cap n/remaining/truncated exact")
    hexpart = text.split("hex=")[1].split("\n")[0]
    check_eq(len(hexpart), 32768, "over cap hex capped exact")
    ascpart = text.split("asc@+0x38 ")[1].split(" ")[0]
    check_eq(len(ascpart), 512, "asc shown capped exact")

    # Short read: region ends inside a large dump, 256 fallback.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub, buf=b"p\x06\x12" + b"B" * 5000,
                    cursor=3, mem_extra=0)
    stub.mem[0x200000] = stub.mem[0x200000][:300]
    check_eq(bp.stop(), False, "short read stop False")
    text = readlog(logpath)
    check_in("n=256 of remaining=5000 short-read hex=", text,
             "short-read line exact")
    hexpart = text.split("hex=")[1].split("\n")[0]
    check_eq(len(hexpart), 512, "short-read hex length exact")


def test_dispatch_seq_consumption():
    ns, stub, logpath = load("tap_cast.py")
    check_eq(dispatch(ns, stub, b"p\x06\x12payload", 10),
             False, "dispatch good stop False")
    check_eq(dispatch(ns, stub, None, 999999, addr=0x210000),
             False, "dispatch oversize stop False")
    check_eq(dispatch(ns, stub, b"\x06\x12unframed", 10,
                      addr=0x220000),
             False, "dispatch unframed stop False")
    check_eq(dispatch(ns, stub, None, 10, addr=0x999000),
             False, "dispatch unreadable stop False")
    check_eq(dispatch(ns, stub, b"p\x09\x12filtered", 10,
                      addr=0x230000),
             False, "dispatch filtered stop False")
    check_eq(dispatch(ns, stub, b"p\x06\x12payload", 10),
             False, "dispatch good2 stop False")
    text = readlog(logpath)
    seqs = re.findall(r"dispatch(?:-gap|-unframed)? seq=(\d+)",
                      text)
    check_eq(seqs, ["1", "2", "3", "4", "6"],
             "seq consumed by gap/unframed/unreadable/filtered")
    check_in("dispatch seq=1 a1(rsi)=7 len=10 major=0x06 "
             "minor=0x12 head=", text, "dispatch line exact")
    check_in("dispatch-gap seq=2 reason=oversize a1(rsi)=7 "
             "len=999999", text, "oversize gap exact")
    check_in("dispatch-unframed seq=3", text, "unframed exact")
    check_in("dispatch-gap seq=4 reason=unreadable", text,
             "unreadable gap exact")
    check_eq(ns["HITS"],
             {"dispatch_seen": 6, "dispatch_interesting": 2,
              "dispatch_gap": 3, "dispatch_filtered": 1,
              "handler": 0},
             "dispatch HITS exact")

    # Empty / short / bad-buf gap reasons.
    ns, stub, logpath = load("tap_cast.py")
    dispatch(ns, stub, None, 0)
    dispatch(ns, stub, b"p\x06", 2, addr=0x210000)
    dispatch(ns, stub, None, 10, addr=0x1000)
    text = readlog(logpath)
    check_in("reason=empty", text, "empty gap reason")
    check_in("reason=short", text, "short gap reason")
    check_in("reason=bad-buf", text, "bad-buf gap reason")
    check_eq(ns["HITS"]["dispatch_gap"], 3, "gap count exact")

    # Login dispatch head redacted hex and ascii.
    ns, stub, logpath = load("tap_cast.py")
    dispatch(ns, stub, b"p\x02\x01" + SECRET, 13)
    text = readlog(logpath)
    check_in("major=0x02 minor=0x01 head=redacted-login", text,
             "login dispatch head redacted exact")
    check_no_secret(text, "login dispatch")

    # Prod dispatch filters major 0x06 (cast census only).
    ns, stub, logpath = load("tap_prod.py")
    dispatch(ns, stub, b"p\x06\x12payload", 10, idx=3)
    text = readlog(logpath)
    check_not_in("dispatch seq=", text,
                 "prod filters input major, no line")
    check_eq(ns["HITS"]["dispatch_filtered"], 1,
             "prod filtered count exact")
    check_eq(ns["_SEQ"][0], 1, "prod filtered consumes seq")


def test_cast_seq_binding_and_ret():
    ns, stub, logpath = load("tap_session.py")
    bp = ns["BPS"][5]
    stub.regs = {"rdi": 0x400000, "rsi": 42, "rdx": 1,
                 "rcx": 0, "r8": 0}
    check_eq(bp.stop(), False, "usesleft stop False")
    text = readlog(logpath)
    call = re.search(r"CALL GetSpellUsesLeft seq=(\d+) spell=42 "
                     r"class=1 domain=0 meta=0 stats=0x400000",
                     text)
    check(call is not None, "CALL line exact fields")
    check_eq(len(stub.finish_bps), 1, "one RetLogger created")
    ret = stub.finish_bps[-1]
    check_eq(ret.internal, True, "RetLogger internal")
    check(ret.frame is stub.newest, "RetLogger newest frame")
    label_seq = re.search(r"seq=(\d+)", ret.label)
    check(label_seq is not None, "RET label carries seq")
    check_eq(label_seq.group(1), call.group(1),
             "CALL seq equals RET seq")
    check_eq(ret.stop(), False, "RET stop False")
    check_in("RET %s -> 3" % ret.label, readlog(logpath),
             "RET return value exact")

    # None return value maps to -1; out_of_scope line exact.
    ns, stub, logpath = load("tap_session.py",
                             Stub(return_value=None))
    stub.regs = {"rdi": 0x400000, "rsi": 7, "rdx": 0,
                 "rcx": 0, "r8": 0}
    ns["BPS"][5].stop()
    ret = stub.finish_bps[-1]
    check_eq(ret.stop(), False, "RET None stop False")
    check_in("RET %s -> -1" % ret.label, readlog(logpath),
             "RET None maps to -1 exact")
    ret.out_of_scope()
    check_in("RET %s out-of-scope" % ret.label,
             readlog(logpath), "RET out-of-scope exact")

    # Finish-bp failure: RET-UNBOUND, CALL and verdict survive.
    ns, stub, logpath = load("tap_session.py",
                             Stub(finish_fails=True))
    stub.regs = {"rdi": 0x400000, "rsi": 42, "rdx": 1,
                 "rcx": 0, "r8": 0}
    check_eq(ns["BPS"][5].stop(), False,
             "finish-fails stop False")
    text = readlog(logpath)
    check_verdict(text, "tap session", 9, 9, [], "ARMED",
                  "finish-fails verdict survives")
    check_in("CALL GetSpellUsesLeft seq=1", text,
             "finish-fails CALL landed")
    check_in("RET-UNBOUND GetSpellUsesLeft seq=1 spell=42 "
             "stats=0x400000 finish-bp failed:", text,
             "RET-UNBOUND line exact")
    check_eq(len(stub.finish_bps), 0, "no RetLogger on failure")


def test_resource_family():
    # Cast swap: prior deleted, gen/seq/HITS carry, log closed.
    stub = Stub()
    ns1, stub, log1 = load("tap_cast.py", stub)
    first = list(stub.bps)
    dispatch(ns1, stub, b"p\x06\x12payload", 10)
    ns2, stub, log2 = load("tap_cast.py", stub)
    check_eq([b.deleted for b in first], [True] * 5,
             "cast re-source prior deleted")
    check_eq([b.spec for b in stub.bps[5:]], CAST_SPECS,
             "cast re-source specs exact")
    text2 = readlog(log2)
    check_verdict(text2, "tap cast-probe", 5, 5, [], "ARMED",
                  "cast re-source")
    check_in("gen=2", text2, "cast re-source gen increments")
    check_eq(ns1["log"].closed, True, "prior log closed on swap")
    dispatch(ns2, stub, b"p\x06\x12payload", 10)
    check_in("dispatch seq=2", readlog(log2),
             "seq carries across re-source, never restarts")
    check_eq(ns2["HITS"]["dispatch_seen"], 2,
             "HITS carry across re-source")

    # Arm-nothing re-source retains the prior working tap.
    stub = Stub()
    ns1, stub, log1 = load("tap_cast.py", stub)
    first = list(stub.bps)
    stub.fail_all = True
    ns2, stub, log2 = load("tap_cast.py", stub)
    text2 = readlog(log2)
    check_verdict(text2, "tap cast-probe", 0, 5, CAST_LABELS,
                  "NOT-ARMED", "arm-nothing re-source")
    check_in("re-source FAILED; prior gen=1 tap retained "
             "(5 bps)", text2, "retained line exact")
    check_eq([b.deleted for b in first], [False] * 5,
             "prior bps retained live")
    check_eq([b.spec for b in ns2["BPS"]], CAST_SPECS,
             "BPS restored to prior set")

    # Prior delete-failure tolerated, swap still lands.
    stub = Stub()
    ns1, stub, log1 = load("tap_cast.py", stub)
    first = list(stub.bps)
    first[1].delete_fails = True
    ns2, stub, log2 = load("tap_cast.py", stub)
    check_eq([b.deleted for b in first],
             [True, False, True, True, True],
             "delete-failure tolerated per bp")
    check_verdict(readlog(log2), "tap cast-probe", 5, 5, [],
                  "ARMED", "delete-failure swap verdict")

    # Prod and pump re-source shapes.
    stub = Stub()
    ns1, stub, log1 = load("tap_prod.py", stub)
    first = list(stub.bps)
    ns2, stub, log2 = load("tap_prod.py", stub)
    check_eq([b.deleted for b in first], [True] * 6,
             "prod re-source prior deleted")
    check_in("gen=2", readlog(log2), "prod gen increments")

    stub = Stub()
    ns1, stub, log1 = load("pump_trace.py", stub)
    first = list(stub.bps)
    ns2, stub, log2 = load("pump_trace.py", stub)
    check_eq([b.deleted for b in first], [True] * 2,
             "pump re-source prior deleted")
    check_eq([b.spec for b in ns2["PUMP_BPS"]], PUMP_SPECS,
             "pump re-source specs exact")
    check_in("gen=2", readlog(log2), "pump gen increments")


def test_pump_deterministic_rate():
    ns, stub, logpath = load("pump_trace.py")
    fake = FakeTime(1000.0)
    ns["time"] = fake
    bp = ns["PUMP_BPS"][0]
    stub.regs = {"rdi": 0x500000}
    for _ in range(30):
        check_eq(bp.stop(), False, "pump stop False")
    text = readlog(logpath)
    check_eq(text.count("PUMP RunActions seq="), 20,
             "exactly rate admitted at fixed clock")
    check_eq(bp.hits, 30, "pump hits exact")
    check_eq(bp.suppressed, 10, "pump suppressed exact")
    check_eq(ns["_SEQ"][0], 20, "suppressed mint no seq")
    check_eq(ns["pump_off"](), None, "pump_off returns None")
    text = readlog(logpath)
    check_in("PUMP RunActions suppressed=10 hits=30", text,
             "flush on pump_off exact")
    check_in("### pump deleted RunActions", text,
             "pump deleted line")
    check_in("### pump trace OFF", text, "pump OFF line")
    check_eq(ns["PUMP_BPS"], [], "pump bps empty after off")
    ns["pump_off"]()
    check_in("pump trace already-off", readlog(logpath),
             "already-off line")

    # Window slide boundary with a small rate.
    ns, stub, logpath = load("pump_trace.py",
                             env={"NWN_PUMP_RATE": "3"})
    fake = FakeTime(2000.0)
    ns["time"] = fake
    bp = ns["PUMP_BPS"][0]
    stub.regs = {"rdi": 0x500000}
    for _ in range(5):
        bp.stop()
    check_eq((bp.hits, bp.suppressed), (5, 2),
             "rate3 admitted3 suppressed2")
    fake.now = 2000.5
    bp.stop()
    check_eq(bp.suppressed, 3, "inside window still suppressed")
    fake.now = 2001.0
    bp.stop()
    text = readlog(logpath)
    check_eq(bp.suppressed, 0, "slide flushes suppressed")
    check_in("PUMP RunActions suppressed=3 hits=7", text,
             "slide flush line exact")
    flush_at = text.index("suppressed=3")
    admitted_at = text.rindex("PUMP RunActions seq=")
    check(flush_at < admitted_at,
          "flush precedes admitted line")
    check_eq(text.count("PUMP RunActions seq="), 4,
             "slide admits again exact")

    # Delete failure: NOT-OFF, retained identity, retry, re-arm.
    ns, stub, logpath = load("pump_trace.py")
    ns["PUMP_BPS"][1].delete_fails = True
    ns["pump_off"]()
    text = readlog(logpath)
    check_not_in("pump trace OFF", text, "NOT-OFF not OFF")
    check_in("pump trace NOT-OFF remaining="
             "['UpdateActionQueue']", text,
             "NOT-OFF remaining exact")
    check_eq([b.tap_name for b in ns["PUMP_BPS"]],
             ["UpdateActionQueue"], "retained bp identity exact")
    ns["PUMP_BPS"][0].delete_fails = False
    ns["pump_off"]()
    check_in("pump trace OFF", readlog(logpath),
             "retry reaches OFF")
    ns2, stub, log2 = load("pump_trace.py", stub)
    check_eq([b.tap_name for b in ns2["PUMP_BPS"]],
             ["RunActions", "UpdateActionQueue"],
             "re-arm after off specs")


def test_pump_rate_env_matrix():
    for value, rate, line in (
            ("0", 1, "NWN_PUMP_RATE=0 invalid"),
            ("-5", 1, "NWN_PUMP_RATE=-5 invalid"),
            ("abc", 20, None),
            ("7", 7, None)):
        ns, stub, logpath = load(
            "pump_trace.py", env={"NWN_PUMP_RATE": value})
        check_eq(ns["PUMP_RATE"], rate,
                 "rate env %s exact" % value)
        text = readlog(logpath)
        if line:
            check_in(line, text, "rate clamp line " + value)
            check_in("clamped to 1", text,
                     "rate clamp text " + value)
        else:
            check_not_in("NWN_PUMP_RATE", text,
                         "rate silent default " + value)


def test_setup_and_continue_failures():
    # Setup failure mid-prefix: arms anyway, continue forced.
    ns, stub, logpath = load(
        "tap_cast.py", Stub(setup_fail_substr="SIGUSR2"))
    text = readlog(logpath)
    check_in("### setup FAILED:", text, "setup FAILED line")
    check_verdict(text, "tap cast-probe", 5, 5, [], "ARMED",
                  "setup-fail verdict")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "setup-fail executed exact")
    check_eq([b.spec for b in stub.bps], CAST_SPECS,
             "setup-fail still arms all")

    # Pump setup failure forces the continue it normally skips.
    ns, stub, logpath = load(
        "pump_trace.py", Stub(setup_fail_substr="SIGUSR1"))
    check_eq(stub.executed, SETUP_CMDS[:3] + ["continue"],
             "pump setup-fail forces continue, prefix exact")
    check_in("setup FAILED", readlog(logpath),
             "pump setup FAILED line")

    # Continue failure: console line, verdict already logged.
    ns, stub, logpath = load(
        "tap_cast.py", Stub(continue_fails=True))
    text = readlog(logpath)
    check_verdict(text, "tap cast-probe", 5, 5, [], "ARMED",
                  "continue-fail verdict in log")
    check(any("continue FAILED" in w for w in stub.written),
          "continue FAILED on console")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "continue attempted exactly once")


def test_log_failures_and_caps():
    # Exploding log: stop never propagates, broken named once.
    ns, stub, logpath = load("tap_cast.py")
    bp = prod_setup(ns, stub)

    class Exploding:
        def __init__(self):
            self.writes = 0

        def write(self, s):
            self.writes += 1
            raise OSError("disk full")

        def close(self):
            pass

    boom = Exploding()
    ns["log"] = boom
    stub.regs = {}
    check_eq(bp.stop(), False, "exploding log stop False")
    check(any("log write FAILED" in w for w in stub.written),
          "log write FAILED on console")
    writes_after_first = boom.writes
    check_eq(bp.stop(), False, "broken log second stop False")
    check_eq(boom.writes, writes_after_first,
             "broken log not retried")

    # Cast cap: cap line once, verdict console-mirrored.
    ns, stub, logpath = load(
        "tap_cast.py", env={"NWN_TAP_LOG_MAX": "300"})
    text = readlog(logpath)
    check_eq(text.count("log-cap reached cap=300"), 1,
             "cap line exactly once")
    check(any("verdict=ARMED" in w for w in stub.written),
          "capped verdict survives on console mirror")
    bp = prod_setup(ns, stub, buf=b"p\x06\x12" + b"B" * 5000,
                    cursor=3)
    bp.stop()
    bp.stop()
    text = readlog(logpath)
    check_eq(text.count("log-cap reached"), 1,
             "cap line still once after dumps")
    check(len(text) < 2000, "capped log stays bounded")

    # Session verdict force=True survives a pre-filled cap.
    tmp = tempfile.mkdtemp(prefix="tap378-")
    _TMPDIRS.append(tmp)
    logpath = os.path.join(tmp, "capture.log")
    with open(logpath, "w") as f:
        f.write("x" * 5000 + "\n")
    ns, stub, _ = load("tap_session.py",
                       env={"NWN_TAP_LOG_MAX": "4096"},
                       logpath=logpath)
    text = readlog(logpath)
    check_verdict(text, "tap session", 9, 9, [], "ARMED",
                  "session verdict survives cap")
    check_in("log_cap=4096", text, "session cap field exact")

    # Cast verdict does not survive the same pre-filled cap.
    tmp = tempfile.mkdtemp(prefix="tap378-")
    _TMPDIRS.append(tmp)
    logpath = os.path.join(tmp, "capture.log")
    with open(logpath, "w") as f:
        f.write("x" * 5000 + "\n")
    ns, stub, _ = load("tap_cast.py",
                       env={"NWN_TAP_LOG_MAX": "4096"},
                       logpath=logpath)
    text = readlog(logpath)
    check_eq(verdicts(text, "tap cast-probe"), [],
             "cast verdict swallowed by cap as-is")
    check(any("verdict=ARMED" in w for w in stub.written),
          "cast verdict on console mirror")


def test_env_hermeticity_and_log_max():
    # Per-tag override wins for cast/prod/pump when set.
    for fname, tag, name in (
            ("tap_cast.py", "NWN_TAP_LOG_TAP_CAST",
             "tap cast-probe"),
            ("tap_prod.py", "NWN_TAP_LOG_TAP_PROD",
             "tap production"),
            ("pump_trace.py", "NWN_TAP_LOG_PUMP_TRACE",
             "pump trace")):
        tmp = tempfile.mkdtemp(prefix="tap378-")
        _TMPDIRS.append(tmp)
        poison = os.path.join(tmp, "poison.log")
        ns, stub, logpath = load(fname, env={tag: poison})
        check_eq(ns["LOGPATH"], poison,
                 tag + " override wins")
        check_verdict(readlog(poison), name,
                      len(ns["ARMED"]), len(ns["ARMED"]), [],
                      "ARMED", tag + " verdict in poison log")
        check(not os.path.exists(logpath),
              tag + " tmp log untouched")

    # Session has no per-tag override: pinned as-is.
    tmp = tempfile.mkdtemp(prefix="tap378-")
    _TMPDIRS.append(tmp)
    poison = os.path.join(tmp, "poison.log")
    ns, stub, logpath = load(
        "tap_session.py",
        env={"NWN_TAP_LOG_TAP_SESSION": poison})
    check_eq(ns["LOGPATH"], logpath,
             "session ignores per-tag override as-is")
    check(not os.path.exists(poison),
          "session poison log never created")

    # LOG_MAX matrix.
    for fname, value, want in (
            ("tap_cast.py", "abc", 67108864),
            ("tap_cast.py", "-5", -5),
            ("tap_cast.py", "0", 0),
            ("tap_prod.py", "abc", 67108864),
            ("pump_trace.py", "abc", 67108864),
            ("tap_session.py", "abc", 67108864),
            ("tap_session.py", "-5", 4096),
            ("tap_session.py", "0", 4096),
            ("tap_session.py", "99999999999", 1073741824)):
        ns, stub, logpath = load(
            fname, env={"NWN_TAP_LOG_MAX": value})
        check_eq(ns["LOG_MAX"], want,
                 "%s LOG_MAX=%s exact" % (fname, value))

    # Negative cast cap trips on the first line.
    ns, stub, logpath = load(
        "tap_cast.py", env={"NWN_TAP_LOG_MAX": "-5"})
    text = readlog(logpath)
    check_in("log-cap reached cap=-5", text,
             "negative cap trips immediately as-is")
    check(any("verdict=ARMED" in w for w in stub.written),
          "negative cap verdict on console")

    # Shared log: cast + pump joint cap accounting, one state.
    stub = Stub()
    tmp = tempfile.mkdtemp(prefix="tap378-")
    _TMPDIRS.append(tmp)
    shared = os.path.join(tmp, "shared.log")
    ns1, stub, _ = load("tap_cast.py", stub, logpath=shared)
    ns2, stub, _ = load("pump_trace.py", stub, logpath=shared)
    check(ns1["_log_state"] is ns2["_log_state"],
          "shared log counter object joint")
    check_eq(ns1["_log_state"][0], os.path.getsize(shared),
             "shared counter equals bytes on disk")


def test_unwritable_log_family():
    for fname, specs, cont, mirrored in (
            ("tap_session.py", SESSION_SPECS, True, False),
            ("tap_cast.py", CAST_SPECS, True, True),
            ("tap_prod.py", PROD_SPECS, True, True),
            ("pump_trace.py", PUMP_SPECS, False, True)):
        tmp = tempfile.mkdtemp(prefix="tap378-")
        _TMPDIRS.append(tmp)
        blocker = os.path.join(tmp, "afile")
        with open(blocker, "w") as f:
            f.write("x")
        logpath = os.path.join(blocker, "capture.log")
        ns, stub, _ = load(fname, logpath=logpath)
        check_eq([b.spec for b in stub.bps], specs,
                 fname + " unwritable still arms exact")
        check_eq(ns["FAILED"], [],
                 fname + " unwritable FAILED empty")
        check(any("log open FAILED" in w for w in stub.written),
              fname + " log open FAILED on console")
        check_eq(any("verdict=ARMED" in w
                     for w in stub.written), mirrored,
                 fname + " verdict mirror as-is")
        check_eq("continue" in stub.executed, cont,
                 fname + " continue behaviour exact")


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    if len(tests) != EXPECTED_TESTS:
        print("FAIL test count %d != %d"
              % (len(tests), EXPECTED_TESTS))
        sys.exit(1)
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as e:
            failed += 1
            print("FAIL", name, repr(e))
        finally:
            cleanup()
    print("%d/%d passed, %d checks"
          % (len(tests) - failed, len(tests), CHECKS[0]))
    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        print("FAIL check count %d != %d"
              % (CHECKS[0], EXPECTED_CHECKS))
        sys.exit(1)
    sys.exit(1 if failed else 0)
