#!/usr/bin/env python3
"""tap_prod/tap_cast/pump_trace second-residual tests (#416),
audit-hardened (#696).

Every verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O (the
old file had 47 bare asserts; under -O every redaction, verdict,
counter and identity leg vanished and the runner still printed
12/12 passed). An AST self-check pins zero bare asserts, a
negative control proves check() can fail, the runner has an
exact test-count floor, and the final line pins the exact check
count, identical plain and -O. Per-test isolation: the load()
wrapper restores sys.modules["gdb"] and the environment
(including the per-tag NWN_TAP_LOG_* overrides the parent
loader in test_tap_family_378 does not pop), temp dirs are
removed and log handles closed after each test. The imported
Stub/load/readlog/_prod_setup surface is self-checked so stub
drift cannot silently weaken the legs below.

Exact pins: redaction on all three triggers (tap_major,
observed major, login in the handler name) with plain-ascii
AND hex absence, exact ptr/n fields and no hex/asc lines;
dispatch seen/interesting/filtered/gap counters and seq
consumption across login-head, framed-filtered, unframed,
gap (empty/oversize/bad-buf/short/unreadable) and heartbeat
shapes; setup-command attempt order/count per failure point,
combined setup+continue failure, continue-failure console-only
shape, null-log verdict on console with the unwritable path;
shared-log identity, seeded byte count, file content, joint
cap-trip and joint broken-log disablement in both load orders;
failed re-source at first/middle/last arm in all three taps
with non-vacuous new-bp counts, prior identity/specs, carried
seq, retained-tap emission at seq 42, and clean-swap prior
deletion/log close; loadchar dedupe key/window/extension/
expiry/same-alias/third-alias/resref matrix under a fake
clock; pump rate matrix (clamp vs silent fallback vs huge),
exact suppressed counts, window slide at t+1.0, off/already-
off/delete-failure/retry/re-arm; minor-mismatch, asc shown
length at both caps, ts rounding boundaries, and arm
pending/location/delete-failure legs.

Residuals pinned as-is, not endorsed: a setup failure skips
the remaining setup commands (only the attempted prefix plus
continue runs); minor-mismatch payloads still dump hex+asc;
the loadchar dedupe key is (type, player) only, so a distinct
resref inside the window is deduped, and every hit extends
the window; non-numeric/fractional pump rates fall back to 20
silently while huge rates are accepted unclamped; a failed
re-source leaves the new log handle open (only the clean-swap
branch closes the prior log); the parent Stub delete() does
not unregister the bp; a non-ASCII resref renders as dots
via asc() rather than unreadable and a missing register raises KeyError.

Run: python3 tests/test_tap_family_416_residual.py
"""
import ast
import os
import re
import shutil
import sys
import tempfile
import time as time_mod

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_tap_family_378 import (  # noqa: E402
    FakeMemoryError, Stub, load as _parent_load, readlog,
    _prod_setup)

CHECKS = [0]
EXPECTED_CHECKS = 413
EXPECTED_TESTS = 10

SETUP_CMDS = ["set pagination off",
              "set breakpoint pending off",
              "handle SIGUSR1 nostop noprint pass",
              "handle SIGUSR2 nostop noprint pass"]
PROD_SPECS = [
    "CNWSMessage::HandlePlayerToServerChatMessage"
    "(CNWSPlayer*, unsigned char)",
    "CNWSMessage::HandlePlayerToServerLevelUpMessage"
    "(CNWSPlayer*, unsigned char)",
    "CNWSMessage::HandlePlayerToServerLoginMessage"
    "(CNWSPlayer*, unsigned char)",
    "CNWSMessage::HandlePlayerToServerMessage"
    "(unsigned int, unsigned char*, unsigned int)",
    "CServerExoApp::LoadCharacterStart(unsigned char, "
    "CNWSPlayer*, CResRef, void*, unsigned int)",
    "CServerExoAppInternal::LoadCharacterStart(unsigned char, "
    "CNWSPlayer*, CResRef, void*, unsigned int)",
]
PROD_LABELS = ["chat-handler", "levelup-handler",
               "login-handler", "dispatch",
               "loadchar-a", "loadchar-b"]
CAST_SPECS = [
    "CNWSMessage::HandlePlayerToServerInputMessage"
    "(CNWSPlayer*, unsigned char)",
    PROD_SPECS[2], PROD_SPECS[3], PROD_SPECS[4], PROD_SPECS[5],
]
CAST_LABELS = ["input-handler", "login-handler", "dispatch",
               "loadchar-a", "loadchar-b"]
PUMP_SPECS = ["_ZN10CNWSObject10RunActionsEjjm",
              "_ZN12CNWSCreature17UpdateActionQueueEv"]
PUMP_LABELS = ["pump-RunActions", "pump-UpdateActionQueue"]
SECRET = b"SECRETCHAT"
PER_TAG_ENV = ["NWN_TAP_LOG_TAP_CAST", "NWN_TAP_LOG_TAP_PROD",
               "NWN_TAP_LOG_PUMP_TRACE", "NWN_PUMP_RATE"]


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
    check_not_in(b"SECRET".hex(), text, label + " short hex absent")


_TMPDIRS = []
_LOGS = []


def mktmp():
    tmp = tempfile.mkdtemp(prefix="tap416-")
    _TMPDIRS.append(tmp)
    return tmp


def load(fname, stub=None, env=None):
    """Parent loader plus isolation it lacks: per-tag log env
    overrides popped (an ambient one silently breaks the
    shared-path leg), sys.modules["gdb"] and the full
    environment restored, temp dir and log handle tracked."""
    stub = stub or Stub()
    old_env = dict(os.environ)
    had_gdb = "gdb" in sys.modules
    old_gdb = sys.modules.get("gdb")
    for key in PER_TAG_ENV:
        os.environ.pop(key, None)
    try:
        ns, stub, logpath = _parent_load(fname, stub, env=env)
    finally:
        os.environ.clear()
        os.environ.update(old_env)
        if had_gdb:
            sys.modules["gdb"] = old_gdb
        else:
            sys.modules.pop("gdb", None)
    _TMPDIRS.append(os.path.dirname(os.path.dirname(logpath)))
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


