# Deploy window staging — Lane C, 2026-12-16 (steps 6-12)

Desk/build only. No seat driven, spike not restarted,
5121 untouched. Tim plain-words clear 08:19 CT covers
processing fetched main and running the window; the
rig build/upload gate in the older staging docs is
satisfied by that clear. Census unchanged by this doc:
36 works / 13 partial / 4 missing / 2 not exercised.

## Rig .bic batch (fire-order step 10) — BUILT, upload staged

All three fixtures exist in `fixtures/bic/`, re-parse
verified field by field (class/level, both SkillList
copies, feats, XP, gold, items, equipped, HP), and are
pinned by `tests/test_staging_specs.py` (fixture
re-parse) and `tests/test_bic_builder.py` (wizard
downgrade). Read-only host check 08:3x CT: none of the
three is in the spike vault yet; the xps-1 checkout
fixtures dir predates them, so they arrive with the
step-1 deploy.

| fixture | sheet | key fields | sha256 (head) | bytes |
|---|---|---|---|---|
| `rgxrogue1.bic` | Rig Rogue, `RGX_ROGUE1`, Rogue 1 | ranks {2,5,6,8,9,13,14,21:4}=32, Open Lock +5, Pick Pocket +5, Hide/MS/Search 4, feats [0,3], HP 7/7, XP/gold/items 0 | `56a6beee` | 42,970 |
| `rgxtrap1.bic` | Rig Trapper, `RGX_TRAP1`, Rogue 1 | ranks {2,5,6,8,9,13,14,15:4}=32 (Set Trap 4, Tumble dropped), feats [0,3], HP 7/7, XP/gold/items 0 | `e08b8685` | 42,971 |
| `rgxwiz1.bic` | Rig Wizard, `RGX_WIZ1`, Wizard 1, school 0 | Int 16, KnownL0 7, KnownL1 [102,24,**107**,86,165,16], memorized lists empty, ranks {1:4,7:4,12:2,14:2,16:4}, feats [51,170,180,303,945], HP 5/5, XP/gold/items 0 | `fd3e007d` | 49,804 |

`rgxtrap1.bic` was built exactly per
docs/counterspell-traps-staging.md (bic_builder from
legalplayer1, class 8, skill rebuild both copies,
LvlStatHitDie 6, HP 7/7, SkillPoints 0, feats pruned
to [0,3]).

`rgxwiz1.bic` took the builder-extension path, not GUI
chargen: `tools/bic_builder.py --wizard-rig` downgrades
the genuine Wizard-2 sheet
(`glimmer-20261207-0011.bic`) to Wizard 1 —
ClassLevel 1, LvlStatList truncated to its level-1
record (new `gff_edit --truncate PATH=KEEP`, single
list instance), root SkillList/SkillPoints rewound to
that record, KnownList1 truncated to the six level-1
spells, memorized lists emptied, HP 5/5, BAB 0, Will
rewound 3->2, FactionID 9, XP/gold/items 0. Spec
correction recorded in `tools/staging_specs.py`: the
2026-12-15 draft omitted race (human, Race 6) and
assumed ranks {1,7,16:4} banked 8; the built fixture
keeps the chargen-written level-1 allocation
{1:4,7:4,12:2,14:2,16:4}, SkillPoints 0. Known risk,
named: ELC at upload is the judge for all three rigs
(rogue/trap granted feats absent, wizard downgrade
shape); CharacterFail fallbacks are in the rig docs
(GUI chargen / NWNX grant). Appearance/portrait of
rgxwiz1 are the template sheet's; name/tag differ.

### Upload recipe (coordinator / seat lane — not done here)

Upload is a seat-account cycle, so it stays with the
single-driver seat lane; Lane C did not upload.
`player_create` runs on a throwaway session (standing
seat untouched) but logs into the account, so the
account must not be seated at upload time (ghost-login
risk, #13). Per rig, on a free rig account (never a
held tester seat), after step-1 deploy puts the
fixtures on the driver host:

