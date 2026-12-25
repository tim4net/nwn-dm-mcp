"""nwn_dm_mcp - a protocol-level NWN:EE DM client as an MCP server.

Served over stdio by default, or HTTP POST with --http (which
requires the NWN_MCP_TOKEN environment variable); entry routes are
``python -m nwn_dm_mcp``, ``python -m nwn_dm_mcp.server``, and the
``nwn-dm-mcp`` console script. Importing this package stays light:
it carries only __version__ (pinned equal to the pyproject version
by tests/test_entry_points_704.py) and imports no session core.

The session core (protocol.py / session.py) is the packaged form of
the spike prototype in prototype/dm_client.py; see SPIKE.md and
AUTH.md for the reverse-engineering write-ups.
"""

__version__ = "0.1.0"
