#!/usr/bin/env python3
"""Regression tests for #381 (rig/use_exec_trace.py + rig/use_qdump.py)
with a fake gdb stub, audit-hardened (#702).

Every verdict goes through counted check()/check_eq() helpers
raising AssertionError, so the verdict survives python3 -O (the
old file had 58 bare asserts and a discovery runner whose
denominator shrank silently). An AST self-check pins zero bare
asserts, a negative control proves check() can fail, and the
final line pins the exact test/check totals, identical plain/-O.

Audit classes closed: (1) counted checks, pinned totals;
(2) load() restores sys.modules/env, temp dirs and log handles
cleaned, scriptable objfiles/frame/inferior failures, log-cap
legs, overlap/short/cross-region read shapes; (3) exact spec
rosters, armed order, verdict lines, session value, fail vs
pending (pending bp created-then-deleted, fail bp never
created), multiple failures, qdump partial matrix, build-id
mismatch exact armed/failed sets; (4) stop() leg for every
breakpoint class in both rigs, full creature/oid identity
matrix; (5) exact unreadable counter deltas, dtor lifecycle,
Q line contents and dedup tuple; (6) target-file and dump
validation matrices for both rigs, refusal no-emit/state pins,
typed-param matrix, cycle/count-mismatch separation,
truncation node identity at the cut; (7) re-source/off/
unwritable for both rigs, log failure on arm/stop/dump/off,
retained-identity and state pins, double-off, off-then-rearm;
(8) fixture self-check decode, dead count parameter dropped,
param-count bound, overlap refusal in the stub.

Residuals pinned as-is, not endorsed: pending and failed
breakpoints produce the same verdict text (only the stub-side
created/deleted state distinguishes them); qdump verdict has
no build_id field; dtor does not clear the recorded-node set
(double dtor re-attributes); a junk non-token word in the
target file is silently ignored; unreadable creature memory
in dump yields partial-error/PARTIAL, not a refusal.

Run: python3 tests/test_use_rigs_381.py
"""
import ast
import math
import os
import re
import shutil
import struct
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(HERE, "..", "rig")

CHECKS = [0]
EXPECTED_CHECKS = 471
EXPECTED_TESTS = 11


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


def check_eq(got, want, msg):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError("%s: got %r want %r" % (msg, got, want))


def check_in(needle, text, msg):
    CHECKS[0] += 1
    if needle not in text:
        raise AssertionError("%s: %r not in %r" % (msg, needle, text))


def check_not_in(needle, text, msg):
    CHECKS[0] += 1
    if needle in text:
        raise AssertionError("%s: %r unexpectedly in %r"
                             % (msg, needle, text))


_TS = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z")


