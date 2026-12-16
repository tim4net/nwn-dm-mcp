# Counterspell (#114) + traps (#115) staging — desk pass 2026-12-15

UPDATE 2026-12-16 (Lane C, deploy window):
`rgxtrap1.bic` is BUILT per the spec below and re-parse
verified (sha256 e08b8685..., 42,971 bytes); upload
recipe in docs/deploy-window-staging-lane-c.md.
Original desk staging follows. This lands the corrected
recipes from the
16:40 audits plus the staging artifacts a placed-seat
session fires. Machine-readable shapes live in
`tools/staging_specs.py` (tests:
`tests/test_staging_specs.py`). Census unchanged:
both rows MISSING, 34/14/5/2, flip only on live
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

Corrections the audits pinned:

- Set leg MUST send `object_id: 2130706432`
  (OBJECT_INVALID) with the ground x/y/z. Omitting
  the oid errors client-side and never reaches the
  wire.
- `rgxrogue1.bic` cannot set traps: Disable Trap 4,
  Set Trap 0, 0 items. It covers the disable leg
  only.
- Set leg gets NO (5,1) queue witness (target is
  OBJECT_INVALID). Witness = feedback (18,x) + trap
  kit consumed (`player_inventory`) + placed trap
  perceivable/inspectable at the point.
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
Do not quote the resref as module-verified until one
of those checks lands. `TRAP_ITEM` in
`tools/staging_specs.py` carries
`module_verified: False` until then.

### Exact fire recipe (live lane)

1. Upload `rgxtrap1.bic` on a free rig account
   (never a held tester seat), spike 5122; confirm
   saved vault `.bic`: Rogue 1,
   `SkillList[15].Rank=4` and `[2].Rank=4`.
   Vault-poison caution: docs/tester-ops.md gate
   #15.
2. `dm_give` the trap kit x3 (set leg + failure leg
   + spare); baseline `player_inventory action=read`
   + position.
3. Set leg: `player_use_skill {skill: set_trap,
   object_id: 2130706432, x/y/z: ground point ~1m
   ahead}`. Witness per above; record subskill (0).
4. Disable leg: placed trap oid from
   perception/inspect, `player_use_skill {skill:
   disable_trap, object_id: trap_oid, x/y/z: trap
   position}`; witness feedback + trap state change
   (record whether a kit returns) + XP if any.
5. Failure legs: set_trap with no kit in inventory;
   disable_trap on a non-trap oid. Refusal feedback
   vs silence pins the gate shape.

## What remains for live witness

- #114: Option 1 fire (two wizard rig seats, same-
  spell counter) — or Option 2 pack + fire.
- #115: build `rgxtrap1.bic` from the spec, verify
  re-parse, upload, dm_give kit (module-presence
  verdict on `nw_it_trap001`), set + disable legs.
- Census flips only on that live evidence.
