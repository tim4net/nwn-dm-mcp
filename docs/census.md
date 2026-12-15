# Basic-activities census — gui-less protocol client

Recount 2026-12-15 (Lane 5), from dated evidence. Baseline: corrected
recount 2026-12-13 = **55 rows: 27 works / 12 partial / 14 missing /
2 not exercised** (table then lived in OPEN-LOOPS.md, body lost;
rows below reconstructed from memory/2026-12-09..13 notes, issues
#38-#43, and this repo at main 3143d35 — NOT blind: † = row identity
or classification uncertain, needs a live re-check before quoting).

**2026-12-15 recount: 27 / 12 / 14 / 2 — unchanged.** Since Dec 13:
container-open closed works-with-Status-gap (Dec 13 eve), #38/#40/#43
closed as proven (Dec 14, all already counted works Dec 13), #41/#42
narrowed (Dec 14), and the Dec 15 merge packet landed all 38 PRs
(main 3143d35) including container take (PR #53), dm_give (PR #79),
PlayerUpdate split (PR #77), player_attack (PR #37). Merged is not
witnessed: no row flips to works on a merge alone. Three partial/
missing rows are now *merged-awaiting-live-witness*: container take
(#41), heal-kit via dm_give (#42), spawn perception (#39).

## WORKS (27)
Entry/placement (limbo fixed 2026-12-12/13) · character create/upload
(2026-12-04) · level-up (.bic truth, 2026-12-04) · talk · shout ·
whisper† · party say · tell by-id · hear chat channels · perception
(static directory) · perception (live PCs) · walk (DriveControl,
2026-12-12) · follow-drive (2026-12-12/13) · on-foot area transition
(2026-12-12/13) · far Use (2026-12-12/13) · door open/close
(range-gated, 2026-12-12/13) · dialog open · dialog reply · rest
(feedback-19 + .bic witness, closed by 2026-12-12) · memorize ·
unmemorize (2026-12-12) · attack melee/ranged (live 2026-12-10,
#38 closed) · store buy (2026-12-10) · store sell (2026-12-11,
#40 closed) · equip/unequip (2026-12-11/12) · drop (2026-12-13) ·
ground pickup (2026-12-13) · death/respawn (2026-12-10, #43 closed)
— that is 28 named; one of whisper†/party-say† may have been a
single chat row Dec 13. †Count held at 27 pending row-identity check.

## PARTIAL (12)
Cast (proven 2026-12-07 only with settle wait; immediate cast dies
TGTNULL) · examine NPC† (closed in Dec 12 list; #6 wire blocker not
formally reconciled) · inventory read (gui_open repository decode,
no general surface) · container open (works-with-Status-gap,
2026-12-13) · container/corpse take (PR #53 merged 2026-12-15,
live witness owed, #41) · use_item consumable (potion closed;
target semantics broken, #42) · heal-kit (dm_give merged
2026-12-15, kit-on-seat + fire owed, #42) · sit/emotes (text-only
by design) · flee (no disengage verb) · save/export (logout only)
· party list/leadership ((14,1) = other members only, leader
un-witnessable) · tag→oid resolve (inspect/give merged; spawned
creatures carry no resref tag, #39-adjacent)†

## MISSING (14)
Perceive post-arrival spawns (#39, top gap; PR #77 merged,
deploy+witness owed) · spell-like abilities · combat modes
(power attack/expertise/flurry/rapid shot) · knockdown/disarm ·
counterspell · player trade · lock/unlock · traps (set/disable) ·
search mode · stealth · pick pocket · taunt · identify (store
identify verb exists, unwitnessed†) · heal-other via use_item
target (target preserved - 2026-12-14 discard claim corrected
2026-12-15, self-heal witnessed; heal-other witness owed)

## NOT EXERCISED by Arc 1 (2)
†Identity not recovered from dated notes (candidates: crafting,
henchman control). Do not quote names until re-derived.

## Capstone
G1 done-line = one unaided session: enter, walk own power, perceive
post-arrival spawn, attack, loot, inventory/store, die, respawn, no
DM/bridge rescue. Script: `tools/capstone_session.py` (dry-run
default-safe; player-tool allowlist enforced). Expected honest
failure today: perceive-spawn (#39) until PR #77 deploy is witnessed.
