#!/usr/bin/env python3
"""Desk-side staging specs for the counterspell (#114)
and traps set/disable (#115) witness legs.

Pure data + validation: no server, seat, or module
access. This module pins the exact shapes a placed-seat
session must fire, so the live window is not burned on
recipe errors found in the 2026-12-15 audits:

- ToggleMode has NO (5,1) queue witness; counterspell
  acceptance is effect-only (feedback/combat chat plus
  an actual counter attempt).
- Counterspell toggle-off resends the full form
  (mode + same caster oid); a bare counterspell toggle
  is refused client-side and there is no clear-target
  verb.
- player_use_skill requires object_id. The set-trap
  leg is NOT a UseSkill send: that form (OBJECT_INVALID
  + ground point, feet, and subskill 1) failed live
  2026-12-16 (#115 comment 7776954639, kit never
  consumed). The UseSkill handler passes
  item=OBJECT_INVALID (protocol.py UseSkill pin), so
  the send names no trap kit for the engine to take
  the trap type from; the pinned kit route is UseItem
  (6, 9) property type 0x46 -> AddTrapActions
  (protocol.py UseItem dispatch pin). set_trap_call
  below is that form; set_trap_skill_call keeps the
  failed form as a named falsification arm only.
- The pickpocket rogue rig (rgxrogue1) has Disable
  Trap 4 but Set Trap 0; the trap rig spec below is
  its sibling with Set Trap 4.

Census note: nothing here flips docs/census.md. Rows
stay as counted (40 works / 11 partial / 2 missing /
2 not exercised) until live evidence.

2026-12-15 19:05 CT lane B adds: the second-wizard
rig spec that unblocks counterspell Option 1 (#114:
only wizard in-world was Glimmer's held seat; Druid
rig/tester seats cannot memorize/cast spell 107),
and the lockflip ranked-seat check (#108 arm B:
rgxrogue1 already carries Open Lock 4 ranks).

2026-12-15 19:10 CT lane A adds #105 fire readiness:
pickpocket leg 2 + store-identify control verified
against main 25e4ec3 (PR #124). The outcome witness
is no longer logout-only: player_inventory action=read
(refresh=true forces a full R/I re-send) lists own
items in-session, so baseline/post diffs ride the
tool surface; the saved .bic stays the hard witness
for gold and Identified, which no tool reads.
"""
import copy
import math
from types import MappingProxyType

OBJECT_INVALID = 2130706432

SKILL_DISABLE_TRAP = 2
SKILL_SET_TRAP = 15
SKILL_PICKPOCKET = 13
SKILL_OPEN_LOCK = 9

SPELL_MAGIC_MISSILE = 107  # spells.2da, CAST_REST_RESEARCH.md


# Shared call-builder validators. PR #159 guarded
# set_trap_call alone (bool kit oid passed as oid 1,
# position/property_index unvalidated); every sibling
# builder below had the same hole (verified on main
# d657ea2, 2026-12-16: disable/counterspell/cast/
# open_lock/pickpocket accepted True/0/negative oids,
# memorize accepted spell_slot=True, positions
# accepted nan/inf/str/None). One home for the rules
# so the builders cannot drift apart again.
def _require_oid(oid, what):
    # Oids ride a DWORD and the protocol builders mask
    # & 0xFFFFFFFF, so an over-range oid silently
    # targets a different object (2**32+5 -> oid 5,
    # OBJECT_INVALID+2**32 -> OBJECT_INVALID).
    # 0xFFFFFFFF is the other invalid sentinel
    # (bridge _OID_SENTINELS), never a real object.
    if isinstance(oid, bool) \
            or not isinstance(oid, int) \
            or oid <= 0 or oid > 0xFFFFFFFE \
            or oid == OBJECT_INVALID:
        raise ValueError(what)


# Wire positions are FLOAT (float32), but a staging
# position must also be area-plausible (#299): NWN
# areas cap at 32x32 tiles of 10 m, so 1000 m per axis
# is already generous headroom; 1e38 is a recipe
# error, not a ground point.
_POSITION_MAX = 1000.0


def _require_position(x, y, z, what, allow_origin=True):
    for coord in (x, y, z):
        if isinstance(coord, bool) \
                or not isinstance(coord, (int, float)):
            raise ValueError(what)
        try:
            value = float(coord)
        except OverflowError:
            raise ValueError(what)
        if not math.isfinite(value) \
                or abs(value) > _POSITION_MAX:
            raise ValueError(what)
    if not allow_origin and float(x) == 0.0 \
            and float(y) == 0.0 and float(z) == 0.0:
        raise ValueError(what)


def _require_index(value, what, hi=None):
    if isinstance(value, bool) \
            or not isinstance(value, int) \
            or value < 0 \
            or (hi is not None and value > hi):
        raise ValueError(what)


# Rig-spec shape validation (2026-12-18 audit): the
# validators below used to crash KeyError/TypeError/
# AttributeError on malformed specs and accept
# float/bool/negative ranks, unknown skill ids,
# wrong class/level, bool XP and duplicate known
# spells -- a spec that validates here is what a
# live window fires, so type confusion must refuse
# as ValueError, never pass or traceback.
# Default-spec sentinel: explicit None is a malformed
# spec and must refuse, not silently mean the pin.
_DEFAULT = object()


def _is_int(value):
    return isinstance(value, int) \
        and not isinstance(value, bool)


def _spec_field(spec, key, what):
    if not isinstance(spec, dict) or key not in spec:
        raise ValueError(
            "%s spec needs field %r" % (what, key))
    return spec[key]


