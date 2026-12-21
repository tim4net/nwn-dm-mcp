# gdb python tap -- COMBINED SESSION (built 2026-12-07, Saskia).
# One gdb attach, first attach on a fresh spike boot, carrying:
#   1. The tap_cast.py census: DispatchBP widened to major 0x06 and
#      the ProdBP dump of HandlePlayerToServerInputMessage buffers
#      (ground-truth wire bytes for every Input message, cast incl.).
#   2. Cast-path trace breakpoints BY SYMBOL (never raw address):
#      GetSpellUsesLeft (+ return value), ClassInfo
#      GetMemorizedSpellReadyCount (+ return value),
#      AddCastSpellActions, SendFeedbackMessage. Together these
#      classify every cast server-side: pre-gate death (none of
#      them), uses-left gate death (UsesLeft -> 0, then feedback
#      22), or queued (UsesLeft -> nonzero, AddCastSpellActions).
#      CALL/RET/feedback/addcast lines carry a shared seq + this
#      pointer (#378) so interleaved calls cannot cross-bind.
#   3. OPTIONAL Examine breakpoint session (rig/examine_breakpoints
#      .gdb), only when NWN_TAP_EXAMINE=1: its five sender
#      breakpoints STOP and wait for an operator FIFO continue, so
#      arming them unattended can freeze the server (#378).
#
# Launch (from the xps-1 host, nwserver pid from the container):
#   keep a writer on the FIFO:  setsid nohup sleep infinity \
#       > ~/tapwork/gdb.in < /dev/null &
#   setsid nohup gdb -q /home/saskia/binwork/nwserver -p <pid> \
#       -x ~/tapwork/tap_session.py > ~/tapwork/gdb.out7 2>&1 \
#       < ~/tapwork/gdb.in &
# SIGUSR1/SIGUSR2 are set nostop/pass: nwserver raises SIGUSR2 and a
# stopped signal would freeze the server while unattended.
# Hardened for #378: ProdBP arming fixed (name/major passed),
# guarded arm with armed N/M verdict, continue guaranteed, safe
# capped logging, cursor-bounded redacted dumps, dispatch gaps,
# re-source guard. Check the verdict line before trusting a capture.
# Hardened for #414: framing-keyed login redaction on every dump
# path (dispatch included), examine failure in FAILED + its bps
# registered, setup/continue failures guarded, arm-then-swap
# re-source with seq/HITS carried and RET bps retired, LOG_MAX
# clamped with the verdict cap-exempt, dump ptr/asc/minor binding,
# every dropped dispatch class gap-counted.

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
# Clamp to a sane positive range (#414): zero/negative would cap
# the log on the first line and swallow the armed verdict, and a
# huge value removes the disk-fill protection the cap exists for.
LOG_MAX = max(4096, min(LOG_MAX, 1073741824))
MAXDUMP = 16384
DISPATCH_MAJORS = (2, 29, 6)
_TAP_TAG = "tap_session"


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
# this file twice into one gdb session swaps the prior breakpoint
# set for the new one instead of doubling every line and orphaning
# the old set beyond pump_off/arm reach. Arm-then-swap (#414): the
# prior set is NOT deleted here, before the replacement arms; it is
# deleted in finish_arm only once the new set has armed something,
# so a re-source that fails every arm keeps the working tap. HITS
# and _SEQ carry over so seq numbers never restart inside one
# capture file and CALL/RET correlation survives the boundary.
_registry = getattr(gdb, "_tap_family_registry", None)
if _registry is None:
    _registry = {}
    gdb._tap_family_registry = _registry
_prior = _registry.get(_TAP_TAG)
if _prior:
    _registry.pop(_TAP_TAG, None)

ARMED = []
FAILED = []
BPS = []
_RET_BPS = []
HITS = (_prior.get("hits") if _prior else None) or {
    "dispatch_seen": 0, "dispatch_interesting": 0,
    "dispatch_gap": 0, "handler": 0}
