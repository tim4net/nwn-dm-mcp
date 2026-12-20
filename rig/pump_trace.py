# gdb pump trace -- P1 gui parity, action-queue pump dig (2026-12-07, Saskia).
# Sourced into the LIVE tap session via the gdb.in FIFO (one line:
#   source /home/saskia/tapwork/pump_trace.py
# followed by `continue`; the server is stopped only while gdb is at
# the prompt, seconds). Adds two NEVER-STOPPING trace breakpoints by
# mangled symbol (historical file offsets 0x5837c0 / 0x46df40 are NOT
# used; the armed line logs the resolved location so a different
# nwserver build binding elsewhere is visible):
#   CNWSObject::RunActions, CNWSCreature::UpdateActionQueue
# Each hit logs ONE short line (timestamp + seq + this-pointer + hit
# counter, no backtrace) to capture_cast.log with a PUMP prefix, so
# the probe tap-delta filter skips them. Rate-limited per breakpoint
# (NWN_PUMP_RATE lines/sec, default 20; suppressed hits are counted
# and summarized) so pump lines cannot flood the shared log (#378).
# Disarm with `python pump_off()` + `continue` via the FIFO; pump_off
# reports per-breakpoint delete results and only logs OFF when every
# delete succeeded. Re-sourcing deletes the prior pair first.

import gdb
import os
import time
import binascii

# Log path/cap are env-overridable for desk tests; defaults are the
# historical tapwork paths. The log dir is created at arm time; if
# the log cannot be opened the tap still arms and continues (a
# missing log dir must never freeze the server at the gdb prompt).
LOGPATH = os.environ.get("NWN_TAP_LOG", "/home/saskia/tapwork/capture_cast.log")
try:
    LOG_MAX = int(os.environ.get("NWN_TAP_LOG_MAX", "67108864"))
except ValueError:
    LOG_MAX = 67108864
