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
# Verdict table (read off one entry):
#   handler entry state 0 on every answer
#       -> Validate/LoadCharacterFinish had not run by the last
#          retry; retries are structurally blind to that.
#   handler entry state 1, exit state still 1, minor == 3
#       -> handler early-returned before promotion OR promoted then
#          reset inside the window (1->1 cannot separate those).
#   handler promotes 1->2, then Validate entry with exit state 1
#       -> state reset 2->1 after promotion, no answer after reset.
#   handler promotes 1->2, no Update line / no EchoRequest exit
#       -> player not in the UpdateClientGameObjects list.
#   ECHO-SEND lines present with state_exit=2
#       -> placed as far as ticks prove; ticks prove state 2,
#          NOT AddToArea success (separate placement leg).
#   ECHO-ENTRY without ECHO-SEND, or state_exit != 2, proves no tick.
#
# Arming rules:
#   - Arm ONLY on Saskia's coordinated tap-entry call. One entry,
#     ticks-gated, no cycling. This file never connects a seat.
#   - File logging (append, absolute path printed, override with
#     NWN_LIMBO_TAP_LOG) is enabled BEFORE arming so ARMED /
#     UNRESOLVED lines land in the kept log. READY prints only at
#     4/4 single-location targets; otherwise NOT-READY and the
#     partial set is deleted — do not fire the entry.
#   - Breakpoints resolve by symbol name (mangled candidates first,
#     demangled fallback for every target incl. VALIDATE), never by
#     raw address. The resolved spec and location count are logged;
#     a multi-location spec is refused as ambiguous. Objfile/build
#     identity is logged when gdb exposes it; STATE_OFF=0x50 is one
#     build's offset, so an unidentified build is named as such.
#   - Every breakpoint auto-continues (stop() returns False even if
#     logging fails); attach still pauses the process once.
#   - Re-sourcing deletes the prior set first (idempotent).
#     limbo_disarm() deletes the set and restores saved session
#     settings; limbo_summary() dumps Update/Echo counters;
#     limbo_forget_player(ptr) drops pointer-keyed state (use on
#     disconnect so a reused address logs first-sight again).
#
# Attach shape (xps-1 host, nwserver host pid):
#   gdb -p <nwserver host pid> -x limbo_state_tap.gdb

python
import gdb
import os
import time

STATE_OFF = 0x50
_MAX_TRACKED = 256
_REGISTRY_ATTR = "_limbo_state_tap_registry"


def _log(msg):
    try:
        gdb.write("LIMBO-TAP %.3f %s\n" % (time.time(), msg))
    except Exception:
        pass


def _reg(name):
    """Register value, or None (never a minted 0) on read failure."""
    try:
        return int(gdb.selected_frame().read_register(name))
    except Exception:
        return None


def _fmt_ptr(v):
    return "UNREADABLE" if v is None else "%#x" % v


def _state(ptr):
    if ptr is None or ptr < 0x10000:
        return None
    try:
        raw = gdb.selected_inferior().read_memory(ptr + STATE_OFF, 1)
        return bytes(raw)[0]
    except Exception:
        return None


def _thread_id():
    try:
        t = gdb.selected_thread()
        return getattr(t, "global_num", getattr(t, "num", "?"))
    except Exception:
        return "?"


def _next_seq():
    reg = getattr(gdb, _REGISTRY_ATTR, None)
    if reg is None:
        reg = {"bps": [], "seq": 0}
        setattr(gdb, _REGISTRY_ATTR, reg)
    reg["seq"] += 1
    return reg["seq"]


def _reason(label, entry, exit_state, minor):
    if label != "AREA-HANDLER":
        if entry is None or exit_state is None:
            return " reason=unreadable(entry-or-exit)"
        if entry == 2 and exit_state == 1:
            return " reason=reset-2to1"
        return ""
    if minor is None:
        return " reason=unreadable(minor)"
    if entry is None or exit_state is None:
        return " reason=unreadable(entry-or-exit)"
    if minor != 3:
        base = "not-area-loaded(minor!=3)"
        if entry == 1 and exit_state == 2:
            base += "+promoted-1to2"
        return " reason=" + base
    if entry == 1 and exit_state == 2:
        return " reason=promoted-1to2"
    if entry == 1 and exit_state == 1:
        return " reason=early-return-or-promote-then-reset(1to1)"
    if entry == 0 and exit_state == 2:
        return " reason=promoted-despite-entry-0"
    if entry == 0:
        return " reason=cannot-promote-from-0(validate-not-run-or-reset)"
    if entry == 2 and exit_state == 1:
        return " reason=reset-2to1(handler-window)"
    if entry == 2:
        return " reason=already-2(handler-skips-write)"
    return " reason=unexpected-entry-state"


