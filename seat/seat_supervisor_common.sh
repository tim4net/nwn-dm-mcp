#!/bin/bash
# seat_supervisor_common.sh -- shared seat supervisor loop
# (#352). Sourced by seat_supervisor.sh,
# player_seat_supervisor.sh, and seat_supervisor_dm2.sh after
# each wrapper sets its seat identity:
#
#   SEAT_LABEL            log/label name (dm, player, dm2)
#   SEAT_CONFIG           driver config path
#   SEAT_STATE_DIR        supervisor state/log directory
#   SEAT_LOG_NAME         log file basename in the state dir
#   SEAT_PORT             validated target port (wrapper
#                         resolves its OWN per-seat env var)
#   SEAT_PORT_VAR         that env var name, for error text
#   SEAT_STATUS_KIND      dm (dm_remote status) or player
#                         (dm_remote call player_status)
#   SEAT_CONNECT_TOOL     dm_connect or player_connect
#   SEAT_EXPECTED_ACCOUNT account the status Target line
#                         must name when in-world (may be
#                         empty only where the wrapper cannot
#                         know it; the target port is always
#                         verified)
#   connect_args()        function printing the connect
#                         --args JSON, built with a JSON
#                         encoder from the environment
#
# One shared loop is the fix for the divergence classes in
# #352: stale-daemon guard, bounded calls, named failure
# census, verified pid kill, singleton lock, bounded log,
# and the TERM trap now exist once, for every seat.
#
# Tuning (all validated, all optional):
#   SEAT_CHECK_EVERY / SEAT_RETRY_EVERY   seconds (60 / 180)
#   SEAT_CONNECT_SETTLE                   seconds (10)
#   SEAT_STATUS_TIMEOUT                   seconds (30)
#   SEAT_CONNECT_TIMEOUT                  seconds (180)
#   SEAT_ESCALATE_AFTER                   failures (3)
#   SEAT_LOG_MAX_BYTES                    bytes (1048576)
#   SEAT_DM_REMOTE                        dm_remote.py path
set -u

: "${SEAT_LABEL:?seat supervisor: SEAT_LABEL not set}"
: "${SEAT_CONFIG:?seat supervisor: SEAT_CONFIG not set}"
: "${SEAT_STATE_DIR:?seat supervisor: SEAT_STATE_DIR not set}"
: "${SEAT_LOG_NAME:?seat supervisor: SEAT_LOG_NAME not set}"
: "${SEAT_PORT?seat supervisor: SEAT_PORT not set}"
: "${SEAT_STATUS_KIND:?seat supervisor: SEAT_STATUS_KIND not set}"
: "${SEAT_CONNECT_TOOL:?seat supervisor: SEAT_CONNECT_TOOL not set}"
SEAT_PORT_VAR="${SEAT_PORT_VAR:-SEAT_PORT}"
SEAT_EXPECTED_ACCOUNT="${SEAT_EXPECTED_ACCOUNT:-}"
DM_REMOTE="${SEAT_DM_REMOTE:-$HOME/nwn-dm-mcp/tools/dm_remote.py}"
CHECK_EVERY="${SEAT_CHECK_EVERY:-60}"
RETRY_EVERY="${SEAT_RETRY_EVERY:-180}"
CONNECT_SETTLE="${SEAT_CONNECT_SETTLE:-10}"
STATUS_TIMEOUT="${SEAT_STATUS_TIMEOUT:-30}"
CONNECT_TIMEOUT="${SEAT_CONNECT_TIMEOUT:-180}"
ESCALATE_AFTER="${SEAT_ESCALATE_AFTER:-3}"
LOG_MAX_BYTES="${SEAT_LOG_MAX_BYTES:-1048576}"
LOG="$SEAT_STATE_DIR/$SEAT_LOG_NAME"

fail_config() {
  echo "seat supervisor ($SEAT_LABEL): $*" >&2
  exit 2
}