def _console_stub(**kw):
    stub = Stub(**kw)
    stub.console = []
    stub.gdb.write = stub.console.append
    return stub


class FakeClock:
    def __init__(self, now):
        self.now = now

    def time(self):
        return self.now

    gmtime = staticmethod(time_mod.gmtime)
    strftime = staticmethod(time_mod.strftime)


def armed_pairs(text):
    pairs = []
    for line in text.splitlines():
        if line.startswith("### armed ") and " at loc:" in line:
            label, spec = line[len("### armed "):].split(
                " at loc:", 1)
            pairs.append((label, spec))
    return pairs


def verdict_fields(text, name):
    return re.findall(
        r"### %s armed (\d+)/(\d+) failed=(\[[^\]]*\]) "
        r"verdict=(\S+) log=(\S+) log_cap=(\d+) gen=(\d+) " % name,
        text)


def check_verdict(text, name, armed, total, failed, verdict,
                  gen, label, count=1):
    found = verdict_fields(text, name)
    check_eq(len(found), count, label + " verdict line count")
    got = found[-1]
    check_eq(got[:4] + got[5:],
             (str(armed), str(total), repr(failed), verdict,
              "67108864", str(gen)),
             label + " verdict fields exact")
    return got[4]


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
    check_eq((bp.spec, bp.location, bp.pending, bp.deleted),
             ("some-spec", "loc:some-spec", False, False),
             "stub bp fields")
    check_eq(stub.bps, [bp], "stub bp registered")
    bp.delete()
    check_eq(bp.deleted, True, "stub bp deleted flag")
    check_eq(stub.bps, [bp],
             "stub delete does not unregister (pinned as-is)")
    bp.delete_fails = True
    try:
        bp.delete()
    except RuntimeError as exc:
        check_eq(str(exc), "delete refused",
                 "stub delete failure exact")
    else:
        raise AssertionError("delete_fails accepted")
    for kw, needle in (({"fail_substr": "Nope"}, "no symbol Nope-x"),
                       ({"pending_substr": "Pend"}, None)):
        s2 = Stub(**kw)
        if needle is None:
            p = s2.gdb.Breakpoint("Pend-x", 1)
            check_eq(p.pending, True, "stub pending flag")
            check_eq(s2.bps, [p], "stub pending registered")
        else:
            try:
                s2.gdb.Breakpoint("Nope-x", 1)
            except RuntimeError as exc:
                check_eq(str(exc), needle, "stub fail exact")
            else:
                raise AssertionError("fail_substr accepted")
            check_eq(s2.bps, [], "stub failed bp not registered")
    fin = stub.gdb.FinishBreakpoint(stub.gdb.selected_frame(),
                                    internal=True)
    check_eq((fin.return_value, stub.finish_bps), (3, [fin]),
             "stub finish bp fields")
    stub.regs = {"rdi": 0x1234}
    frame = stub.gdb.selected_frame()
    check_eq(frame.read_register("rdi"), 0x1234,
             "stub frame register")
    try:
        frame.read_register("nope")
    except KeyError as exc:
        check_eq(exc.args, ("nope",),
                 "missing register KeyError (pinned as-is)")
    else:
        raise AssertionError("missing register accepted")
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
    check_eq(stub.gdb.write("hello\n"), None,
             "stub default gdb.write is a no-op")
    stub.gdb.execute("continue")
    check_eq(stub.executed, ["continue"], "stub execute records")

    # load()/readlog()/_prod_setup() surface, with isolation.
    os.environ["NWN_TAP_LOG_TAP_CAST"] = "/nonexistent/ambient.log"
    had_gdb = "gdb" in sys.modules
    try:
        ns, stub, logpath = load("tap_cast.py", _console_stub())
        check_eq(os.environ.get("NWN_TAP_LOG_TAP_CAST"),
                 "/nonexistent/ambient.log",
                 "ambient per-tag env restored after load")
        check_eq("gdb" in sys.modules, had_gdb,
                 "sys.modules gdb restored after load")
    finally:
        os.environ.pop("NWN_TAP_LOG_TAP_CAST", None)
    check_eq(ns["LOGPATH"], logpath,
             "per-tag ambient override did not hijack logpath")
    check_eq([b.spec for b in stub.bps], CAST_SPECS,
             "cast specs exact order")
    check_eq(ns["ARMED"], CAST_LABELS, "cast labels exact order")
    check_eq(ns["FAILED"], [], "cast no failures")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "cast executed exact order/count")
    text = readlog(logpath)
    check_eq(armed_pairs(text),
             list(zip(CAST_LABELS, CAST_SPECS)),
             "cast armed lines exact")
    check_eq(check_verdict(text, "tap cast-probe", 5, 5, [],
                           "ARMED", 1, "cast default"),
             logpath, "cast verdict log path exact")
    check_eq("".join(stub.console).count("verdict=ARMED"), 1,
             "cast verdict mirrored to console once")
    bp = _prod_setup(ns, stub)
    check_eq((bp.spec, bp.tap_name, bp.tap_major),
             ("spec-input", "input", 0x06), "_prod_setup bp fields")
    check_eq(stub.regs,
             {"rdi": 0x100000, "rsi": 0x300000, "rdx": 0x12},
             "_prod_setup regs exact")
    region = stub.mem[0x100000]
    check_eq((int.from_bytes(region[0x38:0x40], "little"),
              int.from_bytes(region[0x40:0x44], "little"),
              int.from_bytes(region[0x44:0x48], "little")),
             (0x200000, 8, 3), "_prod_setup region fields exact")
    check_eq(stub.mem[0x200000][:8], b"p\x06\x12HELLO",
             "_prod_setup buffer exact")


