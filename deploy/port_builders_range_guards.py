#!/usr/bin/env python3
"""Port: builders range guards (Glimmer PR #60, 2026-12-12).

BYTE/WORD wire fields raise out of range instead of
masking with & 0xFF / & 0xFFFF, which silently wrapped
(grid x=300 sent as 44, property_index=256 as 0) and
let the server act on a different cell/property than
the caller named. OBJECTID masking stays (high bit /
-1 OBJECT_INVALID are legitimate). In-range wire
bytes are unchanged.

Usage: port_builders_range_guards.py <dir-with-protocol.py>
Patches in place; every anchor must occur exactly once
(or the stated count for repeated grid x/y forms).
Idempotent: exits clean if already ported.
"""
import os
import sys

HELPERS = '''

def _byte_field(name, value) -> int:
    """Validate a BYTE wire field instead of masking it.

    Builders used to mask byte fields with & 0xFF, so an
    out-of-range value silently wrapped (grid x=300 sent
    as 44, property_index=256 as 0) and the server acted
    on a different cell/property than the caller named --
    the same silent-drop family as the use_item origin
    Vector and the cast target-without-flag trap
    (2026-12-11/12 builders audit, PR #60). Raise instead.
    OBJECTID masking stays: oids legitimately carry the
    high bit and -1 is the OBJECT_INVALID form."""
    if not isinstance(value, int) or isinstance(value, bool) \\
            or not 0 <= value <= 0xFF:
        raise ValueError(
            f"{name} must be a byte 0..255, got {value!r}")
    return value


def _word_field(name, value) -> int:
    """WORD twin of _byte_field (0..65535, no masking)."""
    if not isinstance(value, int) or isinstance(value, bool) \\
            or not 0 <= value <= 0xFFFF:
        raise ValueError(
            f"{name} must be a word 0..65535, got {value!r}")
    return value
'''

# (old, new, expected_count, name)
REPLACEMENTS = [
    ("+ bytes([flag_byte1 & 0xFF, flag_byte2 & 0xFF])",
     "+ bytes([_byte_field('flag_byte1', flag_byte1), "
     "_byte_field('flag_byte2', flag_byte2)])", 1, "walk bytes"),
    ("body + bytes([bool_bits & 0xFF]))",
     "body + bytes([_byte_field('bool_bits', bool_bits)]))",
     1, "walk bool_bits"),
    ("+ bytes([bit_byte & 0xFF]))",
     "+ bytes([_byte_field('bit_byte', bit_byte)]))",
     1, "use_object bit_byte"),
    ('+ struct.pack("<H", animation & 0xFFFF)',
     '+ struct.pack("<H", _word_field(\'animation\', animation))',
     1, "door animation"),
    ("+ bytes([x & 0xFF, y & 0xFF])",
     "+ bytes([_byte_field('x', x), _byte_field('y', y)])",
     4, "grid x/y (pickup/store/unequip/repository)"),
    ("bytes([value & 0xFF])",
     "bytes([_byte_field('value', value)])", 1, "store panel"),
    ("bytes([panel & 0xFF, fragment_byte([flag])]))",
     "bytes([_byte_field('panel', panel), fragment_byte([flag])]))",
     1, "gui panel"),
    ("+ bytes([property_index & 0xFF]))",
     "+ bytes([_byte_field('property_index', property_index)]))",
     1, "use_item property"),
    ("body += bytes([subproperty & 0xFF])",
     "body += bytes([_byte_field('subproperty', subproperty)])",
     1, "use_item subproperty"),
    ("+ bytes([multi_class & 0xFF, domain_level & 0xFF,\n"
     "                     meta_type & 0xFF, flags & 0xFF]))",
     "+ bytes([_byte_field('multi_class', multi_class),\n"
     "                     _byte_field('domain_level', domain_level),\n"
     "                     _byte_field('meta_type', meta_type),\n"
     "                     _byte_field('flags', flags)]))",
     1, "cast bytes"),
    ('body += struct.pack("<H", spell_target_type & 0xFFFF)',
     'body += struct.pack("<H", _word_field(\'spell_target_type\', '
     'spell_target_type))', 1, "cast target type"),
    ("+ bytes([caster_level & 0xFF, flags & 0xFF]))",
     "+ bytes([_byte_field('caster_level', caster_level), "
     "_byte_field('flags', flags)]))", 1, "SLA bytes"),
    ("body = (bytes([multi_class & 0xFF])",
     "body = (bytes([_byte_field('multi_class', multi_class)])",
     1, "memorize class"),
    ("+ bytes([spell_slot & 0xFF, domain_level & 0xFF,\n"
     "                     meta_type & 0xFF]))",
     "+ bytes([_byte_field('spell_slot', spell_slot),\n"
     "                     _byte_field('domain_level', domain_level),\n"
     "                     _byte_field('meta_type', meta_type)]))",
     1, "memorize bytes"),
    ("body = bytes([multi_class & 0xFF, spell_level & 0xFF,\n"
     "                  spell_slot & 0xFF])",
     "body = bytes([_byte_field('multi_class', multi_class),\n"
     "                  _byte_field('spell_level', spell_level),\n"
     "                  _byte_field('spell_slot', spell_slot)])",
     1, "unmemorize bytes"),
]


def main():
    d = sys.argv[1]
    pp = os.path.join(d, "protocol.py")
    text = open(pp).read()
    if "_byte_field" in text:
        print("PORT-SKIP already ported")
        return
    anchor = "\n\ndef build_dm_chat(text: str) -> bytes:"
    if text.count(anchor) != 1:
        raise SystemExit("port helpers: anchor count %d"
                         % text.count(anchor))
    text = text.replace(anchor, HELPERS + anchor)
    for old, new, want, name in REPLACEMENTS:
        n = text.count(old)
        if n != want:
            raise SystemExit(
                "port %s: anchor occurs %d times, want %d"
                % (name, n, want))
        text = text.replace(old, new)
    open(pp, "w").write(text)
    print("PORT-OK")


if __name__ == "__main__":
    main()