# Port: digits only, 1-65535. The old scripts interpolated
# the raw env value into hand-built JSON, so a bad value
# corrupted the connect args (or bent them) silently.
# Length-capped before any arithmetic: a 20-digit value
# overflowed the test-builtin range comparisons (both
# errored, the if read false) and was accepted. Leading
# zeros refused for the port because the identity check
# compares the Target port as a string.
case "$SEAT_PORT" in
  ''|*[!0-9]*|0*|??????*)
    fail_config "invalid $SEAT_PORT_VAR=$SEAT_PORT (want a port number 1-65535)" ;;
esac
if [ "$SEAT_PORT" -lt 1 ] || [ "$SEAT_PORT" -gt 65535 ]; then
  fail_config "invalid $SEAT_PORT_VAR=$SEAT_PORT (want a port number 1-65535)"
fi
# Seconds: decimal shape, integer part length-capped, and
# nonzero unless the caller allows zero. Zero used to pass:
# SEAT_STATUS_TIMEOUT=0 handed timeout(1) a zero bound,
# which disables the timeout entirely, and zero check/retry
# intervals busy-looped.
valid_seconds() {
  local val="$1" allow_zero="$2" int_part frac_part
  case "$val" in
    ''|*[!0-9.]*|*.*.*|.) return 1 ;;
  esac
  int_part="${val%%.*}"
  case "$int_part" in ???????*) return 1 ;; esac
  if [ "$allow_zero" != "1" ]; then
    frac_part="${val#*.}"
    [ "$frac_part" = "$val" ] && frac_part=""
    case "$int_part$frac_part" in
      *[!0]*) ;;
      *) return 1 ;;
    esac
  fi
  return 0
}
for _pair in "SEAT_CHECK_EVERY $CHECK_EVERY 0" \
             "SEAT_RETRY_EVERY $RETRY_EVERY 0" \
             "SEAT_CONNECT_SETTLE $CONNECT_SETTLE 1" \
             "SEAT_STATUS_TIMEOUT $STATUS_TIMEOUT 0" \
             "SEAT_CONNECT_TIMEOUT $CONNECT_TIMEOUT 0"; do
  set -- $_pair
  if ! valid_seconds "$2" "$3"; then
    fail_config "invalid $1=$2 (want seconds, e.g. 60 or 0.5)"
  fi
done
case "$ESCALATE_AFTER" in
  ''|*[!0-9]*|0|00*|??????????*)
    fail_config "invalid SEAT_ESCALATE_AFTER=$ESCALATE_AFTER (want a positive integer)" ;;
esac
case "$LOG_MAX_BYTES" in
  ''|*[!0-9]*|0|00*|?????????????*)
    fail_config "invalid SEAT_LOG_MAX_BYTES=$LOG_MAX_BYTES (want a positive integer)" ;;
esac
case "$SEAT_STATUS_KIND" in
  dm|player) ;;
  *) fail_config "invalid SEAT_STATUS_KIND=$SEAT_STATUS_KIND (want dm or player)" ;;
esac

if ! mkdir -p "$SEAT_STATE_DIR" "$SEAT_STATE_DIR/events"; then
  fail_config "cannot create state dir $SEAT_STATE_DIR"
fi
if [ ! -w "$SEAT_STATE_DIR" ]; then
  fail_config "state dir $SEAT_STATE_DIR is not writable"
fi

LOG_WARNED=0
rotate_log() {
  local size
  [ -f "$LOG" ] || return 0
  size=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
  case "$size" in ''|*[!0-9]*) size=0 ;; esac
  if [ "$size" -ge "$LOG_MAX_BYTES" ]; then
    mv -f "$LOG" "$LOG.1" 2>/dev/null || true
  fi
}

log() {
  local line
  rotate_log
  line="[$(date '+%Y-%m-%d %H:%M:%S %Z')] $*"
  echo "$line"
  if ! echo "$line" >>"$LOG" 2>/dev/null; then
    if [ "$LOG_WARNED" -eq 0 ]; then
      echo "seat supervisor ($SEAT_LABEL): WARNING cannot append to log $LOG" >&2
      LOG_WARNED=1
    fi
  else
    LOG_WARNED=0
  fi
}

# Singleton: a manual run beside the pane copy must not
# duplicate the loop (two supervisors fight over connect).
# The lock fd stays open for the life of the process.
exec 9>"$SEAT_STATE_DIR/supervisor.lock" || \
  fail_config "cannot open lock file in $SEAT_STATE_DIR"
