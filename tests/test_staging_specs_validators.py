#!/usr/bin/env python3
"""staging_specs audit validators (#597).

Hardened against the eight audit classes: counted
checks that survive python3 -O with the same count,
per-builder oid matrices with the shipped
OBJECT_INVALID and position cap pinned as literals,
two-sided slot/subskill/property_index bounds with
type confusion, per-axis position matrices, malformed
spec matrices with refusal causes pinned (including
validate_trap_item, previously unimported here),
one-cause-per-leg rig confusion with literal pinned
specs, exact build argv, and exact CLI
stdout/stderr/returncode pins under a timeout.

Residuals pinned, not endorsed: the wizard
cross-class rank cap and the build-argv name check
sit behind identity pins, so a mutated spec refuses
on the pin before those branches can fire; only
pickpocket_call refuses the origin position;
memorize slots_per_day accepts up to 16, wider than
the wizard rig two slots.

Run: python3 tests/test_staging_specs_validators.py
"""
import copy
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import staging_specs as staging  # noqa: E402
from staging_specs import (  # noqa: E402
    OBJECT_INVALID, TRAP_RIG, TRAP_ITEM, WIZARD_RIG,
    ROGUE_RIG, validate_trap_rig, validate_trap_item,
    validate_wizard_rig, validate_rogue_rig,
    trap_rig_build_commands, counterspell_toggle,
    cast_magic_missile_call, disable_trap_call,
    set_trap_call, set_trap_skill_call,
    memorize_magic_missile_call,
    open_lock_call, pickpocket_call, open_lock_total,
    pickpocket_total,
)

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def expect_error(fn, label, cause=None):
    global CHECKS
    CHECKS += 1
    try:
        fn()
    except ValueError as exc:
        if cause is not None and cause not in str(exc):
            raise AssertionError(
                "%s: cause %r not in %r"
                % (label, cause, str(exc)))
        return
    raise AssertionError("expected ValueError: " + label)


def trap(**kw):
    spec = copy.deepcopy(TRAP_RIG)
    spec.update(kw)
    return spec


def wiz(**kw):
    spec = copy.deepcopy(WIZARD_RIG)
    spec.update(kw)
    return spec


def rogue(**kw):
    spec = copy.deepcopy(ROGUE_RIG)
    spec.update(kw)
    return spec


def test_shipped_literals_and_pinned_specs():
    check(OBJECT_INVALID == 2130706432,
          "OBJECT_INVALID shipped value")
    check(staging._POSITION_MAX == 1000.0,
          "position cap shipped value")
    check(staging.SPELL_MAGIC_MISSILE == 107, "spell id")
    check(TRAP_RIG["class_id"] == 8
          and TRAP_RIG["level"] == 1, "trap class/level")
    check(TRAP_RIG["ranks"] == {2: 4, 5: 4, 6: 4, 8: 4,
                                9: 4, 13: 4, 14: 4,
                                15: 4}, "trap ranks")
    check(TRAP_RIG["feats"] == [0, 3]
          and TRAP_RIG["hp"] == (7, 7), "trap feats/hp")
    check(WIZARD_RIG["class_id"] == 10
          and WIZARD_RIG["level"] == 1, "wiz class/level")
    check(WIZARD_RIG["abilities"] == {
        "str": 10, "dex": 13, "con": 12, "int": 16,
        "wis": 11, "cha": 14}, "wiz abilities")
    check(WIZARD_RIG["known_l1"] == [102, 24, 107, 86,
                                     165, 16], "wiz known")
    check(WIZARD_RIG["ranks"] == {1: 4, 7: 4, 12: 2,
                                  14: 2, 16: 4},
          "wiz ranks")
    check(ROGUE_RIG["class_id"] == 8
          and ROGUE_RIG["level"] == 1
          and ROGUE_RIG["dex"] == 13, "rogue pins")
    check(ROGUE_RIG["ranks"] == {2: 4, 5: 4, 6: 4, 8: 4,
                                 9: 4, 13: 4, 14: 4,
                                 21: 4}, "rogue ranks")
    check(TRAP_ITEM["resref"] == "nw_it_trap001"
          and TRAP_ITEM["module_verified"] is True,
          "trap item pins")


