# gdb Use queue-dump rig -- P1 gui parity, Use executes-or-queues split (2026-12-07, Saskia).
# Sourced into the LIVE tap session via the gdb.in FIFO (one line:
#   source /home/saskia/tapwork/use_qdump.py
# followed by `continue`; the server is stopped only while gdb is at
# the prompt, seconds). Two pieces:
#   1. USEADD -- a NEVER-STOPPING trace breakpoint on
#      CNWSObject::AddUseObjectAction (0x571d40, nm symbol, resolved
#      from the (6, 0x0B) case at 0x6661f0 this session). The first
#      hit pins the probe identity (creature pointer + target oid);
#      later hits from another creature/oid log USEADD_FOREIGN and
#      never re-pin. AQADD40 is bound to the pinned creature
#      (AQADD40_UNBOUND otherwise). Desk pins this session:
#      AddUseObjectAction calls AddAction(40, group 0xffff,
#      3 params, p0 = target oid) and returns 0 without queueing when
#      creature+0xec == 0; the Use action id is 40 (0x28).
#   2. dump_actionq() -- same hardened queue dump as
#      rig/use_exec_trace.py (kept standalone in both files: each is
#      sourced alone via the FIFO; layout pinned 11:05 CT: queue
#      head CNWSObject+0x100, node 0xa0 bytes, +0x00 action id,
#      +0x04+4i param type, +0x38+8i param value, +0x98 group,
#      +0x9a param count, +0x9c interruptable; creature +0x0c
#      objtype (5 = creature), +0x90 cur_action, +0x238 cur_node,
#      +0xc4/+0xc8 groups, +0x7c AI level).
#      Reads the creature pointer from dump_target.txt
#      ('<hex ptr> [oid=0x..] [session=..]'); when identity is
#      pinned the file pointer must match the pin or the dump
#      refuses as stale. A Use node shows action=40; present at
#      +5 s and +25 s means the node sits unexecuted (executor gap,
#      reading (a)); gone with no walk means it completed/removed
#      silently (reading (b)).
# Disarm with `python use_off()` + `continue` via the FIFO.
# Re-pin deliberately with `python use_pin(0x<creature>, 0x<oid>)`.
#
# Hardened for #381: identity pinned creature+oid (foreign ADD never
# re-pins, AQADD40 bound, state cleared on off), armed N/M verdict
# with NOT-ARMED naming failures (pending counts as failed),
# unreadable registers return None and are counted (never mint 0),
# dump target validated (pointer shape, creature objtype,
# pin/freshness token) with truncation/cycle/partial flags and
# typed param rendering, safe capped logging (NWN_USE_LOG /
# NWN_USE_LOG_MAX / NWN_USE_TARGET override) that can never raise
# out of stop(), session id on every line, re-source guard deleting
# the prior set.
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
SESSION = "%x-%d" % (int(time.time()), os.getpid())
_RIG_TAG = "use_qdump"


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

USE_BPS = []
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
    safe_log("=== %s USE_PIN creature=0x%x target_oid=%s why=%s\n"
             % (ts(), creature,
                ("0x%08x" % oid) if oid is not None else "none", why))


def use_pin(creature, oid=None):
    """Deliberate operator re-pin: the only way identity moves after
    the first ADD. Resets the Q watcher and recorded-node set."""
    _pin(int(creature), None if oid is None else int(oid) & 0xFFFFFFFF,
         "operator")



def _is_target(thisp):
    return bool(thisp) and thisp == STATE["target"]


class UseAddBP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            esi = _reg("esi")
            if thisp is None or esi is None:
                safe_log("ERR useadd unreadable-register "
                         "unreadable=%d\n" % STATE["unreadable"])
                return False
            tgt = esi & 0xFFFFFFFF
            if not STATE["target"]:
                _pin(thisp, tgt, "first-add")
                safe_log("=== %s USEADD creature=0x%x target=0x%08x "
                         "pinned=1\n" % (ts(), thisp, tgt))
            elif thisp == STATE["target"] and tgt == STATE["target_oid"]:
                safe_log("=== %s USEADD creature=0x%x target=0x%08x "
                         "pinned=1\n" % (ts(), thisp, tgt))
            else:
                safe_log("=== %s USEADD_FOREIGN creature=0x%x "
                         "target=0x%08x pinned_creature=0x%x "
                         "pinned_oid=%s (not re-pinned; use use_pin "
                         "to move)\n"
                         % (ts(), thisp, tgt, STATE["target"],
                            ("0x%08x" % STATE["target_oid"])
                            if STATE["target_oid"] is not None else "none"))
        except Exception as e:
            safe_log("ERR useadd %r\n" % (e,))
        return False


class AddAction40BP(gdb.Breakpoint):
    def stop(self):
        try:
            thisp = _reg("rdi")
            esi = _reg("esi")
            if thisp is None or esi is None:
                return False
            act = esi & 0xFFFFFFFF
            if act == 40:
                edx = _reg("edx")
                # group is the t (u16) arg of AddAction(j,t,j,...)
                grp = (edx & 0xFFFF) if edx is not None else -1
                if _is_target(thisp):
                    if grp >= 0:
                        STATE["groups"].add(grp)
                    safe_log("=== %s AQADD40 action=40 creature=0x%x "
                             "group=%d\n" % (ts(), thisp, grp))
                else:
                    safe_log("=== %s AQADD40_UNBOUND action=40 "
                             "creature=0x%x group=%d "
                             "pinned_creature=0x%x (census, not "
                             "attributed)\n"
                             % (ts(), thisp, grp, STATE["target"]))
        except Exception as e:
            safe_log("ERR aqadd40 %r\n" % (e,))
        return False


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



SPECS = [
    (UseAddBP, "_ZN10CNWSObject18AddUseObjectActionEj", "USEADD"),
    (AddAction40BP,
     "_ZN10CNWSObject9AddActionEjtjPvjS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_jS0_",
     "AQADD40"),
]

for cls, spec, name in SPECS:
    try:
        bp = cls(spec)
        if getattr(bp, "pending", False):
            try:
                bp.delete()
            except Exception:
                pass
            raise RuntimeError("breakpoint pending/unresolved")
        USE_BPS.append(bp)
        ARMED.append(name)
        safe_log("### armed use_qdump %s at %s\n"
                 % (name, getattr(bp, "location", spec)))
    except Exception as e:
        FAILED.append(name)
        safe_log("### FAILED use_qdump %s (%s): %r\n" % (name, spec, e))

_verdict = "ARMED" if not FAILED and ARMED else "NOT-ARMED"
safe_log("### use_qdump armed %d/%d failed=%s verdict=%s log_cap=%d "
         "%s -- call python dump_actionq() to dump\n"
         % (len(ARMED), len(SPECS), FAILED, _verdict, LOG_MAX, ts()))
_registry[_RIG_TAG] = {"bps": USE_BPS, "log": log}


def use_off():
    remaining = []
    for bp in list(USE_BPS):
        try:
            bp.delete()
        except Exception as e:
            remaining.append(bp)
            safe_log("ERR use_off delete failed %r\n" % (e,))
    USE_BPS[:] = remaining
    if remaining:
        safe_log("### use_qdump trace NOT-OFF remaining=%d %s\n"
                 % (len(remaining), ts()))
        return
    STATE["target"] = 0
    STATE["target_oid"] = None
    STATE["q_last"] = None
    STATE["nodes"] = set()
    STATE["groups"] = set()
    _registry.pop(_RIG_TAG, None)
    safe_log("### use_qdump trace OFF %s\n" % ts())
