#!/bin/bash
# seat_supervisor_dm2.sh -- keeps the SECOND DM seat
# connected to the spike server, with its own driver
# config, state dir, and env file; runs on xps-1 inside
# its own herdr pane (label "dm-seat2", see
# herdr_bootstrap_dm2.sh). The loop lives in
# seat_supervisor_common.sh (#352); this wrapper names the
# DM2 identity.
#
# ENV RULE — the one thing that must not be missed: the
# driver daemon inherits its environment from whatever
# dm_remote process spawns it, and run-stdio.sh loads the
# MCP server env from NWN_DM_ENV_FILE (default the FIRST
# DM seat). This script exports the DM2 env file so the
# DM2 daemon launches with the DM2 account, key, and seat
# name. The DM2 daemon must be started by THIS supervisor:
# if the feed starts one first it loads the DM1 identity.
# The shared loop now verifies the in-world account
# (DM2_SEAT_ACCOUNT, default saskia2) and target port, so
# a wrong-identity daemon no longer satisfies the loop.
#
# DM2 has its OWN port variable, DM2_SEAT_PORT (#352):
# DM1 and DM2 used to share DM_SEAT_PORT, so retargeting
# one seat silently retargeted the other.
#
# GATE — staged, NOT enabled: do not enable
# herdr-dm-seat2.service or the dm-seat2 feed until the
# spike is free; the first join connects a second DM
# in-world.
set -u

# The DM2 daemon must launch with the DM2 env, not DM1.
export NWN_DM_ENV_FILE="${DM2_SEAT_ENV_FILE:-$HOME/.config/nwn-dm-mcp/env-dm2}"

SEAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SEAT_LABEL="dm2"
SEAT_CONFIG="${DM2_SEAT_CONFIG:-$HOME/.config/nwn-dm-driver/dm2-driver.json}"
SEAT_STATE_DIR="${DM2_SEAT_STATE_DIR:-$HOME/.cache/nwn-dm2-driver}"
SEAT_LOG_NAME="seat-supervisor.log"
SEAT_PORT="${DM2_SEAT_PORT-51220}"
SEAT_PORT_VAR="DM2_SEAT_PORT"
SEAT_STATUS_KIND="dm"
SEAT_CONNECT_TOOL="dm_connect"
SEAT_EXPECTED_ACCOUNT="${DM2_SEAT_ACCOUNT:-saskia2}"
export SEAT_PORT

connect_args() {
  python3 -c '
import json, os
print(json.dumps({"port": int(os.environ["SEAT_PORT"])}))
'
}

# shellcheck source=seat_supervisor_common.sh
. "$SEAT_DIR/seat_supervisor_common.sh"