def test_redaction_all_three_triggers():
    legs = [
        # observed login major at a chat handler
        ("tap_prod.py", "chat", 0x09, b"p\x02\x01" + SECRET,
         "major-mismatch expected=0x09 observed=0x02 "
         "minor-buf=0x01"),
        # login in the handler name, verified non-login major
        ("tap_prod.py", "login-chat", 0x09, b"p\x09\x01" + SECRET,
         "major=0x09 verified"),
        # login tap_major with unverified framing
        ("tap_cast.py", "handler", 0x02, b"X\x02\x01" + SECRET,
         "major=unverified-framing"),
        # plain login handler, verified
        ("tap_cast.py", "login", 0x02, b"p\x02\x01" + SECRET,
         "major=0x02 verified"),
    ]
    for fname, name, major, buf, note in legs:
        ns, stub, logpath = load(fname)
        bp = _prod_setup(ns, stub, name=name, major=major,
                         minor=0x01, buf=buf, cursor=3)
        check_eq(bp.stop(), False, name + " stop False")
        text = readlog(logpath)
        check_in("handler=%s seq=1 %s minor=0x01 this=0x100000 "
                 "player=0x300000 buflen=13 cursor=3 hits=1"
                 % (name, note), text, name + " header exact")
        check_in("buf@+0x38 ptr=0x200000 n=10 redacted=login "
                 "payload", text, name + " redacted line exact")
        check_eq(text.count("redacted=login"), 1,
                 name + " one redacted line")
        check_not_in("hex=", text, name + " no hex line")
        check_not_in("asc@+0x38", text, name + " no asc line")
        check_no_secret(text, name + " redaction")
        check_eq(ns["_SEQ"], [1], name + " seq exact")
        check_eq(ns["HITS"]["handler"], 1, name + " handler hits")


def test_dispatch_counters_seq_gaps_heartbeat():
    ns, stub, logpath = load("tap_cast.py")
    bp = ns["DispatchBP"]("dispatch-spec")
    legs = [
        (b"p\x02\x01" + SECRET, 13, "interesting"),
        (b"p\x09\x01hello", 8, "filtered"),
        (b"\x02\x01SECRET", 8, "gap"),
        (b"\x09\x01hello", 8, "filtered"),
        (b"p\x06\x12payload", 10, "interesting"),
        (b"p\x02\x01", 3, "interesting"),
    ]
    for i, (data, ln, _kind) in enumerate(legs):
        buf = 0x200000 + i * 0x10000
        stub.mem[buf] = data + b"\x00" * 64
        stub.regs = {"rsi": 7, "rdx": buf, "rcx": ln}
        check_eq(bp.stop(), False, "dispatch stop %d False" % i)
    check_eq(ns["HITS"],
             {"dispatch_seen": 6, "dispatch_interesting": 3,
              "dispatch_gap": 1, "dispatch_filtered": 2,
              "handler": 0},
             "dispatch counters exact")
    check_eq(ns["_SEQ"], [6], "dispatch seq consumed per stop")
    text = readlog(logpath)
    check_in("dispatch seq=1 a1(rsi)=7 len=13 major=0x02 "
             "minor=0x01 head=redacted-login", text,
             "login dispatch line exact")
    check_in("dispatch-unframed seq=3 a1(rsi)=7 len=8 "
             "head=redacted-login; not minted", text,
             "unframed login line exact")
    check_in("dispatch seq=5 a1(rsi)=7 len=10 major=0x06 "
             "minor=0x12 head=" + b"p\x06\x12payload".hex(),
             text, "interesting dispatch head hex exact")
    check_in("dispatch seq=6 a1(rsi)=7 len=3 major=0x02 "
             "minor=0x01 head=redacted-login", text,
             "truncated-head login line exact")
    check_eq(len(re.findall(r" dispatch seq=", text)), 3,
             "exactly three dispatch lines")
    check_eq(text.count("dispatch-unframed"), 1,
             "exactly one unframed line")
    check_no_secret(text, "dispatch redaction")

    gaps = [(0x200000, 0, "reason=empty"),
            (0x200000, 200001, "reason=oversize"),
            (0x10000, 10, "reason=bad-buf"),
            (0x200000, 2, "reason=short"),
            (0x400000, 10, "reason=unreadable")]
    for i, (buf, ln, reason) in enumerate(gaps):
        stub.regs = {"rsi": 9, "rdx": buf, "rcx": ln}
        check_eq(bp.stop(), False, "gap stop %d False" % i)
        check_in("dispatch-gap seq=%d %s a1(rsi)=9 len=%d"
                 % (7 + i, reason, ln), readlog(logpath),
                 "gap line %d exact" % i)
    check_eq(ns["HITS"]["dispatch_gap"], 6, "gap counter exact")
    check_eq(ns["HITS"]["dispatch_seen"], 11, "seen counter exact")
    check_eq(ns["_SEQ"], [11], "gap seq consumption exact")
    check_eq(readlog(logpath).count("dispatch-gap"), 5,
             "exactly five gap lines")

    ns, stub, logpath = load("tap_cast.py")
    bp = ns["DispatchBP"]("dispatch-spec")
    ns["HITS"].update({"dispatch_seen": 999,
                       "dispatch_interesting": 3,
                       "dispatch_gap": 2,
                       "dispatch_filtered": 4, "handler": 5})
    stub.mem[0x200000] = b"p\x09\x01hello" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x200000, "rcx": 8}
    check_eq(bp.stop(), False, "heartbeat stop False")
    text = readlog(logpath)
    check_in("dispatch-heartbeat seen=1000 interesting=3 gap=2 "
             "filtered=4 handler=5", text,
             "heartbeat line exact pre-increment counts")
    check_eq(ns["HITS"]["dispatch_filtered"], 5,
             "filtered increments after heartbeat")
    check_eq(ns["_SEQ"], [1], "heartbeat seq exact")


def _failing_execute(stub, fail_cmds):
    orig = stub.gdb.execute

    def execute(cmd):
        if cmd in fail_cmds:
            stub.executed.append(cmd)
            raise RuntimeError("refused " + cmd)
        orig(cmd)

    stub.gdb.execute = execute


