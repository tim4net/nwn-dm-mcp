#!/usr/bin/env python3
"""Regression tests for #381 (rig/use_exec_trace.py + rig/use_qdump.py)
with a fake gdb stub. Run: python3 tests/test_use_rigs_381.py
"""
import os
import struct
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(HERE, "..", "rig")


class FakeFrame:
    def __init__(self, stub):
        self.stub = stub

    def read_register(self, name):
        if name not in self.stub.regs:
            raise RuntimeError("no register " + name)
        return self.stub.regs[name]


class FakeInferior:
    def __init__(self, stub):
        self.stub = stub

    def read_memory(self, addr, n):
        for base, data in self.stub.mem.items():
            if base <= addr < base + len(data):
                chunk = data[addr - base:addr - base + n]
                if len(chunk) < n:
                    raise RuntimeError("short region")
                return chunk
        raise RuntimeError("unmapped 0x%x" % addr)


class Stub:
    def __init__(self, fail_substr=None, pending_substr=None, build_id="bid-1"):
        self.regs = {}
        self.mem = {}
        self.bps = []
        self.fail_substr = fail_substr
        self.pending_substr = pending_substr
        stub = self

        class Breakpoint:
            def __init__(self, spec):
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

        gdb = types.ModuleType("gdb")
        gdb.Breakpoint = Breakpoint
        gdb.selected_frame = lambda: FakeFrame(stub)
        gdb.selected_inferior = lambda: FakeInferior(stub)
        gdb.write = lambda s: None
        obj = types.SimpleNamespace(filename="nwserver", build_id=build_id)
        gdb.objfiles = lambda: [obj]
        self.gdb = gdb


def load(fname, stub=None, env=None, target_text=None):
    stub = stub or Stub()
    tmp = tempfile.mkdtemp(prefix="use381-")
    logpath = os.path.join(tmp, "nested", "capture.log")
    targetpath = os.path.join(tmp, "dump_target.txt")
    if target_text is not None:
        with open(targetpath, "w") as f:
            f.write(target_text)
    old = dict(os.environ)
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
        os.environ.update(old)
    return ns, stub, logpath, targetpath


def readlog(logpath):
    with open(logpath) as f:
        return f.read()


def creature_mem(stub, base=0x100000, objtype=5, lst=0x200000, count=1,
                 cur=40, curnode=0x300000):
    region = bytearray(0x300)
    region[0x0C] = objtype
    struct.pack_into("<H", region, 0x90, cur)
    struct.pack_into("<I", region, 0x7C, 3)
    struct.pack_into("<Q", region, 0x100, lst)
    struct.pack_into("<Q", region, 0x238, curnode)
    stub.mem[base] = bytes(region)
    return base


def queue_mem(stub, lst=0x200000, count=1, nodes=None):
    # list head at lst: next ptr +0x00, count +0x10; each listnode:
    # next +0x00, data +0x10. nodes = [(listnode, data, action, group,
    # [(ptype, pval), ...]), ...]
    nodes = nodes or []
    head = bytearray(0x20)
    struct.pack_into("<Q", head, 0, nodes[0][0] if nodes else 0)
    struct.pack_into("<I", head, 0x10, count)
    stub.mem[lst] = bytes(head)
    for i, (ln, data, act, grp, params) in enumerate(nodes):
        node = bytearray(0x20)
        struct.pack_into("<Q", node, 0,
                         nodes[i + 1][0] if i + 1 < len(nodes) else 0)
        struct.pack_into("<Q", node, 0x10, data)
        stub.mem[ln] = bytes(node)
        body = bytearray(0xA0)
        struct.pack_into("<I", body, 0, act)
        for j, (ptype, pval) in enumerate(params):
            struct.pack_into("<I", body, 0x04 + 4 * j, ptype)
            struct.pack_into("<Q", body, 0x38 + 8 * j, pval)
        struct.pack_into("<H", body, 0x98, grp)
        struct.pack_into("<H", body, 0x9A, len(params))
        stub.mem[data] = bytes(body)


