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
- player_use_skill requires object_id; the set-trap
  leg sends OBJECT_INVALID with a ground position.
- The pickpocket rogue rig (rgxrogue1) has Disable
  Trap 4 but Set Trap 0; the trap rig spec below is
  its sibling with Set Trap 4.

Census note: nothing here flips docs/census.md. Both
rows stay MISSING (34/14/5/2) until live evidence.
"""

OBJECT_INVALID = 2130706432

SKILL_DISABLE_TRAP = 2
SKILL_SET_TRAP = 15
SKILL_PICKPOCKET = 13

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
    "module_verified": False,
    "provenance": "stock x0_inc_skills.nss sTrapKit",
}


def validate_trap_rig(spec=TRAP_RIG):
    """Raise ValueError if the rig spec is not a legal
    Rogue-1 sheet shape for the traps legs."""
    ranks = spec["ranks"]
    if ranks.get(SKILL_SET_TRAP, 0) < 1:
        raise ValueError("trap rig needs Set Trap ranks")
    if ranks.get(SKILL_DISABLE_TRAP, 0) < 1:
        raise ValueError("trap rig needs Disable Trap ranks")
    if any(r > 4 for r in ranks.values()):
        raise ValueError("level-1 max rank is 4")
    total = sum(ranks.values())
    if total != 32:
        raise ValueError(
            "ranks total %d, Rogue-1 allowance is 32" % total)
    if spec["xp"] != 0 or spec["gold"] != 0 or spec["items"] != 0:
        raise ValueError("fresh-upload rules: XP/gold/items 0")
    return True


def trap_rig_build_commands(spec=TRAP_RIG):
    """Exact desk commands to build + verify the rig,
    mirroring the rgxrogue1 construction. Returns a
    list of argv lists; running them is a desk lane
    step, not done by importing this module."""
    validate_trap_rig(spec)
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


def set_trap_call(x, y, z):
    """player_use_skill args for the set leg. The
    OBJECT_INVALID oid is REQUIRED by the tool schema;
    omitting it errors client-side. Expect NO (5,1)
    queue witness (target is OBJECT_INVALID): witness
    is feedback (18,x) + kit consumed + placed trap
    perceivable at the point."""
    return {"skill": "set_trap",
            "object_id": OBJECT_INVALID,
            "x": x, "y": y, "z": z}


def disable_trap_call(trap_oid, x, y, z):
    """player_use_skill args for the disable leg.
    trap_oid comes from perception/inspect of the
    placed trap. Subskill 0 (plain form); recover
    semantics are unpinned until a state witness
    (kit returned to inventory or not) pins them."""
    if not isinstance(trap_oid, int) or trap_oid == OBJECT_INVALID:
        raise ValueError("disable leg needs a real trap oid")
    return {"skill": "disable_trap",
            "object_id": trap_oid,
            "x": x, "y": y, "z": z}


# --- Counterspell staging (#114) --------------------------

def counterspell_toggle(caster_oid):
    """player_toggle_mode args to toggle counterspell
    ON or OFF: both directions send this exact full
    form. A bare counterspell toggle (no oid) is
    refused client-side; there is no clear-target
    verb. NO queue witness exists for ToggleMode;
    a silent toggle window proves nothing."""
    if not isinstance(caster_oid, int) or caster_oid == OBJECT_INVALID:
        raise ValueError("counterspell needs a caster oid")
    return {"mode": "counterspell", "object_id": caster_oid}


# Option 1 (zero pack): second driven caster seat.
# Counter seat is a Wizard-2-class sheet (Lueur
# family): Dispel Magic is 3rd level, so at this
# level the counter must be the SAME spell the
# caster casts (Magic Missile memorized on both).
COUNTERSPELL_OPTION1 = [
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
]

# Option 2 (repeatable): module-scripts/rgx_cs_cue.nss
# on a spawned caster, fired via dm_runscript after
# dm_setvar RGX_CS_SPELL + RGX_CS_TARGET on its oid.
# bCheat cast needs no memorization, so any spawned
# creature resref works. Spell id comes from the
# module spells.2da at pack time, never hardcoded
# from memory; the counter seat must have that exact
# spell memorized.
COUNTERSPELL_CUE_SCRIPT = "module-scripts/rgx_cs_cue.nss"


if __name__ == "__main__":
    validate_trap_rig()
    print("trap rig spec ok:", TRAP_RIG["fixture"],
          "ranks", TRAP_RIG["ranks"])
    print("set leg:", set_trap_call(0.0, 0.0, 0.0))
    print("counterspell:", counterspell_toggle(12345))
