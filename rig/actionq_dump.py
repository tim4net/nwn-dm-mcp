# gdb action-queue dump -- P1 gui parity, cast never executes (2026-12-07, Saskia).
# Sourced into the LIVE tap session via the gdb.in FIFO (one line:
#   source /home/saskia/tapwork/actionq_dump.py
# followed by `continue`; the server is stopped only while gdb is at
# the prompt, seconds). Two pieces:
#   1. AQADD -- a NEVER-STOPPING trace breakpoint on
#      CNWSObject::AddAction (0x55de60). On every hit it reads
#      rdi (creature), esi (action id), edx (group) and logs ONLY
#      action-15 (ACTION_CASTSPELL) queues, so the probe learns
#      whether AddCastSpellActions really reaches the queue call
#      (the tap log has a CALL line for it but NO RET line -- the
#      "queued" claim was inference, not a logged return).
#   2. dump_actionq() -- reads the creature pointer from
#      /home/saskia/tapwork/dump_target.txt (written by the probe
#      from the tap log's AddCastSpellActions CALL line) and dumps
#      the creature's whole action queue + the state that gates
#      pickup, to capture_cast.log with an AQDUMP prefix.
#      Layout pinned by desk work this session (binary md5
#      0fa8c362, nm-verified):
#        CNWSObject+0x100 = CExoLinkedList<CNWSObjectActionNode>*
#          list+0x00 = head list-node*, list+0x10 = count (DWORD)
#          list-node+0x00 = next, +0x10 = action-node* (data)
#        CNWSObjectActionNode (0xa0 bytes):
#          +0x00 DWORD action id, +0x04+4i DWORD param[i] type,
#          +0x38+8i QWORD param[i] value (i = 0..11),
#          +0x98 WORD group id, +0x9a WORD param count,
#          +0x9c DWORD interruptable flag
#        Correct cast node (AddCastSpellActions @0x462e80, action 15):
#          p0 type1 spell, p1 type1 class, p2 type1 domain,
#          p3 type1 meta, p4 type1 flags, p5 type3 target oid,
#          p6-8 type2 position floats, p9 type1 arg11|0x40000000,
#          p10 type1 arg14, p11 type1 arg15
#        Creature state: +0x0c BYTE object type (5 = creature,
#        9 = placeable -- RunActions @0x5837c0 dispatches action 15
#        to CNWSCreature::AIActionCastSpell ONLY when == 5,
#        to CNWSPlaceable::AIActionCastSpell when == 9, else logs
#        and DROPS the action), +0x90 WORD current action id,
#        +0x238 current action node*, +0xc4/+0xc8 action-group
#        DWORDs, +0x7c DWORD AI level.
# Disarm with `python aqdump_off()` + `continue` via the FIFO.
import gdb
import struct
import time

LOGPATH = "/home/saskia/tapwork/capture_cast.log"
TARGETPATH = "/home/saskia/tapwork/dump_target.txt"
log = open(LOGPATH, "a", buffering=1)
AQ_BPS = []


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def rd(addr, fmt):
    inf = gdb.selected_inferior()
    size = struct.calcsize(fmt)
    raw = bytes(inf.read_memory(addr, size))
    return struct.unpack(fmt, raw)[0]


class AddActionBP(gdb.Breakpoint):
    def stop(self):
        try:
            frame = gdb.selected_frame()
            thisp = int(frame.read_register("rdi"))
            act = int(frame.read_register("esi")) & 0xFFFFFFFF
            grp = int(frame.read_register("edx")) & 0xFFFF
            if act == 15:
                log.write("=== %s AQADD action=15 creature=0x%x group=%d\n" % (ts(), thisp, grp))
        except Exception as e:
            log.write("ERR aqadd %r\n" % (e,))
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
        log.write("=== %s AQDUMP creature=0x%x objtype=%d ai_level=%d cur_action=%d cur_node=0x%x grp=%d/%d\n"
                  % (ts(), target, objtype, ailv, curact, curnode, grpa, grpb))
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


def aqdump_off():
    for bp in list(AQ_BPS):
        try:
            bp.delete()
        except Exception as e:
            log.write("ERR aqdump_off %r\n" % (e,))
    AQ_BPS[:] = []
    log.write("### aqdump trace OFF %s\n" % ts())


try:
    b = AddActionBP("_ZN10CNWSObject9AddActionEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_")
    AQ_BPS.append(b)
    log.write("### armed aqdump AddAction at %s\n" % b.location)
except Exception as e:
    log.write("### FAILED aqdump AddAction: %r\n" % (e,))

log.write("### aqdump armed %s -- call python dump_actionq() to dump\n" % ts())
