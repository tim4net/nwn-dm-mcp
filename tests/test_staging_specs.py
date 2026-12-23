#!/usr/bin/env python3
"""Staging-spec tests for #114 counterspell and
#115 traps desk prep (tools/staging_specs.py).

Audit #580 hardening: counted check() verdict that
survives -O (no bare assert carries a verdict, AST
leg pins that); validate_trap_item exercised with
one refusal per branch; every refusal pins its exact
message; oid ceiling 0xFFFFFFFE / sentinel
0xFFFFFFFF / over-range, position at exactly
+/-1000.0 and beyond, memorize slot at/above
slots_per_day and slots_per_day outside 1..16 all
witnessed; build argv list and disable call exact;
all four skill ids pinned numerically; fire orders
pinned by length, step numbering and sha256 of the
exact tuple (substring legs retained as readable
anchors); cue script pinned by exact load-bearing
lines, single-cast count and sha256; fixture
reparse against independent golden values (names,
tag, race, abilities, HP, saves, AC, feats, ranks,
known/memorized spells, item count) with named
failure per fixture; named legs in a counted
registry so an early failure names its leg and the
registry floor pins that every leg ran.

Residuals pinned, not endorsed: fire-order and cue
pins are digest-exact, so a deliberate recipe change
must update the digest in the same change (that is
the point); fixture goldens record the built .bic
values as found, including rogue/trap Race 51,
without endorsing them as chargen-correct; no live
seat, server or module is driven here.

Run: python3 tests/test_staging_specs.py
(plain and -O must report the identical check count)
"""
import ast
import copy
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

from gff_edit import Editor, parse_path  # noqa: E402
from staging_specs import (  # noqa: E402
    OBJECT_INVALID, TRAP_RIG, TRAP_ITEM,
    COUNTERSPELL_CUE_SCRIPT, COUNTERSPELL_FIRE_ORDER,
    COUNTERSPELL_OPTION1,
    WIZARD_RIG, ROGUE_RIG, LOCKFLIP_FIRE_ORDER,
    PICKPOCKET_FIRE_ORDER, STORE_IDENTIFY_FIRE_ORDER,
    PICKPOCKET_PREDICTED_FEEDBACK,
    SPELL_MAGIC_MISSILE, SKILL_OPEN_LOCK,
    SKILL_PICKPOCKET, SKILL_DISABLE_TRAP,
    SKILL_SET_TRAP,
    validate_trap_rig, validate_trap_item,
    trap_rig_build_commands,
    set_trap_call, set_trap_skill_call,
    disable_trap_call,
    counterspell_toggle, validate_wizard_rig,
    memorize_magic_missile_call, cast_magic_missile_call,
    validate_rogue_rig, open_lock_total, open_lock_call,
    pickpocket_total, pickpocket_call,
)

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check %d failed: %s" % (CHECKS[0], msg))


def check_eq(got, want, msg):
    check(got == want,
          "%s: got %r want %r" % (msg, got, want))


def expect_value_error(fn, label, want_msg):
    CHECKS[0] += 1
    try:
        fn()
    except ValueError as exc:
        if str(exc) != want_msg:
            raise AssertionError(
                "check %d failed: %s: refusal %r "
                "want exact %r"
                % (CHECKS[0], label, str(exc), want_msg))
        return
    raise AssertionError(
        "check %d failed: expected ValueError: %s"
        % (CHECKS[0], label))


def leg_constants():
    check_eq(OBJECT_INVALID, 2130706432, "OBJECT_INVALID")
    check_eq(SPELL_MAGIC_MISSILE, 107, "SPELL_MAGIC_MISSILE")
    # All four skill ids pinned numerically (#580
    # class 5): a drifted constant must fail here,
    # not pass as its own lookup key.
    check_eq(SKILL_DISABLE_TRAP, 2, "SKILL_DISABLE_TRAP")
    check_eq(SKILL_OPEN_LOCK, 9, "SKILL_OPEN_LOCK")
    check_eq(SKILL_PICKPOCKET, 13, "SKILL_PICKPOCKET")
    check_eq(SKILL_SET_TRAP, 15, "SKILL_SET_TRAP")
    check_eq(COUNTERSPELL_CUE_SCRIPT,
             "module-scripts/rgx_cs_cue.nss", "cue path")


