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
#   3. The prepared Examine breakpoint session, sourced from
#      rig/examine_breakpoints.gdb (symbol breakpoints only; its
#      sender breakpoints STOP — the operator continues them via
#      the gdb.in FIFO; disable them when the examine leg ends).
#
# Launch (from the xps-1 host, nwserver pid from the container):
#   keep a writer on the FIFO:  setsid nohup sleep infinity \
#       > ~/tapwork/gdb.in < /dev/null &
#   setsid nohup gdb -q /home/saskia/binwork/nwserver -p <pid> \
#       -x ~/tapwork/tap_session.py > ~/tapwork/gdb.out7 2>&1 \
#       < ~/tapwork/gdb.in &
# SIGUSR1/SIGUSR2 are set nostop/pass: nwserver raises SIGUSR2
# (gdb.out6) and a stopped signal would freeze the server at the
# gdb prompt while the tap is unattended.
import gdb
import time
import binascii

LOGPATH = "/home/saskia/tapwork/capture_cast.log"
log = open(LOGPATH, "a", buffering=1)
MAXDUMP = 16384


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def read_mem(addr, n):
    return bytes(gdb.selected_inferior().read_memory(addr, n))


def u64(addr):
    return int.from_bytes(read_mem(addr, 8), "little")


def u32(addr):
    return int.from_bytes(read_mem(addr, 4), "little")


def asc(b):
    return "".join(chr(c) if 32 <= c < 127 else "." for c in b)


class ProdBP(gdb.Breakpoint):
    def __init__(self, spec, name, major):
        super(ProdBP, self).__init__(spec, gdb.BP_BREAKPOINT)
        self.tap_name = name
        self.tap_major = major

    def stop(self):
        try:
            frame = gdb.selected_frame()
            thisp = int(frame.read_register("rdi"))
            playerp = int(frame.read_register("rsi"))
            minor = int(frame.read_register("rdx")) & 0xFF
            blen = u32(thisp + 0x40)
            cur = u32(thisp + 0x44)
            log.write("=== %s handler=%s minor=0x%02x this=0x%x player=0x%x buflen=%d cursor=%d\n"
                      % (ts(), self.tap_name, minor, thisp, playerp, blen, cur))
            for off in (0x38, 0x00, 0x08, 0x18):
                try:
                    p = u64(thisp + off)
                except gdb.MemoryError:
                    continue
                if p < 0x10000 or p > 0x7FFFFFFFFFFF:
                    continue
                n = MAXDUMP if off == 0x38 else 192
                if off == 0x38 and 0 < blen <= MAXDUMP:
                    n = blen
                try:
                    data = read_mem(p, n)
                except gdb.MemoryError:
                    try:
                        data = read_mem(p, 256)
                    except gdb.MemoryError:
                        continue
                log.write("  buf@+0x%02x ptr=0x%x n=%d hex=%s\n"
                          % (off, p, len(data), binascii.hexlify(data).decode()))
                log.write("  asc@+0x%02x %s\n" % (off, asc(data[:512])))
        except Exception as e:
            log.write("ERR %r\n" % (e,))
        return False


class DispatchBP(gdb.Breakpoint):
    """Top-level C2S dispatcher census (tap_cast.py, unchanged)."""

    def stop(self):
        try:
            frame = gdb.selected_frame()
            a1 = int(frame.read_register("rsi")) & 0xFFFFFFFF
            buf = int(frame.read_register("rdx"))
            ln = int(frame.read_register("rcx")) & 0xFFFFFFFF
            head = b""
            if 0 < ln <= 200000 and buf > 0x10000:
                try:
                    head = read_mem(buf, min(ln, 48))
                except gdb.MemoryError:
                    pass
            interesting = False
            if head:
                if head[0:1] == b"p" and len(head) > 1 \
                        and head[1] in (0x02, 0x1D, 0x06):
                    interesting = True
                elif head[0] in (0x02, 0x1D, 0x06):
                    interesting = True
            if interesting:
                log.write("=== %s dispatch a1=%d len=%d head=%s\n"
                          % (ts(), a1, ln,
                             binascii.hexlify(head).decode()))
        except Exception as e:
            log.write("ERR dispatch %r\n" % (e,))
        return False


class LoadCharBP(gdb.Breakpoint):
    def stop(self):
        try:
            frame = gdb.selected_frame()
            typ = int(frame.read_register("rsi")) & 0xFF
            playerp = int(frame.read_register("rdx"))
            log.write("=== %s loadchar type=0x%02x player=0x%x\n"
                      % (ts(), typ, playerp))
        except Exception as e:
            log.write("ERR loadchar %r\n" % (e,))
        return False


class RetLogger(gdb.FinishBreakpoint):
    """Logs the return value of the frame it was set from."""

    def __init__(self, frame, label):
        super(RetLogger, self).__init__(frame, internal=True)
        self.label = label

    def stop(self):
        try:
            rv = self.return_value
            val = int(rv) if rv is not None else -1
            log.write("=== %s RET %s -> %d\n" % (ts(), self.label, val))
        except Exception as e:
            log.write("ERR ret %s %r\n" % (self.label, e))
        return False

    def out_of_scope(self):
        log.write("=== %s RET %s out-of-scope\n" % (ts(), self.label))


