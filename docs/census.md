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

Works flips since Lane 5, each on live evidence (not merge alone):
perceive post-arrival spawns missing->works (#39 CLOSED live
2026-12-15, PR #84/#85, two witnesses; residuals in #90) and
container/corpse take partial->works (#41 CLOSED live 2026-12-15,
docs/witness-2026-12-15-lane1.md, repository_move to
OBJECT_INVALID, server text witnessed). Attack and rest
re-witnessed 2026-12-15, already works, no flip. dm_give proven
live 2026-12-15 is a DM verb, not a census row.

Missing->partial (built + live-probed 2026-12-15, success witness
owed; INTERACT.md lane-4 pass PR #86, PR #87): spell-like abilities
(merged, live fire blocked on SpecAbilityList, #89), lock/unlock
(feedback-15 live, flip unproven), combat modes / stealth / search
detect mode (toggle stream-witnessed, state unparsed, feat modes
unproven), knockdown/disarm (refusal-path only), taunt (refusal
feedback only). Tag->oid stays partial: authored tags proven live
2026-12-15 (PR #88, #89 narrowed to SLA) but spawns carry no resref
tag (#90). Examine NPC partial->works live 2026-12-15 (#6 closed, panel
reply 0.2s on seat 8797). Heal-kit stays partial: dm_give + inventory read proven,
use_item fire left HP flat, kit unconsumed (#42 open).

## WORKS (30)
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
(2026-12-15, #41 closed) · death/respawn (2026-12-10, #43 closed)
— that is 31 named; one of whisper†/party-say† may have been a
single chat row Dec 13. †Count held at 30 pending row-identity check.

## PARTIAL (17)
Cast (settle-wait only) ·
inventory read (repository stream proven 2026-12-15, no general
surface) · container open (works-with-Status-gap) · use_item
consumable (target semantics broken, #42) · heal-kit (dm_give
proven; use_item FAILS HP flat, #42) · sit/emotes (text-only) ·
flee · save/export (logout only) · party list/leadership ·
tag->oid (authored proven live; spawns not tag-inspectable, #90) ·
spell-like abilities (merged PR #87, fire blocked, #89) ·
lock/unlock (feedback-15, flip unproven) · combat modes (toggle
stream-witnessed, state unparsed) · stealth (toggle
stream-witnessed) · search mode (detect toggle witnessed; UseSkill
search silent) · knockdown/disarm (refusal-path only) · taunt
(refusal feedback only)

## MISSING (6)
Counterspell (builder desk-pinned PR #86, no live send) · player
trade (barter pinned, not built) · traps set/disable (builders
exist, no live send) · pick pocket (builder exists, no live send)
· identify (store verb exists, unwitnessed †) · heal-other
via use_item target (target preserved - discard claim
corrected 2026-12-15 Lane B, self-heal witnessed live;
heal-other witness owed)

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
`--allow-death` operator-staged. #24 closed 2026-12-15 (PR #98:
remaining 10 deployed-only tools ported, deployed-only delta zero
by name, 64 tools on main). Frontier is now firing one
`--auto-stage --allow-death` run live on a free seat (store open
server-side + lethal encounter staged), plus targeted heal-kit
(#42) if added.
