# Basic-activities census — gui-less protocol client

Recount 2026-12-15 (Lane C, second recount of the day), from dated
evidence. Baseline: corrected recount 2026-12-13 = **55 rows: 27
works / 12 partial / 14 missing / 2 not exercised**; Lane 5 recount
earlier 2026-12-15 held those counts (merged != witnessed). Rows
reconstructed from memory/2026-12-09..13 notes, issues #38-#43, and
this repo -- NOT blind: † = row identity or classification
uncertain, needs a live re-check before quoting.

**2026-12-15 recount (Lane C): 55 = 30 works / 17 partial /
6 missing / 2 not exercised.**

**2026-12-15 afternoon flip (Glimmer, on Lane B live evidence):
55 = 34 works / 14 partial / 5 missing / 2 not exercised.**
Heal-kit partial->works and heal-other missing->works: targeted
use_item route proven live 2026-12-15 (PR #97/#99; self-heal
kits consumed, heal-other on wolf RGX_LANEB_WOLF2 hp 14/15->15/15
~13:18-13:20 CT, kit consumed on save; #42 CLOSED 13:24 CT).
Use_item consumable partial->works on the same evidence (target
preserved, discard claim corrected; own-feet potion already
proven 2026-12-11). Spell-like abilities partial->works:
NWNX grant rgx_sla_grant (102 Mage Armor + 481 Cats Grace,
CL5) then player_cast_spell_like 102 flags=1 self on rig
seat 8797, 2026-12-15 ~14:10 CT: SpecAbilityList 102
SpellFlags 1->0 in saved .bic, ArmorClass 12->16; #89
CLOSED 14:13 CT. Caveat: re-grant after each login (PC
load ignores SpecAbilityList).

**2026-12-15 17:40 CT narrow (Lane C): 55 = 34 works /
15 partial / 4 missing / 2 not exercised.** Identify
missing->partial: lore route witnessed end-to-end live
2026-12-15 ~17:09 CT, seat 8800, player_examine oid
0x7ecd, identified panel reply, saved .bic row 937
RGX_GIVE_937 ct_amulet20 Identified=1 (spares 938/939
stay 0); store-identify control still owed, so not
works yet (#105 stays open, pickpocket leg also owed).
Inspect-oid regression closed live same day: pack md5
d2e4e252 installed on spike, dm_inspect row 943
RGX_ARC1_OAK returned oid:4d92; tag->oid stays partial
because the spawn-tag leg in #90 is still open.

**2026-12-15 22:16 CT container-open flip (Lane A): 55 = 35 works /
14 partial / 4 missing / 2 not exercised.** Container open
partial->works live 2026-12-15, rig seat 8797 (#129 batch 1,
evidence comment 7759028234): player_inventory gui_open then
player_container open oid 6747 produced a fresh [C] contents
update (items 6748 grid (0,0) base_item 49 and 6751 grid (3,0)
base_item 15; (5,1) object messages 51->52). No (25,1) Status
reply arrived within the 8 s witness window on correct-oid
opens or close; accepted as non-required, reply-side gap only.
Close leaves the [C] snapshot cached with no clear record.
Witness contract: fresh [C] contents after gui_open + 25/1 open.

**2026-12-16 00:10 CT party-leadership flip (Lane A): 55 = 36 works /
13 partial / 4 missing / 2 not exercised.** Party list/leadership
partial->works live 2026-12-15/16, rig seat 8797 + Glimmer seat
8800 (#129, evidence comments party formation
23:44 CT and 7761244443 leader probe 00:09-00:14 CT): invite/accept
(14/9+14/11), membership list (14,1) count+oids from both seats,
party chat cross-heard, and leadership transfer (14/8) effect
witnessed via kick rights (14/7 AttemptRemove): non-leader kick
refused twice, leader kick dissolved, post-transfer new-leader kick
dissolved. (14,1) body carries no leader field and refusals are
silent; witness contract is the kick-rights probe. Stealth retested
same window party and non-party, no disappear witness, stays partial.

**2026-12-16 Lane A+E deploy/witness window recount: 55 = 40 works /
11 partial / 2 missing / 2 not exercised.** From 36/13/4/2: Lane A
inventory refresh partial->works (#121) and trade missing->works
(#112) = 38/12/3/2; Lane E cast partial->works (two-login .bic Ready
diffs, #129 comment 7776814675), lock/unlock partial->works
(EvilStoneDoor locked flips + pick, #108 comment 7776812894),
pick pocket missing->partial (queue witness + feedback 150, no
transfer, #105 comment 7776815837) = 40/11/2/2. No flips: QuickChat
Leg B PASS 34/7 (#129 comment 7776267852) but sit unwitnessed;
store-identify silent at Piotr, traps silent, counterspell blocked
(wiz account login refused), mode-toggle acceptance only,
save/export mutation drop failed. Remaining missing: counterspell,
traps. Whisper/party-say dagger held.

Works flips since Lane 5, each on live evidence (not merge alone):
perceive post-arrival spawns missing->works (#39 CLOSED live
2026-12-15, PR #84/#85, two witnesses; residuals in #90) and
container/corpse take partial->works (#41 CLOSED live 2026-12-15,
docs/witness-2026-12-15-lane1.md, repository_move to
OBJECT_INVALID, server text witnessed). Attack and rest
re-witnessed 2026-12-15, already works, no flip. dm_give proven
live 2026-12-15 is a DM verb, not a census row.

Missing->partial (built + live-probed 2026-12-15, success witness
owed; INTERACT.md lane-4 pass PR #86, PR #87): lock/unlock
(feedback-15 live, flip unproven), combat modes / stealth / search
detect mode (toggle stream-witnessed, state unparsed, feat modes
unproven), knockdown/disarm (refusal-path only), taunt (refusal
feedback only). Tag->oid stays partial: authored tags proven live
2026-12-15 (PR #88, #89 narrowed to SLA) but spawns carry no resref
tag (#90). Examine NPC partial->works live 2026-12-15 (#6 closed, panel
reply 0.2s on seat 8797). (Spell-like abilities and heal-kit
were partial at that recount; both flipped works same
afternoon, see above.)

## WORKS (40)
Entry/placement (limbo fixed 2026-12-12/13) · character create/upload
(2026-12-04) · level-up (.bic truth, 2026-12-04) · talk · shout ·
whisper† · party say · tell by-id · hear chat channels · perception
(static directory) · perception (live PCs) · perceive post-arrival
spawns (2026-12-15, #39 closed) · walk (DriveControl,
2026-12-12) · follow-drive (2026-12-12/13) · on-foot area transition
(2026-12-12/13) · far Use (2026-12-12/13) · door open/close
(range-gated, 2026-12-12/13) · dialog open · dialog reply · examine NPC (live panel reply
2026-12-15, #6 closed) · rest
(feedback-19 + .bic witness, closed by 2026-12-12) · memorize ·
unmemorize (2026-12-12) · attack melee/ranged (live 2026-12-10,
#38 closed) · store buy (2026-12-10) · store sell (2026-12-11,
#40 closed) · equip/unequip (2026-12-11/12) · drop (2026-12-13) ·
ground pickup (2026-12-13) · container/corpse take
(2026-12-15, #41 closed) · container open (2026-12-15, #129
batch 1, fresh [C] contents; (25,1) Status absent, non-required) ·
party list/leadership (2026-12-15/16, #129, transfer effect via
kick-rights probe; no leader field in (14,1)) ·
death/respawn (2026-12-10, #43 closed) ·
use_item consumable (target preserved, 2026-12-15, #42 closed) ·
heal-kit self (2026-12-15) · heal-other via use_item target
(2026-12-15, wolf hp 14/15->15/15) · spell-like abilities
(2026-12-15, grant+fire 102, AC 12->16, #89 closed)
inventory read (Lane A live refresh #121) · player trade (Lane A live swap #112) · cast (Lane E two-login, settle + memorize-fresh contract, #129) · lock/unlock (Lane E EvilStoneDoor flips + open_lock pick, #108) — 41 named; whisper†/party-say† dagger held, count 40.

## PARTIAL (11)
sit/emotes (text-only) ·
flee (composition verdict: no distinct verb,
DriveControl ClearAllActions + drive-away,
break-combat witness surface pinned
docs/flee-witness.md, live witness owed #279) ·
save/export (logout only) ·
tag->oid (authored proven live; inspect-oid regression closed 2026-12-15, pack md5 d2e4e252, row 943 oid:4d92; spawns not tag-inspectable, #90) ·
combat modes (toggle
stream-witnessed, state unparsed, diff surface pinned
docs/mode-toggle-witness.md, effect witness owed #281) ·
stealth (toggle stream-witnessed, Delete-tombstone
perceiver surface pinned, lose/reacquire owed #281) ·
search mode (detect toggle witnessed; UseSkill
search silent, detect-is-the-verb contract + negative
control owed #281) · knockdown/disarm (refusal-path only,
effect-window surface pinned docs/hostile-feat-skill-witness.md,
hostile effect witness owed #282) · taunt
(refusal feedback only, same surface, owed #282) · pick pocket (queue witness + feedback 150 detected, no transfer yet, #105) · identify (lore route live PASS 2026-12-15 seat 8800, row 937 Identified=1; store control owed, #105)

## MISSING (2)
Counterspell (builder desk-pinned PR #86, no live effect witness, #114; Lane E blocked wiz account login refused) · traps set/disable (live send silent, kit unconsumed, #115)

## NOT EXERCISED by Arc 1 (2)
†Identity not recovered from dated notes (candidates: crafting,
henchman control). Do not quote names until re-derived.

## Capstone
G1 done-line = one unaided session: enter, walk own power, perceive
post-arrival spawn, attack, loot, inventory/store, die, respawn, no
DM/bridge rescue. Script: `tools/capstone_session.py` (dry-run
default-safe; player-tool allowlist enforced). Unstaged legs report INCOMPLETE, never PASS. Every leg has an
individual live witness. Single-run staging landed 2026-12-15
(Lane C): `--auto-stage` discovers the walk target, post-arrival
spawn (new creature oid vs pre-walk baseline), attack oid, loot
item ([C] repository, [R] inventory witness after take) and store
item ([M] repository) from the seat's own perception in one
process; explicit ids still win; die/respawn remains
`--allow-death` operator-staged. #24: remaining 10 deployed-only tools ported PR #98 (deployed-only
delta zero by name, 64 tools on main); #24 CLOSED 2026-12-15
afternoon, reverse-deploy done, all seats on main at 64 tools.
First `--auto-stage` rig run fired 2026-12-15 ~14:10 CT: enter
PASS, perceive-spawn PASS (wolf), walk FAIL (single blind +3m
DriveControl stuck at (52.07, 32.89), no abort verb in the
script allowlist), attack FAIL (no (5,1) queue witness in 6 s
behind the stuck drive), loot/store/death INCOMPLETE unstaged.
No census flip on that run (walk/attack already works on prior
live evidence). Rotated walk retries + DriveControl abort
between legs landed PR #106 (merged 2026-12-15); drive
live-form + own-surface latch fix merged PR #119
(9dfed34, 2026-12-15), counterspell/traps staging PR
#120 (ea6a815); frontier is the staged re-fire in #107
(deploy main at/past 9dfed34 to rig seat first): store open server-side, a
lootable container in reach, and a lethal encounter staged for
`--allow-death`. Targeted heal-kit (#42) is proven and closed,
no longer frontier.