def test_oid_matrices():
    builders = [
        ("counterspell", lambda o: counterspell_toggle(o),
         "counterspell needs a caster oid"),
        ("cast", lambda o: cast_magic_missile_call(o),
         "cue cast needs a target oid"),
        ("disable", lambda o: disable_trap_call(o, 1, 2, 3),
         "disable leg needs a real trap oid"),
        ("set kit", lambda o: set_trap_call(o, 1, 2, 3),
         "set leg needs a real kit oid"),
        ("open lock", lambda o: open_lock_call(o, 1, 2, 3),
         "pick leg needs a real door oid"),
        ("pickpocket", lambda o: pickpocket_call(o, 1, 2, 3),
         "pickpocket leg needs a real target oid"),
    ]
    bad_oids = (0, -1, True, False, 1.0, "5", None,
                2130706432, 0xFFFFFFFF, 2 ** 32 + 5,
                2130706432 + 2 ** 32, 10 ** 30)
    for name, build, cause in builders:
        for bad in bad_oids:
            expect_error(lambda b=build, o=bad: b(o),
                         "%s oid %r" % (name, bad), cause)
    check(counterspell_toggle(0xFFFFFFFE) == {
        "mode": "counterspell",
        "object_id": 0xFFFFFFFE}, "counterspell exact")
    check(counterspell_toggle(1) == {
        "mode": "counterspell", "object_id": 1},
        "counterspell oid 1")
    check(cast_magic_missile_call(5) == {
        "spell_id": 107, "flags": 1, "target": 5,
        "multi_class": 0}, "cast exact")
    check(disable_trap_call(5, 1, 2, 3) == {
        "skill": "disable_trap", "object_id": 5,
        "x": 1, "y": 2, "z": 3}, "disable exact")
    check(set_trap_call(7, 1, 2, 3) == {
        "action": "use_item", "item_id": 7,
        "property_index": 0, "position": [1, 2, 3]},
        "set exact")
    check(open_lock_call(9, 1, 2, 3) == {
        "skill": "open_lock", "object_id": 9,
        "x": 1, "y": 2, "z": 3}, "open lock exact")
    check(pickpocket_call(9, 1, 2, 3) == {
        "skill": "pickpocket", "object_id": 9,
        "x": 1, "y": 2, "z": 3}, "pickpocket exact")


def test_slot_subskill_property_bounds():
    for bad in (-1, 2, 256, 99999, True, False, 1.0,
                "0", None):
        expect_error(
            lambda s=bad: memorize_magic_missile_call(s),
            "spell_slot %r" % (bad,),
            "needs a recorded L1 slot index")
        expect_error(
            lambda s=bad: set_trap_skill_call(
                1, 2, 3, subskill=s),
            "subskill %r" % (bad,),
            "set skill arm needs a subskill 0 or 1")
    check(memorize_magic_missile_call(0) == {
        "spell_id": 107, "spell_slot": 0,
        "multi_class": 0}, "memorize slot 0 exact")
    check(memorize_magic_missile_call(1) == {
        "spell_id": 107, "spell_slot": 1,
        "multi_class": 0}, "memorize slot 1 exact")
    for bad in (0, 17, -1, True, 2.0, "2", None):
        expect_error(
            lambda s=bad: memorize_magic_missile_call(
                0, slots_per_day=s),
            "slots_per_day %r" % (bad,),
            "slots_per_day must be int 1..16")
    check(memorize_magic_missile_call(
        0, slots_per_day=1)["spell_slot"] == 0,
        "slots_per_day 1 arm")
    check(memorize_magic_missile_call(
        15, slots_per_day=16)["spell_slot"] == 15,
        "slots_per_day 16 arm (residual width)")
    expect_error(
        lambda: memorize_magic_missile_call(
            1, slots_per_day=1),
        "slot at slots_per_day bound",
        "needs a recorded L1 slot index")
    check(set_trap_skill_call(1, 2, 3, subskill=0) == {
        "skill": "set_trap", "object_id": 2130706432,
        "subskill": 0, "x": 1, "y": 2, "z": 3},
        "set skill subskill 0 exact")
    check(set_trap_skill_call(1, 2, 3, subskill=1) == {
        "skill": "set_trap", "object_id": 2130706432,
        "subskill": 1, "x": 1, "y": 2, "z": 3},
        "set skill subskill 1 exact")
    for bad in (-1, 256, 99999, True, 1.0, "0", None):
        expect_error(
            lambda p=bad: set_trap_call(
                7, 1, 2, 3, property_index=p),
            "property_index %r" % (bad,),
            "set leg needs a property_index 0..255")
    check(set_trap_call(7, 1, 2, 3,
                        property_index=255) == {
        "action": "use_item", "item_id": 7,
        "property_index": 255, "position": [1, 2, 3]},
        "property_index 255 exact")