if ! flock -n 9; then
  echo "seat supervisor ($SEAT_LABEL): another supervisor already holds $SEAT_STATE_DIR/supervisor.lock; not starting a duplicate" >&2
  exit 3
fi

# Heartbeat lives in the driver config state_dir, which is
# the daemon truth; the supervisor state dir is only the
# fallback when the config cannot be read (the status call
# will then surface the config error by name).
HEARTBEAT_FILE="$SEAT_STATE_DIR/heartbeat"
_config_state_dir=$(python3 -c '
import json, os, sys
try:
    with open(sys.argv[1]) as f:
        cfg = json.load(f)
    sd = cfg.get("state_dir")
    if isinstance(sd, str) and sd:
        print(os.path.expanduser(sd))
except Exception:
    pass
' "$SEAT_CONFIG" 2>/dev/null)
if [ -n "$_config_state_dir" ]; then
  HEARTBEAT_FILE="$_config_state_dir/heartbeat"
fi

# Every dm_remote call is time-bounded: a wedged daemon
# must stall one named log line, never the loop forever.
dm_remote_bounded() {
  local bound="$1"
  shift
  # 9>&- : children must not inherit the singleton lock fd.
  # An orphaned nap sleep used to hold the flock for up to
  # CHECK_EVERY after the supervisor exited, refusing the
  # restart that was supposed to replace it.
  timeout -k 5 "$bound" python3 "$DM_REMOTE" \
    --config "$SEAT_CONFIG" "$@" 9>&-
}

STATUS_CLASS=""
STATUS_DETAIL=""
seat_status() {
  local out rc line state="" phase="" account="" tport=""
  if [ "$SEAT_STATUS_KIND" = "player" ]; then
    out=$(dm_remote_bounded "$STATUS_TIMEOUT" \
      call player_status 2>&1)
  else
    out=$(dm_remote_bounded "$STATUS_TIMEOUT" status 2>&1)
  fi
  rc=$?
  STATUS_DETAIL=$(printf '%s\n' "$out" | head -n 1 | cut -c 1-200)
  if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then
    STATUS_CLASS="status-timeout"
    STATUS_DETAIL="status call exceeded ${STATUS_TIMEOUT}s"
    return 0
  fi
  if [ "$rc" -ne 0 ]; then
    STATUS_CLASS="status-error"
    STATUS_DETAIL="status rc=$rc: $STATUS_DETAIL"
    return 0
  fi
  # Anchored parse of the status header and Target lines.
  # The old unanchored substring grep read any output
  # mentioning the phase string (echoed args, another seat
  # in a shared config) as in-world.
  # Kind-specific header (a player seat must not accept a
  # dm-shaped status or vice versa), CR stripped (CRLF
  # output used to leave the CR on the target port), and
  # first matching line wins (a duplicated/trailing line
  # used to silently replace the real one).
  if [ "$SEAT_STATUS_KIND" = "player" ]; then
    _header_prefix="Player session state: "
  else
    _header_prefix="Session state: "
  fi
  while IFS= read -r line; do
    line="${line%$(printf "\\r")}"
    case "$line" in
      "$_header_prefix"*" (phase: "*")")
        if [ -z "$state" ]; then
          state="${line#*state: }"
          state="${state%% *}"
          phase="${line##*phase: }"
          phase="${phase%)}"
        fi
        ;;
      "Target: "*" @ "*":"*)
        if [ -z "$tport" ]; then
          account="${line#Target: }"
          account="${account%% @ *}"
          tport="${line##*:}"
        fi
        ;;
    esac
  done < <(printf '%s\n' "$out")
  if [ -z "$state" ] || [ -z "$phase" ]; then
    STATUS_CLASS="status-unparseable"
    STATUS_DETAIL="no anchored state line in status output: $STATUS_DETAIL"
    return 0
  fi
  if [ "$state" = "in-world" ] && [ "$phase" = "in-world" ]; then
    # Identity: an in-world daemon for the wrong account or
    # target port (the DM2 env-file trap) must not satisfy
    # this seat loop.
    if [ -n "$SEAT_EXPECTED_ACCOUNT" ] && \
       [ "$account" != "$SEAT_EXPECTED_ACCOUNT" ]; then
      STATUS_CLASS="wrong-identity"
      STATUS_DETAIL="in-world as account ${account:-<none>}, want $SEAT_EXPECTED_ACCOUNT"
      return 0
    fi
    if [ "$tport" != "$SEAT_PORT" ]; then
      STATUS_CLASS="wrong-identity"
      STATUS_DETAIL="in-world on target port ${tport:-<none>}, want $SEAT_PORT"
      return 0
    fi
    STATUS_CLASS="in-world"
    STATUS_DETAIL="account ${account:-<unverified>} port $tport"
    return 0
  fi
  STATUS_CLASS="not-in-world"
  STATUS_DETAIL="state=$state phase=$phase"
}