def leg_trap_rig():
    check(validate_trap_rig() is True, "trap rig validates")
    check_eq(TRAP_RIG["ranks"],
             {2: 4, 5: 4, 6: 4, 8: 4, 9: 4, 13: 4,
              14: 4, 15: 4}, "trap rig ranks exact")
    check(21 not in TRAP_RIG["ranks"], "Tumble dropped")
    check_eq(sum(TRAP_RIG["ranks"].values()), 32,
             "trap rig rank total")
    check_eq(TRAP_RIG["fixture"],
             "fixtures/bic/rgxtrap1.bic", "trap fixture")
    check_eq(TRAP_RIG["tag"], "RGX_TRAP1", "trap tag")
    check_eq(TRAP_RIG["class_id"], 8, "trap class")
    check_eq(TRAP_RIG["level"], 1, "trap level")
    check_eq(TRAP_RIG["hp"], (7, 7), "trap hp")
    check_eq(TRAP_RIG["feats"], [0, 3], "trap feats")
    # A rig without Set Trap (the rgxrogue1 shape)
    # must fail validation: that was the #115 gap.
    rogue = dict(TRAP_RIG)
    rogue["ranks"] = {2: 4, 5: 4, 6: 4, 8: 4,
                      9: 4, 13: 4, 14: 4, 21: 4}
    expect_value_error(
        lambda: validate_trap_rig(rogue),
        "no Set Trap ranks",
        "trap rig ranks must be the pinned skill set "
        "{2: 4, 5: 4, 6: 4, 8: 4, 9: 4, 13: 4, 14: 4, "
        "15: 4}")
    expect_value_error(
        lambda: validate_trap_rig(None),
        "trap rig explicit None",
        "trap rig spec must be a dict")
    # Build sequence: full argv list equality (#580
    # class 4), not membership in cmds[0].
    check_eq(trap_rig_build_commands(),
             [["python3", "tools/bic_builder.py",
               "fixtures/bic/legalplayer1.bic",
               "fixtures/bic/rgxtrap1.bic",
               "--first", "Rig", "--last", "Trapper",
               "--class", "8", "--tag", "RGX_TRAP1"]],
             "trap rig build commands exact")


def leg_trap_item():
    # Trap item resref module-verified live
    # 2026-12-16 (dm_give landed, base_item 64 x3,
    # #115 comment 7776954639).
    check_eq(TRAP_ITEM,
             {"resref": "nw_it_trap001",
              "label": "minor spike trap kit (stock)",
              "module_verified": True,
              "provenance":
                  "stock x0_inc_skills.nss sTrapKit; "
                  "dm_give landed 2026-12-16"},
             "TRAP_ITEM exact")
    check(validate_trap_item() is True,
          "trap item validates")
    check(validate_trap_item(copy.deepcopy(TRAP_ITEM))
          is True, "trap item explicit copy validates")

    def variant(**kw):
        spec = copy.deepcopy(TRAP_ITEM)
        spec.update(kw)
        return spec

    expect_value_error(
        lambda: validate_trap_item(
            variant(resref="nw_it_trap002")),
        "trap item wrong resref",
        "trap item resref must be pinned "
        "'nw_it_trap001', got 'nw_it_trap002'")
    expect_value_error(
        lambda: validate_trap_item(variant(label="")),
        "trap item empty label",
        "trap item label must be a non-empty string")
    expect_value_error(
        lambda: validate_trap_item(variant(label=None)),
        "trap item None label",
        "trap item label must be a non-empty string")
    expect_value_error(
        lambda: validate_trap_item(variant(provenance="")),
        "trap item empty provenance",
        "trap item provenance must be a non-empty string")
    expect_value_error(
        lambda: validate_trap_item(
            variant(module_verified=False)),
        "trap item not verified",
        "trap item module_verified must be True")
    expect_value_error(
        lambda: validate_trap_item(
            variant(module_verified=1)),
        "trap item verified int 1 is not True",
        "trap item module_verified must be True")
    expect_value_error(
        lambda: validate_trap_item(variant(extra_key=1)),
        "trap item extra key",
        "trap item spec unknown keys [\"'extra_key'\"]")
    missing = copy.deepcopy(TRAP_ITEM)
    del missing["label"]
    expect_value_error(
        lambda: validate_trap_item(missing),
        "trap item missing label",
        "trap item spec needs field 'label'")
    expect_value_error(
        lambda: validate_trap_item(None),
        "trap item explicit None",
        "trap item spec must be a dict")


