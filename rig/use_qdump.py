# gdb Use queue-dump rig -- P1 gui parity, Use executes-or-queues split (2026-12-07, Saskia).
# Sourced into the LIVE tap session via the gdb.in FIFO (one line:
#   source /home/saskia/tapwork/use_qdump.py
# followed by `continue`; the server is stopped only while gdb is at
# the prompt, seconds). Two pieces:
#   1. USEADD -- a NEVER-STOPPING trace breakpoint on
#      CNWSObject::AddUseObjectAction (0x571d40, nm symbol, resolved
#      from the (6, 0x0B) case at 0x6661f0 this session). On every hit
#      it logs the creature pointer (rdi) and target oid (esi), so the
#      probe learns A's creature pointer for the dump. Desk pins this
#      session: AddUseObjectAction calls AddAction(40, group 0xffff,
#      3 params, p0 = target oid) and returns 0 without queueing when
#      creature+0xec == 0; the Use action id is 40 (0x28).
#   2. dump_actionq() -- same queue dump as rig/actionq_dump.py
#      (layout pinned 11:05 CT: queue head CNWSObject+0x100,
#      node 0xa0 bytes, +0x00 action id, +0x04+4i param type,
#      +0x38+8i param value, +0x98 group, +0x9a param count,
#      +0x9c interruptable; creature +0x0c objtype, +0x90 cur_action,
#      +0x238 cur_node, +0xc4/+0xc8 groups, +0x7c AI level).
#      Reads the creature pointer from /home/saskia/tapwork/dump_target.txt.
#      A Use node shows action=40; present at +5 s and +25 s means the
#      node sits unexecuted (executor gap, reading (a)); gone with no
#      walk means it completed/removed silently (reading (b)).
# Disarm with `python use_off()` + `continue` via the FIFO.
import gdb
import struct
import time

LOGPATH = "/home/saskia/tapwork/capture_cast.log"
TARGETPATH = "/home/saskia/tapwork/dump_target.txt"
log = open(LOGPATH, "a", buffering=1)
USE_BPS = []


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def rd(addr, fmt):
    inf = gdb.selected_inferior()
    size = struct.calcsize(fmt)
    raw = bytes(inf.read_memory(addr, size))
    return struct.unpack(fmt, raw)[0]


class UseAddBP(gdb.Breakpoint):
    def stop(self):
        try:
            frame = gdb.selected_frame()
            thisp = int(frame.read_register("rdi"))
            tgt = int(frame.read_register("esi")) & 0xFFFFFFFF
            log.write("=== %s USEADD creature=0x%x target=0x%08x\n" % (ts(), thisp, tgt))
        except Exception as e:
            log.write("ERR useadd %r\n" % (e,))
        return False


class AddAction40BP(gdb.Breakpoint):
    def stop(self):
        try:
            frame = gdb.selected_frame()
            thisp = int(frame.read_register("rdi"))
            act = int(frame.read_register("esi")) & 0xFFFFFFFF
            grp = int(frame.read_register("edx")) & 0xFFFF
            if act == 40:
                log.write("=== %s AQADD40 action=40 creature=0x%x group=%d\n" % (ts(), thisp, grp))
        except Exception as e:
            log.write("ERR aqadd40 %r\n" % (e,))
        return False


def dump_actionq():
    try:
        target = int(open(TARGETPATH).read().strip(), 16)
    except Exception as e:
        log.write("=== %s AQDUMP no target file: %r\n" % (ts(), e))
        return
    try:
        objtype = rd(target + 0x0C, "<B")
        curact = rd(target + 0x90, "<H")
        curnode = rd(target + 0x238, "<Q")
        grpa = rd(target + 0xC4, "<I")
        grpb = rd(target + 0xC8, "<I")
        ailv = rd(target + 0x7C, "<I")
        fec = rd(target + 0xEC, "<I")
        log.write("=== %s AQDUMP creature=0x%x objtype=%d ai_level=%d cur_action=%d cur_node=0x%x grp=%d/%d f_ec=%d\n"
                  % (ts(), target, objtype, ailv, curact, curnode, grpa, grpb, fec))
        lst = rd(target + 0x100, "<Q")
        if not lst:
            log.write("=== %s AQDUMP queue list pointer is NULL\n" % ts())
            return
        count = rd(lst + 0x10, "<I")
        log.write("=== %s AQDUMP queue list=0x%x count=%d\n" % (ts(), lst, count))
        node = rd(lst, "<Q")
        seen = 0
        while node and seen < 64:
            data = rd(node + 0x10, "<Q")
            if not data:
                log.write("=== %s AQDUMP listnode 0x%x has NULL data\n" % (ts(), node))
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
            log.write("=== %s AQDUMP node 0x%x action=%d group=%d nparam=%d intr=%d %s\n"
                      % (ts(), data, act, grp, nparam, intr, " ".join(parts)))
            node = rd(node, "<Q")
            seen += 1
        log.write("=== %s AQDUMP walked %d list nodes\n" % (ts(), seen))
    except Exception as e:
        log.write("=== %s AQDUMP error: %r\n" % (ts(), e))


def use_off():
    for bp in list(USE_BPS):
        try:
            bp.delete()
        except Exception as e:
            log.write("ERR use_off %r\n" % (e,))
    USE_BPS[:] = []
    log.write("### use_qdump trace OFF %s\n" % ts())


try:
    b = UseAddBP("_ZN10CNWSObject18AddUseObjectActionEj")
    USE_BPS.append(b)
    log.write("### armed use_qdump AddUseObjectAction at %s\n" % b.location)
except Exception as e:
    log.write("### FAILED use_qdump AddUseObjectAction: %r\n" % (e,))
try:
    b2 = AddAction40BP("_ZN10CNWSObject9AddActionEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_")
    USE_BPS.append(b2)
    log.write("### armed use_qdump AddAction(40) at %s\n" % b2.location)
except Exception as e:
    log.write("### FAILED use_qdump AddAction: %r\n" % (e,))

log.write("### use_qdump armed %s -- call python dump_actionq() to dump\n" % ts())
