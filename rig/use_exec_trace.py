# gdb Use-executor trace -- P1 gui parity, LANE 3 (2026-12-07, Saskia).
# Sourced into the LIVE tap session via the gdb.in FIFO (one line:
#   source /home/saskia/tapwork/use_exec_trace.py
# followed by `continue`; the server is stopped only while gdb is at
# the prompt, seconds). ALL breakpoints are NEVER-STOPPING traces,
# filtered to the pinned probe creature (see identity pinning below).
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
# Log tags (all prefixed USEEXEC_): ADD (AddUseObjectAction, pins
# identity on first hit), ADD_FOREIGN (another creature's Use; never
# re-pins), AQADD (AddAction tail, id 40 only), EXEC (AIActionUseObject
# entry, p0 checked against the pinned oid; EXEC_MISMATCH otherwise),
# RANGE (GetIsInUseRange result, eax at +0x5c7), NORANGE (+0xae7
# entry), DELAYSET (+0x60b, in-range timer set), FRONT
# (AddActionToFront for our creature), MOVEADD
# (AddMoveToPointActionToFront), MOVEEXEC (AIActionMoveToPoint
# entry), CHECK (AIActionCheckMoveToPoint entry), CHECKR
# (AIActionCheckMoveToPointRadius entry), DTOR (action-node
# destructor for a node recorded at EXEC/MOVEEXEC/CHECK/CHECKR;
# DTOR_UNBOUND for any other node -- census, never attributed),
# Q (UpdateActionQueue watcher: count / cur_action / head / cur_node,
# logged only on change, our creature only).
# Disarm with `python use_exec_off()` + `continue` via the FIFO.
# Re-pin deliberately with `python use_exec_pin(0x<creature>, 0x<oid>)`.
# dump_actionq() is the same hardened queue dump as rig/use_qdump.py
# (kept standalone in both files: each is sourced alone via the FIFO)
# and reads the creature pointer from dump_target.txt; when identity
# is pinned the file pointer must match the pin or the dump refuses.
#
# Hardened for #381: identity pinned creature+oid (foreign ADD never
# re-pins, EXEC p0 bound, state cleared on off), armed N/M verdict
# with NOT-ARMED naming failures (pending counts as failed), offset
# breakpoints refused on NWN_USE_BUILD_ID mismatch and the live
# build_id logged either way, unreadable registers return None and
# are counted (never mint 0), DTOR bound to recorded nodes, Q keyed
# on head/cur node identity with NULL-list named, dump target
# validated (pointer shape, creature objtype, pin/freshness token)
# with truncation/cycle/partial flags and typed param rendering,
# safe capped logging (NWN_USE_LOG / NWN_USE_LOG_MAX /
# NWN_USE_TARGET override) that can never raise out of stop(),
# session id on every line, re-source guard deleting the prior set.
import gdb
import os
import struct
import time

LOGPATH = os.environ.get("NWN_USE_LOG",
                         "/home/saskia/tapwork/capture_cast.log")
TARGETPATH = os.environ.get("NWN_USE_TARGET",
                            "/home/saskia/tapwork/dump_target.txt")
try:
    LOG_MAX = int(os.environ.get("NWN_USE_LOG_MAX", "67108864"))
except ValueError:
    LOG_MAX = 67108864
EXPECTED_BUILD_ID = os.environ.get("NWN_USE_BUILD_ID") or None
SESSION = "%x-%d" % (int(time.time()), os.getpid())
_RIG_TAG = "use_exec_trace"


class _NullLog(object):
    def write(self, s):
        return len(s)

    def close(self):
        pass


def _open_log(path):
    try:
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        return open(path, "a", buffering=1)
    except Exception as e:
        try:
            gdb.write("### use rig log open FAILED %s: %r (continuing "
                      "without log)\n" % (path, e))
        except Exception:
            pass
        return _NullLog()


log = _open_log(LOGPATH)
try:
    _log_bytes = os.path.getsize(LOGPATH)
except Exception:
    _log_bytes = 0
_log_capped = False
_log_broken = False

