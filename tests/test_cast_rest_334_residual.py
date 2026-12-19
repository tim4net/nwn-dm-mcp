#!/usr/bin/env python3
"""#334 residual: cast/rest/memorize builder slice.

Run: python3 tests/test_cast_rest_334_residual.py
"""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    CAST_FLAG_HAS_POSITION, CAST_FLAG_HAS_TARGET,
    CAST_FLAG_SPONTANEOUS, OBJECT_INVALID,
    build_input_cast_spell, build_input_cast_spell_like_ability,
    build_input_memorize_spell, build_input_unmemorize_spell)

TGT = 0x11223344
POS = (1.0, 2.0, 3.0)


def refuses(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except ValueError:
        return
    except Exception as exc:
        raise AssertionError(
            f"{fn.__name__}{args!r}{kw!r} raised "
            f"{type(exc).__name__}, not ValueError")
    raise AssertionError(f"{fn.__name__}{args!r}{kw!r} did not refuse")


def main():
    # Legal forms stay byte-identical in shape.
    assert build_input_cast_spell(0x42, 0)
    assert build_input_cast_spell(
        0x42, 2, flags=CAST_FLAG_HAS_TARGET, target=TGT,
        spell_target_type=43)
    assert build_input_cast_spell(
        0x42, 0, flags=CAST_FLAG_HAS_POSITION, position=POS)
    assert build_input_cast_spell(
        0x42, 0, flags=(CAST_FLAG_HAS_TARGET
                        | CAST_FLAG_HAS_POSITION
                        | CAST_FLAG_SPONTANEOUS),
        target=TGT, position=POS)
    # Invalid target WITH position is the named at-location form.
    assert build_input_cast_spell(
        0x42, 0, flags=(CAST_FLAG_HAS_TARGET
                        | CAST_FLAG_HAS_POSITION),
        target=OBJECT_INVALID, position=POS)
    assert build_input_cast_spell_like_ability(0x42, 5)
    assert build_input_cast_spell_like_ability(
        0x42, 60, flags=CAST_FLAG_HAS_TARGET, target=TGT)
    assert build_input_memorize_spell(0, 0x42, 2, 0, 0)
    assert build_input_unmemorize_spell(0, 9, 2)

    # 1. spell_id masks in all three spell builders.
    for bad in (2**32 + 5, -1, True, 1.5, "5", None):
        refuses(build_input_cast_spell, bad, 0)
        refuses(build_input_cast_spell_like_ability, bad, 5)
        refuses(build_input_memorize_spell, 0, bad, 0)

    # 2. Cast/SLA target bypasses _oid_field.
    for bad in (0x1_0000_0005, True, 1.5, "5", -2):
        refuses(build_input_cast_spell, 0x42, 0,
                flags=CAST_FLAG_HAS_TARGET, target=bad)
        refuses(build_input_cast_spell_like_ability, 0x42, 5,
                flags=CAST_FLAG_HAS_TARGET, target=bad)

    # 3. flags validated first; unknown bits refuse.
    for bad in ("x", None, True, 256, -1, 0x08, 0x80, 0xFF):
        refuses(build_input_cast_spell, 0x42, 0, flags=bad,
                target=TGT)
        refuses(build_input_cast_spell_like_ability, 0x42, 5,
                flags=bad, target=TGT)
    # SPONTANEOUS is a cast bit, not pinned for SLA.
    refuses(build_input_cast_spell_like_ability, 0x42, 5,
            flags=CAST_FLAG_SPONTANEOUS)

    # 4. position Vec3 shape/value unsafe.
    for bad in ((1.0, 2.0), (1.0, 2.0, 3.0, 4.0), "abc",
                (math.nan, 0.0, 0.0), (math.inf, 0.0, 0.0),
                (True, 0.0, 0.0), (1e300, 0.0, 0.0), 5):
        refuses(build_input_cast_spell, 0x42, 0,
                flags=CAST_FLAG_HAS_POSITION, position=bad)
        refuses(build_input_cast_spell_like_ability, 0x42, 5,
                flags=CAST_FLAG_HAS_POSITION, position=bad)

    # 5. Enum/range fields bounded to pinned ranges.
    refuses(build_input_cast_spell, 0x42, 3)          # multi_class
    refuses(build_input_cast_spell, 0x42, 200)
    refuses(build_input_cast_spell, 0x42, 0, domain_level=10)
    refuses(build_input_cast_spell, 0x42, 0, domain_level=True)
    refuses(build_input_cast_spell, 0x42, 0, meta_type=64)
    refuses(build_input_cast_spell, 0x42, 0, meta_type=255)
    refuses(build_input_cast_spell, 0x42, 0,
            spell_target_type=65536)
    refuses(build_input_cast_spell, 0x42, 0,
            spell_target_type=True)
    refuses(build_input_cast_spell_like_ability, 0x42, 0)
    refuses(build_input_cast_spell_like_ability, 0x42, 61)
    refuses(build_input_cast_spell_like_ability, 0x42, True)
    refuses(build_input_memorize_spell, 3, 0x42, 0)
    refuses(build_input_memorize_spell, 0, 0x42, 64)
    refuses(build_input_memorize_spell, 0, 0x42, 0,
            domain_level=10)
    refuses(build_input_memorize_spell, 0, 0x42, 0, meta_type=64)
    refuses(build_input_unmemorize_spell, 3, 1, 0)
    refuses(build_input_unmemorize_spell, 0, 10, 0)
    refuses(build_input_unmemorize_spell, 0, 200, 0)
    refuses(build_input_unmemorize_spell, 0, 1, 64)

    # 6. HAS_TARGET + OBJECT_INVALID without position:
    # silent-origin trap, both cast builders, both
    # OBJECT_INVALID spellings (-1 and 0x7F000000).
    for invalid in (OBJECT_INVALID, -1, 0xFFFFFFFF):
        refuses(build_input_cast_spell, 0x42, 0,
                flags=CAST_FLAG_HAS_TARGET, target=invalid)
        refuses(build_input_cast_spell_like_ability, 0x42, 5,
                flags=CAST_FLAG_HAS_TARGET, target=invalid)
        # With position it is the named at-location form.
        assert build_input_cast_spell_like_ability(
            0x42, 5,
            flags=(CAST_FLAG_HAS_TARGET
                   | CAST_FLAG_HAS_POSITION),
            target=invalid, position=POS)

    print("test_cast_rest_334_residual: ok")


if __name__ == "__main__":
    main()
