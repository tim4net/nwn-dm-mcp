# Gui-less client — open bug / gap list

Consolidated 2026-12-06 at Tim's direction ("get everybody off the GUIs;
test the gui-less clients until they work perfectly"). Before this file,
the gaps lived scattered across INTERACT.md, CAST_REST_RESEARCH.md,
TESTING.md, PLAYER.md and INWORLD.md. This is the single working list
for the parity program. Status key: BROKEN = proven not working,
UNPROVEN = built, not yet witnessed live, QUIRK = works with a caveat,
GAP = not built / not deployed.

## Does not work yet

1. **Examine (6,0x05) — BROKEN.** ~470 sends across three probe passes,
   three wire constructions, zero (0x1B) replies — including against a
   proven-valid creature oid from a second protocol seat. Target validity
   exonerated; every static link re-verified against the running binary.
   Blocker is a runtime state static analysis cannot see. Next decisive
   step: symbol breakpoint on the Input handler's examine case, inside
   the run #94 window (symbol only, never raw-address). `player_examine`
   deliberately NOT shipped; a test pins its absence. Breakpoint symbols
   nm-confirmed 2026-12-06 20:05 CT on the running spike binary (md5
   0fa8c362e21f38321ec8fb9f6d885949): dispatcher
   `_ZN11CNWSMessage32HandlePlayerToServerInputMessageEP10CNWSPlayerh`
   @0x6655b0, `ReadOBJECTIDServer` @0x543320, `GetGameObject` @0x593780,
   ExamineGui_CreatureData sender
   `_ZN11CNWSMessage41SendServerToPlayerExamineGui_CreatureDataEP10CNWSPlayerj`
   @0x5ce3f0 (+ Item/Placeable/Trap/Door siblings). Session rides the
   window after the staged pack install, on Saskia's call. Session
   script ready 2026-12-06 23:05 CT: `rig/examine_breakpoints.gdb`
   (all eight mangled names verified to resolve exactly once against
   the spike binary; TrapData sender is the 3-argument form
   `...TrapDataEP10CNWSPlayerjP12CNWSCreaturei`). First attach only,
   at a fresh spike boot, inside the window — never mid-window.
2. **Native wire walking — BROKEN (covered).** WalkTo / FollowMe draw
   zero movement in every construction (TurnOnSpot rotates only). Leading
   theory: area-object-id validation. Non-blocking: bridge movement is
   the production path and is proven (arrival delta 3.99 m).
3. **DM avatar does not surface to player seats — BROKEN.** Cycling the
   DM seat while a protocol seat watched the Hall produced no (5,1)
   entry for Merrick; the DM's shouts are not heard by the DM session's
   own roster path either. DM roster is cleartext poll only.