class _Finish(gdb.FinishBreakpoint):
    def __init__(self, label, player, entry_state, minor=None, seq=None):
        super().__init__(gdb.selected_frame(), internal=True)
        self._label = label
        self._player = player
        self._entry = entry_state
        self._minor = minor
        self._seq = seq

    def stop(self):
        try:
            exit_state = _state(self._player)
            _log("%s EXIT seq=%s thread=%s player=%s minor=%s "
                 "state_entry=%s state_exit=%s%s"
                 % (self._label, self._seq, _thread_id(),
                    _fmt_ptr(self._player),
                    "UNREADABLE" if self._minor is None else self._minor,
                    self._entry, exit_state,
                    _reason(self._label, self._entry, exit_state,
                            self._minor)))
        except Exception:
            pass
        return False

    def out_of_scope(self):
        _log("%s OUT-OF-SCOPE seq=%s player=%s state_entry=%s "
             "(frame unwound without return; no EXIT witness)"
             % (self._label, self._seq, _fmt_ptr(self._player),
                self._entry))


def _arm_finish(label, player, entry, minor, seq):
    if player is None or player < 0x10000:
        _log("%s EXIT-MISSING seq=%s player=%s "
             "(finish not armed: player unreadable/implausible)"
             % (label, seq, _fmt_ptr(player)))
        return None
    try:
        return _Finish(label, player, entry, minor, seq)
    except Exception as exc:
        _log("%s EXIT-MISSING seq=%s finish-arm failed: %r"
             % (label, seq, exc))
        return None


class _AreaHandler(gdb.Breakpoint):
    def stop(self):
        try:
            seq = _next_seq()
            this, player = _reg("rdi"), _reg("rsi")
            raw_minor = _reg("rdx")
            minor = None if raw_minor is None else raw_minor & 0xFF
            entry = _state(player)
            _log("AREA-HANDLER ENTRY seq=%s thread=%s this=%s player=%s "
                 "minor=%s state=%s state_at_this=%s"
                 % (seq, _thread_id(), _fmt_ptr(this), _fmt_ptr(player),
                    "UNREADABLE" if minor is None else minor,
                    entry, _state(this)))
            _arm_finish("AREA-HANDLER", player, entry, minor, seq)
        except Exception:
            pass
        return False


class _Validate(gdb.Breakpoint):
    def stop(self):
        try:
            seq = _next_seq()
            this, player = _reg("rdi"), _reg("rsi")
            entry = _state(player)
            _log("VALIDATE ENTRY seq=%s thread=%s this=%s player=%s "
                 "state=%s state_at_this=%s"
                 % (seq, _thread_id(), _fmt_ptr(this), _fmt_ptr(player),
                    entry, _state(this)))
            _arm_finish("VALIDATE", player, entry, None, seq)
        except Exception:
            pass
        return False


def _bounded_put(table, key, value):
    if key not in table:
        while len(table) >= _MAX_TRACKED:
            table.pop(next(iter(table)))
    table[key] = value


