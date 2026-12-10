#!/usr/bin/env python3
"""Cheat_RunScript builder test: the dm_runscript wire form
(15, 0x08) pinned byte-for-byte — CExoString script + OBJECTID
target, in the build_message 'p' form (COMMANDS.md §4).

Motivation (2026-12-10): the Full-Moon Watch trigger never
fired for Eltharion because the Nov 28 levee flags were still
set in the world DB and restored on module load; the fix is
dm_runscript rgx_a1_clrarc from the live DM seat, which needs
this exact message.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nwn_dm_mcp.protocol import build_cheat_runscript  # noqa: E402


def _body(raw):
    # build_message: b"p" + major + minor + u32 length + body.
    assert raw[:1] == b"p"
    ln = struct.unpack("<I", raw[3:7])[0]
    assert ln == 2 + 4 + len(raw[7:]), raw.hex()
    return raw[7:]


def main():
    # Default target is the module object (0).
    r = build_cheat_runscript("rgx_a1_clrarc")
    assert r[:3] == b"p\x0f\x08", r.hex()
    assert _body(r) == (struct.pack("<I", len("rgx_a1_clrarc"))
                        + b"rgx_a1_clrarc"
                        + struct.pack("<I", 0)), r.hex()

    # Explicit target rides as the trailing OBJECTID.
    r = build_cheat_runscript("rgx_a1_clrrite", 0x11223344)
    assert r[:3] == b"p\x0f\x08", r.hex()
    assert _body(r) == (struct.pack("<I", len("rgx_a1_clrrite"))
                        + b"rgx_a1_clrrite"
                        + struct.pack("<I", 0x11223344)), r.hex()

    # Empty script name still builds (the server rejects it,
    # the builder does not editorialize).
    r = build_cheat_runscript("")
    assert _body(r) == struct.pack("<I", 0) + struct.pack("<I", 0)
    print("test_cheat_runscript: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
