#!/bin/bash
# herdr_bootstrap_common.sh -- shared idempotent herdr
# bootstrap (#352). Sourced by herdr_bootstrap.sh,
# player_herdr_bootstrap.sh, and herdr_bootstrap_dm2.sh
# after each wrapper sets:
#
#   LABEL       herdr workspace label
#   SUPERVISOR  supervisor script path to run in the pane
#   CWD         workspace working directory
#
# Steps: wait for herdr readiness (bounded), find or create
# the labeled workspace root pane, and run the supervisor
# there unless its exact argv is already the pane
# foreground process. Every step is checked and fails
# named + nonzero; the systemd units restart on failure
# with a bounded burst, so a boot race or transient herdr
# failure no longer loses the seat permanently.
#
# Tuning (optional): SEAT_HERDR_BIN, SEAT_HERDR_WAIT_S
# (60), SEAT_HERDR_POLL_S (2), SEAT_HERDR_CALL_TIMEOUT (10),
# SEAT_BOOTSTRAP_LOCK_DIR.
set -u

: "${LABEL:?herdr bootstrap: LABEL not set}"
: "${SUPERVISOR:?herdr bootstrap: SUPERVISOR not set}"
: "${CWD:?herdr bootstrap: CWD not set}"
HERDR="${SEAT_HERDR_BIN:-$HOME/.local/bin/herdr}"
WAIT_S="${SEAT_HERDR_WAIT_S:-60}"
POLL_S="${SEAT_HERDR_POLL_S:-2}"
CALL_TIMEOUT="${SEAT_HERDR_CALL_TIMEOUT:-10}"

boot_fail() {
  echo "herdr bootstrap ($LABEL): $*" >&2
  exit 1
}

# Same shape as the supervisor tuning validation: decimal,
# integer part length-capped, nonzero. Zero poll busy-looped
# and zero call-timeout disabled timeout(1) entirely.
for _pair in "SEAT_HERDR_WAIT_S $WAIT_S" \
             "SEAT_HERDR_POLL_S $POLL_S" \
             "SEAT_HERDR_CALL_TIMEOUT $CALL_TIMEOUT"; do
  _name="${_pair%% *}"
  _val="${_pair#* }"
  case "$_val" in
    ''|*[!0-9.]*|*.*.*|.)
      boot_fail "invalid $_name=$_val (want seconds)" ;;
  esac
  _int_part="${_val%%.*}"
  case "$_int_part" in
    ???????*) boot_fail "invalid $_name=$_val (want seconds)" ;;
  esac
  _frac_part="${_val#*.}"
  [ "$_frac_part" = "$_val" ] && _frac_part=""
  case "$_int_part$_frac_part" in
    *[!0]*) ;;
    *) boot_fail "invalid $_name=$_val (want seconds)" ;;
  esac
done

herdr_bounded() {
  # 9>&- : children must not inherit the bootstrap lock fd.
  timeout -k 5 "$CALL_TIMEOUT" "$HERDR" "$@" 9>&-
}

# Singleton: a boot unit and a manual repair run must not
# both pass the checks and start two supervisors. The
# second run waits for the first, then re-checks
# idempotence against the finished state.
LOCK_DIR="${SEAT_BOOTSTRAP_LOCK_DIR:-${XDG_RUNTIME_DIR:-$HOME/.cache}/nwn-seat-bootstrap}"
mkdir -p "$LOCK_DIR" || boot_fail "cannot create lock dir $LOCK_DIR"
exec 9>"$LOCK_DIR/$LABEL.lock" || \
  boot_fail "cannot open lock file in $LOCK_DIR"
if ! flock -w 30 9; then
  boot_fail "another bootstrap for $LABEL holds the lock; giving up"
fi