class _Update(gdb.Breakpoint):
    _seen = {}  # player -> [last_readable_state, calls, unreadable]

    def stop(self):
        try:
            this = _reg("rdi")
            player = this
            if player is None or player < 0x10000:
                _log("UPDATE player=%s (unreadable/implausible, "
                     "not tracked)" % _fmt_ptr(player))
                return False
            state = _state(player)
            rec = self._seen.get(player)
            if rec is None:
                _bounded_put(self._seen, player, [state, 1, 0])
                _log("UPDATE first-sight player=%s state=%s"
                     % (_fmt_ptr(player), state))
            else:
                rec[1] += 1
                if state is None:
                    rec[2] += 1
                    _log("UPDATE unreadable player=%s last_state=%s "
                         "calls=%u unreadable=%u"
                         % (_fmt_ptr(player), rec[0], rec[1], rec[2]))
                elif rec[0] is None:
                    _log("UPDATE first-readable player=%s state=%s "
                         "calls=%u" % (_fmt_ptr(player), state, rec[1]))
                    rec[0] = state
                elif state != rec[0]:
                    _log("UPDATE transition player=%s state %s->%s "
                         "calls=%u" % (_fmt_ptr(player), rec[0], state,
                                       rec[1]))
                    rec[0] = state
        except Exception:
            pass
        return False


class _EchoFinish(gdb.FinishBreakpoint):
    def __init__(self, player, entry_state, seq):
        super().__init__(gdb.selected_frame(), internal=True)
        self._player = player
        self._entry = entry_state
        self._seq = seq

    def stop(self):
        try:
            exit_state = _state(self._player)
            if exit_state == 2:
                n = _Echo._counts.get(self._player, 0) + 1
                _bounded_put(_Echo._counts, self._player, n)
                _log("ECHO-SEND #%u seq=%s player=%s state_entry=%s "
                     "state_exit=2 (ticks prove state 2)"
                     % (n, self._seq, _fmt_ptr(self._player),
                        self._entry))
            else:
                _log("ECHO-EXIT-NOT-SEND seq=%s player=%s "
                     "state_entry=%s state_exit=%s "
                     "(not counted; no tick witness)"
                     % (self._seq, _fmt_ptr(self._player),
                        self._entry, exit_state))
        except Exception:
            pass
        return False

    def out_of_scope(self):
        _log("ECHO OUT-OF-SCOPE seq=%s player=%s (no send witness)"
             % (self._seq, _fmt_ptr(self._player)))


class _Echo(gdb.Breakpoint):
    _counts = {}

    def stop(self):
        try:
            seq = _next_seq()
            this, player = _reg("rdi"), _reg("rsi")
            entry = _state(player)
            _log("ECHO-ENTRY seq=%s thread=%s this=%s player=%s "
                 "state=%s state_at_this=%s"
                 % (seq, _thread_id(), _fmt_ptr(this), _fmt_ptr(player),
                    entry, _state(this)))
            if player is None or player < 0x10000:
                _log("ECHO EXIT-MISSING seq=%s player=%s "
                     "(not counted)" % (seq, _fmt_ptr(player)))
            else:
                try:
                    _EchoFinish(player, entry, seq)
                except Exception as exc:
                    _log("ECHO EXIT-MISSING seq=%s finish-arm "
                         "failed: %r (not counted)" % (seq, exc))
        except Exception:
            pass
        return False


def limbo_summary():
    _log("SUMMARY update_tracked=%u echo_tracked=%u"
         % (len(_Update._seen), len(_Echo._counts)))
    for ptr, rec in list(_Update._seen.items()):
        _log("SUMMARY update player=%s last_state=%s calls=%u "
             "unreadable=%u" % (_fmt_ptr(ptr), rec[0], rec[1], rec[2]))
    for ptr, n in list(_Echo._counts.items()):
        _log("SUMMARY echo player=%s sends=%u" % (_fmt_ptr(ptr), n))


def limbo_forget_player(ptr):
    _Update._seen.pop(ptr, None)
    _Echo._counts.pop(ptr, None)
    _log("FORGET player=%s (next sighting is first-sight)"
         % _fmt_ptr(ptr))


def _saved_settings():
    saved = {}
    for name in ("pagination", "confirm"):
        try:
            saved[name] = gdb.parameter(name)
        except Exception:
            pass
    return saved


def limbo_disarm():
    reg = getattr(gdb, _REGISTRY_ATTR, None)
    if not reg:
        _log("DISARM no registry")
        return
    for bp in list(reg.get("bps", [])):
        try:
            bp.delete()
        except Exception:
            pass
    reg["bps"] = []
    for name, val in reg.get("saved", {}).items():
        try:
            gdb.execute("set %s %s" % (name, "on" if val else "off"))
        except Exception:
            pass
    _log("DISARMED limbo tap set deleted, session settings restored")


