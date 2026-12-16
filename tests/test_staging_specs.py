#!/usr/bin/env python3
"""Staging-spec tests for #114 counterspell and
#115 traps desk prep (tools/staging_specs.py).

Run: python3 tests/test_staging_specs.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

from gff_edit import Editor, parse_path  # noqa: E402
from staging_specs import (  # noqa: E402
    OBJECT_INVALID, TRAP_RIG, TRAP_ITEM,
    COUNTERSPELL_CUE_SCRIPT, COUNTERSPELL_FIRE_ORDER,
    WIZARD_RIG, ROGUE_RIG, LOCKFLIP_FIRE_ORDER,
    PICKPOCKET_FIRE_ORDER, STORE_IDENTIFY_FIRE_ORDER,
    PICKPOCKET_PREDICTED_FEEDBACK,
    SPELL_MAGIC_MISSILE, SKILL_OPEN_LOCK,
    SKILL_PICKPOCKET,
    validate_trap_rig, trap_rig_build_commands,
    set_trap_call, set_trap_skill_call,
    disable_trap_call,
    counterspell_toggle, validate_wizard_rig,
    memorize_magic_missile_call, cast_magic_missile_call,
    validate_rogue_rig, open_lock_total, open_lock_call,
    pickpocket_total, pickpocket_call,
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

    # Trap item resref module-verified live
    # 2026-12-16 (dm_give landed, base_item 64 x3,
    # #115 comment 7776954639).
    assert TRAP_ITEM["resref"] == "nw_it_trap001"
    assert TRAP_ITEM["module_verified"] is True

    # Set leg: use the kit item at an explicit ground
    # point (UseItem 0x46 -> AddTrapActions). The
    # UseSkill OBJECT_INVALID form failed live
    # 2026-12-16 (#115 comment 7776954639) and survives
    # only as the named falsification arm.
    call = set_trap_call(424243, 10.0, 20.0, 0.0)
    assert call == {"action": "use_item",
                    "item_id": 424243,
                    "property_index": 0,
                    "position": [10.0, 20.0, 0.0]}
    assert set_trap_call(424243, 1.0, 2.0, 0.0,
                         property_index=2)[
        "property_index"] == 2
    expect_value_error(
        lambda: set_trap_call(OBJECT_INVALID, 0, 0, 0),
        "set leg on OBJECT_INVALID kit")
    expect_value_error(
        lambda: set_trap_call(None, 0, 0, 0),
        "set leg without kit oid")
    # Glimmer wart on #157 (2026-12-16): bool is an
    # int subclass, so True passed as kit oid 1;
    # position and property_index were unvalidated.
    expect_value_error(
        lambda: set_trap_call(True, 0, 0, 0),
        "set leg bool kit oid")
    expect_value_error(
        lambda: set_trap_call(0, 0, 0, 0),
        "set leg zero kit oid")
    expect_value_error(
        lambda: set_trap_call(-1, 0, 0, 0),
        "set leg negative kit oid")
    for bad_pos in [(None, 0, 0), ("1", 0, 0),
                    (True, 0, 0), (float("nan"), 0, 0),
                    (0, float("inf"), 0),
                    (0, 0, float("-inf"))]:
        expect_value_error(
            lambda p=bad_pos: set_trap_call(
                424243, *p),
            "set leg bad position %r" % (bad_pos,))
    for bad_idx in (-1, True, 1.5, "0", None, 256):
        expect_value_error(
            lambda i=bad_idx: set_trap_call(
                424243, 0, 0, 0, property_index=i),
            "set leg bad property_index %r" % (bad_idx,))
    # BYTE bound: 255 is the last legal index, 0 the
    # common one; 256 refused above pre-send instead
    # of in the protocol builder (2026-12-16 wart).
    assert set_trap_call(424243, 0, 0, 0,
                         property_index=255)[
        "property_index"] == 255
    arm = set_trap_skill_call(10.0, 20.0, 0.0)
    assert arm == {"skill": "set_trap",
                   "object_id": OBJECT_INVALID,
                   "subskill": 0,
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

    # Second-wizard rig (#114): legal Wizard-1 shape
    # that can memorize/cast Magic Missile 107.
    assert validate_wizard_rig() is True
    assert WIZARD_RIG["class_id"] == 10
    assert WIZARD_RIG["abilities"]["int"] == 16
    assert SPELL_MAGIC_MISSILE == 107
    assert 107 in WIZARD_RIG["known_l1"]
    assert len(WIZARD_RIG["known_l1"]) == 6  # 3 + Int mod
    assert WIZARD_RIG["l1_slots_per_day"] == 2
    assert WIZARD_RIG["tag"] == "RGX_WIZ1"
    # The Druid-template shape (Int 10) must fail: it
    # cannot cast 1st-level spells at all.
    druidish = dict(WIZARD_RIG)
    druidish["abilities"] = dict(WIZARD_RIG["abilities"],
                                 int=10)
    expect_value_error(lambda: validate_wizard_rig(druidish),
                       "Int 10 wizard rig")
    noknown = dict(WIZARD_RIG)
    noknown["known_l1"] = [102, 24, 86, 165, 16, 66]
    expect_value_error(lambda: validate_wizard_rig(noknown),
                       "107 not known")

    # Exact memorize/cast call shapes (corrected recipe:
    # spell_id + recorded slot; cue flags=1 + target).
    m = memorize_magic_missile_call(1)
    assert m == {"spell_id": 107, "spell_slot": 1,
                 "multi_class": 0}
    expect_value_error(lambda: memorize_magic_missile_call(None),
                       "memorize without slot")
    c = cast_magic_missile_call(888)
    assert c == {"spell_id": 107, "flags": 1,
                 "target": 888, "multi_class": 0}
    expect_value_error(
        lambda: cast_magic_missile_call(OBJECT_INVALID),
        "cue cast on OBJECT_INVALID")
    fire = "\n".join(COUNTERSPELL_FIRE_ORDER)
    assert "player_memorize" in fire and "107" in fire
    assert "flags: 1" in fire and "Ready=1" in fire
    # Memorize precedes rest in the fire order.
    assert fire.index("player_memorize") < \
        fire.index("player_rest")

    # Lockflip ranked seat (#108): rgxrogue1 already
    # carries Open Lock 4 ranks; total +5 with Dex 13.
    assert validate_rogue_rig() is True
    assert ROGUE_RIG["ranks"][SKILL_OPEN_LOCK] == 4
    assert open_lock_total() == 5
    assert TRAP_RIG["ranks"][SKILL_OPEN_LOCK] == 4
    unranked = dict(ROGUE_RIG)
    unranked["ranks"] = {2: 4, 5: 4, 6: 4, 8: 4,
                         13: 4, 14: 4, 21: 4, 0: 4}
    expect_value_error(lambda: validate_rogue_rig(unranked),
                       "no Open Lock ranks")
    pick = open_lock_call(21740, 1.0, 2.0, 0.0)
    assert pick == {"skill": "open_lock",
                    "object_id": 21740,
                    "x": 1.0, "y": 2.0, "z": 0.0}
    expect_value_error(
        lambda: open_lock_call(OBJECT_INVALID, 0, 0, 0),
        "pick on OBJECT_INVALID")
    lock = "\n".join(LOCKFLIP_FIRE_ORDER)
    assert "open_lock" in lock and "feedback 15" in lock

    # Pickpocket leg 2 (#105): same rgxrogue1 sheet,
    # Pick Pocket 4 ranks, total +5 with Dex 13.
    assert ROGUE_RIG["ranks"][SKILL_PICKPOCKET] == 4
    assert pickpocket_total() == 5
    no_pp = dict(ROGUE_RIG)
    no_pp["ranks"] = {2: 4, 5: 4, 6: 4, 8: 4,
                      9: 4, 14: 4, 21: 4, 0: 4}
    expect_value_error(lambda: pickpocket_total(no_pp),
                       "no Pick Pocket ranks")
    steal = pickpocket_call(31337, 1.0, 2.0, 0.0)
    assert steal == {"skill": "pickpocket",
                     "object_id": 31337,
                     "x": 1.0, "y": 2.0, "z": 0.0}
    expect_value_error(
        lambda: pickpocket_call(OBJECT_INVALID, 0, 0, 0),
        "pickpocket on OBJECT_INVALID")

    # Sibling bool validators (carried from the 12:05
    # CT wart pass; PR #159 guarded set_trap_call
    # alone). On main d657ea2 every builder below
    # accepted True as oid 1 / slot 1, zero/negative
    # oids, and nan/inf/str/None positions.
    oid_builders = [
        ("disable", lambda oid: disable_trap_call(
            oid, 0, 0, 0)),
        ("counterspell", counterspell_toggle),
        ("cue cast", cast_magic_missile_call),
        ("open_lock", lambda oid: open_lock_call(
            oid, 0, 0, 0)),
        ("pickpocket", lambda oid: pickpocket_call(
            oid, 0, 0, 0)),
    ]
    for name, build in oid_builders:
        for bad_oid in (True, False, 0, -1, None,
                        "777", 1.5, OBJECT_INVALID):
            expect_value_error(
                lambda b=build, o=bad_oid: b(o),
                "%s bad oid %r" % (name, bad_oid))
    pos_builders = [
        ("disable", lambda p: disable_trap_call(
            424242, *p)),
        ("set skill arm", lambda p: set_trap_skill_call(
            *p)),
        ("open_lock", lambda p: open_lock_call(
            21740, *p)),
        ("pickpocket", lambda p: pickpocket_call(
            31337, *p)),
    ]
    for name, build in pos_builders:
        for bad_pos in [(None, 0, 0), ("1", 0, 0),
                        (True, 0, 0),
                        (float("nan"), 0, 0),
                        (0, float("inf"), 0),
                        (0, 0, float("-inf"))]:
            expect_value_error(
                lambda b=build, p=bad_pos: b(p),
                "%s bad position %r" % (name, bad_pos))
    for bad_slot in (True, -1, 1.5, "0", None):
        expect_value_error(
            lambda s=bad_slot:
                memorize_magic_missile_call(s),
            "memorize bad slot %r" % (bad_slot,))
    for bad_sub in (True, -1, 1.5, "1", None):
        expect_value_error(
            lambda s=bad_sub: set_trap_skill_call(
                0, 0, 0, subskill=s),
            "set skill arm bad subskill %r" % (bad_sub,))
    # Valid forms still build (subskill 1 was the
    # filed falsification variant).
    assert set_trap_skill_call(
        1.0, 2.0, 0.0, subskill=1)["subskill"] == 1
    assert memorize_magic_missile_call(0)[
        "spell_slot"] == 0
    # Predicted feedback ids are a watch list only;
    # success ids 4/5 named, nothing tabled as seen.
    # 57/150 were observed 2026-12-16 and live in
    # FEEDBACK_NAMES (protocol.py, pinned by
    # test_rest_feedback.py); they must not be
    # duplicated here (Glimmer wart on #158).
    assert PICKPOCKET_PREDICTED_FEEDBACK[4] == \
        "SKILL_PICKPOCKET_STOLE_ITEM"
    assert set(PICKPOCKET_PREDICTED_FEEDBACK) == \
        {4, 5, 46, 47, 48}
    pp = "\n".join(PICKPOCKET_FIRE_ORDER)
    assert "pickpocket" in pp and "refresh" in pp
    assert "held tester seat" in pp
    # Inventory baseline precedes the fire.
    assert pp.index("action: read") < \
        pp.index("player_use_skill")

    # Store-identify control (#105): fire-and-forget
    # 7/7, saved-.bic hard witness, store-open gate.
    store = "\n".join(STORE_IDENTIFY_FIRE_ORDER)
    assert "action: identify" in store
    assert "no client open verb" in store
    assert "Identified 0->1" in store


    # Built rig fixtures re-parse to their specs
    # (2026-12-16 Lane C): rgxrogue1, rgxtrap1, rgxwiz1
    # all exist on disk and carry the pinned fields.
    def fixture(spec):
        path = os.path.join(HERE, "..", spec["fixture"])
        assert os.path.isfile(path), path
        with open(path, "rb") as fh:
            return Editor(fh.read())

    def scalar(ed, path):
        _fi, ft, doo = ed.resolve(parse_path(path))
        return ed.gff.scalar_value(ft, doo)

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

    def feats(ed):
        _fi, _ft, doo = ed.resolve(parse_path("FeatList"))
        return [ed.gff.scalar_value(
                    *ed._fields(si)["Feat"][1:])
                for si in ed.gff.list_struct_indices(doo)]

    for spec in (ROGUE_RIG, TRAP_RIG):
        ed = fixture(spec)
        assert scalar(ed, "ClassList[0].Class") == 8
        assert scalar(ed, "ClassList[0].ClassLevel") == 1
        assert ranks(ed, "SkillList") == spec["ranks"]
        assert ranks(ed, "LvlStatList[0].SkillList") == \
            spec["ranks"]
        assert scalar(ed, "Experience") == 0
        assert scalar(ed, "Gold") == 0
        assert scalar(ed, "SkillPoints") == 0
        assert feats(ed) == [0, 3]
    ed = fixture(WIZARD_RIG)
    assert scalar(ed, "ClassList[0].Class") == 10
    assert scalar(ed, "ClassList[0].ClassLevel") == 1
    assert scalar(ed, "ClassList[0].School") == 0
    assert scalar(ed, "Int") == 16
    assert ranks(ed, "SkillList") == WIZARD_RIG["ranks"]
    assert ranks(ed, "LvlStatList[0].SkillList") == \
        WIZARD_RIG["ranks"]
    assert feats(ed) == WIZARD_RIG["feats"]
    assert scalar(ed, "Experience") == 0
    assert scalar(ed, "Gold") == 0
    assert scalar(ed, "MaxHitPoints") == 5

    print("test_staging_specs: ok")


if __name__ == "__main__":
    main()
