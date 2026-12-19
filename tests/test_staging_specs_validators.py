#!/usr/bin/env python3
"""staging_specs audit validators (2026-12-18 Lane A).

Defects on main debfdcb, reproduced before the fix:
- oid builders accepted >32-bit oids (protocol masks
  & 0xFFFFFFFF, so 2**32+5 targets oid 5 and
  OBJECT_INVALID+2**32 targets OBJECT_INVALID) and
  the 0xFFFFFFFF sentinel as a real object.
- memorize spell_slot / set-trap subskill accepted
  >255 though both ride a BYTE (server caps 0xFF).
- positions accepted 1e308 / huge ints though the
  wire field is FLOAT (float32 pack overflows).
- rig validators crashed KeyError/TypeError/
  AttributeError on malformed specs and accepted
  float/bool/negative ranks, unknown skill ids,
  wrong class/level, bool XP, float Int, duplicate
  known spells, float Dex (totals returned float).
- trap_rig_build_commands emitted non-string argv
  and dash-leading names (option injection).
- CLI ignored argv: --help ran the demo, exit 0.

Run: python3 tests/test_staging_specs_validators.py
"""
import copy
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

from staging_specs import (  # noqa: E402
    OBJECT_INVALID, TRAP_RIG, WIZARD_RIG, ROGUE_RIG,
    validate_trap_rig, validate_wizard_rig,
    validate_rogue_rig, trap_rig_build_commands,
    counterspell_toggle, cast_magic_missile_call,
    disable_trap_call, memorize_magic_missile_call,
    set_trap_skill_call, open_lock_total,
    pickpocket_total,
)


def expect_value_error(fn, label):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("expected ValueError: " + label)


