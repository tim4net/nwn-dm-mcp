#!/usr/bin/env python3
"""Prototype entry point for the LibHydrogen wrapper.

The implementation lives in src/nwn_dm_mcp/hydrogen.py; this shim
re-exports it so the prototype scripts (dm_client.py, kx_selftest.py),
which import a sibling ``hydrogen`` module, share the exact same code
and loaded-library state instead of a copy that can drift.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "src"))

from nwn_dm_mcp.hydrogen import (  # noqa: E402,F401
    MAX_SECRETBOX_BYTES,
    SECRETBOX_HEADERBYTES,
    XXClient,
    XXServer,
    keygen,
    keygen_deterministic,
    load,
    secretbox_decrypt,
    secretbox_encrypt,
)