def test_arm_verdicts_and_partial_not_armed():
    ns, stub, logpath, _ = load("use_exec_trace.py")
    text = readlog(logpath)
    assert "armed 15/15" in text and "verdict=ARMED" in text, text
    assert "build_id=bid-1" in text, text
    assert "session=" in text, text
    ns, stub, logpath, _ = load("use_qdump.py")
    text = readlog(logpath)
    assert "armed 2/2" in text and "verdict=ARMED" in text, text
    # one BP fails / pending -> NOT-ARMED naming it, never bare "armed"
    for kwargs in ({"fail_substr": "17UpdateActionQueue"},
                   {"pending_substr": "17UpdateActionQueue"}):
        ns, stub, logpath, _ = load("use_exec_trace.py", Stub(**kwargs))
        text = readlog(logpath)
        assert "armed 14/15" in text, text
        assert "verdict=NOT-ARMED" in text and "failed=['Q']" in text, text
    # build-id mismatch refuses offset BPs only
    ns, stub, logpath, _ = load(
        "use_exec_trace.py", env={"NWN_USE_BUILD_ID": "other-build"})
    text = readlog(logpath)
    assert "verdict=NOT-ARMED" in text, text
    assert "build-id-mismatch" in text, text
    for name in ("RANGE", "NORANGE", "DELAYSET", "MOVEBRANCH"):
        assert name in text.split("failed=")[1], text


def test_foreign_add_does_not_repin_and_exec_oid_bound():
    ns, stub, logpath, _ = load("use_exec_trace.py")
    add = ns["UseAddBP"]("spec-add")
    stub.regs = {"rdi": 0x100000, "esi": 0x1111}
    assert add.stop() is False
    stub.regs = {"rdi": 0x110000, "esi": 0x2222}
    assert add.stop() is False
    assert ns["STATE"]["target"] == 0x100000, ns["STATE"]
    assert ns["STATE"]["target_oid"] == 0x1111, ns["STATE"]
    text = readlog(logpath)
    assert "USEEXEC_ADD creature=0x100000" in text, text
    assert "USEEXEC_ADD_FOREIGN" in text and "0x110000" in text, text
    # EXEC with mismatched p0 is named, not logged as the probe leg
    node = 0x300000
    body = bytearray(0x60)
    struct.pack_into("<I", body, 0x38, 0x9999)
    stub.mem[node] = bytes(body)
    stub.regs = {"rdi": 0x100000, "rsi": node}
    assert ns["UseExecBP"]("spec-exec").stop() is False
    text = readlog(logpath)
    assert "USEEXEC_EXEC_MISMATCH" in text, text
    assert "USEEXEC_EXEC creature" not in text, text
    struct.pack_into("<I", body, 0x38, 0x1111)
    stub.mem[node] = bytes(body)
    assert ns["UseExecBP"]("spec-exec2").stop() is False
    assert "USEEXEC_EXEC creature=0x100000" in readlog(logpath)
    # explicit re-pin is the only way to move identity; resets q_last
    ns["STATE"]["q_last"] = (1, 40, 0, 0)
    ns["use_exec_pin"](0x110000, 0x2222)
    assert ns["STATE"]["target"] == 0x110000
    assert ns["STATE"]["q_last"] is None
    assert "USEEXEC_PIN" in readlog(logpath)


def test_unreadable_register_never_mints_zero():
    ns, stub, logpath, _ = load("use_exec_trace.py")
    assert ns["_reg"]("r12") is None
    # target unlearned (0) + unreadable r12/r14: no false MOVEBRANCH
    stub.regs = {}
    assert ns["MoveForcedBranchBP"]("spec-mb").stop() is False
    text = readlog(logpath)
    assert "USEEXEC_MOVEBRANCH" not in text, text
    assert ns["STATE"]["unreadable"] >= 1, ns["STATE"]
    # pinned target + unreadable registers: still no hit
    ns["use_exec_pin"](0x100000, 0x1111)
    assert ns["MoveForcedBranchBP"]("spec-mb2").stop() is False
    assert "USEEXEC_MOVEBRANCH" not in readlog(logpath)