_SEQ = (_prior.get("seq") if _prior else None) or [0]


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def safe_log(msg, force=False):
    """Write one log line; NEVER raise. A log failure inside a
    breakpoint stop() would propagate and freeze nwserver at the
    gdb prompt, so every write in this file goes through here.
    Past LOG_MAX bytes the log is capped (named once) instead of
    filling the disk and then triggering that same path. force=True
    exempts the armed verdict from the cap (#414): a capped log
    must never swallow the line that says whether the tap armed."""
    global _log_bytes, _log_capped, _log_broken
    if _log_broken or (_log_capped and not force):
        return
    try:
        if not force and _log_bytes + len(msg) > LOG_MAX:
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
                ts()), force=True)
    if _prior and not ARMED:
        # Arm-then-swap (#414): the replacement armed nothing, so
        # the prior working set stays registered and live instead
        # of being destroyed by a failed re-source.
        safe_log("### re-source armed nothing; prior tap set "
                 "retained (%d bps)\n" % len(_prior.get("bps", [])),
                 force=True)
        _registry[_TAP_TAG] = _prior
    else:
        if _prior:
            # Swap: now that the new set armed, delete the prior
            # set including its pending RetLogger finish bps (they
            # would otherwise write through the old module state to
            # a closed log and lose RET lines silently, #414).
            _retired_ret = 0
            for _bp in _prior.get("bps", []):
                try:
                    _bp.delete()
                except Exception:
                    pass
            for _bp in _prior.get("ret_bps", []):
                try:
                    _bp.delete()
                    _retired_ret += 1
                except Exception:
                    pass
            if _retired_ret:
                safe_log("### re-source retired %d pending RET "
                         "breakpoint(s) from prior set\n"
                         % _retired_ret, force=True)
            try:
                if _prior.get("log") is not log:
                    _prior["log"].close()
            except Exception:
                pass
        # Mutable lists/objects registered by reference so
        # RetLoggers created after finish_arm are tracked too.
        _registry[_TAP_TAG] = {"bps": BPS, "ret_bps": _RET_BPS,
                               "hits": HITS, "seq": _SEQ,
                               "log": log}
    if continue_after:
        try:
            gdb.execute("continue")
        except Exception as e:
            # A continue failure must not propagate out of the
            # finally block and mask the arm outcome (#414).
            safe_log("### FAILED continue: %r (inferior may still "
                     "be stopped; continue manually)\n" % (e,),
                     force=True)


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
            observed_major = None
            head_unreadable = False
            if blen >= 3 and p > 0x10000:
                try:
                    head = read_mem(p, 3)
                    if head[0:1] == b"p":
                        observed_major = head[1]
                        if head[1] == self.tap_major:
                            major_note = "major=0x%02x verified" % head[1]
                        else:
                            major_note = ("major-mismatch expected=0x%02x "
                                          "observed=0x%02x minor-buf=0x%02x"
                                          % (self.tap_major, head[1],
                                             head[2]))
                        # Bind the rdx minor register to the buffer
                        # minor (#414): the handler line must not
                        # disagree with the wire silently.
                        if head[2] != minor:
                            major_note += (" minor-mismatch reg=0x%02x "
                                           "buf=0x%02x"
                                           % (minor, head[2]))
                except gdb.MemoryError:
                    major_note = "major=unreadable-head"
                    head_unreadable = True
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
            if (self.tap_major == 0x02 or "login" in self.tap_name
                    or observed_major == 0x02 or head_unreadable):
                # Login payloads carry credentials; length + framing
                # only, never the payload bytes. Redaction keys on
                # the OBSERVED framing (#414), not just which
                # handler fired: login-framed bytes on the input
                # handler redact too, and an unreadable head cannot
                # prove the payload is not login, so it redacts.
                safe_log("  buf@+0x38 ptr=0x%x n=%d redacted=login "
                         "payload\n" % (p + cur, remaining))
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
            # Label the dump with the address the bytes actually
            # start at (p+cur), not the buffer base (#414).
            safe_log("  buf@+0x38 ptr=0x%x n=%d of remaining=%d%s%s "
                     "hex=%s\n"
                     % (p + cur, len(data), remaining,
                        " truncated" if truncated else "",
                        " short-read" if short else "",
                        binascii.hexlify(data).decode()))
            safe_log("  asc@+0x38 %s%s\n"
                     % (asc(data[:512]),
                        " asc-truncated shown=512 of %d" % len(data)
                        if len(data) > 512 else ""))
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
                # Every dropped class is gap-counted (#414) so
                # census absence is never indistinguishable from
                # dropped traffic; the heartbeat carries the count.
                HITS["dispatch_gap"] += 1
                if head[0] in DISPATCH_MAJORS:
                    # Never dump unframed head bytes (#414): an
                    # unframed login message would land credentials
                    # in the capture log. First byte only.
                    safe_log("=== %s dispatch-unframed seq=%d "
                             "a1(rsi)=%d len=%d head0=0x%02x "
                             "redacted=unframed; not minted\n"
                             % (ts(), seq, a1, ln, head[0]))
                return False
            if head[1] in DISPATCH_MAJORS:
                HITS["dispatch_interesting"] += 1
                if head[1] == 0x02:
                    # Login framing: credentials follow the framing
                    # bytes, so the head hex is redacted (#414).
                    safe_log("=== %s dispatch seq=%d a1(rsi)=%d "
                             "len=%d major=0x%02x minor=0x%02x "
                             "head=redacted-login\n"
                             % (ts(), seq, a1, ln, head[1], head[2]))
                else:
                    safe_log("=== %s dispatch seq=%d a1(rsi)=%d len=%d "
                             "major=0x%02x minor=0x%02x head=%s\n"
                             % (ts(), seq, a1, ln, head[1], head[2],
                                binascii.hexlify(head).decode()))
            else:
                HITS["dispatch_gap"] += 1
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



