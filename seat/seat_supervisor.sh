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

seat_status() {
  python3 "$DM_REMOTE" --config "$CONFIG" status 2>/dev/null
}

seat_in_world() {
  seat_status | grep -q "phase: in-world"
}

# Zombie detection (Dec 10, 2026): after a spike restart both
# DM seats claimed phase in-world for hours on half-open
# sessions -- phase alone is client-side state and never
# notices the server went away. A live in-world seat keeps
# receiving frames; if frames_in has not advanced for
# STALL_LIMIT consecutive checks, the session is a zombie:
# disconnect it so the loop below reconnects fresh.
STALL_LIMIT=5
prev_frames=""
stall_count=0

log "seat supervisor starting (target port $PORT, config $CONFIG)"
while true; do
  status_text="$(seat_status)"
  if echo "$status_text" | grep -q "phase: in-world"; then
    frames="$(echo "$status_text" \
      | sed -n 's/.*Frames in\/out: \([0-9]*\)\/.*/\1/p')"
    if [ -n "$frames" ] && [ "$frames" = "$prev_frames" ]; then
      stall_count=$((stall_count + 1))
    else
      stall_count=0
    fi
    prev_frames="$frames"
    if [ "$stall_count" -ge "$STALL_LIMIT" ]; then
      log "seat zombie: phase in-world but frames_in stuck at $frames for $stall_count checks; disconnecting to force reconnect"
      python3 "$DM_REMOTE" --config "$CONFIG" call dm_disconnect \
        >>"$LOG" 2>&1
      stall_count=0
      prev_frames=""
      sleep 10
      continue
    fi
    sleep "$CHECK_EVERY"
    continue
  fi
  stall_count=0
  prev_frames=""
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
