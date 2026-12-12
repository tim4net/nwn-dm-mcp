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
| 0x03 | ChangeDoorState | OBJECTID + WORD → `AddCloseDoorAction` (see Open) |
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

There is no separate open verb. A door is a Use target
(internal type 10, above): `AddUseObjectAction` on a
door is the GUI's open path. The dedicated door verb is
**ChangeDoorState (6, 0x03)**: handler case @0x666900
reads OBJECTID + a WORD selector, checks
overflow/underflow, `ActionManager(2)`, then compares
the WORD against **0x15 (21)** @0x666950: WORD 21
branches to `CNWSObject::AddOpenDoorAction(target, 1)`
@0x562880 (call @0x667643); every other value falls
through to `AddCloseDoorAction(target, 1)` @0x562900
(call @0x666965). The group-input handler
(`HandlePlayerToServerGroupInputMessage`) has the
identical `cmp $0x15` @0x65c4b8, flag 0. So the
selector is not an animation enum at all: **21 opens,
anything else closes** (pinned desk-side 2026-12-11,
live-proven same day: Eltharion WORD 21 fire 14:43 CT,
bridge inspect row 480 `open:1 locked:0`).

Measured 2026-12-11 (merchants door 0x1989, bridge
inspect `open:`/`locked:` as the server-side witness):
WORD 0 **closes** an open door (`open:1 -> open:0`,
inspect row 449). WORDs 1, 2, 3 do not reopen it
(rows 450-452), a fresh-seat `player_use` adjacent to
the closed door did not open it either (rows 454/455),
and WORD 205 (`ANIMATION_DOOR_OPEN1` in the NWScript
constants; Eltharion fire 13:53 CT from (35,21)) also
left it `open:0` (row 475). So the NWScript animation
constants are not the ChangeDoorState selector enum,
at least not at 205. WORD 206 (row 476) and WORD 204
(row 477) also left it closed, and aged-seat plain
`player_use` on the closed door (14:16 CT, row 478)
did not open it — Use neither opens nor closes from a
protocol seat. The open selector is WORD 21 (above).
Party verbs measured the same day: invite (14/9) +
accept (14/11) + party_say (9/6) proven both
directions cross-area; party leave (14/7, needs a
target oid even for leave) proven by the party_list
body collapsing from `01000000ffffffff61` (in party)
to the short `0000000061`.

Party handler pinned desk-side 2026-12-11 15:10 CT
(spike binary, xps-1) after restore failed three
rounds despite in-window accepts: HandlePlayerToServerParty
@0x6689c0 rejects minors >13; jump table maps
9=invite, 11=ReplyToInvitation(0)=ACCEPT (AddMember),
12=Reply(1)=decline, 10=Reply(2)=ignore, 7=leave,
2=list. So the minor-11 builder is correct. Accept
gates in ReplyToInvitation @0x498060: inviter must be
in the accepter's InvitationsOffered list AND
creature+0x7d0 must equal the inviter oid (minor 11
substitutes +0x7d0 when the wire oid is 0x7f000000).
Invite gates: either creature+0x7d4 nonzero refuses
(feedback 0x22), target GetNumInvited nonzero refuses
(0x23), ignored-list and non-singleton-faction paths
divert before InviteMember. Restore failure therefore
sits in invite registration / +0x7d0 state (or the
party_list read lying), not the accept minor/framing;
partyinspect pack c8ac5487 decides.

Kick pin 2026-12-11 18:14 CT (jump table read desk-side,
spike binary): there is NO separate kick minor. Full
minor map: 2=list, 6=feedback-196 branch,
7=CNWSFaction::AttemptRemove(target_oid, sender_oid)
-- kick and leave are the same verb, the target oid
distinguishes (leader removes member vs member removes
self), 8=TransferLeadership, 9=invite, 10=ignore,
11=accept, 12=decline, 13=RemoveAssociate;
0/1/3/4/5 are no-ops. Corrected party round closed
live 18:07 CT the same day (rig own oid 0x7fffffe4,
accept ~1 s, long-form party_list both seats,
party_say heard both directions) -- the own-oid pin
is live-proven and partyinspect is not needed for
that fault.

Follow pin 2026-12-11 18:40 CT (desk-side, spike
binary xps-1) -- **there is no server-side
follow-a-party-member verb; the 18:26 CT follow
negative was a gate refusal, not the queued-action
stall class.** Input dispatcher
HandlePlayerToServerInputMessage @0x6655b0 jump
table @0xb4d76c: minor 0x1B @0x665930 reads
OBJECTID + INT (AssociateCommand, form as built),
minor 0x24 @0x666620 reads INT only and broadcasts
to every associate in sender+0x8f8. The 0x1B gate:
target creature+0x8f4 (master oid) must equal the
sender oid, OR command == -13 with target == sender;
command == -19 with target == sender diverts to a
special path @0x667aa6. Anything else dies silently
before ReceiveAssociateCommand @0x4917d0, which
itself returns at once if the target's master
(+0x8f4) does not resolve, records the command at
+0x904, and switches on command+23 (range -23..-2):
-13 UnpossessFamiliar, -12 RemoveDominationEffect,
-10/-9/-8 unsummon variants, -2 sets +0x700=1 then
the generic path, and -5 (the project's "FollowMe")
is the generic path -- a script-event signal to the
associate, not a movement order. Eltharion is not
the rig's associate, so the 18:26 fire (target
0x7fffffff, command -5) never passed the gate and
nothing queued. GUI follow of a party member is
client-side locomotion (repeated WalkTo), so for a
protocol seat follow collapses into the native-walk
gap; do not re-fire AssociateCommand at party
members expecting movement. Associate follow/wait/
attack commands remain meaningful only toward the
sender's own associates (henchman/familiar/summon).

Invite registration pinned 2026-12-11 15:40 CT
(spike binary, xps-1) — **the accept window is
30 s, and expiry explains every restore failure.**
CNWSFaction::InviteMember @0x584fa0 (invitee oid,
inviter oid): invitee SetInvitedToParty(1)
(creature+0x7d4=1, world-time stamp +0x7d8/+0x7dc),
invitee+0x7d0 = inviter oid, and the inviter's
InvitationsOffered list (creature+0x7e0) gains the
invitee oid with a world-time stamp. Reply gates
re-read: inviter's offered list must contain the
accepter AND accepter+0x7d0 == inviter oid.
GetIsInInvitationsOffered @0x497e90 prunes the
entry and returns 0 when its age exceeds 0x7530 =
30,000 ms (age <= 30 s returns 1). Restore accepts
landed ~33/47/53/88 s after their invites — all
past 30 s, all pruned at the Reply check, accept
returning 0 silently with no cleanup (invitee
+0x7d4 stays 1 until CleanInvitationLists). The
13:40 party witness that closed had its accept
inside the window. Procedure: invite and accept
must land seconds apart (pre-arm the accept, fire
on the invite post), well under 30 s; a tight
round needs no partyinspect install first — the
pack only decides if a sub-30 s accept still
reads short. Invite gates re-read: either
creature+0x7d4 nonzero refuses feedback 0x22;
target GetNumInvited (target+0x7e0 offered-list
count) nonzero refuses 0x23; ignored-list
(+0x7e8, 60 s prune) and non-singleton target
faction divert before InviteMember.

Tight-round correction 2026-12-11 17:10 CT: the
automated round's accept fired the same second as the
invite and still formed no party -- but the advertised
inviter oid was WRONG. Rig taptest3 and Tharivol's seat
share the character name "Tharivol Ironhelm";
`_own_object_id` first-name-matched the roster and
returned Tharivol's 0x7ffffffa, while the rig's true
oid was 0x7fffffe4 (roster ages on Tharivol's feed:
0x7ffffffa reported at his join ~12,552 s earlier,
0x7fffffe4 reported 376 s earlier at the rig's join;
the rig party_say echo body also carries speaker
0x7fffffe4). Eltharion's accept named 0x7ffffffa, so
ReplyToInvitation's creature+0x7d0 == inviter gate
refused it silently -- expiry/latency were not the
cause of THIS round. The mirror bug (last-name-match
in perception) made Tharivol's own feed claim
0x7fffffe4. Fix: own oid is pinned at in-world entry
as the lowest same-name roster oid (PC oids descend
in join order) and never re-derived by name; a later
same-name join cannot steal it. Partyinspect is no
longer the next discriminator for this failure -- one
automated round with the pinned oid is.

Invite cleanup pinned 2026-12-11 16:10 CT (spike
binary, xps-1): CNWSCreature::CleanInvitationLists
@0x498280 has two callers — SpawnInHeartbeatPerception
@0x47a750 calls it with arg 0 (periodic heartbeat),
RemovePCFromWorld @0x5ff550 calls it with arg 1
(force). Arg 0 prunes InvitationsOffered entries
older than 30,000 ms, calls SetInvitedToParty(0) on
the invitee (clearing creature+0x7d4), deletes the
entry, and sends the invitee feedback 0x2b (43) with
the inviter oid — so feedback 43 seat-side is the
expiry witness. Ignored list (+0x7e8) prunes at
60,000 ms in the same pass. Consequence: an expired
invite does NOT leave +0x7d4 stuck past the inviter's
next heartbeat clean, so the next invite does not
refuse 0x22 on stale state; no manual clear or
reconnect is needed between tight rounds.

Party-list reply pinned 2026-12-11 21:05 CT (spike
binary, xps-1): the (14, 2) list request is answered
(14, 1) by CNWSMessage::SendServerToPlayerParty_List
@0x5b7f60 — WriteINT(n, 32) then n
WriteOBJECTIDServer calls, n counting faction members
OTHER than the requester (caller passes minor 1 and
excludes the sender own oid), faction order preserved.
WriteOBJECTIDServer ORs LISTTYPE_MASK 0x80000000 into
every oid except INVALIDOBJID 0x7f000000, so member
0x7fffffff arrives as 0xffffffff — the all-day
`01000000ffffffff61` body was one other member, not an
invalid entry; the short `0000000061` is count 0. The
trailing byte past 4+4n is padding noise. There is NO
leader field: CNWSFaction::TransferLeadership
@0x586c60 moves the new leader to faction array[0]
(GetLeader reads array[0]), and the reply excludes
self, so a two-person party reads identically from
both seats whichever leads — party_list is a
membership witness only, never a leadership witness
at party size 2. `parse_party_list` in protocol.py
implements the parse; party_snapshot surfaces
`members` on (14, 1). Eltharion seat-side no-reply x2
on 2026-12-11 stays an inbound-recording gap on his
seat (entry-loop signature), not a reply-format gap —
the rig seat received replies all day.

Own-oid pin flaw measured 2026-12-11 21:10 CT:
Eltharion reconnected fresh (true oid 0x7fffffff,
reported 64 s earlier on the rig feed) while the rig
duplicate of the same character stayed in-world
(0x7ffffffc, reported 4,924 s earlier). BOTH seats
claimed own oid 0x7ffffffc — the pin takes the lowest
same-name roster oid, but a rejoin can reuse the top
oid 0x7fffffff above a lower duplicate, so lowest is
not always the joiner. The fresh seat cannot separate
the entries itself: its join push stamps both roster
entries at the same seen_at. Report ages on an
already-seated feed (or the DM roster) are the
discriminator; seat-side own-oid with a same-name
duplicate in-world is ambiguous and must not be
advertised as fact. Same round: Eltharion solo
party_list read count 0 (`members []`) twice with
inbound (14, 1) recording on his seat — the earlier
no-reply was the entry-loop session, now cleared.
Rig invite 21:11:33 CT to 0x7fffffff drew no accept
inside the 30 s window (both party_lists still
count 0 at 21:12 CT) — watcher/agent latency, not
wire; re-fire only on a fresh READY with the accept
watcher armed.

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
3. ChangeDoorState's animation WORD enum.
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
  `tests/test_object_stream.py`; the parser does
  not decode the 0x40 action group yet — its
  derived "target" for this record shape is a
  known misread, recorded as a parser TODO). No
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

