#!/bin/bash
# player_herdr_bootstrap.sh -- idempotently put the player
# seat supervisor into its herdr pane on xps-1, with its
# own workspace label so the seats never share a pane.
# Shared logic lives in herdr_bootstrap_common.sh (#352).
#
# At boot this is run by herdr-player-seat.service; by hand
# it is the repair command when the pane or workspace
# closed.
set -u

SEAT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="player-seat"
SUPERVISOR="$SEAT_DIR/player_seat_supervisor.sh"
CWD="$(dirname "$SEAT_DIR")"

# shellcheck source=herdr_bootstrap_common.sh
. "$SEAT_DIR/herdr_bootstrap_common.sh"
