# gdb full queue-call + exit-site trace -- P1 gui parity (2026-12-07, Saskia).
# Probe 2, follows the aqdump probe (rig/probe_aqdump.py, 11:13 CT).
# What probe 1 proved: the cast reaches AddCastSpellActions, the
# queue is EMPTY at +5 s/+25 s, no AddAction(15) fired, slot unspent.
# What probe 1 could NOT prove: whether ANYTHING was queued at all.
# Desk work after probe 1 pinned the REAL handler path (handler
# passes arg12=0, arg9=0, arg10=0 -- the 12-param AddAction(15)
# at 0x4633e7 is never taken from a real cast; the real path is
# 0x463468 -> in-range -> AddAction(19 face-target) -> AddAction(16
# item-cast, group 0xfffe, no params) -> AddAction(15 cast node,
# group 0xfffe) at 0x463618, return 1). The face/item actions would
# complete in one pump tick and be gone by a +5 s dump, and
# AddActionToFront (0x55fe70) does NOT route through AddAction --
# it duplicates the node build -- so probe 1's filter (action==15
# via AddAction only) could have missed a queue-then-consume.
# This file closes that hole with NEVER-STOPPING trace BPs on:
#   AddAction (0x55de60) -- ALL actions, ALL creatures (AQADD)
#   AddActionToFront (0x55fe70) -- ALL actions (AQFRONT)
#   AddCastSpellActions exit/branch sites (AQEXIT name cre=rbx):
#     0x463053 RET0 (common return-0), 0x463200 FB7 (feedback 7),
#     0x463458 (spell name/range null), 0x463b01 (spell+0x38 != -1),
#     0x46365c (r15 != 0, cross-area), 0x4636c2 (arg9 != 0),
#     0x463a07 (out of range), 0x4639af (target OBJECT_INVALID),
#     0x463400 (target vcall null)
#   AIActionCastSpell (0x4bd8e0) -- AICAST, proves the executor ran
#   AIActionItemCastSpell (0x499f60) -- AIITEMCAST, the action-16 executor
#   dump_actionq2() -- same queue walk as dump_actionq plus the
#   gate fields on the real path: creature+0xec (46325e exit),
#   +0x974/+0x9e0/+0x9e4/+0x9e8 (counter-spell locals).
# Sourced into the LIVE tap session via the gdb.in FIFO, same as
# actionq_dump.py. Disarm with `python aq2_off()` + `continue`.
import gdb
import struct
import time

LOGPATH = "/home/saskia/tapwork/capture_cast.log"
TARGETPATH = "/home/saskia/tapwork/dump_target.txt"
log = open(LOGPATH, "a", buffering=1)
AQ2_BPS = []


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def rd(addr, fmt):
    inf = gdb.selected_inferior()
    size = struct.calcsize(fmt)
    raw = bytes(inf.read_memory(addr, size))
    return struct.unpack(fmt, raw)[0]


def _reg(name):
    try:
        return int(gdb.selected_frame().read_register(name))
    except Exception:
        return 0


# The queue BPs (AddAction / AddActionToFront) log rdi/esi/edx.
class QueueBP(gdb.Breakpoint):
    def __init__(self, spec, tag):
        super(QueueBP, self).__init__(spec)
        self.tag = tag

    def stop(self):
        try:
            thisp = _reg("rdi")
            act = _reg("esi") & 0xFFFFFFFF
            grp = _reg("edx") & 0xFFFF
            log.write("=== %s %s cre=0x%x act=%d grp=%d\n" % (ts(), self.tag, thisp, act, grp))
        except Exception as e:
            log.write("ERR aq2 queue %r\n" % (e,))
        return False


try:
    AQ2_BPS.append(QueueBP("_ZN10CNWSObject9AddActionEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_", "AQADD"))
except Exception as e:
    log.write("### FAILED aq2 AddAction queue: %r\n" % (e,))
try:
    AQ2_BPS.append(QueueBP("_ZN10CNWSObject16AddActionToFrontEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_", "AQFRONT"))
except Exception as e:
    log.write("### FAILED aq2 AddActionToFront: %r\n" % (e,))

# Exit/branch sites inside AddCastSpellActions (rbx = creature).
# NOTE: the binary is PIE -- raw *0x463053 file addresses CANNOT be
# inserted (probe aq2 11:22 CT: "Cannot access memory", source
# aborted, server left stopped at the gdb prompt until aq2_off +
# continue). Use symbol+offset: the function starts at 0x462e80.
FN = "_ZN12CNWSCreature19AddCastSpellActionsEjiiii6Vectorjiiihiiih"
EXITS = [
    ("*(%s + 0x1d3)" % FN, "RET0"),
    ("*(%s + 0x380)" % FN, "FB7"),
    ("*(%s + 0x5d8)" % FN, "NONAME"),
    ("*(%s + 0xc81)" % FN, "RANGEBR"),
    ("*(%s + 0x7dc)" % FN, "XAREA"),
    ("*(%s + 0x842)" % FN, "ARG9"),
    ("*(%s + 0xb87)" % FN, "OUTRANGE"),
    ("*(%s + 0xb2f)" % FN, "NOOBJ"),
    ("*(%s + 0x580)" % FN, "NULLVC"),
]


