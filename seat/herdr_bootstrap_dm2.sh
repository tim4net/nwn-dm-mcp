#!/bin/bash
# herdr_bootstrap_dm2.sh -- idempotently put the SECOND DM
# seat supervisor into its herdr pane on xps-1, with its
# own workspace label ("dm-seat2") so the two DM seats
# never share a pane. Shared logic lives in
# herdr_bootstrap_common.sh (#352).
#
# At boot this is run by herdr-dm-seat2.service; by hand it
# is the repair command. GATE: do NOT run this (and do not
# enable the unit) until the spike is free -- the first
# join connects a second DM in-world.
set -u

SEAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="dm-seat2"
SUPERVISOR="$SEAT_DIR/seat_supervisor_dm2.sh"
CWD="$(dirname "$SEAT_DIR")"

# shellcheck source=herdr_bootstrap_common.sh
. "$SEAT_DIR/herdr_bootstrap_common.sh"
