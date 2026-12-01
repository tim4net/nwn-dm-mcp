"""Run the MCP server: python -m nwn_dm_mcp (stdio)."""
import sys

from .server import main

if __name__ == "__main__":
    sys.exit(main())