def test_position_matrices():
    bad_values = (1000.0001, -1000.0001, 1e30, 1e308,
                  -1e308, 10 ** 400, math.nan, math.inf,
                  -math.inf, True, "1", None)
    builders = [
        ("disable", lambda x, y, z:
         disable_trap_call(5, x, y, z),
         "disable leg position"),
        ("set", lambda x, y, z: set_trap_call(7, x, y, z),
         "set leg position"),
        ("set skill", lambda x, y, z:
         set_trap_skill_call(x, y, z),
         "set skill arm position"),
        ("open lock", lambda x, y, z:
         open_lock_call(9, x, y, z), "pick leg position"),
        ("pickpocket", lambda x, y, z:
         pickpocket_call(9, x, y, z),
         "pickpocket leg position"),
    ]
    for name, build, cause in builders:
        for axis in range(3):
            for bad in bad_values:
                pos = [1.0, 2.0, 3.0]
                pos[axis] = bad
                expect_error(
                    lambda b=build, p=tuple(pos): b(*p),
                    "%s axis %d %r" % (name, axis, bad),
                    cause)
        check(build(1000.0, -1000.0, 0) is not None,
              name + " exact cap arms")
        check(build(320.0, 0, 0) is not None,
              name + " interior arm")
    check(disable_trap_call(5, 1000.0, -1000.0, 0) == {
        "skill": "disable_trap", "object_id": 5,
        "x": 1000.0, "y": -1000.0, "z": 0},
        "disable cap exact")
    # Origin: only pickpocket refuses it (residual).
    check(disable_trap_call(5, 0, 0, 0)["x"] == 0,
          "disable origin allowed")
    expect_error(lambda: pickpocket_call(9, 0, 0, 0),
                 "pickpocket origin",
                 "not (0,0,0)")


def test_malformed_specs():
    validators = [
        ("trap rig", validate_trap_rig, TRAP_RIG),
        ("wizard rig", validate_wizard_rig, WIZARD_RIG),
        ("rogue rig", validate_rogue_rig, ROGUE_RIG),
    ]
    for name, validate, pinned in validators:
        for bad in (None, [], "x", 7, True):
            expect_error(lambda v=validate, b=bad: v(b),
                         "%s %r" % (name, bad),
                         "spec must be a dict")
        expect_error(lambda v=validate: v({}),
                     name + " empty",
                     "spec needs field")
        for bad_ranks in ("x", [1, 2], None, 4):
            spec = copy.deepcopy(pinned)
            spec["ranks"] = bad_ranks
            expect_error(lambda v=validate, s=spec: v(s),
                         "%s ranks %r" % (name, bad_ranks),
                         "ranks must be a dict")
        spec = copy.deepcopy(pinned)
        spec["ranks"] = {1: "4"}
        expect_error(lambda v=validate, s=spec: v(s),
                     name + " str rank",
                     "must be int 0..4")
        spec = copy.deepcopy(pinned)
        spec["bogus_key"] = 1
        expect_error(lambda v=validate, s=spec: v(s),
                     name + " extra key", "unknown keys")
        for key in ("class_id", "level", "ranks", "hp",
                    "feats", "xp"):
            spec = copy.deepcopy(pinned)
            del spec[key]
            expect_error(lambda v=validate, s=spec: v(s),
                         "%s missing %s" % (name, key),
                         "spec needs field %r" % key)
        spec = copy.deepcopy(pinned)
        spec["ranks"] = dict(pinned["ranks"])
        # False, not True: True == 1 would overwrite
        # the wizard Concentration key in place.
        spec["ranks"][False] = 4
        expect_error(lambda v=validate, s=spec: v(s),
                     name + " bool rank key",
                     "unknown skill id")
    check(validate_trap_rig() is True, "trap default")
    check(validate_wizard_rig() is True, "wiz default")
    check(validate_rogue_rig() is True, "rogue default")
    check(validate_trap_rig(trap()) is True, "trap copy")
    check(validate_wizard_rig(wiz()) is True, "wiz copy")
    check(validate_rogue_rig(rogue()) is True,
          "rogue copy")