# Re-source guard: registry on the gdb module, so sourcing twice into
# one session deletes the prior breakpoint set (and closes its log)
# instead of orphaning duplicates that keep logging / re-pinning.
_registry = getattr(gdb, "_use_rig_registry", None)
if _registry is None:
    _registry = {}
    gdb._use_rig_registry = _registry
_prior = _registry.pop(_RIG_TAG, None)
if _prior:
    for _bp in _prior.get("bps", []):
        try:
            _bp.delete()
        except Exception:
            pass
    try:
        if _prior.get("log") is not log:
            _prior["log"].close()
    except Exception:
        pass

EXEC_BPS = []
ARMED = []
FAILED = []
STATE = {"target": 0, "target_oid": None, "q_last": None,
         "unreadable": 0, "nodes": set(), "groups": set()}


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def safe_log(msg):
    """Write one session-stamped log line; NEVER raise. A log failure
    inside stop() would propagate into gdb and can stop the live
    server this rig promises never to stop."""
    global _log_bytes, _log_capped, _log_broken
    if _log_capped or _log_broken:
        return
    line = "[session=%s] %s" % (SESSION, msg)
    try:
        if _log_bytes + len(line) > LOG_MAX:
            _log_capped = True
            try:
                log.write("[session=%s] ### log-cap reached cap=%d "
                          "bytes=%d; further use-rig lines dropped\n"
                          % (SESSION, LOG_MAX, _log_bytes))
            except Exception:
                pass
            return
        log.write(line)
        _log_bytes += len(line)
    except Exception:
        _log_broken = True
        try:
            gdb.write("### use rig log write FAILED; logging disabled, "
                      "server continues\n")
        except Exception:
            pass


def _reg(name):
    """Register value, or None when unreadable. Never mint 0: an
    unreadable register conflated with a real 0 matched the
    unlearned target and logged hits for no creature (#381)."""
    try:
        return int(gdb.selected_frame().read_register(name))
    except Exception:
        STATE["unreadable"] += 1
        return None


_RD_FMTS = ("<B", "<H", "<I", "<Q", "<b", "<h", "<i", "<q", "<f")


def rd(addr, fmt):
    if fmt not in _RD_FMTS:
        raise ValueError("rd fmt %r not whitelisted" % (fmt,))
    if not isinstance(addr, int) or addr <= 0 or addr >= (1 << 47):
        raise ValueError("rd addr %r out of range" % (addr,))
    inf = gdb.selected_inferior()
    size = struct.calcsize(fmt)
    raw = bytes(inf.read_memory(addr, size))
    return struct.unpack(fmt, raw)[0]


def target():
    return STATE["target"]


def _pin(creature, oid, why):
    STATE["target"] = creature
    STATE["target_oid"] = oid
    STATE["q_last"] = None
    STATE["nodes"] = set()
    STATE["groups"] = set()
    safe_log("=== %s USEEXEC_PIN creature=0x%x target_oid=%s why=%s\n"
             % (ts(), creature,
                ("0x%08x" % oid) if oid is not None else "none", why))


def use_exec_pin(creature, oid=None):
    """Deliberate operator re-pin: the only way identity moves after
    the first ADD. Resets the Q watcher and recorded-node set."""
    _pin(int(creature), None if oid is None else int(oid) & 0xFFFFFFFF,
         "operator")


def _is_target(thisp):
    return bool(thisp) and thisp == STATE["target"]


def _record_node(node):
    if node:
        STATE["nodes"].add(node)
        try:
            STATE["groups"].add(rd(node + 0x98, "<H"))
        except Exception:
            pass


class UseAddBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            esi = _reg("esi")
            if thisp is None or esi is None:
                safe_log("ERR useexec add unreadable-register "
                         "unreadable=%d\n" % STATE["unreadable"])
                return False
            tgt = esi & 0xFFFFFFFF
            if not STATE["target"]:
                _pin(thisp, tgt, "first-add")
                safe_log("=== %s USEEXEC_ADD creature=0x%x "
                         "target=0x%08x pinned=1\n" % (ts(), thisp, tgt))
            elif thisp == STATE["target"] and tgt == STATE["target_oid"]:
                safe_log("=== %s USEEXEC_ADD creature=0x%x "
                         "target=0x%08x pinned=1\n" % (ts(), thisp, tgt))
            else:
                # Foreign creature, or our creature aiming at a new
                # oid: named, never silently re-pinned (#381).
                safe_log("=== %s USEEXEC_ADD_FOREIGN creature=0x%x "
                         "target=0x%08x pinned_creature=0x%x "
                         "pinned_oid=%s (not re-pinned; use "
                         "use_exec_pin to move)\n"
                         % (ts(), thisp, tgt, STATE["target"],
                            ("0x%08x" % STATE["target_oid"])
                            if STATE["target_oid"] is not None else "none"))
        except Exception as e:
            safe_log("ERR useexec add %r\n" % (e,))
        return False


class AddActionBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            esi = _reg("esi")
            if thisp is None or esi is None:
                return False
            act = esi & 0xFFFFFFFF
            if act == 40 and _is_target(thisp):
                edx = _reg("edx")
                # group is the t (u16) arg of AddAction(j,t,j,...)
                grp = (edx & 0xFFFF) if edx is not None else -1
                if grp >= 0:
                    STATE["groups"].add(grp)
                safe_log("=== %s USEEXEC_AQADD action=40 creature=0x%x "
                         "group=%d\n" % (ts(), thisp, grp))
        except Exception as e:
            safe_log("ERR useexec aqadd %r\n" % (e,))
        return False


class UseExecBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if _is_target(thisp):
                node = _reg("rsi")
                if not node:
                    safe_log("ERR useexec exec unreadable-node\n")
                    return False
                p0 = rd(node + 0x38, "<I")
                p1 = rd(node + 0x40, "<I")
                p2 = rd(node + 0x48, "<I")
                _record_node(node)
                if (STATE["target_oid"] is not None
                        and p0 != STATE["target_oid"]):
                    safe_log("=== %s USEEXEC_EXEC_MISMATCH creature=0x%x "
                             "node=0x%x p0=0x%08x pinned_oid=0x%08x "
                             "p1=%d p2=%d (not the pinned Use)\n"
                             % (ts(), thisp, node, p0,
                                STATE["target_oid"], p1, p2))
                else:
                    safe_log("=== %s USEEXEC_EXEC creature=0x%x node=0x%x "
                             "p0=0x%08x p1=%d p2=%d\n"
                             % (ts(), thisp, node, p0, p1, p2))
        except Exception as e:
            safe_log("ERR useexec exec %r\n" % (e,))
        return False


class _OffsetBP(gdb.Breakpoint):
    # r14 = creature, r12 = node at the AIActionUseObject offsets
    # (desk-pinned; arm verdict logs build_id, and a
    # NWN_USE_BUILD_ID mismatch refuses these breakpoints).
    TAG = "OFFSET"
    WITH_NODE = False
    WITH_EAX = False

    def stop(self):
        try:
            r14 = _reg("r14")
            if _is_target(r14):
                extra = ""
                if self.WITH_EAX:
                    rax = _reg("rax")
                    extra = " in_range=%s" % (
                        (rax & 0xFFFFFFFF) if rax is not None
                        else "unreadable")
                if self.WITH_NODE:
                    r12 = _reg("r12")
                    extra += " node=%s" % (
                        ("0x%x" % r12) if r12 else "unreadable")
                    _record_node(r12)
                safe_log("=== %s USEEXEC_%s creature=0x%x%s\n"
                         % (ts(), self.TAG, r14, extra))
        except Exception as e:
            safe_log("ERR useexec %s %r\n" % (self.TAG.lower(), e))
        return False


class RangeBP(_OffsetBP):
    # AIActionUseObject +0x5c7: eax = GetIsInUseRange result.
    TAG = "RANGE"
    WITH_EAX = True


class NoRangeBP(_OffsetBP):
    # AIActionUseObject +0xae7: not-in-range conversion branch.
    TAG = "NORANGE"
    WITH_NODE = True


class DelaySetBP(_OffsetBP):
    # AIActionUseObject +0x60b: in-range path sets p2=1, p1=now+500.
    TAG = "DELAYSET"
    WITH_NODE = True


class FrontBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if _is_target(thisp):
                esi = _reg("esi")
                edx = _reg("edx")
                act = (esi & 0xFFFFFFFF) if esi is not None else -1
                grp = (edx & 0xFFFF) if edx is not None else -1
                if grp >= 0:
                    STATE["groups"].add(grp)
                safe_log("=== %s USEEXEC_FRONT creature=0x%x action=%d "
                         "group=%d\n" % (ts(), thisp, act, grp))
        except Exception as e:
            safe_log("ERR useexec front %r\n" % (e,))
        return False


class MoveAddBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            if _is_target(thisp):
                esi = _reg("esi")
                # group is the t (u16) arg of
                # AddMoveToPointActionToFront(t,Vector,...)
                grp = (esi & 0xFFFF) if esi is not None else -1
                if grp >= 0:
                    STATE["groups"].add(grp)
                safe_log("=== %s USEEXEC_MOVEADD creature=0x%x group=%d\n"
                         % (ts(), thisp, grp))
        except Exception as e:
            safe_log("ERR useexec moveadd %r\n" % (e,))
        return False


class _NodeExecBP(gdb.Breakpoint):
    TAG = "NODEEXEC"
    EXPECTED_ID = None

    def stop(self):
        try:
            thisp = _reg("rdi")
            if _is_target(thisp):
                node = _reg("rsi")
                nid = rd(node, "<I") if node else None
                _record_node(node)
                mismatch = (self.EXPECTED_ID is not None
                            and nid != self.EXPECTED_ID)
                safe_log("=== %s USEEXEC_%s creature=0x%x node=%s "
                         "node_id=%s expected_id=%s%s\n"
                         % (ts(), self.TAG, thisp,
                            ("0x%x" % node) if node else "unreadable",
                            nid, self.EXPECTED_ID,
                            " ID-MISMATCH" if mismatch else ""))
        except Exception as e:
            safe_log("ERR useexec %s %r\n" % (self.TAG.lower(), e))
        return False


class MoveExecBP(_NodeExecBP):
    TAG = "MOVEEXEC"
    EXPECTED_ID = 1


class CheckBP(_NodeExecBP):
    TAG = "CHECK"
    EXPECTED_ID = 17


class CheckRBP(_NodeExecBP):
    TAG = "CHECKR"
    EXPECTED_ID = 49


class DtorBP(gdb.Breakpoint):
    def stop(self):
        try:
            node = _reg("rdi")
            if node:
                nid = rd(node, "<I")
                if nid in (1, 17, 40, 49, 51):
                    grp = rd(node + 0x98, "<H")
                    if node in STATE["nodes"]:
                        safe_log("=== %s USEEXEC_DTOR node=0x%x "
                                 "node_id=%d group=%d bound=recorded-node\n"
                                 % (ts(), node, nid, grp))
                    else:
                        # World-wide census only: never attributed to
                        # the probe sequence (#381).
                        safe_log("=== %s USEEXEC_DTOR_UNBOUND node=0x%x "
                                 "node_id=%d group=%d "
                                 "pinned_creature=0x%x (census, not "
                                 "attributed)\n"
                                 % (ts(), node, nid, grp,
                                    STATE["target"]))
        except Exception as e:
            safe_log("ERR useexec dtor %r\n" % (e,))
        return False


class ForceMoveBP(gdb.Breakpoint):
    # CNWSCreature::ForceMoveToPoint(CNWSForcedAction*) entry.
    def stop(self):
        try:
            thisp = _reg("rdi")
            if _is_target(thisp):
                rsi = _reg("rsi")
                safe_log("=== %s USEEXEC_FORCEMOVE creature=0x%x "
                         "forced=%s\n"
                         % (ts(), thisp,
                            ("0x%x" % rsi) if rsi else "unreadable"))
        except Exception as e:
            safe_log("ERR useexec forcemove %r\n" % (e,))
        return False