def test_setup_continue_and_null_log():
    # Default arm shape for prod and pump.
    ns, stub, logpath = load("tap_prod.py", _console_stub())
    check_eq([b.spec for b in stub.bps], PROD_SPECS,
             "prod specs exact order")
    check_eq(ns["ARMED"], PROD_LABELS, "prod labels exact order")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "prod executed exact")
    check_verdict(readlog(logpath), "tap production", 6, 6, [],
                  "ARMED", 1, "prod default")
    ns, stub, logpath = load("pump_trace.py", _console_stub())
    check_eq([b.spec for b in stub.bps], PUMP_SPECS,
             "pump specs exact order")
    check_eq(ns["ARMED"], PUMP_LABELS, "pump labels exact order")
    check_eq(stub.executed, SETUP_CMDS,
             "pump normal load does not continue")
    check_verdict(readlog(logpath), "pump trace", 2, 2, [],
                  "ARMED", 1, "pump default")

    # Each setup command failing: attempted prefix only, then
    # continue; arming still completes with an exact verdict.
    for i, cmd in enumerate(SETUP_CMDS):
        stub = _console_stub()
        _failing_execute(stub, {cmd})
        ns, stub, logpath = load("tap_prod.py", stub)
        check_eq(stub.executed,
                 SETUP_CMDS[:i + 1] + ["continue"],
                 "setup fail %d executed exact" % i)
        text = readlog(logpath)
        check_eq(text.count("setup FAILED"), 1,
                 "setup fail %d log line once" % i)
        check_in("setup FAILED: RuntimeError('refused %s')" % cmd,
                 text, "setup fail %d reason exact" % i)
        check_eq("".join(stub.console).count("setup FAILED"), 1,
                 "setup fail %d console once" % i)
        check_verdict(text, "tap production", 6, 6, [], "ARMED",
                      1, "setup fail %d" % i)
        check_eq(ns["ARMED"], PROD_LABELS,
                 "setup fail %d still arms all" % i)

    # Pump setup failure forces the continue pump normally skips.
    stub = _console_stub()
    _failing_execute(stub, {SETUP_CMDS[3]})
    ns, stub, logpath = load("pump_trace.py", stub)
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "pump setup fail executed exact")
    check_verdict(readlog(logpath), "pump trace", 2, 2, [],
                  "ARMED", 1, "pump setup fail")

    # Combined setup + continue failure.
    stub = _console_stub()
    _failing_execute(stub, {SETUP_CMDS[2], "continue"})
    ns, stub, logpath = load("tap_prod.py", stub)
    check_eq(stub.executed, SETUP_CMDS[:3] + ["continue"],
             "combined failure executed exact")
    text = readlog(logpath)
    check_eq(text.count("setup FAILED"), 1,
             "combined setup line once")
    check_not_in("continue FAILED", text,
                 "continue failure not in log")
    check_eq("".join(stub.console).count("continue FAILED"), 1,
             "combined continue line console once")
    check_in("tap production continue FAILED: "
             "RuntimeError('refused continue')",
             "".join(stub.console), "combined continue exact")

    # Continue failure alone: console only, verdict still ARMED.
    stub = _console_stub()
    _failing_execute(stub, {"continue"})
    ns, stub, logpath = load("tap_cast.py", stub)
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "continue fail executed exact")
    text = readlog(logpath)
    check_not_in("continue FAILED", text,
                 "continue fail absent from log")
    check_eq("".join(stub.console).count("continue FAILED"), 1,
             "continue fail console once")
    check_verdict(text, "tap cast-probe", 5, 5, [], "ARMED", 1,
                  "continue fail")
    check_eq(ns["BPS"], stub.bps, "continue fail bps retained")

    # Null log: verdict and failures reach the console exactly,
    # naming the unwritable path; continue still attempted last.
    tmp = mktmp()
    blocker = os.path.join(tmp, "afile")
    with open(blocker, "w") as f:
        f.write("x")
    badlog = os.path.join(blocker, "capture.log")
    stub = _console_stub(fail_substr="LevelUp")
    ns, stub, _ = load("tap_prod.py", stub,
                       env={"NWN_TAP_LOG": badlog})
    joined = "".join(stub.console)
    check_in("tap log open FAILED %s:" % badlog, joined,
             "null log open failure names path")
    check_eq(joined.count("tap log open FAILED"), 1,
             "null log open failure once")
    check_eq(joined.count("FAILED levelup-handler"), 1,
             "null log failed arm once")
    check_eq(check_verdict(joined, "tap production", 5, 6,
                           ["levelup-handler"], "NOT-ARMED", 1,
                           "null log"),
             badlog, "null log verdict names unwritable path")
    check_eq(ns["ARMED"],
             [x for x in PROD_LABELS if x != "levelup-handler"],
             "null log armed labels exact")
    check_eq(stub.executed, SETUP_CMDS + ["continue"],
             "null log executed exact")
    check_eq(os.path.exists(badlog), False,
             "null log file never created")


