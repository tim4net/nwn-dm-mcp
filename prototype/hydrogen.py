#!/usr/bin/env python3
"""Prototype entry point for the LibHydrogen wrapper.

The implementation lives in src/nwn_dm_mcp/hydrogen.py; this shim
re-exports it so the prototype scripts (dm_client.py, kx_selftest.py),
which import a sibling ``hydrogen`` module, share the exact same code
and loaded-library state instead of a copy that can drift.

Trust boundary (#452 class 8): the audited src tree next to this
file is trusted code. Identity is checked before importing it: an
already-loaded ``nwn_dm_mcp`` from any other tree is refused before
anything runs, the expected implementation file must exist in the
audited tree, and the sys.path entry added for the import is
removed again afterwards so later imports are not silently
redirected into this tree.
"""
import os
import sys

_SRC = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
_IMPL = os.path.join(_SRC, "nwn_dm_mcp", "hydrogen.py")
if not os.path.isfile(_IMPL) or not os.path.isfile(
        os.path.join(_SRC, "nwn_dm_mcp", "__init__.py")):
    raise ImportError("prototype hydrogen shim: audited src tree not found")

_loaded = sys.modules.get("nwn_dm_mcp")
if _loaded is not None:
    _loaded_file = os.path.realpath(getattr(_loaded, "__file__", "") or "")
    if os.path.dirname(_loaded_file) != os.path.join(_SRC, "nwn_dm_mcp"):
        raise ImportError(
            "prototype hydrogen shim: nwn_dm_mcp already loaded from "
            "an unaudited tree")

_added = _SRC not in sys.path
if _added:
    sys.path.insert(0, _SRC)
try:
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
    import nwn_dm_mcp.hydrogen as _impl  # noqa: E402
finally:
    if _added and _SRC in sys.path:
        sys.path.remove(_SRC)

if os.path.realpath(_impl.__file__) != _IMPL:
    raise ImportError("prototype hydrogen shim: unexpected implementation path")