1. `player_create {bic_file: <deployed checkout>/fixtures/bic/rgxrogue1.bic, account/public_id/cdkey per that rig account}` — same shape for `rgxtrap1.bic`, `rgxwiz1.bic`, one account each (or sequential on one account if the vault list stays healthy; separate accounts keep #13 direct-load and duplicate-tag staging clean).
2. Confirm reply phase in-world, clean disconnect saves to vault; wait out reap (~75-95 s).
3. Read back saved vault `.bic`: rogue `SkillList[13].Rank=4` and `[9].Rank=4`; trap `[15].Rank=4` and `[2].Rank=4`; wizard ClassLevel 1, KnownList1 contains 107, MemorizedList1 empty. Module starting gear lands on entry — baselines are post-entry, not the itemless files.
4. Vault-poison caution (#15): if the account character list stalls, park suspect files per docs/tester-ops.md; never delete.

Counterspell fireability after upload: rgxwiz1 L1
slot 0 is the recorded empty slot (memorized lists
empty), so memorize 107 slot 0 + rest + Ready readback
per `COUNTERSPELL_FIRE_ORDER`; the counter seat still
needs its agreed window (Glimmer held seat) or a
second wizard — rgxwiz1 as caster + Glimmer as counter
is the staged shape. Non-hostile no-trigger is a
pinned negative; hostile leg is `player_attack` from
the rig before re-toggle (no DM faction-flip tool),
with restore/cleanup named before firing.

## Recipe readiness, steps 6-9 / 11b / 12

| step | staging needed | missing / coordinator must arrange | recipe defect found |
|---|---|---|---|
| 6 store-identify #105 | Fresh unidentified item (spares 938/939 Identified=0 were on seat 8800 — verify in baseline .bic, do not assume), item oid, gold baseline from saved .bic, gold above fee, store open server-side, inventory read before/after, logout-last .bic diff (Identified 0->1 + gold down) | Store-open staging (script/dialog) is DM-side; same staging serves capstone store leg — open once, fire both. Fee amount is not pinned anywhere; witness is gold delta, not an exact fee, so ensure gold comfortably above any fee | None in `STORE_IDENTIFY_FIRE_ORDER`. Issue body lore-first order is superseded by fire order (lore already PASS) |
| 7 capstone #107 | Single driver, abort first + 60 s drain (position/objmsgs stable, two polls 30 s apart), loot container/corpse with known item, store open + buyable item + seat gold, lethal encounter staged but death leg last, post-arrival spawn only after baseline/walk, 180 s/leg settle on bridge/use legs, client timeout > handler watch | DM staging of loot/store/lethal/spawn timing; seat respawn/re-enter after death | `tools/capstone_session.py` does not abort-first/drain and retries rotations immediately after abort; coordinator must abort + drain manually before launch. Its player_drive calls block to outcome, so legs are serialized; the 180 s settle applies to bridge/use legs, not the drive call. Not changed mid-window |
| 8 cast two-login #129 | Caster seat 102 Ready=1 (login A) and 24 Ready=1 (login B), own oid, baseline vault .bic dumped, fresh login each, logout-last each, reap wait before .bic read/reconnect | Seat with both memorized Ready — verify from baseline .bic before login A; if 24 is not Ready, memorize+rest+logout cycle first (that cycle is not login B). rgxwiz1 knows 102/24 but memorizes nothing as built; Glimmer seat shape is the ready one if agreed | None; docs/cast-contract.md supersedes the #129 sketch (settle is tool-side 20 s, early-cast leg un-fireable by design) |
| 9 save/export #129 | Baseline vault .bic copy + sha256/mtime + dump, one known mutation (pickup/drop or memorize), mid-session vault re-check unchanged, disconnect last, reap wait, diff = exactly the mutation family, reconnect reload confirm | Operator-side vault file access on xps-1; seat-local last leg — if the seat is needed in steps 10-11, defer past 11 | None. Negative control must be dated in-window; prior logout diffs do not substitute |
| 11 pickpocket #105 | rgxrogue1 uploaded (above), non-hostile target in melee range with Pickpocketable=1 Plot=0 known item + gold, target oid/pos + inventory/gold baseline, own inventory refresh read before/after, raw (18,0x0B) capture, repeat attempts with fresh target items at +5 | DM target staging; extract-before-respawn if target turns hostile | None; predicted feedback ids stay watch-list only |
| 11 lockflip #108 | rgxrogue1 (Open Lock +5, take-20 ceiling DC 25), door lock fields read first, arm A unlock control once, arm B open_lock, arm C key/KeyTag or staged fixture door, restore door | Door selection: KeyRequired=1 or OpenLockDC>25 means pick another door; arm C key item via dm_give | None in `LOCKFLIP_FIRE_ORDER` |
| 11 traps #115 | rgxtrap1 uploaded, trap kits x3 stack-1 (`dm_give` per kit; fire order says stack-1 x3), inventory+position baseline, set leg OBJECT_INVALID + ground point, placed-trap oid by perception oid-set diff, disable leg, failure legs | `nw_it_trap001` is stock-provenance, not module-verified: dm_give verdict is the module-presence test; if refused, pin resref from module palette (drowbandit trap item) before retrying | Staging doc recipe step 2 says dm_give x3 without stack-1; fire order adds stack-1 — follow fire order (a stacked kit may not consume per set) |
| 11 counterspell #114 | rgxwiz1 uploaded + Glimmer counter window agreed, both MemorizedList1 baselines, memorize 107 (rig slot 0) + rest + Ready=1 logout readback, toggle counterspell on rig oid (target_entry acceptance witness), cue cast 107 flags=1 target counter, raw capture all surfaces, toggle off full form | Counter-seat window agreement is the remaining gate; hostile leg restore plan | Fire order summary in wizard doc predates target_entry witness (PR #138/#139); staging_specs order is current on memorize/rest/flags |
| 11b mode-toggle #129 | NOW STAGED by the rig batch: stealth (rogue/trap Hide/MS 4 + perceiver seat), search (Search 4 + staged detectable — a placed trap from step 11 left standing is the detectable; disable leg must not remove the last one), parry (ungated, rogue seat + valid hostile + (18,x) delta). Per mode: acceptance on, effect, off, effect reverts, raw (5,1) capture | Valid hostile for parry under #129 comment 7765139578 abort conditions (liveness/hostility confirmed, no held seat in melee, restore/cleanup pinned). Power_attack/expertise feats are on no rig — combat-modes flip on parry effect alone is a coordinator/census call, name it in the recount | Fire order 11b gate text (feat/ranks seat staged before window) is now satisfied for stealth/search/parry by step-10 uploads; knockdown/disarm/taunt still have no seat |
| 12 quirks #11/#27/#13 | #11: scripted target oid (Heroes Stone via dm_inspect), `player_use {form: left_click}` (default form is now left_click), script-side CScriptEvent 0x2a effect read — queue record alone is not the witness. #27: two PCs carrying the same tag in-world, dm_jump/dm_spawn actor that tag, expect ambiguous-actor refusal, no relocation. #13: offline-built/uploaded character (any rig after upload+logout), direct-load re-entry, vault-poison workaround move-.bic-out/restore-after | #11 needs a target whose OnUsed effect is observable (state/feedback readable via inspect); #27 duplicate-tag staging must not duplicate a held tester seat — use rig accounts; guard is in module-scripts/rgx_bridge_inc.nss, confirm the installed pack carries it before firing | None in recipes; #27 issue title still leads with the old move/jump symptom, guard leg is in comments |

## Census flip map (step 12 recount, from 36/13/4/2)

One row per live witness; acceptance/send alone flips
nothing. Recount is cumulative and order-independent.

| witness | row | flip |
|---|---|---|
| step 2 inventory refresh | inventory read | partial -> works |
| step 3 trade swap complete | player trade | missing -> works |
| step 4 QuickChat Leg B + sit Leg C | sit/emotes | partial -> works (flee spot-check flips nothing) |
| steps 5/5b captures, spawn-tag, resref refusal | — | no flip (confirmation only; tag->oid row stays partial unless recount explicitly re-bars it) |
| step 6 store-identify | identify | partial -> works |
| step 7 capstone | — | no census row (G1 done-line) |
| step 8 cast both logins | cast | partial -> works |
| step 9 save/export full bar | save/export | partial -> works |
| step 11 pickpocket success transfer | pick pocket | missing -> works (caught/failed + feedback: missing -> partial) |
| step 11 lockflip arms B+C | lock/unlock | partial -> works |
| step 11 traps set + disable | traps set/disable | missing -> works (one leg only: missing -> partial) |
| step 11 counterspell effect | counterspell | missing -> works (toggle acceptance only: partial at most) |
| step 11b parry effect | combat modes | partial -> works if recount accepts parry-only (power/expertise unstageable) |
| step 11b stealth lose/reacquire | stealth | partial -> works |
| step 11b search detect + UseSkill leg | search mode | partial -> works |
| step 12 quirks #11/#27/#13 | — | no census rows |

Ceiling if every leg lands: partial flips 9
(inventory, sit/emotes, identify, cast, save/export,
lock/unlock, combat modes, stealth, search) and
missing flips 4 (trade, pick pocket, traps,
counterspell) = **49 works / 4 partial / 0 missing /
2 not exercised**. Remaining partials would be flee,
tag->oid, knockdown/disarm, taunt. The
whisper/party-say dagger row-identity stays held at
the counted total.