def _validate_ranks(spec, what, max_skill):
    ranks = _spec_field(spec, "ranks", what)
    if not isinstance(ranks, dict):
        raise ValueError("%s ranks must be a dict" % what)
    for skill, rank in ranks.items():
        if not _is_int(skill) \
                or not 0 <= skill <= max_skill:
            raise ValueError(
                "%s unknown skill id %r" % (what, skill))
        if not _is_int(rank) or not 0 <= rank <= 4:
            raise ValueError(
                "%s rank for skill %r must be int 0..4"
                % (what, skill))
    return ranks


def _validate_fresh(spec, what):
    for key in ("xp", "gold", "items"):
        if _spec_field(spec, key, what) != 0 \
                or not _is_int(spec[key]):
            raise ValueError(
                "fresh-upload rules: XP/gold/items 0")


# Feat/spell ids index 2da tables; 2047 is a generous
# ceiling for both (pinned ids top out under 1000), so
# 999999 is a recipe error, not a sheet (#299).
_ID_MAX = 2047


def _validate_id_list(spec, key, what):
    values = _spec_field(spec, key, what)
    if not isinstance(values, (list, tuple)) \
            or any(not _is_int(v) or v < 0 or v > _ID_MAX
                   for v in values) \
            or len(set(values)) != len(values):
        raise ValueError(
            "%s %s must be distinct int ids 0..%d"
            % (what, key, _ID_MAX))
    return values


def _check_keys(spec, pinned, what):
    # Unknown/typo keys refuse instead of silently
    # dropping their validation (#299, same class as
    # dm_remote config keys #297).
    if not isinstance(spec, dict):
        raise ValueError("%s spec must be a dict" % what)
    unknown = set(spec) - set(pinned)
    if unknown:
        raise ValueError(
            "%s spec unknown keys %r"
            % (what, sorted(map(repr, unknown))))


def _pin_fields(spec, pinned, keys, what):
    # Identity fields must equal the pinned rig exactly
    # (#299): a validator that passes a different sheet
    # is not validating the rig the live leg fires.
    for key in keys:
        value = _spec_field(spec, key, what)
        want = pinned[key]
        if isinstance(want, int) \
                and not isinstance(want, bool):
            ok = _is_int(value) and value == want
        elif isinstance(want, (list, tuple)):
            ok = isinstance(value, (list, tuple)) \
                and list(value) == list(want)
        else:
            ok = type(value) is type(want) \
                and value == want
        if not ok:
            raise ValueError(
                "%s %s must be pinned %r, got %r"
                % (what, key, want, value))


def _validate_hp(spec, what, hp_max):
    hp = _spec_field(spec, "hp", what)
    if not isinstance(hp, (list, tuple)) \
            or len(hp) != 2 \
            or any(not _is_int(v) or v < 1 for v in hp) \
            or hp[0] > hp[1] or hp[1] > hp_max:
        raise ValueError(
            "%s hp must be (current, max) ints with "
            "max <= %d (hit die + CON)" % (what, hp_max))
    return hp


def _validate_points_left(spec, what, spent, allowance):
    left = _spec_field(spec, "skill_points_left", what)
    if not _is_int(left) or left < 0 \
            or spent + left > allowance:
        raise ValueError(
            "%s skill_points_left must fit the allowance "
            "(spent %d of %d)" % (what, spent, allowance))


def _validate_abilities(spec, what):
    abilities = _spec_field(spec, "abilities", what)
    if not isinstance(abilities, dict) \
            or set(abilities) != {"str", "dex", "con",
                                  "int", "wis", "cha"} \
            or any(not _is_int(v) or not 3 <= v <= 18
                   for v in abilities.values()):
        raise ValueError(
            "%s abilities must be the six chargen scores, "
            "ints 3..18" % what)
    return abilities


def _require_relative_path(value, what):
    # Build paths stay inside the checkout (#299): no
    # absolute paths, no traversal, no backslashes.
    if not isinstance(value, str) or not value \
            or value.startswith(("-", "/", "\\")) \
            or "\\" in value or ":" in value.split("/")[0] \
            or ".." in value.split("/"):
        raise ValueError(
            "%s must be a relative path inside the "
            "checkout" % what)
    return value

# --- Trap rig spec (#115) ---------------------------------
# Sibling of fixtures/bic/rgxrogue1.bic (see
# docs/pickpocket-rogue-rig.md): same construction,
# Tumble (21) dropped for Set Trap (15) so one rig
# covers set + disable + pickpocket legs. Do NOT mutate
# rgxrogue1.bic in place; vault copies may exist.
TRAP_RIG = {
    "fixture": "fixtures/bic/rgxtrap1.bic",
    "first_name": "Rig",
    "last_name": "Trapper",
    "tag": "RGX_TRAP1",
    "class_id": 8,  # Rogue
    "level": 1,
    "template": "fixtures/bic/legalplayer1.bic",
    "xp": 0,
    "gold": 0,
    "items": 0,
    "hp": (7, 7),
    "feats": [0, 3],
    "skill_points_left": 0,
    # skill id -> ranks; 8 skills x 4 = 32 points =
    # (8 + INT 0) x 4, the full Rogue-1 allowance.
    "ranks": {
        2: 4,   # Disable Trap
        5: 4,   # Hide
        6: 4,   # Listen
        8: 4,   # Move Silently
        9: 4,   # Open Lock
        13: 4,  # Pick Pocket
        14: 4,  # Search
        15: 4,  # Set Trap
    },
}

# Trap item: stock resref from base script
# x0_inc_skills.nss (sTrapKit). NOT yet verified
# against this module; pin from the module palette
# (e.g. the trap item carried by stock drowbandit)
# or treat the dm_give bridge verdict as the
# module-presence test before quoting it as verified.
TRAP_ITEM = {
    "resref": "nw_it_trap001",
    "label": "minor spike trap kit (stock)",
    # Module presence proven live 2026-12-16: dm_give
    # stack-1 x3 landed, base_item 64 x3 in inventory
    # (#115 comment 7776954639).
    "module_verified": True,
    "provenance": "stock x0_inc_skills.nss sTrapKit; "
                  "dm_give landed 2026-12-16",
}


