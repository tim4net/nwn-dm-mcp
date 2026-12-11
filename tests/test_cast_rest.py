#!/usr/bin/env python3
"""Cast/rest test: the (6, 0x12) cast, (6, 0x23) spell-like
ability, (6, 0x10)/(6, 0x11) memorize pair, and (6, 0x0D)
rest builders' wire shapes, plus the session methods'
queue behaviour on a bare session. No connection is
made; sends land in the session's raw queue, which the
test drains and checks.

The wire map is CAST_REST_RESEARCH.md (spec layout
cross-checked against the Input handler's read
sequences). Rest is LIVE-PROVEN (2026-12-06 probe:
"You have begun to rest" from the spike, both the
length-fielded form below and the bare b"p\\x06\\x0d");
cast / memorize / SLA are spec-pinned and NOT yet
live-probed - the probe pass is the next step.

Run: python3 tests/test_cast_rest.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    CAST_FLAG_HAS_POSITION, CAST_FLAG_HAS_TARGET,
    CAST_FLAG_SPONTANEOUS, build_input_cast_spell,
    build_input_cast_spell_like_ability,
    build_input_memorize_spell, build_input_rest,
    build_input_unmemorize_spell, build_message)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def _body(raw):
    # build_message: b"p" + major + minor + u32 length + body.
    assert raw[:1] == b"p"
    ln = struct.unpack("<I", raw[3:7])[0]
    assert ln == 2 + 4 + len(raw[7:]), raw.hex()
    return raw[7:]


def main():
    # Rest: empty body + trailing zero byte.
    r = build_input_rest()
    assert r[:3] == b"p\x06\x0d", r.hex()
    assert _body(r) == b"\x00", r.hex()

    # Cast, self-cast (flags=0): DWORD + 4 BYTEs + WORD + trail.
    c = build_input_cast_spell(0x42, 0, 0, 0, 0, None, None, 0)
    assert c[:3] == b"p\x06\x12", c.hex()
    assert _body(c) == (struct.pack("<I", 0x42)
                        + bytes([0, 0, 0, 0])
                        + struct.pack("<H", 0) + b"\x00"), c.hex()

    # Cast with a target: OBJECTID follows the flag byte.
    c = build_input_cast_spell(0x42, 1, 0, 0,
                               CAST_FLAG_HAS_TARGET,
                               target=0x11223344)
    assert _body(c) == (struct.pack("<I", 0x42)
                        + bytes([1, 0, 0, CAST_FLAG_HAS_TARGET])
                        + struct.pack("<I", 0x11223344)
                        + struct.pack("<H", 0) + b"\x00"), c.hex()

    # Cast with a position: 3 floats follow the flag byte.
    c = build_input_cast_spell(0x42, 0, 0, 0,
                               CAST_FLAG_HAS_POSITION,
                               position=(1.0, 2.0, 3.0))
    assert _body(c) == (struct.pack("<I", 0x42)
                        + bytes([0, 0, 0, CAST_FLAG_HAS_POSITION])
                        + struct.pack("<fff", 1.0, 2.0, 3.0)
                        + struct.pack("<H", 0) + b"\x00"), c.hex()

    # Spontaneous bit rides the flags byte; target+position
    # together keep field order (oid, then vector, then WORD).
    flags = (CAST_FLAG_HAS_TARGET | CAST_FLAG_HAS_POSITION
             | CAST_FLAG_SPONTANEOUS)
    c = build_input_cast_spell(0x42, 0, 0, 0, flags,
                               target=0x11223344,
                               position=(1.0, 2.0, 3.0))
    assert _body(c) == (struct.pack("<I", 0x42)
                        + bytes([0, 0, 0, flags])
                        + struct.pack("<I", 0x11223344)
                        + struct.pack("<fff", 1.0, 2.0, 3.0)
                        + struct.pack("<H", 0) + b"\x00"), c.hex()
    try:
        build_input_cast_spell(0x42, 0, 0, 0,
                               CAST_FLAG_HAS_TARGET)
        raise AssertionError("target flag without target accepted")
    except ValueError:
        pass

    # Spell-like ability: DWORD + caster level + flags.
    s = build_input_cast_spell_like_ability(0x42, 5)
    assert s[:3] == b"p\x06\x23", s.hex()
    assert _body(s) == (struct.pack("<I", 0x42)
                        + bytes([5, 0]) + b"\x00"), s.hex()
    # SLA target form: OBJECTID after the flags byte.
    s = build_input_cast_spell_like_ability(
        0x42, 5, CAST_FLAG_HAS_TARGET, target=0x11223344)
    assert _body(s) == (struct.pack("<I", 0x42)
                        + bytes([5, CAST_FLAG_HAS_TARGET])
                        + struct.pack("<I", 0x11223344)
                        + b"\x00"), s.hex()
    # SLA ground form: Vector after the flags byte.
    s = build_input_cast_spell_like_ability(
        0x42, 5, CAST_FLAG_HAS_POSITION,
        position=(1.0, 2.0, 3.0))
    assert _body(s) == (struct.pack("<I", 0x42)
                        + bytes([5, CAST_FLAG_HAS_POSITION])
                        + struct.pack("<fff", 1.0, 2.0, 3.0)
                        + b"\x00"), s.hex()
    try:
        build_input_cast_spell_like_ability(
            0x42, 5, CAST_FLAG_HAS_TARGET)
        raise AssertionError("SLA target flag without "
                             "target accepted")
    except ValueError:
        pass

    # Memorize: BYTE class, DWORD spell, BYTE slot, BYTE
    # domain, BYTE meta.
    m = build_input_memorize_spell(0, 0x42, 2, 0, 0)
    assert m[:3] == b"p\x06\x10", m.hex()
    assert _body(m) == (bytes([0]) + struct.pack("<I", 0x42)
                        + bytes([2, 0, 0]) + b"\x00"), m.hex()

    # Unmemorize: 3 BYTEs.
    u = build_input_unmemorize_spell(0, 1, 2)
    assert u[:3] == b"p\x06\x11", u.hex()
    assert _body(u) == bytes([0, 1, 2]) + b"\x00", u.hex()

    # Session methods: gated pre-world, queued in-world.
    s = PlayerSession()
    for call in (lambda: s.rest(),
                 lambda: s.cast_spell(0x42, 0),
                 lambda: s.cast_spell_like_ability(0x42, 5)):
        try:
            call()
        except Exception:
            pass
        else:
            raise AssertionError("pre-world call accepted")
    s.state = "in-world"
    s.rest()
    s.cast_spell(0x42, 1, flags=CAST_FLAG_HAS_TARGET,
                 target=0x11223344)
    settle = s.cast_spell_like_ability(
        0x42, 5, flags=CAST_FLAG_HAS_POSITION,
        position=(1.0, 2.0, 3.0))
    assert settle == {"waited_s": 0.0, "age_s": None}, settle
    q = [s._raw_queue.get_nowait() for _ in range(3)]
    assert q[0] == build_input_rest(), q[0].hex()
    assert q[1] == build_input_cast_spell(
        0x42, 1, flags=CAST_FLAG_HAS_TARGET,
        target=0x11223344), q[1].hex()
    assert q[2] == build_input_cast_spell_like_ability(
        0x42, 5, flags=CAST_FLAG_HAS_POSITION,
        position=(1.0, 2.0, 3.0)), q[2].hex()

    print("test_cast_rest: ok")


if __name__ == "__main__":
    main()