def leg_set_trap():
    # Set leg: use the kit item at an explicit ground
    # point (UseItem 0x46 -> AddTrapActions). The
    # UseSkill OBJECT_INVALID form failed live
    # 2026-12-16 (#115 comment 7776954639) and survives
    # only as the named falsification arm.
    check_eq(set_trap_call(424243, 10.0, 20.0, 0.0),
             {"action": "use_item", "item_id": 424243,
              "property_index": 0,
              "position": [10.0, 20.0, 0.0]},
             "set trap call exact")
    check_eq(set_trap_call(424243, 1.0, 2.0, 0.0,
                           property_index=2)
             ["property_index"], 2, "property_index 2")
    # BYTE bound: 255 is the last legal index.
    check_eq(set_trap_call(424243, 0, 0, 0,
                           property_index=255)
             ["property_index"], 255, "property_index 255")
    for bad_oid in (OBJECT_INVALID, None, True, False,
                    0, -1, "424243", 1.5,
                    0xFFFFFFFF, 0x100000000):
        expect_value_error(
            lambda o=bad_oid: set_trap_call(o, 0, 0, 0),
            "set leg bad kit oid %r" % (bad_oid,),
            "set leg needs a real kit oid")
    # Oid ceiling: 0xFFFFFFFE is the last legal oid.
    check_eq(set_trap_call(0xFFFFFFFE, 0, 0, 0)["item_id"],
             0xFFFFFFFE, "set leg oid ceiling")
    for bad_pos in [(None, 0, 0), ("1", 0, 0),
                    (True, 0, 0), (float("nan"), 0, 0),
                    (0, float("inf"), 0),
                    (0, 0, float("-inf")),
                    (1000.1, 0, 0), (0, -1000.1, 0),
                    (0, 0, 100000.0)]:
        expect_value_error(
            lambda p=bad_pos: set_trap_call(424243, *p),
            "set leg bad position %r" % (bad_pos,),
            "set leg position must be finite numbers")
    # Position bound: exactly +/-1000.0 is legal.
    check_eq(set_trap_call(424243, 1000.0, -1000.0,
                           1000.0)["position"],
             [1000.0, -1000.0, 1000.0],
             "set leg position at bound")
    for bad_idx in (-1, True, 1.5, "0", None, 256):
        expect_value_error(
            lambda i=bad_idx: set_trap_call(
                424243, 0, 0, 0, property_index=i),
            "set leg bad property_index %r" % (bad_idx,),
            "set leg needs a property_index 0..255")
    check_eq(set_trap_skill_call(10.0, 20.0, 0.0),
             {"skill": "set_trap",
              "object_id": OBJECT_INVALID,
              "subskill": 0, "x": 10.0, "y": 20.0,
              "z": 0.0},
             "set skill falsification arm exact")
    check_eq(set_trap_skill_call(1.0, 2.0, 0.0,
                                 subskill=1)["subskill"],
             1, "set skill arm subskill 1")


def leg_disable_counterspell():
    # Disable leg: real oid only, exact dict (#580
    # class 4: position pinned too).
    check_eq(disable_trap_call(424242, 1.0, 2.0, 0.0),
             {"skill": "disable_trap",
              "object_id": 424242,
              "x": 1.0, "y": 2.0, "z": 0.0},
             "disable trap call exact")
    # Counterspell: full form both directions.
    check_eq(counterspell_toggle(777),
             {"mode": "counterspell", "object_id": 777},
             "counterspell toggle exact")
    check_eq(counterspell_toggle(0xFFFFFFFE)["object_id"],
             0xFFFFFFFE, "counterspell oid ceiling")


