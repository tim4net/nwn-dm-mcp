#!/usr/bin/env python3
"""staging_specs residual audit #299, audit-hardened (#694).

Every verdict goes through counted check()/check_eq()/
check_raises() helpers raising AssertionError, so the verdict
survives python3 -O (the old file printed ok unconditionally
while its bare asserts vanished under -O, and its refusal
helper accepted any ValueError for any reason). An AST
self-check pins zero bare asserts, a negative control proves
check() can fail, and the final line pins the exact check
count, identical plain and -O. Functions run under a main
guard; import is inert; paths anchor to this file, not cwd.

Exact pins: refusal type plus reason substring on every
refusal leg; every identity field of every rig mutated with
wrong-value and type-confusion shapes; boundary matrices for
slots/abilities/points/hp/feat-spell ids/dex/ranks; totals
deconflated (bare dict, dex, rank and identity legs separate);
every missing key and unknown-key shape per spec, nested
abilities included; full build argv plus path matrix with the
relative-path vs identity-pin reasons distinguished; full
call-dict witnesses for every builder with oid/position/
index matrices per axis; mutation isolation for every module
spec dict and nested list/dict field, restored and verified;
fire-order tuples pinned by exact content hash, length and
duplicate-freedom; census pinned in the module docstring via
AST (not a flattened source scan); _main argv/output matrix
and clean refusal for an invalid pinned spec of each rig.

Residuals pinned as-is, not endorsed: tuple feats and list hp
validate (sequence shape, not exact type); trap-item label
and provenance accept any non-empty string; set-trap,
disable-trap and set-trap-skill builders accept the origin
and negative positions down to -1000 (only pickpocket refuses
the origin); build paths with ./, doubled slashes, case or
trailing-space variants pass the relative-path check and are
refused only by the identity pin; a float feat id equal to
the pinned int (3.0) slips the identity pin and is refused
by the id-list check instead; mutating the private pinned
snapshot itself re-pins identity for default validation
(only shape checks then refuse), which is why _main legs
use shape-invalid mutations.

Run: python3 tests/test_staging_specs_299_residual.py
"""
import ast
import contextlib
import copy
import hashlib
import io
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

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

CHECKS = [0]
EXPECTED_CHECKS = 832


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r, want %r" % (label, got, want))


def check_raises(fn, label, needle):
    CHECKS[0] += 1
    try:
        fn()
    except ValueError as e:
        if needle not in str(e):
            raise AssertionError(
                "%s: %r lacks %r" % (label, str(e), needle))
        return e
    raise AssertionError("%s was not refused" % label)


def mutated(base, **kw):
    spec = copy.deepcopy(base)
    spec.update(kw)
    return spec


RIGS = (
    ("trap rig", TRAP_RIG, validate_trap_rig),
    ("wizard rig", WIZARD_RIG, validate_wizard_rig),
    ("rogue rig", ROGUE_RIG, validate_rogue_rig),
    ("trap item", TRAP_ITEM, validate_trap_item),
)


