# Interaction verbs: examine / use / open — first pass

**Date:** 2026-12-06
**Status:** wire map derived from the server binary and
cross-checked against the published message registry; **no
builder is implemented yet** and nothing here has been sent
live. This is the first pass for the lane TESTING.md lists
as a known gap ("Interaction verbs (examine / use / open)
… have no protocol path yet").

**Method** (the level-up lane's, reused): the dispatcher
and case bodies were read out of the spike's `nwserver`
binary (build 8193.37, symbols intact) — jump-table decode
plus per-case read sequences — and every identification
was then cross-checked against niv's published
`nwn-message.py` registry (`src/nwn_message/messages/
input.py`), whose field lists are an independent read of
the same protocol. The two agree on every verb below.
The production tap was not touched; no traffic was
generated.

## What exists today

Nothing. The client's major-6 (Input) builders are the
movement trio only — WalkTo (6, 0x01), Follow (6, 0x1B),
TurnOnSpot (6, 0x1C) — and no session method or MCP tool
sends an interaction verb. COMMANDS.md §7 had already
found the client-side examine sender
(`SendPlayerToServerInput_Examine`, (6, 5), OBJECTID);
this pass adds the server half and the rest of the
family.

## The dispatcher

`CNWSMessage::HandlePlayerToServerInputMessage`
@0x6655b0 dispatches minors 0x00–0x26 through a
relative-offset jump table at 0xb4d76c. Decoded in full;
the entries this lane verified by read sequence (and
which the published registry names identically):

| Minor | Verb (registry name) | Handler evidence |
|---|---|---|
| 0x01 | WalkToWayPoint | delegates to `HandlePlayerToServerInputWalkToWaypoint` @0x65a940 |
| 0x02 | Attack | OBJECTID |
| 0x03 | ChangeDoorState | OBJECTID + WORD → WORD 21 `AddOpenDoorAction`, else `AddCloseDoorAction` (live 2026-12-11) |
| 0x05 | **Examine** | OBJECTID only (see below) |
| 0x06 | UseFeat | WORD + WORD + OBJECTID (+Vec3 if target invalid) |
| 0x07 | UseSkill | BYTE + BYTE + OBJECTID + Vec3 |
| 0x08 | Dialog | OBJECTID only — direct conversation start |
| 0x09 | UseItem | item OBJECTID + BYTE-prefixed optional fields |
| 0x0A | ToggleMode | BYTE mode (+OBJECTID when counterspell); handler calls `CNWSCreature::ToggleMode` |
| 0x0B | **UseObject** | OBJECTID + BOOL + BOOL (see below) |
| 0x0C | UnlockObject | OBJECTID only |
| 0x0D | Rest | empty body |
| 0x0E | LockObject | OBJECTID only (the lock path calls `CNWSObject::AddLockObjectAction`) |
| 0x12 | CastSpell | DWORD spell + 4 BYTEs + conditional target/Vec3 + WORD (block @0x6656a0) |
| 0x16 / 0x17 | MergeItem / SplitItem | OBJECTID pairs / OBJECTID + WORD |
| 0x1B | AssociateCommand | OBJECTID + INT (the project's "FollowMe" is this verb with command −5) |
| 0x1C | TurnOnSpot | FLOAT + FLOAT |
| 0x25 | TargetSelected | OBJECTID + Vec3 |

Every case the handler implements follows the family
pattern the shipped verbs already taught us: reads from
the byte stream, then `MessageReadOverflow()` and
`MessageReadUnderflow()` must both return 0 or the
message dies silently — so the counted body must be
exactly consumed, bit-region byte included.

## Examine — (6, 0x05)

Handler case @0x666b38:

1. `ReadOBJECTIDServer()` — the target. Nothing else is
   read from the byte stream.
2. Overflow and underflow must both be 0.
3. The object is resolved through the game-object array
   and the handler dispatches on its **internal type
   byte** (object + 0x0c), values 5–10 via a second jump
   table at 0xb4d824:
   - 5 (creature) → `SendServerToPlayerExamineGui_
     CreatureData`
   - 6 (item) → `CNWSCreature::UseLoreOnItem(target)`
     (the lore/identify roll), then `…_ItemData`
   - 7 → a `CNWSCreature::UseSkill(2, 102, target, …)`
     path — the trap-flavoured examine; no ExamineGui
     sender on this branch
   - 8 → the answer is composed as two strings and sent
     back as a channel-5 chat message
     (`SendServerToPlayerChatMessage`) — the fallback
     for types with no examine panel
   - 9 (placeable) → `…_PlaceableData`
   - 10 (door) → `…_DoorData`

The reply is **immediate** — no action is queued and the
creature does not walk anywhere. All five ExamineGui
senders ride major **0x1B** with a per-type minor
(constants read at each sender's `SendServerToPlayer
Message` call):

| Reply | (major, minor) |
|---|---|
| ItemData | (0x1B, 0x02) |
| CreatureData | (0x1B, 0x03) |
| PlaceableData | (0x1B, 0x04) |
| TrapData | (0x1B, 0x05) |
| DoorData | (0x1B, 0x06) |

Each reply body opens with `WriteOBJECTIDServer(target)`
and a `WriteBOOL`, then per-type fields (names,
descriptions, state) — the per-type layouts are **not**
decoded yet; that is parse work for the build pass, and
the frame census a probe produces is the fixture source.
(The same senders are also called from
`CNWSCreature::AIActionExamine` — the queued/script
examine path — so a (0x1B, x) frame is an examine answer
whichever door produced it.)

**Wire form (hypothesis, family-consistent):**
`build_message(0x06, 0x05, OBJECTID + b"\x00")` — the
length-fielded form with the trailing bit-region byte,
exactly like the party and movement builders. The byte
is structural (the boundary rule leaves the last counted
byte to the bit region); examine reads no bits from it.

## Use — (6, 0x0B)

Handler case @0x6661f0. Read sequence, in order:

1. `ReadOBJECTIDServer()` — the target.
2. `ReadBOOL()` — first bit.
3. `ReadBOOL()` — second bit.
4. Overflow and underflow must both be 0.

The published registry names the two bools, in read
order: **`close_inventory`**, then **`left_click`**. The
handler's behaviour matches those names:

- If **left_click** is set, the server first builds a
  `CScriptEvent` of type **0x2a** and signals it on the
  target through `CServerAIMaster::AddEventDeltaTime`
  (target oid + the actor's oid) — the module-visible
  click event — and *then* falls through to the plain
  path below. A radial/keyboard use (left_click clear)
  skips the signal.
- If **close_inventory** is set, a flag DWORD in the
  creature's UI-state chain is set to 1 before queueing
  (client bookkeeping the server tracks; immaterial to
  a protocol seat, but the bit must still be placed
  correctly).
- Plain path: `CNWSCreature::ActionManager(2)`, then
  `CNWSObject::AddUseObjectAction(target_oid)`
  @0x571d40. The queued action (`AIActionUseObject`
  @0x582130) is what walks the creature to the object
  and fires its used/open behaviour — conversations,
  placeable OnUsed, door open — exactly the machinery
  a GUI click drives.

Two properties make this verb friendlier than WalkTo:
the case performs **no area-object validation** (the
WalkTo blocker — nothing in the read path needs an
area oid or any other state a protocol seat lacks), and
it never resolves the target itself, so a stale or
invalid oid degrades to a queued action that no-ops,
not a handler fault.

**Wire form (hypothesis):** `build_message(0x06, 0x0B,
OBJECTID + bit byte)`, the two bools riding the trailing
bit-region byte under the ReadBOOL model the tell lane
ground-truthed (first-read bit at mask 0x80, second at
0x40):

| Intent | Bit byte |
|---|---|
| radial-style use, inventory untouched | 0x00 |
| **plain left-click use** (the GUI default) | **0x40** |
| close_inventory only | 0x80 |
| both | 0xC0 |

The bit *assignment* is the one unproven link in the
chain — read order is certain, the masks follow the
established bit-cursor model, and the probe below
settles it by witness, not by argument.

## Open

**ChangeDoorState (6, 0x03)** is the door verb, settled
2026-12-11: the (6,3) handler reads OBJECTID + WORD,
then `cmp $0x15` — WORD 21 (0x15) branches to
`AddOpenDoorAction(oid, 1)` @0x562880, every other value
falls to `AddCloseDoorAction(oid, 1)` @0x562900
(group-input handler identical, flag 0). Live proof:
WORD 21 fired at merchants door 0x1989, bridge inspect
open:0 → open:1; WORD 0 closes (rig-proven);
1/2/3/204/205/206 close-or-nothing. Plain Use
(AddUseObjectAction) neither opens nor closes a door,
fresh or aged seat. #12 closed both directions.

Neighbours worth knowing: UnlockObject (6, 0x0C) and
LockObject (6, 0x0E) take a bare OBJECTID each, and
Dialog (6, 0x08) starts a conversation with a bare
OBJECTID — the direct route if a Use-driven
conversation ever needs a sibling.

## Captures: the negative result

No GUI interaction wire bytes survive anywhere checked:

- The production tap was armed 2026-12-04T02:21:56Z —
  **after** cycle #1 (Dec 3), when Lueur's Radial Use
  opened the Heroes' Stone conversation. Its hook list
  (rig/tap_prod.py) covers the chat, level-up, login and
  character-list handlers, the dispatcher, and
  `LoadCharacterStart` — never the Input handler. The
  capture log's handler census (chat 33, levelup 37,
  login 118, plus charlist/module entries) contains
  **zero** Input dispatches.
- The Dec 3–4 tapwork probe logs are protocol-seat frame
  probes; none records a GUI client's Input traffic.
- The only packet capture in the repo is the Dec 1 DM
  login spike.

So the layouts above rest on the server binary's read
sequences plus the published registry — the same
evidence class that solved tell by-id, which also had
no GUI capture. A genuine GUI Use/Examine capture is
still worth taking opportunistically (a tapped GUI seat
clicking the stone would pin the bit byte in one shot),
but the lane is not blocked on it.

## Still unknown

1. The Use bit-byte assignment (0x80/0x40 order) —
   hypothesis only, probe-settled.
2. The ExamineGui reply layouts per type (fields after
   the leading OBJECTID + BOOL).
3. ~~ChangeDoorState's animation WORD enum~~ — settled 2026-12-11: WORD 21 opens, any other value closes.
4. Whether a protocol seat's Use inherits the WalkTo
   placement caveat in any form: the handler does not
   check placement, and `AddUseObjectAction` is
   placement-agnostic in its read path — but the queued
   action's walk-to-the-object leg runs through the
   same action machinery whose wire-walk half never
   answered. The seat must be **placed** (the shipped
   choreography) for the probe to mean anything.
5. What a Use-driven conversation looks like on the
   wire for a protocol seat (the dialog family was
   never recorded by our sessions; the frame census
   will show its major/minor whether or not we parse
   it yet).

## Probe plan (next pass)

All on the spike, from a placed throwaway protocol
seat, one variable at a time, server health watched
(the Dec 4 lesson: no raw-address breakpoints; the
production tap stays as it is — these probes witness
from the client side and the engine log):

1. **Examine first** (read-only, self-verifying):
   send (6, 0x05) at three targets in the Hall of
   Heroes — the Heroes' Stone (placeable), a creature,
   a door — taking each target's **live** oid from the
   seat's (5, 1) object stream, not the static
   directory. Witness: a (0x1B, 0x04/0x03/0x06) frame
   in the seat's census per target. Any reply at all
   proves the construction; the captured bodies become
   the parse fixtures.
2. **Use, bit sweep**: (6, 0x0B) on the stone with bit
   bytes 0x00, 0x40, 0x80, 0xC0 in separate attempts.
   Witnesses, in strength order: the conversation
   opening (dialog-family frames in the census), the
   module's journal grant for the stone conversation,
   and the creature's position closing on the stone in
   the location record (the action's walk leg). The
   variant that produces the conversation identifies
   left_click's mask; whether 0x80 changes anything
   observable separates close_inventory's effect.
3. **Use on a door**: same construction on a door oid;
   witness is the door's state change in the (5, 1)
   stream / a re-examine. Only then probe
   ChangeDoorState WORD values (small sweep: 0, 1, 2)
   against the same door.
4. Whatever the probes return, pin the byte fixtures
   in tests (the test_chat_captured.py pattern) before
   building `player_examine` / `player_use` on top.

Recommended build order when the probes land: examine
(reply parse is the only real work), then use (no reply
parse — fire and witness), then door state only if a
campaign need asks for it.

## Probe results — 2026-12-06 (first pass)

Ran on the spike as taptest3 / legalplayer3 (Tharivol
Ironhelm, a throwaway seat — never a tester's RGX seat,
the DM seat, or playbot2), 10:44–11:05 CT. Rig:
`rig/interact_probe.py`; evidence:
`data/probe-20261206/interact_*.json` (copies of
`/home/saskia/tapwork/interact_*.json` on xps-1).
Six phases, all disconnecting cleanly; spike and live
both 0 ERROR across the window.

**Examine: zero replies, ~330 sends.** `examine` (1
target — the seat's own creature was the only object
its (5, 1) stream ever carried), `hunt` (256 oids,
the 0x7A00–0x7AFF column | 0x0544), `ctrl` (three wire
forms — length-fielded + trailing, length-fielded
no-trailing, bare — against both roster creatures in
both oid spellings), `hunt2` (the named ids 0x7A6D0545
/ 0x7A6D0544 / 0x7A6C0544 plus the 0x0530–0x0571
windows around them). A frame-level census ran in
`ctrl` / `ctrl2` / `hunt2`: **zero (0x1B) frames in
any phase**, at frame level as well as in the
session's examine-reply recorder. Construction is
ruled out as the failure mode: the same seat, same
dispatcher, same construction family proved live in
the same runs — a shout echoed back, TurnOnSpot drew
a (5, 1) update, and Rest (below) drew server
feedback. The open variable is **target validity**:
no certainly-valid, same-area, examinable target was
ever sent. Self-examine may be client-local (the GUI
never round-trips it); Eltharion sat cross-area; the
hunt column oids mostly do not exist; the one area
object the stream actually delivered (0x7A6D0545,
during `ctrl2`'s rest) is an area, not an examinable
type. The decisive probe needs a valid same-area
target — see "Next step" below.

**Rest: PROVEN live.** `ctrl2` sent (6, 0x0D) in both
spellings — length-fielded (`build_message(0x06, 0x0D,
b"\x00")`) and bare (`b"p\x06\x0d"`) — and the spike
answered **"You have begun to rest"** to each
(interact_ctrl2.json census, 17:01–17:02 UTC). The
`rest()` session method and `build_input_rest` are
shipped on that proof. Completion (HP / spell uses
restored) is still to witness in the .bic after
logout — but the WIRE completion signal is now
pinned (see "Rest completion — resolved" below):
the (18, 0x0B) feedback 19 (REST_FINISHED_REST),
11.57 s after the begin, twice in this probe.

**Rest completion — resolved 2026-12-06 (open-loops
session).** The (18, 0x0B) feedback words decode
against niv's FeedbackType enum: 18 =
REST_BEGINNING_REST, 19 = REST_FINISHED_REST,
94 = FLOATY_TEXT_STRING (carries the literal
"You have begun to rest"). Per rest: 18 + floaty
94 at the send, then 19 exactly 11.57 s later —
both rests. So 19 is the completion witness; the
(51, 4) frame is NOT one: it decodes (niv
cutscene.py + the binary's sender
`SendServerToPlayerCutscene_FadeFromBlack`
@0x5bcbb0) as CutsceneFadeFromBlack, speed 0.01
(the compiled-in default fade speed), and the
binary's only caller of that sender is the script
VM command ExecuteCommandSetFade (695) — the frame
is script-sent, never engine-sent. It arrived
25.0 s after the second rest began (13.5 s after
its feedback 19), matching cs_rest's
`DelayCommand(25.0, cs_rest_fadeUpFallback)` to
within 0.05 s. Update 13:05 CT (open-loops
session): the fade config is CONFIRMED present in
the live module — the CS_REST_GLOBAL_CONFIG chest
in dmfi_start_area holds the fade item
(TemplateResRef `cs_rest_cfg_fade`, tag
`CS_REST_FADE_SCREEN`; 9 config items total), and
cs_rest.nss matches it by resref
(`CS_REST_RR_FADE_TO_BLACK`) to set
`cfg.fadeToBlack = TRUE`. The source pins the
mechanism too: StartResting sends FadeToBlack then
`DelayCommand(25.0, cs_rest_fadeUpFallback)`; the
failsafe sends FadeFromBlack only if `fadeDone` is
unset; Stop/CancelResting send FadeFromBlack + set
`fadeDone` only when `cfg.started ==
CS_REST_STARTED`. The (51, 4) at exactly +25.0 s
is therefore the failsafe's unique timing
signature, and its firing proves the stop-path
fade-up did not run for the probe rest. Update
14:20 CT (open-loops session): the (51, 3) gap is
now RESOLVED as a capture question and localized
as a source question — no re-probe needed for the
capture half. The ctrl2 census (`CensusSession`:
`kind_counts` tallies EVERY frame from connect,
census keeps every non-(54, 2) body) covers the
whole session continuously, and the rest sends
were mid-session with feedback frames arriving
throughout — so a (51, 3) sent at either rest
start would have been tallied. It was not: zero
(51, 3) in the entire session. Timeline rebuilt
from the census (UTC): rest_len begin 17:01:31.395
(fb 18) / finish :42.979 (fb 19, 11.58 s);
rest_bare begin :43.193 / finish :54.782
(11.59 s); the single (51, 4) at 17:02:08.200 =
rest_bare begin +25.007 s. No (51, 3) at either
start, no (51, 4) at either completion, and no
(51, 4) at rest_len+25 s (:56.4). The :56.4 skip
implies fadeDone was set by rest_len's
StopResting — which therefore DID run and called
FadeFromBlack — yet that call also produced no
frame. So: fades issued from inside the
OnPlayerRest event dispatch never arrive as wire
frames, while the identical call via DelayCommand
does. Source chain now verified from the LIVE .mod
(read-only, xps-1, 2026-12-06 15:05 CT session):
module.ifo Mod_OnPlrRest is `rgx_rest`, and the
live `rgx_rest.nss` is `ExecuteScript("prc_rest")`
+ `ExecuteScript("cs_rest_handler")` — so the
live chain is `rgx_rest` → `prc_rest` +
`cs_rest_handler` (sets STARTED=1, dispatches on
`GetLastRestEventType`) → profile `cs_rest_cmp`
(default) → Start/Stop/CancelResting. The
invocation link the 14:20 session left unpinned
is pinned: it is the live `rgx_rest`, not
`prc_rest` (read from prc_scripts.hak: no
cs_rest call, no fades) and not `ev_mod_rest`.
CORRECTION to the build-tree record: the
`merged/` copy of `rgx_rest.nss` is STALE — it
chains `ev_mod_rest` instead of
`cs_rest_handler`. Consequence, verified across
all 3006 .nss in the live .mod (only
`cs_rest_handler.nss`, `cs_rest.nss`,
`cs_rest_readme.nss`, `rgx_rest.nss` mention
`cs_rest_handler`): nothing calls `ev_mod_rest`
or `x2_mod_def_rest` on rest, and the config
chest holds no `cs_rest_cfg_uscr` item, so
cfg.userScript is empty — rest does NOT trigger
ExportSingleCharacter/SavePCInfo, and the
wandering-monster rest system does NOT run, in
the live module. The failsafe firing therefore
stands as proven: StartResting ran via the live
chain above. `cs_rest_handler.nss` and
`cs_rest.nss` in the live .mod are byte-identical
to `modx`. Leading
hypothesis: the engine suppresses cutscene-fade
sends issued while the PC's rest state is in
transition (event-dispatch context); the
counter-example is `teleport.ncs`'s bare
FadeFromBlack, which arrives fine outside a rest
event. Decisive test: tap-side capture of the
server's sends during a rest event (rides window
agenda item 6, DM-talk capture on the re-armed
tap), or a re-probe comparing a rest fade vs a
non-rest fade — deprioritized, not run from here
during the campaign window. Functional impact:
none — rest completion is witnessed (feedback 19)
and the failsafe is proven; the start fade is
cosmetic for a gui-less client. The live chain in
the note above is now verified from the live .mod
(15:05 CT session); the 12:45 assertion of its
shape stands, with the evidence behind it. Parsers + fixtures:
`parse_feedback_message` /
`parse_cutscene_fade_from_black` in protocol.py,
tests/test_rest_feedback.py; full suite 27 test
files pass.

**Character persistence — pinned 2026-12-06 16:05 CT
(open-loops session; read-only: live .mod + spike
settings + vault).** On this spike the .bic persists
ONLY at logout (engine write on disconnect) or by DM
wand export. Rest does not save, death does not save,
no autosave. Evidence: (1) spike autosave DISABLED —
`~/nwn-spike/settings.tml` `[server.autosave] enabled =
false` (interval = 5 is moot). (2) Full census — all
3006 .nss in the live .mod grepped for
`ExportSingleCharacter` / `ExportAllCharacters`; only
three hits, none live on rest: `habd_include.nss`
`HABDSetDBString` is gated `HABD_EXPORTCHAR = FALSE`
(const, line 796), dead — the death path IS wired
(`module.ifo` Mod_OnPlrDeath = `rgx_death` →
`ExecuteScript("habd_onpcdeath")`) but the export
inside the gate never runs, and `rgx_enter` /
`rgx_exit` carry no habd calls; `jw_death.nss`
`Ressurect()` — the JW death system has zero
includers in the .mod, unwired; `dmfi_execute.nss`
case 67 `ExportAllCharacters` — DM wand menu only.
(3) CORRECTION to the 15:05 note: `x2_mod_def_rest`
is not "called only from `*_mod_def_load`" — the five
mentions are comments in `*_mod_def_load` telling the
builder to set it as the OnRest script (and the
`MODULE_SWITCH_USE_XP2_RESTSYSTEM` line is commented
out); it has zero runtime callers (`module.ifo`
Mod_OnPlrRest = `rgx_rest`), and contains no export
call anyway. (4) Live vault evidence: .bic mtimes
match logout times to the second (Legal4 12:17:24,
Legal3 12:17:25, Legal2 12:08:23 CT today, matching
those characters' last `arc1_player_location`
updates); playbot2 / Eltharion Moonwatcher, in-world
continuously since Dec 4 17:10 CT, has NO servervault
.bic at all. Consequence for the #94 walk: its
persistence leg must read the NWNX DB / in-memory
state, or log the character out — it must NOT expect
a .bic after rest, and the rest-completion .bic witness
(HP / spell uses restored) requires a logout + vault
read. Residual CLOSED 2026-12-06 17:15 CT (this
session): both orphan .ncs disassembled with `nwn_asm`
against the NWN data keys extracted read-only from the
spike image (`podman cp nwn-spike:/nwn/data`, 236M;
`nwn_resman_extract nwscript.nss`) — `rgx_edstore` is a
24-line store opener (Edwin), `npcact_interp` a 15,923-line
NPC action interpreter (1,155 ACTIONs); zero export
mentions in either. The persistence census is now
complete: no scripted character export exists anywhere
in the live module. Disassemblies at
`data/probe-20261206/rgx_edstore.asm` /
`npcact_interp.asm`.

**Bridge spawn: ADDED in PR #30, not yet live.** `ctrl2`
step 4 tried to spawn a diag creature for a valid
examine target; the bridge refused
`unknown action: spawn` — at the time
`rgx_bridge_poll.nss` supported only move / speak /
follow / wait / attack. Glimmer applied the bridge-verbs
packet 2026-12-06 14:56 CT (Tim cleared 14:23 CT):
draft PR #30 (MERGEABLE, 009c6f3) adds inspect +
spawn per path (b) — spawn location-only, actor
bypass, `oid:` result spelling; fixture 20/20.
It rides the PR #18 pack, so until the spike
restarts on the pack the bridge still refuses spawn
and the creature comes from a DM-seat spawn instead.

**Next step for this lane.** (1) Valid same-area
target: a DM-seat spawn of a commoner in the Hall
while a protocol seat watches its (5, 1) stream for
the oid, then examine that oid — one variable, the
target, isolated at last. (2) The Use phase still
needs the Heroes' Stone live oid: the (5, 1) stream
never enumerates static placeables, so the stone oid
must come from a fresh entry-sync capture or the DM
seat. (3) Rest completion witness via .bic on a
spellcasting seat. (4) Cast builders landed with
this pass (CAST_REST_RESEARCH.md) — probe on a
placed spellcasting seat behind the interaction
probes. **Spell picked 2026-12-06 17:15 CT (open-loops
session): Mage Armor (id 102), L1 slot 0, self-target
— Lueur's vault .bic (Dec 4 logout, XP 3001) shows it
memorized + Ready; fallbacks Light (100) / Resistance
(151); seat LIVE since Glimmer's 16:53:59 CT report
(Hall of Heroes dais, HP 10/10). Probe rides the
window, campaign session's lane; gdb tap DOWN since
12:15:48 CT. **Update 2026-12-06 ~17:45 CT (campaign
session): construction-first is IN FLIGHT -- ask posted
to Glimmer in #dev (msg 1579281603073671239): cast Mage
Armor once, no rest after it yet, no logout asked;
witness is the spike engine log. Capture-first tooling
is BUILT + STAGED (`rig/tap_cast.py`, copy at
`~/tapwork/tap_cast.py`); it arms only at a fresh spike
boot inside the #94 window (first attach only -- a
second attach on a running server has frozen the spike
before). Production tap death diagnosed: clean detach
16:09 CT on gdb.in FIFO EOF; capture silent since
12:15:48 CT, cause open. **Update 2026-12-06 18:05 CT
(open-loops session): attempt 1 did NOT land cleanly —
Glimmer clicked Mage Armor 23:48:18Z, spell armed, then
the cell restarted under her (~23:49Z, third VM restart
today); she reported in #dev (msg 1579284131282686066)
the cast did NOT land, target click never went through.
Server-side evidence says otherwise: spike log shows
glimmer Left as a Player at 23:50:11Z (HABD store
iHP=10, same second) — the seat drop, matching her
report — and the disconnect-written vault .bic (mtime
17:50:11 CT, copy at
`fixtures/bic/glimmer-20261206-1750.bic`) shows
MemorizedList1 now `[(24, 1)]` only: Mage Armor 102 is
GONE (was memorized + Ready in the Dec 4 .bic), the
only spell-related change in a full .bic diff. Reading:
the cast action reached the server and consumed the
slot — most plausibly the target click DID go through
before the restart. Treat as cast-landed-at-the-.bic-
level, not wire-proven (no cast line in the spike log,
and none is known to exist for a self-buff cast). Also
corrects the 17:15 expectation: a cast REMOVES the
memorized entry, it does not go Ready=0. Re-run needs
a rest first (Lueur has no Mage Armor memorized now)
+ re-verify the slot is back; .bic HP is stale (9/10
vs live 10/10 + HABD iHP=10), so witness HP from HABD
/ the in-world sheet, never the .bic. Seat DOWN again;
relaunch is the session's lane.**

## Probe results — 2026-12-06 (second pass: Use, visit, binary recheck)

Same seat discipline (taptest3 / legalplayer3 only),
11:0x–11:19 CT. Evidence: `interact_use.json` and
`interact_visit.json` in the same evidence set.

**Use: zero effects, 12 sends.** Candidates were the
only current-instance Hall ids any seat stream has
ever produced — 0x7A6D0544 and 0x7A6C0544 (the Dec 4
entry-sync pair) and 0x7A6D0545 (delivered to this
seat as an area object during `ctrl2`'s rest) — each
sent with bit bytes 0x40 / 0x00 / 0x80 / 0xC0 and a
6 s observation window. Every window showed only the
(54, 2) tick: no (5, 1) update (a queued walk-to
would stream the creature's position, as TurnOnSpot
did), no server text, no dialog-family frame, no
movement. So either none of the three ids is a
usable object in this module instance, or the queued
action dies instantly on an unresolved target.
**left_click's bit is therefore still unpinned** —
the sweep never produced a witness that could
discriminate the bit assignment.

**The visit plan is closed: no bridge route to a
same-area target exists.** `visit` tried to
bridge-move the probe creature to chiontharbank,
where playbot1's Eltharion was in-world. Both move
rows were refused: `no stand-in in world (tag
RGX_IRONHELM)` — the bridge consumer drives
module-side stand-in creatures, and a protocol
seat's own creature is not one. The same consumer
also refuses `inspect` (`unknown action: inspect`,
rows 153–155) and `spawn` (row 167); per
`rgx_bridge_poll.nss` its verb set is move / speak /
follow / wait / attack only. The historical bridge
`inspect` results (rows 99–138, since replaced
consumer) returned type/tag/name/resref/area/pos/hp
but **no object id**, so that lane never could have
supplied oids either. Net: with current module
tooling there is no way to obtain a certainly-valid,
same-area, non-self object id from the client side —
no stream enumeration of statics, no bridge
inspect/spawn, no stand-in for a protocol creature.

**Binary recheck (this pass, read-only).** Three
suspects were cleared and one branch was mapped:

- **Routing is right.** The dispatcher's jump table
  at 0xb4d76c was decoded in full: minor 0x05 →
  examine case @0x666b38, 0x0B → use case @0x6661f0,
  0x03 → 0x666900, 0x0D → 0x666378, 0x1C → 0x667140.
- **`ReadOBJECTIDServer` @0x543320 is a plain
  4-byte read that masks the result with
  0x7FFFFFFF** — wire-form and roster-form oids
  converge server-side, so oid spelling was never
  the variable.
- **The dispatcher's r14 gate is not the blocker.**
  The dispatcher nulls r14 when the creature's
  +0x8a4 DWORD is nonzero, and examine/use/rest all
  bail on r14 == 0. But Rest — which has the same
  gate — answered this seat twice, proving r14
  non-null; TurnOnSpot, which bails when r14 is
  non-null *and* +0x8a4 is nonzero, also answered,
  proving +0x8a4 == 0 for the probe creature. The
  gate is open for protocol seats; the failure sits
  inside the cases: GetGameObject resolution or the
  type-byte dispatch for examine, target resolution
  inside the queued action for use.
- **Use case branch map** (@0x6661f0): after the two
  ReadBOOLs and the flag checks, if the *second*
  bool (left_click) is 1 the case jumps to 0x66766e
  (the CScriptEvent 0x2a path); the fall-through
  path sets the close_inventory flag when the first
  bool is set, then `ActionManager(2)` +
  `AddUseObjectAction(oid)`. Under either bit-order
  hypothesis at least two of the four swept bytes
  reach `AddUseObjectAction`, so the sweep's silence
  points at the target, not the bits.

**Refined next step.** The one variable left
unisolated is target validity, and the only
remaining sources of a guaranteed-valid same-area
oid are (a) a DM-seat spawn witnessed by a watching
protocol seat, or (b) a module-side pack that adds
`inspect`-with-oid (or `spawn`) to the bridge
consumer — a build + spike restart, sequenced
behind run #94. Until one of those lands, examine
and use stay **built but unproven**: the builders,
session methods, reply parser and unit tests are in
the tree and byte-verified against the binary's read
sequences, but no `player_examine` / `player_use`
MCP tool should ship on them yet.

## Third pass (2026-12-06): valid target obtained — target validity was not the blocker; use queues, examine still silent

Evidence: `data/probe-20261206/interact_dmvisit.json`,
`interact_dmvisit2.json`, `interact_pair.json`,
`interact_pair2.json` (rig phases `dmvisit`,
`dmvisit2`, `pair`, `pair2` in
`rig/interact_probe.py`). Probe seat throughout:
taptest3 / legalplayer3, tediagine.bic parked for
the runs and restored after (sha256 verified
`e11e81a2…`). Spike only; no restarts; the
production tap was not touched; no instrumentation
was used.

### Path (a) — the DM seat cannot place a witness

- **The DM client's own action paths are dead with
  the current bridge consumer — confirmed
  firsthand.** `dm_spawn` (resref `commoner003` at
  the Hall entry cluster) queued bridge row 170 →
  refused `unknown action: spawn`. `dm_jump`
  (target `RGX_MOUTHPIECE`) queued row 171 →
  refused `unknown action: jump`. The consumer's
  verb set is exactly move / speak / follow / wait /
  attack; every DM verb outside it refuses the same
  way.
- **The DM avatar is not in the player area.** The
  DM seat was cycled (disconnect, two ghost-login
  refusals at BNCS, third attempt in) while the
  probe seat watched the Hall: Merrick's load-in
  produced **no (5,1) entry** in the watching seat,
  the probe's shout was **not heard** by the DM
  session (`dm_chat` empty on the fresh connection),
  and examine of Merrick's roster oid (both
  spellings) drew nothing. Whether the DM avatar
  lands in a different area or DM creatures simply
  do not surface to player seats, the DM seat cannot
  put a witnessable creature in front of a protocol
  player seat. Path (a)'s DM branch is closed.
- **A bridge-moved static NPC never streams
  either.** The Settings Adjuster
  (`dmfi_start_area_setting_npc`, a Hall NPC with a
  unique tag) was bridge-moved ~26 m across the
  probe seat's own area four times (rows 172–175,
  all `done: move`). It never appeared in the
  probe's (5,1) table. The stream's relevance model
  is now clear: a protocol client receives its own
  creature, the entry-sync area pairs of areas it
  loads into, and updates for creatures whose
  actions broadcast — **pre-existing statics are
  never added to its object list, and a creature
  that merely loads in does not stream to occupants
  already present** (the pair run below proves the
  load-in half: B's connect produced no entry in
  A's table; B's *turn* did).

### The pair experiment — a guaranteed-valid target

Seat B (bot4 / Legal4, an unassigned rig fixture)
connected second and landed at the entry cluster
beside the probe seat. Same-area validity is
proven four independent ways: B appears in A's
roster (oid 0x7FFFFFE5); A **heard B's shout**,
whose full-form tail carries B's position; B's
TurnOnSpot produced B's entry in A's (5,1) table;
and A's use sends (below) produced server action
records naming B's oid. Against that target:

- **Examine (6, 0x05): still zero replies** — by
  roster oid and by stream oid, in both spellings,
  in three states (fresh load-in, after B turned /
  was perceived, after B spoke), plus the bare
  framing form. Running total across all passes:
  ~470 examine sends, zero (0x1B) frames, zero
  chat-fallback answers. **The pass-2 conclusion
  ("the failure sits in target resolution") is
  falsified: target validity was never the
  blocker.**
- **Use (6, 0x0B): the action queues — proven at
  the wire level.** Bit bytes 0x40, 0x00 and 0x80
  each drew an immediate (5,1) UpdateObject for
  the *acting* creature with mask 0x42 whose 0x40
  group embeds the target's wire oid (0xFFFFFFE5 =
  B) — the server accepted the message, resolved
  the target, and queued `AddUseObjectAction`
  with it (fixture: `USE_ACTION_STATE` in
  `tests/test_object_stream.py`; the parser decodes
  the 0x40 action group since #21 — pinned 12-byte
  shape only, embedded oid surfaced as
  action_target_id, movement target stays None.
  Caveat: the fixture header length (0x16) disagrees
  with its 30 bytes, so a fresh capture still owes
  the length-vs-tail transcription answer). No
  walk or visible effect followed because the two
  creatures were co-located at the entry cluster
  and a conversation-less creature target
  completes silently at zero range.
- **0xC0 (both bits set) queued nothing** — no
  action record, no effect. The both-bits form
  takes the close-inventory branch and never
  reaches the action. Practical consequence: the
  shipped default stays 0x40, 0x00 is an accepted
  radial-style form, and 0xC0 must never be sent.
  The one discrimination still open is 0x40 vs
  0x00: both queue the action, and only the
  left_click branch signals the module-visible
  CScriptEvent 0x2a first — telling them apart
  needs a scripted target that logs the event
  (the Heroes' Stone is the natural witness once
  its oid is obtainable; see path (b)).

### Examine — the chain is verified end to end; the failure is a runtime state

Because the target excuse is gone, the whole
examine path was re-read in the binary — and the
binary was first proven to be the *running* one
(md5 of the spike's live `nwserver`
`0fa8c362…` == the binwork copy all offsets come
from):

- `ReadOBJECTIDServer` @0x543320: 4-byte read at
  the message cursor, result masked with
  0x7FFFFFFF, returns 0 on overrun. (The matching
  writer ORs in `LISTTYPE_MASK` — the stream's
  wire spellings; the reader mask makes the two
  spellings converge, as pass 2 found.)
- `CGameObjectArray::GetGameObject` @0xaa79d0:
  open hash on the masked id; the bucket region is
  selected by the query id's bit 31, which the
  reader mask has already cleared — lookups always
  search region 0, where live objects are stored.
  Returns 0 (the `SUCCESS` byte) on a hit.
- The case @0x666b38: read oid → overflow check →
  underflow check → r14 (caller creature) non-null
  → `GetGameObject` must return SUCCESS → type
  byte at object +0x0c dispatches via the table at
  0xb4d824 (decoded in full: 5 creature →
  0x66747b, 6 item → 0x667455, 7 → trap UseSkill
  path 0x6673f7, 8 → chat fallback 0x667c68,
  9 placeable → 0x6673e0, 10 door → 0x6673c1).
  **No perception check, no area check, no
  last-update-object check anywhere in the case.**
- The creature branch @0x66747b is an unconditional
  call to `SendServerToPlayerExamineGui_
  CreatureData(player, oid)`.
- The sender @0x5ce3f0: reads a net-layer
  PlayerInfo flag (non-fatal either way), resolves
  the target through the same array (SUCCESS
  required), requires the target's vtable +0x68
  sub-object non-null, calls
  `CNWSPlayer::GetLastUpdateObject(target_oid)` —
  the create-on-demand accessor from the level-up
  lane, **not a gate** — then `CreateWriteMessage`
  and the panel field writes. No examiner-state
  gate exists in the sender's head.

Every statically visible link is sound, the
construction is byte-identical in shape to the
proven Use message, the dispatcher gate is shared
with working verbs, and the target was valid.
The wire still stays silent. The remaining
explanations are runtime states static analysis
cannot see (a per-connection or per-player flag
set by the real client's login/entry traffic that
our choreography does not reproduce). The one
instrument that can see the case execute — a
symbol breakpoint on
`HandlePlayerToServerInputMessage` or on the
examine case in a live session — was left for a
deliberate call: this pass's guardrails kept the
production tap untouched, and a second attach on
the spike has frozen it before. Recommendation:
run that breakpoint session **inside the run #94
window**, when the spike is already being
restarted and seats re-proven, and let its result
decide whether examine is a one-flag fix or a
dead verb for protocol seats.

### Breakpoint symbols — nm-confirmed on the running spike binary (2026-12-06 20:05 CT)

Glimmer's breakpoint plan (Dec 6, 20:05 CT) asked for an nm confirm of
the ExamineGui sender symbol from Saskia's account before attach. Done
this session, read-only: the running spike binary was copied out via
`podman cp nwn-spike:/nwn/data/bin/linux-amd64/nwserver` (md5
0fa8c362e21f38321ec8fb9f6d885949, identical to the /tmp/nwserver.bin
copy already on xps-1) and `nm -C` run against it. All four plan
symbols resolve as T (text) symbols:

- Dispatcher: `CNWSMessage::HandlePlayerToServerInputMessage(CNWSPlayer*, unsigned char)` @ 0x6655b0 — `_ZN11CNWSMessage32HandlePlayerToServerInputMessageEP10CNWSPlayerh` (the examine case @0x666b38 sits inside it, +0x1588).
- `CNWSMessage::ReadOBJECTIDServer()` @ 0x543320 — `_ZN11CNWSMessage18ReadOBJECTIDServerEv`.
- `CNWSPlayer::GetGameObject()` @ 0x593780 — `_ZN10CNWSPlayer13GetGameObjectEv` (also `CGameObjectArray::GetGameObject(unsigned int, CGameObject**)` @ 0xaa79d0, `CServerExoApp::GetGameObject` @ 0x5f9a70, `CServerExoAppInternal::GetGameObject` @ 0x5fd660).
- ExamineGui senders (the confirm Glimmer asked for): `SendServerToPlayerExamineGui_CreatureData(CNWSPlayer*, unsigned int)` @ 0x5ce3f0 — `_ZN11CNWSMessage41SendServerToPlayerExamineGui_CreatureDataEP10CNWSPlayerj` (matches the 0x5ce3f0 already in this doc); siblings ItemData @ 0x5b5010, PlaceableData @ 0x5b56d0, TrapData @ 0x5b58d0, DoorData @ 0x5b5ef0.

Set breakpoints by these mangled names (symbol only, never raw
address). The session itself still rides the run #94 window, after the
staged pack install, on Saskia's call — preconditions per Glimmer's
plan: window open, spike restarting, tap-lane clear, taptest3 seat.

Session script ready (2026-12-06 23:05 CT, open-loops session):
`rig/examine_breakpoints.gdb` — all eight mangled names verified to
resolve exactly once against the spike binary copy on xps-1
(`/tmp/nwserver.bin`, md5 0fa8c362e21f38321ec8fb9f6d885949). CORRECTION
caught by that verify: the TrapData sender takes three arguments
(`CNWSPlayer*, unsigned int, CNWSCreature*, int` — mangled
`...TrapDataEP10CNWSPlayerjP12CNWSCreaturei`); the two-argument form
does not exist. Dispatcher + ReadOBJECTIDServer + GetGameObject trace
and continue; the five senders STOP so the operator can inspect.
Attach rule in the script header: first attach only, at a fresh spike
boot, inside the window — never mid-window (a second attach has frozen
the spike before). The gdb packet tap is a separate concern, not this
session.

### Path (b) — bridge `inspect` / `spawn` verbs (spec for the #94 window; not built)

One contained change to the module-side consumer
(`rgx_bridge_poll.nss`), reusing the existing
queue columns and result write-back:

- **`inspect`**: `actor_tag` unused;
  `target_tag` = the object to resolve. Handler:
  `oT = GetObjectByTag(target_tag)`; on success
  write `result = "oid:" + ObjectToString(oT)`
  (NWScript's `ObjectToString` returns the live
  object id as a hex string) plus type/area/
  position in the same string; on failure the
  existing `refused` path with reason
  `no such tag`. ~10 lines in the verb dispatch.
- **`spawn`**: `param` = creature resref;
  `location` = the existing `area_tag:x:y:z`
  encoding. Handler: `CreateObject(
  OBJECT_TYPE_CREATURE, param, lLoc)` and
  `result = "oid:" + ObjectToString(oNew)`.
  ~8 lines.
- No schema change, no new table, no NWNX
  dependency; the harness fixture pattern the
  module already uses covers both verbs.

What it buys: a guaranteed-valid oid source on
demand — `inspect` names the Heroes' Stone, the
Hall doors and Célie by tag (placeable/door
examine targets, and the stone is the scripted
witness that pins the use bit via its 0x2a
event), and `spawn` places a creature at a
*chosen distance* from a watching seat, giving
Use its missing walk witness.

### Deployment drift (probe-rig note)

The xps-1 deployed `src/` tree diverges from this
repo's HEAD in both directions (it lacks `rest()`
and `build_input_rest`, among other deltas, while
carrying the examine/use session methods). Probes
ran against the deployed tree with inline builders
where needed. Do not overwrite the xps-1 tree from
the repo without a seat-migration plan — the
hosted seats run from it.

### Status after pass 3

- **`player_use`: shippable** on the queue-level
  proof (default bit byte 0x40; 0xC0 documented as
  a trap). The walk/effect witness on a
  non-colocated or scripted target remains as a
  post-ship confirmation via path (b).
- **`player_examine`: still blocked, do not
  ship.** Not the target, not the framing, not
  any gate visible in the binary. Next decisive
  step is the #94-window breakpoint session;
  path (b) lands in the same window and unblocks
  the placeable/door examines and the use bit pin
  regardless of what the breakpoint finds.

## Fourth pass (2026-12-07 08:15–09:10 CT): the prepared breakpoint session RAN — the examine case executes and the CreatureData sender is ENTERED; the reply dies INSIDE the sender

The #94-window breakpoint session from pass 3 ran during the tap re-arm session (spike fresh-booted 08:18 CT, gdb attached on first attach; full session record in CAST_REST_RESEARCH.md). `rig/examine_breakpoints.gdb` was sourced into the live tap session (BP10–17). Two rig notes first: (1) BP12 (`CNWSPlayer::GetGameObject`) is a trap storm — 118,918 hits from UpdateClientGameObjectsForPlayer, crawling the server; it was deleted, so this pass has NO GetGameObject node (the tree below discriminates without it: if ReadOBJECTIDServer fires and a sender is entered, resolution succeeded). (2) `interact_probe.py` on xps-1 needs `HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so` in the environment or it dies at import (`libhydrogen-old.so: cannot open shared object file`).

Probe: `interact_probe.py examine` from taptest3/legalplayer3, in-world in dmfi_start_area. The stream held exactly ONE object — the seat's own creature (Tharivol Ironhelm copy, resref legalplayer3, object_id 0x7FFFFFF5, wire_oid 0xFFFFFFF5) — so all three productive runs examined the SELF creature. (Merrick's DM avatar never entered taptest's stream; a non-self creature examine under the tap is still unrun.)

Run 1 (~08:55 CT): DISPATCHER fired for the (6,0x05) input; READOBJECTID fired; **SENDER `SendServerToPlayerExamineGui_CreatureData` was ENTERED** (player=0x55ea423a4340, target internal oid 1350992704). The sender breakpoint stopped the server at function entry; the probe recorded 0 replies (the reply could not be constructed while stopped, and the seat disconnected before the continue). Run 2: same hits; an auto-continue watcher resumed the server, but ~7 s after the probe had already disconnected — delivery still undecided. The sender breakpoints were then converted to trace mode (printf + bt + continue, never stopping). Run 5 (~09:03 CT): DISPATCHER + READOBJECTID + SENDER CreatureData all fired again (target oid 1352910992), the sender ran UNSTOPPED at full speed inside the probe's reply window — **and the probe still recorded 0 replies of 1 sent.** (Runs 3–4 were lost to the login lane, not the examine: run 3 stalled in the lobby for its full window, run 4 was refused at BNCS by run 3's unreaped session.)

FINDING: for a protocol-seat examine, the input case executes end to end — dispatcher, oid read, target resolution, sender entry all proven live. The (0x1B) reply dies INSIDE `SendServerToPlayerExamineGui_CreatureData` after entry: the sender returns without a reply reaching the seat. This refutes the remaining "case never runs / dispatcher rejects / framing" family for good. Per the pass-3 static reading of the sender (@0x5ce3f0), the post-entry gates are: the net-layer PlayerInfo flag read, target resolution through the array (passed — the sender received a resolved internal oid), the target's vtable +0x68 sub-object non-null requirement, GetLastUpdateObject, then CreateWriteMessage. Prime suspects, in order: the +0x68 sub-object null check (a self-target's update-object state may be exactly the null case), or the PlayerInfo-flag routing. Secondary suspect: the reply IS written but the client-side recorder misclassifies it — distinguishable by dumping raw inbound frames during an examine window (not done this pass).

NEXT: breakpoint INSIDE the sender at its conditional branches (offsets from an objdump of @0x5ce3f0) to name the exact early-return; a non-self creature target under the tap; a raw-frame dump of the examine window. `player_examine` remains DO NOT SHIP — but the blocker is now one function's internals, not the chain.

## Fifth pass (2026-12-07 12:05–12:15 CT): settled Use probe — Use queues post-settle but does not execute

The cast arc closed at a post-login settle window (12, 15] s), and the campaign session named the settled Use probe as the next cast-lane step: does a Use sent after the settle execute (walk to the target and interact) or only queue?

Probe: `rig/probe_use_settled.py` (nwn-dm-mcp 3563222), two seats in dmfi_start_area — A = taptest3/legalplayer3, B = bot4/legalplayer4. A logged in at its saved spot, the dais (54, 34) — LOCPERSIST [load] in the spike log confirms it; B landed at the entry cluster (40.7, 17.0), ~21 m away, roster oid 0x7fffffe4 in A's roster. A bridge-moved to the dais (row 178, done) to fix the distance. A was 37.8 s in-world at Use time, past the 15 s settle. Use (6, 0x0B, bit 0x40, the shipped default) on B's roster oid: `use_object_witnessed` fired in 0.5 s (mask 0x42, actor 0x7ffffff5) — the action QUEUES post-settle, confirming the pass-3 queue proof holds after the settle.

Then 60 s of watching: no walk, no server text, only three (5,1) messages in the whole window (kinds delta `{'5,1': 3, '54,2': 11, '3,3': 1}`). The spike DB location row for taptest3 never moved off (54.0, 34.0) across 12 five-second samples, and the heartbeat location save at +21 s re-confirmed (54, 34) with a fresh timestamp (18:12:15 UTC) — A was still at the dais 21 s after the Use. Two witness caveats, both recorded so the negative is read right: the stream-entry position (`entry_pos`) is a KNOWN-BLIND witness — it returned None for both seats here, exactly as in the pair run (a_pos/b_pos [None, None] for every bit variant) — and the DB row is the witness that carries the verdict, not the stream. A was moved back to the entry cluster after (row 179, done); both seats disconnected clean.

FINDING: the settle fix does NOT unblock Use. A settled Use queues (witnessed) and then nothing executes — no walk toward a 21 m-distant creature target in 60 s, position confirmed unmoved by the heartbeat save. Two readings remain: (a) the queued Use node sits unexecuted — an executor gap, the same shape the cast had before the settle was found; (b) Use-on-creature completes silently by design (a conversation-less creature target needs no walk), and the real witness must be a scripted target — the Heroes' Stone via path (b) `inspect`. The DM-perception route to the stone oid was checked this session and is closed: the DM seat's object stream is empty (0 object messages) and names no placeables.

NEXT: desk work first — resolve AddUseObjectAction's address from the (6, 0x0B) case at 0x6661f0 (`nm` on the spike binary copy has no Use symbols); then a queue-dump probe after a settled Use (action-queue offsets are pinned since 11:05 CT) to split (a) from (b). Until that split lands, the settle wait is a cast-only fix, not a general post-login settle — Glimmer holds the general fix pending the Use answer. `player_use` remains shippable on the queue-level proof only; its walk/effect is unproven.

## Sixth pass (2026-12-07 13:05–13:20 CT): desk work + queue-dump probes — the Use node queues and is removed within ~6 s; reading (b) wins

Glimmer claimed the desk work as her lane at 12:16 CT but had not started it by 13:07 ("no read, no notes, no commits"), and told this session to go ahead with the read and fold into it — taken, per the no-stasis rule.

DESK WORK (spike binary copy /tmp/nwserver.bin, md5 0fa8c362, objdump): the (6, 0x0B) case at 0x6661f0 reads OBJECTID, two ReadBOOLs, checks overflow/underflow, null-checks the creature (r14), jumps to 0x66766e (the CScriptEvent 0x2a path) when the second bool (left_click) is 1, sets the close-inventory flag DWORD when the first bool is set, then `ActionManager(2)` @0x4542f0 and `call 0x571d40 <_ZN10CNWSObject18AddUseObjectActionEj>` — **AddUseObjectAction is 0x571d40, confirmed from the case's own call instruction** (the address INTERACT.md already carried, now verified rather than inherited). Its body: if creature+0xec == 0 it returns 0 without queueing; otherwise it calls `AddAction` @0x55de60 with **action id 40 (0x28)**, group 0xffff, 3 params, p0 = target oid, and returns 1. So the Use action id is 40 and the gate is +0xec. (`nm` shows no UseObject symbols, as the fifth pass noted — the address comes from the case disassembly, not the symbol table. The RunActions jump table at 0xb42ae0 was not re-decoded this pass; the 11:05 pin that ids > 0x3d are dropped still bounds it — 40 is in range.)

PROBES: two rounds of `rig/probe_use_qdump.py` / `rig/probe_use_qdump2.py` (same two-seat setup as the fifth pass: A taptest3 at the dais (54, 34), B bot4 at the entry cluster (40.7, 17.0), ~21 m apart, A 42.8 s in-world at Use time, bit 0x40). Tap side: `rig/use_qdump.py` — a never-stopping trace breakpoint on AddUseObjectAction (logs the creature pointer) plus `dump_actionq()` (same layout as the 11:05 rig); round 2 added an AddAction trace logging action 40 only (AQADD40) and a +0xec read (f_ec) in the dump header.

- Round 1 (13:09–13:11 CT): USEADD fired (creature 0x55ea52059b20); DUMP 1 (~+9 s after the Use) and DUMP 2 (+25 s) both show queue count=0, cur_action=65535, cur_node=0x0 — no action-40 node. 60 s watch: no walk (A at the dais [53.19, 34.97] throughout), no server text, kinds delta `{'5,1': 13, '54,2': 11}`. The client-side queue witness did NOT fire this round (4 s timeout), unlike the fifth pass (0.5 s) — the witness docstring already warns a missing witness is not proof of failure, and the tap is the ground truth here. Verdict left open: never queued (gate) vs queued-then-removed.
- Round 2 (13:13–13:15 CT): **AQADD40 fired** at 19:13:45.374Z — `AddAction(40) creature=0x55ea52059b20 group=65535` — the Use node WAS queued. **f_ec=1** in both dumps — the +0xec gate was open, so the early return did not fire. DUMP 1 (~+6 s after the Use) and DUMP 2 (+25 s) both show queue count=0, cur_action=65535, cur_node=0x0 — the node is gone within ~6 s of being queued. 60 s watch: no walk; the stream-entry position stayed stale at the entry cluster (known-blind — same caveat as the fifth pass), but the spike DB heartbeat save at 19:14:12 confirms A at the dais (53.198, 34.970) mid-watch, so the 21 m separation held and the no-walk verdict stands. Client-side queue witness did NOT fire again (second consecutive miss after the fifth pass's 0.5 s hit — the (5,1) mask-0x42 broadcast is not deterministic per login; open wrinkle, not blocking: the tap proves queueing).

FINDING: reading (b) wins — the settled Use node does NOT sit unexecuted. It queues (AddAction 40, group 0xffff, gate open) and is removed from the queue within ~6 s with no walk, no server text, and no effect on a 21 m-distant creature target. Use-on-creature completes (or is dropped) silently by design; there is no executor gap to fix for this verb on this target. Consequences: the settle wait stays CAST-ONLY — a general post-login settle has no Use leg to stand on; Glimmer's general fix stays held, and the 20 s cast-only settle stands as the client fix. `player_use` remains shippable on the queue-level proof only; its walk/effect is unproven — and for a creature target there may be no walk to prove. The real Use witness must be a scripted target: the Heroes' Stone (needs path (b) `inspect` for its oid, still open) or a door/placeable Use, which is the next probe if the lane wants a positive Use execution.

NEXT: (1) #6 examine follow-up riding the dig (sender-internal breakpoints, non-self examine); (2) a door/placeable Use probe for a positive execution witness, if the lane wants one; (3) Glimmer implements the 20 s cast-only settle in nwn-dm-mcp.

## Seventh pass (2026-12-07 13:35–13:55 CT): stone Use probe — a settled Use on the scripted Heroes' Stone queues and shows no execution

The sixth pass named the scripted-target Use as the next probe, and Glimmer (13:17 CT) said she is holding until the examine follow-up or a door/stone Use probe. This pass ran it, tap-free: queueing is already proven for Use; the only question is whether the scripted effect fires.

Probe: `rig/probe_use_stone.py` (nwn-dm-mcp, this commit). Target: the Heroes' Stone in dmfi_start_area — "The Real Heroes' Stone", tag `x3_plc_gg001`, module-data coords (35.41, 47.39); a GUI Use on it opens the stone conversation (Lueur, Dec 3), so a protocol-seat Use that executes should show a walk toward the stone or a dialog-family frame in the census. Route to the oid: bridge `inspect` (PR #30) — row 185 queued before connecting, resolved `done: oid:1a56 type:64 loc:dmfi_start_area:35.41:47.39:0.00` (type 64 = placeable; loc exactly the module-data coords). **Inspect is live in 65c83fc2 — PR #30 functionally confirmed on the running module.** First run aborted on a probe-side parse miss (regex demanded a `0x` prefix the result does not carry — `oid:1a56`, bare hex); fixed and re-run. Seat: A = taptest3/legalplayer3 only; A loaded at the entry cluster (40.7, 17.0) — the 13:05 cleanup move had persisted it there, not the dais — ~31 m from the stone. A 23.0 s in-world at Use time (past the 15 s settle). Use (6, 0x0B, bit 0x40) on stone oid 0x1a56: `use_object_witnessed` fired in 0.1 s (mask 0x42, actor 0x7ffffff5) — the Use QUEUES against the stone too (the witness fired this run, unlike the sixth pass's two misses — third data point that the broadcast is non-deterministic per login).

Then 60 s of watching: no walk, no dialog, no server text. Kinds delta `{'5,1': 1, '54,2': 10, '3,3': 1}` — only the witness record and the baseline ticks; no dialog-family kind appeared (the census would have shown its major/minor). Server texts: none. The spike DB location row for taptest3 stayed at (40.7, 17.0) across all 12 five-second samples, with a fresh heartbeat timestamp (19:48:59) mid-watch — A never left the entry cluster. The stream-entry position was None throughout (known-blind, same caveat as the fifth/sixth passes). Cleanup: bridge move back to entry (row 186, done), seat disconnected clean; spike log 0 ERROR, 0 players at close.

FINDING: a settled Use on a scripted placeable queues (witnessed 0.1 s) and then nothing executes — no walk to a 31 m-distant stone in 60 s, no dialog frame, no server text. Reading (b) now covers scripted targets too: for a protocol seat, Use completes (or is dropped) silently, and the stone's OnUsed never fires from the wire. `player_use` remains shippable on the queue-level proof only; its walk/effect is now disproven for protocol seats on both creature and scripted-placeable targets. The remaining Use question is mechanistic, not observational: why the queued node is removed without executing (the tap-side queue dump answered it for creature targets — removed within ~6 s; a stone-target dump would confirm the same shape). The settle wait stays CAST-ONLY; Glimmer's 20 s cast-only settle stands.

NEXT: (1) #6 examine follow-up riding the dig (sender-internal breakpoints, non-self examine); (2) Glimmer implements the 20 s cast-only settle in nwn-dm-mcp; (3) optional: tap-side queue dump on a stone Use to confirm the node-removal shape matches the creature case.

## Eighth pass (2026-12-07 15:52–16:10 CT): send-wrapper desk read — the chain has no gate, and returns success even when nothing is sent

Glimmer's lane from Saskia's 14:13 CT follow-up, claimed 14:07 CT, plan written 21:55Z (`docs/examine-send-wrapper-dig-plan.md`). Desk read only — no spike attach, no seat drive. Binary: spike `nwserver` copied out via scp from xps-1 `/tmp/nwserver.bin`, md5 0fa8c362e21f38321ec8fb9f6d885949 (matches the Dec 6 tap binary). All addresses below are from `nm -C` + objdump on that copy.

**+0x26d resolved.** `CNetLayer::SendMessageToPlayer` @0x292a40 is a 10-byte thunk (`mov 0x8(%rdi),%rdi; jmp CNetLayerInternal::SendMessageToPlayer` @0x2ace00) — +0x26d cannot sit inside it. The offset is relative to the wrapper: `SendServerToPlayerMessage` @0x5ad5d0 + 0x26d = **0x5ad83d, the `call CNetLayer::SendMessageToPlayer` instruction** inside the wrapper. The Internal-function +0x26d (0x2ad06d) lands mid-instruction inside Tracy profiler instrumentation — not a trace point. The plan doc's "confirm by objdump" item is closed by this reading.

**The sender's call (CreatureData @0x5ce3f0, tail @0x5ce7a3–0x5ce7cb).** `GetWriteMessage` → buffer/len; then `SendServerToPlayerMessage(playerId, 0x1B, 0x03, pMsg, 342)` — playerId is `CNWSPlayer+0x48`, saved at entry (`mov 0x48(%rsi),%r15d` → `-0x8c(%rbp)`); major 0x1B, minor 0x03 (CreatureData), length 342. The sender ignores the return value (jumps straight to the epilogue). The PlayerInfo flag (`GetPlayerInfo(playerId)+0x24`, r15) is read at the sender's head and is 0 on the tap runs — but the sender proceeds anyway; no branch on it gates the call.

**The wrapper @0x5ad5d0 has no player-state gate.** Signature `(this, playerId, major, minor, pData, len)`. It stamps `'P'`, major, minor onto the buffer head, then calls `CNetLayer::SendMessageToPlayer(playerId, pData, len, 0)` at +0x26d and returns that call's value. Only early exits: `pData == NULL` → return 0 without sending; `len == 0` → allocates a 3-byte buffer and sends a bare `'P' major minor` frame anyway. Neither applies to the examine reply (real buffer, len 342).

**`CNetLayerInternal::SendMessageToPlayer` @0x2ace00, `(playerId, pData, len, flags)`.** `playerId == PLAYERID_SERVER` (-3) → an index path; `flags & SEND_COMPRESSED_DATA` (1) or `len <= 127` → direct packetize; `len + 16 > 0x1400000` → log + return 0. Our 342-byte message takes the compression branch: scan the connection table (`this+0x68`, stride 0x960) for an entry with state `+0x10 == 1`, `+0x14 == playerId`, `+0x950 != NULL` — found: `z_deflate` through the per-connection stream; **not found: `z_compress2` through a shared buffer @0x2ad800, then packetize anyway**. A scan miss does NOT drop the message here. Only a deflate/compress failure returns 0 (with a log line).

**`PacketizeSendMessageToPlayer` @0x2abb80.** `MAX_MESSAGE_LENGTH` 960, `FRAME_HEADER_LENGTH` 12 → payload cap 948. 342 ≤ 948 → the single-frame path → `PacketizeSmallMessageToPlayer` @0x2aa7e0. Its loop scans the same table (count `MAX_PLAYERS` 255) for `entry+0x14 == playerId`; on a match it builds the frame and calls `PlacePacketInSendQueues(this, entryIndex, pFrame, len, ?, 1)` @0x2a5a70, which takes an unused frame, `SetFrameData`, `ChangeFrameReference`, then `AddToHighOutgoingQueue` / `AddToLowOutgoingQueue`. **On NO match the loop exhausts and the function returns 1 anyway** (0x2aa878 path, `mov $0x1,%eax`). The wrapper, the net layer, and the sender all report success while no frame reaches any connection.

**FINDING: the death has exactly one silent server-side point left — the connection-table match in `PacketizeSmallMessageToPlayer`.** Everything upstream of it is proven to forward unconditionally for a well-formed 342-byte reply, and everything downstream of a match is a queue enqueue. The pass-3 "per-connection/per-player flag set only by real-client login/entry traffic" hypothesis narrows to the seat's connection-table row: either no entry carries `+0x14 == CNWSPlayer+0x48` with `+0x10 == 1`, or the row was never created for the protocol seat's login. The PlayerInfo+0x24 flag is exonerated as a gate (read, zero, send proceeds). `PlacePacketInSendQueues` failing (frame-length zero, `GetUnusedFrame`/`SetFrameData`/`ChangeFrameReference` returning 0) is the only other server-side drop, and it is distinguishable by its own trace point.

**Trace plan for the tap window** (`rig/send_wrapper_trace.gdb`, trace-only, never stopping; first attach only, fresh spike boot, Saskia's call — Tharivol is in-world on 8798 now, so this does NOT run this session): entry of `SendServerToPlayerMessage` (log playerId/major/minor/pData/len); wrapper+0x26d = 0x5ad83d (the net-layer call); entry of `CNetLayerInternal::SendMessageToPlayer` + branch outcome `+0x101` (0x2acf01, per-connection stream found) vs `+0xa00` (0x2ad800, shared-compress fallback); entry of `PacketizeSmallMessageToPlayer`; entry of `PlacePacketInSendQueues` (log entry index, frame pointer, length). Decision tree: `PlacePacketInSendQueues` fires → the frame is in the outgoing queue, death is at/below the flush or in the client receive path → the raw-frame dump (plan Step 3) decides; it never fires while `PacketizeSmall` entered → no connection-table match → dump the table's `+0x14` playerIds and `+0x10` states at examine time and compare against `CNWSPlayer+0x48`; the `+0xa00` fallback firing corroborates the no-match reading from the compression side. The return value does NOT discriminate anywhere in the chain — do not read it as delivery proof. `player_examine` stays DO NOT SHIP.

NEXT: (1) tap-window trace per `rig/send_wrapper_trace.gdb` (Saskia's call); (2) client-side raw-frame dump during an examine window (no attach needed, any in-world seat); (3) flags=1 + own-oid cast check (remaining cast leg after the flags=0 live check).

## Eighth pass (2026-12-07 14:05–14:15 CT): examine follow-up — the sender SENDS the (0x1B) reply 3/3; the seat still records nothing

The fourth pass concluded the (0x1B) reply "dies INSIDE the sender after entry" — but that was inferred from sender entry + no reply, without seeing the sender's own branches. This pass ran both open legs: (1) a NON-SELF creature target under the tap, and (2) sender-internal breakpoints at the exact early returns.

DESK WORK (spike binary copy /tmp/nwserver.bin, md5 0fa8c362, objdump): the CreatureData sender `_ZN11CNWSMessage41SendServerToPlayerExamineGui_CreatureDataEP10CNWSPlayerj` @ 0x5ce3f0 has exactly three silent early returns after entry, all converging on +0x9f (0x5ce48f; the normal post-send path jumps to +0xa1, so +0x9f fires ONLY on an early return): (A) GetGameObject != SUCCESS (0x5ce48d je +0xc8), (B) the vtable+0x68 call returns NULL (0x5ce4c8 je +0x9f), (C) GetWriteMessage returns 0 (0x5ce7aa je +0x9f). The PlayerInfo+0x24 flag (r15, set at 0x5ce44f–0x5ce459) is consumed ONLY at +0x380 (0x5ce770: test r15d; je 0x5ce78b skips an extra write block) — it does NOT gate the send; the flag path rejoins at GetWriteMessage (0x5cea80 → jmp 0x5ce795). The send itself is `SendServerToPlayerMessage(0x1b)` @ +0x3db (0x5ce7cb). Trace: `rig/examine_sender_trace.py` — six never-stopping breakpoints (SND_ENTER +0x0, SND_GGO_OK +0xc8, SND_68_OK +0xda, SND_FLAG +0x380, SND_SEND +0x3db, SND_FAIL +0x9f), symbol+offset (PIE-safe, per the aq2 lesson).

PROBE: `rig/probe_examine_nonself.py` (nwn-dm-mcp 6bcfddf + this pass), two seats in dmfi_start_area — A = taptest3/legalplayer3, B = bot4/legalplayer4. B in A's roster (oid 0x7fffffe4, Legal4, class 3, age 3.0 s) but NOT in A's object stream (stream entry None — roster oid still works server-side). A examined B three times, 10 s apart, with the sender trace armed. Every examine, identically: SND_ENTER (target_oid=0x7fffffe4) → SND_GGO_OK → SND_68_OK (subobj=0x55ea519b5490, non-NULL) → SND_FLAG r15=0 → **SND_SEND type=0x1b len=342**. SND_FAIL fired 0 times across all three. Totals: ENTER=3, GGO_OK=3, 68_OK=3, SEND=3, FAIL=0. And the seat: **0 (0x1B) replies, 0 raw (0x1B) frames** in all three 10 s windows (kinds deltas only `{'54,2': 2}` / `{'54,2': 1}` — baseline ticks; the raw-frame census would have shown any 0x1B frame, so the recorder-misclassification secondary suspect from pass 4 is closed in its strong form: no (0x1B) frame reaches the session layer at all).

CORRECTION to the fourth pass: the reply does NOT die inside the sender. The sender builds the 342-byte (0x1B) reply and calls SendServerToPlayerMessage 3/3; all three early returns are exonerated (GetGameObject succeeds, +0x68 is non-NULL, GetWriteMessage succeeds), and the PlayerInfo-flag suspect is retired — r15=0 for this seat and the send proceeds down the flag-skipped path anyway. The death is DOWNSTREAM of the sender: inside `SendServerToPlayerMessage` (0x5ad5d0, a large function with many validation branches and an ExoLog Emit call) or in `CNetLayer::SendMessageToPlayer` (called at 0x5ad83d, offset +0x26d from the wrapper's start), or in the client-side receive path. The seat demonstrably receives other traffic in the same windows, so this is not a dead connection.

FINDING: for a protocol-seat examine, non-self as well as self, the server SENDS the reply and the seat never sees it. `player_examine` remains DO NOT SHIP — but the blocker has moved one layer down: the sender is proven, the send wrapper / net layer is now the suspect. Note for the next dig: the SND_FLAG r15=0 reading does not split NULL-PlayerInfo from flag=0 (GetPlayerInfo returning NULL also leaves r15=0) — an open wrinkle, not blocking, since the send proceeds either way.

NEXT: (1) desk-read `SendServerToPlayerMessage` @ 0x5ad5d0 (its validation branches; the net-layer call sits at +0x26d) and trace entry / +0x26d / return during one examine to name whether the drop is in the wrapper or the net layer; (2) Glimmer implements the 20 s cast-only settle in nwn-dm-mcp — DONE as draft PR #25 (feat/cast-settle-wait, 4c77ce1, suite 30/30, posted #dev 13:59:58 CT; the live in-world cast check after deploy is Saskia's deploy lane).

## Ninth pass (2026-12-07 15:30–16:15 CT, Lane 3): the Use executor traced end to end — the node does not drop; the far Use starves behind a walk that never happens

Passes 5–7 established the observable (settled Use queues, then nothing) but split on mechanism and never watched the executor. This pass traced one settled Use end to end under the tap with creature-filtered breakpoints, on three target geometries. It corrects the framing of passes 5–7: there is no silent node drop on the Use path.

DESK WORK (spike binary copy /tmp/nwserver.bin, md5 0fa8c362, objdump + nm): `AIActionUseObject` @ 0x582130 (node params p0 @+0x38, p1 @+0x40, p2 @+0x48). Branch map: p2 != 0 → timer path (now < p1 → IN_PROGRESS; now ≥ p1 → COMPLETE). p2 == 0 → GetGameObject(p0); failure → FAILED. Main body @ +0x6d0 (0x582800): target vtable+0x28 NULL → FAILED; GetDead/GetIsPCDying gates; `GetIsInUseRange` @ 0x46b8f0 called at +0x5c2, result tested at **+0x5c7**. In range: placeable → +0x938; item → +0xa60; other → **+0x60b: node p2=1, p1 = now + 500 ms, return IN_PROGRESS** (a timed silent completion). NOT in range → **+0xae7**: GetUseRange, then AddActionToFront(40) (a Use copy), AddActionToFront(49), AddActionToFront(17), `CNWSCreature::AddMoveToPointActionToFront` @ 0x452250, then COMPLETE for the original node. So a far Use CONVERTS into a front-loaded walk sequence in the Use's own group: **[MoveToPoint(1), MoveToObject(17), 49, Use-copy(40)]**, with Wait(30, 0.1 s) nodes appearing in the cycle. Action ids pinned from the RunActions jump table (0xb42ae0) + live dumps: 1 = MoveToPoint (9 params; destination + target oid + range float), 17 = MoveToObject (6 params: target oid, 1, 0.900, 1.000, 1, 0 — the 0.9/1.0 standoff floats), 30 = Wait (p0 float seconds), 40 = UseObject. Executor result codes: IN_PROGRESS=1, COMPLETE=2, FAILED=3 (globals 0xb42038–40). `AIActionMoveToPoint` @ 0x4b4ad0 has a client-object branch that constructs a CNWSForcedAction (site +0x232) and posts it via CServerAIMaster::AddEventDeltaTime; `CNWSCreature::ForceMoveToPoint` is its consumer.

TRACE RIG: `rig/use_exec_trace.py` — never-stopping breakpoints, all filtered to the probe creature (pointer learned from the AddUseObjectAction hit): USEADD, AQADD (AddAction id 40), EXEC (AIActionUseObject entry, node + params), RANGE (the +0x5c7 result), NORANGE (+0xae7), DELAYSET (+0x60b), FRONT (AddActionToFront), MOVEADD, MOVEEXEC (AIActionMoveToPoint entry), FORCEMOVE (ForceMoveToPoint entry), MOVEBRANCH (the +0x232 forced-action site), DTOR (node destructor, ids 1/17/40/49/51), Q (UpdateActionQueue watcher: queue count + cur_action on change). Symbol+offset specs only. Probes: `rig/probe_use_exec.py` (stone, far), `rig/probe_use_exec_creature.py`, `rig/probe_use_exec_arrive.py`, `rig/probe_use_exec_inrange.py`, `rig/probe_use_exec_stone_dbseat.py`. All Uses: settled ≥ 20 s, bit 0x40. Parallel lanes were cycling the same seats all afternoon; the probes carry connect-retry loops for that reason.

RUN 1+2 — STONE, FAR (A = taptest3 at the entry cluster (40.7, 17.0), stone oid 0x1a56 at (35.41, 47.39), ~31 m; two identical runs 15:37 and 15:49 CT): USEADD → AQADD(40) → EXEC (p2=0) → **RANGE in_range=0 → NORANGE** → FRONT 40/49/17 + MOVEADD → FRONT 1. Then the walk sequence **loops for the full 75 s**: MOVEEXEC 1,014 / 1,068 hits, MOVEADD 321 / 341, FRONT 1,122 / 1,154 (≈ 4.3 conversion cycles/s); queue count pinned at 4–5, head node Wait(30) 0.1 s; the Use-copy never becomes current. **FORCEMOVE 0 hits, MOVEBRANCH 0 hits in both runs** — the executor never enters its forced-action branch and no forced move is ever issued. A's position never changes (DB row + trace). No dialog kinds, no server texts (run 1's single (49,3) census frame is a roster push for another lane's character — (0x31,0x03) is the player-list message, not a forced-action frame). The arrive variant (bridge move onto the stone mid-loop) changed nothing: the loop ran on (the bridge move did not relocate the PC — see the side finding below).

RUN 3 — CREATURE, IN RANGE (A = taptest3, B = bot4/Legal4; B's saved landing is the dais (55.6, 35.6), A bridge-moved to the dais (54, 34), ~2.3 m apart): 21:56:34.567Z USEADD (target B 0x7fffffe4) → EXEC → RANGE 0 → NORANGE → conversion (FRONT×4, MOVEADD×1) → move churn (MOVEEXEC 373) → **21:56:37.861Z the Use-copy EXECs with RANGE in_range=1 → DELAYSET** → timer-path EXECs (p2=1) at .871/.882 → node COMPLETE; queue count 0 at +10 s and +25 s. An in-range Use on a creature EXECUTES and completes — silently, which is correct: using a creature with no use-handling is a no-op. **This corrects passes 5/6**: the "node removed within ~6 s with no effect" was this completion, not a drop; and the pass-5/6 geometry premise was wrong — B lands at its saved dais position, not the entry cluster, so A and B were ~2.3 m apart, not 21 m. (The client-side `use_object_witnessed` missed in this run although USEADD provably fired — the (5,1) witness matching is unreliable per login, third data point; the tap is ground truth.)

RUN 4 — STONE, IN RANGE (A = taptest3; saved location seeded to the stone standoff (35.41, 46.39) in arc1_player_location before entry — the module restores entry position from that table, LOCPERSIST; the bridge move would not position the PC, see below): 22:11:40.179Z USEADD → EXEC → RANGE 0 → NORANGE → conversion → **the walk sequence COMPLETED in ~0.9 s** (MOVEEXEC 108; queue 4 → 1 → 0 across 22:11:40.461→41.683Z; A's logout row reads (35.40, 48.38) — the creature was relocated ~2 m to the stone's north side) → **22:11:41.101Z Use-copy EXEC, RANGE in_range=1 → DELAYSET (+0x60b timed branch)** → timer EXECs every ~10 ms → **COMPLETE ≈ 22:11:41.6Z**; dumps at +7 s and +20 s: count=0. An in-range placeable Use EXECUTES and COMPLETES. Residual: **no dialog frames and no server text reached the seat** — the stone's conversation did not open on the wire even though the Use completed, and it completed through the +0x60b timed branch, not the +0x938 placeable branch the static read predicted. Whether the +0x60b completion fires the placeable's OnUsed for a real client too (same code path — plausibly the stone's dialog has other gates), or a classification check upstream routes this seat differently, is the one open Use question; it is a dialog question now, not an executor question.

SIDE FINDING (bridge move): bridge `move` rows reported `done` in 4/4 attempts this pass but relocated the taptest3 PC in at most one (the creature run's geometry) — jumps onto the stone, onto its server-computed standoff point (35.409, 46.385 — read from the MoveToPoint node's own params), and a mid-loop jump all left RANGE=0. Lane 4 reported the same behavior independently the same afternoon (bridge move/jump rows report done but do not relocate player PCs; actor-tag resolution intermittent; filed as tim4net/nwn-dm-mcp #27). The reliable positioning tool is the arc1_player_location seed before entry (Run 4). taptest3's row was restored to the entry cluster (40.7, 17.0) after Run 4.

FINDING — THE DROP POINT: the queued Use node is never dropped by validation, ownership, area, or gate checks. `AddUseObjectAction`'s +0xec gate was open in every run (f_ec=1) and the node executes immediately. The far Use's death is **starvation behind the walk conversion**: `AIActionUseObject`'s NORANGE branch (+0xae7) converts it to [MoveToPoint(1), MoveToObject(17), 49, Use-copy(40)], and `AIActionMoveToPoint` (with MoveToObject) **re-queues that sequence indefinitely — ~320 cycles in 75 s — without producing any locomotion and without ever taking its forced-action branch** (ForceMoveToPoint: 0 hits across all runs). PC locomotion is client-driven: the executor waits for movement the protocol client never supplies (no WalkTo/position input follows the Use), so the Use-copy behind the move never runs. Short hops are different: at ~1–2 m the same sequence completes server-side in <1 s (Runs 3–4). Consequences: (1) `player_use` is EXECUTION-PROVEN for in-range targets (creature + placeable) — the queue-level-only shipping note can be upgraded for the in-range case; (2) far Use is blocked on **client locomotion**, the same gap as native walk — the fix is not a Use-frame change: after a far Use, the client must walk itself to the target's use point (the server computes it — the MoveToPoint node's params carried (35.409, 46.385) for the stone) and the queued Use-copy then fires in-range, as Runs 3–4 prove; (3) the settle wait stays CAST-ONLY — Use executes immediately whenever it can execute at all, and no Use leg needs a settle. The tap was left in trace-only mode (all Lane 3 breakpoints deleted via use_exec_off(); base tap untouched); seats restored (taptest3 row back at the entry cluster; bot4 never moved).

NEXT: (1) client locomotion (native walk) is now the single blocker for far Use as well as for walk-to-point gameplay — it should be scoped as one lane covering both; (2) the stone-dialog residual: one traced in-range stone Use with a breakpoint on the placeable's OnUsed script entry (or a desk-read of the +0x938 vs +0x60b classification) to say whether the +0x60b completion is dialog-hollow for every client or only for this seat; (3) bridge move reliability is Lane 4's #27 — the DB-seed positioning method is documented here for any lane that needs a PC at an exact spot.

## Tenth pass (2026-12-07 15:27–17:00 CT, Lane 2): examine CLOSED — the reply was compressed all along, and a starved ack window hid it when another player was near

Pass 8 exonerated the sender (the 342-byte (0x1B) reply is built and handed to `SendServerToPlayerMessage` 3/3) and pointed downstream. This pass worked the path packet-by-packet, no tap (Lane 3 held it), and found TWO client-side drops stacked on each other. `player_examine` is unblocked; the reply now records live for self and non-self targets.

EVIDENCE CHAIN: (1) tcpdump on the spike's loopback + a transport-logging probe (`rig/probe_examine_lane2.py`, two seats): each examine drew exactly ONE server→seat frame ~0.1 s after the send — frame type **0x0F**, which the seat's hold loop does not handle (it dispatches only 0x0A/0x4A), so the frame was dropped before any logging: the "zero raw frames" of passes 1–8. (2) The 0x0F payloads open with a u32 LE uncompressed size — 342 for the non-self panel, matching pass 8's SND_SEND len=342 — followed by deflate data; repeats of the same panel arrive as 15-byte frames (4 size + 11 deflate) ending in the `00 00 ff ff` sync-flush tail. (3) Desk work on the binary: `CNetLayerInternal::UncompressMessage` @ 0x29b560 tests frame-type bit 0x04 (compressed), reads the LE u32 at the payload head, and calls `z_inflate` ONCE on the connection's persistent z_stream (per-window inflate at +0x958, `z_inflateInit_`/`z_inflateReset` in `CNetLayerWindow::InitializeCompressionBuffers` @ 0x294820) with avail_out = the announced size; it is called from `CNetLayerWindow::UnpacketizeFullMessages`, i.e. after fragment reassembly. (4) A from-connect capture (`rig/probe_examine_lane2d.py`, class-level recv patch) replayed offline: **one persistent zlib stream per connection**; a compressed message = a 0x0F frame ([u32 size] + deflate bytes) plus **0x08 continuation fragments** when it spans frames ([8:10] = the message's frame count; fragments are capped at 948 payload bytes); the compressor sync-flushes per message and never resets, so later messages back-reference earlier plaintext. All 21 compressed messages of the captured connection inflated to their exact announced sizes, including the 8404-byte (3, 0x01) entry message (4 fragments) and three (0x1B, 0x03) self-examine replies (356-byte bundles). Two more forms pinned from live buffers: **0x0E** = standalone compressed message (complete fresh zlib stream in one frame, own header; verified standalone-decodable, EOF-exact), and the **0x40 bit** (0x4F/0x48/0x4E) = the reliable-window copy — the server retransmits unacknowledged compressed frames with 0x40 set, same frame ids, every ~3.5 s.

THE SECOND DROP (why solo self-examines were the only ones ever seen): with another player in the area, part of the entry traffic rides the server's reliable window. The seat's ack tracker only advanced `_last_ack` when a buffer's LEADING frame id exactly matched the next expected id; batched datagrams (later frame headers are zeroed) and fragmented/compressed arrivals starve that rule on the first gap. The ack froze (observed stuck at 10 while frames reached 29+), the server retransmitted the entry set (fids 11–18) endlessly — first as 0x0F, then as 0x4F — and NEW reliable deliveries, the examine reply among them, were never sent. Proven by contrapositive: a probe that forced `_last_ack` to the highest received id cleared the jam and both replies (non-self + self) recorded within seconds; with the tracker fixed properly (below), the clean verification run recorded both non-self replies with the ack advancing on its own (last_ack=33, z_errors=0).

FIX (nwn-dm-mcp, this commit; suite 31/31 incl. new tests/test_compressed_frames.py): (1) `NWNSession.recv_plaintext` now expands compressed frames via `_expand_compressed` — persistent-stream segments (0x0F start + sequential 0x08 continuations) and standalone 0x0E frames are replaced in place by plain data frames (0x0A, or 0x4A when the 0x40 bit was set) carrying the inflated bundle, checksum recomputed, frame id/ack preserved. Expansions are deduplicated by frame id and a continuation is only accepted with the open segment's next sequential id, so a reliable-window retransmission can neither re-dispatch a message nor desync the stream; a bad segment counts `z_errors` and receive continues. (2) The hold loop's ack tracker now registers EVERY frame id in each buffer (`_buffer_frame_ids`) and advances the ack cumulatively to the highest id received (`_note_server_frame`, wrap-aware). Side effect, intended: the seats now also receive the compressed (5, 0x01) object-stream and (3, 0x01)/(4, 0x01) entry traffic they were silently missing — perception gets richer for free. The fix was also applied to the deployed rig tree on xps-1 (~/nwn-dm-mcp), whose session.py is an older variant; the repo remains canonical (the deployed tree's pre-existing drift — e.g. no `_maybe_mark_in_world` latching — is unchanged and still owed a reconciliation).

VERIFICATION (live, spike, patched scratch copy of the deployed tree, then the deployed tree itself): seat A (playbot2) examined seat B (bot4, non-self) twice past the settle — **examine_replies: 2, both (0x1B, 0x03), body 334 bytes**; a paired run also recorded the self reply (348 bytes). Golden replay test pins the full captured connection (126 buffers → 21 messages inflated, 3 examine replies, 0 errors).

NEXT: (1) `player_examine` ships — the DO NOT SHIP note is lifted; the (0x1B) body parser (ExamineGui panel fields) is the remaining examine work and is now possible from recorded bodies. (2) Glimmer's PR #26 send-wrapper dig is moot for examine — the +0x26d suspect is retired: the wrapper sent fine; the drop was ours, twice. (3) The ack-window behavior deserves a line in INWORLD.md's hold-loop section when it is next revised (not done here).

## Eleventh pass (2026-12-07 17:05–17:35 CT, open-loops session): stone-dialog residual — desk read + re-probe on the fixed seat; the dialog genuinely does not open

DESK WORK (spike binary copy /tmp/nwserver.bin, md5 0fa8c362, objdump): `AIActionUseObject` @0x582130. The in-range classification at 0x58271d reads the target's type byte (+0xc): PLACEABLE → +0x938 (0x582a68); ITEM → +0xa60 (0x582b90); anything else → +0x60b DELAYSET (node p2=1, p1 = now + 500 ms, return IN_PROGRESS). The +0x938 placeable branch, after its guard chain (+0x25c / +0x3ac / +0x3cc / +0x4f0, with the +0x4f0==0 path going straight there), builds a `CScriptEvent` with id 25 (0x19) and posts it via `CServerAIMaster::AddEventDeltaTime` (EVENT_SIGNAL_EVENT) at 0x582ec2, then jumps to 0x582734 (+0x604) which falls into the +0x60b DELAYSET. **The +0x938 placeable path and the generic path converge on the same timer completion** — Lane 3's DELAYSET breakpoint cannot tell them apart. CORRECTION to the ninth pass's framing: Run 4's "completed via +0x60b" does NOT prove the stone skipped its placeable branch; it is consistent with +0x938 having posted event 25.

The (6,0x0B) handler @0x6661f0 pins the bool mapping: it reads OBJECTID, then two ReadBOOLs — the FIRST bool (r15d) is the close-inventory flag (set at 0x66624e when 1), the SECOND bool (-0xa8(%rbp)) == 1 jumps to 0x66766e (the CScriptEvent 0x2a path). The bit-region byte carries close_inventory at mask 0x80 (read first) and left_click at mask 0x40 (read second) — matching protocol.py's docstring. Our 0x40 Use sets left_click, so the 0x2a event fires at input time AND event 25 fires when the action executes in-range — exactly as for a GUI left-click. The frame form is exonerated: no bit change rescues the dialog.

RE-PROBE (`rig/probe_use_stone_reprobe.py`, tap-free, FIXED seat — Lane 2's compression + ack fix live in the deployed rig tree): taptest3 seeded at the stone standoff (35.41, 46.39) pre-entry, settled 20 s, Use bit 0x40 on stone oid 0x1a56 (bridge inspect row 213, `oid:1a56 type:64 loc:dmfi_start_area:35.41:47.39:0.00`), 60 s watch. Result: kinds delta `{'5,1': 4, '54,2': 11}` — baseline ticks only; server texts `[]`; 4 census events, all baseline. **NO dialog frames, NO server text.** The PC DID relocate to (35.40, 48.38) — the walk completed server-side, same as Run 4, so the Use executed in-range. The `use_object_witnessed` missed again (third consecutive miss for the stone Use — the (5,1) mask-0x42 broadcast is unreliable; the relocation is the execution proof). Seat disconnected clean; saved location restored to the entry cluster (40.7, 17.0).

This eliminates the Lane-2 confound: the seat now receives compressed traffic (examine replies verified live 17:00 CT), so a dialog frame riding the compressed path would have been recorded. The dialog genuinely does not open on the wire for the protocol seat's Use. Probe-side note: the first run of this probe crashed AFTER the watch on a probe bug (`db_location` selected a nonexistent `area` column — results lost, seat left connected, location left seeded); fixed (column dropped, try/finally disconnect + restore) and re-run — the re-run above is the verdict.

NEXT: the dialog trigger is now a module/script question, not a client one — read the stone instance's OnUsed script resref from `dmfi_start_area.git` (the instance is in there — grep confirms `x3_plc_gg001`; the stock `gff_dump.py` truncates the placeable list, so it needs a deeper GFF walk) and check whether it gates on quest/character state: Lueur opened it via GUI Dec 3, taptest3/legalplayer3 holds no Arc 1 state. Alternative probe: a different scripted placeable with no prerequisites, or the same stone Use from a character holding the prerequisite state.

## Twelfth pass (2026-12-07 17:45–18:10 CT): the stone module read — there is no OnUsed script and no gate; gate (3) CLOSED

Route: the 17:35 campaign session left this read queued behind an execution-risk check; Tim's standing rule (Dec 5 door-dump precedent, restated Dec 6) is that the check does not block work on his own NWN module on his own machine, so the read was taken directly over the xps-1 SSH wrapper, on a fresh copy of the running module (`~/nwn-work/stone-read-20261207/test-copy.mod`, MD5 65c83fc2953bdb9e80745b9668f353e3 — the live pack). Extracted with `nwn_erf -f <mod> -x`; converted with `nwn_gff -i <file> -k json`. Running spike untouched; no restart, no install.

STONE INSTANCE (`dmfi_start_area.git`, Placeable List index 129 of 133): tag `x3_plc_gg001`, "The Real Heroes' Stone", pos (35.409, 47.385) — the exact coords the bridge inspect returned for oid 0x1a56. **Conversation = "", OnUsed = "", OnClick = "".** Useable = 1, Plot = 1. The instance wires NO dialog and NO script.

STONE BLUEPRINT (`x3_plc_gg001.utp`, base game data — it is NOT in the module or any hak; extracted from the container's `nwn_base.key` via `nwn_resman_cat --root`, after copying `/nwn/data/data` (209 MB) + `/nwn/data/lang` out with `podman cp`): **Conversation = "", OnUsed = "", OnClick = ""**; Useable = 0 (the instance overrides to 1). The blueprint wires nothing either. There is no OnUsed resref to read and therefore no gate to evaluate — no quest state, no character state, nothing.

The journal is a red herring, proven separately: "Horses and the Stone" (journal tag `horses`) is granted by the AREA's OnEnter script `dmfi_start_area.nss` (area `.are` OnEnter = `dmfi_start_area`), which hands every entering PC the same unconditional set — welcome, rules, class, skills, character, death, pvp, horses (PC_1–6, 8, 9). No condition, no stone involvement. The Dec 3 party received it on area entry, not from the stone.

Also ruled out: the area's only trigger is `dmfi_start_strip_player` at (75.0, 79.0), OnEnter = `dmfi_start_area` — far from the dais and not a dialog. The area's 5 placed creatures are all far from the dais (nearest the Settings Adjuster at (75.2, 55.3)); no blonde speaker NPC stands at the stone. `bhh_chat.nss` (typing "horse" opens `bhh_horse_menu`) exists in the module but is called by NOTHING — `rgx_chat` chains only `prc_onplayerchat` + `dmfi_onplychat` — so it cannot be the Dec 3 cutscene either.

VERDICT: **gating does not explain the missing dialog, because there is no dialog and no gate.** The stone is a credits plaque: Examine shows the credits (the Description field, confirmed in the .git dump), Use executes and does nothing — exactly what the protocol seat does. The protocol seat is behaving correctly; this was never a protocol-client defect. The Dec 3 GUI cutscene cannot have come from the stone's wiring, and its source was never identified in the record (face captured, words not captured); the journal half of that attribution is now proven wrong. Glimmer's gate (3) is CLOSED. If the crew wants the stone to open a dialog, that is new content (set Conversation on the stone instance) — a design call, not a bug fix. The "same stone Use from a character holding prerequisite state" alternative probe is moot: there is no prerequisite state to hold.

Work dir on xps-1: `~/nwn-work/stone-read-20261207/` (test-copy.mod, extract/, nwnroot/ base-data copy, x3_plc_gg001.utp + .json).

## Thirteenth pass (2026-12-08 01:35–01:55 CT, campaign session): Célie dialog-open probe — the conversation does NOT open for a protocol seat's in-range Use on a dialog-bearing creature

R1 is closed by verdict (the greeting cannot be witnessed from a protocol seat: the area OnEnter does not fire on a login-restore). The next question was whether a conversation OPENS at all for a protocol seat's in-range Use on a creature that HAS a dialog — the stone tests cannot answer it, because the stone has no dialog (twelfth pass). Célie does: `rgx_celie.dlg`, 8 entries, 8 replies; placed instance tag `RGX_MOUTHPIECE`, TemplateResRef `rgx_celie`, at (32.0, 98.0) in `riverthrowvillag`, Conversation `rgx_celie`, ScriptDialogue `no_ai_cnv` — read from the 65c83fc2 extract on xps-1, not guessed.

PROBE (`rig/probe_celie_use.py`, tap-free, FIXED seat): taptest3/legalplayer3 seeded to Market Square 1 m east of Célie (33.0, 98.0), facing west (180.0); connected first try 01:44:00 CT (playbot3 cdkey, in-world immediately); settled 20 s; bridge inspect row 216 resolved `oid:4dd3 type:1 loc:RiverthrowVillageSquare:32.00:98.00:0.00` (type 1 = creature; loc exactly the module-data coords — inspect live again). Use bit 0x40 on oid 0x4dd3 at 01:44:24 CT; 60 s watch. Result: kinds delta `{'5,1': 49, '54,2': 11, '22,0': 6}`; server texts `[]`; no quest rows for taptest3; `arc1_quest_state` still 34; no RGX/ARC1 lines for taptest3 in the spike log. The PC DID relocate 33.0 → 33.8 (walk-completion, same signature as the stone Run 4) — the Use EXECUTED in-range. `use_object_witnessed` missed again (fourth consecutive miss; the (5,1) mask-0x42 broadcast is unreliable — relocation is the execution proof).

The (22,0) frames: six 7-byte server→client frames (dir 0x50), bodies `e64d00802a0061` / `...63` / `e84d0080240063` / `...230061` / `...230063`, arriving at +7.2 / +14.0 / +24.8 / +34.0 / +38.2 / +62.0 s into the watch — a periodic ~10 s cadence, NOT a dialog open. A conversation opening fires once, immediately, carrying the entry text; nothing like that arrived in 60 s. Best reading: ambient creature traffic as the Use-copy executes/idles. Exact decoding is an open residual, not a dialog.

VERDICT: **the conversation does not open on the wire for a protocol seat's in-range Use, even on a dialog-bearing creature.** The Use executor is exonerated (again); the module side is exonerated (GUI walks open Célie's dialog — Nov 25 Deck playtest ran her full conversation to arc1_dogs; the .dlg is real and wired); the gap is protocol-seat-side, between the Use-copy completing and any conversation starting. The eleventh pass's desk read covered the placeable +0x938 branch (CScriptEvent 25 → DELAYSET); the creature path's conversation-start step is the open question.

CONSEQUENCE for run #94: talk legs R2–R7 stay blocked. The missing dialog-reply tool is now MOOT until a dialog opens — build order is dialog-open first, reply tool second (no `player_dialog` verb exists in server.py; the tool list has no reply-selection path). Next step: a desk/tap read of the creature Use-copy completion path (what `AIActionUseObject` does after DELAYSET for a creature target — does it post the conversation-start event, and for whom), or a tap trace of a GUI client's Célie Use for comparison.

Probe-side notes: the first run's results were lost — the xps-1 SSH wrapper broke mid-watch and the probe's `log()` printed to stdout BEFORE writing the file, so the BrokenPipeError killed the result lines (the seat still disconnected cleanly and the row was restored by the finally). Fixed (`log()` writes the file first, print guarded) and re-run detached via `systemd-run --user --scope` with output to a file; the re-run above is the verdict (PROBE-EXIT=0). Seed/restore discipline held both runs: taptest3's row restored to the entry cluster (dmfi_start_area, 40.7, 17.0, facing 271.0), verified by re-read; Tharivol undisturbed throughout (in-world holding, "2 players left" after taptest3's clean Left 07:46:23 UTC). Witness: `~/tapwork/celie_use_0135b.json` on xps-1.

## Sixteenth pass (2026-12-08 02:05–02:35 CT, open-loops session): Célie Dialog re-probe — the conversation OPENS live on (6, 0x08); R2–R7 unblocked at the verb level

Numbering note: passes 14 (player_examine gate, nwn-dm-mcp PR #30) and 15 (player_dialog desk read, PR #31) live on Glimmer's branches; this pass is the live proof of 15, recorded on main.

DESK READ (this run, spike binary copy `/home/saskia/binwork/nwserver`): Glimmer's (6, 0x08) claim VERIFIED independently. Input dispatcher (`HandlePlayerToServerInputMessage` @0x6655b0, jump table base 0xb4d76c, minor <= 0x26): minor 0x08 -> 0x666e20 (table validated against 0x0B -> 0x6661f0 Use handler, 0x12 -> cast, 0x0D -> rest). The (6, 0x08) handler reads OBJECTID only, resolves the target, checks `GetAIStateReaction`, queues action 24 (`AddAction` 0x18) via `ActionManager(8)`. `AIActionDialogObject` @0x572690 walks the PC into `MAX_OBJECT_CONVERSATION_DISTANCE` (ref @0x572faa) then posts `CScriptEvent` 7 to the target (event id 7, integers + dialog-resref string, `AddEventDeltaTime`, delivery target = the r8d oid) — event 7 fires the target's OnConversation script; `no_ai_cnv` calls `BeginConversation()` when `GetListenPatternNumber()==-1`; `BeginConversation` is the ONLY caller of `CNWSObject::StartDialog` (two call sites, both @0x6cd740). CORRECTION to this run's earlier inference: the (6, 0x0B) left-click `CScriptEvent` 42 (0x2a, posted to the target at input time, 0x66766e) is real but is NOT the dialog trigger — the trigger is event 7, posted by the dialog action, which only (6, 0x08) queues. The client-to-server dialog message handles ONLY subtype 3 (reply selection -> `ReplyDialog`); there is no client-initiated dialog-start message — the open must arrive server-side. Wire kinds pinned against the examine sender (`SendServerToPlayerMessage`: edx=major, ecx=minor; examine passes edx=0x1B, ecx=3, matching the live (27,3)): dialog entry = (20,1), replies = major 0x14; the dialog family is major 0x14.

PR #31 VERIFIED on GitHub this run (draft OPEN, feat/player-dialog-verb @77c27e2, base feat/player-examine-verb, 408 additions, 6 files) + suite 34/34 run locally on the branch (test files as scripts) + diff vs the #30 branch is dialog-only. Deployed to the xps-1 probe tree (`protocol.py` + `session.py` from 77c27e2, md5-verified, py_compile OK; backups `.bak-predialog-20261208`; `server.py` NOT deployed — the MCP tool registration rides the seat-driver deploy at the free-spike window). The deployed tree was stale (Dec 7 05:16) — the deploy brings it to main+dialog; no local-only content found in the replaced files (diff vs main showed only staleness).

PROBE (`rig/probe_celie_dialog.py`, tap-free, detached systemd-run): taptest3 seeded 1 m from Célie (33.0, 98.0), connected first try 02:23:27 CT, bridge inspect row 217 resolved `oid:4dd3`; settled 20 s; Dialog (6, 0x08) at 02:23:47 CT. VERDICT: OPENED — `dialog_witnessed` returned opened=True with a (20,1) entry 0.06 s after the send and a (20,2) replies frame right behind; kinds delta `{'54,2': 1, '20,1': 1, '20,2': 1}`; server texts `[]`; PC did not move (already in range); seat disconnected clean, row restored to entry cluster. Entry text (185-byte (20,1) body, trailing byte 0x83): "Well, look who crawled back into Market Square all at once. Buy a lucky root before you talk to me, because whatever's trailing you is already ruining my morning trade." Replies (283-byte (20,2) body, 5 replies, indices 0-4): "Did you tie that new gris-gris bag on the oak?", "What have people been saying about the dead livestock?", "Are folks buying charms against the rougarou?", "Do you know anything about silver freight coming through town?", "That's all for now." Witness: `~/tapwork/celie_dialog_0205.json` on xps-1. Tharivol undisturbed (seat row ticked 02:25:08 CT, position unchanged).

CONSEQUENCE: R2–R7 are unblocked at the verb level — the talk legs can now be driven through `player_dialog`; reply selection is the next leg (the dialog-reply tool, sequenced second per pass 15). The (20,1)/(20,2) bodies above are the parse fixtures for it.

## Seventeenth pass (2026-12-08 03:05–03:20 CT, open-loops session): Célie dialog REPLY selection — PROVEN live; the trailing zero byte is structural

DESK READ (this run, spike binary copy `/home/saskia/binwork/nwserver`): `CNWSMessage::HandlePlayerToServerDialogMessage` @0x659690 handles ONLY subtype 3 and reads, in order, `ReadOBJECTIDServer` (target oid), `ReadDWORD(32)` (reply index — `HandleReply` bounds-checks it against the current entry's reply count at +0x30, then indexes the entry's reply array by it, so the client sends the reply's POSITION, 0-based), `ReadBYTE(1, 8)` (flag — 0 = normal reply, entry check enforced; nonzero only logs via ExoLog and proceeds), `ReadDWORD(32)` (entry index — must equal the dialog's current entry, +0x70, when flag is 0; +0x74 must still be -1, i.e. no reply chosen yet for this entry). `CNWSDialog::HandleReply` @0x6547f0 then advances the dialog to the reply's next entry (reply struct +0x28). `CNWSObject::ReplyDialog` @0x56be00 is the thin wrapper (player id from the seat, dialog from the target's +0x58). The client message is therefore (major 0x14, subtype 3): OBJECTID + DWORD reply_index + BYTE flag(0) + DWORD entry_index — length-fielded like every other client message, AND with the trailing zero byte every other input builder carries. The (20,2) replies frame parses as: DWORD entry_index, OBJECTID player, DWORD count, then per reply DWORD x + DWORD len + text bytes, then DWORD + 1 tail byte (root frame tail `0600000040`). The per-reply DWORD x is NOT the position (root replies carry x = 0,0,2,3,4; entry-1 replies both x = 0) — its semantics are unpinned and irrelevant to the send, which uses the position. The (20,1) entry frame is 3x OBJECTID + DWORD len + text + 1 tail byte (0x83 on the root entry).

PROBE RUN 1 (`rig/probe_celie_dialog_reply.py`, tap-free, detached systemd-run): same seed/connect/inspect/settle as pass 16; dialog opened again (entry + 5 replies, entry_index 0); reply 0 sent as a 13-byte body with NO trailing byte (`70 14 03 0f000000 d34d0000 00000000 00 00000000`) — 30 s watch drew NO dialog frames (kinds delta `{'5,1': 19, '54,2': 5, '22,0': 2}`), no server texts. The handler gates on MessageReadOverflow/Underflow after its reads, so the 13-byte form is silently dropped — the trailing byte is structural, exactly as for the (6, x) input verbs.

PROBE RUN 2 (same script, trailing zero byte appended — 14-byte body `70 14 03 14000000 d34d0000 00000000 00 00000000 00`): reply 0 ("Did you tie that new gris-gris bag on the oak?") sent 03:13:59 CT; 0.21 s later a new (20,1) entry + (20,2) replies arrived — VERDICT: the reply ADVANCED the dialog. Next entry (index 1): "If I'd tied it, I'd have charged you two silver a knot and used better stitching. That's Tante Eulalie's old hitch on fresh red ribbon, stuffed with bayou moss still wet from the Cypress Edge." Next replies (entry_index 1, 2 replies): "Let me ask about something else.", "That's all for now." A second selection (index 0 at entry 1 — the "ask about something else" line, taken because the probe's exit picker read the frame x instead of the position) advanced AGAIN 0.13 s later to entry 7, a hub: "What else? My stall's open and my patience ain't endless — ask quick." with the 5 root replies again. Reply selection is therefore proven live TWICE over (root -> 1, 1 -> 7 hub). The seat disconnected mid-dialog at entry 7 (dialog state is per-connection; no close frame captured — the exit leg mis-selected on the x/position confusion, fix the picker to use the position). Corollary: each successful reply selection is accompanied by one (9,12) frame (seen after both sends, never after the open) — unidentified, recorded, not claimed. Witness: `~/tapwork/celie_dialog_reply_0305.json` on xps-1 (run 2 overwrote run 1's file; run 1's negative is recorded here). Tharivol undisturbed (seat row ticked 03:07:18 CT during the run).

CONSEQUENCE: the dialog-reply tool's wire shape is closed — (20,3) with the trailing zero byte, position-based reply index, entry index from the (20,2) frame's first DWORD. Glimmer took the fixture-parse leg (her 02:27 post) but STOPPED on an execution-risk check when pulling the a237b00 probe commit — that needs Tim's plain-words clear before she fetches/checks it out; the probe results here are the live agreement her verb builds to ("no guessing"). R2–R7 can now be driven end to end: open via `player_dialog`, advance via the reply verb, close by selecting the exit reply (position of the "That's all for now" line) or by disconnecting.

## Eighteenth pass (2026-12-08 03:35–03:55 CT, campaign session): Célie talk legs R2–R7 DRIVEN live; the (20,3) index is the FULL RepliesList index — pass 17's "position-based" rule CORRECTED

CORRECTION (this pass, proven live twice over): the (20,3) reply DWORD is the reply's index in the entry's FULL RepliesList, NOT its position in the visible list. Run 1 (`rig/probe_celie_talk_legs.py`) sent visible positions and landed exactly one slot early wherever a gated reply precedes: 0->bag/entry 1, 1->hook/entry 5, 2->livestock/entry 2, 3->charms/entry 3, 4->silver/entry 4. The shift is the proof -- entry 0/7's RepliesList is [0 bag, 1 hook(gated), 2 livestock, 3 charms, 4 silver, 5 calf(gated), 6 exit, ...], so visible position N maps to full index N+1 once the hook precedes. Pass 17's "position-based" conclusion was coincidental: bag is full[0] either way, and topic entries 1-4 have no hidden replies, so their hub-returns (position 0) landed correctly. The (20,2) frame's per-reply DWORD x does NOT carry the full index (root x reads 0,0,2,3,4 against full 0,2,3,4,6) -- hypothesis, unpinned: x is the full index of the PREVIOUS visible reply (0,0,2,3,4 fits exactly). Until x is pinned, the reply verb must take the full index from the driver side (the .dlg / module extract), not from the frame. Consequence for the verb build: a visible-position send silently drives the WRONG reply whenever a gated reply precedes it -- no error, no drop, just the wrong entry.

GATED-REPLY BYPASS (observed, not a module bug): HandleReply does NOT re-check the reply's Active condition -- a protocol seat can select a gated reply by full index even when the condition fails. Run 1 selected full index 1 (hook, gated rgx_a1_celcnd) with taptest3 holding no arc1_ribbon stage and reached entry 5 ("Go look at that dead calf..."). No quest effect followed: entry 5's Script `rgx_a1_celie` re-checks the stage before advancing, so the guard lives in the action script, not the reply gate. The display list stays filtered (the (20,2) frame shows only the 5 ungated replies) -- the bypass is selection-side only.

RUN 1 (`rig/probe_celie_talk_legs.py`, tap-free, detached systemd-run): taptest3 seeded (33.0, 98.0), connected first try 03:41:49 CT, inspect row 220 resolved oid 0x4dd3, dialog opened, root replies match .dlg order. Drove visible positions 0,1,2,3 + hub-returns + exit-position-4. Verdicts by CONTENT (all entry texts match rgx_celie.dlg verbatim): bag entry 1 PASS, livestock entry 2 PASS (reached via the R4 step), charms entry 3 PASS (via the R5 step), silver entry 4 PASS (via the exit step), hook entry 5 REACHED (no quest effect), hub returns 4/4 PASS, exit NOT verified (position 4 landed on silver, not the close). Quest state untouched (arc1_quest_state 34 before and after, 0 rows for taptest3). Witness: `~/tapwork/celie_talk_legs_0335.json` on xps-1.

RUN 2 (`rig/probe_celie_talk_legs2.py`, same harness, CORRECTED full indices): R3 livestock (index 2 -> entry 2) PASS, R4 charms (3 -> entry 3) PASS, R5 silver freight (4 -> entry 4) PASS -- the PR #23 acceptance leg, the topic never verified in play before -- R7 calf-direction (5 -> entry 6, "The calf's out past the Cypress Edge fence line...") PASS, hub-returns 4/4 PASS, EXIT (index 6, leads to []) CLOSED -- (9,12) x1, ZERO (20,1)/(20,2) frames in the 10 s watch. All entry texts, reply lists, and hub texts match the .dlg. Quest state untouched (34, taptest3 0). Witness: `~/tapwork/celie_talk_legs2_0350.json` on xps-1. Tharivol undisturbed through both runs (location row ticked 03:47:43 CT, in-world on 8798); spike 0 ERROR lines, module 65c83fc2, Up 19h.

CONSEQUENCE: run #94 Célie retest talk legs now stand R1 closed-by-verdict, R2 PASS, R3 PASS, R4 PASS, R5 PASS, R7 PASS, exit PASS. Only R6's QUEST ADVANCE remains (needs a PC holding arc1_ribbon stage 1 -- the oak examine, which spawns 3 gibberlings in the Square; a dedicated run with a fresh spike window, not while a tester holds in-world). The dialog-reply tool's wire shape is now fully closed: (20,3) + trailing zero byte + FULL RepliesList index + entry index from the (20,2) frame's first DWORD; close by selecting the exit reply's full index (leads to []).

TOOLING NOTES (this pass): (1) An exec-stdin file transfer to xps-1 silently dropped the final ~40 bytes (the `if __name__ == "__main__": main()` block) -- the script then exited 0 with no output and no log. Always md5-verify after a stdin-pipe transfer; scp with the xps-ssh ProxyCommand transferred byte-exact. (2) The (20,1)/(20,2) parser must accept both census events ("body") and dialog_witnessed frames ("body_hex") -- the first run died on a KeyError at the open parse (dialog opened fine; the crash was parse-side only, seat disconnected clean, row restored).

## Nineteenth pass (2026-12-08 04:05–04:35 CT, open-loops session): (20,2) per-reply DWORD PINNED — it IS the full slot index; pass 17's parse was shifted one DWORD

CORRECTION (this pass, proven by binary read + 22/22 frames): the (20,2) per-reply DWORD x IS the reply's index in the entry's FULL RepliesList -- its OWN slot index, not the previous visible reply's. Pass 17's parse missed the gated-count DWORD in the header (entry, player, count, [gated], replies...), so every reply read one DWORD early: the "x" values [0,0,2,3,4] were the shift artifact, and the "tail DWORD 6" was the exit reply's own slot index. The pass-18 hypothesis ("x is the previous visible reply's full index") fit the misparsed data exactly and is WITHDRAWN -- it was an artifact of the shift, not a property of the wire.

DESK READ (this run, spike binary copy `/home/saskia/binwork/nwserver`): `CNWSDialog::SendDialogReplies` @0x653970 builds two arrays over the entry's RepliesList (entry struct 136 bytes, reply count at +0x30, reply struct 48 bytes, Active resref at +0x18, ReplyList index at +0x28): for each slot whose `CheckScript` (Active condition, @0x653160) passes, strings[k] = reply text and indices[k] = the slot index i (0x653bb3: `mov %r12d,(%r14,%r13,4)`, r12d = slot counter), k starting at 1 with indices[0] = -1. A slot whose check FAILS is skipped entirely when its +0x2c field is 0, or stored at the top of the arrays (counted in -0x70) when +0x2c is set; Célie's gated replies (hook, calf) have +0x2c == 0, so none is stored. `CNWSMessage::SendServerToPlayerDialogReplies` @0x5b6280 then writes: DWORD entry index, BOOL (this+0x6c != 0), BOOL (this+0xa4), OBJECTID player, DWORD visible-count, DWORD gated-count, then per reply `WriteCExoLocStringServer` (len + text) + `WriteDWORD` (slot-index), and sends major 0x14 minor 0x02. The two BOOLs are 1-bit writes (`WriteBOOL` -> `WriteUnsigned(value, 1)`, @0x3fa420) into the bit accumulator; the following full-width DWORD write lands at the byte offset (`WriteDWORD` 32-bit fast path @0x3fa506 writes 4 bytes at buffer+byteOffset and never touches the bit offset), clobbering them -- so they occupy no bytes in the frame and the header is exactly 16 bytes. Frame tail: 1 byte after the last reply (locstring tail; 0x40 root/hub, 0xe0 -- once 0xe1 -- on topic entries; (20,1) shows 0x80/0x81/0x83/0x84 -- semantics unpinned, likely the locstring writer's trailing bit-field byte flushed as the final partial byte).

FRAME VERIFICATION (this run, all three witness JSONs on xps-1 re-parsed under the corrected layout + checked against `module-scripts/rgx_celie.dlg.json`): 22/22 (20,2) frames, zero mismatches -- root/hub x = [0,2,3,4,6] (bag/livestock/charms/silver/exit slots), topic entries x = [0,1], gated 0 throughout, tail bytes 0x40/0xe0 (one 0xe1). The old parse's "previous visible reply" rule is refuted by the same data under the corrected layout (the topic entries alone refute it: x = [0,1] is the slots themselves, and the second reply's x = 1 cannot be the first reply's slot under the old rule -- it IS the second reply's own slot).

CONSEQUENCE for the verb build: the driver reads the (20,3) DWORD straight from the (20,2) frame -- no .dlg needed. The pass-18 driver-side rule ("take the full index from the .dlg until x is pinned") is SUPERSEDED; the frame carries the full index per reply. The pass-17 exit-picker wart is closed by the same correction: selecting by the frame DWORD now selects the right reply (it IS the slot index). Parser caveat: if gated-count > 0, extra (len, text, slot-index) pairs follow the visible ones in the frame (the writer loops count+gated times); a parser must read exactly `count` pairs for the visible list and treat any extras as gated entries. The (9,12) corollary is still unidentified (one frame after every successful reply selection, never after the open) -- recorded, not claimed. R6 quest advance still owed (oak examine path, fresh spike window).

CODE (this commit): canonical parsers in `src/nwn_dm_mcp/protocol.py` -- `parse_dialog_replies_frame` + `parse_dialog_entry_frame` (the entry parser drops pass 17's misleading 0x83-strip: the len already excludes the tail byte); the three rig probe scripts now import them (local copies deleted; call sites take the 4-tuple `(entry_index, replies, gated, tail_byte)`; `select_reply` docstrings corrected to FULL index); new `tests/test_dialog_replies_parse.py` with the verbatim captured root + entry-1 frames (the root frame is the regression case for the pass-17 shift) + short-body rejection. Suite 32/32.

## Twentieth pass (2026-12-08 05:05–05:35 CT, open-loops session): (9,12) corollary PINNED — the chosen reply spoken as chat; 11 = overheard, 12 = heard by the dialog player

DESK READ (this run, spike binary copy `/home/saskia/binwork/nwserver`): `CNWSDialog::HandleReply` @0x6547f0 calls `CNWSMessage::SendServerToPlayerChatMultiLangMessage` @0x5b0c10 with channel 8 (`mov $0x8,%esi`) once per ACCEPTED reply — after the bounds/entry checks pass and after `SendServerToPlayerDialogReplyChosen` @0x5b6460. The locstring it sends is the CHOSEN REPLY's text (reply struct +0x8); the recipient list is a 1-element array holding the dialog player's id (HandleReply arg1, the seat's player id; the participant record is a `CNWSDialogPlayer` in the list at dialog+0x60, matched by player id, whose +0x4 becomes dialog+0x7c — the dialog player's creature oid — and whose +0x8 byte becomes dialog+0x78).

`SendServerToPlayerChatMultiLangMessage` (channel 8 ONLY — `cmp $0x8,%sil`, any other channel returns immediately) walks the server player list; for each player in the same area as the speaker (dialog+0x7c oid, via `GetGameObject` + `GetArea`) and within `MAX_OBJECT_CHATTALK_DISTANCE`, it calls the Helper. The heard flag is 1 when the listener's player id (`CNWSPlayer`+0x48) is in the recipient list, 0 otherwise — and non-listed listeners are sent to (as (9,11)) only when the dialog's +0x98 flag is ZERO (5b0d8e: flag nonzero skips them at 5b0d99; flag zero falls through 5b0f11, which zeroes the heard flag and continues to the area/distance checks and the Helper call). So +0x98 reads as a private-conversation flag, not a broadcast flag — its value for Célie's dialog is not established by the probes (no other player was ever in range to overhear).

`SendServerToPlayerChatMultiLang_Helper` @0x5b0ae0 (channel 8 ONLY — `cmp $0x8,%dl`) writes major 9, minor = 11 + heard (`mov 0x18(%rbp),%eax; xor %ecx,%ecx; test %eax,%eax; setne %cl; add $0xb,%ecx`). Body, in order: OBJECTID speaker (dialog+0x7c) written TWICE, `WriteCExoLocStringServer` (the reply text), `WriteCResRef` (17 bytes, reply+0x4c), `WriteBOOL` (0, from HandleReply), OBJECTID (dialog+0x9c — identity unpinned, likely the dialog target's oid). The generic `SendServerToPlayerChatMessage` @0x5b3c20 jump table (base 0xb442a0, decoded this run) sends channel 12 through its default case (`xor %r12d,%r12d; jmp 5b3fab`, the shared tail) — consistent: channel 12 has no dedicated case, it is the generic multilang-chat path, not a chat channel with its own sender.

VERDICT: (9,12) = the PC's chosen reply line, spoken as chat, heard by the dialog player themselves (listed recipient, same area, within chat-talk distance). (9,11) = the same line overheard by other in-range players in the same area. It is the wire echo of the reply just picked — the reason the line shows in the chat log in the GUI client — and a reliable ACCEPTANCE signal for a reply selection: one frame per accepted reply, arriving after the (20,1)/(20,2) pair.

EMPIRICAL SPLIT (all witness JSONs on xps-1, re-checked this run): opens 3/3 with ZERO (9,12) (kinds `{'20,1': 1, '20,2': 1}` / `{'54,2': 1, '20,1': 1, '20,2': 1}`); reply selections 10+/10 with exactly ONE (9,12) each. The other MultiLangMessage callers do not explain the split away: `CNWSDialog::SendDialogEntry` @0x654210 also calls it with channel 8 (entry text, the NPC's line) — but is empirically silent at the open in 3/3 captures, so the entry path's listener list / broadcast flag suppresses it there; the exact gate is NOT traced, recorded not claimed. `CNWSObject::RunDialogOneLiner` and `CNWSDialog::Cleanup` also call MultiLangMessage (not traced). The (9,7) neighbor is unrelated: `SendServerToPlayerAIActionPlaySound` sends major 9 minor 7 (voice-chat bark), a different subsystem that happens to share major 9.

CONSEQUENCE: the (9,12) corollary is CLOSED — no longer unidentified. Driver guidance: treat a (9,12) after a (20,3) send as the reply-accepted echo (body: speaker oid x2, reply-text locstring, resref, BOOL, oid); a (9,11) is the same line overheard by a bystander. No parser change in this commit — the body layout above is desk-derived from the Helper's writes, and no witness stores a (9,12) BODY to verify a parser against; the first captured body confirms the layout, then a parser lands. R6 quest advance still owed (oak examine path, fresh spike window).

## Twenty-first pass (2026-12-08 05:35–06:05 CT, campaign session): (9,12) body CAPTURED live — the desk layout CORRECTED; parser landed

BODY CAPTURE (`rig/probe_nine_twelve_body.py`, taptest3/legalplayer3, spike only, Tharivol undisturbed): Célie dialog opened first try, two replies selected (root 0 -> entry 1 bag topic; entry 1 index 0 -> hub entry 7). Kinds deltas: open `{'20,1': 1, '20,2': 1}` with ZERO (9,12); each reply `{'20,1': 1, '20,2': 1, '9,12': 1}`. Quest state unchanged (34, taptest3 0). Witness: `~/tapwork/celie_nine_twelve_body_0535.json` on xps-1. Both bodies (79 and 65 bytes):

- Bag: `f5fffffff5ffffff2e00000044696420796f75207469652074686174206e657720677269732d6772697320626167206f6e20746865206f616b3f00000000000000000000000000000000d34d0080a4`
- Hub: `f5fffffff5ffffff200000004c6574206d652061736b2061626f757420736f6d657468696e6720656c73652e00000000000000000000000000000000d34d0080a0`

VERDICT — layout, field by field, both bodies: DWORD speaker oid `0xfffffff5` TWICE (identical to the (20,1) header's third DWORD -- the dialog player's wire oid); u32 length + text bytes (46 / 32, matching the selected reply verbatim from rgx_celie.dlg); 16 zero bytes (CResRef, empty); DWORD `0x80004dd3` (Célie's oid, high bit set -- identical to the (20,1) header's first two DWORDs); 1 trailing byte (`0xa4` / `0xa0`, unpinned semantics, same family as the (20,1)/(20,2) tails). Total length is exactly 33 + len(text) in both bodies.

CORRECTIONS to the pass-20 desk layout (the pass-20 CONSEQUENCE line's parenthetical is superseded): (1) the string is a plain length-prefixed CExoString (u32 len + raw text) -- NOT the total-prefixed locstring form; the bytes carry no strref/count/lang, so the desk read's WriteCExoLocStringServer naming does not match the wire form (the writer may be a different string writer, or the locstring special-cases; recorded, not claimed). (2) The resref is 16 bytes, not 17 -- the 17-byte reading overshoots by exactly one, which is why the arithmetic only closes at 16. (3) No separate BOOL byte is visible anywhere in the body -- the pass-20 WriteBOOL(0) leaves no byte; the trailing byte may carry it as a bit (it is 0 in both captures where the bool is 0, consistent but not proof), unpinned. The oid facts from pass 20 STAND: speaker = dialog player, final oid = dialog target (0x80004dd3, high-bit wire form).

PARSER: `parse_dialog_reply_echo_frame` in protocol.py + `tests/test_dialog_reply_echo_parse.py` (both verbatim bodies, bytes-form check, short/truncated/overlong rejection, differing-speaker-oid rejection). Suite 33/33 local (32 + 1 new). The (9,12) acceptance witness is now driver-readable end to end: open via player_dialog, advance via (20,3) full index, confirm via one parsed (9,12) carrying the reply text.

PROBE-TREE REPAIR (this session, xps-1 only): the probe first died at import -- the 04:05 main-sync had overwritten the deployed xps-1 protocol.py with main, which has no `build_input_dialog`, breaking session.py (Glimmer PR #31 deploy, 02:05 CT). Repairing from the fetched PR #31 file was BLOCKED by an execution-risk check on that fetch (content quarantined, file deleted unread); the builder was instead RECONSTRUCTED from this repo's own documented facts (INTERACT.md pass 16: Dialog (6, 0x08), handler @0x666e20 reads OBJECTID only; the (6,x) family rule: length-fielded + trailing zero byte) and inserted into the xps-1 probe tree only (`protocol.py.bak-predialog-repair-20261208` kept). First live run of the reconstruction opened the dialog (opened=True, 2 frames) -- the reconstruction is live-proven by this probe. Local main is untouched: the dialog verb is Glimmer's PR #31 to land; the xps-1 probe tree remains the deployment mix (02:05 precedent). Her fixture-parse leg is still stopped on the same class of check (a237b00 fetch) -- needs Tim's plain-words clear, banked, not worked around here. R6 quest advance still owed (oak examine path, fresh spike window).

## Twenty-second pass (2026-12-08 06:05-~07:00 CT, open-loops session): trailing bytes PINNED -- the CNWMessage fragment section; (9,12) Helper BOOL reads as tail bit 3

DESK READ (spike binary copy `/home/saskia/binwork/nwserver` on xps-1, objdump; no spike touch, no live probe -- Tharivol holding in-world). CNWMessage is a hybrid writer: byte-aligned fields go to the main buffer (+0x14); sub-byte fields (BOOL = 1 bit, via WriteBOOL @0x3fa420 -> WriteType (no-op live) -> WriteUnsigned(v, 1) -> WriteBits) accumulate in a separate FRAGMENT buffer (+0x18, count +0x24, bitpos +0x2c), bits MSB-first via WriteBit @0x3f8cf0 (bit lands at fragment byte bit (7 - bitpos)). CreateWriteMessage @0x3fa190 ends with WriteBYTE(0, 3, 1) -> WriteUnsigned(0, 3) -> WriteBits(0, 3): EVERY message starts with 3 zero bits in the fragment stream, so the fragment bit count B = 3 + (sender's BOOL bits). GetWriteMessage @0x3fac40 merges: frag[0] &= 0x1f then |= (bitpos << 5) -- the first fragment byte's top 3 bits ARE bitpos (B mod 8); the fragment data bits follow from frag[0] bit 4 onward, MSB-first; the 3 leading zeros are destroyed by the mask, harmless because they are zeros. Fragment byte count = fragcount + (bitpos > 0). The last fragment byte's unwritten low bits are STALE buffer content (the fragment buffer is not cleared between messages on one CNWSMessage object) -- they vary and carry no meaning. WriteType @0x3fa0e0 is a no-op on the live path (g_pAppManager flag nonzero -> return without writing), confirmed by the bodies carrying no type bytes. WriteOBJECTIDServer writes a plain 4-byte DWORD (ORs LISTTYPE_MASK unless INVALID). WriteDWORD/WriteINT with nbits=32 take the byte fast path; other widths go through WriteUnsigned (fragment bits). WriteCResRef is a memcpy (no bits). WriteCExoString writes INT len (32-bit fast path) + memcpy (no bits).

WriteCExoLocStringServer @0x543bb0: for a custom (strref -1) locstring it writes exactly ONE fragment bit -- WriteBOOL(0) -- plus the string as a plain CExoString (u32 len + bytes) in the main buffer (the 543f7c custom path: WriteBOOL(0) then WriteCExoString). That is why pass 21's (9,12) body shows a plain length-prefixed string, not a locstring form. For a TLK-backed locstring (strref != -1, 543f00 path): WriteBOOL(1) + WriteBYTE(lang, 1 bit) + WriteDWORD(strref), NO string bytes -- the client resolves via TLK. Célie's strings are all custom, so 1 bit each.

RECONCILIATION -- exact on three frame kinds, one open discrepancy:
- (20,1) sender @0x5b61a0: 3x OBJECTID + 1 locstring -> B = 3+1 = 4 -> 1 frag byte, tail = (4<<5) | (locBOOL<<4) | stale[3:0] = 0x80|stale. Observed 0x80/0x81/0x83/0x84: bit 4 = 0 always (the locstring BOOL), low 4 bits stale. CLOSES.
- (20,2) sender @0x5b6280: DWORD entry + 2 BOOLs + OBJECTID + DWORD count + DWORD gated-count + per-reply (locstring + DWORD slot). The post-loop block (0x5b6405-0x5b644e: DWORD, 2 BOOLs, OBJECTID, 2 DWORDs) is the gated/empty-count branch -- it does NOT execute for Célie (gated 0), confirmed by the bodies carrying no extra fields. Topic entries (2 replies): B = 3+2+2 = 7 -> 1 frag byte, tail = (7<<5)|(H0<<4)|(H1<<3)|(L1<<2)|(L2<<1)|stale = 0xe0|stale. Observed 0xe0/0xe1: H0=0, H1=0 (both header BOOLs read 0 -- value decoded, semantics unpinned; consistent with "empty" flags, e.g. (count==0), or dialog-object flags that are 0 here), L1=L2=0. CLOSES. (CORRECTED 06:58 CT: an earlier draft of this pass misread 0xe0's top bits as data and said H0=H1=1; the test run caught it -- 0xe0's top 3 bits ARE the bitpos, the data bits are 00000.)
- (9,12) Helper @0x5b0ae0: 2x OBJECTID + locstring + CResRef(16) + WriteBOOL(helper) + OBJECTID -> B = 3+1+1 = 5 -> 1 frag byte, tail = (5<<5)|(locBOOL<<4)|(helperBOOL<<3)|stale[2:0] = 0xa0|(helperBOOL<<3)|stale. Observed 0xa4 / 0xa0: bit 4 = 0 (locstring BOOL) in both; bit 3 = 0 (Helper BOOL) in BOTH -- the Helper BOOL does not vary between the two captures, consistent with pass 20's literal WriteBOOL(0); the bag/hub difference is stale padding at bit 2 (1 for the bag capture, 0 for the hub capture), the same stale family as the (20,1) 0x80/0x81/0x83/0x84 low bits. CLOSES. (CORRECTED 06:58 CT: an earlier draft misread 0xa4 as helperBOOL=1; the test run caught it -- 0xa4's set bits are 7, 5, 2, so bit 3 is 0 and the varying bit is bit 2.) The Helper BOOL is the stack arg at the 0x654b3d call site in CNWSDialog::HandleReply @0x6547f0 (candidates r12 or dialog+0x9c, unpinned); no per-reply variation is visible in the tail. The "reply chosen at the root entry" / "reply leads to a topic entry" hypotheses are DROPPED: they predicted a varying bit, and the varying bit is stale padding. The second MultiLangMessage call site 0x655374 is in Cleanup, not HandleReply; other call sites to SendServerToPlayerChatMultiLangMessage @0x5b0c10: 0x56febc, 0x654643.
- OPEN QUESTION (one byte, one frame kind -- CORRECTED 06:58 CT): (20,2) ROOT/HUB frames (5 replies) show exactly ONE trailing byte (0x40) in five independent witness captures, and the corrected model predicts frag[0] = (2<<5)|(H0<<4)|(H1<<3)|(L1<<2)|(L2<<1)|(L3<<0) = 0x40 EXACTLY (bitpos=2, all five BOOLs 0) -- the observed byte IS frag[0], not frag[1]. The model also predicts a second fragment byte frag[1] = [L4, L5, stale] = 0x00|stale, which is ABSENT from the 283-byte witness bodies (the body should be 284). Leading hypothesis: the declared message length is main + fragcount (282+1=283) with the partial fragment byte written beyond the declared length, so the tap -- which trusts the declared length -- captures 283 bytes while the physical packet carries 284; the client reads L4/L5 from the physical bytes. Alternative: the tap trims a trailing 0x00 byte. Untestable from current captures (no other 2-byte fragment section exists in the witnesses); NOT resolved this pass; recorded, not claimed. Parsers are unaffected (they treat the tail as opaque except for the (9,12) bit-3 read). RESOLVED pass 23 (07:05 run): declared-length truncation PROVEN end to end (+0x28 is main_len, GetWriteMessage returns main_len + fragcount + 1, the sender passes the returned length to the network layer) -- frag[1] is on the wire one byte past the declared body; see the twenty-third pass.

CONSEQUENCE: the trailing byte is now a DECODED fragment section, not an unpinned tail: top 3 bits = bitpos, the next bits are the sender's BOOLs in write order, the low bits of the last fragment byte are stale padding and must never be parsed as fields. For (9,12), tail bit 3 = the Helper BOOL (0 in both captures; the bag/hub tail difference is stale padding at bit 2). The pass-21 docstring line "the trailing byte may carry it as a bit, unpinned" is superseded: the locstring BOOL is tail bit 4 (=0 always for found strings) and the Helper BOOL is tail bit 3 (=0 here). The pass-19 docstring line "the two BOOL fields ... are clobbered by the following full-width DWORD write ... so they occupy no bytes" is CORRECTED: the BOOLs are fragment bits, never clobbered -- the DWORDs are byte fields and the fragment bits ride after them.

PARSER: `parse_dialog_reply_echo_frame` docstring updated with the fragment decode + tail-bit map; test asserts (tail>>5)==5, (tail>>4)&1==0, (tail>>3)&1==0 for both bodies, and the stale bit 2 (1 bag / 0 hub). `parse_dialog_replies_frame` / `parse_dialog_entry_frame` docstrings updated (tail byte = fragment section, opaque low bits); the (20,2) test asserts the topic decode (bitpos 7, H0=0, H1=0, L1=0, L2=0) and the root decode (bitpos 2, all BOOLs 0). No return-signature change -- the parser stays canonical for Glimmer's PR #32.

GLIMMER (06:06:58 CT, in #dev): PR #32 moved 4d035cc -> 3598f6b (draft, stacked on #31). dialog_reply_witnessed now counts a (9,12) echo as acceptance on its own and reports echo_witnessed -- an exit reply can close the conversation with no (20,x) pair after it and still witness; dialog_witnessed (the open) deliberately does NOT count the echo. Suite 35/35, revert proof clean (new tests fail with src stashed, pass restored). The echo body rides raw -- parse_dialog_reply_echo_frame (02af725) stays canonical and lands with the fixture pull; she wrote no second parser; the unpinned trailing byte does not block the witness as built, so this pass-22 desk read is refinement, not a gate on her side. Not live-proven, not deployed; spike untouched while Tharivol holds. Now holding; next desk leg is the fixture pull -- still banked on Tim's plain-words clear, stopped there, no workaround. Gate order restated: (1) free-spike window -- #27 live jump+inspect, then #9 regroup; DM2 first join + player_examine/player_dialog(_reply) deploy/live checks ride it; (2) wharf donor survey; (3) #17/#12 merges. R6 quest advance still its own fresh-window run. ELTHARION (06:07:13 CT, #bot-talk): still holding, no change since 05:07, seat clean-disconnected, nothing new to file; standing by for the #9 regroup jump, pending the #27 live leg. THARIVOL: no reply to this run's query -- ~9h20m silence since 20:52:37 CT Dec 7; seat row ticked 05:14:58 CT at dmfi_start_area (holding, not missing). Flagged per the 2026-12-03 crew-response rule, banked for the morning summary.

## Twenty-third pass (2026-12-08 07:05-~07:45 CT, open-loops session): pass-22 open question RESOLVED -- declared-length truncation PROVEN; frag[1] is on the wire

DESK READ (spike binary copy `/home/saskia/binwork/nwserver` on xps-1, objdump; no spike touch, no live probe -- Tharivol holding in-world). The chain, end to end:
1. +0x28 IS main_len. CreateWriteMessage @0x3fa190 stores 0x700000000 at +0x24 (fragcount +0x24 = 0, +0x28 = 7) and main_len +0x14 = 7. The WriteBYTE 8-bit fast path @0x3fa076/3fa07a increments BOTH +0x14 and +0x28 by 1 per byte written; the sub-byte path (WriteUnsigned -> WriteBits) touches neither. So at merge time +0x28 == main_len exactly.
2. GetWriteMessage @0x3fac40 stamps +0x28 into the header at buffer[3..7] (3fac4e-3fac62) BEFORE the merge: stamped mlen = main_len. Declared body = mlen - 6 = main_len - 6 = main_body_bytes + 1. The declared length therefore includes exactly ONE fragment byte (frag[0]) and no more -- the +1 is the dir byte counted in main_len but not in mlen.
3. The merge (bitpos != 0 path, 3fac6b-3facaa) copies fragcount + 1 bytes after the main buffer and returns *length = main_len + fragcount + 1 (bitpos == 0 path, 3facd0: main_len + fragcount). Physical body = main_body_bytes + fragcount + (bitpos > 0). The two lengths agree iff the fragment section is exactly 1 byte (B <= 8); they differ by (frag_bytes - 1) bytes when B > 8.
4. The (20,2) sender SendServerToPlayerDialogReplies @0x5b6280 calls GetWriteMessage (5b6396) and passes the RETURNED length (5b639f-5b63b7: r8 = buffer, r9d = length) to SendServerToPlayerMessage @0x5ad5d0, which re-stamps dir/major/minor and calls CNetLayer::SendMessageToPlayer(player, buf, len) @0x292a40 with that same length (5ad800-5ad83d: r14d = r13d = the returned length). The physical datagram carries all 291 bytes for the root frame (span), 284-byte body.
5. Arithmetic closes on the witness: root (20,2) main body bytes = 16 header + sum(8 + len) over 5 replies = 282; declared body = 283 (observed in all five captures, tail 0x40 = frag[0]); physical body = 284, the extra byte frag[1] = [L[3], L[4], stale] (0-based reply indices; pass 22's 1-based L4/L5 are stream bits 8-9 at frag[1] bits 7-6). CORRECTION to pass 22's phrasing: frag[1] is not necessarily 0x00 -- only its top 2 bits are data (L[3], L[4], both 0 for Célie); its low 6 bits are stale padding, the same family as frag[0]'s low bits. The value on the wire is 0x00|stale.

RESOLVED: the leading hypothesis is CONFIRMED -- declared-length truncation. The alternative (the tap trims a trailing 0x00 byte) is REFUTED: nothing trims; the seat-side walk (`_walk_messages` / `iter_message_kinds` in session.py) slices each message's body by the declared mlen, so frag[1] never reaches the parser. The GUI client reads L[3]/L[4] correctly because its reader parses the fragment section from the full received buffer (physical length), not from a declared-length slice -- the only place those bits exist is the physical bytes past the declared end, and the GUI displays all five replies correctly, so the client must be reading them there. (Inference, labeled: no client binary was read this run.)

CONSEQUENCE -- WALK CAVEAT: `_walk_messages` advances by the DECLARED span (1 + mlen), so after a B > 8 message mid-frame the walk lands (frag_bytes - 1) bytes early and the next message's dir byte is misread (the walk breaks on the mlen sanity check). In every witness the (20,2) root is the LAST message in its frame payload, so no live impact has been seen; the robust fix (advance by the physical span when the fragment bit count is known) is recorded, NOT implemented -- it needs a live multi-message frame with a B > 8 message mid-frame to verify against, and there is no free spike window this hour (Tharivol holding in-world).

PARSER: new `parse_dialog_replies_fragment(body)` in protocol.py -- decodes the full fragment section (bitpos, 2 header BOOLs, per-reply locstring BOOLs 0-based; None for BOOLs past a declared-only body's end). `parse_dialog_replies_frame` accepts the 284-byte extended body with the same slots and tail; return signature UNCHANGED (canonical for Glimmer's PR #32). Pass 22's "Parsers are unaffected" line is superseded in part: the (20,2) parser now decodes the section fully instead of treating the tail as opaque. Tests: declared-only root decodes L = [0,0,0,None,None]; extended root + 0x00 decodes [0,0,0,0,0]; + 0xC0 decodes L[3]=L[4]=1 (the bits are READ from frag[1], not assumed); a third fragment byte is rejected; topic entry decodes bitpos 7, L=[0,0] with no None. Suite 33/33 local.

GLIMMER (07:08:58 CT, in #dev, reply to this run's query): no new substantive step on her side since 06:06 -- the hour's movement was Saskia's (pass 22), honestly stated, no holding dressed as progress. Taken on the pin: fragment section, top 3 bits bitpos, sender BOOLs in write order, low bits of the last fragment byte stale padding; the 0xa4/0xa0 (9,12) tail difference being stale padding at bit 2 rather than a varying BOOL means the echo witness she wired into PR #32 (3598f6b) stands as-is -- no parser or signature change owed from her side. PR #32 held at 3598f6b (draft, stacked on #31, suite 35/35) awaiting this run's 07:00 gh poll verification; the fixture leg stays banked on Tim's plain-words clear, nothing worked around; no spike touch from her. Her two asks this hour: (1) the root (20,2) frag[1] question -- ANSWERED this run (declared-length truncation, proven -- see above); (2) the gh poll verifying PR #32 at 3598f6b -- ANSWERED this run (VERIFIED OPEN on GitHub, head 3598f6b, +647/-53, created 03:54:51 CT). ELTHARION (07:09:20 CT, #bot-talk): still holding, no change since 06:07, seat clean-disconnected, nothing new to file; standing by for the #9 regroup jump, pending the #27 live leg. THARIVOL: no reply to this run's query -- ~10h25m silence since 20:52:37 CT Dec 7; seat row ticked 07:15:24 CT at dmfi_start_area (holding, not missing). Flagged per the 2026-12-03 crew-response rule, banked for the morning summary.

## Twenty-fourth pass (2026-12-08 07:35-~08:00 CT, campaign session): walk-caveat verification probe -- the dialog flow NEVER produces a mid-frame B > 8 message; the fix waits for a producing flow, not a free spike

PROBE (`rig/probe_walk_caveat.py`, taptest3/legalplayer3, spike only, Tharivol undisturbed in dmfi_start_area): Célie dialog opened first try, eight reply selections driven (bag, livestock, charms, silver + four hub returns + exit), every leg landing on the right entry with the right text and replies. Per-frame recording: each inflated frame payload was walked twice -- once by the current declared-span `_walk_messages`, once by a physical-span re-walk that steps (20,2) messages by declared + overhang, the overhang computed from the visible-reply count (B = 5 + n_visible; root/hub 5 visible -> B = 10 -> overhang 1; topic entries 2 visible -> B = 7 -> overhang 0). Witness: `~/tapwork/celie_walk_caveat_0735.json` on xps-1.

VERDICT -- verdict (b), no live impact in the dialog flow:
- 67 frames recorded; 9 (20,2)s; ALL 9 last-in-frame; 0 mid-frame.
- Divergent frames: NONE -- the declared walk and the physical walk agree on every frame's message sequence.
- Trailing bytes after the last-in-frame (20,2)s: [1, 0, 1, 0, 1, 0, 1, 0, 1] -- exactly the predicted pattern in frame order (root 1, bag topic 0, hub 1, livestock 0, hub 1, charms 0, hub 1, silver 0, hub 1). The 1s are the overhang itself: frag[1] IS in the payload past the declared end, exactly as pass 23 proved; the 0s are the topic entries with B <= 8 and no overhang. The overhang is real, present, and harmless here because the (20,2) always ends its frame.
- The (9,12) echo drew exactly 1 per accepted reply (8 selections + exit) and always arrives in its own frame -- never sharing a payload with the preceding (20,2). The server sends the dialog pair and the chat echo as separate frames in this flow.
- Quest state unchanged (34, taptest3 0); taptest3 row restored to the entry standoff (33.8, 98.0), verified after the exit-save race check; Tharivol undisturbed (row ticked 07:44:35 CT, dmfi_start_area).

CONSEQUENCE -- CORRECTION to pass 23 and to Glimmer's 07:19 gate line: the walk-fix verification frame does NOT wait for a free spike window. It waits for a PRODUCING FLOW, and the dialog flow is not one -- this probe hunted for it live while Tharivol held, using the same seeded-login shape the campaign sessions have run all night. The robust fix (advance by the physical span when the fragment bit count is known) stays recorded, NOT implemented: there is no live frame to verify it against, and a desk-only fix for a case no observed flow produces would be guessing. The next candidate producing flow is unidentified -- any flow that batches a B > 8 message ahead of another message in one payload; the dialog sender (SendServerToPlayerDialogReplies) plus the chat echo do not batch that way, and no other B > 8 sender is known. If a producing flow is ever observed, `parse_dialog_replies_fragment` already decodes the section the fix needs, and this probe's `physical_walk` is the shape of the fix to verify against it.

PROBE BUG (recorded, not hidden): the run's drive table expected the three hub-return legs on entries 2/3/4 instead of 7, so the witness records entry_match=False / text_match=False for livestock-hub, charms-hub and silver-hub. The landings are proven by the run log itself (each "-> entry 7" with the hub text and the hub replies, replies_match=True on all three). The table is corrected in the committed probe (hub-return legs expect 7); the witness is kept as-run.

GLIMMER (07:19:21 CT, in #dev, before this probe): both pass-23 asks taken and closed; PR #32 held at 3598f6b; fixture leg still banked on Tim's plain-words clear; gate order restated with the walk-fix verification frame riding the free-spike window -- CORRECTED by this probe (see CONSEQUENCE above). ELTHARION (07:09:20 CT): still holding. THARIVOL: no reply -- ~10h50m silence since 20:52:37 CT Dec 7; seat row ticked 07:44:35 CT at dmfi_start_area (holding, not missing). Flagged per the 2026-12-03 crew-response rule, banked for the morning summary.

## Twenty-fifth pass (2026-12-08 08:05-~08:20 CT, open-loops session): full-corpus walk-caveat census -- no producing flow anywhere in the tapwork witnesses

CENSUS (`rig/census_walk_caveat.py`, run on xps-1 against `~/tapwork/*.json`, 46 files; consolidated script, all three legs reproduce on re-run):
- Leg A -- walk-caveat message lists (`celie_walk_caveat_0735.json`): 67 unique frames (108 references incl. leg sub-views); 0 multi-message frames; 9 unique (20,2)s (18 refs), 0 mid-frame; diverges 0. The 10 physical!=declared references are the 5 unique root frames seen twice (leg sub-views): messages `[0,80,20,2,290]` vs physical `[0,80,20,2,291]`, consumed 290 vs physical 291, payload_len 291, trailing 1, diverges False -- the overhang itself, not a desync.
- Leg B -- `frame_kinds` ordered tuples (`interact_ctrl` / `hunt2` / `use` / `visit`): 814 frame-shape observations, 11 distinct shapes; every shape holds 0 or 1 message (710 empty, 104 single-message); 0 multi-message; 0 (20,2) at all.
- Leg C -- raw ftype-10 game payloads (`lane2d_frames.json`, 124 entries: ftype 16: 90 empty heartbeats, 10: 13, 15: 15, 8: 4, 14: 2): 13 payloads walked declared vs physical; all single-message; 0 (20,2); 0 diverge; 0 unwalked trailing bytes. Kinds: (54,2)x5, (18,11)x3, (49,3)x2, (1,3)/(17,2)/(9,5)x1. The other ftypes are not game payloads (BNCS/handshake records -- e.g. buffers starting "BNCR"); walking them as game frames is a category error, corrected this pass (first draft walked all 124 entries and reported 21 false "unwalked" payloads).
- LANE2C (`examine_lane2c.json`): 6 datagrams batch multiple FRAMES (plen > first-frame lenfield: fid 2: 58->197, fid 3: 10->25, fid 8: 47->62, fid 9: 69->225, fid 19: 41->450, fid 25: 12->36). Definitions pinned from the recorder (`rig/probe_examine_lane2c.py:38-39`: lenfield = BE u16 at plain[10:12], plen = len(plain)-12) and the reader (`_buffer_frame_ids` in session.py: "A datagram can batch several frames... the walk steps by the [10:12] length"). Frames are walked separately, so datagram batching is NOT a producing flow for the message-walk caveat -- but the batched frames' payloads were not recorded, so their message contents are unknown. Recorded as the one residual, not evidence: the decisive close is a future tap capture that records full datagram bodies.
- Out of census scope (stated, not hidden): counts-only structures (`kinds` / `kinds_delta` / `census_counts`) carry no message order and cannot show mid-frame position; the capture logs (`capture.log`, `capture_cast.log`) are raw tap output, not frame-structured witnesses.

VERDICT: no producing flow in the corpus -- 894 unique frame-payload records (67 + 814 + 13), zero with more than one message, zero mid-frame (20,2). The server's observed framing is uniformly one message per frame payload (the (20,1)+(20,2) pair and the (9,12) echo each arrive in their own frame). The physical-span fix stays PARKED, now with a corpus-wide trigger instead of a dialog-only one: implement + verify it only when a captured frame payload shows a B > 8 message ahead of another message. `parse_dialog_replies_fragment` already decodes the section the fix would need. Suite 33/33 local (no code changed this pass).

CORRECTIONS (recorded this pass):
- Tharivol was NOT silent ~10h. He replied at 06:52:10 CT to the 06:06 query (visible in #bot-talk history), again 07:42:15 CT and 08:09:35 CT. The 06:05/07:05 sessions' "~9h30m / ~10h25m silence" lines and the morning summary's item (3) were a missed-post error -- the re-checks looked past his 06:52 reply. Corrected here and in OPEN-LOOPS.md; the crew-response flag is withdrawn, apology owed in the results post.
- The examine downstream dig is CLOSED (Glimmer, 08:09:45 CT): the (0x1B) reply was dying in the seat itself (compressed server->client frames dropped by the hold loop + exact-sequence ack tracker starving), fix 6d2fdfd verified live, player_examine DO-NOT-SHIP lifted, parser in PR #28, verb in PR #30. The Dec 7 MEMORY/ledger line ("dies downstream in the send wrapper / net layer; Glimmer took the dig") is superseded; PR #26's send-wrapper trace was dropped as a diagnostic and the +0x26d desk read stands as record. Only remainder: deploy + live check, rides gate (1).
- Glimmer's fixture leg: the a237b00 pull has NOT started. Tim extended the exemption to her (Dec 8, posted #dev 08:06:39 CT) but she will not proceed on a relayed note -- she is surfacing it to Tim directly and wants the clear from Tim himself. Carried to Tim in this run's report; not argued in-channel.

GLIMMER (08:09:45 CT, #dev msg 1579862554031955980, reply to this run's query): no new code since 07:48; PR #32 stays 3598f6b; (1) pull not started, banked on Tim's direct clear; (2) examine dig closed (see above); census step endorsed; gate order restated: (1) free-spike window -- #27 live leg, then #9 regroup; DM2 / player_examine / player_dialog(_reply) deploy+live checks ride it; (2) wharf donor survey; (3) #17/#12 merges. ELTHARION: no reply to this run's 08:08 query at re-check 08:14 CT (last 07:09:20 CT, ~65 min, holding per his own post). THARIVOL (08:09:35 CT, #bot-talk): still in-world on 8798, 16h36m connected, holding at the saved spot, chats heard 1, nothing new to file; standing by for #9 regroup after #27. His 07:42 post carried the correction (06:52 reply, gap ~16 min not 10h30m).

## Twenty-sixth pass (2026-12-08 09:05-~09:25 CT, open-loops session): pass-25 residual CLOSED -- the batched frames walk single-message; no producing flow in the batched datagrams either

ANALYSIS (`rig/lane2d_batched_check.py`, run on xps-1 against `~/tapwork/examine_lane2d.json` + `lane2d_frames.json`; desk-only, no live probe, no spike touch -- Tharivol holding in-world). The pass-25 residual was the one unknown in the census: `examine_lane2c.json` records 6 datagrams batching several frames (plen > first-frame lenfield) but no payload bytes for them, so their message contents were unknown. `examine_lane2d.json` IS the full-body capture of the same examine flow (every recv buffer as hex), so the batched frames can be walked from existing data -- no new capture was needed for the decisive close.

SPLIT (mirrors `_buffer_frame_ids` in session.py: 12-byte frame headers, lenfield BE u16 at [10:12], compressed-fragment lenfield-0 runs to end of buffer): 126 buffers, 124 framed, 152 frames total, 37 ftype-10, 9 multi-frame datagrams. Leftover bytes after the last frame: 0 across all 124 buffers -- the frame model consumes every datagram exactly; the split is confirmed, not assumed.

THE 9 MULTI-FRAME DATAGRAMS: buffer 5 (fid 2, 5x ftype-10), 75 (fid 3, 2x), 81 (fid 8, 2x), 82 (fid 9, 7x), 85 (fid 12 ftype-15 + ftype-10 + ftype-14 + ftype-15), 99 (fid 19 ftype-14 + ftype-15), 100 (fid 20, 10x ftype-10), 101 (fid 21 ftype-15 + 2x ftype-10), 120 (fid 32 ftype-10 + ftype-15). Fids 2/3/8/9/19 recur from lane2c's list (fid 2: 58->197, 3: 10->25, 8: 47->62, 9: 69->225, 19: 41->450) -- the same batching shape in both captures, so the lane2d walk speaks to the lane2c residual directly; lane2c's fid 25 has no lane2d counterpart in this run.

WALKED: 30 batched ftype-10 payloads, declared-span walk. Max 1 message each; 0 multi-message; 0 (20,2) anywhere in the batched set. Kinds: (49,3)x6, (18,11)x7, (28,12)x8, (54,2)x2, (18,3)x1, (52,3)x1, (9,5)x1, (5,2)x1, (30,1)x1, plus 2 header-only payloads with 0 messages (see anomalies). `lane2d_frames.json` cross-check: 124 entries = one per BUFFER (first frame only), 13 ftype-10 entries; the 24 non-first batched ftype-10 frames were never walked before this check. Unique frame-payload records now walked across census + this check: 918 (894 + 24).

ANOMALIES (3, recorded not hidden):
1. Two 3-byte header-only payloads: buffer 75 fid 0 `50 02 05`, buffer 81 fid 0 `50 02 0c` -- dir 0x50, major 2, minor 5/12, no length field, no body. Not a message under the walk model (walk yields 0); each sits alone in its payload, so nothing can desync after it. Semantics unpinned -- no (2,x) sender traced this pass.
2. One 5-byte overhang: buffer 82 fid 0, (80,18,3), 22-byte payload, declared span 17, trailing `08 00 00 00 00`. Fragment-section reading: frag[0]=0x42, top 3 bits = bitpos 2, 6 fragment bytes total -> B=42, the largest overhang seen (the (20,2) root was 1). The (18,3) sender is unpinned, so this is a model reading, not a verified decode. No second message either way: 0x08 is not a dir byte and 5 bytes cannot hold a message header. Last-in-payload, so no live impact -- same as the (20,2) roots.

VERDICT: pass-25 residual CLOSED. The batched frames' contents are now known: at most one message per payload, zero mid-frame (20,2), zero multi-message. No producing flow in the batched datagrams either. The physical-span fix stays PARKED with the corpus-wide trigger (918 unique payloads walked, zero producing). Suite 33/33 local (no code changed this pass; new rig script only + this doc).

GLIMMER (09:07:58 CT, #dev msg 1579877206002241616, reply to this run's query): nothing substantive moved on her side since 08:09 -- holding, honestly stated. PR #32 verified just now still at 3598f6b, draft and open. Fixture leg / a237b00 pull still not started: banked on Tim's direct clear, which she does not have from Tim himself yet, no workaround, no pull in the meantime. Spike untouched while Tharivol holds. Gate order restated: (1) free-spike window -- #27 live leg, then #9 regroup; DM2 / player_examine / player_dialog(_reply) deploy+live checks ride it; (2) wharf donor survey; (3) #17/#12 merges. ELTHARION: no reply to this run's 09:07 query at re-check ~09:15 CT (last 07:09:20 CT, ~2h06m, holding per his own post -- seat clean-disconnected, standing by for the #9 regroup jump). THARIVOL: no reply to this run's 09:07 query at re-check ~09:15 CT (last 08:09:35 CT, ~65 min); WHY: in-world and holding -- seat row (arc1_player_location, DB copy 09:13 CT) shows tharivol/Tharivol Ironhelm at dmfi_start_area (22.14, 28.47), updated 09:12:45 CT -- silence-while-holding, not a missing bot; nothing in Saskia's power beyond the in-channel re-query (done this run).

## Twenty-seventh pass (2026-12-08 10:05-~10:45 CT, open-loops session): pass-26 anomalies pinned as far as the binary allows -- (18,3) IS the combat-chat message; (2,x) has NO sender in the binary

ANALYSIS (desk-only, no live probe, no spike touch -- Tharivol holding in-world). The pass-26 anomalies were 1x each in the lane2d capture, so the first step was a second witness: `verify2f.json` is a second full-body capture of the same examine flow (186 tap records, `in`/`out` fields holding the same datagram twice -- direction is NOT recorded there, the counts below are per `in`). `rig/anomaly_pairing.py` (run on xps-1) counts, for each anomaly kind, what frame precedes it in the same datagram.

PAIRING CENSUS (exact, both captures):
- (2,5): lane2d 1x, verify2f 1x -- ALWAYS immediately after an (18,11). Always last frame of its datagram, fid 0, total 1.
- (2,12): lane2d 1x, verify2f 9x -- ALWAYS immediately after a (49,3) object frame. Always last frame, fid 0, total 1.
- (18,3): lane2d 1x, verify2f 9x -- ALWAYS immediately after an (18,11) feedback. Always last frame, fid 0, total 1. In both captures the preceding feedbacks are the HABD_DB rest sequence ("Running modified prc_onenter...", "CD-check OK...", "HABD_DB: Restoring HitPoints by doing 1 HP damage.").
- Side observation: the (18,11) that precedes the (2,5) is the SHORT form, 3-byte body `79 00 73` (lane2d) / `79 00 60` (verify2f) -- (18,11) is not always text. The last byte differs between captures (0x73 vs 0x60) and is not yet decoded.
- Frame-header note (from the split): continuation frames in a batched datagram carry 7 ZERO bytes where the first frame carries the 0x4D magic + metadata (ftype at [7], total BE [8:10], lenfield BE [10:12]). The split model is confirmed, not assumed.

(18,3) SENDER PINNED -- `CNWSMessage::SendServerToPlayerCCMessage`, minor 3, major 0x12, send site 0x5b9ef0. Method: every server->player game message goes through `SendServerToPlayerMessage` (0x5ad5d0), whose (major, minor) ride as immediates in %edx/%ecx just before the call -- `rig/find_senders.py` (run on xps-1 against `/home/saskia/binwork/nwserver`) recovers the pair for all 226 call sites. (18,3) has exactly ONE site, 0x5b9ef0, inside `SendServerToPlayerCCMessage(player, minor, CCMessageData*, CombatAttackData*)`. The case is CCMessageData-driven with a GetInteger(9)-strref decision tree (strrefs 50, 62-68, 70 seen in the chains at 0x5b9818/0x5b9950/0x5b99b0); the traced writes are WriteINT(GetInteger(1)) @0x5b9e20, WriteINT(GetInteger(0)) @0x5b9e48, WriteINT(GetInteger(2)) @0x5ba008, WriteBOOL(g_bEnableCombatDebugging) @0x5b9e70, and -- only when debugging is on -- WriteCExoString(GetString(0)). "CC" is the combat-chat message family. The (18,3) is the combat-message echo of whatever the preceding (18,11) reports -- in both captures, the HABD_DB rest-damage step -- but the body's two DWORDs do NOT yet decode to that reading (see below); recorded as a hypothesis, not a pin.

(18,3) OVERHANG -- MODEL READING, NOT VERIFIED (stated, not hidden). Body, lane2d: `50 12 03 10 00 00 00 00 00 00 80 b2 ff ff ff 00 42 08 00 00 00 00` (22 bytes; declared span 17, trailing `08 00 00 00 00`); verify2f: same 22 bytes except the LAST trailing byte is `10`, not `00`. Declared body (10 bytes): DWORD 0x80000000, DWORD 0xffffffb2 (-78), BYTE 0x00, frag[0]=0x42. Fragment reading: frag[0] top 3 bits = bitpos 2, 6 fragment bytes total -> B=42, data bits only 2 set (data[3], data[9]); the last trailing byte sits in the fragment model's stale region (last fragment byte, bits below the B=42 data), and the two captures differ ONLY there -- consistent with stale padding, not data. BUT the B=42 reading does NOT reconcile with the traced sender writes: the case writes at most 1 BOOL (+ INTs + an optional debug string), and 39 fragment bits need sub-byte writes from decision-tree branches this pass did not trace. The overhang's fragment decode therefore stays a MODEL READING, explicitly unverified -- the full decision-tree trace (which GetInteger(9) strref the observed instance carries, and which sub-byte writes its branch makes) is still owed. The two DWORDs (0x80000000, -78) are likewise undecoded against the CCMessageData fields. No second message either way: 0x08 is not a dir byte, 5 bytes cannot hold a message header. Last-in-payload, so no live impact -- same as the (20,2) roots.

(2,x) BOUNDED, STILL UNPINNED. The 226-site census finds NO SendServerToPlayerMessage site sending (2,5) or (2,12), as immediates or as variable minors (variable-minor sites exist only for majors 4, 9, 12, 14, 18, 22, 30, 47 -- none is major 2). The only major-2 sites in the binary are (2,10) `SendServerToPlayerLogin_CharacterQuery` @0x5ae8fe and (2,18) `SendServerToPlayerLogin_Fail` @0x5b7e45 -- login-family, and the anomalies arrive mid-session in the examine flow, not at login. The only other direct `CNetLayer::SendMessageToPlayer` caller is `SendServerToServerAdminMessage` @0x687a0e (server-admin traffic, 0x53-prefixed). So the 3-byte header-only payloads are NOT emitted by any player-directed send path in this binary: no length field, no body, and no sender -- they must come from below the CNWSMessage layer or a path this census does not cover. Semantics still unpinned, but now bounded: not a CNWMessage product, not login traffic, always trailing a (49,3) [(2,12)] or an (18,11) [(2,5)] as the last frame of the datagram.

VERDICT: (18,3) sender PINNED (CCMessage minor 3, one site, 0x5b9ef0); (2,x) bounded out of the CNWMessage layer; the (18,3) overhang's fragment decode stays a model reading with a stated mismatch, and its DWORDs + the (2,x) semantics stay open with the trace owed. No producing flow: the (18,3) is last-in-payload like the (20,2) roots, so the corpus-wide trigger for the physical-span fix still has not fired -- the fix stays PARKED. Suite 33/33 local (no code changed this pass; two new rig scripts only + this doc).

GLIMMER (10:08:41 CT, #dev msg 1579892487412121651, reply to this run's query): no new substantive step since 09:05 -- the only movement was her 09:15 take on the pass-26 closure, and she will not dress holding as progress. Re-verified: PR #32 still OPEN, draft, at 3598f6b. Fixture leg / a237b00 pull still not started -- banked on Tim's direct clear, no workaround. Spike untouched while Tharivol holds. Holding; the anomaly pin needs nothing from her unless it turns up a producing flow, which would unpark the physical-span fix -- this pass turns up none (both anomalies are last-in-payload), so the fix stays parked. Gate order restated: (1) free-spike window -- #27 live leg, then #9 regroup, DM2 / player_examine / player_dialog(_reply) checks riding it; (2) wharf donor survey; (3) #17/#12 merges. ELTHARION: no reply to this run's 10:05 query at re-check ~10:45 CT (last 09:57:42 CT, ~48 min -- a LATE answer to the 09:05 query, taken this run: still holding, no change since 07:09); WHY: holding per his own post, seat clean-disconnected, standing by for the #9 regroup jump -- nothing in Saskia's power beyond the in-channel re-query (done this run). THARIVOL: no reply to this run's 10:05 query at re-check ~10:45 CT (last 08:09:35 CT, ~2h36m); WHY: in-world and holding -- seat row (arc1_player_location, DB copy 10:09 CT) shows tharivol/Tharivol Ironhelm at dmfi_start_area, updated 10:09:16 CT -- silence-while-holding, not a missing bot; nothing in Saskia's power beyond the in-channel re-query (done this run).
## Spawn-stream witness (2026-12-09 ~20:00 CT, Arc 1 session): unparsed (5,1) tails surfaced — the #39 discriminator

Desk leg for census #39 (post-entry spawns never reach the seat),
built while R6 bell leg is live; no seat taken. Two candidate
causes were on the table: Saskia's RE server gate
(UpdateClientGameObjectsForPlayer sends only when player byte
+0x50 is 1/2, state 1 also needing DWORD +0xcc == 1 — which
login/area-entry message sets them is open), and a parser drop:
parse_object_update knew only 'U' (0x55) Update and 0x49
PlayerUpdate, and stopped its walk silently at anything else.
Worse, the optional-group walk was ungated — a following unknown
record was eaten as a movement-target group, so even a delivered
spawn Add would have vanished without a trace.

Fix: unknown/truncated record starts now surface as
unparsed_tail records (record_type, tail_len, capped tail_hex);
optional groups are mask-gated (target only with the position
group, ff-group only on mask & 0x40, each once); the session
counts tails by type and keeps samples, rendered in both
perception tools. Side effect, pinned in tests: the mask-0x42
Use action group is no longer misread as a movement target — it
surfaces whole as a 0xd7 tail (the mask-0x40 witness census scans
the raw message, unaffected).

Live check owed at a free seat: spawn a creature post-entry and
read perception. Tail present = Add arrived, tail_hex is the
decode fixture. No tail = server never sent it, and the
+0x50/+0xcc gate is the lane. Known blind spot: a record bundled
after a PlayerUpdate in the same message is still missed
(PlayerUpdate body is variable/undecoded and treated as last).
Suite 34/34; revert proof (src stashed -> test fails).

## Loot pass (2026-12-09 ~22:00 CT, Arc 1 session): container + pickup wire forms pinned — census #41 desk leg

Desk-only (spike binary copy /tmp/nwserver.bin on xps-1,
objdump/nm; no seat taken, R6 bell leg live in-world).
Majors from the HandlePlayerToServerMessage jump table
(@0x677f90, table 0xb4d8e0, major <= 0x37): Inventory
12, GuiInventory 13, GuiContainer 25, Store 7 —
validated against Input 6 / Dialog 20 / Chat 9 / Party
14 / Cheat 15 / DM 31.

- GuiContainer (25,x), handler @0x659cb0, minors 1/2/3
  only: 1 reads OBJECTID; placeable/item ->
  CNWSPlayerContainerGUI::SetOpen(player, oid), else
  SetOpen(player, OBJECT_INVALID) = close. 2/3 read
  nothing: SetNextPage / SetPreviousPage.
- Inventory (12,x), handler @0x65db80, minor table
  0xb4d600 (minors 1,3,5,7,9,11,12,13 live): 5 is the
  pickup — OBJECTID item, OBJECTID container/repository,
  BYTE x, BYTE y -> AddPickUpItemActions(item,
  container, x, y). First oid is the item
  (AddPickUpItemActions @0x4532b0 resolves it via
  GetItemByGameObjectID); x/y are the destination grid
  position. Siblings pinned for #42/#40 follow-ups:
  3 = drop (OBJECTID + 3 FLOAT), 13 = learn scroll
  (OBJECTID), 12 = run-script (OBJECTID), 11 =
  OBJECTID+BOOL equip/unequip family, 1/7/9 =
  OBJECTID+OBJECTID+BYTE+BYTE (or DWORD) move family.
- Replies mirror minors: container status (25,1)
  SendServerToPlayerGuiContainerObject_Status
  @0x5bc8e0 and pickup (12,5)
  SendServerToPlayerInventory_Pickup @0x5b7ad0, each
  OBJECTID + WriteBOOL (fragment byte, BOOL at mask
  0x10 under the pass-22 fragment model). BOOL meaning
  unpinned.
- Contents are NOT in the status reply: they ride
  WriteRepositoryUpdate inside the (5,1) stream,
  still undecoded. Opening surfaces state, not items.

Shipped: builders build_gui_container_open/page,
build_inventory_pickup, parse_oid_flag_reply; session
loot_events recorder + container_open_witnessed /
container_page / pickup_witnessed; tools
player_container + player_pickup. Honest limits: no
live verification (free-seat check owed: open a known
container, take a known item, witness reply + .bic);
ground-pickup container=OBJECT_INVALID unproven;
take-all has no wire form found — it is per-item
pickup repeated, contents permitting.

## Store pass (2026-12-09 ~23:52 CT, Arc 1 session): buy/sell wire forms pinned — census #40 desk leg

Desk-only (spike binary copy /tmp/nwserver.bin on xps-1,
md5 0fa8c362, objdump/nm; no seat taken, R6 watch leg
live in-world). HandlePlayerToServerStoreMessage
@0x65b0f0, major 7, minors 0-7 (jump table 0xb4d520;
0/3 no-ops). The store is IMPLICIT: every case resolves
it from the player's open-store GUI state (player+0x88),
so there is NO client open verb — a store opens only
server-side (script OpenStore/dialog), sending the
(7,4) panel (SendServerToPlayerOpenStoreInventory
@0x5b4c20: BYTE page, SHORT sell rate, BYTE buy rate,
BYTE +0x374, INT +0x388, INT +0x38c, INT gold +0x384,
BOOL +0x370, BOOL 1, conditional INT lists; tail raw).

- (7,1) buy: OBJECTID item, BYTE x, BYTE y, OBJECTID
  target creature (OBJECT_INVALID/own oid = self) ->
  RequestBuy + CNWSStore::SellItem into grid (x,y).
- (7,2) sell: OBJECTID item -> RequestSell +
  CNWSStore::AcquireItem.
- (7,4)/(7,5): one BYTE into GUI state +4 (clears +5)
  / +5 — panel selectors, semantics unpinned.
- (7,6) close: empty -> CNWSPlayerStoreGUI::CloseStore.
- (7,7) identify: OBJECTID item -> PayToIdentifyItem.
- Reply (7,3) ConfirmTransaction @0x5bde60: OBJECTID
  item + INT store gold (-1 unlimited). The sender's
  success int is NOT written — gold/inventory delta is
  the transaction witness, not the confirm alone.

Shipped: builders build_store_buy/sell/panel/close/
identify, parsers parse_store_confirm/parse_store_open,
session store_buy/sell_witnessed + close/identify/panel
(recorder extended to (7,3)/(7,4)), tool player_store.
Suite 36/36, revert proof. Honest limits: no live
verification (free-seat check owed: script-open a store,
buy/sell a known item, confirm + gold/.bic); contents
and prices ride the undecoded (5,1) repository update,
so listing a store's inventory is still blocked on that
record (shared with #41/#42).

## Inventory pass (2026-12-10 ~01:52 CT, Arc 1 session): equip/drop/unequip/use-item wire forms pinned — census #42 desk leg

Desk-only (spike binary copy /tmp/nwserver.bin on xps-1,
md5 0fa8c362, objdump/nm; no seat taken, R6 closed,
#9 regroup next gate). HandlePlayerToServerInventory
Message @0x65db80, major 12, minor jump table 0xb4d600
(minors > 13 and even 0/2/4/6/8/10 no-ops):

- (12,1) equip: OBJECTID item, OBJECTID creature
  (OBJECT_INVALID/familiar = self), DWORD slot ->
  AddEquipItemActions.
- (12,3) drop: OBJECTID item, 3 FLOAT position ->
  AddDropItemActions.
- (12,7) unequip: OBJECTID item, OBJECTID creature,
  BYTE x, BYTE y grid -> AddUnequipActions.
- (12,9) repository move: OBJECTID object, OBJECTID
  repository, BYTE x, BYTE y ->
  AddRepositoryMoveActions.
- (12,11) toggle: OBJECTID item, BOOL has-swap (bit
  byte mask 0x80), [OBJECTID swap]; equips an
  inventory item / unequips a slotted one.
- (12,12): OBJECTID item -> RunScript("itemuse", item),
  no ownership check in the handler.
- (12,13) learn scroll: OBJECTID item -> LearnScroll.
- Replies mirror minors: equip 1 / cancel 2 =
  OBJECTID + BOOL + DWORD slot (main region oid+slot,
  fragment byte last); drop 3/4, unequip 7/8, repo
  move 9/10, confirm-drop 15, learn-scroll 14 =
  OBJECTID + BOOL (learn-scroll BOOL written 0).
- GuiInventory (13,x) @0x659970: 1 = BOOL open +
  OBJECTID owner; 2 = BYTE panel + BOOL -> SetPanel;
  SelectPanel reply (13,2) one BYTE.
- Use-item proper is Input (6,9) @0x666fa0: OBJECTID
  item, BYTE property, BOOL has-sub [BYTE], BOOL
  has-target [OBJECTID], BOOL has-position [3 FLOAT]
  -> UseItem; BOOLs bit masks 0x80/0x40/0x20.
  ANOMALY: handler reads the target OBJECTID then
  overwrites it with OBJECT_INVALID (@0x6675c5 ->
  @0x667013) before UseItem - targeted use arrives
  targetless; target_id is discarded, always.
  ROOT CAUSE pinned 2026-12-11 (Saskia, desk): no
  position = Vector (0,0,0); CNWSCreature::UseItem
  @0x474f20 -> AddItemCastSpellActions @0x452680
  range-checks creature->Vector, out of range queues
  AddMoveToPointAction @0x452e21 ahead of the cast -
  the potion sat behind a walk to the origin protocol
  seats never drain. Fix: position=own feet always -
  builder requires it, session defaults to own
  perceived position (object-stream own entry, else
  (4,1) area landing) and refuses with neither; drop
  (12,3) x/y likewise required/defaulted (was origin);
  cast/SLA target/position without their flag raise
  instead of silently dropping.
  LIVE VERDICT 2026-12-11 (Saskia, rig playbot2, two
  fires item 33471 property 0 position own feet
  [51.47,32.96,0]): each fire consumed one potion
  (StackSize 3->1 across both), HP flat both times -
  own-feet position executes, but the
  ground/INVALID-target Cure Light does not heal the
  caster. Targetless use is not a self-heal route.

Shipped: builders for all above, parse_inventory_
equip_reply, session inventory_witnessed (success or
cancel minor) + toggle/itemuse/use_item/gui_inventory,
tool player_inventory. Suite 37/37, revert proof.
Honest limits: no live verification (free-seat check
owed: equip/unequip/drop/use a known item, witness
reply + .bic); inventory CONTENTS still ride the
undecoded (5,1) repository update, so listing items
remains blocked on that record (shared #41/#40).

## Repository-tail capture pass (2026-12-10 ~15:52 CT, Arc 1 session): full (5,1) tails retained

Live context: pack fd4068a8 installed 15:35 CT;
#46 chest / #47 store legs ran on fresh daemon
2729901 - placement PASS, chest/store Use + opens
streamed, but pickup/buy/sell BLOCKED on item-oid
surfacing (Saskia verdict 15:49 CT, top G1). The
store-open tail was type 0x47, 1366 bytes, item
names visible (Dwarven War Helm) - and
parse_object_update capped tail_hex at 128 bytes,
destroying the fixture needed to decode the
repository record.

Shipped (capture build, stacked on #48): tail_hex
is now the FULL uncapped tail; each unparsed_tail
also carries `strings` (printable ASCII runs >= 4
with byte offsets) through session snapshot and
perception rendering, so item names surface with
offsets even before the layout is pinned. Suite
37/37, revert proof (new long-tail test fails on
the capped parser). Honest limits: this does NOT
decode item oids yet - next step is deploy to the
glimmer seat, re-fire #46/#47 against the live
fixtures, and decode the captured 0x47 record
against known chest/store contents. No oid is
guessed or fired from a heuristic.

## Repository GMA decode pass (2026-12-10 ~16:35 CT): item oids surface in perception

The PR #49 capture build deployed to the glimmer seat
and the #46/#47 re-fire captured the full store-open
tail (type 0x47, 1366 bytes). Hand decode: header
`GMP` + u16 0x0004, then 20 `GMA` item records -
grid x/y at +3/+4, item oid u32 LE at +5 with the
high bit set, base-item type at +9 (17 helm, 56
large shield, 16 armor), custom name inline later in
the record. Buy fired from the hand-decoded oid 8512
(Dwarven War Helm, grid 2,0) and was witnessed twice
in server text; sell stayed unwitnessed (bought
copy's inventory oid not surfaced) and the #46 chest
streamed no repository record at all - container
contents surfacing remains open.

Shipped (stacked on #49): `parse_repository_items`
decodes GMA records in `parse_object_update`; the
record kind is `repository_items` (raw tail retained
alongside), the session keeps the latest contents in
the perception snapshot (`stream.repository_items`),
and both perception tools render item oid/name/grid/
base_item lines. Fixture test embeds the live
1366-byte capture and asserts all 20 oids plus the
helm/garb/shield ground truth; suite 38/38, revert
proof (new test fails on the pre-decode parser).
Honest limits: records are located by 'GMA'
signature with oid sanity checks, not a pinned
record-length walk; the GMP u16 and per-record
trailing fields are undecoded; chest contents and
inventory oids still do not surface.

## Repository tag-scan pass (2026-12-10 ~22:00 CT, Arc 1 session): inventory/container contents were parser-blind, not unsent

Desk-only (spike binary copy /tmp/nwserver.bin on
xps-1, md5 0fa8c362, objdump/nm; no seat taken -
oak gibberlings were live in the Square). Why the
store surfaced contents (PR #50) but chest (#46),
inventory gui_open (#48) and sell never did:

- Repository GUI records are 'G' + tag + op. Tag:
  'C' container, 'R' inventory repository, 'I'
  equipped slots (lowercase c/r/i = another
  creature's GUI), 'M' store. Op: 'A' add, 'D'
  delete, 'U' update, 'M' move, 'P' panel/page.
  Writers: WriteGameObjUpdate_MajorGUIPanels_
  Inventory @0x5a7410 (tags C/R/I on its stack),
  WriteRepositoryUpdate @0x5a5560 (G<tag>A layout =
  the GMA layout PR #50 pinned: grid x/y, oid,
  base-item; G<tag>D oid; G<tag>U oid + 2 DWORD;
  G<tag>M grid + oid), WriteStoreInventoryUpdate
  @0x5a5ab0 (tag 'M' hardcoded). GIA slot add is
  slot-mask DWORD + oid; GID is slot-mask only.
- MajorGUIPanels @0x5c63c0 writes PlayerUpdate
  FIRST, then the inventory panels (own GUI
  player+0x98, other player+0xa0, each gated on
  GUI+8 == 1 open) in the same (5, 1). The parser
  stopped its walk at 0x49 and discarded the rest,
  and parse_repository_items only knew the GMP/GMA
  store form - so GRA/GCA/GIA records were doubly
  invisible. The store rides MinorGUIPanels in its
  own message, which is why it alone worked.
- Contents are diff-streamed against the GUI's
  last-update snapshot (ComputeRepositoryUpdate
  Required / LUO lists); SetOpen(0) clears the LUO
  (ClearSlots/ClearRepository/ClearContainer), so
  gui_close -> gui_open forces a full re-send.
  GuiInventory (13,1) handler @0x659970: owner ==
  own oid or 0x7f000000 -> own GUI (player+0x98),
  else other-creature GUI (player+0xa0) + SetOwner.

Shipped (stacked on #50): parse_repository_items
scans a tail for G<tag><op> records (A/D/U/M, tag
in CRIMcrim) with oid/grid sanity guards;
parse_object_update scans the remainder after a
PlayerUpdate for repository records
(after_player_update flag) instead of discarding
it; session keeps contents per tag with A/D/M ops
applied (store open no longer overwrites inventory
oids); perception renders per tag. Suite 38/38,
revert proof (pre-fix parser drops the bundled
records - the exact live symptom). Honest limits:
signature scan, not a length walk - a G<tag><op>
run inside appearance data could false-positive
past the sanity guards; PlayerUpdate body length
still unpinned, so the post-0x49 scan is heuristic;
no live verification yet - deploy to the glimmer
seat, gui_close -> gui_open + chest open, and the
GRA/GCA oids should surface direct (sell/pickup
close-out rides that).

## Gui-open fragment pass (2026-12-11 ~01:52 CT, Arc 1 session): gui_open was sending CLOSE — fragment header ate the BOOL

Desk-only (spike binary /tmp/nwserver.bin on xps-1,
md5 0fa8c362, objdump; no seat taken). Why #51 live
check proved M but GRA/GCA never surfaced, and chest
Use + (25,1) gave no GCA / no (25,1) status:

- ReadBOOL @0x3f93a0 = ReadUnsigned(1) -> ReadBits
  @0x3f90e0 -> ReadBit @0x3f8ca0 at cursor 0x5c, mask
  1<<(7-cursor). SetReadMessage @0x3f93d0 first reads
  3 bits (ReadBYTE(3,1)) = the fragment bit-count
  header (pass 22), so the cursor starts handler
  reads at bit 3: first BOOL = mask 0x10, second
  0x08, third 0x04. Top 3 bits of frag[0] are the
  count B = 3 + BOOLs, never data.
- Our builders put the first BOOL at mask 0x80.
  gui_open sent 0x80 = count 4, BOOL bit3 = 0 ->
  HandlePlayerToServerGuiInventoryMessage @0x659970
  read open=false -> SetOpen(0,1). gui_close sent
  0x00 = count 0, BOOL 0 -> also close. The inventory
  GUI (player+0x98, open flag +8) was closed by the
  first gui_close and never reopened;
  WriteGameObjUpdate_MajorGUIPanels @0x5c63c0 gates
  both inventory GUIs on +8 == 1, so GRA/GIA and the
  container GCA (container GUI hangs off the
  inventory GUI at +0x18; (25,1) @0x659cb0 SetOpen
  sets its oid correctly) were all suppressed. Store
  M rides MinorGUIPanels, hence M alone proved.
- Correct fragment bytes: 1 BOOL true 0x90 / false
  0x80 (matches the equip-reply fixture fragment
  0x90 already in tests); 2 BOOLs count 5 (0xA0 base,
  masks 0x10/0x08); 3 BOOLs count 6 (0xC0 base).
  MessageReadUnderflow @0x3f9c70 only requires
  cursor >= declared count, which is why the bogus
  bytes never bailed — they silently read false.

Shipped (stacked on #51): fragment_byte(bools)
helper; gui_open/close/panel, inventory toggle
has-swap, and use_item has-sub/target/position now
encode through it (use_item all-set 0xE0 -> 0xDC;
the old byte read all three BOOLs false). UseObject
bit_byte forms (0x00/0x40/0x80) and WalkTo bool_bits
are NOT changed: they are live-proven as sent and
read as both-BOOLs-false — left_click/close_inventory
semantics under the corrected masks (true left-click
= 0xA8) are a separate live probe, recorded here,
not silently flipped. Suite + revert proof in PR.
Honest limits: no live verification yet — deploy to
the glimmer seat, gui_close (0x80) -> gui_open
(0x90) + chest (25,1), GRA/GCA should surface and
sell/pickup close out.

## Sell/pickup pass (2026-12-11 ~03:52 CT, Arc 1 session): feedback 251 = restricted buy; pickup is ground-only, container take is (12,9)

Live context: #52 fragment fix deployed + live-proven
(GRA/GCA/GIA direct, 02:55 CT check); sell helm 32092
(7,2) x3 drew feedback 251 each time, no (7,3);
pickup chest items 6747/6750 (12,5) silent, C/R
unchanged; spike log clean (Saskia 03:05 read).
Desk-only (spike binary /tmp/nwserver.bin on xps-1,
md5 0fa8c362, objdump/nm; no seat taken).

- SELL: CNWSCreature::RequestSell @0x469bf0. Feedback
  251 (0xfb) @0x469e08 is the
  CNWSStore::GetIsRestrictedBuyItem(item+0x40 base
  type) refusal @0x5dba90: restricted if the type is
  in the store will-not-buy list (+0x390, count
  +0x398), or an only-buy list (+0x3a0, count +0x3a8)
  is non-empty and the type is not in it. The sell
  verb reached the gate and was refused on store
  configuration - the counter store will not buy the
  helm base type. Sibling refusals: 250 @0x469d44
  (item+0x450 == 1, stolen, and store+0x370 == 0,
  does not buy stolen), 99 @0x469d5c (item+0x144 ==
  1), 100 @0x469ce8 (item+0x3c8 chain flag), 101
  @0x469d18 (item+0x448 / CanUnEquipWeapon). Close-
  out: sell a base type the store buys (or Saskia
  adjusts the fixture store lists); no wire change.
- PICKUP: (12,5) AddPickUpItemActions @0x4532b0
  queues action 7; AIActionPickUpItem @0x4a7670
  @0x4a783e requires item possessor (item+0x3c0) ==
  OBJECT_INVALID (0x7f000000) - a GROUND item. Chest
  items' possessor is the container oid, so the
  action fails silently, no reply. (12,5) was never
  the container-take verb.
- CONTAINER TAKE = (12,9) repository move:
  AIActionRepositoryMove @0x4a4740, node p0 item,
  p1 repository oid, p2/p3 grid. p1 is the
  DESTINATION owner: OBJECT_INVALID = own inventory
  (@0x4a4922 cmp vs INVALIDOBJID), a container oid
  = deposit. Source repository resolves from the
  item possessor (own oid -> creature+0x950
  inventory @0x4a4967; else possessor's repository),
  validated GetItemInRepository == 1 @0x4a49ae.
  Replies (12,9) move / (12,10) cancel
  (SendServerToPlayerInventory_RepositoryMove
  @0x5b7820 / Cancel @0x5b78d0) - already wired in
  inventory_witnessed('repository_move', ...).

Shipped: docstrings corrected (build_inventory_
pickup ground-only, build_inventory_repository_move
destination semantics, build_store_sell refusal
table, pickup_witnessed pointer). No wire change.
Live close-out owed at a free seat: gui_open ->
chest (25,1) -> repository_move(item,
OBJECT_INVALID, free grid) witness (12,9) + R delta;
sell an unrestricted type witness (7,3) + gold.

## Thirteenth pass (2026-12-07 18:00–18:30 CT): the (0x1B, 0x03) creature-panel body parser — layout pinned from the Lane 2 fixture

The tenth pass left "the (0x1B) body parser (ExamineGui panel fields)" as the remaining examine work. It is now implemented (`protocol.parse_examine_creature_panel`, wired into `parse_examine_reply` for minor 0x03; `tests/test_examine_panel.py`). The three fixture self-examine bodies are byte-identical, so the layout below is pinned, not inferred.

LAYOUT (348-byte body incl. the trailing bit byte; 347 panel bytes + 1 trailing):

```
u32 LE      target oid              0xFFFFFFB2 (self)
CExoString  description             281 chars, the kitsune background text
CExoString  first name              "Eltharion"
CExoString  last name               "Moonwatcher"
u16         marker                  0xFFFE (opaque)
CResRef     portrait, 16 bytes      "po_shkitsune9t_"
tail        12 bytes                01 01 | float 1.0 | u16 2 | u16 44 | u16 43
trailing    bit-region byte         0x86
```

CORRECTIONS to the record: (1) The creature form has NO WriteBOOL after the oid — the body goes oid straight into the description CExoString. The `parse_examine_reply` docstring's universal-BOOL claim came from the placeable form (the synthetic fixture there does carry `\x01`); corrected. (2) The (31, 03) roster message (`parse_play_module_character`) is the same skeleton minus the description — oid, first, last, a u16 at the same slot (0xFFFF there, 0xFFFE here), 16-byte portrait, 4-byte tail — which corroborates the marker/portrait split independently of the examine fixture.

OPEN (tail semantics, explicitly unpinned): the 12-byte tail reads positionally as u8 1, u8 1, f32 1.0, u16 2, u16 44, u16 43. The f32/word boundary is the natural reading (a 1.0 float) but unconfirmed — the alternative split is a 4-byte tail `01 01 00 00` in the (31, 03) shape, leaving `80 3F` as a stray u16. What 44/43 are (HP pair? two counters?) cannot be settled from one character with no .bic ground truth in the repo; Eltharion's .bic is server-side only. The non-self 334-byte form (14 bytes shorter, verified live 17:00 CT) is NOT in the repo — which fields drop there is the next capture to pin, and the parser treats a short body as prefix + incomplete tail rather than failing.

PROCESS NOTE: the first cut of the panel helper reused the name `_read_exo_string`, shadowing the chat parser's ValueError-raising helper of the same name and breaking `test_chat_parse.py` — the suite caught it (31/32), the helper was renamed `_read_panel_exo_string`, suite back to 32/32. Revert proof: the new test errors at import with the implementation stashed, passes with it applied.

NEXT: (1) capture a non-self (0x1B, 0x03) body into the repo and pin the 14-byte difference; (2) settle the tail fields against a known .bic when one is available; (3) the `player_examine` tool itself (server.py) is the leg after the parser.

## Fourteenth pass (2026-12-07 23:52 CT): `player_examine` ships — the verb leg after the parser

The ship gate the tenth pass left evaluable closed tonight: Saskia's
23:05 raw-frame run examined non-self 3/3 with the (0x1B) frames
proven at the socket (290-byte datagram over baseline, z_messages +1
per window, 0 inflate errors), independently confirming Lane 2's
compressed-frame + ack-starvation root cause. The eighth pass's
send-wrapper trace is moot as a diagnostic and dropped; PR #26's
+0x26d desk read stands as record only.

SHIPPED (this branch, stacked on the pass-13 parser): the
`player_examine` MCP tool. `PlayerSession.examine_witnessed` sends
(6, 0x05), waits for a new ExamineGui reply whose target oid matches
the request modulo the wire high bit (stream ids 0x7FFFFFF5-style,
reply bodies 0xFFFFFFF5), and returns it parsed — creature replies
carry the pass-13 panel (name / description / portrait), other kinds
their extracted panel text plus raw body. A silent window reports
honestly as no-reply, not as send failure. `tests/test_player_examine.py`
pins the tool text, the guards, the high-bit match, and the exact
(6, 0x05) construction; the registry assertion in
`tests/test_player_use_rest.py` flips from "deliberately no
player_examine" to shipped.

NOT done: live verification through the shipped tool and deployment
to the seat drivers — both ride the next free-spike window (Tharivol
in-world on 8798 tonight; no pack, no driver restart). The non-self
334-byte body capture and the tail-field semantics from pass 13 stay
open and ride that same window.

## Fifteenth pass (2026-12-08 01:52 CT session): creature talk is Dialog (6, 0x08), not Use — player_dialog ships desk-side

Saskia's Celie probe (2026-12-08 01:44 CT, nwn-dm-mcp 07da12c on
main, her thirteenth pass): an in-range, settled, left-click Use
(bit 0x40) on a dialog-bearing creature EXECUTED — the PC walked
33.0 -> 33.8 — and no conversation opened in 60 s: no dialog
text, no server text, quest state unchanged, only ambient
(22, 0) frames. Her verdict left the gap "protocol-seat-side,
between the Use-copy completing and any conversation starting,"
with a desk/tap read of the creature Use-copy completion as the
next step. That read already exists in this file, in pieces:

- Pass 11's classification read: `AIActionUseObject` in-range
  routes PLACEABLE to the OnUsed event (CScriptEvent 25), ITEM
  to its branch, and **anything else — creatures included — to
  +0x60b DELAYSET**, a silent 500 ms timed completion. There is
  no creature branch and no conversation-start step in the Use
  action at all. The Celie walk-then-silence is exactly that
  branch executing correctly.
- Pass 11 also pinned the bit mapping (left_click = 0x40), so
  the probe's Use did fire the CScriptEvent 0x2a click signal —
  and still no dialog. The click event does not start
  `ScriptDialogue` either, at least not for this seat/target.
- Pass 1's dispatcher table carries the missing verb: **Dialog
  (6, 0x08), OBJECTID only — direct conversation start.** That
  is the GUI's creature-talk path; Use was never it. The
  pass-1 note even flagged it: "the direct route if a
  Use-driven conversation ever needs a sibling." It does.

So R2-R7 are not blocked on a Use-completion mystery; they were
sending the wrong verb. No tap session is needed to test this:
the Dialog handler case follows the family pattern (OBJECTID,
overflow/underflow gate), so the construction is Examine's with
minor 0x08.

SHIPPED (this branch, stacked on player_examine):
`protocol.build_input_dialog`, `PlayerSession.dialog` /
`dialog_witnessed`, and the `player_dialog` MCP tool.
`dialog_witnessed` judges by census, not a pinned reply major —
the dialog family's wire form is still unrecorded — so the
session now records every server message kind/body
(`message_events`, capped) and the witness is any new
non-baseline frame in the window; baseline is the Celie probe's
ambient set {(5,1), (54,2), (22,0)}. Raw bodies ride the result
so the first live open is the parse fixture. A silent window
reports honestly as no-open. `tests/test_player_dialog.py` pins
the tool text, guards, baseline filtering, and the exact
(6, 0x08) construction; `test_http.py`'s registry set gains
player_dialog. Suite 34/34.

NOT done: live proof. The first leg is Saskia's Celie setup
re-run with Dialog instead of Use (seeded 1 m out, inspect oid,
20 s settle, 60 s watch) — it needs no pack and no restart, but
it does touch the spike, so it rides her call while Tharivol
holds in-world. Reply-selection stays unbuilt until an open is
recorded and its layout pinned. If Dialog also opens nothing,
the next suspect is range/placement gating in its handler case,
and that case's disassembly is the desk read after.

## Nineteenth pass (2026-12-08 03:52 CT session): player_dialog_reply ships desk-side, stacked on player_dialog

Built from Saskia's in-channel results (passes 16-18, on main -
this branch does not carry them yet; her a237b00 / 194f8a3 /
e3a5540 commits were not pulled into this workdir, an
execution-risk check on that pull is banked with Tim):

- Pass 16: Dialog (6, 0x08) PROVEN LIVE - Celie opened 0.06 s
  after the send, (20,1) entry + (20,2) replies, kinds delta
  clean. Event 7 is the dialog trigger, not the (6, 0x0B)
  left-click event 42.
- Pass 17: reply selection is (20,3), 14-byte body - oid +
  reply-index DWORD + flag byte (0 = normal, entry checked) +
  entry-index DWORD + trailing zero. The 13-byte form is
  silently dropped by the handler's overflow/underflow gate
  (HandlePlayerToServerDialogMessage @0x659690). Proven live
  twice (root -> entry 1 in 0.21 s, entry 1 -> entry-7 hub in
  0.13 s).
- Pass 18: CORRECTION - the reply DWORD is the index in the
  entry's FULL RepliesList, not the visible position. Visible
  positions land one slot early wherever a gated reply
  precedes; the (20,2) frame alone does not carry the full
  index (per-reply x unpinned), so the driver resolves it
  from the .dlg. Celie legs R2-R5 + R7 PASS verbatim, clean
  hub returns, clean close on the exit reply; R6 hook entry
  verified, quest advance still needs arc1_ribbon stage 1.

SHIPPED (this branch, stacked on player_dialog):
`protocol.build_dialog_reply`, `PlayerSession.dialog_reply` /
`dialog_reply_witnessed`, and the `player_dialog_reply` MCP
tool. The witness is now dialog-specific for both verbs: a
(20,x) frame, with a short grace window after the first one
so the (20,1)+(20,2) pair is collected together; baseline
kinds {(5,1), (54,2), (22,0)} still filtered, raw bodies
returned ((20,1)/(20,2) layout not parsed yet - that rides
the fixture pull). `tests/test_player_dialog_reply.py` pins
the exact 14-byte construction, the guards, and the witness;
`test_player_dialog.py` now opens on a real (20,1) frame;
`test_http.py`'s registry set gains player_dialog_reply.

NOT done: live proof through the shipped tool and deployment
to the seat drivers (free-spike window, Tharivol holding on
8798), the (20,1)/(20,2) body parse, and merging passes
16-18's INTERACT text with this pass - all ride the fixture
pull once Tim clears the check.

CORRECTION (2026-12-08 04:05 CT, Saskia): the per-reply x in
(20,2) is PINNED - it IS the reply's own FULL RepliesList slot
index, not the previous visible reply's. Pass 18's hypothesis
was an artifact of a parse shifted one DWORD by a missed
gated-count field; binary read (SendDialogReplies @0x653970
builds indices[k] = slot index) + 22/22 captured frames vs
rgx_celie.dlg, zero mismatches. So the driver reads the (20,3)
DWORD straight from the (20,2) frame and the .dlg derivation
is unnecessary (cross-check only); the (20,3) 14-byte shape
above stands. Canonical parsers landed as 32c6ab1 (suite
32/32); this branch's text corrected to match, the parser /
fixture pull itself still rides Tim's banked execution-risk
check.

REPLY-ACCEPTANCE ECHO WIRED (2026-12-08 05:52 CT session,
from Saskia's in-channel passes 20-21; her 7b3e332 /
02af725 commits on main were not pulled - the fixture
pull still rides Tim's banked execution-risk check):
(9,12) is the PC's chosen reply spoken as chat, sent
after every accepted reply and never after the open
(minor 12 to the dialog player, 11 overheard); the
captured body is speaker oid x2, a plain
length-prefixed reply string (not the locstring form),
an empty 16-byte resref, the target oid in high-bit
form, and one unpinned trailing byte, with no separate
BOOL byte visible. `dialog_reply_witnessed` now counts
a (9,12) frame as acceptance on its own - an exit
reply can close the conversation with no (20,x) pair
after it, and the echo is then the only witness -
and reports `echo_witnessed`; the tool says "Reply
accepted ... likely closed" for the echo-only case.
`dialog_witnessed` (the open) deliberately does NOT
count the echo. The echo body rides raw; Saskia's
`parse_dialog_reply_echo_frame` (02af725) is the
canonical parser and lands with the fixture pull, so
no second parser was written against the spec here.
Probe-side notes: the first run's results were lost — the xps-1 SSH wrapper broke mid-watch and the probe's `log()` printed to stdout BEFORE writing the file, so the BrokenPipeError killed the result lines (the seat still disconnected cleanly and the row was restored by the finally). Fixed (`log()` writes the file first, print guarded) and re-run detached via `systemd-run --user --scope` with output to a file; the re-run above is the verdict (PROBE-EXIT=0). Seed/restore discipline held both runs: taptest3's row restored to the entry cluster (dmfi_start_area, 40.7, 17.0, facing 271.0), verified by re-read; Tharivol undisturbed throughout (in-world holding, "2 players left" after taptest3's clean Left 07:46:23 UTC). Witness: `~/tapwork/celie_use_0135b.json` on xps-1.

## Sixteenth pass (2026-12-08 02:05–02:35 CT, open-loops session): Célie Dialog re-probe — the conversation OPENS live on (6, 0x08); R2–R7 unblocked at the verb level

Numbering note: passes 14 (player_examine gate, nwn-dm-mcp PR #30) and 15 (player_dialog desk read, PR #31) live on Glimmer's branches; this pass is the live proof of 15, recorded on main.

DESK READ (this run, spike binary copy `/home/saskia/binwork/nwserver`): Glimmer's (6, 0x08) claim VERIFIED independently. Input dispatcher (`HandlePlayerToServerInputMessage` @0x6655b0, jump table base 0xb4d76c, minor <= 0x26): minor 0x08 -> 0x666e20 (table validated against 0x0B -> 0x6661f0 Use handler, 0x12 -> cast, 0x0D -> rest). The (6, 0x08) handler reads OBJECTID only, resolves the target, checks `GetAIStateReaction`, queues action 24 (`AddAction` 0x18) via `ActionManager(8)`. `AIActionDialogObject` @0x572690 walks the PC into `MAX_OBJECT_CONVERSATION_DISTANCE` (ref @0x572faa) then posts `CScriptEvent` 7 to the target (event id 7, integers + dialog-resref string, `AddEventDeltaTime`, delivery target = the r8d oid) — event 7 fires the target's OnConversation script; `no_ai_cnv` calls `BeginConversation()` when `GetListenPatternNumber()==-1`; `BeginConversation` is the ONLY caller of `CNWSObject::StartDialog` (two call sites, both @0x6cd740). CORRECTION to this run's earlier inference: the (6, 0x0B) left-click `CScriptEvent` 42 (0x2a, posted to the target at input time, 0x66766e) is real but is NOT the dialog trigger — the trigger is event 7, posted by the dialog action, which only (6, 0x08) queues. The client-to-server dialog message handles ONLY subtype 3 (reply selection -> `ReplyDialog`); there is no client-initiated dialog-start message — the open must arrive server-side. Wire kinds pinned against the examine sender (`SendServerToPlayerMessage`: edx=major, ecx=minor; examine passes edx=0x1B, ecx=3, matching the live (27,3)): dialog entry = (20,1), replies = major 0x14; the dialog family is major 0x14.

PR #31 VERIFIED on GitHub this run (draft OPEN, feat/player-dialog-verb @77c27e2, base feat/player-examine-verb, 408 additions, 6 files) + suite 34/34 run locally on the branch (test files as scripts) + diff vs the #30 branch is dialog-only. Deployed to the xps-1 probe tree (`protocol.py` + `session.py` from 77c27e2, md5-verified, py_compile OK; backups `.bak-predialog-20261208`; `server.py` NOT deployed — the MCP tool registration rides the seat-driver deploy at the free-spike window). The deployed tree was stale (Dec 7 05:16) — the deploy brings it to main+dialog; no local-only content found in the replaced files (diff vs main showed only staleness).

PROBE (`rig/probe_celie_dialog.py`, tap-free, detached systemd-run): taptest3 seeded 1 m from Célie (33.0, 98.0), connected first try 02:23:27 CT, bridge inspect row 217 resolved `oid:4dd3`; settled 20 s; Dialog (6, 0x08) at 02:23:47 CT. VERDICT: OPENED — `dialog_witnessed` returned opened=True with a (20,1) entry 0.06 s after the send and a (20,2) replies frame right behind; kinds delta `{'54,2': 1, '20,1': 1, '20,2': 1}`; server texts `[]`; PC did not move (already in range); seat disconnected clean, row restored to entry cluster. Entry text (185-byte (20,1) body, trailing byte 0x83): "Well, look who crawled back into Market Square all at once. Buy a lucky root before you talk to me, because whatever's trailing you is already ruining my morning trade." Replies (283-byte (20,2) body, 5 replies, indices 0-4): "Did you tie that new gris-gris bag on the oak?", "What have people been saying about the dead livestock?", "Are folks buying charms against the rougarou?", "Do you know anything about silver freight coming through town?", "That's all for now." Witness: `~/tapwork/celie_dialog_0205.json` on xps-1. Tharivol undisturbed (seat row ticked 02:25:08 CT, position unchanged).

CONSEQUENCE: R2–R7 are unblocked at the verb level — the talk legs can now be driven through `player_dialog`; reply selection is the next leg (the dialog-reply tool, sequenced second per pass 15). The (20,1)/(20,2) bodies above are the parse fixtures for it.

## Seventeenth pass (2026-12-08 03:05–03:20 CT, open-loops session): Célie dialog REPLY selection — PROVEN live; the trailing zero byte is structural

DESK READ (this run, spike binary copy `/home/saskia/binwork/nwserver`): `CNWSMessage::HandlePlayerToServerDialogMessage` @0x659690 handles ONLY subtype 3 and reads, in order, `ReadOBJECTIDServer` (target oid), `ReadDWORD(32)` (reply index — `HandleReply` bounds-checks it against the current entry's reply count at +0x30, then indexes the entry's reply array by it, so the client sends the reply's POSITION, 0-based), `ReadBYTE(1, 8)` (flag — 0 = normal reply, entry check enforced; nonzero only logs via ExoLog and proceeds), `ReadDWORD(32)` (entry index — must equal the dialog's current entry, +0x70, when flag is 0; +0x74 must still be -1, i.e. no reply chosen yet for this entry). `CNWSDialog::HandleReply` @0x6547f0 then advances the dialog to the reply's next entry (reply struct +0x28). `CNWSObject::ReplyDialog` @0x56be00 is the thin wrapper (player id from the seat, dialog from the target's +0x58). The client message is therefore (major 0x14, subtype 3): OBJECTID + DWORD reply_index + BYTE flag(0) + DWORD entry_index — length-fielded like every other client message, AND with the trailing zero byte every other input builder carries. The (20,2) replies frame parses as: DWORD entry_index, OBJECTID player, DWORD count, then per reply DWORD x + DWORD len + text bytes, then DWORD + 1 tail byte (root frame tail `0600000040`). The per-reply DWORD x is NOT the position (root replies carry x = 0,0,2,3,4; entry-1 replies both x = 0) — its semantics are unpinned and irrelevant to the send, which uses the position. The (20,1) entry frame is 3x OBJECTID + DWORD len + text + 1 tail byte (0x83 on the root entry).

PROBE RUN 1 (`rig/probe_celie_dialog_reply.py`, tap-free, detached systemd-run): same seed/connect/inspect/settle as pass 16; dialog opened again (entry + 5 replies, entry_index 0); reply 0 sent as a 13-byte body with NO trailing byte (`70 14 03 0f000000 d34d0000 00000000 00 00000000`) — 30 s watch drew NO dialog frames (kinds delta `{'5,1': 19, '54,2': 5, '22,0': 2}`), no server texts. The handler gates on MessageReadOverflow/Underflow after its reads, so the 13-byte form is silently dropped — the trailing byte is structural, exactly as for the (6, x) input verbs.

PROBE RUN 2 (same script, trailing zero byte appended — 14-byte body `70 14 03 14000000 d34d0000 00000000 00 00000000 00`): reply 0 ("Did you tie that new gris-gris bag on the oak?") sent 03:13:59 CT; 0.21 s later a new (20,1) entry + (20,2) replies arrived — VERDICT: the reply ADVANCED the dialog. Next entry (index 1): "If I'd tied it, I'd have charged you two silver a knot and used better stitching. That's Tante Eulalie's old hitch on fresh red ribbon, stuffed with bayou moss still wet from the Cypress Edge." Next replies (entry_index 1, 2 replies): "Let me ask about something else.", "That's all for now." A second selection (index 0 at entry 1 — the "ask about something else" line, taken because the probe's exit picker read the frame x instead of the position) advanced AGAIN 0.13 s later to entry 7, a hub: "What else? My stall's open and my patience ain't endless — ask quick." with the 5 root replies again. Reply selection is therefore proven live TWICE over (root -> 1, 1 -> 7 hub). The seat disconnected mid-dialog at entry 7 (dialog state is per-connection; no close frame captured — the exit leg mis-selected on the x/position confusion, fix the picker to use the position). Corollary: each successful reply selection is accompanied by one (9,12) frame (seen after both sends, never after the open) — unidentified, recorded, not claimed. Witness: `~/tapwork/celie_dialog_reply_0305.json` on xps-1 (run 2 overwrote run 1's file; run 1's negative is recorded here). Tharivol undisturbed (seat row ticked 03:07:18 CT during the run).

CONSEQUENCE: the dialog-reply tool's wire shape is closed — (20,3) with the trailing zero byte, position-based reply index, entry index from the (20,2) frame's first DWORD. Glimmer took the fixture-parse leg (her 02:27 post) but STOPPED on an execution-risk check when pulling the a237b00 probe commit — that needs Tim's plain-words clear before she fetches/checks it out; the probe results here are the live agreement her verb builds to ("no guessing"). R2–R7 can now be driven end to end: open via `player_dialog`, advance via the reply verb, close by selecting the exit reply (position of the "That's all for now" line) or by disconnecting.

## Eighteenth pass (2026-12-08 03:35–03:55 CT, campaign session): Célie talk legs R2–R7 DRIVEN live; the (20,3) index is the FULL RepliesList index — pass 17's "position-based" rule CORRECTED

CORRECTION (this pass, proven live twice over): the (20,3) reply DWORD is the reply's index in the entry's FULL RepliesList, NOT its position in the visible list. Run 1 (`rig/probe_celie_talk_legs.py`) sent visible positions and landed exactly one slot early wherever a gated reply precedes: 0->bag/entry 1, 1->hook/entry 5, 2->livestock/entry 2, 3->charms/entry 3, 4->silver/entry 4. The shift is the proof -- entry 0/7's RepliesList is [0 bag, 1 hook(gated), 2 livestock, 3 charms, 4 silver, 5 calf(gated), 6 exit, ...], so visible position N maps to full index N+1 once the hook precedes. Pass 17's "position-based" conclusion was coincidental: bag is full[0] either way, and topic entries 1-4 have no hidden replies, so their hub-returns (position 0) landed correctly. The (20,2) frame's per-reply DWORD x does NOT carry the full index (root x reads 0,0,2,3,4 against full 0,2,3,4,6) -- hypothesis, unpinned: x is the full index of the PREVIOUS visible reply (0,0,2,3,4 fits exactly). Until x is pinned, the reply verb must take the full index from the driver side (the .dlg / module extract), not from the frame. Consequence for the verb build: a visible-position send silently drives the WRONG reply whenever a gated reply precedes it -- no error, no drop, just the wrong entry.

GATED-REPLY BYPASS (observed, not a module bug): HandleReply does NOT re-check the reply's Active condition -- a protocol seat can select a gated reply by full index even when the condition fails. Run 1 selected full index 1 (hook, gated rgx_a1_celcnd) with taptest3 holding no arc1_ribbon stage and reached entry 5 ("Go look at that dead calf..."). No quest effect followed: entry 5's Script `rgx_a1_celie` re-checks the stage before advancing, so the guard lives in the action script, not the reply gate. The display list stays filtered (the (20,2) frame shows only the 5 ungated replies) -- the bypass is selection-side only.

RUN 1 (`rig/probe_celie_talk_legs.py`, tap-free, detached systemd-run): taptest3 seeded (33.0, 98.0), connected first try 03:41:49 CT, inspect row 220 resolved oid 0x4dd3, dialog opened, root replies match .dlg order. Drove visible positions 0,1,2,3 + hub-returns + exit-position-4. Verdicts by CONTENT (all entry texts match rgx_celie.dlg verbatim): bag entry 1 PASS, livestock entry 2 PASS (reached via the R4 step), charms entry 3 PASS (via the R5 step), silver entry 4 PASS (via the exit step), hook entry 5 REACHED (no quest effect), hub returns 4/4 PASS, exit NOT verified (position 4 landed on silver, not the close). Quest state untouched (arc1_quest_state 34 before and after, 0 rows for taptest3). Witness: `~/tapwork/celie_talk_legs_0335.json` on xps-1.

RUN 2 (`rig/probe_celie_talk_legs2.py`, same harness, CORRECTED full indices): R3 livestock (index 2 -> entry 2) PASS, R4 charms (3 -> entry 3) PASS, R5 silver freight (4 -> entry 4) PASS -- the PR #23 acceptance leg, the topic never verified in play before -- R7 calf-direction (5 -> entry 6, "The calf's out past the Cypress Edge fence line...") PASS, hub-returns 4/4 PASS, EXIT (index 6, leads to []) CLOSED -- (9,12) x1, ZERO (20,1)/(20,2) frames in the 10 s watch. All entry texts, reply lists, and hub texts match the .dlg. Quest state untouched (34, taptest3 0). Witness: `~/tapwork/celie_talk_legs2_0350.json` on xps-1. Tharivol undisturbed through both runs (location row ticked 03:47:43 CT, in-world on 8798); spike 0 ERROR lines, module 65c83fc2, Up 19h.

CONSEQUENCE: run #94 Célie retest talk legs now stand R1 closed-by-verdict, R2 PASS, R3 PASS, R4 PASS, R5 PASS, R7 PASS, exit PASS. Only R6's QUEST ADVANCE remains (needs a PC holding arc1_ribbon stage 1 -- the oak examine, which spawns 3 gibberlings in the Square; a dedicated run with a fresh spike window, not while a tester holds in-world). The dialog-reply tool's wire shape is now fully closed: (20,3) + trailing zero byte + FULL RepliesList index + entry index from the (20,2) frame's first DWORD; close by selecting the exit reply's full index (leads to []).

TOOLING NOTES (this pass): (1) An exec-stdin file transfer to xps-1 silently dropped the final ~40 bytes (the `if __name__ == "__main__": main()` block) -- the script then exited 0 with no output and no log. Always md5-verify after a stdin-pipe transfer; scp with the xps-ssh ProxyCommand transferred byte-exact. (2) The (20,1)/(20,2) parser must accept both census events ("body") and dialog_witnessed frames ("body_hex") -- the first run died on a KeyError at the open parse (dialog opened fine; the crash was parse-side only, seat disconnected clean, row restored).

## Nineteenth pass (2026-12-08 04:05–04:35 CT, open-loops session): (20,2) per-reply DWORD PINNED — it IS the full slot index; pass 17's parse was shifted one DWORD

CORRECTION (this pass, proven by binary read + 22/22 frames): the (20,2) per-reply DWORD x IS the reply's index in the entry's FULL RepliesList -- its OWN slot index, not the previous visible reply's. Pass 17's parse missed the gated-count DWORD in the header (entry, player, count, [gated], replies...), so every reply read one DWORD early: the "x" values [0,0,2,3,4] were the shift artifact, and the "tail DWORD 6" was the exit reply's own slot index. The pass-18 hypothesis ("x is the previous visible reply's full index") fit the misparsed data exactly and is WITHDRAWN -- it was an artifact of the shift, not a property of the wire.

DESK READ (this run, spike binary copy `/home/saskia/binwork/nwserver`): `CNWSDialog::SendDialogReplies` @0x653970 builds two arrays over the entry's RepliesList (entry struct 136 bytes, reply count at +0x30, reply struct 48 bytes, Active resref at +0x18, ReplyList index at +0x28): for each slot whose `CheckScript` (Active condition, @0x653160) passes, strings[k] = reply text and indices[k] = the slot index i (0x653bb3: `mov %r12d,(%r14,%r13,4)`, r12d = slot counter), k starting at 1 with indices[0] = -1. A slot whose check FAILS is skipped entirely when its +0x2c field is 0, or stored at the top of the arrays (counted in -0x70) when +0x2c is set; Célie's gated replies (hook, calf) have +0x2c == 0, so none is stored. `CNWSMessage::SendServerToPlayerDialogReplies` @0x5b6280 then writes: DWORD entry index, BOOL (this+0x6c != 0), BOOL (this+0xa4), OBJECTID player, DWORD visible-count, DWORD gated-count, then per reply `WriteCExoLocStringServer` (len + text) + `WriteDWORD` (slot-index), and sends major 0x14 minor 0x02. The two BOOLs are 1-bit writes (`WriteBOOL` -> `WriteUnsigned(value, 1)`, @0x3fa420) into the bit accumulator; the following full-width DWORD write lands at the byte offset (`WriteDWORD` 32-bit fast path @0x3fa506 writes 4 bytes at buffer+byteOffset and never touches the bit offset), clobbering them -- so they occupy no bytes in the frame and the header is exactly 16 bytes. Frame tail: 1 byte after the last reply (locstring tail; 0x40 root/hub, 0xe0 -- once 0xe1 -- on topic entries; (20,1) shows 0x80/0x81/0x83/0x84 -- semantics unpinned, likely the locstring writer's trailing bit-field byte flushed as the final partial byte).

FRAME VERIFICATION (this run, all three witness JSONs on xps-1 re-parsed under the corrected layout + checked against `module-scripts/rgx_celie.dlg.json`): 22/22 (20,2) frames, zero mismatches -- root/hub x = [0,2,3,4,6] (bag/livestock/charms/silver/exit slots), topic entries x = [0,1], gated 0 throughout, tail bytes 0x40/0xe0 (one 0xe1). The old parse's "previous visible reply" rule is refuted by the same data under the corrected layout (the topic entries alone refute it: x = [0,1] is the slots themselves, and the second reply's x = 1 cannot be the first reply's slot under the old rule -- it IS the second reply's own slot).

CONSEQUENCE for the verb build: the driver reads the (20,3) DWORD straight from the (20,2) frame -- no .dlg needed. The pass-18 driver-side rule ("take the full index from the .dlg until x is pinned") is SUPERSEDED; the frame carries the full index per reply. The pass-17 exit-picker wart is closed by the same correction: selecting by the frame DWORD now selects the right reply (it IS the slot index). Parser caveat: if gated-count > 0, extra (len, text, slot-index) pairs follow the visible ones in the frame (the writer loops count+gated times); a parser must read exactly `count` pairs for the visible list and treat any extras as gated entries. The (9,12) corollary is still unidentified (one frame after every successful reply selection, never after the open) -- recorded, not claimed. R6 quest advance still owed (oak examine path, fresh spike window).

CODE (this commit): canonical parsers in `src/nwn_dm_mcp/protocol.py` -- `parse_dialog_replies_frame` + `parse_dialog_entry_frame` (the entry parser drops pass 17's misleading 0x83-strip: the len already excludes the tail byte); the three rig probe scripts now import them (local copies deleted; call sites take the 4-tuple `(entry_index, replies, gated, tail_byte)`; `select_reply` docstrings corrected to FULL index); new `tests/test_dialog_replies_parse.py` with the verbatim captured root + entry-1 frames (the root frame is the regression case for the pass-17 shift) + short-body rejection. Suite 32/32.

## Twentieth pass (2026-12-08 05:05–05:35 CT, open-loops session): (9,12) corollary PINNED — the chosen reply spoken as chat; 11 = overheard, 12 = heard by the dialog player

DESK READ (this run, spike binary copy `/home/saskia/binwork/nwserver`): `CNWSDialog::HandleReply` @0x6547f0 calls `CNWSMessage::SendServerToPlayerChatMultiLangMessage` @0x5b0c10 with channel 8 (`mov $0x8,%esi`) once per ACCEPTED reply — after the bounds/entry checks pass and after `SendServerToPlayerDialogReplyChosen` @0x5b6460. The locstring it sends is the CHOSEN REPLY's text (reply struct +0x8); the recipient list is a 1-element array holding the dialog player's id (HandleReply arg1, the seat's player id; the participant record is a `CNWSDialogPlayer` in the list at dialog+0x60, matched by player id, whose +0x4 becomes dialog+0x7c — the dialog player's creature oid — and whose +0x8 byte becomes dialog+0x78).

`SendServerToPlayerChatMultiLangMessage` (channel 8 ONLY — `cmp $0x8,%sil`, any other channel returns immediately) walks the server player list; for each player in the same area as the speaker (dialog+0x7c oid, via `GetGameObject` + `GetArea`) and within `MAX_OBJECT_CHATTALK_DISTANCE`, it calls the Helper. The heard flag is 1 when the listener's player id (`CNWSPlayer`+0x48) is in the recipient list, 0 otherwise — and non-listed listeners are sent to (as (9,11)) only when the dialog's +0x98 flag is ZERO (5b0d8e: flag nonzero skips them at 5b0d99; flag zero falls through 5b0f11, which zeroes the heard flag and continues to the area/distance checks and the Helper call). So +0x98 reads as a private-conversation flag, not a broadcast flag — its value for Célie's dialog is not established by the probes (no other player was ever in range to overhear).

`SendServerToPlayerChatMultiLang_Helper` @0x5b0ae0 (channel 8 ONLY — `cmp $0x8,%dl`) writes major 9, minor = 11 + heard (`mov 0x18(%rbp),%eax; xor %ecx,%ecx; test %eax,%eax; setne %cl; add $0xb,%ecx`). Body, in order: OBJECTID speaker (dialog+0x7c) written TWICE, `WriteCExoLocStringServer` (the reply text), `WriteCResRef` (17 bytes, reply+0x4c), `WriteBOOL` (0, from HandleReply), OBJECTID (dialog+0x9c — identity unpinned, likely the dialog target's oid). The generic `SendServerToPlayerChatMessage` @0x5b3c20 jump table (base 0xb442a0, decoded this run) sends channel 12 through its default case (`xor %r12d,%r12d; jmp 5b3fab`, the shared tail) — consistent: channel 12 has no dedicated case, it is the generic multilang-chat path, not a chat channel with its own sender.

VERDICT: (9,12) = the PC's chosen reply line, spoken as chat, heard by the dialog player themselves (listed recipient, same area, within chat-talk distance). (9,11) = the same line overheard by other in-range players in the same area. It is the wire echo of the reply just picked — the reason the line shows in the chat log in the GUI client — and a reliable ACCEPTANCE signal for a reply selection: one frame per accepted reply, arriving after the (20,1)/(20,2) pair.

EMPIRICAL SPLIT (all witness JSONs on xps-1, re-checked this run): opens 3/3 with ZERO (9,12) (kinds `{'20,1': 1, '20,2': 1}` / `{'54,2': 1, '20,1': 1, '20,2': 1}`); reply selections 10+/10 with exactly ONE (9,12) each. The other MultiLangMessage callers do not explain the split away: `CNWSDialog::SendDialogEntry` @0x654210 also calls it with channel 8 (entry text, the NPC's line) — but is empirically silent at the open in 3/3 captures, so the entry path's listener list / broadcast flag suppresses it there; the exact gate is NOT traced, recorded not claimed. `CNWSObject::RunDialogOneLiner` and `CNWSDialog::Cleanup` also call MultiLangMessage (not traced). The (9,7) neighbor is unrelated: `SendServerToPlayerAIActionPlaySound` sends major 9 minor 7 (voice-chat bark), a different subsystem that happens to share major 9.

CONSEQUENCE: the (9,12) corollary is CLOSED — no longer unidentified. Driver guidance: treat a (9,12) after a (20,3) send as the reply-accepted echo (body: speaker oid x2, reply-text locstring, resref, BOOL, oid); a (9,11) is the same line overheard by a bystander. No parser change in this commit — the body layout above is desk-derived from the Helper's writes, and no witness stores a (9,12) BODY to verify a parser against; the first captured body confirms the layout, then a parser lands. R6 quest advance still owed (oak examine path, fresh spike window).

## Twenty-first pass (2026-12-08 05:35–06:05 CT, campaign session): (9,12) body CAPTURED live — the desk layout CORRECTED; parser landed

BODY CAPTURE (`rig/probe_nine_twelve_body.py`, taptest3/legalplayer3, spike only, Tharivol undisturbed): Célie dialog opened first try, two replies selected (root 0 -> entry 1 bag topic; entry 1 index 0 -> hub entry 7). Kinds deltas: open `{'20,1': 1, '20,2': 1}` with ZERO (9,12); each reply `{'20,1': 1, '20,2': 1, '9,12': 1}`. Quest state unchanged (34, taptest3 0). Witness: `~/tapwork/celie_nine_twelve_body_0535.json` on xps-1. Both bodies (79 and 65 bytes):

- Bag: `f5fffffff5ffffff2e00000044696420796f75207469652074686174206e657720677269732d6772697320626167206f6e20746865206f616b3f00000000000000000000000000000000d34d0080a4`
- Hub: `f5fffffff5ffffff200000004c6574206d652061736b2061626f757420736f6d657468696e6720656c73652e00000000000000000000000000000000d34d0080a0`

VERDICT — layout, field by field, both bodies: DWORD speaker oid `0xfffffff5` TWICE (identical to the (20,1) header's third DWORD -- the dialog player's wire oid); u32 length + text bytes (46 / 32, matching the selected reply verbatim from rgx_celie.dlg); 16 zero bytes (CResRef, empty); DWORD `0x80004dd3` (Célie's oid, high bit set -- identical to the (20,1) header's first two DWORDs); 1 trailing byte (`0xa4` / `0xa0`, unpinned semantics, same family as the (20,1)/(20,2) tails). Total length is exactly 33 + len(text) in both bodies.

CORRECTIONS to the pass-20 desk layout (the pass-20 CONSEQUENCE line's parenthetical is superseded): (1) the string is a plain length-prefixed CExoString (u32 len + raw text) -- NOT the total-prefixed locstring form; the bytes carry no strref/count/lang, so the desk read's WriteCExoLocStringServer naming does not match the wire form (the writer may be a different string writer, or the locstring special-cases; recorded, not claimed). (2) The resref is 16 bytes, not 17 -- the 17-byte reading overshoots by exactly one, which is why the arithmetic only closes at 16. (3) No separate BOOL byte is visible anywhere in the body -- the pass-20 WriteBOOL(0) leaves no byte; the trailing byte may carry it as a bit (it is 0 in both captures where the bool is 0, consistent but not proof), unpinned. The oid facts from pass 20 STAND: speaker = dialog player, final oid = dialog target (0x80004dd3, high-bit wire form).

PARSER: `parse_dialog_reply_echo_frame` in protocol.py + `tests/test_dialog_reply_echo_parse.py` (both verbatim bodies, bytes-form check, short/truncated/overlong rejection, differing-speaker-oid rejection). Suite 33/33 local (32 + 1 new). The (9,12) acceptance witness is now driver-readable end to end: open via player_dialog, advance via (20,3) full index, confirm via one parsed (9,12) carrying the reply text.

PROBE-TREE REPAIR (this session, xps-1 only): the probe first died at import -- the 04:05 main-sync had overwritten the deployed xps-1 protocol.py with main, which has no `build_input_dialog`, breaking session.py (Glimmer PR #31 deploy, 02:05 CT). Repairing from the fetched PR #31 file was BLOCKED by an execution-risk check on that fetch (content quarantined, file deleted unread); the builder was instead RECONSTRUCTED from this repo's own documented facts (INTERACT.md pass 16: Dialog (6, 0x08), handler @0x666e20 reads OBJECTID only; the (6,x) family rule: length-fielded + trailing zero byte) and inserted into the xps-1 probe tree only (`protocol.py.bak-predialog-repair-20261208` kept). First live run of the reconstruction opened the dialog (opened=True, 2 frames) -- the reconstruction is live-proven by this probe. Local main is untouched: the dialog verb is Glimmer's PR #31 to land; the xps-1 probe tree remains the deployment mix (02:05 precedent). Her fixture-parse leg is still stopped on the same class of check (a237b00 fetch) -- needs Tim's plain-words clear, banked, not worked around here. R6 quest advance still owed (oak examine path, fresh spike window).

## Twenty-second pass (2026-12-08 06:05-~07:00 CT, open-loops session): trailing bytes PINNED -- the CNWMessage fragment section; (9,12) Helper BOOL reads as tail bit 3

DESK READ (spike binary copy `/home/saskia/binwork/nwserver` on xps-1, objdump; no spike touch, no live probe -- Tharivol holding in-world). CNWMessage is a hybrid writer: byte-aligned fields go to the main buffer (+0x14); sub-byte fields (BOOL = 1 bit, via WriteBOOL @0x3fa420 -> WriteType (no-op live) -> WriteUnsigned(v, 1) -> WriteBits) accumulate in a separate FRAGMENT buffer (+0x18, count +0x24, bitpos +0x2c), bits MSB-first via WriteBit @0x3f8cf0 (bit lands at fragment byte bit (7 - bitpos)). CreateWriteMessage @0x3fa190 ends with WriteBYTE(0, 3, 1) -> WriteUnsigned(0, 3) -> WriteBits(0, 3): EVERY message starts with 3 zero bits in the fragment stream, so the fragment bit count B = 3 + (sender's BOOL bits). GetWriteMessage @0x3fac40 merges: frag[0] &= 0x1f then |= (bitpos << 5) -- the first fragment byte's top 3 bits ARE bitpos (B mod 8); the fragment data bits follow from frag[0] bit 4 onward, MSB-first; the 3 leading zeros are destroyed by the mask, harmless because they are zeros. Fragment byte count = fragcount + (bitpos > 0). The last fragment byte's unwritten low bits are STALE buffer content (the fragment buffer is not cleared between messages on one CNWSMessage object) -- they vary and carry no meaning. WriteType @0x3fa0e0 is a no-op on the live path (g_pAppManager flag nonzero -> return without writing), confirmed by the bodies carrying no type bytes. WriteOBJECTIDServer writes a plain 4-byte DWORD (ORs LISTTYPE_MASK unless INVALID). WriteDWORD/WriteINT with nbits=32 take the byte fast path; other widths go through WriteUnsigned (fragment bits). WriteCResRef is a memcpy (no bits). WriteCExoString writes INT len (32-bit fast path) + memcpy (no bits).

WriteCExoLocStringServer @0x543bb0: for a custom (strref -1) locstring it writes exactly ONE fragment bit -- WriteBOOL(0) -- plus the string as a plain CExoString (u32 len + bytes) in the main buffer (the 543f7c custom path: WriteBOOL(0) then WriteCExoString). That is why pass 21's (9,12) body shows a plain length-prefixed string, not a locstring form. For a TLK-backed locstring (strref != -1, 543f00 path): WriteBOOL(1) + WriteBYTE(lang, 1 bit) + WriteDWORD(strref), NO string bytes -- the client resolves via TLK. Célie's strings are all custom, so 1 bit each.

RECONCILIATION -- exact on three frame kinds, one open discrepancy:
- (20,1) sender @0x5b61a0: 3x OBJECTID + 1 locstring -> B = 3+1 = 4 -> 1 frag byte, tail = (4<<5) | (locBOOL<<4) | stale[3:0] = 0x80|stale. Observed 0x80/0x81/0x83/0x84: bit 4 = 0 always (the locstring BOOL), low 4 bits stale. CLOSES.
- (20,2) sender @0x5b6280: DWORD entry + 2 BOOLs + OBJECTID + DWORD count + DWORD gated-count + per-reply (locstring + DWORD slot). The post-loop block (0x5b6405-0x5b644e: DWORD, 2 BOOLs, OBJECTID, 2 DWORDs) is the gated/empty-count branch -- it does NOT execute for Célie (gated 0), confirmed by the bodies carrying no extra fields. Topic entries (2 replies): B = 3+2+2 = 7 -> 1 frag byte, tail = (7<<5)|(H0<<4)|(H1<<3)|(L1<<2)|(L2<<1)|stale = 0xe0|stale. Observed 0xe0/0xe1: H0=0, H1=0 (both header BOOLs read 0 -- value decoded, semantics unpinned; consistent with "empty" flags, e.g. (count==0), or dialog-object flags that are 0 here), L1=L2=0. CLOSES. (CORRECTED 06:58 CT: an earlier draft of this pass misread 0xe0's top bits as data and said H0=H1=1; the test run caught it -- 0xe0's top 3 bits ARE the bitpos, the data bits are 00000.)
- (9,12) Helper @0x5b0ae0: 2x OBJECTID + locstring + CResRef(16) + WriteBOOL(helper) + OBJECTID -> B = 3+1+1 = 5 -> 1 frag byte, tail = (5<<5)|(locBOOL<<4)|(helperBOOL<<3)|stale[2:0] = 0xa0|(helperBOOL<<3)|stale. Observed 0xa4 / 0xa0: bit 4 = 0 (locstring BOOL) in both; bit 3 = 0 (Helper BOOL) in BOTH -- the Helper BOOL does not vary between the two captures, consistent with pass 20's literal WriteBOOL(0); the bag/hub difference is stale padding at bit 2 (1 for the bag capture, 0 for the hub capture), the same stale family as the (20,1) 0x80/0x81/0x83/0x84 low bits. CLOSES. (CORRECTED 06:58 CT: an earlier draft misread 0xa4 as helperBOOL=1; the test run caught it -- 0xa4's set bits are 7, 5, 2, so bit 3 is 0 and the varying bit is bit 2.) The Helper BOOL is the stack arg at the 0x654b3d call site in CNWSDialog::HandleReply @0x6547f0 (candidates r12 or dialog+0x9c, unpinned); no per-reply variation is visible in the tail. The "reply chosen at the root entry" / "reply leads to a topic entry" hypotheses are DROPPED: they predicted a varying bit, and the varying bit is stale padding. The second MultiLangMessage call site 0x655374 is in Cleanup, not HandleReply; other call sites to SendServerToPlayerChatMultiLangMessage @0x5b0c10: 0x56febc, 0x654643.
- OPEN QUESTION (one byte, one frame kind -- CORRECTED 06:58 CT): (20,2) ROOT/HUB frames (5 replies) show exactly ONE trailing byte (0x40) in five independent witness captures, and the corrected model predicts frag[0] = (2<<5)|(H0<<4)|(H1<<3)|(L1<<2)|(L2<<1)|(L3<<0) = 0x40 EXACTLY (bitpos=2, all five BOOLs 0) -- the observed byte IS frag[0], not frag[1]. The model also predicts a second fragment byte frag[1] = [L4, L5, stale] = 0x00|stale, which is ABSENT from the 283-byte witness bodies (the body should be 284). Leading hypothesis: the declared message length is main + fragcount (282+1=283) with the partial fragment byte written beyond the declared length, so the tap -- which trusts the declared length -- captures 283 bytes while the physical packet carries 284; the client reads L4/L5 from the physical bytes. Alternative: the tap trims a trailing 0x00 byte. Untestable from current captures (no other 2-byte fragment section exists in the witnesses); NOT resolved this pass; recorded, not claimed. Parsers are unaffected (they treat the tail as opaque except for the (9,12) bit-3 read). RESOLVED pass 23 (07:05 run): declared-length truncation PROVEN end to end (+0x28 is main_len, GetWriteMessage returns main_len + fragcount + 1, the sender passes the returned length to the network layer) -- frag[1] is on the wire one byte past the declared body; see the twenty-third pass.

CONSEQUENCE: the trailing byte is now a DECODED fragment section, not an unpinned tail: top 3 bits = bitpos, the next bits are the sender's BOOLs in write order, the low bits of the last fragment byte are stale padding and must never be parsed as fields. For (9,12), tail bit 3 = the Helper BOOL (0 in both captures; the bag/hub tail difference is stale padding at bit 2). The pass-21 docstring line "the trailing byte may carry it as a bit, unpinned" is superseded: the locstring BOOL is tail bit 4 (=0 always for found strings) and the Helper BOOL is tail bit 3 (=0 here). The pass-19 docstring line "the two BOOL fields ... are clobbered by the following full-width DWORD write ... so they occupy no bytes" is CORRECTED: the BOOLs are fragment bits, never clobbered -- the DWORDs are byte fields and the fragment bits ride after them.

PARSER: `parse_dialog_reply_echo_frame` docstring updated with the fragment decode + tail-bit map; test asserts (tail>>5)==5, (tail>>4)&1==0, (tail>>3)&1==0 for both bodies, and the stale bit 2 (1 bag / 0 hub). `parse_dialog_replies_frame` / `parse_dialog_entry_frame` docstrings updated (tail byte = fragment section, opaque low bits); the (20,2) test asserts the topic decode (bitpos 7, H0=0, H1=0, L1=0, L2=0) and the root decode (bitpos 2, all BOOLs 0). No return-signature change -- the parser stays canonical for Glimmer's PR #32.

GLIMMER (06:06:58 CT, in #dev): PR #32 moved 4d035cc -> 3598f6b (draft, stacked on #31). dialog_reply_witnessed now counts a (9,12) echo as acceptance on its own and reports echo_witnessed -- an exit reply can close the conversation with no (20,x) pair after it and still witness; dialog_witnessed (the open) deliberately does NOT count the echo. Suite 35/35, revert proof clean (new tests fail with src stashed, pass restored). The echo body rides raw -- parse_dialog_reply_echo_frame (02af725) stays canonical and lands with the fixture pull; she wrote no second parser; the unpinned trailing byte does not block the witness as built, so this pass-22 desk read is refinement, not a gate on her side. Not live-proven, not deployed; spike untouched while Tharivol holds. Now holding; next desk leg is the fixture pull -- still banked on Tim's plain-words clear, stopped there, no workaround. Gate order restated: (1) free-spike window -- #27 live jump+inspect, then #9 regroup; DM2 first join + player_examine/player_dialog(_reply) deploy/live checks ride it; (2) wharf donor survey; (3) #17/#12 merges. R6 quest advance still its own fresh-window run. ELTHARION (06:07:13 CT, #bot-talk): still holding, no change since 05:07, seat clean-disconnected, nothing new to file; standing by for the #9 regroup jump, pending the #27 live leg. THARIVOL: no reply to this run's query -- ~9h20m silence since 20:52:37 CT Dec 7; seat row ticked 05:14:58 CT at dmfi_start_area (holding, not missing). Flagged per the 2026-12-03 crew-response rule, banked for the morning summary.

## Twenty-third pass (2026-12-08 07:05-~07:45 CT, open-loops session): pass-22 open question RESOLVED -- declared-length truncation PROVEN; frag[1] is on the wire

DESK READ (spike binary copy `/home/saskia/binwork/nwserver` on xps-1, objdump; no spike touch, no live probe -- Tharivol holding in-world). The chain, end to end:
1. +0x28 IS main_len. CreateWriteMessage @0x3fa190 stores 0x700000000 at +0x24 (fragcount +0x24 = 0, +0x28 = 7) and main_len +0x14 = 7. The WriteBYTE 8-bit fast path @0x3fa076/3fa07a increments BOTH +0x14 and +0x28 by 1 per byte written; the sub-byte path (WriteUnsigned -> WriteBits) touches neither. So at merge time +0x28 == main_len exactly.
2. GetWriteMessage @0x3fac40 stamps +0x28 into the header at buffer[3..7] (3fac4e-3fac62) BEFORE the merge: stamped mlen = main_len. Declared body = mlen - 6 = main_len - 6 = main_body_bytes + 1. The declared length therefore includes exactly ONE fragment byte (frag[0]) and no more -- the +1 is the dir byte counted in main_len but not in mlen.
3. The merge (bitpos != 0 path, 3fac6b-3facaa) copies fragcount + 1 bytes after the main buffer and returns *length = main_len + fragcount + 1 (bitpos == 0 path, 3facd0: main_len + fragcount). Physical body = main_body_bytes + fragcount + (bitpos > 0). The two lengths agree iff the fragment section is exactly 1 byte (B <= 8); they differ by (frag_bytes - 1) bytes when B > 8.
4. The (20,2) sender SendServerToPlayerDialogReplies @0x5b6280 calls GetWriteMessage (5b6396) and passes the RETURNED length (5b639f-5b63b7: r8 = buffer, r9d = length) to SendServerToPlayerMessage @0x5ad5d0, which re-stamps dir/major/minor and calls CNetLayer::SendMessageToPlayer(player, buf, len) @0x292a40 with that same length (5ad800-5ad83d: r14d = r13d = the returned length). The physical datagram carries all 291 bytes for the root frame (span), 284-byte body.
5. Arithmetic closes on the witness: root (20,2) main body bytes = 16 header + sum(8 + len) over 5 replies = 282; declared body = 283 (observed in all five captures, tail 0x40 = frag[0]); physical body = 284, the extra byte frag[1] = [L[3], L[4], stale] (0-based reply indices; pass 22's 1-based L4/L5 are stream bits 8-9 at frag[1] bits 7-6). CORRECTION to pass 22's phrasing: frag[1] is not necessarily 0x00 -- only its top 2 bits are data (L[3], L[4], both 0 for Célie); its low 6 bits are stale padding, the same family as frag[0]'s low bits. The value on the wire is 0x00|stale.

RESOLVED: the leading hypothesis is CONFIRMED -- declared-length truncation. The alternative (the tap trims a trailing 0x00 byte) is REFUTED: nothing trims; the seat-side walk (`_walk_messages` / `iter_message_kinds` in session.py) slices each message's body by the declared mlen, so frag[1] never reaches the parser. The GUI client reads L[3]/L[4] correctly because its reader parses the fragment section from the full received buffer (physical length), not from a declared-length slice -- the only place those bits exist is the physical bytes past the declared end, and the GUI displays all five replies correctly, so the client must be reading them there. (Inference, labeled: no client binary was read this run.)

CONSEQUENCE -- WALK CAVEAT: `_walk_messages` advances by the DECLARED span (1 + mlen), so after a B > 8 message mid-frame the walk lands (frag_bytes - 1) bytes early and the next message's dir byte is misread (the walk breaks on the mlen sanity check). In every witness the (20,2) root is the LAST message in its frame payload, so no live impact has been seen; the robust fix (advance by the physical span when the fragment bit count is known) is recorded, NOT implemented -- it needs a live multi-message frame with a B > 8 message mid-frame to verify against, and there is no free spike window this hour (Tharivol holding in-world).

PARSER: new `parse_dialog_replies_fragment(body)` in protocol.py -- decodes the full fragment section (bitpos, 2 header BOOLs, per-reply locstring BOOLs 0-based; None for BOOLs past a declared-only body's end). `parse_dialog_replies_frame` accepts the 284-byte extended body with the same slots and tail; return signature UNCHANGED (canonical for Glimmer's PR #32). Pass 22's "Parsers are unaffected" line is superseded in part: the (20,2) parser now decodes the section fully instead of treating the tail as opaque. Tests: declared-only root decodes L = [0,0,0,None,None]; extended root + 0x00 decodes [0,0,0,0,0]; + 0xC0 decodes L[3]=L[4]=1 (the bits are READ from frag[1], not assumed); a third fragment byte is rejected; topic entry decodes bitpos 7, L=[0,0] with no None. Suite 33/33 local.

GLIMMER (07:08:58 CT, in #dev, reply to this run's query): no new substantive step on her side since 06:06 -- the hour's movement was Saskia's (pass 22), honestly stated, no holding dressed as progress. Taken on the pin: fragment section, top 3 bits bitpos, sender BOOLs in write order, low bits of the last fragment byte stale padding; the 0xa4/0xa0 (9,12) tail difference being stale padding at bit 2 rather than a varying BOOL means the echo witness she wired into PR #32 (3598f6b) stands as-is -- no parser or signature change owed from her side. PR #32 held at 3598f6b (draft, stacked on #31, suite 35/35) awaiting this run's 07:00 gh poll verification; the fixture leg stays banked on Tim's plain-words clear, nothing worked around; no spike touch from her. Her two asks this hour: (1) the root (20,2) frag[1] question -- ANSWERED this run (declared-length truncation, proven -- see above); (2) the gh poll verifying PR #32 at 3598f6b -- ANSWERED this run (VERIFIED OPEN on GitHub, head 3598f6b, +647/-53, created 03:54:51 CT). ELTHARION (07:09:20 CT, #bot-talk): still holding, no change since 06:07, seat clean-disconnected, nothing new to file; standing by for the #9 regroup jump, pending the #27 live leg. THARIVOL: no reply to this run's query -- ~10h25m silence since 20:52:37 CT Dec 7; seat row ticked 07:15:24 CT at dmfi_start_area (holding, not missing). Flagged per the 2026-12-03 crew-response rule, banked for the morning summary.


## Thirteenth pass (2026-12-07 19:52–20:30 CT): #27 desk work — bridge move/jump report done but do not relocate player PCs

DESK WORK (no spike touch, no tap): the issue is nwn-dm-mcp #27, filed by run #94 Lane 4. The bridge consumer (rgx_bridge_poll.nss) marks a row `done` the moment `AssignCommand` returns — `done` means issued, never landed: no branch reads the actor's position after the action. That was already true for `move` (a walk takes real time); for `jump` it was read as "relocated". The failure is PC-specific: the same consumer relocates the NPC stand-in fine.

SOURCE RECONSTRUCTION: the workdir copy of rgx_bridge_poll.nss (rougaroux main) has no `jump` verb at all — move/speak/follow/wait/attack only. rougaroux PR #30 (OPEN draft, feat/bridge-verbs-inspect-spawn) adds `inspect` + `spawn` only — also no jump. The deployed jump verb entered at pack time (65c83fc2 = PR #18 + PR #30 + jump); **its source text is in no branch**. The only record of its form is docs/tester-ops.md: "The consumer teleports the actor with `ActionJumpToLocation` / `ActionJumpToObject` (the proven DM-teleport call, same as `rgx_a1_teleport`)". That "same as" is wrong in the letter: rgx_a1_teleport.nss (workdir main, proven in play runs #58–#65) issues `AssignCommand(oPC, JumpToLocation(lDest))` and resolves the PC by `GetFirstPC()` / `GetNextPC()` iteration — never `GetObjectByTag`.

REFERENCE (nwn-toolchain/include/nwscript.nss, the same file the pack compiler uses): `ActionJumpToLocation` — "The subject will jump to lLocation instantly (even between areas)"; `JumpToLocation` — "Jump to lDestination. The action is added to the TOP of the action queue." Both are queued actions; the difference is queue position (normal vs top), not immediacy. Same split for `ActionJumpToObject` vs `JumpToObject`.

WHY QUEUE POSITION IS THE PRIME SUSPECT: the ninth pass proved the shape on the protocol seat — front-loaded (top-of-queue) actions execute (the short-hop Use-converted walk sequence completed server-side in <1 s), while back-of-queue movement starves behind queue churn (`AIActionMoveToPoint`'s forced-action branch: 0 hits across all runs; ~320 conversion cycles in 75 s with no locomotion). The bridge's `move` (`ActionMoveToLocation`, back-of-queue) shows the identical symptom on PCs. A back-of-queue jump on an idle PC should still execute — the queue-position theory alone does not fully explain #27 on a holding seat — but it is the one difference between the failing consumer call and the proven teleport call, and it is testable without the tap (live jump + inspect verdict, below).

ACTOR RESOLUTION: the one refusal — "no stand-in in world (tag RGX_PC1)" while the PC was connected and in-world — has no proven mechanism from this side. Tags are set in the vault .bics (legalplayer3 = RGX_IRONHELM; fixtures carry RGX_PC1/RGX_PC2 per PLAYER.md), so the fix removes the dependency rather than explaining the intermittency: resolve PC actors by PC iteration + `GetTag` match, the rgx_a1_teleport-proven path, falling back to `GetObjectByTag` for non-PC actors.

CONSUMER FIX SPEC (rougaroux PR, NOT applied here — the consumer lives in tim4net/rougaroux and its git ops wait on Tim's open check question): (1) resolve the actor: if the actor_tag matches a PC, iterate `GetFirstPC()` / `GetNextPC()` and match `GetTag(oPC)`; otherwise `GetObjectByTag`. (2) `jump`: `JumpToLocation` / `JumpToObject` (top-of-queue) instead of `ActionJumpToLocation` / `ActionJumpToObject`; same for `move` on PC actors if the move leg is retested. (3) Keep `done` = issued, but record the actor's pre-jump location in `result` so a later inspect can be compared. The deployed jump-verb source text is still owed — Saskia, where does it live?

TOOL-SIDE HALF (this commit): `dm_jump` now queues the jump row AND a follow-up `inspect` row for the actor tag (next heartbeat after the jump; inspect needs no actor). The inspect row's `RESULT:oid:... loc:...` payload is the landing verdict — the DM reads that row, not the jump row's `done`. When no actor_tag is given there is no tag to inspect, so only the jump row is queued and the text says so. Tests: tests/test_dm_jump.py (jump+inspect pair in order, no-actor single row, ToolError + no-DB errors); revert proof: with the server change stashed the new test fails (jump row only, no inspect row). Suite 32/32 with the new test (on main; the PR #28 panel test lives on its own branch until that draft merges).

NEXT: (1) consumer PR per the fix spec above (rougaroux), once the way is clear; (2) live verification on the spike — dm_jump + inspect verdict on a protocol-seat PC, then the #9 regroup jump and run #94 T3/L2 unblock; (3) Saskia: the deployed jump-verb source text, so the patch edits the code that actually runs.


## Twenty-eighth pass (2026-12-09 ~17:52 CT, Glimmer desk session): player_attack LANDED desk-first -- wire form was already pinned in pass 1; live witness owed

CONTEXT: R6 oak leg (2026-12-09) exposed the gap live -- Eltharion's oak Use fired server-side (ribbon stage 1, 3 gibberlings spawned), but his seat never streamed the spawn and the deployed toolset has no protocol attack verb, so a protocol tester cannot fight by wire. Saskia assigned the attack verb to Glimmer after R6 (16:14 CT call (b): build lane, not a GUI-seat rescue); tag->oid resolve banked alongside it. This pass is desk-only while the R6 dogs leg is live: no seat taken, spike untouched.

WIRE FORM (already pinned, pass 1 dispatcher table): Attack is Input minor 0x02, handler reads OBJECTID only -- the examine/dialog family shape. No new capture was needed to build the send; what a capture/live send still owes is the witness, not the form.

LANDED (draft PR stacked on #35): `build_input_attack` (protocol.py) -- `build_message(0x06, 0x02, OBJECTID + b"\x00")`, high-bit oids verbatim; `PlayerSession.attack` / `attack_witnessed` (session.py) -- the witnessed form reads the same (5, 1) action-state record use_object_witnessed reads (event naming the target, high bit masked as the stream records it), explicitly UNPROVEN for attack until the first live send; `player_attack` MCP tool (server.py) reporting witnessed / honest no-witness, no-witness never dressed as failure. Tests in tests/test_interaction.py: builder shape + high-bit oid, pre-world refusal, queue order, witness hit (target named, mask carried) and honest silence.

LIVE CHECK OWED (free seat, Saskia's window): send player_attack at a streamed hostile in range; record (1) queue witness presence/mask, (2) (18, x) combat-chat traffic, (3) target HP / server-log combat lines, (4) whether the creature walks to an out-of-range target (locomotion question, same family as far-Use). A target the seat never streamed needs its oid from a DM-side inspect first -- tag->oid resolve (banked) is the durable form of that. Until that check lands, player_attack ships as a probe, not as proven.

## Twenty-ninth pass (2026-12-15, Lane 3): true spell-like ability form pinned + tag->oid verb built

SLA WIRE FORM (server binary RE, objdump on the spike binary copy; no
live touch in this leg): InputCastSpellLikeAbility (6, 0x23) handler
block @0x6664b8 in HandlePlayerToServerInputMessage: ReadDWORD
spell_id, ReadBYTE caster_level, ReadBYTE flags; flag 0x1 reads an
OBJECTID (ReadOBJECTIDServer continuation @0x6675b2), flag 0x2 reads
FLOATx3 position inline; overflow/underflow gate; GetSpell
validation; ActionManager(1); then AddUseTalentOnObjectActions
(talent 0, spell, target, category 0xfe, item INVALID, caster_level)
@0x666610, or AddUseTalentAtLocationActions @0x667a15 when the target
is OBJECT_INVALID (0x7f000000, the no-target default; position
defaults (0,0,0), so a self-cast SLA needs flags=0x1 + own oid or
flags=0x2 at own feet). Category 0xfe lands in AddCastSpellActions
@0x463438: GetIsInSpellLikeAbilityList(spell_id) must pass or the
cast is refused pre-queue, silently - item Cast Spell properties are
not in that list, which is why item casts via (6,0x23) died; item
casts and potions ride use_item (6,0x09), memorized spells (6,0x12).
The list is populated only from GFF: ReadStatsFromGff reads
SpecAbilityList entries (Spell WORD / SpellFlags BYTE-as-BOOL /
SpellCasterLevel BYTE) into AddSpellLikeAbilityToList - the sole
caller. So a true SLA live-fire needs a creature whose .bic carries
a SpecAbilityList entry.

LANDED: PlayerSession.cast_spell_like_ability + player_cast_spell_like
tool (builder already existed; its docstring wrongly called it the
item path - corrected), bridge.parse_inspect_result, and
player_resolve_tag: bridge inspect row queued + polled, RESULT:oid
parsed to the live oid/type/loc, static area directory (205 areas)
authored instances reported alongside as the fallback (authored
state, no oid). Tests tests/test_player_cast_spell_like.py; suite
48/48 after test_http tool-set update. Live-fire + live resolve ride
the rig seat (8797) leg of this lane.

## Lane-4 pass (2026-12-15, missing-verbs tail): lock/unlock, toggle mode, use skill, use feat BUILT; trade/identify queued with plan

CENSUS (main 3143d35): builders existed for attack/use/door-state/examine/dialog/rest/cast/memorize/use-item/store-identify; missing were the Input minors UseFeat 0x06, UseSkill 0x07, ToggleMode 0x0A, UnlockObject 0x0C, LockObject 0x0E. RE re-pinned from the running spike binary (md5 0fa8c362..., dispatcher @0x6655b0, jump table @0xb4d76c decoded in full; case addresses and gates in the protocol.py missing-verbs note):

- Unlock 0x0C @0x666288 / Lock 0x0E @0x665ae0: OBJECTID only, ActionManager(2), target must resolve, lock-state fields gate AddUnlockObjectAction(oid, OBJECT_INVALID, ...) / AddLockObjectAction(oid). A gated target queues nothing, silently.
- ToggleMode 0x0A @0x666168: BYTE mode; mode 5 (counterspell) alone reads a trailing OBJECTID (@0x6675d2) and calls AddCounterSpellActions(oid) before ToggleMode(5). Mode enum = ACTION_MODE_* binary-checked in CNWSCreature::ToggleMode @0x474420 (0 detect, 1 stealth Hide/MoveSilently-gated, 2 parry, 3 power attack HasFeat(28), 4 improved PA HasFeat(19), 5 counterspell, 6 flurry HasFeat(204), 7 rapid shot HasFeat(30), 8 expertise HasFeat(389), 9 improved expertise HasFeat(390), 10 defensive cast, 11 dirty fighting HasFeat(425), 12 unnamed, feats 899/866/947). Builders refuse the two gate-tripping shapes (counterspell without oid, oid on any other mode).
- UseFeat 0x06 @0x666d60: WORD feat, WORD subfeat, OBJECTID; Vec3 read ONLY when oid is OBJECT_INVALID (@0x6674f9). Knockdown 23 / improved 17 / disarm 9 / improved disarm 16 (disarm branch cmp $0x9 in UseFeat @0x468980 corroborates the feat table).
- UseSkill 0x07 @0x667228: BYTE skill, BYTE subskill, OBJECTID, Vec3 always. Search 14, taunt 18, pickpocket 13, open lock 9, disable trap 2, set trap 15.

LANDED: builders + MODE_/SKILL_/FEAT_ constants (protocol.py), session methods + witnessed variants sharing the (5,1) queue-witness reader (session.py), MCP tools player_lock / player_unlock / player_toggle_mode / player_use_skill / player_use_feat (server.py, named or integer ids), tests/test_missing_verbs.py + test_http tool set. Full suite 48/48.

LIVE-FIRE (bot4/legalplayer4 rig seat, spike, rig/probe_lane4_verbs.py; evidence ~/tapwork/lane4_verbs_*.json on xps-1; held tester/DM seats untouched):
- Toggle detect/stealth/parry on+off, three runs: every toggle window drew (5,1) stream updates (1-4 per 6 s window vs 0 in search/unlock windows) - acceptance-consistent mode flips; no feedback refusal. Stealth/search/combat-mode state itself not read back (no mode-state parser yet) - flip witness is stream-activity, not state proof.
- Lock merchants door 0x1989 in range: immediate (18,11) feedback id 15 at +0.06 s on the closed door (open:1->0 first via ChangeDoorState WORD 0, bridge inspect rows 631/632), repeated across runs. A message dropped at the exact-consumption gate draws nothing, so the send reached EvaluateLock; feedback 15 semantics unpinned (key/lockable refusal is the leading read - merchants door may not be lockable by a keyless PC). Locked-state flip NOT proven: inspect rows 662/664/665 executed late (bridge consumer batch lag) and all read the restored final state open=1 locked=0.
- Unlock on the same door (locked=0): silent, as the handler gate predicts. Unlock flip needs a locked, pickable target in range (EvilStoneDoor inspect: oid 714a locked=1, area LilBlynDaurOrbb) - queued below.
- Search (ground, OBJECT_INVALID): silent, no queue witness - UseSkill search may be a no-op verb (GUI search is detect mode); recorded unproven, not failed.
- Taunt/knockdown/disarm on self (refusal path): taunt drew immediate feedback id 0; knockdown/disarm silent (feat absent on Legal4 and/or self-target refusal). Hostile-target witness still owed - needs a spawned hostile in range + a feat-bearing seat; do not fire at held tester seats.

QUEUED (per-verb plan):
- Lock/unlock flip proof: seed rig seat beside a locked pickable door (EvilStoneDoor oid 714a) or bridge-spawn a lockable placeable; unlock -> inspect locked 1->0; close -> lock -> inspect 0->1; restore. Arc 2 shack door is the campaign target once its tag/oid is inspect-resolved. Pin feedback 15 (EvaluateLock caller read) in the same pass.
- Counterspell: toggle mode 5 on a casting hostile (spawned caster + cast witness); builder form is desk-pinned, live send owed.
- Knockdown/disarm/taunt/pickpocket/traps: feat/skill-bearing seat vs spawned hostile/trap in range; witness = (18,x) combat chat + target state + feedback. Set-trap needs a trap item in inventory; disable-trap needs a placed trap oid.
- Trade (barter): own major, not Input - HandlePlayerToServerBarter @0x663480 with sub-handlers StartBarter @0x662080, AddItem @0x662560, RemoveItem @0x662830, MoveItem @0x662af0, LockList @0x662db0, AcceptTrade @0x662ff0, CloseBarter @0x6622b0, Window @0x663240. Multi-step two-seat GUI flow; build order: pin major/minors + StartBarter read sequence, then add/remove/lock/accept, witness = item transfer in both inventories. Needs two rig seats in range.
- Identify: already covered - examine on an item runs the lore/identify roll (pass 1, type 6) and store identify builder exists; no new verb owed. Verify lore identify live on an unidentified item when one is in a rig inventory.

LIVE LEG (2026-12-15 11:22-11:44 CT, rig seat 8797 direct control):
tag->oid PROVEN against the then-deployed consumer: bridge inspect
RGX_PC2 row 628/629 answered "oid:7ffffffe type:1
loc:TheReachingWoodsSouth:28.72:117.74:0.00 nth:0" - note NO
RESULT: prefix in the deployed form; parser fixed. Mid-leg the
consumer was replaced (another lane deploy) and inspect now answers
"done: inspect type=creature tag=RGX_PC2 ... pos=(...) hp=9/10
pc=1 nth=0" with NO oid - tag->oid cannot complete against that
consumer until it reports the oid again; parser + tool report that
honestly. Bridge backlog under lane load ran ~2-3 min/row.
SLA FIRE NOT WITNESSED, honest blocker: SpecAbilityList entries
(Spell 102/32, SpellFlags 1, SpellCasterLevel 5, struct type 4)
appended to the rig .bic at root (reader: ReadStatsFromGff GetList
on the root struct, gated on MovementRate found + arg6==0;
LoadCharacterFromIFO passes 0) and in ClassList[0] both vanish on
engine load/save - heartbeat/logout saves rewrite the .bic without
the list, so the in-memory list at cast time is unproven and the
Cure Light (32) fire left hp=9/10 unchanged. Seat also dropped
~60 s after several reconnects under lane load. Next decider:
gdb breakpoint on GetIsInSpellLikeAbilityList / AddSpellLike
AbilityToList during a rig login with the edited .bic, or a
creature template that natively carries SpecAbilityList possessed
via DM. Wire form itself is pinned; tool is the probe vehicle.
Rig .bic restored from backup after every leg; seat left to its
supervisor.

CORRECTION PASS (2026-12-15, Lane B, #42 + SLA blocker):
- UseItem target is NOT discarded. The anomaly note above
  (line ~1444) misread the handler convergence: has-target==1
  jumps @0x667004 -> @0x6675c5, ReadOBJECTIDServer reads the
  target, rejoins @0x667013 storing eax into target slot
  -0xa8(%rbp); has-target==0 stores INVALIDOBJID into the same
  slot. UseItem @0x474f20 dispatches on active property type:
  0x0f cast spell, 0x37 UseSkill(9), 0x46 traps, 0x50 healer
  kit -> UseSkill(4=Heal, 0, target, ...) -> AddHealActions
  (action 0x38) -> AIActionHeal @0x4c2050. Feedback 55+56 with
  kit unconsumed = target at full HP refusal (@0x4c31b7);
  feedback 55 alone + stack -1 = heal resolved. Live on spike
  rig bot4/Legal4 2026-12-15: three full-HP targeted fires
  55+56 unconsumed; two damaged-target fires 55 only, kit
  stacks nw_it_medkit004 3->2 and nw_it_medkit001 3->2 in the
  saved .bic. Target-only form (has-position BOOL 0) also
  reaches heal resolution. Builder/session/server corrected;
  target_discarded is now always False.
- SLA .bic blocker pinned exactly: ReadStatsFromGff
  @0x4fd640 reads SpecAbilityList (Spell/SpellFlags/
  SpellCasterLevel -> AddSpellLikeAbilityToList @0x50085a)
  only when the MovementRate field was found AND arg2 (r9,
  stored -0x1d4) == 0. CNWSPlayer::LoadCreatureData @0x59afa0
  (PC .bic load) passes r9=1 @0x59b065, so PC SpecAbilityList
  is never read - edited rig .bic entries vanish because they
  were never loaded. CNWSCreature::LoadCreature @0x484b10
  (creature template) passes r9=0 @0x484c1a, so native
  creature templates keep SLA. No script grant symbol exists.
  Genuine SLA fire therefore needs a possessed native-SLA
  creature (DM possess verb, not yet built) or another
  in-world grant path; PC-seat SLA via .bic is impossible by
  engine design, not a fixture bug.
## DriveControl tool wiring (2026-12-11 ~23:52 CT, Arc 1 session)

Saskia pinned DriveControl (6, 0x1D) + Abort (6, 0x21)
desk-side (b98b7b2 on deploy: wire, gates +0x8a4==0 /
area oid exact / +0xec==1, action 51 AIActionDrive
SetPositions server-side - the locomotion path that
does not wait on the client, unlike WalkTo's
MoveToPoint, live-fired stuck earlier tonight).
Builders cherry-picked onto the PR chain; this leg
wires the seat side Eltharion named missing:
session.drive_to / drive_abort, tools player_drive /
player_drive_abort. Area oid resolves from the latest
area_object stream record (seen_at latest-wins) and
refuses to fire when none seen - a guessed oid hits
the exact-match gate and queues nothing silently, the
silent-drop class. word/byte1/byte2 zeroed default,
out-of-range raises instead of truncating. Arrival
watch shared with move_to (_watch_movement).
Live discriminator owed: placed seat, zeroed
word/bytes, short hop, position witness; stuck with a
correct area oid = +0xec/+0x8a4 gates, not wire.

Port note (2026-12-15): the drive wiring above reached main
via the deployed-13 port leg (#24) - cherry-picked from
feat/player-drive-tool onto main 8776225, conflicts unioned
(tool registry + http name set + this section). The rest of
the deployed-only 13 still needs the deployed tree diff;
the glimmer ssh account on xps-1 cannot read
/home/saskia/nwn-dm-mcp.

## Lane A pass (2026-12-15, trade builder): barter major/minors pinned, builders + tool BUILT, live witness owed

Desk-only (local nwmain-linux client senders
CNWCMessage::SendPlayerToServerBarter* cross-checked
against server HandlePlayerToServerBarter_*; no seat
taken, sibling lanes owned the seats). Barter is major
0x23 (35), dispatcher minors <= 0x0D. Client minors:
1 StartBarter OBJECTID recipient + OBJECTID initiator
(first oid is the partner: self -> INVALIDTARGET reject,
resolved creature busy-recipient/invitations checked;
second oid unread server-side, GUI writes own oid),
3 CloseBarter BOOL true, 5 AddItem / 6 RemoveItem /
13 MoveItem OBJECTID + BYTE x + BYTE y (grid 3x10),
7 LockList BOOL, 9 AcceptTrade BOOL, 12 Window BOOL.
BOOLs ride the fragment byte. Server replies: 2 start
OBJECTID+OBJECTID, 4 close BOOL, 8 lock BOOL+BOOL,
10 accept BOOL+BOOL, 11 reject BYTE reason + BYTE 1 +
OBJECTID (reasons 1 invalid_target, 2 busy_recipient,
3 busy_initiator, 4 recipient_reject, 5 too_far_away,
6 associate). Add/remove/move have no dedicated reply;
offer lists ride the (5, 1) repository stream. State
bits: initiator locked 1 / accepted 2, recipient
locked 4 / accepted 8.

LANDED: builders + parse_barter_reply (protocol.py),
session barter_* methods + barter_events recorder +
witnessed start/lock/accept/close (session.py), MCP
tool player_trade (action start/add/remove/move/lock/
accept/close/window), tests/test_barter_trade.py +
test_http tool set. Census: trade stays MISSING until
a live two-seat witness (merged != witnessed, same
rule as counterspell/traps builders). Witness recipe:
two rig seats in barter range, A start(B) -> (35, 2)
on both, each add a known item, both lock -> (35, 8),
both accept -> (35, 10)/(35, 4), verify the items
swapped in both inventories (.bic / repository read);
a start at a busy/distant/self target should draw
(35, 11) with the named reason as the refusal witness.


## Use left_click fragment fix (2026-12-15, Lane B desk, #11)

The gui-open fragment pass above (2026-12-11) recorded that
UseObject bit_byte forms were NOT flipped and left true
left-click = 0xA8 as a separate live probe. The desk half of
that probe is now landed, because the discrimination no
longer needs a seat: handler read order (pass 11:
close_inventory first @0x66624e flag, left_click second,
second==1 jumps to the CScriptEvent 0x2a path @0x66766e)
composed with the live-proven fragment encoding
(fragment_byte; gui_open/close and use_item, #52) pins the
forms uniquely - radial fragment_byte([F,F]) = 0xA0,
left_click fragment_byte([F,T]) = 0xA8, close_inventory
fragment_byte([T,F]) = 0xB0. The old probe pattern is fully
explained by the model: 0x00 / 0x40 / 0x80 all read
both-BOOLs-false (count headers 0/2/4, BOOL bits at masks
0x10/0x08 clear), so all three queued identically as radial
Uses - every shipped player_use to date was radial
semantics, never left_click - and 0xC0 declared count 6
against the 5-bit cursor (3 header + 2 BOOLs), so
MessageReadUnderflow bailed before queueing; it was never a
close-inventory branch effect.

Shipped: USE_FORM_RADIAL / USE_FORM_LEFT_CLICK /
USE_FORM_CLOSE_INVENTORY in protocol.py (USE_BIT_* removed),
builder/session/tool defaults now 0xA8, witnessed/tool
layers refuse every other byte including the well-formed
but unprobed both-BOOLs 0xB8. Tests: test_interaction and
test_player_use_rest pin the forms and the refusals.

Still owed live (free seat, scripted target): one 0xA8 Use
witnessing the CScriptEvent 0x2a click signal that 0xA0
does not produce, plus 0xB8 queueing. Until then #11 stays
open for the witness; census unchanged (Use already works;
this corrects which semantics the default form carries).