def leg_cue_script():
    cue = os.path.join(HERE, "..", COUNTERSPELL_CUE_SCRIPT)
    check(os.path.isfile(cue), "cue script exists %s" % cue)
    with open(cue, "rb") as fh:
        raw = fh.read()
    body = raw.decode("utf-8")
    check_eq(hashlib.sha256(raw).hexdigest(),
             "ed05cb449a1f0ab2984d3e5f51f5bdea2e12bb980"
             "1058e75317896075da2a337",
             "cue script sha256")
    lines = [ln.strip() for ln in body.splitlines()
             if ln.strip()
             and not ln.strip().startswith("//")]
    check_eq(lines,
             ["void main()",
              "{",
              "int nSpell = GetLocalInt(OBJECT_SELF, "
              "\"RGX_CS_SPELL\");",
              "object oTarget = IntToObject(",
              "GetLocalInt(OBJECT_SELF, "
              "\"RGX_CS_TARGET\"));",
              "if (nSpell <= 0) return;",
              "if (!GetIsObjectValid(oTarget)) "
              "oTarget = OBJECT_SELF;",
              "ClearAllActions(TRUE);",
              "ActionCastSpellAtObject(nSpell, oTarget,",
              "METAMAGIC_ANY, TRUE);",
              "}"],
             "cue script code lines exact")
    check_eq(body.count("ActionCastSpellAtObject"), 1,
             "cue script single cast")


def leg_wizard():
    check(validate_wizard_rig() is True,
          "wizard rig validates")
    check_eq(WIZARD_RIG["class_id"], 10, "wizard class")
    check_eq(WIZARD_RIG["abilities"],
             {"str": 10, "dex": 13, "con": 12,
              "int": 16, "wis": 11, "cha": 14},
             "wizard abilities exact")
    check_eq(WIZARD_RIG["known_l1"],
             [102, 24, 107, 86, 165, 16],
             "wizard known_l1 exact")
    check_eq(WIZARD_RIG["known_l0"],
             [424, 37, 439, 416, 100, 144, 151],
             "wizard known_l0 exact")
    check_eq(WIZARD_RIG["l1_slots_per_day"], 2,
             "wizard slots per day")
    check_eq(WIZARD_RIG["tag"], "RGX_WIZ1", "wizard tag")
    check_eq(WIZARD_RIG["memorized_l1"], [],
             "wizard memorized empty")
    check_eq(WIZARD_RIG["memorized_l1_target"], 107,
             "wizard memorized target")
    druidish = dict(WIZARD_RIG)
    druidish["abilities"] = dict(WIZARD_RIG["abilities"],
                                 int=10)
    expect_value_error(
        lambda: validate_wizard_rig(druidish),
        "Int 10 wizard rig",
        "wizard rig abilities must be the pinned scores "
        "{'str': 10, 'dex': 13, 'con': 12, 'int': 16, "
        "'wis': 11, 'cha': 14}")
    noknown = dict(WIZARD_RIG)
    noknown["known_l1"] = [102, 24, 86, 165, 16, 66]
    expect_value_error(
        lambda: validate_wizard_rig(noknown),
        "107 not known",
        "wizard rig known_l1 must be pinned "
        "[102, 24, 107, 86, 165, 16], got "
        "[102, 24, 86, 165, 16, 66]")
    expect_value_error(
        lambda: validate_wizard_rig(None),
        "wizard explicit None",
        "wizard rig spec must be a dict")
    # Exact memorize/cast call shapes.
    check_eq(memorize_magic_missile_call(1),
             {"spell_id": 107, "spell_slot": 1,
              "multi_class": 0}, "memorize call exact")
    check_eq(memorize_magic_missile_call(0)["spell_slot"],
             0, "memorize slot 0")
    check_eq(cast_magic_missile_call(888),
             {"spell_id": 107, "flags": 1, "target": 888,
              "multi_class": 0}, "cue cast exact")
    # Slot bound: at slots_per_day refuses, one below
    # is the last legal slot, at both the rig default
    # (2) and the slots_per_day ceiling (16).
    expect_value_error(
        lambda: memorize_magic_missile_call(2),
        "memorize slot at slots_per_day",
        "needs a recorded L1 slot index below "
        "slots_per_day")
    check_eq(memorize_magic_missile_call(
        15, slots_per_day=16)["spell_slot"], 15,
        "memorize slot 15 of 16")
    expect_value_error(
        lambda: memorize_magic_missile_call(
            16, slots_per_day=16),
        "memorize slot 16 of 16",
        "needs a recorded L1 slot index below "
        "slots_per_day")
    check_eq(memorize_magic_missile_call(
        0, slots_per_day=1)["spell_slot"], 0,
        "memorize slot 0 of 1")
    for bad_spd in (0, 17, -1, True, 1.5, "2", None):
        expect_value_error(
            lambda s=bad_spd: memorize_magic_missile_call(
                0, slots_per_day=s),
            "memorize bad slots_per_day %r" % (bad_spd,),
            "slots_per_day must be int 1..16")
    for bad_slot in (True, -1, 1.5, "0", None):
        expect_value_error(
            lambda s=bad_slot:
                memorize_magic_missile_call(s),
            "memorize bad slot %r" % (bad_slot,),
            "needs a recorded L1 slot index below "
            "slots_per_day")