# Validator defaults read an import-time snapshot, not
# the live module dict (#299): mutating TRAP_RIG after
# import cannot silently re-pin what validate_*()
# accepts; a mutated spec passed explicitly refuses on
# the identity pins below.
_PINNED_TRAP_RIG = copy.deepcopy(TRAP_RIG)
_PINNED_TRAP_ITEM = copy.deepcopy(TRAP_ITEM)


def validate_trap_item(spec=_DEFAULT):
    """Raise ValueError if the trap item spec is not
    the pinned module-verified kit (#299)."""
    if spec is _DEFAULT:
        spec = copy.deepcopy(_PINNED_TRAP_ITEM)
    _check_keys(spec, _PINNED_TRAP_ITEM, "trap item")
    _pin_fields(spec, _PINNED_TRAP_ITEM, ("resref",),
                "trap item")
    for key in ("label", "provenance"):
        value = _spec_field(spec, key, "trap item")
        if not isinstance(value, str) or not value:
            raise ValueError(
                "trap item %s must be a non-empty string"
                % key)
    if _spec_field(spec, "module_verified",
                   "trap item") is not True:
        raise ValueError(
            "trap item module_verified must be True")
    return True


def validate_trap_rig(spec=_DEFAULT):
    """Raise ValueError if the rig spec is not the
    pinned Rogue-1 trap rig sheet (#299)."""
    if spec is _DEFAULT:
        spec = copy.deepcopy(_PINNED_TRAP_RIG)
    _check_keys(spec, _PINNED_TRAP_RIG, "trap rig")
    _pin_fields(
        spec, _PINNED_TRAP_RIG,
        ("fixture", "first_name", "last_name", "tag",
         "class_id", "level", "template", "feats"),
        "trap rig")
    # Rogue fixture SkillList carries 28 skills (0..27).
    ranks = _validate_ranks(spec, "trap rig", 27)
    if ranks != _PINNED_TRAP_RIG["ranks"]:
        raise ValueError(
            "trap rig ranks must be the pinned skill set "
            "%r" % (_PINNED_TRAP_RIG["ranks"],))
    if ranks.get(SKILL_SET_TRAP, 0) < 1:
        raise ValueError("trap rig needs Set Trap ranks")
    if ranks.get(SKILL_DISABLE_TRAP, 0) < 1:
        raise ValueError("trap rig needs Disable Trap ranks")
    total = sum(ranks.values())
    if total != 32:
        raise ValueError(
            "ranks total %d, Rogue-1 allowance is 32" % total)
    _validate_fresh(spec, "trap rig")
    _validate_id_list(spec, "feats", "trap rig")
    # Rogue d6 + CON 1 = 7 max at level 1.
    _validate_hp(spec, "trap rig", 7)
    _pin_fields(spec, _PINNED_TRAP_RIG, ("hp",),
                "trap rig")
    _validate_points_left(spec, "trap rig", total, 32)
    return True


def trap_rig_build_commands(spec=_DEFAULT):
    """PARTIAL desk build sequence for the rig (#299):
    returns only the bic_builder argv, mirroring the
    rgxrogue1 construction. Executing the returned
    commands alone builds an UNVERIFIED half-rig: the
    caller must still run the gff_edit skill/HP/feat
    rebuild and the re-parse verify noted below before
    the fixture is usable. Running anything is a desk
    lane step, not done by importing this module."""
    if spec is _DEFAULT:
        spec = copy.deepcopy(_PINNED_TRAP_RIG)
    if isinstance(spec, dict):
        # Path safety first, so a clobber/traversal
        # attempt names itself instead of failing an
        # identity pin downstream.
        template = _require_relative_path(
            _spec_field(spec, "template", "trap rig"),
            "trap rig template")
        fixture = _require_relative_path(
            _spec_field(spec, "fixture", "trap rig"),
            "trap rig fixture")
        if template == fixture:
            raise ValueError(
                "trap rig fixture must not overwrite the "
                "template in place")
    validate_trap_rig(spec)
    # Every argv entry must be a plain string; a
    # dash-leading name/tag would be parsed as an
    # option by bic_builder, not as the value.
    for key in ("template", "fixture", "first_name",
                "last_name", "tag"):
        value = _spec_field(spec, key, "trap rig")
        if not isinstance(value, str) or not value \
                or value.startswith("-"):
            raise ValueError(
                "trap rig %s must be a non-empty string "
                "not starting with '-'" % key)
    return [
        ["python3", "tools/bic_builder.py",
         spec["template"], spec["fixture"],
         "--first", spec["first_name"],
         "--last", spec["last_name"],
         "--class", str(spec["class_id"]),
         "--tag", spec["tag"]],
        # Then tools/gff_edit.py skill rebuild on root
        # SkillList AND LvlStatList[0].SkillList alike:
        # clear template ranks, write spec["ranks"],
        # LvlStatHitDie 6, HP 7/7, prune template feats
        # to spec["feats"]. Verify by re-parse before
        # merge: class, ranks, feats, XP/gold/items, HP.
    ]


