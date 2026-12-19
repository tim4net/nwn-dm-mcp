# Pickpocket rogue rig — staged for #105 leg 2 (2026-12-15)

Desk-side prep only. No seat was driven and nothing was
installed or restarted to produce this. The live fire is
one upload + one `player_use_skill` once a seat/account
is free and the target staging in #105 is in place.
Upload of the `.bic` is gated on Tim's plain words, same
class as the lockflip/wizard rigs (PR #124). Machine-
readable fire orders: `PICKPOCKET_FIRE_ORDER` /
`STORE_IDENTIFY_FIRE_ORDER` in `tools/staging_specs.py`
(verified against main `25e4ec3`, 2026-12-15 19:10 CT).

## Why a new rig

Every character sheet on hand was parsed 2026-12-15
(`fixtures/bic/*.bic`, skill row 13 = Pick Pocket per
INTERACT.md lane-4 pass / `SKILL_PICKPOCKET = 13`):

| sheet | class | Pick Pocket ranks |
|---|---|---|
| glimmer-20261204/06/07 (Lueur, `RGX_LUEUR`) | Wizard 2 | 0 (Lore 5) |
| legalplayer1 (`RGX_PC1`) | Druid 1 | 0 |
| legalplayer2 (Eltharion, `RGX_PC2`) | Druid 1 | 0 |
| kitteh | Druid 1 | 0 |
| tediagine | Barbarian 1 | 0 |
| merrickdupelade | Ranger 1 | 0 |

The bot4/legalplayer4 rig seat is the same Druid-1
template family (class 3 in the examine probes), so it
carries no Pick Pocket either. Pick Pocket is
trained-only: no existing seat can fire leg 2.

## The rig: `fixtures/bic/rgxrogue1.bic`

"Rig Rogue", Tag `RGX_ROGUE1`, Rogue 1, built offline:

1. `tools/bic_builder.py fixtures/bic/legalplayer1.bic
   fixtures/bic/rgxrogue1.bic --first Rig --last Rogue
   --class 8 --tag RGX_ROGUE1`
   (XP 0, gold 0, item lists emptied — the fresh-upload
   rules from CHARGEN_RESEARCH.md section 5).
2. `tools/gff_edit.py` skill rebuild, root `SkillList`
   and `LvlStatList[0].SkillList` alike: clear the
   template ranks (0 Animal Empathy, 1 Concentration,
   12 Persuade), then 4 ranks each in eight Rogue class
   skills — 2 Disable Trap, 5 Hide, 6 Listen,
   8 Move Silently, 9 Open Lock, **13 Pick Pocket**,
   14 Search, 21 Tumble. That is 32 points =
   (8 + INT 0) x 4, the full Rogue-1 allowance, max
   rank 4 respected, `SkillPoints` left 0.
3. `LvlStatHitDie` 8 -> 6, HP 10/8 -> 7/7 (d6 + CON 1).
4. Template Druid feats pruned (`--prune
   FeatList:Feat=4,32,48,198,199`), leaving feats
   [0, 3] (chosen feat + light armor proficiency).
   Abilities are the template's, untouched
   (Dex 13, so Pick Pocket total is 4 + 1 = **+5**).

Verified by re-parsing the written file: class 8
level 1, ranks {2:4, 5:4, 6:4, 8:4, 9:4, 13:4, 14:4,
21:4} totalling 32, feats [0, 3], XP 0, gold 0,
0 items, 0 equipped, HP 7/7, SkillPoints 0.
sha256 `56a6beee...90509` (42,970 bytes).
`tests/test_bic_builder.py` still passes.

Known risk, named: the builder changes class id only
(its docstring says so), and this build additionally
rebuilds skills/HP/feats, but Rogue granted feats
(sneak attack, evasion, weapon proficiencies) are not
in the file and derived save fields are the template's.
ELC (`ValidateCharacter`, on) is the judge at upload:
a CharacterFail here is a one-step diagnosis, not a
dead end — fallbacks below.

## Live fire (next free rig account/seat, spike 5122)

1. Upload on a rig account (never a held tester seat):
   `player_create` with `bic_file` =
   `fixtures/bic/rgxrogue1.bic` from a checkout of
   main on xps-1. On accept the server writes
   `rgxrogue1.bic` into that account's vault
   (`~/nwn-spike/servervault/<KEY>/` on xps-1) and the
   character enters with module starting gear.
   Vault-poison caution (docs/tester-ops.md gate #15):
   if the account's character list then stalls, park
   suspect files per that procedure; never delete.
2. Confirm in the saved vault `.bic` after entry:
   ClassList Rogue 1, `SkillList[13].Rank = 4`.
   That read-back is the sheet confirmation #105 asks
   for.
3. Target per #105: non-hostile staged creature in
   melee range carrying a known item with
   `Pickpocketable=1`, `Plot=0`, plus gold. Baselines:
   target oid/position from perception, target
   inventory/gold from GFF extract. Own baseline is
   post-entry (module starting gear lands on entry,
   so it is not the itemless file): `player_inventory
   {action: read, refresh: true}` forces a full R/I
   re-send; a cached listing is not a baseline. The
   inventory-read surface postdates the original #105
   recipe, which was logout-diff only.
4. Fire `player_use_skill {skill: pickpocket,
   object_id: target_oid, x/y/z: target position}`.
   Capture raw: (5,1) queue witness, (18,0x0B)
   feedback ids + payloads (pin observed ids into
   `FEEDBACK_NAMES` even on failure), combat/floaty
   text. Predicted ids from niv's FeedbackType enum,
   watch-list only until observed: 4 stole item,
   5 stole gold, 46 attempting, 47/48 target-side,
   57 target broke, 150 attempt detected
   (`PICKPOCKET_PREDICTED_FEEDBACK`).
5. Post-fire `player_inventory {action: read,
   refresh: true}`. Pass = item/gold in rig inventory
   and gone from target, hard-confirmed in the saved
   `.bic` after logout, or a pinned success feedback
   id. At +5 vs a low-Spot target, plan repeat
   attempts with fresh target items; caught/failed
   with feedback proves the send and moves the census
   row to partial only.

## Store-identify control (#105, still owed)

Identify lore route PASSed live 2026-12-15 (seat 8800,
row 937 `Identified=1`, spares 938/939 stay 0); census
identify is PARTIAL until this control fires.
`player_store {action: identify, item_id}` is wire 7/7
`PayToIdentifyItem`, fire-and-forget with no witnessed
twin and no client store-open verb — the store must be
open server-side (script/dialog). No tool reads own
gold or the Identified flag, so the hard witness stays
the saved `.bic` after logout (`Identified` 0->1, gold
down by the fee); inventory read before/after is the
in-session hint. Exact order:
`STORE_IDENTIFY_FIRE_ORDER` in `tools/staging_specs.py`.
Use a fresh unidentified item, not the lore-leg one.

## Fallbacks if ELC refuses the upload

- NWNX grant pack mirroring `rgx_sla_grant` (the
  spell-like grant proven 2026-12-15): a bridge/script
  grant that sets Pick Pocket rank on the existing
  bot4/legalplayer4 rig seat at fire time, re-granted
  after each login like the SLA grant. No chargen, no
  ELC surface.
- GUI chargen Rogue 1 in the stock client with
  Pick Pocket 4, uploaded fresh — the genuine-file
  route that closed creation on 2026-12-04
  (tediagine).

## Census note (2026-12-15 19:10 CT re-check)

Superseded counts: census is now 55 = 40 works / 11
partial / 2 missing / 2 not exercised and pick pocket
is PARTIAL (queue witness + feedback 150, no transfer
yet, #105). Transfer bracket: `docs/pickpocket-witness.md`.
The dated note below is the historical record.

docs/census.md reads 55 = 34 works / 15 partial
/ 4 missing / 2 not exercised (17:40 CT narrow,
PR #122): identify MISSING->PARTIAL on the lore PASS,
pick pocket still MISSING, #105 open with census-gap +
needs-live-witness labels. This desk pass flips
nothing; both remaining legs flip only on live
evidence. The known 35-named-works vs held-34
row-identity question (whisper/party-say) remains as
documented in census.md, untouched.