def check_fire_order(order, want_len, want_sha, label,
                     anchors):
    check_eq(len(order), want_len, label + " length")
    check_eq(hashlib.sha256(repr(order).encode())
             .hexdigest(), want_sha, label + " sha256")
    for i, step in enumerate(order):
        check(step.startswith("%d. " % i),
              "%s step %d numbering: %r"
              % (label, i, step[:40]))
    joined = "\n".join(order)
    for anchor in anchors:
        check(anchor in joined,
              "%s anchor %r" % (label, anchor))


def leg_fire_orders():
    check_fire_order(
        COUNTERSPELL_FIRE_ORDER, 8,
        "9a5873e5c93f679f3ba863335d03589946b5f724f7d"
        "4476a9fafe32bbe3a0a92",
        "counterspell fire order",
        ["player_memorize", "107", "flags: 1",
         "Ready=1"])
    fire = "\n".join(COUNTERSPELL_FIRE_ORDER)
    check(fire.index("player_memorize")
          < fire.index("player_rest"),
          "memorize precedes rest")
    check_eq(len(COUNTERSPELL_OPTION1), 7,
             "counterspell option1 length")
    check_eq(hashlib.sha256(
        repr(COUNTERSPELL_OPTION1).encode()).hexdigest(),
        "0840e9a8d38dc232f6685eb4e6322acba63bc7c756a"
        "3563e52b78040535a81c8",
        "counterspell option1 sha256")
    check_fire_order(
        LOCKFLIP_FIRE_ORDER, 5,
        "a97ce5f311ce48247c1015049f2dc753ab90377ce934"
        "7e051dd127658cbadede",
        "lockflip fire order",
        ["open_lock", "feedback 15"])
    check_fire_order(
        PICKPOCKET_FIRE_ORDER, 6,
        "9e788bc83b163f5cfa0ee99ca573bd2a33f1e2604b5"
        "65fa1d25082d1e972265d",
        "pickpocket fire order",
        ["pickpocket", "refresh", "held tester seat"])
    pp = "\n".join(PICKPOCKET_FIRE_ORDER)
    check(pp.index("action: read")
          < pp.index("player_use_skill"),
          "inventory baseline precedes pickpocket fire")
    check_fire_order(
        STORE_IDENTIFY_FIRE_ORDER, 4,
        "8e1a24979ba437c950d7c41d5b427cd5169ad982bffc"
        "ea066544e686d14e8474",
        "store identify fire order",
        ["action: identify", "no client open verb",
         "Identified 0->1"])


def leg_rogue():
    check(validate_rogue_rig() is True,
          "rogue rig validates")
    check_eq(ROGUE_RIG["ranks"],
             {2: 4, 5: 4, 6: 4, 8: 4, 9: 4, 13: 4,
              14: 4, 21: 4}, "rogue ranks exact")
    check_eq(open_lock_total(), 5, "open lock total")
    check_eq(pickpocket_total(), 5, "pickpocket total")
    unranked = dict(ROGUE_RIG)
    unranked["ranks"] = {2: 4, 5: 4, 6: 4, 8: 4,
                         13: 4, 14: 4, 21: 4, 0: 4}
    expect_value_error(
        lambda: validate_rogue_rig(unranked),
        "no Open Lock ranks",
        "rogue rig ranks must be the pinned skill set "
        "{2: 4, 5: 4, 6: 4, 8: 4, 9: 4, 13: 4, 14: 4, "
        "21: 4}")
    expect_value_error(
        lambda: validate_rogue_rig(None),
        "rogue explicit None",
        "rogue rig spec must be a dict")
    check_eq(open_lock_call(21740, 1.0, 2.0, 0.0),
             {"skill": "open_lock", "object_id": 21740,
              "x": 1.0, "y": 2.0, "z": 0.0},
             "open lock call exact")
    check_eq(pickpocket_call(31337, 1.0, 2.0, 0.0),
             {"skill": "pickpocket", "object_id": 31337,
              "x": 1.0, "y": 2.0, "z": 0.0},
             "pickpocket call exact")
    no_pp = dict(ROGUE_RIG)
    no_pp["ranks"] = {2: 4, 5: 4, 6: 4, 8: 4,
                      9: 4, 14: 4, 21: 4, 0: 4}
    expect_value_error(
        lambda: pickpocket_total(no_pp),
        "no Pick Pocket ranks",
        "rogue rig ranks must be the pinned skill set "
        "{2: 4, 5: 4, 6: 4, 8: 4, 9: 4, 13: 4, 14: 4, "
        "21: 4}")
    # Predicted feedback ids are a watch list only;
    # 57/150 observed live in FEEDBACK_NAMES, not here.
    check_eq(dict(PICKPOCKET_PREDICTED_FEEDBACK),
             {4: "SKILL_PICKPOCKET_STOLE_ITEM",
              5: "SKILL_PICKPOCKET_STOLE_GOLD",
              46: "SKILL_PICKPOCKET_ATTEMPTING_TO_STEAL",
              47: "SKILL_PICKPOCKET_STOLE_ITEM_TARGET",
              48: "SKILL_PICKPOCKET_STOLE_GOLD_TARGET"},
             "predicted feedback exact")


