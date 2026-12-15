#!/usr/bin/env python3
"""Staging-spec tests for #114 counterspell and
#115 traps desk prep (tools/staging_specs.py).

Run: python3 tests/test_staging_specs.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

from staging_specs import (  # noqa: E402
    OBJECT_INVALID, TRAP_RIG, TRAP_ITEM,
    COUNTERSPELL_CUE_SCRIPT,
    validate_trap_rig, trap_rig_build_commands,
    set_trap_call, disable_trap_call,
    counterspell_toggle,
)


def expect_value_error(fn, label):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("expected ValueError: " + label)


def main():
    # Trap rig: legal Rogue-1 shape, both trap skills.
    assert validate_trap_rig() is True
    assert TRAP_RIG["ranks"][15] == 4   # Set Trap
    assert TRAP_RIG["ranks"][2] == 4    # Disable Trap
    assert TRAP_RIG["ranks"][13] == 4   # Pick Pocket kept
    assert 21 not in TRAP_RIG["ranks"]  # Tumble dropped
    assert sum(TRAP_RIG["ranks"].values()) == 32
    assert TRAP_RIG["fixture"].endswith("rgxtrap1.bic")
    assert TRAP_RIG["tag"] == "RGX_TRAP1"

    # A rig without Set Trap (the rgxrogue1 shape)
    # must fail validation: that was the #115 gap.
    rogue = dict(TRAP_RIG)
    rogue["ranks"] = {2: 4, 5: 4, 6: 4, 8: 4,
                      9: 4, 13: 4, 14: 4, 21: 4}
    expect_value_error(lambda: validate_trap_rig(rogue),
                       "no Set Trap ranks")

    cmds = trap_rig_build_commands()
    assert cmds[0][1] == "tools/bic_builder.py"
    assert "--class" in cmds[0] and "8" in cmds[0]
    assert "RGX_TRAP1" in cmds[0]

    # Trap item resref is named but honestly flagged
    # as not yet module-verified.
    assert TRAP_ITEM["resref"] == "nw_it_trap001"
    assert TRAP_ITEM["module_verified"] is False

    # Set leg: OBJECT_INVALID oid is required shape.
    call = set_trap_call(10.0, 20.0, 0.0)
    assert call == {"skill": "set_trap",
                    "object_id": OBJECT_INVALID,
                    "x": 10.0, "y": 20.0, "z": 0.0}
    assert OBJECT_INVALID == 2130706432

    # Disable leg: real oid only.
    d = disable_trap_call(424242, 1.0, 2.0, 0.0)
    assert d["skill"] == "disable_trap"
    assert d["object_id"] == 424242
    expect_value_error(
        lambda: disable_trap_call(OBJECT_INVALID, 0, 0, 0),
        "disable on OBJECT_INVALID")

    # Counterspell: full form both directions; bare /
    # invalid oid refused before the wire.
    t = counterspell_toggle(777)
    assert t == {"mode": "counterspell", "object_id": 777}
    expect_value_error(lambda: counterspell_toggle(None),
                       "bare counterspell toggle")
    expect_value_error(
        lambda: counterspell_toggle(OBJECT_INVALID),
        "counterspell on OBJECT_INVALID")

    # Cue script path is the module-scripts file this
    # change adds; it must exist in the checkout.
    cue = os.path.join(HERE, "..", COUNTERSPELL_CUE_SCRIPT)
    assert os.path.isfile(cue), cue
    with open(cue) as fh:
        body = fh.read()
    assert "ActionCastSpellAtObject" in body
    assert "RGX_CS_SPELL" in body
    assert "RGX_CS_TARGET" in body

    print("test_staging_specs: ok")


if __name__ == "__main__":
    main()
