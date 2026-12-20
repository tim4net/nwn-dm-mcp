#!/bin/bash
# Launch the NWN DM MCP server over stdio with the operator
# configuration from ~/.config/nwn-dm-mcp/env.
#
# The env file is KEY=VALUE lines (systemd EnvironmentFile
# format). Values may contain spaces (the default CD key path
# does), so they are loaded with a read loop instead of shell
# sourcing, which would split them.
#
# Strict parsing (#355): final line without trailing newline
# is read; CRLF is stripped; one pair of surrounding single
# or double quotes is removed (systemd behaviour); leading
# whitespace on keys is trimmed; invalid keys, duplicate
# keys, and keys outside the NWN_* allowlist are refused by
# line number (the env file must not set PYTHONPATH/PATH/
# PYTHONOPTIMIZE and change which code runs). The module is
# pinned to the src tree beside this script when present,
# never resolved from cwd or an ambient PYTHONPATH.
set -e
ENV_FILE="${NWN_DM_ENV_FILE:-$HOME/.config/nwn-dm-mcp/env}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SEEN=" "
LINENO_N=0
while IFS="=" read -r key value || [ -n "$key" ]; do
    LINENO_N=$((LINENO_N + 1))
    value="${value%$'\r'}"
    key="${key%$'\r'}"
    key="${key#"${key%%[![:space:]]*}"}"
    case "$key" in
        ""|\#*) continue ;;
    esac
    if ! printf "%s" "$key" | grep -Eq "^[A-Za-z_][A-Za-z0-9_]*$"; then
        echo "run-stdio: $ENV_FILE line $LINENO_N: invalid key" >&2
        exit 1
    fi
    case "$key" in
        NWN_*) ;;
        *)
            echo "run-stdio: $ENV_FILE line $LINENO_N: key $key not in NWN_* allowlist" >&2
            exit 1
            ;;
    esac
    case "$SEEN" in
        *" $key "*)
            echo "run-stdio: $ENV_FILE line $LINENO_N: duplicate key $key" >&2
            exit 1
            ;;
    esac
    SEEN="$SEEN$key "
    case "$value" in
        \"*\") value="${value#\"}"; value="${value%\"}" ;;
        \'*\') value="${value#\'}"; value="${value%\'}" ;;
    esac
    export "$key=$value"
done < "$ENV_FILE"
unset PYTHONOPTIMIZE
if [ -d "$SCRIPT_DIR/../src/nwn_dm_mcp" ]; then
    PINNED_PATH="$SCRIPT_DIR/../src"
elif [ -d "$SCRIPT_DIR/src/nwn_dm_mcp" ]; then
    PINNED_PATH="$SCRIPT_DIR/src"
else
    PINNED_PATH=""
fi
exec env PYTHONPATH="$PINNED_PATH" PYTHONSAFEPATH=1 \
    python3 -m nwn_dm_mcp "$@"
