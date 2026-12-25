"""Run the MCP server: python -m nwn_dm_mcp.

Stdio transport by default; --http serves HTTP POST instead and
requires the NWN_MCP_TOKEN environment variable. See --help.
"""
import sys

from .server import main

if __name__ == "__main__":
    sys.exit(main())