class ExitBP(gdb.Breakpoint):
    def __init__(self, spec, name):
        super(ExitBP, self).__init__(spec)
        self.name = name

    def stop(self):
        try:
            cre = _reg("rbx")
            log.write("=== %s AQEXIT %s cre=0x%x\n" % (ts(), self.name, cre))
        except Exception as e:
            log.write("ERR aq2 exit %r\n" % (e,))
        return False


for spec, name in EXITS:
    try:
        AQ2_BPS.append(ExitBP(spec, name))
    except Exception as e:
        log.write("### FAILED aq2 exit %s: %r\n" % (name, e))

# Executor traces (rdi = creature, rsi = action node).
class ExecBP(gdb.Breakpoint):
    def __init__(self, spec, tag):
        super(ExecBP, self).__init__(spec)
        self.tag = tag

    def stop(self):
        try:
            log.write("=== %s %s cre=0x%x node=0x%x\n" % (ts(), self.tag, _reg("rdi"), _reg("rsi")))
        except Exception as e:
            log.write("ERR aq2 exec %r\n" % (e,))
        return False


try:
    AQ2_BPS.append(ExecBP("_ZN12CNWSCreature17AIActionCastSpellEP20CNWSObjectActionNode", "AICAST"))
except Exception as e:
    log.write("### FAILED aq2 AIActionCastSpell: %r\n" % (e,))
try:
    AQ2_BPS.append(ExecBP("_ZN12CNWSCreature21AIActionItemCastSpellEP20CNWSObjectActionNode", "AIITEMCAST"))
except Exception as e:
    log.write("### FAILED aq2 AIActionItemCastSpell: %r\n" % (e,))


def dump_actionq2():
    try:
        target = int(open(TARGETPATH).read().strip(), 16)
    except Exception as e:
        log.write("=== %s AQDUMP2 no target file: %r\n" % (ts(), e))
        return
    try:
        objtype = rd(target + 0x0C, "<B")
        curact = rd(target + 0x90, "<H")
        curnode = rd(target + 0x238, "<Q")
        ailv = rd(target + 0x7C, "<I")
        f_ec = rd(target + 0xEC, "<I")
        f_974 = rd(target + 0x974, "<I")
        f_9e0 = rd(target + 0x9E0, "<I")
        f_9e4 = rd(target + 0x9E4, "<I")
        f_9e8 = rd(target + 0x9E8, "<I")
        log.write("=== %s AQDUMP2 creature=0x%x objtype=%d ai_level=%d cur_action=%d cur_node=0x%x f_ec=%d f_974=%d f_9e0=%d f_9e4=%d f_9e8=%d\n"
                  % (ts(), target, objtype, ailv, curact, curnode, f_ec, f_974, f_9e0, f_9e4, f_9e8))
        lst = rd(target + 0x100, "<Q")
        if not lst:
            log.write("=== %s AQDUMP2 queue list pointer is NULL\n" % ts())
            return
        count = rd(lst + 0x10, "<I")
        log.write("=== %s AQDUMP2 queue list=0x%x count=%d\n" % (ts(), lst, count))
        node = rd(lst, "<Q")
        seen = 0
        while node and seen < 64:
            data = rd(node + 0x10, "<Q")
            if not data:
                log.write("=== %s AQDUMP2 listnode 0x%x has NULL data\n" % (ts(), node))
                break
            act = rd(data, "<I")
            grp = rd(data + 0x98, "<H")
            nparam = rd(data + 0x9A, "<H")
            intr = rd(data + 0x9C, "<I")
            parts = []
            for i in range(min(nparam, 12)):
                ptype = rd(data + 0x04 + 4 * i, "<I")
                pval = rd(data + 0x38 + 8 * i, "<Q")
                if ptype == 2:
                    fval = struct.unpack("<f", struct.pack("<I", pval & 0xFFFFFFFF))[0]
                    parts.append("p%d:t2=%.3f" % (i, fval))
                else:
                    parts.append("p%d:t%d=%d(0x%x)" % (i, ptype, pval, pval))
            log.write("=== %s AQDUMP2 node 0x%x action=%d group=%d nparam=%d intr=%d %s\n"
                      % (ts(), data, act, grp, nparam, intr, " ".join(parts)))
            node = rd(node, "<Q")
            seen += 1
        log.write("=== %s AQDUMP2 walked %d list nodes\n" % (ts(), seen))
    except Exception as e:
        log.write("=== %s AQDUMP2 error: %r\n" % (ts(), e))


def aq2_off():
    for bp in list(AQ2_BPS):
        try:
            bp.delete()
        except Exception as e:
            log.write("ERR aq2_off %r\n" % (e,))
    AQ2_BPS[:] = []
    log.write("### aq2 trace OFF %s\n" % ts())


log.write("### aq2 armed %s -- call python dump_actionq2() to dump\n" % ts())