def norm(text):
    """Log lines with session stamp and timestamp normalized away,
    so exact line content/order can be pinned."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"^\[session=[^\]]+\] ", "", line)
        line = _TS.sub("TS", line)
        out.append(line)
    return out


def sessions(text):
    return sorted(set(re.findall(r"\[session=([^\]]+)\]", text)))


class FakeFrame:
    def __init__(self, stub):
        self.stub = stub

    def read_register(self, name):
        if self.stub.frame_fails:
            raise RuntimeError("no frame")
        if name not in self.stub.regs:
            raise RuntimeError("no register " + name)
        return self.stub.regs[name]


class FakeInferior:
    def __init__(self, stub):
        self.stub = stub

    def read_memory(self, addr, n):
        if self.stub.inferior_fails:
            raise RuntimeError("no inferior")
        if addr < 0 or n < 0:
            raise RuntimeError("negative read")
        matches = [(base, data) for base, data in self.stub.mem.items()
                   if base <= addr < base + len(data)]
        if len(matches) > 1:
            raise RuntimeError("overlapping regions at 0x%x" % addr)
        if not matches:
            raise RuntimeError("unmapped 0x%x" % addr)
        base, data = matches[0]
        chunk = data[addr - base:addr - base + n]
        if len(chunk) < n:
            raise RuntimeError("short region")
        return chunk


class Stub:
    def __init__(self, fail_substr=None, pending_substr=None,
                 build_id="bid-1", objfiles=None):
        self.regs = {}
        self.mem = {}
        self.bps = []
        self.writes = []
        self.frame_fails = False
        self.inferior_fails = False
        self.fail_substrs = ([fail_substr] if isinstance(fail_substr, str)
                             else list(fail_substr or []))
        self.pending_substrs = (
            [pending_substr] if isinstance(pending_substr, str)
            else list(pending_substr or []))
        stub = self

        class Breakpoint:
            def __init__(self, spec):
                for sub in stub.fail_substrs:
                    if sub in spec:
                        raise RuntimeError("no symbol " + spec)
                self.spec = spec
                self.location = "loc:" + spec
                self.pending = any(sub in spec
                                   for sub in stub.pending_substrs)
                self.deleted = False
                self.delete_fails = False
                self.delete_calls = 0
                stub.bps.append(self)

            def delete(self):
                self.delete_calls += 1
                if self.delete_fails:
                    raise RuntimeError("delete refused")
                self.deleted = True

        gdb = types.ModuleType("gdb")
        gdb.Breakpoint = Breakpoint

        def selected_frame():
            if stub.frame_fails:
                raise RuntimeError("no frame")
            return FakeFrame(stub)

        def selected_inferior():
            if stub.inferior_fails:
                raise RuntimeError("no inferior")
            return FakeInferior(stub)

        gdb.selected_frame = selected_frame
        gdb.selected_inferior = selected_inferior
        gdb.write = lambda s: stub.writes.append(s)
        if objfiles is None:
            obj = types.SimpleNamespace(filename="nwserver",
                                        build_id=build_id)
            gdb.objfiles = lambda: [obj]
        elif objfiles == "raise":
            def boom():
                raise RuntimeError("no objfiles")
            gdb.objfiles = boom
        else:
            gdb.objfiles = lambda: list(objfiles)
        self.gdb = gdb

    def add_mem(self, base, data):
        for b, d in self.mem.items():
            if base < b + len(d) and b < base + len(data):
                raise ValueError("overlap 0x%x vs 0x%x" % (base, b))
        self.mem[base] = bytes(data)

    def replace_mem(self, base, data):
        self.mem[base] = bytes(data)


_LOADS = []


def load(fname, stub=None, env=None, target_text=None):
    stub = stub or Stub()
    tmp = tempfile.mkdtemp(prefix="use381-")
    logpath = os.path.join(tmp, "nested", "capture.log")
    targetpath = os.path.join(tmp, "dump_target.txt")
    if target_text is not None:
        with open(targetpath, "w") as f:
            f.write(target_text)
    old_env = dict(os.environ)
    had_gdb = "gdb" in sys.modules
    old_gdb = sys.modules.get("gdb")
    os.environ["NWN_USE_LOG"] = logpath
    os.environ["NWN_USE_TARGET"] = targetpath
    for k in ("NWN_USE_LOG_MAX", "NWN_USE_BUILD_ID"):
        os.environ.pop(k, None)
    if env:
        os.environ.update(env)
    sys.modules["gdb"] = stub.gdb
    ns = {"__name__": "use_rig_under_test"}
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
    _LOADS.append((tmp, ns))
    return ns, stub, logpath, targetpath


def cleanup_loads():
    while _LOADS:
        tmp, ns = _LOADS.pop()
        try:
            ns["log"].close()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def readlog(logpath):
    with open(logpath) as f:
        return f.read()


def creature_mem(stub, base=0x100000, objtype=5, lst=0x200000,
                 cur=40, curnode=0x300000, ai=3, grpa=11, grpb=12,
                 fec=1):
    region = bytearray(0x300)
    region[0x0C] = objtype
    struct.pack_into("<H", region, 0x90, cur)
    struct.pack_into("<I", region, 0x7C, ai)
    struct.pack_into("<I", region, 0xC4, grpa)
    struct.pack_into("<I", region, 0xC8, grpb)
    struct.pack_into("<I", region, 0xEC, fec)
    struct.pack_into("<Q", region, 0x100, lst)
    struct.pack_into("<Q", region, 0x238, curnode)
    stub.replace_mem(base, region)
    return base


def queue_mem(stub, lst=0x200000, count=1, nodes=None):
    # list head at lst: next ptr +0x00, count +0x10; each listnode:
    # next +0x00, data +0x10. nodes = [(listnode, data, action, group,
    # [(ptype, pval), ...]), ...]
    nodes = nodes or []
    head = bytearray(0x20)
    struct.pack_into("<Q", head, 0, nodes[0][0] if nodes else 0)
    struct.pack_into("<I", head, 0x10, count)
    stub.replace_mem(lst, head)
    for i, (ln, data, act, grp, params) in enumerate(nodes):
        if len(params) > 12:
            raise ValueError("param bound: %d > 12" % len(params))
        node = bytearray(0x20)
        struct.pack_into("<Q", node, 0,
                         nodes[i + 1][0] if i + 1 < len(nodes) else 0)
        struct.pack_into("<Q", node, 0x10, data)
        stub.replace_mem(ln, node)
        body = bytearray(0xA0)
        struct.pack_into("<I", body, 0, act)
        for j, (ptype, pval) in enumerate(params):
            struct.pack_into("<I", body, 0x04 + 4 * j, ptype)
            struct.pack_into("<Q", body, 0x38 + 8 * j, pval)
        struct.pack_into("<H", body, 0x98, grp)
        struct.pack_into("<H", body, 0x9A, len(params))
        stub.replace_mem(data, body)


EXEC_NAMES = ["ADD", "AQADD", "EXEC", "RANGE", "NORANGE", "DELAYSET",
              "FRONT", "MOVEADD", "MOVEEXEC", "CHECK", "CHECKR",
              "DTOR", "Q", "FORCEMOVE", "MOVEBRANCH"]
EXEC_FRAGMENTS = {
    "ADD": "18AddUseObjectActionEj", "AQADD": "9AddActionEjtj",
    "EXEC": "17AIActionUseObjectE", "RANGE": "+ 0x5c7",
    "NORANGE": "+ 0xae7", "DELAYSET": "+ 0x60b",
    "FRONT": "16AddActionToFrontEjtj",
    "MOVEADD": "27AddMoveToPointActionToFrontE",
    "MOVEEXEC": "19AIActionMoveToPointE",
    "CHECK": "24AIActionCheckMoveToPointE",
    "CHECKR": "30AIActionCheckMoveToPointRadiusE",
    "DTOR": "20CNWSObjectActionNodeD1Ev",
    "Q": "17UpdateActionQueueEv",
    "FORCEMOVE": "16ForceMoveToPointE",
    "MOVEBRANCH": "+ 0x232",
}


def test_arm_rosters_verdicts_and_partials():
    ns, stub, logpath, _ = load("use_exec_trace.py")
    text = readlog(logpath)
    lines = norm(text)
    check_eq([s[2] for s in ns["SPECS"]], EXEC_NAMES, "exec roster names")
    check_eq(ns["ARMED"], EXEC_NAMES, "exec ARMED roster")
    check_eq(ns["FAILED"], [], "exec FAILED empty")
    check_eq([b.spec for b in stub.bps],
             [s[1] for s in ns["SPECS"]], "exec bp specs in order")
    check_eq(len(set(b.spec for b in stub.bps)), 15, "exec specs unique")
    for (cls, spec, name, is_off), bp in zip(ns["SPECS"], stub.bps):
        check_in(EXEC_FRAGMENTS[name], spec, "spec fragment " + name)
        check_eq(bp.location, "loc:" + spec, "location " + name)
        check_eq(is_off, name in ("RANGE", "NORANGE", "DELAYSET",
                                  "MOVEBRANCH"), "offset flag " + name)
    check_eq(lines[:15],
             ["### armed use_exec %s at loc:%s" % (s[2], s[1])
              for s in ns["SPECS"]], "armed lines exact order")
    check_eq(lines[15],
             "### use_exec trace armed 15/15 failed=[] verdict=ARMED "
             "build_id=bid-1 expected_build_id=None "
             "log_cap=67108864 TS", "exec verdict line exact")
    check_eq(len(lines), 16, "exec arm log line count")
    check_eq(sessions(text), [ns["SESSION"]], "session value pinned")
    check_eq(ns["BUILD_ID"], "bid-1", "BUILD_ID")
    check_eq([b.deleted for b in stub.bps], [False] * 15,
             "no bp deleted on clean arm")

    ns, stub, logpath, _ = load("use_qdump.py")
    lines = norm(readlog(logpath))
    check_eq([s[2] for s in ns["SPECS"]], ["USEADD", "AQADD40"],
             "qdump roster names")
    check_in("18AddUseObjectActionEj", ns["SPECS"][0][1],
             "qdump USEADD fragment")
    check_in("9AddActionEjtj", ns["SPECS"][1][1], "qdump AQADD40 frag")
    check_eq(ns["ARMED"], ["USEADD", "AQADD40"], "qdump ARMED")
    check_eq(lines, [
        "### armed use_qdump USEADD at loc:" + ns["SPECS"][0][1],
        "### armed use_qdump AQADD40 at loc:" + ns["SPECS"][1][1],
        "### use_qdump armed 2/2 failed=[] verdict=ARMED "
        "log_cap=67108864 TS -- call python dump_actionq() to dump",
    ], "qdump arm lines exact (no build_id field, residual)")

    # fail vs pending: same verdict text, stub state distinguishes.
    ns, stub, logpath, _ = load(
        "use_exec_trace.py", Stub(fail_substr="17UpdateActionQueue"))
    lines = norm(readlog(logpath))
    check_eq(ns["FAILED"], ["Q"], "fail FAILED")
    check_eq(len(ns["ARMED"]), 14, "fail ARMED count")
    check_eq(len(stub.bps), 14, "failed bp never created")
    check_in("armed 14/15 failed=['Q'] verdict=NOT-ARMED",
             lines[-1], "fail verdict")
    check_eq([l for l in lines if "FAILED use_exec Q" in l],
             ["### FAILED use_exec Q (%s): RuntimeError('no symbol %s')"
              % (ns["SPECS"][12][1], ns["SPECS"][12][1])],
             "fail line exact")
    ns, stub, logpath, _ = load(
        "use_exec_trace.py", Stub(pending_substr="17UpdateActionQueue"))
    lines = norm(readlog(logpath))
    check_eq(ns["FAILED"], ["Q"], "pending FAILED")
    check_eq(len(stub.bps), 15, "pending bp was created")
    pend = [b for b in stub.bps if b.pending]
    check_eq(len(pend), 1, "one pending bp")
    check_eq(pend[0].deleted, True, "pending bp deleted by rig")
    check_in("armed 14/15 failed=['Q'] verdict=NOT-ARMED",
             lines[-1], "pending verdict same text (residual)")
    check_eq(sum("FAILED use_exec Q" in l
                 and "breakpoint pending/unresolved" in l
                 for l in lines), 1,
             "pending reason named in FAILED line")

    # multiple failures, both kinds at once
    ns, stub, logpath, _ = load("use_exec_trace.py", Stub(
        fail_substr=["17UpdateActionQueue", "ForceMoveToPoint"],
        pending_substr="AddUseObjectAction"))
    check_eq(ns["FAILED"], ["ADD", "Q", "FORCEMOVE"],
             "multi FAILED roster order")
    check_eq(len(ns["ARMED"]), 12, "multi ARMED count")
    check_in("armed 12/15 failed=['ADD', 'Q', 'FORCEMOVE'] "
             "verdict=NOT-ARMED", norm(readlog(logpath))[-1],
             "multi verdict")

    # qdump partial matrix
    for kwargs, want_failed in (
            ({"fail_substr": "AddUseObjectAction"}, ["USEADD"]),
            ({"pending_substr": "9AddAction"}, ["AQADD40"]),
            ({"fail_substr": ["AddUseObjectAction", "9AddAction"]},
             ["USEADD", "AQADD40"])):
        ns, stub, logpath, _ = load("use_qdump.py", Stub(**kwargs))
        check_eq(ns["FAILED"], want_failed, "qdump partial FAILED")
        check_in("armed %d/2" % (2 - len(want_failed)),
                 norm(readlog(logpath))[-1], "qdump partial count")
        check_in("verdict=NOT-ARMED", norm(readlog(logpath))[-1],
                 "qdump partial verdict")

    # build-id mismatch refuses offset BPs only, exact sets
    ns, stub, logpath, _ = load(
        "use_exec_trace.py", env={"NWN_USE_BUILD_ID": "other-build"})
    check_eq(ns["FAILED"], ["RANGE", "NORANGE", "DELAYSET",
                            "MOVEBRANCH"], "mismatch FAILED exact")
    check_eq(ns["ARMED"], [n for n in EXEC_NAMES
                           if n not in ns["FAILED"]],
             "mismatch ARMED exact")
    check_eq(len(stub.bps), 11, "mismatch bp count 11/15")
    lines = norm(readlog(logpath))
    check_in("armed 11/15 failed=['RANGE', 'NORANGE', 'DELAYSET', "
             "'MOVEBRANCH'] verdict=NOT-ARMED build_id=bid-1 "
             "expected_build_id=other-build", lines[-1],
             "mismatch verdict exact")
    check_eq(sum("build-id-mismatch expected=other-build live=bid-1"
                 in l for l in lines), 4, "four mismatch reasons")
    # matching expected build id arms everything
    ns, stub, logpath, _ = load(
        "use_exec_trace.py", env={"NWN_USE_BUILD_ID": "bid-1"})
    check_eq(ns["FAILED"], [], "matching build id arms all")

    # objfiles shapes: zero, no bid, second objfile carries bid,
    # objfiles() raising -> build_id unknown, offsets still arm
    # when no expected id is set.
    for objfiles, want in (
            ([], "unknown"),
            ([types.SimpleNamespace(filename="nwserver")], "unknown"),
            ([types.SimpleNamespace(filename="a", build_id=None),
              types.SimpleNamespace(filename="b", build_id="bid-2")],
             "bid-2"),
            ("raise", "unknown")):
        ns, stub, logpath, _ = load("use_exec_trace.py",
                                    Stub(objfiles=objfiles))
        check_eq(ns["BUILD_ID"], want, "objfiles shape %r" % (objfiles,))
        check_eq(len(ns["ARMED"]), 15, "arms with objfiles %r"
                 % (objfiles,))
    # expected id vs unknown live id is a mismatch
    ns, stub, logpath, _ = load(
        "use_exec_trace.py", Stub(objfiles=[]),
        env={"NWN_USE_BUILD_ID": "bid-1"})
    check_eq(ns["FAILED"], ["RANGE", "NORANGE", "DELAYSET",
                            "MOVEBRANCH"], "unknown live id mismatch")


def test_load_hygiene_cap_and_stub_fidelity():
    sentinel = types.ModuleType("gdb")
    sys.modules["gdb"] = sentinel
    os.environ["NWN_USE_LOG_MAX"] = "424242"
    try:
        ns, stub, logpath, targetpath = load("use_qdump.py")
        check(sys.modules.get("gdb") is sentinel,
              "sys.modules gdb restored after load")
        check_eq(os.environ.get("NWN_USE_LOG_MAX"), "424242",
                 "env restored after load")
        check("NWN_USE_LOG" not in os.environ
              or os.environ["NWN_USE_LOG"] != logpath,
              "log env not leaked")
        tmp = os.path.dirname(targetpath)
        check(os.path.isdir(tmp), "temp dir exists before cleanup")
        cleanup_loads()
        check(not os.path.exists(tmp), "temp dir cleaned")
    finally:
        sys.modules.pop("gdb", None)
        os.environ.pop("NWN_USE_LOG_MAX", None)

    # log cap: tiny cap drops after one cap line; invalid cap value
    # falls back to the default; negative cap caps immediately.
    ns, stub, logpath, _ = load("use_qdump.py",
                                env={"NWN_USE_LOG_MAX": "10"})
    lines = norm(readlog(logpath))
    check_eq(ns["LOG_MAX"], 10, "cap parsed")
    check_eq(len(lines), 1, "cap: only cap line written")
    check_in("### log-cap reached cap=10 bytes=0", lines[0],
             "cap line exact-ish")
    check_eq(ns["_log_capped"], True, "capped flag")
    check_eq(len(ns["ARMED"]), 2, "arming continues under cap")
    ns, stub, logpath, _ = load("use_qdump.py",
                                env={"NWN_USE_LOG_MAX": "junk"})
    check_eq(ns["LOG_MAX"], 67108864, "invalid cap falls back")
    ns, stub, logpath, _ = load("use_qdump.py",
                                env={"NWN_USE_LOG_MAX": "-5"})
    check_eq(ns["_log_capped"], True, "negative cap caps at once")

    # frame / inferior failure shapes through _reg and rd
    ns, stub, logpath, _ = load("use_exec_trace.py")
    stub.frame_fails = True
    before = ns["STATE"]["unreadable"]
    check_eq(ns["_reg"]("rdi"), None, "frame failure _reg None")
    check_eq(ns["STATE"]["unreadable"], before + 1,
             "frame failure counted once")
    stub.frame_fails = False
    stub.inferior_fails = True
    try:
        ns["rd"](0x100000, "<I")
        check(False, "inferior failure rd must raise")
    except RuntimeError:
        check(True, "inferior failure rd raises")
    stub.inferior_fails = False

    # stub memory fidelity: overlap refusal, cross-region, short,
    # negative, unmapped
    stub2 = Stub()
    stub2.add_mem(0x1000, b"\x01" * 16)
    try:
        stub2.add_mem(0x1008, b"\x02" * 16)
        check(False, "overlap add_mem must raise")
    except ValueError:
        check(True, "overlap add_mem raises")
    inf = FakeInferior(stub2)
    check_eq(inf.read_memory(0x1000, 4), b"\x01" * 4, "plain read")
    for addr, n, why in ((0x100c, 8, "cross-region/short"),
                         (0x2000, 4, "unmapped"),
                         (-1, 4, "negative")):
        try:
            inf.read_memory(addr, n)
            check(False, why + " read must raise")
        except RuntimeError:
            check(True, why + " read raises")
    # overlapping regions injected directly are refused on read
    stub2.mem[0x1008] = b"\x02" * 16
    try:
        inf.read_memory(0x1008, 4)
        check(False, "overlapping read must raise")
    except RuntimeError:
        check(True, "overlapping read raises")

    # rd whitelist and address bounds
    ns, stub, logpath, _ = load("use_qdump.py")
    creature_mem(stub)
    check_eq(ns["rd"](0x100000 + 0x0C, "<B"), 5, "rd byte")
    for addr, fmt in ((0x100000, "<d"), (0, "<I"), (-8, "<I"),
                      (1 << 47, "<I"), ("0x100000", "<I")):
        try:
            ns["rd"](addr, fmt)
            check(False, "rd %r %r must raise" % (addr, fmt))
        except (ValueError, TypeError):
            check(True, "rd bounds raise %r %r" % (addr, fmt))


def test_identity_matrix_both_rigs():
    for fname, addtag, pinfn in (
            ("use_exec_trace.py", "USEEXEC_ADD", "use_exec_pin"),
            ("use_qdump.py", "USEADD", "use_pin")):
        ns, stub, logpath, _ = load(fname)
        add = ns["UseAddBP"]("spec-add")
        # unreadable esi / rdi: named, counted exactly, no pin
        stub.regs = {"rdi": 0x100000}
        check_eq(add.stop(), False, fname + " unreadable esi stop")
        check_eq(ns["STATE"]["target"], 0, fname + " no pin unreadable")
        check_eq(ns["STATE"]["unreadable"], 1, fname + " counter 1")
        stub.regs = {"esi": 0x1111}
        check_eq(add.stop(), False, fname + " unreadable rdi stop")
        check_eq(ns["STATE"]["unreadable"], 2, fname + " counter 2")
        lines = norm(readlog(logpath))
        check_eq(sum("unreadable-register" in l for l in lines), 2,
                 fname + " unreadable lines")
        # first add pins creature+oid
        stub.regs = {"rdi": 0x100000, "esi": 0x1111}
        check_eq(add.stop(), False, fname + " first add")
        check_eq((ns["STATE"]["target"], ns["STATE"]["target_oid"]),
                 (0x100000, 0x1111), fname + " pinned")
        # same creature+oid again: plain ADD, still pinned
        add.stop()
        # same creature, different oid: foreign, no re-pin
        stub.regs = {"rdi": 0x100000, "esi": 0x2222}
        add.stop()
        check_eq(ns["STATE"]["target_oid"], 0x1111,
                 fname + " same-creature new oid no re-pin")
        # different creature, same oid: foreign, no re-pin
        stub.regs = {"rdi": 0x110000, "esi": 0x1111}
        add.stop()
        check_eq(ns["STATE"]["target"], 0x100000,
                 fname + " foreign creature same oid no re-pin")
        # oid 0 foreign leg
        stub.regs = {"rdi": 0x110000, "esi": 0}
        add.stop()
        check_eq(ns["STATE"]["target"], 0x100000,
                 fname + " oid0 no re-pin")
        text = readlog(logpath)
        check_eq(text.count(addtag + " creature=0x100000"), 2,
                 fname + " plain ADD count")
        check_eq(text.count(addtag + "_FOREIGN"), 3,
                 fname + " FOREIGN count")
        check_in("pinned_creature=0x100000 pinned_oid=0x00001111",
                 text, fname + " foreign pin fields")
        # explicit re-pin resets q_last/nodes/groups; same-identity
        # re-pin also resets; oid=None pin shape
        ns["STATE"]["q_last"] = (1, 40, 0, 0)
        ns["STATE"]["nodes"] = {0x300000}
        ns["STATE"]["groups"] = {7}
        ns[pinfn](0x110000, 0x2222)
        check_eq((ns["STATE"]["target"], ns["STATE"]["target_oid"],
                  ns["STATE"]["q_last"], ns["STATE"]["nodes"],
                  ns["STATE"]["groups"]),
                 (0x110000, 0x2222, None, set(), set()),
                 fname + " re-pin full reset")
        ns["STATE"]["nodes"] = {0x300000}
        ns[pinfn](0x110000, 0x2222)
        check_eq(ns["STATE"]["nodes"], set(),
                 fname + " same-identity re-pin resets nodes")
        ns[pinfn](0x120000)
        check_eq(ns["STATE"]["target_oid"], None,
                 fname + " oid None pin")
        check_in("target_oid=none", readlog(logpath),
                 fname + " oid none logged")

    # EXEC before any pin: silent, nothing recorded
    ns, stub, logpath, _ = load("use_exec_trace.py")
    node = 0x300000
    body = bytearray(0x60)
    struct.pack_into("<I", body, 0x38, 0x1111)
    struct.pack_into("<I", body, 0x40, 5)
    struct.pack_into("<I", body, 0x48, 1)
    stub.add_mem(node, body)
    stub.regs = {"rdi": 0x100000, "rsi": node}
    check_eq(ns["UseExecBP"]("s").stop(), False, "exec pre-pin stop")
    check_not_in("USEEXEC_EXEC", readlog(logpath), "exec pre-pin silent")
    check_eq(ns["STATE"]["nodes"], set(), "exec pre-pin no record")
    # pinned: mismatch then match, exact lines, node recorded both
    ns["use_exec_pin"](0x100000, 0x1111)
    struct.pack_into("<I", body, 0x38, 0x9999)
    stub.replace_mem(node, body)
    ns["UseExecBP"]("s").stop()
    lines = norm(readlog(logpath))
    check_in("=== TS USEEXEC_EXEC_MISMATCH creature=0x100000 "
             "node=0x300000 p0=0x00009999 pinned_oid=0x00001111 "
             "p1=5 p2=1 (not the pinned Use)", lines,
             "exec mismatch line exact")
    check_eq(ns["STATE"]["nodes"], {node}, "mismatch node recorded")
    struct.pack_into("<I", body, 0x38, 0x1111)
    stub.replace_mem(node, body)
    ns["UseExecBP"]("s").stop()
    check_in("=== TS USEEXEC_EXEC creature=0x100000 node=0x300000 "
             "p0=0x00001111 p1=5 p2=1", norm(readlog(logpath)),
             "exec match line exact")
    # unreadable / zero node register
    stub.regs = {"rdi": 0x100000}
    ns["UseExecBP"]("s").stop()
    stub.regs = {"rdi": 0x100000, "rsi": 0}
    ns["UseExecBP"]("s").stop()
    check_eq(readlog(logpath).count("unreadable-node"), 2,
             "exec unreadable node legs")
    # foreign creature EXEC silent
    stub.regs = {"rdi": 0x110000, "rsi": node}
    before = readlog(logpath)
    ns["UseExecBP"]("s").stop()
    check_eq(readlog(logpath), before, "foreign exec silent")


def test_every_breakpoint_class_stop():
    ns, stub, logpath, _ = load("use_exec_trace.py")
    ns["use_exec_pin"](0x100000, 0x1111)

    def last():
        return norm(readlog(logpath))[-1]

    # AddActionBP: action 40 target / other action / foreign /
    # unreadable group / unreadable action
    bp = ns["AddActionBP"]("s")
    stub.regs = {"rdi": 0x100000, "esi": 40, "edx": 7}
    check_eq(bp.stop(), False, "aqadd stop")
    check_eq(last(), "=== TS USEEXEC_AQADD action=40 "
             "creature=0x100000 group=7", "aqadd line")
    check_eq(ns["STATE"]["groups"], {7}, "aqadd group recorded")
    stub.regs = {"rdi": 0x100000, "esi": 39, "edx": 7}
    before = readlog(logpath)
    bp.stop()
    check_eq(readlog(logpath), before, "aqadd action39 silent")
    stub.regs = {"rdi": 0x110000, "esi": 40, "edx": 7}
    bp.stop()
    check_eq(readlog(logpath), before, "aqadd foreign silent")
    stub.regs = {"rdi": 0x100000, "esi": 40}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_AQADD action=40 "
             "creature=0x100000 group=-1", "aqadd unreadable group")
    stub.regs = {"rdi": 0x100000}
    before = readlog(logpath)
    bp.stop()
    check_eq(readlog(logpath), before, "aqadd unreadable esi silent")

    # Offset BPs: RANGE eax shapes, NORANGE/DELAYSET node record
    node = 0x300000
    body = bytearray(0xA0)
    struct.pack_into("<H", body, 0x98, 9)
    stub.add_mem(node, body)
    rng = ns["RangeBP"]("s")
    stub.regs = {"r14": 0x100000, "rax": 1}
    rng.stop()
    check_eq(last(), "=== TS USEEXEC_RANGE creature=0x100000 "
             "in_range=1", "range in")
    stub.regs = {"r14": 0x100000, "rax": 0}
    rng.stop()
    check_eq(last(), "=== TS USEEXEC_RANGE creature=0x100000 "
             "in_range=0", "range out")
    stub.regs = {"r14": 0x100000}
    rng.stop()
    check_eq(last(), "=== TS USEEXEC_RANGE creature=0x100000 "
             "in_range=unreadable", "range unreadable eax")
    stub.regs = {"r14": 0x110000, "rax": 1}
    before = readlog(logpath)
    rng.stop()
    check_eq(readlog(logpath), before, "range foreign silent")
    for cls, tag in (("NoRangeBP", "NORANGE"), ("DelaySetBP", "DELAYSET")):
        bp = ns[cls]("s")
        stub.regs = {"r14": 0x100000, "r12": node}
        bp.stop()
        check_eq(last(), "=== TS USEEXEC_%s creature=0x100000 "
                 "node=0x300000" % tag, tag + " line")
        check(node in ns["STATE"]["nodes"], tag + " node recorded")
        stub.regs = {"r14": 0x100000}
        bp.stop()
        check_eq(last(), "=== TS USEEXEC_%s creature=0x100000 "
                 "node=unreadable" % tag, tag + " unreadable node")

    # FrontBP / MoveAddBP
    bp = ns["FrontBP"]("s")
    stub.regs = {"rdi": 0x100000, "esi": 17, "edx": 7}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_FRONT creature=0x100000 "
             "action=17 group=7", "front line")
    stub.regs = {"rdi": 0x100000}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_FRONT creature=0x100000 "
             "action=-1 group=-1", "front unreadable regs")
    bp = ns["MoveAddBP"]("s")
    stub.regs = {"rdi": 0x100000, "esi": 7}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_MOVEADD creature=0x100000 "
             "group=7", "moveadd line")
    stub.regs = {"rdi": 0x100000}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_MOVEADD creature=0x100000 "
             "group=-1", "moveadd unreadable group")
    stub.regs = {"rdi": 0x110000, "esi": 7}
    before = readlog(logpath)
    bp.stop()
    check_eq(readlog(logpath), before, "moveadd foreign silent")

    # Node-exec BPs: id match / mismatch / unreadable node
    for cls, tag, want in (("MoveExecBP", "MOVEEXEC", 1),
                           ("CheckBP", "CHECK", 17),
                           ("CheckRBP", "CHECKR", 49)):
        bp = ns[cls]("s")
        struct.pack_into("<I", body, 0, want)
        stub.replace_mem(node, body)
        stub.regs = {"rdi": 0x100000, "rsi": node}
        bp.stop()
        check_eq(last(), "=== TS USEEXEC_%s creature=0x100000 "
                 "node=0x300000 node_id=%d expected_id=%d"
                 % (tag, want, want), tag + " match line")
        struct.pack_into("<I", body, 0, want + 100)
        stub.replace_mem(node, body)
        bp.stop()
        check_eq(last(), "=== TS USEEXEC_%s creature=0x100000 "
                 "node=0x300000 node_id=%d expected_id=%d ID-MISMATCH"
                 % (tag, want + 100, want), tag + " mismatch line")
        stub.regs = {"rdi": 0x100000}
        bp.stop()
        check_eq(last(), "=== TS USEEXEC_%s creature=0x100000 "
                 "node=unreadable node_id=None expected_id=%d "
                 "ID-MISMATCH" % (tag, want), tag + " unreadable node")

    # ForceMoveBP
    bp = ns["ForceMoveBP"]("s")
    stub.regs = {"rdi": 0x100000, "rsi": 0x400000}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_FORCEMOVE creature=0x100000 "
             "forced=0x400000", "forcemove line")
    stub.regs = {"rdi": 0x100000}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_FORCEMOVE creature=0x100000 "
             "forced=unreadable", "forcemove unreadable")

    # MoveForcedBranchBP: r12 hit, r14 hit, neither, unpinned
    bp = ns["MoveForcedBranchBP"]("s")
    stub.regs = {"r12": 0x100000, "r14": 0x110000, "r15": 0x500000}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_MOVEBRANCH r12=0x100000 "
             "r14=0x110000 r15=0x500000", "movebranch r12 line")
    stub.regs = {"r12": 0x110000, "r14": 0x100000}
    bp.stop()
    check_eq(last(), "=== TS USEEXEC_MOVEBRANCH r12=0x110000 "
             "r14=0x100000 r15=unreadable", "movebranch r14 line")
    stub.regs = {"r12": 0x110000, "r14": 0x120000, "r15": 1}
    before = readlog(logpath)
    bp.stop()
    check_eq(readlog(logpath), before, "movebranch neither silent")
    ns2, stub2, log2, _ = load("use_exec_trace.py")
    stub2.regs = {"r12": 0, "r14": 0}
    before = readlog(log2)
    ns2["MoveForcedBranchBP"]("s").stop()
    check_eq(readlog(log2), before, "movebranch unpinned silent")
    check_eq(ns2["STATE"]["unreadable"], 0,
             "movebranch unpinned reads no regs")


def test_unreadable_dtor_and_q():
    ns, stub, logpath, _ = load("use_exec_trace.py")
    for reg in ("rdi", "esi", "edx", "r12", "r14", "r15", "rax"):
        before = ns["STATE"]["unreadable"]
        check_eq(ns["_reg"](reg), None, "_reg unreadable " + reg)
        check_eq(ns["STATE"]["unreadable"], before + 1,
                 "_reg counter exact " + reg)
    stub.regs = {"r12": 0}
    check_eq(ns["_reg"]("r12"), 0, "_reg real zero is zero")
    # pinned target + unreadable branch regs: no hit, exact delta
    ns["use_exec_pin"](0x100000, 0x1111)
    stub.regs = {}
    before = ns["STATE"]["unreadable"]
    check_eq(ns["MoveForcedBranchBP"]("s").stop(), False,
             "movebranch unreadable stop")
    check_not_in("USEEXEC_MOVEBRANCH", readlog(logpath),
                 "movebranch unreadable no hit")
    check_eq(ns["STATE"]["unreadable"], before + 2,
             "movebranch unreadable delta exactly 2 (r12+r14)")

    # dtor lifecycle
    node = 0x300000
    body = bytearray(0xA0)
    struct.pack_into("<I", body, 0, 40)
    struct.pack_into("<H", body, 0x98, 7)
    struct.pack_into("<I", body, 0x38, 0x1111)
    stub.add_mem(node, body)
    dtor = ns["DtorBP"]("s")
    stub.regs = {"rdi": node}
    dtor.stop()
    check_in("=== TS USEEXEC_DTOR_UNBOUND node=0x300000 node_id=40 "
             "group=7 pinned_creature=0x100000 (census, not "
             "attributed)", norm(readlog(logpath)), "dtor unbound exact")
    stub.regs = {"rdi": 0x100000, "rsi": node}
    ns["UseExecBP"]("s").stop()
    stub.regs = {"rdi": node}
    dtor.stop()
    check_in("=== TS USEEXEC_DTOR node=0x300000 node_id=40 group=7 "
             "bound=recorded-node", norm(readlog(logpath)),
             "dtor attributed exact")
    # double dtor re-attributes; recorded set not cleared (residual)
    dtor.stop()
    check_eq(readlog(logpath).count("USEEXEC_DTOR node="), 2,
             "double dtor re-attributes (residual)")
    check_eq(ns["STATE"]["nodes"], {node},
             "dtor does not clear recorded set (residual)")
    # node-address reuse after re-pin: unbound again
    ns["use_exec_pin"](0x100000, 0x1111)
    dtor.stop()
    check_eq(readlog(logpath).count("USEEXEC_DTOR_UNBOUND"), 2,
             "reuse after re-pin unbound")
    # unlisted node id silent; unreadable/zero node silent
    struct.pack_into("<I", body, 0, 99)
    stub.replace_mem(node, body)
    before = readlog(logpath)
    dtor.stop()
    check_eq(readlog(logpath), before, "dtor unlisted id silent")
    stub.regs = {}
    dtor.stop()
    stub.regs = {"rdi": 0}
    dtor.stop()
    check_eq(readlog(logpath), before, "dtor unreadable/zero silent")

    # Q watcher: exact lines, dedup tuple, transitions
    creature_mem(stub, lst=0x200000, cur=40, curnode=0x300000)
    queue_mem(stub, count=1, nodes=[(0x210000, 0x220000, 40, 7, [])])
    stub.regs = {"rdi": 0x100000}
    q = ns["QWatchBP"]("s")
    q.stop()
    check_in("=== TS USEEXEC_Q creature=0x100000 count=1 "
             "cur_action=40 head=0x210000 cur_node=0x300000",
             norm(readlog(logpath)), "Q line exact")
    q.stop()
    check_eq(readlog(logpath).count("USEEXEC_Q creature"), 1,
             "Q dedup same tuple")
    # same head, changed count/cur logs again
    creature_mem(stub, lst=0x200000, cur=17, curnode=0x300000)
    queue_mem(stub, count=2, nodes=[(0x210000, 0x220000, 40, 7, [])])
    q.stop()
    check_in("count=2 cur_action=17 head=0x210000",
             readlog(logpath), "Q count/cur change logs")
    # same count/cur, different head logs (node-for-node swap)
    queue_mem(stub, count=2, nodes=[(0x230000, 0x240000, 40, 7, [])])
    q.stop()
    check_eq(readlog(logpath).count("USEEXEC_Q creature"), 3,
             "Q head swap logs")
    # NULL list named, deduped, then back to a queue logs
    creature_mem(stub, lst=0, cur=17, curnode=0x300000)
    q.stop()
    check_in("=== TS USEEXEC_Q creature=0x100000 queue=NULL "
             "cur_action=17 cur_node=0x300000",
             norm(readlog(logpath)), "Q NULL exact")
    q.stop()
    check_eq(readlog(logpath).count("queue=NULL"), 1, "Q NULL dedup")
    creature_mem(stub, lst=0x200000, cur=17, curnode=0x300000)
    q.stop()
    check_eq(readlog(logpath).count("USEEXEC_Q creature"), 5,
             "Q NULL-to-queue transition logs")
    # foreign creature Q silent; unreadable creature mem -> ERR
    stub.regs = {"rdi": 0x110000}
    before = readlog(logpath)
    q.stop()
    check_eq(readlog(logpath), before, "Q foreign silent")
    creature_mem(stub, base=0x100000, lst=0x999000)
    stub.regs = {"rdi": 0x100000}
    q.stop()
    check_in("ERR useexec q", readlog(logpath),
             "Q unreadable list head ERR named")


def test_qdump_aq40_matrix():
    ns, stub, logpath, _ = load("use_qdump.py")
    ns["use_pin"](0x100000, 0x1111)
    aq = ns["AddAction40BP"]("s")
    stub.regs = {"rdi": 0x100000, "esi": 40, "edx": 7}
    check_eq(aq.stop(), False, "aq40 stop")
    check_in("=== TS AQADD40 action=40 creature=0x100000 group=7",
             norm(readlog(logpath)), "aq40 line exact")
    check_eq(ns["STATE"]["groups"], {7}, "aq40 group recorded")
    stub.regs = {"rdi": 0x110000, "esi": 40, "edx": 7}
    aq.stop()
    check_in("=== TS AQADD40_UNBOUND action=40 creature=0x110000 "
             "group=7 pinned_creature=0x100000 (census, not "
             "attributed)", norm(readlog(logpath)), "aq40 unbound exact")
    stub.regs = {"rdi": 0x100000, "esi": 41, "edx": 7}
    before = readlog(logpath)
    aq.stop()
    check_eq(readlog(logpath), before, "aq40 wrong action silent")
    stub.regs = {"rdi": 0x100000, "esi": 40}
    aq.stop()
    check_in("AQADD40 action=40 creature=0x100000 group=-1",
             readlog(logpath), "aq40 unreadable group")
    stub.regs = {"rdi": 0x100000}
    before = readlog(logpath)
    aq.stop()
    check_eq(readlog(logpath), before, "aq40 unreadable esi silent")
    check_eq(ns["STATE"]["unreadable"], 2,
             "aq40 unreadable counter exact (edx+esi)")


def _dump_refused(fname, target_text, pin=None, env=None):
    ns, stub, logpath, targetpath = load(fname, target_text=target_text,
                                         env=env)
    if pin:
        ns["use_exec_pin" if "exec" in fname else "use_pin"](*pin)
    state_before = (ns["STATE"]["target"], ns["STATE"]["target_oid"])
    ns["dump_actionq"]()
    text = readlog(logpath)
    return ns, stub, text, state_before


def test_dump_target_validation_both_rigs():
    bad_shapes = ["", "   \n", "nothex\n", "0x0\n", "0x123\n",
                  "-0x100000\n", "0x800000000000\n", "0x100001\n",
                  "0xZZZZ\n"]
    for fname in ("use_exec_trace.py", "use_qdump.py"):
        for bad in bad_shapes:
            ns, stub, text, before = _dump_refused(fname, bad)
            check_eq(text.count("AQDUMP refused"), 1,
                     "%s bad shape %r refused once" % (fname, bad))
            check_not_in("AQDUMP node", text,
                         "%s bad shape %r no node emit" % (fname, bad))
            check_not_in("verdict=", text.split("AQDUMP refused")[1],
                         "%s bad shape %r no verdict" % (fname, bad))
            check_eq((ns["STATE"]["target"],
                      ns["STATE"]["target_oid"]), before,
                     "%s bad shape %r state unchanged" % (fname, bad))
        # missing target file
        ns, stub, text, before = _dump_refused(fname, None)
        check_eq(text.count("AQDUMP refused"), 1,
                 fname + " missing file refused")
        # pin mismatch refused, state unchanged
        ns, stub, text, before = _dump_refused(
            fname, "0x110000\n", pin=(0x100000, 0x1111))
        check_in("pin-mismatch file=0x110000 pinned_creature=0x100000",
                 text, fname + " pin mismatch")
        check_eq((ns["STATE"]["target"], ns["STATE"]["target_oid"]),
                 before, fname + " pin mismatch state unchanged")
        # session / oid token mismatches and bad oid token
        ns, stub, logpath, targetpath = load(fname)
        pinfn = "use_exec_pin" if "exec" in fname else "use_pin"
        ns[pinfn](0x100000, 0x1111)
        creature_mem(stub)
        queue_mem(stub, count=0, nodes=[])
        for content, needle in (
                ("0x100000 session=stale-1\n", "session-mismatch"),
                ("0x100000 oid=0x2222\n", "oid-mismatch"),
                ("0x100000 oid=nothex\n", "oid-mismatch")):
            with open(targetpath, "w") as f:
                f.write(content)
            ns["dump_actionq"]()
            check_in(needle, readlog(logpath),
                     fname + " token refusal " + content.strip())
        check_not_in("AQDUMP node", readlog(logpath),
                     fname + " token refusals emit no nodes")
        # matching tokens + junk word (ignored, residual) dump fine;
        # uppercase and no-prefix pointer spellings parse
        for content in ("0x100000 oid=0x1111 session=%s junkword\n"
                        % ns["SESSION"],
                        "0X100000\n", "100000\n", "  0x100000  \n"):
            with open(targetpath, "w") as f:
                f.write(content)
            ns["dump_actionq"]()
        text = readlog(logpath)
        check_eq(text.count("verdict=COMPLETE"), 4,
                 fname + " valid spellings/token dump complete")
        check_in("freshness=pinned", text, fname + " freshness pinned")
        # wrong objtype values refused before any node emit
        for objtype in (0, 4, 6, 9, 255):
            ns, stub, logpath, _ = load(fname,
                                        target_text="0x100000\n")
            creature_mem(stub, objtype=objtype)
            ns["dump_actionq"]()
            text = readlog(logpath)
            check_in("objtype=%d != 5" % objtype, text,
                     "%s objtype %d refused" % (fname, objtype))
            check_not_in("AQDUMP node", text,
                         "%s objtype %d no nodes" % (fname, objtype))
        # unreadable creature memory: partial-error, not refusal
        ns, stub, logpath, _ = load(fname, target_text="0x100000\n")
        ns["dump_actionq"]()
        text = readlog(logpath)
        check_in("partial-dump error after walked=0", text,
                 fname + " unreadable creature partial")
        check_in("verdict=PARTIAL flags=partial-error", text,
                 fname + " unreadable creature verdict")
        # short creature region (objtype readable, rest short)
        ns, stub, logpath, _ = load(fname, target_text="0x100000\n")
        region = bytearray(0x20)
        region[0x0C] = 5
        stub.add_mem(0x100000, region)
        ns["dump_actionq"]()
        check_in("verdict=PARTIAL", readlog(logpath),
                 fname + " short creature region partial")


def test_dump_walk_truncation_cycle_params():
    # complete walk exact lines, typed params incl unknown type,
    # negative float, NaN/inf rendering, per-node action/group
    ns, stub, logpath, _ = load("use_qdump.py",
                                target_text="0x100000\n")
    creature_mem(stub, cur=40, curnode=0x300000)
    fbits = lambda v: struct.unpack("<I", struct.pack("<f", v))[0]
    queue_mem(stub, count=3, nodes=[
        (0x210000, 0x220000, 40, 7,
         [(0, 0xFFFFFFFF), (2, fbits(-1.5)), (9, 0x80000000)]),
        (0x230000, 0x240000, 17, 8,
         [(2, fbits(float("nan"))), (2, fbits(float("inf")))]),
        (0x250000, 0x260000, 1, 9, [])])
    ns["dump_actionq"]()
    lines = norm(readlog(logpath))
    check_in("=== TS AQDUMP creature=0x100000 objtype=5 ai_level=3 "
             "cur_action=40 cur_node=0x300000 grp=11/12 f_ec=1 "
             "freshness=unverified-no-pin", lines, "dump header exact")
    check_in("=== TS AQDUMP queue list=0x200000 count=3", lines,
             "dump queue line exact")
    check_in("=== TS AQDUMP node 0x220000 action=40 group=7 nparam=3 "
             "intr=0 p0:t0=-1/u4294967295(0xffffffff) p1:t2=-1.500 "
             "p2:t9=-2147483648/u2147483648(0x80000000)", lines,
             "typed params exact incl unknown type")
    check_in("p0:t2=nan p1:t2=inf", readlog(logpath),
             "nan/inf float rendering")
    check_in("=== TS AQDUMP node 0x260000 action=1 group=9 nparam=0 "
             "intr=0 ", lines, "empty params node exact")
    check_eq(lines[-1], "=== TS AQDUMP walked 3 list nodes count=3 "
             "walked=3 verdict=COMPLETE flags=none",
             "complete verdict exact")

    # count mismatch both directions, count=0 with node,
    # head NULL with count>0, implausible count
    for count, nodes, needle in (
            (5, [(0x210000, 0x220000, 40, 7, [])],
             "count=5 walked=1 verdict=PARTIAL flags=count-mismatch"),
            (0, [(0x210000, 0x220000, 40, 7, [])],
             "count=0 walked=1 verdict=PARTIAL flags=count-mismatch"),
            (2, [], "count=2 walked=0 verdict=PARTIAL "
             "flags=count-mismatch"),
            (100001, [(0x210000, 0x220000, 40, 7, [])],
             "flags=count-implausible")):
        ns, stub, logpath, _ = load("use_qdump.py",
                                    target_text="0x100000\n")
        creature_mem(stub)
        queue_mem(stub, count=count, nodes=nodes)
        ns["dump_actionq"]()
        check_in(needle, readlog(logpath),
                 "count shape %d" % count)
    # NULL list pointer
    ns, stub, logpath, _ = load("use_qdump.py",
                                target_text="0x100000\n")
    creature_mem(stub, lst=0)
    ns["dump_actionq"]()
    check_in("queue list pointer is NULL verdict=PARTIAL "
             "flags=null-list", readlog(logpath), "null list exact")

    # truncation: 65 nodes, walked 64, node identity/order at cut
    ns, stub, logpath, _ = load("use_qdump.py",
                                target_text="0x100000\n")
    creature_mem(stub)
    nodes = [(0x210000 + i * 0x1000, 0x400000 + i * 0x1000, 40, 7,
              [(0, i)]) for i in range(65)]
    queue_mem(stub, count=65, nodes=nodes)
    ns["dump_actionq"]()
    text = readlog(logpath)
    check_eq(text.count("AQDUMP node"), 64, "truncation walks 64")
    check_in("node 0x43f000 action=40", text,
             "truncation last walked node is #63 data")
    check_not_in("node 0x440000", text,
                 "truncation node #64 not walked")
    check_in("p0:t0=63/u63(0x0000003f)", text,
             "truncation last node params")
    check_in("truncated at 64 list nodes; more remain "
             "(next=0x250000)", text, "truncation next pointer exact")
    check_in("count=65 walked=64 verdict=PARTIAL flags=truncated",
             text, "truncation verdict exact")

    # params truncated at 12 of 13
    ns, stub, logpath, _ = load("use_qdump.py",
                                target_text="0x100000\n")
    creature_mem(stub)
    queue_mem(stub, count=1, nodes=[
        (0x210000, 0x220000, 40, 7, [(0, i) for i in range(12)])])
    body = bytearray(stub.mem[0x220000])
    struct.pack_into("<H", body, 0x9A, 13)
    stub.replace_mem(0x220000, body)
    ns["dump_actionq"]()
    text = readlog(logpath)
    check_in("params_truncated=12-of-13", text, "params truncated")
    check_in("flags=params-truncated", text, "params flag")
    check_in("p11:t0=11", text, "twelfth param rendered")

    # cycle shapes: self-cycle, two-node cycle with matching
    # count (separated from count-mismatch), cycle after walk
    for count, node_list, patch in (
            (1, [(0x210000, 0x220000, 40, 7, [])],
             (0x210000, 0x210000)),
            (2, [(0x210000, 0x220000, 40, 7, []),
                 (0x230000, 0x240000, 17, 7, [])],
             (0x230000, 0x210000))):
        ns, stub, logpath, _ = load("use_qdump.py",
                                    target_text="0x100000\n")
        creature_mem(stub)
        queue_mem(stub, count=count, nodes=node_list)
        cyc = bytearray(stub.mem[patch[0]])
        struct.pack_into("<Q", cyc, 0, patch[1])
        stub.replace_mem(patch[0], cyc)
        ns["dump_actionq"]()
        text = readlog(logpath)
        check_in("AQDUMP cycle at listnode 0x%x" % patch[1], text,
                 "cycle named count=%d" % count)
        check_in("flags=cycle", text, "cycle flag only")
        check_not_in("count-mismatch", text,
                     "cycle separated from count-mismatch")

    # null data mid-walk; unreadable data/node mid-walk
    ns, stub, logpath, _ = load("use_qdump.py",
                                target_text="0x100000\n")
    creature_mem(stub)
    queue_mem(stub, count=2, nodes=[(0x210000, 0x220000, 40, 7, []),
                                    (0x230000, 0x240000, 17, 7, [])])
    node = bytearray(stub.mem[0x230000])
    struct.pack_into("<Q", node, 0x10, 0)
    stub.replace_mem(0x230000, node)
    ns["dump_actionq"]()
    text = readlog(logpath)
    check_in("listnode 0x230000 has NULL data", text, "null data named")
    check_in("walked=1 verdict=PARTIAL flags=null-data", text,
             "null data verdict")
    for patch_addr, patch_val, why in (
            (0x230000, 0x999000, "unreadable data"),
            (0x210000, 0x999000, "unreadable next node")):
        ns, stub, logpath, _ = load("use_qdump.py",
                                    target_text="0x100000\n")
        creature_mem(stub)
        queue_mem(stub, count=2,
                  nodes=[(0x210000, 0x220000, 40, 7, []),
                         (0x230000, 0x240000, 17, 7, [])])
        raw = bytearray(stub.mem[patch_addr])
        struct.pack_into("<Q", raw,
                         0x10 if why == "unreadable data" else 0,
                         patch_val)
        stub.replace_mem(patch_addr, raw)
        ns["dump_actionq"]()
        check_in("verdict=PARTIAL flags=partial-error",
                 readlog(logpath), why + " partial")


class Exploding:
    def write(self, s):
        raise OSError("disk full")

    def close(self):
        pass


def test_double_source_off_unwritable_both_rigs():
    for fname, tag, offfn, bpskey, want in (
            ("use_exec_trace.py", "use_exec", "use_exec_off",
             "EXEC_BPS", 15),
            ("use_qdump.py", "use_qdump", "use_off", "USE_BPS", 2)):
        stub = Stub()
        ns1, stub, log1, _ = load(fname, stub)
        first = list(stub.bps)
        pinfn = "use_exec_pin" if "exec" in fname else "use_pin"
        ns1[pinfn](0x100000, 0x1111)
        ns2, stub, log2, _ = load(fname, stub)
        check_eq([b.deleted for b in first], [True] * want,
                 fname + " re-source deletes prior set")
        check_eq(len([b for b in stub.bps if not b.deleted]), want,
                 fname + " re-source live set exact")
        check_eq(ns2["STATE"]["target"], 0,
                 fname + " re-source state reset")
        lines2 = norm(readlog(log2))
        check_in("verdict=ARMED", lines2[-1],
                 fname + " second arm verdict")
        check_eq(sessions(readlog(log2)), [ns2["SESSION"]],
                 fname + " second session pinned")
        # exploding log inside stop/dump/off never propagates
        ns2["log"] = Exploding()
        stub.regs = {"rdi": 0x100000, "esi": 0x1111}
        check_eq(ns2["UseAddBP"]("s").stop(), False,
                 fname + " exploding log stop")
        check_eq(ns2["_log_broken"], True,
                 fname + " log broken flag set")
        ns2["dump_actionq"]()
        ns2[offfn]()
        check_eq(len(ns2[bpskey]), 0, fname + " off under broken log")

        # honest off: retained identity on delete failure, state
        # held during NOT-OFF, then clean off, double-off, rearm
        ns, stub, logpath, _ = load(fname)
        ns[pinfn](0x100000, 0x1111)
        ns["STATE"]["nodes"] = {0x300000}
        victim = ns[bpskey][0]
        victim.delete_fails = True
        ns[offfn]()
        text = readlog(logpath)
        check_in("trace NOT-OFF remaining=1", text,
                 fname + " NOT-OFF named")
        check_eq(ns[bpskey], [victim],
                 fname + " retained bp identity exact")
        check_eq(ns["STATE"]["target"], 0x100000,
                 fname + " state held during NOT-OFF")
        victim.delete_fails = False
        ns[offfn]()
        text = readlog(logpath)
        check_in("%s trace OFF" % tag, text, fname + " OFF line")
        check_eq((ns["STATE"]["target"], ns["STATE"]["target_oid"],
                  ns["STATE"]["q_last"], ns["STATE"]["nodes"],
                  ns["STATE"]["groups"]),
                 (0, None, None, set(), set()),
                 fname + " state cleared on off")
        check_eq(len(ns[bpskey]), 0, fname + " bps empty after off")
        ns[offfn]()
        check_eq(readlog(logpath).count("trace OFF"), 2,
                 fname + " double-off still OFF, no raise")
        # off-then-rearm via fresh source on same stub
        ns3, stub, log3, _ = load(fname, stub)
        check_eq(len(ns3[bpskey]), want, fname + " rearm after off")
        check_in("verdict=ARMED", norm(readlog(log3))[-1],
                 fname + " rearm verdict")

    # unwritable log: parent is a file, and log path is a directory;
    # both rigs still arm, fallback goes to gdb.write
    for fname, want in (("use_exec_trace.py", 15),
                        ("use_qdump.py", 2)):
        for shape in ("parent-file", "path-is-dir"):
            tmp = tempfile.mkdtemp(prefix="use381-")
            if shape == "parent-file":
                blocker = os.path.join(tmp, "afile")
                with open(blocker, "w") as f:
                    f.write("x")
                logpath = os.path.join(blocker, "capture.log")
            else:
                logpath = os.path.join(tmp, "logdir")
                os.makedirs(logpath)
            stub = Stub()
            old_env = dict(os.environ)
            had_gdb = "gdb" in sys.modules
            old_gdb = sys.modules.get("gdb")
            os.environ["NWN_USE_LOG"] = logpath
            os.environ["NWN_USE_TARGET"] = os.path.join(
                tmp, "dump_target.txt")
            sys.modules["gdb"] = stub.gdb
            ns = {"__name__": "use_rig_under_test"}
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
            _LOADS.append((tmp, ns))
            bps = ns["EXEC_BPS" if "exec" in fname else "USE_BPS"]
            check_eq(len(bps), want,
                     "%s unwritable %s still arms" % (fname, shape))
            check_eq(len(stub.writes), 1,
                     "%s unwritable %s one gdb.write" % (fname, shape))
            check_in("log open FAILED", stub.writes[0],
                     "%s unwritable %s fallback named" % (fname, shape))
            check_eq(type(ns["log"]).__name__, "_NullLog",
                     "%s unwritable %s null log" % (fname, shape))


def test_fixture_self_check():
    stub = Stub()
    creature_mem(stub, objtype=5, lst=0x200000, cur=40,
                 curnode=0x300000, ai=3, grpa=11, grpb=12, fec=1)
    raw = stub.mem[0x100000]
    check_eq(raw[0x0C], 5, "fixture objtype offset")
    check_eq(struct.unpack_from("<I", raw, 0x7C)[0], 3,
             "fixture ai offset")
    check_eq(struct.unpack_from("<H", raw, 0x90)[0], 40,
             "fixture cur offset")
    check_eq(struct.unpack_from("<I", raw, 0xC4)[0], 11,
             "fixture grpa offset")
    check_eq(struct.unpack_from("<I", raw, 0xC8)[0], 12,
             "fixture grpb offset")
    check_eq(struct.unpack_from("<I", raw, 0xEC)[0], 1,
             "fixture fec offset")
    check_eq(struct.unpack_from("<Q", raw, 0x100)[0], 0x200000,
             "fixture list offset")
    check_eq(struct.unpack_from("<Q", raw, 0x238)[0], 0x300000,
             "fixture curnode offset")
    queue_mem(stub, count=2, nodes=[
        (0x210000, 0x220000, 40, 7, [(0, 0x1111), (2, 0x3FC00000)]),
        (0x230000, 0x240000, 17, 8, [])])
    head = stub.mem[0x200000]
    check_eq(struct.unpack_from("<Q", head, 0)[0], 0x210000,
             "fixture head next")
    check_eq(struct.unpack_from("<I", head, 0x10)[0], 2,
             "fixture head count")
    node = stub.mem[0x210000]
    check_eq(struct.unpack_from("<Q", node, 0)[0], 0x230000,
             "fixture node next")
    check_eq(struct.unpack_from("<Q", node, 0x10)[0], 0x220000,
             "fixture node data")
    body = stub.mem[0x220000]
    check_eq(struct.unpack_from("<I", body, 0)[0], 40,
             "fixture action offset")
    check_eq(struct.unpack_from("<I", body, 0x04)[0], 0,
             "fixture p0 type offset")
    check_eq(struct.unpack_from("<I", body, 0x08)[0], 2,
             "fixture p1 type offset")
    check_eq(struct.unpack_from("<Q", body, 0x38)[0], 0x1111,
             "fixture p0 value offset")
    check_eq(struct.unpack_from("<Q", body, 0x40)[0], 0x3FC00000,
             "fixture p1 value offset")
    check_eq(struct.unpack_from("<H", body, 0x98)[0], 7,
             "fixture group offset")
    check_eq(struct.unpack_from("<H", body, 0x9A)[0], 2,
             "fixture nparam offset")
    # param-count bound and dead count parameter
    try:
        queue_mem(stub, count=1, nodes=[
            (0x210000, 0x220000, 40, 7, [(0, i) for i in range(13)])])
        check(False, "13 params must raise in fixture")
    except ValueError:
        check(True, "param bound raises")
    import inspect
    check("count" not in inspect.signature(creature_mem).parameters,
          "dead count parameter dropped")
    check(math.isnan(float("nan")), "nan fixture sanity")


def test_self_check():
    src = open(os.path.realpath(__file__)).read()
    tree = ast.parse(src)
    bare = [n for n in ast.walk(tree) if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    before = CHECKS[0]
    try:
        check(False, "negative control")
        raise RuntimeError("check(False) did not raise")
    except AssertionError:
        pass
    check_eq(CHECKS[0], before + 1, "negative control counted")


TESTS = [
    test_arm_rosters_verdicts_and_partials,
    test_load_hygiene_cap_and_stub_fidelity,
    test_identity_matrix_both_rigs,
    test_every_breakpoint_class_stop,
    test_unreadable_dtor_and_q,
    test_qdump_aq40_matrix,
    test_dump_target_validation_both_rigs,
    test_dump_walk_truncation_cycle_params,
    test_double_source_off_unwritable_both_rigs,
    test_fixture_self_check,
    test_self_check,
]


if __name__ == "__main__":
    if len(TESTS) != EXPECTED_TESTS:
        print("FAIL test count %d != %d" % (len(TESTS), EXPECTED_TESTS))
        sys.exit(1)
    failed = 0
    for fn in TESTS:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, repr(e))
        finally:
            cleanup_loads()
    print("%d/%d passed, %d checks"
          % (len(TESTS) - failed, len(TESTS), CHECKS[0]))
    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        print("FAIL check count %d != %d"
              % (CHECKS[0], EXPECTED_CHECKS))
        sys.exit(1)
    sys.exit(1 if failed else 0)