def test_shared_log_counter_cap_and_broken():
    tmp = mktmp()
    shared = os.path.join(tmp, "capture_cast.log")
    with open(shared, "w") as f:
        f.write("seed\n")
    stub = _console_stub()
    ns1, stub, _ = load("tap_cast.py", stub,
                        env={"NWN_TAP_LOG": shared})
    ns2, stub, _ = load("pump_trace.py", stub,
                        env={"NWN_TAP_LOG": shared})
    check(ns1["_log_state"] is ns2["_log_state"],
          "shared log state identity")
    check_eq(ns1["LOGPATH"], shared, "cast shared path exact")
    check_eq(ns2["LOGPATH"], shared, "pump shared path exact")
    ns1["log"].flush()
    ns2["log"].flush()
    with open(shared) as f:
        content = f.read()
    check(content.startswith("seed\n"), "seeded content retained")
    check_in("tap cast-probe armed 5/5", content,
             "cast verdict in shared file")
    check_in("pump trace armed 2/2", content,
             "pump verdict in shared file")
    check_eq(ns2["_log_state"][0], len(content),
             "shared counter equals file size incl seed")
    before = ns2["_log_state"][0]
    ns1["safe_log"]("x" * 100 + "\n")
    check_eq(ns2["_log_state"][0], before + 101,
             "shared counter delta exact")
    ns1["log"].flush()
    with open(shared) as f:
        check(f.read().endswith("x" * 100 + "\n"),
              "shared write landed in file")

    # Joint cap: tripping via cast drops pump lines too.
    cap_at = ns1["_log_state"][0]
    ns1["LOG_MAX"] = cap_at + 10
    ns1["safe_log"]("y" * 100 + "\n")
    check_eq(ns1["_log_state"][1], True, "cap flag tripped")
    check_eq(ns1["_log_state"][0], cap_at,
             "cap line not counted")
    ns1["log"].flush()
    with open(shared) as f:
        content = f.read()
    check_eq(content.count("log-cap reached"), 1,
             "cap line exactly once")
    check_in("log-cap reached cap=%d bytes=%d"
             % (cap_at + 10, cap_at), content, "cap line exact")
    ns2["safe_log"]("pump-after-cap\n")
    ns1["safe_log"]("cast-after-cap\n")
    ns1["log"].flush()
    ns2["log"].flush()
    with open(shared) as f:
        content = f.read()
    check_not_in("pump-after-cap", content,
                 "pump line dropped under shared cap")
    check_not_in("cast-after-cap", content,
                 "cast line dropped after cap trip")
    check_eq(content.count("log-cap reached"), 1,
             "cap line still exactly once after post-cap writes")

    # Reverse load order shares too; broken state is joint.
    tmp2 = mktmp()
    shared2 = os.path.join(tmp2, "capture.log")
    stub = _console_stub()
    ns2, stub, _ = load("pump_trace.py", stub,
                        env={"NWN_TAP_LOG": shared2})
    ns1, stub, _ = load("tap_cast.py", stub,
                        env={"NWN_TAP_LOG": shared2})
    check(ns1["_log_state"] is ns2["_log_state"],
          "reverse-order shared identity")

    class BadLog:
        def write(self, s):
            raise OSError("disk gone")

        def close(self):
            pass

    ns1["log"] = BadLog()
    ns1["safe_log"]("boom\n")
    check_eq(ns1["_log_state"][2], True, "broken flag tripped")
    check_eq("".join(stub.console).count("tap log write FAILED"),
             1, "broken log console once")
    with open(shared2) as f:
        size_before = len(f.read())
    ns2["safe_log"]("pump-after-broken\n")
    ns2["log"].flush()
    with open(shared2) as f:
        content = f.read()
    check_eq(len(content), size_before,
             "pump line dropped under shared broken state")
    check_not_in("pump-after-broken", content,
                 "broken drop content exact")


def test_failed_resource_retention_and_clean_swap():
    legs = [
        ("tap_cast.py", "InputMessage", CAST_SPECS, CAST_LABELS,
         "input-handler", "tap cast-probe"),
        ("tap_cast.py", "Message(unsigned", CAST_SPECS,
         CAST_LABELS, "dispatch", "tap cast-probe"),
        ("tap_cast.py", "Internal::LoadCharacterStart",
         CAST_SPECS, CAST_LABELS, "loadchar-b", "tap cast-probe"),
        ("tap_prod.py", "LevelUp", PROD_SPECS, PROD_LABELS,
         "levelup-handler", "tap production"),
        ("pump_trace.py", "UpdateActionQueue", PUMP_SPECS,
         PUMP_LABELS, "pump-UpdateActionQueue", "pump trace"),
    ]
    for fname, fail, specs, labels, failed_label, name in legs:
        stub = _console_stub()
        ns1, stub, log1 = load(fname, stub)
        first = list(stub.bps)
        check_eq([b.spec for b in first], specs,
                 fname + " prior specs exact")
        ns1["_SEQ"][0] = 41
        stub.fail_substr = fail
        ns2, stub, log2 = load(fname, stub)
        new_bps = stub.bps[len(first):]
        check_eq(len(new_bps), len(specs) - 1,
                 fail + " new bp count non-vacuous exact")
        check_eq([b.deleted for b in new_bps],
                 [True] * len(new_bps),
                 fail + " new set all deleted")
        check_eq([b.deleted for b in first],
                 [False] * len(first),
                 fail + " prior set untouched")
        check_eq(ns2["BPS"], first, fail + " BPS restored prior")
        check_eq(ns2["FAILED"], [failed_label],
                 fail + " failed label exact")
        check_eq(ns2["_SEQ"][0], 41, fail + " seq carried exact")
        check_eq(ns2["_GEN"], 2, fail + " gen exact")
        text = readlog(log2)
        check_verdict(text, name, len(specs) - 1, len(specs),
                      [failed_label], "NOT-ARMED", 2,
                      fail + " resource")
        kept = ("re-source FAILED; prior gen=1 tap retained "
                "(%d bps)" % len(first))
        check_eq(text.count(kept), 1, fail + " retained line once")
        check_eq("".join(stub.console).count(kept), 1,
                 fail + " retained console once")
        registry = stub.gdb._tap_family_registry
        tag = ns2["_TAP_TAG"]
        check_eq(registry[tag]["gen"], 1,
                 fail + " registry prior gen retained")
        check_eq(registry[tag]["bps"], first,
                 fail + " registry prior bps retained")
        want_continue = 0 if fname == "pump_trace.py" else 2
        check_eq(stub.executed.count("continue"), want_continue,
                 fail + " continue count exact")
        check_eq(stub.executed[-1] if want_continue else
                 stub.executed[-1],
                 "continue" if want_continue else SETUP_CMDS[-1],
                 fail + " executed tail exact")

    # Retained tap still emits, at the carried seq + 1.
    stub = _console_stub()
    ns1, stub, log1 = load("tap_cast.py", stub)
    first = list(stub.bps)
    ns1["_SEQ"][0] = 41
    stub.fail_substr = "InputMessage"
    ns2, stub, log2 = load("tap_cast.py", stub)
    dispatch_bp = first[2]
    stub.mem[0x200000] = b"p\x06\x12payload" + b"\x00" * 64
    stub.regs = {"rsi": 7, "rdx": 0x200000, "rcx": 10}
    check_eq(dispatch_bp.stop(), False, "retained stop False")
    # The retained bp writes through the prior namespace log.
    check_in("dispatch seq=42 a1(rsi)=7 len=10 major=0x06",
             readlog(log1), "retained tap emits at seq 42")
    check_eq(ns2["_SEQ"], [42], "retained seq exact")

    # Clean re-source swaps: prior deleted, prior log closed.
    stub = _console_stub()
    ns1, stub, log1 = load("tap_cast.py", stub)
    first = list(stub.bps)
    prior_log = ns1["log"]
    ns1["_SEQ"][0] = 7
    ns2, stub, log2 = load("tap_cast.py", stub)
    check_eq([b.deleted for b in first], [True] * len(first),
             "clean swap prior all deleted")
    check_eq(prior_log.closed, True, "clean swap prior log closed")
    check_eq(ns2["BPS"], stub.bps[len(first):],
             "clean swap BPS is new set")
    check_eq(ns2["_SEQ"], [7], "clean swap seq carried")
    check_verdict(readlog(log2), "tap cast-probe", 5, 5, [],
                  "ARMED", 2, "clean swap")
    registry = stub.gdb._tap_family_registry
    check_eq(registry["tap_cast"]["gen"], 2,
             "clean swap registry gen exact")