def leg_builder_matrices():
    # Sibling bool validators (PR #159 guarded
    # set_trap_call alone). Every builder refuses
    # bool/zero/negative/None/str/float/sentinel/
    # over-range oids with its own exact message, and
    # nan/inf/str/None/bool/over-bound positions.
    oid_builders = [
        ("disable",
         lambda oid: disable_trap_call(oid, 0, 0, 0),
         "disable leg needs a real trap oid"),
        ("counterspell", counterspell_toggle,
         "counterspell needs a caster oid"),
        ("cue cast", cast_magic_missile_call,
         "cue cast needs a target oid"),
        ("open_lock",
         lambda oid: open_lock_call(oid, 0, 0, 0),
         "pick leg needs a real door oid"),
        ("pickpocket",
         lambda oid: pickpocket_call(oid, 1.0, 0, 0),
         "pickpocket leg needs a real target oid"),
    ]
    for name, build, msg in oid_builders:
        for bad_oid in (True, False, 0, -1, None,
                        "777", 1.5, OBJECT_INVALID,
                        0xFFFFFFFF, 0x100000000):
            expect_value_error(
                lambda b=build, o=bad_oid: b(o),
                "%s bad oid %r" % (name, bad_oid), msg)
        # Ceiling oid is legal for every builder.
        built = build(0xFFFFFFFE)
        check_eq(built.get("object_id",
                           built.get("target")),
                 0xFFFFFFFE, name + " oid ceiling")
    pos_builders = [
        ("disable",
         lambda p: disable_trap_call(424242, *p),
         "disable leg position must be finite numbers"),
        ("set skill arm",
         lambda p: set_trap_skill_call(*p),
         "set skill arm position must be finite numbers"),
        ("open_lock",
         lambda p: open_lock_call(21740, *p),
         "pick leg position must be finite numbers"),
        ("pickpocket",
         lambda p: pickpocket_call(31337, *p),
         "pickpocket leg position must be the "
         "perceived target position, not (0,0,0)"),
    ]
    for name, build, msg in pos_builders:
        for bad_pos in [(None, 0, 0), ("1", 0, 0),
                        (True, 0, 0),
                        (float("nan"), 0, 0),
                        (0, float("inf"), 0),
                        (0, 0, float("-inf")),
                        (1000.1, 0, 0), (0, -1000.1, 0)]:
            expect_value_error(
                lambda b=build, p=bad_pos: b(p),
                "%s bad position %r" % (name, bad_pos),
                msg)
        # At-bound position is legal for every builder.
        built = build((1000.0, -1000.0, 1000.0))
        check_eq((built["x"], built["y"], built["z"]),
                 (1000.0, -1000.0, 1000.0),
                 name + " position at bound")
    # Pickpocket origin refusal is its own cause.
    expect_value_error(
        lambda: pickpocket_call(31337, 0, 0, 0),
        "pickpocket origin",
        "pickpocket leg position must be the perceived "
        "target position, not (0,0,0)")
    for bad_sub in (True, -1, 1.5, "1", None, 2, 255):
        expect_value_error(
            lambda s=bad_sub: set_trap_skill_call(
                0, 0, 0, subskill=s),
            "set skill arm bad subskill %r" % (bad_sub,),
            "set skill arm needs a subskill 0 or 1")


