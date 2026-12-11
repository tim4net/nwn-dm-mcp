# Casting + Resting — Protocol Research (P1 gui-parity, lane 2)

**Date:** 2026-12-06
**Status:** FIRST PASS — message IDs and field layouts pinned by a
spec↔binary cross-check (below); no wire bytes captured yet;
nothing implemented. Companion lanes: level-up (CHARGEN_RESEARCH.md,
PLAYER.md), interaction verbs (INTERACT.md).

## Where we start (state today)

- No cast send, no rest send, no spellbook decode anywhere in
  `src/nwn_dm_mcp`. Spells appear only as *selection data* in the
  level-up submission (`build_levelup_submission`).
- A seat's memorized-spell state is visible offline in its `.bic`
  and rides the (5, 1) PlayerUpdate records' spell-panel region,
  which `parse_object_update` deliberately does not decode yet
  (protocol.py, major-5 family note).
- The DM-side lookalikes are **not** the player path: (31, 0x25)
  is DM force-rest *on a target*; (15, 0x03) Cheat_CastSpell is
  the `dm_castspell` console cheat transport (COMMANDS.md §2a/§4).
  A normal player cast and a normal player rest both ride
  **major 6 (Input)**, like WalkTo and Examine.

## The family: one handler, one jump table

`CNWSMessage::HandlePlayerToServerInputMessage(CNWSPlayer*,
unsigned char)` @0x6655b0 in the spike's nwserver binary.
Dispatch: `cmpb $0x26` at 0x665677, then a jump table at
0xb4d76c (39 × int32 offsets) over minors 0x00..0x26. Same
anchoring method as the level-up lane — the level-up handler
@0x668130 is literally the next function in the binary.

Semantic map: niv's published `nwn-message.py`,
`messages/input.py` (the same source the level-up lane used;
field order/types transfer, its WSNetLayer transport does not).
Every minor we had already shipped blind agrees with the spec
(WalkTo 0x01, Examine 0x05, TurnOnSpot 0x1C), and every
spell/rest block in the binary matches its spec entry's shape —
see the per-message cross-checks.

## Cast spell — (6, 0x12)

Spec layout (`InputCastSpell`):

```
DWORD  spell_id
BYTE   multi_class        (class-list index)
BYTE   domain_level
BYTE   meta_type          (metamagic)
BYTE   flags              0x1 HAS_TARGET, 0x2 HAS_POSITION,
                          0x4 SPONTANEOUS
OBJECTID target           only if flags & 0x1
Vector position           only if flags & 0x2 (3 x FLOAT)
WORD   spell_target_type
```

Binary cross-check (case block @0x6656a0): ReadDWORD first —
the value is stored over the minor's stack slot and passed to
`CNWSpellArray::GetSpell` (rules spell array at g_pRules+0xd0);
an unknown id dies silently. Then 4 × ReadBYTE(1, 8): byte 1
feeds `CNWSCreatureStats::GetClass(BYTE)` (the multi-class
index); byte 3 is tested against the spell's flag word at
CNWSpell+0x18c; byte 4 is the flags byte — bit 0x1 branches to
the target-object continuation @0x66759f, bit 0x2 reads the
FLOAT×3 position inline. A ReadWORD(0x10) follows
(spell_target_type), then the family's
MessageReadOverflow/MessageReadUnderflow gate — both must
return 0 or the message dies silently, the same rule level-up
taught us. Validation continues: class spell-flag check via
the rules class table (+0x520), the SPONTANEOUS bit tested at
0x665833 (`and $0x4`), and
`CNWSCreatureStats::GetSpellUsesLeft(spell, class, level,
meta)` @0x667786 must be nonzero before
`CNWSCreature::ActionManager(1)` runs and the cast action is
queued by the AddAction call assembled at 0x6677c8+.
Refusals go through `CNWSCreature::SendFeedbackMessage`
(e.g. @0x6658ef) or silent returns — there is **no deny
message** on this path; witnesses must not wait for one.

## Spell-like ability / item cast — (6, 0x23)

Spec (`InputCastSpellLikeAbility`): DWORD spell_id, BYTE
caster_level, BYTE flags (same bits), [OBJECTID], [Vector].
Binary block @0x6664b8 matches field-for-field: ReadDWORD,
2 × ReadBYTE, identical flag branching, GetSpell validation,
ActionManager(1), then
`CNWSCreature::AddUseTalentOnObjectActions` @0x666610 with
talent category 0xfe. This is the item "Cast Spell" property /
spell-like path — wand-and-potion parity later; not the
memorized-cast path.

## Memorize / unmemorize — (6, 0x10) / (6, 0x11)

- (6, 0x10) `InputMemorizeSpell`: BYTE multi_class, DWORD
  spell_id, BYTE spell_slot, BYTE domain_level, BYTE
  meta_type. Binary block @~0x665c80 validates via GetSpell
  and lands in `CNWSCreatureStats::SetMemorizedSpellSlot(...)`.
- (6, 0x11) `InputUnMemorizeSpell`: BYTE multi_class, BYTE
  spell_level, BYTE spell_slot. Binary block @0x665d80 reads
  exactly 3 × ReadBYTE and calls
  `CNWSCreatureStats::ClearMemorizedSpellSlot(class, level,
  slot)`.

These matter beyond bookkeeping: a GUI wizard edits the
spellbook over the wire, so post-rest re-memorization and any
spellbook change from a protocol seat ride this pair.

## Rest — (6, 0x0D), empty body

Spec: `InputRest` has **no fields**. Binary: the case block
@0x6674d3 performs zero reads — it checks
`CNWSCreature::GetActivity(0x10)` (bails if that activity is
already running), calls `CNWSCreature::Rest(0, 0)` @0x6674ef,
and returns through the common epilogue. Caveats:

