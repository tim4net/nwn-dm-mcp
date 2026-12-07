# gdb sender-internal trace -- P1 gui parity, #6 examine follow-up (2026-12-07, Saskia).
# Sourced into the LIVE tap session via the gdb.in FIFO (one line:
#   source /home/saskia/tapwork/examine_sender_trace.py
# followed by `continue`; the server is stopped only while gdb is at
# the prompt, seconds). Six NEVER-STOPPING trace breakpoints inside
# SendServerToPlayerExamineGui_CreatureData, the (0x1B) reply sender.
#
# Desk pins (objdump of the spike binary copy /tmp/nwserver.bin, md5
# 0fa8c362, this session): sender
# _ZN11CNWSMessage41SendServerToPlayerExamineGui_CreatureDataEP10CNWSPlayerj
# @ 0x5ce3f0. Entry gates, in order:
#   +0x24 PlayerInfo flag -> r15 (0x5ce44f: mov 0x24(%rax),%r8d; setne
#     r15b). r15 is consumed ONLY at +0x380 (0x5ce770: test r15d; je
#     0x5ce78b skips an extra write block) -- it does NOT gate the send.
#   GetGameObject != SUCCESS -> early return (0x5ce48d je +0xc8; the
#     fall-through reaches the shared +0x9f cleanup + ret).
#   vtable+0x68 call returns NULL -> early return (0x5ce4c8 je +0x9f).
#   GetWriteMessage returns 0 -> early return (0x5ce7aa je +0x9f).
#   SendServerToPlayerMessage(0x1b) @ +0x3db -- the actual send.
# All three early returns converge on +0x9f (0x5ce48f); the normal
# post-send path jumps to +0xa1 (0x5ce491), so +0x9f fires ONLY on an
# early return, never on the send path.
# Sequence reading: ENTER without GGO_OK = (A) GetGameObject failed;
# GGO_OK without 68_OK = (B) +0x68 null; both OK without SEND = (C)
# GetWriteMessage failed; SEND logged = the reply left the server
# (the client-side recorder is then the suspect).
# Disarm with `python sender_off()` + `continue` via the FIFO.
import gdb
import time

LOGPATH = "/home/saskia/tapwork/capture_cast.log"
log = open(LOGPATH, "a", buffering=1)
SND_BPS = []


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


def _reg(name):
    try:
        return int(gdb.selected_frame().read_register(name))
    except Exception:
        return 0


FN = "_ZN11CNWSMessage41SendServerToPlayerExamineGui_CreatureDataEP10CNWSPlayerj"
SITES = [
    ("*(%s + 0x0)" % FN, "SND_ENTER"),
    ("*(%s + 0xc8)" % FN, "SND_GGO_OK"),
    ("*(%s + 0xda)" % FN, "SND_68_OK"),
    ("*(%s + 0x380)" % FN, "SND_FLAG"),
    ("*(%s + 0x3db)" % FN, "SND_SEND"),
    ("*(%s + 0x9f)" % FN, "SND_FAIL"),
]


class SndBP(gdb.Breakpoint):
    def __init__(self, spec, name):
        super(SndBP, self).__init__(spec)
        self.name = name

    def stop(self):
        try:
            n = self.name
            if n == "SND_ENTER":
                log.write("=== %s SND_ENTER player=0x%x target_oid=0x%08x\n"
                          % (ts(), _reg("rsi"), _reg("edx") & 0xFFFFFFFF))
            elif n == "SND_68_OK":
                log.write("=== %s SND_68_OK subobj=0x%x\n" % (ts(), _reg("rax")))
            elif n == "SND_FLAG":
                log.write("=== %s SND_FLAG r15=%d\n" % (ts(), _reg("r15") & 0xFFFFFFFF))
            elif n == "SND_SEND":
                log.write("=== %s SND_SEND type=0x%x len=%d\n"
                          % (ts(), _reg("edx") & 0xFF, _reg("r9") & 0xFFFFFFFF))
            else:
                log.write("=== %s %s\n" % (ts(), n))
        except Exception as e:
            log.write("ERR snd %s %r\n" % (self.name, e))
        return False


for spec, name in SITES:
    try:
        SND_BPS.append(SndBP(spec, name))
    except Exception as e:
        log.write("### FAILED snd %s: %r\n" % (name, e))

log.write("### sender trace armed %s\n" % ts())


def sender_off():
    for bp in list(SND_BPS):
        try:
            bp.delete()
        except Exception as e:
            log.write("ERR sender_off %r\n" % (e,))
    SND_BPS[:] = []
    log.write("### sender trace OFF %s\n" % ts())