# Verify a pid really is this seat driver daemon before
# signalling it: cmdline must be the dm_remote daemon for
# this config. A recycled pid is never killed.
daemon_identity_ok() {
  local pid="$1" token seen_remote=0 seen_config=0 seen_daemon=0
  [ -r "/proc/$pid/cmdline" ] || return 1
  while IFS= read -r -d '' token; do
    case "$token" in
      "$DM_REMOTE"|*/dm_remote.py) seen_remote=1 ;;
      "$SEAT_CONFIG") seen_config=1 ;;
      _daemon) seen_daemon=1 ;;
    esac
  done <"/proc/$pid/cmdline"
  [ "$seen_remote" -eq 1 ] && [ "$seen_config" -eq 1 ] && \
    [ "$seen_daemon" -eq 1 ]
}

proc_starttime() {
  local stat rest
  stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 1
  rest="${stat##*) }"
  # Fields after comm: state is field 3, starttime 22.
  set -- $rest
  echo "${20:-}"
}

wait_pid_exit() {
  local pid="$1" tries=0
  while [ "$tries" -lt 50 ]; do
    kill -0 "$pid" 2>/dev/null || return 0
    sleep 0.1
    tries=$((tries + 1))
  done
  kill -0 "$pid" 2>/dev/null && return 1
  return 0
}

# Stale-daemon guard for EVERY seat (#23 parity): only a
# heartbeat that exists AND is stale (rc 3) triggers a
# restart; missing (rc 4) is never killed on. Returns
# nonzero when the stale daemon could not be cleared, so
# the loop backs off instead of racing a dying daemon.
restart_if_stale() {
  local out rc pid starttime
  out=$(dm_remote_bounded 10 stale-check 2>&1)
  rc=$?
  # rc 0 = heartbeat fresh, rc 4 = no heartbeat: healthy.
  # Any other rc (timeout, config error, missing binary)
  # used to return healthy too, silently disabling the
  # guard exactly when dm_remote was broken.
  if [ "$rc" -eq 0 ] || [ "$rc" -eq 4 ]; then
    return 0
  fi
  if [ "$rc" -ne 3 ]; then
    log "ERROR stale-check failed rc=$rc: $(printf '%s' "$out" | head -n 1 | cut -c 1-200)"
    return 2
  fi
  log "driver daemon heartbeat STALE ($out); restarting daemon"
  dm_remote_bounded 10 stop >>"$LOG" 2>&1 || true
  pid=$(awk 'NR==1 {print $1}' "$HEARTBEAT_FILE" 2>/dev/null)
  case "$pid" in
    ''|*[!0-9]*|0|???????????*)
      log "stale daemon heartbeat names no usable pid; not signalling anything"
      return 0
      ;;
  esac
  if ! kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  if ! daemon_identity_ok "$pid"; then
    log "ERROR stale heartbeat pid $pid is not this seat daemon (cmdline mismatch); refusing to kill a foreign/recycled pid"
    return 1
  fi
  starttime=$(proc_starttime "$pid")
  log "daemon pid $pid still alive after stop; terminating it"
  kill "$pid" 2>/dev/null || true
  if wait_pid_exit "$pid"; then
    return 0
  fi
  # Escalate only if it is still the same process instance.
  if daemon_identity_ok "$pid" && \
     [ "$(proc_starttime "$pid")" = "$starttime" ]; then
    log "daemon pid $pid ignored TERM; killing it"
    kill -9 "$pid" 2>/dev/null || true
    if wait_pid_exit "$pid"; then
      return 0
    fi
  fi
  log "ERROR daemon pid $pid still alive after TERM/KILL; backing off"
  return 1
}