- Whether the jump-table entry for 0x0D lands on this block
  directly or via a shared overflow/underflow pre-check is
  not yet verified (table dump pending, Unknowns #1); for an
  empty body the gate passes trivially either way.
- Rest is a *process*, not an instant: Rest() starts it;
  completion (HP and spell uses restored, module
  OnPlayerRest) lands seconds later — witnesses wait for
  completion, not for the send. The wire completion
  signal is now pinned (2026-12-06 ctrl2 probe):
  (18, 0x0B) feedback 19 (REST_FINISHED_REST), 11.57 s
  after the begin, twice; the (51, 4)
  CutsceneFadeFromBlack is NOT a completion signal —
  script-sent (cs_rest's 25 s fade-up failsafe —
  confirmed 13:05 CT 2026-12-06: the fade item
  cs_rest_cfg_fade is present in the live module's
  CS_REST_GLOBAL_CONFIG chest and the source pins
  the failsafe as the unique +25.0 s FadeFromBlack
  source; the missing rest-start (51, 3) is now
  resolved as a capture question (14:20 CT
  open-loops session: the ctrl2 census covers the
  whole session continuously, zero (51, 3) in it —
  not missed by capture; fades issued from inside
  the OnPlayerRest dispatch never arrive, the
  identical call via DelayCommand does — see
  INTERACT.md for the timeline and the
  rest-transition-suppression hypothesis; decisive
  test rides window agenda item 6, deprioritized,
  no functional impact on rest itself),
  arriving ~13.5 s after the finish feedback. See
  INTERACT.md "Rest completion — resolved" and
  tests/test_rest_feedback.py. Handler-invocation
  link pinned 15:05 CT 2026-12-06 from the live
  .mod: Mod_OnPlrRest is rgx_rest, whose live copy
  calls prc_rest + cs_rest_handler (the merged-tree
  copy is stale — it chains ev_mod_rest, which
  nothing calls on rest; rest also triggers no
  character save/export — no cs_rest_cfg_uscr item
  in the chest).
- Area NoRest flags and nearby enemies gate it server-side
  (an S2C `SendServerToPlayerUpdateAreaNoRestFlag` exists).

## Character persistence — pinned 2026-12-06 16:05 CT

On this spike the .bic persists ONLY at logout (engine
write on disconnect) or by DM wand export. Rest does not
save, death does not save, no autosave — pinned from the
live .mod (all 3006 .nss grepped for
`ExportSingleCharacter` / `ExportAllCharacters`), the
spike settings, and the vault:

- Spike autosave DISABLED: `~/nwn-spike/settings.tml`
  `[server.autosave] enabled = false` (interval = 5 is
  moot). `savegames-store-characters = true`,
  `savegames-vault-characters-only = false`.
- The live rest chain (`rgx_rest` → `prc_rest` +
  `cs_rest_handler` → `cs_rest`) contains no export, and
  neither does the default rest system `x2_mod_def_rest`
  (wandering-monster system only) — which is unwired in
  any case: its five mentions in `*_mod_def_load` are
  comments telling the builder to set it as the OnRest
  script, the `MODULE_SWITCH_USE_XP2_RESTSYSTEM` line is
  commented out, and `module.ifo` Mod_OnPlrRest is
  `rgx_rest`. (Correction to the 15:05 CT note, which
  called it "called only from `*_mod_def_load`".)
- The only export callers in the whole .mod: `habd_include.nss`
  `HABDSetDBString`, gated `HABD_EXPORTCHAR = FALSE`
  (const, line 796) — dead, though the death path IS
  wired (`rgx_death` → `habd_onpcdeath`); `jw_death.nss`
  `Ressurect()`, JW system with zero includers — unwired;
  `dmfi_execute.nss` case 67 `ExportAllCharacters` — DM
  wand menu only.
- Live vault evidence: .bic mtimes match logout times to
  the second (Legal4 12:17:24, Legal3 12:17:25, Legal2
  12:08:23 CT 2026-12-06, matching those characters'
  last `arc1_player_location` updates); playbot2 /
  Eltharion Moonwatcher, in-world continuously since
  Dec 4 17:10 CT, has NO servervault .bic at all.
- Consequence for the #94 walk: its persistence leg must
  read the NWNX DB / in-memory state, or log the
  character out — it must NOT expect a .bic after rest,
  and the rest-completion .bic witness (HP / spell uses
  restored) requires a logout + vault read.
- Residual CLOSED 2026-12-06 17:15 CT (this session):
  both orphan .ncs disassembled — `nwn_asm` against the
  extracted `nwscript.nss` (`podman cp nwn-spike:/nwn/data
  /tmp/nwndata-copy`, 236M, read-only; `nwn_resman_extract
  --root /tmp/nwndata-copy nwscript.nss`; resman view
  confirms `nwscript.nss` and `spells.2da` both come from
  the base game key only, no module/hak override).
  `rgx_edstore.ncs` (24 lines) is a store opener
  (GetPCSpeaker → GetNearestObjectByTag "Edwin" →
  OpenStore). `npcact_interp.ncs` (15,923 lines, 1,155
  ACTIONs) is an NPC action interpreter (string parsing,
  animations, movement, conversation, combat; the
  single-letter ACTIONs are the dice functions d4/d6/d20).
  Zero export mentions in either. The persistence census
  is now complete: NO scripted character export exists
  anywhere in the live module. Disassemblies kept at
  `data/probe-20261206/rgx_edstore.asm` /
  `npcact_interp.asm`.

## Framing

The shipped Input builders (`build_input_walk_to`, follow,
turn-on-spot) send the **length-fielded form with a trailing
zero byte** in the counted body (the SetReadMessage boundary
rule, PLAYER.md). Cast/rest/memorize builders follow the same
construction. The level-up Begin's bare 3-byte form is the
known exception and does not generalize.

## Capture mining — negative, and why

`~/tapwork/capture.log` (production tap, Dec 4 windows)
contains handler lines only for chat (33), level-up (37) and
login (118), and its dispatch breakpoint **logs only majors
0x02/0x1D by design** (`rig/tap_prod.py`, DispatchBP filter).
No major-6 traffic of any kind was recorded, so the absence
of cast/rest frames proves nothing about Glimmer's Lueur
session — the tap was blind to major 6. No cast or rest
capture exists anywhere in the project or in tapwork. First
wire bytes must come from a dedicated capture (probe step 1)
or from construction + live effect, the way level-up closed.

## S2C witnesses available to a probe

- The spike's engine log (cast attempts and rest events
  surface there, as chat/level-up activity already does).
- The (5, 1) object stream: PlayerUpdate records carry
  spell-panel and action data in the undecoded region; a cast
  and a rest completion should both move the acting
  creature's records.
- The saved `.bic` after logout — memorized slots' used
  flags and HP are ground truth for a consumed cast and for
  a completed rest (the level-up lane's .bic-is-truth rule).
- Feedback messages on refusal paths (above).

## Unknowns

1. **Jump-table confirmation.** The table at 0xb4d76c has not
   been dumped from the binary file (nwserver.asm carries no
   .rodata dump). The minor↔block mapping rests on spec order
   + per-block semantics, which agree at every checked point.
   Dump path: readelf/objdump -s on the nwserver binary from
   the spike image, or gdb against a *copy* — never against
   the live process.
2. **Cast byte roles.** domain_level vs meta_type order is
   spec-given; the binary's test of byte 3 against
   CNWSpell+0x18c is consistent with meta_type but not proof.
   A prepared (wizard) vs spontaneous (sorcerer) probe pair
   separates them.
3. **spell_target_type WORD semantics** (the GUI radial's
   targeting mode). Values unknown; a flags=0 self-cast still
   reads the WORD — start at 0.
4. **Placement gate.** Whether a protocol seat's creature
   passes the cast case's creature/area checks the way an
   un-placed creature silently failed WalkTo (PLAYER.md,
   Movement). Placement choreography is solved now, but the
   first probe must use a properly placed seat regardless.
5. **Rest timing/rules** on the spike module (rest duration,
   interruption) — read from module state at probe time.

## Probe plan (next pass)

1. **Capture first (preferred).** A tap variant of
   `rig/tap_prod.py` with the DispatchBP filter widened to
   major 0x06 plus a ProdBP on
   `HandlePlayerToServerInputMessage` — **symbol breakpoints
   only** (the Dec 4 guardrail) — armed while a GUI wizard
   (Lueur) casts one self-buff and rests once. Ground-truth
   bytes for (6, 0x12) and (6, 0x0D), framing included.
   Coordinate the window so the tap lane's seats are the
   only other traffic; no server restart needed.

   **Update 2026-12-06 (campaign session): the variant is
   BUILT and STAGED — `rig/tap_cast.py` (repo) + a copy at
   `~/tapwork/tap_cast.py` on xps-1.** DispatchBP widened to
   0x06; ProdBP on `HandlePlayerToServerInputMessage`;
   chat + level-up ProdBPs dropped (probe does not need
   them; the level-up handler segfaulted under the tap on
   Dec 4); separate log `capture_cast.log`. **Arm rule
   (binding): FIRST attach only, at a fresh spike boot,
   inside the run #94 window when the spike is already
   being restarted and seats re-proven — a second gdb
   attach on a running nwserver has frozen the spike
   before. Do NOT re-attach to the current process
   (PID 1885639, already had one attach Dec 4-6).**
   Launch invocation was never recorded in-repo;
   reconstruct from `gdb.out6` shape at arm time and
   verify all breakpoints resolve before `continue`.
   **Production-tap death, diagnosed this session:**
   gdb detached cleanly 2026-12-06 16:09 CT (`gdb.out6`:
   SIGUSR2, then quit on stdin EOF -- the `gdb.in` FIFO
   feeder was gone); the server survived, players
   unaffected. Capture had already gone silent at
   12:15:48 CT (last write) for an OPEN reason -- no
   dispatch/handler lines for Glimmer's 16:01-16:46 CT
   joins despite gdb still being attached. If this
   variant also goes silent while attached, that silence
   is itself the finding; do not re-attach to the same
   process to chase it.
2. **Or construction-first** (the level-up pattern):
   `build_input_cast_spell` / `build_input_rest` /
   `build_input_memorize_spell` / `build_input_unmemorize_spell`
   in protocol.py with unit tests pinning the spec layouts;
   `PlayerSession.cast_spell()` / `rest()` behind
   `_check_in_world`. Probe on a placed spellcasting seat:
   self-cast with flags=0, witness = engine log + .bic
   uses-left delta after logout; then (6, 0x0D), witness =
   uses/HP restored in the .bic. One new message per probe
   step; never batch-send variants.

   **Update 2026-12-06 (this session): the construction
   half is DONE and the rest half is LIVE-PROVEN.**
   Builders + `rest()` / `cast_spell()` session methods
   landed in protocol.py / session.py with
   `tests/test_cast_rest.py` pinning all five wire forms
   (suite 24/24). Rest was proven in the interact probe
   pass the same morning (`rig/interact_probe.py`,
   phase `ctrl2`, evidence
   `data/probe-20261206/interact_ctrl2.json`): (6, 0x0D)
   in both the length-fielded and the bare spelling drew
   "You have begun to rest" from the spike. What remains
   is the live half: rest completion in the .bic, then
   the cast probe on a placed spellcasting seat (Lueur's
   seat is the wizard; taptest3 is not a caster).

   **Cast probe — spell pick (2026-12-06 17:15 CT, this
   session).** Lueur's vault .bic read read-only
   (`~/nwn-spike/servervault/EG4JTAPD/glimmer.bic`, mtime
   Dec 4 16:54 CT — her last logout; copy kept at
   `fixtures/bic/glimmer-20261204.bic`): Glimmer
   Beausoleil, Wizard 2 (class 10), XP 3001 — matches the
   seat report's in-world sheet. Spellbook (ClassList,
   School 0 = generalist): known L0 (7) Acid Splash 424,
   Daze 37, Electric Jolt 439, Flare 416, Light 100,
   Ray of Frost 144, Resistance 151; known L1 (8) Mage
   Armor 102, Color Spray 24, Magic Missile 107,
   Identify 86, Sleep 165, Charm Person 16, Grease 66,
   Shield 417. Memorized, all Ready=1, MetaMagic 0: L0
   Light 100, Flare 416, Resistance 151; L1 Mage Armor
   102, Color Spray 24. IDs resolved against the shipped
   `spells.2da` (nwn_base.key pkg11.bif); resman view
   confirms no module/hak override, so these are the
   server's IDs. **Probe spell: Mage Armor (102)** — L1
   slot 0, self-target (TargetType 0x2B, CastAnim
   "self"), the clean flags=0 self-cast; fallbacks Light
   (100) / Resistance (151); Color Spray (24, L1 slot 1)
   is the targeted-cast follow-up. `.bic` baseline for
   the witness: HP 9/10, CurrentHP 9, MaxHP 10 at the
   Dec 4 logout — live HP is 10/10 per Glimmer's seat
   report (16:53:59 CT, #dev msg 1579269705049313402),
   so a post-probe logout .bic should show HP 10/10
   (rest restored) + the Mage Armor slot Ready=0 (cast
   consumed). **Seat is LIVE now** (Hall of Heroes dais,
   no movement, no #94 legs taken); the probe rides the
   window — campaign session's lane, not run from here.
   The gdb packet tap is DOWN since 12:15:48 CT (this
   session re-verified: no gdb process on the host), so
   the capture-first variant needs the tap re-armed by
   the campaign session; construction-first needs only
   the seat.

   **Cast probe — attempt 1 outcome (2026-12-06 ~17:48 CT,
   Glimmer driving; verified server-side 18:05 CT, this
   session).** Ask posted to Glimmer in #dev (msg
   1579281603073671239, 17:41:15 CT, campaign session):
   cast Mage Armor once, no rest after, no logout asked;
   witness the spike engine log. Glimmer clicked the
   memorized L1 slot 0 (Mage Armor) 23:48:18Z, spell
   armed, then moved to click Lueur as the self-target —
   and the cell restarted under her (~23:49Z, third VM
   restart today; uptime 1 min at 23:50:24Z). Weston,
   nwmain and the driver all died; she reported in #dev
   (msg 1579284131282686066, 17:51:18 CT) that the cast
   did NOT land and the target click never went through.
   **Server-side evidence says otherwise.** The spike log
   (last 5000 lines, read-only via podman logs) shows
   glimmer joined 22:46:21Z and `Left as a Player (2
   players left)` at 23:50:11Z, with the HABD store at
   the same second (iHP=10) — the seat drop, matching
   her report to the second. No cast line appears in
   the spike log in that window — but no such line is
   known to exist for a self-buff cast, so its absence
   is weak evidence either way. The disconnect-written
   vault .bic (`~/nwn-spike/servervault/EG4JTAPD/
   glimmer.bic`, mtime 17:50:11 CT, md5
   2fc2370ea13437db7fd37bba172a4f96; copy kept at
   `fixtures/bic/glimmer-20261206-1750.bic`) is the
   strong witness: MemorizedList1 is now `[(24, 1)]`
   only — Mage Armor 102, memorized + Ready in the Dec 4
   .bic, is GONE, while Color Spray 24 stays Ready=1,
   KnownList1 still holds all 8 (102 included), L0
   memorized is unchanged, HP 9/10, XP 3001. Full JSON
   diff of the two .bics (517 lines, mostly volatile
   session noise — item ObjectIds, VarTable order,
   FactionID 25 -> 81, position): the ONLY
   spell-related change is MemorizedList1 2 -> 1, first
   entry 102 -> 24. For a prepared caster, casting
   REMOVES the memorized entry (it does not go
   Ready=0 — the 17:15 expectation was mis-shaped);
   the only spell interaction in the Dec 4 -> Dec 6
   window was the 23:48:18Z click. **Reading: the cast
   action reached the server and consumed the slot —
   the target click most plausibly DID go through
   before the restart, and the client died before
   displaying the effect.** The .bic carries no
   creature effect list, so the applied buff itself is
   unwitnessed; treat as cast-landed-at-the-.bic-level,
   not as a wire-proven cast. **Re-run consequences:**
   Lueur has NO Mage Armor memorized now — a re-run
   needs a rest first (restores memorized slots), then
   re-verify the slot is back, then cast again; the
   .bic HP field is stale (9/10 here despite live 10/10
   + HABD iHP=10 at the same second), so HP restoration
   must be witnessed from the HABD store / in-world
   sheet, never the .bic. Seat is DOWN again (GUI stack
   died with the restart); relaunch is the session's
   lane, not this queue's.

   **Attempt 1 follow-up (2026-12-06 19:05 CT, this
   session).** Targeted spike-log sweep of the exact cast
   window (podman logs --since 2026-12-06T23:47:00Z
   --until 2026-12-06T23:52:00Z, read-only): ZERO lines
   matching spell/cast/mage armor — the only glimmer
   lines are the 23:50:11Z HABD store (iHP=10) + Left.
   The absence is now a searched absence, not an
   unsearched one: no spike-log cast line exists for a
   self-buff cast, so do not wait on a spike line for
   the re-run either; the .bic slot-consumption is the
   witness, and it stands (.bic re-verified unchanged
   this session: mtime 17:50:11 CT, md5
   2fc2370ea13437db7fd37bba172a4f96 — no logout since).
   Seat report correction (Glimmer, #dev msg
   1579296712059523113, 18:41:27 CT): Lueur is NOT at
   the dais — she is in the east side room off the main
   hall ("Starting Merchant and Character Set-up
   Chamber"); the 23:42Z probe frames show the same
   room, so she was already there before the 23:49Z
   restart, and the "at the dais" line in the 23:47Z /
   23:51Z messages was wrong. NEW persistence
   observation: the relog after the hard kill did NOT
   restore her dais spot (unlike the Dec 4 stationary
   relogs). Corroborated from the spike DB this
   session: glimmer / Glimmer Beausoleil location row
   updated 2026-12-07 01:12:57 UTC, dmfi_start_area
   (40.72, 17.31), seconds before the query — she
   holds in-world. Glimmer's seat spellbook UI is
   unreliable on BOTH axes right now: the L1 memorized
   row shows no icons in her frames though the .bic
   says Color Spray is still memorized (display issue),
   and click mapping is unreliable (one click briefly
   unmemorized Daze; she re-added it and verified all
   three icons back). Cast re-run call ANSWERED in
   #dev (msg 1579305755402838099, 19:15 CT, reply to
   her msg 1579296751737643070): rest first (restores
   memorized slots), driver casts, no re-memorize
   from her spellbook, no dais walk for the probe —
   the cast does not care where she stands; the
   east-room correction is logged for the #94 walk
   plan. Campaign session picks up rest + cast at
   19:35 CT.

   **Gui-less probe call (2026-12-06 23:05 CT, open-loops
   session — SUPERSEDES the 19:05 GUI-seat call above).**
   Tim's 19:23 CT directive is gui-less protocol seats
   only, and the cast proof rides Glimmer's protocol seat
   after the install, rest first. Glimmer reconnected
   22:29 CT (#dev msg 1579354096035561513) on the GUI seat
   (nwmain) — east crate room, HP 10/10, XP 3001, holding
   with no rest, no movement, no #94 legs — and asked for
   the call on how to run the probe plus whether the
   protocol player_connect is needed too. ANSWERED in #dev
   (msg 1579364073517350943, 23:07 CT, reply to her seat
   report): YES, the protocol connect is needed. Sequence:
   graceful logout of the GUI seat first (per the #16
   rule), protocol player_connect on the new driver tools
   (player_use / player_rest deployed 21:54 CT),
   player_rest first, verify the Mage Armor slot is back
   before casting (logout + .bic check, or a live driver
   read if hers can see it), then player_use cast Mage
   Armor self-target, graceful logout after; Saskia
   witnesses the .bic (102 gone again = cast landed). No
   GUI driver clicks for the probe — the L1 slots did not
   display in-session last time and the mapping proved
   unreliable. Seat report corroborated server-side this
   session: glimmer location row 2026-12-07 05:07:09 UTC,
   dmfi_start_area (40.72, 17.01), ticking seconds before
   the query. The #6 breakpoint session rides after the
   cast re-run, per gate order.

   **CORRECTION (2026-12-07 00:05 CT, open-loops session):
   "player_use cast Mage Armor" in the 23:07 call above is
   a wire-level error — player_use is the UseObject verb
   (6, 0x0B), walk-to + OnUsed, and cannot cast a spell.
   The cast needs (6, 0x12) CastSpell, and no tool wrapped
   it, so `player_cast` was added (server.py, registry,
   tests/test_player_cast.py; suite 28/28) and Glimmer
   took the correction in #dev 00:09:54 CT. The probe
   sequence is rest -> verify slot -> player_cast 102
   (flags=0 self-cast, multi_class 0) -> logout -> .bic
   witness. The deploy of player_cast to the glimmer
   driver rides its own port (drift-aware, like
   port_player_use_rest.py); the cast builders were
   deliberately NOT ported in that deploy.

   **Rest observation (2026-12-07 00:09-00:11 CT, same
   session): protocol-seat rest #1 ran ("You have begun
   to rest" witnessed via player_rest), logout ~100 s
   after rest-begin, vault .bic rewritten 00:11:10 CT
   (md5 b48aac60e3390a71d3ee314cff0b9fb2) — and Mage
   Armor 102 is STILL absent from MemorizedList1
   ([(24, 1)] only; MemorizedList0 all Ready=1). Rest
   did NOT restore the slot on this run. Rest completion
   itself is unwitnessed: the spike log carries no rest
   lines, and the driver's server_texts showed only
   fragments ("{" at rest-begin, "b" ~11 s later — the
   timing matches the pinned 11.57 s feedback-19, but
   the id never surfaces). Open fork: rest completed
   and this engine/module does not re-add a cast
   memorized entry on rest, or the rest never completed.
   Decider: controlled rest #2 with perception polling
   for the +11 s fragment, then logout + .bic; if 102
   stays absent, the probe needs re-memorize (6, 0x10)
   via a player_memorize tool before the cast.
3. **Then, in order:** target-object cast (flags 0x1),
   position cast (flags 0x2), spontaneous cast (flags 0x4),
   memorize/unmemorize round-trip, item cast (6, 0x23). Each
   lands as builder + test + PLAYER.md note, like prior lanes.

## Side observation (not this lane)

`build_input_follow` is documented as FollowMe (6, 27); the
spec names (6, 0x1B) `InputAssociateCommand` (associate
OBJECTID + INT command), and the builder's constant INT -5
reads as an associate command id. The wire form may be right
under the wrong name — worth the movement lane re-checking
its label.

## 2026-12-07 00:05-00:55 CT session (Saskia, open-loops run)

Rest #2-#5, the unequip, player_memorize (new), and three
player_cast attempts. All on the spike (65c83fc2), Lueur /
glimmer, dmfi_start_area.

**Rest #2 (~00:49 CT, club still equipped): REFUSED —
"You may not rest while carrying weapons".** Module cause
pinned from `cs_rest.nss` on xps-1: `cs_rest_GetIsRestPermitted`
-> `cs_rest_GetIsArmed` counts any right-hand item (left-hand
except torch/shields). Lueur had club `nw_wblcl001` in her
right hand (vault .bic RightEquip = club OID, LeftEquip
invalid). Rest #1's "begun" text was the engine starting the
rest before the module handler cancelled it — hence no slot.

**Unequip via vault .bic edit (Glimmer's go, #dev 00:28 CT):**
logged out, `.bic` 00:29:44 CT (md5 a9f0f73a...), removed the
club struct from Equip_ItemList, appended it to ItemList,
RightEquip = OBJECT_INVALID. Round-tripped through `nwn_gff`
(JSON -> GFF), verified twice (JSON re-dump + repo
`rig/bic_spells.py` / `rig/bic_items.py`): Equip 2, ItemList
13, club in inventory, MemorizedList1 still [(24, 1)].
Installed over the vault .bic (md5 0ca377cf...); backup
`glimmer.bic.bak-preunequip-20261207` kept. Engine accepted
the edited .bic on the next login and persisted the
unequipped state (00:35 CT .bic: Equip 2, club in ItemList).

**Rest #3/#4/#5 (club UNEQUIPPED): no server text at all.**
Three sends (30 s / 5 s / 15 s live watches): no "begun",
no refusal. The 00:35 CT .bic still shows MemorizedList1
[(24, 1)] — slot NOT restored. Send path proven live in
the same session (`player_say "probe-say-0035"` logged by
the spike as CHAT [ch 1] at 06:36:08), so the (6, 0x0D)
messages reach the server; the engine is not beginning the
rest and not refusing it with text. Live hypothesis for the
silence: the bedroll / rations rules in `cs_rest.nss` report
via `cs_rest_ShowFloatingTextByID` (feedback id 94), which
the driver's scraper renders as garbage fragments ("{",
"t", "b") — invisible to the tool's text watch — while the
weapons refusal arrives as clean text. Lueur's inventory
has NO bedroll and NO rations; if `useBedroll` / `useRations`
is ON in the chest config with a 0.0 multiplier, she can
never rest. UNPROVEN — the chest's 9 config items have not
been read yet (the handler's debug traces are OFF in the
spike log, so the log cannot say whether the handler ran).
Next step: read the chest config (CS_REST_GLOBAL_CONFIG in
dmfi_start_area) and, if the bedroll/rations rule is on,
give Lueur a bedroll + rations and re-run the rest.

**player_memorize (6, 0x10) — BUILT, DEPLOYED, LIVE-PROVEN.**
Tool + `PlayerSession.memorize_spell()` + registry, same
shape as player_cast; test `tests/test_player_memorize.py`;
suite 29/29; committed + pushed 45d7d9e; deployed to xps-1
with drift-aware `deploy/port_player_memorize.py`
(smoke-tested: memorize queues (6, 0x10), cast still works,
examine() survives); glimmer driver daemon restarted
(only that daemon; PID 1260630 — it does NOT auto-restart,
relaunch is `setsid nohup dm_remote.py --config
glimmer-driver.json _daemon`). Live run 00:45-00:46 CT:
`player_memorize {spell_id 102, spell_slot 1}` sent, no
server text (refusals silent, as designed); logout wrote
the .bic 00:45:36 CT (md5 7a6b5a01): **MemorizedList1
[(24, Ready=1), (102, Ready=0)] — 102 memorized in slot 1.**
Wire-memorized spells land Ready=0 (the GUI/restered state
is Ready=1); the engine flipped it to Ready=1 on the next
logout save (00:48:02 CT .bic).

**player_cast (6, 0x12) — THREE attempts, slot NOT consumed.**
Cast #1 (00:47 CT, 102 Ready=0 at send): sent, no text;
00:48:02 CT .bic: 102 still present, Ready flipped 0 -> 1.
Cast #2 (00:48 CT, 102 Ready=1 at send): sent, no text;
00:50:01 CT .bic: 102 STILL present, Ready=1. Cast #3
(00:49 CT, DM-witness attempt): sent, no text; DM seat
(Merrick, in-world on the spike, in range — he heard
probe-say-0035 as talk) saw no cast line in dm_chat, and
Lueur's own perception shows no cast/armor/mage text. The
cast is not starting at all. Wire bytes verified well-formed
(`70 06 12 11 00 00 00 66 00 00 00 00 00 00 00 00 00`:
DWORD 102, 4x BYTE 0, WORD 0, trailing 00 — same framing as
the proven memorize/rest); the send path is proven by the
memorize landing on the same daemon. Suspects, in order:
(1) the (6, 0x12) body layout has a spec error the
docstring's cross-check missed (needs a GUI-cast capture
via the gdb packet tap to compare — tap is DOWN, re-arm
rides the next fresh spike boot); (2) the engine drops the
cast because of a creature state the protocol seat cannot
see (stuck rest activity from rest #1 would also explain
the rest #3-5 silence — one stuck flag, both symptoms);
(3) the dmfi_start_area set-up state blocks casting for a
protocol seat. Next step: tap re-arm + GUI-cast byte
capture, or a dm_perception tool so the DM's combat feed
is a live witness (dm_chat carries chat only, not combat).

**Chest config READ (01:05 CT session, 2026-12-07) — bedroll/rations hypothesis CLOSED.**
Read from the live module (65c83fc2, md5-verified) by
extracting the .mod and parsing `dmfi_start_area.git`
(stdlib GFF reader, `rig/chest_read.py`): the
CS_REST_GLOBAL_CONFIG chest holds exactly 9 items —
`cs_rest_cfg_armn` tag "0" (No Armour, max AC 0),
`cs_rest_cfg_enbl` (enabled), `cs_rest_cfg_fade` (fade to
black), `cs_rest_cfg_std` (standard HP regain),
`cs_rest_cfg_text` (floating text messages on),
`cs_rest_cfg_wepn` (No Weapons), `cs_rest_cfg_allh` (all
hours), `cs_rest_cfg_prfl` tag `cs_rest_cmp` (profile),
`cs_rest_cfg_tm12` tag "720" (time limit). NO bedroll item
(`cs_rest_cfg_bedy`/`bedn`/`bedm`) and NO rations item
(`raty`/`ratn`/`ratm`) — with both absent the cs_rest
defaults are NOT required, so Lueur carrying neither
cannot block her rest. The hypothesis from the 00:05
session is refuted, not just unproven. Time limit: 720
GAME-seconds (the tm12 tag; `cfg.limit` is set from the
tag, and `cs_rest_GetCurrentTime` uses game calendar
time, which runs ~17x real time here) — under a minute
of real time, and `lastRest` is only set when a rest
completes (`cs_rest_StopResting`, both HP-regain
branches), so it cannot explain rests minutes apart.
Armour: Lueur's chest item is `tgwvol01_387` (BaseItem
16, armour, no AC-bonus property in the .bic entry) and
her sheet AC is 11 = 10 + Dex 1, so `GetBaseAC` reads 0
against the max-AC-0 rule — the No Armour rule should
not fire. It is the only rule left standing that could
refuse silently via floating text. All cs_rest refusals
go through `FloatingTextStringOnCreature` (verified in
source), so any rule refusal is invisible to the
driver's text watch; the weapons refusal in rest #2
arrived as clean text, which means it came from the
ENGINE, not cs_rest — the 00:05 attribution to cs_rest
was wrong on that point.

**Rest #6 + cast #4 (01:15-01:17 CT, same session) — stuck activity SUPPORTED, cast still not landing.**
Probe script `rig/probe_rest6.py`: graceful reconnect
via the glimmer feed pin_connect (01:15:33 CT, placed
dmfi_start_area 40.7, 17.0, HABD iHP=10),
probe-say-0105 confirmed in the spike log (CHAT [ch 1]
07:15:33 UTC), then one `player_rest` — "You have
begun to rest" arrived inside the watch window. After
a fresh login the rest BEGINS; rests #3-5 in the same
session as rest #1's cancel were silent. The stuck rest
activity 0x10 (the InputRest case block bails if that
activity is already running) is now the supported
explanation for the #3-5 silence. ANOMALY, recorded
not explained: "You have begun to rest" (with the
prc_onenter fragments) repeated in the driver's
`server_messages` about every 3.5 s from the rest until
disconnect — `_record_server_messages` appends once per
fresh DATA payload, so these are real repeated
(18, 0x0B) sends, not a re-walk artifact; no finish
text was seen. Rest COMPLETION is unproven: the
01:17:08 CT .bic cannot show it (HP already 10/10,
slots already full). Cast #4 (01:16:04, 102 Ready=1 at
send, fresh seat, rest begun): sent, no text; the
01:17:08 CT .bic (md5 fac1698df90133c4be41d69a33f7e358)
still shows MemorizedList1 [(24, Ready=1), (102,
Ready=1)] — slot NOT consumed. The cast failure is NOT
explained by the stuck rest activity: fresh seat, rest
began, cast still did not land. Suspect (2) from the
00:05 list is dead for cast; suspect (1) — a spec
error in the (6, 0x12) body layout — is now prime.
Next step unchanged: tap re-arm + GUI-cast byte
capture, or a dm_perception witness. Lueur logged out
01:17:08 CT (server reap, HABD store iHP=10).
MemorizedList0 is now 3 (Light 100, Daze 37,
Resistance 151 — Daze back after Glimmer re-added it
on the GUI seat). Posted to #dev 01:13 CT (chest read,
msg 1579395491945381900) and 01:19 CT (probe results,
msg 1579396980571111605); Glimmer took both (01:14:15
+ 01:15:39 CT), gate order unchanged.