def main():
    # Oids: real DWORD objects only.
    for bad in (2 ** 32 + 5, OBJECT_INVALID + 2 ** 32,
                0xFFFFFFFF, 10 ** 30):
        expect_value_error(
            lambda o=bad: counterspell_toggle(o),
            "counterspell oid %r" % (bad,))
        expect_value_error(
            lambda o=bad: cast_magic_missile_call(o),
            "cast oid %r" % (bad,))
    assert counterspell_toggle(0xFFFFFFFE)["object_id"] \
        == 0xFFFFFFFE

    # Slot/subskill are pinned-arm ranges (#299), not
    # bare BYTE ranges: rig has 2 L1 slots, subskill
    # arms are 0/1 only.
    for bad in (2, 256, 99999):
        expect_value_error(
            lambda s=bad: memorize_magic_missile_call(s),
            "spell_slot %r" % (bad,))
    for bad in (2, 256, 99999):
        expect_value_error(
            lambda s=bad: set_trap_skill_call(
                0, 0, 0, subskill=s),
            "subskill %r" % (bad,))
    assert memorize_magic_missile_call(1)["spell_slot"] == 1
    assert set_trap_skill_call(
        0, 0, 0, subskill=1)["subskill"] == 1

    # Positions must be area-plausible (#299), not just
    # packable as wire FLOAT.
    for bad in (1e308, -1e308, 10 ** 400, 3.5e38, 1e30):
        expect_value_error(
            lambda p=bad: disable_trap_call(5, p, 0, 0),
            "position %r" % (bad,))
    assert disable_trap_call(5, 320.0, 0, 0)["x"] == 320.0

    # Malformed specs raise ValueError, never crash.
    for validate in (validate_trap_rig,
                     validate_wizard_rig,
                     validate_rogue_rig):
        for bad in (None, [], "x", {}, {"ranks": "x"},
                    {"ranks": {1: "4"}}):
            expect_value_error(
                lambda v=validate, b=bad: v(b),
                "%s %r" % (validate.__name__, bad))

    # Trap rig type/shape confusion.
    def trap(**kw):
        spec = copy.deepcopy(TRAP_RIG)
        spec.update(kw)
        return spec

    float_ranks = {k: 4.0 for k in TRAP_RIG["ranks"]}
    expect_value_error(
        lambda: validate_trap_rig(trap(ranks=float_ranks)),
        "trap float ranks")
    neg = dict(TRAP_RIG["ranks"]); neg[99]=4; neg[21]=-4
    expect_value_error(
        lambda: validate_trap_rig(trap(ranks=neg)),
        "trap unknown skill + negative offset")
    bool_ranks = dict(TRAP_RIG["ranks"])
    bool_ranks[15] = True
    bool_ranks[21] = 3
    expect_value_error(
        lambda: validate_trap_rig(trap(ranks=bool_ranks)),
        "trap bool rank")
    expect_value_error(
        lambda: validate_trap_rig(trap(class_id=999)),
        "trap wrong class")
    expect_value_error(
        lambda: validate_trap_rig(trap(level=40)),
        "trap wrong level")
    expect_value_error(
        lambda: validate_trap_rig(trap(xp=False)),
        "trap bool xp")
    expect_value_error(
        lambda: validate_trap_rig(trap(feats=[0, 0])),
        "trap duplicate feats")
    assert validate_trap_rig() is True

    # Wizard rig type/shape confusion.
    def wiz(**kw):
        spec = copy.deepcopy(WIZARD_RIG)
        spec.update(kw)
        return spec

    expect_value_error(
        lambda: validate_wizard_rig(
            wiz(abilities=dict(WIZARD_RIG["abilities"],
                               int=16.5))),
        "wizard float Int")
    expect_value_error(
        lambda: validate_wizard_rig(wiz(known_l1=[107] * 6)),
        "wizard duplicate known L1")
    expect_value_error(
        lambda: validate_wizard_rig(wiz(level=True)),
        "wizard bool level")
    expect_value_error(
        lambda: validate_wizard_rig(wiz(level=2)),
        "wizard level 2 is not the Wizard-1 spec")
    expect_value_error(
        lambda: validate_wizard_rig(
            wiz(l1_slots_per_day=True)),
        "wizard bool slots")
    cross = dict(WIZARD_RIG["ranks"]); cross[9]=4; cross[7]=0
    expect_value_error(
        lambda: validate_wizard_rig(wiz(ranks=cross)),
        "wizard cross-class Open Lock 4")
    assert validate_wizard_rig() is True

    # Rogue rig + totals: Dex/ranks are ints, class pinned.
    def rogue(**kw):
        spec = copy.deepcopy(ROGUE_RIG)
        spec.update(kw)
        return spec

    expect_value_error(
        lambda: validate_rogue_rig(rogue(class_id=3)),
        "rogue wrong class")
    expect_value_error(
        lambda: open_lock_total(rogue(dex="13")),
        "open lock str Dex")
    expect_value_error(
        lambda: open_lock_total(rogue(dex=13.9)),
        "open lock float Dex")
    expect_value_error(
        lambda: pickpocket_total(rogue(dex=True)),
        "pickpocket bool Dex")
    assert open_lock_total() == 5
    assert isinstance(open_lock_total(), int)

    # Build commands: argv are strings, no option injection.
    expect_value_error(
        lambda: trap_rig_build_commands(
            trap(first_name="--help")),
        "build first_name option injection")
    expect_value_error(
        lambda: trap_rig_build_commands(
            trap(template=["x"])),
        "build template non-string")
    expect_value_error(
        lambda: trap_rig_build_commands(trap(tag="")),
        "build empty tag")
    cmds = trap_rig_build_commands()
    assert all(isinstance(a, str) for a in cmds[0])

    # CLI: --help is help, unknown args refuse.
    tool = os.path.join(HERE, "..", "tools",
                        "staging_specs.py")
    help_run = subprocess.run(
        [sys.executable, tool, "--help"],
        capture_output=True, text=True)
    assert help_run.returncode == 0, help_run
    assert "usage" in help_run.stdout.lower()
    assert "trap rig spec ok" not in help_run.stdout
    bad_run = subprocess.run(
        [sys.executable, tool, "--bogus"],
        capture_output=True, text=True)
    assert bad_run.returncode == 2, bad_run
    ok_run = subprocess.run(
        [sys.executable, tool],
        capture_output=True, text=True)
    assert ok_run.returncode == 0, ok_run
    assert "trap rig spec ok" in ok_run.stdout

    print("test_staging_specs_validators: ok")


if __name__ == "__main__":
    main()