# --- arm: logging first, prior set deleted, READY only at 4/4 ---
_prior = getattr(gdb, _REGISTRY_ATTR, None)
_saved = _saved_settings()
if _prior:
    for _bp in list(_prior.get("bps", [])):
        try:
            _bp.delete()
        except Exception:
            pass
    _seq_carry = _prior.get("seq", 0)
else:
    _seq_carry = 0
setattr(gdb, _REGISTRY_ATTR,
        {"bps": [], "seq": _seq_carry, "saved": _saved})
_Update._seen = {}
_Echo._counts = {}

_log_path = os.path.abspath(
    os.environ.get("NWN_LIMBO_TAP_LOG") or "limbo_state_tap.log")
for _cmd in ("set logging file " + _log_path,
             "set logging overwrite off",
             "set logging enabled on",
             "set pagination off",
             "set confirm off",
             "handle SIGUSR2 nostop noprint pass"):
    try:
        gdb.execute(_cmd)
    except Exception as exc:
        _log("SETUP failed %r: %r" % (_cmd, exc))
_log("LOG file=%s append=on (arm lines follow in this log)" % _log_path)

try:
    _objs = []
    for _o in gdb.objfiles():
        _objs.append("%s build-id=%s" % (
            getattr(_o, "filename", "?"),
            getattr(_o, "build_id", None) or "unknown"))
    _log("BUILD objfiles=%s STATE_OFF=%#x"
         % ("; ".join(_objs) or "none-exposed", STATE_OFF))
except Exception:
    _log("BUILD objfiles=unexposed STATE_OFF=%#x "
         "(build identity unbound; offset is one build's)" % STATE_OFF)

_TARGETS = [
    ("AREA-HANDLER", _AreaHandler, [
        "_ZN11CNWSMessage31HandlePlayerToServerAreaMessageEP10CNWSPlayerh",
        "CNWSMessage::HandlePlayerToServerAreaMessage",
    ]),
    ("VALIDATE", _Validate, [
        "_ZN13CServerExoApp19ValidatePlayerLoginEPv",
        "_ZN21CServerExoAppInternal19ValidatePlayerLoginEPv",
        "CServerExoApp::ValidatePlayerLogin",
        "CServerExoAppInternal::ValidatePlayerLogin",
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


def _location_count(bp):
    locs = getattr(bp, "locations", None)
    if locs is not None:
        try:
            return len(list(locs))
        except Exception:
            return None
    loc = getattr(bp, "location", None)
    return 1 if loc else None


_armed = []
_bps = []
for _label, _cls, _specs in _TARGETS:
    _done = None
    for _spec in _specs:
        try:
            _bp = _cls(_spec)
            if getattr(_bp, "pending", False):
                _bp.delete()
                continue
            _nloc = _location_count(_bp)
            if _nloc is not None and _nloc != 1:
                _log("AMBIGUOUS %s via %s locations=%s (refused)"
                     % (_label, _spec, _nloc))
                _bp.delete()
                continue
            _bp.silent = True
            _done = (_spec, _nloc, _bp)
            break
        except Exception:
            continue
    if _done:
        _armed.append(_label)
        _bps.append(_done[2])
        _log("ARMED %s via %s locations=%s"
             % (_label, _done[0],
                "unknown" if _done[1] is None else _done[1]))
    else:
        _log("UNRESOLVED %s — tried %s — DO NOT FIRE ENTRY"
             % (_label, ", ".join(_specs)))

if len(_armed) == len(_TARGETS):
    getattr(gdb, _REGISTRY_ATTR)["bps"] = _bps
    _log("READY armed %u/4 targets (%s); auto-continue on all hits"
         % (len(_armed), ", ".join(_armed)))
else:
    for _bp in _bps:
        try:
            _bp.delete()
        except Exception:
            pass
    getattr(gdb, _REGISTRY_ATTR)["bps"] = []
    _log("NOT-READY armed %u/4 targets (%s); partial set deleted — "
         "DO NOT FIRE ENTRY" % (len(_armed), ", ".join(_armed)))
end

info breakpoints