def test_harness():
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError as e:
        check_eq(str(e), "negative control",
                 "check failure label")
    else:
        raise AssertionError("check(False) did not raise")
    check_eq(CHECKS[0], before + 2,
             "negative control counted")
    with open(os.path.abspath(__file__),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check_eq(len(asserts), 0, "zero bare asserts")
    # Import is inert and cwd-independent.
    code = ("import importlib.util, sys;"
            "spec = importlib.util.spec_from_file_location("
            "'t', sys.argv[1]);"
            "mod = importlib.util.module_from_spec(spec);"
            "spec.loader.exec_module(mod);"
            "print('imported', mod.CHECKS[0])")
    proc = subprocess.run(
        [sys.executable, "-c", code,
         os.path.abspath(__file__)],
        capture_output=True, text=True, cwd="/tmp")
    check_eq(proc.returncode, 0, "import rc")
    check_eq(proc.stdout, "imported 0\n", "import inert")
    check_eq(proc.stderr, "", "import stderr")


def test_defaults_and_shapes():
    for name, base, validate in RIGS:
        check(validate() is True, name + " default")
        check(validate(copy.deepcopy(base)) is True,
              name + " explicit pinned copy")
        for bad in (None, [], "x", 1, True):
            check_raises(
                lambda b=bad, v=validate: v(b),
                "%s non-dict %r" % (name, bad),
                "spec must be a dict")
    check_eq(ss.OBJECT_INVALID, 2130706432, "OBJECT_INVALID")
    check_eq(
        (ss.SKILL_DISABLE_TRAP, ss.SKILL_SET_TRAP,
         ss.SKILL_PICKPOCKET, ss.SKILL_OPEN_LOCK,
         ss.SPELL_MAGIC_MISSILE),
        (2, 15, 13, 9, 107), "skill/spell constants")
    check_eq(ss.COUNTERSPELL_CUE_SCRIPT,
             "module-scripts/rgx_cs_cue.nss", "cue script")


def test_identity():
    # Every identity field, wrong value and type confusion,
    # reason naming the field. Needle per field because some
    # fields refuse in their shape validator, not the pin.
    cases = [
        (TRAP_RIG, validate_trap_rig, "trap rig", [
            ({"fixture": "fixtures/bic/other.bic"}, "fixture"),
            ({"fixture": None}, "fixture"),
            ({"fixture": ""}, "fixture"),
            ({"first_name": "Nope"}, "first_name"),
            ({"first_name": "rig"}, "first_name"),
            ({"first_name": None}, "first_name"),
            ({"last_name": "Nope"}, "last_name"),
            ({"last_name": 1}, "last_name"),
            ({"tag": "OTHER"}, "tag"),
            ({"tag": "rgx_trap1"}, "tag"),
            ({"tag": 1}, "tag"),
            ({"class_id": 9}, "class_id"),
            ({"class_id": True}, "class_id"),
            ({"class_id": 8.0}, "class_id"),
            ({"class_id": "8"}, "class_id"),
            ({"level": 2}, "level"),
            ({"level": 0}, "level"),
            ({"level": True}, "level"),
            ({"template": "fixtures/bic/other.bic"},
             "template"),
            ({"template": None}, "template"),
            ({"feats": [0]}, "feats"),
            ({"feats": [3, 0]}, "feats"),
            ({"feats": [0, 3, 3]}, "feats"),
            ({"feats": []}, "feats"),
            ({"feats": "03"}, "feats"),
        ]),
        (WIZARD_RIG, validate_wizard_rig, "wizard rig", [
            ({"fixture": "fixtures/bic/other.bic"}, "fixture"),
            ({"first_name": "Nope"}, "first_name"),
            ({"last_name": "Nope"}, "last_name"),
            ({"tag": "OTHER"}, "tag"),
            ({"tag": "rgx_wiz1"}, "tag"),
            ({"class_id": 8}, "class_id"),
            ({"class_id": 10.0}, "class_id"),
            ({"level": 2}, "level"),
            ({"school": 1}, "school"),
            ({"school": True}, "school"),
            ({"school": None}, "school"),
            ({"template": "fixtures/bic/other.bic"},
             "template"),
            ({"race": 0}, "race"),
            ({"race": 6.0}, "race"),
            ({"race": "6"}, "race"),
            ({"feats": [51, 170, 180, 303]}, "feats"),
            ({"known_l0": [424, 37, 439, 416, 100, 144]},
             "known_l0"),
            ({"known_l1": [102, 24, 107, 86, 165]},
             "known_l1"),
            ({"known_l1": [102, 24, 86, 165, 16, 66]},
             "known_l1"),
            ({"memorized_l1": [107]}, "memorized_l1"),
            ({"memorized_l1": [107, 107]}, "memorized_l1"),
            ({"memorized_l1": None}, "memorized_l1"),
            ({"memorized_l1_target": 102},
             "memorized_l1_target"),
            ({"memorized_l1_target": True},
             "memorized_l1_target"),
            ({"memorized_l1_target": 107.0},
             "memorized_l1_target"),
        ]),
        (ROGUE_RIG, validate_rogue_rig, "rogue rig", [
            ({"fixture": "fixtures/bic/other.bic"}, "fixture"),
            ({"first_name": "Nope"}, "first_name"),
            ({"last_name": "Nope"}, "last_name"),
            ({"tag": "OTHER"}, "tag"),
            ({"class_id": 10}, "class_id"),
            ({"level": 0}, "level"),
            ({"level": True}, "level"),
            ({"dex": 12}, "dex"),
            ({"dex": 14}, "dex"),
            ({"dex": 13.0}, "dex"),
            ({"dex": True}, "dex"),
            ({"dex": "13"}, "dex"),
            ({"dex": 999}, "dex"),
            ({"feats": [0]}, "feats"),
            ({"feats": [0, 3, 3]}, "feats"),
        ]),
        (TRAP_ITEM, validate_trap_item, "trap item", [
            ({"resref": "nw_it_other"}, "resref"),
            ({"resref": "NW_IT_TRAP001"}, "resref"),
            ({"resref": None}, "resref"),
            ({"label": ""}, "label must be a non-empty"),
            ({"label": None}, "label must be a non-empty"),
            ({"label": 1}, "label must be a non-empty"),
            ({"provenance": ""},
             "provenance must be a non-empty"),
            ({"provenance": None},
             "provenance must be a non-empty"),
            ({"module_verified": False},
             "module_verified must be True"),
            ({"module_verified": 1},
             "module_verified must be True"),
            ({"module_verified": "yes"},
             "module_verified must be True"),
            ({"module_verified": "True"},
             "module_verified must be True"),
        ]),
    ]
    for base, validate, name, legs in cases:
        for kw, needle in legs:
            check_raises(
                lambda b=base, v=validate, k=kw:
                    v(mutated(b, **k)),
                "%s identity %r" % (name, kw),
                "%s %s" % (name, needle)
                if "must be" not in needle else needle)
    # Residuals pinned as-is: sequence shape, not type.
    check(validate_trap_rig(mutated(TRAP_RIG,
                                    feats=(0, 3))) is True,
          "tuple feats validate (residual)")
    check(validate_trap_rig(mutated(TRAP_RIG,
                                    hp=[7, 7])) is True,
          "list hp validates (residual)")
    check(validate_trap_item(mutated(
        TRAP_ITEM, label="any label",
        provenance="any provenance")) is True,
        "item label/provenance any non-empty (residual)")


def test_bounds():
    # Slots: exact derived value, every neighbour/type.
    for bad in (0, 1, 3, 4, 99, -1, True, 2.0, "2", None):
        check_raises(
            lambda b=bad: validate_wizard_rig(mutated(
                WIZARD_RIG, l1_slots_per_day=b)),
            "wizard slots %r" % (bad,),
            "l1_slots_per_day must be 2 for Int 16")
    # Abilities: shape bounds 3..18, then pinned scores.
    for score, needle in (
            (2, "ints 3..18"), (19, "ints 3..18"),
            (99, "ints 3..18"), (True, "ints 3..18"),
            (16.0, "ints 3..18"), ("999", "ints 3..18"),
            (None, "ints 3..18"),
            (3, "pinned scores"), (18, "pinned scores"),
            (15, "pinned scores"), (17, "pinned scores")):
        abilities = dict(WIZARD_RIG["abilities"], int=score)
        check_raises(
            lambda a=abilities: validate_wizard_rig(
                mutated(WIZARD_RIG, abilities=a)),
            "wizard int %r" % (score,), needle)
    for key in WIZARD_RIG["abilities"]:
        abilities = dict(WIZARD_RIG["abilities"])
        abilities[key] += 1
        check_raises(
            lambda a=abilities: validate_wizard_rig(
                mutated(WIZARD_RIG, abilities=a)),
            "wizard ability %s +1" % key, "pinned scores")
    for bad in ("x", None, [1, 2], 1):
        check_raises(
            lambda b=bad: validate_wizard_rig(
                mutated(WIZARD_RIG, abilities=b)),
            "wizard abilities %r" % (bad,), "ints 3..18")
    # Points left: 0 only, per rig, type confusion included.
    for name, base, validate in RIGS[:3]:
        for bad in (1, 4, -1, True, 0.0, "0", None):
            check_raises(
                lambda b=base, v=validate, x=bad: v(
                    mutated(b, skill_points_left=x)),
                "%s points %r" % (name, bad),
                "skill_points_left must fit the allowance")
    # HP: shape/bound refusals vs pinned-value refusals.
    hp_cases = [
        (TRAP_RIG, validate_trap_rig, "trap rig", 7),
        (WIZARD_RIG, validate_wizard_rig, "wizard rig", 5),
        (ROGUE_RIG, validate_rogue_rig, "rogue rig", 7),
    ]
    for base, validate, name, top in hp_cases:
        for hp, needle in (
                ((1, top), "hp must be pinned"),
                ((top - 1, top), "hp must be pinned"),
                ((top, top - 1), "hp must be (current, max)"),
                ((0, top), "hp must be (current, max)"),
                ((-1, top), "hp must be (current, max)"),
                ((top, top + 1), "hp must be (current, max)"),
                ((999, 999), "hp must be (current, max)"),
                ((True, top), "hp must be (current, max)"),
                ((float(top), top),
                 "hp must be (current, max)"),
                ((str(top), top), "hp must be (current, max)"),
                ((top,), "hp must be (current, max)"),
                ((top, top, top), "hp must be (current, max)"),
                ("77", "hp must be (current, max)"),
                (None, "hp must be (current, max)")):
            check_raises(
                lambda b=base, v=validate, h=hp: v(
                    mutated(b, hp=h)),
                "%s hp %r" % (name, hp),
                "%s %s" % (name, needle))
    # Feat/spell ids: identity pin fires first except the
    # float-equal shape, which the id-list check refuses.
    for name, base, validate in RIGS[:3]:
        for feats, needle in (
                ([0, 2047], "feats must be pinned"),
                ([0, 2048], "feats must be pinned"),
                ([0, 999999], "feats must be pinned"),
                ([0, -1], "feats must be pinned"),
                ([0, True], "feats must be pinned"),
                ([0, "3"], "feats must be pinned")):
            if base is WIZARD_RIG:
                feats = [51, 170, 180, 303, feats[1]]
            check_raises(
                lambda b=base, v=validate, f=feats: v(
                    mutated(b, feats=f)),
                "%s feats %r" % (name, feats),
                "%s %s" % (name, needle))
    check_raises(
        lambda: validate_trap_rig(mutated(
            TRAP_RIG, feats=[0, 3.0])),
        "trap feats float-equal",
        "trap rig feats must be distinct int ids 0..2047")
    for key in ("known_l0", "known_l1"):
        for extra in (2047, 2048, 999999, -1, True, "1"):
            check_raises(
                lambda k=key, x=extra: validate_wizard_rig(
                    mutated(WIZARD_RIG,
                            **{k: WIZARD_RIG[k] + [x]})),
                "wizard %s +%r" % (key, extra),
                "wizard rig %s must be pinned" % key)
    # Ranks: bounds, unknown ids, pinned set, shape.
    rank_cases = [
        (TRAP_RIG, validate_trap_rig, "trap rig", 15, 27),
        (WIZARD_RIG, validate_wizard_rig, "wizard rig", 1, 38),
        (ROGUE_RIG, validate_rogue_rig, "rogue rig", 9, 27),
    ]
    for base, validate, name, skill, top in rank_cases:
        swapped = dict(base["ranks"])
        del swapped[skill]
        swapped[top] = 4
        legs = [
            ({**base["ranks"], skill: 3},
             "ranks must be the pinned"),
            ({**base["ranks"], skill: 0},
             "ranks must be the pinned"),
            ({**base["ranks"], skill: 5},
             "rank for skill %d must be int 0..4" % skill),
            ({**base["ranks"], skill: -1},
             "rank for skill %d must be int 0..4" % skill),
            ({**base["ranks"], skill: True},
             "rank for skill %d must be int 0..4" % skill),
            ({**base["ranks"], skill: 4.0},
             "rank for skill %d must be int 0..4" % skill),
            ({**base["ranks"], top + 1: 0},
             "unknown skill id %d" % (top + 1)),
            ({**base["ranks"], -1: 0},
             "unknown skill id -1"),
            ({**base["ranks"], top: 0},
             "ranks must be the pinned"),
            ({k: v for k, v in base["ranks"].items()
              if k != skill}, "ranks must be the pinned"),
            (swapped, "ranks must be the pinned"),
            ([1, 2], "ranks must be a dict"),
            (None, "ranks must be a dict"),
        ]
        for ranks, needle in legs:
            check_raises(
                lambda b=base, v=validate, r=ranks: v(
                    mutated(b, ranks=r)),
                "%s ranks %r" % (name, ranks),
                "%s %s" % (name, needle))
    # Fresh-upload fields, every rig, type confusion.
    for name, base, validate in RIGS[:3]:
        for key in ("xp", "gold", "items"):
            for bad in (1, -1, True, 0.0, "0", None):
                check_raises(
                    lambda b=base, v=validate, k=key, x=bad:
                        v(mutated(b, **{k: x})),
                    "%s fresh %s=%r" % (name, key, bad),
                    "fresh-upload rules: XP/gold/items 0")


def test_totals():
    check_eq(open_lock_total(), 5, "open lock total")
    check_eq(pickpocket_total(), 5, "pickpocket total")
    check_eq(type(open_lock_total()), int, "total type")
    check_eq(open_lock_total(copy.deepcopy(ROGUE_RIG)), 5,
             "open lock explicit copy")
    check_eq(pickpocket_total(copy.deepcopy(ROGUE_RIG)), 5,
             "pickpocket explicit copy")
    # Deconflated: bare dict, dex, rank, identity separate.
    for total, name in ((open_lock_total, "open lock"),
                        (pickpocket_total, "pickpocket")):
        check_raises(
            lambda t=total: t({"ranks": {9: 4}, "dex": 13}),
            name + " bare ranks",
            "rogue rig spec needs field 'fixture'")
        check_raises(
            lambda t=total: t({"ranks": {13: 4},
                               "dex": 999}),
            name + " bare dex 999",
            "rogue rig spec needs field 'fixture'")
        check_raises(
            lambda t=total: t(mutated(ROGUE_RIG, dex=999)),
            name + " dex 999",
            "rogue rig dex must be pinned 13")
        check_raises(
            lambda t=total: t(mutated(ROGUE_RIG, dex=14)),
            name + " dex 14 (no mutated-valid total)",
            "rogue rig dex must be pinned 13")
        ranks = {**ROGUE_RIG["ranks"], 9: 3, 13: 3}
        check_raises(
            lambda t=total, r=ranks: t(
                mutated(ROGUE_RIG, ranks=r)),
            name + " ranks 3 (no mutated-valid total)",
            "rogue rig ranks must be the pinned")
        check_raises(
            lambda t=total: t(mutated(ROGUE_RIG, tag="OTHER")),
            name + " identity",
            "rogue rig tag must be pinned")
        check_raises(lambda t=total: t(None),
                     name + " None",
                     "rogue rig spec must be a dict")


def test_keys():
    for name, base, validate in RIGS:
        for key in base:
            spec = copy.deepcopy(base)
            del spec[key]
            check_raises(
                lambda s=spec, v=validate: v(s),
                "%s missing %s" % (name, key),
                "%s spec needs field %r" % (name, key))
        for extra in ("feats ", "FEATS", "", " feats",
                      "extra", "fixture2"):
            spec = copy.deepcopy(base)
            spec[extra] = []
            check_raises(
                lambda s=spec, v=validate: v(s),
                "%s unknown %r" % (name, extra),
                "%s spec unknown keys" % name)
    # Nested abilities keys: unknown, missing, case variant.
    for abilities in (
            dict(WIZARD_RIG["abilities"], luck=10),
            dict(WIZARD_RIG["abilities"], CHA=14),
            {k: v for k, v in WIZARD_RIG["abilities"].items()
             if k != "cha"},
            {k: v for k, v in WIZARD_RIG["abilities"].items()
             if k != "str"}):
        check_raises(
            lambda a=abilities: validate_wizard_rig(
                mutated(WIZARD_RIG, abilities=a)),
            "wizard nested keys %r" % (abilities,),
            "abilities must be the six chargen scores")


def test_build_commands():
    want = [["python3", "tools/bic_builder.py",
             "fixtures/bic/legalplayer1.bic",
             "fixtures/bic/rgxtrap1.bic",
             "--first", "Rig", "--last", "Trapper",
             "--class", "8", "--tag", "RGX_TRAP1"]]
    check_eq(trap_rig_build_commands(), want,
             "build argv exact")
    check_eq(trap_rig_build_commands(
        copy.deepcopy(TRAP_RIG)), want,
        "build argv explicit copy")
    check("PARTIAL" in trap_rig_build_commands.__doc__,
          "build docstring PARTIAL")
    check("UNVERIFIED" in trap_rig_build_commands.__doc__,
          "build docstring UNVERIFIED")
    # Returned argv is fresh: mutating it changes nothing.
    cmds = trap_rig_build_commands()
    cmds[0][1] = "clobbered"
    cmds.append(["extra"])
    check_eq(trap_rig_build_commands(), want,
             "build argv fresh each call")
    check_raises(
        lambda: trap_rig_build_commands(mutated(
            TRAP_RIG, template=TRAP_RIG["fixture"])),
        "template == fixture clobber",
        "must not overwrite the template")
    for bad in (None, [], "x"):
        check_raises(
            lambda b=bad: trap_rig_build_commands(b),
            "build non-dict %r" % (bad,),
            "trap rig spec must be a dict")
    for key in ("fixture", "template"):
        spec = copy.deepcopy(TRAP_RIG)
        del spec[key]
        check_raises(
            lambda s=spec: trap_rig_build_commands(s),
            "build missing " + key,
            "trap rig spec needs field %r" % key)
    # Path matrix per field; relative-path refusals and
    # identity-pin refusals distinguished by reason.
    relative = ["/tmp/x.bic", "../x.bic",
                "fixtures/../../x.bic", "fixtures\\x.bic",
                "\\x.bic", "C:/x.bic", "C:x.bic", "",
                "-x.bic", None, 1, True]
    pinned = ["fixtures/bic/other.bic",
              "./fixtures/bic/rgxtrap1.bic",
              "fixtures//bic/rgxtrap1.bic",
              "fixtures/bic/RGXTRAP1.BIC",
              "fixtures/bic/rgxtrap1.bic ",
              "fixtures/bic/rgxtrap1.bic.bak"]
    for field in ("fixture", "template"):
        for path in relative:
            check_raises(
                lambda f=field, p=path:
                    trap_rig_build_commands(
                        mutated(TRAP_RIG, **{f: p})),
                "build %s path %r" % (field, path),
                "trap rig %s must be a relative path"
                % field)
        for path in pinned:
            check_raises(
                lambda f=field, p=path:
                    trap_rig_build_commands(
                        mutated(TRAP_RIG, **{f: p})),
                "build %s pinned %r" % (field, path),
                "trap rig %s must be pinned" % field)


def test_call_builders():
    check_eq(pickpocket_call(31337, 320.0, 320.0, 0.0),
             {"skill": "pickpocket", "object_id": 31337,
              "x": 320.0, "y": 320.0, "z": 0.0},
             "pickpocket call exact")
    check_eq(set_trap_call(424243, 10.0, 20.0, 0.0),
             {"action": "use_item", "item_id": 424243,
              "property_index": 0,
              "position": [10.0, 20.0, 0.0]},
             "set trap call exact")
    check_eq(set_trap_call(424243, 10, 20, 0,
                           property_index=255),
             {"action": "use_item", "item_id": 424243,
              "property_index": 255,
              "position": [10, 20, 0]},
             "set trap call property 255")
    check_eq(disable_trap_call(424242, 1.0, 2.0, 0.0),
             {"skill": "disable_trap",
              "object_id": 424242,
              "x": 1.0, "y": 2.0, "z": 0.0},
             "disable trap call exact")
    check_eq(set_trap_skill_call(1.0, 2.0, 0.0),
             {"skill": "set_trap",
              "object_id": ss.OBJECT_INVALID,
              "subskill": 0, "x": 1.0, "y": 2.0, "z": 0.0},
             "set trap skill call exact")
    check_eq(set_trap_skill_call(1.0, 2.0, 0.0,
                                 subskill=1)["subskill"], 1,
             "set trap skill subskill 1")
    check_eq(memorize_magic_missile_call(0),
             {"spell_id": 107, "spell_slot": 0,
              "multi_class": 0}, "memorize slot 0 exact")
    check_eq(memorize_magic_missile_call(1),
             {"spell_id": 107, "spell_slot": 1,
              "multi_class": 0}, "memorize slot 1 exact")
    # Oid matrix per oid builder; boundary oid legal.
    oid_builders = [
        (lambda o: pickpocket_call(o, 1, 2, 0),
         "pickpocket leg needs a real target oid"),
        (lambda o: set_trap_call(o, 1, 2, 0),
         "set leg needs a real kit oid"),
        (lambda o: disable_trap_call(o, 1, 2, 0),
         "disable leg needs a real trap oid"),
    ]
    for build, needle in oid_builders:
        for oid in (0, -1, True, 1.0, "5", None,
                    ss.OBJECT_INVALID, 0xFFFFFFFF,
                    0x100000000):
            check_raises(
                lambda b=build, o=oid: b(o),
                "oid %r %s" % (oid, needle), needle)
        check_eq(build(0xFFFFFFFE) is not None, True,
                 "boundary oid legal " + needle)
        check_eq(build(1) is not None, True,
                 "oid 1 legal " + needle)
    # Position matrix per builder per axis.
    pos_builders = [
        (lambda x, y, z: pickpocket_call(31337, x, y, z),
         "pickpocket leg position"),
        (lambda x, y, z: set_trap_call(424243, x, y, z),
         "set leg position must be finite numbers"),
        (lambda x, y, z: disable_trap_call(424242, x, y, z),
         "disable leg position must be finite numbers"),
        (lambda x, y, z: set_trap_skill_call(x, y, z),
         "set skill arm position must be finite numbers"),
    ]
    bad_coords = (1000.1, -1000.1, 1e38, -1e38, math.nan,
                  math.inf, -math.inf, True, "1", None,
                  10 ** 400)
    for build, needle in pos_builders:
        for axis in range(3):
            for bad in bad_coords:
                pos = [1.0, 2.0, 0.0]
                pos[axis] = bad
                check_raises(
                    lambda b=build, p=tuple(pos): b(*p),
                    "pos %r %s" % (pos, needle), needle)
        for pos in ((1000, 0, 0), (-1000, 0, 0),
                    (0, 1000, 0), (0, 0, -1000)):
            check(build(*pos) is not None,
                  "boundary pos %r %s" % (pos, needle))
    # Origin: pickpocket refuses, siblings accept (residual).
    check_raises(lambda: pickpocket_call(31337, 0, 0, 0),
                 "pickpocket origin",
                 "not (0,0,0)")
    check_raises(
        lambda: pickpocket_call(31337, 0.0, -0.0, 0.0),
        "pickpocket signed-zero origin", "not (0,0,0)")
    for build, needle in pos_builders[1:]:
        check(build(0, 0, 0) is not None,
              "origin accepted (residual) " + needle)
    # Index matrices.
    for bad in (-1, 256, 2000, True, 1.0, "1", None):
        check_raises(
            lambda b=bad: set_trap_call(
                424243, 1, 2, 0, property_index=b),
            "property_index %r" % (bad,),
            "property_index 0..255")
    for good in (0, 1, 2, 254, 255):
        check_eq(set_trap_call(
            424243, 1, 2, 0,
            property_index=good)["property_index"], good,
            "property_index %d" % good)
    for bad in (-1, 2, 200, 255, True, 1.0, "1", None):
        check_raises(
            lambda b=bad: set_trap_skill_call(
                1.0, 2.0, 0.0, subskill=b),
            "subskill %r" % (bad,), "subskill 0 or 1")
    for slot, per_day in ((2, 3), (15, 16), (0, 1)):
        check_eq(memorize_magic_missile_call(
            slot, slots_per_day=per_day)["spell_slot"],
            slot, "memorize %d/%d" % (slot, per_day))
    for slot, per_day, needle in (
            (2, 2, "below slots_per_day"),
            (16, 16, "below slots_per_day"),
            (200, 2, "below slots_per_day"),
            (-1, 2, "below slots_per_day"),
            (True, 2, "below slots_per_day"),
            ("0", 2, "below slots_per_day"),
            (0, 0, "slots_per_day must be int 1..16"),
            (0, 17, "slots_per_day must be int 1..16"),
            (0, -1, "slots_per_day must be int 1..16"),
            (0, True, "slots_per_day must be int 1..16"),
            (0, 2.0, "slots_per_day must be int 1..16"),
            (0, "2", "slots_per_day must be int 1..16")):
        check_raises(
            lambda s=slot, d=per_day:
                memorize_magic_missile_call(
                    s, slots_per_day=d),
            "memorize %r/%r" % (slot, per_day), needle)


def test_mutation_isolation():
    # Mutating any module spec dict (nested fields too)
    # does not re-pin the validator defaults; the mutated
    # spec passed explicitly refuses; state restored and
    # verified after every leg (no order dependence).
    legs = [
        ("trap ranks", TRAP_RIG, validate_trap_rig,
         lambda d: d["ranks"].__setitem__(15, 0),
         "ranks must be the pinned"),
        ("trap feats", TRAP_RIG, validate_trap_rig,
         lambda d: d["feats"].append(99),
         "feats must be pinned"),
        ("trap tag", TRAP_RIG, validate_trap_rig,
         lambda d: d.__setitem__("tag", "OTHER"),
         "tag must be pinned"),
        ("wizard abilities", WIZARD_RIG,
         validate_wizard_rig,
         lambda d: d["abilities"].__setitem__("int", 10),
         "pinned scores"),
        ("wizard known_l1", WIZARD_RIG,
         validate_wizard_rig,
         lambda d: d["known_l1"].pop(),
         "known_l1 must be pinned"),
        ("wizard ranks", WIZARD_RIG, validate_wizard_rig,
         lambda d: d["ranks"].__setitem__(1, 0),
         "ranks must be the pinned"),
        ("rogue ranks", ROGUE_RIG, validate_rogue_rig,
         lambda d: d["ranks"].__setitem__(9, 0),
         "ranks must be the pinned"),
        ("rogue feats", ROGUE_RIG, validate_rogue_rig,
         lambda d: d["feats"].append(99),
         "feats must be pinned"),
        ("rogue dex", ROGUE_RIG, validate_rogue_rig,
         lambda d: d.__setitem__("dex", 18),
         "dex must be pinned"),
        ("item resref", TRAP_ITEM, validate_trap_item,
         lambda d: d.__setitem__("resref", "nw_it_other"),
         "resref must be pinned"),
        ("item verified", TRAP_ITEM, validate_trap_item,
         lambda d: d.__setitem__("module_verified", False),
         "module_verified must be True"),
    ]
    for name, base, validate, mutate, needle in legs:
        snapshot = copy.deepcopy(base)
        try:
            mutate(base)
            check(validate() is True,
                  name + " default still pinned")
            check_raises(lambda b=base, v=validate: v(b),
                         name + " explicit mutated", needle)
        finally:
            base.clear()
            base.update(copy.deepcopy(snapshot))
        check_eq(base, snapshot, name + " restored")
        check(validate() is True, name + " validates after")
    # Totals read the pinned snapshot, not the live dict.
    snapshot = copy.deepcopy(ROGUE_RIG)
    try:
        ROGUE_RIG["dex"] = 18
        ROGUE_RIG["ranks"][9] = 0
        check_eq(open_lock_total(), 5,
                 "total immune to module mutation")
        check_eq(pickpocket_total(), 5,
                 "pickpocket immune to module mutation")
    finally:
        ROGUE_RIG.clear()
        ROGUE_RIG.update(copy.deepcopy(snapshot))
    check_eq(ROGUE_RIG, snapshot, "rogue restored")


def test_fire_orders_and_census():
    orders = [
        ("COUNTERSPELL_FIRE_ORDER", 8,
         "9a5873e5c93f679f3ba863335d03589946b5f724f7d4476a9fafe32bbe3a0a92"),
        ("LOCKFLIP_FIRE_ORDER", 5,
         "a97ce5f311ce48247c1015049f2dc753ab90377ce9347e051dd127658cbadede"),
        ("PICKPOCKET_FIRE_ORDER", 6,
         "9e788bc83b163f5cfa0ee99ca573bd2a33f1e2604b565fa1d25082d1e972265d"),
        ("STORE_IDENTIFY_FIRE_ORDER", 4,
         "8e1a24979ba437c950d7c41d5b427cd5169ad982bffcea066544e686d14e8474"),
        ("COUNTERSPELL_OPTION1", 7,
         "0840e9a8d38dc232f6685eb4e6322acba63bc7c756a3563e52b78040535a81c8"),
    ]
    for name, length, digest in orders:
        order = getattr(ss, name)
        check_eq(type(order), tuple, name + " tuple")
        check_eq(len(order), length, name + " length")
        check_eq(len(set(order)), length,
                 name + " no duplicates")
        check(all(isinstance(s, str) and s for s in order),
              name + " non-empty strings")
        check_eq(hashlib.sha256(
            repr(order).encode()).hexdigest(), digest,
            name + " exact content/order")
    check_eq(dict(ss.PICKPOCKET_PREDICTED_FEEDBACK), {
        4: "SKILL_PICKPOCKET_STOLE_ITEM",
        5: "SKILL_PICKPOCKET_STOLE_GOLD",
        46: "SKILL_PICKPOCKET_ATTEMPTING_TO_STEAL",
        47: "SKILL_PICKPOCKET_STOLE_ITEM_TARGET",
        48: "SKILL_PICKPOCKET_STOLE_GOLD_TARGET",
    }, "predicted feedback exact")
    try:
        ss.PICKPOCKET_PREDICTED_FEEDBACK[4] = "x"
    except TypeError:
        check(True, "predicted feedback frozen")
    else:
        raise AssertionError("predicted feedback mutable")
    # Census pinned structurally: module docstring via AST,
    # not flattened source text a comment could satisfy.
    path = os.path.join(ROOT, "tools", "staging_specs.py")
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    doc = ast.get_docstring(tree)
    flat = " ".join(doc.split())
    check("40 works / 11 partial / 2 missing / "
          "2 not exercised" in flat,
          "census current in module docstring")
    strings = [n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant)
               and isinstance(n.value, str)]
    check(all("34/15/4/2" not in s for s in strings),
          "stale census split in no string literal")


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = ss._main(argv)
    return rc, out.getvalue(), err.getvalue()