FAIL_CLASS=""
FAIL_COUNT=0
note_failure() {
  local class="$1" detail="$2"
  if [ "$class" = "$FAIL_CLASS" ]; then
    FAIL_COUNT=$((FAIL_COUNT + 1))
  else
    FAIL_CLASS="$class"
    FAIL_COUNT=1
  fi
  log "failure class=$class count=$FAIL_COUNT: $detail"
  if [ "$FAIL_COUNT" -ge "$ESCALATE_AFTER" ] && \
     [ $((FAIL_COUNT % ESCALATE_AFTER)) -eq 0 ]; then
    log "ESCALATED failure class=$class has repeated $FAIL_COUNT times; seat $SEAT_LABEL needs attention (config $SEAT_CONFIG)"
  fi
}

clear_failures() {
  FAIL_CLASS=""
  FAIL_COUNT=0
}

backoff_seconds() {
  awk -v base="$RETRY_EVERY" -v n="$FAIL_COUNT" 'BEGIN {
    mult = 1
    for (i = 1; i < n && mult < 4; i++) mult *= 2
    printf "%s", base * mult
  }'
}

nap() {
  sleep "$1" 9>&- &
  wait $! 2>/dev/null
}

SHUTTING_DOWN=0
on_term() {
  [ "$SHUTTING_DOWN" -eq 1 ] && return 0
  SHUTTING_DOWN=1
  log "seat supervisor ($SEAT_LABEL) received termination; attempting clean daemon stop"
  dm_remote_bounded 10 stop >>"$LOG" 2>&1 || true
  log "seat supervisor ($SEAT_LABEL) exiting"
  exit 0
}
trap on_term TERM INT HUP

log "seat supervisor ($SEAT_LABEL) starting (target port $SEAT_PORT, config $SEAT_CONFIG, expected account ${SEAT_EXPECTED_ACCOUNT:-<unconfigured>})"
while true; do
  restart_if_stale
  _stale_rc=$?
  if [ "$_stale_rc" -ne 0 ]; then
    if [ "$_stale_rc" -eq 2 ]; then
      note_failure "stale-check-error" \
        "stale-check itself failed; guard cannot verify daemon"
    else
      note_failure "stale-daemon-uncleared" \
        "stale daemon could not be cleared safely"
    fi
    nap "$(backoff_seconds)"
    continue
  fi
  seat_status
  case "$STATUS_CLASS" in
    in-world)
      clear_failures
      nap "$CHECK_EVERY"
      ;;
    not-in-world)
      log "seat not in-world ($STATUS_DETAIL); attempting $SEAT_CONNECT_TOOL on port $SEAT_PORT"
      args=$(connect_args 2>>"$LOG")
      if [ -z "$args" ]; then
        note_failure "connect-args-error" \
          "connect args could not be built"
        nap "$(backoff_seconds)"
        continue
      fi
      rotate_log
      dm_remote_bounded "$CONNECT_TIMEOUT" call \
        "$SEAT_CONNECT_TOOL" --args "$args" >>"$LOG" 2>&1
      connect_rc=$?
      nap "$CONNECT_SETTLE"
      seat_status
      if [ "$STATUS_CLASS" = "in-world" ]; then
        log "seat is in-world ($STATUS_DETAIL, connect rc=$connect_rc)"
        clear_failures
        continue
      fi
      note_failure "connect-failed" \
        "connect rc=$connect_rc, then $STATUS_CLASS ($STATUS_DETAIL)"
      nap "$(backoff_seconds)"
      ;;
    *)
      # status-error / status-timeout / status-unparseable /
      # wrong-identity: named, counted, escalated -- and no
      # connect attempt. Hammering login against a broken
      # config or a wrong-identity daemon is how a seat
      # stays broken while looking busy.
      note_failure "$STATUS_CLASS" "$STATUS_DETAIL"
      nap "$(backoff_seconds)"
      ;;
  esac
done