def test_loadchar_dedupe_matrix():
    ns, stub, logpath = load("tap_prod.py")
    clock = FakeClock(1000.0)
    ns["time"] = clock
    a = ns["LoadCharBP"]("spec-a", "loadchar-a")
    b = ns["LoadCharBP"]("spec-b", "loadchar-b")
    c = ns["LoadCharBP"]("spec-c", "loadchar-c")

    def stop(bp, resref=b"hero\x00", typ=1, player=0x300000,
             rcx=0x600000):
        if rcx:
            stub.mem[rcx] = resref + b"\x00" * 32
        stub.regs = {"rsi": typ, "rdx": player, "rcx": rcx}
        return bp.stop()

    check_eq(stop(a), False, "loadchar a stop False")
    clock.now = 1001.0
    check_eq(stop(b, b"other\x00"), False, "loadchar b stop False")
    text = readlog(logpath)
    check_in("loadchar seq=1 type=0x01 player=0x300000 "
             "resref=hero via=loadchar-a", text,
             "loadchar first line exact")
    check_in("loadchar-alias-deduped type=0x01 "
             "player=0x300000 resref=other via=loadchar-b",
             text, "distinct resref deduped (key pinned as-is)")
    check_eq(ns["_LOADCHAR_SEEN"],
             {(1, 0x300000): (1001.0, "loadchar-b")},
             "dedupe seen updated on deduped hit")
    clock.now = 1002.5
    check_eq(stop(a, b"hero2\x00"), False, "extension stop False")
    check_eq(ns["_SEQ"], [1], "window extension mints no seq")
    clock.now = 1004.5
    check_eq(stop(b), False, "expiry stop False")
    check_in("loadchar seq=2 type=0x01 player=0x300000 "
             "resref=hero via=loadchar-b", readlog(logpath),
             "exactly 2.0s after last hit mints")
    clock.now = 1004.6
    check_eq(stop(b), False, "same alias stop False")
    check_in("loadchar seq=3", readlog(logpath),
             "same-alias repeat never deduped")
    clock.now = 1004.7
    check_eq(stop(c), False, "third alias stop False")
    check_eq(readlog(logpath).count("loadchar-alias-deduped"), 3,
             "deduped count exact")
    check_eq(stop(b, player=0x300001), False,
             "other player stop False")
    check_in("loadchar seq=4 type=0x01 player=0x300001",
             readlog(logpath), "other player mints")
    check_eq(stop(b, typ=2), False, "other type stop False")
    check_in("loadchar seq=5 type=0x02 player=0x300000",
             readlog(logpath), "other type mints")
    check_eq(stop(b, b"\x00", player=0x300002), False,
             "empty resref stop False")
    check_in("loadchar seq=6 type=0x01 player=0x300002 "
             "resref=unreadable", readlog(logpath),
             "empty resref unreadable")
    check_eq(stop(b, b"\xff\xfe\x00", player=0x300003), False,
             "non-ascii resref stop False")
    check_in("loadchar seq=7 type=0x01 player=0x300003 "
             "resref=.. via=loadchar-b", readlog(logpath),
             "non-ascii resref renders dots (pinned as-is)")
    check_eq(stop(b, b"A" * 16, player=0x300004), False,
             "unterminated resref stop False")
    check_in("resref=" + "A" * 16 + " via=loadchar-b",
             readlog(logpath), "resref capped at 16 bytes")
    check_eq(stop(b, player=0x300005, rcx=0), False,
             "bad rcx stop False")
    check_in("loadchar seq=9 type=0x01 player=0x300005 "
             "resref=unreadable", readlog(logpath),
             "bad rcx resref unreadable")
    check_eq(ns["_SEQ"], [9], "loadchar seq total exact")
    check_eq(len(re.findall(r"loadchar seq=", readlog(logpath))),
             9, "loadchar line count exact")

    ns, stub, logpath = load("tap_prod.py")
    ns["time"] = FakeClock(2000.0)
    a = ns["LoadCharBP"]("spec-a", "loadchar-a")
    b = ns["LoadCharBP"]("spec-b", "loadchar-b")
    stub.mem[0x600000] = b"hero\x00" + b"\x00" * 27
    stub.regs = {"rsi": 1, "rdx": 0x300000, "rcx": 0x600000}
    check_eq(b.stop(), False, "reversed b stop False")
    check_eq(a.stop(), False, "reversed a stop False")
    text = readlog(logpath)
    check_in("loadchar seq=1 type=0x01 player=0x300000 "
             "resref=hero via=loadchar-b", text,
             "reversed order first alias wins")
    check_in("loadchar-alias-deduped type=0x01 "
             "player=0x300000 resref=hero via=loadchar-a",
             text, "reversed order second deduped")