class MoveForcedBranchBP(gdb.Breakpoint):
    # AIActionMoveToPoint +0x232: the `new CNWSForcedAction` site --
    # entry to the client-object (PC) forced-action branch.
    def stop(self):
        try:
            if not STATE["target"]:
                return False
            r12 = _reg("r12")
            r14 = _reg("r14")
            if _is_target(r12) or _is_target(r14):
                r15 = _reg("r15")
                safe_log("=== %s USEEXEC_MOVEBRANCH r12=%s r14=%s "
                         "r15=%s\n"
                         % (ts(),
                            ("0x%x" % r12) if r12 is not None
                            else "unreadable",
                            ("0x%x" % r14) if r14 is not None
                            else "unreadable",
                            ("0x%x" % r15) if r15 is not None
                            else "unreadable"))
        except Exception as e:
            safe_log("ERR useexec movebranch %r\n" % (e,))
        return False


class QWatchBP(gdb.Breakpoint):
    # CNWSCreature::UpdateActionQueue entry, our creature only.
    # Keyed on (count, cur_action, head listnode, cur_node) so a
    # node-for-node queue swap at the same count still logs (#381);
    # NULL list is its own named state, never count=-1.
    def stop(self):
        try:
            thisp = _reg("rdi")
            if _is_target(thisp):
                lst = rd(thisp + 0x100, "<Q")
                cur = rd(thisp + 0x90, "<H")
                curnode = rd(thisp + 0x238, "<Q")
                if not lst:
                    key = ("NULL", cur, 0, curnode)
                    if key != STATE["q_last"]:
                        STATE["q_last"] = key
                        safe_log("=== %s USEEXEC_Q creature=0x%x "
                                 "queue=NULL cur_action=%d "
                                 "cur_node=0x%x\n"
                                 % (ts(), thisp, cur, curnode))
                    return False
                count = rd(lst + 0x10, "<I")
                head = rd(lst, "<Q")
                key = (count, cur, head, curnode)
                if key != STATE["q_last"]:
                    STATE["q_last"] = key
                    safe_log("=== %s USEEXEC_Q creature=0x%x count=%d "
                             "cur_action=%d head=0x%x cur_node=0x%x\n"
                             % (ts(), thisp, count, cur, head, curnode))
        except Exception as e:
            safe_log("ERR useexec q %r\n" % (e,))
        return False


def _build_id():
    try:
        for obj in gdb.objfiles():
            bid = getattr(obj, "build_id", None)
            if bid:
                return str(bid)
    except Exception:
        pass
    return "unknown"


FN_USE = "_ZN10CNWSObject17AIActionUseObjectEP20CNWSObjectActionNode"
FN_MOVE = "_ZN12CNWSCreature19AIActionMoveToPointEP20CNWSObjectActionNode"
# (class, spec, name, is_offset_bp)
SPECS = [
    (UseAddBP, "_ZN10CNWSObject18AddUseObjectActionEj", "ADD", False),
    (AddActionBP, "_ZN10CNWSObject9AddActionEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_", "AQADD", False),
    (UseExecBP, FN_USE, "EXEC", False),
    (RangeBP, "*(%s + 0x5c7)" % FN_USE, "RANGE", True),
    (NoRangeBP, "*(%s + 0xae7)" % FN_USE, "NORANGE", True),
    (DelaySetBP, "*(%s + 0x60b)" % FN_USE, "DELAYSET", True),
    (FrontBP, "_ZN10CNWSObject16AddActionToFrontEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_", "FRONT", False),
    (MoveAddBP, "_ZN12CNWSCreature27AddMoveToPointActionToFrontEt6Vectorjjiffiiiiii", "MOVEADD", False),
    (MoveExecBP, FN_MOVE, "MOVEEXEC", False),
    (CheckBP, "_ZN12CNWSCreature24AIActionCheckMoveToPointEP20CNWSObjectActionNode", "CHECK", False),
    (CheckRBP, "_ZN12CNWSCreature30AIActionCheckMoveToPointRadiusEP20CNWSObjectActionNode", "CHECKR", False),
    (DtorBP, "_ZN20CNWSObjectActionNodeD1Ev", "DTOR", False),
    (QWatchBP, "_ZN12CNWSCreature17UpdateActionQueueEv", "Q", False),
    (ForceMoveBP, "_ZN12CNWSCreature16ForceMoveToPointEP16CNWSForcedAction", "FORCEMOVE", False),
    (MoveForcedBranchBP, "*(%s + 0x232)" % FN_MOVE, "MOVEBRANCH", True),
]