class RetLogger(gdb.FinishBreakpoint):
    """Logs the return value of the frame it was set from. The
    label carries the CALL seq + this-pointer so the RET binds to
    its CALL even when calls interleave (#378)."""

    def __init__(self, frame, label):
        super(RetLogger, self).__init__(frame, internal=True)
        self.label = label

    def stop(self):
        try:
            rv = self.return_value
            val = int(rv) if rv is not None else -1
            safe_log("=== %s RET %s -> %d\n" % (ts(), self.label, val))
        except Exception as e:
            safe_log("ERR ret %s %r\n" % (self.label, e))
        return False

    def out_of_scope(self):
        safe_log("=== %s RET %s out-of-scope\n" % (ts(), self.label))


def _arm_ret(label):
    """Set the finish breakpoint; a failure is a named RET-UNBOUND
    line, never silently a missing RET that reads as gate death."""
    try:
        # Tracked so a re-source swap retires pending RET bps
        # instead of orphaning them on the old log handle (#414).
        _RET_BPS.append(RetLogger(gdb.newest_frame(), label))
    except Exception as e:
        safe_log("=== %s RET-UNBOUND %s finish-bp failed: %r\n"
                 % (ts(), label, e))


class UsesLeftBP(gdb.Breakpoint):
    """CNWSCreatureStats::GetSpellUsesLeft(uint spell, uchar
    multi_class, uchar domain_level, uchar meta) -- the cast gate."""

    def stop(self):
        try:
            f = gdb.selected_frame()
            spell = int(f.read_register("rsi")) & 0xFFFFFFFF
            cls = int(f.read_register("rdx")) & 0xFF
            dom = int(f.read_register("rcx")) & 0xFF
            meta = int(f.read_register("r8")) & 0xFF
            stats = int(f.read_register("rdi"))
            seq = next_seq()
            safe_log("=== %s CALL GetSpellUsesLeft seq=%d spell=%d "
                     "class=%d domain=%d meta=%d stats=0x%x\n"
                     % (ts(), seq, spell, cls, dom, meta, stats))
            _arm_ret("GetSpellUsesLeft seq=%d spell=%d stats=0x%x"
                     % (seq, spell, stats))
        except Exception as e:
            safe_log("ERR usesleft %r\n" % (e,))
        return False


class ReadyCountBP(gdb.Breakpoint):
    """CNWSCreatureStats_ClassInfo::GetMemorizedSpellReadyCount(
    uint spell, uchar level) -- the in-memory memorized read."""

    def stop(self):
        try:
            f = gdb.selected_frame()
            spell = int(f.read_register("rsi")) & 0xFFFFFFFF
            lvl = int(f.read_register("rdx")) & 0xFF
            classinfo = int(f.read_register("rdi"))
            seq = next_seq()
            safe_log("=== %s CALL ReadyCount seq=%d spell=%d level=%d "
                     "classinfo=0x%x\n"
                     % (ts(), seq, spell, lvl, classinfo))
            _arm_ret("ReadyCount seq=%d spell=%d classinfo=0x%x"
                     % (seq, spell, classinfo))
        except Exception as e:
            safe_log("ERR readycount %r\n" % (e,))
        return False


class AddCastBP(gdb.Breakpoint):
    """CNWSCreature::AddCastSpellActions -- the cast action queues.
    Raw argument registers are logged labelled so target/meta can
    be correlated post-hoc instead of resting on time adjacency."""

    def stop(self):
        try:
            f = gdb.selected_frame()
            spell = int(f.read_register("rsi")) & 0xFFFFFFFF
            safe_log("=== %s CALL AddCastSpellActions seq=%d spell=%d "
                     "creature=0x%x rdx=0x%x rcx=0x%x r8=0x%x "
                     "r9=0x%x\n"
                     % (ts(), next_seq(), spell,
                        int(f.read_register("rdi")),
                        int(f.read_register("rdx")),
                        int(f.read_register("rcx")),
                        int(f.read_register("r8")),
                        int(f.read_register("r9"))))
        except Exception as e:
            safe_log("ERR addcast %r\n" % (e,))
        return False


