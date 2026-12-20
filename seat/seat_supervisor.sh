#!/bin/bash
# seat_supervisor.sh -- keeps Saskia's DM seat connected to
# the spike server. Runs on xps-1 inside a herdr pane (see
# herdr_bootstrap.sh and README.md in this directory).
#
# The loop itself lives in seat_supervisor_common.sh (#352:
# one shared loop so the stale-daemon guard, bounded calls,
# failure census, verified pid kill, singleton lock,
# bounded log, and TERM trap cannot diverge per seat).
# This wrapper only names the DM1 seat identity.
#
# The seat is held unconditionally rather than only while
# players are present: Tim's rule is "if players are in,
# the DM seat is in", and an always-on seat satisfies it
# without a presence oracle to get wrong. Everything goes
# through the xps-1-local driver config; the driver daemon
# and MCP server both run on xps-1, no SSH hop.
#
# DM_SEAT_ACCOUNT (optional but recommended): the account
# the in-world status Target line must name. The account
# itself lives in the MCP env file, which this script does
# not read, so identity verification needs it named here;
# the target port is verified regardless.
set -u

SEAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SEAT_LABEL="dm"
SEAT_CONFIG="${DM_SEAT_CONFIG:-$HOME/.config/nwn-dm-driver/driver.json}"
SEAT_STATE_DIR="${DM_SEAT_STATE_DIR:-$HOME/.cache/nwn-dm-driver}"
SEAT_LOG_NAME="seat-supervisor.log"
SEAT_PORT="${DM_SEAT_PORT-51220}"
SEAT_PORT_VAR="DM_SEAT_PORT"
SEAT_STATUS_KIND="dm"
SEAT_CONNECT_TOOL="dm_connect"
SEAT_EXPECTED_ACCOUNT="${DM_SEAT_ACCOUNT:-}"
export SEAT_PORT

connect_args() {
  python3 -c '
import json, os
print(json.dumps({"port": int(os.environ["SEAT_PORT"])}))
'
}

# shellcheck source=seat_supervisor_common.sh
. "$SEAT_DIR/seat_supervisor_common.sh"