def set_trap_call(kit_oid, x, y, z, property_index=0):
    """player_inventory use_item args for the set leg:
    use the trap kit itself at an explicit ground
    point. This is the pinned kit route -- UseItem
    (6, 9) dispatches property type 0x46 to
    AddTrapActions (protocol.py) -- and it names the
    kit, which the UseSkill form cannot (its handler
    passes item=OBJECT_INVALID; that form failed live
    2026-12-16, #115 comment 7776954639).

    kit_oid is the kit item oid from the inventory
    read after dm_give (caller duty: it must name the
    kit, not the seat or a placed trap -- oid shape
    alone cannot tell). property_index is the index
    of the type-0x46 property in the kit property
    list -- verify it against the saved .bic
    PropertiesList before firing; 0 is only the
    default when the kit carries that property first.
    position must be the explicit ground point
    (about 1-2 m from the seat), never omitted: the
    tool default is own feet, and the filed use_item
    attempt does not record which position it sent,
    so own-feet remains an untested variable, not a
    proven refusal. No target_id: the ground point
    is the target. Witness = feedback (18,x) + kit
    consumed (inventory read) + placed trap
    perceivable at the point (oid-set diff)."""
    # property_index rides a BYTE on the wire
    # (build_input_use_item _byte_field), so >255
    # refuses here, pre-send, instead of passing this
    # builder and the server tool (lo=0 only, before
    # 2026-12-16) to die in the protocol builder.
    # The tighter bound is the kit PropertiesList
    # length, unknown here -- verify before firing.
    _require_oid(kit_oid, "set leg needs a real kit oid")
    _require_index(
        property_index,
        "set leg needs a property_index 0..255",
        hi=255)
    _require_position(
        x, y, z,
        "set leg position must be finite numbers")
    return {"action": "use_item",
            "item_id": kit_oid,
            "property_index": property_index,
            "position": [x, y, z]}


def set_trap_skill_call(x, y, z, subskill=0):
    """The FAILED set-leg form, kept only as a named
    falsification arm: player_use_skill set_trap with
    OBJECT_INVALID + ground point. Live 2026-12-16
    (#115 comment 7776954639): silent at the ground
    point, at feet, and with subskill 1, in two
    areas, kit never consumed. Do not fire this as
    the set leg again without changing a variable
    the filed attempt did not cover (e.g. object_id
    naming the kit oid) and recording that change."""
    _require_position(
        x, y, z,
        "set skill arm position must be finite numbers")
    # Only subskills 0/1 are pinned arms (#299); other
    # BYTE values are untested recipe drift.
    _require_index(
        subskill, "set skill arm needs a subskill 0 or 1",
        hi=1)
    return {"skill": "set_trap",
            "object_id": OBJECT_INVALID,
            "subskill": subskill,
            "x": x, "y": y, "z": z}


def disable_trap_call(trap_oid, x, y, z):
    """player_use_skill args for the disable leg.
    trap_oid comes from perception/inspect of the
    placed trap (caller duty: not the kit oid or the
    seat itself). Subskill 0 (plain form); recover
    semantics are unpinned until a state witness
    (kit returned to inventory or not) pins them."""
    _require_oid(trap_oid, "disable leg needs a real trap oid")
    _require_position(
        x, y, z,
        "disable leg position must be finite numbers")
    return {"skill": "disable_trap",
            "object_id": trap_oid,
            "x": x, "y": y, "z": z}


# --- Counterspell staging (#114) --------------------------

def counterspell_toggle(caster_oid):
    """player_toggle_mode args to toggle counterspell
    ON or OFF: both directions send this exact full
    form. Caller duty: caster_oid is the OTHER seat,
    never the counter seat itself. A bare counterspell
    toggle (no oid) is
    refused client-side; there is no clear-target
    verb. NO queue witness exists for ToggleMode;
    a silent toggle window proves nothing."""
    _require_oid(caster_oid, "counterspell needs a caster oid")
    return {"mode": "counterspell", "object_id": caster_oid}


# Option 1 (zero pack): second driven caster seat.
# Counter seat is a Wizard-2-class sheet (Lueur
# family): Dispel Magic is 3rd level, so at this
# level the counter must be the SAME spell the
# caster casts (Magic Missile memorized on both).
COUNTERSPELL_OPTION1 = (
    "counter seat: rest, player_memorize Magic Missile; "
    "baseline memorized slots from saved .bic readback",
    "caster seat: second wizard rig, Magic Missile "
    "memorized + rested, in range; record faction/"
    "reaction (non-hostile cast may not trigger; a "
    "no-trigger is a pinned negative, then re-fire "
    "with the caster hostile)",
    "counter seat: player_toggle_mode counterspell "
    "+ caster oid (counterspell_toggle above)",
    "cue: caster seat player_cast Magic Missile; "
    "record target choice",
    "witness (effect only): feedback/combat chat "
    "(18,x) naming the counter attempt, caster spell "
    "interrupted/consumed, counter seat slot spent "
    "(logout + .bic readback), damage taken or not",
    "toggle off: resend counterspell_toggle(caster_oid)",
    "failure legs: caster out of range; caster casts "
    "a spell not memorized on the counter seat "
    "(expect no counter); toggle on a non-caster oid",
)

# Option 2 (repeatable): module-scripts/rgx_cs_cue.nss
# on a spawned caster, fired via dm_runscript after
# dm_setvar RGX_CS_SPELL + RGX_CS_TARGET on its oid.
# bCheat cast needs no memorization, so any spawned
# creature resref works. Spell id comes from the
# module spells.2da at pack time, never hardcoded
# from memory; the counter seat must have that exact
# spell memorized.
COUNTERSPELL_CUE_SCRIPT = "module-scripts/rgx_cs_cue.nss"


