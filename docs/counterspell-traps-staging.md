# Counterspell (#114) + traps (#115) staging — desk pass 2026-12-15

UPDATE 2026-12-25 (Lane A, fire-packet refresh at main
a4a0fe9): census is 40 works / 11 partial / 2 missing /
2 not exercised; these are still the 2 MISSING rows.
Desk staging is complete — what remains is live fire,
in a window that does not disturb a held tester seat or
a holding-proof window on the spike. Verified at
a4a0fe9: `tools/staging_specs.py` builders
(`set_trap_call`, `disable_trap_call`,
`counterspell_toggle`), server verbs
`tool_player_inventory` / `tool_player_use_skill` /
`tool_player_toggle_mode` / `tool_player_cast` /
`tool_player_memorize`, and fixtures
`fixtures/bic/rgxtrap1.bic` (42,971 bytes) and
`fixtures/bic/rgxwiz1.bic` (49,804 bytes) are all
present. Traps: `property_index=0` is VERIFIED from the
saved rig vault .bic (sole 0x46 property on all three
kits, #115 Dec 16 evidence) and the BYTE ceiling landed
in PR #165 — no further property pin is owed; fire the
set leg at an explicit ground point 1-2 m from the
seat, no target_id, then the disable leg on the placed
trap oid from perception. Counterspell: Option 1
(second wizard seat) is the fire route — the Option 2
cue script `rgx_cs_cue` is NOT compiled into the
settled spike module (Dec 17 read-only check, #114),
so do not plan a cue fire unless a pack build adds it.
Before the joint window: roster-check the wizard rig
account for a ghost session, single retry login (the
Dec 16 diagnosis pinned a pre-auth duplicate/ghost
session refusal, not ELC/bic/account), memorize/rest/
logout-readback both seats (Magic Missile Ready=1),
then toggle + cast + effect witness per Option 1
below. Capstone re-pin to a4a0fe9 stays gated on the
counter seat holding proof; pass debt is clear through
PR #730.

UPDATE 2026-12-16 (Lane C, deploy window):
`rgxtrap1.bic` is BUILT per the spec below and re-parse
verified (sha256 e08b8685..., 42,971 bytes); upload
recipe in docs/deploy-window-staging-lane-c.md.
Original desk staging follows. This lands the corrected
recipes from the
16:40 audits plus the staging artifacts a placed-seat
session fires. Machine-readable shapes live in
`tools/staging_specs.py` (tests:
`tests/test_staging_specs.py`). Census at this desk
pass: both rows MISSING, 34/14/5/2 (superseded by the
2026-12-25 update above), flip only on live
evidence below. Toggle/set acceptance without the
effect (countered spell; both trap legs) is partial
at most.

## Counterspell #114

Wire/tool facts (pinned, PR #86): Input ToggleMode
minor 0x0A, mode 5 counterspell carries a trailing
caster OBJECTID; `player_toggle_mode {mode:
counterspell, object_id: caster_oid}`.

Witness rules the audits corrected:

- NO (5,1) queue witness exists for ToggleMode
  (fire-and-forget, instant server-side flip, gated
  mode refuses silently). Acceptance is effect-only:
  feedback/combat chat (18,x) plus the counter
  attempt. A silent toggle window proves nothing.
- Toggle OFF resends the full form
  `{mode: counterspell, object_id: same caster_oid}`.
  A bare counterspell toggle is refused client-side;
  there is no clear-target verb.

### Option 1 — zero pack, fire first

Two rig seats in range, neither a held tester seat:

1. Counter seat: Wizard-2-class sheet (Lueur family).
   Rest, `player_memorize` Magic Missile. Dispel
   Magic is 3rd level, so at Wizard 2 the counter
   must be the SAME spell the caster casts. Baseline
   memorized slots from the saved `.bic` readback.
2. Caster seat: second wizard rig, Magic Missile
   memorized + rested. Record faction/reaction: a
   non-hostile cast may not trigger the counter; a
   no-trigger is a pinned negative, then re-fire
   with the caster hostile (DM faction flip / attack
   first).
3. Counter seat toggles counterspell on the caster
   oid (full form above).
4. Cue: caster seat `player_cast` Magic Missile;
   record the target choice (counter seat vs third
   object).
5. Effect witness, recorded raw: (18,x) feedback /
   combat chat naming the counter attempt, caster
   spell interrupted/consumed, counter seat slot
   spent (logout + `.bic` readback is the hard
   witness), damage taken or not.
6. Toggle off by resending the full form.
7. Failure legs: caster out of range; caster casts
   a spell the counter seat has NOT memorized
   (expect no counter — pins the same-spell gate);
   toggle on a non-caster oid.

### Option 2 — repeatable cue script

`module-scripts/rgx_cs_cue.nss` (this change): spawn
any creature resref already proven on the spike,
`dm_setvar` `RGX_CS_SPELL` (spell id from the module
spells.2da at pack time — never hardcoded from
memory; counter seat must have that exact spell
memorized) and `RGX_CS_TARGET` on its oid, counter
seat toggles counterspell on that oid, then
`dm_runscript {script: rgx_cs_cue, target:
caster_oid}` fires the cast on cue. The script
cheat-casts (`bCheat=TRUE`), so no memorization
state is needed on the spawned caster. Compile check
+ pack install are the pack lane normal gates. Only
worth it if counterspell becomes a regression
fixture; Option 1 answers the verb question with no
pack.

## Traps #115

Wire/tool facts (pinned, PR #86): Input UseSkill
minor 0x07; disable trap skill 2, set trap skill 15;
`player_use_skill` requires `object_id`.

Correction 2026-12-16 (Lane A desk, after the live
FAIL #115 comment 7776954639): the set leg below
originally sent UseSkill set_trap with OBJECT_INVALID
+ ground point. That form is dead: live it was silent
at the ground point, at feet, and with subskill 1, in
two areas, kit never consumed. Desk cause: the
UseSkill handler passes item=OBJECT_INVALID
(protocol.py UseSkill pin), so the send names no trap
kit for the engine to take the trap type from. The
pinned kit route is UseItem (6, 9): property type
0x46 dispatches to AddTrapActions (protocol.py
UseItem dispatch pin). The set leg is therefore
`player_inventory {action: use_item, item_id: kit_oid,
property_index: <index of the 0x46 property>,
position: [ground x, y, z]}` (`set_trap_call` in
tools/staging_specs.py), explicit ground point about
1-2 m from the seat, no target_id. The filed use_item
attempt in 7776954639 does not record its
property_index or position, and the tool defaults are
property_index 0 and position own-feet -- both are
untested variables for the next live pin, in that
order: verify property_index against the kit
PropertiesList in the saved .bic, then fire at an
explicit ground point. The old UseSkill form survives
in staging_specs as `set_trap_skill_call`, a named
falsification arm only (a changed variable, e.g.
object_id naming the kit oid, would be a new arm).

Corrections the audits pinned:
- `rgxrogue1.bic` cannot set traps: Disable Trap 4,
  Set Trap 0, 0 items. It covers the disable leg
  only.
- Set leg witness = feedback (18,x) + trap kit
  consumed (`player_inventory` read) + placed trap
  perceivable/inspectable at the point (perception
  oid-set diff before/after).
- Disable leg needs the placed trap oid from
  perception/inspect first. Subskill 0 (plain form);
  recover semantics unpinned until a state witness
  (kit returned to inventory or not) pins them.

### Trap rig spec (build-ready)

Sibling fixture `fixtures/bic/rgxtrap1.bic`, "Rig
Trapper", Tag `RGX_TRAP1`, Rogue 1 — do NOT mutate
`rgxrogue1.bic` in place (vault copies may exist).
Identical construction to
`docs/pickpocket-rogue-rig.md` (bic_builder from
legalplayer1, class 8, XP 0 / gold 0 / 0 items,
HP 7/7, feats [0,3], template abilities) with ONE
skill change: drop Tumble (21:4), add Set Trap
(15:4). Final ranks {2 Disable Trap:4, 5:4, 6:4,
8:4, 9 Open Lock:4, 13 Pick Pocket:4, 14 Search:4,
15 Set Trap:4} = 32 points, full Rogue-1 allowance,
SkillPoints 0, both SkillList copies rebuilt alike.
`tools/staging_specs.py` carries this spec with a
validator and the exact build argv; the `.bic`
binary itself is built + re-parse-verified (class,
ranks, feats, XP/gold/items, HP) by the desk lane
that runs bic_builder/gff_edit, then merged as the
fixture. ELC CharacterFail fallbacks are the same
two as the rogue rig doc (NWNX grant mirroring
`rgx_sla_grant`, GUI chargen).

### Trap item resref — provenance, not invented

`nw_it_trap001` (minor spike trap kit) is the stock
resref from base script `x0_inc_skills.nss`
(`sTrapKit`), verified from stock script source,
NOT yet from this module. Fire order: pin from
module data first if handy (the trap item carried
by stock `drowbandit` in the module palette);
otherwise `dm_give {resref: nw_it_trap001,
target_tag: "Rig Trapper"}` (PCs resolve by name)
and treat the bridge verdict as the module-presence
test — a refusal names the reason and costs nothing.
Module presence is now proven live (2026-12-16:
dm_give stack-1 x3 landed, base_item 64 x3 in
inventory), and `TRAP_ITEM` in
`tools/staging_specs.py` carries
`module_verified: True`.

### Exact fire recipe (live lane)

1. Upload `rgxtrap1.bic` on a free rig account
   (never a held tester seat), spike port 51220;
   confirm
   saved vault `.bic`: Rogue 1,
   `SkillList[15].Rank=4` and `[2].Rank=4`.
   Vault-poison caution: docs/tester-ops.md gate
   #15.
2. `dm_give` the trap kit x3 (set leg + failure leg
   + spare); baseline `player_inventory action=read`
   + position.
3. Set leg: `player_inventory {action: use_item,
   item_id: kit_oid, property_index: <0x46 property
   index, verified in the saved .bic>,
   position: [ground point ~1-2 m from the seat]}`
   (`set_trap_call`). Record kit oid, property_index,
   and the exact position sent; witness per above.
   Do NOT re-fire the UseSkill OBJECT_INVALID form
   (dead, 7776954639) except as a changed-variable
   falsification arm.
4. Disable leg: placed trap oid from
   perception/inspect, `player_use_skill {skill:
   disable_trap, object_id: trap_oid, x/y/z: trap
   position}`; witness feedback + trap state change
   (record whether a kit returns) + XP if any.
5. Failure legs: use_item set leg with the kit
   removed from inventory (stale kit oid);
   disable_trap on a non-trap oid. Refusal feedback
   vs silence pins the gate shape.

## What remains for live witness

- #114: Option 1 fire (two wizard rig seats, same-
  spell counter) after the ghost-session retry +
  memorize readbacks in the 2026-12-25 update;
  Option 2 needs a pack build first (cue script is
  not in the settled spike module).
- #115: rgxtrap1 built/uploaded and kits landed
  (7776954639), property_index=0 verified; remaining
  is the corrected set leg above at an explicit
  ground position, then the disable leg on the
  placed trap oid, in a free rig-seat window.
- Census flips only on that live evidence.
