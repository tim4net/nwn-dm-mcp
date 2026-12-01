#!/bin/bash
# Launch the NWN DM MCP server over stdio with the operator
# configuration from ~/.config/nwn-dm-mcp/env.
#
# The env file is KEY=VALUE lines (systemd EnvironmentFile
# format). Values may contain spaces (the default CD key path
# does), so they are loaded with a read loop instead of shell
# sourcing, which would split them.
set -e
ENV_FILE="${NWN_DM_ENV_FILE:-$HOME/.config/nwn-dm-mcp/env}"
while IFS="=" read -r key value; do
    case "$key" in
        ""|\#*) continue ;;
    esac
    export "$key=$value"
done < "$ENV_FILE"
exec python3 -m nwn_dm_mcp
