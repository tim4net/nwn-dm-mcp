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
live-probed - the probe pass is the next step. The
bare rest form is a live-probe observation, not a
builder output, so it is not compared here; the
builder form is pinned by golden hex.

Every check goes through check()/refuses(), which
raise AssertionError explicitly, so python3 -O
evaluates the same witness as a plain run (#492).

Run: python3 tests/test_cast_rest.py
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    CAST_FLAG_HAS_POSITION, CAST_FLAG_HAS_TARGET,
    CAST_FLAG_SPONTANEOUS, OBJECT_INVALID,
    build_input_cast_spell,
    build_input_cast_spell_like_ability,
    build_input_memorize_spell, build_input_rest,
    build_input_unmemorize_spell)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

TGT = 0xA0B0C0D0
POS = (1.5, -2.25, 3.75)


def check(cond, label):
    if not cond:
        raise AssertionError(label)


def golden(raw, hexstr, label):
    check(raw.hex() == hexstr,
          f"{label}: got {raw.hex()} want {hexstr}")


def refuses(fn, needle, *args, **kw):
    """fn must raise ValueError naming needle; any other
    exception type, or a message for the wrong reason,
    is a failure."""
    try:
        fn(*args, **kw)
    except ValueError as exc:
        check(needle in str(exc),
              f"{fn.__name__}{args!r}{kw!r} refused "
              f"for wrong reason: {exc}")
        return
    except Exception as exc:
        raise AssertionError(
            f"{fn.__name__}{args!r}{kw!r} raised "
            f"{type(exc).__name__}: {exc}, not ValueError")
    raise AssertionError(
        f"{fn.__name__}{args!r}{kw!r} did not refuse")


