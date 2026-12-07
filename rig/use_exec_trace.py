# gdb Use-executor trace -- P1 gui parity, LANE 3 (2026-12-07, Saskia).
# Sourced into the LIVE tap session via the gdb.in FIFO (one line:
#   source /home/saskia/tapwork/use_exec_trace.py
# followed by `continue`; the server is stopped only while gdb is at
# the prompt, seconds). ALL breakpoints are NEVER-STOPPING traces,
# filtered to the probe creature whose pointer the USEADD hit learns.
#
# Question: a settled Use (6,0x0B) queues action 40 and the node is
# removed within ~6 s with no walk/effect (INTERACT.md passes 5-7).
# Desk pins (objdump of /tmp/nwserver.bin, md5 0fa8c362, this lane):
#   - AIActionUseObject @0x582130 (CNWSObject::AIActionUseObject):
#     node params p0=+0x38 (target oid), p1=+0x40, p2=+0x48.
#     Entry: p2 != 0 -> timer path (now < p1 -> IN_PROGRESS (1);
#     now >= p1 -> COMPLETE (2)). p2 == 0 -> GetGameObject(p0);
#     != SUCCESS -> FAILED (3); else main body.
#     Main body: GetIsInUseRange call @+0x5c2, result tested @+0x5c7.
#     In range: placeable -> +0x938; item -> +0xa60; other ->
#     +0x60b sets p2=1, p1=now+500ms, returns IN_PROGRESS (the 500 ms
#     delayed silent completion for creature targets).
#     NOT in range -> +0xae7 (0x582c17): GetUseRange, then
#     AddActionToFront(40) (a Use copy), AddActionToFront(49),
#     AddActionToFront(17), CNWSCreature::
#     AddMoveToPointActionToFront (queues action 1), then returns
#     COMPLETE for the original node. So a far Use CONVERTS into a
#     front-loaded walk sequence; the drop must be inside that
#     sequence (the move leg) or in a queue flush.
#   - ACTION_FAILED=3, ACTION_COMPLETE=2, ACTION_IN_PROGRESS=1
#     (read from the binary globals this lane).
#   - RunActions case 40 @ RunActions+0x637 calls AIActionUseObject
#     directly; result goes to the common handler at +0xe8.
#
# Log tags (all prefixed USEEXEC_): ADD (AddUseObjectAction),
# AQADD (AddAction tail, id 40 only), EXEC (AIActionUseObject entry,
# with node p0/p1/p2), RANGE (GetIsInUseRange result, eax at +0x5c7),
# NORANGE (+0xae7 entry), DELAYSET (+0x60b, in-range timer set),
# FRONT (AddActionToFront for our creature), MOVEADD
# (AddMoveToPointActionToFront), MOVEEXEC (AIActionMoveToPoint
# entry), CHECK (AIActionCheckMoveToPoint entry), CHECKR
# (AIActionCheckMoveToPointRadius entry), DTOR (action-node
# destructor for ids 1/17/40/49/51, world-wide but the spike is
# quiet), Q (UpdateActionQueue watcher: queue count / cur_action,
# logged only on change, our creature only).
# Disarm with `python use_exec_off()` + `continue` via the FIFO.
# dump_actionq() is the same queue dump as rig/use_qdump.py and
# reads the creature pointer from dump_target.txt.
import gdb
import struct
import time

LOGPATH = "/home/saskia/tapwork/capture_cast.log"
TARGETPATH = "/home/saskia/tapwork/dump_target.txt"
log = open(LOGPATH, "a", buffering=1)
EXEC_BPS = []
STATE = {"target": 0, "q_last": None}


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def _reg(name):
    try:
        return int(gdb.selected_frame().read_register(name))
    except Exception:
        return 0


def rd(addr, fmt):
    inf = gdb.selected_inferior()
    size = struct.calcsize(fmt)
    raw = bytes(inf.read_memory(addr, size))
    return struct.unpack(fmt, raw)[0]


def target():
    return STATE["target"]


class UseAddBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            tgt = _reg("esi") & 0xFFFFFFFF
            STATE["target"] = thisp
            log.write("=== %s USEEXEC_ADD creature=0x%x target=0x%08x\n" % (ts(), thisp, tgt))
        except Exception as e:
            log.write("ERR useexec add %r\n" % (e,))
        return False


class AddActionBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            act = _reg("esi") & 0xFFFFFFFF
            if act == 40 and thisp == target():
                log.write("=== %s USEEXEC_AQADD action=40 creature=0x%x group=%d\n"
                          % (ts(), thisp, _reg("edx") & 0xFFFF))
        except Exception as e:
            log.write("ERR useexec aqadd %r\n" % (e,))
        return False


class UseExecBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if thisp == target() and thisp:
                node = _reg("rsi")
                p0 = rd(node + 0x38, "<I")
                p1 = rd(node + 0x40, "<I")
                p2 = rd(node + 0x48, "<I")
                log.write("=== %s USEEXEC_EXEC creature=0x%x node=0x%x p0=0x%08x p1=%d p2=%d\n"
                          % (ts(), thisp, node, p0, p1, p2))
        except Exception as e:
            log.write("ERR useexec exec %r\n" % (e,))
        return False


class RangeBP(gdb.Breakpoint):
    # AIActionUseObject +0x5c7: eax = GetIsInUseRange result.
    def stop(self):
        try:
            if _reg("r14") == target() and target():
                log.write("=== %s USEEXEC_RANGE creature=0x%x in_range=%d\n"
                          % (ts(), _reg("r14"), _reg("rax") & 0xFFFFFFFF))
        except Exception as e:
            log.write("ERR useexec range %r\n" % (e,))
        return False


class NoRangeBP(gdb.Breakpoint):
    # AIActionUseObject +0xae7: not-in-range conversion branch.
    def stop(self):
        try:
            if _reg("r14") == target() and target():
                log.write("=== %s USEEXEC_NORANGE creature=0x%x node=0x%x\n"
                          % (ts(), _reg("r14"), _reg("r12")))
        except Exception as e:
            log.write("ERR useexec norange %r\n" % (e,))
        return False


class DelaySetBP(gdb.Breakpoint):
    # AIActionUseObject +0x60b: in-range path sets p2=1, p1=now+500.
    def stop(self):
        try:
            if _reg("r14") == target() and target():
                log.write("=== %s USEEXEC_DELAYSET creature=0x%x node=0x%x\n"
                          % (ts(), _reg("r14"), _reg("r12")))
        except Exception as e:
            log.write("ERR useexec delayset %r\n" % (e,))
        return False


class FrontBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if thisp == target() and thisp:
                log.write("=== %s USEEXEC_FRONT creature=0x%x action=%d group=%d\n"
                          % (ts(), thisp, _reg("esi") & 0xFFFFFFFF, _reg("edx") & 0xFFFF))
        except Exception as e:
            log.write("ERR useexec front %r\n" % (e,))
        return False


class MoveAddBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if thisp == target() and thisp:
                log.write("=== %s USEEXEC_MOVEADD creature=0x%x group=%d\n"
                          % (ts(), thisp, _reg("esi") & 0xFFFF))
        except Exception as e:
            log.write("ERR useexec moveadd %r\n" % (e,))
        return False


class MoveExecBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if thisp == target() and thisp:
                node = _reg("rsi")
                nid = rd(node, "<I") if node else 0
                log.write("=== %s USEEXEC_MOVEEXEC creature=0x%x node=0x%x node_id=%d\n"
                          % (ts(), thisp, node, nid))
        except Exception as e:
            log.write("ERR useexec moveexec %r\n" % (e,))
        return False


class CheckBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if thisp == target() and thisp:
                node = _reg("rsi")
                nid = rd(node, "<I") if node else 0
                log.write("=== %s USEEXEC_CHECK creature=0x%x node=0x%x node_id=%d\n"
                          % (ts(), thisp, node, nid))
        except Exception as e:
            log.write("ERR useexec check %r\n" % (e,))
        return False


class CheckRBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if thisp == target() and thisp:
                node = _reg("rsi")
                nid = rd(node, "<I") if node else 0
                log.write("=== %s USEEXEC_CHECKR creature=0x%x node=0x%x node_id=%d\n"
                          % (ts(), thisp, node, nid))
        except Exception as e:
            log.write("ERR useexec checkr %r\n" % (e,))
        return False


class DtorBP(gdb.Breakpoint):
    def stop(self):
        try:
            node = _reg("rdi")
            if node:
                nid = rd(node, "<I")
                if nid in (1, 17, 40, 49, 51):
                    log.write("=== %s USEEXEC_DTOR node=0x%x node_id=%d group=%d\n"
                              % (ts(), node, nid, rd(node + 0x98, "<H")))
        except Exception as e:
            log.write("ERR useexec dtor %r\n" % (e,))
        return False


class ForceMoveBP(gdb.Breakpoint):
    # CNWSCreature::ForceMoveToPoint(CNWSForcedAction*) entry.
    def stop(self):
        try:
            thisp = _reg("rdi")
            if thisp == target() and thisp:
                log.write("=== %s USEEXEC_FORCEMOVE creature=0x%x forced=0x%x\n"
                          % (ts(), thisp, _reg("rsi")))
        except Exception as e:
            log.write("ERR useexec forcemove %r\n" % (e,))
        return False