4. **Bridge move/jump do not relocate player PCs — BROKEN (module
   side; nwn-dm-mcp #27).** Supersedes the Dec 6 "unknown action"
   note: the consumer grew (pack 65c83fc2 carries jump, inspect,
   spawn), so jump/spawn rows are accepted now — but move/jump rows
   for a PC actor_tag report `done` while the PC never changes area
   or position (witnessed twice, tags RGX_IRONHELM and RGX_PC1;
   heartbeat/exit saves keep writing the pre-jump Hall spot), and
   actor-tag resolution is intermittent (a jump-to-object row was
   REFUSED "no stand-in in world (tag RGX_PC1)" while the PC was
   connected and in-world). Desk work (INTERACT.md thirteenth pass):
   the consumer marks `done` at AssignCommand time and never
   verifies the landing; the deployed jump verb's source is in no
   branch (rougaroux PR #30 adds inspect/spawn only — the jump verb
   entered at pack time); per docs/tester-ops.md it uses
   ActionJumpToLocation/ActionJumpToObject (back-of-queue), while
   the proven in-play teleport (rgx_a1_teleport, runs #58–#65)
   resolves the PC by GetFirstPC iteration and uses JumpToLocation
   (top-of-queue, nwscript.nss). Tool-side half shipped:
   dm_jump now queues a follow-up inspect row for the actor tag,
   whose RESULT: payload is the landing verdict
   (tests/test_dm_jump.py). Consumer fix specified, not yet
   applied: resolve PC actors by PC iteration + GetTag match, use
   JumpToLocation/JumpToObject, keep done=issued. Blocks run #94
   T3/L2 and the #9 regroup jump. UPDATE 2026-12-15: reconciled
   consumer merged (PR #80) with PC-iteration actor resolution;
   object-target jump relocated a rig PC live (row 682/683).
   Remaining leg was duplicate PC tags (same character on rig +
   tester seat, both RGX_PC2): first-match resolution reported
   done while the intended PC never moved. Desk guard added
   2026-12-15: `ActorTagAmbiguity` refuses
   `ambiguous actor tag: <tag> (<n> PCs)` before resolution at the
   jump, spawn-actor, and inhabitant-gate sites (contract test
   pins). Live witness owed: duplicate-tag row refuses on the
   deployed consumer; unique-tag jump still lands.

## Built, not yet proven live

5. **Casting (6,0x12) — UNPROVEN on the protocol client.** Builders +
   session methods shipped, spec-pinned tests green. The only live cast
   attempt was Glimmer's GUI seat (Dec 6): the Mage Armor slot WAS
   consumed per the disconnect .bic, but buff application is unwitnessed
   and it was not a protocol-seat cast. Clean proof still owed: protocol
   seat casts, then rest, then logout + vault witness. NOTE: Lueur has
   no Mage Armor memorized now — a re-run needs a rest first.
6. **Use left_click discrimination — FIXED desk-side 2026-12-15 (#11),
   live 0x2a witness owed.** The old bit bytes were never BOOLs: under
   the fragment model (INTERACT.md gui-open pass, 2026-12-11) the
   trailing byte's top 3 bits are a bit-count header and the BOOLs
   follow from mask 0x10, so 0x40 / 0x00 / 0x80 all read
   both-BOOLs-false (hence identical queueing) and 0xC0 declared
   count 6 against a 5-bit cursor and bailed on underflow (hence
   queueing nothing). Handler read order (pass 11: close_inventory
   first, left_click second, second==1 → CScriptEvent 0x2a) plus the
   fragment encoding pin the forms: radial 0xA0, left_click 0xA8,
   close_inventory 0xB0 (`USE_FORM_*` in protocol.py; tool/session
   refuse every other byte, including the well-formed but unprobed
   both-BOOLs 0xB8). Remaining: one live left_click Use on a scripted
   target witnessing the 0x2a click event (and 0xB8 queueing) at a
   free seat.
7. **ChangeDoorState (6,0x03) — CLOSED 2026-12-11.** WORD 21 (0x15)
   queues AddOpenDoorAction, every other value AddCloseDoorAction
   (handler cmp $0x15); live-proven on merchants door 0x1989
   (inspect open:0 → open:1). Use neither opens nor closes.
8. **Created-character re-entry — UNPROVEN.** A character built offline
   and uploaded by the protocol client (tediagine, taptest3) has never
   been re-entered via (02,0x11) direct load. Earlier attempts were
   refused at BNCS (ghost login); the vault poison below is a co-cause.
   Retest is unblocked (poison workaround: move the .bic out, restore
   after).
9. **Rest completion witness — UNPROVEN.** Rest (6,0x0D) is proven live
   ("You have begun to rest", completion = feedback 19 at 11.57 s, fade
   failsafe pinned to cs_rest's +25.0 s fallback). The .bic witness (HP /
   spell uses restored) still requires a logout + vault read on a
   spellcasting seat — not yet done. Witness HP from HABD / in-world
   sheet, never the .bic HP field (stale).

## Quirks and known defects

10. **Vault-list poison — cause unknown.** A server-saved .bic can
    suppress its account's entire vault list (the (11,02) list never
    arrives; logins stall in the lobby). Confirmed on taptest3
    (tediagine.bic) and on glimmer's account (capturethrowaway.bic and
    legalplayer1.bic each independently suppress it). Offending files
    are parked, preserved, restorable in seconds. Why they poison the
    list is an open question.
11. **Save-on-area-transition missing.** Location saves fire on
    heartbeat / logout only; a kill-exit skips the logout save and loses
    the transition. PR #22 hook shape decided; PR #26 settled the Events
    shape (NWNX_ON_SERVER_SEND_AREA_AFTER); wiring is still owed.
12. **Tell by-name is a dead end.** Tell works by-id only (DWORD 0-based
    server player slot). Documented limitation, not a regression.
13. **Party list answer unreliable.** The (14,1) party-list reply
    reports zero members with a party actually formed. Party invite /
    accept / party chat are proven; the list reply is not a witness.
14. **Level-up verdict can be silent.** Levels apply (ground truth is
    the .bic LvlStatList) with NO (1D,01) confirmation frame observed on
    the protocol wire in either proven run. `level_up()` reports
    confirmation success / failure / None; no-verdict ≠ failure.
    Desk pin (#19): a (1D,02) during the Begin wait is the
    CanLevelUp()-false denial (phase begin, no submission), only
    post-submission minors judge the submission (first wins),
    `applied` is always None, and the tool text carries the
    no-verdict honesty guard. Recipe + live legs owed:
    docs/levelup-confirmation-witness.md.
    Residual anomaly: Glimmer's 72-byte Wizard capture carries one extra
    0x00 at body offset 9 vs the shipped builder; a fresh capture next
    time Lueur levels would settle it (soft ask, non-blocking).
15. **DM welcome name bug.** The in-game DM welcome greets Tim's tablet
    character as account "zaftab" instead of character name "zaf rendar"
    (name-resolution timing). Fix before his next join.
16. **Use parser misread (cosmetic) — FIXED desk-side 2026-12-15 (#21).**
    The mask-0x42 action group now decodes (pinned 12-byte shape):
    embedded oid surfaces as action_target_id, movement target stays
    None, no 0xd7 unparsed_tail. Residual: the pass-3 fixture header
    length (0x16) disagrees with its 30 bytes — one fresh live capture
    settles the transcription; census fallback covers the witness
    until then.

## Deployment / hardening gaps

17. **player_use / player_rest not deployed to xps-1.** Shipped in repo
    (commit 1f11cbd, suite green); the patch dry-runs clean against the
    deployed tree, plus two scoped additive ports for rest. Activation
    requires restarting every long-running seat consumer — rides the
    run #94 window restart.
18. **DM seat hardening owed.** DM driver daemon systemd unit +
    staleness detection (from the Dec 4 crash repair) not yet built.
19. **Deployment drift.** xps-1's deployed src/ tree diverges from repo
    HEAD — do not overwrite it without a seat-migration plan.

## Migration note (Tim, 2026-12-06)

Everybody comes off the GUI seats; the gui-less clients get tested
against this list until it is empty. GUI seats remain only as test
witnesses where a GUI capture is the evidence (e.g. item 14's anomaly).

## GitHub issues (filed 2026-12-06 at Tim's direction)

One issue per item, tim4net/nwn-dm-mcp: item 1 = #6, 2 = #7, 3 = #8,
4 = #9, 5 = #10, 6 = #11, 7 = #12, 8 = #13, 9 = #14, 10 = #15,
11 = #16, 12 = #17, 13 = #18, 14 = #19, 15 = #20, 16 = #21,
17 = #22, 18 = #23, 19 = #24.

## Phase gates — resolve before the play phase starts

The play phase: Eltharion (elf), Tharivol (dwarf), and Glimmer
(Lueur) play as characters on the gui-less seats; new issues get
filed as found by whoever hits them; Glimmer also reproduces filed
issues and fixes them; Saskia (DM seat) witnesses server-side and
correlates where possible — inability to witness is NOT a blocker.

GATE:
- #24 + #22 — reconcile the deployed tree and deploy player_use /
  player_rest, via the staged window install (pack MD5 2312c80d).
  Testers start on the full, current toolset or not at all.
  **Status 2026-12-06 ~20:00 CT: staged pack SUPERSEDED by
  65c83fc2 (same contents + the jump verb, gate #9) — install still
  gated on tap-lane clearance; spike occupied at last check.**
- #9 — a working DM rescue path for a stuck tester (bridge consumer
  verb growth, or the window regroup). Eltharion is at the riverbank
  right now because none exists.
  **Status 2026-12-06 ~20:00 CT: BUILT + STAGED — `jump` verb in
  `rgx_bridge_poll.nss` (fixture 11/11 legs, 4/4 mutations; pack
  65c83fc2, 15,679 resources, verified vs running: NEW 0 / CHANGED
  exactly the 3 bridge+culvert files). Tester Tags verified live
  from the vault: RGX_PC2 / RGX_LUEUR / RGX_IRONHELM (taptest3's
  empty Tag set Dec 6). Live after the pack installs. Procedure:
  `docs/tester-ops.md`.**
- #15 — vault poison: no fix known; the park/restore workaround
  procedure must be in the testers hands before they start.
  **Status 2026-12-06 ~20:00 CT: DONE — procedure in
  `docs/tester-ops.md`, posted to #bot-talk; tediagine.bic parked
  (sha256 e11e81a2…, preserved), taptest3's vault holds only
  legalplayer3.bic; glimmer's two files already parked.**
- #16 — save-on-transition: fix the wiring, or the phase runs under a
  documented graceful-logout rule so progress is never lost silently.
  **Status 2026-12-06 ~20:00 CT: RULE DONE — graceful-logout rule
  in `docs/tester-ops.md`, posted to #bot-talk. Wiring (PR #26
  Events subscribe) rides the next pack after the jump pack.**

NOT gates (play-phase work — the phase exists to close them):
#6 examine (headline fix), #7 native walking (bridge covers),
#8 DM avatar visibility (witness-completeness only, per Tim not a
blocker), #10 casting proof, #11 use-bit discrimination, #12 doors,
#13 created-character re-entry, #14 rest witness, #17 tell by-name,
#18 party-list reply, #19 level-up silent verdict, #20 welcome name,
#21 parser misread, #23 DM seat hardening (proceeds in parallel).