# Independent fixture goldens (#580 class 8): values
# read from the built .bic files, written here as
# literals so a spec+fixture pair drifted together
# still fails.
ROGUE_GOLDEN = {
    "fixture": "fixtures/bic/rgxrogue1.bic",
    "first": "Rig", "last": "Rogue", "tag": "RGX_ROGUE1",
    "race": 51, "gender": 1,
    "abilities": {"Str": 14, "Dex": 13, "Con": 13,
                  "Int": 10, "Wis": 16, "Cha": 10},
    "hp": 7, "class": 8, "feats": [0, 3],
    "ranks": {2: 4, 5: 4, 6: 4, 8: 4, 9: 4, 13: 4,
              14: 4, 21: 4},
    "skill_list_len": 28, "ac": 14, "bab": 0,
    "saves": (4, 2, 5),
}
TRAP_GOLDEN = dict(
    ROGUE_GOLDEN,
    fixture="fixtures/bic/rgxtrap1.bic",
    last="Trapper", tag="RGX_TRAP1",
    ranks={2: 4, 5: 4, 6: 4, 8: 4, 9: 4, 13: 4,
           14: 4, 15: 4})
WIZARD_GOLDEN = {
    "fixture": "fixtures/bic/rgxwiz1.bic",
    "first": "Rig", "last": "Wizard", "tag": "RGX_WIZ1",
    "race": 6, "gender": 1,
    "abilities": {"Str": 10, "Dex": 13, "Con": 12,
                  "Int": 16, "Wis": 11, "Cha": 14},
    "hp": 5, "class": 10, "feats": [51, 170, 180, 303,
                                    945],
    "ranks": {1: 4, 7: 4, 12: 2, 14: 2, 16: 4},
    "skill_list_len": 39, "ac": 11, "bab": 0,
    "saves": (1, 1, 2),
}
def leg_fixtures():
    def load_fixture(golden):
        path = os.path.join(HERE, "..", golden["fixture"])
        check(os.path.isfile(path),
              "fixture exists %s" % golden["fixture"])
        try:
            with open(path, "rb") as fh:
                return Editor(fh.read())
        except Exception as exc:
            raise AssertionError(
                "fixture %s failed to parse: %r"
                % (golden["fixture"], exc))

    def scalar(ed, path):
        _fi, ft, doo = ed.resolve(parse_path(path))
        return ed.gff.scalar_value(ft, doo)

    def text(ed, path):
        _fi, ft, doo = ed.resolve(parse_path(path))
        if ft == 12:
            _strref, subs = ed.gff.locstring_value(doo)
            return subs[0][1] if subs else ""
        if ft == 10:
            return ed.gff.string_value(doo)
        return ed.gff.resref_value(doo)

    def ranks(ed, path):
        _fi, _ft, doo = ed.resolve(parse_path(path))
        out = {}
        for i, si in enumerate(
                ed.gff.list_struct_indices(doo)):
            _f, ft, d = ed._fields(si)["Rank"]
            rank = ed.gff.scalar_value(ft, d)
            if rank:
                out[i] = rank
        return out

    def spell_list(ed, path):
        _fi, _ft, doo = ed.resolve(parse_path(path))
        return [ed.gff.scalar_value(
                    *ed._fields(si)["Spell"][1:])
                for si in ed.gff.list_struct_indices(doo)]

    def list_len(ed, path):
        _fi, _ft, doo = ed.resolve(parse_path(path))
        return len(ed.gff.list_struct_indices(doo))

    for golden in (ROGUE_GOLDEN, TRAP_GOLDEN,
                   WIZARD_GOLDEN):
        label = golden["fixture"]
        ed = load_fixture(golden)
        check_eq(text(ed, "FirstName"), golden["first"],
                 label + " first name")
        check_eq(text(ed, "LastName"), golden["last"],
                 label + " last name")
        check_eq(text(ed, "Tag"), golden["tag"],
                 label + " tag")
        check_eq(text(ed, "TemplateResRef"), "",
                 label + " template resref empty")
        check_eq(scalar(ed, "Race"), golden["race"],
                 label + " race")
        check_eq(scalar(ed, "Gender"), golden["gender"],
                 label + " gender")
        for field, want in golden["abilities"].items():
            check_eq(scalar(ed, field), want,
                     label + " " + field)
        check_eq(scalar(ed, "HitPoints"), golden["hp"],
                 label + " HitPoints")
        check_eq(scalar(ed, "MaxHitPoints"), golden["hp"],
                 label + " MaxHitPoints")
        check_eq(scalar(ed, "CurrentHitPoints"),
                 golden["hp"], label + " CurrentHitPoints")
        check_eq(scalar(ed, "ClassList[0].Class"),
                 golden["class"], label + " class")
        check_eq(scalar(ed, "ClassList[0].ClassLevel"), 1,
                 label + " class level")
        check_eq(list_len(ed, "ClassList"), 1,
                 label + " one class")
        check_eq(list_len(ed, "LvlStatList"), 1,
                 label + " one level record")
        check_eq(ranks(ed, "SkillList"), golden["ranks"],
                 label + " SkillList ranks golden")
        check_eq(ranks(ed, "LvlStatList[0].SkillList"),
                 golden["ranks"],
                 label + " LvlStat ranks golden")
        check_eq(list_len(ed, "SkillList"),
                 golden["skill_list_len"],
                 label + " SkillList length")
        _fi, _ft, doo = ed.resolve(parse_path("FeatList"))
        feats = [ed.gff.scalar_value(
                     *ed._fields(si)["Feat"][1:])
                 for si in ed.gff.list_struct_indices(doo)]
        check_eq(feats, golden["feats"], label + " feats")
        check_eq(scalar(ed, "Experience"), 0,
                 label + " Experience")
        check_eq(scalar(ed, "Gold"), 0, label + " Gold")
        check_eq(scalar(ed, "SkillPoints"), 0,
                 label + " SkillPoints")
        check_eq(list_len(ed, "ItemList"), 0,
                 label + " no items")
        check_eq(scalar(ed, "ArmorClass"), golden["ac"],
                 label + " ArmorClass")
        check_eq(scalar(ed, "BaseAttackBonus"),
                 golden["bab"], label + " BAB")
        check_eq((scalar(ed, "FortSaveThrow"),
                  scalar(ed, "RefSaveThrow"),
                  scalar(ed, "WillSaveThrow")),
                 golden["saves"], label + " saves")
    # Wizard spell lists golden, memorized empty.
    ed = load_fixture(WIZARD_GOLDEN)
    check_eq(scalar(ed, "ClassList[0].School"), 0,
             "wizard school")
    check_eq(spell_list(ed, "ClassList[0].KnownList0"),
             [424, 37, 439, 416, 100, 144, 151],
             "wizard KnownList0 golden")
    check_eq(spell_list(ed, "ClassList[0].KnownList1"),
             [102, 24, 107, 86, 165, 16],
             "wizard KnownList1 golden")
    check_eq(list_len(ed, "ClassList[0].MemorizedList0"),
             0, "wizard MemorizedList0 empty")
    check_eq(list_len(ed, "ClassList[0].MemorizedList1"),
             0, "wizard MemorizedList1 empty")