def test_pump_rate_matrix_and_suppression():
    for value, rate, line in (
            ("0", 1, "NWN_PUMP_RATE=0 invalid (must be >= 1); "
                     "clamped to 1"),
            ("-3", 1, "NWN_PUMP_RATE=-3 invalid (must be >= 1); "
                      "clamped to 1"),
            ("abc", 20, None),
            ("1.5", 20, None),
            ("1000000", 1000000, None)):
        stub = _console_stub()
        ns, stub, logpath = load(
            "pump_trace.py", stub, env={"NWN_PUMP_RATE": value})
        check_eq(ns["PUMP_RATE"], rate,
                 "pump rate %s exact" % value)
        text = readlog(logpath)
        if line is None:
            check_not_in("NWN_PUMP_RATE", text,
                         "pump rate %s silent in log" % value)
            check_not_in("NWN_PUMP_RATE", "".join(stub.console),
                         "pump rate %s silent on console" % value)
        else:
            check_eq(text.count(line), 1,
                     "pump rate %s log line once" % value)
            check_eq("".join(stub.console).count(line), 1,
                     "pump rate %s console line once" % value)

    stub = _console_stub()
    ns, stub, logpath = load("pump_trace.py", stub,
                             env={"NWN_PUMP_RATE": "0"})
    ns["time"] = FakeClock(3000.0)
    bp = ns["PUMP_BPS"][0]
    stub.regs = {"rdi": 0x500000}
    for i in range(5):
        check_eq(bp.stop(), False, "pump stop %d False" % i)
    check_eq((bp.hits, bp.suppressed), (5, 4),
             "pump exact hits/suppressed at rate 1")
    check_eq(ns["_SEQ"], [1], "pump seq only on admitted")
    check_eq(ns["pump_off"](), None, "pump_off returns None")
    text = readlog(logpath)
    check_eq(text.count("PUMP RunActions seq="), 1,
             "one admitted pump line")
    check_in("PUMP RunActions suppressed=4 hits=5", text,
             "suppressed flush line exact")
    check(text.index("suppressed=4")
          < text.index("pump deleted RunActions")
          < text.index("pump deleted UpdateActionQueue")
          < text.index("pump trace OFF"),
          "flush/delete/OFF order exact")
    check_eq(ns["PUMP_BPS"], [], "pump bps emptied on off")
    check_eq([b.deleted for b in stub.bps], [True, True],
             "pump bps deleted exact")
    check_eq("".join(stub.console).count("pump trace OFF"), 1,
             "OFF console once")
    check_not_in("suppressed=", "".join(stub.console),
                 "suppressed flush log-only")
    check_eq(ns["pump_off"](), None, "second pump_off None")
    text = readlog(logpath)
    check_eq(text.count("pump trace already-off"), 1,
             "already-off log once")
    check_eq(text.count("pump trace OFF"), 1,
             "OFF not re-logged")
    check_eq("".join(stub.console).count("already-off"), 1,
             "already-off console once")

    # Re-arm after off via a fresh bp on the same list.
    bp2 = ns["PumpBP"]("spec-rearm", "RunActions")
    ns["PUMP_BPS"].append(bp2)
    check_eq(bp2.stop(), False, "re-armed pump stop False")
    check_eq((bp2.hits, bp2.suppressed), (1, 0),
             "re-armed pump counts exact")
    check_in("PUMP RunActions seq=2 this=0x500000 hits=1",
             readlog(logpath), "re-armed pump line exact")
    ns["pump_off"]()
    check_eq(readlog(logpath).count("pump trace OFF"), 2,
             "second OFF after re-arm")

    # Delete failure retains the bp for a successful retry.
    stub = _console_stub()
    ns, stub, logpath = load("pump_trace.py", stub)
    bp = ns["PUMP_BPS"][0]
    bp.delete_fails = True
    ns["pump_off"]()
    text = readlog(logpath)
    check_in("pump trace NOT-OFF remaining=['RunActions']", text,
             "NOT-OFF line exact")
    check_eq(ns["PUMP_BPS"], [bp], "failed bp retained for retry")
    check_eq(stub.bps[1].deleted, True, "other bp deleted")
    check_eq("".join(stub.console).count("NOT-OFF"), 1,
             "NOT-OFF console once")
    bp.delete_fails = False
    ns["pump_off"]()
    check_eq(ns["PUMP_BPS"], [], "retry empties pump bps")
    check_eq(readlog(logpath).count("pump trace OFF"), 1,
             "retry OFF once")

    # Sliding window: stamp expires exactly at t+1.0.
    stub = _console_stub()
    ns, stub, logpath = load("pump_trace.py", stub,
                             env={"NWN_PUMP_RATE": "2"})
    clock = FakeClock(4000.0)
    ns["time"] = clock
    bp = ns["PUMP_BPS"][0]
    stub.regs = {"rdi": 0x500000}
    check_eq(bp.stop(), False, "window stop1 False")
    clock.now = 4000.5
    check_eq(bp.stop(), False, "window stop2 False")
    clock.now = 4000.9
    check_eq(bp.stop(), False, "window stop3 False")
    check_eq((bp.hits, bp.suppressed), (3, 1),
             "window suppressed exact")
    clock.now = 4001.0
    check_eq(bp.stop(), False, "window stop4 False")
    check_eq((bp.hits, bp.suppressed), (4, 0),
             "window slide admits and flushes")
    check_eq(bp._stamps, [4000.5, 4001.0],
             "window stamps exact after slide")
    text = readlog(logpath)
    check(text.index("PUMP RunActions suppressed=1 hits=4")
          < text.index("PUMP RunActions seq=3"),
          "flush precedes admitted line")
    check_in("PUMP RunActions seq=3 this=0x500000 hits=4",
             text, "window admitted line exact")


