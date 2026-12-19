#!/usr/bin/env python3
"""staging_specs residual audit #299 (2026-12-19 Lane A).

Defects on main dc0e2c2, reproduced before the fix:
- validators passed sheets that are not the pinned rigs
  (swapped trap skills, wrong wizard race/school/target,
  rogue fixture/tag/fresh fields unchecked);
- unbounded slots/abilities/points/hp/feat-spell ids/dex;
- totals helpers skipped rig validation;
- unknown/typo keys silently ignored, TRAP_ITEM unchecked;
- build commands could clobber the template, traverse,
  and read as a complete build+verify sequence;
- builders accepted (0,0,0) pickpocket, 1e38 positions,
  memorize slot 200, subskill 200;
- mutable module specs re-pinned validator defaults;
- stale census text; _main tracebacked on invalid spec.

Run: python3 tests/test_staging_specs_299_residual.py
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import staging_specs as ss  # noqa: E402
from staging_specs import (  # noqa: E402
    TRAP_RIG, WIZARD_RIG, ROGUE_RIG, TRAP_ITEM,
    validate_trap_rig, validate_wizard_rig,
    validate_rogue_rig, validate_trap_item,
    trap_rig_build_commands, set_trap_call,
    set_trap_skill_call, disable_trap_call,
    memorize_magic_missile_call, open_lock_total,
    pickpocket_total, pickpocket_call,
)


def expect_value_error(fn, label):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("expected ValueError: " + label)


def mutated(base, **kw):
    spec = copy.deepcopy(base)
    spec.update(kw)
    return spec


def main():
    # Pinned specs still validate; totals unchanged.
    assert validate_trap_rig() is True
    assert validate_wizard_rig() is True
    assert validate_rogue_rig() is True
    assert validate_trap_item() is True
    assert open_lock_total() == 5
    assert pickpocket_total() == 5

    # 1. Identity pinning: non-pinned sheets refuse.
    swapped = dict(TRAP_RIG["ranks"])
    del swapped[5], swapped[6], swapped[8]
    swapped[0] = 4
    swapped[1] = 4
    swapped[3] = 4
    expect_value_error(
        lambda: validate_trap_rig(
            mutated(TRAP_RIG, ranks=swapped)),
        "trap rig swapped skill set")
    for kw in ({"fixture": "fixtures/bic/other.bic"},
               {"tag": "OTHER"}, {"first_name": "Nope"},
               {"template": "fixtures/bic/other.bic"}):
        expect_value_error(
            lambda k=kw: validate_trap_rig(
                mutated(TRAP_RIG, **k)),
            "trap rig identity %r" % (kw,))
    for kw in ({"school": 1}, {"race": 0},
               {"fixture": "fixtures/bic/other.bic"},
               {"tag": "OTHER"},
               {"template": "fixtures/bic/other.bic"},
               {"memorized_l1": [107]},
               {"memorized_l1_target": 102}):
        expect_value_error(
            lambda k=kw: validate_wizard_rig(
                mutated(WIZARD_RIG, **k)),
            "wizard rig identity %r" % (kw,))
    for kw in ({"fixture": "fixtures/bic/other.bic"},
               {"tag": "OTHER"}, {"xp": 1}, {"gold": 1},
               {"items": 1}):
        expect_value_error(
            lambda k=kw: validate_rogue_rig(
                mutated(ROGUE_RIG, **k)),
            "rogue rig identity/fresh %r" % (kw,))

    # 2. Bounded numeric fields.
    expect_value_error(
        lambda: validate_wizard_rig(
            mutated(WIZARD_RIG, l1_slots_per_day=99)),
        "wizard 99 L1 slots")
    expect_value_error(
        lambda: validate_wizard_rig(mutated(
            WIZARD_RIG,
            abilities=dict(WIZARD_RIG["abilities"],
                           int=99))),
        "wizard Int 99")
    for bad_abilities in (
            dict(WIZARD_RIG["abilities"], str="999"),
            {k: v for k, v in
             WIZARD_RIG["abilities"].items() if k != "cha"},
            dict(WIZARD_RIG["abilities"], luck=10)):
        expect_value_error(
            lambda a=bad_abilities: validate_wizard_rig(
                mutated(WIZARD_RIG, abilities=a)),
            "wizard abilities %r" % (bad_abilities,))
    expect_value_error(
        lambda: validate_trap_rig(
            mutated(TRAP_RIG, skill_points_left=4)),
        "trap points left on top of full allowance")
    expect_value_error(
        lambda: validate_wizard_rig(
            mutated(WIZARD_RIG, skill_points_left=4)),
        "wizard points left")
    for base, validate in ((TRAP_RIG, validate_trap_rig),
                           (WIZARD_RIG,
                            validate_wizard_rig),
                           (ROGUE_RIG, validate_rogue_rig)):
        expect_value_error(
            lambda b=base, v=validate: v(
                mutated(b, hp=(999, 999))),
            "hp 999/999")
        expect_value_error(
            lambda b=base, v=validate: v(
                mutated(b, feats=[999999])),
            "feat id 999999")
    expect_value_error(
        lambda: validate_wizard_rig(mutated(
            WIZARD_RIG,
            known_l1=[102, 24, 107, 86, 165, 999999])),
        "known L1 id 999999")
    expect_value_error(
        lambda: validate_wizard_rig(
            mutated(WIZARD_RIG, known_l0=[999999])),
        "known L0 id 999999")
    expect_value_error(
        lambda: validate_rogue_rig(
            mutated(ROGUE_RIG, dex=999)),
        "rogue dex 999")

    # 3. Totals route through rig validation.
    expect_value_error(
        lambda: open_lock_total({"ranks": {9: 4},
                                 "dex": 13}),
        "open lock total on bare ranks")
    expect_value_error(
        lambda: pickpocket_total({"ranks": {13: 4},
                                  "dex": 999}),
        "pickpocket total on bare ranks, dex 999")

    # 4. Unknown/typo keys refuse; TRAP_ITEM validated.
    for base, validate in ((TRAP_RIG, validate_trap_rig),
                           (WIZARD_RIG,
                            validate_wizard_rig),
                           (ROGUE_RIG, validate_rogue_rig)):
        spec = mutated(base)
        spec["feats "] = []
        expect_value_error(
            lambda s=spec, v=validate: v(s),
            "typo key silently dropped")
    for kw in ({"module_verified": "yes"},
               {"module_verified": 1},
               {"resref": "nw_it_other"},
               {"label": ""}, {"provenance": ""},
               {"extra": 1}):
        expect_value_error(
            lambda k=kw: validate_trap_item(
                mutated(TRAP_ITEM, **k)),
            "trap item %r" % (kw,))

    # 5. Build commands cannot clobber/traverse, and the
    # docstring says the sequence is partial.
    expect_value_error(
        lambda: trap_rig_build_commands(mutated(
            TRAP_RIG, template=TRAP_RIG["fixture"])),
        "template == fixture clobber")
    for bad in ("/tmp/x.bic", "../x.bic",
                "fixtures/../../x.bic"):
        expect_value_error(
            lambda p=bad: trap_rig_build_commands(
                mutated(TRAP_RIG, fixture=p)),
            "build fixture path %r" % (bad,))
        expect_value_error(
            lambda p=bad: trap_rig_build_commands(
                mutated(TRAP_RIG, template=p)),
            "build template path %r" % (bad,))
    assert "PARTIAL" in trap_rig_build_commands.__doc__
    cmds = trap_rig_build_commands()
    assert cmds[0][1] == "tools/bic_builder.py"

    # 6. Call builders: plausible values only.
    expect_value_error(
        lambda: pickpocket_call(31337, 0, 0, 0),
        "pickpocket at (0,0,0)")
    for build in (
            lambda: set_trap_call(424243, 1e38, 0, 0),
            lambda: disable_trap_call(424242, 0, 1e38, 0),
            lambda: pickpocket_call(31337, 0, 0, -1e38)):
        expect_value_error(build, "1e38 position")
    assert pickpocket_call(31337, 320.0, 320.0, 0.0)
    expect_value_error(
        lambda: memorize_magic_missile_call(200),
        "memorize slot 200")
    expect_value_error(
        lambda: memorize_magic_missile_call(2),
        "memorize slot past rig 2 slots")
    assert memorize_magic_missile_call(1)["spell_slot"] == 1
    assert memorize_magic_missile_call(
        2, slots_per_day=3)["spell_slot"] == 2
    for bad in (2, 200, 255):
        expect_value_error(
            lambda s=bad: set_trap_skill_call(
                1.0, 2.0, 0.0, subskill=s),
            "subskill %r" % (bad,))
    assert set_trap_skill_call(
        1.0, 2.0, 0.0, subskill=1)["subskill"] == 1

    # 7. Mutating the module dict does not re-pin the
    # validator defaults; the mutated spec itself refuses.
    saved = TRAP_RIG["ranks"][15]
    try:
        TRAP_RIG["ranks"][15] = 0
        assert validate_trap_rig() is True
        expect_value_error(
            lambda: validate_trap_rig(TRAP_RIG),
            "mutated trap rig passed explicitly")
    finally:
        TRAP_RIG["ranks"][15] = saved
    for order in (ss.COUNTERSPELL_FIRE_ORDER,
                  ss.LOCKFLIP_FIRE_ORDER,
                  ss.PICKPOCKET_FIRE_ORDER,
                  ss.STORE_IDENTIFY_FIRE_ORDER,
                  ss.COUNTERSPELL_OPTION1):
        assert isinstance(order, tuple), order

    # 8. Census text current, stale split gone.
    with open(os.path.join(HERE, "..", "tools",
                           "staging_specs.py")) as fh:
        source = fh.read()
    assert "34/15/4/2" not in source
    flat = " ".join(source.replace("#", " ").split())
    assert "40 works / 11 partial / 2 missing / " \
        "2 not exercised" in flat

    # 9. _main refuses cleanly instead of tracebacking.
    pinned = ss._PINNED_TRAP_RIG
    saved_xp = pinned["xp"]
    try:
        pinned["xp"] = 1
        assert ss._main([]) == 2
    finally:
        pinned["xp"] = saved_xp
    assert ss._main([]) == 0

    print("test_staging_specs_299_residual: ok")


if __name__ == "__main__":
    main()