class UsesLeftBP(gdb.Breakpoint):
    """CNWSCreatureStats::GetSpellUsesLeft(uint spell, uchar
    multi_class, uchar domain_level, uchar meta) — the cast gate."""

    def stop(self):
        try:
            f = gdb.selected_frame()
            spell = int(f.read_register("rsi")) & 0xFFFFFFFF
            cls = int(f.read_register("rdx")) & 0xFF
            dom = int(f.read_register("rcx")) & 0xFF
            meta = int(f.read_register("r8")) & 0xFF
            log.write("=== %s CALL GetSpellUsesLeft spell=%d class=%d domain=%d meta=%d stats=0x%x\n"
                      % (ts(), spell, cls, dom, meta,
                         int(f.read_register("rdi"))))
            RetLogger(gdb.newest_frame(),
                      "GetSpellUsesLeft spell=%d" % spell)
        except Exception as e:
            log.write("ERR usesleft %r\n" % (e,))
        return False


class ReadyCountBP(gdb.Breakpoint):
    """CNWSCreatureStats_ClassInfo::GetMemorizedSpellReadyCount(
    uint spell, uchar level) — the in-memory memorized read."""

    def stop(self):
        try:
            f = gdb.selected_frame()
            spell = int(f.read_register("rsi")) & 0xFFFFFFFF
            lvl = int(f.read_register("rdx")) & 0xFF
            log.write("=== %s CALL ReadyCount spell=%d level=%d classinfo=0x%x\n"
                      % (ts(), spell, lvl, int(f.read_register("rdi"))))
            RetLogger(gdb.newest_frame(),
                      "ReadyCount spell=%d" % spell)
        except Exception as e:
            log.write("ERR readycount %r\n" % (e,))
        return False


class AddCastBP(gdb.Breakpoint):
    """CNWSCreature::AddCastSpellActions — the cast action queues."""

    def stop(self):
        try:
            f = gdb.selected_frame()
            spell = int(f.read_register("rsi")) & 0xFFFFFFFF
            log.write("=== %s CALL AddCastSpellActions spell=%d creature=0x%x\n"
                      % (ts(), spell, int(f.read_register("rdi"))))
        except Exception as e:
            log.write("ERR addcast %r\n" % (e,))
        return False


class FeedbackBP(gdb.Breakpoint):
    """CNWSCreature::SendFeedbackMessage(unsigned short id, ...) —
    id 22 (0x16) is the uses-left refusal on the cast path."""

    def stop(self):
        try:
            f = gdb.selected_frame()
            fid = int(f.read_register("rsi")) & 0xFFFF
            log.write("=== %s CALL SendFeedbackMessage id=%d creature=0x%x\n"
                      % (ts(), fid, int(f.read_register("rdi"))))
        except Exception as e:
            log.write("ERR feedback %r\n" % (e,))
        return False


def arm(cls, spec, label):
    try:
        bp = cls(spec)
        log.write("### armed %s at %s\n" % (label, bp.location))
    except Exception as e:
        log.write("### FAILED %s: %r\n" % (label, e))


gdb.execute("set pagination off")
gdb.execute("set breakpoint pending on")
gdb.execute("handle SIGUSR1 nostop noprint pass")
gdb.execute("handle SIGUSR2 nostop noprint pass")

arm(ProdBP, "CNWSMessage::HandlePlayerToServerInputMessage(CNWSPlayer*, unsigned char)", "input-handler")
arm(ProdBP, "CNWSMessage::HandlePlayerToServerLoginMessage(CNWSPlayer*, unsigned char)", "login-handler")
arm(DispatchBP, "CNWSMessage::HandlePlayerToServerMessage(unsigned int, unsigned char*, unsigned int)", "dispatch")
arm(LoadCharBP, "CServerExoApp::LoadCharacterStart(unsigned char, CNWSPlayer*, CResRef, void*, unsigned int)", "loadchar-a")
arm(LoadCharBP, "CServerExoAppInternal::LoadCharacterStart(unsigned char, CNWSPlayer*, CResRef, void*, unsigned int)", "loadchar-b")

arm(UsesLeftBP, "_ZN17CNWSCreatureStats16GetSpellUsesLeftEjhhh", "GetSpellUsesLeft")
arm(ReadyCountBP, "_ZN27CNWSCreatureStats_ClassInfo27GetMemorizedSpellReadyCountEjh", "ReadyCount")
arm(AddCastBP, "_ZN12CNWSCreature19AddCastSpellActionsEjiiii6Vectorjiiihiiih", "AddCastSpellActions")
arm(FeedbackBP, "_ZN12CNWSCreature19SendFeedbackMessageEtP16CNWCCMessageDataP10CNWSPlayer", "SendFeedbackMessage")

# The prepared Examine breakpoint session (symbol breakpoints
# only; the five sender breakpoints stop — operator continues via
# the FIFO; disable them when the examine leg is done).
try:
    gdb.execute("source /home/saskia/nwn-dm-mcp/rig/examine_breakpoints.gdb")
    log.write("### examine_breakpoints.gdb sourced\n")
except Exception as e:
    log.write("### FAILED examine source: %r\n" % (e,))

log.write("### tap session armed %s\n" % ts())
gdb.execute("continue")
