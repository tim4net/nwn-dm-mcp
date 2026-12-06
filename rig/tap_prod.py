# gdb python tap -- PRODUCTION mode (exploratory dumps).
# Logs every C2S chat (9), level-up (0x1D) and login (0x02) message the
# spike nwserver hands to its handlers. CNWMessage layout, proven from
# CNWMessage::ReadBYTE disassembly: buffer ptr @ this+0x38, buffer
# length (u32) @ this+0x40, byte cursor (u32) @ this+0x44. Other
# candidate pointers (+0x00, +0x08, +0x18) are dumped too until the
# full-message buffer is pinned. stop() always returns False.
import gdb
import time
import binascii

LOGPATH = "/home/saskia/tapwork/capture.log"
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
    ecx=length (per the demangled signature)."""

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
                        and head[1] in (0x02, 0x1D):
                    interesting = True
                elif head[0] in (0x02, 0x1D):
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


ProdBP("CNWSMessage::HandlePlayerToServerChatMessage(CNWSPlayer*, unsigned char)", "chat", 0x09)
ProdBP("CNWSMessage::HandlePlayerToServerLevelUpMessage(CNWSPlayer*, unsigned char)", "levelup", 0x1D)
ProdBP("CNWSMessage::HandlePlayerToServerLoginMessage(CNWSPlayer*, unsigned char)", "login", 0x02)
DispatchBP("CNWSMessage::HandlePlayerToServerMessage(unsigned int, unsigned char*, unsigned int)")
LoadCharBP("CServerExoApp::LoadCharacterStart(unsigned char, CNWSPlayer*, CResRef, void*, unsigned int)")
LoadCharBP("CServerExoAppInternal::LoadCharacterStart(unsigned char, CNWSPlayer*, CResRef, void*, unsigned int)")
log.write("### tap production armed %s\n" % ts())
gdb.execute("set pagination off")
gdb.execute("continue")