MAXDUMP = 16384
DISPATCH_MAJORS = (2, 29, 6)
_TAP_TAG = "pump_trace"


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
            gdb.write("### tap log open FAILED %s: %r (continuing "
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

# Re-source guard: the registry lives on the gdb module so sourcing
# this file twice into one gdb session deletes the prior breakpoint
# set (and closes its log handle) instead of doubling every line
# and orphaning the old set beyond pump_off/arm reach.
_registry = getattr(gdb, "_tap_family_registry", None)
if _registry is None:
    _registry = {}
    gdb._tap_family_registry = _registry
_prior = _registry.pop(_TAP_TAG, None)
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

ARMED = []
FAILED = []
BPS = []
HITS = {"dispatch_seen": 0, "dispatch_interesting": 0,
        "dispatch_gap": 0, "handler": 0}
_SEQ = [0]


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def safe_log(msg):
    """Write one log line; NEVER raise. A log failure inside a
    breakpoint stop() would propagate and freeze nwserver at the
    gdb prompt, so every write in this file goes through here.
    Past LOG_MAX bytes the log is capped (named once) instead of
    filling the disk and then triggering that same path."""
    global _log_bytes, _log_capped, _log_broken
    if _log_capped or _log_broken:
        return
    try:
        if _log_bytes + len(msg) > LOG_MAX:
            _log_capped = True
            try:
                log.write("### log-cap reached cap=%d bytes=%d; "
                          "further tap lines dropped\n"
                          % (LOG_MAX, _log_bytes))
            except Exception:
                pass
            return
        log.write(msg)
        _log_bytes += len(msg)
    except Exception:
        _log_broken = True
        try:
            gdb.write("### tap log write FAILED; tap logging "
                      "disabled, server continues\n")
        except Exception:
            pass


def next_seq():
    _SEQ[0] += 1
    return _SEQ[0]


def read_mem(addr, n):
    return bytes(gdb.selected_inferior().read_memory(addr, n))


def u64(addr):
    return int.from_bytes(read_mem(addr, 8), "little")


def u32(addr):
    return int.from_bytes(read_mem(addr, 4), "little")


def asc(b):
    return "".join(chr(c) if 32 <= c < 127 else "." for c in b)


def arm(factory, label):
    """Guarded arm: construct via factory (so classes with extra
    constructor args actually arm), verify the breakpoint resolved
    (a pending breakpoint may never bind), and record the outcome
    for the armed N/M verdict. Returns the bp or None."""
    try:
        bp = factory()
        if getattr(bp, "pending", False):
            try:
                bp.delete()
            except Exception:
                pass
            raise RuntimeError("breakpoint pending/unresolved")
        BPS.append(bp)
        ARMED.append(label)
        safe_log("### armed %s at %s\n" % (label, bp.location))
        return bp
    except Exception as e:
        FAILED.append(label)
        safe_log("### FAILED %s: %r\n" % (label, e))
        return None


def finish_arm(name, continue_after=True):
    """Emit the armed N/M verdict, register this set for the
    re-source guard, and (for attach taps) continue the inferior
    even when arming failed -- a failed tap must never leave
    nwserver stopped at the gdb prompt."""
    total = len(ARMED) + len(FAILED)
    verdict = "ARMED" if not FAILED and total else "NOT-ARMED"
    safe_log("### %s armed %d/%d failed=%s verdict=%s log_cap=%d %s\n"
             % (name, len(ARMED), total, FAILED, verdict, LOG_MAX,
                ts()))
    _registry[_TAP_TAG] = {"bps": list(BPS), "log": log}
    if continue_after:
        gdb.execute("continue")


def setup_gdb():
    gdb.execute("set pagination off")
    # Pending breakpoints may never bind and read as armed; refuse
    # them so an unresolved symbol is a named FAILED instead.
    gdb.execute("set breakpoint pending off")
    # nwserver raises SIGUSR2; a stopping signal freezes the server
    # while the tap is unattended (production tap death, Dec 6).
    gdb.execute("handle SIGUSR1 nostop noprint pass")
    gdb.execute("handle SIGUSR2 nostop noprint pass")


class ProdBP(gdb.Breakpoint):
    """Handler buffer dump. Layout pinned: buffer ptr @ this+0x38,
    buflen u32 @ this+0x40, cursor u32 @ this+0x44. Candidate
    pointers (+0x00/+0x08/+0x18) are no longer dumped: unknown
    length, and the layout question they answered is settled."""

    def __init__(self, spec, name, major):
        super(ProdBP, self).__init__(spec, gdb.BP_BREAKPOINT)
        self.tap_name = name
        self.tap_major = major

    def stop(self):
        try:
            HITS["handler"] += 1
            frame = gdb.selected_frame()
            thisp = int(frame.read_register("rdi"))
            playerp = int(frame.read_register("rsi"))
            minor = int(frame.read_register("rdx")) & 0xFF
            blen = u32(thisp + 0x40)
            cur = u32(thisp + 0x44)
            p = u64(thisp + 0x38)
            # Bind handler identity to the wire framing when the
            # buffer carries it (p + major + minor), instead of
            # assuming it from which breakpoint fired.
            major_note = "major=unverified-framing"
            if blen >= 3 and p > 0x10000:
                try:
                    head = read_mem(p, 3)
                    if head[0:1] == b"p":
                        if head[1] == self.tap_major:
                            major_note = "major=0x%02x verified" % head[1]
                        else:
                            major_note = ("major-mismatch expected=0x%02x "
                                          "observed=0x%02x minor-buf=0x%02x"
                                          % (self.tap_major, head[1],
                                             head[2]))
                except gdb.MemoryError:
                    major_note = "major=unreadable-head"
            safe_log("=== %s handler=%s seq=%d %s minor=0x%02x this=0x%x "
                     "player=0x%x buflen=%d cursor=%d hits=%d\n"
                     % (ts(), self.tap_name, next_seq(), major_note,
                        minor, thisp, playerp, blen, cur,
                        HITS["handler"]))
            if cur > blen:
                safe_log("  buf-gap cursor-past-buflen cursor=%d "
                         "buflen=%d; no dump\n" % (cur, blen))
                return False
            remaining = blen - cur
            if remaining == 0:
                safe_log("  buf@+0x38 n=0 empty; no dump\n")
                return False
            if p < 0x10000 or p > 0x7FFFFFFFFFFF:
                safe_log("  buf-gap bad-buffer-ptr ptr=0x%x; no dump\n"
                         % p)
                return False
            if self.tap_major == 0x02 or "login" in self.tap_name:
                # Login payloads carry credentials; length + framing
                # only, never the payload bytes.
                safe_log("  buf@+0x38 ptr=0x%x n=%d redacted=login "
                         "payload\n" % (p, remaining))
                return False
            n = min(remaining, MAXDUMP)
            truncated = remaining > MAXDUMP
            short = False
            try:
                data = read_mem(p + cur, n)
            except gdb.MemoryError:
                if n <= 256:
                    safe_log("  buf-gap unreadable ptr=0x%x n=%d\n"
                             % (p + cur, n))
                    return False
                try:
                    data = read_mem(p + cur, 256)
                    short = True
                except gdb.MemoryError:
                    safe_log("  buf-gap unreadable ptr=0x%x n=%d\n"
                             % (p + cur, n))
                    return False
            safe_log("  buf@+0x38 ptr=0x%x n=%d of remaining=%d%s%s "
                     "hex=%s\n"
                     % (p, len(data), remaining,
                        " truncated" if truncated else "",
                        " short-read" if short else "",
                        binascii.hexlify(data).decode()))
            safe_log("  asc@+0x38 %s\n" % asc(data[:512]))
        except Exception as e:
            safe_log("ERR %r\n" % (e,))
        return False


class DispatchBP(gdb.Breakpoint):
    """Top-level C2S dispatcher census. Args: rdi=this, esi=a1,
    rdx=buffer, ecx=length. Only framed payloads (p + major +
    minor, len>=3) mint a dispatch line; oversize/unreadable/short
    dispatches log named gap lines so census absence is never
    indistinguishable from no traffic."""

    def stop(self):
        try:
            HITS["dispatch_seen"] += 1
            frame = gdb.selected_frame()
            a1 = int(frame.read_register("rsi")) & 0xFFFFFFFF
            buf = int(frame.read_register("rdx"))
            ln = int(frame.read_register("rcx")) & 0xFFFFFFFF
            seq = next_seq()
            if HITS["dispatch_seen"] % 1000 == 0:
                safe_log("=== %s dispatch-heartbeat seen=%d "
                         "interesting=%d gap=%d handler=%d\n"
                         % (ts(), HITS["dispatch_seen"],
                            HITS["dispatch_interesting"],
                            HITS["dispatch_gap"], HITS["handler"]))
            if ln == 0 or ln > 200000:
                HITS["dispatch_gap"] += 1
                safe_log("=== %s dispatch-gap seq=%d reason=%s "
                         "a1(rsi)=%d len=%d\n"
                         % (ts(), seq,
                            "empty" if ln == 0 else "oversize", a1, ln))
                return False
            if buf <= 0x10000:
                HITS["dispatch_gap"] += 1
                safe_log("=== %s dispatch-gap seq=%d reason=bad-buf "
                         "a1(rsi)=%d len=%d buf=0x%x\n"
                         % (ts(), seq, a1, ln, buf))
                return False
            if ln < 3:
                HITS["dispatch_gap"] += 1
                safe_log("=== %s dispatch-gap seq=%d reason=short "
                         "a1(rsi)=%d len=%d\n" % (ts(), seq, a1, ln))
                return False
            try:
                head = read_mem(buf, min(ln, 48))
            except gdb.MemoryError:
                HITS["dispatch_gap"] += 1
                safe_log("=== %s dispatch-gap seq=%d reason=unreadable "
                         "a1(rsi)=%d len=%d buf=0x%x\n"
                         % (ts(), seq, a1, ln, buf))
                return False
            if head[0:1] != b"p":
                if head[0] in DISPATCH_MAJORS:
                    HITS["dispatch_gap"] += 1
                    safe_log("=== %s dispatch-unframed seq=%d "
                             "a1(rsi)=%d len=%d head=%s; not minted\n"
                             % (ts(), seq, a1, ln,
                                binascii.hexlify(head).decode()))
                return False
            if head[1] in DISPATCH_MAJORS:
                HITS["dispatch_interesting"] += 1
                safe_log("=== %s dispatch seq=%d a1(rsi)=%d len=%d "
                         "major=0x%02x minor=0x%02x head=%s\n"
                         % (ts(), seq, a1, ln, head[1], head[2],
                            binascii.hexlify(head).decode()))
        except Exception as e:
            safe_log("ERR dispatch %r\n" % (e,))
        return False


class LoadCharBP(gdb.Breakpoint):
    def stop(self):
        try:
            frame = gdb.selected_frame()
            typ = int(frame.read_register("rsi")) & 0xFF
            playerp = int(frame.read_register("rdx"))
            safe_log("=== %s loadchar seq=%d type=0x%02x player=0x%x\n"
                     % (ts(), next_seq(), typ, playerp))
        except Exception as e:
            safe_log("ERR loadchar %r\n" % (e,))
        return False



try:
    PUMP_RATE = int(os.environ.get("NWN_PUMP_RATE", "20"))
except ValueError:
    PUMP_RATE = 20


class PumpBP(gdb.Breakpoint):
    def __init__(self, spec, name):
        super(PumpBP, self).__init__(spec, gdb.BP_BREAKPOINT)
        self.tap_name = name
        self.hits = 0
        self.suppressed = 0
        self._window = 0
        self._window_count = 0

    def stop(self):
        try:
            self.hits += 1
            now = int(time.time())
            if now != self._window:
                if self.suppressed:
                    safe_log("=== %s PUMP %s suppressed=%d in prior "
                             "window hits=%d\n"
                             % (ts(), self.tap_name, self.suppressed,
                                self.hits))
                    self.suppressed = 0
                self._window = now
                self._window_count = 0
            if self._window_count >= PUMP_RATE:
                self.suppressed += 1
                return False
            self._window_count += 1
            thisp = int(gdb.selected_frame().read_register("rdi"))
            safe_log("=== %s PUMP %s seq=%d this=0x%x hits=%d\n"
                     % (ts(), self.tap_name, next_seq(), thisp,
                        self.hits))
        except Exception as e:
            safe_log("ERR pump %s %r\n" % (self.tap_name, e))
        return False


PUMP_BPS = BPS


def pump_off():
    """Delete every pump breakpoint; log OFF only when all deletes
    succeeded, retain failures for a retry, and say already-off on
    a second call instead of logging OFF again (#378)."""
    if not PUMP_BPS:
        safe_log("### pump trace already-off %s\n" % ts())
        return
    remaining = []
    for bp in list(PUMP_BPS):
        try:
            bp.delete()
            safe_log("### pump deleted %s\n" % bp.tap_name)
        except Exception as e:
            remaining.append(bp)
            safe_log("ERR pump_off %s %r\n" % (bp.tap_name, e))
    PUMP_BPS[:] = remaining
    if remaining:
        safe_log("### pump trace NOT-OFF remaining=%s %s\n"
                 % ([bp.tap_name for bp in remaining], ts()))
    else:
        safe_log("### pump trace OFF %s\n" % ts())


setup_gdb()
arm(lambda: PumpBP("_ZN10CNWSObject10RunActionsEjjm", "RunActions"),
    "pump-RunActions")
arm(lambda: PumpBP("_ZN12CNWSCreature17UpdateActionQueueEv",
                   "UpdateActionQueue"), "pump-UpdateActionQueue")
# Sourced into a live session: the operator continues via the FIFO,
# so no auto-continue here.
finish_arm("pump trace", continue_after=False)
