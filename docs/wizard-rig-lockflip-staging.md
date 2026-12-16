# Second-wizard rig (#114) + lockflip ranked seat (#108) — desk staging 2026-12-15 19:05 CT

UPDATE 2026-12-16 (Lane C, deploy window): `rgxwiz1.bic`
is BUILT via the builder-extension path
(`tools/bic_builder.py --wizard-rig`, Wizard-2 sheet
downgraded to Wizard 1) and re-parse verified; upload
recipe and readiness table are in
docs/deploy-window-staging-lane-c.md. The spec below is
the 2026-12-15 draft; two corrections landed with the
build (race human, genuine level-1 skill allocation
{1:4, 7:4, 12:2, 14:2, 16:4} SkillPoints 0, memorized
lists empty) — `tools/staging_specs.py` WIZARD_RIG is
current. Original desk staging follows.

## Why counterspell Option 1 was blocked

Live attempt 2026-12-15 18:40 CT (#114): the only wizard
in-world was Glimmer's held tester seat (Wizard 10); rig and
tester seats are Druid 3 and cannot memorize/cast Magic
Missile (spell 107, `spells.2da` per CAST_REST_RESEARCH.md).
Option 1 needs two wizard seats. This spec is the second one.

## Sheet check (fixtures parsed on main, 2026-12-15)

| sheet | class | Int | 107 known | note |
|---|---|---|---|---|
| `glimmer-20261207-0011.bic` (Lueur) | Wizard 2 | 16 | yes | KnownList1 [102, 24, 107, 86, 165, 16, 66, 417]; MemorizedList1 [(24, Ready=1)] |
| `legalplayer1.bic` (template family) | Druid 1 | 10 | no | ClassList has no School/KnownList/MemorizedList |
| `rgxrogue1.bic` | Rogue 1 | 10 | no | Open Lock 4 ranks (below) |

Two build-path facts fall out of that check:

- Class-patching the Druid template to Wizard cannot work:
  Int 10 cannot cast 1st-level spells (needs Int ≥ 11), and
  `tools/gff_edit.py` cannot add the missing spell-list
  fields (it sets scalars, prunes/empties lists, renames).
- `tools/bic_builder.py` refuses the Wizard-2 Lueur fixture
  (single-class level-1 templates only), and a fresh upload
  must be level 1, XP/gold/items 0 (CharacterFail
  9176/9175/9174).

Build path is therefore genuine GUI chargen Wizard 1 to the
spec below — the route that closed creation 2026-12-04
(tediagine) — or a future builder extension synthesizing the
spell lists. Wizard 1 suffices for both legs: Magic Missile
is 1st level and the counter at this level is the same spell
(Dispel Magic is 3rd).

## Wizard rig spec: `fixtures/bic/rgxwiz1.bic` (built 2026-12-16)

"Rig Wizard", Tag `RGX_WIZ1`, Wizard 1, school 0
(generalist), XP/gold/items 0, HP 5/5 (d4 + CON 1).
Abilities mirror Lueur's proven array (30-point buy):
Str 10, Dex 13, Con 12, **Int 16**, Wis 11, Cha 14.
Skills (allowance (2 + Int mod 3) × 4 = 20): Concentration
4, Lore 4, Spellcraft 4, 8 points banked (banking is legal;
Lueur's sheet banks 3). Known L0: Lueur's seven
[424, 37, 439, 416, 100, 144, 151]. Known L1 (3 + Int mod
= 6): [102, 24, **107**, 86, 165, 16]. L1 slots/day 2
(base 1 + Int-16 bonus 1). `validate_wizard_rig()` pins all
of it, including rejecting the Int-10 template shape.

## Counterspell fire order (Glimmer counter + rig caster)

`COUNTERSPELL_FIRE_ORDER` in staging_specs.py is the exact
sequence; summary: baseline both seats' MemorizedList1 from
saved-.bic readback; any seat lacking 107 Ready=1 unequips
its right-hand weapon, `player_memorize {spell_id: 107,
spell_slot: <recorded empty L1 slot>, multi_class: 0}`, then
`player_rest {}`, verify Ready=1 by logout readback
(wire-memorized lands Ready=0); Glimmer toggles
`player_toggle_mode {mode: counterspell, object_id:
rig_oid}` (no queue witness — effect only); rig cues
`player_cast {spell_id: 107, flags: 1, target: glimmer_oid,
multi_class: 0}`; witness raw on all three surfaces, hard
witness is both slots' logout readback; no-trigger on a
non-hostile cast is a pinned negative, then `player_attack`
from the rig before re-toggle/re-cue (no DM faction-flip
tool exists on main); toggle off resends the full form.
Glimmer's is a held tester seat — her seat use must be
agreed for the window.

## Lockflip: ranked seat already exists

`rgxrogue1.bic` parsed on main: Rogue 1, Dex 13, ranks
{2:4, 5:4, 6:4, 8:4, **9 Open Lock:4**, 13:4, 14:4, 21:4}
= 32, Open Lock total **+5**, take-20 ceiling DC 25.
`TRAP_RIG` carries the same 9:4. No spec extension or point
rebalance is needed; arm B was silent on the seats driven
live (all Open Lock 0 ranks), not on this fixture.
`validate_rogue_rig()` / `open_lock_call()` /
`LOCKFLIP_FIRE_ORDER` pin the rest: read the door's lock
fields first (KeyRequired=1 or OpenLockDC > 25 means pick a
different door), arm A `player_unlock` once as the
feedback-15 control, arm B `player_use_skill {skill:
open_lock, object_id: door_oid, x/y/z: door position}`,
arm C key path for the 0→1 flip, restore the door. Pass bar
unchanged from #108: witnessed 1→0 and 0→1 via player verbs.

## What remains gated

- Build `rgxwiz1.bic` (GUI chargen to spec, or builder
  extension) and upload it, plus upload `rgxrogue1.bic` if
  not already in a rig vault: Tim's plain words.
- Agreed window for Glimmer's held seat as counter.
- Then both fire orders run verbatim; census flips only on
  the live witnesses.