def test_main():
    rc, out, err = run_main([])
    check_eq(rc, 0, "_main rc")
    check_eq(err, "", "_main stderr empty")
    check_eq(out, (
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
        "'object_id': 12345}\n"), "_main stdout exact")
    for argv in (["-h"], ["--help"]):
        rc, out, err = run_main(argv)
        check_eq(rc, 0, "_main %r rc" % argv)
        check_eq(out, "usage: staging_specs.py [--help]\n"
                 "Validate the pinned rig specs and print "
                 "the set-leg / counterspell call shapes. "
                 "No other arguments.\n",
                 "_main %r stdout" % argv)
        check_eq(err, "", "_main %r stderr" % argv)
    for argv in (["x"], [""], ["help"], ["-h", "x"],
                 ["--help", "x"], ["--", "-h"]):
        rc, out, err = run_main(argv)
        check_eq(rc, 2, "_main %r rc" % argv)
        check_eq(out, "usage: staging_specs.py [--help]\n",
                 "_main %r stdout" % argv)
        check_eq(err, "", "_main %r stderr" % argv)
    # Invalid pinned spec of each rig: clean rc 2, reason
    # on stderr, nothing on stdout, state restored.
    # Shape-invalid mutations: identity pins compare
    # against the pinned snapshot itself, so mutating the
    # private snapshot re-pins identity (residual); only
    # shape checks can refuse a default validation.
    pinned = [
        ("trap", ss._PINNED_TRAP_RIG, "xp", 1,
         "fresh-upload rules"),
        ("item", ss._PINNED_TRAP_ITEM, "module_verified",
         False, "module_verified must be True"),
        ("wizard", ss._PINNED_WIZARD_RIG, "abilities",
         dict(WIZARD_RIG["abilities"], int=10),
         "Int 10 cannot cast 1st-level spells"),
        ("rogue", ss._PINNED_ROGUE_RIG, "ranks",
         {**ROGUE_RIG["ranks"], 9: 0},
         "lockflip pick leg needs Open Lock ranks"),
    ]
    for name, spec, key, bad, needle in pinned:
        snapshot = copy.deepcopy(spec)
        try:
            spec[key] = bad
            rc, out, err = run_main([])
            check_eq(rc, 2, "_main invalid %s rc" % name)
            check_eq(out, "",
                     "_main invalid %s stdout" % name)
            check(err.startswith("staging_specs: ")
                  and needle in err
                  and err.endswith("\n")
                  and "Traceback" not in err,
                  "_main invalid %s stderr %r"
                  % (name, err))
        finally:
            spec.clear()
            spec.update(copy.deepcopy(snapshot))
        check_eq(spec, snapshot,
                 "_main %s pinned restored" % name)
    rc, out, err = run_main([])
    check_eq(rc, 0, "_main rc after restores")


def main():
    test_harness()
    test_defaults_and_shapes()
    test_identity()
    test_bounds()
    test_totals()
    test_keys()
    test_build_commands()
    test_call_builders()
    test_mutation_isolation()
    test_fire_orders_and_census()
    test_main()
    check_eq(CHECKS[0], EXPECTED_CHECKS + 1,
             "exact check count plain and -O")
    print("test_staging_specs_299_residual: PASS "
          "(%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