BUILD_ID = _build_id()
_build_ok = EXPECTED_BUILD_ID is None or EXPECTED_BUILD_ID == BUILD_ID
for cls, spec, name, is_offset in SPECS:
    try:
        if is_offset and not _build_ok:
            raise RuntimeError(
                "build-id-mismatch expected=%s live=%s; offset BP "
                "refused" % (EXPECTED_BUILD_ID, BUILD_ID))
        bp = cls(spec)
        if getattr(bp, "pending", False):
            try:
                bp.delete()
            except Exception:
                pass
            raise RuntimeError("breakpoint pending/unresolved")
        EXEC_BPS.append(bp)
        ARMED.append(name)
        safe_log("### armed use_exec %s at %s\n"
                 % (name, getattr(bp, "location", spec)))
    except Exception as e:
        FAILED.append(name)
        safe_log("### FAILED use_exec %s (%s): %r\n" % (name, spec, e))

_verdict = "ARMED" if not FAILED and ARMED else "NOT-ARMED"
safe_log("### use_exec trace armed %d/%d failed=%s verdict=%s "
         "build_id=%s expected_build_id=%s log_cap=%d %s\n"
         % (len(ARMED), len(SPECS), FAILED, _verdict, BUILD_ID,
            EXPECTED_BUILD_ID, LOG_MAX, ts()))
_registry[_RIG_TAG] = {"bps": EXEC_BPS, "log": log}


