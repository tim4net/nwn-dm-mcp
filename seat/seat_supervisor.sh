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

log "seat supervisor starting (target port $PORT, config $CONFIG)"
while true; do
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
