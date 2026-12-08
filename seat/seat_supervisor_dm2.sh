#!/bin/bash
# seat_supervisor_dm2.sh -- keeps the SECOND DM seat (account
# saskia2, public id TMT96RCQ) connected to the spike server.
# Mirrors seat_supervisor.sh with its own driver config, state
# dir, and env file; runs on xps-1 inside its own herdr pane
# (label "dm-seat2", see herdr_bootstrap_dm2.sh).
#
# ENV RULE — the one thing that must not be missed: the driver
# daemon inherits its environment from whatever dm_remote
# process spawns it (tools/dm_remote.py ensure_daemon), and
# run-stdio.sh loads the MCP server env from NWN_DM_ENV_FILE
# (default ~/.config/nwn-dm-mcp/env, the FIRST DM seat). This
# script exports NWN_DM_ENV_FILE=$HOME/.config/nwn-dm-mcp/env-dm2
# so the DM2 daemon launches with the saskia2 account, key, and
# seat name — never the DM1 defaults. The DM2 daemon must be
# started by THIS supervisor. The dm-seat2 feed also calls
# ensure_daemon through POST /call: harmless once this
# supervisor has the daemon up, but if the feed ever starts a
# DM2 daemon first it would load the DM1 env, so do not enable
# the feed unit before the supervisor is running.
#
# GATE — staged 2026-12-07, NOT enabled: the #38 DM password
# route LANDED 2026-12-07 23:40 CT (env-dm2 sets NWN_DM_PASS_FILE
# to the DM1 spike password file; the driver reads it on connect).
# Do not enable herdr-dm-seat2.service or nwn-seat-feed@dm-seat2
# until the spike is free — the first join connects a second DM
# in-world.
#
# The loop is the same dumb loop as the DM1 supervisor: every
# CHECK_EVERY seconds ask the local driver for the session
# state; if in-world do nothing; if not, try one dm_connect,
# then back off RETRY_EVERY seconds. The backoff rides out the
# ghost-session reap window without hammering the login step.
set -u

# The DM2 daemon must launch with the DM2 env, not the DM1 default.
export NWN_DM_ENV_FILE="$HOME/.config/nwn-dm-mcp/env-dm2"

DM_REMOTE="$HOME/nwn-dm-mcp/tools/dm_remote.py"
CONFIG="$HOME/.config/nwn-dm-driver/dm2-driver.json"
PORT="${DM_SEAT_PORT:-51220}"
CHECK_EVERY=60
RETRY_EVERY=180
STATE_DIR="$HOME/.cache/nwn-dm2-driver"
LOG="$STATE_DIR/seat-supervisor.log"
mkdir -p "$STATE_DIR"
mkdir -p "$STATE_DIR/events"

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

log "dm2 seat supervisor starting (target port $PORT, config $CONFIG, env $NWN_DM_ENV_FILE)"
while true; do
  if seat_in_world; then
    sleep "$CHECK_EVERY"
    continue
  fi
  log "dm2 seat not in-world; attempting dm_connect on port $PORT"
  python3 "$DM_REMOTE" --config "$CONFIG" call dm_connect \
    --args "{\"port\": $PORT}" >>"$LOG" 2>&1
  connect_rc=$?
  sleep 10
  if seat_in_world; then
    log "dm2 seat is in-world (dm_connect rc=$connect_rc)"
    continue
  fi
  log "dm2 seat still not in-world (dm_connect rc=$connect_rc); backing off ${RETRY_EVERY}s"
  sleep "$RETRY_EVERY"
done
