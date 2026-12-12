# Limbo state tap — coordinated-entry discriminator (desk pin 2026-12-12).
#
# Question: on a limbo entry, (4,3) AreaLoaded answers climb while the
# (54,2) tick stream never starts. Desk pin: (54,2) is
# CNWSMessage::SendServerToPlayerDevice_EchoRequest, sent from
# CNWSPlayer::Update() gated only on player+0x50 == 2 (plus a 6 s
# stamp). HandlePlayerToServerAreaMessage promotes player+0x50 1->2
# only; it never writes the state from 0 or 2. ValidatePlayerLogin
# (from LoadCharacterFinish) is what sets 1.
#
# This tap logs, for ONE coordinated entry, with wall-clock stamps:
#   - HandlePlayerToServerAreaMessage entry AND exit per answer:
#     player ptr, minor byte, player+0x50 at entry and at exit, and
#     the inferred early-return / no-promote reason.
#   - ValidatePlayerLogin entry and exit: player+0x50 both sides.
#   - CNWSPlayer::Update gate read: first sight per player ptr and
#     every player+0x50 transition seen there (transition-only, so
#     the per-frame Update calls do not flood the log). No Update
#     line at all for a player = not in the UpdateClientGameObjects
#     list, which is itself one of the four branches.
#   - SendServerToPlayerDevice_EchoRequest: every send (one per
#     >6 s per player), proving the tick stream actually started.
#
# Verdict table (read off one entry):
#   handler entry state 0 on every answer
#       -> Validate/LoadCharacterFinish had not run by the last
#          retry; retries are structurally blind to that.
#   handler entry state 1, exit state still 1, minor == 3
#       -> handler early-returned before promotion
#          (read-overflow gate is the prime suspect).
#   handler promotes 1->2, then Validate entry with exit state 1
#       -> state reset 2->1 after promotion, no answer after reset.
#   handler promotes 1->2, no Update line / no EchoRequest
#       -> player not in the UpdateClientGameObjects list.
#   EchoRequest lines present
#       -> placed as far as ticks prove; ticks prove state 2,
#          NOT AddToArea success (separate placement leg).
#
# Arming rules (same discipline as rig/examine_breakpoints.gdb):
#   - Arm ONLY on Saskia's coordinated tap-entry call. One entry,
#     ticks-gated, no cycling. This file never connects a seat.
#   - Breakpoints resolve by symbol name (mangled candidates first,
#     demangled fallback), never by raw address. The ARMED summary
#     printed at load names the spec that resolved for each target;
#     if any target prints UNRESOLVED, do not fire the entry —
#     report the line instead.
#   - Every breakpoint auto-continues (stop() returns False); the
#     process is paused only for the hit itself. Attach still
#     pauses the process once — first-attach discipline applies.
#
# Attach shape (xps-1 host, nwserver host pid):
#   gdb -p <nwserver host pid> -x limbo_state_tap.gdb
# Log lines are prefixed LIMBO-TAP and also written to
# limbo_state_tap.log in the gdb working directory when the gdb
# build supports `set logging enabled`.

set pagination off
set confirm off
handle SIGUSR2 nostop noprint pass

python
import gdb
import struct
import time

STATE_OFF = 0x50


def _log(msg):
    gdb.write("LIMBO-TAP %.3f %s\n" % (time.time(), msg))


def _reg(name):
    try:
        return int(gdb.selected_frame().read_register(name))
    except Exception:
        return 0


def _state(ptr):
    """player+0x50 as BYTE (cmpb in Update), or None if unreadable/implausible ptr."""
    if not ptr or ptr < 0x10000:
        return None
    try:
        raw = gdb.selected_inferior().read_memory(ptr + STATE_OFF, 1)
        return bytes(raw)[0]
    except Exception:
        return None


class _Finish(gdb.FinishBreakpoint):
    """Log exit state for one in-flight call, then auto-continue."""

    def __init__(self, label, player, entry_state, minor=None):
        super().__init__(gdb.selected_frame(), internal=True)
        self._label = label
        self._player = player
        self._entry = entry_state
        self._minor = minor

    def stop(self):
        exit_state = _state(self._player)
        reason = ""
        if self._label == "AREA-HANDLER":
            if self._minor != 3:
                reason = " reason=not-area-loaded(minor!=3)"
            elif self._entry == 1 and exit_state == 2:
                reason = " reason=promoted-1to2"
            elif self._entry == 1:
                reason = " reason=early-return-before-promotion(read-overflow-gate?)"
            elif self._entry == 0:
                reason = " reason=cannot-promote-from-0(validate-not-run-or-reset)"
            elif self._entry == 2:
                reason = " reason=already-2(handler-skips-write)"
            else:
                reason = " reason=unexpected-entry-state"
        _log("%s EXIT player=%#x minor=%s state_entry=%s state_exit=%s%s"
             % (self._label, self._player, self._minor,
                self._entry, exit_state, reason))
        return False  # auto-continue; FinishBreakpoint self-deletes

    def out_of_scope(self):
        _log("%s OUT-OF-SCOPE player=%#x state_entry=%s "
             "(frame unwound without return)"
             % (self._label, self._player, self._entry))