def test_trap_item():
    check(validate_trap_item() is True, "item default")
    check(validate_trap_item(
        copy.deepcopy(TRAP_ITEM)) is True, "item copy")
    for bad in (None, [], "x", {}):
        expect_error(lambda b=bad: validate_trap_item(b),
                     "item %r" % (bad,))
    item = copy.deepcopy(TRAP_ITEM)
    item["extra"] = 1
    expect_error(lambda: validate_trap_item(item),
                 "item extra key", "unknown keys")
    for key in ("resref", "label", "provenance",
                "module_verified"):
        item = copy.deepcopy(TRAP_ITEM)
        del item[key]
        expect_error(lambda i=item: validate_trap_item(i),
                     "item missing " + key,
                     "spec needs field %r" % key)
    for key, bad, cause in (
            ("resref", "nw_it_trap002", "must be pinned"),
            ("resref", "", "must be pinned"),
            ("label", "", "non-empty string"),
            ("label", 7, "non-empty string"),
            ("provenance", "", "non-empty string"),
            ("provenance", None, "non-empty string"),
            ("module_verified", False, "must be True"),
            ("module_verified", 1, "must be True")):
        item = copy.deepcopy(TRAP_ITEM)
        item[key] = bad
        expect_error(lambda i=item: validate_trap_item(i),
                     "item %s %r" % (key, bad), cause)


