# gdb pump trace -- P1 gui parity, action-queue pump dig (2026-12-07, Saskia).
# Sourced into the LIVE tap session via the gdb.in FIFO (one line:
#   source /home/saskia/tapwork/pump_trace.py
# followed by `continue`; the server is stopped only while gdb is at
# the prompt, seconds). Adds two NEVER-STOPPING trace breakpoints:
#   CNWSObject::RunActions (0x5837c0) and
#   CNWSCreature::UpdateActionQueue (0x46df40)
# Each hit logs ONE short line (timestamp + this-pointer, no
# backtrace) to capture_cast.log with a PUMP prefix, so the probe's
# tap-delta filter (CALL / RET / handler / dispatch) skips them and
# the pump lines are correlated post-hoc by time window + the
# creature pointer from the AddCastSpellActions line of the same
# login. Disarm with `python pump_off()` + `continue` via the FIFO.
import gdb
import time

LOGPATH = "/home/saskia/tapwork/capture_cast.log"
log = open(LOGPATH, "a", buffering=1)
PUMP_BPS = []


def ts():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ("%.3f" % (t % 1))[1:] + "Z"


class PumpBP(gdb.Breakpoint):
    def __init__(self, spec, name):
        super(PumpBP, self).__init__(spec, gdb.BP_BREAKPOINT)
        self.tap_name = name

    def stop(self):
        try:
            thisp = int(gdb.selected_frame().read_register("rdi"))
            log.write("=== %s PUMP %s this=0x%x\n" % (ts(), self.tap_name, thisp))
        except Exception as e:
            log.write("ERR pump %s %r\n" % (self.tap_name, e))
        return False


def pump_off():
    for bp in list(PUMP_BPS):
        try:
            bp.delete()
        except Exception as e:
            log.write("ERR pump_off %r\n" % (e,))
    PUMP_BPS[:] = []
    log.write("### pump trace OFF %s\n" % ts())


try:
    b1 = PumpBP("_ZN10CNWSObject10RunActionsEjjm", "RunActions")
    PUMP_BPS.append(b1)
    log.write("### armed pump RunActions at %s\n" % b1.location)
except Exception as e:
    log.write("### FAILED pump RunActions: %r\n" % (e,))

try:
    b2 = PumpBP("_ZN12CNWSCreature17UpdateActionQueueEv", "UpdateActionQueue")
    PUMP_BPS.append(b2)
    log.write("### armed pump UpdateActionQueue at %s\n" % b2.location)
except Exception as e:
    log.write("### FAILED pump UpdateActionQueue: %r\n" % (e,))

log.write("### pump trace armed %s\n" % ts())
