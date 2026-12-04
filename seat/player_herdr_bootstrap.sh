#!/bin/bash
# player_herdr_bootstrap.sh -- idempotently put the player
# seat supervisor into its herdr pane on xps-1. Safe to run
# any time: if the supervisor is already running in the
# pane, this is a no-op. Mirrors herdr_bootstrap.sh (the DM
# seat's) with its own workspace label, so the two seats
# never share a pane.
#
# Steps:
#   1. the herdr server must be up (systemd: herdr.service);
#   2. find the workspace labeled "player-seat", create it
#      if missing (root pane = the seat pane);
#   3. if the pane's foreground process is not the player
#      supervisor, run the supervisor in the pane.
#
# At boot this is run by herdr-player-seat.service; by hand
# it is the repair command when the pane or workspace was
# closed.
set -u

HERDR="$HOME/.local/bin/herdr"
LABEL="player-seat"
SUPERVISOR="$HOME/nwn-dm-mcp/seat/player_seat_supervisor.sh"
CWD="$HOME/nwn-dm-mcp"

if ! "$HERDR" status 2>/dev/null | grep -q "status: running"; then
  echo "herdr server is not running; start it first:" >&2
  echo "  systemctl --user start herdr.service" >&2
  exit 1
fi

# Print "<workspace_id> <root_pane_id>" for the labeled
# workspace, or nothing.
find_seat_pane() {
  "$HERDR" workspace list 2>/dev/null | python3 -c "
import json, sys
doc = json.load(sys.stdin)
for ws in doc.get('result', {}).get('workspaces', []):
    if ws.get('label') == '$LABEL':
        print(ws.get('workspace_id', ''))
        break
" | while read -r wsid; do
    [ -n "$wsid" ] || continue
    "$HERDR" pane list 2>/dev/null | python3 -c "
import json, sys
doc = json.load(sys.stdin)
for pane in doc.get('result', {}).get('panes', []):
    if pane.get('workspace_id') == '$wsid':
        print(pane.get('pane_id', ''))
        break
"
  done | head -n 1
}

PANE="$(find_seat_pane)"
if [ -z "$PANE" ]; then
  echo "creating herdr workspace '$LABEL'"
  PANE="$("$HERDR" workspace create --cwd "$CWD" --label "$LABEL" \
    | python3 -c "
import json, sys
doc = json.load(sys.stdin)
print(doc['result']['root_pane']['pane_id'])
")"
fi
echo "player seat pane: $PANE"

if "$HERDR" pane process-info --pane "$PANE" 2>/dev/null \
    | grep -q "player_seat_supervisor.sh"; then
  echo "player seat supervisor already running in $PANE; nothing to do"
  exit 0
fi

echo "starting player seat supervisor in $PANE"
"$HERDR" pane run "$PANE" "exec $SUPERVISOR"