def test_minor_asc_ts_and_arm():
    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, buf=b"p\x06\x99HELLO", cursor=3)
    check_eq(bp.stop(), False, "minor stop False")
    text = readlog(logpath)
    check_in("handler=input seq=1 minor-mismatch major=0x06 "
             "minor-reg=0x12 minor-buf=0x99 minor=0x12 "
             "this=0x100000 player=0x300000 buflen=8 cursor=3 "
             "hits=1", text, "minor header exact")
    check_not_in("major=0x06 verified", text,
                 "minor mismatch not verified")
    check_in("buf@+0x38 ptr=0x200000 n=5 of remaining=5 hex="
             + b"HELLO".hex(), text,
             "minor mismatch still dumps (pinned as-is)")
    check_in("asc@+0x38 HELLO\n", text, "minor asc exact")

    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, buf=b"p\x06\x12" + b"A" * 2000,
                     cursor=3)
    check_eq(bp.stop(), False, "asc stop False")
    text = readlog(logpath)
    check_in("n=2000 of remaining=2000 hex=" + (b"A" * 2000).hex(),
             text, "asc hex line exact")
    asc_lines = [x for x in text.splitlines()
                 if x.startswith("  asc@+0x38 ")]
    check_eq(len(asc_lines), 1, "one asc line")
    check_eq(asc_lines[0],
             "  asc@+0x38 " + "A" * 512
             + " asc-truncated shown=512 of 2000",
             "asc shown length/content exact")

    ns, stub, logpath = load("tap_cast.py")
    bp = _prod_setup(ns, stub, buf=b"p\x06\x12" + b"B" * 20000,
                     cursor=3)
    check_eq(bp.stop(), False, "oversize stop False")
    text = readlog(logpath)
    check_in("buflen=20003 cursor=3", text,
             "oversize header exact")
    check_in("n=16384 of remaining=20000 truncated hex=",
             text, "oversize n capped at MAXDUMP")
    check_in("asc-truncated shown=512 of 16384", text,
             "oversize asc marker exact")
    hex_line = [x for x in text.splitlines() if " hex=" in x][0]
    check_eq(len(hex_line.split(" hex=")[1]), 16384 * 2,
             "oversize hex length exact")

    for moment, want in (
            (1700000000.9999, "2023-11-14T22:13:21.000Z"),
            (1700000000.9994, "2023-11-14T22:13:20.999Z"),
            (1700000000.5, "2023-11-14T22:13:20.500Z"),
            (1700000000.0, "2023-11-14T22:13:20.000Z"),
            (-0.0004, "1970-01-01T00:00:00.000Z"),
            (-1.5, "1969-12-31T23:59:58.500Z")):
        ns["time"] = FakeClock(moment)
        check_eq(ns["ts"](), want, "ts %r exact" % moment)

    stub = _console_stub()
    ns, stub, logpath = load("tap_cast.py", stub)
    base_bps = list(ns["BPS"])
    base_armed = list(ns["ARMED"])

    class BadLoc:
        def __init__(self, pending=False, delete_raises=False):
            self.pending = pending
            self.delete_raises = delete_raises
            self.delete_calls = 0

        @property
        def location(self):
            raise RuntimeError("no location")

        def delete(self):
            self.delete_calls += 1
            if self.delete_raises:
                raise RuntimeError("delete refused")

    bad = BadLoc()
    check_eq(ns["arm"](lambda: bad, "badloc"), None,
             "arm location failure returns None")
    check_eq(bad.delete_calls, 1, "arm location delete once")
    pend = BadLoc(pending=True, delete_raises=True)
    check_eq(ns["arm"](lambda: pend, "pendloc"), None,
             "arm pending returns None")
    check_eq(pend.delete_calls, 1,
             "arm pending delete attempted once, raise swallowed")

    def factory_raises():
        raise RuntimeError("no symbol")

    check_eq(ns["arm"](factory_raises, "nosym"), None,
             "arm factory failure returns None")
    check_eq(ns["FAILED"], ["badloc", "pendloc", "nosym"],
             "arm FAILED exact list/order")
    check_eq(ns["BPS"], base_bps, "arm failures register no bp")
    check_eq(ns["ARMED"], base_armed, "arm failures arm nothing")
    text = readlog(logpath)
    for label, reason in (
            ("badloc", "RuntimeError('no location')"),
            ("pendloc",
             "RuntimeError('breakpoint pending/unresolved')"),
            ("nosym", "RuntimeError('no symbol')")):
        check_eq(text.count("FAILED %s: %s" % (label, reason)), 1,
                 "arm %s log line exact once" % label)
        check_eq("".join(stub.console).count(
            "FAILED %s: %s" % (label, reason)), 1,
            "arm %s console line exact once" % label)
    check_not_in("armed badloc", text, "no armed badloc line")
    check_not_in("armed pendloc", text, "no armed pendloc line")

    class GoodLoc:
        pending = False
        location = "loc:good"
        delete_calls = 0

        def delete(self):
            self.delete_calls += 1

    good = GoodLoc()
    check(ns["arm"](lambda: good, "goodloc") is good,
          "arm success returns bp")
    check_eq(ns["ARMED"], base_armed + ["goodloc"],
             "arm success ARMED exact")
    check_eq(ns["BPS"], base_bps + [good],
             "arm success BPS exact")
    check_in("### armed goodloc at loc:good\n", readlog(logpath),
             "arm success line exact")
    check_eq(good.delete_calls, 0, "arm success never deletes")


def main():
    tests = [test_harness_and_stub_self_check,
             test_redaction_all_three_triggers,
             test_dispatch_counters_seq_gaps_heartbeat,
             test_setup_continue_and_null_log,
             test_shared_log_counter_cap_and_broken,
             test_failed_resource_retention_and_clean_swap,
             test_loadchar_dedupe_matrix,
             test_pump_rate_matrix_and_suppression,
             test_minor_asc_ts_and_arm]
    # One counted floor check plus the nine test functions.
    check_eq(len(tests) + 1, EXPECTED_TESTS, "test count floor")
    for fn in tests:
        try:
            fn()
        finally:
            cleanup()
    if EXPECTED_CHECKS:
        check_eq(CHECKS[0], EXPECTED_CHECKS,
                 "exact check count")
    print("tap family 416 residual OK (%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