class _AreaHandler(gdb.Breakpoint):
    """CNWSMessage::HandlePlayerToServerAreaMessage(player, minor).

    Member fn: rdi=this (CNWSMessage), rsi=player, rdx=minor byte.
    Both rdi/rsi state candidates are logged on entry so a wrong
    arg-order assumption is visible in the first hit, not silent.
    """

    def stop(self):
        this, player, minor = _reg("rdi"), _reg("rsi"), _reg("rdx") & 0xFF
        entry = _state(player)
        _log("AREA-HANDLER ENTRY this=%#x player=%#x minor=%u "
             "state=%s state_at_this=%s"
             % (this, player, minor, entry, _state(this)))
        try:
            _Finish("AREA-HANDLER", player, entry, minor)
        except Exception as exc:
            _log("AREA-HANDLER finish-arm failed: %r" % (exc,))
        return False


class _Validate(gdb.Breakpoint):
    """CServerExoApp::ValidatePlayerLogin(void*) rdi=this rsi=player."""

    def stop(self):
        player = _reg("rsi")
        entry = _state(player)
        _log("VALIDATE ENTRY player=%#x state=%s" % (player, entry))
        try:
            _Finish("VALIDATE", player, entry)
        except Exception as exc:
            _log("VALIDATE finish-arm failed: %r" % (exc,))
        return False


class _Update(gdb.Breakpoint):
    """CNWSPlayer::Update — member fn, rdi=player. Gate read.

    Transition-only logging: first sight per player ptr, then each
    player+0x50 change. Call counts ride along so silence vs.
    steady-state is distinguishable in the log.
    """

    _seen = {}  # player ptr -> [last_state, call_count]

    def stop(self):
        player = _reg("rdi")
        state = _state(player)
        rec = self._seen.get(player)
        if rec is None:
            self._seen[player] = [state, 1]
            _log("UPDATE first-sight player=%#x state=%s" % (player, state))
        else:
            rec[1] += 1
            if state != rec[0]:
                _log("UPDATE transition player=%#x state %s->%s calls=%u"
                     % (player, rec[0], state, rec[1]))
                rec[0] = state
        return False


class _Echo(gdb.Breakpoint):
    """CNWSMessage::SendServerToPlayerDevice_EchoRequest(player).

    Member fn: rdi=this, rsi=player. One send per >6 s per player
    while state==2, so log every send with a per-player count.
    """

    _counts = {}

    def stop(self):
        this, player = _reg("rdi"), _reg("rsi")
        n = self._counts.get(player, 0) + 1
        self._counts[player] = n
        _log("ECHO-SEND #%u this=%#x player=%#x state=%s"
             % (n, this, player, _state(player)))
        return False


_TARGETS = [
    ("AREA-HANDLER", _AreaHandler, [
        "_ZN11CNWSMessage31HandlePlayerToServerAreaMessageEP10CNWSPlayerh",
        "CNWSMessage::HandlePlayerToServerAreaMessage",
    ]),
    ("VALIDATE", _Validate, [
        "_ZN13CServerExoApp19ValidatePlayerLoginEPv",
        "_ZN21CServerExoAppInternal19ValidatePlayerLoginEPv",
    ]),
    ("UPDATE", _Update, [
        "_ZN10CNWSPlayer6UpdateEv",
        "_ZN10CNWSPlayer6UpdateEm",
        "_ZN10CNWSPlayer6UpdateEj",
        "CNWSPlayer::Update",
    ]),
    ("ECHO-SEND", _Echo, [
        "_ZN11CNWSMessage36SendServerToPlayerDevice_EchoRequestEP10CNWSPlayerPKvj",
        "CNWSMessage::SendServerToPlayerDevice_EchoRequest",
    ]),
]

_armed = []
for _label, _cls, _specs in _TARGETS:
    _done = None
    for _spec in _specs:
        try:
            _bp = _cls(_spec)
            if _bp.pending:
                _bp.delete()
                continue
            _bp.silent = True
            _done = _spec
            break
        except Exception:
            continue
    if _done:
        _armed.append(_label)
        _log("ARMED %s via %s" % (_label, _done))
    else:
        _log("UNRESOLVED %s — tried %s — DO NOT FIRE ENTRY"
             % (_label, ", ".join(_specs)))

_log("ARMED summary: %u/4 targets (%s); auto-continue on all hits"
     % (len(_armed), ", ".join(_armed)))
end

# Best-effort log file; harmless if this gdb spells it differently.
python
import gdb
for _cmd in ("set logging file limbo_state_tap.log",
             "set logging overwrite on",
             "set logging enabled on"):
    try:
        gdb.execute(_cmd)
    except Exception:
        pass
end

info breakpoints