# --- Second-wizard rig (#114 Option 1) -------------------
# BUILT 2026-12-16 (Lane C, deploy window): the builder
# extension landed instead of GUI chargen. The Druid
# template family (legalplayer1, Int 10) still cannot be
# class-patched into this rig (Int 10 cannot cast
# 1st-level spells; no School/KnownList/MemorizedList
# fields to patch, and gff_edit cannot add fields), so
# tools/bic_builder.py --wizard-rig downgrades the
# genuine Wizard-2 sheet (glimmer-20261207-0011.bic,
# Int 16, KnownList1 [102, 24, 107, 86, 165, 16, 66,
# 417]) to Wizard 1: ClassLevel 1, LvlStatList truncated
# to its level-1 record, root SkillList/SkillPoints
# rewound to that record, KnownList1 truncated to the
# six level-1 spells, memorized lists emptied, HP 5/5
# (d4 + CON 1), BAB 0, Will rewound, FactionID 9,
# XP/gold/items 0. ELC at upload is still the judge; a
# CharacterFail falls back to GUI chargen to this spec.
#
# Spec correction vs the 2026-12-15 draft: that draft
# omitted race and assumed a 20-point skill allowance
# spent 12 / banked 8. The template is human (Race 6)
# and its genuine level-1 record carries ranks
# {1:4, 7:4, 12:2, 14:2, 16:4} with SkillPoints 0, so
# the built fixture keeps the chargen-written allocation
# verbatim rather than re-deriving one. Wizard 1
# suffices for BOTH legs: Magic Missile is 1st level,
# and the counter at this level is the same spell
# (Dispel Magic is 3rd). L1 slots/day: base 1 + Int-16
# bonus 1 = 2. Known L1: 3 + Int mod 3 = 6.
WIZARD_RIG = {
    "fixture": "fixtures/bic/rgxwiz1.bic",
    "first_name": "Rig",
    "last_name": "Wizard",
    "tag": "RGX_WIZ1",
    "class_id": 10,  # Wizard
    "level": 1,
    "school": 0,  # generalist, as Lueur
    "xp": 0,
    "gold": 0,
    "items": 0,
    "hp": (5, 5),  # d4 + CON 1
    "abilities": {"str": 10, "dex": 13, "con": 12,
                  "int": 16, "wis": 11, "cha": 14},
    "template": "fixtures/bic/glimmer-20261207-0011.bic",
    "race": 6,  # human, as the template
    "feats": [51, 170, 180, 303, 945],
    # Genuine level-1 allocation from the template
    # LvlStatList[0] record, kept verbatim (see above).
    "ranks": {
        1: 4,   # Concentration
        7: 4,   # Lore
        12: 2,  # Persuade (cross-class)
        14: 2,  # Search (cross-class)
        16: 4,  # Spellcraft
    },
    "skill_points_left": 0,
    "known_l0": [424, 37, 439, 416, 100, 144, 151],
    "known_l1": [102, 24, SPELL_MAGIC_MISSILE,
                 86, 165, 16],
    "l1_slots_per_day": 2,
    # Built fixture memorizes nothing: both memorized
    # lists are empty, so L1 slot 0 is the recorded
    # empty slot. Target state before the toggle: 107
    # memorized Ready=1 there; the fire order memorizes
    # + rests + verifies Ready rather than assuming it.
    "memorized_l1": [],
    "memorized_l1_target": SPELL_MAGIC_MISSILE,
}


_PINNED_WIZARD_RIG = copy.deepcopy(WIZARD_RIG)


