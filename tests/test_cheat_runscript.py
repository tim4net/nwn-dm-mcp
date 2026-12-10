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

from nwn_dm_mcp.protocol import (build_cheat_runscript,  # noqa: E402
                               build_dm_goto, build_dm_heal,
                               build_dm_select,
                               build_dm_kill,
                               build_dm_setvar_int)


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
                        + struct.pack("<I", 0) + b"\x00"), r.hex()

    # Explicit target rides as the trailing OBJECTID.
    r = build_cheat_runscript("rgx_a1_clrrite", 0x11223344)
    assert r[:3] == b"p\x0f\x08", r.hex()
    assert _body(r) == (struct.pack("<I", len("rgx_a1_clrrite"))
                        + b"rgx_a1_clrrite"
                        + struct.pack("<I", 0x11223344) + b"\x00"), r.hex()

    # Empty script name still builds (the server rejects it,
    # the builder does not editorialize).
    r = build_cheat_runscript("")
    assert _body(r) == (struct.pack("<I", 0) + struct.pack("<I", 0)
                        + b"\x00")
    print("test_cheat_runscript: ok")
    test_setvar()
    test_heal_kill()
    return 0


def test_heal_kill():
    # DM targeted verbs (31, 0x20 Heal / 0x21 Kill / 0x22 Goto /
    # 0x28 Select): OBJECTID + one trailing zero byte of framing
    # slack (COMMANDS.md section 2a; build_party_action arithmetic).
    # No slack = oid reads 0, silent no-effect (2026-12-10 finale).
    r = build_dm_heal(0x7ffffffe)
    assert r[:3] == b"p\x1f\x20", r.hex()
    assert _body(r) == struct.pack("<I", 0x7ffffffe) + b"\x00", r.hex()
    r = build_dm_kill(0x11223344)
    assert r[:3] == b"p\x1f\x21", r.hex()
    assert _body(r) == struct.pack("<I", 0x11223344) + b"\x00", r.hex()
    r = build_dm_goto(0x7ffffffe)
    assert r[:3] == b"p\x1f\x22", r.hex()
    assert _body(r) == struct.pack("<I", 0x7ffffffe) + b"\x00", r.hex()
    r = build_dm_select(0x11223344)
    assert r[:3] == b"p\x1f\x28", r.hex()
    assert _body(r) == struct.pack("<I", 0x11223344) + b"\x00", r.hex()
    print("test_dm_heal_kill: ok")


def test_setvar():
    # DM SetVar INT (31, 0x86): BYTE 0 + OBJECTID + CExoString
    # name + INT value. Module object is 0.
    r = build_dm_setvar_int(0, "RGX_ARC1_LEVEE_DONE", 0)
    assert r[:3] == b"p\x1f\x86", r.hex()
    assert _body(r) == (b"\x00" + struct.pack("<I", 0)
                        + struct.pack("<I", len("RGX_ARC1_LEVEE_DONE"))
                        + b"RGX_ARC1_LEVEE_DONE"
                        + struct.pack("<i", 0) + b"\x00"), r.hex()
    # Non-zero value + non-module target ride in the same slots.
    r = build_dm_setvar_int(0x7ffffff8, "RGX_ARC1_LEVEE2_DONE", 1)
    assert _body(r) == (b"\x00" + struct.pack("<I", 0x7ffffff8)
                        + struct.pack("<I", len("RGX_ARC1_LEVEE2_DONE"))
                        + b"RGX_ARC1_LEVEE2_DONE"
                        + struct.pack("<i", 1) + b"\x00"), r.hex()
    print("test_dm_setvar: ok")


if __name__ == "__main__":
    sys.exit(main())