def test_rig_confusion_one_cause():
    # Trap rig: one cause per leg.
    ranks = dict(TRAP_RIG["ranks"]); ranks[2] = 4.0
    expect_error(lambda: validate_trap_rig(trap(ranks=ranks)),
                 "trap float rank", "must be int 0..4")
    ranks = dict(TRAP_RIG["ranks"]); ranks[2] = True
    expect_error(lambda: validate_trap_rig(trap(ranks=ranks)),
                 "trap bool rank", "must be int 0..4")
    ranks = dict(TRAP_RIG["ranks"]); ranks[2] = -1
    expect_error(lambda: validate_trap_rig(trap(ranks=ranks)),
                 "trap negative rank alone",
                 "must be int 0..4")
    ranks = dict(TRAP_RIG["ranks"]); ranks[99] = 4
    expect_error(lambda: validate_trap_rig(trap(ranks=ranks)),
                 "trap unknown skill alone",
                 "unknown skill id 99")
    ranks = dict(TRAP_RIG["ranks"]); ranks[2] = 5
    expect_error(lambda: validate_trap_rig(trap(ranks=ranks)),
                 "trap rank 5", "must be int 0..4")
    ranks = dict(TRAP_RIG["ranks"]); del ranks[15]
    expect_error(lambda: validate_trap_rig(trap(ranks=ranks)),
                 "trap missing Set Trap",
                 "pinned skill set")
    for kw, cause in (
            ({"class_id": 999}, "class_id must be pinned 8"),
            ({"class_id": True}, "class_id must be pinned 8"),
            ({"level": 40}, "level must be pinned 1"),
            ({"level": True}, "level must be pinned 1"),
            ({"xp": False}, "fresh-upload rules"),
            ({"xp": 1}, "fresh-upload rules"),
            ({"gold": 1}, "fresh-upload rules"),
            ({"items": 1}, "fresh-upload rules"),
            ({"feats": [0, 0]}, "feats must be pinned"),
            ({"feats": [0, 2048]}, "feats must be pinned"),
            ({"hp": (7, 8)}, "hp must be"),
            ({"hp": (0, 7)}, "hp must be"),
            ({"hp": (8, 7)}, "hp must be"),
            ({"hp": [7]}, "hp must be"),
            ({"skill_points_left": 1}, "skill_points_left"),
            ({"tag": "RGX_TRAP2"}, "tag must be pinned"),
            ({"first_name": "Rig2"},
             "first_name must be pinned")):
        expect_error(
            lambda k=kw: validate_trap_rig(trap(**k)),
            "trap %r" % (kw,), cause)
    # Wizard rig.
    abilities = dict(WIZARD_RIG["abilities"], int=16.5)
    expect_error(
        lambda: validate_wizard_rig(wiz(abilities=abilities)),
        "wiz float Int", "abilities must be")
    abilities = dict(WIZARD_RIG["abilities"])
    del abilities["cha"]
    expect_error(
        lambda: validate_wizard_rig(wiz(abilities=abilities)),
        "wiz missing ability", "abilities must be")
    abilities = dict(WIZARD_RIG["abilities"], luck=10)
    expect_error(
        lambda: validate_wizard_rig(wiz(abilities=abilities)),
        "wiz extra ability", "abilities must be")
    abilities = dict(WIZARD_RIG["abilities"], int=15)
    expect_error(
        lambda: validate_wizard_rig(wiz(abilities=abilities)),
        "wiz Int drift", "abilities must be the pinned")
    for kw, cause in (
            ({"known_l1": [107] * 6}, "known_l1 must be pinned"),
            ({"known_l1": [102, 24, 108, 86, 165, 16]},
             "known_l1 must be pinned"),
            ({"known_l0": [424]}, "known_l0 must be pinned"),
            ({"level": True}, "level must be pinned 1"),
            ({"level": 2}, "level must be pinned 1"),
            ({"class_id": 8}, "class_id must be pinned 10"),
            ({"school": 1}, "school must be pinned 0"),
            ({"race": 7}, "race must be pinned 6"),
            ({"l1_slots_per_day": True}, "l1_slots_per_day"),
            ({"l1_slots_per_day": 3}, "l1_slots_per_day"),
            ({"feats": [51, 51]}, "feats must be pinned"),
            ({"hp": (5, 6)}, "hp must be"),
            ({"memorized_l1": [107]},
             "memorized_l1 must be pinned"),
            ({"memorized_l1_target": 108},
             "memorized_l1_target must be pinned")):
        expect_error(
            lambda k=kw: validate_wizard_rig(wiz(**k)),
            "wiz %r" % (kw,), cause)
    # Cross-class Open Lock refuses on the pinned-ranks
    # pin first; the cap branch is unreachable here
    # (residual pinned, not endorsed).
    ranks = dict(WIZARD_RIG["ranks"]); ranks[9] = 4
    expect_error(
        lambda: validate_wizard_rig(wiz(ranks=ranks)),
        "wiz cross-class Open Lock",
        "ranks must be the pinned")
    # Rogue rig and totals.
    for kw, cause in (
            ({"class_id": 3}, "class_id must be pinned 8"),
            ({"dex": "13"}, "dex must be pinned 13"),
            ({"dex": 13.9}, "dex must be pinned 13"),
            ({"dex": True}, "dex must be pinned 13"),
            ({"dex": 12}, "dex must be pinned 13"),
            ({"level": 2}, "level must be pinned 1")):
        expect_error(
            lambda k=kw: validate_rogue_rig(rogue(**k)),
            "rogue %r" % (kw,), cause)
        expect_error(
            lambda k=kw: open_lock_total(rogue(**k)),
            "open lock total %r" % (kw,), cause)
        expect_error(
            lambda k=kw: pickpocket_total(rogue(**k)),
            "pickpocket total %r" % (kw,), cause)
    ranks = dict(ROGUE_RIG["ranks"]); ranks[9] = 0
    expect_error(
        lambda: validate_rogue_rig(rogue(ranks=ranks)),
        "rogue Open Lock 0", "pinned skill set")
    check(open_lock_total() == 5
          and type(open_lock_total()) is int,
          "open lock total exact int")
    check(pickpocket_total() == 5
          and type(pickpocket_total()) is int,
          "pickpocket total exact int")
    check(open_lock_total(rogue()) == 5,
          "open lock total explicit spec")
    check(pickpocket_total(rogue()) == 5,
          "pickpocket total explicit spec")