# Readiness wait: After=herdr.service only orders unit
# start, not herdr accepting connections.
# Ceiling of WAIT_S: fractional values (.5, 2.5) used to
# make the arithmetic error out or truncate to zero wait.
_wait_int="${WAIT_S%%.*}"
_wait_frac="${WAIT_S#*.}"
[ "$_wait_frac" = "$WAIT_S" ] && _wait_frac=""
case "$_wait_frac" in
  *[!0]*) _wait_int=$(( ${_wait_int:-0} + 1 )) ;;
esac
deadline=$(( $(date +%s) + ${_wait_int:-0} ))
while true; do
  status_out=$(herdr_bounded status 2>&1)
  if printf '%s\n' "$status_out" | \
       grep -Eq '^status:[[:space:]]*running[[:space:]]*$'; then
    break
  fi
  if [ "$(date +%s)" -ge "$deadline" ]; then
    boot_fail "herdr server not ready within ${WAIT_S}s (last status: $(printf '%s' "$status_out" | head -n 1 | cut -c 1-160)); start it with: systemctl --user start herdr.service"
  fi
  sleep "$POLL_S" 9>&-
done

# Workspace lookup. Label/id travel via argv, never
# interpolated into the parser source. Duplicate labels
# are a named error, not a silent orphaning of all but
# the first. Prints "<workspace_id> <root_pane_id-or->".
ws_out=$(herdr_bounded workspace list 2>&1) || \
  boot_fail "herdr workspace list failed: $(printf '%s' "$ws_out" | head -n 1 | cut -c 1-160)"