class MoveForcedBranchBP(gdb.Breakpoint):
    # AIActionMoveToPoint +0x232: the `new CNWSForcedAction` site --
    # entry to the client-object (PC) forced-action branch.
    def stop(self):
        try:
            if _reg("r12") == target() or _reg("r14") == target():
                log.write("=== %s USEEXEC_MOVEBRANCH r12=0x%x r14=0x%x r15=0x%x\n"
                          % (ts(), _reg("r12"), _reg("r14"), _reg("r15")))
        except Exception as e:
            log.write("ERR useexec movebranch %r\n" % (e,))
        return False


class QWatchBP(gdb.Breakpoint):
    # CNWSCreature::UpdateActionQueue entry, our creature only;
    # logs queue count + current action only when either changes.
    def stop(self):
        try:
            thisp = _reg("rdi")
            if thisp == target() and thisp:
                lst = rd(thisp + 0x100, "<Q")
                count = rd(lst + 0x10, "<I") if lst else -1
                cur = rd(thisp + 0x90, "<H")
                key = (count, cur)
                if key != STATE["q_last"]:
                    STATE["q_last"] = key
                    log.write("=== %s USEEXEC_Q creature=0x%x count=%d cur_action=%d\n"
                              % (ts(), thisp, count, cur))
        except Exception as e:
            log.write("ERR useexec q %r\n" % (e,))
        return False


FN_USE = "_ZN10CNWSObject17AIActionUseObjectEP20CNWSObjectActionNode"
SPECS = [
    (UseAddBP, "_ZN10CNWSObject18AddUseObjectActionEj", "ADD"),
    (AddActionBP, "_ZN10CNWSObject9AddActionEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_", "AQADD"),
    (UseExecBP, FN_USE, "EXEC"),
    (RangeBP, "*(%s + 0x5c7)" % FN_USE, "RANGE"),
    (NoRangeBP, "*(%s + 0xae7)" % FN_USE, "NORANGE"),
    (DelaySetBP, "*(%s + 0x60b)" % FN_USE, "DELAYSET"),
    (FrontBP, "_ZN10CNWSObject16AddActionToFrontEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_", "FRONT"),
    (MoveAddBP, "_ZN12CNWSCreature27AddMoveToPointActionToFrontEt6Vectorjjiffiiiiii", "MOVEADD"),
    (MoveExecBP, "_ZN12CNWSCreature19AIActionMoveToPointEP20CNWSObjectActionNode", "MOVEEXEC"),
    (CheckBP, "_ZN12CNWSCreature24AIActionCheckMoveToPointEP20CNWSObjectActionNode", "CHECK"),
    (CheckRBP, "_ZN12CNWSCreature30AIActionCheckMoveToPointRadiusEP20CNWSObjectActionNode", "CHECKR"),
    (DtorBP, "_ZN20CNWSObjectActionNodeD1Ev", "DTOR"),
    (QWatchBP, "_ZN12CNWSCreature17UpdateActionQueueEv", "Q"),
    (ForceMoveBP, "_ZN12CNWSCreature16ForceMoveToPointEP16CNWSForcedAction", "FORCEMOVE"),
    (MoveForcedBranchBP, "*(%s + 0x232)" % "_ZN12CNWSCreature19AIActionMoveToPointEP20CNWSObjectActionNode", "MOVEBRANCH"),
]

for cls, spec, name in SPECS:
    try:
        EXEC_BPS.append(cls(spec))
        log.write("### armed use_exec %s at %s\n" % (name, spec))
    except Exception as e:
        log.write("### FAILED use_exec %s (%s): %r\n" % (name, spec, e))

log.write("### use_exec trace armed %s\n" % ts())


def dump_actionq():
    try:
        tgt = int(open(TARGETPATH).read().strip(), 16)
    except Exception as e:
        log.write("=== %s AQDUMP no target file: %r\n" % (ts(), e))
        return
    try:
        objtype = rd(tgt + 0x0C, "<B")
        curact = rd(tgt + 0x90, "<H")
        curnode = rd(tgt + 0x238, "<Q")
        grpa = rd(tgt + 0xC4, "<I")
        grpb = rd(tgt + 0xC8, "<I")
        ailv = rd(tgt + 0x7C, "<I")
        fec = rd(tgt + 0xEC, "<I")
        log.write("=== %s AQDUMP creature=0x%x objtype=%d ai_level=%d cur_action=%d cur_node=0x%x grp=%d/%d f_ec=%d\n"
                  % (ts(), tgt, objtype, ailv, curact, curnode, grpa, grpb, fec))
        lst = rd(tgt + 0x100, "<Q")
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


def use_exec_off():
    for bp in list(EXEC_BPS):
        try:
            bp.delete()
        except Exception as e:
            log.write("ERR use_exec_off %r\n" % (e,))
    EXEC_BPS[:] = []
    log.write("### use_exec trace OFF %s\n" % ts())
