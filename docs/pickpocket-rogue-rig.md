# Pickpocket rogue rig — staged for #105 leg 2 (2026-12-15)

Desk-side prep only. No seat was driven and nothing was
installed or restarted to produce this. The live fire is
one upload + one `player_use_skill` once a seat/account
is free and the target staging in #105 is in place.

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
   target oid/position from perception, rig and target
   inventory/gold from GFF extract.
4. Fire `player_use_skill {skill: pickpocket,
   object_id: target_oid, x/y/z: target position}`.
   Capture raw: (5,1) queue witness, (18,0x0B)
   feedback ids + payloads (pin into `FEEDBACK_NAMES`
   even on failure), combat/floaty text.
5. Pass = item/gold in rig inventory after
   logout/save AND gone from target, or a pinned
   success feedback id. At +5 vs a low-Spot target,
   plan repeat attempts with fresh target items;
   caught/failed with feedback proves the send and
   moves the census row to partial only.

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

## Census note (2026-12-15 check)

docs/census.md still reads 55 = 34 works / 14 partial
/ 5 missing / 2 not exercised, consistent with issue
state: #105 open (identify + pick pocket, both in
MISSING, labels census-gap + needs-live-witness),
#108 open (lock/unlock in PARTIAL, same two labels),
#107 open (capstone re-fire, needs-live-witness only
— correctly not a census gap). No count or label
drift found; no census edit made. The known
35-named-works vs held-34 row-identity question
(whisper/party-say) remains as documented in
census.md, untouched.
