#!/bin/bash
# seat_supervisor.sh -- keeps Saskia's DM seat connected to the
# spike server. Runs on xps-1 inside a herdr pane (see
# herdr_bootstrap.sh and README.md in this directory).
#
# The loop is deliberately dumb:
#   * every CHECK_EVERY seconds, ask the local driver for the
#     session state;
#   * if the seat is in-world, do nothing;
#   * if not, try one dm_connect, then back off RETRY_EVERY
#     seconds before trying again.
#
# Staleness (#23): before the status call, check the driver
# daemon heartbeat file. A wedged daemon would otherwise
# stall the status call silently for its full timeout with
# no log line and no restart. stale-check does no socket
# I/O, so it cannot hang on the daemon it is checking.
# Only a heartbeat that exists AND is stale (rc 3) triggers
# a restart; a missing heartbeat (rc 4: no daemon yet, or a
# daemon predating heartbeat support) is never killed on.
#
# The backoff matters: when the driver daemon on Saskia's old
# VM setup died without a logout, the game server kept the
# Game Master session as a ghost and refused fresh logins for
# the same account ("unexpected login reply") until it reaped
# the silent session. Retrying every few minutes rides that
# out without hammering the login step, and the same loop
# reconnects after any later drop.
#
# The seat is held unconditionally rather than only while
# players are present: Tim's rule is "if players are in, the
# DM seat is in", and an always-on seat satisfies it without
# a presence oracle to get wrong.
#
# Everything goes through the xps-1-local driver config
# (~/.config/nwn-dm-driver/driver.json, template:
# seat/driver.local.json). The driver daemon and the MCP
# server both run on xps-1; there is no SSH hop and nothing
# in this loop lives on Saskia's VM.
set -u

DM_REMOTE="$HOME/nwn-dm-mcp/tools/dm_remote.py"
CONFIG="$HOME/.config/nwn-dm-driver/driver.json"
PORT="${DM_SEAT_PORT:-51220}"
CHECK_EVERY=60
RETRY_EVERY=180
STATE_DIR="$HOME/.cache/nwn-dm-driver"
LOG="$STATE_DIR/seat-supervisor.log"
mkdir -p "$STATE_DIR"

log() {
  local line
  line="[$(date '+%Y-%m-%d %H:%M:%S %Z')] $*"
  echo "$line"
  echo "$line" >>"$LOG"
}

seat_in_world() {
  python3 "$DM_REMOTE" --config "$CONFIG" status 2>/dev/null \
    | grep -q "phase: in-world"
}

restart_if_stale() {
  local out rc pid
  out=$(python3 "$DM_REMOTE" --config "$CONFIG" stale-check 2>/dev/null)
  rc=$?
  if [ "$rc" -ne 3 ]; then
    return 0
  fi
  log "driver daemon heartbeat STALE ($out); restarting daemon"
  timeout 10 python3 "$DM_REMOTE" --config "$CONFIG" stop \
    >>"$LOG" 2>&1 || true
  pid=$(awk "{print \$1}" "$STATE_DIR/heartbeat" 2>/dev/null)
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    log "daemon pid $pid still alive after stop; killing it"
    kill "$pid" 2>/dev/null || true
  fi
}

log "seat supervisor starting (target port $PORT, config $CONFIG)"
while true; do
  restart_if_stale
  if seat_in_world; then
    sleep "$CHECK_EVERY"
    continue
  fi
  log "seat not in-world; attempting dm_connect on port $PORT"
  python3 "$DM_REMOTE" --config "$CONFIG" call dm_connect \
    --args "{\"port\": $PORT}" >>"$LOG" 2>&1
  connect_rc=$?
  sleep 10
  if seat_in_world; then
    log "seat is in-world (dm_connect rc=$connect_rc)"
    continue
  fi
  log "still not in-world (dm_connect rc=$connect_rc); backing off ${RETRY_EVERY}s"
  sleep "$RETRY_EVERY"
done