ws_info=$(printf '%s' "$ws_out" | python3 -c '
import json, sys
label = sys.argv[1]
try:
    doc = json.load(sys.stdin)
    workspaces = doc["result"]["workspaces"]
    if not isinstance(workspaces, list):
        raise ValueError("workspaces is not a list")
except Exception as e:
    print("malformed workspace list: %s" % e, file=sys.stderr)
    sys.exit(4)
matches = [w for w in workspaces
           if isinstance(w, dict) and w.get("label") == label]
if len(matches) > 1:
    print("duplicate herdr workspaces labeled %r" % label,
          file=sys.stderr)
    sys.exit(3)
if not matches:
    print("- -")
    sys.exit(0)
ws = matches[0]
wsid = ws.get("workspace_id")
if not isinstance(wsid, str) or not wsid \
        or any(c.isspace() for c in wsid):
    print("workspace %r has no workspace_id" % label,
          file=sys.stderr)
    sys.exit(4)
root = ws.get("root_pane_id")
if not isinstance(root, str) or not root:
    rp = ws.get("root_pane")
    root = rp.get("pane_id") if isinstance(rp, dict) else None
if not isinstance(root, str) or not root \
        or any(c.isspace() for c in root):
    root = "-"
print(wsid, root)
' "$LABEL") || boot_fail "workspace lookup for $LABEL failed (see above)"
WSID="${ws_info%% *}"
ROOT_PANE="${ws_info#* }"

if [ "$WSID" = "-" ]; then
  echo "creating herdr workspace $LABEL"
  create_out=$(herdr_bounded workspace create \
    --cwd "$CWD" --label "$LABEL" 2>&1) || \
    boot_fail "herdr workspace create failed: $(printf '%s' "$create_out" | head -n 1 | cut -c 1-160)"
  PANE=$(printf '%s' "$create_out" | python3 -c '
import json, sys
try:
    doc = json.load(sys.stdin)
    pane = doc["result"]["root_pane"]["pane_id"]
    if not isinstance(pane, str) or not pane \
            or any(c.isspace() for c in pane):
        raise ValueError("root pane_id is empty or invalid")
except Exception as e:
    print("malformed workspace create reply: %s" % e,
          file=sys.stderr)
    sys.exit(4)
print(pane)
') || boot_fail "workspace create reply for $LABEL unusable (see above)"
else
  pane_out=$(herdr_bounded pane list 2>&1) || \
    boot_fail "herdr pane list failed: $(printf '%s' "$pane_out" | head -n 1 | cut -c 1-160)"
  # Root pane selection: the workspace-declared root when
  # present, else a pane flagged root, else the only pane,
  # else the unique :p1 pane. Anything else is ambiguous
  # and fails named instead of exec-ing the supervisor
  # into an arbitrary extra pane.
  PANE=$(printf '%s' "$pane_out" | python3 -c '
import json, sys
wsid, root = sys.argv[1], sys.argv[2]
try:
    doc = json.load(sys.stdin)
    panes = doc["result"]["panes"]
    if not isinstance(panes, list):
        raise ValueError("panes is not a list")
except Exception as e:
    print("malformed pane list: %s" % e, file=sys.stderr)
    sys.exit(4)
mine = [p for p in panes if isinstance(p, dict)
        and p.get("workspace_id") == wsid
        and isinstance(p.get("pane_id"), str)
        and p.get("pane_id")
        and not any(c.isspace() for c in p["pane_id"])]
if not mine:
    print("workspace %s has no panes" % wsid, file=sys.stderr)
    sys.exit(5)
if root != "-":
    if any(p["pane_id"] == root for p in mine):
        print(root)
        sys.exit(0)
    print("declared root pane %s not in workspace %s"
          % (root, wsid), file=sys.stderr)
    sys.exit(5)
def _is_root(p):
    # Only a real true flags root: the string "false" is
    # truthy in Python and used to flag a non-root pane.
    return any(p.get(k) is True or p.get(k) == "true"
               or p.get(k) == 1
               for k in ("is_root", "root", "root_pane"))
flagged = [p for p in mine if _is_root(p)]
if len(flagged) == 1:
    print(flagged[0]["pane_id"])
    sys.exit(0)
if len(mine) == 1:
    print(mine[0]["pane_id"])
    sys.exit(0)
first = [p for p in mine if p["pane_id"].endswith(":p1")]
if len(first) == 1:
    print(first[0]["pane_id"])
    sys.exit(0)
print("workspace %s has %d panes and no identifiable root pane"
      % (wsid, len(mine)), file=sys.stderr)
sys.exit(5)
' "$WSID" "$ROOT_PANE") || \
    boot_fail "root pane selection for $LABEL failed (see above)"
fi

if [ -z "$PANE" ]; then
  boot_fail "no seat pane resolved for $LABEL"
fi
echo "seat pane ($LABEL): $PANE"

proc_out=$(herdr_bounded pane process-info --pane "$PANE" 2>&1) || \
  boot_fail "herdr pane process-info failed: $(printf '%s' "$proc_out" | head -n 1 | cut -c 1-160)"
# Already-running means the supervisor exact argv is the
# pane foreground process -- an editor, tail, or shell
# whose command line merely mentions the script does not
# count. Handles JSON argv arrays/strings and plain text.
if printf '%s' "$proc_out" | python3 -c '
import json, sys
sup = sys.argv[1]
raw = sys.stdin.read()
accepted = {
    sup,
    "bash " + sup,
    "/bin/bash " + sup,
    "exec " + sup,
}
def argv_ok(argv):
    return (
        argv == [sup]
        or argv == ["bash", sup]
        or argv == ["/bin/bash", sup]
    )
try:
    doc = json.loads(raw)
except Exception:
    doc = None
if doc is not None:
    stack = [doc]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            if all(isinstance(x, str) for x in node) \
                    and argv_ok(node):
                sys.exit(0)
            stack.extend(node)
        elif isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, str):
            if node.strip() in accepted:
                sys.exit(0)
else:
    for line in raw.splitlines():
        if line.strip() in accepted:
            sys.exit(0)
sys.exit(1)
' "$SUPERVISOR"; then
  echo "seat supervisor already running in $PANE; nothing to do"
  exit 0
fi

echo "starting seat supervisor in $PANE"
printf -v supervisor_q '%q' "$SUPERVISOR"
run_out=$(herdr_bounded pane run "$PANE" "exec $supervisor_q" 2>&1) || \
  boot_fail "herdr pane run failed: $(printf '%s' "$run_out" | head -n 1 | cut -c 1-160)"
echo "seat supervisor started in $PANE ($LABEL)"