def main():
    # Flag constants pinned numerically (#492 class 2):
    # expected bytes below are literal goldens, never
    # rebuilt from these constants.
    check(CAST_FLAG_HAS_TARGET == 0x01, "HAS_TARGET bit")
    check(CAST_FLAG_HAS_POSITION == 0x02,
          "HAS_POSITION bit")
    check(CAST_FLAG_SPONTANEOUS == 0x04, "SPONTANEOUS bit")
    check(OBJECT_INVALID == 0x7F000000, "OBJECT_INVALID")

    # Rest: length-fielded form, golden framing.
    golden(build_input_rest(),
           "70060d0700000000", "rest")

    # Cast bare, every field distinct and nonzero:
    # spell 0x11223344, multi 2, domain 9, meta 0x3F,
    # flags 0, spell_target_type 0xBEEF.
    golden(build_input_cast_spell(
               0x11223344, 2, 9, 0x3F, 0, None, None, 0xBEEF),
           "700612110000004433221102093f00efbe00",
           "cast bare")
    # Cast target: OBJECTID after the flag byte.
    golden(build_input_cast_spell(
               0x42, 1, 3, 5, CAST_FLAG_HAS_TARGET,
               target=TGT, spell_target_type=43),
           "700612150000004200000001030501d0c0b0a02b0000",
           "cast target")
    # Cast position: 3 floats after the flag byte.
    golden(build_input_cast_spell(
               0x01020304, 0, 0, 0, CAST_FLAG_HAS_POSITION,
               position=POS),
           "7006121d0000000403020100000002"
           "0000c03f000010c000007040000000",
           "cast position")
    # Cast combined + spontaneous: oid, vector, WORD.
    golden(build_input_cast_spell(
               0x42, 2, 9, 0x20,
               CAST_FLAG_HAS_TARGET
               | CAST_FLAG_HAS_POSITION
               | CAST_FLAG_SPONTANEOUS,
               target=0x11223344, position=(1.0, 2.0, 3.0),
               spell_target_type=0x1234),
           "70061221000000420000000209200744332211"
           "0000803f0000004000004040341200",
           "cast combined")
    # Module oid 0 is builder-legal (tool layer owns
    # target policy); pin the wire form so a masking
    # change is visible rather than silent.
    golden(build_input_cast_spell(
               0x42, 0, flags=CAST_FLAG_HAS_TARGET, target=0),
           "700612150000004200000000000001"
           "00000000000000",
           "cast target 0")

    # SLA bare / target / position / combined (#492
    # class 4: target and position positive forms).
    golden(build_input_cast_spell_like_ability(
               0x11223344, 60),
           "7006230d000000443322113c0000", "SLA bare")
    golden(build_input_cast_spell_like_ability(
               0x42, 5, CAST_FLAG_HAS_TARGET, target=TGT),
           "70062311000000420000000501d0c0b0a000",
           "SLA target")
    golden(build_input_cast_spell_like_ability(
               0x42, 7, CAST_FLAG_HAS_POSITION, position=POS),
           "70062319000000420000000702"
           "0000c03f000010c00000704000",
           "SLA position")
    # OBJECT_INVALID + position is the at-location form.
    golden(build_input_cast_spell_like_ability(
               0x42, 9,
               CAST_FLAG_HAS_TARGET | CAST_FLAG_HAS_POSITION,
               target=OBJECT_INVALID,
               position=(4.0, 5.0, 6.0)),
           "7006231d0000004200000009030000007f"
           "000080400000a0400000c04000",
           "SLA combined invalid+position")

    # Memorize / unmemorize, distinct nonzero fields.
    golden(build_input_memorize_spell(
               2, 0x11223344, 63, 9, 0x3F),
           "7006100f00000002443322113f093f00", "memorize")
    golden(build_input_unmemorize_spell(2, 9, 63),
           "7006110a00000002093f00", "unmemorize")

    # Flag/payload cross-product, message-pinned
    # (#492 class 6), both builders, both directions.
    for verb, fn, head in (
            ("cast", build_input_cast_spell, (0x42, 0)),
            ("SLA", build_input_cast_spell_like_ability,
             (0x42, 5))):
        refuses(fn, f"{verb} flags HAS_TARGET needs target",
                *head, flags=CAST_FLAG_HAS_TARGET)
        refuses(fn,
                f"{verb} flags HAS_POSITION needs position",
                *head, flags=CAST_FLAG_HAS_POSITION)
        refuses(fn, "target given without HAS_TARGET",
                *head, flags=0, target=TGT)
        refuses(fn, "position given without HAS_POSITION",
                *head, flags=0, position=POS)
        # Spontaneous-only / wrong-flag payloads too.
        refuses(fn, "target given without HAS_TARGET",
                *head, flags=CAST_FLAG_HAS_POSITION,
                target=TGT, position=POS)
        refuses(fn, "position given without HAS_POSITION",
                *head, flags=CAST_FLAG_HAS_TARGET,
                target=TGT, position=POS)
        # OBJECT_INVALID without position: origin trap.
        for invalid in (OBJECT_INVALID, -1, 0xFFFFFFFF):
            refuses(fn, "OBJECT_INVALID target",
                    *head, flags=CAST_FLAG_HAS_TARGET,
                    target=invalid)

    # Builder bad-shape matrix (#492 class 5): bool,
    # float, string, negative and over-range per field,
    # message-pinned to the field name.
    for bad in (True, 1.5, "5", -1, 2**32, None):
        refuses(build_input_cast_spell, "spell_id",
                bad, 0)
        refuses(build_input_cast_spell_like_ability,
                "spell_id", bad, 5)
        refuses(build_input_memorize_spell, "spell_id",
                0, bad, 0)
    for bad in (True, 1.5, "1", -1, 3, 256):
        refuses(build_input_cast_spell, "multi_class",
                0x42, bad)
        refuses(build_input_memorize_spell, "multi_class",
                bad, 0x42, 0)
        refuses(build_input_unmemorize_spell,
                "multi_class", bad, 1, 0)
    for bad in (True, 1.5, "1", -1, 10, 256):
        refuses(build_input_cast_spell, "domain_level",
                0x42, 0, domain_level=bad)
        refuses(build_input_memorize_spell, "domain_level",
                0, 0x42, 0, domain_level=bad)
        refuses(build_input_unmemorize_spell,
                "spell_level", 0, bad, 0)
    for bad in (True, 1.5, "1", -1, 64, 256):
        refuses(build_input_cast_spell, "meta_type",
                0x42, 0, meta_type=bad)
        refuses(build_input_memorize_spell, "meta_type",
                0, 0x42, 0, meta_type=bad)
    for bad in (True, 1.5, "1", -1, 64, 256):
        refuses(build_input_memorize_spell, "spell_slot",
                0, 0x42, bad)
        refuses(build_input_unmemorize_spell, "spell_slot",
                0, 1, bad)
    for bad in (True, 1.5, "5", -1, 0, 61, 256):
        refuses(build_input_cast_spell_like_ability,
                "caster_level", 0x42, bad)
    for bad in (True, 1.5, "1", -1, 65536):
        refuses(build_input_cast_spell,
                "spell_target_type", 0x42, 0,
                spell_target_type=bad)
    # Flags: coercion and unknown/reserved bits.
    for bad in (True, 1.5, "1", -1, 256, 0x08, 0x80):
        refuses(build_input_cast_spell, "flags",
                0x42, 0, flags=bad)
    for bad in (True, 1.5, "1", -1, 256, 0x04, 0x08):
        refuses(build_input_cast_spell_like_ability,
                "flags", 0x42, 5, flags=bad)
    # Target oid coercion.
    for bad in (True, 1.5, "5", -2, 2**32):
        refuses(build_input_cast_spell, "target",
                0x42, 0, flags=CAST_FLAG_HAS_TARGET,
                target=bad)
        refuses(build_input_cast_spell_like_ability,
                "target", 0x42, 5,
                flags=CAST_FLAG_HAS_TARGET, target=bad)
    # Position shape/value.
    for bad in ((1.0, 2.0), (1.0, 2.0, 3.0, 4.0), "abc",
                5, (math.nan, 0.0, 0.0),
                (0.0, math.inf, 0.0),
                (0.0, 0.0, -math.inf),
                (True, 0.0, 0.0), ("1", 0.0, 0.0),
                (1e300, 0.0, 0.0)):
        refuses(build_input_cast_spell, "position",
                0x42, 0, flags=CAST_FLAG_HAS_POSITION,
                position=bad)
        refuses(build_input_cast_spell_like_ability,
                "position", 0x42, 5,
                flags=CAST_FLAG_HAS_POSITION, position=bad)

    # Session leg (#492 classes 7-8): all five verbs
    # gated pre-world with exact SessionError message
    # and an empty queue after each refusal, then all
    # five queued in-world against golden bytes (never
    # builder output), queue empty after the drain.
    s = PlayerSession()
    check(s._raw_queue.empty(), "queue starts empty")
    gated = (
        ("rest", lambda: s.rest()),
        ("cast a spell", lambda: s.cast_spell(0x42, 1)),
        ("cast a spell-like ability",
         lambda: s.cast_spell_like_ability(0x42, 5)),
        ("memorize a spell",
         lambda: s.memorize_spell(0x42, 2)),
        ("unmemorize a spell",
         lambda: s.unmemorize_spell(4, 2)),
    )
    for what, call in gated:
        try:
            call()
        except SessionError as exc:
            check(str(exc) == f"cannot {what} while "
                              "session is disconnected",
                  f"pre-world {what}: {exc}")
        except Exception as exc:
            raise AssertionError(
                f"pre-world {what} raised "
                f"{type(exc).__name__}: {exc}")
        else:
            raise AssertionError(
                f"pre-world {what} accepted")
        check(s._raw_queue.empty(),
              f"queue leaked after pre-world {what}")

    s.state = "in-world"
    s.rest()
    s.cast_spell(0x42, 1, flags=CAST_FLAG_HAS_TARGET,
                 target=0x11223344)
    s.cast_spell_like_ability(
        0x42, 5, flags=CAST_FLAG_HAS_TARGET,
        target=0x11223344)
    s.memorize_spell(0x42, 2, multi_class=1,
                     domain_level=3, meta_type=5)
    s.unmemorize_spell(4, 2, multi_class=1)
    want = (
        "70060d0700000000",
        "70061215000000420000000100000144332211000000",
        "700623110000004200000005014433221100",
        "7006100f000000014200000002030500",
        "7006110a00000001040200",
    )
    got = []
    while not s._raw_queue.empty():
        got.append(s._raw_queue.get_nowait().hex())
    check(got == list(want),
          f"session queue: got {got} want {list(want)}")
    check(s._raw_queue.empty(), "queue empty after drain")

    print("test_cast_rest: ok")


if __name__ == "__main__":
    main()