def _parse_target_file():
    """dump_target.txt: '<hex ptr> [oid=0x..] [session=..]'. Returns
    (ptr, tokens) or raises ValueError with the refusal reason."""
    with open(TARGETPATH) as f:
        parts = f.read().split()
    if not parts:
        raise ValueError("empty target file")
    try:
        ptr = int(parts[0], 16)
    except ValueError:
        raise ValueError("target %r is not hex" % parts[0])
    tokens = {}
    for part in parts[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            tokens[k] = v
    if ptr <= 0 or ptr >= (1 << 47) or ptr & 0x7:
        raise ValueError("target 0x%x not a plausible aligned "
                         "creature pointer" % ptr)
    return ptr, tokens


def dump_actionq():
    try:
        tgt, tokens = _parse_target_file()
    except Exception as e:
        safe_log("=== %s AQDUMP refused: %r\n" % (ts(), e))
        return
    # Freshness/identity binding: a pinned identity or an explicit
    # oid/session token must agree with the file, or this is a stale
    # pointer from a previous session/creature (#381).
    if STATE["target"] and tgt != STATE["target"]:
        safe_log("=== %s AQDUMP refused: pin-mismatch file=0x%x "
                 "pinned_creature=0x%x (stale dump_target.txt?)\n"
                 % (ts(), tgt, STATE["target"]))
        return
    if "session" in tokens and tokens["session"] != SESSION:
        safe_log("=== %s AQDUMP refused: session-mismatch file=%s "
                 "live=%s (stale dump_target.txt)\n"
                 % (ts(), tokens["session"], SESSION))
        return
    if "oid" in tokens and STATE["target_oid"] is not None:
        try:
            file_oid = int(tokens["oid"], 16)
        except ValueError:
            file_oid = None
        if file_oid != STATE["target_oid"]:
            safe_log("=== %s AQDUMP refused: oid-mismatch file=%s "
                     "pinned_oid=0x%08x\n"
                     % (ts(), tokens["oid"], STATE["target_oid"]))
            return
    freshness = ("pinned" if STATE["target"] else
                 "token" if tokens else "unverified-no-pin")
    walked = 0
    count = None
    flags = []
    try:
        objtype = rd(tgt + 0x0C, "<B")
        if objtype != 5:
            safe_log("=== %s AQDUMP refused: creature=0x%x objtype=%d "
                     "!= 5 (creature); stale/reused address?\n"
                     % (ts(), tgt, objtype))
            return
        curact = rd(tgt + 0x90, "<H")
        curnode = rd(tgt + 0x238, "<Q")
        grpa = rd(tgt + 0xC4, "<I")
        grpb = rd(tgt + 0xC8, "<I")
        ailv = rd(tgt + 0x7C, "<I")
        fec = rd(tgt + 0xEC, "<I")
        safe_log("=== %s AQDUMP creature=0x%x objtype=%d ai_level=%d "
                 "cur_action=%d cur_node=0x%x grp=%d/%d f_ec=%d "
                 "freshness=%s\n"
                 % (ts(), tgt, objtype, ailv, curact, curnode, grpa,
                    grpb, fec, freshness))
        lst = rd(tgt + 0x100, "<Q")
        if not lst:
            safe_log("=== %s AQDUMP queue list pointer is NULL "
                     "verdict=PARTIAL flags=null-list\n" % ts())
            return
        count = rd(lst + 0x10, "<I")
        if count > 100000:
            flags.append("count-implausible")
        safe_log("=== %s AQDUMP queue list=0x%x count=%d\n"
                 % (ts(), lst, count))
        node = rd(lst, "<Q")
        visited = set()
        while node:
            if node in visited:
                flags.append("cycle")
                safe_log("=== %s AQDUMP cycle at listnode 0x%x; "
                         "walk stopped\n" % (ts(), node))
                break
            if walked >= 64:
                flags.append("truncated")
                safe_log("=== %s AQDUMP truncated at 64 list nodes; "
                         "more remain (next=0x%x)\n" % (ts(), node))
                break
            visited.add(node)
            data = rd(node + 0x10, "<Q")
            if not data:
                flags.append("null-data")
                safe_log("=== %s AQDUMP listnode 0x%x has NULL data\n"
                         % (ts(), node))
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
                    fval = struct.unpack(
                        "<f", struct.pack("<I", pval & 0xFFFFFFFF))[0]
                    parts.append("p%d:t2=%.3f" % (i, fval))
                else:
                    # Params are 32-bit slots: render signed + unsigned
                    # low-32, never a sign-extended u64 (#381).
                    lo = pval & 0xFFFFFFFF
                    signed = lo - (1 << 32) if lo >= (1 << 31) else lo
                    parts.append("p%d:t%d=%d/u%d(0x%08x)"
                                 % (i, ptype, signed, lo, lo))
            if nparam > 12:
                parts.append("params_truncated=%d-of-%d" % (12, nparam))
                if "params-truncated" not in flags:
                    flags.append("params-truncated")
            safe_log("=== %s AQDUMP node 0x%x action=%d group=%d "
                     "nparam=%d intr=%d %s\n"
                     % (ts(), data, act, grp, nparam, intr,
                        " ".join(parts)))
            node = rd(node, "<Q")
            walked += 1
    except Exception as e:
        flags.append("partial-error")
        safe_log("=== %s AQDUMP partial-dump error after walked=%d: "
                 "%r\n" % (ts(), walked, e))
    if count is not None and walked != count and not flags:
        flags.append("count-mismatch")
    verdict = "COMPLETE" if not flags else "PARTIAL"
    safe_log("=== %s AQDUMP walked %d list nodes count=%s walked=%d "
             "verdict=%s flags=%s\n"
             % (ts(), walked, count, walked, verdict,
                ",".join(flags) if flags else "none"))


def use_exec_off():
    remaining = []
    for bp in list(EXEC_BPS):
        try:
            bp.delete()
        except Exception as e:
            remaining.append(bp)
            safe_log("ERR use_exec_off delete failed %r\n" % (e,))
    EXEC_BPS[:] = remaining
    if remaining:
        safe_log("### use_exec trace NOT-OFF remaining=%d %s\n"
                 % (len(remaining), ts()))
        return
    STATE["target"] = 0
    STATE["target_oid"] = None
    STATE["q_last"] = None
    STATE["nodes"] = set()
    STATE["groups"] = set()
    _registry.pop(_RIG_TAG, None)
    safe_log("### use_exec trace OFF %s\n" % ts())