def validate_wizard_rig(spec=_DEFAULT):
    """Raise ValueError if the spec is not the pinned
    Wizard-1 rig sheet that memorizes/casts 107 (#299)."""
    if spec is _DEFAULT:
        spec = copy.deepcopy(_PINNED_WIZARD_RIG)
    _check_keys(spec, _PINNED_WIZARD_RIG, "wizard rig")
    _pin_fields(
        spec, _PINNED_WIZARD_RIG,
        ("fixture", "first_name", "last_name", "tag",
         "class_id", "level", "school", "template",
         "race", "feats", "known_l0", "known_l1",
         "memorized_l1", "memorized_l1_target"),
        "wizard rig")
    abilities = _validate_abilities(spec, "wizard rig")
    if abilities != _PINNED_WIZARD_RIG["abilities"]:
        raise ValueError(
            "wizard rig abilities must be the pinned "
            "scores %r" % (_PINNED_WIZARD_RIG["abilities"],))
    intel = abilities["int"]
    if intel < 11:
        raise ValueError(
            "Int %d cannot cast 1st-level spells" % intel)
    known_l1 = _validate_id_list(spec, "known_l1",
                                 "wizard rig")
    if SPELL_MAGIC_MISSILE not in known_l1:
        raise ValueError("107 must be in KnownList1")
    if len(known_l1) != 3 + (intel - 10) // 2:
        raise ValueError(
            "known L1 count must be 3 + Int mod")
    _validate_id_list(spec, "known_l0", "wizard rig")
    # L1 slots derive from Int (#299): base 1 plus the
    # bonus-spell table (Int mod 1..4 -> +1, 5..8 -> +2).
    int_mod = (intel - 10) // 2
    bonus = 0 if int_mod < 1 else 1 + (int_mod - 1) // 4
    slots = _spec_field(spec, "l1_slots_per_day",
                        "wizard rig")
    if not _is_int(slots) or slots != 1 + bonus:
        raise ValueError(
            "l1_slots_per_day must be %d for Int %d"
            % (1 + bonus, intel))
    # Wizard fixture SkillList carries 39 skills (0..38).
    ranks = _validate_ranks(spec, "wizard rig", 38)
    if ranks != _PINNED_WIZARD_RIG["ranks"]:
        raise ValueError(
            "wizard rig ranks must be the pinned "
            "allocation %r" % (_PINNED_WIZARD_RIG["ranks"],))
    # Cross-class ranks cap at 2 at level 1; wizard
    # class skills are Concentration/Lore/Spellcraft
    # plus Craft Armor/Weapon (25/26).
    for skill, rank in ranks.items():
        if skill not in (1, 7, 16, 25, 26) and rank > 2:
            raise ValueError(
                "cross-class skill %d over level-1 cap"
                % skill)
    for needed in (1, 7, 16):
        if ranks.get(needed, 0) < 1:
            raise ValueError(
                "wizard class skill %d unranked" % needed)
    _validate_fresh(spec, "wizard rig")
    _validate_id_list(spec, "feats", "wizard rig")
    # Wizard d4 + CON mod (12 -> +1) = 5 max at level 1.
    _validate_hp(spec, "wizard rig",
                 4 + (abilities["con"] - 10) // 2)
    _pin_fields(spec, _PINNED_WIZARD_RIG, ("hp",),
                "wizard rig")
    # Template level-1 record spent its allowance
    # (SkillPoints 0); banked points contradict it.
    _validate_points_left(
        spec, "wizard rig", sum(ranks.values()),
        sum(ranks.values()))
    return True


def memorize_magic_missile_call(spell_slot,
                               slots_per_day=2):
    """player_memorize args for 107. spell_slot is the
    recorded empty L1 slot index from the saved .bic
    readback (0-based within the level); memorize on
    an occupied slot is a no-op (CAST_REST_RESEARCH).
    slots_per_day is the rig slot count the slot must
    fall inside (#299; wizard rig default 2) -- a slot
    the sheet does not have is a recipe error, not a
    BYTE-range value to fire."""
    if not _is_int(slots_per_day) \
            or not 1 <= slots_per_day <= 16:
        raise ValueError(
            "slots_per_day must be int 1..16")
    _require_index(
        spell_slot,
        "needs a recorded L1 slot index below "
        "slots_per_day",
        hi=slots_per_day - 1)
    return {"spell_id": SPELL_MAGIC_MISSILE,
            "spell_slot": spell_slot, "multi_class": 0}


def cast_magic_missile_call(target_oid):
    """player_cast cue args: flags=1 HAS_TARGET form.
    Default flags 0 is the self-cast form and is NOT
    the recipe cast. Caller duty: target_oid is the
    counter seat, never the caster itself."""
    _require_oid(target_oid, "cue cast needs a target oid")
    return {"spell_id": SPELL_MAGIC_MISSILE, "flags": 1,
            "target": target_oid, "multi_class": 0}


# Exact Option 1 fire order, Glimmer seat (counter) +
# wizard rig seat (caster). Corrected recipe of
# 2026-12-15 (issue #114 comments): memorize BEFORE
# rest, verify Ready=1, cue flags=1 target=counter.
# Glimmer's is a held tester seat: her seat use must
# be agreed for the window; the rig seat is the new
# upload. No DM faction-flip tool exists on main, so
# the hostile leg is player_attack from the caster
# seat BEFORE the toggle, only if the non-hostile
# cast draws no counter (pinned negative first).
COUNTERSPELL_FIRE_ORDER = (
    "0. seats in range, same area; record both oids "
    "from perception/roster and baseline saved-.bic "
    "MemorizedList1 (spell, Ready) on BOTH seats",
    "1. each seat lacking 107 Ready=1: unequip "
    "right-hand weapon (rest refused while armed), "
    "player_memorize {spell_id: 107, spell_slot: "
    "<recorded empty L1 slot>, multi_class: 0}, then "
    "player_rest {}; verify Ready=1 by logout .bic "
    "readback (wire-memorized lands Ready=0, flips on "
    "logout save); skip seats already Ready=1",
    "2. counter seat (Glimmer): player_toggle_mode "
    "{mode: counterspell, object_id: rig_oid} "
    "(counterspell_toggle; NO queue witness, silent "
    "window proves nothing)",
    "3. cue, caster seat (rig): player_cast "
    "{spell_id: 107, flags: 1, target: glimmer_oid, "
    "multi_class: 0} (cast_magic_missile_call)",
    "4. witness raw on counter, caster, and DM "
    "surfaces: (18,x) feedback/combat chat naming "
    "the counter attempt, caster slot consumed, "
    "counter slot spent (logout .bic readback is "
    "the hard witness), damage taken or not",
    "5. if no counter triggered (non-hostile cast): "
    "record pinned negative, toggle off (step 6), "
    "caster player_attack {object_id: glimmer_oid}, "
    "re-toggle (step 2), re-cue (step 3)",
    "6. toggle off: resend player_toggle_mode "
    "{mode: counterspell, object_id: rig_oid} "
    "(full form; bare toggle is refused)",
    "7. failure legs: caster out of range; caster "
    "casts a spell not memorized on counter seat "
    "(expect no counter); toggle on a non-caster oid",
)


# --- Lockflip ranked seat (#108 arm B) --------------------
# Checked 2026-12-15 by parsing the fixture on main:
# rgxrogue1.bic (RGX_ROGUE1, Rogue 1, Dex 13) already
# carries Open Lock (skill 9) 4 ranks, total +5.
# No spec extension or point rebalance is needed; the
# ranked seat exists as a fixture. TRAP_RIG carries
# the same 9:4. What was missing was only this check
# plus the exact arm-B fire shape below. Upload of
# either fixture to a rig account remains gated the
# same way as the wizard rig.
ROGUE_RIG = {
    "fixture": "fixtures/bic/rgxrogue1.bic",
    "first_name": "Rig",
    "last_name": "Rogue",
    "tag": "RGX_ROGUE1",
    "class_id": 8,  # Rogue
    "level": 1,
    "dex": 13,
    # Fresh-upload fields pinned like the sibling rigs
    # (#299); fixture re-parse in test_staging_specs.py
    # carries XP/gold/items 0, feats [0, 3], HP 7/7,
    # SkillPoints 0.
    "xp": 0,
    "gold": 0,
    "items": 0,
    "hp": (7, 7),
    "feats": [0, 3],
    "skill_points_left": 0,
    "ranks": {2: 4, 5: 4, 6: 4, 8: 4, 9: 4,
              13: 4, 14: 4, 21: 4},
}

_PINNED_ROGUE_RIG = copy.deepcopy(ROGUE_RIG)


def validate_rogue_rig(spec=_DEFAULT):
    """Raise ValueError if the spec is not the pinned
    rgxrogue1 sheet (lockflip/pickpocket legs, #299)."""
    if spec is _DEFAULT:
        spec = copy.deepcopy(_PINNED_ROGUE_RIG)
    _check_keys(spec, _PINNED_ROGUE_RIG, "rogue rig")
    _pin_fields(
        spec, _PINNED_ROGUE_RIG,
        ("fixture", "first_name", "last_name", "tag",
         "class_id", "level", "dex", "feats"),
        "rogue rig")
    ranks = _validate_ranks(spec, "rogue rig", 27)
    if ranks != _PINNED_ROGUE_RIG["ranks"]:
        raise ValueError(
            "rogue rig ranks must be the pinned skill "
            "set %r" % (_PINNED_ROGUE_RIG["ranks"],))
    if ranks.get(SKILL_OPEN_LOCK, 0) < 1:
        raise ValueError(
            "lockflip pick leg needs Open Lock ranks "
            "(trained-only; 0 ranks cannot attempt)")
    if sum(ranks.values()) != 32:
        raise ValueError("Rogue-1 allowance is 32")
    _validate_fresh(spec, "rogue rig")
    _validate_id_list(spec, "feats", "rogue rig")
    _validate_hp(spec, "rogue rig", 7)
    _pin_fields(spec, _PINNED_ROGUE_RIG, ("hp",),
                "rogue rig")
    _validate_points_left(spec, "rogue rig",
                          sum(ranks.values()), 32)
    return True


def _dex_total(spec, skill, what):
    # Totals route through rig validation (#299): a
    # bare ranks dict must not read as the pinned +5.
    if spec is _DEFAULT:
        spec = copy.deepcopy(_PINNED_ROGUE_RIG)
    validate_rogue_rig(spec)
    ranks = spec["ranks"]
    dex = spec["dex"]
    if not 3 <= dex <= 18:
        raise ValueError("%s Dex out of chargen range"
                         % what)
    if ranks.get(skill, 0) < 1:
        raise ValueError(
            "%s needs skill %d ranks (trained-only; "
            "0 ranks cannot attempt)" % (what, skill))
    return ranks[skill] + (dex - 10) // 2


def open_lock_total(spec=_DEFAULT):
    """Open Lock check total: ranks + Dex mod. Take-20
    out of combat caps the pickable DC at 20 + total
    (rgxrogue1: +5, DC <= 25)."""
    return _dex_total(spec, SKILL_OPEN_LOCK,
                      "lockflip pick leg")


def open_lock_call(door_oid, x, y, z):
    """player_use_skill args for the pick leg (arm B,
    6/07 skill 9). This is NOT player_unlock (6/0C,
    the key path whose feedback-15 refusal started
    #108); do not substitute one for the other."""
    _require_oid(door_oid, "pick leg needs a real door oid")
    _require_position(
        x, y, z,
        "pick leg position must be finite numbers")
    return {"skill": "open_lock", "object_id": door_oid,
            "x": x, "y": y, "z": z}


LOCKFLIP_FIRE_ORDER = (
    "0. read door lock fields first (bridge inspect / "
    "module extract): Lockable, Locked, KeyRequired, "
    "KeyTag, OpenLockDC, LockDC; confirm rig saved "
    ".bic SkillList[9].Rank = 4 (total +5, take-20 "
    "ceiling DC 25); if KeyRequired=1 or DC > 25, "
    "pick a different door -- arm B cannot flip it",
    "1. arm A control, once: player_unlock door; "
    "expect feedback 15, locked stays 1 (key path, "
    "no key); do not retry, it is deterministic",
    "2. arm B pick: player_use_skill {skill: "
    "open_lock, object_id: door_oid, x/y/z: door "
    "position} (open_lock_call), in range; witness "
    "queue + skill feedback + locked 1->0 by bridge "
    "inspect before/after",
    "3. arm C key path: dm_give key item matching "
    "KeyTag (or staged Lockable=1 KeyRequired=0 "
    "OpenLockDC=5 LockDC=5 fixture), close door, "
    "player_lock, inspect locked 0->1, player_unlock, "
    "inspect 1->0; restore door to found state",
    "4. pass bar: one witnessed locked 1->0 AND "
    "0->1 flip via player verbs (not DM state "
    "change), feedback ids pinned; census flips "
    "only on that evidence",
)


# --- Pickpocket leg 2 + store control (#105) --------------
# Verified 2026-12-15 19:10 CT against main 25e4ec3:
# player_use_skill maps pickpocket -> skill 13 with a
# (5,1) queue witness (use_skill_witnessed);
# player_store action=identify is wire 7/7
# PayToIdentifyItem, fire-and-forget, no witnessed
# twin and no client store-open verb (store must be
# open server-side). Identify lore route already PASS
# live (seat 8800, row 937 Identified=1; census
# identify PARTIAL, 40 works / 11 partial / 2 missing /
# 2 not exercised); what remains on #105
# is pickpocket leg 2 and the store control.
# ROGUE_RIG above is the same rgxrogue1 sheet: Pick
# Pocket (skill 13) 4 ranks, Dex 13, total +5.
# Upload of the .bic stays gated on Tim plain words,
# same class as the lockflip/wizard rigs.

# Predicted (18,0x0B) feedback ids from niv
# FeedbackType enum, to watch for on the first fire.
# 57 and 150 were observed on the wire 2026-12-16
# (#105 comment 7776815837) and are pinned in
# FEEDBACK_NAMES (protocol.py) -- they are NOT
# repeated here: one home per id, or the two tables
# drift (Glimmer wart on #158, 2026-12-16). Only
# 4/5/46/47/48 remain predictions, until observed
# (observed-ids-only rule).
# Frozen (#299): an importer mutating the watch list
# must not re-pin what later readers quote.
PICKPOCKET_PREDICTED_FEEDBACK = MappingProxyType({
    4: "SKILL_PICKPOCKET_STOLE_ITEM",
    5: "SKILL_PICKPOCKET_STOLE_GOLD",
    46: "SKILL_PICKPOCKET_ATTEMPTING_TO_STEAL",
    47: "SKILL_PICKPOCKET_STOLE_ITEM_TARGET",
    48: "SKILL_PICKPOCKET_STOLE_GOLD_TARGET",
})


def pickpocket_total(spec=_DEFAULT):
    """Pick Pocket check total: ranks + Dex mod
    (rgxrogue1: 4 + 1 = +5)."""
    return _dex_total(spec, SKILL_PICKPOCKET,
                      "pickpocket leg")


def pickpocket_call(target_oid, x, y, z):
    """player_use_skill args for leg 2 (6/07 skill
    13). Target is a staged non-hostile creature,
    never a held tester seat or the seat itself
    (caller duty); pass its perceived position
    explicitly, not the (0,0,0) default."""
    _require_oid(
        target_oid, "pickpocket leg needs a real target oid")
    _require_position(
        x, y, z,
        "pickpocket leg position must be the perceived "
        "target position, not (0,0,0)",
        allow_origin=False)
    return {"skill": "pickpocket",
            "object_id": target_oid,
            "x": x, "y": y, "z": z}


PICKPOCKET_FIRE_ORDER = (
    "0. upload rgxrogue1.bic on a rig account (Tim "
    "plain-words gate; never a held tester seat); "
    "confirm saved .bic SkillList[13].Rank = 4 "
    "(total +5) and baseline own items/gold -- "
    "module starting gear lands on entry, so the "
    "baseline is post-entry, not the itemless file",
    "1. stage non-hostile target in melee range "
    "carrying a known Pickpocketable=1 Plot=0 item "
    "plus gold; record target oid/position from "
    "perception and target inventory/gold baseline",
    "2. baseline own inventory in-session: "
    "player_inventory {action: read, refresh: true} "
    "(full R/I re-send; cached listing is not a "
    "baseline)",
    "3. fire player_use_skill {skill: pickpocket, "
    "object_id: target_oid, x/y/z: target position} "
    "(pickpocket_call); capture (5,1) queue witness "
    "plus raw (18,0x0B) feedback ids/payloads -- "
    "predicted ids 4/5/46/47/48 "
    "(PICKPOCKET_PREDICTED_FEEDBACK; 57/150 already "
    "observed and pinned in FEEDBACK_NAMES), pin "
    "observed "
    "ones into FEEDBACK_NAMES even on failure",
    "4. post read player_inventory {action: read, "
    "refresh: true}; pass = stolen item/gold in own "
    "inventory and gone from target, hard-confirmed "
    "in the saved .bic after logout; caught/failed "
    "with feedback proves the send only (partial), "
    "census works needs one successful transfer -- "
    "at +5 plan repeat attempts, fresh target items",
    "5. abort legs: target turns hostile (extract "
    "inventory before any respawn noise); no queue "
    "witness at all (untrained/range gate -- back "
    "to staging, do not retry blind)",
)

STORE_IDENTIFY_FIRE_ORDER = (
    "0. fresh unidentified item on the seat (do not "
    "reuse the lore-leg item; spares from that leg "
    "stay Identified=0), record item oid and gold "
    "baseline from the saved .bic -- no tool reads "
    "own gold or the Identified flag",
    "1. store open server-side (script/dialog; no "
    "client open verb), seat gold above the fee; "
    "baseline player_inventory {action: read, "
    "refresh: true}",
    "2. fire player_store {action: identify, "
    "item_id: item_oid} once (wire 7/7, "
    "fire-and-forget, no pinned reply); capture any "
    "(5,1)/(18,x) traffic raw for a future "
    "store_identify_witnessed",
    "3. post inventory read (name flip is a hint, "
    "not the witness); pass = Identified 0->1 and "
    "gold down by the fee in the saved .bic after "
    "logout; silent no-flip legs: store not open, "
    "insufficient gold, already identified, "
    "wrong oid -- change one variable per retry",
)


def _main(argv):
    if argv in (["-h"], ["--help"]):
        print("usage: staging_specs.py [--help]\n"
              "Validate the pinned rig specs and print "
              "the set-leg / counterspell call shapes. "
              "No other arguments.")
        return 0
    if argv:
        print("usage: staging_specs.py [--help]")
        return 2
    try:
        validate_trap_rig()
        validate_trap_item()
        validate_wizard_rig()
        validate_rogue_rig()
    except ValueError as exc:
        # Clean refusal, not a traceback (#299).
        import sys
        print("staging_specs: %s" % exc, file=sys.stderr)
        return 2
    print("trap rig spec ok:", TRAP_RIG["fixture"],
          "ranks", TRAP_RIG["ranks"])
    print("wizard rig spec ok:", WIZARD_RIG["fixture"],
          "known L1", WIZARD_RIG["known_l1"])
    print("rogue rig spec ok:", ROGUE_RIG["fixture"],
          "open lock total", open_lock_total(),
          "pickpocket total", pickpocket_total())
    print("set leg:", set_trap_call(424243, 10.0, 20.0, 0.0))
    print("counterspell:", counterspell_toggle(12345))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))