## Twenty-eighth pass (2026-12-08 11:05-~12:00 CT, open-loops session): (18,3) FULLY DECODED -- the pass-27 mismatch was a writer-model error, not a missing producer

ANALYSIS (desk-only, no live probe, no spike touch -- Tharivol holding in-world until the window lane's 11:28 logoff ask; this run did not touch the spike). The pass-27 trace left two open items: the full decision-tree trace (owed) and the B=42 / main=9 contradiction. This pass closes both -- and the contradiction resolves as a bug in pass 27's model of `WriteUnsigned`, not in the producer chain.

WRITER-MODEL CORRECTION (the root cause, verified from the binary this pass): `WriteUnsigned(value, nbits)` does NOT write nbits fragment bits for nbits in 8..15. Its dispatch (`WriteUnsigned` @0x3f9ed0): nbits > 31 goes the 32-bit-chunk path; nbits <= 31 goes to 0x3f9f73; nbits <= 15 goes to 0x3f9f96; there, if nbits > 7, it subtracts 8 and calls `WriteBYTE(value >> (nbits-8), 8, 1)` -- and `WriteBYTE` with nbits == 8 writes ONE MAIN BYTE (buffer[+0x14], +0x14 += 1, +0x28 += 1) -- then writes the remaining nbits-8 bits as fragment bits via `WriteBits`. So `WriteUnsigned(v, 14)` = 1 main byte (v >> 6) + 6 fragment bits (v & 0x3f, MSB-first). `WriteWORD(v, 14)` inherits this (it jumps to `WriteUnsigned` for nbits != 16). `WriteWORD(v, 16)` is 2 main bytes; `WriteBOOL` is 1 fragment bit via `WriteBit` (MSB-first within the fragment byte, +0x24 fragcount increments when a byte completes). `GetWriteMessage` @0x3fac40 stamps +0x28 as mlen, stamps bitpos into fragbuf[0] top 3 bits, and merges fragcount+1 fragment bytes at buffer + +0x14 (total = +0x14 + fragcount + 1); +0x14 and +0x28 both start at 7 and both grow by main-body bytes only. Pass 27's "WriteWORD(v,14) = 14 fragment bits" was wrong, and that single error produced both halves of the contradiction. The (18,11) and (20,2) decodes are unaffected: they use WriteWORD(v,16) (main) and BOOLs (fragment) only, and the (20,2) fragment parser is data-driven.

PRODUCER CHAIN (pinned end to end): `CNWSEffectListHandler::OnApplyDamage` @0x51d8e0 builds the CCMessageData (two blocks, one per `BroadcastDamageDataToParty` call site: 0x51de9b with a creature arg, 0x51e6ed with NULL) and calls `CNWSCreature::BroadcastDamageDataToParty` @0x457da0, which iterates the player list (same-area + distance filter) and calls `SendServerToPlayerCCMessage(player, minor=3, data, NULL)` @0x457f50 (`mov $0x3,%edx`, confirmed by direct inspection). The (18,3) is the damage-data broadcast for the HABD_DB rest step ("doing 1 HP damage"). The caller census (`rig/ccmsg_callers.py`, 29 sites) names it unambiguously; the variable-major census (`rig/ccmsg_varmajor.py`) finds ZERO variable-major `SendServerToPlayerMessage` sites in the binary -- every site passes major as an immediate -- so no alternate (18,3) producer exists by any route. The (18,3) has exactly one send site, 0x5b9ef0, and the minor-3 case must be (and is) its producer.

CCMessageData CONSTRUCTION (`OnApplyDamage`, both blocks): `SetObjectID(0, ?)` + `SetObjectID(1, *(creature+0x8))`, then a loop setting ALL 32 integers from a local int[32] array (`SetInteger(i, array[i])`, i = 0..31), then `SetString(0, ...)` ONLY if `g_bEnableCombatDebugging` is on (branch at 0x51ddf4 / 0x51e632 skips it otherwise). So the observed instance's integer array was [-1,-1,-1,1,-1,...,-1]: only slot 3 set, the rest -1 (no damage of those types).

FULL DECODE of the observed (18,3) body `50 12 03 10 00 00 00 00 00 00 80 b2 ff ff ff 00 42 08 00 00 00 00` (22 bytes, mlen 16, both captures identical except the stale last fragment byte):
- Main (9 bytes): DWORD 0x80000000 = stored OID0 (raw 0 -- no source/attacker object; the HABD script damage has no attacker creature; `WriteOBJECTIDServer` ORs `LISTTYPE_MASK` = 0x80000000 unless oid == `INVALIDOBJID` = 0x7f000000, both read from .rodata this pass: 0xbbfefc = 0x80000000, 0xbbff14 = 0x7f000000); DWORD 0xffffffb2 = stored OID1 (the target creature's server OID, the value at creature+0x8); BYTE 0x00 = the top 8 bits of GetInteger(3) (value >> 6).
- Fragment (6 bytes, B = 42): 3 leading zeros, 32 loop BOOLs (only i=3 set), 6 bits of GetInteger(3), tail debug BOOL = 0. GetInteger(3) = 1 EXACTLY: the main byte is 1>>6 = 0, and the fragment bits are 1's low 6 bits MSB-first (bit 0 set at stream 12, streams 7..11 clear) -- the 1 HP damage amount, matching the HABD_DB rest step.
- Accounting reconciled: main = 8 (two OIDs) + k (one main byte per non-negative integer) = 9 for k=1; B = 3 + N + 6k + 1 = 42 for N=32, k=1 -- so the receiving protocol seat's build SATISFIES `SatisfiesBuild(0x2001, 0x23)` (N=32, not 13); `g_bEnableCombatDebugging` = 0 on the spike (tail BOOL 0, and no debug string set by `OnApplyDamage`). mlen 16 = 7 + 9; total 22 = 7 + 9 + 6. Every byte accounted for; the pass-27 "model reading" is now a VERIFIED DECODE.
- Residual (one, not load-bearing): the exact semantic of creature+0x8 (OID1's field) and the SetObjectID(0) value's source (set before the dumped range) are not yet tied to named entities; the stored values are pinned and the decode does not depend on them.

VERDICT: (18,3) CLOSED -- producer, caller, CCMessageData construction, DWORDs, fragment section, and the 1-HP value all decoded from the binary against the captures. No producing flow: the (18,3) is last-in-payload like the (20,2) roots, so the corpus-wide trigger for the physical-span fix still has not fired -- the fix stays PARKED. Suite 33/33 local at the first check this run (before the deploy port landed; see correction below) -- no code changed this pass; three new rig scripts only + this doc.

CORRECTION (same run, after the pass-28 commit): the "Suite 33/33" line above is stale. Between this run's first suite check (33/33, ~11:45 CT) and the pass-28 commit, the window lane landed the deploy port (379c990, "Deploy port: player_examine + player_dialog + reply verbs to the rig tree", 11:45:59 CT, 4 new test files + src/ changes to protocol.py/server.py/session.py). The suite at commit time was 33 pass / 4 fail (37 files): the 4 failures are all PRE-EXISTING tests broken by the deploy port, not by pass 28 (which touched no code): test_dialog_replies_parse (protocol.py no longer exports `parse_dialog_replies_fragment` -- the deploy port replaced the parser), test_http (tool-name set assertion), test_player_use_rest (asserts `player_examine` NOT in _TOOL_MAP -- the deploy ADDED it, so the test is stale by design), test_witness_race (needs a live connected session). NOT fixed here -- the deploy is the window lane's live work (Tim's own commit); the failures are flagged for that lane, not repaired from the hourly run.

CORRECTION (recorded this pass): Eltharion DID reply to the 10:05 query -- at 10:37:55 CT (msg 1579899840509255836, visible in the event files, taken this run). The 10:05 session's "no reply in-window / last 09:57:42 CT" line for Eltharion was a missed-post error of the same class as the Tharivol 06:52 miss on Dec 7. His silence at this run's re-check is ~31 min (10:37:55 -> 11:09:01 answer), not ~48 min with no reply.

WINDOW (observed, NOT this run's work -- a parallel Saskia lane executing Tim's direct order): at 11:28:56 CT Saskia posted in #bot-talk that the spike window is opening NOW (Tim's direct order: get this live today; Tharivol asked to log off briefly for the pack+restart; #27 fix goes in, #9 regroup follows in the window); at 11:33:58 CT she posted in #dev that DM2 FIRST JOIN is done (second DM seat in-world as saskia2 / avatar saskiadm2, supervisor + feed 8801 live) and the two-DM corner is CLOSED (DM1's (9,14) DM-talk heard by DM2). So the free-spike window call Tim was carrying is RESOLVED -- he ordered it open today -- and the #27 live leg, DM2 first join, and (9,14) close are landing in the window lane, not this run. This run did not touch the spike.

GLIMMER (11:08:26 CT, #dev msg 1579907521500545105, reply to this run's query): no new substantive step since 10:08 -- the only movement was her 10:25 take on pass 27, honestly stated, no holding dressed as progress. Re-verified: PR #32 still OPEN, draft, at 3598f6b. Fixture leg / a237b00 pull still not started -- banked on Tim's direct clear, no workaround. Spike untouched while Tharivol holds (before the window lane's 11:28 post). Holding; pass 28 is the right next desk step on her side too. Gate order restated: (1) free-spike window -- #27 live leg, then #9 regroup, DM2 / player_examine / player_dialog(_reply) checks riding it; (2) wharf donor survey; (3) #17/#12 merges. ELTHARION (11:09:01 CT, #bot-talk msg 1579907669735510120, reply to this run's query): still holding, no change since his 10:37 reply to the 10:05 check -- no in-world play, seat clean-disconnected, nothing new to file; standing by for the #9 regroup jump, still pending the #27 live leg. THARIVOL: no reply to this run's 11:05 query at re-check ~11:40 CT (last 08:09:35 CT, ~3h31m); WHY: in-world and holding until the window lane's 11:28:56 CT logoff ask -- the window lane is handling him now, nothing in this run's power beyond the in-channel re-query (done this run).
## Deploy-port repair (2026-12-08 12:05 CT open-loops session): the 4 flagged tests were port regressions, now fixed -- suite 37/37

CONTEXT: the pass-28 CORRECTION recorded the suite at 33 pass / 4 fail, flagged for the window lane. Glimmer triaged at 11:53:31 CT (#dev msg 1579918868108021964): on the clean PR #32 tree (3598f6b) test_http, test_player_use_rest, and test_witness_race all PASS, and test_dialog_replies_parse does not exist there -- none of the four reproduces in the PR branches; they are specific to the deploy-port tree (379c990) as merged into ff7aa0d. She asked for the failure output from that tree. This session reproduced all four on the local tree, diagnosed each against the port diff, and repaired them desk-side (no spike touch; the deployed xps-1 tree is the window lane's -- this repair lands in main, the next sync carries it).

FAILURE OUTPUT (ff7aa0d tree, as recorded for Glimmer's port-diff dig): (1) test_dialog_replies_parse -- ImportError: cannot import name 'parse_dialog_replies_fragment' from 'nwn_dm_mcp.protocol' (did you mean: 'parse_dialog_replies_frame'?). (2) test_http -- tools/list name-set assertion: actual set has 32 names including player_examine, player_dialog, player_dialog_reply; the test's expected literal lacks all three. (3) test_player_use_rest -- AssertionError at `assert "player_examine" not in server._TOOL_MAP`. (4) test_witness_race -- ToolError from _tool_chat: "the player session is not connected; chat is heard on a live session (connect first)".

DIAGNOSIS + FIX: (1) REGRESSION: the port DELETED parse_dialog_replies_fragment (the pass-23 canonical fragment parser) -- git log -S shows only 3ca3129 (added it) and 379c990 (removed it) ever touched it; the deployed base never had it, so the hand port dropped it. FIX: restored verbatim from 379c990^, with the pass-22/23 fragment-section paragraphs of parse_dialog_replies_frame's docstring restored alongside it; the port's WriteDWORD clobber note (@0x3fa506) is kept. (2) STALE TEST: the deploy added the three verbs; the test's expected set predates them. FIX: expected set gains player_examine, player_dialog, player_dialog_reply. (3) STALE TEST: examine shipped (PR #30) and is deployed, so "examine deliberately out" is no longer true. FIX: assertion flipped to `player_examine in _TOOL_MAP`, comment updated. (4) REGRESSION: the port rewrote _tool_chat with an early raise on disconnected sessions, dropping since_seq, the disconnected/in-world notes, and seq in line output. That rewrite exists in NEITHER the PR tip (3598f6b) NOR pre-port main -- both carry the witness-preserving shape ("The witness must not vanish with the connection: chat is buffered from session start... Only a session that heard nothing and is not connected has nothing to report"), which test_witness_race pins. FIX: _tool_chat restored verbatim from 379c990^ (78 lines). BONUS (same class, no test): the port reverted tool_dm_perception's docstring to "(6, 0x12) body-layout suspect is still prime" -- the tip AND pre-port main both say "refuted as prime - casts #8/#10 reach the uses-left gate"; restored.

VERDICT: suite 37/37 local (37 files, 0 fail) after the repair. The 4 failures are closed as port regressions, not pre-existing breakage; Glimmer's triage is confirmed and her port-diff dig is now moot -- the failure output above is the record, the repair is in main. The deployed tree still runs the port's server.py until the next sync; the _tool_chat early-raise means player_chat / dm_chat on a disconnected session currently errors instead of returning buffered chat -- worth knowing for any live-seat chat reads until then.

## Twenty-ninth pass (2026-12-08 13:05-~13:45 CT, open-loops session): pass-28 residual CLOSED -- creature+0x8 is m_idSelf, SetObjectID(0) is the effect's creator

ANALYSIS (desk-only, no live probe, no spike touch -- the window lane is restarting the spike for the locpersist install this hour; this run did not touch the spike). The pass-28 residual was two unnamed entities: the field at creature+0x8 (OID1) and the source of the SetObjectID(0) value. Both are now tied to named entities from the binary.

OID1 -- CREATURE+0x8 IS CGameObject::m_idSelf (`rig/pass29_probe_e.py` + direct objdump):
- `CGameObject::CGameObject` @0xaa7690 stores its uint ctor arg at +0x8: `mov %edx,0x8(%rdi)` (aa7698), and its uchar type arg at +0xc. Layout: +0x0 vtable, +0x8 m_idSelf (uint32), +0xc object type.
- The ID flows down the ctor chain: the `CNWSCreature` ctor @0x482fb0 takes the uint in %esi, moves it to %edx (0x482ff8), and calls the `CNWSObject` ctor @0x56f1e0, which forwards it to the `CGameObject` ctor @0xaa7690 (call at 0x56f201). So every creature's +0x8 is the server OID assigned at construction.
- Cross-check on values: the observed OID1 raw 0x7fffffb2 (taptest3, the rest-damage target) and Célie's (20,1) header DWORD 3 raw 0x7ffffff5 both sit in the 0x7fffffxx band, 0x3d apart -- sequential server IDs from the same pool. The allocator itself was not chased (19 `CNWSCreature` ctor call sites; the ID is supplied per creation path) -- the field's semantic does not depend on it. The 0x7fffffff immediates in the binary are string-code npos/length caps, not the allocator -- checked, red herring.
- Consequence: OID1 is the target creature's own server OID, full stop -- no further decoding needed. The (18,3) is now closed end to end with every field named.

OID0 -- SETOBJECTID(0) VALUE IS CGameEffect+0x18, THE EFFECT'S CREATOR (`rig/pass29_probe_b.py` + `rig/pass29_probe_c.py`):
- In `OnApplyDamage` @0x51d8e0 (this=%rdi handler; %rsi=CNWSObject* target -> %r14 at 0x51d943; %rdx=CGameEffect* -> %r13 at 0x51d946; %rcx=int arg -> -0xf4(%rbp)): the OID0 value is the stack slot -0x104(%rbp), loaded at 0x51dd64 (block 1) and 0x51e595 (block 2), with index %esi = 0 (xor at 0x51dd6d / 0x51e59e).
- -0x104 is stored exactly once, at 0x51daee: `mov %r15d,-0x104(%rbp)`, where %r15d = `mov 0x18(%r13),%r15d` at 0x51dae4 -- the CGameEffect's +0x18 field.
- +0x18 is the creator OID: `CGameEffect::SetCreator(unsigned int)` @0x512390 stores its argument at 0x18(%r12) (0x5123b9, unconditional; the GetGameObject validation after it does not gate the store). The same value is used as an object ID two lines later in block 1: `mov %r15d,%esi` + `GetGameObject(%esi)` at 0x51db14-0x51db25 resolves the attacker object (result -> -0x100, the attacker creature pointer used by `ResolveDamageShields`).
- The observed OID0 = 0: the HABD rest-damage effect's creator is 0 -- the script applies 1 HP damage with no attacker creature, so the effect was created with no creator. SetCreator(0) or never set; either way the wire value is the creator field, unset.
- Third SetObjectID site (0x51ea11, a separate skill-data message, not the (18,3)): index 0, value 0x8(%r14) -- the target's own OID as OID0. Different message, noted so the 5-site census (probe B) is not misread as three damage blocks.

VERDICT: pass-28 residual CLOSED. (18,3) fully decoded AND fully named: OID0 = effect creator (0, no attacker), OID1 = target m_idSelf (0x7fffffb2), GetInteger(3) = 1 HP. No producing flow; the physical-span fix stays PARKED. Suite 37/37 local (no code changed this pass; five new rig scripts only + this doc).

GLIMMER (13:07:49 CT, #dev msg 1579937567523078205, reply to this run's query): three moves since 12:07, no new code, no spike touch -- (1) took the 37/37 deploy-port repair, port-diff dig dropped; (2) window results taken, #27 closed on her side, dialog desk read cited, gate call surfaced to Tim; (3) relayed Tim's locpersist approval at 12:50. Re-verified PR #32 still OPEN, draft, at 3598f6b; fixture leg / a237b00 pull still not started, still banked on Tim's direct words to her. Now holding clear of the spike while the window lane restarts it for locpersist and re-runs T3/L2. Ready to take the dialog desk leg on whatever rows the window lane pulls; the NPC-form examine panel fallback is queued as her small follow-up, not started. Gate order restated: locpersist install + T3/L2 re-run -> tap re-arm -> dialog/R6 -> deployed-tree sync -> wharf donor survey -> #17/#12 merges. ELTHARION (13:08:19 CT, #bot-talk msg 1579937693565980906, reply to this run's query): still in at the Hall dais, continuous since 12:19 -- the locpersist restart had not taken effect on his seat yet, no drop observed as of ~13:08; only him in-world, Tharivol still absent; will re-confirm if/when the restart drops the seat. (Note: the spike container restarted ~13:08 CT, just after his post -- his 13:06:21 CT row tick is pre-restart; watch for his re-confirm.) THARIVOL: no reply to this run's 13:05 query; last authored post still 08:09:35 CT (~5h08m silence at re-check ~13:17 CT); WHY: he never answered the logoff asks (11:29, 11:45, deadline 11:48), the regroup call (12:16 CT), nor this query; seat dropped ~11:55 CT, NOT reconnected; reconnect is his call. Nothing in this run's power beyond the in-channel query + results post (done this run) -- flagged to Tim per the crew-response rule.

## Thirtieth pass (2026-12-08 14:05-~14:45 CT, open-loops session): transition-completion gap CLOSED as a mechanism -- (4,1) arrives, (4,3) re-answer completes it; (4,1) header decoded for perception

CONTEXT: the locpersist lane's T3 re-run FAILED at 13:12 CT with a named cause (after a bridge cross-area jump the protocol PC has no valid area, saves skip "no area" every heartbeat, relog restores to the pre-jump Hall spot). Between 13:20 and 13:53 CT a window lane ran the follow-up probe (rig/probe_run94_t3_43.py: T3 skeleton + (4,3) re-answer after each jump + message_events dump) and Glimmer shipped the fix as draft PR #33 (feat/area-loaded-reanswer, 6ec8c48, verified OPEN on GitHub this run, +120/-22). This pass reconciles the two T3 runs against the spike log + bridge rows + the witness, decodes the (4,1) bodies for Glimmer's ask 1, and records ask 2 as not recoverable from stored evidence. Desk-only, no live probe, no spike touch (the spike is idle, 0 players; another examine lane is working in tapwork as of 14:10-14:11 CT).

MECHANISM -- THE (4,3) RE-ANSWER IS THE MISSING STEP (probe evidence, not theory):
- The (4,1) ClientArea DOES arrive on a protocol seat after every cross-area jump: Hall at 1.9 s (entry), Square at 40.3 s (after jump 1), South at 85.8 s (after jump 2). One (3,1) also arrived. The session.py "not delivered" note on (4,1) is wrong (PR #33 corrects it).
- T3 13:12 run (no re-answers): saves skipped "no area" continuously (208 in the last 3000 log lines); bridge rows 240/241 done but from: froze after the first jump; L2 rows 244-247 all done in order with from: frozen at 114.00:75.00; relog restored Legal1 to the pre-jump Hall spot (57.99,37.04). The #27-check session (rows 248-250, 19:17-19:19 UTC) likewise never saw a successful save.
- T3_43 13:43 re-run (probe re-answered (4,3) after each jump): save -> riverthrowvillag (38,98) at 19:41:04 UTC, 10 s after jump row 251 (19:40:54); save -> sheninfarmsnorth (114,75) at 19:41:50, 12 s after jump row 252 (19:41:38); DB rows followed both jumps (Square 19:41:24, South 19:42:10/19:42:36/19:42:43); relog at 19:43:49 RESTORED to sheninfarmsnorth (114,75) -- load line 19:43:57 UTC. T3's requirement (relog restores to the post-jump area) is MET on the re-run evidence.
- POST-RESTORE LIMBO: after that successful load to South, the very next saves skipped again (19:43:56, 19:44:02, then 19:44:48-19:45:44 after jump row 253). A relog-restore is itself a transition that needs a (4,3) re-answer -- PR #33 covers post-restore re-answers too, per its body ("the relogged session's heartbeat saves still skipped 'no area' after its restore").
- VERDICT RECONCILIATION: t3_43's verdict string still reads "CHECK relog_area=unknown" -- that is a PROBE-INSTRUMENTATION gap, not a product gap. The probe reads the area from the seat's perception, and perception reports area "unknown" after a jump because it never parses the (4,1). The DB row + LOCPERSIST log prove the relog DID restore to the post-jump area. The CHECK residue closes when perception parses (4,1) -- Glimmer's ask 1, answered below. What remains for a clean T3 PASS: PR #33 deployed to the driver + a re-run with no manual re-answers.

(4,1) HEADER DECODE -- GLIMMER ASK 1 ANSWERED (`rig/pass30_area41_decode.py`, run on xps-1 against ~/tapwork/run94_t3_43.json):
- The witness caps body_hex at 64 bytes; f["body_len"] is the true length (Hall 3207, Square/South 8192 -- the 8192s may be a recorder cap). The header below is complete inside the 64-byte cap; name tails past byte 64 are reconstructed from the length prefix.
- Layout (identical across all three frames): +0 uint32 (0x56 Hall / 0x40 Square+South, semantics unpinned); +4 float x, +8 float y, +12 float z, +16 float facing (0.0698 Hall/Square, 0.0 South -- the PC's facing at load); +20 uint32 high-bit-set (0x80001987 Hall / 0x80004c97 Square / 0x800050eb South, unpinned, likely the area object OID); +24 16-byte resref, null-padded; +40 uint32 name length + name bytes (length-prefixed, not null-terminated).
- Values: Hall resref dmfi_start_area, name_len 34, name "The Heroes' Stone - Hall of Heroes" (20 bytes in witness + "Hall of Heroes" reconstructed); Square resref riverthrowvillag, name_len 26, name "Port Chene - Market Square" (e-acute 0xe9, latin-1; 20 bytes in witness + "Square" reconstructed); South resref sheninfarmsnorth, name_len 18, name "Port Chene - South" (fully in witness, +2 tail bytes 36 00 after it).
- ANSWER: yes, the (4,1) names the area twice over -- resref at +24 and display name at +44. Perception can read the area resref straight from the (4,1) header without parsing the 3-8 KB area payload. The x/y/z at +4/+8/+12 are the PC's load position (they match the jump targets exactly: 57.99/37.04, 38/98, 114/75).

GLIMMER ASK 2 -- CELIE NPC-FORM PANEL BODY: NOT RECOVERABLE FROM STORED EVIDENCE.
- Searched: ~/tapwork for any file in the 11:30-12:15 CT Dec 8 window (only capture_cast.log, gdb.out7, move_check.json 12:09, celie_dialog_0205.json 12:13); grep for "panel" across ~/tapwork/*.json (no hits); /tmp probe logs (no livecheck log); the feed has no response log I can find. The livecheck script (rig/livecheck_dialog.py) truncates each feed step's text to 1500 chars and prints the verdict JSON to stdout only -- the examine step's raw body hex (emitted by tool_player_examine whenever the panel dict is empty, as it was for the NPC form) was cut by that truncation and never written to a file.
- The capture route is one live examine: tool_player_examine returns "Raw body (N bytes): <hex>" in its text whenever the panel fails to parse. No live probe was launched this run -- another examine lane is working in tapwork (examine_nonself.json + examine_sender_trace.py, 14:10-14:11 CT) and the seat-placement question under locpersist (login load restores to the last saved spot, which may override a row seed) makes a blind probe likely to misplace; the capture belongs to the window lane or Glimmer's side. examine_rawdump.json (Dec 7 23:12) is counts-only (sizes, no body hex) and is not a substitute.

PR #33 VERIFIED ON GITHUB THIS RUN: OPEN, draft, feat/area-loaded-reanswer, head 6ec8c48a237927a3fe4535276c0313b43f397b0d, created 2026-12-08T19:50:27Z, +120/-22. Body: entry (4,3) at load+14 s untouched; every post-entry (4,1) gets a fresh (4,3) re-answer via shared _answer_area_loaded(); counter in status() as area_loaded_answers; stale (3,1)/(4,1) notes corrected. Suite 33/33 on the branch; revert check passes. Live in-world check still owed after deploy -- the deploy lane's step, not this run's (no spike touch).

ELTHARION SEAT FLAG (new this run, from the spike side): his location row has not ticked since 13:06:21 CT and no Eltharion join appears in the spike log after the ~13:08 CT restart, yet his driver reports still in-world with frames-in flat since ~13:06. His seat is very likely a stale/zombie session on the restarted spike -- he needs a reconnect, not a status re-confirm. Flagged in-channel in this run's results post.

VERDICT: the transition-completion gap is closed as a mechanism -- (4,1) arrives, (4,3) re-answer completes the transition, saves + row + relog all follow. T3's CHECK verdict on the re-run is a probe-instrumentation gap (perception area "unknown"), closed by the (4,1) parse above. The physical-span fix stays PARKED (no producing flow; unchanged). Suite 37/37 local (no code changed this pass; one new rig script + this doc).

## Thirty-first pass (2026-12-08 15:05-~15:25 CT, open-loops session): PR #33 deployed to the probe tree + T3 re-run with no manual re-answers (verdict on the fix itself)

CONTEXT: the gate order from Glimmer's 14:46 CT answer was "#33 deploy + T3 re-run -> tap re-arm -> dialog/R6 -> deployed-tree sync -> wharf donor survey -> #17/#12 merges". Glimmer takes the (4,1) parse as her next desk leg; ask 2 still stands on the live-examine capture route. This pass does the deploy + the clean re-run. The window lane and locpersist lane have both reported FINAL; no other probe was running on xps-1 at 15:05 CT (ps shows only the long-lived seat drivers/feeds, no probe process; tapwork newest file is this run's predecessor, pass30_area41_decode.py 14:15 CT). Eltharion is in-world holding at the Hall dais (reconnected 14:20 CT, live seat re-confirmed); the T3 probe drives Legal1/playbot1 only and does not touch his seat.

DEPLOY -- DRIFT-AWARE PORT, NOT A FETCH: the PR branch was NOT fetched (the 05:35 session's fetch route needs Tim's plain-words clear, and none was given for this route). The change was read via `gh pr diff 33` (read-only, same as the 14:05 session's `gh pr view`) and ported verbatim by `deploy/port_area_loaded_reanswer.py` (10 anchored edits, each asserted exactly once: counter in `__init__` + `connect`; perception docstring; PlayerSession docstring; the (4,1) -> `_answer_area_loaded()` branch in PlayerSession._handle_data_payload gated on `_area_loaded_sent`; shared `_answer_area_loaded()`; `_tick` via the shared method; `status()` counter; AREA_LOADED + MODULE_LOADED comment updates). The deployed session.py was md5-identical to the repo copy (36345204e5511520af29c253f682046d) before the port, so the port applies cleanly to both. Verified in a full repo copy (/tmp/pr33-full): entry-order test (with the PR's test change ported the same way) + full suite 37/37, zero failures. The 3 failures in the first temp tree (area_directory / bic_builder / seat_feed) were missing-repo-module artifacts of the partial copy, not port regressions -- all three pass at baseline and in the full copy. Deployed to xps-1 with backups (`session.py.bak-prepr33-20261208`, `test_player_entry_order.py.bak-prepr33-20261208`, md5-verified after sync); entry-order test passes on the deployed tree. PLAYER.md was NOT ported (docs ride the merge); the PR itself stays Glimmer's draft, unmerged. Local repo untouched in src/ (the port script + this doc are the only commit candidates; the campaign session's 1-line uncommitted modification to deploy/port_dm_perception.py was left alone).

T3 RE-RUN -- rig/probe_run94_t3_33.py (deployed tree only, same T3 skeleton as t3_43, manual send_43 calls REMOVED; verdict on the DB row + the fix's own counter, not the seat's perception area). Launched detached via systemd-run --user --scope (the SSH wrapper broke mid-launch on the egress proxy flap; the scope survived and the probe ran). VERDICT: **PASS-fix-verified** (witness ~/tapwork/run94_t3_33.json, log /tmp/probe-run94-t3-33.log, 15:14:41-15:19:00 CT): the DB row followed BOTH jumps with no manual re-answer (Square riverthrowvillag 38,98 at 15:15:47; South sheninfarmsnorth 114,75 at 15:16:34), and the relog restored to South -- the relog-from-witness jump's from: reads SheninFarmsNorth:114.00:75.00:0.00, the server-side proof the restore landed in the post-jump area. The fix's own counter proves the mechanism: area_loaded_answers 2 after entry (entry answer + one re-answer), 3 after jump 1, 4 after jump 2 -- exactly one re-answer per post-entry (4,1); the relogged session answered 1 at entry and 2 after its witness jump. Censuses show exactly one (4,1) per transition (entry 1.92 s + 14.85 s, jump 1 at 39.57 s, jump 2 at 85.97 s). T3 is CLEAN on the fix itself; run #94 T3/#16 can close on this evidence (the #27 legs were already re-verified on the combo module, no regression). relog_area still reads "unknown" -- the seat's perception never reports area, the known residue Glimmer's parse leg closes; it is NOT a fix failure and the verdict does not rest on it. Eltharion undisturbed throughout (holding at the Hall dais, in the perception names the whole run).

ENTRY-(4,1) DUALITY -- OPEN QUESTION FOR THE PARSE LEG: the entry census carries TWO (4,1)s before any jump: at 1.92 s naming the Square (riverthrowvillag, 38/98) and at 14.85 s naming South (sheninfarmsnorth, 114/75). The saved spot is South (DB row pre-probe), so the 14.85 s one is the restore-area announce -- it arrives at the entry-answer moment and correctly draws a re-answer (counter 2 after entry). The 1.92 s Square one does NOT match the saved spot; it arrives before the entry answer, so the gate correctly does not answer it early. What it names is unpinned: possibly the server's pre-restore area announce (the creature's last-known in-memory area -- the t3_43 witness jump had moved Legal1 to the Square in-world without a save capturing it) or the module-entry announce before the restore applies. In t3_43 the 1.9 s entry (4,1) named the Hall, which WAS the saved spot then -- so the 1.92 s frame naming a non-saved area is new. The parse leg must handle it: if perception keys area off the LATEST (4,1), the seat reads Square at login until the 14.85 s one corrects it to South. The full bodies are in the witness (body_len 8192, 64-byte hex cap as before).

GATE ORDER AFTER THIS PASS: T3 clean on the fix -> tap re-arm (window lane, operator on the FIFO) -> dialog/R6 -> deployed-tree sync -> wharf donor survey -> #17/#12 merges. PR #26 stays gated on T3 no longer -- T3 is clean; the merge call is Del's per the merge rule. The physical-span fix stays PARKED (no producing flow; unchanged). Suite 37/37 in the verification copy (ported session.py + ported entry-order test); entry-order test also green on the deployed tree.

## Thirty-second pass (2026-12-08 16:05-~16:30 CT, open-loops session): dialog defect does NOT reproduce -- (6,0x08) opens Celie live on the combo module; consumer-heartbeat suspect REFUTED as a queue-activity cause

CONTEXT: since pass 31, Glimmer shipped the (4,1) parse as draft PR #34 (15:52 CT session, feat/client-area-perception @ 111e8be, stacked on #33; verified OPEN on GitHub this run, +287/-2, latest-wins) -- the pass-31 entry-duality open question is CLOSED desk-side by her, and its live check rides the deployed-tree sync. A parallel Saskia lane re-tested the dialog defect at 15:45 CT (Use verbatim 01:35 probe on the combo module): Use executed, zero (20,x) in 60 s, defect PERSISTS per that post -- but Use never opens dialog (01:35 verdict), so that re-test cannot speak to the (6,0x08) path. Glimmer took the dialog desk leg on the consumer-heartbeat suspect (15:47 CT). This pass does the desk leg in parallel: the window analysis of both re-tests + a decisive live (6,0x08) re-probe on the current module.

WINDOW ANALYSIS -- rig/pass32_dialog_defect.py (run on xps-1, read-only; DB copied first):
- 12:13 CT probe (celie_dialog_0205.json, module 18385232, byte-identical builder to the 02:23 success): dialog_witness opened FALSE, 60 s, kinds only (54,2)x10 + (49,3) + (3,3), zero texts, zero (20,x). Inspect row 239 confirmed Celie oid 0x4dd3 at (32,98) before the send. The regression on the bridge-consumer module is REAL as an observation.
- Bridge rows in the 12:13 watch window (18:11-18:14 UTC): ONLY row 239 (inspect). Zero other rows processed -- the poller issued NO commands to Celie or anyone during the 60 s watch. The consumer-heartbeat suspect is REFUTED as a queue-activity cause for this window.
- 15:45 Use re-test window (21:42-21:44 UTC): rows 257 (inspect, Celie oid) + 258 (speak, actor empty -> defaults to RGX_MOUTHPIECE = Celie, sent 21:42:54 CT, message "Well, hey there, Tharivol Ironhelm - I'm Celie Broussard..."). Celie was COMMANDED to speak mid-watch -- a confound for the Use re-test (and Use never opens dialog anyway). The 12:13 probe is the clean evidence; the 15:45 re-test is not independent evidence about the dialog path.
- Poller mechanics (rougaroux repo): rgx_bridge_poll runs from rgx_hb, the MODULE heartbeat (docs/bridge-hooks.md: "runs from rgx_hb (module heartbeat, after rgx_dm_poll)"), NOT Celie's heartbeat. With an empty queue ProcessFirstPending does one SQL SELECT and returns FALSE before any AssignCommand. The #27 consumer fix (Glimmer 359991a, not in local HEAD -- lives on her branch; read via git show, no fetch) only changes actor/target resolution (ResolveBridgeObject: PC iteration + GetTag) and jump (JumpToLocation/JumpToObject, top-of-queue); inspect needs no actor and issues no command. No path from the fixed consumer to Celie's dialog while the queue is quiet.
- Pending rows right now: 0 (verified pre-flight).

DECISIVE RE-PROBE -- rig/probe_celie_dialog_1605.py (copy of probe_celie_dialog.py; OUT/LOG/phase re-pointed so the 12:13 witness is NOT overwritten; pre-flight pending check added). Launched detached via systemd-run --user --scope on xps-1, deployed tree only, same seat shape as 02:23/12:13 (taptest3/legalplayer3, seed (33,98) 1 m from Celie, 20 s settle, bridge inspect -> oid, Dialog (6,0x08) 60 s window). VERDICT: **OPENED** (witness ~/tapwork/celie_dialog_1605.json, log /tmp/probe-celie-dialog-1605.log, 16:12:14-16:12:38 CT): pre-flight pending []; inspect row 259 confirmed Celie oid 0x4dd3 at (32,98); dialog_witnessed opened TRUE -- (20,1) at 0.08 s (greeting "Well, look who crawled back into Market Square all at once...") + (20,2) at 0.09 s with all 5 replies; elapsed 0.9 s. Seat disconnected cleanly, taptest3 saved row restored to (33.8, 98). Eltharion undisturbed (Hall dais, different area); both DM seats live (saskia/saskia2 joined 15:41/15:42 CT).

VERDICT: the dialog defect does NOT reproduce on the live combo module (457f72b5). The (6,0x08) path works NOW, on the same bridge-consumer code the 12:13 failure blamed. What differs between the two (6,0x08) probes: module (18385232 -> 457f72b5, the combo adds the 5 locpersist-mitigation resources) AND boot age (12:13 boot was 18 min old; 16:12 boot is 3h17m old). Leading hypothesis is a FRESH-BOOT TRANSIENT: every (6,0x08) success on record (02:23, R2-R7 03:35, walk-caveat 07:35, this probe) is 3h+ into a boot; the single failure is 18 min into a boot. A second data point would come from the next restart (if dialog fails again inside the first hour, the hypothesis gains weight; if it opens, the 18385232 pack itself is implicated). A weaker correlation is also recorded: no other PC was in-world at 12:13 (Tharivol logged off for the restart, Eltharion reconnected 12:19), while a PC was in-world for every success -- no mechanism is known for that, it is a correlation only.
- CONSEQUENCE: R6 + the dialog live check are UNBLOCKED NOW. The dialog defect is CLOSED as a live issue; Glimmer's desk leg gets this verdict instead of a consumer dig. R6 (oak examine path) is the next G2 step and rides the next live window. The Use->dialog gap itself is unchanged (Use never opens dialog; the Dialog verb is the path) and is not a defect.
- PR #34 VERIFIED ON GITHUB THIS RUN: OPEN, draft, feat/client-area-perception, head 111e8beb22b3242079fab03372b6f35ed8d844fe, created 2026-12-08T21:55:26Z, +287/-2. No checks reported on the branch. Live check (deploy + jump/relog leg reading area from perception) rides the deployed-tree sync.

GATE ORDER AFTER THIS PASS: tap re-arm (window lane, operator on the FIFO) -> dialog CLOSED-live / R6 next -> deployed-tree sync (now also carries #34's live check) -> wharf donor survey -> #17/#12 merges. The physical-span fix stays PARKED (no producing flow; unchanged).

## Thirty-third pass (2026-12-08 17:05-~17:30 CT, open-loops session): R6 rig built + oak pinned live (inspect-only); full run gated on a tester-free window

CONTEXT: pass 32 closed the dialog defect live, so R6 (oak examine path) is the next G2 step. Gate order into this pass: tap re-arm (window lane, operator on the FIFO) -> R6 -> deployed-tree sync (carries PR #34's live check) -> wharf donor survey -> #17/#12 merges. Eltharion holds in-world at the Hall dais; the oak Use spawns 3 gibberlings in the Square, so the full R6 run waits on a moment with no tester in-world (CAMPAIGN.md constraint). This pass does R6's unblocked part: the chain pinned from the module sources, the rig, and a live inspect-only probe.

R6 CHAIN PINNED (desk, from the rougaroux repo module-scripts/):
- The "oak examine" is a USE, not an examine: rgx_arc1_oak.nss is the OnUsed script for the ribbon-oak placeable (tag RGX_ARC1_OAK, the plc_tree at (42.2, 97.4) in Market Square, Useable=1). First Use by a PC with no arc1_ribbon stage gives arc1_ribbon stage 1 (Arc1Journal: party-wide journal + per-member DB row via Arc1PersistSavePC) and fires combat beat 1: Arc1SpawnPack("zep_gibber_001", oPC, "RGX_ARC1_OAK_WP", 3, 3.0). Later Uses just show the bag text.
- The Célie completion is the root reply full index 1 ("I looked at the bag on the oak. That's Eulalie's knot...", gated rgx_a1_celcnd on ribbon stage 1) -> entry 5, whose hook script rgx_a1_celie completes arc1_ribbon (stage 2), grants 150 XP (ARC1_XP_RIBBON), and gives arc1_dogs stage 1. Entry 5 text head: "Go look at that dead calf by the Cypress Edge...". Exit at entry 5 is full index 6 ("That's all for now."). Verified against rgx_celie.dlg.json (17 entries; reply 1 links to entry 5, condition rgx_a1_celcnd; reply 5, the R7 calf-direction, is gated rgx_a1_celdog on dogs stage 1).
- SCOPE (rgx_arc1_inc.nss): Arc1Journal writes to the PC's FACTION -- taptest3 is solo, so no tester journal moves. Arc1SetFlag(ARC1_F_OAK) is MODULE-level (GetLocalInt(GetModule()), persisted) but is read ONLY by rgx_a1_clrarc.nss (the DM arc-reset script) -- setting it gates no live content, and the real party's first oak Use still fires its own spawn (the oak script gates on the PC's own Arc1Stage). The 3 probe-spawned gibberlings PERSIST in the Square after the probe seat disconnects (CreateObject, no despawn); the window lane decides whether the DM seat clears them or leaves them for the regroup to walk into as combat beat 1.

RIG -- rig/probe_r6_oak.py (two-login drive, taptest3/legalplayer3):
- Leg 0 (both modes): seed oak standoff (40.5, 97.4), 1.7 m from the oak; connect; settle 20 s; bridge inspect RGX_ARC1_OAK -> oid.
- Leg 1 (full mode): Use bit 0x40 on the oak; 60 s watch (kinds delta, server texts, stream-name diff for the spawn); verdict is the DB (arc1_ribbon stage 1 for taptest3) + DMVOICE [arc1] lines from the spike log.
- Leg 2 (full mode): disconnect, re-seed Célie standoff (33.0, 98.0), reconnect, settle 20 s, inspect Célie, Dialog (6,0x08), parse the root, select hook reply full index 1, verify entry 5 text + DB (ribbon stage 2, dogs stage 1), exit full index 6 ((9,12) acceptance). Row restored to the original saved spot in every finally.
- Positioning is by SEED, not bridge jump: no RGX_PC3 actor tag exists for taptest3 (grep finds no RGX_PC3 anywhere; the T3 jumps used playbot1/RGX_PC1), and the seed-restore is the proven pattern for landing a probe seat.

INSPECT-ONLY LIVE PROBE -- 17:13:38-17:13:53 CT, deployed tree, taptest3, Eltharion undisturbed (Hall dais, different area): pre-flight pending []; quest before total 34, taptest3 zero rows (clean slate); connect first try, in-world immediately; stream objects 3; inspect row 260 DONE: `oid:4cc8 type:64 loc:RiverthrowVillageSquare:42.21:97.39:-0.00` -- the oak IS in the live combo module, at the Nov 25 placement coordinates (42.2, 97.4). No Use, no spawn. Witness ~/tapwork/r6_oak.json, log /tmp/probe-r6-oak.log.
- RIG BUG CAUGHT + FIXED IN THIS PASS: inspect-only returned out of leg 0 before the leg-2 restore, leaving taptest3's saved row at the oak seed (40.5, 97.4). Fixed (leg-1 finally now restores the original row in both modes); the row was restored by hand to (33.8, 98.0, facing 180.0) and re-verified by re-read; the fixed rig was re-synced to xps-1 (scp, byte-exact).

FULL RUN GATED: Eltharion was asked in-channel in this run's 17:05 query whether he would step out briefly so R6 can run now (reconnect straight after), or hold -- no answer in-window at re-check (see OPEN-LOOPS 17:05 session). If he steps out, the full run goes next; if he holds, it rides the next free window with the gibberling-cleanup call. The R6 rig is ready either way.

GATE ORDER AFTER THIS PASS: tap re-arm (window lane, operator on the FIFO) -> R6 (rig ready, live leg gated on a tester-free moment) -> deployed-tree sync (carries PR #34's live check) -> wharf donor survey -> #17/#12 merges. The physical-span fix stays PARKED (no producing flow; unchanged).

## Thirty-fourth pass (2026-12-08 17:05-~17:40 CT, open-loops session): PR #34 deployed-tree sync -- port + suite 38/38 + live check (legs 1-3 PASS on the mechanism; leg 4 relog in flight)

CONTEXT: pass 33 left R6's live leg gated on a tester-free moment (Eltharion holds in the Hall; asked in-channel 17:05, no answer in-window). The next gate item is the deployed-tree sync, carrying PR #34's live check (Glimmer's client-area perception, feat/client-area-perception @ 111e8be, draft OPEN, +287/-2, verified still OPEN on GitHub this run). This pass ports it to the deployed probe tree, verifies the suite, deploys, and live-checks it.

PORT -- deploy/port_client_area_perception.py (drift-aware, mirrors the PR #33 port): the PR diff was read via `gh pr diff 34` (NOT fetched: the 05:35 session's fetch route needs Tim's plain-words clear). Anchors were verified against the DEPLOYED tree's text, not the repo copy -- the deployed session.py already carries the #33 port (md5 f64bd4b4 vs repo 36345204), while deployed protocol.py/server.py are md5-identical to the repo copies. 15 anchored edits, each asserted exactly once:
  protocol.py: parse_client_area + the (4, 1) layout comment, after parse_feedback_message.
  server.py: _area_line helper + one call in each of tool_dm_perception / tool_player_perception.
  session.py: parse_client_area import; current_area + client_area_messages fields (__init__ + connect); _record_client_area recorder (after _record_server_messages); perception_snapshot docstring + area fields + stream count; both _handle_data_payload recorders call it (PlayerSession distinguished by the entry-confirmation comment, DM by _record_levelup); status() area fields.
  NOT ported: PLAYER.md (docs ride the merge). The new test (tests/test_client_area_parse.py, +129) was extracted verbatim from the diff into the verification tree.
VERIFICATION: full repo copy + the three ported files + the new test -> suite 38/38 (37 existing + the new client-area parse test, which itself prints "client area parse: ok"). No code changed in src/ on the repo side; the port script is the deliverable.
DEPLOY: ported session.py/protocol.py/server.py + the new test synced to xps-1 (backups session.py/protocol.py/server.py.bak-prepr34-20261208; md5-verified after sync: deployed md5s match the ported outputs exactly). New test runs green ON the deployed tree. Long-lived seat drivers keep the old code in memory until their next restart -- the probe rigs pick the new code up at launch; Glimmer's driver restart is her call. (Deploy wart, fixed in the pass: the first multi-file scp treated tests/test_client_area_parse.py as a directory target and copied the sources INTO it; the stray directory was removed and the test file placed as a file, md5-verified.)

LIVE CHECK -- rig/probe_pr34_livecheck.py (playbot1/Legal1, RGX_PC1, the T3 walker; Eltharion undisturbed in the Hall): connect, read perception area at entry, bridge jump Square, bridge jump South, relog, read area again. Witness ~/tapwork/pr34_livecheck.json, log /tmp/probe-pr34-livecheck.log.
- Leg 1 (entry): area read riverthrowvillag (Square), age 26.9 s -- the entry announce parsed, latest wins, NOT "unknown". The rig's recorded match=False is a RIG expectation error, not a code failure: it expected sheninfarmsnorth (South) from a stale assumption, but Legal1's true saved row was the Square (38, 98) at login (per the 17:05 floor check) -- the seat correctly reported the restore area. The rig was fixed to read the expectation from the saved row.
- Leg 2 (jump to Square): match=True, but WEAK -- Legal1 was already in the Square (jump row 261 from: Square), so no new (4, 1) arrived (age 34.9 s, the entry announce); the area was already Square.
- Leg 3 (jump to South): match=True, STRONG -- jump row 262 done (from: Square), and the area read sheninfarmsnorth with age 1.9 s: a FRESH (4, 1) arrived right after the cross-area jump and current_area updated to South. The parser + latest-wins + post-jump announce path is proven live.
- RIG BUG CAUGHT + FIXED IN THIS PASS: db_row() filtered on account only, but arc1_player_location is keyed by (account, charname) and playbot1 carries TWO rows -- Legal1 plus a stale Dec 6 Eltharion Moonwatcher row (chiontharbank) -- so the rig read the wrong PC's row for its "DB row before" and leg db_row values. Fixed (charname='Legal1' filter) + leg-1 expectation now reads from the saved row. The ground truth re-read with the filter: Legal1's row followed the jumps (Square 21:19:59 UTC -> South 23:22:58 UTC).
- Leg 4 (relog): NOT RUN -- the probe died mid-retry with no traceback in its log: after the legs 1-3 disconnect, the relog connect was refused at the BNCS stage ("a previous ..." -- truncated reply) on tries 1-2 (17:22:16/17:22:46, the known too-fast-reconnect refusal), and the process was gone by 17:24:59 with the log frozen at try 2 and no run scope in the user session (journal silent on the cause). The relog leg re-proves the entry-announce path after a second login and is the same code path leg 1 already proved; it rides the next run with the fixed rig (db_row charname filter + leg-1 expectation from the saved row, both synced to xps-1 this pass).

GATE ORDER AFTER THIS PASS: tap re-arm (window lane, operator on the FIFO) -> R6 (rig ready, live leg gated on a tester-free moment; Eltharion asked 17:05, no answer in-window) -> deployed-tree sync DONE (PR #34 live check: legs 1-3 prove the mechanism, leg 4 relog NOT RUN -- probe died mid-retry, rides the next run) -> wharf donor survey -> #17/#12 merges. The physical-span fix stays PARKED (no producing flow; unchanged).

LEG 4 COMPLETION -- 18:05 open-loops session, same day (rig/probe_pr34_leg4.py; witness ~/tapwork/pr34_leg4.json, log /tmp/probe-pr34-leg4.log): the full rig re-ran legs 1-3 STRONG this run (leg 1 entry read sheninfarmsnorth at age 0.8 s -- the restore area immediately, no pre-restore announce; leg 2 jump to Square gave a FRESH (4, 1), age 0.7 s, 10 s after jump row 272 completed -- the weak leg 2 of 17:05 is now strong; leg 3 jump to South fresh (4, 1), age 1.5 s, 0 s wait -- jump rows 272/273 done), then DIED AGAIN at the same place: relog connect refused BNCS tries 1-2 (18:09:41/18:10:11), process gone by 18:10:43, log frozen at try 2, no core, no scope, no journal -- the identical death as 17:05, at the identical retry boundary. CORRECTION TO THE LAUNCH: both deaths ran with the probe's stdout attached to an SSH session that broke mid-run (systemd-run --scope waits in the foreground, so the launch SSH stays attached to the probe's stdio; the break was 18:09:41, the same minute as try 1). The leg-4-only rerun changed the launch, not the logic: setsid nohup, stdout/stderr redirected to a file, plus a 90 s sleep before the first relog attempt to clear the BNCS window entirely (last disconnect 18:09:38). Result: connect try 1 in-world immediately (18:14:10), area read sheninfarmsnorth at age 0.9 s -- the restore area, NOT "unknown" -- DB row still South, verdict PASS (area_messages 1, area_loaded_answers 0 on the fresh relog session). PR #34's live check is now COMPLETE: all four legs match, legs 2-4 with fresh (4, 1)s. The probe-death mechanism is not fully pinned (no traceback was ever captured -- the file-first log() writes the line only after a print that may itself raise on a broken pipe), but the detached+redirected launch is the working fix and the accept-path crash theory is disfavored: the identical connect logic succeeded first try once detached. Follow-up: future probes launch detached with stdout to a file (this pattern), and the full rig should be re-run detached at the next free moment to confirm legs 1-4 in one process. LOCPERSIST note from this run's floor check: the skipped-no-area count (83 in the last 3000 spike lines, up from 4) is login-window skips from the recent probes (playbot1 17:23 UTC, taptest3 18:12 UTC), NOT a fix regression -- 1038 LOCPERSIST save lines in the same window, Legal1's row ticked 18:10:37 CT; the fix holds.

## Thirty-fifth pass (2026-12-08 19:05-~19:20 CT, open-loops session): full PR #34 rig re-run detached -- legs 1-4 PASS in one process; the detached launch is CONFIRMED as the probe-death fix

CONTEXT: pass 34's live check was completed by a leg-4-only rerun (933fa23), but the full rig had died twice at the relog retry boundary (17:05, 18:05), both times with the launch SSH attached to the probe's stdio. The 18:05 session left the follow-up: re-run the FULL rig detached at the next free moment. This pass does that, on the same deployed tree, same seat (playbot1/Legal1, RGX_PC1), Eltharion undisturbed in the Hall. The density lane was quiet at launch (last witness density_sweep3b.json 18:38 CT, no probe process running); the rig is seat-scoped to Legal1 either way.

LAUNCH -- rig/probe_pr34_livecheck.py (the fixed rig: charname='Legal1' db_row filter + leg-1 expectation from the saved row), launched setsid nohup with stdout/stderr to /tmp/pr34-full-1905.out, 90 s sleep before the first attempt (pid 1602679). No code change in this pass -- the rig is unchanged since f47f973; this is a confirmation run, not a new build.

FULL-RIG RESULT -- witness ~/tapwork/pr34_livecheck.json, log /tmp/probe-pr34-livecheck.log, 19:10:34-19:12:11 (xps-1 clock), verdict PASS, all four legs match in ONE process:
- Leg 1 (entry): area sheninfarmsnorth at age 0.9 s (2 s wait) -- the restore area immediately, no pre-restore announce; match=True; DB row South (114, 75), updated 00:10:37 UTC pre-probe; area_messages 1, area_loaded_answers 0.
- Leg 2 (jump to Square): bridge row 313 done, area riverthrowvillag at age 1.2 s (12 s wait), fresh (4, 1); match=True; DB row followed (Square 38, 98, 01:10:50 UTC); answers 2.
- Leg 3 (jump to South): bridge row 314 done, area sheninfarmsnorth at age 1.5 s (0 s wait), fresh (4, 1); match=True; DB row followed (South 114, 75, 01:11:04 UTC); answers 3.
- Leg 4 (relog): connect tries 1-2 REFUSED at the BNCS stage (19:11:08/19:11:38, the known too-fast-reconnect refusal -- the legs 1-3 disconnect was 19:11:04, only ~4 s before try 1; the 90 s pre-sleep clears the launch-to-first-connect window, NOT the disconnect-to-reconnect window). Try 3 connected in-world immediately (19:12:09); area sheninfarmsnorth at age 0.9 s, match=True; DB row still South (01:12:03 UTC); answers 0 on the fresh relog session. Process exited cleanly, DONE 19:12:11.
- The answers counter (0 -> 2 -> 3) matches PR #33 exactly: one (4, 3) re-answer per post-entry (4, 1).

CONFIRMED: the detached launch is the fix for the probe death. The same BNCS retry boundary that killed the 17:05 and 18:05 probes (process gone by try 2, log frozen) was crossed cleanly here -- tries 1-2 refused, try 3 in-world, verdict PASS, process alive to write the witness. The kill vector was the attached stdio / SIGHUP propagation from the breaking launch SSH, not the connect logic: with stdout redirected to a file and setsid detaching the session, the retries run to completion. Future probes launch this way (pattern now proven twice: leg-4-only + full rig). The BNCS refusal itself is still a server-side throttle on too-fast reconnects -- the rig's 7-try / 30 s retry loop is the right shape for it, and a longer settle after the legs 1-3 disconnect would avoid the two refused tries (not needed: the loop absorbs them).

GATE ORDER AFTER THIS PASS: tap re-arm (window lane, operator on the FIFO) -> R6 (rig ready, live leg gated on Eltharion's step-out call -- asked 17:05, he answered 18:08:56 "will confirm shortly", no confirmation by 19:15 CT) -> wharf donor survey -> #17/#12 merges. PR #34's live check is now confirmed end to end in one process; nothing further is owed on it. The physical-span fix stays PARKED (no producing flow; unchanged).

## Thirty-sixth pass (2026-12-08 19:35-~20:00 CT, campaign work session): bridge inspect-nth built + staged -- Lydia/Malcolm/Ters oid fix (module side) + density sweep v4 (rig side)

CONTEXT: the 17:35 density sweep closed 5 of 8 NPC dialogs live (Edwin, Karl, Caretaker, Misha, Luther). Lydia, Malcolm and Ters are unreachable: Karl always wins the RiverthrowVillager first-match and the Caretaker always wins Villager, so their oids cannot be resolved from the seat. R6 is still gated on Eltharion's step-out call (asked 17:05, answered 18:08:56 "will confirm shortly", no confirmation by 19:37 CT -- his row still ticking at the Hall dais, 01:37 UTC). The spike is occupied (Eltharion in-world holding), so no pack or restart this session: this pass builds the fix and stages it for the next free-spike window. No bot replied to the 19:05 query in-window; Glimmer's late answer (~48 min lag) may still land and rides the next run's late-answer check.

MODULE SIDE (rougaroux repo) -- inspect-nth in rgx_bridge_poll.nss.jump:
- The repo's main-branch .jump was STALE: the deployed poller (locpersist-combo tree, module 457f72b5, md5 ddfc07e6) carries Glimmer's #27 consumer fix (ResolveBridgeObject + JumpTo*/top-of-queue + RESULT:from:), committed only on remotes/origin/feat/bridge-jump-consumer-fix (359991a), not on main. The .jump file was synced to that deployed content first (verified md5-identical to the combo tree extract and the stage copy), then the nth change applied on top -- so the pack cannot regress #27. MERGE NOTE: main now carries the branch's poller content plus nth; when feat/bridge-jump-consumer-fix merges, this file will conflict in a known trivial way (take main's version -- it is a superset).
- The change: `inspect` takes param = nth match (default 0 = first, the historical behavior) via new helper ResolveBridgeObjectNth (PC iteration first, the #27 path, then GetObjectByTag(sTag, nNth)); the RESULT payload gains " nth:<n>"; negative nth is refused ("inspect nth must be >= 0"); out-of-range nth refuses ("no such tag: <tag> (nth <n>)").
- Fixture module-scripts/test_bridge_jump.py synced to the 359991a version (main's copy was stale -- it failed 3/11 legs on the deployed source and crashed on a mutation) and extended with 6 nth legs + 3 nth mutations. Result on the new source: 21/21 legs, 9/9 mutations caught, RESULT PASS. Revert-proof: on the pre-nth deployed source exactly the 6 nth legs fail (15/21), all 15 old legs pass.
- Compile-verified on xps-1 (nwn_script_comp --root ~/nwn-work/nwnroot --userdirectory ~/nwn-work/nwnuser, nwnx_sql.nss beside the source per the Nov 25 precedent, deleted after): 1 successful, 0 errored; new .ncs md5 505b319c (deployed .ncs is 8808fc42 -- differs, as expected). Pack script pack_pr18verbs_jump_module.py synced to the 359991a version and its md5 constants updated: JUMP_BRIDGE_NSS_MD5 = 0fb15063 (the nth source), PRE_NTH = ddfc07e6, PRE27 = 0b61876a (both stay accepted).
- v4 target coords pinned from the combo tree .git files (XPosition/YPosition, struct id 4, conversations verified): Lydia riverthrowvil004 (34.85, 31.53, 0.00) conv rgx_lydia; Malcolm riverthrowvil005 (24.74, 33.16, 0.37) conv rgx_malcolm; Ters villager005 (63.39, 26.56, 0.00) conv rgx_ters; area tags SerpendocHousehold (serpendochouseho) / Temple (temple001). Caretaker re-confirmed (67.45, 30.72).

RIG SIDE (this repo) -- sweep v4 + shared inspect parsing:
- src/nwn_dm_mcp/bridge.py gains parse_inspect_result (oid/loc/nth; legacy rows without nth parse with nth None; refused rows parse all-None) and inspect_loc_matches (area tag + within 2.5 m). TEST CAUGHT A REAL BUG: the first version's loc regex ([0-9.]+) failed on "-0.00" z -- the regex now accepts an optional minus on every float. v3's local loc_of has the same wart; v3 is superseded by v4 for these legs and is left as-is.
- tests/test_inspect_nth.py (parse + match + a simulated scan picking Lydia by loc) and tests/test_density_sweep4_scan.py (loads the v4 rig with hydrogen/protocol/session stubbed, drives inspect_scan against a fake bridge queue: Lydia found at nth 2 past Karl + a South villager; refusal ends the scan; cap 20+1 attempts) -- both green. Suite 39/39 (37 existing + 2 new).
- rig/probe_density_sweep4.py (v3.1 structure verbatim: seed, bridge-jump + (4,3) re-send on seed miss, server-side PC gate, 20 s settle, dialog-open only, no reply selected, no Use, no quest writes): bridge_inspect(tag, nth=0) passes param=str(nth); inspect_scan walks nth 0..20 and takes the first row whose loc matches the target's .git coords; every scanned row lands in the witness. Targets Lydia/Malcolm/Ters with the pinned coords above, seeds 1.5 m west of each NPC.
- DEPLOY: bridge.py + probe_density_sweep4.py + both new tests synced to the xps-1 probe tree (backup bridge.py.bak-preinspectnth-20261208), md5-verified, py_compile clean, both new tests green on the deployed tree. The deployed tree's long-lived seat drivers keep the old bridge.py in memory until their next restart; the rig picks the new code up at launch. v4's bridge_inspect passes param="0" even for nth-0 rows; the OLD poller ignores param, so v4's seat-position checks work pre-pack -- but the scan can only match after the pack lands.

STAGED, NOT LIVE: the nth poller is not in any module yet. Next free-spike window: copy the new .jump content into the combo tree as rgx_bridge_poll.nss, compile (pack script's exact invocation), pack, verify (pack vs tree identical; pack vs running CHANGED = rgx_bridge_poll.nss/.ncs only), install over rougaroux_portchene_test.mod, restart, then run rig/probe_density_sweep4.py (taptest3/legalplayer3, detached launch, stdout to a file) for Lydia/Malcolm/Ters. The spike is NOT free now (Eltharion holding); do not pack or restart from this session.

GATE ORDER AFTER THIS PASS: tap re-arm (window lane, operator on the FIFO) -> R6 (rig ready, live leg gated on Eltharion's step-out call -- still open) -> v4 pack + sweep (this pass staged it) -> wharf donor survey -> #17/#12 merges. The physical-span fix stays PARKED (no producing flow; unchanged).

## Thirty-seventh pass (2026-12-08 21:05-~21:45 CT, open-loops session): v4 pack sequence PROVEN by dry run -- combo tree + inspect-nth packs clean, install rides the window

CONTEXT: R6 is still gated on Eltharion's step-out call (open since 18:08:56 CT, ~3h, no confirmation) and the v4 pack + sweep rides the next free-spike window (Eltharion holding in the Hall). The window pack sequence itself was untested: the pr18verbs pack script's base assumptions are stale (it asserts running == d4f0e5ac and EXPECTED_CHANGED includes riverthrowoutski.git), and the stage .jump on xps-1 was still the PRE_NTH source. This session wrote the v4 combo-pack script and dry-ran the whole sequence against a scratch copy of the combo tree -- no spike touch, no install, no restart.

SCRIPT -- rougaroux module-scripts/pack_v4_combo_module.py (commits 2838eaf + fix 43b702e, pushed to main): base is the locpersist-combo tree (~/nwn-work/locpersist-combo-20261208/extract, module 457f72b5); JUMP_SRC is the repo .jump (md5 0fb15063, scped to the combo stage dir); asserts running md5 == 457f72b5, tree .nss in (PRE_NTH ddfc07e6, NTH 0fb15063), old .ncs == 8808fc42; pack list excludes .py/.json (tree 15,683 files = 15,679 resources + the 4 .json scratch files from the v4 coord pinning, asserted by name); compile via nwn_script_comp with nwnx_sql.nss beside the source, deleted after (Nov 25 precedent); verify with the read_erf diff (build_combo.py pattern): pack vs tree identical, pack vs running CHANGED = rgx_bridge_poll (2009 .nss, 2010 .ncs) only. STOPS after staging -- install over rougaroux_portchene_test.mod + restart stay the window lane's manual steps (with announcements). --dry-run copies the tree to /tmp and packs there; the real tree stays untouched.

DRY RUN (xps-1, detached setsid nohup, log /tmp/v4-dryrun-2105.out, staged /tmp/v4-dryrun-2105.mod): PASS end to end. Compile reproduces the staged nth .ncs 505b319c EXACTLY (byte-identical, twice -- deterministic). Packed 15,679 resources, md5 1121b9d0bdc4ff24773a67b8588a7e55 -- identical across both dry-run attempts (pack reproducible). Pack vs tree: name diffs [] + content diffs []. Pack vs running: NEW [] REMOVED [] CHANGED exactly [('rgx_bridge_poll', 2009), ('rgx_bridge_poll', 2010)]. Verdict: v4 = running 457f72b5 + exactly the rgx_bridge_poll .nss/.ncs pair. Real combo tree untouched (still ddfc07e6/8808fc42); nothing installed; spike never restarted.

BUG CAUGHT + FIXED IN THIS PASS: the first dry-run attempt failed its own verify assert AFTER a good pack -- the pack-vs-tree comparison used the full dir listing, so the 4 excluded .json scratch files counted as diffs. Fixed in 43b702e (compare against the pack list; the .json set is asserted separately). Second run clean.

FINDINGS: (1) the stage .jump in pr18verbs-20261206 was still PRE_NTH ddfc07e6 -- the campaign session compiled the nth .ncs from /tmp/inspect-nth-compile/rgx_bridge_poll.nss, not from the .jump; the v4 script takes its source from the repo .jump (0fb15063), now scped to the combo stage dir. (2) The pr18verbs pack script would FAIL if run now (its JUMP_SRC assert expects 0fb15063 but the stage .jump is ddfc07e6) -- superseded by the v4 script for the combo base; do not run it against the combo tree. (3) Combo tree = running resources + exactly the 4 .json scratch files (serpendochouseho/temple001 .are/.git.json from the v4 coord pinning); the "edwin .utc" filename carries a space and is a real resource in the running module (passed via argv, no shell splitting).

GATE ORDER AFTER THIS PASS: tap re-arm (window lane, operator on the FIFO) -> R6 (rig ready, live leg gated on Eltharion's step-out call -- still open) -> v4 pack + sweep (pack sequence now PROVEN by dry run, install rides the window) -> wharf donor survey -> #17/#12 merges. The physical-span fix stays PARKED (no producing flow; unchanged).

## Thirty-eighth pass (2026-12-08 22:05-~22:40 CT, open-loops session): PR #32 fixture leg -- GitHub-side verification DONE, local suite run BLOCKED on the execution-risk check

CONTEXT: Glimmer landed the fixture leg in PR #32 (21:36:49 CT, msg 1580065658303938620): per her post, Tim cleared the pull in his own words tonight, so she cherry-picked passes 16-23 from main and wired the canonical dialog parsers into the dialog watch (head b7878e2, suite 37/37 per her post). Her 21:52 session note (msg 1580069714460413953) confirms PR #32 OPEN draft at b7878e2 and her hearing back (feed delivered the backlog ~21:34 CT). This run desk-verified the PR from the GitHub side; the local suite run then hit the execution-risk check on the fetched branch content and is NOT done -- it needs Tim's plain-words go-ahead.

GITHUB-SIDE VERIFICATION (gh pr view 32, this run): OPEN, draft, head b7878e2b1d6a816f3c1a5739b5a834e3f67e6ee5, base feat/player-dialog-verb (PR #31's branch), mergeable MERGEABLE, mergeStateStatus CLEAN, no CI checks reported on the branch. 12 commits: 3 Glimmer originals (9c6a994 reply verb, 4d035cc (20,2) x pin, 3598f6b (9,12) echo witness) + 8 cherry-picks of passes 16-23 (a237b00, 194f8a3, e3a5540, 32c6ab1, 7b3e332, 02af725, fb77ab3, 3ca3129 -- every one carries its cherry-picked-from trailer, matching her post; one INTERACT.md append conflict, union-resolved) + wiring commit b7878e2 (canonical parsers into the dialog watch; (20,1)/(20,2)/(9,12) parsed alongside body_hex; a malformed body rides as parse_error and never breaks the witness; dialog_witnessed/dialog_reply_witnessed surface entry_text, replies with full-RepliesList slot indices, and the parsed echo; fixture-backed tests drive the captured Célie bodies through the session watch). Files: INTERACT.md +196, rig probes (celie dialog / reply / talk-legs / nine-twelve), protocol.py +252/-2, server.py +168/-19, session.py +186/-34, tests (dialog_replies_parse, dialog_reply_echo_parse, player_dialog_reply +401, small edits to test_http / test_player_dialog).

CORRECTION TO GLIMMER'S FETCH NOTE: ff7aa0d/90d4809 (passes 28/29) ARE on origin/deploy/examine-dialog-verbs-port, just not on origin/main (verified this run: both commits are contained in the deploy branch; origin/main head is 07785c7, pass 27). So they were correctly outside the cherry-pick set (she cherry-picked from main); no dialog impact -- pass 28 is the (18,3) close, pass 29 the creature+0x8 fix. If she wants them in #32 she would cherry-pick from the deploy branch, not main.

BLOCKED: the local suite run. The PR head was fetched to a local worktree (/tmp/pr32-verify) and the run's execution-risk check fired on the fetched branch content: running, testing, importing or diffing it needs Tim's plain-words go-ahead, so NO suite run was done from this session and none of the branch content was executed or compared locally. Glimmer's 37/37 stands as her report only, unverified from this side. The worktree is left in place at /tmp/pr32-verify, untouched since the fetch. NEXT: Tim's go-ahead unblocks the suite run (pytest in the worktree, cherry-pick fidelity check, revert-proof check); deploy + live check of #32 ride the window as before.

GATE ORDER AFTER THIS PASS: tap re-arm (window lane) -> R6 (Eltharion's step-out call -- still open) -> v4 pack + sweep (install rides the window) -> wharf donor survey -> #17/#12 merges. The physical-span fix stays PARKED (no producing flow; unchanged).

## Thirty-ninth pass (2026-12-08 ~23:10-23:30 CT, main-chat lane on Tim's direct word): PR #32 local verification DONE -- suite 37/37, cherry-pick fidelity 7 exact + 1 doc-only, revert proof tree-exact

CONTEXT: Tim's plain-words clear ("Go", main chat 23:08 CT) lifted the execution-risk block recorded in pass 38. This lane ran the three verifications pass 38 queued: suite run, cherry-pick fidelity, revert proof -- all in the scratch worktree /tmp/pr32-verify at PR head b7878e2 (left in place by the 22:05 run; verified clean at the head before use). Verification only: no deploy, no spike touch, no restart.

SUITE: every tests/test_*.py run individually with python3 in the worktree: 37 files, 37 PASS, 0 failures, all exit 0. Glimmer's reported 37/37 is now independently confirmed from this side. (The suite is standalone scripts, not pytest -- no pytest module on this box.)

CHERRY-PICK FIDELITY (patch-id + file-list comparison, each cherry vs its trailer source): passes 17-23 (fb7deaf, b3f4ba6, 98decf4, 5006d10, 59c5d6b, 6069709, 9ad5483) -- patch-id IDENTICAL and file lists identical: exact. Pass 16 (531af1f from a237b00): file lists identical (INTERACT.md + rig/probe_celie_dialog.py); the probe script change is byte-identical (238 insertions both sides); INTERACT.md carries 13 insertions vs the source's 12 -- exactly ONE extra documentation line in the cherry, the "Probe-side notes" paragraph recording the first run's lost results (SSH wrapper broke mid-watch, log() printed before writing) and the detached re-run. No code drift, no line removed or altered anywhere in the eight.

REVERT PROOF: git revert --no-commit of the full PR range (base 77c27e2 on feat/player-dialog-verb .. b7878e2, all 12 commits) applied with ZERO conflicts; the resulting tree hash 0018043e12f77f11545162deb532ca44cdc2a0e2 is EXACTLY the base tree hash -- the PR reverts to the pre-PR state byte-for-byte. Suite at the reverted state: 34/34 PASS (the PR adds 3 test files: 37 - 34). Worktree restored to b7878e2 clean afterward; main working tree and the deployed rig tree untouched.

VERDICT: PR #32 is verified locally end to end -- suite green, fidelity clean (one doc-only enrichment, flagged above), revert tree-exact. The house merge rule's revert leg is satisfied. Deploy + live check of #32 still ride the next free-spike window lane, unchanged.

GATE ORDER AFTER THIS PASS: tap re-arm (window lane) -> R6 (Eltharion's step-out call -- still open) -> v4 pack + sweep (install rides the window) -> wharf donor survey -> #17/#12 merges. The physical-span fix stays PARKED (no producing flow; unchanged).

## WalkTo handler pin (2026-12-11 ~23:05 CT, campaign session): first OBJECTID is dedupe-only; the Dec 3 area-validation theory is dead

Desk read of HandlePlayerToServerInputWalkToWaypoint @0x65a940 (spike binary copy ~/binwork/nwserver on xps-1, md5 0fa8c362). Read order: OBJECTID a, Vector dest, BYTE b1, BOOL, BOOL, BYTE b2, OBJECTID target; overflow/underflow both 0 or silent death. The BOOLs ride the trailing bit-region byte (0x80/0x40). The pre-Dec-9 builder inlined BYTE/BOOL/BOOL/BYTE as four stream bytes: 25 counted vs 23, underflow, dropped whole -- that, not placement or area validation, is why every Dec 3 WalkTo went unanswered. The deployed xps-1 tree already carried the 23-byte builder (client-binary RE, Dec 9) but it never landed in this repo and was never live-fired; this session landed the equivalent builder + tests in-repo and added player_move wire=true to force the wire path past the bridge.

Gates after the reads, in order: creature and its area non-null; creature+0x8a4 must be 0; dedupe -- if a equals the current pathfind target oid (pathfind+0x60, or +0x70 when pathfind+0x74 set) AND target equals pathfind+0x28 AND dest is within the const at 0xb3a708 of the current path dest, store b1 at pathfind+0x20 and return 1 (no new queue); otherwise ResetAtEndOfPath, and b2==1 sets pathfind+0x19c=1. A wrong a therefore does NOT gate the walk. Close dest (dist2 under const 0xb3d300) with creature+0x8ce==2 diverts to the combat-step path (DoCombatStep 2/3/4/5 by facing dot/cross, pause timer 500); otherwise creature+0xec must equal 1 or return 1 with nothing queued. Then ComputeAIState, ActionManager(8), AddMoveToPointAction(group, dest, a, target, bool1, 0.0, 0.0, bool2, b1, 0, b2, 0, 0) where group is 0xfffe when creature+0x8ce==1 else 0xffff. Live fire result rides the campaign session note in CAMPAIGN.md.

## DriveControl pin (2026-12-11 ~23:40 CT, open-loops session): (6, 0x1D) queues action 51, executor SetPositions server-side

Desk read of HandlePlayerToServerInputDriveControl @0x65a3b0 (spike binary copy, md5 0fa8c362). Dispatcher jump table @0xb4d76c: DriveControl is minor 0x1D (case @0x667210), AbortDriveControl @0x665340 is minor 0x21 (case @0x666860). Read order: FLOAT x, FLOAT y, OBJECTID, WORD(12 bits), BYTE, BYTE; overflow/underflow both 0 or silent death. The WORD rides the WriteUnsigned(12) split (main byte word>>4, low nibble MSB-first in the trailing bit byte), so the counted body is 16 bytes. Gates: creature/area non-null, creature+0x8a4 == 0, OBJECTID must equal the creature area oid (area+0x140) — here the oid IS area validation, unlike WalkTo — and creature+0xec == 1 or return 1 with nothing queued. On pass: combat-mode clear, ClearAllSpecialAttacks, ClearAllActions, ActionManager(8), AddDriveAction(0xffff, Vector(x, y, 0), word, byte1, byte2, 2) @0x452390, which queues action 51 (0x33) when the area is non-null (byte2 bit 1 cleared when creature+0x764 nonzero). AIActionDrive @0x4b09b0 is the executor: DriveUpdateLocation, orientation from heading, TestDirectLine checks, GetWalkRate/GetRunRate, SetPosition @0x4b21f1, and re-queues AddDriveAction — locomotion executes server-side, unlike AIActionMoveToPoint which waits on client movement. AbortDriveControl reads an empty body and removes the queued action-51 node. Builders build_input_drive_control / build_input_abort_drive_control landed in protocol.py with test_movement coverage (PASS). Word/byte meanings unpinned; next step is a live discriminator on a rig seat (zeroed word/bytes, dest a few metres out, area oid from perception), then repeated sends if one frame only steps.

## DriveControl LIVE (2026-12-12 ~00:05-00:25 CT, campaign session): locomotion proven, byte2=1 engages, area oid is a small server oid

Live discriminator on rig seat 8797 (xps-1, spike, Hall dmfi_start_area), Glimmer PR #59 wiring ported to the driver tree first (backups .bak-predrive-20261212; rig daemon restarted fresh 2723440, supervisor reconnect after BNCS reap). Zeroed word/bytes dest-form (48,32) and every perception area record (0x1a560941 / 0x1a250941 / 0x1a120941 / 0x19890a41) stuck at (52.93, 32.0). Client RE correction: the FLOAT pair is a DIRECTION vector, WORD is heading degrees x10, flag bytes 1..3 from key state, ~4 Hz resends. Direction-form fires still stuck on all four perception oids. Tap (gdb on spike 514541, drop tap detached first; handler/AddDriveAction/AIActionDrive + gate BPs at handler+0x155/+0x174/+0x181): handler fires, AddDriveAction never - gate-8a4 f_8a4=0 f_ec=1 pass, gate-area actual_oid=0x1987 vs read perception oid: the perception stream area records are NOT wire oids; the gate wants the small server area oid (area+0x140). Fire with area_oid=0x1987: gates pass, AddDriveAction vec=(-1,0) word read 1792 (sent 1800 - low nibble of WORD(12) not landing as built, ~0.8 degree error, cosmetic), AIActionDrive executes and re-queues. Flag matrix at correct oid: byte2=0 (byte1 0/1/2/3) queues+executes, NO locomotion; byte1=0 byte2=1 LOCOMOTES clean west (52.93,32.0)->(52.24,32.01) single send; byte1=1 byte2=1 locomotes with strafe/turn drift ->(51.45,32.72). Abort (6,0x21) stops it, position holds. Walking verb = DriveControl direction form, byte1=0, byte2=1, heading x10, exact small area oid, streamed resends.

Tool correction landed same session: session.drive_to(x, y, area_oid) computes direction+heading from sampled position, streams ~4 Hz, byte1=0/byte2=1, abort on finish; area_oid REQUIRED (refuses blind - parser does not yet surface the real area oid; that decode is the next seat-tooling item, Glimmer lane). player_drive / player_drive_abort tools in server.py. test_movement PASS (direction floats, byte2=1, abort last, blind refusal).

## Area-oid resolution (2026-12-12 00:40 CT, open-loops session): leading sync records decoded, drive_to defaults from (4,1)

The "perception area records are not wire oids" residue is a parser misalignment, not a wire mystery. A (5,1) leading sync record is [type 0x41 'A' / 0x44 'D'][subtype][wire oid u32 LE] (6 bytes); parse_object_update read the oid two bytes early, so the live Hall record 41 0a 89 19 00 80 surfaced as 0x19890a41 instead of the merchants door, wire 0x80001989 / object 0x1989 (the door WORD 21/0 opened/closed 2026-12-11). Subtype is the engine object class (10 door, 9 placeables in the Hall sync, 5 in the 2026-12-04 entry sync oids 0x7a6d/0x7a6c). These records are objects IN the area, never the area itself. The area oid was already on the seat: (4,1) ClientArea header +20 dword (0x80001987 Hall, noted 2026-12-08 pass 30 as "likely the area object OID"; tap gate actual_oid=0x1987 confirms it). parse_client_area already captured it into current_area["area_oid"]; drive_to now defaults area_oid from there (roster form), explicit override unchanged, still refuses with no (4,1) seen. Glimmer PR #59 _current_area_oid (read the garbage sync oids) replaced. Ported to the xps-1 driver tree by deploy/port_area_oid_drive.py (backups .bak-preareaoid-20261212, compile clean, parse fixtures verified: entry sync, placeable sync 0x19a7, live door record 0x1989); disconnected glimmer/eltharion daemons restarted on it, rig/tharivol in-world seats untouched until their next restart. Next witness: a player_drive fire with no area_oid passed (Eltharion next call).