class FeedbackBP(gdb.Breakpoint):
    """CNWSCreature::SendFeedbackMessage(unsigned short id, ...) --
    id 22 (0x16) is the uses-left refusal on the cast path."""

    def stop(self):
        try:
            f = gdb.selected_frame()
            fid = int(f.read_register("rsi")) & 0xFFFF
            safe_log("=== %s CALL SendFeedbackMessage seq=%d id=%d "
                     "creature=0x%x\n"
                     % (ts(), next_seq(), fid,
                        int(f.read_register("rdi"))))
        except Exception as e:
            safe_log("ERR feedback %r\n" % (e,))
        return False


try:
    # setup_gdb inside the try/finally (#414): a setup failure must
    # still reach finish_arm so the verdict emits and the inferior
    # is continued instead of left stopped at the gdb prompt.
    try:
        setup_gdb()
    except Exception as e:
        FAILED.append("setup_gdb")
        safe_log("### FAILED setup_gdb: %r\n" % (e,))
    arm(lambda: ProdBP("CNWSMessage::HandlePlayerToServerInputMessage(CNWSPlayer*, unsigned char)", "input", 0x06), "input-handler")
    arm(lambda: ProdBP("CNWSMessage::HandlePlayerToServerLoginMessage(CNWSPlayer*, unsigned char)", "login", 0x02), "login-handler")
    arm(lambda: DispatchBP("CNWSMessage::HandlePlayerToServerMessage(unsigned int, unsigned char*, unsigned int)"), "dispatch")
    arm(lambda: LoadCharBP("CServerExoApp::LoadCharacterStart(unsigned char, CNWSPlayer*, CResRef, void*, unsigned int)"), "loadchar-a")
    arm(lambda: LoadCharBP("CServerExoAppInternal::LoadCharacterStart(unsigned char, CNWSPlayer*, CResRef, void*, unsigned int)"), "loadchar-b")
    arm(lambda: UsesLeftBP("_ZN17CNWSCreatureStats16GetSpellUsesLeftEjhhh"), "GetSpellUsesLeft")
    arm(lambda: ReadyCountBP("_ZN27CNWSCreatureStats_ClassInfo27GetMemorizedSpellReadyCountEjh"), "ReadyCount")
    arm(lambda: AddCastBP("_ZN12CNWSCreature19AddCastSpellActionsEjiiii6Vectorjiiihiiih"), "AddCastSpellActions")
    arm(lambda: FeedbackBP("_ZN12CNWSCreature19SendFeedbackMessageEtP16CNWCCMessageDataP10CNWSPlayer"), "SendFeedbackMessage")
    # Examine sender breakpoints STOP and wait for an operator FIFO
    # continue; arm them only on explicit request (#378).
    if os.environ.get("NWN_TAP_EXAMINE") == "1":
        safe_log("### WARNING examine_breakpoints.gdb sourcing: its "
                 "sender breakpoints STOP the server until continued "
                 "via the FIFO\n")
        # Snapshot the breakpoint list so the examine set can be
        # registered for the re-source guard (#414): unregistered
        # stopping breakpoints orphaned by a re-source can still
        # freeze the server beyond any pump_off reach.
        _bps_before = []
        try:
            _bps_before = list(gdb.breakpoints() or [])
        except Exception:
            _bps_before = []
        try:
            gdb.execute("source /home/saskia/nwn-dm-mcp/rig/examine_breakpoints.gdb")
            _new_bps = []
            try:
                _new_bps = [b for b in (gdb.breakpoints() or [])
                            if b not in _bps_before]
            except Exception:
                _new_bps = []
            if _new_bps:
                BPS.extend(_new_bps)
                ARMED.append("examine-breakpoints")
                safe_log("### examine_breakpoints.gdb sourced, %d "
                         "breakpoint(s) registered\n" % len(_new_bps))
            elif hasattr(gdb, "breakpoints"):
                # Sourced clean but armed nothing: that is a failed
                # examine session, not an armed one.
                FAILED.append("examine-breakpoints")
                safe_log("### FAILED examine source: no breakpoints "
                         "registered\n")
            else:
                ARMED.append("examine-breakpoints")
                safe_log("### examine_breakpoints.gdb sourced\n")
        except Exception as e:
            # Examine failure goes into FAILED (#414) so the verdict
            # cannot read ARMED for a session missing the requested
            # stopping breakpoints.
            FAILED.append("examine-breakpoints")
            safe_log("### FAILED examine source: %r\n" % (e,))
    else:
        safe_log("### examine_breakpoints.gdb skipped "
                 "(set NWN_TAP_EXAMINE=1 to arm stopping sender "
                 "breakpoints)\n")
finally:
    finish_arm("tap session")
