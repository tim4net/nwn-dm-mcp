# Deploy/witness window fire order — refreshed at main 10c64cf (#149) + falsy-location wart fix

Desk refresh 2026-12-16 (Lane A). Supersedes the fire order in #107
comments 7756701832 + 7757322328, which was written at main
`d2d3b5b`, census 34/15/4/2. Since then: container-open and
party-leadership flipped on live evidence (census now
**36 works / 13 partial / 4 missing / 2 not exercised**), the
Events pack `97d73557` is installed on the spike, and PRs #132-#149
landed (QuickChat spec + builder/tool, raw (5,1) frame retention,
save/export logout-last recipe, cast contract, this fire order,
mode-toggle acceptance witness, toggle-witness warts, #90
residuals 1+2: bundled Delete decode/apply + entry-mask
0x2b00/0x2a00 body length, chained-Delete walk, census flip
arithmetic made order-independent in #144, the #90 residual 3
spawn-tag contract in #145, the dm_spawn/dm_give
consumer-refused resref pre-enqueue refusal in #146, the
toggle/Delete wart close + fire-order refresh in #147, the
dm_jump/dm_spawn malformed-location pre-enqueue refusal in
#148, and the dm_freeze consumer-refused duration
pre-enqueue refusal in #149 at main `10c64cf`), plus this
falsy-location wart fix (only None or "" is legal-empty;
False/0/[] location refuses pre-enqueue) and this refresh.
Deploy target is main at/past `10c64cf` (PR #149 merge) AND
including this falsy-location wart-fix merge — i.e. that
merge or later; step 1 states the same gate. Do not deploy
`10c64cf` alone or any earlier tree: it lacks the
falsy-location pins step 1 names. The earlier `04f8d64` /
`7cf395e` / `69546a4` / `b074023` targets are superseded —
do not deploy those. No seat driven, no
fetched code run, nothing deployed by this refresh. The window
itself remains gated on the plain-words clear to process fetched
main on the game host; this doc only makes the order current so
the window spends no time re-deriving it.

## What dropped out of the old order

- Events install sequencing: installed already; step 0 only
  confirms boot/seats.
- `tests/test_rest_feedback.py` desk run: executed PASS 2026-12-15
  (feedback 15 = OBJECT_SPECIAL_KEY); only the live naming witness
  remains, riding lockflip arms A/C below.
- #23 pytest debt: cleared 2026-12-15 (44 passed).
- Container-open and party batches: flipped, do not re-fire.

## Fire order

Least seat disruption first, character swaps batched, hostile leg
last, every `.bic`-witnessed leg logout-last on its seat
(docs/save-export-logout-last.md).

0. **Preconditions:** plain-words clear in hand; spike booted clean
   on pack `97d73557`; seats re-placed/confirmed; single driver per
   seat (overlapping drivers contaminated the Dec 15 walk probes).
   Do not start mid-restart.
1. **Deploy once:** main at/past `10c64cf` AND including the
   falsy-location wart-fix merge (that merge or later; not
   `10c64cf` alone) side-by-side on the game
   host; swap rig seat drivers; verify `player_quickchat`,
   `player_trade`, `player_inventory`, and `player_toggle_mode`
   (timeout arg, capped at 60 s) refresh in tools/list.
   Run the authored-not-run tests first: `tests/test_quickchat.py`
   (byte-assert hello 34), `tests/test_object_stream.py`
   (raw header/frame retention incl. mask-0x40 surface, plus the
   #90 authored-not-run pins from PR #140: entry-mask 0x2b00/0x2a00
   body/bundled split incl. unknown-remainder and truncation
   refusals, and bundled Delete parse + session perception pop,
   incl. the subtype sanity pin: only subtype 5 decodes/pops, a
   wrong-subtype head stops the walk),
   `tests/test_missing_verbs.py` (mode-toggle witness incl.
   targeted target-entry watch, timeout validation incl. the
   60 s cap, and the appearance-anchored target delta),
   `tests/test_dm_jump.py` (#148 dm_jump location pins:
   malformed / non-string location refuses before enqueue
   with no jump row and no orphan landing-check inspect row,
   target_tag+location still queues with location ignored;
   plus the falsy-location wart pins: False/0/[] refuse,
   only None or "" is legal-empty),
   `tests/test_dm_spawn_tag.py` (#90 residual 3: dm_spawn queued
   reply names the effective tag, explicit or
   `RGX_SPAWN_<row id>`; plus the #146 resref-refusal pins:
   over-16-char / non-string resref refuses before enqueue with
   no row queued, exactly 16 chars queues; plus the #148
   dm_spawn location pins and the falsy-location wart pins:
   False/0/[] location refuses before enqueue, None/"" still
   queues), and
   `tests/test_bridge.py` (bridge row shape incl. the #146
   dm_give resref-refusal twins, plus the #149 dm_freeze
   freeze-duration pins: non-numeric / negative / non-string
   param refuses before enqueue with no row queued, while
   omitted/empty = indefinite, "0"/"-0" = unfreeze, and a
   positive number = seconds still queue verbatim). A red
   test here stops the window before any seat leg fires.
   Start the `rgxwiz1` build path in parallel now (GUI chargen to
   spec or builder extension, #114) — it is not a plain bic job.
2. **Inventory refresh #121** (one seat): pass flips one row
   partial->works. Census arithmetic is cumulative and
   order-independent: from the 36/13 floor, 36/13 -> 37/12 if
   this is the first flip in the window, 37/12 -> 38/11 if
   another flip landed first, and so on. Establishes
   refreshed baselines later steps
   reuse.
3. **Trade swap #112** (two seats, reuse step-2 baselines):
   start/add/remove/move/lock/accept/close per issue recipe.
4. **QuickChat Leg B + sit Leg C #129** (two seats, observer
   required): `player_quickchat` hello 34 / yes 35 / laugh 42,
   flee 7 spot-check only (not a flee-row witness); observer
   chat-ring entry naming the actor is the witness, then Leg C
   sit via in-range `player_use`. WORD table is BUILDER-VERIFY
   until one id witnesses (docs/quickchat-builder-spec.md).
5. **Raw captures, piggyback while seats are placed:** #21 settled
   `player_use` mask capture (readable via PR #134 raw
   retention) and the #90 spawn-tag verification in step 5b;
   #17 tell-by-name capture
   while a second seat is present. Capture-first: no flip claimed
   from these alone. #8 DM-avatar capture rides this placement
   too (recipe #8 comment 7764464698, scheduling note 7769429446):
   baseline snapshot on the settled player seat taken after the
   step-5b entry-mask confirmation, DM seat cycles into the area
   (repeat once with a DM shout), re-snapshot; record any Delete
   record for the DM oid on cycle-out. Verdicts per that recipe;
   zero-records blind spot unchanged.
5b. **#90 residuals 1+2 live confirmation** (piggyback on the
   step-5 seat placement; desk-merged in PR #140, merged is not
   witnessed): (i) entry-mask split — on a fresh login / area
   entry, confirm a PlayerUpdate with entry mask 0x2b00 or 0x2a00
   splits body from bundled remainder (no whole-rest fallback,
   bundled records after it still decode); (ii) bundled Delete —
   with a spawned creature in the seat perception set, despawn or
   kill it server-side and confirm the bundled Delete record pops
   its oid from perception (no lingering entry, no new entry
   created; PR #142 chained-Delete walk rides here too — two
   despawns in one tick pop both oids, Delete-then-Add re-adds;
   only subtype 5 is a pinned Delete form, so a wrong-subtype
   head must pop nothing — desk-pinned in step 1, no live leg
   can stage one).
   Both legs are confirmation of desk-pinned decode,
   not census flips; a failure here parks #90 residuals 1+2 open
   with the raw frame attached, and does not block steps 6-12.
   Residual 3 (spawn-tag contract, desk-decided): the consumer
   already creates the creature with an explicit Tag
   (`CreateObject` sTag in `DoDmSpawn`) - caller's `target_tag`,
   or `RGX_SPAWN_<spawn row id>` when omitted; the resref is
   never the Tag (witness-1 row 627 refused by resref).
   `dm_spawn` now names that effective tag in its queued reply.
   Live leg here: spawn with no `target_tag`, confirm the reply
   names `RGX_SPAWN_<row id>`, and once the row is `done`
   `dm_inspect` / `player_resolve_tag` on that tag resolves the
   creature (resref form still refuses - that refusal is the
   contract, not a defect). Resref-refusal leg (#146, tool-side,
   no seat needed, run with this step): `dm_spawn` and `dm_give`
   with an over-16-char or non-string resref refuse before
   enqueue and mint no pending row (the consumer hard-refuses
   those resrefs, so a queued row could never land `done`);
   an exactly-16-char resref still queues. No census flip
   rides this.
6. **Store-identify control #105** while a store can be opened
   server-side once: fresh unidentified item + gold,
   `player_store {action: identify}`, hard witness = saved `.bic`
   Identified flip + gold delta. Same store staging serves the
   capstone store leg.
7. **Capstone re-fire #107:** consolidated walk recipe comment
   7760665467 stands verbatim (abort first, minute-scale settle,
   no stacked moves, single driver); currency re-checked at
   `6355ef6` comment 7764465192, and PR #136 is docs-only.
   DM-stage loot container/corpse, store (step 6), lethal
   encounter; post-arrival spawn only after baseline/walk;
   death leg last inside the run; seat respawns/re-enters after.
8. **Cast two-login witness #129** (docs/cast-contract.md):
   Login A fresh-login cast 102 flags=1 self, no memorize in that
   login; Login B memorize-fresh control/treatment. Logout-last
   each login, `.bic` Ready diff is the slot witness. Both logins
   pass = cast flips partial->works.
9. **Save/export logout-last #129** (docs/save-export-logout-last.md):
   last leg on its seat, after every other `.bic`-witnessed leg
   for that seat; dated negative-control + known-change logout
   diff + reload. If the rig seat is needed in steps 10-11, defer
   this to after step 11 — the constraint is seat-local, not
   window-global.
10. **Bic batch build + upload** (one gated batch, re-parse verify
    each): `rgxrogue1.bic` (#105/#108), `rgxtrap1.bic` (#115).
    BUILT 2026-12-16 Lane C, all three rigs incl.
    `rgxwiz1.bic` (#114, builder-extension downgrade);
    upload recipe + readiness/flip map in
    docs/deploy-window-staging-lane-c.md. Upload is a
    seat-account cycle for the seat lane.
11. **Feat/hostile legs in old order:** pickpocket #105 leg 2 on
    rgxrogue1 (raw feedback ids vs predicted watch list; none
    enters FEEDBACK_NAMES unobserved); lockflip #108 arms B/C on
    the same seat (feedback-15 live naming witness falls out of
    arms A/C); traps #115 on rgxtrap1 (stack-1 `dm_give` x3,
    placed-trap oid by perception oid-set diff, disable, failure
    legs); counterspell #114 last (hostile toggle disrupts the
    counter seat; memorize 107, rest, Ready readback, toggle,
    cast flags=1, non-hostile negative, pre-toggle leg, toggle
    off). Counterspell still needs rgxwiz1 uploaded plus an
    agreed counter-seat window.
11b. **Mode-toggle effect legs #129** (staging-gated piggyback,
    docs/mode-toggle-witness.md flip bars; feat/ranks seat
    staging LANDED with the step-10 rig batch for
    stealth/search/parry — rogue/trap Hide/MS/Search 4,
    parry ungated; power_attack/expertise feats still on
    no seat. Abort conditions in #129 comment
    7765139578): per mode, acceptance witness on via
    `player_toggle_mode` (watched entry = toggle target), then
    the effect, then toggle off with acceptance witness again
    and effect reverts; capture raw (5,1) frames in the same
    window. Combat modes: parry/expertise AC or attack delta
    in (18,x) combat-chat vs a valid hostile, power_attack
    damage delta. Search: detect on with a staged detectable
    in range (detection feedback / perception appearance),
    then UseSkill search (14) detect-off at the same staging
    to settle the no-op question. Stealth: Hide/Move Silently
    seat plus perceiver seat, lose/reacquire is the witness.
    Acceptance alone flips nothing; one row flips per effect
    witness at the step-12 recount.
12. **Quirk witnesses + recount:** #11 left_click 0xA8, #27
    duplicate-tag guard, and #13 direct-load re-entry of an
    offline-built/uploaded character (vault-list poison #15
    workaround: move the .bic out, restore after; recipe in #13,
    scheduling note 7769430241) live witnesses on the deployed
    tree, then
    one census recount flipping only rows with live evidence from
    steps 2-11b. The whisper/party-say dagger row-identity stays
    held at the counted total until separately resolved.

## Not in this window unless staging lands first

Combat modes, stealth, and search run as step 11b only if
feat/ranks staging lands before the window; knockdown/disarm,
taunt, and flee (#129) likewise need a feat/ranks seat and/or a
provably valid hostile target. Held seats have none of the
required feats/ranks and no vault character carries
knockdown/disarm (assessed 2026-12-16, #129 comment 7765139578,
with abort conditions). None of these block steps 0-12.

## Remaining gates

Plain-words clear (steps 1-12); rgxwiz1 build path + counter-seat
window (step 11 counterspell); feat/ranks seat staging (step
11b). Everything else above is staged and recipe-pinned on its
issue or doc.