def leg_no_bare_assert():
    with open(os.path.abspath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [node for node in ast.walk(tree)
            if isinstance(node, ast.Assert)]
    check_eq(len(bare), 0,
             "no bare assert carries a verdict")


LEGS = [
    ("constants", leg_constants),
    ("trap_rig", leg_trap_rig),
    ("trap_item", leg_trap_item),
    ("set_trap", leg_set_trap),
    ("disable_counterspell", leg_disable_counterspell),
    ("cue_script", leg_cue_script),
    ("wizard", leg_wizard),
    ("fire_orders", leg_fire_orders),
    ("rogue", leg_rogue),
    ("builder_matrices", leg_builder_matrices),
    ("fixtures", leg_fixtures),
    ("no_bare_assert", leg_no_bare_assert),
]


def main():
    check(len(LEGS) >= 12,
          "leg registry floor %d" % len(LEGS))
    names = [name for name, _fn in LEGS]
    check_eq(len(set(names)), len(names),
             "leg names distinct")
    for name, fn in LEGS:
        try:
            fn()
        except AssertionError as exc:
            raise AssertionError(
                "leg %s: %s" % (name, exc))
    check(CHECKS[0] >= 300,
          "check count floor %d" % CHECKS[0])
    print("test_staging_specs: ok (%d checks)"
          % CHECKS[0])


if __name__ == "__main__":
    main()