def test_dtor_unbound_not_attributed_and_q_node_identity():
    ns, stub, logpath, _ = load("use_exec_trace.py")
    ns["use_exec_pin"](0x100000, 0x1111)
    node = 0x300000
    body = bytearray(0xA0)
    struct.pack_into("<I", body, 0, 40)
    struct.pack_into("<H", body, 0x98, 7)
    stub.mem[node] = bytes(body)
    stub.regs = {"rdi": node}
    assert ns["DtorBP"]("spec-dtor").stop() is False
    text = readlog(logpath)
    assert "USEEXEC_DTOR_UNBOUND" in text, text
    assert "USEEXEC_DTOR node" not in text, text
    # once the node is recorded via EXEC, its DTOR is attributed
    struct.pack_into("<I", body, 0x38, 0x1111)
    stub.mem[node] = bytes(body)
    stub.regs = {"rdi": 0x100000, "rsi": node}
    ns["UseExecBP"]("spec-exec").stop()
    stub.regs = {"rdi": node}
    ns["DtorBP"]("spec-dtor2").stop()
    assert "USEEXEC_DTOR node=0x300000" in readlog(logpath)
    # Q: same count/cur but different head node still logs; NULL named
    creature_mem(stub, lst=0x200000)
    queue_mem(stub, count=1, nodes=[(0x210000, 0x220000, 40, 7, [])])
    stub.regs = {"rdi": 0x100000}
    q = ns["QWatchBP"]("spec-q")
    q.stop()
    queue_mem(stub, count=1, nodes=[(0x230000, 0x240000, 40, 7, [])])
    q.stop()
    text = readlog(logpath)
    assert text.count("USEEXEC_Q creature") == 2, text
    creature_mem(stub, lst=0)
    q.stop()
    assert "queue=NULL" in readlog(logpath)


def test_dump_validation_truncation_cycle_and_typed_params():
    # stale target: pinned creature differs from file -> refused
    ns, stub, logpath, _ = load("use_exec_trace.py",
                                target_text="0x110000\n")
    ns["use_exec_pin"](0x100000, 0x1111)
    ns["dump_actionq"]()
    assert "AQDUMP refused" in readlog(logpath)
    assert "pin-mismatch" in readlog(logpath)
    # invalid pointer shapes refused before deref
    for bad in ("0x123\n", "nothex\n", "0x0\n"):
        ns, stub, logpath, _ = load("use_qdump.py", target_text=bad)
        ns["dump_actionq"]()
        assert "AQDUMP refused" in readlog(logpath), (bad, readlog(logpath))
    # wrong objtype refused (stale/reused address)
    ns, stub, logpath, _ = load("use_qdump.py", target_text="0x100000\n")
    creature_mem(stub, objtype=9)
    ns["dump_actionq"]()
    assert "objtype=9" in readlog(logpath)
    assert "refused" in readlog(logpath)
    # 65-node queue: truncation + count-vs-walked verdict, typed params
    ns, stub, logpath, _ = load("use_qdump.py", target_text="0x100000\n")
    creature_mem(stub)
    nodes = []
    for i in range(65):
        nodes.append((0x210000 + i * 0x1000, 0x400000 + i * 0x1000,
                      40, 7, [(0, 0xFFFFFFFF), (2, struct.unpack(
                          "<I", struct.pack("<f", 1.5))[0])]))
    queue_mem(stub, count=65, nodes=nodes)
    ns["dump_actionq"]()
    text = readlog(logpath)
    assert "truncated" in text, text[-2000:]
    assert "count=65 walked=64" in text, text[-2000:]
    assert "verdict=PARTIAL" in text, text[-2000:]
    assert "p0:t0=-1/u4294967295(0xffffffff)" in text, text[:3000]
    assert "p1:t2=1.500" in text, text[:3000]
    # cycle named, walk terminates
    ns, stub, logpath, _ = load("use_qdump.py", target_text="0x100000\n")
    creature_mem(stub)
    queue_mem(stub, count=3, nodes=[(0x210000, 0x220000, 40, 7, []),
                                    (0x230000, 0x240000, 17, 7, [])])
    cyc = bytearray(stub.mem[0x230000])
    struct.pack_into("<Q", cyc, 0, 0x210000)
    stub.mem[0x230000] = bytes(cyc)
    ns["dump_actionq"]()
    text = readlog(logpath)
    assert "cycle" in text and "verdict=PARTIAL" in text, text


