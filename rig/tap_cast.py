# gdb python tap -- CAST-PROBE variant (built 2026-12-06, campaign session).
# Capture-first half of the live cast probe (CAST_REST_RESEARCH.md probe
# plan step 1): records the ground-truth bytes for (6, 0x12) cast and
# (6, 0x0D) rest while a GUI wizard (Lueur) casts one self-buff and rests
# once. Derived from rig/tap_prod.py; differences are deliberate:
#   - DispatchBP filter widened to major 0x06 (Input) as well as
#     0x02/0x1D, so every Input dispatch is census-logged by head.
#   - New ProdBP on HandlePlayerToServerInputMessage (symbol breakpoint
#     only -- the Dec 4 guardrail: never a raw-address breakpoint),
#     which dumps the full message buffer, i.e. the (6, 0x12) cast
#     bytes with framing.
#   - Level-up and chat ProdBPs DROPPED: the probe does not need them,
#     and the level-up handler is the one that segfaulted under the
#     production tap on Dec 4 (tapwork/gdb.out5) -- minimal footprint.
#   - Separate log: capture_cast.log, never the production capture.log.
#
# ARM RULES (do not improvise these):
#   - FIRST attach only, at a fresh spike boot, inside the run #94
#     window when the spike is already being restarted and seats are
#     re-proven. A second gdb attach on a running nwserver has frozen
#     the spike before (INTERACT.md, examine breakpoint session).
#   - Launch invocation was never recorded in-repo. Reconstruct from
#     tapwork/gdb.out6 shape: gdb -p <host nwserver pid> -x tap_cast.py
#     with stdin from ~/tapwork/gdb.in, stdout to gdb.out7. Verify all
#     breakpoints resolve before the script's trailing `continue`.
#   - Production tap death, diagnosed 2026-12-06: gdb detached cleanly
#     16:09 CT (gdb.out6: SIGUSR2, then quit on stdin EOF -- the gdb.in
#     FIFO feeder was gone); the server survived. Capture had already
#     gone silent at 12:15:48 CT (last write) for an OPEN reason -- no
#     dispatch/handler lines for Glimmer's 16:01-16:46 CT joins despite
#     gdb still being attached. If this variant also goes silent while
#     attached, that silence is itself the finding; do not re-attach
#     to the same process to chase it.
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
    """The top-level C2S dispatcher: sees every game message
    before routing. Args: rdi=this, esi=uint, rdx=buffer,
    ecx=length (per the demangled signature). WIDENED for the
    cast probe: major 0x06 (Input) joins 0x02/0x1D, so cast
    (6, 0x12) and rest (6, 0x0D) dispatches are census-logged.
    Input traffic is frequent; the probe window is short."""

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
    """CServerExoApp::LoadCharacterStart(uchar type,
    CNWSPlayer*, CResRef, void*, uint): fires for every
    character load attempt; the type byte names the
    source message class."""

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


ProdBP("CNWSMessage::HandlePlayerToServerInputMessage(CNWSPlayer*, unsigned char)", "input", 0x06)
ProdBP("CNWSMessage::HandlePlayerToServerLoginMessage(CNWSPlayer*, unsigned char)", "login", 0x02)
DispatchBP("CNWSMessage::HandlePlayerToServerMessage(unsigned int, unsigned char*, unsigned int)")
LoadCharBP("CServerExoApp::LoadCharacterStart(unsigned char, CNWSPlayer*, CResRef, void*, unsigned int)")
LoadCharBP("CServerExoAppInternal::LoadCharacterStart(unsigned char, CNWSPlayer*, CResRef, void*, unsigned int)")
log.write("### tap cast-probe armed %s\n" % ts())
gdb.execute("set pagination off")
gdb.execute("continue")
