#!/bin/bash
# player_seat_supervisor.sh -- keeps Saskia's own player
# seat connected to the spike server. Runs on xps-1 inside
# its own herdr pane (see player_herdr_bootstrap.sh and
# README.md). This is her first-party verification seat.
# The loop lives in seat_supervisor_common.sh (#352);
# this wrapper names the player seat identity.
#
# Everything goes through the player driver config, whose
# state_dir is its own: a separate driver daemon and MCP
# server from the DM seat, so either seat can restart
# without dropping the other.
#
# The connect arguments carry the seat configuration
# because the shared MCP env file holds the DM seat
# values. Every field is env-overridable (PLAYER_SEAT_*)
# and the JSON is built with a real encoder (#352: the old
# hand-built string corrupted on a quote/backslash in
# $HOME and baked identity into code). The world_db +
# bridge_tag pair is the placement/movement pair
# (PLAYER.md, Placement).
set -u

SEAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SEAT_LABEL="player"
SEAT_CONFIG="${PLAYER_SEAT_CONFIG:-$HOME/.config/nwn-dm-driver/player-driver.json}"
SEAT_STATE_DIR="${PLAYER_SEAT_STATE_DIR:-$HOME/.cache/nwn-player-driver}"
SEAT_LOG_NAME="player-seat-supervisor.log"
SEAT_PORT="${PLAYER_SEAT_PORT-51220}"
SEAT_PORT_VAR="PLAYER_SEAT_PORT"
SEAT_STATUS_KIND="player"
SEAT_CONNECT_TOOL="player_connect"
SEAT_EXPECTED_ACCOUNT="${PLAYER_SEAT_ACCOUNT:-playbot2}"
export SEAT_PORT SEAT_STATE_DIR

PLAYER_SEAT_HOST="${PLAYER_SEAT_HOST:-127.0.0.1}"
PLAYER_SEAT_PUBLIC_ID="${PLAYER_SEAT_PUBLIC_ID:-67MX9UHJ}"
PLAYER_SEAT_CHARACTER="${PLAYER_SEAT_CHARACTER:-legalplayer2}"
PLAYER_SEAT_CDKEY_INI="${PLAYER_SEAT_CDKEY_INI:-$HOME/nwn-dm-mcp-runtime/botwork/playbot2/cdkey.ini}"
PLAYER_SEAT_FLOOD_FILE="${PLAYER_SEAT_FLOOD_FILE:-$HOME/nwn-dm-mcp-runtime/flood_frames.txt}"
PLAYER_SEAT_WORLD_DB="${PLAYER_SEAT_WORLD_DB:-$HOME/nwn-spike/database/rougaroux_spike.sqlite3nwnxee}"
PLAYER_SEAT_BRIDGE_TAG="${PLAYER_SEAT_BRIDGE_TAG:-RGX_PC2}"
PLAYER_SEAT_EVENTS_FILE="${PLAYER_SEAT_EVENTS_FILE:-$SEAT_STATE_DIR/events/saskia-player.jsonl}"
PLAYER_SEAT_NAME="${PLAYER_SEAT_NAME:-saskia-player}"
PLAYER_SEAT_OWN_NAMES="${PLAYER_SEAT_OWN_NAMES:-Eltharion Moonwatcher}"
PLAYER_SEAT_MENTION_NAMES="${PLAYER_SEAT_MENTION_NAMES:-Saskia,Legal2}"
PLAYER_SEAT_IN_WORLD_TIMEOUT="${PLAYER_SEAT_IN_WORLD_TIMEOUT:-45}"
export PLAYER_SEAT_HOST PLAYER_SEAT_PUBLIC_ID \
  PLAYER_SEAT_CHARACTER PLAYER_SEAT_CDKEY_INI \
  PLAYER_SEAT_FLOOD_FILE PLAYER_SEAT_WORLD_DB \
  PLAYER_SEAT_BRIDGE_TAG PLAYER_SEAT_EVENTS_FILE \
  PLAYER_SEAT_NAME PLAYER_SEAT_OWN_NAMES \
  PLAYER_SEAT_MENTION_NAMES PLAYER_SEAT_IN_WORLD_TIMEOUT
export SEAT_EXPECTED_ACCOUNT

connect_args() {
  python3 -c '
import json, os
e = os.environ
print(json.dumps({
    "host": e["PLAYER_SEAT_HOST"],
    "port": int(e["SEAT_PORT"]),
    "account": e["SEAT_EXPECTED_ACCOUNT"],
    "public_id": e["PLAYER_SEAT_PUBLIC_ID"],
    "character": e["PLAYER_SEAT_CHARACTER"],
    "cdkey_ini": e["PLAYER_SEAT_CDKEY_INI"],
    "flood_file": e["PLAYER_SEAT_FLOOD_FILE"],
    "world_db": e["PLAYER_SEAT_WORLD_DB"],
    "bridge_tag": e["PLAYER_SEAT_BRIDGE_TAG"],
    "events_file": e["PLAYER_SEAT_EVENTS_FILE"],
    "seat_name": e["PLAYER_SEAT_NAME"],
    "own_names": e["PLAYER_SEAT_OWN_NAMES"],
    "mention_names": e["PLAYER_SEAT_MENTION_NAMES"],
    "in_world_timeout": int(e["PLAYER_SEAT_IN_WORLD_TIMEOUT"]),
}))
'
}

# shellcheck source=seat_supervisor_common.sh
. "$SEAT_DIR/seat_supervisor_common.sh"
