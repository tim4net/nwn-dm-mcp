#!/bin/bash
# player_seat_supervisor.sh -- keeps Saskia's own player seat
# connected to the spike server. Runs on xps-1 inside its own
# herdr pane (see player_herdr_bootstrap.sh and README.md in
# this directory). This is her first-party verification seat:
# its inputs are hers and its outputs are read directly, so
# placement / movement measurements come from this seat, not
# from other rigs or secondhand reports.
#
# The loop mirrors the DM seat's supervisor:
#   * every CHECK_EVERY seconds, ask the player driver for
#     the session state;
#   * if the seat is in-world, do nothing;
#   * if not, try one player_connect, then back off
#     RETRY_EVERY seconds before trying again (the backoff
#     rides out the server's per-key reap after an unclean
#     drop - fresh logins are refused while a ghost session
#     is being reaped).
#
# Everything goes through the player driver config
# (~/.config/nwn-dm-driver/player-driver.json, template:
# seat/player-driver.local.json), whose state_dir is its
# own (~/.cache/nwn-player-driver): a separate driver
# daemon and MCP server process from the DM seat's, so
# either seat can restart without dropping the other.
#
# The connect arguments carry the seat's full configuration
# because the shared MCP env file (~/.config/nwn-dm-mcp/env)
# holds the DM seat's NWN_DM_* values. The world_db +
# bridge_tag arguments are the placement/movement pair
# (PLAYER.md, Placement): the connect seeds/reads the
# module location record, and player_move drives the
# seat's tagged creature (RGX_PC2) through the module
# bridge.
set -u

DM_REMOTE="$HOME/nwn-dm-mcp/tools/dm_remote.py"
CONFIG="$HOME/.config/nwn-dm-driver/player-driver.json"
PORT="${PLAYER_SEAT_PORT:-51220}"
CHECK_EVERY=60
RETRY_EVERY=180
STATE_DIR="$HOME/.cache/nwn-player-driver"
LOG="$STATE_DIR/player-seat-supervisor.log"
mkdir -p "$STATE_DIR/events"

CONNECT_ARGS="{\"host\": \"127.0.0.1\", \"port\": $PORT, \"account\": \"playbot2\", \"public_id\": \"67MX9UHJ\", \"character\": \"legalplayer2\", \"cdkey_ini\": \"$HOME/nwn-dm-mcp-runtime/botwork/playbot2/cdkey.ini\", \"flood_file\": \"$HOME/nwn-dm-mcp-runtime/flood_frames.txt\", \"world_db\": \"$HOME/nwn-spike/database/rougaroux_spike.sqlite3nwnxee\", \"bridge_tag\": \"RGX_PC2\", \"events_file\": \"$STATE_DIR/events/saskia-player.jsonl\", \"seat_name\": \"saskia-player\", \"own_names\": \"Eltharion Moonwatcher\", \"mention_names\": \"Saskia,Legal2\", \"in_world_timeout\": 45}"

log() {
  local line
  line="[$(date '+%Y-%m-%d %H:%M:%S %Z')] $*"
  echo "$line"
  echo "$line" >>"$LOG"
}

seat_status() {
  python3 "$DM_REMOTE" --config "$CONFIG" call player_status \
    2>/dev/null
}

seat_in_world() {
  seat_status | grep -q "phase: in-world"
}

# Zombie detection (Dec 10, 2026): after a spike restart the
# DM seats claimed phase in-world for hours on half-open
# sessions -- phase alone is client-side state and never
# notices the server went away. A live in-world seat keeps
# receiving frames; if frames_in has not advanced for
# STALL_LIMIT consecutive checks, the session is a zombie:
# disconnect it so the loop below reconnects fresh.
STALL_LIMIT=5
prev_frames=""
stall_count=0

log "player seat supervisor starting (target port $PORT, config $CONFIG)"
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
      log "player seat zombie: phase in-world but frames_in stuck at $frames for $stall_count checks; disconnecting to force reconnect"
      python3 "$DM_REMOTE" --config "$CONFIG" call player_disconnect \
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
  log "player seat not in-world; attempting player_connect on port $PORT"
  python3 "$DM_REMOTE" --config "$CONFIG" call player_connect \
    --args "$CONNECT_ARGS" >>"$LOG" 2>&1
  connect_rc=$?
  sleep 10
  if seat_in_world; then
    log "player seat is in-world (player_connect rc=$connect_rc)"
    continue
  fi
  log "still not in-world (player_connect rc=$connect_rc); backing off ${RETRY_EVERY}s"
  sleep "$RETRY_EVERY"
done