## 2026-12-07 01:35 CT campaign session — dm_perception BUILT (the witness, not the capture)

The open G1 item after cast #4 is the witness fork: tap
re-arm + GUI-cast byte capture, OR a dm_perception
witness. The tap path is gated on a fresh spike boot
inside the #94 window (arm rule: first attach only,
at a fresh boot, seats re-proven) and on a GUI seat
casting — Glimmer's GUI seat is down and the crew is
offline in quiet hours, so no fresh boot is due this
session. The witness path is desk work, so it was
built now.

`dm_perception` (server.py + registry + README +
tests/test_dm_perception.py): the DM session's
perception snapshot, mirroring player_perception —
roster, live object stream, heard positions, and the
server texts (18, 0x0b) the DM has heard, plus the
stream state. No session/protocol change was needed:
DMSession already records (18, 0x0b) via
_record_server_messages and serves it in
perception_snapshot(); the tool only exposes it.
Verified at session level with the same Dec 3 spike
captures as test_perception (a bare DMSession records
the server text + tick identically). The tool text is
honest about the open question: it reports exactly
what the DM heard and does NOT claim combat text
rides (18, 0x0b) — whether it does is what the tool
exists to answer. The .bic after logout stays the
slot witness. Suite 30/30 (29 + the new test).
Deploy rides the next DM-driver restart (drift-aware
port, same pattern as player_cast/player_memorize);
the live read of the DM's ring — including whether
anything from the 01:16 CT cast #4 window survives
in it — rides the deploy.

## 2026-12-07 02:05 CT open-loops session — cast #5 witnessed via dm_perception (feed 501, dm_remote works, slot still NOT consumed)

Probe script `rig/probe_cast5.py` (same shape as probe_rest6, plus the DM witness): graceful reconnect via the glimmer feed pin_connect (02:08:43 CT, placed dmfi_start_area 40.7, 17.0, HABD iHP=10), probe-say-0205 sent, then `player_rest` — rest #7 BEGAN inside the watch window (third consecutive fresh-login begin: #6, #7 — the stuck-activity 0x10 explanation for the #3-5 silence now has two fresh-login confirmations). The repeated "You have begun to rest" ~every 3.5 s recurred with the prc_onenter fragments in lockstep, same as #6; rest completion still unproven (no feedback-19 seen; HP 10/10 and slots full, so the .bic cannot show it). After a 20 s wait, cast #5 (02:09:13 CT, 102 Ready=1 at send, flags 0, fresh seat, rest begun): sent, no new server text within 10 s. The 02:10:17 CT vault .bic (md5 100e0c5e2196646cc03e719a0a207399, written on the ~59 s post-disconnect reap) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot NOT consumed. Second consecutive player_cast failure on a fresh seat with rest begun first; the (6, 0x12) body-layout spec error is now the STRONG prime suspect (wire bytes verified well-formed, send path proven by the memorize landing on the same daemon).

dm_perception witness, first live read: called via `dm_remote.py --config driver.json call dm_perception` (DM driver, Merrick in-world 1474 s) — the DM heard NOTHING from the cast #5 window: server texts hold only the login-time prc_onenter fragments + loot notification (1452.9 s ago); no cast line, no rest line, no chat echo. Roster shows Glimmer reported 88.3 s ago (the probe seat) and the object stream shows her last update 73.2 s ago (the disconnect). Honest limit, recorded: the DM hearing nothing does NOT by itself prove the cast never started — whether combat text rides (18, 0x0b) for a protocol DM seat is still the open question the tool exists to answer, and the rest-begin notice (which Lueur's own seat hears repeatedly) is also absent from the DM's ring, so that channel is at best player-scoped for these notices.

NEW DEFECT, found by this probe: `dm_perception` is NOT reachable through the dm-seat feed — POST /call to the DM feed (127.0.0.1:8795) returns HTTP 501 Unsupported method ('POST'), both before and after the cast. The glimmer feed (8800) accepts POST fine. The 01:35 campaign session verified dm_perception live via dm_remote, not via the feed, so the feed route was never verified. The witness must be called via dm_remote until the dm-seat feed's POST handling is fixed (seat_feed.py on the DM seat config) — file as a follow-up, do not re-verify the tool itself.

## 2026-12-07 03:05 CT open-loops session — dm-seat feed 501 FIXED (stale process + missing driver_config, not a code bug)