def test_qdump_pin_binding():
    ns, stub, logpath, _ = load("use_qdump.py")
    add = ns["UseAddBP"]("spec-add")
    stub.regs = {"rdi": 0x100000, "esi": 0x1111}
    add.stop()
    stub.regs = {"rdi": 0x110000, "esi": 0x2222}
    add.stop()
    text = readlog(logpath)
    assert "USEADD creature=0x100000" in text, text
    assert "USEADD_FOREIGN" in text, text
    assert ns["STATE"]["target"] == 0x100000
    aq = ns["AddAction40BP"]("spec-aq")
    stub.regs = {"rdi": 0x110000, "esi": 40, "edx": 7}
    aq.stop()
    stub.regs = {"rdi": 0x100000, "esi": 40, "edx": 7}
    aq.stop()
    text = readlog(logpath)
    assert "AQADD40_UNBOUND" in text, text
    assert "AQADD40 action=40 creature=0x100000" in text, text


def test_safe_log_double_source_and_honest_off():
    stub = Stub()
    ns1, stub, log1, _ = load("use_exec_trace.py", stub)
    first = list(stub.bps)
    ns2, stub, log2, _ = load("use_exec_trace.py", stub)
    assert all(b.deleted for b in first)
    assert len([b for b in stub.bps if not b.deleted]) == 15
    # log write failure inside stop() never propagates
    class Exploding:
        def write(self, s):
            raise OSError("disk full")

        def close(self):
            pass

    ns2["log"] = Exploding()
    stub.regs = {"rdi": 0x100000, "esi": 0x1111}
    assert ns2["UseAddBP"]("spec-add").stop() is False
    # honest off: failed delete retained + NOT-OFF; state cleared on off
    ns, stub, logpath, _ = load("use_qdump.py")
    ns["use_pin"](0x100000, 0x1111)
    ns["USE_BPS"][0].delete_fails = True
    ns["use_off"]()
    text = readlog(logpath)
    assert "NOT-OFF" in text and len(ns["USE_BPS"]) == 1, text
    ns["USE_BPS"][0].delete_fails = False
    ns["use_off"]()
    text = readlog(logpath)
    assert "use_qdump trace OFF" in text, text
    assert ns["STATE"]["target"] == 0 and ns["STATE"]["target_oid"] is None


def test_unwritable_log_still_arms():
    tmp = tempfile.mkdtemp(prefix="use381-")
    blocker = os.path.join(tmp, "afile")
    with open(blocker, "w") as f:
        f.write("x")
    stub = Stub()
    old = dict(os.environ)
    os.environ["NWN_USE_LOG"] = os.path.join(blocker, "capture.log")
    os.environ["NWN_USE_TARGET"] = os.path.join(tmp, "dump_target.txt")
    sys.modules["gdb"] = stub.gdb
    ns = {"__name__": "use_rig_under_test"}
    try:
        with open(os.path.join(RIG, "use_qdump.py")) as f:
            exec(compile(f.read(), "use_qdump.py", "exec"), ns)
    finally:
        os.environ.clear()
        os.environ.update(old)
    assert len(ns["USE_BPS"]) == 2, ns["USE_BPS"]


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