def test_build_commands():
    check(trap_rig_build_commands() == [[
        "python3", "tools/bic_builder.py",
        "fixtures/bic/legalplayer1.bic",
        "fixtures/bic/rgxtrap1.bic",
        "--first", "Rig", "--last", "Trapper",
        "--class", "8", "--tag", "RGX_TRAP1"]],
        "build argv exact")
    check(trap_rig_build_commands(trap())
          == trap_rig_build_commands(),
          "build argv explicit spec")
    # Name/tag injection refuses on the identity pin
    # before the argv check (residual); every field is
    # still witnessed refusing.
    for key in ("first_name", "last_name", "tag"):
        for bad in ("--help", "-x", "", 7, None, ["x"]):
            expect_error(
                lambda k=key, b=bad:
                trap_rig_build_commands(trap(**{k: b})),
                "build %s %r" % (key, bad),
                "%s must be pinned" % key)
    for key in ("template", "fixture"):
        for bad in ("--help", "/abs/path.bic",
                    "../escape.bic", "a/../b.bic",
                    "a\\b.bic", "C:/x.bic", "", 7, None,
                    ["x"]):
            expect_error(
                lambda k=key, b=bad:
                trap_rig_build_commands(trap(**{k: b})),
                "build %s %r" % (key, bad),
                "relative path inside the checkout")
    expect_error(
        lambda: trap_rig_build_commands(trap(
            fixture="fixtures/bic/legalplayer1.bic")),
        "build fixture overwrites template",
        "must not overwrite")
    for bad in (None, [], "x", {}):
        expect_error(
            lambda b=bad: trap_rig_build_commands(b),
            "build spec %r" % (bad,))


def test_cli():
    tool = os.path.join(HERE, "..", "tools",
                        "staging_specs.py")
    env = {"PATH": os.environ.get("PATH", "")}
    help_text = (
        "usage: staging_specs.py [--help]\n"
        "Validate the pinned rig specs and print "
        "the set-leg / counterspell call shapes. "
        "No other arguments.\n")
    ok_text = (
        "trap rig spec ok: fixtures/bic/rgxtrap1.bic "
        "ranks {2: 4, 5: 4, 6: 4, 8: 4, 9: 4, 13: 4, "
        "14: 4, 15: 4}\n"
        "wizard rig spec ok: fixtures/bic/rgxwiz1.bic "
        "known L1 [102, 24, 107, 86, 165, 16]\n"
        "rogue rig spec ok: fixtures/bic/rgxrogue1.bic "
        "open lock total 5 pickpocket total 5\n"
        "set leg: {'action': 'use_item', "
        "'item_id': 424243, 'property_index': 0, "
        "'position': [10.0, 20.0, 0.0]}\n"
        "counterspell: {'mode': 'counterspell', "
        "'object_id': 12345}\n")
    cases = [
        (["--help"], 0, help_text, ""),
        (["-h"], 0, help_text, ""),
        (["--bogus"], 2,
         "usage: staging_specs.py [--help]\n", ""),
        (["extra"], 2,
         "usage: staging_specs.py [--help]\n", ""),
        (["--help", "extra"], 2,
         "usage: staging_specs.py [--help]\n", ""),
        ([], 0, ok_text, ""),
    ]
    for argv, rc, out, err in cases:
        run = subprocess.run(
            [sys.executable, tool] + argv,
            capture_output=True, text=True, timeout=30,
            cwd=ROOT, env=env)
        check(run.returncode == rc,
              "cli %r rc %r" % (argv, run.returncode))
        check(run.stdout == out,
              "cli %r stdout %r" % (argv, run.stdout))
        check(run.stderr == err,
              "cli %r stderr %r" % (argv, run.stderr))


def main():
    test_shipped_literals_and_pinned_specs()
    test_oid_matrices()
    test_slot_subskill_property_bounds()
    test_position_matrices()
    test_malformed_specs()
    test_trap_item()
    test_rig_confusion_one_cause()
    test_build_commands()
    test_cli()
    print("test_staging_specs_validators: PASS "
          "(%d checks)" % CHECKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
