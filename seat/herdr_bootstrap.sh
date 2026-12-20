#!/bin/bash
# herdr_bootstrap.sh -- idempotently put the DM seat
# supervisor into its herdr pane on xps-1. Safe to run any
# time: if the supervisor is already running in the pane,
# this is a no-op. The shared logic (herdr readiness wait,
# singleton lock, root-pane selection, exact-argv running
# check, checked error paths) lives in
# herdr_bootstrap_common.sh (#352).
#
# At boot this is run by herdr-dm-seat.service; by hand it
# is the repair command when the pane or workspace closed.
set -u

SEAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="dm-seat"
SUPERVISOR="$SEAT_DIR/seat_supervisor.sh"
CWD="$(dirname "$SEAT_DIR")"

# shellcheck source=herdr_bootstrap_common.sh
. "$SEAT_DIR/herdr_bootstrap_common.sh"
