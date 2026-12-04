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


ProdBP("CNWSMessage::HandlePlayerToServerChatMessage(CNWSPlayer*, unsigned char)", "chat", 0x09)
ProdBP("CNWSMessage::HandlePlayerToServerLevelUpMessage(CNWSPlayer*, unsigned char)", "levelup", 0x1D)
ProdBP("CNWSMessage::HandlePlayerToServerLoginMessage(CNWSPlayer*, unsigned char)", "login", 0x02)
log.write("### tap production armed %s\n" % ts())
gdb.execute("set pagination off")
gdb.execute("continue")