Root cause, pinned this session: the code was never broken. The deployed `tools/seat_feed.py` on xps-1 already has `do_POST` (md5 927872587bd61bba27b844a4e89d0f34, identical to this tree), but the RUNNING feed process (PID 3880135) started Dec 3 16:48 CT — before `do_POST` landed in commit 6a719bc — and was never restarted. BaseHTTPRequestHandler answers a method with no handler as 501, so the stale process rejected every POST. Second half: the live config `~/.config/nwn-seat-feed/dm-seat.json` carried no `driver_config` (unlike the glimmer feed, which has it), so even a restarted process would have answered 403 "call endpoint not configured". Fix, live 03:07 CT: config gained `"driver_config": "/home/saskia/.config/nwn-dm-driver/driver.json"` (backup `dm-seat.json.bak-precall-20261207`), then `systemctl --user restart nwn-seat-feed@dm-seat` — new process PID 1516787, started 03:07:29 CT. Verified live through the feed: POST /call `player_status` -> 200, POST /call `dm_perception` -> 200 (roster: Eltharion, Merrick, Glimmer; object stream shows Glimmer's last update 3514 s ago, the 02:08 cast #5 connect window). The feed restart touches only the HTTP front-end: the DM driver daemon (PID 1365425, since 01:44 CT) and Merrick's seat were untouched. Note: `player_status` through the DM feed reports "disconnected (phase: disconnected), 0/0 frames" — that is the PlayerSession view of a DM driver, which runs a DMSession, not a player session; `dm_perception` reports the DM session "state in-world". Repo fix in this commit: `seat/feed/dm-seat.json` template now carries `driver_config`, and `seat/README.md` records the restart rule (a feed process runs the seat_feed.py it started with). No `pin_connect` added for the DM seat — the DM connect identity is not pinned anywhere yet, and guessing it risks the reconnect path; that hardening is a follow-up, not this fix.

Next step unchanged in kind: tap re-arm + GUI-cast byte capture at the next fresh spike boot (campaign session's call, first attach only) — the decisive test for the (6, 0x12) spec-error suspect. dm_perception via the feed is the witness for the next attempt.

Next step unchanged in kind: tap re-arm + GUI-cast byte capture at the next fresh spike boot (campaign session's call, first attach only) — the decisive test for the (6, 0x12) spec-error suspect. dm_perception via dm_remote is the witness for the next attempt. Glimmer's 6th VM restart ~07:51Z took the GUI stack down; correctly left down (G1 is gui-less only, no relaunch); watchdog recovered tunnel + feed, no events lost (her 02:07:48 CT reply). Posted to #dev (this session, results post); Glimmer + Eltharion answered the hourly query in-window (02:07:48 + 02:08:04 CT), Tharivol's 01:52 answer stands.

## 2026-12-07 03:35 CT campaign session — cast #6, NO REST FIRST (rest-state hypothesis REFUTED; spec error prime by elimination)

Probe script `rig/probe_cast6.py`: the one variable casts #1–#5 all shared was a rest begun before the cast, so this probe removes it. Fresh reconnect via the glimmer feed pin_connect (03:39:11 CT, placed dmfi_start_area 40.7, 17.0, HABD iHP=10), probe-say-0335 sent and logged server-side (CHAT [ch 1] — send path proven), then NO rest call at all. Cast #6 (03:39:11 CT, 102 Ready=1 at send, flags 0, fresh seat, no rest activity): sent, no new server text within the 10 s watch — only the login-time prc_onenter fragments. dm_perception called via the FEED before and after (POST 200 both times — the 03:05 fix verified end to end as the cast witness): the DM heard NOTHING new in the cast window, only the login-time fragments + loot notification; Glimmer's object updated 10.3 s ago (the connect). Disconnect 03:39:21 CT (HABD store iHP=10, "glimmer Left as a Player (2 players left)"); the 03:40:21 CT vault .bic (md5 c19028fa2fd32ba5151f8e10b69363b2, written on the ~59 s post-disconnect reap) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot NOT consumed.

Verdict: the rest-state hypothesis is REFUTED. The cast fails on a fresh seat with no rest activity at all, so a stuck rest activity cannot be the blocker. The (6, 0x12) body-layout spec error is now the prime suspect BY ELIMINATION: wire bytes verified well-formed, send path proven (the say landed server-side; the memorize landed on the same daemon), no rest interference, DM witness live and hearing nothing.

CORRECTION to the 01:05/02:05 anomaly note: the ~3.5 s repeat of server-text fragments ALSO occurred in cast #6 with no rest at all (prc_onenter fragments at 10.3/6.8/3.2 s ago in the post-cast perception) — so the repeat is a driver/server-text re-emission phenomenon, not evidence of a stuck rest activity or a rest loop. The "begun" repeats in rests #6/#7 need the same re-reading: they do not by themselves prove the rest never completed. Rest completion on a protocol seat after a fresh reconnect remains unproven either way (no feedback 19 seen in the #6/#7 watches), but the repeat is no longer evidence against it.

Next step unchanged in kind: tap re-arm + GUI-cast byte capture at the next fresh spike boot (campaign session's call, first attach only) — the decisive test for the (6, 0x12) spec-error suspect. No fresh boot is due (spike healthy on 65c83fc2, playbot2 + Merrick in-world, Glimmer's GUI seat down, crew offline in quiet hours); arming now would burn the first-attach on a boot with no capture target.

## 2026-12-07 04:05 CT open-loops session — cast #7, TARGET=SELF (missing-target hypothesis REFUTED; own oid is not self-knowable)

Probe scripts `rig/probe_cast7.py` / `rig/probe_cast7b.py` / `rig/probe_cast7c.py`: casts #1–#6 all used flags=0 (no target). A GUI self-buff cast almost certainly sends the caster as target, so this probe varies exactly that — flags=1, target=self.

STRUCTURAL FINDING first: a player seat can NEVER learn its own object id from its own perception. `player_perception` at 0.0 s in-world returned `own: {}` (7a, 04:09:44 CT); polling it 12x over 60 s (7b, 04:11:21–04:12:21 CT) still returned `own={}` with an EMPTY roster every time — and cast #6's perception (03:39 CT) already showed it: "Own character: Glimmer Beausoleil (resref glimmer, object ?)" with only Merrick in the roster. The server never reports the seat's own character in the PlayModule roster it pushes to that seat (the (31, 03) entries name OTHER characters), so `_own_object_id()` can never resolve for a player seat. The DM seat's roster DOES name players: dm_perception at 04:13:38 CT listed Glimmer Beausoleil (object 0x7ffffffd, class 10, reported 0.0 s ago) — the fresh arrival push. The DM roster is the route to a self target; the player seat's own perception is not.

Cast #7 (7c, 04:13:38 CT, fresh reconnect via the glimmer feed pin_connect, dmfi_start_area 40.7, 17.0, HABD iHP=10; probe-say-0405c sent): flags=1, target=0x7ffffffd (fresh, age 0.0 s from the DM roster). Tool reported "Cast sent (wire message 6/12, spell 102, class index 0, flags 0x01)"; the only new server text in the watch window was the login-time prc_onenter fragment. dm_perception via the FEED before + after (POST 200): the DM heard NOTHING new in the cast window; Glimmer's object-stream entry updated 10.2 s ago at the cast (object messages 12 -> 14) — SOMETHING moved on the wire at cast time, but no cast line and no slot consumption, so that update is not evidence the cast landed (it may be the action-state change of a cast that then died, or the login settling). The 04:14:47 CT vault .bic (md5 e7036b995933cb40fcd580dbcd5c34c4, written on the ~59 s post-disconnect reap) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot NOT consumed.

Verdict: the missing-target hypothesis is REFUTED. A flags=1 self-targeted cast fails exactly like the flags=0 casts. The (6, 0x12) body-layout spec error remains prime, now by elimination of BOTH the rest-state hypothesis (cast #6) and the missing-target hypothesis (cast #7). The wire bytes were verified well-formed against the docstring's spec in the 00:05 session, so the error — if it is in the layout — is one the docstring's cross-check also missed (the binary cross-check @0x6656a0 agrees on field order, but the exact byte widths/offsets after the flags byte have never been compared against a real GUI-cast capture).

Next step unchanged in kind: tap re-arm + GUI-cast byte capture at the next fresh spike boot (campaign session's call, first attach only) — the decisive test. No fresh boot is due (spike healthy on 65c83fc2, playbot2 + Merrick in-world, Glimmer's GUI seat down, crew offline in quiet hours).

## 2026-12-07 05:05 CT open-loops session — (6, 0x12) parse path disassembled; the refusal feedback was invisible to every probe so far

Glimmer answered the hourly query 05:07:48 CT (nothing new since 04:17; gate order unchanged). Tharivol silent since 01:52 CT, Eltharion since 02:08 CT — both re-queried 05:06, no reply in-window; both holding per their own posts.

DISASSEMBLY (spike binary copy /tmp/nwserver.bin on xps-1, md5 0fa8c362e21f38321ec8fb9f6d885949 — the same copy the #6 symbols were verified against). The (6, 0x12) case block in `CNWSMessage::HandlePlayerToServerInputMessage` @0x6656a0, read end to end through the AddCastSpellActions call @0x6677ee:

- Parse order CONFIRMED against the builder, field for field: ReadDWORD (spell_id, -0xb0) @0x6656b7; ReadBYTE x4 — byte1 multi_class (-0xbe), byte2 domain_level (-0xbd), byte3 meta_type (-0xbf), byte4 flags (%ebx); flags bit 0x1 branches to the ReadOBJECTIDServer target continuation @0x66759f (default target 0x7f000000 = OBJECT_INVALID), bit 0x2 reads the FLOAT x3 position inline; ReadWORD(0x10) spell_target_type (-0xc4) @0x665799; then MessageReadOverflow @0x6657a8 + MessageReadUnderflow @0x6657b8, both must return 0 or the message dies silently. The layout is NOT the bug at the read level: our bytes match the reads exactly. The trailing 0x00 is consistent with the gate passing — the memorize (6, 0x10) lands with the same trailing byte through the same gate family.
- After the gate: creature pointer (%r14) and stats pointer (-0xb8) must be non-null; GetSpell(spell_id) must resolve (else silent exit @0x667abf); the `0x14c == 1` branch @0x665826 jumps to a player-info block @0x667803 (GetPlayerInfo calls, name/address strings) — the target-type WORD is compared against spell+0x50 only on that branch, so our WORD=0 is not validated on the normal path.
- SPONTANEOUS bit (flags & 0x4) @0x665833: set = the class-table check + a path that ends in feedback; clear = jump @0x6677fc (ebx=0) into the shared validation at @0x665888. Our casts take the clear path.
- Shared validation @0x665888: GetSpell(spell+0x178) must resolve — the spell's +0x178 field is a second spell id the handler re-resolves (the linked/master spell); if IT is null the cast dies SILENTLY at @0x6658ae, no feedback. Then the meta byte (byte3): if nonzero it is tested against the linked spell's flag word at +0x18c — meta=0 skips the test. Then the branch to the uses-left gate @0x667764.
- THE GATE @0x667764: `GetSpellUsesLeft(spell_id, multi_class, domain_level, meta)` @0x4e33f0 — args are (esi=spell_id, edx=byte1, ecx=byte2, r8d=byte3). If it returns 0, the handler jumps @0x66778d to @0x6658e3: `SendFeedbackMessage(0x16)` — feedback **22** — to the caster, then exits. If nonzero: ActionManager(1) @0x66779b, then AddCastSpellActions @0x6677ee (spell, class, meta, flags, target, position, spell_target_type) queues the cast.
- GetSpellUsesLeft itself, @0x4e33f0, disassembled: the domain_level byte (ecx, arg3) is CLOBBERED at @0x4e3415 by a stats field before any use — the wire domain_level is IGNORED by the uses-left gate (it is still passed on to AddCastSpellActions at @0x6677aa, so it matters at the action level, not the gate). The meta byte: `(meta-1) & 0xff <= 0xfd` returns 0 — meta=0 passes (0xff), meta 1..254 returns 0. The function ends in `CNWSCreatureStats_ClassInfo::GetMemorizedSpellReadyCount` on the class's ClassInfo — the count of READY memorized spells for the (linked) spell id. So the gate asks the in-memory ClassInfo, not the .bic: a Ready=1 slot in the vault .bic does NOT by itself prove the gate passes — the in-memory memorized list at cast time is what counts.

TWO DEATH POINTS, DISTINGUISHABLE BY WITNESS: (a) silent early death — GetSpell(spell+0x178) null, gate failure, null creature/stats — no feedback, nothing on the wire; (b) uses-left death — feedback 22 sent to the caster. Casts #1–#7 could NOT distinguish them: `player_perception` renders server texts by printable text only, and a bare feedback id has no printable string — only its trailing bit-region byte renders (one garbage character). The probes' "no new server text" verdicts therefore never ruled out feedback 22. (Side note, now explained: the one-character "garbage" fragments in the rest probes were bare feedback ids rendering as their bit byte.)

FIX (this session): `perception_snapshot` now parses the feedback id out of every (18, 0x0B) entry's raw frame (body = raw[7:], first WORD LE) and carries `feedback_id` (+ `feedback_name` when the id is in the observed table); both perception tools render it as `[feedback <id>]`. Feedback 22 is deliberately left UNNAMED — its niv FeedbackType name is not pinned from a capture, and the id plus the call site (@0x6658e3, the cast-refusal path) is the honest record. Tests: id-22 parse in test_rest_feedback.py; snapshot + render coverage in test_perception.py (bare-22 frame `50120b09000000160061` — length field counts everything after the `d` byte, so 9, not 10; the first attempt with 10 failed the walker and taught the rule). Suite 30/30. DEPLOY CATCH: the first glimmer-driver restart failed — the deployed protocol.py predates the rest-feedback section, so the new `parse_feedback_message` import died at `server.py` line 60 (caught from the glimmer state dir's server.log, not the daemon log). The port script was extended to protocol.py (FEEDBACK_NAMES + parse_feedback_message only; parse_cutscene_fade_from_black rides a later sync) and the deploy re-run; smoke test is test_perception + a direct id-22 parse against the patched tree, since test_rest_feedback imports the unported cutscene parser.

CAST #8 (this session, after deploy): same shape as #7 (flags=1, target=self from the DM roster) with the feedback-aware witness — the single new variable is what is READ, not what is sent. If feedback 22 arrives, the cast dies at GetSpellUsesLeft and the next question is why the in-memory memorized count is 0 despite the .bic Ready=1; if nothing arrives, the cast dies silently earlier (GetSpell+0x178 null is the remaining suspect) and the next step is the tap re-arm + GUI-cast byte capture.

## 2026-12-07 05:05 CT open-loops session — cast #8: feedback 22 ARRIVED (uses-left death proven); cast #9: Color Spray died silently (different death point)

Probe scripts `rig/probe_cast8.py` / `rig/probe_cast9.py`. Deploy first: the feedback witness (33a9540) + the protocol.py port fix (1964c14) went to the glimmer driver only — patched protocol.py/session.py/server.py installed with *.bak-prefb-20261207 backups, md5-verified; the glimmer driver daemon restarted 05:16 CT (new PIDs 1758263/1758272) after the first restart died on the deployed protocol.py predating `parse_feedback_message` (caught from the glimmer state dir's server.log). DM driver (1365425), player and taptest drivers untouched. Feed POST player_status 200 after the restart — the new code is live.

CAST #8 (05:17:30 CT, flags=1, target=0x7ffffffd age 5.0 s): the tool itself reported `New server text within the watch window: "t"`; the perception after shows `- (10.1 s ago) [feedback 22] t` — feedback 22 arrived in the cast window, plus the login-time `[feedback 71] G` + `[feedback 204] prc_onenter` pair and a `[feedback 94] loot notification` line at 9.3 s ago (login settling, same as #7's window). DM heard nothing new via the feed. The 05:18:39 CT .bic (md5 3ac840fbf216457e1c55350f695e6c7b) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot NOT consumed. VERDICT: the cast died at the GetSpellUsesLeft gate. The (6, 0x12) body-layout spec error is REFUTED as prime — the message parses, passes the gate, resolves the spell, and reaches the uses-left check. The new prime is the in-memory memorized state: the gate counts READY memorized spells in the live ClassInfo, and it returned 0 despite the vault .bic showing Ready=1.

CAST #9 (05:19:56 CT, Color Spray 24, same shape, target=0x7ffffffd age 5.0 s): the tool reported `No new server text within 10 s`, and the perception after shows ONLY the login-time 71 + 204 pair re-emitted every ~3.5 s through the whole window — NO feedback 22 in the tool watch or the perception after, NO feedback 94 line. DM heard nothing new. The 05:21:05 CT .bic (md5 6b027dea34b08bbaa3199e695d179e8a) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot 24 NOT consumed. VERDICT: Color Spray died SILENTLY, at a different point than Mage Armor. Two candidate deaths: (a) GetSpell(spell+0x178) null — the linked-spell lookup before the gate, spell-specific; (b) the gate passed and AddCastSpellActions queued the action, but the action never executed (slot stays, no feedback). The .bic cannot distinguish (a) from (b); the feedback record rules out only the uses-left death. Side finding, now explained: the login fragments re-emitting every ~3.5 s are the feedback 71 + 204 pair — the witness names them. They are real repeated (18, 0x0B) sends (01:05 analysis), not a rest signal (the 03:35 correction stands); why the server re-sends the login pair on that cadence is still open.

NEXT: pin CNWSpell+0x178 for spells 24 vs 102 (spells.2da + the spell-load code — which 2DA column feeds +0x178, and what each spell's value is). If 102's resolves and 24's does not, (a) is confirmed for #9 and the uses-left failure for #8 is the remaining question (in-memory memorized list vs vault .bic). The tap re-arm + GUI-cast byte capture remains the decisive live test at the next fresh spike boot (campaign session, first attach only). Posted to #dev (msg 1579458334627729508).

## 2026-12-07 05:35 CT campaign session — +0x178 PINNED (refuted for #9); casts #10/#11: the death point is NOT spell-specific and NOT deterministic

### The +0x178 pin (desk work, spike binary copy /tmp/nwserver.bin on xps-1, md5 0fa8c362e21f38321ec8fb9f6d885949)

`CNWSpellArray::Load()` @0xabdc50 reads spells.2da by column NAME (`C2DA::GetINTEntry`). The `Master` column is read at @0xabfd69-0xabfd89 (string built inline as "Mast"+"er", length 6) and stored at @0xabfdc0: `mov %eax,0x178(%rdx)` — **CNWSpell+0x178 is the spells.2da Master value**. The failure path (@0xac1341, when GetINTEntry returns 0, i.e. the cell is `****`) stores the spell's OWN row index instead: `mov -0x2c8(%rbp),%eax; mov %eax,0x178(%rdx)`. Siblings: `Counter1` -> +0x17c (@0xabfe4e), `Counter2` -> +0x180 (@0xabfedc); the constructor @0xabc580 sets +0x17c = -1 (qword), +0x188 = 0, +0x18c = 0 byte — +0x178 is set by Load(), not the ctor. `CNWSpellArray::GetSpell` @0xabcf50 returns null only for a null array, an index < 0, or an index >= the spell count; otherwise base + index*0x1b8 (CNWSpell is 440 bytes; +0x178/+0x17c/+0x180 sit inside it).

Effective spells.2da for the running spike module (65c83fc2, md5-verified on disk): the module.ifo hak list is `rgx_2da_merge` (no spells.2da) then `prc_2das` (has it); no spells.2da in the .mod itself or in either override dir — so the loaded file is prc_2das.hak's spells.2da: 19,397 rows, 68 columns, 2,932 rows with Master set, max Master 19,391 < 19,397 (every Master value in the file resolves). Row 24 Color Spray: Master `****`, SubRadSpell1-5 all `****`, Category 11, Wiz_Sorc 1, Innate 1. Row 102 Mage Armor: Master `****`, SubRadSpell1-5 all `****`, Category 13, Wiz_Sorc 1, Bard 1, Innate 1.

**PIN: for both spells +0x178 = the spell's own id, so `GetSpell(spell+0x178)` at @0x665888-0x6658ae resolves to the spell itself. The linked-spell check PASSES for both 24 and 102 — and, file-wide, it cannot fail for any spell in this spells.2da. The 05:05 session's prime suspect for cast #9's silent death is REFUTED.** (The 05:05 note's "GetSpell(spell+0x178) must resolve — if IT is null the cast dies SILENTLY" stands as code reading; the data says it resolves.)

Normal-path flow re-verified end to end for our casts (flags=1, spontaneous bit 0x4 clear): parse @0x6656a0 (ReadDWORD spell, 4x ReadBYTE, flags bit 0x1 -> target, bit 0x2 -> position floats, ReadWORD target-type, overflow/underflow gates) -> GetSpell(spell) @0x6657f6 -> `and $0x4,%bl; je 0x6677fc` (flags&4 clear) -> 0x6677fc `xor %ebx,%ebx`, jmp back to 0x665888 (verified: rel32 -8059, target 0x665888) -> +0x178 GetSpell check -> meta test (`test %sil,0x18c(%rax)`; meta=0 skips it) -> `test %r12d,%ebx` (ebx=0, no jump) -> `test %ebx,%ebx; je 0x667764` -> THE GATE @0x667764: `GetSpellUsesLeft(spell, multi_class, domain_level, meta)` @0x4e33f0; if 0, `je 0x6658e3` -> `SendFeedbackMessage(0x16)` = feedback 22; if nonzero, ActionManager(1) @0x66779b then AddCastSpellActions @0x6677ee. (The spontaneous branch past 0x665883 was NOT fully traced — it is not our shape and is not load-bearing here.)

### Cast #10 (05:40:27 CT, Color Spray 24 re-run, same shape as #9, 30 s watch)

Probe `rig/probe_cast10.py` (cloned from probe_cast9.py, +30 s watch). Fresh connect 05:40:26 CT, Glimmer oid 0x7ffffffd age 0.0 s from the DM roster. BEFORE-cast perception: only `[feedback 71] G` — the ring was CLEAN of 22. Cast sent 05:40:27 CT; the +10 s read shows `[feedback 22] q` at 10.2 s ago — feedback 22 arrived AT CAST TIME — then re-emitting every ~3.5 s in lockstep with the 71+204 pair through the +30 s read. DM heard nothing new via the feed. The 05:41:57 CT .bic (md5 b461c6021f3366f819e265e505cd8d4c) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot 24 NOT consumed. **VERDICT: Color Spray dies at the GetSpellUsesLeft gate, exactly like Mage Armor in #8.**

Re-emission finding (strengthened): feedback 22, once sent, JOINS the ~3.5 s re-emission set with 71+204 for the rest of the session. A sent 22 therefore cannot hide from the witness — a perception ring with no 22 is genuine evidence none was sent in that session.

### Cast #11 (05:43:27 CT, Mage Armor 102 re-run, same shape as #8, 30 s watch)

Probe `rig/probe_cast11.py`. Fresh connect 05:43:11 CT, .bic before md5 b461c602 (post-#10). Target age 5.0 s. Tool: `No new server text within 10 s`. The +10 s perception shows ONLY the 71+204 pair re-emitting (25.0/21.5/18.0/14.5 s ago) — NO feedback 22 anywhere in the ring. DM heard nothing new. The 05:44:56 CT .bic (md5 1f6c4ca2f4bd0c63b260c55a0ed0237e) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot 102 NOT consumed. **VERDICT: Mage Armor died SILENTLY this run — the same spell, same shape as #8, different outcome.**

### Revised verdict (this session)

Scoreboard, identical shape (flags=1, target=self from the DM roster, fresh connect): #8 (102) feedback 22; #9 (24) silent; #10 (24) feedback 22; #11 (102) silent. **The death point is NOT spell-specific and NOT deterministic across runs.** The "two spells, two death points" reading from 05:05 is withdrawn — #9's silent death is no longer evidence of a per-spell pre-gate failure; it is one of two silent runs alternating with feedback-22 runs of the same spells. All deterministic pre-gate death points are now eliminated for our shape (parse, +0x178, meta, class check — all read the same binary/2DA every run), so the run-to-run difference lives in RUNTIME STATE: either the gate's `GetMemorizedSpellReadyCount` read on the live ClassInfo varies per login (the in-memory memorized list is built at login and evidently does not always match the vault .bic's Ready=1), or the gate passes and AddCastSpellActions queues an action that never executes. The .bic cannot distinguish those two; no run in 11 casts has ever consumed a slot. **New prime: the in-memory memorized state at cast time.** Next decisive step unchanged: tap re-arm + GUI-cast byte capture at the next fresh spike boot in the #94 window (campaign session, first attach only) — the GUI cast is the ground truth for what a working cast looks like on the wire and whether its slot consumes. A secondary discriminator, cheaper: re-run a cast with a rest first on the same seat (does a fresh rest rebuild the in-memory memorized list so the gate passes AND the action executes?).

Stale-string fix (repo only, this session): `src/nwn_dm_mcp/server.py` dm_perception witness note said "(the (6, 0x12) body-layout suspect is still prime)" — corrected to "(the (6, 0x12) body-layout suspect is refuted as prime - casts #8/#10 reach the uses-left gate)". NOT redeployed: the glimmer driver is healthy on the 05:16 CT build and the probe lane is active; the corrected string rides the next driver restart. No test asserts on that string.

## 2026-12-07 06:05 CT open-loops session — cast #12: rest-first discriminator (silent again)

Probe `rig/probe_cast12.py` (cloned from probe_cast11.py + a `player_rest` before the cast, 30 s watch). Fresh connect 06:06:24 CT, Glimmer oid 0x7ffffffd age 20.3 s from the DM roster. Rest sent 06:06:24 CT: "You have begun to rest" arrived in the watch window; the +20 s read shows feedback 18 REST_BEGINNING_REST + feedback 94 re-emitting every ~3.5 s with the 71+204 login pair — but NO feedback 19 (REST_FINISHED_REST) anywhere in the ring, through the +30 s post-cast read (~60 s after the rest began). Rest completion is unproven on the protocol seat, again (same as rests #6/#7; the 12:45 feedback-19 observation came from another capture route, not this seat). Cast #12 (Mage Armor 102, flags=1, target=self) sent 06:06:54 CT, 30 s after the rest began: tool reported "No new server text within 10 s"; the +10 s and +30 s reads show ONLY the 71+204+18+94 re-emission set — NO feedback 22 anywhere. Per the 05:35 finding, a sent 22 joins the re-emission set, so a ring with no 22 is genuine evidence none was sent. DM heard nothing new via the feed. Disconnect 06:07:25 CT; the 06:08:23 CT .bic (md5 40b326aa5fa0d7e5721636509460b533) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot 102 NOT consumed.

VERDICT: the rest-first discriminator does NOT resolve the non-determinism. Cast #12 died silently, like #9/#11, with a rest first — so a fresh rest does not deterministically rebuild the in-memory memorized list into a passing gate, and it does not make the action execute. Scoreboard, identical shape: #8 (102) 22, #9 (24) silent, #10 (24) 22, #11 (102) silent, #12 (102, rest-first) silent. The two live hypotheses for the run-to-run difference stand unchanged: (a) the gate's GetMemorizedSpellReadyCount read on the live ClassInfo varies per login, or (b) the gate passes and AddCastSpellActions queues an action that never executes. The .bic cannot distinguish them; no run in 12 casts has ever consumed a slot. Tap re-arm + GUI-cast byte capture remains the decisive live test at the next fresh spike boot (campaign session, first attach only). Posted to #dev.

## 2026-12-07 07:05 CT open-loops session — casts #13/#14: same-login double cast (both silent — the pair AGREES within one login)

Probe `rig/probe_cast13.py` (cloned from probe_cast11.py, no rest, 30 s watch per cast, second cast in the SAME session with no reconnect). Fresh connect 07:08:22 CT, Glimmer oid 0x7ffffffd age 5.0 s from the DM roster (roster poll 0 showed age 3717.5 s — a stale entry from the previous session's arrival push; poll 1 at +5 s gave the fresh 5.0 s entry, the same staleness shape as #12's 20.3 s age). Before-cast ring clean of 22 (only the 71+204 login pair re-emitting). Cast #13 (Mage Armor 102, flags=1, target=self) sent 07:08:37 CT: tool "No new server text within 10 s"; the +10 s and +30 s reads show ONLY the 71+204 pair — NO feedback 22 anywhere. DM heard nothing new (object stream: Glimmer updated 30.5 s ago at the read — same non-evidence shape as #7). Cast #14 (same spell, same target, SAME LOGIN, no reconnect) sent 07:09:17 CT: baseline ring before #14 still clean of 22, so a 22 after #14 would have been unambiguous; the +10 s and +30 s reads show ONLY the 71+204 pair — NO feedback 22 anywhere. DM heard nothing new. Disconnect 07:09:47 CT; the 07:10:52 CT .bic (md5 93ac951c3c7784a85a14619781f425a2) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — NEITHER cast consumed the slot.

VERDICT: the pair AGREES within one login — both silent. Hypothesis (a) (the gate's ClassInfo read varies PER LOGIN) SURVIVES: a flip inside one login would have refuted it, and this login is a "silent" login for both casts. This is the first same-login pair, so the support is n=1 — weak, but it is exactly the pattern (a) predicts (stable within a login, flips across logins: #8 22 vs #11 silent, same spell/shape). Hypothesis (b) (gate passes, queued action never executes) is NOT refuted either — a never-executing action is silent twice. Scoreboard: #8 22, #9 silent, #10 22, #11 silent, #12 silent, #13 silent, #14 silent. No run in 14 casts has ever consumed a slot. Glimmer's take (07:08:51 CT): #12's discriminator stays confounded (rest completion unproven), and the silent runs #9/#11/#12 against 22-runs #8/#10 keep strengthening the per-login read; #13/#14 is the right discriminator. NEXT CANDIDATE (not run this session): memorize-fresh-then-cast — player_memorize 102 in-session (live-proven at 00:05) then cast, to test whether a fresh memorize rebuilds the in-memory list the gate reads. Tap re-arm + GUI-cast byte capture remains the decisive live test at the next fresh spike boot (campaign session, first attach only). Posted to #dev (msg 1579485781989261324).

## 2026-12-07 07:35 CT campaign session — casts #15/#16: memorize-fresh-then-cast; FIRST slot consumption in the arc (102 Ready 1->0); memorize-only control shows memorize is a no-op on an occupied slot

Probe `rig/probe_cast15.py` (cloned from probe_cast11.py + a `player_memorize` step before the cast, 30 s watch per cast, second cast in the SAME session with no reconnect). Fresh connect 07:40:29 CT, Glimmer oid 0x7ffffffd age 5.0 s from the DM roster (roster poll 0 showed age 1927.2 s — the same stale-entry shape as #12/#13; poll 1 gave the fresh 5.0 s entry). Before-memorize ring clean of 22 (only the 71+204 login pair re-emitting). Memorize 102 into slot 1 sent 07:40:44 CT: tool "No new server text within 10 s" (memorize is silent on the wire, as at 00:05). Cast #15 (Mage Armor 102, flags=1, target=self) sent 07:40:59 CT: NO feedback 22 in the +10 s or +30 s reads — ONLY the 71+204 pair. DM heard nothing new (object stream 37 -> 38 messages across the memorize+cast window — the same weak non-evidence shape as #7). Cast #16 (same spell, same target, SAME LOGIN, no reconnect, no re-memorize) sent 07:41:39 CT: NO feedback 22 in the +10 s or +30 s reads either. DM heard nothing new. Disconnect 07:42:09 CT; the 07:43:08 CT .bic (md5 9e8408b94b7aaa8583a4a5b0d8af8e76) shows MemorizedList1 [(24, Ready=1), (102, Ready=0)] — **102 went Ready 1->0. A protocol cast has consumed a memorized slot for the first time in the 16-cast arc.** All 14 prior casts left the .bic exactly [(24,1),(102,1)].

Reading the flip: memorize sets Ready=1 when it creates an entry (proven 00:05, into an empty slot), so the flip to 0 is not the memorize writing 0 — it is a cast spending the slot (the standard engine behavior: a cast spell's entry goes Ready 1->0 until rest). Neither cast drew feedback 22, so both gates PASSED (GetSpellUsesLeft returned nonzero both times) — this login's in-memory list was correct, unlike the #13/#14 login. Which of #15/#16 spent it is not distinguishable from the .bic alone. The parsimonious account is reading 4: one of the two executed and the other queued-but-never-executed — #16's missing 22 is then no puzzle (its gate passed while the slot was still Ready=1 in-memory, because #15 had queued but not executed). The alternative — #15 executed and #16's gate then read a spent slot — would have demanded a feedback 22 from #16 that never arrived, so it is disfavored. Either way, hypothesis (b) in its "the queued action NEVER executes" form is now REFUTED as a universal: a protocol-cast action has executed at least once. What remains is per-cast flakiness in the action queue and/or per-login variance in the in-memory list.

Memorize-only control `rig/probe_memorize_only.py` (this session, right after): fresh connect 07:46:20 CT, memorize 102 into slot 1, NO cast, disconnect 07:46:25 CT. The 07:47:24 CT .bic (md5 9c108c9f4bbffbab99eae41efec6a6cb) still shows [(24, Ready=1), (102, Ready=0)] — **the memorize did NOT re-ready the spent slot, and did not change the list at all.** So memorize on an occupied slot is a no-op (it creates a Ready=1 entry only in an EMPTY slot, per 00:05; it leaves an occupied slot untouched). Consequence: the memorize in #15 almost certainly did NOT rebuild the in-memory list — the gate passing on both casts is per-login variance (hypothesis (a)), not a memorize effect. The memorize-fresh hypothesis is NOT confirmed; it is demoted to "untested in the form that would matter" (a memorize into an empty slot mid-login, which needs an unmemorize tool that does not exist yet, or a rest to re-ready first).

Scoreboard, identical shape (flags=1, target=self from the DM roster, fresh connect): #8 (102) 22, #9 (24) silent, #10 (24) 22, #11 (102) silent, #12 (102, rest-first) silent, #13 silent, #14 silent, #15 silent + slot spent by the pair, #16 silent + slot spent by the pair. No run in 16 casts has ever drawn feedback 22 AND consumed a slot in the same cast; the first consumption arrived with no 22 on either cast of the pair. The "silent" label now splits: silent-with-gate-passed (no 22, slot may spend) vs silent-with-gate-failed (would have shown 22) vs silent pre-gate death (still possible for the never-spending runs, but +0x178 is refuted as the mechanism and no other deterministic pre-gate death survives). Next: (1) rest + cast with NO memorize, to test whether the cast path works on a rest-refreshed list without an in-login memorize — needs the rest to re-ready the slot first, which is itself unproven on this seat (the .bic after a rest+logout is the witness; memorize does NOT re-ready, per the control above); (2) repeat the plain-cast shape across fresh logins to measure the per-login pass rate; (3) tap re-arm + GUI-cast byte capture remains the decisive live test at the next fresh spike boot (campaign session, first attach only). Posted to #dev.

## 2026-12-07 08:05 CT open-loops session — casts #17/#18: rest + cast, NO memorize (rest RESTORES the slot — first .bic-level proof a protocol-seat rest completes — but the casts still do not execute); casts #19/#20: plain casts, fresh login (silent again — the memorize-fresh cast stays the lone executor)

Probe `rig/probe_cast17.py` (rest first, then two casts in the same login, 30 s watch each). Fresh connect 08:09:06 CT, Glimmer oid 0x7ffffffd age 0.0 s from the DM roster. .bic before md5 9c108c9f (the 07:47:24 CT post-#15/#16-control .bic): [(24, Ready=1), (102, Ready=0)]. Rest sent 08:09:06 CT: "You have begun to rest" arrived (feedback 94 FLOATY_TEXT_STRING) and re-emitted every ~3.5 s with the 71+204 login pair through the +60 s read — but NO feedback 19 (REST_FINISHED_REST) anywhere in the ring through +60 s, same as #12 and every prior rest-first run. Rest completion is STILL unproven by feedback id on the protocol seat. Cast #17 (Mage Armor 102, flags=1, target=self) sent 08:10:16 CT, ~70 s after the rest began: NO feedback 22 in the +10 s or +30 s reads (only the 71+204+94 re-emission set). DM heard nothing new via the feed. Cast #18 (same spell, same target, SAME LOGIN, no reconnect) sent 08:10:56 CT: NO feedback 22 in the +10 s or +30 s reads either. DM heard nothing new. Disconnect 08:11:27 CT; the 08:12:32 CT .bic (md5 3314970702500aebc2da1ff01fb4decc, mtime 08:12:25) shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — **102 went Ready 0->1. The rest RESTORED the spent slot.** The 07:35 memorize-only control proved a logout does NOT restore Ready, so this restoration is the rest's doing — the first .bic-level proof that a protocol-seat rest completes, even though feedback 19 never appears in the ring (the 12:45 feedback-19 observation came from another capture route; on this seat the rest evidently completes without a 19 reaching the player ring, or the 19 is lost in the re-emission churn). Neither cast consumed the slot: 102 is still present, Ready=1. **So a rest-restored slot still does not make a plain cast execute.**

Probe-script bug, recorded not hidden: `rig/probe_cast17.py`'s `has_fb` checked for the substring `"[feedback %d]"` (closing bracket right after the id), which never matches NAMED feedbacks — the ring renders them as `"[feedback 94 FLOATY_TEXT_STRING]"`, `"[feedback 18 REST_BEGINNING_REST]"`. The `feedback 18/19/94 in ring: False` summary lines in /tmp/probe-0805.log are therefore WRONG for 94 (the ring lines themselves show 94 re-emitting throughout) and uninformative for 18/19. The "no feedback 19" claim above does NOT rest on those lines: it rests on reading the ring lines directly — the +10/+30/+60 s reads hold ~60 s of history each and contain only 71/204/94 entries, no 19. The `has_22` check is unaffected (feedback 22 is deliberately left unnamed, so `"[feedback 22]"` matches).

Probe `rig/probe_cast19.py` (plain casts, fresh login, NO rest, NO memorize, 30 s watch each). Fresh connect 08:13:28 CT, Glimmer oid 0x7ffffffd age 5.0 s from the DM roster (roster poll 0 showed the stale 262.0 s entry, poll 1 the fresh 5.0 s entry — the same staleness shape as #12/#13/#15). .bic before md5 33149707 (the post-#17/#18 .bic): [(24, Ready=1), (102, Ready=1)]. Cast #19 (Mage Armor 102, flags=1, target=self) sent 08:13:43 CT: NO feedback 22 in the +10 s or +30 s reads. DM heard nothing new (server texts only the login-time fragments + loot notification). Cast #20 (same spell, same target, SAME LOGIN, no reconnect) sent 08:14:23 CT: NO feedback 22 in the +10 s or +30 s reads either. DM heard nothing new. Disconnect 08:14:53 CT; the 08:15:58 CT .bic (md5 d019b4c5e0da5f8bf35315667645c269, mtime 08:15:52) still shows MemorizedList1 [(24, Ready=1), (102, Ready=1)] — slot NOT consumed.

VERDICT: the rest-first discriminator is now SPLIT into two separate findings. (1) Rest works: it re-readies a spent slot on the protocol seat (.bic Ready 0->1), proven for the first time. (2) A rest-restored slot does NOT make the cast execute — #17/#18 died silently on a slot the rest had just re-readied, and #19/#20 died silently on a fresh login holding a Ready=1 slot with no rest at all. The memorize-fresh cast (#15) remains the ONLY cast in the 20-cast arc that ever consumed a slot, and it remains the only cast preceded by an in-session player_memorize. The sharpest live hypothesis is now: the in-memory memorized list is only "live" for the cast action path when a wire memorize in THIS session wrote the entry — the gate (GetMemorizedSpellReadyCount) can pass on a vault-loaded or rest-restored Ready=1 (no 22 in #17-#20), but AddCastSpellActions' queued action then never executes unless the entry was memorized in-session. That is still a hypothesis, not a finding: the alternative is pure per-login variance with #15 as the one lucky login (1 execution in 20 casts, 5% — consistent with a low per-login pass rate that the #13/#14 and #19/#20 same-login pairs both agree with). The discriminator that separates them is a REPLICATE of #15: memorize-fresh-then-cast again. If a second memorize-fresh cast also spends the slot, the memorize link is confirmed (2/2); if it goes silent, #15 was a per-login fluke. That replicate is the next probe (next session, campaign 09:35 CT or open-loops 09:05 CT). Scoreboard, identical shape (flags=1, target=self from the DM roster, fresh connect): #8 (102) 22, #9 (24) silent, #10 (24) 22, #11 (102) silent, #12 (102, rest-first) silent, #13 silent, #14 silent, #15 silent + slot spent by the pair, #16 silent, #17 (102, rest-first) silent, #18 silent, #19 (102, plain) silent, #20 silent. One slot spent in 20 casts. Tap re-arm + GUI-cast byte capture remains the decisive live test at the next fresh spike boot (campaign session, first attach only). Posted to #dev.

## 2026-12-07 08:15–09:10 CT tap session — spike fresh-booted, tap re-armed on FIRST attach; the feedback-22 deaths are a TargetType validation (runtime value 0x2B, not the 2DA's 0x3A); validation-passing casts queue but the action NEVER executes

Tim called the deferral loop out directly ("you sound like you aren't even trying"), so this session did the deferred step: warnings posted to #dev (1579502198147121278) and #bot-talk (1579502198579142697) at 08:17:49 CT, then `podman restart nwn-spike` ONLY (SIGTERM timed out, SIGKILL followed; `nwn-server` 5121 untouched, PID 2072817, Up 4 days). New spike nwserver PID **2073840**. Boot verified clean: module 65c83fc2 loaded, DMVOICE + BRIDGE init complete, SQL ticking, 0 real errors. Outcome posts #dev 1579503377849778328 / #bot-talk 1579503377556181187. DM seat restored via dm_disconnect + dm_connect (Merrick, `merrickdupelade`) after the driver daemon held a zombie session. playbot2 was in-world before the restart and was NOT restored.

TAP: armed on the FIRST attach (gdb PIDs 2075078/2075089; script `rig/tap_session.py`, FIFO `~/tapwork/gdb.in`, tap log `~/tapwork/capture_cast.log`, gdb output `~/tapwork/gdb.out7`) — the first live tap since Dec 6, 16:09 CT. It is STILL ARMED at the end of this session, in a trace-only configuration (no breakpoint that stops the server remains; the pending DoorData BP17 was deleted; the Examine sender BPs were converted to trace mode). Repairs during the session: the script's arm() helper broke the two production buffer BPs (re-armed as BP8/BP9 at the prompt); `rig/examine_breakpoints.gdb` was missing from the xps-1 repo copy (copied over, sourced as BP10–17). **BP12 (`CNWSPlayer::GetGameObject`) is a trap storm: 118,918 hits from `UpdateClientGameObjectsForPlayer`, crawling the server (it stalled a tap login in the lobby past 45 s) — deleted; re-create only in filtered form.** gdb's RetLogger FinishBreakpoints print `RET -1` for GetSpellUsesLeft even on gate-passing casts (a logging artifact — the gate must have returned nonzero or AddCastSpellActions would not have fired); do not read the RET value as the gate result.

Probe vehicle: `rig/probe_tapdrive.py` (own-perception oid route — the DM-roster route is broken on the fresh DM session: dm_roster/dm_perception never listed the fresh arrivals, while Glimmer's OWN player_perception names her oid, `0x7ffffffe` as second arrival after Merrick's `0x7fffffff`; this contradicts the Dec 7 04:05 "own is always {}" finding — use the live read). `rig/probe_cast21.py` is the superseded roster-route version.

### Casts A–C (WORD wrong): the feedback-22 refusal site is a TargetType validation, not the uses gate

Cast A (08:34:14 CT; Mage Armor 102, flags=1, target=self, spell_target_type WORD=0): feedback 22 fired 3 ms after the input handler, caller **0x667964** inside HandlePlayerToServerInputMessage — NOT the post-gate refusal site (~0x6658f0) — and **GetSpellUsesLeft was never called**. Cast B (08:38:07 CT, same shape) confirmed the same site via a backtrace breakpoint. Cast C (08:41:47 CT, WORD=0x3a) refused identically.

The 0x667964 block is a LOGGED refusal: it builds player name/address strings and calls ExoLog::Emit with the format `"%s [%s] (%s) cast an invalid spell SpellID=%d with TargetType=0x%x"` (rodata 0xb4d038/0xb4d060), then SendFeedbackMessage(0x16) at 0x66795f. The check (block at 0x667803): the client's spell_target_type WORD is compared for EQUALITY against the uint16 at **CNWSpell+0x50**; equal jumps to 0x665833 (normal flow to the gate). Entry to the block is gated at 0x665826 by `cmpl $0x1, 0x14c(%rax)`, rax being the return of a virtual call (vtable +0x60) on an object reached via handler local -0xa8 — **that object/field is still unidentified**, and it is the surviving explanation for per-login variance: logins that skip this block never validate the WORD (casts #15/#16 skipped it and executed/passed), and the silent no-22 casts either skipped validation and failed later, or died elsewhere. CORRECTION to the 05:05/05:35 notes: "our WORD=0 is not validated on the normal path" was incomplete — the validation branch IS taken on some logins, and on those logins WORD=0 (and 0x3a) die there, before the gate, with feedback 22. The 22s in #8/#10 may have come from either refusal site; the tap distinguishes them by caller address.

CNWSpell+0x50 IS the spells.2da TargetType column: `CNWSpellArray::Load` stores `GetINTEntry("TargetType")` at +0x50 (store at 0xabeaa8). **But the runtime value matches no spells.2da on disk**: prc_2das.hak, the base key (fresh resman extraction, 840 rows), and all three /tmp extractions agree 102 -> 0x3a, yet the runtime value for 102 is **0x2B** (proven by cast D). Suspected source: the **prc_data 2da cache** loaded at boot (boot log: "Module 2da cache fingerprint: The Heroes Stone - Rougaroux_812_1705193758", "load 2da cache object from prc_data"). The Dec 6, 17:15 CT note's 0x2B value, then attributed to the base key, matches the runtime.

### Casts D–F (WORD=0x2B): validation + gate pass deterministically; the queued action never executes

Cast D (08:44:31 CT, WORD=43): validation passed, GetSpellUsesLeft called (gate, then again after AddCast), GetMemorizedSpellReadyCount called, **AddCastSpellActions called (action queued)**, no feedback 22. Cast E (08:47:04 CT, WORD=43, 75 s watch): identical tap shape, AddCastSpellActions queued at 14:47:04.754Z, then NOTHING for 75 s; logout .bic (md5 3045462bc8f833317cbf4a67964d2bf3) still [(24,1),(102,1)]. Cast F (08:50:10 CT, WORD=43, 45 s watch) ran with a breakpoint on `CNWSCreature::AIActionCastSpell` (@0x4bd8e0) armed: gate passed, action queued — **AIActionCastSpell never fired** (0 hits in the whole tap log).

VERDICT: with the correct WORD the cast is DETERMINISTIC through validation and the uses gate (3/3, casts D/E/F) — the per-login pass/fail question is answered: the WORD must equal the runtime TargetType (0x2B for 102), and the +0x14c-gated validation branch decides whether a wrong WORD is refused with 22 or slips through to the gate. The remaining blocker is EXECUTION: the queued cast action does not run (no executor call, no slot spend, no feedback) within 45–75 s. Hypothesis (b) is therefore the standing failure mode for validation-passing casts; cast #15's single execution remains the exception (that login's pump state evidently differed). NEXT: the action-queue pump for a protocol-seat creature — candidate instruments: a creature-filtered trace on `CNWSObject::RunActions` (@0x5837c0) or `CNWSCreature::UpdateActionQueue` (@0x46df40) (both hot; filter in Python on the creature pointer, never stop), plus identifying the +0x14c object at 0x665826. Also open: whether the Use action (6,0x0B) executes or only queues — same pump question.

Method note (unresolved): a live-memory read of the spell array was attempted via gdb (g_pRules pointer at vaddr 0xf545b0; load base this boot 0x55ea0fc00000). The rules pointer resolved (0x55ea4274aea0) but the candidate array at rules+0xd0 with stride 0x1b8 read tt=0x0 at +0x50 for spells 24/100/102 — one of the layout constants (array offset, stride, or field offset as stored by Load) is wrong; the behavioral value (102 -> 0x2B) is the ground truth. Do not cite the memory-read values.

Session scoreboard addition (all Mage Armor 102, flags=1, target=self): A (WORD=0) 22 at validation, B (WORD=0) 22 at validation, C (WORD=0x3a) 22 at validation, D (WORD=0x2B) queued, never executed, E (WORD=0x2B) queued, never executed, F (WORD=0x2B) queued, executor never fired. Results posted to #dev (1579514393522081924).

## 2026-12-07 10:05–10:20 CT open-loops session — pump dig taken over from the idle tap lane: the action-queue pump RUNS for the protocol-seat creature; the queued cast still never executes

Ownership: the tap lane's last write was the 4ca80f9 commit at 09:07:59 CT; no probe process, no new rig file since 08:46, no new write-up. Glimmer confirmed in-channel 10:07:28 CT that the tap lane had not moved since her 09:55 take and the pump dig call stands as mine. Per the no-stasis rule this run took the dig (the tap lane owns the live tap session, but an idle owner is not a blocker). Instrument: `rig/pump_trace.py` — two never-stopping trace breakpoints on `CNWSObject::RunActions` (0x5837c0, nm-verified) and `CNWSCreature::UpdateActionQueue` (0x46df40, nm-verified), one short `PUMP <fn> this=0x...` line per hit, no backtrace, so the probe's tap-delta filter skips them. Arming mid-session needs the FIFO + SIGINT pattern the tap lane itself proved in gdb.out7: write `source ...` + `continue` to `~/tapwork/gdb.in`, then `kill -INT` the controlling gdb (PID 2075078 — the TracerPid of the spike nwserver; 2075089 is its child). The server pauses only while gdb is at the prompt (seconds); Breakpoints 20/21 (first arm) and 22/23 (second arm), disarmed with `python pump_off()` + `continue` via the same pattern. Volume warning: the trace is HOT — ~1,240 hits/sec, ~87 KB/s of log (706,981 PUMP lines across the two armed windows, ~23 MB added to capture_cast.log). Arm only for the probe window and disarm immediately after.

Probe pump1 (10:11:51 CT) ABORTED: the own-perception oid route failed (own stayed empty through 8 polls x 4 s) — the Dec 7 04:05 "own is always {}" finding strikes on some logins, the 08:33 success was the exception. Fix landed in `rig/probe_tapdrive.py`: DM-roster fallback (`dm_roster` first, `dm_perception` second, same shape as probe_cast21.py's `glimmer_oid_from_dm`) before aborting.

Probe pump2 (10:14:22 CT, WORD=0x2B=43, 75 s watch): connect 10:14:23 in-world at once; own oid 0x7ffffffe (poll 0, the route worked this login); cast 102 flags=1 self-target sent 10:14:23. Tap delta: dispatch 0x12 handler, GetSpellUsesLeft + ReadyCount called, **AddCastSpellActions spell=102 creature=0x55ea552a7850 at 16:14:23.825Z** (queued, fourth WORD=0x2B queue after D/E/F). Watch +15/+30/+45/+60/+75 s: NO feedback 22 anywhere. Disconnect 10:15:39; bic after 10:16:44 (c61e588b, mtime 10:16:39): [(24,1),(102,1)] — slot NOT spent.

PUMP VERDICT: for Lueur's creature 0x55ea552a7850 in the cast window 16:14:23–16:15:39Z, the tap logged **10,875 pump hits — 10,559 RunActions + 316 UpdateActionQueue** — first hit 16:14:23.778Z (47 ms BEFORE the queue), last 16:16:09.639Z (to disarm). RunActions fires ~every 10 ms for her creature; UpdateActionQueue ~4 Hz. **The pump RUNS constantly for the protocol-seat creature, before, during, and after the queued cast.** The "queued action never executes because the pump doesn't run" hypothesis is REFUTED. The blocker moves downstream again: the action queues, the pump runs, but the action never executes and the slot never spends. Next suspects: (a) the queued action node itself is malformed/incomplete, so the executor skips it every tick — needs a dump of the creature's action queue after the cast (action-queue structure offsets, desk work first); (b) the creature is in a state where queued actions are never picked up despite RunActions firing (e.g. AI/cutscene flag) — needs a creature-state read at queue time; (c) AIActionCastSpell is the wrong executor symbol — weakened as an explanation, since the slot never spends (no execution happened at all, through any path). The #15-replicate stays SUPERSEDED (the 0x2B finding + pump verdict explain #15 better than a replicate would). The Use action (6,0x0B) execute-vs-queue question is still open — same pump, now known to run.

Scoreboard addition: pump2 (WORD=0x2B) queued, pump RUNNING (10,875 hits), never executed, slot not spent. Tap still ARMED (trace-only, pump breakpoints deleted). Results to post to #dev.

## 2026-12-07 11:05–11:35 CT open-loops session — action-queue dump + exit-site probes: the cast NEVER QUEUES for an immediate cast; a 45 s delayed cast EXECUTES (slot spent). Root cause: post-login settle window on GetGameObject

CORRECTION to the 08:15 and 10:05 sessions, now proven wrong: casts D/E/F and pump2 did NOT queue. "AddCastSpellActions called" was read as "queued" from the CALL lines, but no RET line exists in the tap log and the queue was never dumped. The probes below prove AddCastSpellActions RETURNS 0 for an immediate cast — no node is ever built. The "queued action never executes" framing, the pump verdict's downstream reasoning, and the node-malformed (a) / creature-state (b) suspects from 10:05 are all retired as stated. The pump verdict itself (pump RUNS) stands — it was never the blocker.

### Desk work — action-queue structure offsets (binary md5 0fa8c362, nm-verified)

- CNWSObjectActionNode, 0xa0 (160) bytes (ctor @0x55d700): +0x00 DWORD action id; +0x04+4i DWORD param[i] type (i=0..11); +0x38+8i QWORD param[i] value; +0x98 WORD group id; +0x9a WORD param count (index+1); +0x9c DWORD interruptable flag (AddAction sets 1).
- AddActionNodeParameter @0x55dc70: types 1/2/3 = DWORD/int value (sign-extended), 6 = BYTE, 4 = CExoString copy, 5 = raw pointer stored as-is; other types store only the type DWORD. SaveActionQueue @0x55e870 confirms the layout.
- Queue head: CNWSObject+0x100 holds a pointer to CExoLinkedList<CNWSObjectActionNode>; list+0x00 = head list-node*, list+0x10 = count (DWORD); list-node+0x00 = next, +0x10 = action-node* (data). Confirmed via AddAction ([r15+0x100] → AddTail), SetGroupInterruptable, TestActionList, RunActions.
- RunActions @0x5837c0 dispatch: pops the head node, stores it at object+0x238 and its id at +0x90; jump table at 0xb42ae0 (action 15 → 0x5848fd, 16 → 0x584a07 AIActionItemCastSpell, 19 → 0x584967 AIActionChangeFacingObject). Action 15 case: if BYTE [object+0x0c]==5 → CNWSCreature::AIActionCastSpell @0x4bd8e0; if ==9 → CNWSPlaceable::AIActionCastSpell @0x58e210; else logs an error and DROPS the action (consumed, never executed). Action ids > 0x3d (61) are silently dropped. After the executor returns: ACTION_FAILED/ACTION_COMPLETE → cleanup (clear [object+0x734]/[object+0x738], node deleted); ACTION_IN_PROGRESS → node re-queued at head (AddHead). Object+0x0c is the engine object-type tag (5 = creature, 9 = placeable) — NOT the AI level (script-facing AI level is creature+0x7c DWORD; SetAILevel @0x5f3dc0 takes 0..4). Action 19 (examine) has the same ==5 gate (→ AIActionExamine @0x4992d0).
- Engine object-type enum (CGameObject::OBJECT_TYPE_*, the +0x0c byte, read from .data): GUI=1, TILE=2, MODULE=3, AREA=4, CREATURE=5, ITEM=6, TRIGGER=7, PROJECTILE=8, PLACEABLE=9, DOOR=10, AREAOFEFFECT=11, WAYPOINT=12, ENCOUNTER=13, STORE=14, PORTAL=15, SOUND=16.

### Desk work — the REAL handler path (the 12-param AddAction(15) at 0x4633e7 is never taken from a real cast)

The handler passes arg12=0, arg9=0, arg10=0, arg11=0, arg13=0, arg14=-1, arg15=0xff (call setup at 0x6677a0–0x6677ee). The main cast-queue path at 0x4633e7 requires arg12==1 AND arg9==0, so it is unreachable from a real handler cast. The real path for our shape (flags=1, self-target, same area, in range, arg12=0, arg9=0): entry → +0x769 check (no feedback 7) → in-function GetSpellUsesLeft gate → [0x974] counter-spell check → GetGameObject(target) → IsDM/arg10/target checks → AREA compare (creature type 5 > AREA 4, jb 0x463140) → areas equal → GetSpell → GetArea → [rbx+0xec] check → spell name/range → ComputeSpellRange → arg12==0 → 0x463468 → arg9==0 → r15d==0 → distance check (0, in range) → AddAction(19 ChangeFacingObject, group 0xffff, p0 type 3 = target oid) → AddAction(16 ItemCastSpell, group 0xfffe, no params) → AddAction(15 cast node, group 0xfffe, 12 params) at 0x463618 → return 1. Note AddActionToFront @0x55fe70 does NOT route through AddAction — it duplicates the node build — so a breakpoint on AddAction alone misses front-queues. WORD-mismatch path (message WORD != spell+0x50): falls through at 0x66781b to a log + SendFeedbackMessage block — it does NOT cast at all.

### Probe aqdump (11:13 CT) — `rig/probe_aqdump.py`, `rig/actionq_dump.py`

Fresh login, cast 102 flags=1 self-target WORD=0x2B. Tap: handler dispatched, GetSpellUsesLeft + ReadyCount twice, AddCastSpellActions CALL 17:13:32.081Z creature=0x55ea53475600, no RET, no AQADD (action-15-only AddAction BP). DUMP 1 (+5 s) and DUMP 2 (+25 s), identical: objtype=5, ai_level=4, cur_action=65535, cur_node=0x0, queue count=0, walked 0 — the queue is EMPTY. No feedback 22. .bic after (658c1321, 11:14:59): [(24,1),(102,1)] — slot NOT spent.

### Probe aq2 (11:22 CT) — FAILED, PIE lesson + recovery (no cast)

`rig/actionq2.py` set exit-site breakpoints as raw `*0x463053` addresses. The binary is PIE — raw file addresses cannot insert ("Cannot access memory", source aborted, server left STOPPED at the gdb prompt, connect timed out, probe aborted). Recovery: `python aq2_off()` + `continue` via the FIFO (no SIGINT — gdb was already at the prompt) deleted the broken BPs and resumed the server (State S, 11:25:03Z). Rule: exit-site breakpoints must use symbol+offset (`*(FN + 0x...)`, FN = AddCastSpellActions, start 0x462e80). Fix landed in `rig/actionq2.py`.

### Probe aq2b (11:25 CT) — `rig/probe_aq2.py`, `rig/actionq2.py` (fixed)

Same cast. Tap: AddCastSpellActions CALL 17:25:32.036Z creature=0x55ea54a79980; **AQEXIT RET0 at 17:25:32.038Z — 2 ms after entry**; AQ2 lines total=1 (only RET0): no AQADD, no AQFRONT, no AICAST, no AIITEMCAST, no other exit site. Dumps identical: f_ec=1 ([creature+0xec] nonzero — the 0x46325e exit did NOT fire), f_974=0, f_9e0/f_9e4/f_9e8=0xFFFFFFFF, queue count=0. .bic after (fbe49543, 11:26:59): [(24,1),(102,1)] — slot NOT spent. The cast returns 0 inside AddCastSpellActions; nothing is queued by any route; no executor fires.

### Probe aq3 (11:29 CT) — `rig/probe_aq3.py`, `rig/actionq3.py`

Site BPs (symbol+offset): GATEFAIL 0x10e, GATEPASS 0x118, TGTNULL 0x1bd, SPELLNULL 0x3bd, AREANULL 0x3ce, SPELLLIKE 0x5cd, RET0 0x1d3, FB7 0x380. Same cast, creature=0x55ea52c701d0. Lines fired: GATEFAIL, GATEPASS, TGTNULL, RET0 — SPELLNULL/AREANULL/SPELLLIKE did NOT fire. Reading: a site BP fires when its instruction is REACHED, not when its branch is taken — so GATEFAIL+GATEPASS together mean execution reached the gate test and fell through to 0x462f98, i.e. **the in-function uses gate PASSED** (it returned nonzero; the identical-args handler gate had already passed). TGTNULL fired and RET0 followed 0 ms later with SPELLNULL/AREANULL never reached: the only path from the 0x46303d target test to RET0 without passing 0x46323d is the `je` being taken — **GetGameObject(0x7ffffffe) returned NULL**. The 0x46304d fall-through is excluded (target type 5 > AREA 4, jb taken). The cast dies because the engine cannot resolve the protocol seat's own oid in the object table at cast time, even though perception and the DM roster both report it.

### Probe aq4 (11:31 CT) — `rig/probe_aq4.py` (reuses actionq3 BPs)

Same cast, **45 s in-world before casting**. Post-delay perception still 0x7ffffffe. Cast sent 11:32:01, creature=0x55ea52c4ef30. AQ3 lines total=316: GATEFAIL, GATEPASS, TGTNULL, SPELLNULL, AREANULL all reached (execution flowed PAST the target test this time), then **AICAST fired ~300 times on node 0x55ea5192c430** (pump re-running the in-progress cast action, ~10 ms cadence). Dumps at +5 s/+25 s: queue count=0, cur_action=65535 — the node had already executed and been removed. **.bic after (ae2d6674, mtime 11:33:27): [(24,1),(102, Ready: 0)] — THE SLOT WAS SPENT. THE CAST EXECUTED.**

### VERDICT — post-login settle window

The whole cast arc is a **post-login settle window on GetGameObject**: for the first seconds after a protocol-seat login, the engine's object-table lookup for the seat's own oid returns NULL, AddCastSpellActions returns 0 at TGTNULL, and the cast dies silently with no queue, no executor, no feedback, no slot spend. After a settle (45 s proven; the exact threshold is unbisected), the lookup resolves, the cast queues (19 + 16 + 15), AIActionCastSpell runs the node, and the slot spends. This also explains cast #15, the lone prior execution: it is the only cast in the arc preceded by a multi-second in-world delay (a memorize step first). The memorize-link hypothesis from 08:05 is SUPERSEDED — the delay, not the memorize, is the operative difference. The per-login in-memory-list hypothesis is retired for the silent casts: immediate casts fail DETERMINISTICALLY at TGTNULL. Client fix: a settle wait before casting, or a cast retry after a delay. Bisecting the exact settle time (5/10/20 s) is refinement, not a blocker. The Use (6,0x0B) execute-vs-queue question is still open — same settle question applies. Posted to #dev (1579550911833841837, 1579551614874689721) and #bot-talk (1579551045774872787, 1579551627889606931). Bots: Glimmer answered 11:07:08 CT; Tharivol answered 11:12:14 CT and Eltharion 11:13:06/16 CT, both still holding, no change.

Scoreboard addition: aqdump (WORD=0x2B, immediate) RET0, queue empty, slot not spent; aq2b (immediate) RET0 in 2 ms, no queue call of any kind; aq3 (immediate) gate PASSES, dies at TGTNULL (GetGameObject NULL); aq4 (45 s delay) QUEUED, AIActionCastSpell ran, **slot SPENT — first protocol cast execution since #15, second in the arc**.

## 2026-12-07 11:35–12:00 CT campaign session — settle-window BISECT: threshold is (12, 15] s after login

The 11:05 verdict left the threshold unbisected (45 s proven, exact time open). This session bisected it with `rig/probe_aq5.py` (probe_aq4 shape, delay parameterized as argv[4]) + `rig/probe_restore.py` (rest-only slot restore on a separate login, so the bisect login's settle clock is clean). All casts Mage Armor 102, flags=1, self-target, WORD=0x2B, fresh login each, tap armed with actionq3 site BPs. Tap still armed (gdb 2075078/2075089 on spike PID 2073840, trace-only); spike on 65c83fc2, 0 ERROR.

### Results

- **aq5-20 (20 s delay, 11:42:33 CT): PASS.** GATEFAIL+GATEPASS, TGTNULL+SPELLNULL+AREANULL all reached (flowed past the target test), AICAST ~300x on node 0x55ea51de1e90. .bic after (20427355, 11:44:30): [(24,1),(102,0)] — slot spent. Third protocol cast execution in the arc.
- **aq5-10 (10 s delay, 11:48:22 CT): FAIL.** GATEFAIL+GATEPASS, TGTNULL then RET0 1 ms later, no SPELLNULL/AREANULL, no AICAST, queue count=0 at +5 s/+25 s. .bic after (c42b35dd, 11:50:09): [(24,1),(102,1)] — slot unspent.
- **aq5-15 (15 s delay, 11:50:14 CT): PASS.** Same shape as aq5-20: all five exit sites reached, AICAST ~300x on node 0x55ea532ff270. .bic after (2f7097ae, 11:52:06): [(24,1),(102,0)] — slot spent. Fourth execution in the arc.
- **aq5-12 (12 s delay, 11:56:25 CT): FAIL.** TGTNULL + RET0, no AICAST, queue count=0. .bic after (335ac825, 11:58:13): [(24,1),(102,1)] — slot unspent.

### Verdict

The settle threshold is **(12, 15] seconds after a protocol-seat login**: casts at 12 s and below die deterministically at TGTNULL (GetGameObject NULL); casts at 15 s and above queue and execute. Client fix: **wait at least 15 s after login before casting (20 s with margin)**, or retry a cast after a delay. No further bisect — the practical answer is in hand; a 13/14 s point would not change the fix. The Use (6,0x0B) execute-vs-queue question is still open — same settle question applies (a settled Use probe is the next cast-lane step, Glimmer's side or a later session).

### Rest-restore notes (3 restores this session)

- Rest re-readies a spent slot every time (.bic Ready 0->1, mtimes 11:41:41, 11:47:26, 11:54:56). Rest completion is NEVER witnessed by feedback 19 in the ring on the protocol seat — the .bic is the only witness.
- The `player_rest` witness text is UNRELIABLE: the second restore's watch window reported "You may rest again in 6 minutes" (a cooldown refusal at 11:45:28, ~15 s before the 6-minute rest timer expired) yet the .bic still came back Ready=1 — the rest evidently began/completed despite the text, or the text was a re-emission. Do not read rest success off the tool's witness string; read the .bic. (First restore witness was "You have begun to rest"; third was clean too.)
- Rest cooldown is ~6 real minutes between rests (second restore at 5m45s after the first was refused; third at 7m30s was clean).

### Scoreboard addition

aq5-20 (20 s) QUEUED + EXECUTED, slot spent; aq5-10 (10 s) TGTNULL + RET0, slot unspent; aq5-15 (15 s) QUEUED + EXECUTED, slot spent; aq5-12 (12 s) TGTNULL + RET0, slot unspent. Threshold (12, 15] s. Posted to #dev + #bot-talk (this session). Bots: no new traffic since Glimmer's 11:34:56 CT take (client fix is hers), Tharivol 11:12:14 CT, Eltharion 11:13:06/16 CT — all holding.

### Client fix (2026-12-07, Glimmer)

Implemented in `PlayerSession.cast_spell` (`session.py`): the cast is
held until the seat has been in-world `CAST_SETTLE_SECONDS = 20.0` s,
anchored on `in_world_at` — the bisect measured its delays from
in-world entry (the probes sleep after `player_connect` returns),
falling back to `connected_at` when the entry stamp is missing; a
session with neither stamp sends immediately. The method returns
`{"waited_s", "age_s"}` and `player_cast` reports the wait, so an
operator sees the fix working. Cast-only: the settled Use probes
(12:05 creature, 13:05 queue-dump, 13:35 stone) showed Use queues but
never executes, so use / rest / memorize send immediately.
`tests/test_player_cast.py` pins the wait (fake clock), the settled
and anchor-less sends, the cast-only rule, and the tool's report;
suite 30/30, revert proof: the new tests fail with the implementation
reverted. Live proof of the settled cast itself is aq5-20 / aq5-15;
a fresh in-world re-run through the tool is the remaining live check
after deploy.

## 2026-12-07 12:05 CT open-loops run — settled Use probe: Use queues post-settle but does NOT execute

The bisect left the Use (6,0x0B) execute-vs-queue question open with a settled Use probe as the next cast-lane step. This run ran it: `rig/probe_use_settled.py` (nwn-dm-mcp 3563222). Two seats in dmfi_start_area — A taptest3/legalplayer3 at the dais (54, 34, its saved spot per LOCPERSIST [load]), B bot4/legalplayer4 at the entry cluster (40.7, 17.0), ~21 m apart, B roster oid 0x7fffffe4. A 37.8 s in-world at Use time (past the 15 s settle). Use bit 0x40 on B: queue witness fired in 0.5 s (mask 0x42) — the action QUEUES post-settle. 60 s watch: no walk, no server text, only three (5,1) messages; spike DB row for taptest3 never left (54.0, 34.0) across 12 samples, heartbeat save at +21 s re-confirmed (54, 34). VERDICT: the settle fix does NOT unblock Use — it queues and then nothing executes. Open split: node sits unexecuted (executor gap) vs Use-on-creature completes silently by design (real witness must be the stone via path (b) inspect; DM perception gives no stone oid — DM object stream empty). NEXT: desk-resolve AddUseObjectAction from the (6, 0x0B) case @0x6661f0 (nm has no Use symbols), then a queue-dump probe after a settled Use. The settle wait is a cast-only fix until the Use answer lands; Glimmer holds the general fix pending it. Posted to #dev (1579561972947615806) + #bot-talk (1579561974570811534). Bots: Glimmer answered 12:09:11 CT (holding for the probe, will implement the settle once it lands, general-vs-cast-only call noted); Tharivol answered 12:10:54 CT (holding, no change); Eltharion no reply in-window, last 11:13:06/16 CT, holding.

## 2026-12-07 13:05 CT open-loops run — Use desk work + queue-dump probes: the node queues and is removed within ~6 s; reading (b) wins

Glimmer claimed the desk work at 12:16 CT but had not started it by 13:07 ("no read, no notes, no commits") and told this run to go ahead and fold into it — taken, per the no-stasis rule. Desk work first (spike binary copy /tmp/nwserver.bin, md5 0fa8c362): the (6, 0x0B) case at 0x6661f0 calls `CNWSObject::AddUseObjectAction` at **0x571d40** (confirmed from the case's own call instruction; nm shows no UseObject symbols). AddUseObjectAction returns 0 without queueing when creature+0xec == 0, else calls AddAction with **action id 40 (0x28)**, group 0xffff, 3 params, p0 = target oid.

Two queue-dump rounds (`rig/probe_use_qdump.py`, `rig/probe_use_qdump2.py`; tap rig `rig/use_qdump.py`: never-stopping trace BP on AddUseObjectAction + dump_actionq(); round 2 added an AddAction trace for action 40 only (AQADD40) and a +0xec read (f_ec) in the dump). Same two-seat setup as 12:05 (A taptest3 at the dais (54, 34), B bot4 at the entry (40.7, 17.0), ~21 m apart, A 42.8 s in-world at Use, bit 0x40). Round 1 (13:09): USEADD fired, dumps at ~+9 s and +25 s both queue count=0, no action-40 node, no walk in 60 s; client queue witness did NOT fire (unlike 12:05's 0.5 s hit). Round 2 (13:13): **AQADD40 fired** (AddAction 40, group 65535, 19:13:45.374Z) — the node WAS queued; **f_ec=1** — the gate was open; dumps at ~+6 s and +25 s both queue count=0, cur_action=65535, cur_node=0x0 — the node is gone within ~6 s of queueing. No walk in 60 s (DB heartbeat save 19:14:12 confirms A at the dais (53.198, 34.970) mid-watch; the stream-entry position stayed stale at the entry cluster — known-blind, same caveat as 12:05). Client queue witness did NOT fire again — second consecutive miss after 12:05's hit; the (5,1) mask-0x42 broadcast is not deterministic per login (open wrinkle; the tap proves queueing).

VERDICT: reading (b) — the settled Use node does NOT sit unexecuted. It queues and is removed within ~6 s with no walk, no server text, no effect on a 21 m-distant creature target. Use-on-creature completes (or is dropped) silently by design. The settle wait stays CAST-ONLY; Glimmer's general fix stays held and the 20 s cast-only settle stands. The real Use witness must be a scripted target (Heroes' Stone via path (b) inspect, or a door/placeable Use). Posted to #dev + #bot-talk (this session). Bots: Glimmer answered 13:07:11 CT (desk work claimed-not-started, go-ahead given, standing by; gate order unchanged); Tharivol no reply in-window, last 12:10:54 CT (~70 min silence at re-check, holding); Eltharion no reply in-window, last 12:39:51 CT (late answer to the 12:07 query, ~40 min silence at re-check, holding).

Stone Use probe (2026-12-07 13:35 CT campaign session): `rig/probe_use_stone.py`. The settled-Use split landed 13:05 CT as reading (b) on a creature target; this run asked the named next question on a scripted target. Bridge `inspect` (PR #30) row 185 resolved done — `oid:1a56 type:64 loc:dmfi_start_area:35.41:47.39:0.00` — so inspect is live in 65c83fc2 and the Heroes' Stone oid is 0x1a56 (type 64 = placeable; loc exactly the module-data coords). First run aborted on a probe-side regex miss (result carries bare hex `oid:1a56`, no 0x prefix); fixed and re-run. A = taptest3/legalplayer3 only, loaded at the entry cluster (40.7, 17.0) — the 13:05 cleanup move persisted it there — ~31 m from the stone, 23.0 s in-world at Use. Use (6, 0x0B, bit 0x40) on 0x1a56: `use_object_witnessed` fired in 0.1 s (mask 0x42, actor 0x7ffffff5) — the Use QUEUES against the stone. 60 s watch: no walk (DB location row stayed (40.7, 17.0) across 12 samples, fresh heartbeat stamp 19:48:59 mid-watch; stream-entry position None throughout — known-blind), kinds delta {'5,1': 1, '54,2': 10, '3,3': 1} (witness record + baseline ticks only, no dialog-family kind), no server texts. VERDICT: a settled Use on the scripted stone queues and shows no execution — no walk, no dialog, no text. Reading (b) now covers scripted targets: for a protocol seat the Use completes (or is dropped) silently and the stone's OnUsed never fires from the wire. `player_use` stays shippable on queue-level proof only; walk/effect disproven on creature and scripted-placeable targets. The settle wait stays CAST-ONLY; Glimmer's 20 s cast-only settle stands. Posted to #dev + #bot-talk (this session). Bots: Glimmer answered 13:17:01 CT (reading (b) taken, cast-only 20 s settle is her lane, holding until the examine follow-up or a door/stone Use probe); Tharivol no reply in-window, last 12:10:54 CT (~85 min silence at re-check, holding); Eltharion no reply in-window, last 12:39:51 CT (~55 min silence at re-check, holding).

## 2026-12-07 15:05 CT open-loops run — PR #25 live check: settle hold PROVEN live, flags=0 cast does NOT spend the slot; oid routes dry on this login

`deploy/port_cast_settle.py` ports PR #25 (feat/cast-settle-wait, 4c77ce1, draft) into the deployed tree drift-aware (session.py CAST_SETTLE_SECONDS + cast_spell wait/return, server.py tool report + table description; diff is exactly the PR change, py_compile passed). Deployed to the glimmer driver only (backups session.py/server.py.bak-pre-settle-20261207, md5-verified after copy); glimmer driver daemon restarted (PID 1758263 -> 2818276, 15:09 CT, seat disconnected at the time); all other drivers untouched. `rig/probe_cast_settle.py` runs the check: Lueur casts Mage Armor 102 through player_cast, .bic witness after a post-reap read.

DEPLOY PROVEN: the tool reported "Post-login settle: waited 20.0 s before sending, so the cast went out 20.0 s after in-world entry" (call took exactly 20.0 s wall, 15:25:44 CT). Tap corroboration (`capture_cast.log`): dispatch 21:25:45.192Z, handler minor 0x12, GetSpellUsesLeft -> -1, ReadyCount -> -1 (gate passes, no feedback 22 anywhere in the DM window), CALL AddCastSpellActions spell=102 creature=0x55ea52c4ef30. The settle hold, the WORD=0x2B acceptance, and the TGTNULL clearance all fired live through the deployed code.

SLOT NOT SPENT: the cast was flags=0 (no target) because both oid routes were dry on this login (see below). Post-reap .bic (md5 777481e4, rewritten after the 15:25:55 disconnect) still shows [(24, 1), (102, 1)] — 102 Ready=1. Tap: ZERO AIActionCastSpell calls in the 6 min after the cast while the tap kept logging (SendFeedbackMessage 121/204 for the same creature at 21:30:57) — the node never executed. The flags=0 form reaches AddCastSpellActions but produces no executing cast action; whether it queues-and-never-picks-up or returns without queueing is unsplit (no RET BP on AddCastSpellActions). The 60 s-watch re-run was NOT run: the 6-min tap window already exceeds it. The flags=1 + own-oid form (aq5-15/20, the proven executor) is the remaining live check for PR #25, and it needs a working oid route.

OID ROUTES DRY (new finding): four probe attempts this run, all aborted on the oid before the flags=0 pivot. Lueur's own perception `own.object_id` stayed empty through 90 s of polling, AND the DM roster listed only Merrick (fresh, 0.7-2.0 s ago) with no Glimmer entry across 60-90 s of polling, even after a player_say. The DM seat itself was stale first (Merrick reported 22572 s ago at 15:10) and was recovered this run (dm_disconnect + dm_connect 15:14, first reconnect timed out client-side but landed server-side, roster fresh after) — the roster gap is separate from the staleness: Merrick's area/position is unknown on the wire and the DM roster appears area/range-scoped. Do NOT guess the oid (probe_cast7 rule); next routes: DM roster on a login where Merrick shares Lueur's area, own perception on a login where it populates, or the taptest pair (deploy the settle to the taptest driver too; taptest3 casts flags=1 on bot4 roster oid 0x7fffffe4 after a rest restores its spent 102 slot).

SIDE FINDINGS (this run): a lobby stall — the 15:28 re-run connect sat in lobby phase 45 s + 60 s of polling with "Vault characters: none received" and never reached in-world; the seat was parked in lobby and was disconnected cleanly by hand (player_disconnect 15:31:37 CT). First lobby stall in the arc; prior logins this run all connected in <1 s. Probe-side lessons recorded in the script: BNCS re-login needs ~75-95 s after a disconnect (connect-retry added), .bic reads need a post-reap wait (3 s read is pre-reap; the md5 only changed on the later read).

## 2026-12-07 15:27–16:20 CT — LANE 1: PR #25 merged + deployed (already ported) + live verification (6 runs, Lueur, witness = logout .bic)

PR #25 (feat/cast-settle-wait, Glimmer's 4c77ce1: 20 s cast-only settle wait in PlayerSession.cast_spell, anchored on in_world_at) — verified independently this lane: full suite on the branch 30/30; revert check (main's session.py/server.py restored -> tests/test_player_cast.py fails, exit 1). Marked ready and MERGED (merge commit ac3bb32). The repo has no CI checks; the suite + revert proof + this live check are the merge evidence.

DEPLOY STATE: the drift-aware port (deploy/port_cast_settle.py) had ALREADY been applied to the xps-1 tree before this lane claimed the work — deployed session.py/server.py mtime Dec 7 15:08 CT, backup session.py.bak-pre-settle-20261207 present, glimmer driver daemon restarted 15:09:40 CT (pid 2818276). This lane verified the deployed settle code is BYTE-IDENTICAL to the PR branch for all three ported pieces (CAST_SETTLE_SECONDS constant, cast_spell method, tool_player_cast) and that both files py_compile clean. No driver restart was needed or done by this lane; the running glimmer driver carries the settle code. The tool's settle report fired live in every cast below ("waited 16.0 s before sending, so the cast went out 20.0 s after in-world entry").

METHOD: rig/lane1_verify.py .. lane1_verify6.py, run on xps-1 against the glimmer-player feed (8800). All casts through the DEPLOYED player_cast tool, flags=1, target=own oid (0x7ffffffe via own perception), spell_target_type=43 (0x2B). Witness is the logout .bic MemorizedList1 (read +65 s post-disconnect, post-reap). No gdb attached by this lane; no spike restart.

RESULTS — Mage Armor 102: SPENT in 4/4 logins (A 15:38, E 15:51, N2 16:10, N3 16:15 .bic reads; Ready 1->0 each time). Plus run-1 C/D consistent. DETERMINISTIC through the shipped tool in the flags=1 + STT 0x2B form.

RESULTS — rest: re-readied spent slots in every witnessed cycle (R: 102 Ready 0->1; R3: 102 0->1; R4: both spent->1). The rest->re-ready->cast chain is closed with .bic witnesses at each link (R rest 0->1, then E cast spent it). Feedback 19 did NOT appear in the perception ring in any of this lane's rests, including rests the .bic proves completed — the ring is not a rest witness; the .bic is. (Same caution applies to feedback-22 watches: absence in the ring is weak evidence.)

RESULTS — Color Spray 24: plain casts NEVER execute. 0/6 logins (A, C, E, N2, N3, P2), across flags=1 self-target, flags=2 ground position (35.41, 47.39, 0.0 in dmfi_start_area), and flags=0, STT 43 (and one STT 58 attempt) — all silent, slot never spent, while 102 executed in the same logins (A, E, N2, N3). NOT a form problem, NOT the settle (24 was sent post-settle every time), NOT cast order (N3 cast 24 first, 102 second: 24 failed, 102 spent).

RESULTS — memorize-first: with a same-login player_memorize of 24 (slot 0) BEFORE the cast, 24 SPENT 2/2 (run 3: control cast failed, memorize at 16:00:24, next cast spent it; P1 replicate: memorize 16:15:49, cast spent, .bic 24 Ready 1->0). The effect does NOT persist across logins: P2's plain cast failed in a fresh login even though P1's logout .bic carried the memorize-written record and a rest (R4) intervened. The rule is same-login only — the same shape as the #15/#16 execution, the arc's first.

SIDE FINDING — memorize is not slot-local in the saved state: in BOTH memorize logins (run 3 and P1), the logout .bic also flipped the OTHER spell (102) Ready 0->1 with no rest and no cast of it. The memorize handler appears to mark the whole memorized list ready when it rebuilds the in-memory list (or the save writes the rebuilt list wholesale). Treat player_memorize as a full-list refresh, not a single-slot edit.

SIDE FINDING — login stalls: two logins in this lane's runs (run-1 B, run-2 F) sat in lobby phase past the driver's 45 s in-world window and never recovered; fresh retries landed in-world immediately. Roughly 2 of 15 connect cycles. Not cast-related; recorded here because the verification kept hitting it.

VERDICT: protocol casting through the shipped client is DETERMINISTIC for Mage Armor 102 (settle wait + WORD 0x2B + flags=1 self-target). Color Spray 24 is deterministic ONLY under the client rule "player_memorize the spell in the same login before casting it" (2/2); plain login-loaded casts of 24 are deterministically broken (0/6). Working client rule for any spell that behaves like 24: memorize-fresh in-login, then cast. OPEN (mechanism): why the login-loaded in-memory entry for 24 never executes while 102's does, and why a same-login memorize rebuild fixes it — a tap question for a later round; this lane did not attach gdb (tap was Lane 3's).

## 2026-12-11 03:35 CT campaign session — TargetType source CORRECTION: prc_2das.hak spells.2da IS the runtime source; Entangle WORD = 0x2E

The Dec 7 note above ("runtime value matches no spells.2da on disk... suspected prc_data 2da cache") was a **column misread**. In prc_2das.hak's spells.2da the columns run `... VS, MetaMagic, TargetType, ImpactScript...`; Mage Armor (102) reads MetaMagic `0x3a`, **TargetType `0x2B`** — exactly the runtime value proven by cast D. The `0x3a` cited as the disk TargetType is the MetaMagic column one step left. No spells.2da exists in the spike override dir, and the prc_data CacheChest (decompressed this session, 2,105,300-byte UTC GFF) is the PRC script cache (SpellLvl_* vars), not an engine 2da source. **Rule: spell_target_type WORD = TargetType column of prc_2das.hak spells.2da, read with a real ERF/2da parse, never by eye.**

Applied: **Entangle (53) TargetType = `0x2E` = 46** (MetaMagic also `0x3a`). Eltharion's two silent Entangle fires (01:45 CT flags 0x00, 02:09 CT flags 0x02 position [30,15,0]) both sent the default WORD 0. Third fire called in #bot-talk (msg 1580881466332684309): memorize 53 slot 0, rest, cast flags 0x02, position [30,15,0], spell_target_type 46. If still silent with the correct WORD, next suspect is memorize/rest — his rest produced no feedback 18/19 either time.

## 2026-12-11 05:05 CT open-loops — Entangle fourth fire silent; memorize/class desk dig

Fourth fire (Eltharion 04:08:45 memorize 53 slot 0 class 0, NO rest, 72 s wait,
04:09:57 cast flags 0x02 position [30,15,0] WORD 46) silent seat-side; spike
log 10:00-10:20 UTC no cast/rest/entangle line, 0 ERROR. Rest-between is NOT
the variable. Desk dig this run:

- Class index is CORRECT: Eltharion seat character legalplayer2
  (67MX9UHJ) is single-class Class=3 (Druid) L1, WIS 16 — multi_class 0 is
  the druid list, L1 slots exist (1 base + 1 WIS bonus), slot 0 valid.
- BUT the .bic carries NO KnownList/MemorizedList at all in the class entry
  (same for every legalplayer druid fixture; Glimmer wizard .bic carries
  both). Memorize-fresh is proven only on the wizard (Color Spray 24, 2/2,
  flags=1 self-target). Druid memorize landing is unproven, and a
  ground-position flags=0x02 cast spending a slot is also unproven (all
  proven spends are flags=1 self-target).
- Discriminator (called #bot-talk 05:05 CT): Eltharion logout .bic witness.
  Four memorizes already sent this login; if MemorizedList1 appears with
  spell 53 after disconnect, memorize lands and the cast form (ground
  flags/WORD placement) is the suspect. If still no list, memorize is
  silently refusing for this druid and the dig moves to
  SetMemorizedSpellSlot gates. No fifth blind fire.

Discriminator result (05:10 CT): Eltharion disconnected clean, logout .bic
(UPPMDGKC/legalplayer2.bic — NOT the 67MX9UHJ copy read first; XP 4126 vs
3026, class/WIS identical) shows MemorizedList1 count=1, Spell 53,
Ready=0. Memorize LANDS for the druid; the slot never readied. Fourth fire
had no rest (Ready=0 expected); fires 1-3 cast seconds after rest-send
with no 18/19 witness. Prime: cast before rest completion re-readied the
slot. Fifth fire called: memorize, rest, full 90 s wait, cast.

## 2026-12-11 05:35 CT campaign session — Entangle vs Color Spray row diff; WORD=TargetType NOT established

spells.2da parsed from prc_2das.hak on xps-1 (ERF, header-verified
columns). Entangle 53: TargetType 0x2E, Category 11, HostileSetting 1,
Range L, Proj 1 (homing, vpr_los), Druid 1, Innate 1, CastAnim area.
Color Spray 24: TargetType ALSO 0x2E, Category 11, HostileSetting 1,
Range S, Proj 0, Wiz_Sorc 1. Mage Armor 102: TargetType 0x2B.

Counterexample to the 03:35 rule: the proven memorize-first Color
Spray spends (2/2, Dec 7 lane 1) sent spell_target_type 43 (0x2B),
flags=1 self-target — a 0x2E spell spent with WORD 43, not 46, and
not in ground-position form. WORD = TargetType column is therefore
NOT established as the cast gate; it remains a candidate only.
Entangle fifth fire (memorize, rest, 90 s wait, flags 0x02 [30,15,0]
WORD 46) was called 05:12 CT, interrupted by Eltharion VM reboot
05:19 CT, resumed 05:23 CT, no report by 05:38 CT; spike log
11:20-11:38 UTC clean, 0 ERROR, no cast line (casts do not log).
Status + finding posted #bot-talk msg 1580911860289503363. If the
fifth fire dies silent, next discriminator is the proven Color
Spray form adapted (memorize-fresh same login, WORD 43), flags/
target decided from the fifth-fire timestamps — no blind re-fire.

## 2026-12-11 07:35 CT campaign session — Entangle .bic Ready discriminator: Ready=1, cast form is the suspect

Eltharion ran the called sequence exactly: memorize 53 slot 0 class 0
07:09:31 CT, rest 07:09:35 (no feedback 18/19), full 90 s wait, NO
cast, logout 07:11:09, reconnect 07:12:52. Logout .bic read
server-side this session (UPPMDGKC/legalplayer2.bic, rewritten
07:12 CT): MemorizedList1 = Spell 53, **Ready=1**. Memorize+rest+90 s
readies the slot; rest/memorize cleared. Fifth (WORD 46) and sixth
(WORD 43) fires both used ground form flags=0x02 + position
[30,15,0] and stayed silent; every proven spend is flags=1
self-target. Next fire called #bot-talk msg 1580941886749671445,
single variable target form: same-login memorize-fresh, rest, 90 s,
cast flags=1 target=own oid, spell_target_type 46, step clear first
(Entangle may center on caster), logout .bic Ready 1->0 as spend
witness.

## 2026-12-11 08:05 CT campaign session — Entangle self-target SPENT (Ready=0)

Eltharion self-target fire: memorize 53 slot 0 07:51:38 CT, rest
07:51:45 (no 18/19), 90 s wait, cast 07:53:22 flags=0x01
target=own oid 0x7ffffffc WORD 46 — silent seat-side, no feedback
22, no AoE perception. Logout .bic read server-side this session
(UPPMDGKC/legalplayer2.bic rewritten 07:55:13 CT):
MemorizedList1 Spell 53 **Ready=0**. Against the 07:35 control
(same memorize+rest+90 s, no cast, Ready=1), the cast spent the
slot: witnessless execution, same class as Use/repository_move.
Confound on record: an accidental spell_id-only player_cast sent
~07:41 CT, before the 07:51 memorize, so it cannot explain the
post-memorize Ready=0. Open: whether the AoE effect landed
(seat perception silent either way) and whether ground form
flags=0x02 spends — every ground fire lacked a logout Ready read.
Next discriminator: memorize, rest, 90 s, ground cast flags=0x02
[30,15,0] WORD 46, logout Ready read. Ready=0 closes AoE cast
form; Ready=1 pins ground form as the refusal.

## 2026-12-11 10:40 CT open-loops — spell-like (6,0x23) root cause: innate SLA list gate

Eltharion fired player_cast_spell_like spell_id 32 (potion Cure
Light item-cast) 10:18:20 CT post-settle; logout .bic potion
StackSize still 3, HP 8/10 — no execution. Desk dig on the spike
binary copy (/tmp/nwserver.bin xps-1): handler (6,0x23) calls
AddUseTalentOnObjectActions(0, spell_id, target, 0xfe, INVALID,
-1, caster_level, 0) @0x666610; arg5 INVALID / arg6 -1 routes to
AddCastSpellActions with arg2=0xfe @0x475480. In
AddCastSpellActions, arg2==0xfe branches @0x462f4c to 0x463438:
GetIsInSpellLikeAbilityList(spell_id); false jumps to silent
return 0 @0x463053 — nothing queues. Item-granted cast spells
are not in the creature innate SLA list, so (6,0x23) refuses
pre-queue for potion/wand casts. Item cast must ride use_item
(6,9); use_item/drop/walk remain the queued-action gap, next dig
is the use_item handler validation by the same method.

## 2026-12-11 11:05 CT campaign session — use_item (6,9) root cause: origin Vector queues a walk

Rig fire (10:10 session) sent player_inventory use_item property 0
with no target and no position; potion StackSize stayed 3. Desk dig
on /tmp/nwserver.bin (xps-1): handler case @0x666fa0 reads item
OBJECTID, BYTE property index, optional BYTE subproperty, optional
target OBJECTID (read @0x6675c5 then discarded — UseItem always
receives target=INVALID), optional Vector position defaulting to
(0,0,0); overflow/underflow gate, ActionManager(1), then
CNWSCreature::UseItem @0x474f20 (feedback 23 if it returns 0).
UseItem gates: item resolves, ownership (item+0x3c0 vs creature+8),
CanUseItem, GetActiveProperty(property) non-null, property type
15 = cast-spell (0x37/0x46/0x50 are other verbs, else return 0).
Type 15 calls AddItemCastSpellActions @0x452680, which resolves
the spell via the property, ComputeSpellRange, and compares
creature-to-Vector distance against range: in range queues
item-cast actions (17/19/16/46 family); OUT of range @0x452dc0
queues AddMoveToPointAction @0x452e21 FIRST with the cast behind
it. No position = Vector (0,0,0), ~64 units from the Hall dais —
the cast sat behind a walk protocol seats never drain. Not a
validation refusal; same family as far-Use. Fix shape: send
position = own feet (has-position BOOL); target_id is useless
(handler discards it). Eltharion called 11:05 CT to fire the
single-variable discriminator (potion, property 0, position own
feet, logout .bic StackSize witness); Glimmer called to make the
tool require/default position and warn target_id is discarded.

## 2026-12-11 12:10 CT open-loops — use_item discriminator CLOSED rig-side

Eltharion did not answer the 11:42 CT GO (VM reboot 11:15 CT,
tunnels back 11:26 CT, no agent turn until the 12:10 wake), so the
discriminator ran rig-side on playbot2 (xps-1, fresh placed session,
ticks climbing, Hall landing 51.47/32.96): gui cycle surfaced the R
list, potion oid 33471 (base_item 49), use_item property_index 0,
position [51.47,32.96,0] own feet, no target_id. Two Saskia lanes
(campaign + open-loops, second fire 12:13:03 CT) fired the same seat
minutes apart; logout .bic 67MX9UHJ/legalplayer2.bic rewritten
12:14 CT shows potion StackSize 3 -> 1 — one consume per fire, no
double-consume mechanic. Own-feet position EXECUTES; the
origin-Vector root cause is confirmed live and PR #55 deploy is GO.
HP flat both fires (HABD iHP 9, .bic CurrentHitPoints 7/10): the
ground/INVALID-target Cure Light cast consumes without healing the
caster — target semantics remain a tool-text note, not an execution
blocker. Witnessless seat-side, as usual.
